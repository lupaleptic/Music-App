"""Find passages a human could not play, and optionally repair them.

Only physical limits are checked (reach, finger count, picking speed, hand
jumps), not difficulty. Anything a skilled player can do passes.
"""
from __future__ import annotations

from .notes import Note
from .tab import assign_tab, fingers_needed, stretch_mm
from .tunings import Tuning

# Fingertip reach in millimetres between the lowest and highest fretted note.
HARD_STRETCH_MM = 125.0      # about frets 1-5 near the nut: hard, still possible
IMPOSSIBLE_STRETCH_MM = 160.0  # beyond frets 1-6 near the nut
# Time between successive onsets on one instrument.
FAST_ONSET_S = 0.055         # ~18 notes per second: shred territory
IMPOSSIBLE_ONSET_S = 0.042   # ~24 notes per second: not humanly picked


def _events(notes: list[Note]) -> list[tuple[float, list[Note]]]:
    groups: dict[float, list[Note]] = {}
    for n in notes:
        groups.setdefault(round(n.start, 4), []).append(n)
    return sorted(groups.items())


def check(notes: list[Note], tuning: Tuning, bpm: float, beats_per_bar: float) -> list[dict]:
    issues: list[dict] = []
    spb = 60.0 / bpm
    events = _events(notes)

    def issue(beat, kind, severity, message):
        issues.append({"beat": beat, "bar": int(beat // beats_per_bar) + 1,
                       "beat_in_bar": round(beat % beats_per_bar + 1, 2),
                       "time_s": round(beat * spb, 2), "kind": kind,
                       "severity": severity, "message": message})

    prev_t, prev_pos, run = None, None, 0
    for t, chord in events:
        frets = [n.fret for n in chord if n.fret is not None]
        strings = [n.string for n in chord if n.string is not None]
        if len(set(strings)) != len(strings):
            issue(t, "string", "error", "Two notes need the same string at once")
        if frets:
            mm = stretch_mm(frets, tuning.scale_length_mm)
            if mm > IMPOSSIBLE_STRETCH_MM:
                issue(t, "stretch", "error", f"Stretch of {mm:.0f} mm between frets {min(f for f in frets if f)}-{max(frets)} is beyond human reach")
            elif mm > HARD_STRETCH_MM:
                issue(t, "stretch", "warning", f"Wide stretch ({mm:.0f} mm); playable for large hands")
            if fingers_needed(frets) > 4:
                issue(t, "fingers", "error", f"Shape needs {fingers_needed(frets)} fretting fingers")
        fretted = [f for f in frets if f > 0]
        pos = sum(fretted) / len(fretted) if fretted else None
        if prev_t is not None:
            gap_s = (t - prev_t) * spb
            if gap_s < IMPOSSIBLE_ONSET_S:
                run += 1
                if run >= 3:
                    issue(t, "speed", "error", f"{1 / gap_s:.0f} notes per second; faster than a human can pick")
            elif gap_s < FAST_ONSET_S:
                run = 0
                issue(t, "speed", "warning", f"{1 / gap_s:.0f} notes per second; shred speed")
            else:
                run = 0
            if pos is not None and prev_pos is not None:
                jump = abs(pos - prev_pos)
                if jump >= 9 and gap_s < 0.07:
                    issue(t, "jump", "error", f"Hand jumps {jump:.0f} frets in {gap_s * 1000:.0f} ms")
                elif jump >= 7 and gap_s < 0.12:
                    issue(t, "jump", "warning", f"Fast position shift of {jump:.0f} frets")
        prev_t = t
        if pos is not None:
            prev_pos = pos
    # Collapse repeated warnings at the same place.
    seen, unique = set(), []
    for i in issues:
        k = (i["beat"], i["kind"])
        if k not in seen:
            seen.add(k)
            unique.append(i)
    return unique


def make_playable(notes: list[Note], tuning: Tuning, bpm: float, beats_per_bar: float,
                  max_rounds: int = 6) -> tuple[list[Note], list[dict]]:
    """Remove the smallest number of notes needed to clear every error.

    Over-fast runs keep every other note; impossible shapes lose inner notes.
    Returns (notes, remaining issues).
    """
    notes = [Note(**n.__dict__) for n in notes]
    for _ in range(max_rounds):
        assign_tab(notes, tuning)
        errors = [i for i in check(notes, tuning, bpm, beats_per_bar) if i["severity"] == "error"]
        if not errors:
            break
        drop: set[int] = set()
        events = _events(notes)
        index = {t: chord for t, chord in events}
        times = [t for t, _ in events]
        for e in errors:
            chord = index.get(e["beat"])
            if not chord:
                continue
            if e["kind"] == "speed":
                k = times.index(e["beat"])
                for t in times[max(0, k - 3):k + 1:2]:
                    drop.update(id(n) for n in index[t])
            elif e["kind"] == "jump":
                drop.update(id(n) for n in chord)
            elif len(chord) > 1:
                inner = sorted(chord, key=lambda n: n.pitch)[1:-1] or chord[:1]
                drop.add(id(inner[len(inner) // 2]))
        if not drop:
            break
        notes = [n for n in notes if id(n) not in drop]
    assign_tab(notes, tuning)
    return notes, check(notes, tuning, bpm, beats_per_bar)
