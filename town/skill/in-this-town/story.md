# Writing the story

The format, measured on ~300 hit videos of the trend (Nov 2026): a narrator says one absurd rule of the world as
if it were normal, shows it on other people, then it becomes personal, gets worse four times, turns at ~72% on a
detail planted early, and ends on a line that echoes the first one. Fast, funny, a little scary, kid-safe.

## The numbers (hard)

| thing | target |
|---|---|
| words | 290-370 (65-85 s at 260 words a minute) |
| first sentence | starts "In this town," (or "In this world,"); 16 words max; the rule AND what it does |
| sentences | 4-14 words, average 6-9; 22 max. One sentence = one picture |
| narrator | first person, "I" (97% of the top). A kid, usually |
| examples | 3-5 people hit by the rule in the first 15 s, each with ONE exact absurd detail and a number |
| turn | at ~72% of the length, paid by a detail said in the first 30% |
| end | a callback to sentence 1 (or a repeated phrase); a punchline. Never a moral, never "follow for more" |
| named characters | 4 at most, short names (Mia, Leo, Mr. Hale) |

## Beat map (for ~330 words; scale it)

| words | beat | what it does |
|---|---|---|
| 1-25 | **hook** | Sentence 1: the rule + its consequence, said like a fact. Sentence 2: makes it permanent or deadly ("Say it a hundred times, and the ground keeps you forever."). |
| 25-80 | **world** | 3-5 quick examples on other people, one sentence or two each. Exact silly details: names, years, numbers ("Mr. Hale bumped into a mailbox in 2009. He said sorry eleven times. He still walks around at waist height."). One example is someone powerful (the mayor) on the winning side. |
| ~70 | **on screen** | The viewer can SEE how far the rule went: how deep, how high, how many spots or wings, how many people behind. A floating counter is one way, not the default: use it in at most one video in three (ideas.md says which ideas want one). |
| 80-120 | **me** | "I'm the kid who..." I am on the losing end, close to the limit. Two quick gags. A friend in one line. |
| 100-130 | **loophole** | Someone (grandma, the janitor, an old book) says a second rule like trivia. Nobody believes it. This is what wins at the end. |
| 130-200 | **it gets personal** | Someone I love does something / is in danger, or I am pushed to the edge. Concrete scene: a place, an object, a time ("Last night, my little brother Leo broke Mom's favorite lamp."). |
| 160-240 | **4 escalations** | Each worse than the one before, and each one visible (deeper, higher, one more wing, a new place). Change place every 2-3 escalations (home, school, park). |
| ~240 (72%) | **turn** | "That's when I realized..." The detail from the loophole or a weakness of mine reframes everything. |
| 240-300 | **climax** | I use the loophole: an ACTION with one short spoken line, not a speech. The rule visibly fires the other way. |
| last 15 | **button** | A callback: the first line, or the powerful person from the world examples. Hard stop on the last word. |

## Rules that work (shares among the hits)

- Body rules (breathing, walking, eyes, falling, sinking, growing): 32%. Deadly games (tag, hide and seek, a
  race): 20%. A world-as-spectacle (a town on a book page, under a giant): 17%. Social rules (names, grades,
  school): 12%. An object with a power: 12%.
- Stakes: death or forever (43%), the whole town (28%), family (20%). Never soft stakes.
- Best twists: my weakness is the solution (most common); a loophole in the rule's wording; the monster/rule was
  misunderstood; a friend's betrayal.
- Mix: one threat + one family bond + 5-7 jokes (exact numbers, silly specifics).

## Already done (never as the main rule)

lies make you shrink / nose grows; secrets turn into mice; the floor is lava; you can't talk / smile / float;
everybody partying except me; someone says your name and you fall; when you fall for someone you literally fall;
compliments make you float; turkeys on Thanksgiving; followers follow you; cooties are real bugs; the maze and its
Gatekeeper; Santa's naughty list; selfies cost a pound. Also skip anything that needs a car, a dog, a giant, water,
fire or a vehicle other than a school bus or a bike: the engine cannot show them.

## Make the rule showable

**The rule = a TRIGGER the viewer can see or hear + an EFFECT from the engine's list.** Both must be on this list,
or the picture cannot show the rule (a rule about yawning, sneezing, blinking, thinking or feeling cannot be
seen: the engine has no yawn, sneeze or blink).

| effects (pick one; it happens on a body) | engine verb |
|---|---|
| sink into the ground (inch by inch, to the knees, waist, gone) | `sink`, `pop` back out |
| fall flat / fall over | `fall`, `fall_back` |
| dropped from the sky, land with a thud | `drop` |
| float / fly up into the air | `fly`, `land` |
| vanish in a poof, gone forever | `vanish` |
| grow bug spots, antennae, wings | `bug` |
| a crowd starts following you / copying you | `followers` |
| a counter / number over your head goes up | `signs` (only when the idea needs a count) |

| triggers (the viewer sees or hears it) | how it shows |
|---|---|
| saying a word or phrase ("sorry", "I promise", someone's name) | the narrator says it, the caption shows it, the face talks |
| eating something (cookie, pizza) | `eat` + `hold` |
| taking a selfie or a photo | `selfie`, `photo` |
| giving something, hugging, high-fiving, waving, pointing | `give`, `hug`, `high_five`, `wave`, `point` |
| running, sitting, lying down, riding a bike | `run`, `sit`, `lie`, `ride` |
| holding / using an object (phone, controller, homework, mug, marker) | `hold` |
| being looked at / pointed at by someone | `point` + faces |

Every sentence must be acted out by blocky Roblox people in a place the engine has (`town.py ref sets`):
school front / hallway / cafeteria, a house front (driveway), a kid's bedroom, a dining room, a park, a playground,
a doctor's office, the North Pole, a plain Roblox baseplate (any abstract explainer), night versions. Visible rule
effects the engine does well: falling, being launched/dropped from the sky, sinking into the floor and popping
out, flying/hovering, vanishing in a poof, growing a belly, bug spots/antennae/wings, a crowd following someone,
floating signs and counters over heads, 25 faces (shock, cry, scream, love, dizzy, smug...), poses, hugs, high
fives, holding/eating/giving objects (phone, camera, cookie, pizza, controller, homework, mug, tray, marker...).

If a sentence names something that cannot be shown, rewrite the sentence now: every noun in the script is
something the viewer must SEE. No animals (dog, cat, bird), no vehicles but the school bus and a bike, no
weather, water, fire, plants, mailboxes, computers or TVs. `town.py story` refuses the common ones. Swap them for
props that exist: a lamp, a cookie jar, homework, a phone, a pizza, a skateboard, a bike, a soccer ball, a mug.
Write titles out: "Mister Hale", not "Mr. Hale" (the dot would cut the sentence in two).

## Rule logic (the story must obey its own rule, every line)

Start from ONE idea of `ideas.md` (60 base ideas in 10 families). Never invent from scratch when the bank has
something close, and never reuse an idea another video already used.

Viewers check the maths. One broken number = "this makes no sense" in the comments. The shape that works:

- **Line 1 = what happens EACH time, a small step** (sink one inch, float one foot, lose one colour). Never
  "forever" in line 1 when line 2 has a limit.
- **Line 2 = the limit = the permanent thing** ("Say it a hundred times, and the ground keeps you forever.").
- **The measure = what shows how far it went** (depth, height, wings, a counter if the idea has one). Every
  number in the story matches what we see, and the same count always looks the same on every person: if 11
  times is waist deep for one, it is waist deep for all. Check it against your own numbers before writing.
- **Nobody in the story is past the limit and still here.** Examples sit below the limit, or are gone.
- **The loophole is a rule detail said early** (Grandma's line at ~35%), and the twist uses EXACTLY that detail,
  in the same words. The hero does the loophole thing on screen, and the counter or the effect proves it.
- **The ending is the rule applied to the person who seemed safe** (the mayor at 0 finally does it): one short
  consequence, no explanation.

Before writing, fill `/workspace/town/<name>/logic.txt` (town.py story checks it is there):

```
IDEA: 24 D (promises -> sorrys; the ground keeps the ones you don't mean)
EACH TIME: you say sorry -> you sink one inch
LIMIT: 100 -> the ground keeps you forever
MEASURE: how deep you are; a counter of sorrys over every head (this idea uses one)
PEOPLE: Hale 11 (waist deep) | mayor 0 (tallest) | grandma 0 (says it daily, meant) | me 94 -> 98 -> 0 | Leo 3
LOOPHOLE: the ground only takes the ones you don't mean (said by grandma, line 14)
TWIST: I say one sorry I mean -> I pop out, counter 0 (line 41-42)
ENDING: mayor says it once -> waist height (callback to "tallest")
```

Then, after the script is written, read it once against logic.txt: every number and every effect must match.

## Kid-safe

Cartoon peril only: sinking, vanishing, being stuck, turned into something. No blood, gore, weapons on people,
real tragedies, real brands, real people or other creators' characters.

## Scorecard (0/1/2 each; write only at 15+ of 22)

1. Concrete: one picture explains the rule? 2. Deadly or forever in sentences 1-2? 3. The rule visible from the
first frame? 4. Loophole planted by 35%, used at the climax? 5. A villain or powerful person with a face?
6. Someone I love involved by 50%? 7. I'm on the losing end, exactly in the way that wins? 8. A turn at ~72% that
reframes? 9. Action climax? 10. Callback ending? 11. The engine can show every sentence?

## The 5-line test (for each candidate idea)

```
rule sentence:  In this town, ...
first picture:  what moves in the first second (who falls / sinks / flies, where)
at risk:        who I love, what happens to them / me
loophole:       the second rule, and how it wins
last line:      the callback
```

## Title

2-4 words or the rule itself: "Don't Say Sorry", "In This Town, Sorry Sinks You". One CAPS word at most.

## Example (STORY OK, 300 words, ~70 s)

Read it for the SHAPE (rule, limit, world examples, counter, me, loophole, turn, callback), then put it away.
`town.py story` FAILS a script that reuses its sentences or its people (Hale): your story has its own rule,
its own people (new names, jobs, ages), its own numbers, places and loophole. Do not copy its sentence frames
either ("He's the tallest man in town", "Nobody believes her", "That's when I realized something" once is fine;
the whole sequence is not).

> In this town, every time you say sorry, you sink one inch into the ground. Say it a hundred times, and the
> ground keeps you forever. Old Mister Hale tripped over a skateboard in 2009 and panicked. He said sorry eleven
> times. He still walks around at waist height. The mayor has never said it once. He's the tallest man in town.
> Everybody here has a counter floating over their head. Mine says ninety-four. I'm the kid who apologizes for
> everything. I say sorry to lamps. I say sorry to my own homework. My best friend Mia says I'll be gone by
> summer. My grandma says sorry to her cookie jar every single morning, and she has never sunk an inch. She says
> the ground only takes the ones you don't mean. Nobody believes her. Last night, my little brother Leo broke
> Mom's favorite lamp. Mom stormed in, furious. Leo pointed at me. And I did what I always do. Sorry.
> Ninety-five. Sorry. Ninety-six. I sank to my knees right there on the kitchen floor. Leo just stood there
> watching. At school, my counter hit ninety-eight. Kids lined up just to make me apologize. Mia pulled me out
> of the floor by my arms. That's when I realized something. Every sorry I ever said, I said so people would
> stop being mad. I never meant a single one. Grandma was right. That night, Leo came into my room. He was
> crying. He said, "It was me. I'm sorry." His counter didn't move. Not one inch. So I looked at my brother and
> told him the truth. "I'm sorry I never stood up for myself." The ground spat me out like a cork. My counter
> dropped to zero. Now I only say it when I mean it. And the mayor? He finally said sorry last week. He's waist
> height now.

Why it works: rule + forever in 2 sentences; 2 world examples with numbers (Mister Hale 2009, eleven times; the
mayor); a counter on screen; me at 94; grandma's loophole planted at 40%; the lamp scene makes it personal; the
counter ticks 95, 96, 98; the turn at 72% ("I never meant a single one") pays the loophole; the climax is one
meant sorry and the ground spits me out; the button calls back the mayor and "waist height". Every noun is
something the engine shows: a skateboard, lamps, homework, a cookie jar, the kitchen, the school, a bedroom.
