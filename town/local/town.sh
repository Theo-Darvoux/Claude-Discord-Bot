#!/bin/sh
# Local "In this town" studio (image built from town/local/Dockerfile). Runs
# the same commands as the bot, in a throwaway container:
#   town.sh story|new|voice|lint|ref|cast|words|status NAME ...   (town.py)
#   town.sh render NAME stills|final                             (Blender on the GPU)
# Videos live in $TOWN_WS/town/<name>/ (default ~/Videos/in-this-town/work).
set -eu
here=$(cd "$(dirname "$0")/.." && pwd)            # the repository's town/ folder
ws=${TOWN_WS:-$HOME/Videos/in-this-town/work}
priv=${TOWN_PRIV:-$HOME/.cache/in-this-town/render}
img=${TOWN_IMAGE:-in-this-town}
mkdir -p "$ws/town" "$priv"
common="-v $here:/opt/town:ro -v $here/skill/in-this-town:/opt/town/skill:ro -v $ws:/workspace -e HOME=/tmp -e TZ=Europe/Paris"
if [ "${1:-}" = render ]; then
  shift
  gpu=""
  for d in /dev/dri/renderD*; do
    [ -e "$d" ] && gpu="--device /dev/dri --group-add $(stat -c %g "$d")" && break
  done
  [ -n "$gpu" ] || { echo "no GPU in /dev/dri: Blender would be far too slow" >&2; exit 1; }
  # shellcheck disable=SC2086
  exec docker run --rm --memory "${TOWN_MEM:-8g}" --cpus "${TOWN_CPUS:-4}" $gpu $common \
    -v "$priv:/var/lib/claude-bot/town-render" -e BOUNCE_PROCS="${TOWN_PROCS:-2}" \
    "$img" python3 /opt/town/render.py "$@"
fi
# shellcheck disable=SC2086
exec docker run --rm -i $common "$img" python3 /opt/town/town.py "$@"
