"""Instrument catalog shared by the checkboxes, prompts, composer, renderer and exporters."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Instrument:
    id: str
    label: str
    group: str
    kind: str          # guitar | bass | drums | keys | pad | lead | strings
    gm_program: int    # General MIDI program (0-based)
    prompt: str        # wording used in text prompts for audio models
    stem: str          # which Demucs stem it most likely lands in
    fretted: bool = False


CATALOG: list[Instrument] = [
    Instrument("guitar_clean", "Electric guitar (clean)", "Guitars", "guitar", 27, "clean electric guitar", "guitar", True),
    Instrument("guitar_crunch", "Electric guitar (crunch)", "Guitars", "guitar", 29, "crunchy overdriven electric guitar", "guitar", True),
    Instrument("guitar_distorted", "Electric guitar (distorted)", "Guitars", "guitar", 30, "heavy distorted electric guitar", "guitar", True),
    Instrument("guitar_acoustic", "Acoustic guitar (steel)", "Guitars", "guitar", 25, "steel-string acoustic guitar", "guitar", True),
    Instrument("guitar_nylon", "Classical guitar (nylon)", "Guitars", "guitar", 24, "nylon-string classical guitar", "guitar", True),
    Instrument("guitar_lead", "Lead guitar", "Guitars", "guitar", 29, "melodic lead guitar", "guitar", True),
    Instrument("bass_electric", "Electric bass", "Bass", "bass", 33, "electric bass guitar", "bass", True),
    Instrument("bass_synth", "Synth bass", "Bass", "bass", 38, "synth bass", "bass", False),
    Instrument("bass_upright", "Upright bass", "Bass", "bass", 32, "upright acoustic bass", "bass", False),
    Instrument("drums_rock", "Drum kit (rock)", "Drums", "drums", 0, "punchy rock drum kit", "drums", False),
    Instrument("drums_electronic", "Drum machine", "Drums", "drums", 0, "electronic drum machine", "drums", False),
    Instrument("percussion", "Hand percussion", "Drums", "drums", 0, "hand percussion", "drums", False),
    Instrument("piano", "Piano", "Keys", "keys", 0, "acoustic piano", "piano", False),
    Instrument("rhodes", "Electric piano", "Keys", "keys", 4, "electric piano", "piano", False),
    Instrument("organ", "Organ", "Keys", "keys", 16, "hammond organ", "other", False),
    Instrument("synth_pad", "Synth pad", "Synths", "pad", 89, "warm synth pad", "other", False),
    Instrument("synth_lead", "Synth lead", "Synths", "lead", 81, "synth lead", "other", False),
    Instrument("strings", "String section", "Orchestral", "strings", 48, "string section", "other", False),
    Instrument("cello", "Cello", "Orchestral", "strings", 42, "cello", "other", False),
    Instrument("violin", "Violin", "Orchestral", "lead", 40, "violin", "other", False),
    Instrument("brass", "Brass section", "Orchestral", "strings", 61, "brass section", "other", False),
    Instrument("sax", "Saxophone", "Orchestral", "lead", 65, "saxophone", "other", False),
    Instrument("flute", "Flute", "Orchestral", "lead", 73, "flute", "other", False),
]

BY_ID = {i.id: i for i in CATALOG}


def get(instrument_id: str) -> Instrument:
    return BY_ID.get(instrument_id) or BY_ID["guitar_clean"]


def catalog_dicts() -> list[dict]:
    return [i.__dict__ | {} for i in CATALOG]
