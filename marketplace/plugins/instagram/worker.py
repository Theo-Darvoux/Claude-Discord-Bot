#!/usr/bin/env python3
"""Instagram worker for the claude-bot Instagram channel plugin.

server.ts (the MCP server) starts this script with `python3 -I` and talks to
it over stdin/stdout, one JSON object per line:

  server.ts -> worker   {"id": 1, "op": "reply", "args": {...}}
  worker -> server.ts   {"id": 1, "ok": true, "result": "..."}
                        {"id": 1, "ok": false, "error": "..."}
  worker -> server.ts   {"event": "message", "content": "...", "meta": {...}}

It uses instagrapi, a client for Instagram's private mobile API. That API is
not public: Instagram may challenge, rate-limit or ban the account. Use a
dedicated account, never a personal one.

Inbound messages: like the app, the worker keeps an MQTT connection open and
Instagram pushes an event on each new message; the worker then reads the
Direct inbox, keeps the messages that pass the gate (allowed group threads,
@mention or reply to the bot unless requireMention is false, DMs from
allowedUsers) and sends them up as events. Without MQTT it polls the inbox
every pollSeconds (twice that after 10 quiet minutes).

Secrets (password, TOTP seed, session id, proxy) come from
$INSTAGRAM_STATE_DIR/.env, the settings from config.json next to it (both
written by entrypoint.sh). The session (cookies) is kept in sessionFile, in
the botdata volume, so a restart does not log in again. All of these paths
are denied to Claude's Read tool and Bash sandbox by managed-settings.json.
"""
import ctypes
import faulthandler
import hashlib
import json
import logging
import os
import random
import re
import select
import signal
import subprocess
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

# Not dumpable: another process of the same user (the commands Claude runs in
# its sandbox) cannot read this process's memory, environ or fds in /proc, nor
# ptrace it. Done before any secret is read.
try:
    ctypes.CDLL(None, use_errno=True).prctl(4, 0, 0, 0, 0)  # PR_SET_DUMPABLE, 0
except Exception:
    pass

# stdout carries the protocol. instagrapi prints to stdout in places, so keep
# a private handle on the real stdout and point fd 1 and sys.stdout at stderr.
_proto = os.fdopen(os.dup(1), "w", buffering=1, encoding="utf-8")
os.dup2(2, 1)
sys.stdout = sys.stderr

STATE_DIR = Path(os.environ.get("INSTAGRAM_STATE_DIR") or Path.home() / ".claude" / "channels" / "instagram")
INBOX_DIR = STATE_DIR / "inbox"
UPLOAD_DIR = STATE_DIR / "uploads"  # photos converted to JPEG before an upload
TEXT_LIMIT = 1000  # characters per Instagram DM bubble
DM_PER_USER_MAX = 3  # send_dm: per person per hour
DM_GLOBAL_MAX = 10  # send_dm: in total per hour
DM_MAX_FILES = 5
MAX_DOWNLOAD = 50 * 1024 * 1024
MAX_AGE_US = 30 * 60 * 1_000_000  # never deliver messages older than 30 min
QUIET_AFTER_S = 10 * 60
# Realtime (MQTT, like the app): Instagram pushes an event on each new
# message and the worker reads the inbox right away. Polling stays as a safety
# net, every SAFETY_POLL_S while MQTT is up.
SAFETY_POLL_S = 5 * 60
RT_PING_S = 15  # the connect packet asks for a 20 s keepalive
RT_DEAD_S = 60  # nothing received for this long: reconnect
WAKE_DEBOUNCE_S = 0.3  # group bursts of events into one inbox read
MIN_POLL_GAP_S = 3
# Ambient mode (requireMention false): group messages not addressed to the bot
# are delivered too, in batches marked optional="true", for Claude to read and
# answer only if it wants. A batch goes after AMBIENT_QUIET_S without a new
# message, or at AMBIENT_MAX messages, or AMBIENT_MAX_WAIT_S after its first.
AMBIENT_QUIET_S = 20
AMBIENT_MAX = 15
AMBIENT_MAX_WAIT_S = 120
RECENT_MEDIA_US = 30 * 60 * 1_000_000  # "@bot look at this": media shared up to 30 min before
LOG_FILE = None


def log(msg):
    line = f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} instagram: {msg}"
    print(line, file=sys.stderr, flush=True)
    if LOG_FILE:
        try:
            if LOG_FILE.exists() and LOG_FILE.stat().st_size > 1024 * 1024:
                LOG_FILE.replace(LOG_FILE.with_suffix(".log.1"))
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass


def send(obj):
    _proto.write(json.dumps(obj, ensure_ascii=False) + "\n")
    _proto.flush()


def read_env(path):
    out = {}
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^(\w+)=(.*)$", line)
            if m:
                out[m.group(1)] = m.group(2)
    except OSError:
        pass
    return out


def safe_line(s, limit=200):
    s = re.sub(r"[\r\n]+", " ", str(s or ""))
    return re.sub(r'["<>]', "'", s)[:limit]


def iso(ts_us):
    return datetime.fromtimestamp(int(ts_us) / 1_000_000, tz=timezone.utc).isoformat()


def now_us():
    return int(time.time() * 1_000_000)


# ---------------------------------------------------------------------------
# Raw Direct items (JSON from the private API). Parsed by hand rather than
# through instagrapi's pydantic models, which fail on item types they do not
# know yet.


def _first_url(versions):
    if isinstance(versions, list) and versions:
        return versions[0].get("url")
    return None


def _image_url(media):
    return _first_url(((media or {}).get("image_versions2") or {}).get("candidates"))


def _media_urls(media, prefix="media"):
    """[(url, ext)] for a photo, video or carousel object."""
    if not isinstance(media, dict):
        return []
    if media.get("carousel_media"):
        out = []
        for m in media["carousel_media"]:
            out += _media_urls(m, prefix)
        return out
    if media.get("media_type") == 2 or media.get("video_versions"):
        url = _first_url(media.get("video_versions"))
        if url:
            return [(url, "mp4")]
    url = _image_url(media)
    return [(url, "jpg")] if url else []


def _ext_from_url(url, default):
    m = re.search(r"\.([A-Za-z0-9]{2,5})(?:\?|$)", url.split("?")[0] + "?")
    ext = (m.group(1).lower() if m else default)
    return ext if ext in {"jpg", "jpeg", "png", "webp", "gif", "mp4", "m4a", "aac", "mp3", "heic"} else default


def item_attachments(item):
    """[(url, ext)] of the files carried by a Direct item."""
    t = item.get("item_type")
    if t == "media":
        return _media_urls(item.get("media"))
    if t in ("raven_media", "visual_media") or item.get("visual_media"):
        return _media_urls((item.get("visual_media") or {}).get("media"))
    if t == "voice_media":
        audio = (((item.get("voice_media") or {}).get("media") or {}).get("audio") or {})
        url = audio.get("audio_src")
        return [(url, "m4a")] if url else []
    if t == "animated_media":
        images = (item.get("animated_media") or {}).get("images") or {}
        url = (images.get("fixed_height") or {}).get("url")
        return [(url, _ext_from_url(url, "gif"))] if url else []
    if t == "clip":
        clip = item.get("clip") or {}
        return _media_urls(clip.get("clip", clip))
    if t == "media_share":
        return _media_urls(item.get("media_share"))
    if t == "story_share":
        return _media_urls((item.get("story_share") or {}).get("media"))
    for key in ("xma_media_share", "xma_clip", "xma_story_share", "generic_xma", "xma_reel_share"):
        xs = item.get(key)
        if isinstance(xs, list) and xs:
            url = xs[0].get("preview_url") or xs[0].get("preview_url_info", {}).get("url")
            if url:
                return [(url, _ext_from_url(url, "jpg"))]
    return []


SHARE_URL_RE = re.compile(r"instagram\.com/(?:[\w.]+/)?(?:reel|reels|p|tv)/([A-Za-z0-9_-]{5,})")
XMA_KEYS = ("xma_clip", "xma_media_share", "xma_reel_share", "generic_xma", "xma_link")


def share_code(item):
    """Shortcode of the post or reel an item shares or links to, or None."""
    t = item.get("item_type")
    if t == "clip":
        clip = item.get("clip") or {}
        return clip.get("clip", clip).get("code")
    if t == "media_share":
        return (item.get("media_share") or {}).get("code")
    for key in XMA_KEYS:
        xs = item.get(key)
        if isinstance(xs, list) and xs:
            m = SHARE_URL_RE.search(str(xs[0].get("target_url") or ""))
            if m:
                return m.group(1)
    text = item.get("text") or (item.get("link") or {}).get("text") or ""
    m = SHARE_URL_RE.search(text)
    return m.group(1) if m else None


def item_text(item, users):
    """What the message says, as one string, or None for items to skip."""
    t = item.get("item_type")
    if t in ("action_log", "placeholder", "video_call_event", "expired_placeholder"):
        return None
    if t == "text":
        return item.get("text") or ""
    if t == "link":
        link = item.get("link") or {}
        return link.get("text") or (link.get("link_context") or {}).get("link_url") or "(link)"
    if t == "like":
        return item.get("like") or "❤️"
    if t == "media":
        return "(video)" if (item.get("media") or {}).get("media_type") == 2 else "(photo)"
    if t in ("raven_media", "visual_media"):
        return "(view-once photo or video)"
    if t == "voice_media":
        dur = (((item.get("voice_media") or {}).get("media") or {}).get("audio") or {}).get("duration")
        return f"(voice message{f', {round(dur / 1000)} s' if dur else ''})"
    if t == "animated_media":
        return "(GIF)"
    if t == "clip":
        clip = item.get("clip") or {}
        clip = clip.get("clip", clip)
        return _share_text("reel", clip, "reel")
    if t == "media_share":
        return _share_text("post", item.get("media_share") or {}, "p")
    if t == "story_share":
        ss = item.get("story_share") or {}
        owner = ((ss.get("media") or {}).get("user") or {}).get("username")
        return f"(story shared{f' from @{owner}' if owner else ''}){(' ' + ss['text']) if ss.get('text') else ''}"
    if t == "profile":
        p = item.get("profile") or {}
        return f"(profile shared: @{p.get('username', '?')})"
    for key in ("xma_media_share", "xma_clip", "xma_story_share", "generic_xma", "xma_reel_share", "xma_link"):
        xs = item.get(key)
        if isinstance(xs, list) and xs:
            x = xs[0]
            parts = [x.get("header_title_text"), x.get("title_text"), x.get("target_url")]
            return "(shared: " + " | ".join(str(p) for p in parts if p) + ")"
    if item.get("text"):
        return item["text"]
    return f"({t or 'message'})"


def _share_text(kind, media, path):
    code = media.get("code")
    url = f"https://www.instagram.com/{path}/{code}/" if code else ""
    owner = (media.get("user") or {}).get("username")
    caption = ((media.get("caption") or {}).get("text") or "").strip()
    out = f"({kind} shared{f' from @{owner}' if owner else ''}{f': {url}' if url else ''})"
    if caption:
        out += f" caption: {caption[:500]}"
    return out


def prune_inbox(max_age_s=3 * 3600, max_bytes=150 * 1024 * 1024):
    """The inbox lives in the home tmpfs (512 MB, RAM): drop files older than
    3 hours, then the oldest until it holds less than 150 MB."""
    try:
        files = sorted((p for p in INBOX_DIR.iterdir() if p.is_file()), key=lambda p: p.stat().st_mtime)
    except OSError:
        return
    now = time.time()
    total = 0
    keep = []
    for p in files:
        try:
            st = p.stat()
            if now - st.st_mtime > max_age_s:
                p.unlink()
            else:
                keep.append((p, st.st_size))
                total += st.st_size
        except OSError:
            pass
    for p, size in keep:
        if total < max_bytes:
            break
        try:
            p.unlink()
            total -= size
        except OSError:
            pass


# ---------------------------------------------------------------------------


def _patch_video_thumbnails():
    """instagrapi makes the cover of an uploaded video with MoviePy, which is
    not installed: make it with ffmpeg instead (same frame, the middle)."""
    try:
        import instagrapi.utils.video as v
    except Exception:
        return

    def thumbnail(path, thumbnail, duration=None, crop_thumbnail=None):
        t = (duration or 0) / 2
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(path), "-frames:v", "1", "-q:v", "2", str(thumbnail)],
            check=True, stdin=subprocess.DEVNULL, timeout=120,
        )
        if crop_thumbnail:
            crop_thumbnail(thumbnail)

    v.generate_video_thumbnail = thumbnail


LOGIN_PHRASES = (
    "Incorrect password", "The password you entered is incorrect", "Can't find account",
    "Check your email", "Check your text messages", "confirm it's you", "Confirm it's you",
    "suspicious", "We suspended your account", "disabled", "Try again later", "Please wait a few minutes",
    "two-factor", "Enter the code", "We've detected", "unusual",
)


class Worker:
    def __init__(self):
        global LOG_FILE
        self.cfg = json.loads((STATE_DIR / "config.json").read_text(encoding="utf-8"))
        self.secrets = read_env(STATE_DIR / ".env")
        self.data_dir = Path(self.cfg.get("dataDir") or "/var/lib/claude-bot/instagram")
        self.data_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.data_dir, 0o700)
        LOG_FILE = self.data_dir / "worker.log"
        # Diagnostics: instagrapi's own log lines (requests, retries,
        # challenges) go to worker.log too, and SIGUSR1 dumps the stack there:
        #   docker exec -u node claude-bot pkill -USR1 -f instagram/worker.py
        self._log_fh = open(LOG_FILE, "a", encoding="utf-8", buffering=1)
        faulthandler.register(signal.SIGUSR1, file=self._log_fh, all_threads=True)
        handler = logging.StreamHandler(self._log_fh)
        handler.setFormatter(logging.Formatter("%(asctime)s instagrapi: %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S"))
        lib = logging.getLogger("instagrapi")
        lib.addHandler(handler)
        lib.setLevel(logging.INFO)
        self.session_file = self.data_dir / "session.json"
        self.code_file = self.data_dir / "challenge_code"

        threads = self.cfg.get("threads", [])
        self.all_threads = threads == "all"
        self.threads = set() if self.all_threads else {str(t) for t in threads}
        self.require_mention = bool(self.cfg.get("requireMention", True))
        self.ambient = {}  # thread_id -> {"items": [...], "first": t, "last": t}
        self.allowed_users = {str(u).lower().lstrip("@") for u in self.cfg.get("allowedUsers", [])}
        # Operators: same role as DISCORD_ALLOWED_USERS (operator="true" on
        # their messages). They can also DM the bot.
        self.operators = {str(u).lower().lstrip("@") for u in self.cfg.get("operators", [])}
        self.allowed_users |= self.operators
        self.poll_s = max(10, int(self.cfg.get("pollSeconds", 30)))
        self.max_words = max(0, int(self.cfg.get("maxWords", 20)))  # 0: no limit

        self.cl = None
        self.me = None  # (pk, username)
        self.status = "not logged in yet"
        self.next_login = 0.0
        self.login_failures = 0
        # Failures and the dead session cookie survive a restart of the
        # worker, so a restart does not hammer Instagram with the same login.
        self.login_state_file = self.data_dir / "login_state.json"
        # New credentials in .env (another sessionid or password): start over.
        creds = "|".join(self.secrets.get(k, "") for k in ("INSTAGRAM_SESSIONID", "INSTAGRAM_PASSWORD", "INSTAGRAM_USERNAME"))
        self.creds_hash = hashlib.sha256(creds.encode()).hexdigest()[:16]
        self.dead_sessionid = ""
        try:
            st = json.loads(self.login_state_file.read_text())
            if st.get("creds") == self.creds_hash:
                self.login_failures = int(st.get("failures", 0))
                self.next_login = float(st.get("next_login", 0))
                self.dead_sessionid = str(st.get("dead_sessionid", ""))
        except Exception:
            pass
        if self.next_login > time.time():
            log(f"last login failed: next try at {datetime.fromtimestamp(self.next_login):%H:%M} (change the credentials in .env to retry now)")
        self.next_poll = 0.0
        self.backoff = 1
        self.last_activity = 0.0
        self.dm_sent = []  # (user pk, time) of send_dm calls, for the rate limit
        self.started_us = now_us()
        self.last_seen = {}  # thread_id -> newest item timestamp (µs) handled
        self.items = {}  # thread_id -> {item_id: raw item}, recent items
        self.thread_info = {}  # thread_id -> raw thread (without items)
        self.shares = {}  # shortcode -> {"urls", "author", "caption", "duration"}
        self._buf = b""
        self.rt = None  # instagrapi RealtimeClient while MQTT is connected
        self.rt_next = 0.0
        self.rt_failures = 0
        self.rt_last_rx = 0.0
        self.rt_last_ping = 0.0
        self.last_poll = 0.0
        self.inbox_state = None  # seq_id / snapshot_at_ms of the last inbox read
        self.rt_items = []  # new messages pushed by MQTT, handled in the main loop

    # -- login -------------------------------------------------------------

    def _challenge_code(self, username, choice=None):
        """Called by instagrapi when Instagram sends a code by e-mail or SMS.
        Waits up to 15 minutes for the operator to drop it in challenge_code."""
        try:
            self.code_file.unlink()
        except FileNotFoundError:
            pass
        log(
            f"Instagram sent a verification code ({choice}) for @{username}. Within 15 minutes, run on the host: "
            f"docker exec -u node claude-bot sh -c 'echo CODE > {self.code_file}'"
        )
        self.status = f"waiting for the verification code Instagram sent ({choice}): see worker.log"
        deadline = time.time() + 15 * 60
        while time.time() < deadline:
            try:
                code = self.code_file.read_text().strip()
                if code:
                    self.code_file.unlink(missing_ok=True)
                    log("verification code received")
                    return code
            except FileNotFoundError:
                pass
            time.sleep(3)
        return ""

    def _new_client(self):
        from instagrapi import Client

        _patch_video_thumbnails()

        cl = Client()
        # Look like the same French phone every time: one device for the
        # account's whole life (device.json), French locale, the container's
        # time zone. A new random US device at each login is what makes
        # Instagram end sessions and refuse logins.
        cl.set_locale(self.cfg.get("locale") or "fr_FR")
        cl.set_country(self.cfg.get("country") or "FR")
        cl.set_country_code(int(self.cfg.get("countryCode") or 33))
        offset = int(datetime.now().astimezone().utcoffset().total_seconds())
        try:
            cl.set_timezone_offset(offset, os.environ.get("TZ") or None)
        except Exception:
            cl.set_timezone_offset(offset)
        self._apply_device(cl)
        cl.delay_range = [1, 3]
        cl.challenge_code_handler = self._challenge_code
        cl.change_password_handler = lambda username: None
        proxy = self.secrets.get("INSTAGRAM_PROXY")
        if proxy:
            cl.set_proxy(proxy)
        return cl

    APP_FIELDS = ("app_version", "version_code", "bloks_versioning_id")

    def _apply_device(self, cl):
        """The phone model and ids from device.json (created once, from the
        saved session's device if there is one); the app version stays the
        library's current one."""
        dev_file = self.data_dir / "device.json"
        dev = None
        try:
            dev = json.loads(dev_file.read_text())
        except FileNotFoundError:
            try:
                old = json.loads(self.session_file.read_text())
                if old.get("device_settings") and old.get("uuids"):
                    dev = {"device_settings": old["device_settings"], "uuids": old["uuids"]}
            except Exception:
                pass
        except Exception:
            pass
        if dev:
            hw = {k: v for k, v in (dev.get("device_settings") or {}).items() if k not in self.APP_FIELDS}
            cl.set_device(hw)
            cl.set_uuids(dev.get("uuids") or {})
        else:
            dev = {
                "device_settings": {k: v for k, v in cl.device_settings.items() if k not in self.APP_FIELDS},
                "uuids": cl.get_settings()["uuids"],
            }
        if not dev_file.exists():
            dev_file.write_text(json.dumps(dev))
            os.chmod(dev_file, 0o600)

    def _save_session(self):
        tmp = self.session_file.with_suffix(".tmp")
        self.cl.dump_settings(tmp)
        os.chmod(tmp, 0o600)
        tmp.replace(self.session_file)

    def login(self):
        from instagrapi.exceptions import LoginRequired

        user = self.secrets.get("INSTAGRAM_USERNAME", "")
        password = self.secrets.get("INSTAGRAM_PASSWORD", "")
        sessionid = self.secrets.get("INSTAGRAM_SESSIONID", "")
        sid_hash = hashlib.sha256(sessionid.encode()).hexdigest()[:16] if sessionid else ""
        if sessionid and sid_hash == self.dead_sessionid:
            log("INSTAGRAM_SESSIONID was already rejected by Instagram: skipping it until it changes in .env")
            sessionid = ""
        totp = self.secrets.get("INSTAGRAM_TOTP_SECRET", "").replace(" ", "").upper()
        cl = self._new_client()
        self.cl = cl
        code = lambda: cl.totp_generate_code(totp) if totp else ""

        def fresh():
            nonlocal cl
            cl = self._new_client()
            self.cl = cl
            # The password first: it gives an app session, which lasts. A
            # browser sessionid used from here gets ended by Instagram after
            # a while (another device, another IP): it is the fallback.
            if password:
                try:
                    password_login()
                    return
                except Exception as e:
                    if not sessionid:
                        raise
                    log(f"password login failed ({type(e).__name__}: {e}), trying INSTAGRAM_SESSIONID")
                    cl = self._new_client()
                    self.cl = cl
            if sessionid:
                try:
                    cl.login_by_sessionid(sessionid)
                    log("logged in with INSTAGRAM_SESSIONID")
                    return
                except Exception as e:
                    self.dead_sessionid = sid_hash
                    self._save_login_state()
                    log(
                        f"INSTAGRAM_SESSIONID rejected ({type(e).__name__}): Instagram ended this session. Log in to "
                        "instagram.com in a browser, confirm any security check, copy the new sessionid cookie into "
                        ".env and run docker compose up -d"
                    )
                    raise
            raise RuntimeError("no INSTAGRAM_PASSWORD or INSTAGRAM_SESSIONID to log in with")

        def password_login():
            try:
                cl.login(user, password, verification_code=code())
            except Exception as e:
                # Why the first (CAA) login attempt gave no session: only the
                # action markers and the reason, never the raw response.
                actions = getattr(e, "caa_actions", None)
                initial = getattr(e, "caa_initial_outcome", None)
                reason = initial.get("reason") if isinstance(initial, dict) else None
                if not actions and isinstance(initial, dict):
                    try:
                        actions = cl._caa_result_action_markers(initial)
                    except Exception:
                        pass
                if actions or reason:
                    log(f"login details: actions={actions} reason={reason}")
                # What the login screens said (known phrases only, never the
                # raw response): often the real reason behind needs_upgrade.
                try:
                    screens = cl._bloks_all_text(initial) if isinstance(initial, dict) else ""
                    said = [p for p in LOGIN_PHRASES if p.lower() in screens.lower()]
                    if said:
                        log(f"login screens said: {said}")
                except Exception:
                    pass
                raise
            log("logged in with username and password")

        if self.session_file.exists():
            cl.load_settings(self.session_file)
            try:
                cl.account_info()
                log("logged in with the saved session")
            except LoginRequired:
                log("saved session rejected, logging in again with the same device")
                fresh()
        else:
            fresh()

        account = cl.account_info()
        self._save_session()
        self.me = (str(cl.user_id), (account.username or cl.username or user).lower())
        self.status = "connected"
        self.login_failures = 0
        self.next_login = 0.0
        self._save_login_state()
        self.next_poll = 0.0
        # instagrapi sleeps before every request (request_timeout 1 s, plus
        # delay_range): fine for the login, but it added ~3 s per request to
        # every answer. The app does not wait, so neither do we from now on.
        cl.request_timeout = 0
        cl.delay_range = None
        log(f"connected as @{self.me[1]} ({self.me[0]})")
        # The conversations and their IDs, for INSTAGRAM_THREADS.
        seen = 0
        try:
            for t in self.inbox().get("threads", []):
                seen += 1
                names = ", ".join("@" + u.get("username", "?") for u in t.get("users") or [])
                kind = "group" if t.get("is_group") else "DM"
                flag = "allowed" if self.thread_allowed(t) else "not allowed"
                log(f"thread {t.get('thread_id')} | {kind} | {safe_line(t.get('thread_title') or names, 80)} | {flag}")
        except Exception as e:
            log(f"cannot list the conversations: {type(e).__name__}: {e}")
        # Message requests (people the account does not follow, group invites
        # from them): not in the inbox, and the bot never accepts them itself.
        try:
            pending = self.cl.private_request(
                "direct_v2/pending_inbox/",
                params={"visual_message_return_type": "unseen", "persistentBadging": "true", "is_prefetching": "false"},
            )
            for t in (pending.get("inbox") or {}).get("threads", []):
                seen += 1
                names = ", ".join("@" + u.get("username", "?") for u in t.get("users") or [])
                kind = "group" if t.get("is_group") else "DM"
                log(
                    f"message request {t.get('thread_id')} | {kind} | {safe_line(t.get('thread_title') or names, 80)}"
                    " | accept it in the Instagram app (Messages > Requests) so the bot can see it"
                )
        except Exception as e:
            log(f"cannot list the message requests: {type(e).__name__}: {e}")
        if not seen:
            log(
                "no conversation visible to the API: send the account a message first, and check in the app "
                "that the chat is not end-to-end encrypted (the private API cannot read encrypted chats)"
            )

    def ensure_login(self):
        if self.me:
            return True
        if time.time() < self.next_login:
            return False
        try:
            log("logging in to Instagram...")
            self.login()
            return True
        except Exception as e:
            self.cl = None
            self.login_failures += 1
            # 5, 10, 20... min, up to 6 h: repeated failed logins are what
            # gets an account locked.
            wait = min(6 * 60 * 60, 5 * 60 * 2 ** (self.login_failures - 1))
            self.next_login = time.time() + wait
            self._save_login_state()
            self.status = f"login failed: {type(e).__name__}: {e}"[:400]
            log(f"{self.status} (next try in {wait // 60} min)")
            return False

    def _save_login_state(self):
        try:
            self.login_state_file.write_text(json.dumps({
                "creds": self.creds_hash, "failures": self.login_failures, "next_login": self.next_login,
                "dead_sessionid": self.dead_sessionid,
            }))
        except Exception:
            pass

    def logged_out(self, why):
        log(f"logged out: {why}")
        self.rt_drop("logged out", retry_in=0)
        self.me = None
        self.status = f"logged out ({why}), reconnecting"
        self.next_login = time.time() + 30

    # -- gate --------------------------------------------------------------

    def thread_allowed(self, thread):
        tid = str(thread.get("thread_id"))
        if thread.get("is_group"):
            return self.all_threads or tid in self.threads
        if tid in self.threads:
            return True
        users = thread.get("users") or []
        return any(
            str(u.get("username", "")).lower() in self.allowed_users or str(u.get("pk")) in self.allowed_users
            for u in users
        )

    def addressed_to_me(self, thread, item):
        if not thread.get("is_group"):
            return True
        text = item.get("text") or (item.get("link") or {}).get("text") or ""
        if re.search(rf"@{re.escape(self.me[1])}\b", text, re.I):
            return True
        replied = item.get("replied_to_message") or {}
        return str(replied.get("user_id", "")) == self.me[0]

    # -- inbox polling -----------------------------------------------------

    def _remember(self, thread):
        tid = str(thread.get("thread_id"))
        info = {k: v for k, v in thread.items() if k != "items"}
        self.thread_info[tid] = info
        store = self.items.setdefault(tid, {})
        for item in thread.get("items") or []:
            if item.get("item_id"):
                store[str(item["item_id"])] = item
        if len(store) > 200:
            for k in sorted(store, key=lambda k: int(store[k].get("timestamp", 0)))[: len(store) - 200]:
                del store[k]
        return tid

    def _users(self, thread):
        return {str(u.get("pk")): u for u in thread.get("users") or []}

    def inbox(self, limit=20, cursor=None):
        params = {
            "visual_message_return_type": "unseen",
            "thread_message_limit": "20",
            "persistentBadging": "true",
            "limit": str(limit),
            "is_prefetching": "false",
            "fetch_reason": "page_scroll" if cursor else "initial_snapshot",
        }
        if cursor:
            params.update({"cursor": cursor, "direction": "older"})
        result = self.cl.private_request("direct_v2/inbox/", params=params)
        if not cursor and result.get("seq_id") is not None and result.get("snapshot_at_ms") is not None:
            self.inbox_state = {"seq_id": result["seq_id"], "snapshot_at_ms": result["snapshot_at_ms"]}
        return result.get("inbox", {})

    def poll(self):
        from instagrapi.exceptions import (
            ChallengeRequired,
            FeedbackRequired,
            LoginRequired,
            PleaseWaitFewMinutes,
            RateLimitError,
        )

        try:
            threads = self.inbox().get("threads", [])
            self.backoff = 1
        except (LoginRequired, ChallengeRequired) as e:
            self.logged_out(type(e).__name__)
            return
        except (PleaseWaitFewMinutes, RateLimitError, FeedbackRequired) as e:
            self.backoff = min(self.backoff * 2, 20)
            log(f"rate limited ({type(e).__name__}), polling every {self.poll_s * self.backoff} s for now")
            return
        except Exception as e:
            self.backoff = min(self.backoff * 2, 20)
            log(f"poll failed: {type(e).__name__}: {e}")
            return

        for thread in threads:
            tid = self._remember(thread)
            self.process_items(tid, thread, thread.get("items") or [])

    def process_items(self, tid, thread, items):
        """Gates the items not handled yet (newer than last_seen) and delivers
        those for the bot. Shared by inbox reads and realtime pushes, so a
        message is never delivered twice."""
        floor = max(self.started_us, now_us() - MAX_AGE_US)
        seen = max(self.last_seen.get(tid, 0), floor)
        new = [i for i in items if i.get("item_id") and int(i.get("timestamp", 0) or 0) > seen]
        if not new:
            return
        self.last_seen[tid] = max(int(i["timestamp"]) for i in new)
        if not self.thread_allowed(thread):
            return
        users = self._users(thread)
        delivered = None
        for item in sorted(new, key=lambda i: int(i["timestamp"])):
            if str(item.get("user_id")) == self.me[0] or item.get("is_sent_by_viewer"):
                continue
            if not self.addressed_to_me(thread, item):
                if not self.require_mention and item_text(item, users) is not None:
                    buf = self.ambient.setdefault(tid, {"items": [], "first": time.time()})
                    buf["items"].append(item)
                    buf["last"] = time.time()
                    if len(buf["items"]) >= AMBIENT_MAX:
                        self.flush_ambient(tid)
                continue
            self.flush_ambient(tid)  # what was said just before, first
            if self.deliver(thread, item, users):
                delivered = item
        if delivered:
            self.last_activity = time.time()
            try:
                self.cl.direct_message_seen(int(tid), str(delivered["item_id"]))
            except Exception:
                pass

    def ambient_due(self):
        """When the next ambient batch is due (inf when none is waiting)."""
        due = float("inf")
        for buf in self.ambient.values():
            due = min(due, buf["last"] + AMBIENT_QUIET_S, buf["first"] + AMBIENT_MAX_WAIT_S)
        return due

    def flush_due_ambient(self):
        now = time.time()
        for tid, buf in list(self.ambient.items()):
            if now >= buf["last"] + AMBIENT_QUIET_S or now >= buf["first"] + AMBIENT_MAX_WAIT_S:
                self.flush_ambient(tid)

    def flush_ambient(self, tid):
        """Sends the waiting group messages of a thread as one optional event."""
        buf = self.ambient.pop(tid, None)
        if not buf or not buf["items"]:
            return
        thread = self.thread_info.get(tid, {})
        users = self._users(thread)
        lines = []
        cms = self.community_managers()
        roles = set()
        for item in buf["items"]:
            uid = str(item.get("user_id"))
            who = users.get(uid, {}).get("username") or uid
            role = ""
            if str(who).lower() in self.operators or uid in self.operators:
                role, _ = " (operator)", roles.add("operator")
            elif str(who).lower() in cms:
                role, _ = " (community manager)", roles.add("community_manager")
            when = datetime.fromtimestamp(int(item["timestamp"]) / 1e6).strftime("%H:%M")
            text = (item_text(item, users) or "").replace("\n", " / ")
            atts = item_attachments(item) or ([("", "video")] if share_code(item) else [])
            extra = f" [+{len(atts)} file(s): download_attachment]" if atts else ""
            replied = item.get("replied_to_message")
            to = ""
            if isinstance(replied, dict):
                ruid = str(replied.get("user_id", ""))
                to = " (replying to " + ("you" if ruid == self.me[0] else "@" + (users.get(ruid, {}).get("username") or ruid)) + ")"
            lines.append(f"[{when}] @{who}{role}{to}: {text[:600]}{extra}  (id: {item['item_id']})")
        last = buf["items"][-1]
        meta = {
            "chat_id": tid,
            "message_id": str(last.get("item_id")),
            "user": safe_line(users.get(str(last.get("user_id")), {}).get("username") or str(last.get("user_id")), 64),
            "ts": iso(last["timestamp"]),
            "is_group": "true",
            "optional": "true",
            "batch": str(len(lines)),
        }
        # Someone with a role wrote in this batch: their lines say "(operator)"
        # or "(community manager)" after the name.
        if "operator" in roles:
            meta["operator"] = "true"
        if "community_manager" in roles:
            meta["community_manager"] = "true"
        if thread.get("thread_title"):
            meta["thread"] = safe_line(thread["thread_title"], 100)
        send({"event": "message", "content": "\n".join(lines), "meta": meta})

    def deliver(self, thread, item, users):
        content = item_text(item, users)
        if content is None:
            return False
        uid = str(item.get("user_id"))
        u = users.get(uid, {})
        meta = {
            "chat_id": str(thread.get("thread_id")),
            "message_id": str(item.get("item_id")),
            "user": safe_line(u.get("username") or uid, 64),
            "user_id": uid,
            "ts": iso(item["timestamp"]),
            "is_group": "true" if thread.get("is_group") else "false",
        }
        if u.get("full_name"):
            meta["user_display"] = safe_line(u["full_name"], 64)
        if thread.get("thread_title"):
            meta["thread"] = safe_line(thread["thread_title"], 100)
        if str(u.get("username", "")).lower() in self.operators or uid in self.operators:
            meta["operator"] = "true"
        if str(u.get("username", "")).lower() in self.community_managers():
            meta["community_manager"] = "true"
        replied = item.get("replied_to_message")
        if isinstance(replied, dict):
            meta["reply_to_id"] = str(replied.get("item_id", ""))
            ruid = str(replied.get("user_id", ""))
            meta["reply_to_user"] = "me" if ruid == self.me[0] else safe_line(users.get(ruid, {}).get("username") or ruid, 64)
            rtext = item_text(replied, users)
            if rtext:
                meta["reply_to_text"] = safe_line(rtext, 500)
        tid = meta["chat_id"]
        atts = self.attachments(item)
        if atts:
            meta["attachment_count"] = str(len(atts))
            meta["attachments"] = "; ".join(f"{i + 1}.{ext}" for i, (_, ext) in enumerate(atts))
        info = self.shares.get(share_code(item) or "")
        if info:
            meta["share"] = safe_line(f"@{info['author']}, {info['duration']} s, caption (often unrelated to the video): {info['caption']}", 500)
        if item.get("item_type") not in ("text", None):
            meta["item_type"] = safe_line(item["item_type"], 40)

        # Files are downloaded before Claude hears of the message, so it can
        # look at them at once: this message's own, else those of the message
        # it replies to, else those of the latest media shared in the thread
        # in the last 30 minutes ("@bot look at this" after a reel).
        deadline = time.time() + 45
        prune_inbox()
        if atts:
            self._attach(meta, "files", item, deadline)
        elif isinstance(replied, dict):
            full = self.items.get(tid, {}).get(str(replied.get("item_id")), replied)
            self._attach(meta, "reply_to_files", full, deadline)
        else:
            prev = self._recent_media(tid, item)
            if prev is not None:
                puid = str(prev.get("user_id"))
                meta["shared_before_id"] = str(prev["item_id"])
                meta["shared_before"] = safe_line(
                    f"@{users.get(puid, {}).get('username') or puid}: {item_text(prev, users)}", 500
                )
                self._attach(meta, "shared_before_files", prev, deadline)
                pinfo = self.shares.get(share_code(prev) or "")
                if pinfo:
                    meta["shared_before_share"] = safe_line(
                        f"@{pinfo['author']}, {pinfo['duration']} s, caption (often unrelated to the video): {pinfo['caption']}", 500
                    )
        send({"event": "message", "content": content or "(empty)", "meta": meta})
        return True

    # -- media ---------------------------------------------------------------

    def resolve_share(self, code):
        """Video/photo URLs of a shared post or reel, from its media info.
        Recent shares (XMA) carry only a preview picture."""
        if code in self.shares:
            return self.shares[code]
        pk = self.cl.media_pk_from_code(code)
        raw = self.cl.private_request(f"media/{pk}/info/")["items"][0]
        info = {
            "pk": str(raw.get("pk") or pk),
            "owner_pk": str((raw.get("user") or {}).get("pk") or ""),
            "likes": raw.get("like_count"),
            "views": raw.get("play_count") or raw.get("view_count"),
            "comment_count": raw.get("comment_count"),
            "urls": _media_urls(raw),
            "author": (raw.get("user") or {}).get("username") or "?",
            "caption": ((raw.get("caption") or {}).get("text") or "").strip()[:400],
            "duration": round(raw.get("video_duration") or 0),
        }
        self.shares[code] = info
        if len(self.shares) > 200:
            self.shares.pop(next(iter(self.shares)))
        return info

    def attachments(self, item):
        """[(url, ext)] of an item, with the real video of a shared reel."""
        base = item_attachments(item)
        code = share_code(item)
        if code and not any(ext == "mp4" for _, ext in base):
            try:
                urls = self.resolve_share(code)["urls"]
                if urls:
                    return urls
            except Exception as e:
                log(f"cannot resolve shared media {code}: {type(e).__name__}: {e}")
        return base

    def download(self, item, deadline=None):
        """Downloads an item's files to the inbox; returns their paths."""
        return self.fetch_files(self.attachments(item), str(item["item_id"]), deadline)

    def fetch_files(self, urls, stem, deadline=None):
        """Downloads [(url, ext)] to the inbox as <stem>_<n>.<ext>."""
        import requests

        INBOX_DIR.mkdir(parents=True, exist_ok=True)
        proxies = self.cl.private.proxies if self.cl else None
        paths = []
        for n, (url, ext) in enumerate(urls, 1):
            dest = INBOX_DIR / f"{stem}_{n}.{ext}"
            if not dest.exists():
                timeout = 60 if deadline is None else max(5, deadline - time.time())
                part = dest.with_suffix(".part")
                with requests.get(url, stream=True, timeout=timeout, proxies=proxies, headers={"User-Agent": "Mozilla/5.0"}) as r:
                    r.raise_for_status()
                    size = 0
                    with open(part, "wb") as f:
                        for block in r.iter_content(65536):
                            size += len(block)
                            if size > MAX_DOWNLOAD:
                                f.close()
                                part.unlink(missing_ok=True)
                                raise ValueError("file larger than 50 MB")
                            f.write(block)
                part.replace(dest)
            paths.append(str(dest))
            if deadline is not None and time.time() > deadline:
                break
        return paths

    def _attach(self, meta, key, item, deadline):
        try:
            paths = self.download(item, deadline)
            if paths:
                meta[key] = "; ".join(paths)
        except Exception as e:
            log(f"auto-download of {item.get('item_id')} failed: {type(e).__name__}: {e}")

    def _recent_media(self, tid, item):
        ts = int(item["timestamp"])
        best = None
        for other in self.items.get(tid, {}).values():
            ots = int(other.get("timestamp", 0))
            if not (ts - RECENT_MEDIA_US <= ots < ts) or str(other.get("user_id")) == self.me[0]:
                continue
            if not (share_code(other) or item_attachments(other)):
                continue
            if best is None or ots > int(best["timestamp"]):
                best = other
        return best

    # -- tools -------------------------------------------------------------

    def _thread(self, chat_id):
        tid = str(chat_id or "").strip()
        if not re.fullmatch(r"\d{5,45}", tid):
            raise ValueError("chat_id must be an Instagram thread id (digits)")
        thread = self.thread_info.get(tid)
        if thread is None:
            raw = self.cl.private_request(f"direct_v2/threads/{tid}/", params={"limit": "20"})["thread"]
            self._remember(raw)
            thread = self.thread_info[tid]
        if not self.thread_allowed(thread):
            raise PermissionError("this thread is not allowed (INSTAGRAM_THREADS / INSTAGRAM_ALLOWED_USERS)")
        return tid, thread

    def _item(self, tid, item_id):
        item_id = str(item_id or "").strip()
        item = self.items.get(tid, {}).get(item_id)
        if item is None:
            raw = self.cl.private_request(f"direct_v2/threads/{tid}/", params={"limit": "20"})["thread"]
            self._remember(raw)
            item = self.items.get(tid, {}).get(item_id)
        if item is None:
            raise LookupError(f"message {item_id} not found in the recent messages of this thread")
        return item

    def op_reply(self, a):
        tid, _ = self._thread(a.get("chat_id"))
        text = str(a.get("text") or "")
        files = a.get("files") or []
        if not text.strip() and not files:
            raise ValueError("text or files is required")
        words = len(text.split())
        if self.max_words and words > self.max_words:
            raise ValueError(
                f"not sent: {words} words, the limit on Instagram is {self.max_words}. "
                "Rewrite it in one short line under that limit and send it again."
            )
        reply_to = None
        if a.get("reply_to"):
            item = self._item(tid, a["reply_to"])
            reply_to = SimpleNamespace(id=str(item["item_id"]), client_context=item.get("client_context") or "")
        sent = 0
        for i, chunk in enumerate(chunks(text, TEXT_LIMIT)):
            self._send_text(chunk, tid, reply_to if i == 0 else None)
            sent += 1
        for f in files:
            self._send_file(str(f), tid)
            sent += 1
        self.last_activity = time.time()
        return f"sent {sent} message(s)"

    def _send_text(self, text, tid, reply_to):
        from pydantic import ValidationError

        try:
            self.cl.direct_send(text, thread_ids=[int(tid)], reply_to_message=reply_to)
        except (ValidationError, KeyError):
            pass  # sent; only parsing Instagram's answer failed

    def _send_file(self, path, tid):
        from pydantic import ValidationError

        p = Path(path)
        if not p.is_file():
            raise FileNotFoundError(f"no such file: {path}")
        ext = p.suffix.lower()
        try:
            if ext in (".jpg", ".jpeg", ".png", ".webp"):
                self.cl.direct_send_photo(p, thread_ids=[int(tid)])
            elif ext in (".mp4", ".mov"):
                self.cl.direct_send_video(p, thread_ids=[int(tid)])
            elif ext == ".m4a":
                self.cl.direct_send_voice(p, thread_ids=[int(tid)])
            else:
                raise ValueError(
                    f"{p.name}: Instagram DMs only take photos (.jpg .png .webp), videos (.mp4 .mov) and voice "
                    "messages (.m4a, AAC). Convert it first (ffmpeg, Pillow), or send a link."
                )
        except (ValidationError, KeyError):
            pass

    def op_send_dm(self, a):
        """Open (or reuse) a DM with someone by username and send a first message."""
        u = self._user(a.get("username"))
        pk = str(u.get("pk") or u.get("id") or "")
        if not pk or pk == str(self.me[0]):
            raise ValueError("cannot DM that account (yourself or unknown)")
        text = str(a.get("text") or "")
        files = a.get("files") or []
        if not text.strip() and not files:
            raise ValueError("text or files is required")
        if len(files) > DM_MAX_FILES:
            raise ValueError(f"at most {DM_MAX_FILES} files")
        words = len(text.split())
        if self.max_words and words > self.max_words:
            raise ValueError(
                f"not sent: {words} words, the limit on Instagram is {self.max_words}. "
                "Rewrite it in one short line under that limit and send it again."
            )
        now = time.time()
        self.dm_sent = [(k, t) for k, t in self.dm_sent if now - t < 3600]
        if len(self.dm_sent) >= DM_GLOBAL_MAX:
            raise RuntimeError(f"rate limit: {DM_GLOBAL_MAX} DMs per hour in total")
        if sum(1 for k, _ in self.dm_sent if k == pk) >= DM_PER_USER_MAX:
            raise RuntimeError(f"rate limit: {DM_PER_USER_MAX} DMs per hour to the same person")
        from pydantic import ValidationError

        for f in files:  # check them all before sending anything
            if not Path(str(f)).is_file():
                raise FileNotFoundError(f"no such file: {f}")
        tid = None
        if text.strip():
            try:
                msg = self.cl.direct_send(text, user_ids=[int(pk)])
                tid = str(getattr(msg, "thread_id", "") or "") or None
            except (ValidationError, KeyError):
                pass  # sent; only parsing Instagram's answer failed
        for f in files:
            if tid is None:
                tid = self._dm_thread(pk)
            self._send_file(str(f), tid)
        self.dm_sent.append((pk, now))
        self.last_activity = time.time()
        uname = u.get("username") or a.get("username")
        who = str(uname).lower()
        listened = who in self.allowed_users or pk in self.allowed_users
        tail = (
            "Their answers in that DM reach you."
            if listened
            else "They are not in INSTAGRAM_ALLOWED_USERS: their answers will not reach you."
        )
        return f"sent to @{uname}" + (f" (thread {tid})" if tid else "") + f". {tail}"

    def _dm_thread(self, pk):
        """Thread id of the 1-to-1 DM with this user (it exists once a message went out)."""
        t = self.cl.direct_thread_by_participants([int(pk)])
        tid = str((t or {}).get("thread", {}).get("thread_id") or "")
        if not tid:
            raise RuntimeError("could not find the DM thread after sending")
        return tid

    def op_react(self, a):
        tid, _ = self._thread(a.get("chat_id"))
        item = self._item(tid, a.get("message_id"))
        emoji = str(a.get("emoji") or "❤️")
        self.cl.direct_send_reaction(int(tid), str(item["item_id"]), emoji, client_context=item.get("client_context") or None)
        return "reacted"

    def op_delete_message(self, a):
        tid, _ = self._thread(a.get("chat_id"))
        item = self._item(tid, a.get("message_id"))
        if str(item.get("user_id")) != self.me[0]:
            raise PermissionError("you can only delete your own messages")
        self.cl.direct_message_delete(int(tid), str(item["item_id"]))
        self.items.get(tid, {}).pop(str(item["item_id"]), None)
        return "deleted"

    def op_fetch_messages(self, a):
        tid, _ = self._thread(a.get("chat_id"))
        limit = max(1, min(int(a.get("limit") or 20), 50))
        params = {"visual_message_return_type": "unseen", "direction": "older", "limit": str(limit)}
        if a.get("before"):
            params["cursor"] = str(a["before"])
        raw = self.cl.private_request(f"direct_v2/threads/{tid}/", params=params)["thread"]
        self._remember(raw)
        users = self._users(raw)
        lines = []
        for item in sorted(raw.get("items") or [], key=lambda i: int(i.get("timestamp", 0))):
            text = item_text(item, users)
            if text is None:
                continue
            uid = str(item.get("user_id"))
            who = "me" if uid == self.me[0] else "@" + (users.get(uid, {}).get("username") or uid)
            when = datetime.fromtimestamp(int(item["timestamp"]) / 1e6).strftime("%Y-%m-%d %H:%M")
            atts = item_attachments(item)
            extra = f", +{len(atts)} att" if atts else ""
            lines.append(f"[{when}] {who}: {text.replace(chr(10), ' / ')}  (id: {item['item_id']}{extra})")
        cursor = raw.get("oldest_cursor") if raw.get("has_older") else None
        title = raw.get("thread_title") or ", ".join("@" + u.get("username", "?") for u in raw.get("users") or [])
        head = f"Thread {tid} ({title}), oldest first:"
        tail = f"\nOlder messages: fetch_messages with before={cursor}" if cursor else "\n(start of the conversation)"
        return head + "\n" + ("\n".join(lines) or "(no messages)") + tail

    def op_download_attachment(self, a):
        tid, _ = self._thread(a.get("chat_id"))
        item = self._item(tid, a.get("message_id"))
        paths = self.download(item)
        if not paths:
            raise LookupError("this message has no downloadable file (view-once media cannot be fetched again)")
        return "Downloaded:\n" + "\n".join(paths)

    def op_reel_comments(self, a):
        """Top comments of a reel or post: the one shared in a message
        (chat_id + message_id), or any public one by url."""
        code = None
        if a.get("url"):
            m = SHARE_URL_RE.search(str(a["url"]))
            if not m:
                raise ValueError("url must be an instagram.com/reel/..., /p/... or /tv/... link")
            code = m.group(1)
        else:
            tid, _ = self._thread(a.get("chat_id"))
            item = self._item(tid, a.get("message_id"))
            code = share_code(item)
            if not code:
                raise LookupError("this message shares no reel or post: pass its url instead")
        info = self.resolve_share(code)
        limit = max(1, min(int(a.get("limit") or 30), 100))
        media_id = f"{info['pk']}_{info['owner_pk']}" if info.get("owner_pk") else info["pk"]
        comments, params = [], {"can_support_threading": "true", "permalink_enabled": "false"}
        for _ in range(4):  # at most 4 pages
            res = self.cl.private_request(f"media/{media_id}/comments/", params=params)
            comments += res.get("comments") or []
            nxt = res.get("next_max_id") if res.get("has_more_comments") else None
            if not nxt or len(comments) >= limit:
                break
            params = {**params, "max_id": nxt}
        seen, rows = set(), []
        for c in sorted(comments, key=lambda c: -(c.get("comment_like_count") or 0)):
            if c.get("pk") in seen:
                continue
            seen.add(c.get("pk"))
            who = (c.get("user") or {}).get("username") or "?"
            likes = c.get("comment_like_count") or 0
            replies = c.get("child_comment_count") or 0
            text = re.sub(r"\s+", " ", c.get("text") or "").strip()
            rows.append(f"- @{who} (♥ {likes}{f', {replies} replies' if replies else ''}): {text[:300]}")
            if len(rows) >= limit:
                break
        stats = ", ".join(
            f"{v} {k}" for k, v in (("views", info.get("views")), ("likes", info.get("likes")), ("comments", info.get("comment_count")))
            if v is not None
        )
        head = f"https://www.instagram.com/reel/{code}/ by @{info['author']}" + (f" ({stats})" if stats else "")
        return head + ", most liked comments first:\n" + ("\n".join(rows) or "(no comments, or comments are turned off)")

    def op_list_threads(self, a):
        out = []
        cursor = None
        for _ in range(3):
            box = self.inbox(limit=20, cursor=cursor)
            for t in box.get("threads", []):
                self._remember(t)
                names = ", ".join("@" + u.get("username", "?") for u in t.get("users") or [])
                kind = "group" if t.get("is_group") else "DM"
                flag = "allowed" if self.thread_allowed(t) else "not allowed"
                title = t.get("thread_title") or names
                out.append(f"- {t.get('thread_id')} | {kind} | {safe_line(title, 80)} | {flag} | members: {safe_line(names, 300)}")
            cursor = box.get("oldest_cursor") if box.get("has_older") else None
            if not cursor:
                break
        head = f"Logged in as @{self.me[1]}. Threads (most recent first):"
        return head + "\n" + ("\n".join(out) or "(no conversations)")

    def community_managers(self):
        """Instagram usernames given the community manager role with the
        /community-manager Discord command (community-managers.json, next to
        this plugin's data dir). Read on every message: a change applies at
        once."""
        try:
            data = json.loads((self.data_dir.parent / "community-managers.json").read_text())
            return {str(u).lower().lstrip("@") for u in data.get("instagram", [])}
        except Exception:
            return set()

    def op_status(self, a):
        return self.status

    # -- other accounts, posts and reels -------------------------------------

    def _user(self, username):
        """Raw user info by username (counts, bio, privacy)."""
        name = str(username or "").strip().lstrip("@").lower()
        m = re.search(r"instagram\.com/([A-Za-z0-9_.]+)", name)
        if m:
            name = m.group(1)
        if not re.fullmatch(r"[a-z0-9_.]{1,30}", name):
            raise ValueError("username must be an Instagram username, like @someone")
        try:
            return self.cl.private_request(f"users/{name}/usernameinfo/")["user"]
        except Exception as e:
            if "not found" in str(e).lower() or "404" in str(e):
                raise ValueError(f"no Instagram account @{name}")
            raise

    @staticmethod
    def _media_row(m):
        """One line for a raw media object: date, kind, link, stats, caption."""
        if isinstance(m.get("media"), dict):  # clips/user/ wraps each item
            m = m["media"]
        kind = {1: "photo", 2: "video", 8: "carousel"}.get(m.get("media_type"), "post")
        if m.get("product_type") == "clips":
            kind = "reel"
        path = "reel" if kind == "reel" else "p"
        when = datetime.fromtimestamp(int(m.get("taken_at") or 0)).strftime("%Y-%m-%d")
        author = (m.get("user") or {}).get("username") or "?"
        stats = []
        views = m.get("play_count") or m.get("view_count")
        if views:
            stats.append(f"{views} views")
        stats.append(f"♥ {m.get('like_count', '?')}")
        stats.append(f"{m.get('comment_count', 0)} comments")
        if m.get("video_duration"):
            stats.append(f"{round(m['video_duration'])} s")
        cap = ((m.get("caption") or {}).get("text") or "").replace("\n", " / ")
        return (
            f"- {when} | {kind} | @{author} | https://www.instagram.com/{path}/{m.get('code')}/ | "
            f"{', '.join(stats)} | caption: {safe_line(cap, 100)}"
        )

    def op_user_profile(self, a):
        u = self._user(a.get("username"))
        lines = [
            f"@{u.get('username')}" + (" (verified)" if u.get("is_verified") else "") + f" — {u.get('full_name') or ''}",
            f"bio: {safe_line(u.get('biography') or '', 300)}",
            f"link: {u.get('external_url') or ''}",
            f"{u.get('follower_count', '?')} followers, {u.get('following_count', '?')} following, {u.get('media_count', '?')} posts",
            f"category: {u.get('category') or ''}" if u.get("category") else "",
            f"private account: {'yes' if u.get('is_private') else 'no'}",
            f"profile picture: {(u.get('hd_profile_pic_url_info') or {}).get('url') or u.get('profile_pic_url') or ''}",
        ]
        return "\n".join(l for l in lines if l) + "\nuser_posts lists their posts or reels."

    def op_user_posts(self, a):
        u = self._user(a.get("username"))
        limit = max(1, min(int(a.get("limit") or 12), 50))
        reels = str(a.get("kind") or "posts") == "reels"
        try:
            if reels:
                items = self.cl.private_request(
                    "clips/user/",
                    data={"target_user_id": str(u["pk"]), "max_id": "", "page_size": limit, "include_feed_video": "true"},
                ).get("items") or []
            else:
                items = self.cl.private_request(f"feed/user/{u['pk']}/", params={"count": limit}).get("items") or []
        except Exception as e:
            if u.get("is_private"):
                raise ValueError(f"@{u.get('username')} is a private account the bot does not follow")
            raise
        rows = [self._media_row(m) for m in items[:limit]]
        what = "reels" if reels else "posts"
        head = f"{what.capitalize()} of @{u.get('username')} (newest first):"
        if not rows and u.get("is_private"):
            return f"@{u.get('username')} is a private account: its {what} are hidden."
        return head + "\n" + ("\n".join(rows) or f"(no {what})") + "\nTo watch one: download_media with its link."

    def op_search_reels(self, a):
        query = str(a.get("query") or "").strip()
        if not query:
            raise ValueError("query is required")
        limit = max(1, min(int(a.get("limit") or 10), 30))
        found, seen = [], set()

        def walk(o):
            if isinstance(o, dict):
                if o.get("code") and o.get("media_type") and o.get("taken_at"):
                    if o["code"] not in seen:
                        seen.add(o["code"])
                        found.append(o)
                    return
                for v in o.values():
                    walk(v)
            elif isinstance(o, list):
                for v in o:
                    walk(v)

        if query.startswith("#"):
            tag = re.sub(r"[^\w]", "", query[1:])
            try:
                walk(self.cl.private_request(f"tags/{tag}/sections/", data={"tab": "clips", "page": 0, "surface": "grid", "_uuid": self.cl.uuid}))
            except Exception as e:
                log(f"hashtag reels {tag}: {type(e).__name__}: {e}")
        if not found:
            walk(self.cl.fbsearch_reels_v2(query.lstrip("#")))
        rows = [self._media_row(m) for m in found[:limit]]
        if not rows:
            return f'no reels found for "{query}"'
        return (
            f'Reels for "{query}" (Instagram\'s order):\n' + "\n".join(rows) +
            "\nTo watch one: download_media. To send one: share_media (Instagram) or its link (Discord)."
        )

    def op_download_media(self, a):
        url = str(a.get("url") or "")
        m = SHARE_URL_RE.search(url)
        code = m.group(1) if m else url if re.fullmatch(r"[A-Za-z0-9_-]{5,20}", url) else None
        if not code:
            raise ValueError("url must be an instagram.com/reel/..., /p/... or /tv/... link")
        info = self.resolve_share(code)
        paths = self.fetch_files(info["urls"], f"media_{code}", time.time() + 120)
        prune_inbox()
        stats = ", ".join(
            f"{v} {k}" for k, v in (("views", info.get("views")), ("likes", info.get("likes")), ("comments", info.get("comment_count")))
            if v is not None
        )
        dur = f", {info['duration']} s" if info.get("duration") else ""
        return (
            f"@{info['author']}{dur} ({stats}); caption (often unrelated to the video): {safe_line(info['caption'], 300)}\n"
            "files:\n" + "\n".join(paths) + "\nWatch a video with python3 /opt/bot/watch.py <path>; Read a photo."
        )

    def op_share_media(self, a):
        tid, _ = self._thread(a.get("chat_id"))
        url = str(a.get("url") or "")
        m = SHARE_URL_RE.search(url)
        code = m.group(1) if m else url if re.fullmatch(r"[A-Za-z0-9_-]{5,20}", url) else None
        if not code:
            raise ValueError("url must be an instagram.com/reel/..., /p/... or /tv/... link")
        info = self.resolve_share(code)
        video = any(ext == "mp4" for _, ext in info["urls"])
        media_id = f"{info['pk']}_{info['owner_pk']}" if info.get("owner_pk") else info["pk"]
        from pydantic import ValidationError

        try:
            self.cl.direct_media_share(media_id, thread_ids=[int(tid)], media_type="video" if video else "photo")
        except (ValidationError, KeyError):
            pass  # sent; only parsing the answer failed
        self.last_activity = time.time()
        return f"shared @{info['author']}'s {'reel' if video else 'post'} in {tid}"

    # -- follows ---------------------------------------------------------------
    # follow, answer_follow_request and remove_follower change the bot's
    # account: operators only (guard-account.py). Listing is open.

    def op_follow(self, a):
        u = self._user(a.get("username"))
        action = str(a.get("action") or "follow")
        if action not in ("follow", "unfollow"):
            raise ValueError("action must be follow or unfollow")
        if str(u["pk"]) == self.me[0]:
            raise ValueError("that is the bot's own account")
        if action == "follow":
            self.cl.user_follow(str(u["pk"]))
            note = " (private account: a follow request was sent)" if u.get("is_private") else ""
            log(f"followed @{u.get('username')}")
            return f"now following @{u.get('username')}{note}"
        self.cl.user_unfollow(str(u["pk"]))
        log(f"unfollowed @{u.get('username')}")
        return f"unfollowed @{u.get('username')}"

    def op_follow_requests(self, a):
        res = self.cl.private_request("friendships/pending/", params={"count": 100})
        users = res.get("users") or []
        rows = [f"- @{x.get('username')} — {safe_line(x.get('full_name') or '', 60)}" + (" (private)" if x.get("is_private") else "") for x in users]
        head = f"{len(rows)} pending follow request(s) to @{self.me[1]}:"
        return head + "\n" + ("\n".join(rows) or "(none)") + ("\nAnswer with answer_follow_request." if rows else "")

    def op_answer_follow_request(self, a):
        u = self._user(a.get("username"))
        accept = a.get("accept")
        if not isinstance(accept, bool):
            raise ValueError("accept must be true (approve) or false (decline)")
        if accept:
            ok = self.cl.user_follow_request_approve(str(u["pk"]))
        else:
            ok = self.cl.user_follow_request_decline(str(u["pk"]))
        if not ok:
            raise RuntimeError(f"Instagram refused it (no pending request from @{u.get('username')}?)")
        log(f"follow request of @{u.get('username')} {'approved' if accept else 'declined'}")
        return f"follow request of @{u.get('username')} {'approved' if accept else 'declined'}"

    def op_remove_follower(self, a):
        u = self._user(a.get("username"))
        self.cl.user_remove_follower(str(u["pk"]))
        log(f"removed follower @{u.get('username')}")
        return f"@{u.get('username')} no longer follows the bot"

    def op_list_follows(self, a):
        kind = str(a.get("kind") or "followers")
        if kind not in ("followers", "following"):
            raise ValueError("kind must be followers or following")
        limit = max(1, min(int(a.get("limit") or 50), 200))
        if a.get("username"):
            u = self._user(a.get("username"))
            pk, name = str(u["pk"]), u.get("username")
        else:
            pk, name = self.me
        users, max_id = [], None
        while len(users) < limit:
            params = {"count": min(100, limit), "search_surface": "follow_list_page"}
            if max_id:
                params["max_id"] = max_id
            res = self.cl.private_request(f"friendships/{pk}/{kind}/", params=params)
            users += res.get("users") or []
            max_id = res.get("next_max_id")
            if not max_id:
                break
        rows = [f"- @{x.get('username')} — {safe_line(x.get('full_name') or '', 60)}" for x in users[:limit]]
        label = "followers of" if kind == "followers" else "accounts followed by"
        return f"{len(rows)} {label} @{name}:\n" + ("\n".join(rows) or "(none, or the account is private)")

    # -- the bot's own account: posts, stories, profile --------------------
    # Only on an operator's request: the guard-account.py hook refuses these
    # tools when the turn has no message with operator="true".

    def _upload_paths(self, files, kinds=(".jpg", ".jpeg", ".png", ".webp", ".mp4", ".mov")):
        out = []
        for f in files:
            p = Path(str(f))
            if not p.is_absolute() or not p.is_file():
                raise FileNotFoundError(f"no such file: {f}")
            if p.suffix.lower() not in kinds:
                raise ValueError(f"{p.name}: use a photo (.jpg .png .webp) or a video (.mp4 .mov)")
            if p.stat().st_size > 250 * 1024 * 1024:
                raise ValueError(f"{p.name} is larger than 250 MB")
            out.append(p)
        return out

    def _as_jpeg(self, p):
        """Instagram's photo upload wants a JPEG: convert other formats
        (into the bot's state dir, next to nothing else)."""
        if p.suffix.lower() in (".jpg", ".jpeg"):
            return p
        from PIL import Image

        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        dest = UPLOAD_DIR / (p.stem + ".jpg")
        with Image.open(p) as im:
            im.convert("RGB").save(dest, quality=95)
        return dest

    @staticmethod
    def _is_video(p):
        return p.suffix.lower() in (".mp4", ".mov")

    def _media_id(self, ref):
        """A post or story given as a link, a shortcode, a pk or a full
        media id (pk_userid), turned into the media id of one of the bot's
        own posts."""
        ref = str(ref or "").strip()
        if re.fullmatch(r"\d+_\d+", ref):
            return ref
        if re.fullmatch(r"\d{6,}", ref):
            return f"{ref}_{self.me[0]}"
        m = SHARE_URL_RE.search(ref)
        code = m.group(1) if m else ref if re.fullmatch(r"[A-Za-z0-9_-]{5,20}", ref) else None
        story = re.search(r"instagram\.com/stories/[\w.]+/(\d+)", ref)
        if story:
            return f"{story.group(1)}_{self.me[0]}"
        if not code:
            raise ValueError("media must be a post or reel link, a shortcode, or an id from list_posts")
        return f"{self.cl.media_pk_from_code(code)}_{self.me[0]}"

    def op_post(self, a):
        files = self._upload_paths(a.get("files") or [])
        caption = str(a.get("caption") or "")
        if not files:
            raise ValueError("files is required: one photo or video, or 2 to 10 for a carousel")
        if len(files) > 10:
            raise ValueError("a carousel takes at most 10 photos or videos")
        if len(caption) > 2200:
            raise ValueError("caption is longer than 2200 characters")
        if len(files) == 1:
            p = files[0]
            media = self.cl.clip_upload(p, caption) if self._is_video(p) else self.cl.photo_upload(self._as_jpeg(p), caption)
            kind = "reel" if self._is_video(p) else "photo"
        else:
            media = self.cl.album_upload([p if self._is_video(p) else self._as_jpeg(p) for p in files], caption)
            kind = f"carousel of {len(files)}"
        path = "reel" if kind == "reel" else "p"
        log(f"posted a {kind}: {media.code}")
        return f"posted ({kind}): https://www.instagram.com/{path}/{media.code}/ (id {media.pk})"

    def op_post_story(self, a):
        files = self._upload_paths(a.get("files") or [])
        if len(files) != 1:
            raise ValueError("files must hold exactly one photo or video (a story is one image or up to 60 s of video)")
        p = files[0]
        caption = str(a.get("caption") or "")
        if self._is_video(p):
            story = self.cl.video_upload_to_story(p, caption)
        else:
            story = self.cl.photo_upload_to_story(self._as_jpeg(p), caption)
        log(f"posted a story: {story.pk}")
        return f"story posted: https://www.instagram.com/stories/{self.me[1]}/{story.pk}/ (id {story.pk}, visible 24 h)"

    def op_delete_post(self, a):
        media_id = self._media_id(a.get("media"))
        if not media_id.endswith("_" + self.me[0]):
            raise ValueError("that post is not one of yours")
        if not self.cl.media_delete(media_id):
            raise RuntimeError("Instagram refused to delete it")
        log(f"deleted media {media_id}")
        return f"deleted {media_id}"

    def op_edit_caption(self, a):
        media_id = self._media_id(a.get("media"))
        caption = str(a.get("caption") or "")
        if len(caption) > 2200:
            raise ValueError("caption is longer than 2200 characters")
        self.cl.media_edit(media_id, caption)
        return f"caption of {media_id} updated"

    def op_list_posts(self, a):
        limit = max(1, min(int(a.get("limit") or 12), 50))
        rows = []
        feed = self.cl.private_request(f"feed/user/{self.me[0]}/", params={"count": limit})
        for m in (feed.get("items") or [])[:limit]:
            kind = {1: "photo", 2: "video", 8: "carousel"}.get(m.get("media_type"), "post")
            if m.get("product_type") == "clips":
                kind = "reel"
            cap = ((m.get("caption") or {}).get("text") or "").replace("\n", " / ")
            when = datetime.fromtimestamp(int(m.get("taken_at", 0))).strftime("%Y-%m-%d %H:%M")
            path = "reel" if kind == "reel" else "p"
            rows.append(
                f"- {when} | {kind} | https://www.instagram.com/{path}/{m.get('code')}/ | id {m.get('id')} | "
                f"♥ {m.get('like_count', 0)}, {m.get('comment_count', 0)} comments | {safe_line(cap, 120)}"
            )
        stories = []
        try:
            reel = self.cl.private_request(f"feed/user/{self.me[0]}/story/").get("reel") or {}
            for it in reel.get("items") or []:
                when = datetime.fromtimestamp(int(it.get("taken_at", 0))).strftime("%Y-%m-%d %H:%M")
                kind = "video" if it.get("media_type") == 2 else "photo"
                stories.append(f"- {when} | {kind} | id {it.get('id')} | https://www.instagram.com/stories/{self.me[1]}/{it.get('pk')}/")
        except Exception:
            pass
        out = f"Posts of @{self.me[1]} (newest first):\n" + ("\n".join(rows) or "(no posts)")
        return out + "\nStories (last 24 h):\n" + ("\n".join(stories) or "(none)")

    def op_get_profile(self, a):
        u = self.cl.private_request("accounts/current_user/", params={"edit": "true"}).get("user") or {}
        info = {}
        try:
            info = self.cl.private_request(f"users/{self.me[0]}/info/").get("user") or {}
        except Exception:
            pass
        lines = [
            f"username: @{u.get('username')}",
            f"name: {u.get('full_name') or ''}",
            f"bio: {u.get('biography') or ''}",
            f"link: {u.get('external_url') or ''}",
            f"private account: {'yes' if u.get('is_private') else 'no'}",
            f"profile picture: {u.get('profile_pic_url') or ''}",
        ]
        if info:
            lines.append(f"{info.get('follower_count', '?')} followers, {info.get('following_count', '?')} following, {info.get('media_count', '?')} posts")
        return "\n".join(lines)

    def op_edit_profile(self, a):
        data = {}
        if "full_name" in a:
            data["full_name"] = str(a["full_name"])
            if len(data["full_name"]) > 30:
                raise ValueError("full_name is longer than 30 characters")
        if "biography" in a:
            data["biography"] = str(a["biography"])
            if len(data["biography"]) > 150:
                raise ValueError("biography is longer than 150 characters")
        if "external_url" in a:
            data["external_url"] = str(a["external_url"])
            if data["external_url"] and not re.match(r"https?://", data["external_url"]):
                raise ValueError("external_url must start with http:// or https://")
        if not data:
            raise ValueError("give full_name, biography and/or external_url")
        if set(data) == {"biography"}:
            # The bio alone has its own light endpoint. accounts/edit_profile
            # resends the e-mail and phone too, which Instagram treats as a
            # sensitive change: it ended a borrowed browser session at once.
            res = self.cl.private_request(
                "accounts/set_biography/",
                self.cl.with_default_data({"logged_in_uids": json.dumps([str(self.cl.user_id)]), "raw_text": data["biography"]}),
            )
            if res.get("status") != "ok":
                raise RuntimeError(f"Instagram refused the bio: {res.get('message') or res.get('status')}")
            log("profile edited: biography")
            return f"bio updated: {data['biography']!r}"
        self.cl.account_edit(**data)
        log(f"profile edited: {', '.join(data)}")
        return "profile updated: " + ", ".join(f"{k} = {v!r}" for k, v in data.items())

    def op_set_profile_picture(self, a):
        files = self._upload_paths(a.get("files") or [], kinds=(".jpg", ".jpeg", ".png", ".webp"))
        if len(files) != 1:
            raise ValueError("files must hold exactly one photo")
        self.cl.account_change_picture(self._as_jpeg(files[0]))
        log("profile picture changed")
        return "profile picture changed"

    OPS = {
        "reply": op_reply,
        "send_dm": op_send_dm,
        "react": op_react,
        "delete_message": op_delete_message,
        "fetch_messages": op_fetch_messages,
        "download_attachment": op_download_attachment,
        "list_threads": op_list_threads,
        "reel_comments": op_reel_comments,
        "user_profile": op_user_profile,
        "user_posts": op_user_posts,
        "search_reels": op_search_reels,
        "download_media": op_download_media,
        "share_media": op_share_media,
        "follow": op_follow,
        "follow_requests": op_follow_requests,
        "answer_follow_request": op_answer_follow_request,
        "remove_follower": op_remove_follower,
        "list_follows": op_list_follows,
        "post": op_post,
        "post_story": op_post_story,
        "delete_post": op_delete_post,
        "edit_caption": op_edit_caption,
        "list_posts": op_list_posts,
        "get_profile": op_get_profile,
        "edit_profile": op_edit_profile,
        "set_profile_picture": op_set_profile_picture,
    }

    def handle(self, line):
        try:
            req = json.loads(line)
        except ValueError:
            return
        rid = req.get("id")
        op = self.OPS.get(req.get("op"))
        if op is None:
            send({"id": rid, "ok": False, "error": f"unknown op {req.get('op')}"})
            return
        if not self.me:
            send({"id": rid, "ok": False, "error": f"Instagram is not connected: {self.status}"})
            return
        from instagrapi.exceptions import ChallengeRequired, LoginRequired

        try:
            send({"id": rid, "ok": True, "result": op(self, req.get("args") or {})})
        except (LoginRequired, ChallengeRequired) as e:
            self.logged_out(type(e).__name__)
            send({"id": rid, "ok": False, "error": "Instagram logged the bot out; it is reconnecting, try again later"})
        except Exception as e:
            log(f"{req.get('op')} failed: {type(e).__name__}: {e}")
            send({"id": rid, "ok": False, "error": f"{type(e).__name__}: {e}"[:1000]})

    # -- main loop ---------------------------------------------------------

    # -- realtime (MQTT) ---------------------------------------------------

    def rt_connect(self):
        rt = None
        try:
            from instagrapi.realtime import RealtimeClient

            if not self.inbox_state:
                self.inbox()
            if not self.inbox_state:
                raise RuntimeError("the inbox gave no seq_id to subscribe from")
            rt = RealtimeClient(self.cl)
            rt.on("message", self._rt_event)
            rt.connect()
            rt.transport.sock.settimeout(10)
            rt.iris_subscribe(**self.inbox_state)
            self.rt = rt
            self.rt_failures = 0
            self.rt_last_rx = self.rt_last_ping = time.time()
            log("realtime connected: new messages are pushed, inbox checked every "
                f"{SAFETY_POLL_S // 60} min as a safety net")
        except Exception as e:
            if rt is not None:
                try:
                    rt.disconnect()
                except Exception:
                    pass
            self.rt_failures += 1
            wait = min(30 * 60, 60 * 2 ** (self.rt_failures - 1))
            self.rt_next = time.time() + wait
            log(f"realtime unavailable ({type(e).__name__}: {e}), polling every {self.poll_s} s; retry in {wait // 60} min")

    def rt_drop(self, why, retry_in=30):
        if self.rt is None:
            return
        try:
            self.rt.disconnect()
        except Exception:
            pass
        self.rt = None
        self.rt_next = time.time() + retry_in
        self.next_poll = min(self.next_poll, time.time() + self.poll_s)
        log(f"realtime disconnected ({why}), polling every {self.poll_s} s until it is back")

    def _rt_event(self, payload):
        """A change in a Direct thread. A new message ("add" on .../items/...)
        carries the whole item: it is handled directly, with no inbox read.
        Reactions, "seen" and typing changes are ignored. Anything else that
        adds to a thread, or a message in a thread not known yet, triggers an
        inbox read."""
        msg = payload.get("message") if isinstance(payload, dict) else None
        if not isinstance(msg, dict):
            return
        path = str(msg.get("path") or "")
        if msg.get("op") != "add" or "/items/" not in path:
            return
        if msg.get("item_id") and msg.get("timestamp") and msg.get("thread_id"):
            self.rt_items.append(msg)
        else:
            self.wake_poll()

    def wake_poll(self):
        self.next_poll = min(self.next_poll, max(time.time() + WAKE_DEBOUNCE_S, self.last_poll + MIN_POLL_GAP_S))

    def process_rt_items(self):
        pushed, self.rt_items = self.rt_items, []
        for msg in pushed:
            tid = str(msg["thread_id"])
            thread = self.thread_info.get(tid)
            item = {k: v for k, v in msg.items() if k not in ("path", "op", "thread_id")}
            if thread is None:
                self.wake_poll()  # new thread: the inbox read brings its members and title
                continue
            self.items.setdefault(tid, {})[str(item["item_id"])] = item
            self.process_items(tid, thread, [item])

    def rt_read(self):
        """Reads every MQTT packet available; a packet is never left in the
        TLS buffer, where select() would not see it."""
        sock = self.rt.transport.sock
        while True:
            self.rt.read_once()
            self.rt_last_rx = time.time()
            if not sock.pending():
                break

    def rt_keepalive(self):
        if self.rt is None:
            return
        now = time.time()
        if now - self.rt_last_rx > RT_DEAD_S:
            self.rt_drop(f"nothing received for {RT_DEAD_S} s")
        elif now - self.rt_last_ping >= RT_PING_S:
            from instagrapi.realtime.mqttot import write_pingreq_packet

            try:
                self.rt.transport.send(write_pingreq_packet())
                self.rt_last_ping = now
            except Exception as e:
                self.rt_drop(f"{type(e).__name__}: {e}")

    # -- main loop ---------------------------------------------------------

    def read_stdin(self):
        chunk = os.read(sys.stdin.fileno(), 65536)
        if not chunk:
            log("stdin closed, exiting")
            sys.exit(0)
        self._buf += chunk
        *lines, self._buf = self._buf.split(b"\n")
        return [l.decode("utf-8", "replace") for l in lines if l.strip()]

    def run(self):
        log(f"starting (threads: {'all groups' if self.all_threads else sorted(self.threads) or 'none'}, "
            f"mention required: {self.require_mention}, DM users: {sorted(self.allowed_users) or 'none'}, "
            f"operators: {sorted(self.operators) or 'none'})")
        stdin = sys.stdin.fileno()
        while True:
            if self.ensure_login():
                if self.rt is None and time.time() >= self.rt_next:
                    self.rt_connect()
                if time.time() >= self.next_poll:
                    self.poll()
                    self.last_poll = time.time()
                    if self.rt is not None:
                        interval = SAFETY_POLL_S
                    else:
                        quiet = time.time() - self.last_activity > QUIET_AFTER_S
                        interval = self.poll_s * self.backoff * (2 if quiet else 1)
                    self.next_poll = time.time() + interval * random.uniform(0.8, 1.2)
            self.rt_keepalive()

            now = time.time()
            wake = self.next_poll if self.me else min(self.next_login, now + 60)
            wake = min(wake, self.ambient_due())
            if self.rt is not None:
                wake = min(wake, self.rt_last_ping + RT_PING_S, self.rt_last_rx + RT_DEAD_S)
            fds = [stdin]
            sock = self.rt.transport.sock if self.rt is not None else None
            if sock is not None:
                fds.append(sock)
            if sock is not None and sock.pending():
                ready = [sock]
            else:
                ready, _, _ = select.select(fds, [], [], max(0.0, min(wake - now, 60)))
            if sock is not None and sock in ready:
                try:
                    self.rt_read()
                except Exception as e:
                    self.rt_drop(f"{type(e).__name__}: {e}")
            if self.rt_items and self.me:
                self.process_rt_items()
            if self.ambient and self.me:
                self.flush_due_ambient()
            if stdin in ready:
                for line in self.read_stdin():
                    self.handle(line)


def chunks(text, limit):
    text = text.strip()
    out = []
    while len(text) > limit:
        cut = text.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = text.rfind(" ", 0, limit)
        if cut < limit // 2:
            cut = limit
        out.append(text[:cut].rstrip())
        text = text[cut:].lstrip()
    if text:
        out.append(text)
    return out


def interactive_login():
    """docker exec -it -u node claude-bot python3 <this file> --login

    Logs in with the password from a terminal, so verification codes (e-mail,
    SMS, two-factor) are typed in directly, then saves the session for the
    running worker and restarts it."""
    from instagrapi.exceptions import TwoFactorRequired

    wk = Worker()
    user = wk.secrets.get("INSTAGRAM_USERNAME", "")
    password = wk.secrets.get("INSTAGRAM_PASSWORD", "")
    totp = wk.secrets.get("INSTAGRAM_TOTP_SECRET", "").replace(" ", "").upper()
    if not user or not password:
        print("INSTAGRAM_USERNAME and INSTAGRAM_PASSWORD must be set in .env (then docker compose up -d)")
        return 1
    wk._challenge_code = lambda username, choice=None: input(f"Code Instagram sent ({choice}): ").strip()
    if "--debug" in sys.argv:
        # Save the two-step screens Instagram answers with, to fix their
        # parsing: instagrapi expects a code entry screen and gets something
        # else ("missing code_entry context_data"). Private file, 0600.
        from instagrapi.mixins import bloks as bloks_mod

        dump = wk.data_dir / "caa-debug.json"
        screens = []
        orig_entry = bloks_mod.BloksMixin.bloks_ap_two_step_verification_entrypoint

        def entry(self, *a, **k):
            res = orig_entry(self, *a, **k)
            screens.append({"step": "entrypoint", "result": res})
            dump.write_text(json.dumps(screens, ensure_ascii=False, indent=1))
            os.chmod(dump, 0o600)
            return res

        bloks_mod.BloksMixin.bloks_ap_two_step_verification_entrypoint = entry

        # And what each CAA login screen says: its visible texts and action
        # markers only, long tokens masked.
        orig_caa = bloks_mod.BloksMixin.bloks_caa_login
        text_dump = wk.data_dir / "caa-debug.txt"

        def caa(self, *a, **k):
            out = orig_caa(self, *a, **k)
            try:
                texts = self._bloks_all_text(out.get("result") or out)
                markers = self._caa_result_action_markers(out)
            except Exception as e:
                texts, markers = f"(cannot extract: {e})", []
            texts = re.sub(r"[A-Za-z0-9+/=_-]{40,}", "<token>", texts)
            with open(text_dump, "a") as f:
                f.write(f"--- CAA login, logged_in={out.get('logged_in')}, reason={out.get('reason')!r}, markers={markers}\n")
                f.write("\n".join(t for t in texts.splitlines() if t.strip())[:20000] + "\n")
            os.chmod(text_dump, 0o600)
            return out

        bloks_mod.BloksMixin.bloks_caa_login = caa
        print(f"debug: the two-step screens go to {dump}, the login screen texts to {text_dump}")
    print(f"Logging in as @{user} with the password (device and locale of device.json)...")
    cl = wk._new_client()
    try:
        try:
            cl.login(user, password, verification_code=cl.totp_generate_code(totp) if totp else "")
        except TwoFactorRequired:
            code = input("Two-factor code (authenticator app or SMS): ").strip()
            cl = wk._new_client()
            cl.login(user, password, verification_code=code)
    except Exception as e:
        print(f"Login failed: {type(e).__name__}: {e}")
        initial = getattr(e, "caa_initial_outcome", None)
        actions = getattr(e, "caa_actions", None)
        if isinstance(initial, dict):
            try:
                actions = actions or cl._caa_result_action_markers(initial)
                screens = cl._bloks_all_text(initial)
                print(f"  CAA actions: {actions}; reason: {initial.get('reason')}")
                print(f"  login screens said: {[p for p in LOGIN_PHRASES if p.lower() in screens.lower()]}")
            except Exception:
                pass
        print(
            "Check: the password in .env (put it between single quotes if it contains $ or #), that the app "
            "logs in on a phone without a security check pending, and INSTAGRAM_PROXY (a home connection)."
        )
        return 1
    wk.cl = cl
    wk._save_session()
    wk.login_failures, wk.next_login, wk.dead_sessionid = 0, 0.0, ""
    wk._save_login_state()
    print(f"Logged in as @{cl.username or user}: session saved. Restarting the Instagram worker...")
    subprocess.run(["pkill", "-f", "instagram/worker.py$"], check=False)
    print("Done: the worker reconnects within a few seconds (worker.log).")
    return 0


if __name__ == "__main__":
    if "--login" in sys.argv:
        sys.exit(interactive_login())
    try:
        Worker().run()
    except SystemExit:
        raise
    except Exception:
        log("fatal: " + traceback.format_exc())
        sys.exit(1)
