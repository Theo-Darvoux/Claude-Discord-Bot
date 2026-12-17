#!/usr/bin/env python3
"""Transcribe the speech in an audio or video file with faster-whisper.

Usage: transcribe.py FILE [LANG]
Prints one line per segment, "[mm:ss] text", then the detected language.
The model is baked into the image (WHISPER_MODEL_DIR), so this works offline,
inside the Bash sandbox. LANG (fr, en, ...) skips language detection.
"""
import os
import sys

from faster_whisper import WhisperModel

MODEL_DIR = os.environ.get("WHISPER_MODEL_DIR", "/opt/whisper/small")


def cpu_limit() -> int:
    """CPUs the container may really use (cgroup quota), not the host's count:
    16 threads under a 2-CPU quota are throttled and run several times slower."""
    n = len(os.sched_getaffinity(0))
    try:
        quota, period = open("/sys/fs/cgroup/cpu.max").read().split()[:2]
        if quota != "max":
            n = min(n, max(1, -(-int(quota) // int(period))))
    except (OSError, ValueError):
        pass
    return n


def main() -> int:
    if len(sys.argv) not in (2, 3):
        print((__doc__ or "").strip(), file=sys.stderr)
        return 2
    model = WhisperModel(MODEL_DIR, device="cpu", compute_type="int8",
                         cpu_threads=cpu_limit())
    segments, info = model.transcribe(
        sys.argv[1],
        language=sys.argv[2] if len(sys.argv) == 3 else None,
        beam_size=1,
        vad_filter=True,  # skip music and silence: fewer hallucinated lines
    )
    any_speech = False
    for seg in segments:
        any_speech = True
        m, s = divmod(int(seg.start), 60)
        print(f"[{m:02d}:{s:02d}] {seg.text.strip()}", flush=True)
    if not any_speech:
        print("(no speech detected)")
    print(f"-- language: {info.language} ({info.language_probability:.0%})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
