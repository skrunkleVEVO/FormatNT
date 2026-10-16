"""Smart compression: hit an exact file size, never go over.

How it works
------------
1. **Budget** - the target (decimal MB, so "25 MB" is safe for upload limits that use
   MiB too) minus a container-overhead reserve gives the total bit budget.
2. **Split** - audio gets a bitrate that scales with the budget (128k when there's room,
   down to 32k on tight targets); video gets the rest.
3. **Sanity** - bits-per-pixel (codec-normalised) predicts visual quality. If the budget
   can't sustain the current resolution, the planner steps down the resolution ladder
   (and caps fps at 30) instead of producing a blocky mess. Users can disable this.
4. **Encode** - two-pass VBR on software encoders (accurate), single-pass multipass VBR on
   GPU encoders (fast).
5. **Verify** - the output is measured. If it overshoots, the video bitrate is corrected
   proportionally and the encode retried (max 3 attempts), so the result is always <= target.
"""

from __future__ import annotations

import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import geometry, hardware
from .ffmpeg import FFmpegError, MediaInfo, run
from .jobs import JobContext
from .spec import Resize, ProcessSpec

MB = 1_000_000
SAFETY = 0.965  # keep 3.5% headroom for muxing overhead and rate-control drift
FIXED_OVERHEAD_BYTES = 24_000
MIN_VIDEO_KBPS = 40
AUDIO_LADDER = [192, 160, 128, 96, 64, 48, 32]
RESOLUTION_LADDER = [2160, 1440, 1080, 720, 540, 480, 360, 240]  # short side
MAX_ATTEMPTS = 3

# Relative bits needed for the same perceptual quality (H.264 = 1.0).
CODEC_EFFICIENCY = {"h264": 1.0, "hevc": 0.65, "vp9": 0.68, "av1": 0.52, "prores": 4.0}
# Codec-normalised bits-per-pixel thresholds.
BPP_MIN = 0.045
QUALITY_BANDS = [(0.11, "Excellent"), (0.07, "Good"), (0.045, "Fair"), (0.0, "Low")]


@dataclass
class SizePlan:
    target_bytes: int
    duration: float
    video_kbps: int
    audio_kbps: int
    width: int
    height: int
    fps: float
    bpp: float
    quality: str
    downscaled: bool
    min_target_mb: float
    notes: list[str] = field(default_factory=list)

    def dict(self) -> dict:
        return asdict(self)


def _bpp(video_kbps: float, w: int, h: int, fps: float, codec: str) -> float:
    pixels_per_sec = max(w * h * (fps or 30), 1)
    return video_kbps * 1000 / pixels_per_sec / CODEC_EFFICIENCY.get(codec, 1.0)


def pick_audio_kbps(total_kbps: float, source_kbps: int, fixed: int | None) -> int:
    if fixed:
        return fixed
    for a in AUDIO_LADDER:
        if a <= total_kbps * 0.12 and (not source_kbps or a <= max(source_kbps / 1000, 32)):
            return a
    return AUDIO_LADDER[-1]


def plan_target_size(info: MediaInfo, spec: ProcessSpec, duration: float) -> SizePlan:
    """Pure function: decide bitrates and output resolution for a target size."""
    if not duration or duration <= 0:
        raise ValueError("Can't target a size without a known duration")
    target_bytes = int(spec.target_size_mb * MB)  # type: ignore[operator]
    codec = spec.codec()
    usable_bits = max(target_bytes * SAFETY - FIXED_OVERHEAD_BYTES, 0) * 8
    total_kbps = usable_bits / duration / 1000

    has_audio = info.has_audio and not spec.strip_audio
    audio = pick_audio_kbps(total_kbps, info.audio_bitrate, spec.audio_bitrate_kbps) if has_audio else 0
    video = int(total_kbps - audio)

    min_kbps = MIN_VIDEO_KBPS + (AUDIO_LADDER[-1] if has_audio else 0)
    min_mb = (min_kbps * 1000 * duration / 8 + FIXED_OVERHEAD_BYTES) / SAFETY / MB
    if video < MIN_VIDEO_KBPS:
        raise ValueError(
            f"{spec.target_size_mb:g} MB is too small for {duration:.0f}s of video - "
            f"needs at least {min_mb:.1f} MB (or trim the clip)"
        )

    g = geometry.plan(info.width or 1920, info.height or 1080, crop=spec.crop, rotate=spec.rotate, resize=spec.resize)
    w, h = g.out_w, g.out_h
    fps = spec.fps or info.fps or 30
    notes: list[str] = []
    downscaled = False

    # Never spend more than the source used: inflating a file adds bytes, not quality.
    if info.video_bitrate and video * 1000 > info.video_bitrate * 1.05 and not (spec.resize or spec.crop):
        video = max(int(info.video_bitrate * 1.05 / 1000), MIN_VIDEO_KBPS)
        notes.append("Target is above the source bitrate - capped at the source bitrate (file will be smaller)")

    if spec.allow_downscale and _bpp(video, w, h, fps, codec) < BPP_MIN:
        if fps > 30:
            fps = 30.0
            notes.append("Frame rate capped at 30 fps to save bits")
        base_w, base_h = w, h
        short = min(base_w, base_h)
        for rung in RESOLUTION_LADDER:
            if rung >= short:
                continue
            f = rung / short  # always scale from the base size, never compound
            w, h, downscaled = round(base_w * f / 2) * 2, round(base_h * f / 2) * 2, True
            if _bpp(video, w, h, fps, codec) >= BPP_MIN:
                break
        if downscaled:
            notes.append(f"Resolution lowered to {w}x{h} to keep quality acceptable")

    bpp = _bpp(video, w, h, fps, codec)
    quality = next(label for t, label in QUALITY_BANDS if bpp >= t)
    return SizePlan(target_bytes, duration, video, audio, w, h, fps, round(bpp, 4), quality, downscaled, round(min_mb, 2), notes)


def _apply_plan(info: MediaInfo, spec: ProcessSpec, plan: SizePlan) -> ProcessSpec:
    """Fold the plan's resolution/fps decisions back into a spec for the encoder."""
    upd: dict = {}
    if plan.downscaled:
        r = spec.resize
        if r and r.width and r.height:  # keep the user's box/fit (e.g. 9:16 cover), just smaller
            g = geometry.plan(info.width or 1920, info.height or 1080, crop=spec.crop, rotate=spec.rotate, resize=r)
            f = min(plan.width, plan.height) / min(g.out_w, g.out_h)
            upd["resize"] = r.model_copy(update={"width": max(16, int(r.width * f)), "height": max(16, int(r.height * f))})
        else:
            upd["resize"] = Resize(short_side=min(plan.width, plan.height))
    if plan.fps < (spec.fps or info.fps or 0):
        upd["fps"] = plan.fps
    return spec.model_copy(update=upd) if upd else spec


def encode_target_size(src: Path, dst: Path, info: MediaInfo, spec: ProcessSpec, ctx: JobContext) -> SizePlan:
    from .pipeline import build_video_cmd, resolve_encoder, timeline, video_geometry

    _, _, out_dur = timeline(info, spec)
    plan = plan_target_size(info, spec, out_dur)
    spec = _apply_plan(info, spec, plan)
    g = video_geometry(info, spec)
    encoder = resolve_encoder(spec)
    # Software encoders get a true 2-pass; GPU encoders use their internal multipass (bitrate_args).
    two_pass = spec.two_pass and hardware.two_pass_capable(encoder)

    ctx.job.meta["plan"] = plan.dict()
    ctx.log(
        f"Plan: {plan.video_kbps} kbps video + {plan.audio_kbps} kbps audio @ {plan.width}x{plan.height} "
        f"{plan.fps:g}fps, {plan.quality.lower()} quality (bpp {plan.bpp})"
    )
    for n in plan.notes:
        ctx.log(n)

    video_kbps = plan.video_kbps
    if hardware.is_hw(encoder):
        video_kbps = int(video_kbps * 0.95)  # single-pass GPU rate control runs a few % hot
    with tempfile.TemporaryDirectory(prefix="formatnt-pass-") as work:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            label = f"{encoder}{' (GPU)' if hardware.is_hw(encoder) else ''} · {video_kbps} kbps"
            tag = f" · attempt {attempt}" if attempt > 1 else ""
            try:
                if two_pass:
                    ctx.update(stage=f"Pass 1/2 · {label}{tag}", progress=0)
                    run(build_video_cmd(src, dst, info, spec, encoder, video_kbps=video_kbps, pass_no=1, g=g),
                        duration=out_dur, on_progress=ctx.ffmpeg_progress(0, 0.45), cancel=ctx.cancelled,
                        log=ctx.log, cwd=work)  # fmt: skip
                    ctx.update(stage=f"Pass 2/2 · {label}{tag}")
                    run(build_video_cmd(src, dst, info, spec, encoder, video_kbps=video_kbps,
                                        audio_kbps=plan.audio_kbps, pass_no=2, g=g),
                        duration=out_dur, on_progress=ctx.ffmpeg_progress(0.45, 0.55), cancel=ctx.cancelled,
                        log=ctx.log, cwd=work)  # fmt: skip
                else:
                    ctx.update(stage=f"Encoding · {label}{tag}", progress=0)
                    run(build_video_cmd(src, dst, info, spec, encoder, video_kbps=video_kbps,
                                        audio_kbps=plan.audio_kbps, g=g),
                        duration=out_dur, on_progress=ctx.ffmpeg_progress(), cancel=ctx.cancelled,
                        log=ctx.log, cwd=work)  # fmt: skip
            except FFmpegError:
                if not hardware.is_hw(encoder):
                    raise
                encoder = hardware.SOFTWARE[spec.codec()]
                two_pass = spec.two_pass and hardware.two_pass_capable(encoder)
                ctx.log(f"GPU encode failed - retrying with {encoder}")
                continue

            size = dst.stat().st_size
            ctx.log(f"Attempt {attempt}: {size / MB:.2f} MB (target {plan.target_bytes / MB:g} MB)")
            if size <= plan.target_bytes:
                ctx.job.meta["result_ratio"] = round(size / plan.target_bytes, 3)
                return plan
            # Overshoot: shrink the video budget by the measured error (+2% margin) and retry.
            audio_bits = plan.audio_kbps * 1000 * out_dur
            video_bits_actual = max(size * 8 - audio_bits, 1)
            video_bits_allowed = plan.target_bytes * SAFETY * 8 - audio_bits
            video_kbps = max(int(video_kbps * video_bits_allowed / video_bits_actual * 0.98), MIN_VIDEO_KBPS)
            ctx.log(f"Overshot by {(size / plan.target_bytes - 1) * 100:.1f}% - retrying at {video_kbps} kbps")

    raise FFmpegError(f"Couldn't get under {spec.target_size_mb:g} MB after {MAX_ATTEMPTS} attempts - try a larger target or trim")


def encode_audio_target_size(src: Path, dst: Path, info: MediaInfo, spec: ProcessSpec, ctx: JobContext) -> None:
    from .pipeline import LOSSLESS_AUDIO, encode_audio, timeline

    if spec.format in LOSSLESS_AUDIO:
        raise ValueError(f"{spec.format.upper()} is lossless - its size can't be targeted. Pick MP3, AAC, OGG or Opus.")
    _, _, out_dur = timeline(info, spec)
    target = int(spec.target_size_mb * MB)  # type: ignore[operator]
    kbps = int((target * SAFETY - FIXED_OVERHEAD_BYTES) * 8 / max(out_dur, 0.1) / 1000)
    floor = 6 if spec.format == "opus" else 32
    if kbps < floor:
        raise ValueError(f"{spec.target_size_mb:g} MB is too small for {out_dur:.0f}s of {spec.format.upper()} audio")
    kbps = min(kbps, 320 if spec.format == "mp3" else 512)
    ctx.log(f"Plan: {kbps} kbps {spec.format.upper()}")
    encode_audio(src, dst, info, spec, ctx, kbps=kbps)
    if dst.stat().st_size > target:
        encode_audio(src, dst, info, spec, ctx, kbps=int(kbps * target / dst.stat().st_size * 0.97))
