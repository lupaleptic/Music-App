#!/usr/bin/env bash
# One-time setup on macOS (Apple Silicon). Re-run any time; it is safe to repeat.
#   scripts/setup_mac.sh            core app
#   scripts/setup_mac.sh --with-ai  also stem separation (Demucs) and local MusicGen
set -euo pipefail
cd "$(dirname "$0")/.."

WITH_AI=0
[[ "${1:-}" == "--with-ai" ]] && WITH_AI=1

if ! command -v brew >/dev/null; then
  echo "Homebrew is needed: https://brew.sh" >&2
  exit 1
fi

echo "==> System tools (Python 3.11, ffmpeg, Rubber Band, FluidSynth, Node)"
brew install python@3.11 ffmpeg rubberband fluid-synth node

PY="$(brew --prefix python@3.11)/bin/python3.11"
if [[ ! -d .venv ]]; then
  echo "==> Creating .venv"
  "$PY" -m venv .venv
fi
source .venv/bin/activate
python -m pip install --upgrade pip wheel

echo "==> Python packages"
pip install -r requirements.txt
pip install --no-deps "basic-pitch==0.4.0"

if [[ $WITH_AI == 1 ]]; then
  echo "==> AI extras (PyTorch, Demucs, MusicGen) - this is a large download"
  pip install -r requirements-ai.txt
fi

echo "==> Tab viewer (alphaTab)"
(cd frontend && npm install --no-audit --no-fund)

mkdir -p data/soundfonts
if ! ls data/soundfonts/*.sf2 >/dev/null 2>&1; then
  # alphaTab ships a small General MIDI SoundFont; good enough to start with.
  # Drop a better one (e.g. GeneralUser GS or FluidR3_GM) into data/soundfonts to replace it.
  cp frontend/node_modules/@coderline/alphatab/dist/soundfont/sonivox.sf2 data/soundfonts/
fi

[[ -f .env ]] || cp .env.example .env

echo "==> Creating Riffsmith.app"
scripts/make_mac_app.sh

echo
echo "Done. Open Riffsmith from your Applications folder (or run scripts/run.sh to use it in a browser)."
[[ $WITH_AI == 1 ]] || echo "For stem separation and local generation run: scripts/setup_mac.sh --with-ai"
