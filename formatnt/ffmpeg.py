"""FFmpeg discovery, probing and a cancellable runner with live progress."""

from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess
import sys
import threading
from collections import deque
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable

CREATE_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

IMAGE_EXTS = {"png", "jpg", "jpeg", "webp", "avif", "bmp", "gif", "tif", "tiff", "ico", "heic"}
VIDEO_EXTS = {"mp4", "mov", "mkv", "webm", "avi", "m4v", "flv", "wmv", "ts", "mts", "3gp"}
AUDIO_EXTS = {"mp3", "wav", "aac", "flac", "m4a", "ogg", "opus", "wma", "aiff", "alac"}


class Cancelled(Exception):
    """Raised when a job is cancelled mid-run."""


class FFmpegError(RuntimeError):
    pass


def _find(name: str) -> str | None:
    """Locate a binary even if PATH hasn't been refreshed since a winget install."""
    if found := shutil.which(name):
        return found
    exe = f"{name}.exe" if sys.platform == "win32" else name
    local = os.environ.get("LOCALAPPDATA", "")
    # A portable build looks next to itself first: drop ffmpeg.exe beside formatnt.exe or in ffmpeg\
    here = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else ""
    candidates = [os.path.join(here, exe), os.path.join(here, "ffmpeg", exe), os.path.join(here, "ffmpeg", "bin", exe)] if here else []
    candidates += [os.path.join(local, "Microsoft", "WinGet", "Links", exe)]
    candidates += glob.glob(os.path.join(local, "Microsoft", "WinGet", "Packages", "*FFmpeg*", "**", exe), recursive=True)
    candidates += [rf"C:\ffmpeg\bin\{exe}", rf"C:\Program Files\ffmpeg\bin\{exe}", f"/opt/homebrew/bin/{name}", f"/usr/local/bin/{name}"]
    for c in candidates:
        if os.path.isfile(c):
            os.environ["PATH"] = os.path.dirname(c) + os.pathsep + os.environ.get("PATH", "")
            return c
    return None


FFMPEG = _find("ffmpeg")
FFPROBE = _find("ffprobe")


def kind_of(path: str | Path) -> str | None:
    ext = Path(path).suffix.lstrip(".").lower()
    if ext in IMAGE_EXTS:
        return "image"
    if ext in VIDEO_EXTS:
        return "video"
    if ext in AUDIO_EXTS:
        return "audio"
    return None


@dataclass
class MediaInfo:
    kind: str  # video | audio | image
    size: int
    duration: float = 0.0
    width: int = 0
    height: int = 0
    fps: float = 0.0
    video_codec: str | None = None
    audio_codec: str | None = None
    video_bitrate: int = 0  # bits/s
    audio_bitrate: int = 0  # bits/s
    has_audio: bool = False
    format_name: str | None = None

    def dict(self) -> dict:
        return asdict(self)


def _rate(s: str | None) -> float:
    if not s or s == "0/0":
        return 0.0
    num, _, den = s.partition("/")
    try:
        return float(num) / float(den or 1)
    except (ValueError, ZeroDivisionError):
        return 0.0


def probe(path: str | Path) -> MediaInfo:
    """Read stream info with ffprobe. Width/height are display dimensions (rotation applied)."""
    path = Path(path)
    size = path.stat().st_size
    kind = kind_of(path) or "video"
    if not FFPROBE:
        return MediaInfo(kind=kind, size=size)
    out = subprocess.run(
        [FFPROBE, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True, creationflags=CREATE_NO_WINDOW, timeout=60,
    )
    if out.returncode != 0:
        raise FFmpegError(out.stderr.strip().splitlines()[-1] if out.stderr.strip() else "ffprobe failed")
    data = json.loads(out.stdout or "{}")
    fmt = data.get("format", {})
    info = MediaInfo(kind=kind, size=size, duration=float(fmt.get("duration") or 0), format_name=fmt.get("format_name"))

    for s in data.get("streams", []):
        if s.get("codec_type") == "video" and info.video_codec is None:
            if s.get("disposition", {}).get("attached_pic"):
                continue  # cover art in audio files
            info.video_codec = s.get("codec_name")
            info.width, info.height = int(s.get("width") or 0), int(s.get("height") or 0)
            info.fps = round(_rate(s.get("avg_frame_rate")) or _rate(s.get("r_frame_rate")), 3)
            info.video_bitrate = int(s.get("bit_rate") or 0)
            rotation = 0
            for sd in s.get("side_data_list", []):
                if "rotation" in sd:
                    rotation = int(sd["rotation"])
            rotation = int((s.get("tags") or {}).get("rotate", rotation))
            if abs(rotation) % 180 == 90:
                info.width, info.height = info.height, info.width
        elif s.get("codec_type") == "audio" and info.audio_codec is None:
            info.audio_codec = s.get("codec_name")
            info.audio_bitrate = int(s.get("bit_rate") or 0)
            info.has_audio = True

    if kind != "image":
        # Trust the streams over the extension (e.g. audio-only .mp4/.webm).
        info.kind = "video" if info.video_codec else "audio"
    # Containers like MKV/WebM often omit per-stream bitrates: derive video from the total.
    if info.kind == "video" and not info.video_bitrate and info.duration:
        total = int(fmt.get("bit_rate") or size * 8 / info.duration)
        info.video_bitrate = max(total - info.audio_bitrate, 0)
    return info


@dataclass
class Progress:
    fraction: float
    speed: float | None  # x realtime
    eta: float | None  # seconds


def run(
    args: list[str],
    *,
    duration: float = 0.0,
    on_progress: Callable[[Progress], None] | None = None,
    cancel: threading.Event | None = None,
    log: Callable[[str], None] | None = None,
    cwd: str | Path | None = None,
) -> None:
    """Run ffmpeg with machine-readable progress on stdout. Raises FFmpegError / Cancelled."""
    if not FFMPEG:
        raise FFmpegError("FFmpeg not found - install it (winget install Gyan.FFmpeg) and restart formatnt.")
    cmd = [FFMPEG, "-hide_banner", "-nostdin", "-y", "-progress", "pipe:1", "-nostats", "-loglevel", "error", *args]
    if log:
        log("$ ffmpeg " + " ".join(_quote(a) for a in args))
    tail: deque[str] = deque(maxlen=30)
    proc = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
        creationflags=CREATE_NO_WINDOW, cwd=cwd,
    )
    assert proc.stdout and proc.stderr
    err_thread = threading.Thread(target=lambda: tail.extend(proc.stderr), daemon=True)  # type: ignore[arg-type]
    err_thread.start()

    out_time = 0.0
    speed: float | None = None
    try:
        for raw in proc.stdout:
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            key, _, val = raw.strip().partition("=")
            if key == "out_time_us" and val.lstrip("-").isdigit():
                out_time = max(int(val) / 1e6, 0.0)
            elif key == "speed" and val.endswith("x"):
                try:
                    speed = float(val[:-1])
                except ValueError:
                    speed = None
            elif key == "progress" and on_progress and duration:
                frac = min(out_time / duration, 1.0)
                eta = (duration - out_time) / speed if speed else None
                on_progress(Progress(frac, speed, eta))
        proc.wait()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)  # Windows keeps the output file locked until the process is gone
    err_thread.join(timeout=2)
    if cancel is not None and cancel.is_set():
        raise Cancelled()
    if proc.returncode != 0:
        lines = [line.strip() for line in tail if line.strip()]
        if log:
            for line in lines:
                log(line)
        raise FFmpegError(lines[-1] if lines else f"ffmpeg exited with code {proc.returncode}")


def _quote(a: str) -> str:
    return f'"{a}"' if (" " in a or not a) else a


def version() -> str | None:
    if not FFMPEG:
        return None
    out = subprocess.run([FFMPEG, "-version"], capture_output=True, text=True, creationflags=CREATE_NO_WINDOW)
    first = out.stdout.splitlines()[0] if out.stdout else ""
    return first.split(" ")[2] if first.startswith("ffmpeg version") else first
