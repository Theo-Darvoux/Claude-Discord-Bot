#!/bin/sh
# Writes the Discord plugin's access.json from environment variables.
# The container runs the plugin with DISCORD_ACCESS_MODE=static, so this file
# is read once at boot and cannot be changed at runtime (no pairing codes, no
# allowlist edits from a chat message).
#
#   DISCORD_ALLOWED_USERS   comma-separated user IDs allowed to talk to the bot (required)
#   DISCORD_CHANNELS        comma-separated guild channel IDs where the bot listens (optional),
#                           or "all": every text, voice-chat, announcement, forum and
#                           media channel of every server the bot is in, looked up
#                           at boot (restart to pick up new channels or servers)
#   DISCORD_OPEN_CHANNELS   "true": any member of those channels can trigger the bot;
#                           otherwise only DISCORD_ALLOWED_USERS can (default)
#   DISCORD_REQUIRE_MENTION "false": answer every message in those channels;
#                           otherwise only @mentions and replies (default)
set -eu

state_dir="${DISCORD_STATE_DIR:-$HOME/.claude/channels/discord}"
mkdir -p "$state_dir"
chmod 700 "$state_dir"

# -s: read the whole value as one string, so an empty value still yields [].
ids_json() {
  printf '%s' "$1" | jq -Rsc '
    gsub("[\"\\r\\n]"; "") | split(",") | map(gsub("^\\s+|\\s+$"; "")) | map(select(length > 0))
    | if all(test("^[0-9]{5,25}$")) then . else error("IDs must be numeric Discord snowflakes") end'
}

# Every channel ID of every server the bot is in. The plugin matches guild
# channels by exact ID (threads by their parent), so "all" has to be expanded.
all_channels_json() {
  api="https://discord.com/api/v10"
  auth="Authorization: Bot ${DISCORD_BOT_TOKEN:?DISCORD_BOT_TOKEN is required for DISCORD_CHANNELS=all}"
  guilds="$(curl -fsS --max-time 20 -H "$auth" "$api/users/@me/guilds?limit=200")" \
    || { echo "DISCORD_CHANNELS=all: cannot list the bot's servers" >&2; return 1; }
  result="[]"
  for gid in $(printf '%s' "$guilds" | jq -r '.[].id'); do
    chans="$(curl -fsS --max-time 20 -H "$auth" "$api/guilds/$gid/channels")" \
      || { echo "DISCORD_CHANNELS=all: cannot list channels of server $gid" >&2; return 1; }
    # 0 text, 2 voice (text chat), 5 announcement, 15 forum, 16 media
    result="$(printf '%s' "$chans" | jq -c --argjson acc "$result" \
      '$acc + [.[] | select(.type | IN(0, 2, 5, 15, 16)) | .id]')"
  done
  printf '%s' "$result"
}

users="$(ids_json "${DISCORD_ALLOWED_USERS:-}")"
if [ "$(printf '%s' "${DISCORD_CHANNELS:-}" | tr -d ' "' | tr 'A-Z' 'a-z')" = "all" ]; then
  channels="$(all_channels_json)"
  echo "DISCORD_CHANNELS=all: listening in $(printf '%s' "$channels" | jq length) channels" >&2
else
  channels="$(ids_json "${DISCORD_CHANNELS:-}")"
fi

if [ "$users" = "[]" ]; then
  echo "DISCORD_ALLOWED_USERS is empty: set at least your own Discord user ID." >&2
  exit 1
fi

open="false";    [ "${DISCORD_OPEN_CHANNELS:-false}" = "true" ] && open="true"
mention="true";  [ "${DISCORD_REQUIRE_MENTION:-true}" = "false" ] && mention="false"

jq -n \
  --argjson users "$users" \
  --argjson channels "$channels" \
  --argjson open "$open" \
  --argjson mention "$mention" '
  {
    dmPolicy: "allowlist",
    allowFrom: $users,
    groups: (
      $channels
      | map({ (.): { requireMention: $mention, allowFrom: (if $open then [] else $users end) } })
      | add // {}
    ),
    pending: {},
    ackReaction: "👀",
    replyToMode: "first",
    textChunkLimit: 2000,
    chunkMode: "newline"
  }' > "$state_dir/access.json"
chmod 600 "$state_dir/access.json"
