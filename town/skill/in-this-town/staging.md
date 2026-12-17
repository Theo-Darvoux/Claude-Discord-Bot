# Staging: plan.json

The engine (Town Story Engine, Blender) animates real Roblox avatars from plan.json. The camera is automatic: it
cuts about every 1.3 s, varies sizes and angles, follows walkers, punches in on reactions. Your job is WHO is WHERE
doing WHAT on WHICH WORD, so every sentence's picture shows exactly what the narrator says.

`python3 /opt/town/town.py ref` lists everything valid (sets, verbs, faces, poses, props, seats, sounds, cast).

## The shape of the file

```json
{
 "cast": {"me": "red", "mia": "mia", "leo": "milo", "mom": "mom", "grandma": "grandma", "hale": "fogg"},
 "belly": false,
 "beats": [
  {"text": "In this town, every time you say sorry, you sink one inch into the ground.",
   "set": "school_front",
   "place": {"hale": [-4, -2.5, -30], "kid": [3, 0.5, 15]},
   "do": [{"who": "hale", "do": "run", "to": [0, 0.5], "at": 0},
          {"who": "hale", "do": "face", "face": "worried", "at": "w5"},
          {"who": "hale", "do": "sink", "to": 1.0, "at": "w9", "slam": true},
          {"who": "kid", "do": "shock", "at": "w10"}],
   "signs": [{"text": "SORRY: 1", "over": "hale", "show": "w7"}]},
  ...
 ]
}
```

- One beat per sentence, in order, `"text"` exactly the sentence (town.py new made them; do not edit them).
- Word marks `"w0"`, `"w3"`... count the words of THIS beat from 0, so a 2-word line has only w0 and w1; in a
  1-word line use seconds (`"at": 0.2`).
- Counters show the number only (`"94"`), 6 characters at most; a label (`"SORRY: 1"`) only on the first
  example of the rule.
- Prop `"name"` = the exact noun group the line uses (`"cookie jar"` for "Mom's cookie jar", `"cookie"` for "one
  cookie").
- Writing 40-60 beats by hand is long: a small Python script in /workspace that builds the JSON (helpers for
  your layouts and counters) is fine and avoids typos. Build every beat from scratch each run (do not merge into
  the old plan.json, or removed props stay). Only plan.json counts.
- `"belly": false` at the top level whenever someone sinks (otherwise sinking also grows a belly).
- Roles are story names. Every role you place must be in `"cast"`. Extras (background people) are automatic.
- Small one-off people (Mr. Hale, kids in a line) are roles too: give them classmates' avatars (`ben`, `dex`,
  `kai`, `jax`, `ivy`, `lily`, `nora`, `milo`, `zoe`, `theo`, `tess`, `skye`...) or adults (`fogg`, `dad`,
  `teacher`, `principal`, `lunchlady`, `doctor`, `mayor`). Never give two roles the same avatar.

## Coordinates (the most common mistakes are here)

- Studs. A kid is ~4 tall, an adult ~5.5. Act around (0, 0); stay inside the set's stage box (`ref sets`).
- **The camera side is +y.** yaw 0 = facing the camera. **yaw -90 = facing +x (screen right), yaw 90 = facing -x
  (screen left).** Keep yaw between -40 and 40 for anyone who matters in the beat (the camera stays in front of
  the subject, within ~35 degrees; a face turned further shows its side or back).
- Someone who falls needs 5 studs of free floor in front of them: give fallers x 5 apart, or make them fall at
  different moments.
- Walks and runs: 4-8 studs, **diagonally toward the camera** (y grows by about as much as x changes, e.g. from
  `[-4, -2.5]` to `[0, 0.5]`); the camera follows walkers by itself. A walk straight across the frame shows a
  side view (BACK/EDGE). A 5-stud walk takes ~1.1 s, a run ~0.6 s.

## Framing: the picture is VERTICAL (read this twice)

The video is 9:16. The automatic camera frames everyone placed in the beat together, so the more spread out they
are, the smaller they get. These layouts work (tested):

| who | place |
|---|---|
| 1 person | `[0, 0.5, 0]` |
| 2 people (talking, side by side) | `[-2, 0.5, -15]` and `[2, 0.5, 15]` (`-2.6` / `2.6` if they wave their arms: tada, both_arms_up, shrug) |
| 3 people | `[-4, 0.5, -10]`, `[0, 0.5, 0]`, `[4, 0.5, 10]` |
| sleepers / fallen people + one standing | the lying ones side by side x -2.6, 0, 2.6 at y -1 (a lying body stretches 4.5 studs toward the camera, +y); the standing one BEHIND them at y -3.5 |

Rules (lint enforces the first three):
- Everyone in a beat within 8 studs left to right, and 4 studs apart (3.5 at the very least).
- Never one person behind another (same x, different y): the front one hides the back one.
- 3 people standing at most (they need ~4 studs between centres or their arms touch). More = a crowd:
  `"life": [walkers, groups]` extras, or a `"followers"` block. Lying people do not count.
- **Only place the people the line is about.** Mom does not need to be in "I yawned at my homework". A person
  left out of a beat simply is not there; place them again when they matter.
- Props the line names: 1.5-2.5 studs beside the person, same y, inside the 8 studs.
- People who walk in start at most 6 studs away (inside the frame) and end in one of the layouts above.
- Lying on the bed (`sleep` `"on": "bed"`) puts the person at x -8.6, far left: stage that beat with only them.
- In `school_hall` stay at y -1..2 (lockers on both sides); in rooms keep everyone 2+ studs from walls.
## Timing: "at"

- `"at": "w0"` = the moment word 0 of this beat starts. Words count from 0 (`town.py words <name> <beat>`).
  `"w4+0.2"` = 0.2 s after word 4 starts. A number = seconds from the beat start.
- Put the action ON the word that says it: "sink" happens at the word "sink", the face changes on the emotional
  word ("furious", "crying", "realized").
- A beat lasts ~0.23 s per word. Do not schedule 6 actions in a 5-word beat: 1-3 actions per beat.

## Continuity (scenes)

- Consecutive sentences that happen in the same place = same `set`, same people, and each person **starts where
  they ended** in the beat before (a walk to [2, 0.5] means the next beat places them at [2, 0.5, yaw]).
- Faces carry: if someone ends a beat crying, start the next with `face` crying at 0 (or let it change).
- A sunk person stays sunk: place them with a 4th value = their depth (`"me": [0, 0.5, 0, 1.5]`), and a sign
  showing their counter keeps the same number until the line changes it.
- Change set when the story changes place ("At school", "That night", "Last night"). Night scenes: the set
  name + `_night` (`school_hall_night`, `baseplate_night`) or `"look": "night"` (bedroom at night: `"look":
  "night"`).
- **Use 3-5 sets** (lint fails when one set holds more than 60% of the beats). World examples are not "in" the
  main scene: put each where it happens (Hale at school_front, the kid on baseplate, grandma in the kitchen).
- Sitting: `"sit"` `"on": "chairN"` / `"benchN"` for a chair or bench (sitting at a table = a chair; list:
  `town.py ref seats`). `"on": "floor"` = cross-legged on the ground, only when the story says the floor.
- A counter over someone hides by itself when they `vanish`, turn into a turkey or sink out of sight.

## Where each set's things are

| set | use it for | notes |
|---|---|---|
| `baseplate` | the rule explained, abstract examples, the hook when no place is named | big open Roblox grid; good for crowds and signs |
| `school_front` | streets, sidewalks, outside, "in town", bus stop | stage x -30..30, y -4..4.5; seat `bench` at x 30 |
| `school_hall` | school inside, lockers, kids in a line | stage x -50..50, y -5.5..5.5 |
| `cafeteria` | lunch, food | tables at x ±17..26: act in x -14..14 |
| `driveway` | house front, family outside, leaving home | stage x -8..8 |
| `bedroom` | my room, inside at home, night talks | bed at x -6 (seat `bed`), desk at x 9..11; act in x -4..4, y -6..3 |
| `dining_room` | kitchen, living room, family inside, dinner | table y -8.4..-3.6; chairs `chair1..5` behind it; act in front: y -2..4 |
| `park` / `playground` | outside fun, weekend, plants/garden (closest) | benches `bench1..4` at y -4.6 |
| `doctor_office` | doctor, hospital | exam_bed, medical_cabinet props |

There is no living room, garden, shop or street with cars: take the closest set (living room = `dining_room`,
garden = `park`) and say it with props.

## Recipes

**Hook (beat 0).** The rule firing on someone with BIG motion from the first frame. The check fails unless someone
moves 2.5+ studs in the FIRST SECOND, and the rule word is usually 2 s in, so: the subject **runs from `"at": 0`**
(`run`, `"to"` 4-6 studs away, diagonally toward the camera), then the rule's effect lands on
the rule word (`sink` with `"slam": true`, `fall`, `vanish`, `drop`...). A counter only if logic.txt MEASURE has one.
Never a person standing still. One subject, one action: do not invent extra people to pass the check.

**World example.** One person (a role) doing the example, in the place the line says, with a sign of the number:
```json
{"text": "He said sorry eleven times.", "set": "school_front",
 "place": {"hale": [0, 0.5, 10]},
 "do": [{"who": "hale", "do": "pose", "pose": "hands_on_head", "face": "worried", "at": 0},
        {"who": "hale", "do": "sink", "by": 0.8, "at": "w2"}],
 "signs": [{"text": "SORRY x11", "over": "hale", "show": "w1"}]}
```

**The rule on screen (counter / badge).** `"signs"` with `"over": role` puts a small panel over their head that
follows them (walks and falls included) and always faces the camera. Use it for the counter or the rule's number in
EVERY beat where that person is on screen and the number matters (the hits show it in most shots). Short text
(12 characters max reads best): `"94"`, `"SORRY: 94"`, `"DAY 3"`. Colors: `#facc15` yellow (default), `#ef4444`
red (danger), `#22c55e` green (safe/zero). Change the number on the word that says it (`"show": "w1"` on the new
sign, `"hide": "w1"` on the old one). Do not add `"size"` or `"z"` to counters (the defaults fit a head).
A big standalone sign (a title like `"SORRY x100"`) uses `"pos": [x, y, z]` instead of `"over"`, `"size": 1`, and
stands BESIDE the people (x 4+ studs away from them, z 6), never in front of them.

**Powerful / winning person.** Tall pose: `pose` `flex_r` or `hips` with face `smug`, a sign `"0"` in green.

**"I'm the kid who..." / me intro.** `me` at `[0, 0.5, 0]` or walking in, face matching, the rule's mark visible on me
(depth, height, spots; the counter sign only if the idea has one).
Gag lines ("I say sorry to doors") = do the gag: me facing a prop or person, `pose` + face + a small `sink`.

**Dialogue / someone says something.** Two people facing each other (see Coordinates). The speaker `point`s or
`wave`s or poses on the key word; the listener reacts with a face on the next word.

**Object lines.** Every object named must be on screen: held (`hold` item), placed (`"props"` with `"prop"` and
`"name"` = the word the line uses), or a set that has it. Broken things: `lamp_broken`, `plates_broken`.
Place props inside the stage box, 2-3 studs beside the person and at the same y, never between the person and
the camera: `"props": [{"prop": "lamp_broken", "name": "lamp", "pos": [3, 1, 0]}]`. In `dining_room` keep props
and people at y 0..3 (the table is behind, y < -3). If no prop exists for a word, the script should not have it
(town.py story refuses most of them); otherwise stage the reaction and add `"not_shown": {"word": "why"}`.

**Sinking depths (studs).** Ankles 0.4, knees 1.0, waist 2.0, chest 3.0, only the head 4.0. `sink` also goes
UP: `"to"` a smaller depth lifts the person (dur 0.6-0.9 looks like being pulled). A sunk person can `walk`
(they slide along sunk). Keep `"belly": false` at the top level.

**Floating / flying.** `{"who": "me", "do": "fly", "h": 2, "at": "w3"}` lifts the body to h studs above the
floor (it bobs); `land` brings it down. The next beat starts in the air with `"flying": {"me": 2}` at the top
level of the beat (like a depth for sinking). The counter follows. Heights: one step of the rule = 0.3-0.5
studs (the story's "one foot" is not one stud: show the growth, not the unit). **Outdoors** (school_front, park,
baseplate) up to 6 studs. **Indoors at most 1.5 studs**: the ceiling stops the camera, which then looks up into
the ceiling lamp and cuts the head ("floated up to the ceiling" = h 1.5 and a `ground` shot). A high float
belongs outdoors.

**Giving something.** Giver and receiver side by side `[-2, 0.5, -15]` / `[2, 0.5, 15]`, the giver `hold`s the
item first, then `{"who": "me", "do": "give", "target": "leo", "item": "cookie", "at": "w2"}`. Both turn only
halfway to each other, so the camera in front sees both faces; leave the automatic shots on.

**Pulled out / lifted.** The helper stands 2.5 studs beside, `pose` `hold_forward` at w0 (arms out to the
sunk person), then the sunk person `sink` `"to"` a smaller depth with `"dur": 0.8` on the pulling word, and a
face change (`joy`). `help_up` only works on someone lying after a fall, not on a sunk person.

**Anger / furious entrance.** The angry person `walk`s or `run`s in 4-6 studs with face `furious`, then `point`s
at someone (`"xy": [their x, their y]`).

**Escalation.** Same scene, each beat a little worse: sink deeper (`sink` with a bigger `to`), float higher, one
more bug stage, more followers; faces from `worried` to `cry` to `scream`. With a counter: a new sign and
`"sfx": [["ding", "w0", 0.6]]` on each tick.

**Turn ("That's when I realized").** Close and still: `me` alone at `[0, 0.5, 0]`, face `shock` then `think`
pose, maybe `"look": "night"` or the same set. A `rise` sound on "realized".

**Climax.** The rule fires the other way with big motion: `pop` (out of the floor like a cork), `fly`, a crowd
reacting (`shock`, `both_arms_up`), signs flipping to the final value in green. Sparkle sound.

**Button (last line).** Callback to the world example: the same person, same set, the rule now on them. End
on a strong face (`shock`, `sad`, `smug`). Nothing after the last word.

## Shots (only to fix something)

Automatic shots frame the whole group of the beat, change angle every ~1.3 s, kick in on falls and punch in on
reactions: **leave them on by default.** A `"shots"` list REPLACES all automatic shots of the beat, so only add one
when lint keeps reporting BACK/EDGE/TINY on that beat or a still is FLAT/wrong, and then frame everyone who
matters: `"on": ["me", "mia"]` (a list = a two-shot or group shot), or one person for a close-up of a reaction:
`{"at": "w0", "on": ["me", "mia"], "size": "medium", "height": "chest", "az": 10}`. One shot per 1-2 s of the
beat at most (each shot in the list is a cut). sizes `wide medium close xclose`; heights `ground chest shoulder high
top` (ground = low angle looking up, best for sunk people and falls); az = degrees around the subject, 0 = from
the front, keep it within -40..40; `"follow": true` for walkers. A prop in a shot: indoors always WITH a person
(`"on": ["me", "prop:cookie jar"]`); `"on": "prop:..."` alone indoors puts the camera inside a wall. To keep cuts
in a beat you fix with shots, list 2-3 shots at different words and sizes (wide, then close on the reaction). The lint check also judges the AUTOMATIC cuts: a BACK at "0.0-1.2s" in a beat with no
shots means the automatic camera circled to the side: add a shot at `w0` on the subject with `az` 0-20.

## Check tags (what lint's engine check means)

| tag | meaning | fix |
|---|---|---|
| PICTURE | the line names a thing and the beat shows none of it | add the prop / hold / set / verb; or `not_shown` with a reason if it truly cannot be shown |
| BACK | the subject's face is turned away from the lens | yaw within -40..40 (remember -90 faces +x); if it stays, a shot at `w0` on everyone who matters with `az` 0-20 |
| BLOCK | someone stands between the camera and the subject | move them apart (x) or one back (y lower) |
| INSIDE | the camera is inside a wall/prop/person | move the people away from walls (more toward y 0) or add a shot |
| EDGE / TINY | head cut by the frame / subject too small | people closer together (Framing table); leave out people the line is not about |
| PROP | a prop the line names is never in frame | move it 1.5-2.5 studs beside the person, same y; or a shot `"on": ["me", "prop:<name>"]` |
| CLIP | someone walks through someone | move walk targets apart; `"life": [0, 0]` removes extras |
| HOOK | nothing big moves in the first second | see the Hook recipe |

## Stills checklist (step 6: for EVERY picture)

0. **FLAT**: stills.txt marks `<<< FLAT PICTURE` on frames where the camera is inside something. Always a fail:
   move the people away from what the camera hit (a wall, a lying body in front of a standing one) or add a shot.
1. **The place**: the set matches what the line says (stills.txt shows the line).
2. **The subject**: the person the line is about is in frame, big enough (at least a quarter of the height), face
   visible (not the back of the head), not cut at the top. Everyone the line names is in frame (a line about Mia
   and me shows both). Someone at the edge or missing = make the layout tighter (Framing table) and remove forced
   single-person shots.
3. **The action**: the picture shows the line's verb at that moment (sinking, pointing, crying...). A person just
   standing during an action line = fail.
4. **Objects**: every object the line names is visible.
5. **The rule on screen**: its mark visible (depth, height, wings...); signs, if any, readable, right number, not covering a face.
6. **Nothing broken**: no camera inside a wall (flat color frame), no floating or half-buried person who should
   not be, no extra blocking the hero, no two people merged into each other.
7. **Continuity**: same person keeps the same place/depth/face between consecutive pictures of one scene.

A picture that fails = a plan.json fix on that beat (stills.txt gives the beat number as `bNN`).
