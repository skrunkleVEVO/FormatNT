"""The declarative job spec every module (converter, compressor, editor, presets) produces.

One `ProcessSpec` describes *everything* that happens to a file in a single FFmpeg pass:
format, codec, rate control (quality or exact target size), trim, crop, rotate/flip,
resize, speed and audio handling.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

VIDEO_FORMATS = ["mp4", "webm", "mkv", "mov", "avi", "gif"]
AUDIO_FORMATS = ["mp3", "wav", "flac", "aac", "ogg", "m4a", "opus"]
IMAGE_FORMATS = ["png", "jpg", "webp", "avif", "svg", "ico", "bmp", "tiff", "gif"]

# container -> (default codec, allowed codecs)
CONTAINER_CODECS: dict[str, tuple[str, list[str]]] = {
    "mp4": ("h264", ["h264", "hevc", "av1"]),
    "mov": ("h264", ["h264", "hevc", "prores"]),
    "mkv": ("h264", ["h264", "hevc", "av1", "vp9"]),
    "webm": ("vp9", ["vp9", "av1"]),
}

VideoCodec = Literal["auto", "h264", "hevc", "av1", "vp9", "prores"]


class Trim(BaseModel):
    start: float = Field(0.0, ge=0)
    end: float | None = Field(None, gt=0)


class Crop(BaseModel):
    """Either a centred `aspect` ("9:16") or a fractional rect (0-1) from the visual cropper."""

    aspect: str | None = None
    x: float = Field(0.0, ge=0, le=1)
    y: float = Field(0.0, ge=0, le=1)
    w: float = Field(1.0, gt=0, le=1)
    h: float = Field(1.0, gt=0, le=1)


class Resize(BaseModel):
    """`short_side` for 720p/1080p/4K-style presets, or an explicit `width`/`height` box."""

    short_side: int | None = Field(None, ge=16, le=8640)
    width: int | None = Field(None, ge=16, le=16384)
    height: int | None = Field(None, ge=16, le=16384)
    fit: Literal["max", "cover", "pad", "stretch"] = "max"  # max = keep aspect, fit inside the box
    upscale: bool = False


class ProcessSpec(BaseModel):
    format: str
    video_codec: VideoCodec = "auto"
    rate_mode: Literal["quality", "target_size"] = "quality"
    quality: int = Field(70, ge=0, le=100)
    target_size_mb: float | None = Field(None, gt=0)
    allow_downscale: bool = True  # target-size mode may lower resolution to keep quality sane
    audio_bitrate_kbps: int | None = Field(None, ge=16, le=512)  # None = automatic
    strip_audio: bool = False
    hw_accel: bool | None = None  # None = follow settings
    two_pass: bool = True
    trim: Trim | None = None
    crop: Crop | None = None
    resize: Resize | None = None
    rotate: Literal[0, 90, 180, 270] = 0
    flip_h: bool = False
    flip_v: bool = False
    speed: float = Field(1.0, ge=0.25, le=4.0)
    fps: float | None = Field(None, gt=0, le=240)
    gif_fps: int = Field(15, ge=1, le=50)
    suffix: str | None = Field(None, max_length=40)

    @model_validator(mode="after")
    def _check(self) -> "ProcessSpec":
        self.format = self.format.lower().lstrip(".")
        if self.format == "jpeg":
            self.format = "jpg"
        if self.format not in {*VIDEO_FORMATS, *AUDIO_FORMATS, *IMAGE_FORMATS}:
            raise ValueError(f"Unsupported output format: {self.format}")
        if self.rate_mode == "target_size" and not self.target_size_mb:
            raise ValueError("target_size_mb is required in target_size mode")
        if self.trim and self.trim.end is not None and self.trim.end <= self.trim.start:
            raise ValueError("Trim end must be after start")
        if self.format in CONTAINER_CODECS and self.video_codec != "auto":
            allowed = CONTAINER_CODECS[self.format][1]
            if self.video_codec not in allowed:
                raise ValueError(f"{self.format.upper()} can't hold {self.video_codec}; use one of {', '.join(allowed)}")
        return self

    def codec(self) -> str:
        if self.video_codec != "auto":
            return self.video_codec
        return CONTAINER_CODECS.get(self.format, ("h264", []))[0]
