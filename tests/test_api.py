"""API round-trip: upload -> plan -> process job -> output."""

import time

from fastapi.testclient import TestClient

from formatnt.config import Settings, save_settings
from formatnt.server import app

from .conftest import needs_ffmpeg

pytestmark = needs_ffmpeg


def test_upload_plan_process(media, tmp_path):
    save_settings(Settings(output_dir=str(tmp_path)))
    c = TestClient(app)
    with media["video"].open("rb") as fh:
        [f] = c.post("/api/files", files=[("files", ("clip.mp4", fh, "video/mp4"))]).json()
    assert f["kind"] == "video" and f["info"]["width"] == 1920

    spec = {"format": "mp4", "rate_mode": "target_size", "target_size_mb": 1.5, "hw_accel": False}
    plan = c.post("/api/plan", json={"file_id": f["id"], "spec": spec}).json()
    assert plan["plan"]["video_kbps"] > 0 and plan["encoder"] == "libx264"

    [job] = c.post("/api/jobs/process", json={"file_ids": [f["id"]], "spec": spec}).json()
    for _ in range(300):
        job = c.get(f"/api/jobs/{job['id']}").json()
        if job["status"] in ("done", "failed"):
            break
        time.sleep(0.1)
    assert job["status"] == "done", job.get("error")
    assert job["outputs"][0]["size"] <= 1_500_000
    assert c.get(f"/api/jobs/{job['id']}/outputs/0").status_code == 200
    assert c.get(f"/api/files/{f['id']}/thumb?t=1&w=320").headers["content-type"] == "image/jpeg"

    presets = c.get("/api/presets").json()
    assert any(p["id"] == "tiktok" for p in presets)
    saved = c.post("/api/presets", json={"name": "Mine", "spec": {"format": "webm"}}).json()
    assert saved["id"].startswith("u-") and not saved["builtin"]
    assert c.delete(f"/api/presets/{saved['id']}").json()["ok"]


def test_rejects_bad_input():
    c = TestClient(app)
    assert c.post("/api/inspect", json={"url": "notaurl"}).status_code == 400
    assert c.post("/api/plan", json={"file_id": "nope", "spec": {"format": "mp4"}}).status_code == 404
    assert c.post("/api/jobs/process", json={"file_ids": ["x"], "spec": {"format": "exe"}}).status_code == 422


def test_stream_upload(media):
    c = TestClient(app)
    data = media["image"].read_bytes()
    f = c.put("/api/files/stream", params={"name": "../sub/frame, 1.png"}, content=data).json()
    assert f["kind"] == "image" and f["name"] == "frame, 1.png" and f["info"]["width"] == 1280
    assert c.get(f"/api/files/{f['id']}/raw").content == data
    assert c.put("/api/files/stream", params={"name": "notes.exe"}, content=b"x").status_code == 415
    assert c.put("/api/files/stream", params={"name": "broken.mp4"}, content=b"not a video").status_code == 422
    assert c.post("/api/jobs/nope/outputs/0/open").status_code == 404
