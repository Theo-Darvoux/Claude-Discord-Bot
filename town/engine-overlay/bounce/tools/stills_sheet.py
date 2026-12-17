"""claude-bot: labelled contact sheets of the stills (one still per shot) for checking a video before the final render.

story_render.py --stills calls make(). Writes <clip>/stills_NN.jpg (5 x 4 tiles each) and <clip>/stills.txt, one
line per still: number, time, beat, set, the word spoken at that moment and the beat's line, so whoever looks at a
sheet can tell what each picture should show.
"""
import glob
import json
import os

import cv2
import numpy as np

COLS, ROWS, W = 5, 4, 216


def make(clip, story, segs, fps):
    plan = json.load(open(os.path.join(clip, "plan.json"), encoding="utf8"))
    tm = json.load(open(os.path.join(clip, "timings.json")))
    words, times = tm["words"], tm["times"]

    def word_at(t):
        for k in range(len(words)):
            t1 = times[k + 1][0] if k + 1 < len(words) else tm["duration"]
            if times[k][0] <= t < t1:
                return words[k].strip('".,!?;:')
        return ""

    tiles, lines = [], []
    for i in segs:
        name, t0, t1, set_name, _ = story.SEGMENTS[i]
        f0, _f1 = story.frames_of(t0, t1)
        try:
            bi = int(name.lstrip("b"))
            line = plan["beats"][bi]["text"]
        except (ValueError, IndexError, KeyError):
            line = ""
        for f in sorted(glob.glob(os.path.join(clip, "segs", str(i), "frames", "*.png"))):
            n = int(os.path.basename(f)[:-4])
            t = (f0 + n - 1) / fps
            k = len(tiles) + 1
            im = cv2.imread(f)
            g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
            flat = float(g.std()) < 14         # claude-bot: inside a mesh = one flat colour (smooth sky+grass is fine)
            h = int(im.shape[0] * W / im.shape[1])
            im = cv2.resize(im, (W, h), interpolation=cv2.INTER_AREA)
            bar = np.zeros((30, W, 3), np.uint8)
            cv2.putText(bar, "#%d %.1fs %s" % (k, t, name), (3, 12), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (80, 255, 255), 1)
            cv2.putText(bar, "%s | %s" % (set_name[:14], word_at(t)[:14]), (3, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.4,
                        (255, 255, 255), 1)
            tiles.append(np.vstack([bar, im]))
            lines.append("#%d  %.1fs  %s  %s  word: %s  line: %s%s" % (
                k, t, name, set_name, word_at(t), line,
                "   <<< FLAT PICTURE: the camera is inside a wall, a prop or a person: fix this beat" if flat else ""))
            if flat:
                cv2.putText(tiles[-1], "FLAT", (60, 200), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 0, 255), 3)
    for old in glob.glob(os.path.join(clip, "stills_*.jpg")):
        os.remove(old)
    per = COLS * ROWS
    for s in range(0, len(tiles), per):
        chunk = tiles[s:s + per]
        while len(chunk) % COLS:
            chunk.append(np.zeros_like(chunk[0]))
        rows = [np.hstack(chunk[r:r + COLS]) for r in range(0, len(chunk), COLS)]
        cv2.imwrite(os.path.join(clip, "stills_%02d.jpg" % (s // per + 1)), np.vstack(rows),
                    [cv2.IMWRITE_JPEG_QUALITY, 85])
    open(os.path.join(clip, "stills.txt"), "w", encoding="utf8").write("\n".join(lines) + "\n")
    print("stills: %d pictures, %d sheets" % (len(tiles), (len(tiles) + per - 1) // per))
