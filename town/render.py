#!/usr/bin/env python3
"""claude-bot: GPU render of an "In this town" video. Started by the Discord plugin's town_render tool, OUTSIDE the
Bash sandbox (the sandbox has no /dev/dri), as the bot's user.

    render.py <name> stills|final

Everything under /workspace/town/<name>/ was written from inside the sandbox, so it is treated as hostile:
  - only plain data files are copied in (script, plan, timings, voice), each a regular file opened
    with O_NOFOLLOW, size-capped, into a private folder the sandbox cannot write (/var/lib/claude-bot/town-render);
  - story.py is always rewritten from the engine's fixed stub; no .pyc is ever read from a sandbox-writable place;
  - the engine runs from /opt/town-engine (read-only) with a minimal environment (no tokens);
  - results are written back through a directory file descriptor opened with O_NOFOLLOW, as new files renamed into
    place, so a planted symlink cannot redirect a write.
Prints one JSON line at the end: {"ok": bool, "files": [...], "seconds": n, "error": "..."}.
"""
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time

ENGINE = os.environ.get("TOWN_ENGINE", "/opt/town-engine")
CLIPS = os.environ.get("TOWN_CLIPS", "/workspace/town")
PRIV = os.environ.get("TOWN_PRIVATE", "/var/lib/claude-bot/town-render")
NAME_RE = re.compile(r"^[a-z0-9_]{1,40}$")
INPUTS = {   # relative path -> max bytes
    "script.txt": 64 << 10, "plan.json": 4 << 20, "timings.json": 4 << 20,
    "audio/vo.wav": 200 << 20,
}   # no music file from the sandbox: the engine synthesizes its own bed (fewer hostile media files to decode)
# Blender processes rendering at the same time (each one ~1-3 GB of RAM; its main thread is the bottleneck)
# (2 measured 1.7x faster than 1 on an Intel iGPU; 3 = no better: the GPU is then the limit)
_p = os.environ.get("BOUNCE_PROCS", "")
PROCS = max(1, min(4, int(_p))) if _p.isdigit() else 2
MODES = {
    "stills": ["--res", "540x960", "--samples", "16", "--stills"],
    "final": ["--res", "540x960", "--samples", "16"],
}
SEND_MB = 9.5      # Discord's upload limit without boosts is 10 MB


def out(ok, **kw):
    print(json.dumps(dict(ok=ok, **kw)), flush=True)
    sys.exit(0 if ok else 1)


def open_dir_nofollow(path):
    """fd of a real directory, refusing a symlink at any level below /."""
    fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in [p for p in path.split("/") if p]:
            nfd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = nfd
        return fd
    except OSError:
        os.close(fd)
        raise


def copy_in(src_fd, rel, dst_root, cap):
    parts = rel.split("/")
    fd = src_fd
    opened = []
    try:
        for p in parts[:-1]:
            fd = os.open(p, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            opened.append(fd)
        f = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    except FileNotFoundError:
        return False
    finally:
        for o in opened[:-1]:
            os.close(o)
    try:
        st = os.fstat(f)
        if not stat.S_ISREG(st.st_mode):
            raise ValueError("%s is not a regular file" % rel)
        if st.st_size > cap:
            raise ValueError("%s is too big (%d MB)" % (rel, st.st_size >> 20))
        dst = os.path.join(dst_root, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with os.fdopen(f, "rb", closefd=False) as s, open(dst, "wb") as d:
            shutil.copyfileobj(s, d, 1 << 20)
        return True
    finally:
        os.close(f)
        if opened:
            os.close(opened[-1])


def write_back(dst_fd, src_path, name):
    """Copy src_path into the sandbox folder as <name>: new temp file, then rename over whatever is there."""
    tmp = ".%s.tmp%d" % (name, os.getpid())
    try:
        os.unlink(tmp, dir_fd=dst_fd)
    except FileNotFoundError:
        pass
    f = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644, dir_fd=dst_fd)
    with open(src_path, "rb") as s, os.fdopen(f, "wb") as d:
        shutil.copyfileobj(s, d, 1 << 20)
    os.replace(tmp, name, src_dir_fd=dst_fd, dst_dir_fd=dst_fd)


FREE_TEXT = {"text", "not_shown", "name"}      # keys whose values are words on screen or notes, never paths
SAFE = re.compile(r"^[A-Za-z0-9_#][A-Za-z0-9_ +.#:-]{0,63}$")


def plan_strings_safe(v, key=""):
    """The engine turns some plan strings into file paths (set -> setlib/<set>.py, which it imports; cast ->
    assets/avatars_classic/<avatar>; faces, props). Refuse any string that could leave its folder: no slash,
    backslash or leading dot, short, plain characters. Free text (lines, signs, waivers, prop labels) is exempt."""
    if isinstance(v, dict):
        for k, x in v.items():
            if key == "not_shown":            # {"word": "why"}: both are free text
                plan_strings_safe(x, "text")
                continue
            if not SAFE.match(str(k)):
                raise ValueError("plan.json key %r is not allowed" % k)
            plan_strings_safe(x, k)
    elif isinstance(v, list):
        for x in v:
            plan_strings_safe(x, key)
    elif isinstance(v, str) and key not in FREE_TEXT and not SAFE.match(v):
        raise ValueError("plan.json value %r (under %r) is not allowed: plain names only" % (v[:40], key))


def main():
    if len(sys.argv) != 3 or sys.argv[2] not in MODES or not NAME_RE.match(sys.argv[1]):
        out(False, error="usage: render.py <name: a-z 0-9 _> stills|final")
    name, mode = sys.argv[1], sys.argv[2]
    t0 = time.time()
    try:
        src_fd = open_dir_nofollow(os.path.join(CLIPS, name))
    except OSError as e:
        out(False, error="no folder %s/%s (%s)" % (CLIPS, name, e.strerror))
    work = os.path.join(PRIV, name)
    if os.path.isdir(PRIV):                  # one video at a time on disk: drop the others' frames
        for other in os.listdir(PRIV):
            if other != name and not other.startswith("."):
                shutil.rmtree(os.path.join(PRIV, other), ignore_errors=True)
    os.makedirs(work, mode=0o700, exist_ok=True)
    for sub in ("frames", "segs"):
        shutil.rmtree(os.path.join(work, sub), ignore_errors=True)
    for f in os.listdir(work):
        p = os.path.join(work, f)
        if os.path.isfile(p) or os.path.islink(p):
            os.unlink(p)
    shutil.rmtree(os.path.join(work, "audio"), ignore_errors=True)
    try:
        for rel, cap in INPUTS.items():
            ok = copy_in(src_fd, rel, work, cap)
            if not ok:
                out(False, error="missing %s: run the earlier steps (town.py status %s)" % (rel, name))
        plan_strings_safe(json.load(open(os.path.join(work, "plan.json"), encoding="utf8")))
        tm = json.load(open(os.path.join(work, "timings.json")))
        assert isinstance(tm.get("words"), list) and isinstance(tm.get("times"), list)
    except (ValueError, AssertionError, OSError) as e:
        out(False, error="bad input: %s" % e)
    # the engine's fixed stub (make_video.py STUB), never the sandbox's story.py
    stub = re.search(r"STUB = '''(.*?)'''", open(os.path.join(ENGINE, "make_video.py")).read(), re.S).group(1)
    open(os.path.join(work, "story.py"), "w").write(stub)

    priv_tmp = os.path.join(PRIV, ".tmp")
    os.makedirs(priv_tmp, mode=0o700, exist_ok=True)
    env = {
        "PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": os.environ.get("HOME", "/home/node"),
        "LANG": "C.UTF-8", "TZ": os.environ.get("TZ", "UTC"), "TMPDIR": priv_tmp, "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPYCACHEPREFIX": os.path.join(priv_tmp, "pyc"), "PYTHONUNBUFFERED": "1",
        "MESA_SHADER_CACHE_DIR": os.path.join(PRIV, ".mesa-cache"), "XDG_CACHE_HOME": os.path.join(PRIV, ".cache"),
        "BOUNCE_PROCS": str(PROCS),
    }
    cmd = [sys.executable, os.path.join(ENGINE, "bounce", "tools", "story_render.py"), work] + MODES[mode] + [
        "--jobs", "2"]
    log = open(os.path.join(work, "render.log"), "w")
    p = subprocess.Popen(cmd, cwd=ENGINE, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    tail = []
    for line in p.stdout:
        log.write(line)
        log.flush()
        if "EGL Error" in line or "Unable to pack file" in line:
            continue
        tail = (tail + [line.rstrip()])[-25:]
        if line.startswith(("BATCH_JOB_", "rendering ", "segment ", "stills:", "done ->")):
            print("PROGRESS " + line.strip(), flush=True)
    p.wait()
    log.close()
    if p.returncode:
        out(False, error="render failed", log_tail="\n".join(tail[-15:]), seconds=round(time.time() - t0))

    files = []
    try:
        if mode == "stills":
            for f in sorted(os.listdir(work)):
                if re.match(r"stills_\d+\.jpg$", f) or f == "stills.txt":
                    write_back(src_fd, os.path.join(work, f), f)
                    files.append(os.path.join(CLIPS, name, f))
        else:
            master = os.path.join(work, "out.mp4")
            dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                                        "csv=p=0", master], capture_output=True, text=True).stdout or 60)
            kbps = max(600, int(SEND_MB * 8192 / dur) - 140)      # video bitrate that keeps the file under SEND_MB
            send = os.path.join(work, name + ".mp4")
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", master, "-c:v", "libx264", "-preset", "slow",
                            "-b:v", "%dk" % kbps, "-maxrate", "%dk" % int(kbps * 1.3), "-bufsize", "%dk" % (kbps * 2),
                            "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-c:a", "aac", "-b:a", "128k", send],
                           check=True, env=env)
            write_back(src_fd, send, name + ".mp4")
            files.append(os.path.join(CLIPS, name, name + ".mp4"))
            for f in sorted(os.listdir(work)):
                if re.match(r"sheet_\d+\.jpg$", f):
                    write_back(src_fd, os.path.join(work, f), f)
            shutil.rmtree(os.path.join(work, "frames"), ignore_errors=True)   # GBs of PNGs
            for seg in os.listdir(os.path.join(work, "segs")):
                shutil.rmtree(os.path.join(work, "segs", seg, "frames"), ignore_errors=True)
    except (OSError, subprocess.CalledProcessError) as e:
        out(False, error="could not write the results back: %s" % e, seconds=round(time.time() - t0))
    out(True, files=files, seconds=round(time.time() - t0))


if __name__ == "__main__":
    main()
