"""Stem separation with Demucs (6 stems: drums, bass, guitar, piano, vocals, other)."""
from __future__ import annotations

import importlib.util
import logging
import os
import subprocess
import sys
from pathlib import Path

from ..config import DEMUCS_MODEL

log = logging.getLogger(__name__)

STEMS_6 = ["drums", "bass", "guitar", "piano", "vocals", "other"]


def available() -> bool:
    return importlib.util.find_spec("demucs") is not None


def _device_order() -> list[str]:
    try:
        import torch
        if torch.backends.mps.is_available():
            return ["mps", "cpu"]
        if torch.cuda.is_available():
            return ["cuda", "cpu"]
    except Exception:
        pass
    return ["cpu"]


def separate(audio_path: str | Path, out_dir: str | Path, model: str = DEMUCS_MODEL) -> dict[str, Path]:
    """Split a file into stems. Returns {stem_name: wav_path}."""
    if not available():
        raise RuntimeError("Demucs is not installed. Run scripts/setup_mac.sh (it installs the AI extras).")
    audio_path, out_dir = Path(audio_path), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, PYTORCH_ENABLE_MPS_FALLBACK="1")
    last_err = ""
    for device in _device_order():
        cmd = [sys.executable, "-m", "demucs", "-n", model, "-d", device, "-o", str(out_dir),
               "--filename", "{stem}.{ext}", str(audio_path)]
        log.info("demucs: %s", " ".join(cmd))
        proc = subprocess.run(cmd, capture_output=True, text=True, env=env)
        if proc.returncode == 0:
            break
        last_err = proc.stderr[-2000:]
        log.warning("demucs failed on %s: %s", device, last_err)
    else:
        raise RuntimeError(f"Demucs failed: {last_err}")
    produced = out_dir / model
    stems = {}
    for wav in produced.glob("*.wav"):
        target = out_dir / wav.name
        wav.replace(target)
        stems[wav.stem] = target
    try:
        produced.rmdir()
    except OSError:
        pass
    return stems
