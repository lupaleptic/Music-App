"""Audio -> notes with Spotify's Basic Pitch (ONNX model, runs on CPU / Apple Silicon)."""
from __future__ import annotations

import logging
import warnings
from functools import lru_cache

import numpy as np

from .analysis import seconds_to_beats
from .notes import Note, quantize

log = logging.getLogger(__name__)

RANGES = {  # Hz limits that keep other instruments out of the result
    "guitar": (70.0, 1500.0),
    "bass": (28.0, 420.0),
    "keys": (27.0, 4200.0),
    "other": (50.0, 3000.0),
}


@lru_cache(maxsize=1)
def _model():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        from basic_pitch import FilenameSuffix, build_icassp_2022_model_path
        from basic_pitch.inference import Model
    return Model(build_icassp_2022_model_path(FilenameSuffix.onnx))


def transcribe(path: str, kind: str = "guitar", onset_threshold: float = 0.5,
               frame_threshold: float = 0.3) -> list[dict]:
    """Return raw note events in seconds: {start, end, pitch, amp}."""
    from basic_pitch.inference import predict
    lo, hi = RANGES.get(kind, RANGES["other"])
    _, _, events = predict(path, _model(), onset_threshold=onset_threshold,
                           frame_threshold=frame_threshold, minimum_note_length=60,
                           minimum_frequency=lo, maximum_frequency=hi,
                           multiple_pitch_bends=False, melodia_trick=True)
    out = [{"start": float(s), "end": float(e), "pitch": int(p), "amp": float(a)}
           for s, e, p, a, *_ in events]
    out.sort(key=lambda n: (n["start"], n["pitch"]))
    return out


def events_to_notes(events: list[dict], beat_times: list[float], bpm: float,
                    downbeat_offset: int = 0, grid: float = 0.25,
                    min_amp: float = 0.2, max_polyphony: int = 6,
                    beats_per_bar: float = 4.0) -> list[Note]:
    """Convert timed events into quantized notes on the song's beat grid."""
    events = [e for e in events if e["amp"] >= min_amp]
    if not events:
        return []
    starts = seconds_to_beats(np.array([e["start"] for e in events]), beat_times, bpm, downbeat_offset)
    ends = seconds_to_beats(np.array([e["end"] for e in events]), beat_times, bpm, downbeat_offset)
    # Notes before the first downbeat: shift by whole bars so bar lines stay put.
    shift = min(0.0, float(np.floor(starts.min() / beats_per_bar) * beats_per_bar))
    notes = [Note(float(s - shift), float(max(e - s, grid)), ev["pitch"], int(min(127, 40 + ev["amp"] * 87)))
             for s, e, ev in zip(starts, ends, events)]
    notes = quantize(notes, grid)
    # Keep the loudest notes when too many start together (strummed chords smear).
    by_start: dict[float, list[Note]] = {}
    for n in notes:
        by_start.setdefault(n.start, []).append(n)
    out = []
    for group in by_start.values():
        out.extend(sorted(group, key=lambda n: -n.vel)[:max_polyphony])
    return sorted(out, key=lambda n: (n.start, n.pitch))
