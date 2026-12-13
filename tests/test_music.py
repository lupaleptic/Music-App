import guitarpro as gp
import xml.dom.minidom

from helpers import render_riff, render_song, riff_notes
from musicapp.compose.rules import ComposeRequest, compose
from musicapp.export import gp5, musicxml
from musicapp.music import analysis, transcribe
from musicapp.music.notes import Note, Score, Track, layout_bars
from musicapp.music.playability import check, make_playable
from musicapp.music.tab import assign_tab
from musicapp.music.theory import diatonic_step, name_to_midi, parse_key
from musicapp.music.tunings import PRESETS, get_tuning, guess_tuning


def test_theory():
    assert name_to_midi("E2") == 40
    assert name_to_midi("Bb1") == 34
    assert parse_key("A minor") == (9, "minor")
    assert parse_key("F#m") == (6, "minor")
    assert diatonic_step(64, 1, 4, "minor") == 66  # E -> F# in E minor


def test_tuning_presets():
    assert PRESETS["drop_d"].strings == [38, 45, 50, 55, 59, 64]
    assert PRESETS["7_drop_a"].strings[0] == 33
    assert PRESETS["bass5_standard"].strings[0] == 23
    custom = get_tuning({"strings": ["C2", "G2", "C3", "F3", "A3", "D4"]})
    assert custom.strings == [36, 43, 48, 53, 57, 62]
    assert guess_tuning([38, 45, 50])[0] == "drop_d"
    assert guess_tuning([40, 52, 64])[0] == "standard"


def test_tab_prefers_compact_shapes():
    t = get_tuning("standard")
    # E power chord shape on the A string area: should stay within a small span
    notes = [Note(0, 1, 45), Note(0, 1, 52), Note(0, 1, 57)]
    assert assign_tab(notes, t) == []
    frets = [n.fret for n in notes]
    assert max(frets) - min(f for f in frets) <= 3
    assert len({n.string for n in notes}) == 3


def test_capo_frets_are_relative_to_capo():
    t = get_tuning("standard", capo=2)
    notes = [Note(0, 1, 42)]  # F#2 = open low string with capo 2
    assign_tab(notes, t)
    assert notes[0].fret == 0 and notes[0].string == 0


def test_out_of_range_notes_fold_by_octave():
    t = get_tuning("standard")
    notes = [Note(0, 1, 30)]
    warnings = assign_tab(notes, t)
    assert notes[0].pitch == 42 and warnings


def test_playability_flags_impossible_parts():
    t = get_tuning("standard")
    # 32nd notes at 240 BPM = 32 notes per second
    fast = [Note(i * 0.125, 0.125, 52 + (i % 3)) for i in range(32)]
    assign_tab(fast, t)
    issues = check(fast, t, 240, 4)
    assert any(i["kind"] == "speed" and i["severity"] == "error" for i in issues)
    fixed, remaining = make_playable(fast, t, 240, 4)
    assert not [i for i in remaining if i["severity"] == "error"]
    assert len(fixed) < len(fast)
    # A comfortable riff at 100 BPM has no errors
    riff = riff_notes()
    assign_tab(riff, t)
    assert not [i for i in check(riff, t, 100, 4) if i["severity"] == "error"]


def test_layout_ties_across_bar_lines():
    track = Track("g", "guitar_clean", [Note(3, 2, 40, string=0, fret=0)])
    bars = layout_bars(track, 4, 2)
    assert bars[0][-1].notes and not bars[0][-1].tied
    assert bars[1][0].notes and bars[1][0].tied
    assert sum(b.ticks for b in bars[0]) == 32 and sum(b.ticks for b in bars[1]) == 32


def test_gp5_and_musicxml_exports(tmp_path):
    score, report = compose(ComposeRequest(mode="continuation", bars=4, bpm=120, seed_notes=riff_notes(),
                                           random_seed=1, tuning="drop_d",
                                           instruments=["guitar_distorted", "bass_electric", "drums_rock", "piano"]))
    gp5.write(score, str(tmp_path / "a.gp5"))
    song = gp.parse(str(tmp_path / "a.gp5"))
    assert [t.isPercussionTrack for t in song.tracks] == [False, False, True]
    assert [s.value for s in song.tracks[0].strings] == [64, 59, 55, 50, 45, 38]  # drop D, high to low
    assert len(song.measureHeaders) == 4
    assert all(len(t.measures) == 4 for t in song.tracks)
    musicxml.write(score, str(tmp_path / "a.musicxml"))
    xml.dom.minidom.parse(str(tmp_path / "a.musicxml"))


def test_compose_modes_are_playable():
    for mode in ("variation", "continuation", "new_section"):
        for seed in (riff_notes(), []):
            score, report = compose(ComposeRequest(mode=mode, section="chorus", bars=8, bpm=180, seed_notes=seed,
                                                   instruments=["guitar_distorted", "guitar_lead", "bass_electric", "drums_rock"],
                                                   tuning="7_standard"))
            assert score.n_bars() == 8
            for issues in report["playability"].values():
                assert not [i for i in issues if i["severity"] == "error"]
            assert max(n.end() for t in score.tracks for n in t.notes) <= 8 * 4 + 1e-6


def test_analysis_tempo_and_meter(tmp_path):
    path, _ = render_song(tmp_path / "s44", bpm=110)
    a = analysis.analyze(str(path))
    assert abs(a["bpm"] - 110) < 2.5 and a["time_sig"] == [4, 4] and a["key"] == "E minor"
    path, _ = render_song(tmp_path / "s34", bpm=140, time_sig=(3, 4))
    a = analysis.analyze(str(path))
    assert a["time_sig"] == [3, 4]


def test_transcription_of_a_clean_riff(tmp_path):
    notes = riff_notes() + [Note(4 + n.start, n.dur, n.pitch) for n in riff_notes()]
    path = render_riff(tmp_path / "riff", notes, bpm=100)
    events = transcribe.transcribe(str(path), kind="guitar")
    a = analysis.analyze(str(path))
    got = transcribe.events_to_notes(events, a["beat_times"], 100, a["downbeat_offset"])
    got_pitches = [n.pitch for n in sorted(got, key=lambda n: n.start)]
    want = [n.pitch for n in notes]
    hits = sum(1 for p in want if p in got_pitches)
    assert hits / len(want) > 0.8
