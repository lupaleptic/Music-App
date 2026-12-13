"""Background jobs (analysis, separation, generation) with progress the UI can poll."""
from __future__ import annotations

import logging
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

log = logging.getLogger(__name__)
_pool = ThreadPoolExecutor(max_workers=2)
_jobs: dict[str, dict] = {}
_lock = threading.Lock()


class Progress:
    def __init__(self, job_id: str):
        self.job_id = job_id

    def __call__(self, message: str, fraction: float | None = None) -> None:
        with _lock:
            job = _jobs[self.job_id]
            job["message"] = message
            if fraction is not None:
                job["progress"] = round(max(0.0, min(1.0, fraction)), 3)
            job["log"].append(f"{time.strftime('%H:%M:%S')} {message}")
        log.info("[%s] %s", self.job_id, message)


def submit(kind: str, fn: Callable[[Progress], dict | None], on_error: Callable[[str], None] | None = None,
           meta: dict | None = None) -> str:
    job_id = uuid.uuid4().hex[:12]
    with _lock:
        _jobs[job_id] = {"id": job_id, "kind": kind, "status": "queued", "message": "queued", "progress": 0.0,
                         "log": [], "result": None, "error": None, "meta": meta or {}, "started": time.time()}

    def run():
        with _lock:
            _jobs[job_id]["status"] = "running"
        try:
            result = fn(Progress(job_id))
            with _lock:
                _jobs[job_id].update(status="done", result=result, progress=1.0, message="done")
        except Exception as e:
            log.error("job %s failed: %s", job_id, traceback.format_exc())
            msg = f"{type(e).__name__}: {e}"
            with _lock:
                _jobs[job_id].update(status="error", error=msg, message=msg)
            if on_error:
                try:
                    on_error(msg)
                except Exception:
                    pass

    _pool.submit(run)
    return job_id


def get(job_id: str) -> dict | None:
    with _lock:
        job = _jobs.get(job_id)
        return dict(job, log=list(job["log"][-30:])) if job else None


def active() -> list[dict]:
    with _lock:
        return [dict(j, log=[]) for j in _jobs.values() if j["status"] in ("queued", "running")]
