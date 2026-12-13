#!/usr/bin/env bash
# One-line install on a Mac:
#   curl -fsSL https://raw.githubusercontent.com/lupaleptic/Music-App/main/scripts/install.sh | bash
# Downloads the app to ~/Riffsmith, installs everything, and creates Riffsmith.app.
set -euo pipefail
DEST="${RIFFSMITH_DIR:-$HOME/Riffsmith}"
REPO_URL="${RIFFSMITH_REPO:-https://github.com/lupaleptic/Music-App.git}"

if ! command -v brew >/dev/null; then
  echo "Homebrew is required first. Install it from https://brew.sh, then run this again." >&2
  exit 1
fi
command -v git >/dev/null || brew install git

if [[ -d "$DEST/.git" ]]; then
  echo "==> Updating $DEST"
  git -C "$DEST" pull --ff-only
else
  echo "==> Downloading to $DEST"
  git clone "$REPO_URL" "$DEST"
fi
cd "$DEST"
scripts/setup_mac.sh --with-ai
open "$HOME/Applications/Riffsmith.app"
