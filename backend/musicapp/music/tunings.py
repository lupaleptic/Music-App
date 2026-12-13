"""Tuning presets for 6/7-string guitar and 4/5-string bass, plus custom tunings."""
from __future__ import annotations

from dataclasses import dataclass, field

from .theory import midi_to_name, name_to_midi


@dataclass
class Tuning:
    id: str
    label: str
    instrument: str  # guitar6 | guitar7 | bass4 | bass5 | custom
    strings: list[int]  # MIDI pitches, lowest string first
    capo: int = 0
    fret_count: int = 24
    scale_length_mm: float = 648.0
    notes: list[str] = field(default_factory=list)

    @property
    def open_pitches(self) -> list[int]:
        """Sounding pitch of each open string, with the capo applied."""
        return [s + self.capo for s in self.strings]

    @property
    def is_bass(self) -> bool:
        return self.instrument.startswith("bass")

    def to_dict(self) -> dict:
        return {
            "id": self.id, "label": self.label, "instrument": self.instrument,
            "strings": self.strings, "capo": self.capo, "fret_count": self.fret_count,
            "names": [midi_to_name(s) for s in self.strings],
        }


def _t(id_, label, instrument, names, fret_count=24):
    scale = 864.0 if instrument.startswith("bass") else 648.0
    return Tuning(id_, label, instrument, [name_to_midi(n) for n in names],
                  fret_count=fret_count, scale_length_mm=scale)


PRESETS: dict[str, Tuning] = {t.id: t for t in [
    _t("standard", "Standard (E A D G B E)", "guitar6", ["E2", "A2", "D3", "G3", "B3", "E4"]),
    _t("half_down", "Half-step down (Eb)", "guitar6", ["D#2", "G#2", "C#3", "F#3", "A#3", "D#4"]),
    _t("d_standard", "D standard", "guitar6", ["D2", "G2", "C3", "F3", "A3", "D4"]),
    _t("drop_d", "Drop D", "guitar6", ["D2", "A2", "D3", "G3", "B3", "E4"]),
    _t("drop_c", "Drop C", "guitar6", ["C2", "G2", "C3", "F3", "A3", "D4"]),
    _t("open_g", "Open G", "guitar6", ["D2", "G2", "D3", "G3", "B3", "D4"]),
    _t("open_d", "Open D", "guitar6", ["D2", "A2", "D3", "F#3", "A3", "D4"]),
    _t("dadgad", "DADGAD", "guitar6", ["D2", "A2", "D3", "G3", "A3", "D4"]),
    _t("7_standard", "7-string standard (B E A D G B E)", "guitar7", ["B1", "E2", "A2", "D3", "G3", "B3", "E4"]),
    _t("7_drop_a", "7-string drop A", "guitar7", ["A1", "E2", "A2", "D3", "G3", "B3", "E4"]),
    _t("bass4_standard", "Bass 4-string (E A D G)", "bass4", ["E1", "A1", "D2", "G2"], 21),
    _t("bass4_drop_d", "Bass 4-string drop D", "bass4", ["D1", "A1", "D2", "G2"], 21),
    _t("bass5_standard", "Bass 5-string (B E A D G)", "bass5", ["B0", "E1", "A1", "D2", "G2"], 21),
]}


def get_tuning(spec: str | dict | None, capo: int = 0, default: str = "standard") -> Tuning:
    """Resolve a preset id, or a dict {"strings": ["E2", ...], "capo": n} for a custom tuning."""
    if isinstance(spec, dict):
        strings = [name_to_midi(s) if isinstance(s, str) else int(s) for s in spec.get("strings", [])]
        if not 4 <= len(strings) <= 8:
            raise ValueError("A custom tuning needs 4 to 8 strings")
        strings.sort()
        is_bass = strings[0] < 33 and len(strings) <= 5
        t = Tuning("custom", spec.get("label") or "Custom", "bass_custom" if is_bass else "custom",
                   strings, capo=int(spec.get("capo", capo)),
                   scale_length_mm=864.0 if is_bass else 648.0)
        return t
    base = PRESETS.get(spec or default) or PRESETS[default]
    return Tuning(base.id, base.label, base.instrument, list(base.strings), capo=int(capo),
                  fret_count=base.fret_count, scale_length_mm=base.scale_length_mm)


def guess_tuning(pitches: list[int], is_bass: bool = False) -> tuple[str, str]:
    """Guess a preset from the lowest notes played. Returns (tuning_id, reason)."""
    if not pitches:
        return ("bass4_standard" if is_bass else "standard"), "no notes found; using the default"
    ordered = sorted(pitches)
    # Ignore a stray lowest note or two (transcription glitches).
    lowest = ordered[min(len(ordered) - 1, max(0, len(ordered) // 200))]
    if is_bass:
        if lowest <= 24:
            return "bass5_standard", f"lowest note {midi_to_name(lowest)} needs a low B string"
        if lowest <= 27:
            return "bass4_drop_d", f"lowest note {midi_to_name(lowest)} is below E1"
        return "bass4_standard", f"lowest note {midi_to_name(lowest)} fits standard tuning"
    name = midi_to_name(lowest)
    if lowest >= 40:
        return "standard", f"lowest note {name} fits standard tuning"
    if lowest == 39:
        return "half_down", f"lowest note {name} suggests half-step-down tuning"
    if lowest == 38:
        return "drop_d", f"lowest note {name} suggests drop D"
    if lowest in (36, 37):
        return "drop_c", f"lowest note {name} suggests drop C"
    if lowest in (34, 35):
        return "7_standard", f"lowest note {name} suggests a 7-string"
    if lowest in (32, 33):
        return "7_drop_a", f"lowest note {name} suggests a 7-string in drop A"
    return "standard", f"lowest note {name} is very low; it may be bass bleeding into the guitar part"


def tuning_from_dict(d: dict) -> Tuning:
    """Rebuild a Tuning stored on a track (Tuning.to_dict())."""
    instrument = d.get("instrument", "custom")
    return Tuning(d.get("id", "custom"), d.get("label", "Custom"), instrument, [int(s) for s in d["strings"]],
                  capo=int(d.get("capo", 0)), fret_count=int(d.get("fret_count", 24)),
                  scale_length_mm=864.0 if instrument.startswith("bass") else 648.0)
