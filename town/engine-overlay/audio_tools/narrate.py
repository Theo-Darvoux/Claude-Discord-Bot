"""Even-paced local narration + exact word timings.

    python audio_tools/narrate.py script.txt <clip_dir> [voice=am_puck] [words_per_second=3.2]

Why not read the whole script in one go: the voice model then rushes some stretches and adds uneven pauses,
and the old pipeline sped the result up a further 20%. Here every sentence is generated on its own at one
shared, gentle speed, has its inside pauses capped, and is joined with identical short gaps.
Words are then force-aligned one sentence at a time (pocketsphinx), which is also more accurate.

Writes <clip_dir>/audio/vo.wav (48 kHz mono), <clip_dir>/timings.json ([[start, end], ...] per word)
and <clip_dir>/audio/narration_report.json.
"""
import json
import os
import re
import sys
import wave

import numpy as np
from scipy.signal import resample_poly

SR = 24000                     # Kokoro's native rate
GAP_SENTENCE = 0.32            # silence between sentences (a breath)
MAX_INNER_PAUSE = 0.24         # longest pause allowed inside a sentence (commas)
LEAD = 0.02

def norm(w):                      # claude-bot: accents folded first ("été" -> "ete", not "t")
    import unicodedata
    w = "".join(c for c in unicodedata.normalize("NFKD", w) if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9'\-$%]", "", w.lower().replace("’", "'"))
ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "x x twenty thirty forty fifty sixty seventy eighty ninety".split()


def num(n):
    if n < 20: return [ONES[n]]
    if n < 100: return [TENS[n // 10]] + ([ONES[n % 10]] if n % 10 else [])
    if n < 1000: return [ONES[n // 100], "hundred"] + (num(n % 100) if n % 100 else [])
    if n < 10 ** 6: return num(n // 1000) + ["thousand"] + (num(n % 1000) if n % 1000 else [])
    return num(n // 10 ** 6) + ["million"] + (num(n % 10 ** 6) if n % 10 ** 6 else [])


def spoken(tok):
    out = []
    for part in re.split(r"-", tok):
        m = re.fullmatch(r"(\$?)(\d+)(%?)(st|nd|rd|th|s)?", part)
        if m:
            out += num(int(m.group(2))) + (["dollars"] if m.group(1) else []) + (["percent"] if m.group(3) else [])
        elif part:
            out.append(part)
    return [re.sub(r"[^a-z']", "", p) for p in out if re.sub(r"[^a-z']", "", p)]


def syl(w):
    return max(1, len(re.findall(r"[aeiouy]+", re.sub(r"e$", "", w) if len(w) > 3 else w)))


def weight(tok):
    return sum(syl(p) + 0.12 * len(p) for p in spoken(norm(tok))) + 0.3


def syllables(toks):
    return sum(syl(p) for t in toks for p in spoken(norm(t)))


def envelope_db(a, sr):
    hop = int(sr * 0.01)
    e = np.sqrt(np.convolve(a * a, np.ones(hop * 2) / (hop * 2), "same"))[::hop]
    return 20 * np.log10(e + 1e-7)


def tidy(a, sr, max_pause=None):
    max_pause = MAX_INNER_PAUSE if max_pause is None else max_pause
    """Trim silence at both ends and cap pauses inside the sentence."""
    db = envelope_db(a, sr)
    loud = db > np.percentile(db, 95) - 38
    idx = np.nonzero(loud)[0]
    if len(idx) == 0:
        return a
    hop = int(sr * 0.01)
    a = a[max(0, idx[0] * hop - int(0.01 * sr)):min(len(a), (idx[-1] + 1) * hop + int(0.03 * sr))]
    db = envelope_db(a, sr)
    quiet = np.append(db < np.percentile(db, 95) - 38, False)
    parts, pos, s0, fade = [], 0, None, int(sr * 0.004)
    for i, v in enumerate(quiet):
        if v and s0 is None:
            s0 = i
        if not v and s0 is not None:
            qs, qe = s0 * hop, i * hop
            s0 = None
            if (qe - qs) / sr > max_pause + 0.03:
                keep = int(max_pause * sr / 2)
                seg = a[pos:qs + keep].copy()
                seg[-fade:] *= np.linspace(1, 0, fade)
                parts.append(seg)
                pos = qe - keep
    tail = a[pos:].copy()
    parts.append(tail)
    return np.concatenate(parts)


def aligner():
    from pocketsphinx import Decoder
    d = Decoder(samprate=16000, loglevel="FATAL", beam=1e-300, wbeam=1e-200, pbeam=1e-300, maxhmmpf=-1, maxwpf=-1)
    L = dict(a="AE", b="B", c="K", d="D", e="EH", f="F", g="G", h="HH", i="IH", j="JH", k="K", l="L", m="M", n="N", o="OW",
             p="P", q="K", r="R", s="S", t="T", u="AH", v="V", w="W", x="K S", y="Y", z="Z")
    DG = dict(sh="SH", ch="CH", th="TH", ph="F", ck="K", ng="NG", ee="IY", oo="UW", ou="AW", ow="OW", ai="EY", ay="EY",
              ea="IY", oa="OW", oi="OY", oy="OY", qu="K W")

    def g2p(w):
        w = re.sub(r"[^a-z]", "", w); o = []; i = 0
        while i < len(w):
            if w[i:i + 2] in DG:
                o.append(DG[w[i:i + 2]]); i += 2
            else:
                if not (w[i] == "e" and i == len(w) - 1 and len(w) > 3):
                    o.append(L[w[i]])
                i += 1
        return " ".join(o) or "AH"

    def align(a, toks):
        """a: float mono at SR. Returns [[start, end] or None per token]."""
        import difflib
        pcm = (np.clip(resample_poly(a, 2, 3), -1, 1) * 32767).astype(np.int16).tobytes()      # 24k -> 16k
        seq = []
        for i, t in enumerate(toks):
            for p in spoken(norm(t)):
                if d.lookup_word(p) is None:
                    q = re.sub(r"[^a-z]", "", p)
                    if q and d.lookup_word(q) is None:
                        d.add_word(q, g2p(q), True)
                    p = q
                if p:
                    seq.append((i, p))
        d.set_align_text(" ".join(p for _, p in seq))
        d.start_utt(); d.process_raw(pcm, full_utt=True); d.end_utt()
        segs = [(re.sub(r"\(\d+\)$", "", s.word), s.start_frame / 100, s.end_frame / 100) for s in (d.seg() or [])
                if not s.word.startswith("<") and s.word != "(NULL)"]
        T = [None] * len(toks)
        sm = difflib.SequenceMatcher(None, [p for _, p in seq], [s[0] for s in segs], autojunk=False)
        for i, j, n in sm.get_matching_blocks():
            for k in range(n):
                ti = seq[i + k][0]; s, e = segs[j + k][1], segs[j + k][2]
                T[ti] = [s, e] if T[ti] is None else [T[ti][0], e]
        return T
    return align


def fill(T, toks, dur):
    """Give sensible times to words the aligner skipped or squashed."""
    n = len(T)
    for i in range(n):
        if T[i] and T[i][1] - T[i][0] < 0.04:
            T[i] = None
    for i in range(1, n):          # a word swallowed by its neighbour: split the pair by weight
        if T[i] is None and T[i - 1] and (i + 1 == n or T[i + 1]):
            a, b = T[i - 1][0], (T[i + 1][0] if i + 1 < n else dur)
            if b - a > 0.12:
                wa, wb = weight(toks[i - 1]), weight(toks[i])
                mid = a + (b - a) * wa / (wa + wb)
                T[i - 1], T[i] = [a, mid], [mid, b]
    i = 0
    while i < n:
        if T[i]:
            i += 1; continue
        j = i
        while j < n and not T[j]:
            j += 1
        s = T[i - 1][1] if i else 0.0
        e = T[j][0] if j < n else dur
        ws = [weight(t) for t in toks[i:j]]
        t = s
        for k in range(i, j):
            dd = (e - s) * ws[k - i] / sum(ws)
            T[k] = [t, t + dd]; t += dd
        i = j
    return T


def main():
    script_path, clip = sys.argv[1], sys.argv[2]
    voice = sys.argv[3] if len(sys.argv) > 3 else "am_puck"
    pace = float(sys.argv[4]) if len(sys.argv) > 4 else 3.2
    from kokoro_onnx import Kokoro
    cache = os.path.join(os.path.expanduser("~"), ".cache", "kokoro")
    tts = Kokoro(os.path.join(cache, "kokoro-v1.0.onnx"), os.path.join(cache, "voices-v1.0.bin"))

    script = open(script_path, encoding="utf-8").read().strip()
    sentences = [s.strip() for s in re.findall(r"[^.!?]+[.!?]+[\"')”]*|[^.!?]+$", script) if s.strip()]
    sent_toks = [[w for w in s.split() if norm(w)] for s in sentences]
    sentences = [s for s, t in zip(sentences, sent_toks) if t]
    sent_toks = [t for t in sent_toks if t]
    n_words = sum(len(t) for t in sent_toks)
    all_syl = sum(syllables(t) for t in sent_toks)
    # speaking time available once the gaps are taken out, shared by syllable count
    total_target = n_words / pace - GAP_SENTENCE * (len(sentences) - 1) - LEAD

    def say(text, speed):
        samples, sr = tts.create(text, voice=voice, speed=float(speed), lang="en-us")
        assert sr == SR
        return tidy(np.asarray(samples, dtype=np.float32), SR)

    # A recorded or ElevenLabs voice dropped in as <clip>/audio/voice_source.(mp3|wav|m4a) is used as-is:
    # only the silence at the ends is trimmed and over-long pauses are shortened, then the words are aligned to it.
    ext = [os.path.join(clip, "audio", "voice_source." + e) for e in ("mp3", "wav", "m4a")]
    ext = next((p for p in ext if os.path.exists(p)), None)
    if ext:
        import subprocess
        tmp = os.path.join(clip, "audio", "_src.wav")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", ext, "-ar", str(SR), "-ac", "1", tmp], check=True)
        f = wave.open(tmp)
        a = np.frombuffer(f.readframes(f.getnframes()), dtype=np.int16).astype(np.float32) / 32768
        f.close(); os.remove(tmp)
        a = tidy(a, SR, max_pause=0.28)
        fit = float(os.environ.get("VOICE_FIT", "0") or 0)
        if fit > 0:
            # header `fit: 4.2`: speed a recorded voice up (or down) to that many words per second, pitch kept
            k = max(0.85, min(1.35, fit / (n_words / (len(a) / SR))))     # atempo k > 1 = faster
            if abs(k - 1) > 0.01:
                import subprocess as _sp
                t1, t2 = os.path.join(clip, "audio", "_fit_in.wav"), os.path.join(clip, "audio", "_fit_out.wav")
                w = wave.open(t1, "wb"); w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
                w.writeframes((np.clip(a, -1, 1) * 32767).astype(np.int16).tobytes()); w.close()
                _sp.run(["ffmpeg", "-v", "error", "-y", "-i", t1, "-af", "atempo=%.4f" % k, "-ar", str(SR), "-ac", "1", t2], check=True)
                f2 = wave.open(t2)
                a = np.frombuffer(f2.readframes(f2.getnframes()), dtype=np.int16).astype(np.float32) / 32768
                f2.close(); os.remove(t1); os.remove(t2)
                print("voice: sped to %.2f words/s (x%.3f)" % (n_words / (len(a) / SR), k))
        toks = [t for ts in sent_toks for t in ts]
        dur = len(a) / SR
        T = fill(aligner()(a, toks), toks, dur)
        times = [[round(LEAD + s0, 3), round(LEAD + e0, 3)] for s0, e0 in T]
        audio = np.concatenate([np.zeros(int(LEAD * SR), dtype=np.float32), a])
        report = [dict(text="(external voice: %s)" % os.path.basename(ext), words=n_words, seconds=round(dur, 2),
                       natural_seconds=round(dur, 2), speed=1.0, syllables_per_s=round(all_syl / dur, 2))]
        finish(audio, times, report, clip, os.path.basename(ext), n_words)
        return

    align = aligner()
    # Pass 1: every sentence at the voice's natural speed, to learn how long the script really runs.
    takes = [say(text, 1.0) for text in sentences]
    natural_total = sum(len(a) for a in takes) / SR
    # One speed for the whole script. Speeding sentences up individually to "even them out" makes short,
    # punchy lines sound rushed, so the voice keeps its own rhythm and only the overall pace is set.
    speed = float(np.clip(natural_total / total_target, 0.82, 1.15))
    if abs(speed - 1.0) > 0.03:
        takes2 = [say(text, speed) for text in sentences]
    else:
        speed, takes2 = 1.0, takes
    out, times, report = [np.zeros(int(LEAD * SR), dtype=np.float32)], [], []
    pos = LEAD
    for text, toks, a0, a in zip(sentences, sent_toks, takes, takes2):
        natural = len(a0) / SR
        dur = len(a) / SR
        T = fill(align(a, toks), toks, dur)
        times += [[round(pos + s, 3), round(pos + e, 3)] for s, e in T]
        report.append(dict(text=text, words=len(toks), seconds=round(dur, 2), natural_seconds=round(natural, 2),
                           speed=round(speed, 2), syllables_per_s=round(syllables(toks) / dur, 2)))
        fade = int(0.004 * SR)
        a[:fade] *= np.linspace(0, 1, fade); a[-fade:] *= np.linspace(1, 0, fade)
        out += [a, np.zeros(int(GAP_SENTENCE * SR), dtype=np.float32)]
        pos += dur + GAP_SENTENCE
    out = out[:-1]
    audio = np.concatenate(out)
    finish(audio, times, report, clip, voice, n_words)


def finish(audio, times, report, clip, voice, n_words):
    for i in range(1, len(times)):                     # every word gets at least one frame
        times[i][0] = max(times[i][0], round(times[i - 1][0] + 0.034, 3))
        times[i][1] = max(times[i][1], times[i][0] + 0.02)
    peak = np.abs(audio).max() or 1
    audio48 = resample_poly(audio / peak * 0.89, 2, 1)
    os.makedirs(os.path.join(clip, "audio"), exist_ok=True)
    w = wave.open(os.path.join(clip, "audio", "vo.wav"), "w")
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(48000)
    w.writeframes((np.clip(audio48, -1, 1) * 32767).astype(np.int16).tobytes()); w.close()
    json.dump(times, open(os.path.join(clip, "timings.json"), "w"))
    secs = len(audio) / SR
    summary = dict(voice=voice, words=n_words, seconds=round(secs, 2), words_per_second=round(n_words / secs, 2), sentences=report)
    json.dump(summary, open(os.path.join(clip, "audio", "narration_report.json"), "w"), indent=1)
    gaps = [round(b[0] - a[1], 2) for a, b in zip(times, times[1:])]
    print("narration (%s): %d words, %.2fs, %.2f words/s, longest pause %.2fs" % (voice, n_words, secs, n_words / secs, max(gaps) if gaps else 0))


if __name__ == "__main__":
    main()
