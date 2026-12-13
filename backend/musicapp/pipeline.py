"""The work behind each button: analyse a reference, compose, generate, re-tempo, fix playability."""
from __future__ import annotations

import json
import shutil
import subprocess
from collections import Counter
from pathlib import Path

import numpy as np
import soundfile as sf

from . import store
from .compose.rules import ComposeRequest, compose
from .export import gp5, midi, musicxml
from .generators import REGISTRY, GenerateParams, build_prompt
from .music import analysis, instruments, similarity, stems, synth, tempo, transcribe
from .music.notes import Note, Score, Track
from .music.playability import check, make_playable
from .music.tab import assign_tab
from .music.theory import parse_chord
from .music.tunings import get_tuning, guess_tuning, tuning_from_dict


# ---------------------------------------------------------------------------
# audio helpers

def to_wav(src: Path, dst: Path, sr: int = 44100) -> Path:
    if shutil.which("ffmpeg"):
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-ac", "2", "-ar", str(sr), str(dst)],
                       check=True)
        return dst
    try:
        y, file_sr = sf.read(src, always_2d=True)
    except Exception:
        import librosa
        y, file_sr = librosa.load(str(src), sr=sr, mono=False)
        y = np.atleast_2d(y).T
    sf.write(dst, y, file_sr)
    return dst


def adjust_beat_grid(beat_times: list[float], detected: float, target: float) -> list[float]:
    """When the musician says the tempo is double/half what was detected, fix the grid to match."""
    bt = list(beat_times)
    if len(bt) < 2 or not target or abs(target - detected) / detected < 0.1:
        return bt
    ratio = target / detected
    if 1.8 < ratio < 2.2:
        out = []
        for a, b in zip(bt, bt[1:]):
            out += [a, (a + b) / 2]
        return out + [bt[-1]]
    if 0.45 < ratio < 0.55:
        return bt[::2]
    return bt


def chords_per_bar(analysis_data: dict, beats_per_bar: float, downbeat_offset: int, n_bars: int) -> list[str]:
    """Most-heard chord in each bar of the reference."""
    bars: list[Counter] = [Counter() for _ in range(n_bars)]
    for span in analysis_data.get("chords", []):
        for beat in range(span["start_beat"], span["end_beat"]):
            b = int((beat - downbeat_offset) // beats_per_bar)
            if 0 <= b < n_bars and span["chord"] != "N":
                bars[b][span["chord"]] += 1
    out, last = [], "N"
    for c in bars:
        last = c.most_common(1)[0][0] if c else last
        out.append(last)
    return out


def _export_all(score: Score, folder: Path, stem: str) -> dict:
    exports = {}
    for ext, writer in (("gp5", gp5.write), ("musicxml", musicxml.write), ("mid", midi.write)):
        path = folder / f"{stem}.{ext}"
        try:
            writer(score, str(path))
            exports[ext] = path
        except ValueError:
            pass
    (folder / f"{stem}.score.json").write_text(json.dumps(score.to_dict()))
    exports["score"] = folder / f"{stem}.score.json"
    return exports


def _track_summary(score: Score) -> list[dict]:
    out = []
    for t in score.tracks:
        out.append({"name": t.name, "instrument": t.instrument, "notes": len(t.notes),
                    "tuning": t.tuning["label"] if t.tuning else None, "is_drums": t.is_drums,
                    "in_gp5": gp5.is_exportable(t)})
    return out


def load_score(path: Path) -> Score:
    return Score.from_dict(json.loads(Path(path).read_text()))


# ---------------------------------------------------------------------------
# reference

def process_reference(pid: str, progress) -> dict:
    proj = store.get_project(pid)
    d = store.project_dir(pid)
    store.update_project(pid, status="analysing", error=None)
    progress("Converting audio", 0.05)
    wav = to_wav(d / proj["reference"]["file"], d / "reference.wav")
    progress("Finding tempo, key, chords and sections", 0.15)
    data = analysis.analyze(str(wav))
    store.update_project(pid, analysis=data, reference={**proj["reference"], "wav": "reference.wav"})

    sources = {"guitar": wav}
    stem_files = {}
    isolate = proj["settings"].get("isolate", proj["kind"] == "song")
    if isolate and stems.available():
        progress("Separating instruments (Demucs) - this takes a minute or two", 0.3)
        produced = stems.separate(wav, d / "stems")
        stem_files = {k: store.rel(pid, v) for k, v in produced.items()}
        if "guitar" in produced:
            sources["guitar"] = produced["guitar"]
        if "bass" in produced:
            sources["bass"] = produced["bass"]
    elif isolate:
        progress("Demucs not installed: transcribing the full mix instead of an isolated guitar", 0.3)
    store.update_project(pid, reference_stems=stem_files)

    events = {}
    for i, (kind, path) in enumerate(sources.items()):
        progress(f"Transcribing {kind} to notes", 0.55 + 0.15 * i)
        events[kind] = transcribe.transcribe(str(path), kind="bass" if kind == "bass" else "guitar")
    (d / "events.json").write_text(json.dumps(events))
    progress("Writing tabs", 0.85)
    result = build_reference_score(pid)
    store.update_project(pid, status="ready")
    return result


def build_reference_score(pid: str) -> dict:
    """(Re)build the reference tab from stored transcription + the current settings. Fast."""
    proj = store.get_project(pid)
    d = store.project_dir(pid)
    a = proj["analysis"]
    s = proj["settings"]
    events = json.loads((d / "events.json").read_text())
    bpm = float(s.get("bpm") or a["bpm"])
    time_sig = tuple(s.get("time_sig") or a["time_sig"])
    key = s.get("key") or a["key"]
    bpb = time_sig[0] * 4 / time_sig[1]
    beat_times = adjust_beat_grid(a["beat_times"], a["bpm"], bpm)
    offset = int(s.get("downbeat_offset", a.get("downbeat_offset", 0)))
    if len(beat_times) != len(a["beat_times"]):
        offset = 0
    grid = float(s.get("grid", 0.25))

    tracks, issues, resolved = [], {}, {}
    for kind, evs in events.items():
        notes = transcribe.events_to_notes(evs, beat_times, bpm, offset, grid=grid, beats_per_bar=bpb,
                                           max_polyphony=6 if kind == "guitar" else 2)
        is_bass = kind == "bass"
        setting = s.get("bass_tuning" if is_bass else "tuning", "auto")
        if setting in (None, "", "auto"):
            tid, reason = guess_tuning([n.pitch for n in notes], is_bass=is_bass)
            if not is_bass and "bass" not in events and proj["kind"] == "song":
                reason += " (from the full mix: bass notes can leak in, so check this)"
            resolved[kind] = {"id": tid, "reason": reason}
        else:
            tid = setting
            resolved[kind] = {"id": tid if isinstance(tid, str) else "custom", "reason": "set by you"}
        tuning = get_tuning(tid, capo=0 if is_bass else int(s.get("capo", 0)),
                            default="bass4_standard" if is_bass else "standard")
        warnings = assign_tab(notes, tuning)
        found = check(notes, tuning, bpm, bpb)
        inst = "bass_electric" if is_bass else s.get("guitar_instrument", "guitar_distorted")
        name = "Bass (reference)" if is_bass else "Guitar (reference)"
        tracks.append(Track(name, inst, notes, tuning.to_dict()))
        issues[name] = found + [w | {"bar": int(w["beat"] // bpb) + 1} for w in warnings[:20]]
    score = Score(bpm, time_sig, key, tracks, proj["name"])
    exports = _export_all(score, d, "reference")
    store.update_project(pid, exports={k: store.rel(pid, v) for k, v in exports.items()},
                         issues=issues, tuning_resolved=resolved, reference_tracks=_track_summary(score),
                         n_bars=score.n_bars(),
                         chords_by_bar=chords_per_bar(a, bpb, offset, score.n_bars()))
    return {"bars": score.n_bars()}


def reference_score(pid: str) -> Score | None:
    path = store.project_dir(pid) / "reference.score.json"
    return load_score(path) if path.exists() else None


def seed_from_reference(pid: str, bar_from: int, bar_to: int, track: str = "guitar") -> tuple[list[Note], list[str]]:
    score = reference_score(pid)
    proj = store.get_project(pid)
    if not score:
        return [], []
    bpb = score.beats_per_bar
    lo, hi = (bar_from - 1) * bpb, bar_to * bpb
    src = next((t for t in score.tracks if track in t.name.lower()), score.tracks[0] if score.tracks else None)
    notes = [Note(n.start - lo, n.dur, n.pitch, n.vel) for n in (src.notes if src else []) if lo <= n.start < hi]
    chords = (proj.get("chords_by_bar") or [])[bar_from - 1:bar_to]
    return notes, chords


# ---------------------------------------------------------------------------
# takes

def _finish_score_take(pid: str, tid: str, score: Score, report: dict, progress, seed: list[Note]) -> dict:
    d = store.take_dir(pid, tid)
    progress("Rendering audio and stems", 0.6)
    rendered = synth.render(score, d)
    progress("Writing Guitar Pro, MusicXML and MIDI", 0.85)
    exports = _export_all(score, d, "take")
    main = next((t for t in score.tracks if instruments.get(t.instrument).kind == "guitar"), None)
    if main and seed:
        report["similarity"] = similarity.similarity(main.notes, seed)
    report["render_engine"] = rendered["engine"]
    return store.update_take(pid, tid, status="ready", audio=store.rel(pid, rendered["mix"]),
                             stems={k: store.rel(pid, v) for k, v in rendered["stems"].items()},
                             exports={k: store.rel(pid, v) for k, v in exports.items()},
                             tracks=_track_summary(score), report=report, bpm=score.bpm,
                             bars=score.n_bars(), time_sig=list(score.time_sig), key=score.key)


def compose_take(pid: str, tid: str, params: dict, progress) -> dict:
    proj = store.get_project(pid)
    a = proj.get("analysis") or {}
    s = proj.get("settings") or {}
    bar_from, bar_to = params.get("seed_bars") or [1, min(4, proj.get("n_bars") or 4)]
    seed, chords = seed_from_reference(pid, int(bar_from), int(bar_to)) if params.get("use_seed", True) else ([], [])
    tuning = params.get("tuning") or s.get("tuning") or "auto"
    if tuning == "auto":
        tuning = (proj.get("tuning_resolved") or {}).get("guitar", {}).get("id", "standard")
    bass_tuning = params.get("bass_tuning") or s.get("bass_tuning") or "auto"
    if bass_tuning == "auto":
        bass_tuning = (proj.get("tuning_resolved") or {}).get("bass", {}).get("id", "bass4_standard")
    req = ComposeRequest(
        mode=params.get("mode", "continuation"), section=params.get("section", "verse"),
        bars=int(params.get("bars", 8)), bpm=float(params.get("bpm") or s.get("bpm") or a.get("bpm") or 120),
        time_sig=tuple(params.get("time_sig") or s.get("time_sig") or a.get("time_sig") or (4, 4)),
        key=params.get("key") or s.get("key") or a.get("key") or "E minor",
        instruments=params.get("instruments") or ["guitar_distorted", "bass_electric", "drums_rock"],
        tuning=tuning, bass_tuning=bass_tuning, capo=int(params.get("capo", s.get("capo", 0))),
        seed_notes=seed, chords=chords if params.get("follow_reference_chords", True) else [],
        random_seed=params.get("random_seed"), title=params.get("name") or proj["name"])
    if params.get("engine") == "claude":
        progress("Asking Claude to compose (this can take a minute)", 0.1)
        from .compose.claude_composer import compose_with_claude
        score, report = compose_with_claude(req, params.get("style", ""))
    else:
        progress("Composing", 0.1)
        score, report = compose(req)
    report["seed_bars"] = [bar_from, bar_to] if seed else None
    return _finish_score_take(pid, tid, score, report, progress, seed)


def audio_take(pid: str, tid: str, params: dict, progress) -> dict:
    proj = store.get_project(pid)
    a = proj.get("analysis") or {}
    s = proj.get("settings") or {}
    d = store.take_dir(pid, tid)
    gen = REGISTRY[params["model"]]
    ok, reason = gen.status()
    if not ok:
        raise RuntimeError(f"{gen.label} is not available: {reason}")
    bpm = float(params.get("bpm") or s.get("bpm") or a.get("bpm") or 120)
    key = params.get("key") or s.get("key") or a.get("key") or "E minor"
    time_sig = tuple(params.get("time_sig") or s.get("time_sig") or a.get("time_sig") or (4, 4))
    inst = [instruments.get(i) for i in params.get("instruments", [])]
    chords = proj.get("chords_by_bar") or []
    summary = ""
    if chords:
        uniq = list(dict.fromkeys(c for c in chords if c != "N"))[:6]
        if uniq:
            summary = "Harmony around " + ", ".join(uniq) + "."
    prompt = params.get("prompt_override") or build_prompt(
        [i.prompt for i in inst], bpm, key, time_sig, params.get("section", ""), params.get("style", ""), summary)
    ref = None
    if params.get("use_reference") and gen.uses_reference_audio and proj.get("reference"):
        ref = store.project_dir(pid) / proj["reference"].get("wav", proj["reference"]["file"])
    store.update_take(pid, tid, prompt=prompt)
    progress(f"Generating with {gen.label}", 0.1)
    raw = gen.generate(GenerateParams(prompt=prompt, duration_s=float(params.get("duration", 30)),
                                      out_path=d / "raw.wav", reference_path=ref,
                                      strength=float(params.get("strength", 0.6)), seed=params.get("random_seed")))
    mix = to_wav(Path(raw), d / "mix.wav") if Path(raw).name != "mix.wav" else Path(raw)
    report: dict = {"prompt": prompt, "model": gen.label}
    progress("Checking tempo", 0.4)
    report["tempo"] = tempo.check_and_fix(str(mix), bpm, fix=params.get("fix_tempo", True))
    stem_files = {}
    if stems.available():
        progress("Separating stems (Demucs)", 0.5)
        stem_files = stems.separate(mix, d / "stems")
    else:
        report["stems_note"] = "Install Demucs (scripts/setup_mac.sh) to export solo instruments from audio takes."
    progress("Transcribing to tabs", 0.75)
    data = analysis.analyze(str(mix))
    beat_times = adjust_beat_grid(data["beat_times"], data["bpm"], bpm)
    bpb = time_sig[0] * 4 / time_sig[1]
    tracks = []
    tuning_id = params.get("tuning") or s.get("tuning") or "standard"
    if tuning_id == "auto":
        tuning_id = (proj.get("tuning_resolved") or {}).get("guitar", {}).get("id", "standard")
    sources = [("guitar", stem_files.get("guitar", mix))]
    if "bass" in stem_files:
        sources.append(("bass", stem_files["bass"]))
    for kind, path in sources:
        evs = transcribe.transcribe(str(path), kind=kind)
        notes = transcribe.events_to_notes(evs, beat_times, bpm, 0, beats_per_bar=bpb,
                                           max_polyphony=6 if kind == "guitar" else 2)
        tuning = get_tuning(tuning_id if kind == "guitar" else "bass4_standard", capo=int(s.get("capo", 0)) if kind == "guitar" else 0)
        assign_tab(notes, tuning)
        inst_id = next((i.id for i in inst if i.kind == kind), "guitar_distorted" if kind == "guitar" else "bass_electric")
        tracks.append(Track(f"{kind.title()} (transcribed)", inst_id, notes, tuning.to_dict()))
    score = Score(bpm, time_sig, key, tracks, params.get("name") or proj["name"])
    report["playability"] = {t.name: check(t.notes, tuning_from_dict(t.tuning), bpm, bpb) for t in tracks}
    ref_score = reference_score(pid)
    if ref_score and ref_score.tracks and tracks:
        report["similarity"] = similarity.similarity(tracks[0].notes, ref_score.tracks[0].notes)
    exports = _export_all(score, d, "take")
    return store.update_take(pid, tid, status="ready", audio=store.rel(pid, mix),
                             stems={k: store.rel(pid, v) for k, v in stem_files.items()},
                             exports={k: store.rel(pid, v) for k, v in exports.items()},
                             tracks=_track_summary(score), report=report, bpm=bpm, bars=score.n_bars(),
                             time_sig=list(time_sig), key=key)


def retempo_take(pid: str, tid: str, new_bpm: float, progress) -> dict:
    take = store.get_take(pid, tid)
    d = store.take_dir(pid, tid)
    score = load_score(d / "take.score.json")
    old = score.bpm
    score.bpm = float(new_bpm)
    report = dict(take.get("report") or {})
    report["playability"] = {t.name: check(t.notes, tuning_from_dict(t.tuning), score.bpm, score.beats_per_bar)
                             for t in score.tracks if t.tuning}
    if take["mode"] == "compose":
        return _finish_score_take(pid, tid, score, report, progress, [])
    progress(f"Time-stretching audio from {old:g} to {new_bpm:g} BPM", 0.2)
    rate = new_bpm / old
    base = store.project_dir(pid)
    for f in [base / take["audio"]] + [base / p for p in take["stems"].values()]:
        tempo.stretch_file(str(f), str(f), rate)
    exports = _export_all(score, d, "take")
    return store.update_take(pid, tid, bpm=score.bpm, report=report,
                             exports={k: store.rel(pid, v) for k, v in exports.items()})


def make_take_playable(pid: str, tid: str, progress) -> dict:
    take = store.get_take(pid, tid)
    d = store.take_dir(pid, tid)
    score = load_score(d / "take.score.json")
    report = dict(take.get("report") or {})
    before = sum(1 for v in (report.get("playability") or {}).values() for i in v if i["severity"] == "error")
    pl = {}
    for t in score.tracks:
        if t.tuning and instruments.get(t.instrument).fretted:
            t.notes, pl[t.name] = make_playable(t.notes, tuning_from_dict(t.tuning), score.bpm, score.beats_per_bar)
    report["playability"] = pl
    after = sum(1 for v in pl.values() for i in v if i["severity"] == "error")
    report["fixed"] = {"errors_before": before, "errors_after": after}
    if take["mode"] == "compose":
        return _finish_score_take(pid, tid, score, report, progress, [])
    # Audio takes: the tab is corrected; the recording itself cannot be.
    exports = _export_all(score, d, "take")
    report["fixed"]["note"] = "The tab was corrected. The audio is unchanged; render the corrected tab from 'Compose' if you want to hear it."
    return store.update_take(pid, tid, report=report, exports={k: store.rel(pid, v) for k, v in exports.items()},
                             tracks=_track_summary(score))
