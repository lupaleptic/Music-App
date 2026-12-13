"""Score -> Guitar Pro 5 file (.gp5). Opens in Guitar Pro 5-8, TuxGuitar, MuseScore and alphaTab.

Fretted tracks (guitar, bass) are written with the string/fret chosen by the
tab engine. Drum tracks are written as a percussion track. Instruments without
frets (keys, pads, strings...) are left out: they are in the MIDI and MusicXML exports.
"""
from __future__ import annotations

import guitarpro as gp

from ..music import instruments
from ..music.notes import Score, Track, layout_bars
from ..music.theory import parse_key
from ..music.tunings import tuning_from_dict

QUARTER = 960  # Guitar Pro ticks per quarter note
_KEY_SIGNATURES = {  # tonic pitch class (major) -> number of sharps (+) / flats (-)
    0: 0, 7: 1, 2: 2, 9: 3, 4: 4, 11: 5, 6: 6, 1: -5, 8: -4, 3: -3, 10: -2, 5: -1,
}


def _key_signature(key: str) -> gp.KeySignature:
    tonic, mode = parse_key(key)
    minor = mode in ("minor", "dorian", "phrygian", "harmonic_minor", "minor_pentatonic", "blues")
    rel_major = (tonic + 3) % 12 if minor else tonic
    accidentals = _KEY_SIGNATURES[rel_major]
    try:
        return gp.KeySignature((accidentals, 1 if minor else 0))
    except ValueError:
        return gp.KeySignature.CMajor


def is_exportable(track: Track) -> bool:
    return track.is_drums or (track.tuning is not None and instruments.get(track.instrument).fretted)


def build_song(score: Score) -> gp.Song:
    song = gp.Song(title=score.title, tempo=int(round(score.bpm)))
    song.tracks = []
    song.measureHeaders = []
    num, den = score.time_sig
    n_bars = score.n_bars()
    bar_len = int(QUARTER * score.beats_per_bar)
    key_sig = _key_signature(score.key)
    for i in range(n_bars):
        header = gp.MeasureHeader(number=i + 1, start=QUARTER + i * bar_len,
                                  timeSignature=gp.TimeSignature(num, gp.Duration(den)),
                                  keySignature=key_sig)
        song.measureHeaders.append(header)

    tracks = [t for t in score.tracks if is_exportable(t)]
    for number, track in enumerate(tracks, start=1):
        inst = instruments.get(track.instrument)
        if track.is_drums:
            strings = [gp.GuitarString(i + 1, 0) for i in range(6)]
            channel = gp.MidiChannel(channel=9, effectChannel=9, instrument=0)
            capo = 0
        else:
            tuning = tuning_from_dict(track.tuning)
            opens = tuning.strings
            strings = [gp.GuitarString(i + 1, p) for i, p in enumerate(reversed(opens))]
            ch = (number - 1) * 2 % 16
            if ch == 9:
                ch = 10
            channel = gp.MidiChannel(channel=ch, effectChannel=ch + 1, instrument=inst.gm_program)
            capo = tuning.capo
        gtrack = gp.Track(song, number=number, name=track.name[:40], strings=strings, channel=channel,
                          offset=capo, isPercussionTrack=track.is_drums,
                          fretCount=24)
        gtrack.measures = []  # gp.Track pre-creates one measure per header
        n_strings = len(strings)
        bars = layout_bars(track, score.beats_per_bar, n_bars)
        for header, laid in zip(song.measureHeaders, bars):
            measure = gp.Measure(gtrack, header)
            voice = measure.voices[0]
            for lb in laid:
                beat = gp.Beat(voice, duration=gp.Duration(lb.value, lb.dotted))
                if not lb.notes:
                    beat.status = gp.BeatStatus.rest
                else:
                    beat.status = gp.BeatStatus.normal
                    used = set()
                    for n in lb.notes:
                        if track.is_drums:
                            s = next(k for k in range(1, 7) if k not in used) if len(used) < 6 else None
                            value = n.pitch
                        else:
                            if n.string is None or n.fret is None:
                                continue
                            s, value = n_strings - n.string, n.fret
                        if s is None or s in used:
                            continue
                        used.add(s)
                        # One velocity for tab instruments: per-note velocity noise from
                        # transcription would print a dynamic marking on every note.
                        vel = int(n.vel) if track.is_drums else 95
                        note = gp.Note(beat, value=value, velocity=vel, string=s,
                                       type=gp.NoteType.tie if lb.tied else gp.NoteType.normal)
                        beat.notes.append(note)
                    if not beat.notes:
                        beat.status = gp.BeatStatus.rest
                voice.beats.append(beat)
            gtrack.measures.append(measure)
        song.tracks.append(gtrack)
    if not song.tracks:
        raise ValueError("Nothing to write: the Guitar Pro file needs a guitar, bass or drum track")
    return song


def write(score: Score, path: str) -> str:
    gp.write(build_song(score), path, version=(5, 1, 0))
    return path
