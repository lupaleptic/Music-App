"""Symbolic music model: notes, tracks and scores, plus bar/beat layout for exporters.

Time is measured in beats (quarter notes). Exporters work in ticks: TPQ ticks per quarter.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

TPQ = 8  # ticks per quarter note -> 32nd-note resolution

# (ticks, note value (4 = quarter), dotted)
_DURATIONS = [
    (32, 1, False), (24, 2, True), (16, 2, False), (12, 4, True), (8, 4, False),
    (6, 8, True), (4, 8, False), (3, 16, True), (2, 16, False), (1, 32, False),
]


@dataclass
class Note:
    start: float          # beats from the start of the piece
    dur: float            # beats
    pitch: int            # MIDI pitch
    vel: int = 90
    string: int | None = None  # 0 = lowest string
    fret: int | None = None

    def end(self) -> float:
        return self.start + self.dur


@dataclass
class Track:
    name: str
    instrument: str                 # id in instruments.CATALOG
    notes: list[Note] = field(default_factory=list)
    tuning: dict | None = None      # Tuning.to_dict() for fretted tracks
    is_drums: bool = False

    def to_dict(self) -> dict:
        return {"name": self.name, "instrument": self.instrument, "tuning": self.tuning,
                "is_drums": self.is_drums, "notes": [asdict(n) for n in self.notes]}

    @staticmethod
    def from_dict(d: dict) -> "Track":
        return Track(d["name"], d["instrument"], [Note(**n) for n in d.get("notes", [])],
                     d.get("tuning"), d.get("is_drums", False))


@dataclass
class Score:
    bpm: float
    time_sig: tuple[int, int] = (4, 4)
    key: str = "E minor"
    tracks: list[Track] = field(default_factory=list)
    title: str = "Untitled"
    bars: int = 0  # fixed length in bars; 0 = as long as the notes

    @property
    def beats_per_bar(self) -> float:
        num, den = self.time_sig
        return num * 4.0 / den

    def length_beats(self) -> float:
        end = max((n.end() for t in self.tracks for n in t.notes), default=0.0)
        return end

    def n_bars(self) -> int:
        import math
        if self.bars:
            return self.bars
        return max(1, math.ceil(self.length_beats() / self.beats_per_bar - 1e-6))

    def seconds(self, beats: float) -> float:
        return beats * 60.0 / self.bpm

    def to_dict(self) -> dict:
        return {"bpm": self.bpm, "time_sig": list(self.time_sig), "key": self.key,
                "title": self.title, "bars": self.bars, "tracks": [t.to_dict() for t in self.tracks]}

    @staticmethod
    def from_dict(d: dict) -> "Score":
        return Score(float(d["bpm"]), tuple(d.get("time_sig", (4, 4))), d.get("key", "E minor"),
                     [Track.from_dict(t) for t in d.get("tracks", [])], d.get("title", "Untitled"),
                     int(d.get("bars", 0)))

    def trim(self) -> None:
        """Drop notes past the last bar and shorten notes that run over it."""
        if not self.bars:
            return
        end = self.bars * self.beats_per_bar
        for t in self.tracks:
            t.notes = [n for n in t.notes if n.start < end - 1e-6]
            for n in t.notes:
                n.dur = min(n.dur, end - n.start)


def quantize(notes: list[Note], grid: float = 0.25, min_dur: float | None = None) -> list[Note]:
    """Snap starts and lengths to a grid in beats (0.25 = 16th notes)."""
    min_dur = min_dur or grid
    out = []
    for n in notes:
        s = round(n.start / grid) * grid
        e = round(n.end() / grid) * grid
        out.append(Note(max(0.0, s), max(min_dur, e - s), n.pitch, n.vel, n.string, n.fret))
    # Remove duplicates (same pitch, same start).
    seen, uniq = set(), []
    for n in sorted(out, key=lambda n: (n.start, n.pitch)):
        k = (round(n.start, 4), n.pitch)
        if k not in seen:
            seen.add(k)
            uniq.append(n)
    return uniq


def split_ticks(ticks: int) -> list[tuple[int, int, bool]]:
    """Break a length in ticks into standard written durations (tied together)."""
    parts = []
    while ticks > 0:
        for t, value, dotted in _DURATIONS:
            if t <= ticks:
                parts.append((t, value, dotted))
                ticks -= t
                break
    return parts


@dataclass
class LaidBeat:
    """One rhythmic event inside a bar, ready for writing to a file."""
    start: int                 # ticks from the start of the bar
    ticks: int
    value: int                 # 1 whole, 2 half, 4 quarter, ...
    dotted: bool
    notes: list[Note]          # empty -> rest
    tied: bool = False         # continuation of the previous beat's notes


def layout_bars(track: Track, beats_per_bar: float, n_bars: int) -> list[list[LaidBeat]]:
    """Lay a track out as a single voice: bars of beats with rests and ties.

    Notes that start together form a chord. A note is cut short when the next
    onset arrives (tab is written as one voice per track).
    """
    bar_ticks = int(round(beats_per_bar * TPQ))
    total = bar_ticks * n_bars
    groups: dict[int, list[Note]] = {}
    for n in track.notes:
        t = int(round(n.start * TPQ))
        if 0 <= t < total:
            groups.setdefault(t, []).append(n)
    onsets = sorted(groups)
    # (start_tick, length_ticks, notes) segments covering the whole timeline
    segments: list[tuple[int, int, list[Note]]] = []
    cursor = 0
    for i, t in enumerate(onsets):
        if t > cursor:
            segments.append((cursor, t - cursor, []))
        nxt = onsets[i + 1] if i + 1 < len(onsets) else total
        length = max(int(round(max(n.dur for n in groups[t]) * TPQ)), 1)
        length = min(length, nxt - t)
        segments.append((t, length, sorted(groups[t], key=lambda n: n.pitch)))
        cursor = t + length
    if cursor < total:
        segments.append((cursor, total - cursor, []))

    bars: list[list[LaidBeat]] = [[] for _ in range(n_bars)]
    for start, length, notes in segments:
        pos, remaining, first = start, length, True
        while remaining > 0:
            bar = pos // bar_ticks
            in_bar = pos - bar * bar_ticks
            chunk = min(remaining, bar_ticks - in_bar)
            offset = in_bar
            for ticks, value, dotted in split_ticks(chunk):
                bars[bar].append(LaidBeat(offset, ticks, value, dotted, notes, tied=(not first) and bool(notes)))
                offset += ticks
                first = False
            pos += chunk
            remaining -= chunk
    return bars
