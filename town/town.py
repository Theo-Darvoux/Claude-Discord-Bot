#!/usr/bin/env python3
"""claude-bot: "In this town..." Roblox-style story videos, the bot's side (runs in the Bash sandbox).

The engine is Town Story Engine (MIT, github.com/CocajolaOffical/town-story-engine) in /opt/town-engine, read-only.
Every video lives in /workspace/town/<name>/. The GPU render runs outside the sandbox, through the Discord plugin's
town_render tool (it calls /opt/town/render.py). This script does everything else and always prints the next step.

    town.py status <name>          where the video is, and the exact next step (run it whenever unsure)
    town.py new <name>             after writing /workspace/town/<name>/script.txt: checks it, makes plan.json
    town.py story <name>           checks the script against the format's measured numbers
    town.py voice <name>           narrator voice + word timings (needs the script to pass `story`)
    town.py ref [topic]            what the engine can show: sets, verbs, faces, poses, props, cast, shots, signs
    town.py cast                   the characters (picture: /opt/town-engine/assets/cast_lineup.jpg)
    town.py lint <name>            checks plan.json (names, words, places, hook) and runs the engine's staging check
    town.py words <name> <beat>    the words of one beat with their numbers (for "at": "wN")
"""
import json
import os
import re
import subprocess
import sys

ENGINE = os.environ.get("TOWN_ENGINE", "/opt/town-engine")
CLIPS = os.environ.get("TOWN_CLIPS", "/workspace/town")
os.environ["TOWN_CLIPS"] = CLIPS
os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
# story.py (the engine's stub) imports plan_story from ../../tools, which only exists inside the engine folder
os.environ["PYTHONPATH"] = os.path.join(ENGINE, "bounce", "tools")
sys.path[:0] = [os.path.join(ENGINE, "bounce", "core"), os.path.join(ENGINE, "bounce", "tools")]

WPM = 260               # the hits: 244-282 words a minute (median 259)
MIN_WORDS, MAX_WORDS = 200, 420      # ~45 s to ~95 s at that pace
NAME_RE = re.compile(r"^[a-z0-9_]{1,40}$")

# Rules everyone has already used (tutorials and the biggest channels): never as the main rule.
CLICHES = [
    (r"\blie\w*\b.*\b(shrink|smaller|shorter)", "every lie makes you shrink"),
    (r"\b(shrink|smaller|shorter)\b.*\blie", "every lie makes you shrink"),
    (r"\bsecrets?\b.*\bmice\b", "secrets turn into mice"),
    (r"\bnose\b.*\bgrow", "your nose grows when you lie"),
    (r"\bfloor is lava\b", "the floor is lava"),
    (r"\beverybody\b.*\bpartying\b.*\bexcept me\b", "huss huss huss (the original meme itself)"),
    (r"\bsays? your name\b.*\bfall", "someone says your name, you fall (the engine's demo)"),
]
# Words the engine cannot show (no model): a sentence naming one gets a picture that does not match it.
UNSHOWABLE = re.compile(r"\b(dogs?|cats?|puppy|puppies|kittens?|birds?|fish|horses?|cows?|animals?|pets?|cars?|trucks?|"
                        r"vans?|taxi|trains?|planes?|airplanes?|boats?|ships?|helicopters?|mailbox(es)?|plants?|flowers?|"
                        r"rain|snowing|storm|fire|flames?|water|pool|river|ocean|beach|sea|lake|carpet|elevator|"
                        r"computer|laptop|tv|television|guns?|swords?|blood)\b", re.I)
ABBREV = re.compile(r"\b(Mr|Mrs|Ms|Dr|St|Jr|Sr)\.")
MORAL = re.compile(r"\b(lesson|learned that|the moral|follow for|subscribe|like and|part 2|comment)\b", re.I)

# French videos ("Dans cette ville, ..."): the same checks, French words
LANG = {
    "en": dict(
        opening=r"^(In this (town|world|school|family|house|city|village)),",
        opening_msg='the first words must be "In this town," (or "In this world,")',
        cliches=CLICHES, unshowable=UNSHOWABLE, abbrev=ABBREV,
        abbrev_msg="write it out (Mister, Missus, Doctor)", moral=MORAL,
        trigger=r"\b(yawn|sneez|blink|cough|hiccup|burp|smell|sniff|dream|think|feel|wink|whistl|sing|laugh)",
        effect=r"\b(sink|sank|sunk|fall|fell|float|fly|flies|flew|vanish|disappear|gone|poof|turn(s|ed)? into|"
               r"drop|land|belly|follow|bug|wings|antenna|counter|launch)",
        forever=r"\b(forever|for good|gone|never come back)\b",
        limit=r"\b(\w+ times|twice|hundredth|\w+th time)\b",
        first_person=r"\b(I|my|me|I'm|I've|I'd|mine)\b",
        numbers=r"\b\d+\b|\b(one|two|three|four|five|six|seven|eight|nine|ten|hundred|thousand)\b",
        props_hint="a lamp, a cookie jar, homework, a bike, a skateboard..."),
    "fr": dict(
        opening=r"^(Dans (cette|ce|cet) (ville|monde|école|famille|maison|village|pays|quartier|collège)),",
        opening_msg='les premiers mots doivent être "Dans cette ville," (ou "Dans ce monde,")',
        cliches=[(r"\bmen(s|t|ti|tir|songe)\w*\b.*\b(rétréci|rapetiss|plus petit)", "chaque mensonge te rétrécit"),
                 (r"\bnez\b.*\b(pousse|grandit)", "ton nez pousse quand tu mens"),
                 (r"\bsecrets?\b.*\bsouris\b", "les secrets deviennent des souris"),
                 (r"\bsol est de la lave\b", "le sol est de la lave"),
                 (r"\btout le monde\b.*\bfait la fête\b.*\bsauf moi\b", "huss huss huss (le meme lui-même)")],
        unshowable=re.compile(r"\b(chiens?|chiots?|chats?|chatons?|oiseaux|oiseau|poissons?|chevaux|cheval|vaches?|"
                              r"animaux|animal|voitures?|camions?|camionnettes?|taxis?|trains?|avions?|bateaux|bateau|"
                              r"hélicoptères?|boîtes? aux lettres|plantes?|fleurs?|pluie|pleut|orage|feu|flammes?|eau|"
                              r"piscine|rivière|océan|plage|mer|lac|tapis|ascenseur|ordinateurs?|télé|télévision|"
                              r"pistolets?|fusils?|épées?|sang)\b", re.I),
        abbrev=re.compile(r"\b(M|Mme|Mlle|Dr|St|Ste|Mr)\."),
        abbrev_msg="écris-le en entier (Monsieur, Madame, Docteur)",
        moral=re.compile(r"\b(leçon|j'ai appris|la morale|abonne|like|partie 2|commente|commentaire|écris oui)\b", re.I),
        trigger=r"\b(bâill|étern|cligne|touss|hoquet|renifl|rêv|pens|chant|siffl|clin d)",
        effect=r"\b(enfonc|coul|tomb|flott|vol|envol|dispar|transform|devien|atterri|ventre|suis|suit|suiv|insecte|"
               r"ailes|antenne|compteur|décoll|lévit|monte|soulev|poof|pouf)",
        forever=r"\b(pour toujours|à jamais|plus jamais|pour de bon)\b",
        limit=r"\b(\w+ fois|centième|\w+ième fois)\b",
        first_person=r"(?i)\b(je|moi|mon|ma|mes|me)\b|\bj['’]",
        numbers=r"\b\d+\b|\b(un|une|deux|trois|quatre|cinq|six|sept|huit|neuf|dix|vingt|cent|mille)\b",
        props_hint="une lampe, un bocal à cookies, des devoirs, un vélo, un skateboard..."),
}


def lang_of(text):
    """fr when the story opens like the French hits ("Dans cette ville,"), else en."""
    return "fr" if re.match(r"\s*Dans (cette|ce|cet) ", text or "") else "en"


def french_typography(text):
    """French spacing puts a space before ! ? : ; and inside « »: each would become a lone "word" for the voice
    timing and the captions. Glue them and use plain quotes."""
    text = text.replace("«", '"').replace("»", '"').replace("\u00a0", " ").replace("\u202f", " ")
    parts = text.split('"')
    if len(parts) % 2 == 1:                       # paired quotes: strip the spaces just inside each pair
        for i in range(1, len(parts), 2):
            parts[i] = parts[i].strip()
        text = '"'.join(parts)
    text = re.sub(r'\s+([!?:;])', r"\1", text)
    return text


def die(msg):
    print("ERROR: " + msg)
    sys.exit(1)


def clip(name):
    if not name or not NAME_RE.match(name):
        die("the video name must be lowercase letters, digits and _ (max 40), e.g. shadow_rule")
    return os.path.join(CLIPS, name)


def read(path, default=None):
    try:
        return open(path, encoding="utf8").read()
    except OSError:
        return default


def sentences(text):
    return [s.strip() for s in re.findall(r"[^.!?]+[.!?\"]*", text) if s.strip()]


def words_of(text):
    return re.findall(r"[^\W_]+(?:['’-][^\W_]+)*", text)


def run_engine(*args):
    """Runs an engine command; prints its output minus the engine's own "next:" hints (this script gives the next
    step) and explains the alignment count."""
    r = subprocess.run([sys.executable, os.path.join(ENGINE, "make_video.py")] + list(args), cwd=ENGINE,
                       capture_output=True, text=True)
    for line in (r.stdout + r.stderr).splitlines():
        if line.startswith("next:") or "make_video.py" in line and "python" in line:
            continue
        m = re.search(r"unaligned (\d+)", line)
        if m:
            line += "   (unaligned = words the aligner could not place exactly; under 10 is fine)"
        print(line)
    return r


# ------------------------------------------------------------------ story check

def example_story():
    """The example script in story.md (the originality check compares against it)."""
    for p in ("/opt/town/skill/story.md", os.path.join(os.path.dirname(os.path.abspath(__file__)), "skill",
                                                       "in-this-town", "story.md")):
        t = read(p)
        if t and "> In this town" in t:
            i = t.index("> In this town")
            j = t.find("\n\n", i)
            return " ".join(l[2:] if l.startswith("> ") else l for l in t[i:j if j > 0 else None].splitlines())
    return ""


def story_problems(text):
    """(fails, warnings, facts) for a script."""
    fails, warns = [], []
    text = re.sub(r"\s+", " ", text).strip()
    lang = lang_of(text)
    L = LANG[lang]
    sents = sentences(text)
    n = len(words_of(text))
    secs = n / WPM * 60
    facts = dict(words=n, seconds=round(secs), sentences=len(sents))
    if not text:
        return ["script.txt is empty"], [], facts
    ex = example_story() if lang == "en" else ""
    if ex:
        def grams(t):
            w = [x.lower() for x in words_of(t)]
            return {tuple(w[i:i + 4]) for i in range(len(w) - 3)}
        mine, theirs = grams(text), grams(ex)
        shared = len(mine & theirs) / max(1, len(mine))
        if shared > 0.08:
            fails.append("%d%% of the script's word groups come from story.md's example: the example shows the SHAPE "
                         "only. Write your own world examples, people, numbers and sentences (new names, new jobs, "
                         "new places, a different loophole)" % round(100 * shared))
        for nm in ("Hale", "Fogg"):
            if re.search(r"\b%s\b" % nm, text):
                fails.append('"%s" is the example\'s character: invent your own people' % nm)
    if not re.match(L["opening"], text):
        fails.append(L["opening_msg"])
    if sents:
        n1 = len(words_of(sents[0]))
        if n1 > 16:
            fails.append("the first sentence has %d words: 16 at most, the rule AND what it does to you" % n1)
    if n < MIN_WORDS:
        fails.append("%d words is too short (%d s): write %d-%d words (60-90 s). Hits are long stories, never slow "
                     "talk: add world examples, an escalation, a twist" % (n, secs, 260, 390))
    if n > MAX_WORDS:
        fails.append("%d words is too long for one render (%d s): cut to %d at most" % (n, secs, MAX_WORDS))
    for m in sorted(set(x.group(0) for x in L["abbrev"].finditer(text))):
        fails.append('"%s" splits the sentence in two (a dot ends a beat): %s' % (m, L["abbrev_msg"]))
    for m in sorted(set(x.group(0).lower() for x in L["unshowable"].finditer(text))):
        fails.append('"%s": the engine has no model for it, so the picture cannot show it. Swap it for something on '
                     'town.py ref props / sets (%s)' % (m, L["props_hint"]))
    longs = [s for s in sents if len(words_of(s)) > 22]
    for s in longs[:3]:
        fails.append("sentence too long (%d words, 22 max; one sentence = one picture beat): %s"
                     % (len(words_of(s)), s[:90]))
    lower = text.lower()
    for pat, label in L["cliches"]:
        if re.search(pat, lower[:400]):
            fails.append('the rule is a cliché everybody already made ("%s"): invent your own' % label)
    first = sents[0].lower() if sents else ""
    if re.search(L["trigger"], first):
        fails.append("the rule's trigger cannot be seen in the picture (no yawn, sneeze, blink, cough, smell, dream, "
                     "think or feel in the engine): pick a trigger from story.md \"Make the rule showable\"")
    if not re.search(L["effect"], first):
        warns.append("the first sentence's effect is not one the engine shows well (sink, fall, float/fly, vanish, "
                     "turn into, drop, follow...): see story.md \"Make the rule showable\"")
    if len(sents) > 1 and re.search(L["forever"], sents[0].lower()) and re.search(L["limit"], sents[1].lower()):
        fails.append("line 1 makes the rule permanent at once (\"forever\"), but line 2 gives a limit in times: they "
                     "contradict. Line 1 = a SMALL step each time (sink one inch, float one foot, lose one shade), "
                     "line 2 = what happens at the limit (forever). See story.md \"Rule logic\"")
    fp = len(re.findall(L["first_person"], text))
    if fp < 4:
        warns.append("almost no first person (%d): the hits are told by the hero, \"I\" (97%% of the top)" % fp)
    if sents and L["moral"].search(sents[-1]):
        fails.append("the last sentence is a moral or a call to action: end on a concrete callback to the first line")
    if sents and len(sents) >= 3:
        first = set(w.lower() for w in words_of(sents[0]) if len(w) > 3)
        last = set(w.lower() for w in words_of(" ".join(sents[-2:])) if len(w) > 3)
        if not first & last:
            warns.append("the ending shares no word with the first sentence: the hits close the loop "
                         "(44 of 58 call back the first line)")
    nums = len(re.findall(L["numbers"], lower))
    if nums < 2:
        warns.append("no concrete numbers: the hits use exact absurd details (\"the bell hasn't rung since 1987\")")
    if n and len(sents) and n / len(sents) < 5:
        warns.append("sentences average %.1f words: too choppy, aim for 6-9" % (n / len(sents)))
    if '"' in text or "“" in text or "«" in text:
        warns.append("quoted lines are said by the same narrator: keep them short")
    return fails, warns, facts


def cmd_story(name, quiet=False):
    d = clip(name)
    text = read(os.path.join(d, "script.txt"))
    if text is None:
        die("no script yet: write the story to %s/script.txt (one paragraph, plain text), then run "
            "town.py story %s" % (d, name))
    fails, warns, f = story_problems(text)
    logic = read(os.path.join(d, "logic.txt"))
    need = ("IDEA", "EACH TIME", "LIMIT", "MEASURE", "PEOPLE", "LOOPHOLE", "TWIST", "ENDING")
    if logic is None:
        fails.append("no %s/logic.txt: write the rule's logic first (story.md \"Rule logic\": %s)" % (d, ", ".join(need)))
    else:
        miss = [k for k in need if not re.search(r"^\s*" + k + r"\s*:", logic, re.M | re.I)]
        if miss:
            fails.append("logic.txt has no %s line (story.md \"Rule logic\")" % ", ".join(miss))
        m = re.search(r"^\s*IDEA\s*:\s*(\d+)", logic, re.M | re.I)
        if m:
            for other in sorted(os.listdir(CLIPS)):
                lo = read(os.path.join(CLIPS, other, "logic.txt")) or ""
                mo = re.search(r"^\s*IDEA\s*:\s*(\d+)", lo, re.M | re.I)
                if other != name and mo and mo.group(1) == m.group(1):
                    fails.append("idea %s of ideas.md is already the video \"%s\": pick an idea nobody used"
                                 % (m.group(1), other))
        elif "IDEA" not in miss:
            warns.append("the IDEA line has no number from ideas.md (\"IDEA: 24 D ...\")")
    print("script: %d words, %d sentences, about %d s at %d words a minute" % (f["words"], f["sentences"],
                                                                                f["seconds"], WPM))
    for m in fails:
        print("FAIL  " + m)
    for m in warns:
        print("warn  " + m)
    if not fails:
        print("STORY OK" + (" (read the warnings: fix them if you can)" if warns else ""))
    return not fails


# ------------------------------------------------------------------ new / voice

def cmd_new(name):
    d = clip(name)
    if not os.path.exists(os.path.join(d, "script.txt")):
        die("write the story first: %s/script.txt" % d)
    if not cmd_story(name):
        die("fix the script (FAIL lines above), then run town.py new %s again" % name)
    text = re.sub(r"\s+", " ", read(os.path.join(d, "script.txt"))).strip()
    lang = lang_of(text)
    if lang == "fr":
        text = french_typography(text)
    open(os.path.join(d, "script.txt"), "w", encoding="utf8").write(text)
    open(os.path.join(d, "lang.txt"), "w", encoding="utf8").write(lang + "\n")
    pp = os.path.join(d, "plan.json")
    if os.path.exists(pp):
        old = json.load(open(pp, encoding="utf8"))
        if [b.get("text") for b in old.get("beats", [])] != sentences(text):
            os.replace(pp, pp + ".old")
            print("the script changed: the old plan is kept as plan.json.old")
    r = run_engine("new", name, "--text", text)
    if r.returncode:
        die("the engine could not start the video")
    print("NEXT: python3 /opt/town/town.py voice %s" % name)


def cmd_voice(name):
    d = clip(name)
    if not cmd_story(name):
        die("fix the script first")
    n = len(words_of(read(os.path.join(d, "script.txt"))))
    target = round(n / WPM * 60, 1)
    redo = "--redo" if os.path.exists(os.path.join(d, "timings.json")) else None
    r = run_engine(*(["voice", name, "--target", str(target)] + ([redo] if redo else [])))
    if r.returncode:
        die("no voice: the engine output above says why (Kokoro runs offline; the Microsoft fallback needs the internet)")
    tm = json.load(open(os.path.join(d, "timings.json")))
    wpm = len(tm["words"]) / tm["duration"] * 60
    print("voice: %.1f s, %d words a minute (hits: 244-282)" % (tm["duration"], wpm))
    print("NEXT: stage plan.json (SKILL.md step 4), then python3 /opt/town/town.py lint %s" % name)


# ------------------------------------------------------------------ catalogue (what the engine can show)

def catalogue():
    import propinfo
    import setinfo
    # the engine's own story sets (maze, map room) are not for new stories
    sets = {k: dict(use=re.sub(r"\s*\([^)]*Cootie[^)]*\)?", "", v.get("use", "")), stage=v.get("stage"),
                    look=v.get("look"))
            for k, v in setinfo.SETS.items() if not k.startswith(("maze_", "map_room"))}
    faces = sorted(f[:-4] for f in os.listdir(os.path.join(ENGINE, "assets", "generated", "faces")) if f.endswith(".png"))
    src = read(os.path.join(ENGINE, "bounce", "moves", "act.py"))
    i = src.index("POSES = {")
    poses = re.findall(r'^    "([a-z_]+)"', src[i:src.index("\n}\n", i)], re.M) + ["tada", "ta-da", "carry"]
    hand = [k for k, v in propinfo.PROPS.items() if v.get("hand")]
    placed = [k for k, v in propinfo.PROPS.items() if not v.get("hand")]
    base = os.path.join(ENGINE, "assets", "avatars_classic")
    cast = {}
    for n in sorted(os.listdir(base)):
        if os.path.exists(os.path.join(base, n, "avatar.json")):
            spec = os.path.join(ENGINE, "avatars_classic", n + ".json")
            cast[n] = json.load(open(spec, encoding="utf8")).get("role", "") if os.path.exists(spec) else ""
    return dict(sets=sets, faces=faces, poses=poses, hand=hand, placed=placed, seats=propinfo.SEATS,
                surfaces=getattr(propinfo, "SURFACES", {}), cast=cast)


VERBS = {
    # verb: (required keys, help)
    "walk": (["to"], '{"to": [x, y]} walks there (4-6 studs a second); "stop": false keeps going'),
    "run": (["to"], '{"to": [x, y]} runs there'),
    "scurry": (["to"], '{"to": [x, y]} small panicked steps'),
    "carry": (["to"], '{"to": [x, y]} walks with arms forward'),
    "fall": ([], 'falls flat, the IMPACT lands on "at"; "face", "direction": 1 forward / -1 back'),
    "fall_back": ([], "falls on the back"),
    "drop": ([], 'falls out of the sky and lands on "at"; "height" (8)'),
    "slide": ([], 'slides along after a fall; "dist" (6)'),
    "backwards": ([], 'steps back scared; "dist" (5), "dur"'),
    "get_up": ([], "gets up after a fall"),
    "help_up": (["target"], '{"target": "mia"} helps someone up'),
    "jump": ([], '"dx", "dy", "height"'),
    "hop": ([], "a happy little hop"),
    "pose": (["pose"], '{"pose": "facepalm", "face": "sad"} a body pose (see poses); "keep": true holds it'),
    "look": ([], '"turn" (degrees, + = their left), "nod"'),
    "nod": ([], "nods"),
    "shock": ([], "jumps back with a shocked face"),
    "wave": ([], '"side": "r"|"l", "face"'),
    "point": ([], '{"xy": [x, y]} points at a place or person; "face"'),
    "face": (["face"], '{"face": "scream"} changes the face (see faces)'),
    "turn": ([], '{"yaw": deg} turns the body (0 faces the camera side)'),
    "alive": ([], 'idle breathing until "until"'),
    "hide": ([], "disappears (no effect)"),
    "show": ([], "appears (no effect)"),
    "vanish": ([], "gone forever: a poof of sparkles"),
    "sink": ([], '{"to": depth} sinks into the floor (a pit appears); "by", "slam": true'),
    "pop": ([], "pops back out of the floor"),
    "hold": (["item"], '{"item": "phone", "until": "w9"} holds a hand prop (see props: hand)'),
    "selfie": ([], "phone up, flash"),
    "photo": ([], 'camera to the eye, flash; "target"'),
    "loop": ([], '{"kind": "scrub"|"stir"|"sharpen", "until"} repeated arm motion'),
    "sit": ([], '{"on": "chair2"|"bench1"|"bed"|"swing1"|"floor"} (seats: town.py ref seats)'),
    "stand": ([], "stands up from sitting"),
    "lie": ([], '{"on": "bed"} or {"x", "y", "z", "yaw"} lies on the back'),
    "sleep": ([], '{"on": "bed"} sleeps (closed eyes, breathing)'),
    "eat": ([], '{"item": "cookie", "until": "w9"} eats'),
    "ride": (["to"], '{"to": [x, y], "until"} rides a bike there'),
    "give": (["to"], '{"to": "mia", "item": "cookie"} hands something over'),
    "hug": (["to"], '{"to": "mom", "until"} hug'),
    "high_five": (["to"], '{"to": "red"} high five'),
    "draw": ([], 'marker circles; "on": person'),
    "scoop": (["target"], '{"target": "lily"} lifts someone into their arms'),
    "fly": ([], '{"h": 5} hovers in the air'),
    "land": ([], "lands after flying"),
    "bug": ([], '{"to": 1 spots | 2 antennae | 3 wings} bug transformation'),
    "cure": ([], "removes bug stages (sparkle)"),
    "sfx": (["name"], '{"name": "ding", "gain": 0.6} a sound effect, no "who" (names: town.py ref sounds)'),
    "turkey": (["id"], 'poofs into creature "id" from the beat\'s "turkeys" list'),
    "unturkey": (["id"], "pops back from creature id"),
    "rock_race": (["to"], "rocking chair race"),
}
SFX = ["whoosh", "pop", "sparkle", "ding", "boing", "thud", "sad", "rise", "fall", "tick", "fire_alarm", "bus_pass",
       "punch", "punch_light", "hit_soft", "hit_soft_light", "bodyfall", "metal", "metal_heavy", "plate", "door_open",
       "door_close", "wood_knock", "ui_error", "ui_confirm", "ui_pop", "ui_glitch", "ui_question", "ui_drop", "cloth",
       "bird"]

REF = {
    "rules": """COORDINATES: studs (an adult is ~5.5 tall). Actors act around (0, 0) inside the set's stage box.
The camera side is +y: yaw 0 = facing the camera, -90 = facing +x (screen right), 90 = facing -x (screen left),
180 = back to camera (never). Two people talking: [-2.5, 0.5, -40] (left one, turned right) and [2.5, 0.5, 40].
Keep 3.5+ studs between people side by side, 5+ for falls. Nobody outside the stage box.
TIMING: "at": "wN" = the start of word N of THIS beat (0-based, see town.py words <name> <beat>),
"w3+0.2" / "w3-0.1" offsets in seconds, or a number = seconds from the beat start.""",
    "beat": """A BEAT = one sentence of the script, in order, its "text" copied exactly. Keys:
  "text": exact sentence          "set": a set name (town.py ref sets); any set + "_night" = night version
  "place": {"role": [x, y, yaw]}  everyone in the beat (a 4th value = already sunk this deep)
  "do": [{"who": role, "do": verb, "at": "wN", ...}]   actions (town.py ref verbs)
  "signs": [{"text": "DAY 3", "over": role | "pos": [x,y,z], "show": "w2", "hide": "w8", "color": "#ef4444"}]
           floating text panel: the RULE ON SCREEN (counters, names, "ILLEGAL"): use it in many beats
  "props": [{"prop": "cookie_jar", "on": "dining_table"} | {"prop": "bike", "pos": [x, y, 0], "yaw": 30,
             "name": "the word the line uses", "show": "w2", "hide": "w9", "path": [["w1", x, y, yaw], ...]}]
  "life": [walkers, groups]       background extras ([0, 0] = nobody); default from the set
  "look": "day"|"night"|"dusk"|"room"|"hall"|"hall_night"      light override
  "shots": [...] ONLY to fix a problem (automatic otherwise): town.py ref shots
  "bus": "w2" a school bus drives past (school_front)   "sfx": [["boing", "w3", 0.6]]
  "flying": {"role": 5} starts in the air   "bugs": {"role": 2} starts at that bug stage
  "not_shown": {"word": "why"} waive a PICTURE problem for a word that cannot be shown
TOP LEVEL: {"cast": {"role": "avatar"}, "beats": [...]}. Roles are lowercase story names (me, mia, dad);
avatars are from town.py cast. The narrator "I" is a role too (e.g. "me": "red").""",
    "shots": """Shots are automatic (a cut every <= 2.2 s, size and angle variety, follow on walkers, low kick on
falls, punch on reactions). Add "shots" only to fix what lint or the stills show:
  {"at": "w0", "on": role | {"x": 0, "y": 0}, "size": "wide"|"medium"|"close"|"xclose",
   "height": "ground"|"chest"|"shoulder"|"high"|"top", "az": degrees around the subject (0 = in front, keep
   within -40..40 so the face shows), "follow": true (for walkers)}
  ground = low angle looking up (sunk people, falls), chest = default, high/top = from above (crowds).
  Avoid "prop:..." shots indoors: the camera can end up inside a wall.""",
}


def cmd_ref(topic=None):
    c = catalogue()
    out = []
    want = lambda t: topic in (None, "all", t)  # noqa: E731
    if want("rules"):
        out += ["== rules", REF["rules"], ""]
    if want("beat"):
        out += ["== beat (plan.json format)", REF["beat"], ""]
    if want("sets"):
        out.append("== sets (name | use | stage box x0,y0,x1,y1)")
        for k, v in c["sets"].items():
            out.append("  %-18s %s | stage %s" % (k, v["use"][:95], v["stage"]))
        out.append("")
    if want("verbs"):
        out.append("== verbs (\"do\")")
        for k, (req, h) in VERBS.items():
            out.append("  %-10s %s" % (k, h))
        out.append("")
    if want("sounds"):
        out += ["== sounds (\"sfx\" verb, beat \"sfx\": [[name, \"wN\", gain]], sign \"sfx\")", "  " + " ".join(SFX),
                "  falls, steps, sits, doors already make their own sound: add sfx for rule moments (ding on a counter,",
                "  boing on a bounce, sad on a loss, rise on a reveal, ui_error on a rule broken)", ""]
    if want("faces"):
        out += ["== faces", "  " + " ".join(c["faces"]), ""]
    if want("poses"):
        out += ["== poses", "  " + " ".join(c["poses"]), ""]
    if want("props"):
        out += ["== props: hand (hold/eat/give)", "  " + " ".join(c["hand"]),
                "== props: placed (\"props\" list)", "  " + " ".join(c["placed"]), ""]
    if want("seats"):
        out.append("== seats (sit on) and surfaces (props on)")
        for s, d in c["seats"].items():
            out.append("  %-14s seats: %s" % (s, " ".join(d)))
        for s, d in c["surfaces"].items():
            out.append("  %-14s surfaces: %s" % (s, " ".join(d)))
        out.append("  any set: \"floor\"")
        out.append("")
    if want("cast"):
        out.append("== cast (avatar: role) picture: %s/assets/cast_lineup.jpg" % ENGINE)
        for k, v in c["cast"].items():
            out.append("  %-12s %s" % (k, v))
        out.append("")
    if want("shots"):
        out += ["== shots", REF["shots"], ""]
    print("\n".join(out))


def cmd_cast():
    cmd_ref("cast")


# ------------------------------------------------------------------ lint

INDOOR = {"bedroom", "school_hall", "school_hall_night", "cafeteria", "dining_room", "doctor_office", "map_room"}


def lint_plan(d, c):
    """List of problems in plan.json (each a full sentence with the fix)."""
    probs = []
    try:
        p = json.load(open(os.path.join(d, "plan.json"), encoding="utf8"))
    except (OSError, ValueError) as e:
        return ["plan.json cannot be read (%s): it must be valid JSON" % e]
    text = re.sub(r"\s+", " ", read(os.path.join(d, "script.txt"), "")).strip()
    sents = sentences(text)
    beats = p.get("beats") or []
    cast = p.get("cast") or {}
    if not cast:
        probs.append('"cast" is empty: map every role to an avatar, e.g. {"me": "red", "mom": "mom"}')
    for role, av in cast.items():
        if av not in c["cast"]:
            probs.append('cast "%s": no avatar "%s" (town.py cast)' % (role, av))
        if role != role.lower() or " " in role:
            probs.append('cast role "%s": use lowercase, no spaces' % role)
    if [b.get("text") for b in beats] != sents:
        probs.append("the beats' texts must be the script's sentences, in order, copied exactly (%d sentences, %d "
                     "beats). Run town.py new <name> again after changing script.txt" % (len(sents), len(beats)))
    sets = set(c["sets"])
    faces, poses = set(c["faces"]), set(c["poses"])
    hand, placed = set(c["hand"]), set(c["placed"])
    for i, b in enumerate(beats):
        tag = "beat %d (%s)" % (i, (b.get("text") or "")[:40])
        nw = len(words_of(b.get("text", "")))
        st = b.get("set", "")
        base = st[:-6] if st.endswith("_night") else st
        if base not in sets and st not in sets:
            probs.append('%s: unknown set "%s" (town.py ref sets)' % (tag, st))
        place = b.get("place") or {}
        stage = (c["sets"].get(st) or c["sets"].get(base) or {}).get("stage")
        if not place and not b.get("followers"):
            probs.append("%s: nobody is placed: add \"place\" with the people this line is about" % tag)
        seated = {a.get("who") for a in b.get("do") or [] if a.get("do") in ("sit", "lie", "sleep")}
        for role, pos in place.items():
            if role not in cast:
                probs.append('%s: "%s" is placed but not in "cast"' % (tag, role))
            if not isinstance(pos, list) or len(pos) < 3:
                probs.append("%s: place of %s must be [x, y, yaw]" % (tag, role))
                continue
            x, y, yaw = pos[:3]
            if stage and role not in seated and not (stage[0] - 1 <= x <= stage[2] + 1 and stage[1] - 1 <= y <= stage[3] + 1):
                probs.append("%s: %s at (%s, %s) is outside the %s stage %s" % (tag, role, x, y, st, stage))
            if abs(((yaw + 180) % 360) - 180) > 135:
                probs.append("%s: %s has their back to the camera (yaw %s): use -120..120" % (tag, role, yaw))
        standing = {r: list(v) for r, v in place.items() if isinstance(v, list) and len(v) >= 3 and r not in seated}
        for a in b.get("do") or []:            # someone who walks in counts where they end up
            if a.get("do") in ("walk", "run", "scurry", "carry") and a.get("who") in standing and \
                    isinstance(a.get("to"), list) and len(a["to"]) >= 2:
                standing[a["who"]][:2] = a["to"][:2]
        xs = [v[0] for v in standing.values()]
        if len(xs) > 1 and max(xs) - min(xs) > 8.5:
            probs.append("%s: the people span %.1f studs left to right: the picture is vertical, so they will be tiny "
                         "or cut. Keep everyone within 8 studs (pairs x -2 / 2, trios -4 / 0 / 4); leave out "
                         "people the line is not about" % (tag, max(xs) - min(xs)))
        for ra, va in standing.items():
            for rb, vb in standing.items():
                if ra < rb and abs(va[0] - vb[0]) < 1.6 and abs(va[1] - vb[1]) > 1.2:
                    probs.append("%s: %s and %s stand one behind the other (same x): the front one hides the back one. "
                                 "Put them side by side, same y" % (tag, ra, rb))
        if len(standing) > 3:
            probs.append("%s: %d people standing: 3 at most in one beat (a crowd = \"life\" extras or a \"followers\" "
                         "block)" % (tag, len(standing)))
        roles = list(place)
        for a_ in range(len(roles)):
            for b_ in range(a_ + 1, len(roles)):
                pa, pb = place[roles[a_]], place[roles[b_]]
                if isinstance(pa, list) and isinstance(pb, list) and len(pa) >= 2 and len(pb) >= 2:
                    if ((pa[0] - pb[0]) ** 2 + (pa[1] - pb[1]) ** 2) ** 0.5 < 3.5:
                        probs.append("%s: %s and %s stand %.1f studs apart: 4 between centres (arms touch below that; Framing table)" % (
                            tag, roles[a_], roles[b_], ((pa[0] - pb[0]) ** 2 + (pa[1] - pb[1]) ** 2) ** 0.5))
        for k, act in enumerate(b.get("do") or []):
            v = act.get("do")
            if v not in VERBS:
                probs.append('%s: unknown verb "%s" (town.py ref verbs)' % (tag, v))
                continue
            if v != "sfx":
                if act.get("who") not in place:
                    probs.append('%s: "%s" does "%s" but is not in this beat\'s "place"' % (tag, act.get("who"), v))
            for req in VERBS[v][0]:
                if req not in act:
                    probs.append('%s: verb "%s" needs "%s" (%s)' % (tag, v, req, VERBS[v][1]))
            at = act.get("at", 0)
            if isinstance(at, str):
                m = re.match(r"w(\d+)\s*([+-]\s*[\d.]+)?$", at.strip())
                if not m:
                    probs.append('%s: "at": "%s" must look like "w3" or "w3+0.2"' % (tag, at))
                elif int(m.group(1)) >= nw:
                    probs.append('%s: "at": "%s" but this line has only %d words (w0..w%d)' % (tag, at, nw, nw - 1))
            for key in ("until",):
                u = act.get(key)
                if isinstance(u, str) and re.match(r"w(\d+)", u) and int(re.match(r"w(\d+)", u).group(1)) >= nw:
                    probs.append('%s: "%s": "%s" but this line has only %d words' % (tag, key, u, nw))
            if v == "face" and act.get("face") not in faces:
                probs.append('%s: unknown face "%s" (town.py ref faces)' % (tag, act.get("face")))
            if act.get("face") and v != "face" and act["face"] not in faces:
                probs.append('%s: unknown face "%s" in %s' % (tag, act["face"], v))
            if v == "pose" and isinstance(act.get("pose"), str) and act["pose"] not in poses:
                probs.append('%s: unknown pose "%s" (town.py ref poses)' % (tag, act.get("pose")))
            if v in ("hold", "eat", "give") and act.get("item") and act["item"] not in hand:
                probs.append('%s: "%s" is not a hand prop (town.py ref props)' % (tag, act["item"]))
            if v in ("give", "hug", "high_five") and act.get("to") not in place:
                probs.append('%s: %s "to": "%s" is not placed in this beat' % (tag, v, act.get("to")))
            if v in ("help_up", "scoop") and act.get("target") not in place:
                probs.append('%s: %s "target": "%s" is not placed in this beat' % (tag, v, act.get("target")))
            if v == "sfx" and act.get("name") not in SFX:
                probs.append('%s: unknown sound "%s" (%s)' % (tag, act.get("name"), " ".join(SFX)))
            if v == "sit":
                on = act.get("on", "floor")
                seats = c["seats"].get(base, {})
                if on != "floor" and not on.startswith("swing") and on not in seats:
                    probs.append('%s: no seat "%s" in %s (seats: %s, or "floor")' % (
                        tag, on, st, " ".join(seats) or "none"))
        for pr in b.get("props") or []:
            if pr.get("prop") and pr["prop"] not in placed and pr["prop"] not in hand:
                probs.append('%s: unknown prop "%s" (town.py ref props)' % (tag, pr["prop"]))
            if pr.get("prop") and not pr.get("on") and not pr.get("pos"):
                probs.append('%s: prop "%s" needs "pos": [x, y, z] or "on": a surface' % (tag, pr["prop"]))
        for sg in b.get("signs") or []:
            if not sg.get("text"):
                probs.append("%s: a sign needs \"text\"" % tag)
            elif len(sg["text"]) > 18:
                probs.append('%s: sign "%s" is too long (18 characters max: it must read on a phone)' % (tag, sg["text"]))
            if sg.get("over") and sg["over"] not in place:
                probs.append('%s: sign over "%s", who is not placed' % (tag, sg["over"]))
        for sh in b.get("shots") or []:
            if sh.get("size") and sh["size"] not in ("wide", "medium", "close", "xclose"):
                probs.append('%s: shot size "%s" (wide medium close xclose)' % (tag, sh["size"]))
            if sh.get("height") and sh["height"] not in ("ground", "chest", "shoulder", "high", "top"):
                probs.append('%s: shot height "%s" (ground chest shoulder high top)' % (tag, sh["height"]))
            on = sh.get("on")
            if isinstance(on, str) and not on.startswith("prop:") and on not in place:
                probs.append('%s: shot "on": "%s" is not placed' % (tag, on))
    if beats:
        b0 = beats[0]
        moves = [a for a in b0.get("do") or [] if a.get("do") in ("run", "fall", "drop", "jump", "scurry", "sink",
                                                                  "vanish", "fly", "slide", "pop", "backwards",
                                                                  "turkey", "bug")]
        early = [a for a in moves if str(a.get("at", 0)) in ("0", "0.0", "w0", "w1", "w2")]
        if not early:
            probs.append("beat 0 is the HOOK: someone must move 2.5+ studs in the first second. Start the subject "
                         "RUNNING at \"at\": 0 (\"to\" 6+ studs away), then the rule's effect (sink, fall, vanish...) "
                         "on the rule word")
        for i, b in enumerate(beats):
            if b.get("set") in INDOOR:
                hs = [float(a.get("h", 5)) for a in b.get("do") or [] if a.get("do") == "fly"]
                hs += [float(v) for v in (b.get("flying") or {}).values()]
                if hs and max(hs) > 1.5:
                    probs.append("beat %d: flying %.1f studs high in %s: indoors at most 1.5 (the ceiling stops "
                                 "the camera: head cut, lamp in the face). Fly higher only outdoors (staging.md "
                                 "\"Floating / flying\")" % (i, max(hs), b.get("set")))
        from collections import Counter
        sets = Counter(b.get("set") for b in beats if b.get("set"))
        if len(beats) >= 20 and sets:
            top, n = sets.most_common(1)[0]
            if len(sets) < 3 or n > 0.6 * len(beats):
                probs.append("the video stays in %s for %d of %d beats (%d sets in all): hits change place every few "
                             "lines. Use 3-5 sets: each world example where it happens (school_front, school_hall, "
                             "park, a house...), home for family lines, the climax where the story says"
                             % (top, n, len(beats), len(sets)))
    return probs


def cmd_lint(name):
    d = clip(name)
    if not os.path.exists(os.path.join(d, "timings.json")):
        die("make the voice first: town.py voice %s" % name)
    probs = lint_plan(d, catalogue())
    for m in probs:
        print("PLAN  " + m)
    if probs:
        print("\n%d plan problem(s): fix them in plan.json, then run town.py lint %s again" % (len(probs), name))
        sys.exit(1)
    print("plan.json: names and words OK. Engine staging check:")
    r = subprocess.run([sys.executable, os.path.join(ENGINE, "make_video.py"), "check", name], cwd=ENGINE,
                       capture_output=True, text=True)
    out = r.stdout + (("\n" + r.stderr[-3000:]) if r.returncode else "")
    print(out.strip())
    if r.returncode:
        print("\nThe engine crashed on this plan: read the last error line, fix plan.json, lint again.")
        sys.exit(1)
    m = re.search(r"(\d+) problem\(s\)", out)
    if m and int(m.group(1)) == 0:
        print("\nLINT OK. NEXT: town_render tool with mode \"stills\" (name %s)" % name)
        open(os.path.join(d, ".lint_ok"), "w").write(str(os.path.getmtime(os.path.join(d, "plan.json"))))
    else:
        print("\nFix every problem above in plan.json (tags: SKILL.md step 5), then run town.py lint %s again" % name)
        sys.exit(1)


def cmd_words(name, beat):
    d = clip(name)
    p = json.load(open(os.path.join(d, "plan.json"), encoding="utf8"))
    b = p["beats"][int(beat)]
    print("beat %s: %s" % (beat, b["text"]))
    print("  " + "  ".join("w%d=%s" % (k, w) for k, w in enumerate(words_of(b["text"]))))


# ------------------------------------------------------------------ status: the next step, always

def cmd_status(name):
    d = clip(name)
    has = lambda f: os.path.exists(os.path.join(d, f))  # noqa: E731
    mt = lambda f: os.path.getmtime(os.path.join(d, f)) if has(f) else 0  # noqa: E731
    print("video %s in %s" % (name, d))
    if not has("script.txt"):
        print("NEXT: SKILL.md step 1-2: write the story to %s/script.txt" % d)
        return
    fails, _, f = story_problems(read(os.path.join(d, "script.txt")))
    print("script: %d words, ~%d s" % (f["words"], f["seconds"]))
    if fails:
        print("NEXT: fix the script (python3 /opt/town/town.py story %s)" % name)
        return
    if not has("plan.json"):
        print("NEXT: python3 /opt/town/town.py new %s" % name)
        return
    if not has("timings.json") or mt("timings.json") < mt("script.txt"):
        print("NEXT: python3 /opt/town/town.py voice %s" % name)
        return
    p = json.load(open(os.path.join(d, "plan.json"), encoding="utf8"))
    unstaged = [i for i, b in enumerate(p.get("beats", [])) if not b.get("place")]
    if not p.get("cast") or unstaged:
        print("NEXT: SKILL.md step 4: stage plan.json (%d of %d beats have no \"place\" yet: %s)" % (
            len(unstaged), len(p.get("beats", [])), " ".join(map(str, unstaged[:20]))))
        return
    lint_ok = read(os.path.join(d, ".lint_ok"))
    if not lint_ok or float(lint_ok) != mt("plan.json"):
        print("NEXT: python3 /opt/town/town.py lint %s" % name)
        return
    if not has("stills_01.jpg") or mt("stills_01.jpg") < mt("plan.json"):
        print("NEXT: town_render tool, mode \"stills\", name %s (about 5 minutes), then look at every stills_NN.jpg"
              % name)
        return
    if not has(name + ".mp4") or mt(name + ".mp4") < mt("plan.json"):
        print("NEXT: SKILL.md step 7: look at %s/stills_*.jpg against the checklist; fix plan.json and lint + stills "
              "again, or if every still passes, town_render tool mode \"final\"" % d)
        return
    print("DONE: %s/%s.mp4 (send it)" % (d, name))


def main():
    a = sys.argv[1:]
    if not a or a[0] in ("-h", "--help", "help"):
        print(__doc__)
        return
    cmd, rest = a[0], a[1:]
    if cmd == "ref":
        return cmd_ref(rest[0] if rest else None)
    if cmd == "cast":
        return cmd_cast()
    if not rest:
        die("give the video name: town.py %s <name>" % cmd)
    os.makedirs(CLIPS, exist_ok=True)
    fn = dict(status=cmd_status, new=cmd_new, story=cmd_story, voice=cmd_voice, lint=cmd_lint).get(cmd)
    if cmd == "words" and len(rest) > 1:
        return cmd_words(rest[0], rest[1])
    if not fn:
        die("unknown command %s (see town.py help)" % cmd)
    r = fn(rest[0])
    if cmd == "story" and r is False:
        sys.exit(1)


if __name__ == "__main__":
    main()
