"""Score -> MusicXML 3.1 (opens in MuseScore, Sibelius, Dorico, Finale).

Fretted tracks are written on a TAB staff with string/fret numbers; other
pitched tracks on a treble or bass staff. Drums are left out (use MIDI or GP5).
"""
from __future__ import annotations

from statistics import median
from xml.sax.saxutils import escape

from ..music import instruments
from ..music.notes import TPQ, Score, Track, layout_bars
from ..music.theory import NOTE_NAMES

_TYPES = {1: "whole", 2: "half", 4: "quarter", 8: "eighth", 16: "16th", 32: "32nd"}


def _pitch_xml(pitch: int) -> str:
    name = NOTE_NAMES[pitch % 12]
    step, alter = name[0], 1 if len(name) > 1 else 0
    octave = pitch // 12 - 1
    alter_xml = f"<alter>{alter}</alter>" if alter else ""
    return f"<pitch><step>{step}</step>{alter_xml}<octave>{octave}</octave></pitch>"


def _part(track: Track, score: Score, n_bars: int, pid: str) -> str:
    fretted = track.tuning is not None and instruments.get(track.instrument).fretted
    pitches = [n.pitch for n in track.notes] or [60]
    clef_low = median(pitches) < 55
    num, den = score.time_sig
    out = [f'<part id="{pid}">']
    bars = layout_bars(track, score.beats_per_bar, n_bars)
    for i, laid in enumerate(bars):
        out.append(f'<measure number="{i + 1}">')
        if i == 0:
            out.append(f"<attributes><divisions>{TPQ}</divisions><key><fifths>0</fifths></key>"
                       f"<time><beats>{num}</beats><beat-type>{den}</beat-type></time>")
            if fretted:
                strings = track.tuning["strings"]
                out.append(f"<clef><sign>TAB</sign><line>5</line></clef>"
                           f"<staff-details><staff-lines>{len(strings)}</staff-lines>")
                for k, p in enumerate(strings):
                    name = NOTE_NAMES[p % 12]
                    alter = "<tuning-alter>1</tuning-alter>" if len(name) > 1 else ""
                    out.append(f'<staff-tuning line="{k + 1}"><tuning-step>{name[0]}</tuning-step>{alter}'
                               f"<tuning-octave>{p // 12 - 1}</tuning-octave></staff-tuning>")
                capo = track.tuning.get("capo", 0)
                if capo:
                    out.append(f"<capo>{capo}</capo>")
                out.append("</staff-details>")
            elif clef_low:
                out.append("<clef><sign>F</sign><line>4</line></clef>")
            else:
                out.append("<clef><sign>G</sign><line>2</line></clef>")
            out.append("</attributes>")
            if i == 0:
                out.append(f'<direction placement="above"><direction-type><metronome><beat-unit>quarter</beat-unit>'
                           f"<per-minute>{round(score.bpm)}</per-minute></metronome></direction-type>"
                           f'<sound tempo="{round(score.bpm)}"/></direction>')
        for lb in laid:
            dots = "<dot/>" if lb.dotted else ""
            typ = _TYPES.get(lb.value, "quarter")
            if not lb.notes:
                out.append(f"<note><rest/><duration>{lb.ticks}</duration><type>{typ}</type>{dots}</note>")
                continue
            for k, n in enumerate(lb.notes):
                chord = "<chord/>" if k else ""
                tie = '<tie type="stop"/>' if lb.tied else ""
                technical = ""
                if fretted and n.string is not None and n.fret is not None:
                    xml_string = len(track.tuning["strings"]) - n.string
                    technical = (f"<notations><technical><string>{xml_string}</string>"
                                 f"<fret>{n.fret}</fret></technical></notations>")
                out.append(f"<note>{chord}{_pitch_xml(n.pitch)}<duration>{lb.ticks}</duration>{tie}"
                           f"<type>{typ}</type>{dots}{technical}</note>")
        out.append("</measure>")
    out.append("</part>")
    return "".join(out)


def to_string(score: Score) -> str:
    tracks = [t for t in score.tracks if not t.is_drums and t.notes]
    n_bars = score.n_bars()
    parts_list = "".join(
        f'<score-part id="P{i + 1}"><part-name>{escape(t.name)}</part-name>'
        f'<score-instrument id="P{i + 1}-I1"><instrument-name>{escape(t.name)}</instrument-name></score-instrument>'
        f"<midi-instrument id=\"P{i + 1}-I1\"><midi-program>{instruments.get(t.instrument).gm_program + 1}</midi-program>"
        f"</midi-instrument></score-part>"
        for i, t in enumerate(tracks))
    parts = "".join(_part(t, score, n_bars, f"P{i + 1}") for i, t in enumerate(tracks))
    return ('<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n'
            '<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 3.1 Partwise//EN" '
            '"http://www.musicxml.org/dtds/partwise.dtd">\n'
            f'<score-partwise version="3.1"><work><work-title>{escape(score.title)}</work-title></work>'
            f"<part-list>{parts_list}</part-list>{parts}</score-partwise>")


def write(score: Score, path: str) -> str:
    with open(path, "w", encoding="utf-8") as f:
        f.write(to_string(score))
    return path
