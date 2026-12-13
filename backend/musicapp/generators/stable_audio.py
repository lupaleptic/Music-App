"""Stability AI Stable Audio 2.5 (cloud API, needs STABILITY_API_KEY).

With a reference it runs audio-to-audio: the new take keeps the reference's
feel; `strength` sets how far it moves away from it.
"""
from __future__ import annotations

from pathlib import Path

import httpx

from ..config import STABILITY_API_KEY
from .base import GenerateParams, Generator

BASE = "https://api.stability.ai/v2beta/audio/stable-audio-2"


class StableAudio(Generator):
    id = "stable_audio"
    label = "Stable Audio 2.5 (cloud)"
    where = "cloud"
    uses_reference_audio = True
    max_seconds = 190
    notes = "Paid per generation. Up to 190 s. Uses the reference as audio-to-audio input."

    def status(self):
        if not STABILITY_API_KEY:
            return False, "add STABILITY_API_KEY to .env"
        return True, "ready"

    def generate(self, p: GenerateParams) -> Path:
        data = {"prompt": p.prompt, "duration": str(int(min(p.duration_s, self.max_seconds))),
                "model": "stable-audio-2.5", "output_format": "wav"}
        if p.seed is not None:
            data["seed"] = str(p.seed)
        headers = {"authorization": f"Bearer {STABILITY_API_KEY}", "accept": "audio/*"}
        with httpx.Client(timeout=600) as client:
            if p.reference_path:
                data["strength"] = str(max(0.05, min(1.0, p.strength)))
                with open(p.reference_path, "rb") as f:
                    r = client.post(f"{BASE}/audio-to-audio", headers=headers, data=data,
                                    files={"audio": (Path(p.reference_path).name, f, "audio/wav")})
            else:
                r = client.post(f"{BASE}/text-to-audio", headers=headers, data=data, files={"none": ("", b"")})
        if r.status_code != 200:
            raise RuntimeError(f"Stable Audio error {r.status_code}: {r.text[:500]}")
        p.out_path.write_bytes(r.content)
        return p.out_path
