#!/bin/sh
# Status line of the bot's Claude Code session (managed-settings.json).
# Claude Code pipes the session's status as JSON on stdin: plan quota
# (rate_limits.five_hour / seven_day: used_percentage, resets_at), tokens and
# context window, cost estimate. It is saved next to the Discord plugin's state
# so its claude_usage tool can read it; nothing secret is in it.
d="${DISCORD_STATE_DIR:-$HOME/.claude/channels/discord}"
umask 077
input="$(cat)"
if [ -d "$d" ]; then
  printf '%s\n' "$input" > "$d/statusline.json.tmp" && mv -f "$d/statusline.json.tmp" "$d/statusline.json"
fi
printf '%s' "$input" | jq -r '[
  (.rate_limits.five_hour.used_percentage // empty | "5h: \(floor)%"),
  (.rate_limits.seven_day.used_percentage // empty | "7d: \(floor)%"),
  (.context_window.used_percentage // empty | "ctx: \(floor)%")
] | join(" · ")' 2>/dev/null || true
