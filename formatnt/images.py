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

try:  # HEIC/HEIF (iPhone photos)
    from pillow_heif import register_heif_opener

    register_heif_opener()
except ImportError:  # pragma: no cover - dependency is in requirements
    pass

# A local tool opening the user's own files: no decompression-bomb cap (it rejects big scans and long screenshots)
Image.MAX_IMAGE_PIXELS = None

PIL_FORMATS = {"png": "PNG", "jpg": "JPEG", "webp": "WEBP", "avif": "AVIF", "bmp": "BMP", "tiff": "TIFF", "gif": "GIF", "ico": "ICO"}
LOSSY = {"jpg", "webp", "avif"}
NO_ALPHA = {"jpg", "bmp"}
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)
MAX_SIDE = {"webp": 16383, "jpg": 65500, "gif": 65535}  # hard encoder limits, in pixels per side


def load(src: Path) -> Image.Image:
    im = Image.open(src)
    im = ImageOps.exif_transpose(im)  # honour camera orientation
    im.load()
    if im.mode in ("I", "F") or im.mode.startswith("I;16"):  # 16/32-bit grey: scale to 8 bits instead of clipping
        hi = im.getextrema()[1]
        peak = 65535 if im.mode.startswith("I;16") else 255 if hi <= 255 else 65535 if hi <= 65535 else hi
        im = im.convert("F").point(lambda v: v * 255 / peak).convert("L")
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


TRACE_MAX_SIDE = 3000  # vector-tracing a bigger raster takes minutes and yields a multi-MB SVG nobody wants


def _trace(png: str, dst: str) -> None:  # runs in a child process: vtracer holds the GIL for the whole trace
    import vtracer

    vtracer.convert_image_to_svg_py(
        png, dst, colormode="color", hierarchical="stacked", mode="spline",
        filter_speckle=4, color_precision=6, layer_difference=16, corner_threshold=60,
        length_threshold=4.0, splice_threshold=45, path_precision=3,
    )  # fmt: skip


def trace_svg(im: Image.Image, dst: Path, ctx: JobContext | None = None) -> None:
    """Real raster -> vector tracing (colour, spline paths) via vtracer, in its own process so the app stays
    responsive and the job can be cancelled."""
    import multiprocessing

    try:
        import vtracer  # noqa: F401 - fail here with a clear message rather than in the child
    except ImportError as e:  # pragma: no cover - dependency is in requirements
        raise RuntimeError("SVG export needs the 'vtracer' package (pip install vtracer)") from e
    if max(im.size) > TRACE_MAX_SIDE:
        scale = TRACE_MAX_SIDE / max(im.size)
        if ctx:
            ctx.log(f"Tracing at {TRACE_MAX_SIDE} px on the long side (source {im.width}x{im.height})")
        im = im.resize((max(1, int(im.width * scale)), max(1, int(im.height * scale))), Image.Resampling.LANCZOS)
    with tempfile.TemporaryDirectory() as tmp:
        png = Path(tmp) / "in.png"
        im.convert("RGBA").save(png)
        proc = multiprocessing.get_context("spawn").Process(target=_trace, args=(str(png), str(dst)), daemon=True)
        proc.start()
        while proc.is_alive():
            proc.join(0.25)
            if ctx and ctx.cancelled.is_set():
                proc.terminate()
                proc.join()
                ctx.check()
        if proc.exitcode != 0 or not dst.exists() or not dst.stat().st_size:  # dst may be a reserved empty file
            raise RuntimeError(f"Vector tracing failed (exit code {proc.exitcode})")


def _quantize(im: Image.Image) -> Image.Image:
    method = Image.Quantize.FASTOCTREE if im.mode == "RGBA" else Image.Quantize.MEDIANCUT
    return im.quantize(256, method=method, dither=Image.Dither.FLOYDSTEINBERG)


def fit_limits(im: Image.Image, fmt: str, ctx: JobContext | None = None) -> Image.Image:
    """Shrink to the format's maximum dimensions (WebP can't go past 16383 px a side)."""
    limit = MAX_SIDE.get(fmt)
    if not limit or max(im.size) <= limit:
        return im
    scale = limit / max(im.size)
    size = (max(1, int(im.width * scale)), max(1, int(im.height * scale)))
    if ctx:
        ctx.log(f"{fmt.upper()} is limited to {limit} px a side: scaled {im.width}x{im.height} to {size[0]}x{size[1]}")
    return im.resize(size, Image.Resampling.LANCZOS)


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
            if fmt == "png" and im.mode in ("RGB", "RGBA"):
                # Like pngquant: 256 colours keeps the resolution and often shrinks a PNG 3-5x
                data = encode(_quantize(im), fmt, 100)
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
    im = fit_limits(transform(load(src), spec), fmt, ctx)
    ctx.check()
    if fmt == "svg":
        ctx.update(stage="Tracing vectors", progress=0.4)
        trace_svg(im, dst, ctx)
        return
    if spec.rate_mode == "target_size":
        data = fit_to_size(im, fmt, int(spec.target_size_mb * 1e6), ctx)  # type: ignore[operator]
    else:
        data = encode(im, fmt, encoder_quality(spec.quality))
    dst.write_bytes(data)
    ctx.update(progress=1.0)
