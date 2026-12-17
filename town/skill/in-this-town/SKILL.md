---
name: in-this-town
description: Make a vertical "In this town..." / "In this world..." Roblox-style story video (the Instagram/TikTok trend - blocky Roblox characters, fast pitched-up narrator, one-word captions, a rule story told by "I") from an idea or from nothing, and send the MP4. Use whenever someone asks for an "in this town" / "in this world" video, a Roblox story video, or one of those rule-story reels.
---

# "In this town" video

You make the whole video yourself: story, voice, staging, pictures, render. It takes 40-90 minutes, mostly waiting
for the GPU. Follow the steps in order. Do not skip a check. Every command prints the next step; when unsure, run:

```
python3 /opt/town/town.py status <name>
```

Files live in `/workspace/town/<name>/`. `<name>` = lowercase letters, digits, `_` (e.g. `sorry_sink`).

## Step 0. Tell the user

Reply once at the start, one line: what you are making and that it takes about an hour (you will post when it is
done). Do not ask questions unless the request is unclear. No idea given = you invent one (step 1).

## Step 1. The idea

Read `/opt/town/skill/story.md` completely, now. Then:

1. Read `/opt/town/skill/ideas.md`, and the `IDEA:` line of every `/workspace/town/*/logic.txt` (ideas already
   made). Pick 3 unused ideas from different families. If the user gave a theme (their school, a club, a
   holiday), pick ideas whose mechanism fits it and dress them with the theme. If the user gave a full idea,
   use theirs.
2. For the best 3, write the 5-line test from story.md (rule sentence, first picture, who is at risk, loophole,
   last line). Score each on the scorecard. Keep the best (15+ of 22). If the user gave an idea, use theirs and
   only do the 5-line test.
3. Check the rule can be SHOWN: its trigger AND its effect must both be in story.md's two tables ("Make the rule
   showable"). Yawning, sneezing, blinking, thinking, smelling, feeling = not showable: pick another rule. A rule
   that needs something missing (a car, a dog, a giant, coffee) = pick another rule or change the detail.

## Step 2. The script

First write `/workspace/town/<name>/logic.txt` (story.md "Rule logic": IDEA, EACH TIME, LIMIT, MEASURE, PEOPLE,
LOOPHOLE, TWIST, ENDING). Then write the story following story.md's beat map, in ONE paragraph, to
`/workspace/town/<name>/script.txt`. Target 290-370 words. Then:

```
python3 /opt/town/town.py story <name>
```

Fix every FAIL and as many warnings as possible; run it again until `STORY OK`. Then do the LOGIC CHECK, in
writing (in your reply to yourself, not in the script): go through the script sentence by sentence; for every
number, every effect and every "never/always", say which line of logic.txt it obeys. Any sentence that breaks
logic.txt (someone past the limit and still here, an effect that does not match the count, a twist that does not
use the loophole's exact words) = fix the script and run `town.py story` again. Also: does every sentence follow
from the previous one? Does the end call back the first line?

## Step 3. Start + voice

```
python3 /opt/town/town.py new <name>
python3 /opt/town/town.py voice <name>
```

`voice` must print about 250-270 words a minute. If it fails (network), wait a minute and run it again.

## Step 4. Staging: plan.json

Read `/opt/town/skill/staging.md` completely, now. Also run once:

```
python3 /opt/town/town.py ref
```

Then write `/workspace/town/<name>/plan.json` (it already has one beat per sentence; you fill them in):
- `"cast"`: every role to an avatar. The narrator "I" gets the role `me` (avatar `red` or `remy` usually).
- Every beat: `"set"`, `"place"` (everyone in the shot), `"do"` (what they do, on which word), `"signs"` where the
  rule has a number or a name, `"props"` for every object the line names.
- Group consecutive beats into scenes: same set, same people, positions continuing from the beat before.
- Use the recipes in staging.md. Write the whole file with the Write tool in one go (one beat per few lines).

To see the word numbers of a beat: `python3 /opt/town/town.py words <name> <beat number>`.

## Step 5. Lint until clean

```
python3 /opt/town/town.py lint <name>
```

It checks names, words and positions, then runs the engine's staging check (PICTURE, BACK, BLOCK, INSIDE, EDGE,
TINY, CLIP, HOOK; fixes in staging.md "Check tags"). Fix EVERY line it prints, then run it again. Repeat until
`LINT OK`. Never stop with problems left.

## Step 6. Stills: look before the long render

Call the Discord tool `town_render` with `name` and `mode: "stills"` (and the `chat_id` of the conversation). It
answers at once; a message comes back when the stills are ready (about 5-10 minutes). Meanwhile do nothing else
with this video.

Then read `/workspace/town/<name>/stills.txt` (one line per picture: number, time, beat, set, the word spoken,
the line) and open EVERY `/workspace/town/<name>/stills_NN.jpg` with Read. Each sheet holds up to 20 numbered
pictures (`#7 8.5s b04`), one per camera shot, so a 70 s video has 3-4 sheets and 50-70 pictures. Go through
staging.md "Stills checklist" for every picture. Write down each problem with its picture number and beat.

- Problems found: fix plan.json, `lint` again until `LINT OK`, `town_render` stills again. At most 3 rounds of
  stills. After the 3rd round, fix only what is still FLAT, a missing subject or a back-of-the-head on a key
  beat (hook, turn, climax, last line), lint, and go to step 7 without new stills.
- All pictures pass: go to step 7.

## Step 7. Final render

Call `town_render` with `mode: "final"`. It takes about 1 minute of rendering per 2 seconds of video (a 75 s video
is about 40 minutes). A message comes back when it is done, with the file path.

## Step 8. Send

Reply in the conversation with the file `/workspace/town/<name>/<name>.mp4` attached, plus the title (2-4 words,
from story.md) and one line on the story. Do not paste the script unless asked. If the user asks for changes:
script changes go back to step 2 (new voice), picture changes to step 4 (lint, stills, final).

## If something fails

- `town_render` returns an error with a log tail: read the last lines. A Python error that names a beat or a verb
  is a plan.json mistake: fix it, lint, render again. "busy" = another render is running: wait for its message.
- Same error twice: tell the user what failed, in one line, and stop.
- Never edit files under /opt (read-only). Never write story.py (the renderer ignores it).
