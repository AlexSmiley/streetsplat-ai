import json
import os
import re
import shutil
import subprocess
import threading
import uuid
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from access import AccessMiddleware

app = FastAPI()
app.add_middleware(AccessMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("ORIGINS", "http://localhost:5173").split(","),
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)
ROOT = Path(os.getenv("JOB_DIR", "jobs")).resolve()
ROOT.mkdir(exist_ok=True)
MAX_UPLOAD = 1024**3
# Training runs one job at a time; cap how many jobs may be queued or running.
MAX_QUEUED = int(os.getenv("MAX_QUEUED_JOBS", "3"))
JOB_ID = re.compile(r"[a-f0-9]{32}")
lock = threading.Lock()
state_lock = threading.Lock()
pending = 0


def location(url):
    u = urlparse(url)
    if u.scheme != "https" or u.hostname not in ("www.google.com", "maps.google.com"):
        raise ValueError("Expected Google Maps URL")
    m = re.search(r"@(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)", u.path)
    if not m:
        raise ValueError("Missing coordinates")
    lat, lon = map(float, m.groups())
    if abs(lat) > 90 or abs(lon) > 180:
        raise ValueError("Invalid coordinates")
    return {"latitude": lat, "longitude": lon}


def load_job(jid):
    """Job state lives in jobs/<id>/job.json so it survives a worker restart."""
    if not JOB_ID.fullmatch(jid):
        return None
    path = ROOT / jid / "job.json"
    return json.loads(path.read_text()) if path.is_file() else None


def update_job(jid, **changes):
    with state_lock:
        path = ROOT / jid / "job.json"
        job = json.loads(path.read_text()) if path.is_file() else {"id": jid}
        job.update(changes)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(job))
        tmp.replace(path)
        return job


def reserve_slot():
    global pending
    with state_lock:
        if pending >= MAX_QUEUED:
            raise HTTPException(429, "Worker queue is full; try again later")
        pending += 1


def release_slot():
    global pending
    with state_lock:
        pending = max(0, pending - 1)


def run(jid, mode, iterations):
    p = ROOT / jid
    try:
        with lock:
            with (p / "training.log").open("w") as log:

                def cmd(args):
                    subprocess.run(args, check=True, stdout=log, stderr=subprocess.STDOUT)

                update_job(jid, status="processing")
                source = p / "input"
                cmd(
                    [
                        "ns-process-data",
                        mode,
                        "--data",
                        str(source / "video.mp4" if mode == "video" else source),
                        "--output-dir",
                        str(p / "dataset"),
                    ]
                )
                update_job(jid, status="training")
                cmd(
                    [
                        "ns-train",
                        "splatfacto",
                        "--data",
                        str(p / "dataset"),
                        "--output-dir",
                        str(p / "training"),
                        "--max-num-iterations",
                        str(iterations),
                        "--vis",
                        "tensorboard",
                    ]
                )
                configs = list((p / "training").rglob("config.yml"))
                if len(configs) != 1:
                    raise RuntimeError("Expected one training config")
                cmd(
                    [
                        "ns-export",
                        "gaussian-splat",
                        "--load-config",
                        str(configs[0]),
                        "--output-dir",
                        str(p / "export"),
                    ]
                )
                models = list((p / "export").glob("*.ply"))
                if len(models) != 1:
                    raise RuntimeError("Missing PLY export")
                shutil.move(models[0], p / "scene.ply")
                update_job(jid, status="complete")
    except Exception as e:
        update_job(jid, status="failed", error=str(e))
    finally:
        # Inputs and intermediate data are large; keep only the result, the log and the state.
        for name in ("input", "dataset", "training", "export"):
            shutil.rmtree(p / name, ignore_errors=True)
        release_slot()


def recover_interrupted_jobs():
    """Jobs that were queued or running when the worker stopped can never finish."""
    for path in ROOT.glob("*/job.json"):
        job = json.loads(path.read_text())
        if job.get("status") in ("queued", "processing", "training"):
            update_job(job["id"], status="failed", error="Worker restarted before the job finished")


recover_interrupted_jobs()


@app.get("/health")
def health():
    return {"status": "ok", "training_available": bool(shutil.which("ns-train"))}


@app.post("/jobs")
async def create(
    url: str = Form(...),
    authorized: bool = Form(...),
    quality: str = Form("high"),
    files: list[UploadFile] = File(...),
):
    if not authorized:
        raise HTTPException(400, "Authorized imagery required")
    try:
        coords = location(url)
    except ValueError as e:
        raise HTTPException(400, str(e))
    suffixes = [Path(f.filename or "").suffix.lower() for f in files]
    mode = "video" if suffixes == [".mp4"] else "images"
    if mode == "images" and (
        len(files) < 3 or any(s not in (".jpg", ".jpeg", ".png") for s in suffixes)
    ):
        raise HTTPException(400, "Upload one MP4 or at least three overlapping perspective images")
    if quality not in ("fast", "high", "ultra"):
        raise HTTPException(400, "Invalid quality")
    reserve_slot()
    started = False
    jid = uuid.uuid4().hex
    p = ROOT / jid / "input"
    p.mkdir(parents=True)
    try:
        total = 0
        for i, f in enumerate(files):
            with (p / ("video.mp4" if mode == "video" else f"{i:06d}{suffixes[i]}")).open(
                "wb"
            ) as out:
                while chunk := await f.read(1024 * 1024):
                    total += len(chunk)
                    if total > MAX_UPLOAD:
                        raise HTTPException(413, "Upload exceeds 1 GiB")
                    out.write(chunk)
        job = update_job(jid, status="queued", **coords)
        threading.Thread(
            target=run,
            args=(jid, mode, {"fast": 7000, "high": 30000, "ultra": 60000}[quality]),
            daemon=True,
        ).start()
        started = True
        return job
    except Exception:
        shutil.rmtree(p.parent, ignore_errors=True)
        raise
    finally:
        if not started:
            release_slot()


@app.get("/jobs/{jid}")
def status(jid: str):
    job = load_job(jid)
    if not job:
        raise HTTPException(404)
    return job


@app.get("/jobs/{jid}/model")
def model(jid: str):
    job = load_job(jid)
    if not job or job["status"] != "complete":
        raise HTTPException(404)
    return FileResponse(ROOT / jid / "scene.ply", filename="scene.ply")
