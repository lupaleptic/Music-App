from pathlib import Path

from musicapp.compose.rules import ComposeRequest, compose
from musicapp.music import synth
from musicapp.music.notes import Note, Score, Track


def riff_notes():
    return [Note(i * 0.5, 0.5, p) for i, p in enumerate([40, 40, 43, 45, 40, 47, 45, 43])]


def render_song(out: Path, bars=16, bpm=110, time_sig=(4, 4), instruments=("guitar_crunch", "bass_electric", "drums_rock")):
    score, _ = compose(ComposeRequest(mode="variation", bars=bars, bpm=bpm, time_sig=time_sig,
                                      seed_notes=riff_notes(), random_seed=3, instruments=list(instruments)))
    return synth.render(score, out)["mix"], score


def render_riff(out: Path, notes, bpm=100):
    score = Score(bpm, (4, 4), "E minor", [Track("Guitar", "guitar_clean", notes)])
    return synth.render(score, out)["stems"]["Guitar"]
