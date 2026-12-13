"""Assign each note a string and fret so the part is comfortable to play.

Notes that start together are a chord. For every chord we list the possible
fingerings, then a Viterbi pass picks the sequence with the least hand movement
and the smallest stretches.
"""
from __future__ import annotations

import itertools
import math
from dataclasses import dataclass

from .notes import Note
from .tunings import Tuning

MAX_CANDIDATES = 48


def fret_position_mm(fret: float, scale_mm: float) -> float:
    return scale_mm * (1 - 2 ** (-fret / 12))


def finger_point_mm(fret: int, scale_mm: float) -> float:
    """Where a fingertip sits for a fret: just behind the fret wire."""
    if fret <= 0:
        return 0.0
    return (fret_position_mm(fret - 1, scale_mm) + 3 * fret_position_mm(fret, scale_mm)) / 4


def stretch_mm(frets: list[int], scale_mm: float) -> float:
    fretted = [f for f in frets if f > 0]
    if len(fretted) < 2:
        return 0.0
    return finger_point_mm(max(fretted), scale_mm) - finger_point_mm(min(fretted), scale_mm)


def fingers_needed(frets: list[int]) -> int:
    """Fingers for a shape, letting the index finger barre the lowest fret."""
    fretted = [f for f in frets if f > 0]
    if not fretted:
        return 0
    low = min(fretted)
    at_low = sum(1 for f in fretted if f == low)
    return len(fretted) - (at_low - 1)


@dataclass
class Fingering:
    strings: list[int]
    frets: list[int]
    cost: float

    @property
    def position(self) -> float | None:
        fretted = [f for f in self.frets if f > 0]
        return sum(fretted) / len(fretted) if fretted else None


def fold_into_range(pitch: int, tuning: Tuning) -> int:
    lo = min(tuning.open_pitches)
    hi = max(tuning.open_pitches) + tuning.fret_count - tuning.capo
    while pitch < lo:
        pitch += 12
    while pitch > hi:
        pitch -= 12
    return pitch


def candidates(pitches: list[int], tuning: Tuning) -> list[Fingering]:
    opens = tuning.open_pitches
    max_fret = tuning.fret_count - tuning.capo
    per_pitch = []
    for p in pitches:
        opts = [(s, p - o) for s, o in enumerate(opens) if 0 <= p - o <= max_fret]
        per_pitch.append(opts)
    out = []
    for combo in itertools.product(*per_pitch):
        strings = [c[0] for c in combo]
        if len(set(strings)) != len(strings):
            continue
        frets = [c[1] for c in combo]
        stretch = stretch_mm(frets, tuning.scale_length_mm)
        fingers = fingers_needed(frets)
        cost = 0.0
        cost += max(0.0, stretch - 60) * 0.05 + max(0.0, stretch - 120) * 0.5
        cost += max(0, fingers - 4) * 20
        fretted = [f for f in frets if f > 0]
        cost += (sum(fretted) / len(fretted)) * 0.04 if fretted else 0
        cost += sum(0.3 for f in frets if f > 15)
        out.append(Fingering(strings, frets, cost))
        if len(out) > 4000:
            break
    out.sort(key=lambda f: f.cost)
    return out[:MAX_CANDIDATES]


def transition_cost(a: Fingering, b: Fingering, gap_beats: float) -> float:
    pa, pb = a.position, b.position
    if pa is None or pb is None:
        return 0.0
    jump = abs(pa - pb)
    hurry = 1.0 / max(gap_beats, 0.125)
    return jump * 0.25 + max(0.0, jump - 4) * 0.4 * hurry


def assign_tab(notes: list[Note], tuning: Tuning) -> list[dict]:
    """Set string/fret on every note in place. Returns a list of warnings.

    Pitches outside the instrument's range are moved by octaves. Chords with more
    notes than strings lose their inner notes.
    """
    warnings: list[dict] = []
    if not notes:
        return warnings
    groups: dict[float, list[Note]] = {}
    for n in notes:
        groups.setdefault(round(n.start, 4), []).append(n)
    times = sorted(groups)
    n_strings = len(tuning.strings)

    events: list[tuple[float, list[Note], list[Fingering]]] = []
    for t in times:
        chord = sorted(groups[t], key=lambda n: n.pitch)
        for n in chord:
            folded = fold_into_range(n.pitch, tuning)
            if folded != n.pitch:
                warnings.append({"beat": t, "kind": "range", "severity": "warning",
                                 "message": f"Note moved {'up' if folded > n.pitch else 'down'} an octave to fit the instrument"})
                n.pitch = folded
        # Drop exact duplicates, then inner notes until the chord fits.
        uniq: dict[int, Note] = {}
        for n in chord:
            uniq.setdefault(n.pitch, n)
        chord = sorted(uniq.values(), key=lambda n: n.pitch)
        while len(chord) > n_strings:
            chord.pop(len(chord) // 2)
            warnings.append({"beat": t, "kind": "chord", "severity": "warning",
                             "message": "Chord had more notes than strings; an inner note was dropped"})
        cands = candidates([n.pitch for n in chord], tuning)
        while not cands and len(chord) > 1:
            chord.pop(len(chord) // 2)
            cands = candidates([n.pitch for n in chord], tuning)
            warnings.append({"beat": t, "kind": "chord", "severity": "warning",
                             "message": "No fingering fits this chord; an inner note was dropped"})
        groups[t] = chord
        events.append((t, chord, cands))

    # Viterbi over events.
    best_cost = [f.cost for f in events[0][2]]
    back: list[list[int]] = [[-1] * len(events[0][2])]
    for i in range(1, len(events)):
        gap = events[i][0] - events[i - 1][0]
        prev = events[i - 1][2]
        costs, ptrs = [], []
        for f in events[i][2]:
            best, arg = math.inf, 0
            for j, pf in enumerate(prev):
                c = best_cost[j] + transition_cost(pf, f, gap)
                if c < best:
                    best, arg = c, j
            costs.append(best + f.cost)
            ptrs.append(arg)
        best_cost, back = costs, back + [ptrs]
    idx = min(range(len(best_cost)), key=best_cost.__getitem__)
    for i in range(len(events) - 1, -1, -1):
        _, chord, cands = events[i]
        f = cands[idx]
        for n, s, fr in zip(chord, f.strings, f.frets):
            n.string, n.fret = s, fr
        idx = back[i][idx]

    kept = {id(n) for chord in groups.values() for n in chord}
    notes[:] = [n for n in notes if id(n) in kept]
    return warnings
