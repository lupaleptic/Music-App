"""Common interface for audio-first models."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass
class GenerateParams:
    prompt: str
    duration_s: float
    out_path: Path
    reference_path: Path | None = None   # style reference audio (if the model can use it)
    strength: float = 0.6                # how far to move away from the reference (audio-to-audio)
    seed: int | None = None


class Generator:
    id = "base"
    label = "Base"
    where = "cloud"              # cloud | local
    uses_reference_audio = False
    max_seconds = 30
    notes = ""

    def status(self) -> tuple[bool, str]:
        return False, "not implemented"

    def generate(self, p: GenerateParams) -> Path:
        raise NotImplementedError

    def describe(self) -> dict:
        ok, reason = self.status()
        return {"id": self.id, "label": self.label, "where": self.where, "available": ok, "reason": reason,
                "uses_reference_audio": self.uses_reference_audio, "max_seconds": self.max_seconds,
                "notes": self.notes}


def build_prompt(instrument_prompts: list[str], bpm: float, key: str, time_sig: tuple[int, int],
                 section: str = "", style: str = "", reference_summary: str = "") -> str:
    parts = ["Instrumental, no vocals."]
    if style:
        parts.append(style.strip().rstrip(".") + ".")
    if instrument_prompts:
        parts.append("Instruments: " + ", ".join(instrument_prompts) + ".")
    parts.append(f"{round(bpm)} BPM, {key}, {time_sig[0]}/{time_sig[1]} time.")
    if section:
        parts.append(f"A {section} section.")
    if reference_summary:
        parts.append(reference_summary)
    parts.append("Realistic, human-playable parts with a natural live performance feel; "
                 "steady tempo; no impossibly fast runs.")
    return " ".join(parts)
