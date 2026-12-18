#!/usr/bin/env python3
"""PreToolUse hook for the Discord `reply` and `edit_message` tools.

Discord shows a preview card under every link in a message. This hook wraps
each link in <...>, which Discord renders as a normal clickable link without
a preview:

    https://example.com            -> <https://example.com>
    [docs](https://example.com)    -> [docs](<https://example.com>)

Links inside code blocks and inline code are left alone (Discord never
previews them). Links already in <...> are left alone.

Cosmetic only, so it fails open: on any problem it changes nothing.
"""

import json
import re
import sys

CODE = re.compile(r"```[\s\S]*?```|`[^`\n]*`")
MD_LINK = re.compile(r"\[([^\]\n]*)\]\((https?://[^\s)<>]+)\)")
# Runs after MD_LINK, so Markdown link targets already start with "<".
BARE_URL = re.compile(r"(?<![<\w])https?://[^\s<>]+")
TRAILING = ".,;:!?'\"*_~"


def wrap_bare(match: re.Match) -> str:
    url = match.group(0)
    tail = ""
    while url and (
        url[-1] in TRAILING
        or (url[-1] == ")" and url.count(")") > url.count("("))
    ):
        tail = url[-1] + tail
        url = url[:-1]
    if "://" not in url or url.endswith("://"):
        return match.group(0)
    return f"<{url}>{tail}"


def rewrite_prose(text: str) -> str:
    text = MD_LINK.sub(lambda m: f"[{m.group(1)}](<{m.group(2)}>)", text)
    return BARE_URL.sub(wrap_bare, text)


def suppress_embeds(text: str) -> str:
    out, last = [], 0
    for m in CODE.finditer(text):
        out.append(rewrite_prose(text[last:m.start()]))
        out.append(m.group(0))
        last = m.end()
    out.append(rewrite_prose(text[last:]))
    return "".join(out)


def main() -> None:
    try:
        event = json.load(sys.stdin)
        tool_input = event.get("tool_input")
        if not isinstance(tool_input, dict) or not isinstance(tool_input.get("text"), str):
            return
        new_text = suppress_embeds(tool_input["text"])
        if new_text == tool_input["text"]:
            return
        json.dump(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "updatedInput": {**tool_input, "text": new_text},
                }
            },
            sys.stdout,
        )
    except Exception:
        return


if __name__ == "__main__":
    main()
