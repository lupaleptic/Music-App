"""Compose-first engine: writes new parts from a seed riff, entirely as notes.

Everything is symbolic, so the tabs are exact and every guitar/bass part is
run through the playability checker before it is returned.

Modes
  variation     same riff shape, moved through a chord progression and varied
  continuation  what comes next: motif development (A A' B A'')
  new_section   a contrasting part (chorus / bridge / verse) built from the seed's feel
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

from ..music import instruments
from ..music.notes import Note, Score, Track, quantize
from ..music.playability import make_playable
from ..music.tab import assign_tab
from ..music.theory import (CHORD_INTERVALS, diatonic_step, diatonic_triads, parse_chord, parse_key,
                            scale_pcs, snap_to_scale)
from ..music.tunings import Tuning, get_tuning, tuning_from_dict

PROGRESSIONS = {
    "minor": [[0, 5, 2, 6], [0, 3, 5, 4], [0, 6, 5, 6], [0, 4, 3, 0], [0, 0, 5, 6], [0, 2, 3, 4]],
    "major": [[0, 4, 5, 3], [0, 3, 4, 3], [5, 3, 0, 4], [0, 5, 3, 4], [0, 0, 3, 4], [3, 4, 0, 0]],
}
SECTION_FEEL = {
    "verse": {"register": 0, "density": 1.0, "drums": "groove"},
    "chorus": {"register": 5, "density": 0.8, "drums": "drive"},
    "bridge": {"register": 3, "density": 0.6, "drums": "halftime"},
    "intro": {"register": 0, "density": 0.7, "drums": "sparse"},
    "outro": {"register": 0, "density": 0.6, "drums": "sparse"},
}


@dataclass
class ComposeRequest:
    mode: str = "continuation"            # variation | continuation | new_section
    section: str = "verse"
    bars: int = 8
    bpm: float = 120.0
    time_sig: tuple[int, int] = (4, 4)
    key: str = "E minor"
    instruments: list[str] = field(default_factory=lambda: ["guitar_distorted", "bass_electric", "drums_rock"])
    tuning: dict | str = "standard"
    bass_tuning: dict | str = "bass4_standard"
    capo: int = 0
    seed_notes: list[Note] = field(default_factory=list)
    chords: list[str] = field(default_factory=list)   # one per bar, optional (from the reference)
    random_seed: int | None = None
    title: str = "Sketch"


# ---------------------------------------------------------------------------
# helpers

def _chord_pcs(root: int, quality: str) -> list[int]:
    return [(root + i) % 12 for i in CHORD_INTERVALS.get(quality, [0, 4, 7])]


def _progression(req: ComposeRequest, rng: random.Random) -> list[tuple[int, str]]:
    tonic, mode = parse_key(req.key)
    triads = diatonic_triads(tonic, mode)
    parsed = [parse_chord(c) for c in req.chords if c and c != "N"]
    parsed = [p for p in parsed if p]
    if parsed and req.mode != "new_section":
        return [parsed[i % len(parsed)] for i in range(req.bars)]
    family = "minor" if mode in ("minor", "dorian", "phrygian", "harmonic_minor", "blues", "minor_pentatonic") else "major"
    options = PROGRESSIONS[family]
    if req.mode == "new_section" and req.section == "bridge":
        options = [p for p in options if p[0] != 0] or options
    degrees = rng.choice(options)
    prog = [triads[degrees[i % len(degrees)]] for i in range(req.bars)]
    if req.bars >= 4 and req.section != "bridge":
        prog[-1] = triads[4] if req.mode == "continuation" else prog[-1]
    return prog


def _seed_bars(seed: list[Note], beats_per_bar: float) -> list[list[Note]]:
    if not seed:
        return []
    start = min(n.start for n in seed)
    first_bar = int(start // beats_per_bar)
    shifted = [Note(n.start - first_bar * beats_per_bar, n.dur, n.pitch, n.vel) for n in seed]
    n_bars = int(max(n.start for n in shifted) // beats_per_bar) + 1
    bars = [[] for _ in range(n_bars)]
    for n in shifted:
        b = int(n.start // beats_per_bar)
        bars[b].append(Note(n.start - b * beats_per_bar, n.dur, n.pitch, n.vel))
    return [b for b in bars if b][:4]


def _is_chordal(seed: list[Note]) -> bool:
    onsets: dict[float, int] = {}
    for n in seed:
        onsets[n.start] = onsets.get(n.start, 0) + 1
    return bool(onsets) and sum(onsets.values()) / len(onsets) >= 1.8


def _rhythm_template(beats_per_bar: float, density: float, rng: random.Random) -> list[tuple[float, float]]:
    """(start, dur) pairs for one bar when there is no seed."""
    patterns = [
        [0, 0.5, 1, 1.5, 2, 2.5, 3, 3.5],
        [0, 0.75, 1.5, 2, 2.5, 3.25],
        [0, 0.5, 0.75, 1.5, 2, 2.5, 2.75, 3.5],
        [0, 1, 1.5, 2.5, 3],
        [0, 0.25, 0.5, 1, 1.5, 2, 2.25, 2.5, 3, 3.5],
    ]
    pat = [p * beats_per_bar / 4 for p in rng.choice(patterns)]
    pat = [p for i, p in enumerate(pat) if i == 0 or rng.random() < density]
    out = []
    for i, p in enumerate(pat):
        nxt = pat[i + 1] if i + 1 < len(pat) else beats_per_bar
        out.append((p, nxt - p))
    return out


def _nearest_pc(pitch: int, pcs: list[int]) -> int:
    best = pitch
    for d in range(0, 7):
        for cand in (pitch - d, pitch + d):
            if cand % 12 in pcs:
                return cand
    return best


# ---------------------------------------------------------------------------
# guitar / lead line

def _vary_bar(bar: list[Note], shift_steps: int, tonic: int, mode: str, chord_pcs: list[int],
              amount: float, rng: random.Random) -> list[Note]:
    out = []
    for n in bar:
        p = diatonic_step(n.pitch, shift_steps, tonic, mode) if shift_steps else n.pitch
        start, dur = n.start, n.dur
        r = rng.random()
        if r < amount * 0.35:
            p = diatonic_step(p, rng.choice([-1, 1]), tonic, mode)
        elif r < amount * 0.5 and dur >= 0.5:
            out.append(Note(start, dur / 2, p, n.vel))
            start, dur = start + dur / 2, dur / 2
            p = diatonic_step(p, rng.choice([-1, 1, 2]), tonic, mode)
        elif r < amount * 0.6:
            continue  # leave space
        if abs(start % 1.0) < 1e-6:  # on the beat: favour chord tones
            p = _nearest_pc(p, chord_pcs)
        out.append(Note(start, dur, p, n.vel))
    return out or [Note(0, bar[0].dur if bar else 1, bar[0].pitch if bar else 52)]


def _markov_line(seed: list[Note], beats: float, tonic: int, mode: str, low: int, high: int,
                 rng: random.Random) -> list[Note]:
    """Generate a line whose steps and rhythms follow the seed's habits."""
    pcs = scale_pcs(tonic, mode)
    tops = sorted({n.start: n for n in sorted(seed, key=lambda n: n.pitch)}.values(), key=lambda n: n.start)
    steps, durs = [], []
    for a, b in zip(tops, tops[1:]):
        s = 0
        if b.pitch != a.pitch:
            direction = 1 if b.pitch > a.pitch else -1
            p = a.pitch
            while p != b.pitch and abs(s) < 8:
                p += direction
                if p % 12 in pcs:
                    s += direction
        steps.append(s)
        durs.append(min(2.0, max(0.25, round((b.start - a.start) * 4) / 4)))
    if not steps:
        steps, durs = [0, 1, -1, 2, -2, 1], [0.5, 0.5, 0.25, 0.25, 1.0, 0.5]
    trans: dict[int, list[int]] = {}
    for a, b in zip(steps, steps[1:]):
        trans.setdefault(a, []).append(b)
    p = snap_to_scale(tops[-1].pitch if tops else (low + high) // 2, tonic, mode)
    t, s, out = 0.0, rng.choice(steps), []
    while t < beats - 1e-6:
        d = min(rng.choice(durs), beats - t)
        out.append(Note(t, d, p, 88 + rng.randint(-8, 8)))
        t += d
        s = rng.choice(trans.get(s, steps))
        p = diatonic_step(p, s, tonic, mode) if s else p
        while p > high:
            p -= 12
        while p < low:
            p += 12
    return out


def _guitar_part(req: ComposeRequest, prog, tuning: Tuning, rng: random.Random, feel: dict) -> list[Note]:
    tonic, mode = parse_key(req.key)
    bpb = req.time_sig[0] * 4 / req.time_sig[1]
    seed_bars = _seed_bars(req.seed_notes, bpb)
    chordal = _is_chordal(req.seed_notes)
    low = min(tuning.open_pitches)
    seed_pitches = [n.pitch for n in req.seed_notes] or [low + 12]
    center = int(sum(seed_pitches) / len(seed_pitches)) + feel["register"]
    notes: list[Note] = []

    if not seed_bars:  # no reference notes: invent a motif per two bars
        for b in range(req.bars):
            root, q = prog[b]
            pcs = _chord_pcs(root, q)
            if b % 2 == 0:
                rhythm = _rhythm_template(bpb, feel["density"], rng)
            for start, dur in rhythm:
                p = _nearest_pc(center + rng.randint(-5, 7), pcs if start % 1 == 0 else scale_pcs(tonic, mode))
                notes.append(Note(b * bpb + start, dur, p, 92))
        return notes

    first_root = prog[0][0]
    for b in range(req.bars):
        root, q = prog[b]
        pcs = _chord_pcs(root, q)
        src = seed_bars[b % len(seed_bars)]
        # diatonic distance from the progression's first chord to this one
        shift = 0
        if req.mode != "continuation" or b % 4 != 0:
            interval = (root - first_root) % 12
            steps_up = sum(1 for k in range(1, interval + 1) if (first_root + k) % 12 in scale_pcs(tonic, mode))
            shift = steps_up if steps_up <= 3 else steps_up - 7
        if req.mode == "variation":
            amount = 0.15 + 0.1 * (b % 4)
            bar = _vary_bar(src, shift, tonic, mode, pcs, amount, rng)
        elif req.mode == "continuation":
            phrase = b % 4
            if phrase == 2:
                bar = _markov_line(req.seed_notes, bpb, tonic, mode, low, low + 24, rng)
            else:
                bar = _vary_bar(src, shift, tonic, mode, pcs, 0.1 + 0.15 * phrase, rng)
        else:  # new_section: keep the feel, change the shape
            if chordal:
                bar = _vary_bar(src, shift, tonic, mode, pcs, 0.2, rng)
            else:
                rhythm = [(n.start, n.dur) for n in sorted(src, key=lambda n: n.start)]
                if feel["density"] < 1:
                    rhythm = [r for i, r in enumerate(rhythm) if i % 2 == 0 or rng.random() < feel["density"]]
                    rhythm = [(s, (rhythm[i + 1][0] if i + 1 < len(rhythm) else bpb) - s) for i, (s, _) in enumerate(rhythm)]
                bar, prev = [], center
                for s, d in rhythm:
                    target = pcs if s % 1 == 0 else scale_pcs(tonic, mode)
                    prev = _nearest_pc(prev + rng.choice([-3, -2, -1, 1, 2, 3, 0]), target)
                    bar.append(Note(s, d, prev, 92))
            if feel["register"]:
                bar = [Note(n.start, n.dur, n.pitch + (12 if n.pitch < center - 6 else 0), n.vel) for n in bar]
        if b == req.bars - 1 and req.mode != "new_section":  # resolve the phrase
            last = max(bar, key=lambda n: n.start)
            last.pitch = _nearest_pc(last.pitch, [tonic])
        notes.extend(Note(b * bpb + n.start, n.dur, n.pitch, n.vel) for n in bar)

    if chordal and req.mode != "new_section":
        return notes
    if chordal:
        # power-chord the downbeats of a chordal seed's new section
        extra = [Note(n.start, n.dur, n.pitch + 7, n.vel) for n in notes if n.start % 1 == 0]
        notes.extend(extra)
    return notes


# ---------------------------------------------------------------------------
# accompaniment

def _bass_part(req: ComposeRequest, prog, guitar: list[Note], tuning: Tuning, rng: random.Random) -> list[Note]:
    bpb = req.time_sig[0] * 4 / req.time_sig[1]
    lo = min(tuning.open_pitches)
    onsets: dict[int, list[float]] = {}
    for n in guitar:
        onsets.setdefault(int(n.start // bpb), []).append(n.start % bpb)
    out = []
    for b, (root, _q) in enumerate(prog):
        pitch = lo + ((root - lo) % 12)
        hits = sorted(set(round(x * 2) / 2 for x in onsets.get(b, [])))  # follow the riff on 8ths
        if len(hits) < 2:
            hits = [i * 1.0 for i in range(int(bpb))]
        for i, h in enumerate(hits):
            nxt = hits[i + 1] if i + 1 < len(hits) else bpb
            p = pitch + (12 if (i % 4 == 3 and rng.random() < 0.3) else 0)
            out.append(Note(b * bpb + h, nxt - h, p, 100 if h % 1 == 0 else 85))
    return out


def _drum_part(req: ComposeRequest, feel: dict, guitar: list[Note], rng: random.Random) -> list[Note]:
    KICK, SNARE, HAT, OPEN, CRASH, RIDE, TOM_H, TOM_M, TOM_L = 36, 38, 42, 46, 49, 51, 48, 45, 41
    num = req.time_sig[0]
    bpb = num * 4 / req.time_sig[1]
    style = feel["drums"]
    accents: dict[int, set[float]] = {}
    for n in guitar:
        accents.setdefault(int(n.start // bpb), set()).add(round((n.start % bpb) * 2) / 2)
    out = []
    for b in range(req.bars):
        base = b * bpb
        cymbal = RIDE if style == "drive" else HAT
        step = 1.0 if style == "sparse" else 0.5
        t = 0.0
        while t < bpb - 1e-6:
            out.append(Note(base + t, 0.25, cymbal, 90 if t % 1 == 0 else 70))
            t += step
        if num == 3:
            kicks, snares = [0.0], [1.0, 2.0]
        elif style == "halftime":
            kicks, snares = [0.0, 1.5], [2.0]
        else:
            kicks, snares = [0.0, 2.0], [1.0, 3.0]
            kicks += [a for a in accents.get(b, set()) if a not in snares and a % 1 == 0.5 and rng.random() < 0.5]
        for k in kicks:
            out.append(Note(base + k, 0.25, KICK, 110))
        for s in snares:
            out.append(Note(base + s, 0.25, SNARE, 108))
        if b == 0 and style in ("drive", "groove"):
            out.append(Note(base, 1.0, CRASH, 110))
        if b == req.bars - 1 and req.bars >= 4:  # fill in the last beat
            out = [n for n in out if not (n.start >= base + bpb - 1 and n.pitch in (HAT, RIDE, SNARE))]
            for i, tom in enumerate([SNARE, TOM_H, TOM_M, TOM_L]):
                out.append(Note(base + bpb - 1 + i * 0.25, 0.25, tom, 100))
    return out


def _chord_voicing(root: int, quality: str, center: int) -> list[int]:
    pcs = _chord_pcs(root, quality)
    base = center - ((center - root) % 12)
    return [base + ((pc - root) % 12) for pc in pcs] + [base + 12]


def _keys_part(req: ComposeRequest, prog, kind: str) -> list[Note]:
    bpb = req.time_sig[0] * 4 / req.time_sig[1]
    out = []
    for b, (root, q) in enumerate(prog):
        voicing = _chord_voicing(root, q, 55 if kind != "strings" else 52)
        if kind in ("pad", "strings"):
            out += [Note(b * bpb, bpb, p, 70) for p in voicing]
        else:  # piano/organ comping on the beats
            for beat in range(int(bpb)):
                out += [Note(b * bpb + beat, 0.9, p, 80 if beat == 0 else 65) for p in voicing]
    return out


def _lead_part(req: ComposeRequest, rng: random.Random) -> list[Note]:
    tonic, mode = parse_key(req.key)
    bpb = req.time_sig[0] * 4 / req.time_sig[1]
    line = _markov_line(req.seed_notes, req.bars * bpb, tonic, mode, 67, 86, rng)
    return [Note(n.start, max(n.dur, 0.5), n.pitch, n.vel) for i, n in enumerate(line) if i % 2 == 0 or n.dur >= 1]


# ---------------------------------------------------------------------------

def compose(req: ComposeRequest) -> tuple[Score, dict]:
    rng = random.Random(req.random_seed)
    feel = SECTION_FEEL.get(req.section, SECTION_FEEL["verse"])
    bpb = req.time_sig[0] * 4 / req.time_sig[1]
    prog = _progression(req, rng)
    guitar_tuning = (tuning_from_dict(req.tuning) if isinstance(req.tuning, dict) and "instrument" in req.tuning
                     else get_tuning(req.tuning, capo=req.capo))
    bass_tuning = (tuning_from_dict(req.bass_tuning) if isinstance(req.bass_tuning, dict) and "instrument" in req.bass_tuning
                   else get_tuning(req.bass_tuning, default="bass4_standard"))
    selected = [instruments.get(i) for i in req.instruments] or [instruments.get("guitar_distorted")]
    tracks: list[Track] = []
    report: dict = {"progression": [], "playability": {}}
    from ..music.theory import chord_name
    report["progression"] = [chord_name(r, q) for r, q in prog]

    guitar_notes: list[Note] = []
    guitars = [i for i in selected if i.kind == "guitar"]
    for gi, inst in enumerate(guitars):
        if gi == 0:
            notes = _guitar_part(req, prog, guitar_tuning, rng, feel)
        else:  # second guitar: a lead line over the riff
            tonic, mode = parse_key(req.key)
            notes = _markov_line(req.seed_notes, req.bars * bpb, tonic, mode, 60, 79, rng)
        notes = quantize(notes, 0.25)
        notes, issues = make_playable(notes, guitar_tuning, req.bpm, bpb)
        name = inst.label if gi == 0 else f"{inst.label} (lead)"
        tracks.append(Track(name, inst.id, notes, guitar_tuning.to_dict()))
        report["playability"][name] = issues
        guitar_notes = guitar_notes or notes
    for inst in selected:
        if inst.kind == "bass":
            notes = quantize(_bass_part(req, prog, guitar_notes, bass_tuning, rng), 0.25)
            if inst.fretted:
                notes, issues = make_playable(notes, bass_tuning, req.bpm, bpb)
                report["playability"][inst.label] = issues
                tracks.append(Track(inst.label, inst.id, notes, bass_tuning.to_dict()))
            else:
                tracks.append(Track(inst.label, inst.id, notes))
        elif inst.kind == "drums":
            tracks.append(Track(inst.label, inst.id, _drum_part(req, feel, guitar_notes, rng), is_drums=True))
        elif inst.kind in ("keys", "pad", "strings"):
            tracks.append(Track(inst.label, inst.id, _keys_part(req, prog, inst.kind)))
        elif inst.kind == "lead":
            tracks.append(Track(inst.label, inst.id, quantize(_lead_part(req, rng), 0.25)))
    score = Score(req.bpm, tuple(req.time_sig), req.key, tracks, req.title, bars=req.bars)
    score.trim()
    return score, report


def retab(score: Score) -> dict:
    """Re-run string/fret assignment on every fretted track (after edits or a tuning change)."""
    issues = {}
    bpb = score.beats_per_bar
    for t in score.tracks:
        if t.tuning and instruments.get(t.instrument).fretted:
            tuning = tuning_from_dict(t.tuning)
            assign_tab(t.notes, tuning)
            from ..music.playability import check
            issues[t.name] = check(t.notes, tuning, score.bpm, bpb)
    return issues
