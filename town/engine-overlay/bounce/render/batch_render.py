"""Render several baked segments in ONE Blender process (claude-bot addition).

    blender -b --python bounce/render/batch_render.py -- <jobs.json>

jobs.json is a list of argument lists, each exactly what blender_render.py takes after "--"
([bake.json, outdir, "--res", ...]). Why: on a machine without a GPU, EEVEE compiles its shaders on the CPU,
which costs about 2 minutes per Blender start on 2 cores. One process for every segment pays that once; the
compiled shaders stay in memory between segments.

Before each job the project's own Python modules are dropped from sys.modules (sets.py keeps per-scene lists such
as CUTAWAYS and MOVERS) and the previous job's frame handler is removed, so every segment starts clean.
"""
import json
import os
import runpy
import sys
import time
import traceback

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
jobs = json.load(open(sys.argv[sys.argv.index("--") + 1]))
failed = 0
for k, job in enumerate(jobs):
    t0 = time.time()
    for h in list(bpy.app.handlers.frame_change_pre):
        bpy.app.handlers.frame_change_pre.remove(h)
    for name, mod in list(sys.modules.items()):
        f = getattr(mod, "__file__", None) or ""
        if f and os.path.abspath(f).startswith(ROOT + os.sep):
            del sys.modules[name]
    sys.argv = [sys.argv[0], "--"] + [str(a) for a in job]
    try:
        runpy.run_path(os.path.join(HERE, "blender_render.py"), run_name="__main__")
        print("BATCH_JOB_OK %d %.1fs %s" % (k, time.time() - t0, job[1]), flush=True)
    except SystemExit as e:
        if e.code not in (None, 0):
            failed += 1
            print("BATCH_JOB_FAILED %d exit %s %s" % (k, e.code, job[1]), flush=True)
        else:
            print("BATCH_JOB_OK %d %.1fs %s" % (k, time.time() - t0, job[1]), flush=True)
    except Exception:
        failed += 1
        traceback.print_exc()
        print("BATCH_JOB_FAILED %d %s" % (k, job[1]), flush=True)
print("BATCH_DONE failed=%d" % failed, flush=True)
