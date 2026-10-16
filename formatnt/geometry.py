"""Crop -> rotate/flip -> resize planning, shared by the FFmpeg and Pillow pipelines.

Computing exact pixel dimensions up front (instead of leaning on FFmpeg expressions)
lets the UI preview output sizes and lets the compressor reason about bits-per-pixel.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .spec import Crop, Resize


@dataclass
class Geometry:
    out_w: int
    out_h: int
    crop: tuple[int, int, int, int] | None = None  # w, h, x, y in source pixels
    rotate: int = 0
    flip_h: bool = False
    flip_v: bool = False
    scale: tuple[int, int] | None = None
    post: tuple[str, int, int] | None = None  # ("crop" | "pad", w, h) after scaling


def parse_aspect(aspect: str) -> float:
    a, _, b = aspect.replace("/", ":").partition(":")
    ratio = float(a) / float(b or 1)
    if ratio <= 0:
        raise ValueError(f"Bad aspect ratio {aspect}")
    return ratio


def _round(v: float, even: bool) -> int:
    return max(2, int(round(v / 2)) * 2) if even else max(1, int(round(v)))


def _ceil(v: float, even: bool) -> int:
    return max(2, math.ceil(v / 2) * 2) if even else max(1, math.ceil(v))


def plan(
    src_w: int, src_h: int, *, crop: Crop | None = None, rotate: int = 0, flip_h: bool = False,
    flip_v: bool = False, resize: Resize | None = None, even: bool = True,
) -> Geometry:  # fmt: skip
    w, h = src_w, src_h
    g = Geometry(out_w=w, out_h=h, rotate=rotate, flip_h=flip_h, flip_v=flip_v)

    if crop:
        if crop.aspect:
            ratio = parse_aspect(crop.aspect)
            cw, ch = (h * ratio, h) if w / h > ratio else (w, w / ratio)
            cx, cy = (w - cw) / 2, (h - ch) / 2
        else:
            cx, cy, cw, ch = crop.x * w, crop.y * h, crop.w * w, crop.h * h
        cw_i, ch_i = min(_round(cw, even), w - (w % 2 if even else 0)), min(_round(ch, even), h - (h % 2 if even else 0))
        cx_i = min(max(0, int(round(cx))), w - cw_i)
        cy_i = min(max(0, int(round(cy))), h - ch_i)
        if (cw_i, ch_i) != (w, h):
            g.crop = (cw_i, ch_i, cx_i, cy_i)
            w, h = cw_i, ch_i

    if rotate in (90, 270):
        w, h = h, w

    if resize:
        box_w, box_h = resize.width, resize.height
        if resize.short_side:
            f = resize.short_side / min(w, h)
            sw, sh = w * f, h * f
            if not resize.upscale and f > 1:
                sw, sh = w, h
        elif box_w and box_h:
            if resize.fit == "stretch":
                sw, sh = box_w, box_h
            elif resize.fit == "max":
                f = min(box_w / w, box_h / h)
                f = f if resize.upscale else min(f, 1.0)
                sw, sh = w * f, h * f
            elif resize.fit == "cover":
                f = max(box_w / w, box_h / h)
                sw, sh = _ceil(w * f, even), _ceil(h * f, even)
                g.post = ("crop", _round(box_w, even), _round(box_h, even))
            else:  # pad
                f = min(box_w / w, box_h / h)
                sw, sh = w * f, h * f
                g.post = ("pad", _round(box_w, even), _round(box_h, even))
        elif box_w or box_h:
            f = (box_w / w) if box_w else (box_h / h)  # type: ignore[operator]
            f = f if resize.upscale else min(f, 1.0)
            sw, sh = w * f, h * f
        else:
            sw, sh = w, h

        sw_i, sh_i = _round(sw, even), _round(sh, even)
        if g.post and g.post[0] == "crop":
            sw_i, sh_i = max(sw_i, g.post[1]), max(sh_i, g.post[2])
        if g.post and g.post[0] == "pad":
            sw_i, sh_i = min(sw_i, g.post[1]), min(sh_i, g.post[2])
        if (sw_i, sh_i) != (w, h):
            g.scale = (sw_i, sh_i)
        w, h = sw_i, sh_i
        if g.post:
            w, h = g.post[1], g.post[2]
    elif even and (w % 2 or h % 2):
        # yuv420p needs even dimensions.
        g.scale = (w - w % 2, h - h % 2)
        w, h = g.scale

    g.out_w, g.out_h = w, h
    return g


def ffmpeg_filters(g: Geometry) -> list[str]:
    f: list[str] = []
    if g.crop:
        f.append("crop={}:{}:{}:{}".format(*g.crop))
    if g.rotate == 90:
        f.append("transpose=clock")
    elif g.rotate == 270:
        f.append("transpose=cclock")
    elif g.rotate == 180:
        f += ["hflip", "vflip"]
    if g.flip_h:
        f.append("hflip")
    if g.flip_v:
        f.append("vflip")
    if g.scale:
        f.append(f"scale={g.scale[0]}:{g.scale[1]}:flags=lanczos")
    if g.post:
        kind, pw, ph = g.post
        f.append(f"crop={pw}:{ph}" if kind == "crop" else f"pad={pw}:{ph}:(ow-iw)/2:(oh-ih)/2:color=black")
    if f:
        f.append("setsar=1")
    return f
