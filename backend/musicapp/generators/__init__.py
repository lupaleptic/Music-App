"""Registry of audio-first models. Add a model by writing a Generator subclass and listing it here."""
from __future__ import annotations

from .base import Generator, GenerateParams, build_prompt
from .elevenlabs import ElevenLabsMusic
from .musicgen_local import MusicGenLocal
from .stable_audio import StableAudio


class SunoPlaceholder(Generator):
    id = "suno_v4"
    label = "Suno v4 (later)"
    where = "cloud"
    notes = "Suno has no official API; this slot is reserved for when you decide how to connect it."

    def status(self):
        return False, "not connected yet"


REGISTRY: dict[str, Generator] = {g.id: g for g in [MusicGenLocal(), StableAudio(), ElevenLabsMusic(), SunoPlaceholder()]}

__all__ = ["REGISTRY", "Generator", "GenerateParams", "build_prompt"]
