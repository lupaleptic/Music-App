"""HTTP API and static file server. Run with: python -m musicapp (see scripts/run.sh)."""
from __future__ import annotations

import importlib.util
import logging
import shutil
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import config, jobs, pipeline, store
from .generators import REGISTRY
from .music import instruments, stems, synth
from .music.tunings import PRESETS

app = FastAPI(title="Riffsmith")

AUDIO_EXT = {".wav", ".mp3", ".flac", ".ogg", ".m4a", ".aac", ".aif", ".aiff"}


def _project_or_404(pid: str) -> dict:
    try:
        return store.get_project(pid)
    except (FileNotFoundError, ValueError):
        raise HTTPException(404, "project not found")


def _take_or_404(pid: str, tid: str) -> dict:
    try:
        return store.get_take(pid, tid)
    except (FileNotFoundError, ValueError):
        raise HTTPException(404, "take not found")


@app.get("/api/meta")
def meta():
    claude_ready = bool(config.ANTHROPIC_API_KEY) or shutil.which("ant") is not None or \
        (Path.home() / ".config" / "anthropic").exists()
    return {
        "instruments": [i.__dict__ for i in instruments.CATALOG],
        "tunings": [t.to_dict() for t in PRESETS.values()],
        "generators": [g.describe() for g in REGISTRY.values()],
        "capabilities": {
            "demucs": stems.available(),
            "ffmpeg": config.has_binary("ffmpeg"),
            "rubberband": config.has_binary("rubberband"),
            "render_engine": synth.engine(),
            "claude": claude_ready and importlib.util.find_spec("anthropic") is not None,
        },
        "sections": ["verse", "chorus", "bridge", "intro", "outro"],
    }


@app.get("/api/projects")
def projects():
    return store.list_projects()


@app.post("/api/projects")
async def create_project(file: UploadFile = File(...), kind: str = Form("song"), name: str = Form(""),
                         isolate: str = Form(""), tuning: str = Form("auto"), capo: int = Form(0)):
    ext = Path(file.filename or "").suffix.lower()
    if ext not in AUDIO_EXT:
        raise HTTPException(400, f"Unsupported file type {ext or '(none)'}; use one of {sorted(AUDIO_EXT)}")
    kind = "riff" if kind == "riff" else "song"
    proj = store.create_project(name.strip() or Path(file.filename).stem, kind)
    pid = proj["id"]
    dest = store.project_dir(pid) / f"original{ext}"
    with dest.open("wb") as f:
        shutil.copyfileobj(file.file, f)
    settings = {"tuning": tuning or "auto", "capo": capo,
                "isolate": (isolate == "true") if isolate else kind == "song"}
    store.update_project(pid, reference={"file": dest.name, "original_name": file.filename}, settings=settings,
                         status="queued")
    job = jobs.submit("analyse", lambda p: pipeline.process_reference(pid, p),
                      on_error=lambda msg: store.update_project(pid, status="error", error=msg),
                      meta={"project": pid})
    store.update_project(pid, job=job)
    return {"project": store.get_project(pid), "job": job}


class SketchBody(BaseModel):
    name: str = ""
    bpm: float = 120
    key: str = "E minor"
    time_sig: list[int] = [4, 4]
    tuning: str | dict = "standard"
    bass_tuning: str | dict = "bass4_standard"
    capo: int = 0
    description: str = ""


@app.post("/api/projects/sketch")
def create_sketch(body: SketchBody):
    """A project with no reference audio: you describe the music and create from that."""
    if not 30 <= body.bpm <= 300:
        raise HTTPException(400, "tempo must be 30-300 BPM")
    proj = store.create_project(body.name.strip() or "Untitled sketch", "sketch")
    analysis = {"bpm": body.bpm, "key": body.key, "time_sig": body.time_sig, "bpm_alternatives": [],
                "beat_times": [], "chords": [], "sections": [], "duration_s": 0, "downbeat_offset": 0,
                "key_runner_up": "", "a4_offset_cents": 0}
    settings = {"tuning": body.tuning, "bass_tuning": body.bass_tuning, "capo": body.capo,
                "style": body.description.strip()}
    store.update_project(proj["id"], status="ready", analysis=analysis, settings=settings,
                         n_bars=0, chords_by_bar=[])
    return get_project(proj["id"])


class ClientLog(BaseModel):
    message: str
    detail: str = ""


@app.post("/api/client-log")
def client_log(body: ClientLog):
    """Errors from the interface, written to the app log so they can be diagnosed."""
    logging.getLogger("musicapp.ui").error("%s %s", body.message[:2000], body.detail[:4000])
    return {"ok": True}


@app.get("/api/projects/{pid}")
def get_project(pid: str):
    proj = _project_or_404(pid)
    proj["takes"] = store.list_takes(pid)
    return proj


class ProjectSettings(BaseModel):
    name: str | None = None
    tuning: str | dict | None = None
    bass_tuning: str | dict | None = None
    capo: int | None = None
    bpm: float | None = None
    key: str | None = None
    time_sig: list[int] | None = None
    downbeat_offset: int | None = None
    grid: float | None = None
    guitar_instrument: str | None = None


@app.patch("/api/projects/{pid}")
def update_project(pid: str, body: ProjectSettings):
    proj = _project_or_404(pid)
    changes = body.model_dump(exclude_none=True)
    name = changes.pop("name", None)
    settings = {**proj.get("settings", {}), **changes}
    store.update_project(pid, settings=settings, **({"name": name} if name else {}))
    if proj.get("status") == "ready" and changes and proj.get("kind") != "sketch":
        pipeline.build_reference_score(pid)  # fast: re-quantise and re-tab
    return get_project(pid)


@app.post("/api/projects/{pid}/reanalyse")
def reanalyse(pid: str):
    if _project_or_404(pid).get("kind") == "sketch":
        raise HTTPException(400, "a sketch has no reference to analyse")
    job = jobs.submit("analyse", lambda p: pipeline.process_reference(pid, p),
                      on_error=lambda msg: store.update_project(pid, status="error", error=msg),
                      meta={"project": pid})
    store.update_project(pid, job=job, status="queued")
    return {"job": job}


@app.delete("/api/projects/{pid}")
def delete_project(pid: str):
    _project_or_404(pid)
    store.delete_project(pid)
    return {"ok": True}


class ComposeBody(BaseModel):
    engine: str = "rules"              # rules | claude
    mode: str = "continuation"
    section: str = "verse"
    bars: int = 8
    bpm: float | None = None
    key: str | None = None
    time_sig: list[int] | None = None
    instruments: list[str] = ["guitar_distorted", "bass_electric", "drums_rock"]
    tuning: str | dict | None = None
    bass_tuning: str | dict | None = None
    capo: int | None = None
    seed_bars: list[int] | None = None
    use_seed: bool = True
    follow_reference_chords: bool = True
    random_seed: int | None = None
    style: str = ""
    name: str = ""


@app.post("/api/projects/{pid}/compose")
def compose(pid: str, body: ComposeBody):
    _project_or_404(pid)
    params = body.model_dump()
    if params["capo"] is None:
        params.pop("capo")
    if not 1 <= body.bars <= 64:
        raise HTTPException(400, "bars must be between 1 and 64")
    take = store.create_take(pid, "compose", params)
    tid = take["id"]
    job = jobs.submit("compose", lambda p: pipeline.compose_take(pid, tid, params, p),
                      on_error=lambda msg: store.update_take(pid, tid, status="error", error=msg),
                      meta={"project": pid, "take": tid})
    store.update_take(pid, tid, job=job)
    return {"take": store.get_take(pid, tid), "job": job}


class GenerateBody(BaseModel):
    model: str
    style: str = ""
    section: str = ""
    duration: float = 30
    use_reference: bool = True
    strength: float = 0.6
    instruments: list[str] = []
    bpm: float | None = None
    key: str | None = None
    time_sig: list[int] | None = None
    tuning: str | None = None
    fix_tempo: bool = True
    prompt_override: str = ""
    random_seed: int | None = None
    name: str = ""


@app.post("/api/projects/{pid}/generate")
def generate(pid: str, body: GenerateBody):
    _project_or_404(pid)
    if body.model not in REGISTRY:
        raise HTTPException(400, "unknown model")
    ok, reason = REGISTRY[body.model].status()
    if not ok:
        raise HTTPException(400, f"{REGISTRY[body.model].label}: {reason}")
    params = body.model_dump()
    take = store.create_take(pid, "audio", params)
    tid = take["id"]
    job = jobs.submit("generate", lambda p: pipeline.audio_take(pid, tid, params, p),
                      on_error=lambda msg: store.update_take(pid, tid, status="error", error=msg),
                      meta={"project": pid, "take": tid})
    store.update_take(pid, tid, job=job)
    return {"take": store.get_take(pid, tid), "job": job}


@app.get("/api/projects/{pid}/takes/{tid}")
def get_take(pid: str, tid: str):
    return _take_or_404(pid, tid)


class TakeEdit(BaseModel):
    name: str | None = None


@app.patch("/api/projects/{pid}/takes/{tid}")
def rename_take(pid: str, tid: str, body: TakeEdit):
    _take_or_404(pid, tid)
    if body.name:
        store.update_take(pid, tid, name=body.name)
    return store.get_take(pid, tid)


class TempoBody(BaseModel):
    bpm: float


@app.post("/api/projects/{pid}/takes/{tid}/tempo")
def retempo(pid: str, tid: str, body: TempoBody):
    take = _take_or_404(pid, tid)
    if take["status"] != "ready":
        raise HTTPException(409, "take is not ready")
    if not 30 <= body.bpm <= 300:
        raise HTTPException(400, "tempo must be 30-300 BPM")
    store.update_take(pid, tid, status="working")
    job = jobs.submit("tempo", lambda p: pipeline.retempo_take(pid, tid, body.bpm, p),
                      on_error=lambda msg: store.update_take(pid, tid, status="error", error=msg),
                      meta={"project": pid, "take": tid})
    return {"job": job}


@app.post("/api/projects/{pid}/takes/{tid}/playable")
def playable(pid: str, tid: str):
    take = _take_or_404(pid, tid)
    if take["status"] != "ready":
        raise HTTPException(409, "take is not ready")
    store.update_take(pid, tid, status="working")
    job = jobs.submit("playable", lambda p: pipeline.make_take_playable(pid, tid, p),
                      on_error=lambda msg: store.update_take(pid, tid, status="error", error=msg),
                      meta={"project": pid, "take": tid})
    return {"job": job}


@app.delete("/api/projects/{pid}/takes/{tid}")
def delete_take(pid: str, tid: str):
    _take_or_404(pid, tid)
    store.delete_take(pid, tid)
    return {"ok": True}


@app.get("/api/jobs/{job_id}")
def job(job_id: str):
    j = jobs.get(job_id)
    if not j:
        raise HTTPException(404, "job not found (the server may have restarted)")
    return JSONResponse({k: v for k, v in j.items() if k != "result"})


@app.get("/files/{pid}/{path:path}")
def files(pid: str, path: str, download: str = ""):
    base = store.project_dir(pid).resolve()
    target = (base / path).resolve()
    if base not in target.parents or not target.is_file():
        raise HTTPException(404, "file not found")
    media = {".gp5": "application/octet-stream", ".musicxml": "application/vnd.recordare.musicxml+xml",
             ".mid": "audio/midi"}.get(target.suffix)
    return FileResponse(target, media_type=media, filename=download or None)


_ALPHATAB = config.FRONTEND_DIR / "node_modules" / "@coderline" / "alphatab" / "dist"
if _ALPHATAB.exists():
    app.mount("/vendor/alphatab", StaticFiles(directory=_ALPHATAB), name="alphatab")
app.mount("/", StaticFiles(directory=config.FRONTEND_DIR, html=True), name="frontend")
