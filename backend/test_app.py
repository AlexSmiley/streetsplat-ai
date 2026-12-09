import pytest
from app import location


def test_valid():
    assert location("https://www.google.com/maps/@41.9380092,21.5279322,240a") == {
        "latitude": 41.9380092,
        "longitude": 21.5279322,
    }


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.com/maps/@1,2",
        "https://www.google.com/maps/@999,2",
        "https://www.google.com/maps/place/test",
    ],
)
def test_invalid(url):
    with pytest.raises(ValueError):
        location(url)


import importlib
import json

from fastapi.testclient import TestClient

KEY = "k" * 24
MAPS = "https://www.google.com/maps/@41.9380092,21.5279322,240a"
IMAGES = [("files", (f"{i}.jpg", b"img", "image/jpeg")) for i in range(3)]


@pytest.fixture()
def worker(tmp_path, monkeypatch):
    monkeypatch.setenv("JOB_DIR", str(tmp_path))
    monkeypatch.delenv("WORKER_ACCESS_KEY", raising=False)
    monkeypatch.delenv("ALLOW_UNAUTHENTICATED", raising=False)
    import app as module

    module = importlib.reload(module)
    started = []
    monkeypatch.setattr(
        module.threading,
        "Thread",
        lambda **kw: type("Stub", (), {"start": lambda self: started.append(kw["args"])})(),
    )
    module.started = started
    return module


def submit(client, **headers):
    return client.post(
        "/jobs",
        data={"url": MAPS, "authorized": "true", "quality": "fast"},
        files=IMAGES,
        headers=headers,
    )


def test_job_state_is_persisted(worker):
    client = TestClient(worker.app)
    r = submit(client)
    assert r.status_code == 200 and r.json()["status"] == "queued"
    jid = r.json()["id"]
    assert json.loads((worker.ROOT / jid / "job.json").read_text())["latitude"] == 41.9380092
    assert client.get(f"/jobs/{jid}").json()["status"] == "queued"
    assert client.get("/jobs/../../etc").status_code == 404
    assert client.get(f"/jobs/{jid}/model").status_code == 404


def test_interrupted_jobs_fail_on_restart(worker, monkeypatch):
    jid = submit(TestClient(worker.app)).json()["id"]
    import app as module

    module = importlib.reload(module)
    job = module.load_job(jid)
    assert job["status"] == "failed" and "restarted" in job["error"]


def test_remote_jobs_need_access_key(worker, monkeypatch):
    monkeypatch.setenv("WORKER_ACCESS_KEY", KEY)
    client = TestClient(worker.app)
    assert submit(client).status_code == 401
    assert submit(client, **{"X-Access-Key": KEY}).status_code == 200


def test_queue_is_bounded(worker, monkeypatch):
    monkeypatch.setattr(worker, "MAX_QUEUED", 1)
    client = TestClient(worker.app)
    assert submit(client).status_code == 200
    assert submit(client).status_code == 429
    assert len(list(worker.ROOT.iterdir())) == 1


def test_run_cleans_up_and_records_failure(worker, monkeypatch):
    jid = submit(TestClient(worker.app)).json()["id"]

    def boom(*a, **k):
        raise RuntimeError("ns-process-data missing")

    monkeypatch.setattr(worker.subprocess, "run", boom)
    worker.run(jid, "images", 10)
    job = worker.load_job(jid)
    assert job["status"] == "failed" and "missing" in job["error"]
    assert not (worker.ROOT / jid / "input").exists()
    assert worker.pending == 0
