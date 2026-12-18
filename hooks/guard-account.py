#!/usr/bin/env python3
"""PreToolUse hook: the bot's own accounts change only on an operator's request.

Posting on Instagram, deleting a post, editing a caption, following,
answering follow requests, removing followers, changing the Instagram or
Discord profile: these act in the bot's name, in public. The
system prompt keeps them for operators, but a message in a group could still
talk the model into it. This hook reads the session transcript and allows the
call only when the turn in progress has a channel message from someone
allowed: operator="true" for every guarded tool, or community_manager="true"
(the role an operator gives with /community-manager) for posts, stories and
profiles. Reactions do not count. An optional batch (Instagram group
chatter) counts when one of its lines comes from an operator or a community
manager: the worker sets the flag on the batch then.

Fails closed: any error refuses the call (exit 2).
"""
import json
import os
import re
import sys

TAIL_BYTES = 4 * 1024 * 1024
# The tools this hook guards (exact names). Any other tool passes, even if the
# hook matcher catches it (follow_requests only lists, follow acts).
IG = "mcp__plugin_instagram_instagram__"
# Posts and profiles: operators, and community managers (community_manager="true").
CM_TOOLS = {IG + t for t in (
    "post", "post_story", "delete_post", "edit_caption", "edit_profile", "set_profile_picture",
)} | {"mcp__plugin_discord_discord__edit_bot_profile"}
# Follows and giving the community manager role: operators only.
OPERATOR_TOOLS = {IG + t for t in ("follow", "answer_follow_request", "remove_follower")} | {
    "mcp__plugin_discord_discord__community_managers",
}
GUARDED = CM_TOOLS | OPERATOR_TOOLS
CHANNEL_RE = re.compile(r"^\s*<channel\b([^>]*)>")


def text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return ""


def entries(path):
    with open(path, "rb") as f:
        f.seek(0, os.SEEK_END)
        size = f.tell()
        f.seek(max(0, size - TAIL_BYTES))
        data = f.read()
    lines = data.split(b"\n")
    if size > TAIL_BYTES:
        lines = lines[1:]
    for line in lines:
        try:
            yield json.loads(line)
        except ValueError:
            continue


def roles_in_turn(path):
    """The roles ("operator", "community_manager") of the people who wrote to
    the bot in the turn in progress. Reactions do not count. An optional batch
    (Instagram group chatter) carries operator="true" or
    community_manager="true" when one of its lines comes from such a person."""
    roles = set()
    for e in entries(path):
        kind = e.get("type")
        if kind == "system" and e.get("subtype") == "turn_duration":
            roles = set()  # previous turn ended
        elif kind == "user":
            m = CHANNEL_RE.match(text_of((e.get("message") or {}).get("content")))
            if m:
                attrs = m.group(1)
                if 'reaction="' in attrs:
                    continue
                if 'operator="true"' in attrs:
                    roles.add("operator")
                if 'community_manager="true"' in attrs:
                    roles.add("community_manager")
    return roles


def main():
    hook = json.load(sys.stdin)
    if hook.get("tool_name") not in GUARDED:
        return 0
    if hook.get("tool_name", "").endswith("__community_managers") and (hook.get("tool_input") or {}).get("action") == "list":
        return 0  # listing who has the role is open
    name = hook.get("tool_name")
    path = hook.get("transcript_path")
    roles = roles_in_turn(path) if path and os.path.isfile(path) else set()
    if "operator" in roles or (name in CM_TOOLS and "community_manager" in roles):
        return 0
    tool = str(name).rsplit("__", 1)[-1]
    who = (
        'an operator or a community manager (a message with operator="true" or community_manager="true")'
        if name in CM_TOOLS else 'an operator (a message with operator="true")'
    )
    print(
        f"Blocked: {tool} changes the bot's own account and only {who} can ask for it. "
        "Tell the person you cannot do it for them.",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print(f"guard-account: internal error ({type(e).__name__}), blocking the call", file=sys.stderr)
        sys.exit(2)
