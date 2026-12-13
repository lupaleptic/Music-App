"""Render a Score to audio, one WAV per track (= perfect stems) plus a mix.

Uses FluidSynth with a General MIDI SoundFont when both are installed, and a
small built-in synthesiser otherwise (plucked strings, keys, pads, drums).
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import butter, lfilter

from ..config import soundfont_path
from . import instruments
from .notes import Score, Track

SR = 44100


def _midi_hz(p: float) -> float:
    return 440.0 * 2 ** ((p - 69) / 12)


def _pluck(freq: float, dur: float, vel: float, bright: float = 0.5, decay: float = 0.996,
           rng: np.random.Generator | None = None) -> np.ndarray:
    """Karplus-Strong string, run as an IIR filter so it is fast."""
    rng = rng or np.random.default_rng(0)
    n = int(SR * dur)
    period = max(2, int(round(SR / freq)))
    excite = np.zeros(n)
    burst = rng.uniform(-1, 1, min(period, n))
    if bright < 1:
        b, a = butter(1, 1000 + 8000 * bright, fs=SR)
        burst = lfilter(b, a, burst)
    excite[:len(burst)] = burst
    a = np.zeros(period + 2)
    a[0] = 1.0
    a[period] = -decay / 2
    a[period + 1] = -decay / 2
    out = lfilter([1.0], a, excite)
    return out * vel


def _env(n: int, attack: float, release: float) -> np.ndarray:
    env = np.ones(n)
    a, r = min(n, int(SR * attack)), min(n, int(SR * release))
    if a:
        env[:a] = np.linspace(0, 1, a)
    if r:
        env[-r:] *= np.linspace(1, 0, r)
    return env


def _keys(freq: float, dur: float, vel: float) -> np.ndarray:
    n = int(SR * dur)
    t = np.arange(n) / SR
    tone = sum(np.sin(2 * np.pi * freq * k * t) / k ** 1.6 for k in range(1, 6))
    return tone * np.exp(-t * 2.5) * _env(n, 0.005, 0.08) * vel * 0.5


def _pad(freq: float, dur: float, vel: float) -> np.ndarray:
    n = int(SR * dur)
    t = np.arange(n) / SR
    tone = sum(np.sin(2 * np.pi * freq * k * t * (1 + 0.002 * (k % 2))) / k for k in range(1, 8))
    b, a = butter(2, 2500, fs=SR)
    return lfilter(b, a, tone) * _env(n, min(0.3, dur / 3), min(0.4, dur / 3)) * vel * 0.25


def _lead(freq: float, dur: float, vel: float) -> np.ndarray:
    n = int(SR * dur)
    t = np.arange(n) / SR
    vib = 1 + 0.004 * np.sin(2 * np.pi * 5.5 * t) * np.clip(t * 2, 0, 1)
    phase = 2 * np.pi * np.cumsum(freq * vib) / SR
    tone = sum(np.sin(k * phase) / k for k in range(1, 6))
    return tone * _env(n, 0.03, 0.08) * vel * 0.3


def _drum(pitch: int, vel: float, rng: np.random.Generator) -> np.ndarray:
    if pitch in (35, 36):  # kick
        n = int(SR * 0.35)
        t = np.arange(n) / SR
        f = 45 + 90 * np.exp(-t * 30)
        return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 9) * vel
    if pitch in (38, 40, 37):  # snare
        n = int(SR * 0.25)
        t = np.arange(n) / SR
        noise = rng.uniform(-1, 1, n)
        b, a = butter(2, [1500, 8000], btype="band", fs=SR)
        return (lfilter(b, a, noise) * np.exp(-t * 18) + 0.4 * np.sin(2 * np.pi * 190 * t) * np.exp(-t * 25)) * vel
    if pitch in (42, 44, 46):  # hats
        n = int(SR * (0.35 if pitch == 46 else 0.06))
        t = np.arange(n) / SR
        b, a = butter(2, 7000, btype="high", fs=SR)
        return lfilter(b, a, rng.uniform(-1, 1, n)) * np.exp(-t * (8 if pitch == 46 else 60)) * vel * 0.5
    if pitch in (49, 51, 52, 55, 57, 59):  # cymbals
        n = int(SR * 1.2)
        t = np.arange(n) / SR
        b, a = butter(2, 5000, btype="high", fs=SR)
        return lfilter(b, a, rng.uniform(-1, 1, n)) * np.exp(-t * 3) * vel * 0.35
    # toms
    n = int(SR * 0.4)
    t = np.arange(n) / SR
    base = {41: 80, 43: 95, 45: 110, 47: 130, 48: 150, 50: 175}.get(pitch, 120)
    f = base * (1 + 0.5 * np.exp(-t * 20))
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 8) * vel


def _builtin_track(track: Track, score: Score, n_samples: int) -> np.ndarray:
    inst = instruments.get(track.instrument)
    out = np.zeros(n_samples + SR * 2)
    spb = 60.0 / score.bpm
    rng = np.random.default_rng(abs(hash(track.name)) % 2**32)
    for note in track.notes:
        start = int(note.start * spb * SR)
        dur = max(0.05, note.dur * spb)
        vel = note.vel / 127
        f = _midi_hz(note.pitch)
        if track.is_drums or inst.kind == "drums":
            sig = _drum(note.pitch, vel, rng)
        elif inst.kind == "guitar":
            ring = dur + 0.25
            sig = _pluck(f, ring, vel, bright=0.7 if "distorted" in inst.id or "crunch" in inst.id else 0.45,
                         decay=0.997, rng=rng)
            if "distorted" in inst.id or "crunch" in inst.id:
                drive = 6 if "distorted" in inst.id else 2.5
                sig = np.tanh(sig * drive) / np.tanh(drive)
            sig *= _env(len(sig), 0.001, min(0.08, ring / 4))
        elif inst.kind == "bass":
            sig = _pluck(f, dur + 0.1, vel, bright=0.15, decay=0.998, rng=rng)
            sig *= _env(len(sig), 0.002, 0.05)
        elif inst.kind == "keys":
            sig = _keys(f, dur + 0.3, vel)
        elif inst.kind in ("pad", "strings"):
            sig = _pad(f, dur + 0.15, vel)
        else:
            sig = _lead(f, dur, vel)
        end = min(len(out), start + len(sig))
        out[start:end] += sig[:end - start]
    return out[:n_samples]


def _fluidsynth_track(track: Track, score: Score, sf2: Path, n_samples: int) -> np.ndarray:
    from ..export.midi import score_to_midi
    solo = Score(score.bpm, score.time_sig, score.key, [track], score.title)
    with tempfile.TemporaryDirectory() as tmp:
        mid, wav = Path(tmp) / "t.mid", Path(tmp) / "t.wav"
        score_to_midi(solo).write(str(mid))
        subprocess.run(["fluidsynth", "-ni", "-g", "0.8", "-r", str(SR), "-F", str(wav), str(sf2), str(mid)],
                       check=True, capture_output=True)
        y, _ = sf.read(wav, always_2d=True)
    y = y.mean(axis=1)
    out = np.zeros(n_samples)
    out[:min(n_samples, len(y))] = y[:n_samples]
    return out


def engine() -> str:
    return "fluidsynth" if shutil.which("fluidsynth") and soundfont_path() else "builtin"


def render(score: Score, out_dir: str | Path, prefix: str = "") -> dict:
    """Write one WAV per track plus mix.wav. Returns {"mix": path, "stems": {name: path}}."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    seconds = score.seconds(max(score.length_beats(), score.beats_per_bar)) + 1.5
    n = int(seconds * SR)
    sf2 = soundfont_path() if engine() == "fluidsynth" else None
    stems, mix = {}, np.zeros(n)
    for track in score.tracks:
        if not track.notes:
            continue
        try:
            y = _fluidsynth_track(track, score, sf2, n) if sf2 else _builtin_track(track, score, n)
        except Exception:
            y = _builtin_track(track, score, n)
        peak = np.max(np.abs(y)) or 1.0
        y = y / peak * 0.8
        slug = "".join(c if c.isalnum() else "_" for c in track.name.lower())
        path = out_dir / f"{prefix}stem_{slug}.wav"
        sf.write(path, y.astype(np.float32), SR)
        stems[track.name] = path
        gain = 0.6 if track.is_drums else 0.5
        mix += y * gain
    peak = np.max(np.abs(mix)) or 1.0
    mix_path = out_dir / f"{prefix}mix.wav"
    sf.write(mix_path, (mix / peak * 0.9).astype(np.float32), SR)
    return {"mix": mix_path, "stems": stems, "engine": "fluidsynth" if sf2 else "builtin"}
