"""Meta MusicGen-Melody running on your Mac (Apple Silicon GPU via PyTorch MPS).

With a reference, it follows the reference's melody/harmony (chroma) while the
text prompt sets instruments and style. First use downloads ~6 GB of weights.
"""
from __future__ import annotations

import importlib.util
import threading
from pathlib import Path

import numpy as np
import soundfile as sf

from ..config import MUSICGEN_MODEL
from .base import GenerateParams, Generator

_lock = threading.Lock()
_cache: dict = {}


def _device():
    import torch
    if torch.backends.mps.is_available():
        return "mps"
    if torch.cuda.is_available():
        return "cuda"
    return "cpu"


def _load():
    if "model" not in _cache:
        from transformers import AutoProcessor, MusicgenMelodyForConditionalGeneration
        processor = AutoProcessor.from_pretrained(MUSICGEN_MODEL)
        model = MusicgenMelodyForConditionalGeneration.from_pretrained(MUSICGEN_MODEL)
        model.to(_device())
        _cache.update(model=model, processor=processor)
    return _cache["model"], _cache["processor"]


class MusicGenLocal(Generator):
    id = "musicgen_local"
    label = "MusicGen Melody (local, free)"
    where = "local"
    uses_reference_audio = True
    max_seconds = 30
    notes = "Runs on your Mac. Up to 30 s per take. Follows the reference's melody when one is given."

    def status(self):
        missing = [m for m in ("torch", "transformers") if importlib.util.find_spec(m) is None]
        if missing:
            return False, "install the AI extras (scripts/setup_mac.sh) to use local models"
        return True, "ready (first run downloads the model)"

    def generate(self, p: GenerateParams) -> Path:
        import librosa
        import torch
        with _lock:
            model, processor = _load()
            sr = model.config.audio_encoder.sampling_rate
            kwargs = {"text": [p.prompt], "padding": True, "return_tensors": "pt"}
            if p.reference_path:
                ref, _ = librosa.load(str(p.reference_path), sr=sr, mono=True, duration=30)
                kwargs["audio"] = ref
                kwargs["sampling_rate"] = sr
            inputs = processor(**kwargs).to(model.device)
            if p.seed is not None:
                torch.manual_seed(p.seed)
            tokens = int(min(p.duration_s, self.max_seconds) * 50)
            audio = model.generate(**inputs, do_sample=True, guidance_scale=3.0, max_new_tokens=tokens)
            wave = audio[0, 0].detach().cpu().float().numpy()
        wave = wave / (np.abs(wave).max() or 1) * 0.9
        sf.write(p.out_path, wave, sr)
        return p.out_path
