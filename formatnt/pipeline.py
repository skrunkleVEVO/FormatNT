"""Compile a ProcessSpec + probed input into FFmpeg commands and run them.

Entry point: `process(src, info, spec, out_dir, ctx)`. It dispatches to video, audio,
GIF/animated-WebP, frame-grab or image handling, and delegates exact-size encodes to
`compressor`.
"""

from __future__ import annotations

import os
import tempfile
import threading
from pathlib import Path

from . import compressor, geometry, hardware, images
from .config import get_settings
from .ffmpeg import FFmpegError, MediaInfo, run
from .jobs import JobContext
from .spec import AUDIO_FORMATS, IMAGE_FORMATS, VIDEO_FORMATS, Resize, ProcessSpec

AUDIO_CODECS = {
    "mp3": ["-c:a", "libmp3lame"],
    "aac": ["-c:a", "aac"],
    "m4a": ["-c:a", "aac"],
    "ogg": ["-c:a", "libvorbis"],
    "opus": ["-c:a", "libopus"],
    "flac": ["-c:a", "flac"],
    "wav": ["-c:a", "pcm_s16le"],
}
LOSSLESS_AUDIO = {"flac", "wav"}
ANIMATED_OUTPUTS = {*VIDEO_FORMATS, "webp"}  # what an animated GIF/WebP can become while staying animated


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


_names = threading.Lock()


def tmp_path(dst: Path) -> Path:
    return dst.with_name(f"{dst.stem}.formatnt-tmp{dst.suffix}")


def unique_path(folder: Path, stem: str, ext: str) -> Path:
    """A free output name. Also skips names a running job is still writing (its temp file exists)."""
    p = folder / f"{stem}.{ext}"
    i = 1
    while p.exists() or tmp_path(p).exists():
        p = folder / f"{stem} ({i}).{ext}"
        i += 1
    return p


def timeline(info: MediaInfo, spec: ProcessSpec) -> tuple[float, float | None, float]:
    """(start, length or None for 'to the end', output duration in seconds)."""
    start = spec.trim.start if spec.trim else 0.0
    end = spec.trim.end if spec.trim and spec.trim.end else None
    if info.duration:
        start = min(start, max(info.duration - 0.05, 0))
        end = min(end, info.duration) if end else None
    length = (end - start) if end else None
    src_len = length if length is not None else max(info.duration - start, 0)
    return start, length, src_len / spec.speed


def input_args(src: Path, spec: ProcessSpec, info: MediaInfo) -> list[str]:
    start, length, _ = timeline(info, spec)
    args: list[str] = []
    if start:
        args += ["-ss", f"{start:.3f}"]
    if length:
        args += ["-t", f"{length:.3f}"]
    return args + ["-i", str(src)]


def atempo_chain(speed: float) -> list[str]:
    """atempo is limited to 0.5..2.0 per instance, so chain for larger changes."""
    chain, s = [], speed
    while s > 2.0:
        chain.append("atempo=2.0")
        s /= 2.0
    while s < 0.5:
        chain.append("atempo=0.5")
        s /= 0.5
    if abs(s - 1.0) > 1e-3:
        chain.append(f"atempo={s:.4g}")
    return chain


def default_audio_kbps(fmt: str, quality: int) -> int:
    kbps = 320 if quality >= 90 else 256 if quality >= 75 else 192 if quality >= 55 else 128 if quality >= 35 else 96
    if fmt in ("opus", "webm"):
        kbps = max(48, int(kbps * 0.6))
    return kbps


def video_geometry(info: MediaInfo, spec: ProcessSpec, *, default_width: int | None = None) -> geometry.Geometry:
    resize = spec.resize or (Resize(width=default_width, height=None) if default_width else None)
    return geometry.plan(
        info.width or 1920, info.height or 1080, crop=spec.crop, rotate=spec.rotate,
        flip_h=spec.flip_h, flip_v=spec.flip_v, resize=resize, even=True,
    )  # fmt: skip


def video_filters(info: MediaInfo, spec: ProcessSpec, g: geometry.Geometry) -> list[str]:
    vf = geometry.ffmpeg_filters(g)
    if spec.speed != 1.0:
        vf.append(f"setpts=PTS/{spec.speed:.4f}")
    if spec.fps:
        vf.append(f"fps={spec.fps:g}")
    return vf


def resolve_encoder(spec: ProcessSpec) -> str:
    codec = spec.codec()
    if spec.format == "avi":
        return "mpeg4"
    if codec == "prores":
        return "prores_ks"
    hw = get_settings().hw_accel if spec.hw_accel is None else spec.hw_accel
    return hardware.pick_encoder(codec, hw)


def audio_out_codec(fmt: str, encoder: str) -> list[str]:
    if encoder == "prores_ks":
        return ["-c:a", "pcm_s16le"]
    return {"webm": ["-c:a", "libopus"], "avi": ["-c:a", "libmp3lame"]}.get(fmt, ["-c:a", "aac"])


# --------------------------------------------------------------------------- #
# Video
# --------------------------------------------------------------------------- #


def build_video_cmd(
    src: Path, dst: Path | str, info: MediaInfo, spec: ProcessSpec, encoder: str, *,
    video_kbps: int | None = None, audio_kbps: int | None = None, pass_no: int | None = None,
    g: geometry.Geometry | None = None,
) -> list[str]:  # fmt: skip
    """One FFmpeg invocation. `video_kbps` switches from constant quality to bitrate mode."""
    g = g or video_geometry(info, spec)
    args = input_args(src, spec, info)
    args += ["-map", "0:v:0", "-map_metadata", "0", "-sn", "-dn"]
    if vf := video_filters(info, spec, g):
        args += ["-vf", ",".join(vf)]

    args += ["-c:v", encoder]
    if encoder == "prores_ks":
        args += ["-profile:v", "3", "-pix_fmt", "yuv422p10le", "-vendor", "apl0"]
    elif encoder == "mpeg4":
        args += ["-q:v", str(round(10 - spec.quality * 0.08))] if not video_kbps else ["-b:v", f"{video_kbps}k"]
    else:
        args += hardware.speed_args(encoder)
        args += hardware.bitrate_args(encoder, video_kbps) if video_kbps else hardware.quality_args(encoder, spec.quality)
        args += ["-pix_fmt", "nv12" if encoder.endswith("_qsv") else "yuv420p"]
    if encoder in ("libx265", "hevc_nvenc", "hevc_amf", "hevc_qsv", "hevc_videotoolbox") and spec.format in ("mp4", "mov"):
        args += ["-tag:v", "hvc1"]  # plays in Apple players / browsers

    if pass_no:
        if encoder == "libx265":
            args += ["-x265-params", f"pass={pass_no}:stats=ffpass.log"]
        else:
            args += ["-pass", str(pass_no), "-passlogfile", "ffpass"]

    if pass_no == 1:
        return args + ["-an", "-f", "null", os.devnull]

    if spec.strip_audio or not info.has_audio:
        args += ["-an"]
    else:
        args += ["-map", "0:a:0"]
        if af := atempo_chain(spec.speed):
            args += ["-af", ",".join(af)]
        args += audio_out_codec(spec.format, encoder)
        if encoder != "prores_ks":
            args += ["-b:a", f"{audio_kbps or spec.audio_bitrate_kbps or default_audio_kbps(spec.format, spec.quality)}k"]
    if spec.format in ("mp4", "mov"):
        args += ["-movflags", "+faststart"]
    return args + [str(dst)]


def encode_video(src: Path, dst: Path, info: MediaInfo, spec: ProcessSpec, ctx: JobContext) -> None:
    encoder = resolve_encoder(spec)
    _, _, out_dur = timeline(info, spec)
    ctx.update(stage=f"Encoding · {encoder}" + (" (GPU)" if hardware.is_hw(encoder) else ""))
    try:
        run(build_video_cmd(src, dst, info, spec, encoder), duration=out_dur,
            on_progress=ctx.ffmpeg_progress(), cancel=ctx.cancelled, log=ctx.log)  # fmt: skip
    except FFmpegError:
        if not hardware.is_hw(encoder):
            raise
        sw = hardware.SOFTWARE[spec.codec()]
        ctx.log(f"GPU encoder {encoder} failed - falling back to {sw}")
        ctx.update(stage=f"Encoding · {sw} (GPU fallback)", progress=0)
        run(build_video_cmd(src, dst, info, spec, sw), duration=out_dur,
            on_progress=ctx.ffmpeg_progress(), cancel=ctx.cancelled, log=ctx.log)  # fmt: skip


def encode_animation(src: Path, dst: Path, info: MediaInfo, spec: ProcessSpec, ctx: JobContext) -> None:
    """Video or animated image -> GIF (palette-optimised) or animated WebP, shrunk until it fits a target size."""
    is_gif = spec.format == "gif"
    animated_image = info.kind == "image"  # keep its own size and frame rate unless asked otherwise
    default_width = None if spec.resize or animated_image else (480 if is_gif else 720)
    fps = min(spec.gif_fps, info.fps) if animated_image and info.fps else spec.gif_fps
    quality = spec.quality
    target = int(spec.target_size_mb * 1e6) if spec.rate_mode == "target_size" else None  # type: ignore[operator]
    _, _, out_dur = timeline(info, spec)
    for attempt in range(6):
        g = video_geometry(info, spec, default_width=default_width)
        vf = video_filters(info, spec, g) + [f"fps={fps:g}"]
        args = input_args(src, spec, info) + ["-an", "-sn"]
        if is_gif:
            graph = f"[0:v]{','.join(vf)},split[a][b];[a]palettegen=stats_mode=diff[p];[b][p]paletteuse=dither=sierra2_4a"
            args += ["-filter_complex", graph, "-loop", "0", "-f", "gif", str(dst)]
        else:
            args += ["-vf", ",".join(vf), "-c:v", "libwebp_anim", "-quality", str(quality),
                     "-compression_level", "4", "-loop", "0", "-f", "webp", str(dst)]  # fmt: skip
        ctx.update(stage=f"Rendering {spec.format.upper()}" + (f" · {g.out_w}x{g.out_h} @ {fps:g} fps" if target else ""),
                   progress=0)  # fmt: skip
        run(args, duration=out_dur, on_progress=ctx.ffmpeg_progress(), cancel=ctx.cancelled, log=ctx.log)
        size = dst.stat().st_size
        if not target or size <= target:
            return
        # Over: shrink the frame by the measured overshoot (size scales with area), drop fps and WebP quality a bit
        shrink = (target / size) ** 0.5 * 0.92
        width = max(64, int(g.out_w * shrink) // 2 * 2)
        ctx.log(f"{size / 1e6:.2f} MB is over the target: retrying at {width}px wide")
        spec = spec.model_copy(update={"resize": Resize(width=width, height=None)})
        default_width = None
        fps = max(8, round(fps * 0.85)) if fps > 8 else fps
        quality = max(30, quality - 10)
        if width == 64:
            break
    raise ValueError(f"Couldn't fit the {spec.format.upper()} under {spec.target_size_mb:g} MB - trim it or lower the frame rate")


# --------------------------------------------------------------------------- #
# Audio
# --------------------------------------------------------------------------- #


def build_audio_cmd(src: Path, dst: Path, info: MediaInfo, spec: ProcessSpec, kbps: int | None) -> list[str]:
    args = input_args(src, spec, info) + ["-map", "0:a:0", "-vn", "-sn", "-map_metadata", "0"]
    if af := atempo_chain(spec.speed):
        args += ["-af", ",".join(af)]
    args += AUDIO_CODECS[spec.format]
    if spec.format not in LOSSLESS_AUDIO:
        args += ["-b:a", f"{kbps or spec.audio_bitrate_kbps or default_audio_kbps(spec.format, spec.quality)}k"]
    if spec.format == "aac":
        args += ["-f", "adts"]
    return args + [str(dst)]


def encode_audio(src: Path, dst: Path, info: MediaInfo, spec: ProcessSpec, ctx: JobContext, kbps: int | None = None) -> None:
    if not info.has_audio:
        raise ValueError("This file has no audio track")
    _, _, out_dur = timeline(info, spec)
    ctx.update(stage=f"Encoding {spec.format.upper()}")
    run(build_audio_cmd(src, dst, info, spec, kbps), duration=out_dur,
        on_progress=ctx.ffmpeg_progress(), cancel=ctx.cancelled, log=ctx.log)  # fmt: skip


# --------------------------------------------------------------------------- #
# Frames
# --------------------------------------------------------------------------- #


def grab_frame(src: Path, dst: Path, at: float, ctx: JobContext | None = None) -> None:
    """Exact frame at `at` seconds, written losslessly (format from dst extension)."""
    run(["-ss", f"{max(at, 0):.3f}", "-i", str(src), "-frames:v", "1", "-an", "-update", "1", str(dst)],
        cancel=ctx.cancelled if ctx else None, log=ctx.log if ctx else None)  # fmt: skip


# --------------------------------------------------------------------------- #
# Dispatch
# --------------------------------------------------------------------------- #


def output_path(src_name: str, spec: ProcessSpec, out_dir: Path) -> Path:
    stem = Path(src_name).stem
    if spec.suffix:
        stem += spec.suffix
    elif spec.rate_mode == "target_size":
        stem += f"_{spec.target_size_mb:g}MB"
    return unique_path(out_dir, stem, spec.format)


def process(src: Path, src_name: str, info: MediaInfo, spec: ProcessSpec, out_dir: Path, ctx: JobContext) -> list[Path]:
    with _names:  # parallel jobs: reserve the name by creating its temp file before anyone else can pick it
        dst = output_path(src_name, spec, out_dir)
        tmp = tmp_path(dst)
        tmp.touch()
    try:
        _dispatch(src, tmp, info, spec, ctx)
        ctx.check()
        tmp.replace(dst)
    finally:
        tmp.unlink(missing_ok=True)
    return [dst]


def _dispatch(src: Path, dst: Path, info: MediaInfo, spec: ProcessSpec, ctx: JobContext) -> None:
    fmt = spec.format
    if info.kind == "image" and not (info.duration and fmt in ANIMATED_OUTPUTS):
        images.process(src, dst, spec, ctx)  # stills, and the first frame of an animation
        return

    if fmt in AUDIO_FORMATS:
        if spec.rate_mode == "target_size":
            compressor.encode_audio_target_size(src, dst, info, spec, ctx)
        else:
            encode_audio(src, dst, info, spec, ctx)
        return

    if info.kind == "audio":
        raise ValueError(f"Can't turn an audio-only file into {fmt.upper()}")

    if fmt in ("gif", "webp"):
        encode_animation(src, dst, info, spec, ctx)
        return

    if fmt in IMAGE_FORMATS:  # still image from a video: grab, then run the image pipeline on it
        with tempfile.TemporaryDirectory() as tmp:
            frame = Path(tmp) / "frame.png"
            ctx.update(stage="Grabbing frame")
            grab_frame(src, frame, spec.trim.start if spec.trim else 0.0, ctx)
            images.process(frame, dst, spec, ctx)
        return

    if spec.rate_mode == "target_size":
        compressor.encode_target_size(src, dst, info, spec, ctx)
    else:
        encode_video(src, dst, info, spec, ctx)
