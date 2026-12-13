"""Projects and takes, stored as folders of files under data/projects/."""
from __future__ import annotations

import json
import shutil
import threading
import time
import uuid
from pathlib import Path

from .config import PROJECTS_DIR

_lock = threading.RLock()


def new_id() -> str:
    return uuid.uuid4().hex[:10]


def project_dir(pid: str) -> Path:
    if not pid.isalnum():
        raise ValueError("bad project id")
    return PROJECTS_DIR / pid


def take_dir(pid: str, tid: str) -> Path:
    if not tid.isalnum():
        raise ValueError("bad take id")
    return project_dir(pid) / "takes" / tid


def _read(path: Path) -> dict:
    return json.loads(path.read_text())


def _write(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1))
    tmp.replace(path)


def create_project(name: str, kind: str) -> dict:
    pid = new_id()
    d = project_dir(pid)
    (d / "takes").mkdir(parents=True)
    proj = {"id": pid, "name": name, "kind": kind, "created": time.time(), "status": "new",
            "reference": None, "analysis": None, "settings": {}, "reference_tracks": {},
            "reference_stems": {}, "exports": {}, "issues": {}, "error": None}
    _write(d / "project.json", proj)
    return proj


def get_project(pid: str) -> dict:
    with _lock:
        return _read(project_dir(pid) / "project.json")


def update_project(pid: str, **fields) -> dict:
    with _lock:
        proj = get_project(pid)
        proj.update(fields)
        _write(project_dir(pid) / "project.json", proj)
        return proj


def list_projects() -> list[dict]:
    out = []
    for p in PROJECTS_DIR.glob("*/project.json"):
        try:
            d = _read(p)
            out.append({k: d.get(k) for k in ("id", "name", "kind", "created", "status")}
                       | {"bpm": (d.get("analysis") or {}).get("bpm"), "key": (d.get("analysis") or {}).get("key"),
                          "takes": len(list((p.parent / "takes").glob("*/take.json")))})
        except Exception:
            continue
    return sorted(out, key=lambda d: -d["created"])


def delete_project(pid: str) -> None:
    shutil.rmtree(project_dir(pid), ignore_errors=True)


def create_take(pid: str, mode: str, params: dict) -> dict:
    tid = new_id()
    d = take_dir(pid, tid)
    d.mkdir(parents=True)
    take = {"id": tid, "project": pid, "mode": mode, "params": params, "created": time.time(),
            "status": "working", "audio": None, "stems": {}, "exports": {}, "report": {}, "error": None,
            "name": params.get("name") or f"{mode.title()} {time.strftime('%H:%M')}"}
    _write(d / "take.json", take)
    return take


def get_take(pid: str, tid: str) -> dict:
    with _lock:
        return _read(take_dir(pid, tid) / "take.json")


def update_take(pid: str, tid: str, **fields) -> dict:
    with _lock:
        take = get_take(pid, tid)
        take.update(fields)
        _write(take_dir(pid, tid) / "take.json", take)
        return take


def list_takes(pid: str) -> list[dict]:
    takes = []
    for p in (project_dir(pid) / "takes").glob("*/take.json"):
        try:
            takes.append(_read(p))
        except Exception:
            continue
    return sorted(takes, key=lambda t: -t["created"])


def delete_take(pid: str, tid: str) -> None:
    shutil.rmtree(take_dir(pid, tid), ignore_errors=True)


def rel(pid: str, path: Path | str) -> str:
    """Path relative to the project folder, as used in /files URLs."""
    return str(Path(path).resolve().relative_to(project_dir(pid).resolve()))
