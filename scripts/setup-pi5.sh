#!/usr/bin/env bash
# Run as the desktop user on a Raspberry Pi 5 with Raspberry Pi OS 64-bit.
# Adds user menu launchers only. Does not edit boot, I2C, GPIO or autostart.
set -euo pipefail
root="$(cd -- "$(dirname -- "$0")/.." && pwd)"
cd "$root"
if ! grep -aq '^Raspberry Pi 5 Model B' /proc/device-tree/model || [ "$(uname -m)" != aarch64 ]; then
  echo "This installer targets Raspberry Pi 5 Model B, 64-bit OS." >&2
  exit 2
fi
if [ "$(id -u)" = 0 ]; then
  echo "Run as the user of the local graphical session." >&2
  exit 2
fi
sudo apt-get update
base=(build-essential curl ca-certificates xdg-utils python3-venv python3-tk
      python3-pygame python3-numpy python3-pil python3-pil.imagetk fonts-noto-cjk)
if grep -q '^VERSION_CODENAME=trixie$' /etc/os-release; then
  # Trixie already packages a mutually compatible ARM64 set. Keep the local
  # install independent of PyPI, compilation of pygame and system pip state.
  sudo apt-get install -y --no-install-recommends "${base[@]}" \
    python3-libgpiod python3-smbus2 python3-setuptools python3-wheel
  python3 -m venv --system-site-packages .venv-pi5
  .venv-pi5/bin/python -m pip install --no-deps --no-index --no-build-isolation -e .
else
  sudo apt-get install -y --no-install-recommends "${base[@]}" python3-dev \
    libsdl2-dev libsdl2-image-dev libsdl2-mixer-dev libsdl2-ttf-dev libportmidi-dev \
    libfreetype6-dev libjpeg-dev libpng-dev
  python3 -m venv --system-site-packages .venv-pi5
  .venv-pi5/bin/python -m pip install --prefer-binary -e ".[pi5]"
fi
bash scripts/build-rp1.sh
mkdir -p "$HOME/FurDLP/jobs"
if [ ! -e profiles/pi5.local.json ]; then
  cp profiles/pi5.example.json profiles/pi5.local.json
fi
export PYGAME_HIDE_SUPPORT_PROMPT=1
.venv-pi5/bin/python scripts/check-pi5.py
.venv-pi5/bin/python -m furdlp doctor --machine profiles/pi5.local.json
.venv-pi5/bin/python -m furdlp simulate examples/DEMO.FDP --machine profiles/pi5.simulation.json
.venv-pi5/bin/python scripts/pi5-launchers.py
echo "Local demonstration: bash scripts/launch-pi5.sh"
echo "See docs/pi5.md for calibration and touchscreen startup."
