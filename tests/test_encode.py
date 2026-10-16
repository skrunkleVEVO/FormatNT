"""End-to-end encodes with real FFmpeg on generated test media."""

import pytest
from PIL import Image

from formatnt import ffmpeg, hardware, pipeline
from formatnt.spec import ProcessSpec

from .conftest import needs_ffmpeg

pytestmark = needs_ffmpeg


def run(media, kind, ctx, out, **spec):
    src = media[kind]
    info = ffmpeg.probe(src) if kind != "image" else ffmpeg.MediaInfo(kind="image", size=src.stat().st_size)
    [dst] = pipeline.process(src, src.name, info, ProcessSpec(**spec), out, ctx)
    return dst


@pytest.mark.parametrize("hw", [False, True])
def test_target_size_is_never_exceeded(media, ctx, out, hw):
    if hw and not any(hardware.is_hw(e) for e in hardware.detect()["available"]["h264"]):
        pytest.skip("no GPU H.264 encoder")
    dst = run(media, "video", ctx, out, format="mp4", rate_mode="target_size", target_size_mb=2, hw_accel=hw)
    size = dst.stat().st_size
    assert size <= 2_000_000
    assert size >= 1_400_000, f"wasted budget: only {size / 1e6:.2f} MB"  # used most of the budget
    info = ffmpeg.probe(dst)
    assert info.has_audio and abs(info.duration - 12) < 0.3


def test_quality_mode_trim_speed_resize(media, ctx, out):
    dst = run(media, "video", ctx, out, format="mp4", trim={"start": 2, "end": 8}, speed=2.0,
              resize={"short_side": 720}, hw_accel=False)  # fmt: skip
    info = ffmpeg.probe(dst)
    assert (info.width, info.height) == (1280, 720)
    assert abs(info.duration - 3.0) < 0.25  # 6s trimmed, 2x speed


def test_vertical_crop_rotate_webm(media, ctx, out):
    dst = run(media, "video", ctx, out, format="webm", crop={"aspect": "9:16"}, strip_audio=True, hw_accel=False,
              trim={"start": 0, "end": 2})  # fmt: skip
    info = ffmpeg.probe(dst)
    assert info.video_codec == "vp9" and not info.has_audio
    assert info.height > info.width


def test_gif_and_audio_extract(media, ctx, out):
    gif = run(media, "video", ctx, out, format="gif", trim={"start": 0, "end": 2})
    assert gif.stat().st_size > 0 and Image.open(gif).n_frames > 10
    mp3 = run(media, "video", ctx, out, format="mp3", audio_bitrate_kbps=128)
    info = ffmpeg.probe(mp3)
    assert info.kind == "audio" and info.audio_codec == "mp3"


def test_audio_target_size(media, ctx, out):
    dst = run(media, "audio", ctx, out, format="opus", rate_mode="target_size", target_size_mb=0.05)
    assert dst.stat().st_size <= 50_000


def test_frame_grab_from_video(media, ctx, out):
    dst = run(media, "video", ctx, out, format="png", trim={"start": 5})
    assert Image.open(dst).size == (1920, 1080)


@pytest.mark.parametrize("fmt", ["jpg", "webp", "avif", "ico", "svg", "tiff"])
def test_image_formats(media, ctx, out, fmt):
    dst = run(media, "image", ctx, out, format=fmt, resize={"width": 640})
    assert dst.suffix == f".{fmt}" and dst.stat().st_size > 0
    if fmt == "svg":
        assert dst.read_text("utf-8").lstrip().startswith("<?xml") or "<svg" in dst.read_text("utf-8")[:500]
    elif fmt != "ico":
        assert Image.open(dst).size == (640, 360)


def test_image_target_size(media, ctx, out):
    dst = run(media, "image", ctx, out, format="jpg", rate_mode="target_size", target_size_mb=0.04)
    assert dst.stat().st_size <= 40_000


def test_prores_archive(media, ctx, out):
    dst = run(media, "video", ctx, out, format="mov", video_codec="prores", trim={"start": 0, "end": 1})
    info = ffmpeg.probe(dst)
    assert info.video_codec == "prores" and info.audio_codec == "pcm_s16le"


def test_cancel(media, ctx, out):
    ctx.job.cancel.set()
    with pytest.raises(ffmpeg.Cancelled):
        run(media, "video", ctx, out, format="mkv", hw_accel=False)
    assert not list(out.glob("*formatnt-tmp*"))
