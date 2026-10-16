"""Built-in and user presets. A preset is just a named, saved ProcessSpec."""

from __future__ import annotations

import json
import re
import threading
import uuid
from typing import Literal

from pydantic import BaseModel, Field

from .config import PRESETS_FILE
from .spec import ProcessSpec


class Preset(BaseModel):
    id: str = Field(default_factory=lambda: "u-" + uuid.uuid4().hex[:8])
    name: str = Field(min_length=1, max_length=60)
    description: str = Field("", max_length=200)
    icon: str = "sparkles"
    category: Literal["video", "audio", "image"] = "video"
    builtin: bool = False
    spec: ProcessSpec


def _p(id: str, name: str, desc: str, icon: str, category: str, **spec) -> Preset:
    return Preset(id=id, name=name, description=desc, icon=icon, category=category, builtin=True, spec=ProcessSpec(**spec))


BUILTIN: list[Preset] = [
    _p("web", "Web Optimized", "1080p H.264, fast-start MP4 for websites", "globe", "video",
       format="mp4", quality=62, resize={"short_side": 1080}),
    _p("discord-10", "Discord 10 MB", "Fits the free upload limit", "message-circle", "video",
       format="mp4", rate_mode="target_size", target_size_mb=10, suffix="_discord"),
    _p("discord-50", "Discord 50 MB", "Nitro Basic upload limit", "message-circle", "video",
       format="mp4", rate_mode="target_size", target_size_mb=50, suffix="_discord"),
    _p("tiktok", "Export for TikTok", "1080x1920 vertical, H.264, under 50 MB", "smartphone", "video",
       format="mp4", rate_mode="target_size", target_size_mb=50, resize={"width": 1080, "height": 1920, "fit": "cover", "upscale": True},
       fps=30, suffix="_tiktok"),
    _p("short", "Social Media Short", "9:16 1080p at 30 fps for Reels / Shorts", "clapperboard", "video",
       format="mp4", quality=72, resize={"width": 1080, "height": 1920, "fit": "cover", "upscale": True}, fps=30, suffix="_short"),
    _p("prores", "ProRes Archive", "ProRes 422 HQ + PCM audio in MOV", "archive", "video",
       format="mov", video_codec="prores", suffix="_prores"),
    _p("hevc-small", "HEVC Half Size", "H.265 at visually-lossless quality, ~50% smaller", "minimize-2", "video",
       format="mp4", video_codec="hevc", quality=66, suffix="_hevc"),
    _p("gif", "GIF Loop", "480px palette-optimised GIF at 15 fps", "repeat", "video",
       format="gif", gif_fps=15, resize={"width": 480}),
    _p("podcast", "Podcast MP3", "128 kbps MP3, voice-friendly", "mic", "audio",
       format="mp3", audio_bitrate_kbps=128),
    _p("flac", "Lossless FLAC", "Archive-grade lossless audio", "disc-3", "audio", format="flac"),
    _p("web-image", "Web Image", "WebP, max 1920px, quality 80", "image", "image",
       format="webp", quality=67, resize={"width": 1920, "height": 1920, "fit": "max"}),
    _p("email-image", "Email Attachment", "JPG squeezed under 1 MB", "mail", "image",
       format="jpg", rate_mode="target_size", target_size_mb=1),
    _p("favicon", "App Icon / Favicon", "Multi-size ICO (16-256px)", "app-window", "image", format="ico"),
]  # fmt: skip

_lock = threading.Lock()


def _load_user() -> list[Preset]:
    try:
        return [Preset.model_validate(p) for p in json.loads(PRESETS_FILE.read_text("utf-8"))]
    except (OSError, ValueError):
        return []


def _save_user(presets: list[Preset]) -> None:
    PRESETS_FILE.write_text(json.dumps([p.model_dump() for p in presets], indent=2), "utf-8")


def all_presets() -> list[Preset]:
    with _lock:
        return BUILTIN + _load_user()


def get(preset_id: str) -> Preset | None:
    return next((p for p in all_presets() if p.id == preset_id), None)


def upsert(preset: Preset) -> Preset:
    if preset.id in {p.id for p in BUILTIN}:
        raise ValueError("Built-in presets can't be modified - save a copy instead")
    preset.builtin = False
    if not re.fullmatch(r"u-[0-9a-z-]{1,40}", preset.id):
        preset.id = "u-" + uuid.uuid4().hex[:8]
    with _lock:
        user = [p for p in _load_user() if p.id != preset.id] + [preset]
        _save_user(user)
    return preset


def delete(preset_id: str) -> bool:
    with _lock:
        user = _load_user()
        kept = [p for p in user if p.id != preset_id]
        _save_user(kept)
        return len(kept) != len(user)
