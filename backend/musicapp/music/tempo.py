"""Check that generated audio is at the requested tempo, and fix it if not."""
from __future__ import annotations

import shutil

import numpy as np
import soundfile as sf

from .analysis import detect_tempo, load

TOLERANCE = 0.03  # 3%


def _equivalent(measured: float, target: float) -> float:
    """Measured tempo after allowing for half/double-time detection."""
    options = [measured, measured * 2, measured / 2, measured * 1.5, measured / 1.5]
    return min(options, key=lambda m: abs(m - target))


def measure(path: str) -> float:
    y, sr = load(path)
    return float(detect_tempo(y, sr)["bpm"])


def stretch_file(path: str, out_path: str, rate: float) -> str:
    """Time-stretch by `rate` (>1 = faster) keeping pitch. Uses Rubber Band when installed."""
    y, sr = sf.read(path, always_2d=True)
    if shutil.which("rubberband"):
        import pyrubberband as pyrb
        out = pyrb.time_stretch(y, sr, rate)
    else:
        import librosa
        out = np.stack([librosa.effects.time_stretch(y[:, c].astype(np.float32), rate=rate)
                        for c in range(y.shape[1])], axis=1)
    sf.write(out_path, out, sr)
    return out_path


def check_and_fix(path: str, target_bpm: float, fix: bool = True) -> dict:
    measured = measure(path)
    eq = _equivalent(measured, target_bpm)
    off = (eq - target_bpm) / target_bpm
    report = {"target_bpm": target_bpm, "measured_bpm": round(eq, 1), "raw_measured_bpm": round(measured, 1),
              "off_by_percent": round(off * 100, 1), "ok": abs(off) <= TOLERANCE, "stretched": False}
    if not report["ok"] and fix and abs(off) < 0.35:
        stretch_file(path, path, target_bpm / eq)
        after = _equivalent(measure(path), target_bpm)
        report.update(stretched=True, measured_after_bpm=round(after, 1),
                      ok=abs(after - target_bpm) / target_bpm <= TOLERANCE * 1.5)
    return report
