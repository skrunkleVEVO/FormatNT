"""Image edge cases: animated GIF/WebP, encoder size limits, 16-bit and HEIC input, parallel output names."""

import threading

import pytest
from PIL import Image, ImageStat

from formatnt import pipeline
from formatnt.server import _probe_any
from formatnt.spec import ProcessSpec

from .conftest import needs_ffmpeg


def run(src, ctx, out, **spec):
    [dst] = pipeline.process(src, src.name, _probe_any(src), ProcessSpec(**spec), out, ctx)
    return dst


@pytest.fixture
def anim(tmp_path):
    frames = [Image.effect_noise((320, 240), 40 + 10 * i).convert("RGB") for i in range(12)]
    path = tmp_path / "anim.gif"
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=80, loop=0)
    return path


def test_animated_gif_is_detected(anim):
    info = _probe_any(anim)
    assert info.kind == "image" and abs(info.duration - 0.96) < 0.01 and info.fps == 12.5


@needs_ffmpeg
@pytest.mark.parametrize("fmt", ["gif", "webp"])
def test_animation_survives_conversion_and_target_size(anim, ctx, out, fmt):
    dst = run(anim, ctx, out, format=fmt)
    assert Image.open(dst).n_frames > 1
    small = run(anim, ctx, out, format=fmt, rate_mode="target_size", target_size_mb=0.08)
    assert small.stat().st_size <= 80_000 and Image.open(small).n_frames > 1


@needs_ffmpeg
def test_animated_gif_to_mp4(anim, ctx, out):
    from formatnt import ffmpeg

    info = ffmpeg.probe(run(anim, ctx, out, format="mp4", hw_accel=False))
    assert info.video_codec == "h264" and info.duration > 0.5


def test_webp_dimension_limit(tmp_path, ctx, out):
    src = tmp_path / "tall.png"
    Image.new("RGB", (1000, 20000), "teal").save(src)
    assert max(Image.open(run(src, ctx, out, format="webp")).size) == 16383


def test_png_target_size_keeps_resolution(tmp_path, ctx, out):
    src = tmp_path / "noisy.png"
    Image.merge("RGB", [Image.effect_noise((800, 800), s) for s in (20, 30, 40)]).save(src)
    dst = run(src, ctx, out, format="png", rate_mode="target_size", target_size_mb=src.stat().st_size / 2e6)
    assert dst.stat().st_size <= src.stat().st_size / 2 and Image.open(dst).size == (800, 800)  # 256 colours, same size


def test_16bit_grey_is_scaled_not_clipped(tmp_path, ctx, out):
    src = tmp_path / "deep.png"
    Image.linear_gradient("L").convert("I").point(lambda v: v * 257).convert("I;16").save(src)
    mean = ImageStat.Stat(Image.open(run(src, ctx, out, format="jpg")).convert("L")).mean[0]
    assert 100 < mean < 155  # a gradient averages mid-grey; clipping made it ~250


def test_heic_input(tmp_path, ctx, out):
    pytest.importorskip("pillow_heif")
    src = tmp_path / "photo.heic"
    Image.new("RGB", (64, 48), "orange").save(src)
    assert Image.open(run(src, ctx, out, format="jpg")).size == (64, 48)


def test_parallel_jobs_get_distinct_names(tmp_path, ctx, out):
    src = tmp_path / "pic.png"
    Image.effect_noise((600, 600), 30).convert("RGB").save(src)
    results, errors = [], []

    def job():
        try:
            results.append(run(src, ctx, out, format="png"))
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=job) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors and len({p.name for p in results}) == 4
