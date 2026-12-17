"""Render a segmented story clip end to end.

    python bounce/tools/story_render.py <clip_dir> [--res 540x960] [--samples 12] [--quality preview|final]
                                        [--segs 0,3,5] [--only-post]

<clip_dir>/story.py defines SEGMENTS and build(index); timings.json holds word times; audio/vo.wav the voice.
Steps: each segment -> run.py (frames in <clip>/segs/<i>/frames) -> joined into <clip>/frames (absolute numbering)
-> word captions (1-2 words, just below the middle) -> sfx.json from the segments' "sfx" effects + impacts
-> audio mix (audio_tools/mix.py) -> <clip>/out.mp4.
"""
import argparse
import glob
import importlib.util
import json
import re
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
B = os.path.dirname(HERE)
ROOT = os.path.dirname(B)
sys.path.insert(0, HERE)
import post  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("clip")
ap.add_argument("--res", default="540x960")
ap.add_argument("--samples", type=int, default=12)
ap.add_argument("--quality", default=None)
ap.add_argument("--segs", default=None)
ap.add_argument("--only-post", action="store_true")
ap.add_argument("--ambience", action="store_true", help="add per-set ambience beds (off by default: user 2026-11-18)")
ap.add_argument("--jobs", type=int, default=3, help="segments rendered at the same time")
ap.add_argument("--grade", default="vivid", help="colour grade preset from grade.py, or none")
ap.add_argument("--music-db", default="21", help="music bed level under the voice, dB")
ap.add_argument("--stills", action="store_true",
                help="claude-bot: render one still per shot (middle frame) + labelled sheets, no video")
args = ap.parse_args()
clip = os.path.abspath(args.clip)

spec = importlib.util.spec_from_file_location("story", os.path.join(clip, "story.py"))
story = importlib.util.module_from_spec(spec)
spec.loader.exec_module(story)
FPS = story.FPS
segs = list(range(len(story.SEGMENTS))) if not args.segs else [int(s) for s in args.segs.split(",")]

# ------------------------------------------------------------------ 1. render segments
if not args.only_post:
    from concurrent.futures import ThreadPoolExecutor

    def render_seg(i):
        out = os.path.join(clip, "segs", str(i))
        cmd = [sys.executable, os.path.join(B, "run.py"), os.path.join(clip, "story.py"), "--fps", str(FPS),
               "--res", args.res, "--samples", str(args.samples), "--sheet-only", "--out", out]
        if args.quality:
            cmd += ["--quality", args.quality]
        env = dict(os.environ, SEG=str(i))
        r = subprocess.run(cmd, env=env, capture_output=True, text=True)
        ok = "done ->" in r.stdout
        print("segment %d %s %s" % (i, story.SEGMENTS[i][0], "ok" if ok else "FAILED"), flush=True)
        if not ok:
            print(r.stdout[-2000:], r.stderr[-2000:], flush=True)
        return ok

    batch = os.environ.get("BOUNCE_BATCH", "1") != "0"   # claude-bot: bake all, then ONE Blender for every segment
    if batch:
        os.environ["BOUNCE_BAKE_ONLY"] = "1"
    with ThreadPoolExecutor(max(1, args.jobs if not batch else min(args.jobs, 2))) as ex:
        results = list(ex.map(render_seg, segs))
    if not all(results):
        sys.exit(1)
    if batch:
        del os.environ["BOUNCE_BAKE_ONLY"]
        import importlib.util as _ilu
        _sp = _ilu.spec_from_file_location("settings", os.path.join(ROOT, "settings.py"))
        _st = _ilu.module_from_spec(_sp)
        _sp.loader.exec_module(_st)
        jobs = []
        for i in segs:
            out = os.path.join(clip, "segs", str(i))
            fdir_i = os.path.join(out, "frames")
            for f in glob.glob(os.path.join(fdir_i, "*.png")):
                os.remove(f)
            job = json.load(open(os.path.join(out, "job.json")))
            if args.stills:      # middle frame of every shot (a shot = a run of frames with the same "cut")
                bk = json.load(open(os.path.join(out, "bake.json")))
                runs, start = [], 0
                cuts = [fr.get("cut", 0) for fr in bk["frames"]]
                for k in range(1, len(cuts) + 1):
                    if k == len(cuts) or cuts[k] != cuts[start]:
                        runs.append((start, k - 1))
                        start = k
                job += ["--frame-list", ",".join(str((a + b) // 2 + 1) for a, b in runs)]
            jobs.append(job)
        # claude-bot: Blender's main thread (one CPU core) is the bottleneck on a small GPU: split the segments
        # between N Blender processes (BOUNCE_PROCS, default 1), balanced by frame count
        nproc = max(1, min(int(os.environ.get("BOUNCE_PROCS", "1")), len(jobs)))
        if args.stills:
            sizes = [len(j[j.index("--frame-list") + 1].split(",")) for j in jobs]
        else:
            sizes = [len(json.load(open(os.path.join(clip, "segs", str(i), "bake.json")))["frames"]) for i in segs]
        parts, load = [[] for _ in range(nproc)], [0] * nproc
        for k in sorted(range(len(jobs)), key=lambda k: -sizes[k]):
            w = load.index(min(load))
            parts[w].append(jobs[k])
            load[w] += sizes[k]
        print("rendering %d segments in %d Blender process(es)..." % (len(jobs), nproc), flush=True)
        import threading
        ok_n = [0]
        lock = threading.Lock()

        def run_part(w):
            jp = os.path.join(clip, "segs", "jobs%d.json" % w)
            json.dump(parts[w], open(jp, "w"))
            log = open(os.path.join(clip, "segs", "blender%d.log" % w), "w")
            p = subprocess.Popen([_st.blender_exe(), "-b", "--python", os.path.join(B, "render", "batch_render.py"),
                                  "--", jp], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            for line in p.stdout:
                log.write(line)
                if line.startswith("BATCH_JOB_"):
                    with lock:
                        print(line.strip(), flush=True)
                        ok_n[0] += line.startswith("BATCH_JOB_OK")
            p.wait()
            log.close()
        th = [threading.Thread(target=run_part, args=(w,)) for w in range(nproc) if parts[w]]
        for t in th:
            t.start()
        for t in th:
            t.join()
        ok_n = ok_n[0]
        if ok_n != len(jobs):
            print("some segments failed: see", os.path.join(clip, "segs", "blender0.log"))
            sys.exit(1)
        import post as _post
        if args.stills:
            import stills_sheet
            stills_sheet.make(clip, story, segs, FPS)
            print("done -> stills", clip)
            sys.exit(0)
        for i in segs:
            out = os.path.join(clip, "segs", str(i))
            _post.captions(os.path.join(out, "frames"), json.load(open(os.path.join(out, "bake.json"))))

# ------------------------------------------------------------------ 2. join frames
fdir = os.path.join(clip, "frames")
os.makedirs(fdir, exist_ok=True)
for f in glob.glob(os.path.join(fdir, "*.png")):
    os.remove(f)
import foley  # noqa: E402
sfx, pairs, amb = [], [], []
prev_set = None
for i, (name, t0, t1, set_name, fn) in enumerate(story.SEGMENTS):
    f0, f1 = story.frames_of(t0, t1)
    src = sorted(glob.glob(os.path.join(clip, "segs", str(i), "frames", "*.png")))
    if len(src) != f1 - f0:
        print("segment %d has %d frames, expected %d" % (i, len(src), f1 - f0))
    for k, s in enumerate(src[: f1 - f0]):
        pairs.append((s, os.path.join(fdir, "%04d.png" % (f0 + k + 1))))
    bake = json.load(open(os.path.join(clip, "segs", str(i), "bake.json")))
    base = f0 / FPS
    fx, bed = foley.segment(bake, base, set_name, prev_set)
    sfx += fx
    if bed and args.ambience:          # ambience beds read as hiss/noise to the user: off unless asked for
        amb.append(bed)
    prev_set = set_name
    for e in bake.get("effects", []):
        if e["kind"] == "sfx":
            sfx.append([round(base + e["t"], 3), e["name"], e.get("gain", 1.0), e.get("dur")])
if args.grade != "none":
    import grade
    grade.grade_files(pairs, args.grade)
else:
    for s, d in pairs:
        shutil.copyfile(s, d)
sfx.sort(key=lambda e: e[0])
json.dump(sfx, open(os.path.join(clip, "sfx.json"), "w"))
json.dump(amb, open(os.path.join(clip, "amb.json"), "w"))

# ------------------------------------------------------------------ 3. word captions (one word at a time, lowercase)
tm = json.load(open(os.path.join(clip, "timings.json")))
words, times = tm["words"], tm["times"]
cp = os.path.join(clip, "captions.json")       # a dub (tools/dub.py): staging keeps the source words, captions
if os.path.exists(cp):                         # show the spoken language
    c = json.load(open(cp, encoding="utf8"))
    words, times = c["words"], c["times"]
caps = []
NUMW = {"zéro", "un", "une", "deux", "trois", "quatre", "cinq", "sept", "huit", "neuf", "dix", "onze", "douze",
        "treize", "quatorze", "quinze", "seize", "vingt", "vingts", "trente", "quarante", "cinquante", "soixante",
        "cent", "cents", "mille", "millions", "milliard",            # claude-bot: French videos
        "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
        "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety", "hundred", "thousand", "million"}
KEYW = set()                                   # claude-bot: words of the plan's signs (the rule on screen)
try:
    for _b in json.load(open(os.path.join(clip, "plan.json"), encoding="utf8")).get("beats", []):
        for _sg in _b.get("signs", []):
            KEYW |= {x for x in re.findall(r"[^\W\d_]+", str(_sg.get("text", "")).lower()) if len(x) > 3}
except (OSError, ValueError):
    pass


def _key(word):
    lw = re.sub(r"[^\w'-]", "", word.lower().replace("’", "'")).split("'")[-1]   # claude-bot: "l'école." -> école
    return any(ch.isdigit() for ch in lw) or any(p in NUMW for p in lw.split("-")) or lw in KEYW


for k, w in enumerate(words):
    t0 = times[k][0]
    t1 = times[k + 1][0] if k + 1 < len(words) else tm["duration"]
    text = w.strip('".,!?;:¿¡')   # claude-bot: keep the case, like the hits ("I", names, "Christmas")
    if text:
        caps.append([t0, t1, text, "wordkey" if _key(text) else "word"])
data = dict(fps=FPS, captions=caps, effects=[])
post.captions(fdir, data)

# ------------------------------------------------------------------ 4. audio + encode
subprocess.run([sys.executable, os.path.join(ROOT, "audio_tools", "mix.py"), "%.3f" % tm["duration"]], cwd=clip,
               check=True, env=dict(os.environ, MUSIC_DB=args.music_db))
post.sheet(fdir, clip, FPS, per=FPS * 3, cols=8, w=120)
silent = os.path.join(clip, "silent.mp4")
post.encode(fdir, silent, FPS)
out = os.path.join(clip, "out.mp4")
subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", silent, "-i", os.path.join(clip, "audio", "final_audio.wav"),
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", out], check=True)
print("done ->", out)
