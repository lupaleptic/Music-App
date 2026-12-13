"""How closely does a new part copy the reference? Compares melodic and rhythmic n-grams."""
from __future__ import annotations

from .notes import Note


def _features(notes: list[Note]) -> tuple[list[tuple], list[tuple]]:
    seq = sorted(notes, key=lambda n: (n.start, -n.pitch))
    # Top note of each onset = the line people hear.
    tops, seen = [], set()
    for n in seq:
        if n.start not in seen:
            seen.add(n.start)
            tops.append(n)
    intervals = [b.pitch - a.pitch for a, b in zip(tops, tops[1:])]
    iois = [round(b.start - a.start, 2) for a, b in zip(tops, tops[1:])]
    mel = [tuple(intervals[i:i + 4]) for i in range(len(intervals) - 3)]
    rhy = [tuple(iois[i:i + 4]) for i in range(len(iois) - 3)]
    return mel, rhy


def similarity(new: list[Note], reference: list[Note]) -> dict:
    """Share of the new part's 4-note shapes that also occur in the reference (0-100)."""
    nm, nr = _features(new)
    rm, rr = _features(reference)
    if not nm or not rm:
        return {"melodic": 0, "rhythmic": 0, "verdict": "not enough notes to compare"}
    rmset, rrset = set(rm), set(rr)
    mel = 100 * sum(1 for g in nm if g in rmset) / len(nm)
    rhy = 100 * sum(1 for g in nr if g in rrset) / max(1, len(nr))
    if mel >= 60:
        verdict = "very close to the reference: it mostly reuses its melodic shapes"
    elif mel >= 30:
        verdict = "clearly inspired by the reference, with its own material"
    else:
        verdict = "new material"
    return {"melodic": round(mel), "rhythmic": round(rhy), "verdict": verdict}
