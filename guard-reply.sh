#!/bin/sh
# PreToolUse hook for the Discord `reply`, `send_dm` and `edit_bot_profile`
# tools, and the Instagram `reply`, `post`, `post_story` and
# `set_profile_picture` tools.
#
# They accept absolute file paths (files, or avatar / banner) and upload them. The file is
# read by the plugin's own process, outside the Bash sandbox and outside the
# Read permission rules, and the plugin only refuses its own state files.
# Without this hook, a prompt-injected reply could attach anything the bot
# user can read in the container. Only these may be sent:
#   - /workspace and /tmp, where the bot creates files;
#   - the plugins' inboxes, where attachments people sent are downloaded.
# Paths are resolved first, so a symlink or `..` pointing elsewhere is refused.
#
# Fails closed: any unexpected error blocks the call (exit 2).

trap 'echo "guard-reply: internal error, blocking the call" >&2; exit 2' HUP INT TERM

state_dir="${DISCORD_STATE_DIR:-$HOME/.claude/channels/discord}"
inbox="$(realpath -m "$state_dir/inbox")" || { echo "guard-reply: cannot resolve inbox" >&2; exit 2; }
ig_inbox="$(realpath -m "${INSTAGRAM_STATE_DIR:-$HOME/.claude/channels/instagram}/inbox")" || { echo "guard-reply: cannot resolve inbox" >&2; exit 2; }

input="$(cat)" || { echo "guard-reply: cannot read hook input" >&2; exit 2; }

files="$(printf '%s' "$input" | jq -r '
  (.tool_input.files // []) as $f
  | (if ($f | type) == "array" then $f[]
     elif ($f | type) == "string" then $f
     else error("unexpected files type") end),
    (.tool_input.avatar // empty), (.tool_input.banner // empty)
  | if type == "string" then . else error("non-string path") end
  | select(. != "none")
')" || { echo "guard-reply: malformed tool input, blocking" >&2; exit 2; }

[ -z "$files" ] && exit 0

printf '%s\n' "$files" | while IFS= read -r f; do
  [ -z "$f" ] && continue
  real="$(realpath -m -- "$f")" || exit 3
  case "$real" in
    "$inbox"/*|"$ig_inbox"/*|/workspace/*|/tmp/*) ;;
    *) exit 3 ;;
  esac
done
status=$?

if [ "$status" -ne 0 ]; then
  echo "Blocked: files can only come from /workspace, /tmp, or attachments downloaded with download_attachment." >&2
  exit 2
fi
exit 0
