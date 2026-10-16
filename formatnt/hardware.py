"""GPU / hardware-encoder detection and per-encoder rate-control arguments.

An encoder being *compiled into* FFmpeg doesn't mean the hardware exists, so every
candidate is verified with a real one-frame test encode (in parallel, cached).
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

from . import ffmpeg

SOFTWARE = {"h264": "libx264", "hevc": "libx265", "av1": "libsvtav1", "vp9": "libvpx-vp9", "prores": "prores_ks"}

HW_FAMILIES = {
    "nvenc": ("NVIDIA NVENC", {"h264": "h264_nvenc", "hevc": "hevc_nvenc", "av1": "av1_nvenc"}),
    "amf": ("AMD AMF", {"h264": "h264_amf", "hevc": "hevc_amf", "av1": "av1_amf"}),
    "qsv": ("Intel Quick Sync", {"h264": "h264_qsv", "hevc": "hevc_qsv", "av1": "av1_qsv", "vp9": "vp9_qsv"}),
    "videotoolbox": ("Apple VideoToolbox", {"h264": "h264_videotoolbox", "hevc": "hevc_videotoolbox"}),
}
# Fastest / best-quality hardware first.
HW_ORDER = ["nvenc", "videotoolbox", "qsv", "amf"]

_lock = threading.Lock()
_cache: dict | None = None


def _compiled_encoders() -> set[str]:
    if not ffmpeg.FFMPEG:
        return set()
    out = subprocess.run(
        [ffmpeg.FFMPEG, "-hide_banner", "-encoders"], capture_output=True, text=True, creationflags=ffmpeg.CREATE_NO_WINDOW
    )
    names = set()
    for line in out.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and len(parts[0]) == 6 and parts[0][0] in "VAS":
            names.add(parts[1])
    return names


def _works(encoder: str) -> bool:
    try:
        r = subprocess.run(
            [ffmpeg.FFMPEG, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=320x240:r=30:d=0.2",
             "-frames:v", "3", "-pix_fmt", "yuv420p", "-c:v", encoder, "-f", "null", "-"],
            capture_output=True, timeout=20, creationflags=ffmpeg.CREATE_NO_WINDOW,
        )  # fmt: skip
        return r.returncode == 0
    except (subprocess.TimeoutExpired, OSError):
        return False


def _gpu_names() -> list[str]:
    try:
        if sys.platform == "win32":
            cmd = ["powershell", "-NoProfile", "-Command", "Get-CimInstance Win32_VideoController | ForEach-Object Name"]
        elif sys.platform == "darwin":
            cmd = ["system_profiler", "SPDisplaysDataType"]
        else:
            cmd = ["sh", "-c", "lspci | grep -Ei 'vga|3d|display'"]
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=10, creationflags=ffmpeg.CREATE_NO_WINDOW).stdout
    except (subprocess.TimeoutExpired, OSError):
        return []
    if sys.platform == "darwin":
        return [line.split(":", 1)[1].strip() for line in out.splitlines() if "Chipset Model" in line]
    if sys.platform != "win32":
        return [line.split(": ", 1)[-1].strip() for line in out.splitlines() if line.strip()]
    return [n.strip() for n in out.splitlines() if n.strip() and "virtual" not in n.lower()]


def detect(refresh: bool = False) -> dict:
    """{"gpus": [...], "families": [{id,label,encoders:{codec:enc}}], "available": {codec: [enc,...]}}"""
    global _cache
    with _lock:
        if _cache is not None and not refresh:
            return _cache
        compiled = _compiled_encoders()
        candidates = [e for fam in HW_FAMILIES.values() for e in fam[1].values() if e in compiled]
        with ThreadPoolExecutor(max_workers=8) as pool:
            working = {e for e, ok in zip(candidates, pool.map(_works, candidates)) if ok}

        families = []
        for fid in HW_ORDER:
            label, encs = HW_FAMILIES[fid]
            found = {codec: enc for codec, enc in encs.items() if enc in working}
            if found:
                families.append({"id": fid, "label": label, "encoders": found})

        available: dict[str, list[str]] = {}
        for codec, sw in SOFTWARE.items():
            hw = [f["encoders"][codec] for f in families if codec in f["encoders"]]
            available[codec] = hw + ([sw] if sw in compiled else [])

        _cache = {"gpus": _gpu_names(), "families": families, "available": available, "cpu_threads": os.cpu_count()}
        return _cache


def pick_encoder(codec: str, prefer_hw: bool) -> str:
    if codec not in SOFTWARE:
        raise ValueError(f"Unknown codec {codec}")
    if prefer_hw:
        for enc in detect()["available"].get(codec, []):
            if enc != SOFTWARE[codec]:
                return enc
    return SOFTWARE[codec]


def is_hw(encoder: str) -> bool:
    return encoder not in SOFTWARE.values()


# --------------------------------------------------------------------------- #
# Rate control. `quality` is a perceptual 0-100 slider (higher = better/bigger)
# mapped onto each encoder's native constant-quality scale.
# --------------------------------------------------------------------------- #

# (value at quality=0, value at quality=100) on the encoder's native scale
_QUALITY_SCALE = {
    "libx264": (38, 16), "libx265": (40, 18), "libsvtav1": (55, 20), "libvpx-vp9": (52, 18),
    "h264_nvenc": (40, 17), "hevc_nvenc": (42, 19), "av1_nvenc": (50, 20),
    "h264_amf": (40, 17), "hevc_amf": (42, 19), "av1_amf": (200, 60),
    "h264_qsv": (40, 17), "hevc_qsv": (42, 19), "av1_qsv": (180, 60), "vp9_qsv": (200, 60),
    "h264_videotoolbox": (20, 90), "hevc_videotoolbox": (20, 90),
}


def native_quality(encoder: str, quality: int) -> int:
    lo, hi = _QUALITY_SCALE.get(encoder, (38, 16))
    return round(lo + (hi - lo) * max(0, min(quality, 100)) / 100)


def speed_args(encoder: str) -> list[str]:
    return {
        "libx264": ["-preset", "medium"],
        "libx265": ["-preset", "medium"],
        "libsvtav1": ["-preset", "8"],
        "libvpx-vp9": ["-deadline", "good", "-cpu-used", "2", "-row-mt", "1"],
        "h264_nvenc": ["-preset", "p5", "-tune", "hq"],
        "hevc_nvenc": ["-preset", "p5", "-tune", "hq"],
        "av1_nvenc": ["-preset", "p5", "-tune", "hq"],
        "h264_amf": ["-quality", "quality"],
        "hevc_amf": ["-quality", "quality"],
        "av1_amf": ["-quality", "quality"],
        "h264_qsv": ["-preset", "slow"],
        "hevc_qsv": ["-preset", "slow"],
        "av1_qsv": ["-preset", "slow"],
    }.get(encoder, [])


def quality_args(encoder: str, quality: int) -> list[str]:
    q = str(native_quality(encoder, quality))
    if encoder in ("libx264", "libx265", "libsvtav1"):
        return ["-crf", q]
    if encoder == "libvpx-vp9":
        return ["-crf", q, "-b:v", "0"]
    if encoder.endswith("_nvenc"):
        return ["-rc", "vbr", "-cq", q, "-b:v", "0"]
    if encoder.endswith("_amf"):
        return ["-rc", "cqp", "-qp_i", q, "-qp_p", q] + (["-qp_b", q] if encoder != "av1_amf" else [])
    if encoder.endswith("_qsv"):
        return ["-global_quality", q]
    if encoder.endswith("_videotoolbox"):
        return ["-q:v", q]
    return []


def bitrate_args(encoder: str, kbps: int) -> list[str]:
    """Constrained VBR aimed at an average bitrate (used for target-size encodes)."""
    b, maxrate, buf = f"{kbps}k", f"{int(kbps * 1.5)}k", f"{kbps * 2}k"
    if encoder.endswith("_nvenc"):
        return ["-rc", "vbr", "-multipass", "fullres", "-b:v", b, "-maxrate", maxrate, "-bufsize", buf]
    if encoder.endswith("_amf"):
        return ["-rc", "vbr_peak", "-b:v", b, "-maxrate", maxrate, "-bufsize", buf]
    if encoder == "libsvtav1":
        return ["-b:v", b, "-svtav1-params", "rc=1"]
    return ["-b:v", b, "-maxrate", maxrate, "-bufsize", buf]


def two_pass_capable(encoder: str) -> bool:
    return encoder in ("libx264", "libx265", "libvpx-vp9")
