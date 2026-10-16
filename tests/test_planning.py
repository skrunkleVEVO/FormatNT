"""Pure-logic tests: geometry and target-size planning (no FFmpeg needed)."""

import pytest

from formatnt import compressor, geometry
from formatnt.ffmpeg import MediaInfo
from formatnt.pipeline import atempo_chain
from formatnt.spec import Crop, ProcessSpec, Resize


def info(w=1920, h=1080, fps=30, dur=60, audio=True, vbr=8_000_000):
    return MediaInfo(kind="video", size=100_000_000, duration=dur, width=w, height=h, fps=fps,
                     video_codec="h264", has_audio=audio, audio_bitrate=192_000 if audio else 0, video_bitrate=vbr)


class TestGeometry:
    def test_short_side_landscape_and_portrait(self):
        assert (geometry.plan(1920, 1080, resize=Resize(short_side=720)).out_w, 720) == (1280, 720)
        g = geometry.plan(1080, 1920, resize=Resize(short_side=720))
        assert (g.out_w, g.out_h) == (720, 1280)

    def test_no_upscale_by_default(self):
        g = geometry.plan(1280, 720, resize=Resize(short_side=2160))
        assert (g.out_w, g.out_h) == (1280, 720) and g.scale is None

    def test_cover_9x16_from_16x9(self):
        g = geometry.plan(1920, 1080, resize=Resize(width=1080, height=1920, fit="cover", upscale=True))
        assert (g.out_w, g.out_h) == (1080, 1920)
        assert g.post == ("crop", 1080, 1920)
        assert g.scale[0] >= 1080 and g.scale[1] >= 1920

    def test_pad_and_max(self):
        g = geometry.plan(1920, 1080, resize=Resize(width=1080, height=1080, fit="pad"))
        assert (g.out_w, g.out_h) == (1080, 1080) and g.scale == (1080, 608)
        g = geometry.plan(1920, 1080, resize=Resize(width=1000, height=1000, fit="max"))
        assert (g.out_w, g.out_h) == (1000, 562)

    def test_aspect_crop_centered(self):
        g = geometry.plan(1920, 1080, crop=Crop(aspect="1:1"))
        assert g.crop == (1080, 1080, 420, 0)
        g = geometry.plan(1920, 1080, crop=Crop(aspect="9:16"))
        assert g.crop[0:2] == (608, 1080)

    def test_fractional_crop_then_rotate(self):
        g = geometry.plan(1920, 1080, crop=Crop(x=0.25, y=0, w=0.5, h=1), rotate=90)
        assert g.crop == (960, 1080, 480, 0)
        assert (g.out_w, g.out_h) == (1080, 960)

    def test_even_dimensions_enforced(self):
        g = geometry.plan(1921, 1081)
        assert g.out_w % 2 == 0 and g.out_h % 2 == 0

    def test_filters(self):
        g = geometry.plan(1920, 1080, crop=Crop(aspect="1:1"), rotate=180, resize=Resize(short_side=720))
        f = geometry.ffmpeg_filters(g)
        assert f[0] == "crop=1080:1080:420:0" and "hflip" in f and "scale=720:720:flags=lanczos" in f


class TestTargetSize:
    def spec(self, mb, **kw):
        return ProcessSpec(format="mp4", rate_mode="target_size", target_size_mb=mb, **kw)

    def test_budget_never_exceeds_target(self):
        p = compressor.plan_target_size(info(), self.spec(25), 60)
        total_bits = (p.video_kbps + p.audio_kbps) * 1000 * 60
        assert total_bits / 8 <= 25_000_000 * compressor.SAFETY

    def test_audio_scales_down_on_tight_budget(self):
        roomy = compressor.plan_target_size(info(dur=30), self.spec(100), 30)
        tight = compressor.plan_target_size(info(dur=600), self.spec(10), 600)
        assert roomy.audio_kbps > tight.audio_kbps >= 32

    def test_downscales_when_bits_per_pixel_too_low(self):
        p = compressor.plan_target_size(info(w=3840, h=2160, fps=60, dur=300), self.spec(25), 300)
        assert p.downscaled and min(p.width, p.height) < 2160 and p.fps == 30
        locked = compressor.plan_target_size(info(w=3840, h=2160, dur=300), self.spec(25, allow_downscale=False), 300)
        assert not locked.downscaled and locked.width == 3840

    def test_downscale_stops_at_first_sufficient_rung(self):
        # 1084 kbps @ 1080p30 is too thin; 720p is still below BPP_MIN, 540p is enough.
        p = compressor.plan_target_size(info(dur=20, vbr=20_000_000), self.spec(3), 20)
        assert (p.width, p.height) == (960, 540)

    def test_too_small_target_raises_with_minimum(self):
        with pytest.raises(ValueError, match="too small"):
            compressor.plan_target_size(info(dur=3600), self.spec(1), 3600)

    def test_hevc_rates_better_than_h264(self):
        h264 = compressor.plan_target_size(info(), self.spec(20, allow_downscale=False), 60)
        hevc = compressor.plan_target_size(info(), self.spec(20, video_codec="hevc", allow_downscale=False), 60)
        assert hevc.bpp > h264.bpp

    def test_caps_at_source_bitrate(self):
        p = compressor.plan_target_size(info(vbr=1_000_000), self.spec(500), 60)
        assert p.video_kbps <= 1050


def test_atempo_chain():
    def product(chain):
        r = 1.0
        for f in chain:
            v = float(f.split("=")[1])
            assert 0.5 <= v <= 2.0
            r *= v
        return r

    assert atempo_chain(1.0) == []
    for speed in (0.25, 0.5, 0.75, 1.5, 3.0, 4.0):
        assert product(atempo_chain(speed)) == pytest.approx(speed, rel=1e-3)


def test_spec_validation():
    with pytest.raises(ValueError):
        ProcessSpec(format="webm", video_codec="h264")
    with pytest.raises(ValueError):
        ProcessSpec(format="mp4", rate_mode="target_size")
    assert ProcessSpec(format="JPEG").format == "jpg"


def test_download_opts_isolate_paths_and_postprocessors(tmp_path):
    from formatnt.downloader import DownloadItem, DownloadRequest, build_opts

    video = build_opts(DownloadRequest(items=[DownloadItem(url="x")], max_height=1080, subtitles=True), tmp_path)
    assert video["paths"]["home"] == str(tmp_path) and "/" not in video["outtmpl"] and "\\" not in video["outtmpl"]
    assert video["format_sort"][0] == "res:1080" and video["merge_output_format"] == "mp4"
    keys = [p["key"] for p in video["postprocessors"]]
    assert keys.index("FFmpegEmbedSubtitle") < keys.index("EmbedThumbnail")

    wav = build_opts(DownloadRequest(items=[DownloadItem(url="x")], mode="audio", audio_format="wav"), tmp_path)
    assert wav["format"] == "ba/b" and "EmbedThumbnail" not in [p["key"] for p in wav["postprocessors"]]
