"""Analyse a reference recording: tempo, beat grid, key, time signature, chords, sections."""
from __future__ import annotations

import numpy as np

from .theory import NOTE_NAMES, chord_name

SR = 22050
HOP = 512

# Krumhansl-Schmuckler key profiles
_MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
_MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


def load(path: str, sr: int = SR) -> tuple[np.ndarray, int]:
    import librosa
    y, sr = librosa.load(path, sr=sr, mono=True)
    return y, sr


def detect_tempo(y: np.ndarray, sr: int = SR) -> dict:
    import librosa
    onset = librosa.onset.onset_strength(y=y, sr=sr, hop_length=HOP)
    tempo, beats = librosa.beat.beat_track(onset_envelope=onset, sr=sr, hop_length=HOP, units="time")
    bpm = float(np.atleast_1d(tempo)[0])
    beat_times = np.asarray(beats, dtype=float)
    if len(beat_times) >= 8:
        # Fit a line through the beat times: steadier than any single interval.
        slope = np.polyfit(np.arange(len(beat_times)), beat_times, 1)[0]
        bpm = float(60.0 / slope)
    alternatives = sorted({round(b, 1) for b in (bpm / 2, bpm * 2) if 50 <= b <= 240})
    return {"bpm": round(bpm, 1), "alternatives": alternatives, "beat_times": beat_times.tolist(),
            "onset_env": onset}


def detect_key(y: np.ndarray, sr: int = SR) -> dict:
    import librosa
    chroma = librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=HOP)
    profile = chroma.mean(axis=1)
    scores = []
    for tonic in range(12):
        for mode, ref in (("major", _MAJOR), ("minor", _MINOR)):
            r = np.corrcoef(profile, np.roll(ref, tonic))[0, 1]
            scores.append((float(r), tonic, mode))
    scores.sort(reverse=True)
    best = scores[0]
    return {"key": f"{NOTE_NAMES[best[1]]} {best[2]}", "confidence": round(best[0], 2),
            "runner_up": f"{NOTE_NAMES[scores[1][1]]} {scores[1][2]}"}


def detect_meter(y: np.ndarray, onset_env: np.ndarray, beat_times: list[float], sr: int = SR) -> dict:
    """Pick 3/4 or 4/4 from how the accent pattern repeats, then find the first downbeat.

    Accent strength per beat is compared with the beat 3/6 and 4/8 beats later.
    3/4 is only chosen on clear evidence; otherwise 4/4 (the user can override).
    """
    import librosa
    if len(beat_times) < 16:
        return {"time_sig": [4, 4], "downbeat_offset": 0, "confidence": 0.0}
    frames = librosa.time_to_frames(beat_times, sr=sr, hop_length=HOP)
    frames = frames[frames < len(onset_env)]
    accents = librosa.util.sync(onset_env[np.newaxis, :], frames, aggregate=np.max)[0, 1:]
    accents = accents / (accents.max() + 1e-9)
    n = len(accents)

    def lag_sim(lag: int) -> float:
        if n <= lag + 4:
            return -1.0
        return float(-np.mean(np.abs(accents[:-lag] - accents[lag:])))

    three = max(lag_sim(3), lag_sim(6))
    four = max(lag_sim(4), lag_sim(8))
    meter = 3 if three > four + 0.05 else 4
    phases = [float(accents[p::meter].mean()) for p in range(meter)]
    return {"time_sig": [meter, 4], "downbeat_offset": int(np.argmax(phases)),
            "confidence": round(abs(four - three), 3)}


def detect_chords(y: np.ndarray, beat_times: list[float], sr: int = SR) -> list[dict]:
    """Major/minor triad per beat from beat-synchronous chroma, merged into spans."""
    import librosa
    if len(beat_times) < 2:
        return []
    chroma = librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=HOP)
    frames = librosa.time_to_frames(beat_times, sr=sr, hop_length=HOP)
    sync = librosa.util.sync(chroma, frames, aggregate=np.median)
    templates, names = [], []
    for root in range(12):
        for q, iv in (("maj", [0, 4, 7]), ("min", [0, 3, 7])):
            t = np.zeros(12)
            t[[(root + i) % 12 for i in iv]] = 1
            templates.append(t / np.linalg.norm(t))
            names.append(chord_name(root, q))
    T = np.array(templates)
    norm = sync / (np.linalg.norm(sync, axis=0, keepdims=True) + 1e-9)
    sims = T @ norm
    labels = [names[i] if sims[i, k] > 0.55 else "N" for k, i in enumerate(sims.argmax(axis=0))]
    # sync returns one column per segment; segment k starts at beat k-1 (first column precedes beat 0).
    spans = []
    for k, lab in enumerate(labels):
        beat = k - 1
        if beat < 0:
            continue
        if spans and spans[-1]["chord"] == lab:
            spans[-1]["end_beat"] = beat + 1
        else:
            spans.append({"chord": lab, "start_beat": beat, "end_beat": beat + 1})
    # Absorb one-beat blips.
    cleaned = []
    for s in spans:
        if cleaned and s["end_beat"] - s["start_beat"] == 1 and s["chord"] != cleaned[-1]["chord"]:
            cleaned[-1]["end_beat"] = s["end_beat"]
            continue
        if cleaned and cleaned[-1]["chord"] == s["chord"]:
            cleaned[-1]["end_beat"] = s["end_beat"]
        else:
            cleaned.append(dict(s))
    for s in cleaned:
        s["start_s"] = round(beat_times[min(s["start_beat"], len(beat_times) - 1)], 2)
    return cleaned


def detect_sections(y: np.ndarray, beat_times: list[float], sr: int = SR) -> list[dict]:
    """Split the song into sections and label repeats with the same letter."""
    import librosa
    duration = len(y) / sr
    if len(beat_times) < 16 or duration < 25:
        return [{"label": "A", "start_s": 0.0, "end_s": round(duration, 2)}]
    chroma = librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=HOP)
    mfcc = librosa.feature.mfcc(y=y, sr=sr, hop_length=HOP, n_mfcc=13)
    frames = librosa.time_to_frames(beat_times, sr=sr, hop_length=HOP)
    feats = np.vstack([librosa.util.normalize(librosa.util.sync(chroma, frames), axis=0),
                       librosa.util.normalize(librosa.util.sync(mfcc, frames), axis=0)])
    k = int(np.clip(duration // 20, 2, 10))
    bounds = librosa.segment.agglomerative(feats, k)
    bounds = sorted(set([0, *bounds.tolist(), feats.shape[1]]))
    segs, means = [], []
    for a, b in zip(bounds[:-1], bounds[1:]):
        if b <= a:
            continue
        means.append(feats[:, a:b].mean(axis=1))
        start = 0.0 if a == 0 else beat_times[min(a - 1, len(beat_times) - 1)]
        end = duration if b >= feats.shape[1] else beat_times[min(b - 1, len(beat_times) - 1)]
        segs.append({"start_s": round(float(start), 2), "end_s": round(float(end), 2)})
    letters, protos = [], []
    for m in means:
        m = m / (np.linalg.norm(m) + 1e-9)
        sims = [float(m @ p) for p in protos]
        if sims and max(sims) > 0.97:
            letters.append(chr(ord("A") + int(np.argmax(sims))))
        else:
            protos.append(m)
            letters.append(chr(ord("A") + len(protos) - 1))
    for s, l in zip(segs, letters):
        s["label"] = l
    return segs


def analyze(path: str) -> dict:
    import librosa
    y, sr = load(path)
    duration = len(y) / sr
    tempo = detect_tempo(y, sr)
    meter = detect_meter(y, tempo.pop("onset_env"), tempo["beat_times"], sr)
    key = detect_key(y, sr)
    tuning_cents = float(librosa.estimate_tuning(y=y, sr=sr)) * 100
    return {
        "duration_s": round(duration, 2),
        "bpm": tempo["bpm"],
        "bpm_alternatives": tempo["alternatives"],
        "beat_times": [round(b, 4) for b in tempo["beat_times"]],
        "time_sig": meter["time_sig"],
        "downbeat_offset": meter["downbeat_offset"],
        "key": key["key"],
        "key_confidence": key["confidence"],
        "key_runner_up": key["runner_up"],
        "a4_offset_cents": round(tuning_cents, 1),
        "chords": detect_chords(y, tempo["beat_times"], sr),
        "sections": detect_sections(y, tempo["beat_times"], sr),
    }


def seconds_to_beats(times: np.ndarray, beat_times: list[float], bpm: float,
                     downbeat_offset: int = 0) -> np.ndarray:
    """Map times to beat positions using the detected beat grid (follows tempo drift).

    Beat 0 is the first downbeat. Outside the grid the nominal tempo is used.
    """
    times = np.asarray(times, dtype=float)
    spb = 60.0 / bpm
    if len(beat_times) < 2:
        return times / spb
    bt = np.asarray(beat_times, dtype=float)
    idx = np.arange(len(bt), dtype=float)
    beats = np.interp(times, bt, idx)
    before = times < bt[0]
    after = times > bt[-1]
    beats[before] = (times[before] - bt[0]) / spb
    beats[after] = idx[-1] + (times[after] - bt[-1]) / spb
    return beats - downbeat_offset
