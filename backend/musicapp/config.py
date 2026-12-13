"""Paths and settings. Values come from environment variables or a .env file in the repo root."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load_dotenv() -> None:
    env = ROOT / ".env"
    if not env.exists():
        return
    for line in env.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()

DATA_DIR = Path(os.environ.get("MUSICAPP_DATA", ROOT / "data")).resolve()
PROJECTS_DIR = DATA_DIR / "projects"
SOUNDFONT_DIR = DATA_DIR / "soundfonts"
FRONTEND_DIR = ROOT / "frontend"

for d in (PROJECTS_DIR, SOUNDFONT_DIR):
    d.mkdir(parents=True, exist_ok=True)

STABILITY_API_KEY = os.environ.get("STABILITY_API_KEY", "")
ELEVENLABS_API_KEY = os.environ.get("ELEVENLABS_API_KEY", "")
# The Anthropic SDK also finds credentials from `ant auth login`; this flag only
# tells the UI whether a key was set explicitly.
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
CLAUDE_MODEL = os.environ.get("MUSICAPP_CLAUDE_MODEL", "claude-opus-5-5")

MUSICGEN_MODEL = os.environ.get("MUSICAPP_MUSICGEN_MODEL", "facebook/musicgen-melody")
DEMUCS_MODEL = os.environ.get("MUSICAPP_DEMUCS_MODEL", "htdemucs_6s")


def soundfont_path() -> Path | None:
    explicit = os.environ.get("MUSICAPP_SOUNDFONT")
    if explicit and Path(explicit).exists():
        return Path(explicit)
    fonts = sorted(SOUNDFONT_DIR.glob("*.sf2"))
    return fonts[0] if fonts else None


def has_binary(name: str) -> bool:
    return shutil.which(name) is not None
