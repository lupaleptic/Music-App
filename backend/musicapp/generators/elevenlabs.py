"""ElevenLabs Music (cloud API, needs ELEVENLABS_API_KEY). Text prompt only."""
from __future__ import annotations

from pathlib import Path

import httpx

from ..config import ELEVENLABS_API_KEY
from .base import GenerateParams, Generator


class ElevenLabsMusic(Generator):
    id = "elevenlabs_music"
    label = "ElevenLabs Music (cloud)"
    where = "cloud"
    uses_reference_audio = False
    max_seconds = 300
    notes = "Paid. Text only: the reference's tempo, key and chords are written into the prompt."

    def status(self):
        if not ELEVENLABS_API_KEY:
            return False, "add ELEVENLABS_API_KEY to .env"
        return True, "ready"

    def generate(self, p: GenerateParams) -> Path:
        body = {"prompt": p.prompt, "music_length_ms": int(max(10, min(p.duration_s, self.max_seconds)) * 1000),
                "force_instrumental": True}
        with httpx.Client(timeout=600) as client:
            r = client.post("https://api.elevenlabs.io/v1/music", params={"output_format": "mp3_44100_128"},
                            headers={"xi-api-key": ELEVENLABS_API_KEY}, json=body)
        if r.status_code != 200:
            raise RuntimeError(f"ElevenLabs error {r.status_code}: {r.text[:500]}")
        out = p.out_path.with_suffix(".mp3")
        out.write_bytes(r.content)
        return out
