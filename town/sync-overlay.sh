#!/bin/sh
# Maintainer tool: copy the engine files claude-bot changed (a working copy of town-story-engine) into
# town/engine-overlay/, which the Dockerfile lays over the pinned upstream clone.
#   town/sync-overlay.sh <path to the modified town-story-engine working copy>
set -eu
src="$1"
dst="$(dirname "$0")/engine-overlay"
rm -rf "$dst"
for f in audio_tools/make_voice.py bounce/render/batch_render.py bounce/render/blender_render.py bounce/run.py \
         bounce/tools/grade.py bounce/tools/post.py bounce/tools/stills_sheet.py bounce/tools/story_render.py \
         audio_tools/narrate.py bounce/tools/vo_prep.py bounce/moves/use.py bounce/moves/crowd.py bounce/tools/plan_story.py bounce/tools/shot_check.py bounce/render/sets.py make_video.py settings.py; do
  mkdir -p "$dst/$(dirname "$f")"
  cp "$src/$f" "$dst/$f"
done
echo "overlay: $(find "$dst" -type f | wc -l) files"
