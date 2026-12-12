#!/usr/bin/env bash
# Default to simulation. Never select or start a physical print on boot.
set -euo pipefail
cd -- "$(dirname -- "$0")/.."
export FURDLP_PIO_LIB="$PWD/build/pi5/libfurpio.so"
export PYGAME_HIDE_SUPPORT_PROMPT=1
export SDL_VIDEO_MINIMIZE_ON_FOCUS_LOSS=0
if [ "$#" -gt 1 ]; then echo "usage: bash scripts/launch-pi5.sh [--execute|--axis|--axis-demo]" >&2; exit 2; fi
runner=(.venv-pi5/bin/python -m furdlp panel --fullscreen)
case "${1-}" in
  --axis)
    exec .venv-pi5/bin/python -m furdlp axis --fullscreen --execute --machine profiles/pi5.local.json ;;
  --axis-demo)
    exec .venv-pi5/bin/python -m furdlp axis --fullscreen ;;
  --execute)
    exec "${runner[@]}" --execute --machine profiles/pi5.local.json ;;
  "")
    exec "${runner[@]}" examples/Helix.FDP ;;
  *) echo "usage: bash scripts/launch-pi5.sh [--execute|--axis|--axis-demo]" >&2; exit 2 ;;
esac
