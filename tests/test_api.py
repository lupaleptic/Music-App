import shutil
import time

import pytest
from fastapi.testclient import TestClient

from helpers import render_riff, render_song, riff_notes
from musicapp.api import app
from musicapp.generators import REGISTRY
from musicapp.generators.base import Generator
from musicapp.music.notes import Note

client = TestClient(app)


def wait(job_id, timeout=240):
    end = time.time() + timeout
    while time.time() < end:
        j = client.get(f"/api/jobs/{job_id}").json()
        if j["status"] in ("done", "error"):
            assert j["status"] == "done", j["error"]
            return j
        time.sleep(0.3)
    raise AssertionError("job timed out")


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("ref")
    notes = riff_notes() + [Note(4 + n.start, n.dur, n.pitch) for n in riff_notes()]
    wav = render_riff(tmp, notes, bpm=100)
    with open(wav, "rb") as f:
        r = client.post("/api/projects", files={"file": ("my riff.wav", f, "audio/wav")},
                        data={"kind": "riff", "name": "Riff test", "tuning": "auto"})
    assert r.status_code == 200, r.text
    body = r.json()
    wait(body["job"])
    return body["project"]["id"]


def test_meta():
    m = client.get("/api/meta").json()
    assert len(m["instruments"]) > 15 and any(t["id"] == "drop_c" for t in m["tunings"])
    assert {g["id"] for g in m["generators"]} >= {"musicgen_local", "stable_audio", "elevenlabs_music", "suno_v4"}


def test_rejects_non_audio():
    r = client.post("/api/projects", files={"file": ("notes.txt", b"hi", "text/plain")}, data={"kind": "riff"})
    assert r.status_code == 400


def test_reference_analysis(project):
    p = client.get(f"/api/projects/{project}").json()
    assert p["status"] == "ready"
    assert abs(p["analysis"]["bpm"] - 100) < 3
    assert p["tuning_resolved"]["guitar"]["id"] == "standard"
    assert p["reference_tracks"][0]["notes"] > 10
    r = client.get(f"/files/{project}/{p['exports']['gp5']}")
    assert r.status_code == 200 and len(r.content) > 500
    assert client.get(f"/files/{project}/../../etc/passwd").status_code == 404


def test_settings_retab(project):
    p = client.patch(f"/api/projects/{project}", json={"tuning": "drop_c", "capo": 2}).json()
    assert p["reference_tracks"][0]["tuning"] == "Drop C"
    p = client.patch(f"/api/projects/{project}", json={"tuning": {"strings": ["D2", "A2", "D3", "G3", "B3", "E4"]}}).json()
    assert p["reference_tracks"][0]["tuning"].startswith("Custom")
    client.patch(f"/api/projects/{project}", json={"tuning": "standard", "capo": 0})


def test_compose_take_end_to_end(project):
    r = client.post(f"/api/projects/{project}/compose", json={
        "mode": "continuation", "bars": 4, "seed_bars": [1, 2], "random_seed": 7,
        "instruments": ["guitar_clean", "bass_electric", "drums_rock", "synth_pad"], "tuning": "drop_d"})
    assert r.status_code == 200, r.text
    tid = r.json()["take"]["id"]
    wait(r.json()["job"])
    t = client.get(f"/api/projects/{project}/takes/{tid}").json()
    assert t["status"] == "ready"
    assert set(t["stems"]) == {"Electric guitar (clean)", "Electric bass", "Drum kit (rock)", "Synth pad"}
    assert {"gp5", "musicxml", "mid"} <= set(t["exports"])
    assert "similarity" in t["report"]
    # change tempo: re-renders and re-checks playability
    wait(client.post(f"/api/projects/{project}/takes/{tid}/tempo", json={"bpm": 150}).json()["job"])
    t = client.get(f"/api/projects/{project}/takes/{tid}").json()
    assert t["bpm"] == 150 and t["status"] == "ready"
    wait(client.post(f"/api/projects/{project}/takes/{tid}/playable").json()["job"])
    assert client.delete(f"/api/projects/{project}/takes/{tid}").json()["ok"]


def test_generate_rejects_unavailable_model(project):
    r = client.post(f"/api/projects/{project}/generate", json={"model": "suno_v4"})
    assert r.status_code == 400


class FakeAudioModel(Generator):
    """Stands in for a cloud model: returns a song rendered 8% too fast."""
    id = "fake"
    label = "Fake"
    uses_reference_audio = True

    def status(self):
        return True, "ready"

    def generate(self, p):
        path, _ = render_song(p.out_path.parent / "fake_src", bars=8, bpm=108 * 1.08)
        shutil.copy(path, p.out_path)
        return p.out_path


def test_audio_take_fixes_tempo_and_transcribes(project):
    REGISTRY["fake"] = FakeAudioModel()
    try:
        r = client.post(f"/api/projects/{project}/generate", json={
            "model": "fake", "bpm": 108, "duration": 10, "instruments": ["guitar_crunch", "drums_rock"]})
        assert r.status_code == 200, r.text
        tid = r.json()["take"]["id"]
        wait(r.json()["job"])
        t = client.get(f"/api/projects/{project}/takes/{tid}").json()
        rep = t["report"]["tempo"]
        assert rep["stretched"] and abs(rep["measured_after_bpm"] - 108) < 4
        assert "gp5" in t["exports"] and t["tracks"][0]["notes"] > 10
        assert "Instruments: crunchy overdriven electric guitar, punchy rock drum kit." in t["report"]["prompt"]
    finally:
        REGISTRY.pop("fake")


def test_sketch_project_from_a_prompt():
    r = client.post("/api/projects/sketch", json={"name": "Idea", "description": "moody clean arpeggios",
                                                  "bpm": 90, "key": "D minor", "time_sig": [3, 4], "tuning": "dadgad"})
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["kind"] == "sketch" and p["status"] == "ready" and p["settings"]["style"] == "moody clean arpeggios"
    r = client.post(f"/api/projects/{p['id']}/compose", json={
        "mode": "new_section", "bars": 4, "use_seed": False, "instruments": ["guitar_clean", "bass_electric", "drums_rock"]})
    assert r.status_code == 200, r.text
    wait(r.json()["job"])
    t = client.get(f"/api/projects/{p['id']}/takes/{r.json()['take']['id']}").json()
    assert t["status"] == "ready" and t["time_sig"] == [3, 4] and t["key"] == "D minor"
    assert client.post(f"/api/projects/{p['id']}/reanalyse").status_code == 400
    assert client.post("/api/client-log", json={"message": "test"}).json()["ok"]
