"""Still-image pipeline (Pillow): crop/rotate/resize via the shared geometry planner,
format conversion including AVIF, ICO and true vector SVG tracing, and target-size
encoding by binary-searching the encoder quality (then downscaling if needed)."""

from __future__ import annotations

import io
import tempfile
from pathlib import Path

from PIL import Image, ImageOps

from . import geometry
from .jobs import JobContext
from .spec import ProcessSpec

PIL_FORMATS = {"png": "PNG", "jpg": "JPEG", "webp": "WEBP", "avif": "AVIF", "bmp": "BMP", "tiff": "TIFF", "gif": "GIF", "ico": "ICO"}
LOSSY = {"jpg", "webp", "avif"}
NO_ALPHA = {"jpg", "bmp"}
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)


def load(src: Path) -> Image.Image:
    im = Image.open(src)
    im = ImageOps.exif_transpose(im)  # honour camera orientation
    im.load()
    if im.mode not in ("RGB", "RGBA", "L", "LA"):
        im = im.convert("RGBA" if "A" in im.getbands() or im.info.get("transparency") is not None else "RGB")
    return im


def transform(im: Image.Image, spec: ProcessSpec) -> Image.Image:
    g = geometry.plan(im.width, im.height, crop=spec.crop, rotate=spec.rotate, flip_h=spec.flip_h,
                      flip_v=spec.flip_v, resize=spec.resize, even=False)  # fmt: skip
    if g.crop:
        w, h, x, y = g.crop
        im = im.crop((x, y, x + w, y + h))
    if g.rotate:  # PIL rotates counter-clockwise; spec rotates clockwise
        im = im.transpose({90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_90}[g.rotate])
    if g.flip_h:
        im = ImageOps.mirror(im)
    if g.flip_v:
        im = ImageOps.flip(im)
    if g.scale:
        im = im.resize(g.scale, Image.Resampling.LANCZOS)
    if g.post:
        kind, pw, ph = g.post
        if kind == "crop":
            left, top = (im.width - pw) // 2, (im.height - ph) // 2
            im = im.crop((left, top, left + pw, top + ph))
        else:
            canvas = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
            canvas.paste(im, ((pw - im.width) // 2, (ph - im.height) // 2))
            im = canvas
    return im


def _flatten(im: Image.Image) -> Image.Image:
    if im.mode in ("RGBA", "LA"):
        bg = Image.new("RGB", im.size, (255, 255, 255))
        bg.paste(im, mask=im.getchannel("A"))
        return bg
    return im.convert("RGB") if im.mode != "RGB" else im


def encoder_quality(spec_quality: int) -> int:
    """Map the 0-100 perceptual slider to Pillow's JPEG/WebP/AVIF quality (70 -> 82)."""
    return round(40 + spec_quality * 0.6)


def encode(im: Image.Image, fmt: str, quality: int) -> bytes:
    buf = io.BytesIO()
    kw: dict = {}
    if fmt in NO_ALPHA:
        im = _flatten(im)
    if fmt == "jpg":
        kw = {"quality": quality, "optimize": True, "progressive": True}
    elif fmt == "webp":
        kw = {"quality": quality, "method": 6} if quality < 100 else {"lossless": True}
    elif fmt == "avif":
        kw = {"quality": quality, "speed": 6}
    elif fmt == "png":
        kw = {"optimize": True}
    elif fmt == "tiff":
        kw = {"compression": "tiff_lzw"}
    elif fmt == "ico":
        side = max(im.size)
        canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        canvas.paste(im.convert("RGBA"), ((side - im.width) // 2, (side - im.height) // 2))
        im = canvas
        kw = {"sizes": [(s, s) for s in ICO_SIZES if s <= side] or [(side, side)]}
    im.save(buf, format=PIL_FORMATS[fmt], **kw)
    return buf.getvalue()


def trace_svg(im: Image.Image, dst: Path) -> None:
    """Real raster -> vector tracing (colour, spline paths) via vtracer."""
    try:
        import vtracer
    except ImportError as e:  # pragma: no cover - dependency is in requirements
        raise RuntimeError("SVG export needs the 'vtracer' package (pip install vtracer)") from e
    with tempfile.TemporaryDirectory() as tmp:
        png = Path(tmp) / "in.png"
        im.convert("RGBA").save(png)
        vtracer.convert_image_to_svg_py(
            str(png), str(dst), colormode="color", hierarchical="stacked", mode="spline",
            filter_speckle=4, color_precision=6, layer_difference=16, corner_threshold=60,
            length_threshold=4.0, splice_threshold=45, path_precision=3,
        )  # fmt: skip


def fit_to_size(im: Image.Image, fmt: str, target: int, ctx: JobContext | None = None) -> bytes:
    """Highest quality that fits; if even the floor is too big, downscale and search again."""
    for step in range(8):
        if ctx:
            ctx.check()
            ctx.update(progress=0.2 + step * 0.1, stage=f"Fitting under {target / 1e6:g} MB · {im.width}x{im.height}")
        if fmt in LOSSY:
            lo, hi, best = 5, 95, None
            while lo <= hi:
                mid = (lo + hi) // 2
                data = encode(im, fmt, mid)
                if len(data) <= target:
                    best, lo = data, mid + 1
                else:
                    hi = mid - 1
            if best is not None:
                return best
            ratio = 0.8
        else:
            data = encode(im, fmt, 100)
            if len(data) <= target:
                return data
            ratio = max(min((target / len(data)) ** 0.5 * 0.95, 0.9), 0.3)
        if min(im.size) <= 16:
            break
        im = im.resize((max(16, int(im.width * ratio)), max(16, int(im.height * ratio))), Image.Resampling.LANCZOS)
    raise ValueError(f"Couldn't fit the image under {target / 1e6:g} MB")


def process(src: Path, dst: Path, spec: ProcessSpec, ctx: JobContext) -> None:
    fmt = spec.format
    if fmt not in PIL_FORMATS and fmt != "svg":
        raise ValueError(f"Images can't be converted to {fmt.upper()}")
    ctx.update(stage="Processing image", progress=0.1)
    im = transform(load(src), spec)
    ctx.check()
    if fmt == "svg":
        ctx.update(stage="Tracing vectors", progress=0.4)
        trace_svg(im, dst)
        return
    if spec.rate_mode == "target_size":
        data = fit_to_size(im, fmt, int(spec.target_size_mb * 1e6), ctx)  # type: ignore[operator]
    else:
        data = encode(im, fmt, encoder_quality(spec.quality))
    dst.write_bytes(data)
    ctx.update(progress=1.0)
