#!/usr/bin/env python3
"""Watch a video quickly: a contact sheet of frames plus the speech, in one go.

Usage: watch.py FILE [LANG]

Prints the duration, size and sound of the video, the paths of two contact
sheets (12 frames evenly spread over the video, 6 per sheet, each numbered and
stamped with its time, read left to right, then top to bottom) to look at with
Read, the folder of the full-size frames (frame_NN.jpg, to zoom on a detail),
and the transcript as "[mm:ss] text" lines. The frames and the transcription run at
the same time. Files go to /workspace/watch/<name>/. LANG (fr, en, ...) skips
language detection. A 90 s reel takes about 20 s.
"""
import json
import math
import os
import subprocess
import sys
import threading
from pathlib import Path

MODEL_DIR = os.environ.get("WHISPER_MODEL_DIR", "/opt/whisper/small")
FRAMES = 12
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def cpu_limit():
    """CPUs this container may really use. os.cpu_count() gives the host's
    (16 here) while the cgroup allows 2: that many threads under a 2-CPU
    quota are throttled all the time and run several times slower."""
    n = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else (os.cpu_count() or 1)
    try:
        quota, period = open("/sys/fs/cgroup/cpu.max").read().split()[:2]
        if quota != "max":
            n = min(n, max(1, math.ceil(int(quota) / int(period))))
    except (OSError, ValueError):
        pass
    return n


def probe(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path],
        capture_output=True, text=True, check=True,
    ).stdout
    info = json.loads(out)
    streams = info.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    duration = float(info.get("format", {}).get("duration") or (video or {}).get("duration") or 0)
    return video, audio, duration


def portrait(video):
    w, h = int(video.get("width") or 0), int(video.get("height") or 0)
    for sd in video.get("side_data_list", []) or []:  # rotated phone videos
        if abs(int(sd.get("rotation", 0) or 0)) in (90, 270):
            w, h = h, w
    return h > w


def enhance(img):
    """Autocontrast, and lift the shadows of dark frames (black fur, night,
    dim rooms), where details are otherwise lost on the model."""
    from PIL import ImageOps, ImageStat

    img = ImageOps.autocontrast(img.convert("RGB"), cutoff=1)
    mean = ImageStat.Stat(img.convert("L")).mean[0]
    if mean < 110:
        gamma = 0.55 if mean < 85 else 0.7
        lut = [int(255 * ((v / 255) ** gamma)) for v in range(256)] * 3
        img = img.point(lut)
    return img


def contact_sheet(path, out_dir, video, duration, result):
    """12 frames by seeking (no full decode), kept at up to 720 px wide for
    zooming, then two contact sheets of 6. The API shrinks every image to
    about 1.15 megapixels: one sheet of 12 left each frame ~250 px wide, too
    small for details; two sheets of 6 give each frame twice the pixels."""
    try:
        from PIL import Image, ImageDraw, ImageFont, ImageOps

        tall = portrait(video)
        n = FRAMES if duration >= 8 else 6
        times = [(i + 0.5) * duration / n for i in range(n)] if duration > 0 else [0.0]
        frames = []
        for i, t in enumerate(times):
            f = out_dir / f"frame_{i + 1:02d}.jpg"
            subprocess.run(
                ["ffmpeg", "-v", "error", "-y", "-threads", "1", "-ss", f"{t:.2f}", "-i", path,
                 "-frames:v", "1", "-vf", "scale='min(720,iw)':-2", "-q:v", "3", str(f)],
                check=True, stdin=subprocess.DEVNULL,
            )
            if f.exists():
                with Image.open(f) as raw:
                    better = enhance(raw)
                better.save(f, quality=90)  # the zoom frames get the same treatment
                frames.append((i + 1, t, f))
        if not frames:
            raise RuntimeError("no frame could be extracted")

        cols, rows = (3, 2) if tall else (2, 3)
        # Thumbnail size so that one sheet is about 1.1 megapixels.
        with Image.open(frames[0][2]) as first:
            ratio = first.height / first.width
        pad = 6
        fw = int(math.sqrt(1_100_000 / (cols * rows * ratio)))
        fh = int(fw * ratio)
        try:
            font = ImageFont.truetype(FONT, max(16, fw // 11))
        except OSError:
            font = ImageFont.load_default()
        sheets = []
        for start in range(0, len(frames), cols * rows):
            group = frames[start:start + cols * rows]
            sheet = Image.new("RGB", (cols * (fw + pad) + pad, rows * (fh + pad) + pad), "white")
            draw = ImageDraw.Draw(sheet)
            for k, (num, t, f) in enumerate(group):
                with Image.open(f) as img:
                    thumb = img.convert("RGB").resize((fw, fh), Image.LANCZOS)
                x = pad + (k % cols) * (fw + pad)
                y = pad + (k // cols) * (fh + pad)
                sheet.paste(thumb, (x, y))
                label = f"#{num} {int(t) // 60:02d}:{int(t) % 60:02d}"
                draw.text((x + 6, y + 4), label, fill="white", font=font, stroke_width=3, stroke_fill="black")
            dest = out_dir / f"sheet_{len(sheets) + 1}.jpg"
            sheet.save(dest, quality=88)
            sheets.append(dest)
        result["sheets"] = sheets
        result["frames"] = len(frames)
        result["step"] = duration / n
    except Exception as e:
        result["error"] = f"{type(e).__name__}: {e}"


def transcribe(path, lang):
    # onnxruntime (Silero VAD) prints a telemetry warning on stderr from C++,
    # which Python cannot silence: send fd 2 to a file meanwhile and keep only
    # the other lines.
    import tempfile

    saved = os.dup(2)
    tmp = tempfile.TemporaryFile()
    os.dup2(tmp.fileno(), 2)
    try:
        return _transcribe(path, lang)
    finally:
        os.dup2(saved, 2)
        os.close(saved)
        tmp.seek(0)
        for line in tmp.read().decode("utf-8", "replace").splitlines():
            if line.strip() and "telemetry" not in line:
                print(line, file=sys.stderr)
        tmp.close()


def _transcribe(path, lang):
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        return ["(faster-whisper is not installed: no transcript)"], None
    model = WhisperModel(MODEL_DIR, device="cpu", compute_type="int8", cpu_threads=cpu_limit())
    segments, info = model.transcribe(path, language=lang, beam_size=1, vad_filter=True)
    lines = []
    for seg in segments:
        m, s = divmod(int(seg.start), 60)
        lines.append(f"[{m:02d}:{s:02d}] {seg.text.strip()}")
    return lines or ["(no speech detected: music or silence)"], info


def main():
    if len(sys.argv) not in (2, 3):
        print((__doc__ or "").strip(), file=sys.stderr)
        return 2
    path = sys.argv[1]
    lang = sys.argv[2] if len(sys.argv) == 3 else None
    if not os.path.isfile(path):
        print(f"no such file: {path}", file=sys.stderr)
        return 1
    video, audio, duration = probe(path)
    out_dir = Path("/workspace/watch") / Path(path).stem
    out_dir.mkdir(parents=True, exist_ok=True)

    result = {}
    worker = None
    if video:
        worker = threading.Thread(target=contact_sheet, args=(path, out_dir, video, duration, result))
        worker.start()

    lines, info = transcribe(path, lang) if audio else (["(no sound track)"], None)

    print(f"video: {path}")
    print(f"duration: {duration:.1f} s" + (f", {video.get('width')}x{video.get('height')}" if video else ", no picture"))
    if worker:
        worker.join()
        if "sheets" in result:
            print(f"contact sheets ({result['frames']} frames, one every {result['step']:.1f} s, numbered with their "
                  "time, left to right then top to bottom; look at every sheet with Read):")
            for sheet in result["sheets"]:
                print(f"  {sheet}")
            print(f"full-size frames, to zoom on a detail: {out_dir}/frame_NN.jpg")
        else:
            print(f"contact sheet failed: {result.get('error')}")
    print("speech:" + (f" (language {info.language}, {info.language_probability:.0%})" if info else ""))
    for line in lines:
        print("  " + line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
