"""Score -> Standard MIDI File."""
from __future__ import annotations

import pretty_midi

from ..music import instruments
from ..music.notes import Score


def score_to_midi(score: Score) -> pretty_midi.PrettyMIDI:
    pm = pretty_midi.PrettyMIDI(initial_tempo=score.bpm)
    num, den = score.time_sig
    pm.time_signature_changes.append(pretty_midi.TimeSignature(num, den, 0.0))
    spb = 60.0 / score.bpm
    for track in score.tracks:
        inst = instruments.get(track.instrument)
        pi = pretty_midi.Instrument(program=0 if track.is_drums else inst.gm_program,
                                    is_drum=track.is_drums, name=track.name)
        for n in track.notes:
            pi.notes.append(pretty_midi.Note(velocity=int(n.vel), pitch=int(n.pitch),
                                             start=n.start * spb, end=(n.start + n.dur) * spb))
        pm.instruments.append(pi)
    return pm


def write(score: Score, path: str) -> str:
    score_to_midi(score).write(path)
    return path
