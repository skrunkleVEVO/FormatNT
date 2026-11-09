"""HTTP API (FastAPI) + static web UI. Bound to localhost only."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image
from pydantic import BaseModel, Field

from . import __version__, compressor, downloader, ffmpeg, geometry, hardware, images, pipeline, presets
from .config import WEB_DIST, WORKSPACE_DIR, Settings, get_settings, output_dir, save_settings
from .jobs import JobContext, JobQueue
from .spec import AUDIO_FORMATS, CONTAINER_CODECS, IMAGE_FORMATS, VIDEO_FORMATS, ProcessSpec

app = FastAPI(title="formatnt", version=__version__)
engine = JobQueue(get_settings().max_workers)
THUMB_DIR = WORKSPACE_DIR / ".thumbs"
WORKSPACE_TTL = 7 * 24 * 3600


# --------------------------------------------------------------------------- #
# Workspace files (uploads)
# --------------------------------------------------------------------------- #


@dataclass
class StoredFile:
    id: str
    name: str
    path: str
    kind: str
    info: dict
    added: float

    def public(self) -> dict:
        d = asdict(self)
        d.pop("path")
        return d


FILES: dict[str, StoredFile] = {}


def _load_workspace() -> None:
    WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
    now = time.time()
    for meta in WORKSPACE_DIR.glob("*/meta.json"):
        try:
            f = StoredFile(**json.loads(meta.read_text("utf-8")))
        except (OSError, ValueError, TypeError):
            continue
        if now - f.added > WORKSPACE_TTL or not Path(f.path).exists():
            shutil.rmtree(meta.parent, ignore_errors=True)
            continue
        FILES[f.id] = f


def _file(file_id: str) -> StoredFile:
    f = FILES.get(file_id)
    if not f:
        raise HTTPException(404, "File not found - it may have been removed from the workspace")
    return f


def _info(f: StoredFile) -> ffmpeg.MediaInfo:
    return ffmpeg.MediaInfo(**f.info)


@app.post("/api/files")
async def upload(files: list[UploadFile]) -> list[dict]:
    out = []
    for up in files:
        name = Path(up.filename or "file").name
        if not ffmpeg.kind_of(name):
            raise HTTPException(415, f"Unsupported file type: {name}")
        fid = uuid.uuid4().hex[:12]
        folder = WORKSPACE_DIR / fid
        folder.mkdir(parents=True)
        dst = folder / name
        with dst.open("wb") as fh:
            await asyncio.to_thread(shutil.copyfileobj, up.file, fh, 4 * 1024 * 1024)
        out.append(await _register(fid, dst))
    return out


@app.put("/api/files/stream")
async def upload_stream(request: Request, name: str = Query(..., min_length=1)) -> dict:
    """One file as the raw request body, written straight into the workspace.

    The UI uses this instead of the multipart route above: a multipart upload is spooled to a temp file and then
    copied again, so every added file was written to disk twice.
    """
    name = Path(name).name
    if not ffmpeg.kind_of(name):
        raise HTTPException(415, f"Unsupported file type: {name}")
    fid = uuid.uuid4().hex[:12]
    folder = WORKSPACE_DIR / fid
    folder.mkdir(parents=True)
    dst = folder / name
    try:
        # Plain writes as chunks arrive: each lands in the OS write cache in microseconds, so the event loop
        # (and the live job stream) never waits on them, and batching through threads measured slower.
        with dst.open("wb", buffering=1024 * 1024) as fh:
            async for chunk in request.stream():
                fh.write(chunk)
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)  # the UI was closed or canceled mid-upload
        raise
    return await _register(fid, dst)


async def _register(fid: str, dst: Path) -> dict:
    try:
        info = await asyncio.to_thread(_probe_any, dst)
    except Exception as e:  # noqa: BLE001
        shutil.rmtree(dst.parent, ignore_errors=True)
        raise HTTPException(422, f"Couldn't read {dst.name}: {e}") from e
    f = StoredFile(fid, dst.name, str(dst), info.kind, info.dict(), time.time())
    (dst.parent / "meta.json").write_text(json.dumps(asdict(f)), "utf-8")
    FILES[fid] = f
    return f.public()


def _probe_any(path: Path) -> ffmpeg.MediaInfo:
    if ffmpeg.kind_of(path) == "image":
        with Image.open(path) as im:
            w, h = im.size
            if (im.getexif() or {}).get(0x0112) in (5, 6, 7, 8):  # EXIF says rotated 90/270
                w, h = h, w
            info = ffmpeg.MediaInfo(kind="image", size=path.stat().st_size, width=w, height=h,
                                    format_name=(im.format or "").lower())  # fmt: skip
            if getattr(im, "is_animated", False):  # animated GIF/WebP: a duration marks it as convertible to video
                frames, ms = im.n_frames, 0
                for i in range(frames):
                    im.seek(i)
                    ms += im.info.get("duration") or 100
                info.duration, info.fps = ms / 1000, round(frames * 1000 / ms, 3)
                info.video_codec = {"gif": "gif", "webp": "webp_anim"}.get(info.format_name or "", info.format_name)
            return info
    return ffmpeg.probe(path)


@app.get("/api/files")
def list_files() -> list[dict]:
    return [f.public() for f in sorted(FILES.values(), key=lambda f: f.added)]


@app.delete("/api/files/{file_id}")
def remove_file(file_id: str) -> dict:
    f = FILES.pop(file_id, None)
    if f:
        shutil.rmtree(Path(f.path).parent, ignore_errors=True)
    return {"ok": True}


@app.get("/api/files/{file_id}/raw")
def raw_file(file_id: str) -> FileResponse:
    f = _file(file_id)
    return FileResponse(f.path, filename=f.name)  # Range requests -> scrubbable <video>


@app.get("/api/files/{file_id}/thumb")
def thumb(file_id: str, t: float = Query(0, ge=0), w: int = Query(480, ge=32, le=1920)) -> FileResponse:
    """Frame at `t` seconds (videos) or a downscaled copy (images). Cached on disk."""
    f = _file(file_id)
    THUMB_DIR.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha1(f"{f.id}:{t:.2f}:{w}".encode()).hexdigest()[:16]
    dst = THUMB_DIR / f"{key}.jpg"
    if not dst.exists():
        if f.kind == "image":
            im = images.load(Path(f.path))  # same decoding as conversions: EXIF rotation, 16-bit, HEIC
            im.thumbnail((w, w * 4))
            im.convert("RGB").save(dst, "JPEG", quality=82)
        elif f.kind == "video":
            r = subprocess.run(
                [ffmpeg.FFMPEG or "ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", f.path, "-frames:v", "1",
                 "-vf", f"scale={w}:-2", "-q:v", "4", "-y", str(dst)],
                capture_output=True, creationflags=ffmpeg.CREATE_NO_WINDOW, timeout=30,
            )  # fmt: skip
            if r.returncode != 0 or not dst.exists():
                raise HTTPException(500, "Couldn't render a frame")
        else:
            raise HTTPException(404, "Audio files have no thumbnail")
    return FileResponse(dst, headers={"Cache-Control": "max-age=86400"})


# --------------------------------------------------------------------------- #
# Planning (instant feedback before running anything)
# --------------------------------------------------------------------------- #


class PlanRequest(BaseModel):
    file_id: str
    spec: ProcessSpec


@app.post("/api/plan")
def plan(req: PlanRequest) -> dict:
    f = _file(req.file_id)
    info, spec = _info(f), req.spec
    result: dict = {"kind": f.kind}
    if f.kind in ("video", "image") and info.width:
        g = geometry.plan(info.width, info.height, crop=spec.crop, rotate=spec.rotate, resize=spec.resize, even=f.kind == "video")
        result |= {"width": g.out_w, "height": g.out_h}
    moving = f.kind == "video" or (f.kind == "image" and info.duration > 0)  # incl. animated GIF/WebP
    if f.kind != "image" or moving:
        _, _, dur = pipeline.timeline(info, spec)
        result["duration"] = dur
        if spec.rate_mode == "target_size" and moving and spec.format in CONTAINER_CODECS:
            try:
                p = compressor.plan_target_size(info, spec, dur)
                result |= {"plan": p.dict(), "width": p.width, "height": p.height}
            except ValueError as e:
                result["error"] = str(e)
        if moving and spec.format in CONTAINER_CODECS:
            result["encoder"] = pipeline.resolve_encoder(spec)
    return result


# --------------------------------------------------------------------------- #
# Jobs
# --------------------------------------------------------------------------- #


class ProcessRequest(BaseModel):
    file_ids: list[str] = Field(min_length=1, max_length=500)
    spec: ProcessSpec
    label: str | None = None  # e.g. preset name, shown in the queue


def _process_job(f: StoredFile, spec: ProcessSpec):
    def fn(ctx: JobContext) -> list[Path]:
        return pipeline.process(Path(f.path), f.name, _info(f), spec, output_dir(), ctx)

    return fn


@app.post("/api/jobs/process")
def submit_process(req: ProcessRequest) -> list[dict]:
    files = [_file(fid) for fid in req.file_ids]
    jobs = []
    for f in files:
        title = f"{f.name} → {req.spec.format.upper()}"
        meta = {"file_id": f.id, "source": f.name, "format": req.spec.format, "label": req.label,
                "target_mb": req.spec.target_size_mb if req.spec.rate_mode == "target_size" else None}  # fmt: skip
        jobs.append(engine.submit("process", title, _process_job(f, req.spec), meta).public())
    return jobs


class FrameRequest(BaseModel):
    file_id: str
    time: float = Field(0, ge=0)
    format: Literal["png", "jpg", "webp"] = "png"


@app.post("/api/jobs/frame")
def submit_frame(req: FrameRequest) -> dict:
    f = _file(req.file_id)

    def fn(ctx: JobContext) -> list[Path]:
        stamp = f"{int(req.time // 60):02d}m{req.time % 60:06.3f}s".replace(".", "_")
        dst = pipeline.unique_path(output_dir("Frames"), f"{Path(f.name).stem}_{stamp}", req.format)
        ctx.update(stage="Grabbing frame", progress=0.3)
        pipeline.grab_frame(Path(f.path), dst, req.time, ctx)
        return [dst]

    return engine.submit("frame", f"Frame @ {req.time:.2f}s · {f.name}", fn, {"file_id": f.id, "source": f.name}).public()


@app.post("/api/inspect")
async def inspect(body: dict) -> dict:
    url = str(body.get("url", "")).strip()
    if not url.startswith(("http://", "https://")):
        raise HTTPException(400, "Enter a full http(s) URL")
    import yt_dlp

    try:
        return await asyncio.to_thread(downloader.inspect, url)
    except yt_dlp.utils.DownloadError as e:
        raise HTTPException(422, str(e).replace("ERROR: ", "")) from e


@app.post("/api/jobs/download")
def submit_download(req: downloader.DownloadRequest) -> list[dict]:
    return [
        engine.submit("download", item.title, downloader.download_job(item, req),
                      {"url": item.url, "thumbnail": item.thumbnail, "mode": req.mode, "folder": req.folder}).public()
        for item in req.items
    ]  # fmt: skip


@app.get("/api/jobs")
def list_jobs() -> list[dict]:
    return engine.snapshot()


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str) -> dict:
    job = engine.jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    return job.public(with_log=True)


@app.post("/api/jobs/{job_id}/cancel")
def cancel_job(job_id: str) -> dict:
    job = engine.cancel(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    return job.public()


@app.post("/api/jobs/{job_id}/retry")
def retry_job(job_id: str) -> dict:
    job = engine.retry(job_id)
    if not job:
        raise HTTPException(400, "Only failed or canceled jobs can be retried")
    return job.public()


@app.post("/api/jobs/clear")
def clear_jobs() -> dict:
    return {"removed": engine.clear()}


def _output(job_id: str, n: int) -> Path:
    job = engine.jobs.get(job_id)
    if not job or n >= len(job.outputs):
        raise HTTPException(404, "Output not found")
    return Path(job.outputs[n]["path"])


@app.get("/api/jobs/{job_id}/outputs/{n}")
def get_output(job_id: str, n: int) -> FileResponse:
    p = _output(job_id, n)
    return FileResponse(p, filename=p.name)


@app.post("/api/jobs/{job_id}/outputs/{n}/reveal")
def reveal_output(job_id: str, n: int) -> dict:
    _reveal(_output(job_id, n))
    return {"ok": True}


@app.post("/api/jobs/{job_id}/outputs/{n}/open")
def open_output(job_id: str, n: int) -> dict:
    """Open a result in its default app (Photos, the video player...).

    The file is already saved in the output folder. Linking to it from the UI instead opened a browser tab that
    played it or offered to download it a second time.
    """
    p = _output(job_id, n)
    if not p.exists():
        raise HTTPException(404, f"{p.name} was moved or deleted")
    if sys.platform == "win32":
        # Through Explorer, not os.startfile: the player would be our child, in the desktop app's kill-on-close Job
        # Object, and close along with formatnt. Quoted by hand, as Explorer splits unquoted arguments at commas.
        # A type with no associated app gets Windows' "How do you want to open this file?" picker.
        detached(f'explorer "{p}"')
    elif sys.platform == "darwin":
        detached(["open", str(p)])
    else:
        detached(["xdg-open", str(p)])
    return {"ok": True}


@app.post("/api/reveal-output-dir")
def reveal_output_dir() -> dict:
    _reveal(output_dir(), select=False)
    return {"ok": True}


def detached(cmd: list[str] | str) -> None:
    """Start a program that should outlive formatnt (the desktop app kills its Job Object's processes on exit)."""
    try:
        subprocess.Popen(cmd, creationflags=subprocess.CREATE_BREAKAWAY_FROM_JOB)
    except OSError:  # in a job that doesn't allow breakaway
        subprocess.Popen(cmd)


def _reveal(p: Path, select: bool = True) -> None:
    if sys.platform == "win32":
        detached(["explorer", f"/select,{p}"] if select else ["explorer", str(p)])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(p)] if select else ["open", str(p)])
    else:
        subprocess.Popen(["xdg-open", str(p.parent if select else p)])


@app.get("/api/events")
async def events(request: Request) -> StreamingResponse:
    """Server-Sent Events: a snapshot, then every job change as it happens."""
    q = engine.subscribe()

    async def stream():
        try:
            yield f"data: {json.dumps({'type': 'snapshot', 'jobs': engine.snapshot()})}\n\n"
            while not await request.is_disconnected():
                try:
                    event = await asyncio.wait_for(q.get(), timeout=15)
                    yield f"data: {json.dumps(event)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            engine.unsubscribe(q)

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


# --------------------------------------------------------------------------- #
# Presets, settings, system
# --------------------------------------------------------------------------- #


@app.get("/api/presets")
def get_presets() -> list[dict]:
    return [p.model_dump() for p in presets.all_presets()]


@app.post("/api/presets")
def save_preset(p: presets.Preset) -> dict:
    try:
        return presets.upsert(p).model_dump()
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.delete("/api/presets/{preset_id}")
def delete_preset(preset_id: str) -> dict:
    return {"ok": presets.delete(preset_id)}


@app.get("/api/settings")
def read_settings() -> dict:
    return get_settings().model_dump()


@app.put("/api/settings")
def write_settings(s: Settings) -> dict:
    try:
        Path(s.output_dir).mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise HTTPException(400, f"Can't use that output folder: {e}") from e
    engine.set_workers(s.max_workers)
    return save_settings(s).model_dump()


@app.get("/api/system")
def system(refresh: bool = False) -> dict:
    return {
        "version": __version__,
        "ffmpeg": ffmpeg.version(),
        "ffmpeg_path": ffmpeg.FFMPEG,
        "ytdlp": _ytdlp_version(),
        "hardware": hardware.detect(refresh=refresh),
        "output_dir": str(output_dir()),
        "formats": {"video": VIDEO_FORMATS, "audio": AUDIO_FORMATS, "image": IMAGE_FORMATS},
        "container_codecs": {k: v[1] for k, v in CONTAINER_CODECS.items()},
        "platform": sys.platform,
    }


def _ytdlp_version() -> str:
    from yt_dlp.version import __version__ as v  # loads the yt_dlp package: warm_up() has usually done that already

    return v


def warm_up() -> None:
    """Load what the first link and the first encode need, after the window is up rather than before it."""
    import yt_dlp  # noqa: F401 - ~0.5 s, the slowest import

    hardware.detect()


@app.get("/api/health")
def health() -> dict:
    return {"ok": True}


# --------------------------------------------------------------------------- #
# Web UI
# --------------------------------------------------------------------------- #

if (WEB_DIST / "index.html").exists():
    app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        candidate = (WEB_DIST / path).resolve()
        if path and candidate.is_file() and WEB_DIST.resolve() in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(WEB_DIST / "index.html")
else:

    @app.get("/", include_in_schema=False)
    def no_ui() -> HTMLResponse:
        return HTMLResponse(
            "<body style='font:15px system-ui;background:#0a0b0d;color:#ddd;padding:3rem'>"
            "<h2>formatnt API is running</h2><p>The web UI isn't built yet. Run <code>npm install && npm run build</code> "
            "in <code>web/</code> (it builds into <code>formatnt/web</code>), or use <code>npm run dev</code> for hot reload. API docs: <a style='color:#c6ff3d' "
            "href='/docs'>/docs</a></p></body>"
        )


_load_workspace()
# Once the server is up, so it doesn't slow down serving the first page.
app.router.on_startup.append(lambda: threading.Thread(target=warm_up, daemon=True, name="warm-up").start())
os.environ.setdefault("PYTHONIOENCODING", "utf-8")
