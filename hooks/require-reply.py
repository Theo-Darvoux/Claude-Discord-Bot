#!/usr/bin/env python3
"""Stop hook: do not let Claude end a turn without answering on Discord or Instagram.

Text Claude writes outside a tool call stays in the terminal; the person on
Discord sees nothing. Haiku sometimes forgets and writes its answer as plain
text. This hook reads the session transcript, finds the channel messages of
the turn that is ending, and blocks the stop (Claude continues with the
reason below) if a chat got no reply, react, edit_message, delete_message,
poll or respond_interaction after its last message.

Reaction events (reaction="..." on a <channel> tag) are not counted: a
thumbs-up on one of the bot's messages often needs no answer at all. Nor are
optional="true" events (Instagram group messages not addressed to the bot).

It blocks once per stop: on the retry (stop_hook_active) it lets Claude stop,
so a model that still does not answer cannot loop forever. Any error lets
Claude stop too.
"""
import json
import os
import re
import sys

# Tools that count as an answer, per channel plugin.
ANSWERS = {
    "mcp__plugin_discord_discord__": {"reply", "react", "edit_message", "delete_message", "respond_interaction", "create_poll", "end_poll", "create_vote"},
    "mcp__plugin_instagram_instagram__": {"reply", "react", "delete_message"},
}
TAIL_BYTES = 4 * 1024 * 1024
CHAT_RE = re.compile(r'^\s*<channel\b[^>]*\bchat_id="(\d+)"')
INTERACTION_RE = re.compile(r'^\s*<channel\b[^>]*\binteraction="')
REACTION_RE = re.compile(r'^\s*<channel\b[^>]*\breaction="')
# Instagram group chatter not addressed to the bot: answering is its choice.
OPTIONAL_RE = re.compile(r'^\s*<channel\b[^>]*\boptional="true"')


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
        lines = lines[1:]  # first line is probably cut
    for line in lines:
        try:
            yield json.loads(line)
        except ValueError:
            continue


def main():
    hook = json.load(sys.stdin)
    if hook.get("stop_hook_active"):
        return
    path = hook.get("transcript_path")
    if not path or not os.path.isfile(path):
        return

    # chat_id -> still waiting for an answer, for the turn that is ending.
    pending = {}
    for e in entries(path):
        kind = e.get("type")
        if kind == "system" and e.get("subtype") == "turn_duration":
            pending = {}  # previous turn ended: start over
        elif kind == "user":
            text = text_of((e.get("message") or {}).get("content"))
            m = CHAT_RE.match(text)
            if m and not REACTION_RE.match(text) and not OPTIONAL_RE.match(text):
                pending[m.group(1)] = bool(INTERACTION_RE.match(text))
        elif kind == "assistant":
            for b in (e.get("message") or {}).get("content") or []:
                if not isinstance(b, dict) or b.get("type") != "tool_use":
                    continue
                name = str(b.get("name", ""))
                prefix = next((p for p in ANSWERS if name.startswith(p)), None)
                if prefix is None or name[len(prefix):] not in ANSWERS[prefix]:
                    continue
                chat = str((b.get("input") or {}).get("chat_id", ""))
                if chat in pending:
                    del pending[chat]
                elif name.endswith("respond_interaction"):
                    # respond_interaction has no chat_id: it answers a click.
                    for c, is_interaction in list(pending.items()):
                        if is_interaction:
                            del pending[c]

    if not pending:
        return
    chats = ", ".join(pending)
    print(json.dumps({
        "decision": "block",
        "reason": (
            f"You have not answered in chat_id {chats}. Text you write outside a tool call never reaches "
            "Discord or Instagram: the person saw nothing. Send your answer now with the reply tool of the "
            "channel the message came from (Discord or Instagram, chat_id as above). Do not redo the work, "
            "just send what you would have said."
        ),
    }))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
