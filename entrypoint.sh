#!/bin/sh
# Runs as PID 1. Docker hands the tokens over as environment variables; this
# script moves them out of every process environment before Claude starts:
#   - DISCORD_BOT_TOKEN goes to the plugin's .env file (Read and the Bash
#     sandbox are denied that path by the managed settings);
#   - CLAUDE_CODE_OAUTH_TOKEN goes through file descriptor 3, from a file that
#     is deleted at once. Claude Code reads the descriptor and closes it.
# `exec env -u ...` then replaces PID 1 with Claude, so /proc/1/environ no
# longer holds either token. Do not add `init: true` to compose.yaml: tini
# would stay PID 1 with the tokens in its environment.
set -eu

missing=""
for var in CLAUDE_CODE_OAUTH_TOKEN DISCORD_BOT_TOKEN DISCORD_ALLOWED_USERS; do
  eval "val=\${$var:-}"
  [ -z "$val" ] && missing="$missing $var"
done
if [ -n "$missing" ]; then
  echo "Missing in .env:$missing" >&2
  exit 1
fi

# /home/node is an empty tmpfs: restore the pre-built home from the image.
cp -a /opt/home-template/. "$HOME"/

/opt/bot/build-access.sh

# /workspace is a volume that survives restarts; empty it every day at
# WORKSPACE_WIPE_TIME (HH:MM, container time zone TZ). Started before the
# tokens are written anywhere, and without them in its environment: the Bash
# sandbox runs as the same user and must not find them in this process.
wipe_at="${WORKSPACE_WIPE_TIME:-04:00}"
case "$wipe_at" in
  [01][0-9]:[0-5][0-9]|2[0-3]:[0-5][0-9]) ;;
  *) echo "WORKSPACE_WIPE_TIME must be HH:MM (00:00 to 23:59), got: $wipe_at" >&2; exit 1 ;;
esac
env -u CLAUDE_CODE_OAUTH_TOKEN -u DISCORD_BOT_TOKEN -u VM_SSH_SUDO_PASSWORD \
  -u INSTAGRAM_PASSWORD -u INSTAGRAM_SESSIONID -u INSTAGRAM_TOTP_SECRET -u INSTAGRAM_PROXY \
  WIPE_AT="$wipe_at" sh -c '
  while :; do
    now=$(date +%s)
    next=$(date -d "today $WIPE_AT" +%s)
    [ "$next" -gt "$now" ] || next=$(date -d "tomorrow $WIPE_AT" +%s)
    sleep $((next - now))
    chmod -R u+rwX /workspace 2>/dev/null
    find /workspace -mindepth 1 -delete 2>/dev/null
  done
' </dev/null >/dev/null 2>&1 &

umask 077
state_dir="${DISCORD_STATE_DIR:-$HOME/.claude/channels/discord}"
printf 'DISCORD_BOT_TOKEN=%s\n' "$DISCORD_BOT_TOKEN" > "$state_dir/.env"

# Optional SSH access to a VM (ssh_exec tool of the Discord plugin). The
# private key is copied next to the plugin's .env, which the Bash sandbox and
# the Read tool are denied (managed-settings.json).
if [ -n "${VM_SSH_HOST:-}" ]; then
  vm_dir="$state_dir/vm-ssh"
  case "$VM_SSH_HOST" in
    -*|*[!A-Za-z0-9.:_-]*) echo "VM_SSH_HOST must be an IP address or a host name" >&2; exit 1 ;;
  esac
  case "${VM_SSH_PORT:-22}" in
    ''|*[!0-9]*) echo "VM_SSH_PORT must be a number" >&2; exit 1 ;;
  esac
  case "${VM_SSH_USER:-root}" in
    -*|*[!A-Za-z0-9._-]*) echo "VM_SSH_USER is not a valid user name" >&2; exit 1 ;;
  esac
  if [ ! -s /run/vm-ssh/id ]; then
    echo "VM_SSH_HOST is set but the private key is missing or unreadable: check VM_SSH_PRIVATE_KEY_FILE (absolute path, readable by uid 1000)" >&2
    exit 1
  fi
  mkdir -p "$vm_dir"
  chmod 700 "$vm_dir"
  cp /run/vm-ssh/id "$vm_dir/id"
  chmod 600 "$vm_dir/id"
  if ! derived="$(ssh-keygen -y -P '' -f "$vm_dir/id" 2>/dev/null)"; then
    rm -f "$vm_dir/id"
    echo "VM_SSH_PRIVATE_KEY_FILE is not a private key, or it has a passphrase (not supported)" >&2
    exit 1
  fi
  if [ -s /run/vm-ssh/id.pub ]; then
    given="$(cut -d' ' -f1,2 /run/vm-ssh/id.pub)"
    if [ "$(printf '%s' "$derived" | cut -d' ' -f1,2)" != "$given" ]; then
      rm -f "$vm_dir/id"
      echo "VM_SSH_PUBLIC_KEY_FILE does not match VM_SSH_PRIVATE_KEY_FILE" >&2
      exit 1
    fi
  fi
  printf '%s\n' "$derived" > "$vm_dir/id.pub"
  # sudo password: to a file only the plugin reads (Read-denied like the key),
  # and out of Claude's environment below (exec env -u).
  if [ -n "${VM_SSH_SUDO_PASSWORD:-}" ]; then
    printf '%s' "$VM_SSH_SUDO_PASSWORD" > "$vm_dir/sudo_password"
    chmod 600 "$vm_dir/sudo_password"
  fi
  echo "ssh_exec: ${VM_SSH_USER:-root}@$VM_SSH_HOST port ${VM_SSH_PORT:-22}" >&2
fi

# Optional Instagram channel (marketplace/plugins/instagram). Secrets go to
# the plugin's .env, settings to config.json, both in its state directory,
# which the Read tool and the Bash sandbox are denied (managed-settings.json).
# The worker keeps its session cookies and log in the botdata volume.
channels="plugin:discord@claude-bot"
if [ -n "${INSTAGRAM_USERNAME:-}${INSTAGRAM_SESSIONID:-}" ]; then
  if [ -z "${INSTAGRAM_PASSWORD:-}${INSTAGRAM_SESSIONID:-}" ]; then
    echo "INSTAGRAM_USERNAME is set: set INSTAGRAM_PASSWORD (or INSTAGRAM_SESSIONID) too" >&2
    exit 1
  fi
  ig_dir="$HOME/.claude/channels/instagram"
  ig_data=/var/lib/claude-bot/instagram
  mkdir -p "$ig_dir" "$ig_data"
  chmod 700 "$ig_dir" "$ig_data"
  for var in INSTAGRAM_USERNAME INSTAGRAM_PASSWORD INSTAGRAM_SESSIONID INSTAGRAM_TOTP_SECRET INSTAGRAM_PROXY; do
    eval "val=\${$var:-}"
    case "$val" in *"
"*) echo "$var must be on one line" >&2; exit 1 ;; esac
    printf '%s=%s\n' "$var" "$val"
  done > "$ig_dir/.env"
  chmod 600 "$ig_dir/.env"
  ig_list() { # comma-separated list -> JSON array of trimmed, non-empty strings
    printf '%s' "$1" | jq -Rsc 'gsub("[\"\r\n]"; "") | split(",") | map(gsub("^\\s+|\\s+$"; "")) | map(select(length > 0))'
  }
  if [ "$(printf '%s' "${INSTAGRAM_THREADS:-}" | tr -d ' "' | tr 'A-Z' 'a-z')" = "all" ]; then
    ig_threads='"all"'
  else
    ig_threads="$(ig_list "${INSTAGRAM_THREADS:-}")"
    if ! printf '%s' "$ig_threads" | jq -e 'all(test("^[0-9]{5,45}$"))' >/dev/null; then
      echo "INSTAGRAM_THREADS must be thread IDs (digits, from list_threads or worker.log), comma-separated, or all" >&2
      exit 1
    fi
  fi
  ig_poll="${INSTAGRAM_POLL_SECONDS:-30}"
  case "$ig_poll" in ''|*[!0-9]*) echo "INSTAGRAM_POLL_SECONDS must be a number of seconds" >&2; exit 1 ;; esac
  ig_words="${INSTAGRAM_MAX_WORDS:-20}"
  case "$ig_words" in ''|*[!0-9]*) echo "INSTAGRAM_MAX_WORDS must be a number (0: no limit)" >&2; exit 1 ;; esac
  ig_mention=false; [ "${INSTAGRAM_REQUIRE_MENTION:-false}" = "true" ] && ig_mention=true
  jq -n \
    --argjson threads "$ig_threads" \
    --argjson users "$(ig_list "${INSTAGRAM_ALLOWED_USERS:-}")" \
    --argjson operators "$(ig_list "${INSTAGRAM_OPERATORS:-}")" \
    --argjson mention "$ig_mention" \
    --argjson poll "$ig_poll" \
    --argjson words "$ig_words" \
    --arg data "$ig_data" \
    '{threads: $threads, allowedUsers: $users, operators: $operators, requireMention: $mention, pollSeconds: $poll, maxWords: $words, dataDir: $data}' \
    > "$ig_dir/config.json"
  chmod 600 "$ig_dir/config.json"
  channels="$channels plugin:instagram@claude-bot"
  echo "instagram: @${INSTAGRAM_USERNAME:-<session id>}, threads: $(printf '%s' "$ig_threads" | tr -d '[]"')" >&2
fi

# Model chosen with the /model Discord command (extras/admin.ts), kept in the
# botdata volume. Only the models below; anything else falls back to Sonnet.
model="$(head -n 1 /var/lib/claude-bot/model 2>/dev/null || true)"
case "$model" in
  claude-haiku-5-5|claude-sonnet-5-5) ;;
  *) model=claude-sonnet-5-5 ;;
esac
echo "model: $model" >&2

token_file="$(mktemp)"
printf '%s' "$CLAUDE_CODE_OAUTH_TOKEN" > "$token_file"
exec 3< "$token_file"
rm -f "$token_file"
umask 022

cd /workspace
exec env -u CLAUDE_CODE_OAUTH_TOKEN -u DISCORD_BOT_TOKEN -u VM_SSH_SUDO_PASSWORD \
  -u INSTAGRAM_PASSWORD -u INSTAGRAM_SESSIONID -u INSTAGRAM_TOTP_SECRET -u INSTAGRAM_PROXY \
  CLAUDE_CODE_OAUTH_TOKEN_FILE_DESCRIPTOR=3 \
  claude \
    --model "$model" \
    --effort medium \
    --autocompact 400k \
    --permission-mode dontAsk \
    --system-prompt-file /opt/bot/system-prompt.md \
    --name discord-bot \
    --channels $channels
