"""Optional AI composer: asks Claude to write the parts as notes (structured JSON).

Needs credentials for the Anthropic API: run `ant auth login`, or set
ANTHROPIC_API_KEY in .env. The result goes through the same tab and
playability pass as the rule-based composer.
"""
from __future__ import annotations

import json

from ..config import CLAUDE_MODEL
from ..music import instruments
from ..music.notes import Note, Score, Track, quantize
from ..music.playability import make_playable
from ..music.theory import midi_to_name
from ..music.tunings import get_tuning, tuning_from_dict
from .rules import ComposeRequest

SYSTEM = """You are a composer and session guitarist helping a musician write instrumental music.
You write parts as exact notes. Everything you write must be physically playable by a skilled human
on the named instrument and tuning: no reach beyond about five frets in low positions, at most four
fretting fingers (a barre counts as one), and picking speeds a human can sustain at the given tempo.
Musical quality matters more than difficulty: write parts that groove, breathe and have a clear idea.
Use the seed riff as inspiration. Develop it; do not copy it bar for bar unless asked for a variation.
Times are in beats (quarter notes) from the start of the section. Use a 16th-note grid (multiples of 0.25)."""

MODE_TEXT = {
    "variation": "Write a variation of the seed riff: keep its identity, change details, move it through the harmony.",
    "continuation": "Write what comes next after the seed riff: develop its motif into a longer phrase.",
    "new_section": "Write a contrasting new section that still belongs in the same song as the seed riff.",
}


def _schema(instrument_ids: list[str]) -> dict:
    note = {"type": "object", "properties": {
        "start": {"type": "number"}, "dur": {"type": "number"},
        "pitch": {"type": "integer"}, "vel": {"type": "integer"}},
        "required": ["start", "dur", "pitch", "vel"], "additionalProperties": False}
    track = {"type": "object", "properties": {
        "instrument": {"type": "string", "enum": instrument_ids},
        "notes": {"type": "array", "items": note}},
        "required": ["instrument", "notes"], "additionalProperties": False}
    return {"type": "object", "properties": {
        "idea": {"type": "string"},
        "chords": {"type": "array", "items": {"type": "string"}},
        "tracks": {"type": "array", "items": track}},
        "required": ["idea", "chords", "tracks"], "additionalProperties": False}


def _seed_text(seed: list[Note]) -> str:
    if not seed:
        return "(no seed riff: invent one in the style described)"
    lines = [f"{n.start:g} {n.dur:g} {midi_to_name(n.pitch)}({n.pitch})" for n in sorted(seed, key=lambda n: (n.start, n.pitch))[:400]]
    return "start dur pitch\n" + "\n".join(lines)


def compose_with_claude(req: ComposeRequest, style_notes: str = "") -> tuple[Score, dict]:
    import anthropic

    client = anthropic.Anthropic()
    bpb = req.time_sig[0] * 4 / req.time_sig[1]
    guitar_tuning = (tuning_from_dict(req.tuning) if isinstance(req.tuning, dict) and "instrument" in req.tuning
                     else get_tuning(req.tuning, capo=req.capo))
    bass_tuning = (tuning_from_dict(req.bass_tuning) if isinstance(req.bass_tuning, dict) and "instrument" in req.bass_tuning
                   else get_tuning(req.bass_tuning, default="bass4_standard"))
    selected = [instruments.get(i) for i in req.instruments]
    inst_lines = []
    for inst in selected:
        extra = ""
        if inst.kind == "guitar":
            extra = f" - tuning {guitar_tuning.label}: strings low to high {[midi_to_name(p) for p in guitar_tuning.open_pitches]}"
        elif inst.kind == "bass" and inst.fretted:
            extra = f" - tuning strings low to high {[midi_to_name(p) for p in bass_tuning.open_pitches]}"
        elif inst.kind == "drums":
            extra = " - General MIDI drum map (36 kick, 38 snare, 42 closed hat, 46 open hat, 49 crash, 51 ride, 41/45/48 toms)"
        inst_lines.append(f"- {inst.id}: {inst.label}{extra}")
    prompt = f"""{MODE_TEXT.get(req.mode, MODE_TEXT['continuation'])}
Section: {req.section}. Length: exactly {req.bars} bars of {req.time_sig[0]}/{req.time_sig[1]} ({req.bars * bpb:g} beats).
Tempo: {req.bpm:g} BPM. Key: {req.key}.
Chords heard in the reference: {', '.join(req.chords) if req.chords else 'unknown'}.
{('Style notes from the musician: ' + style_notes) if style_notes else ''}

Instruments (write one track for each, using these ids):
{chr(10).join(inst_lines)}

Seed riff:
{_seed_text(req.seed_notes)}

Return the parts as JSON. 'idea' is one or two sentences on what you wrote and why."""

    with client.beta.messages.stream(
        model=CLAUDE_MODEL,
        max_tokens=64000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={"effort": "high", "format": {"type": "json_schema", "schema": _schema([i.id for i in selected])}},
        system=SYSTEM,
        messages=[{"role": "user", "content": prompt}],
    ) as stream:
        message = stream.get_final_message()
    if message.stop_reason == "refusal":
        raise RuntimeError("Claude declined this request")
    if message.stop_reason == "max_tokens":
        raise RuntimeError("Claude's answer was cut off; try fewer bars or instruments")
    text = next(b.text for b in message.content if b.type == "text")
    data = json.loads(text)

    end = req.bars * bpb
    tracks, report = [], {"idea": data.get("idea", ""), "progression": data.get("chords", []), "playability": {}}
    for t in data.get("tracks", []):
        inst = instruments.get(t["instrument"])
        notes = [Note(float(n["start"]), max(0.25, float(n["dur"])), int(n["pitch"]), int(min(127, max(1, n["vel"]))))
                 for n in t.get("notes", []) if 0 <= float(n["start"]) < end and 0 <= int(n["pitch"]) <= 127]
        notes = quantize(notes, 0.25)
        if inst.kind == "drums":
            tracks.append(Track(inst.label, inst.id, notes, is_drums=True))
        elif inst.fretted:
            tuning = bass_tuning if inst.kind == "bass" else guitar_tuning
            notes, issues = make_playable(notes, tuning, req.bpm, bpb)
            report["playability"][inst.label] = issues
            tracks.append(Track(inst.label, inst.id, notes, tuning.to_dict()))
        else:
            tracks.append(Track(inst.label, inst.id, notes))
    score = Score(req.bpm, tuple(req.time_sig), req.key, tracks, req.title, bars=req.bars)
    score.trim()
    return score, report
