"""MediaConvDown - local media downloader and file converter (Streamlit + yt-dlp + FFmpeg + Pillow)."""

from __future__ import annotations

import glob
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import ffmpeg
import streamlit as st
import yt_dlp
from PIL import Image

# --------------------------------------------------------------------------- #
# Paths & FFmpeg discovery
# --------------------------------------------------------------------------- #


def downloads_dir() -> Path:
    """Return the user's real Downloads folder (honours OneDrive/redirected folders on Windows)."""
    if sys.platform == "win32":
        try:
            import winreg

            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
            )
            value, _ = winreg.QueryValueEx(key, "{374DE290-123F-4565-9164-E5BDBF0A5B9F}")
            return Path(os.path.expandvars(value))
        except OSError:
            pass
    return Path.home() / "Downloads"


OUTPUT_DIR = downloads_dir() / "Media-Downloads"
CONVERTED_DIR = OUTPUT_DIR / "Converted"


def find_ffmpeg() -> str | None:
    """Locate ffmpeg even if PATH hasn't been refreshed since a winget install."""
    found = shutil.which("ffmpeg")
    if found:
        return found
    local = os.environ.get("LOCALAPPDATA", "")
    candidates = [os.path.join(local, "Microsoft", "WinGet", "Links", "ffmpeg.exe")]
    candidates += glob.glob(os.path.join(local, "Microsoft", "WinGet", "Packages", "*FFmpeg*", "**", "ffmpeg.exe"), recursive=True)
    candidates += [r"C:\ffmpeg\bin\ffmpeg.exe", r"C:\Program Files\ffmpeg\bin\ffmpeg.exe"]
    for c in candidates:
        if os.path.isfile(c):
            os.environ["PATH"] = os.path.dirname(c) + os.pathsep + os.environ.get("PATH", "")
            return c
    return None


FFMPEG = find_ffmpeg()

IMAGE_EXTS = {"png", "jpg", "jpeg", "webp", "bmp", "gif"}
VIDEO_EXTS = {"mp4", "mov", "mkv", "webm", "avi"}
AUDIO_EXTS = {"mp3", "wav", "m4a", "flac", "ogg", "aac"}

IMAGE_TARGETS = ["PNG", "JPG", "WEBP", "BMP", "GIF"]
VIDEO_TARGETS = ["MP4", "MOV", "MKV", "MP3", "WAV"]
AUDIO_TARGETS = ["MP3", "WAV", "FLAC", "M4A"]

# --------------------------------------------------------------------------- #
# Page setup & styling
# --------------------------------------------------------------------------- #

st.set_page_config(page_title="MediaConvDown", page_icon="🎬", layout="centered")

st.markdown(
    """
    <style>
      .block-container { padding-top: 2.2rem; max-width: 860px; }
      h1 { font-weight: 800; letter-spacing: -0.02em; }
      .subtitle { color: #9aa4b2; margin-top: -0.8rem; margin-bottom: 1.2rem; }
      .stTabs [data-baseweb="tab-list"] { gap: 0.5rem; }
      .stTabs [data-baseweb="tab"] {
          background: #161b26; border-radius: 10px 10px 0 0; padding: 0.6rem 1.2rem;
      }
      .stTabs [aria-selected="true"] { background: #1f2635; }
      div[data-testid="stForm"], .card {
          background: #131823; border: 1px solid #252d3d; border-radius: 14px; padding: 1.2rem;
      }
      .pill {
          display: inline-block; padding: 0.15rem 0.6rem; border-radius: 999px;
          background: #1f2635; color: #c9d1dd; font-size: 0.8rem; margin-right: 0.35rem;
      }
      .stButton button, .stDownloadButton button, .stFormSubmitButton button { border-radius: 10px; font-weight: 600; }
    </style>
    """,
    unsafe_allow_html=True,
)

st.title("🎬 MediaConvDown")
st.markdown('<p class="subtitle">Download media from the web and convert files — 100% local.</p>', unsafe_allow_html=True)

with st.sidebar:
    st.header("Status")
    if FFMPEG:
        st.success("FFmpeg found", icon="✅")
        st.caption(FFMPEG)
    else:
        st.error("FFmpeg not found. Run `winget install --id Gyan.FFmpeg -e` and restart.", icon="⚠️")
    st.caption(f"yt-dlp {yt_dlp.version.__version__}")
    st.divider()
    st.subheader("Output folder")
    st.code(str(OUTPUT_DIR), language=None)
    if st.button("📂 Open folder", use_container_width=True):
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(OUTPUT_DIR)  # noqa: S606 - local desktop app
        else:
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(OUTPUT_DIR)])


def human_size(n: float | None) -> str:
    if not n:
        return "?"
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


tab_dl, tab_conv = st.tabs(["⬇️  Media Downloader", "🔄  File Converter"])

# --------------------------------------------------------------------------- #
# Downloader
# --------------------------------------------------------------------------- #

QUALITY_OPTIONS = {"Best available": None, "2160p (4K)": 2160, "1440p": 1440, "1080p": 1080, "720p": 720, "480p": 480, "360p": 360}
AUDIO_BITRATES = ["320", "256", "192", "128"]


def build_ydl_opts(fmt: str, quality: int | None, bitrate: str, playlist: bool) -> dict:
    opts: dict = {
        "outtmpl": str(OUTPUT_DIR / "%(title).150B [%(id)s].%(ext)s"),
        "windowsfilenames": True,
        "noplaylist": not playlist,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "ffmpeg_location": FFMPEG,
    }
    if fmt == "MP4":
        opts["format"] = "bv*+ba/b"
        # Prefer the chosen resolution cap, then H.264/AAC for maximum player compatibility.
        sort = ["vcodec:h264", "ext:mp4:m4a"]
        if quality:
            sort.insert(0, f"res:{quality}")
        opts["format_sort"] = sort
        opts["merge_output_format"] = "mp4"
    else:
        codec = fmt.lower()
        opts["format"] = "ba/b"
        opts["postprocessors"] = [
            {"key": "FFmpegExtractAudio", "preferredcodec": codec, "preferredquality": bitrate},
            {"key": "FFmpegMetadata"},
        ]
    return opts


with tab_dl:
    with st.form("download_form"):
        url = st.text_input("Media URL", placeholder="https://www.youtube.com/watch?v=…  ·  TikTok · Instagram · X · and 1000+ sites")
        c1, c2 = st.columns(2)
        fmt = c1.selectbox("Format", ["MP4", "MP3", "WAV"])
        quality_label = c2.selectbox("Video quality (MP4)", list(QUALITY_OPTIONS), index=3)
        c3, c4 = st.columns(2)
        bitrate = c3.selectbox("Audio bitrate kbps (MP3)", AUDIO_BITRATES, index=2)
        c4.markdown("<div style='height:1.9rem'></div>", unsafe_allow_html=True)
        playlist = c4.checkbox("Download whole playlist", value=False)
        submitted = st.form_submit_button("⬇️  Download", type="primary", use_container_width=True)

    if submitted:
        if not url.strip():
            st.warning("Please paste a URL first.", icon="✏️")
        elif not FFMPEG:
            st.error("FFmpeg is required for merging/converting downloads.", icon="⚠️")
        else:
            OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
            status = st.status("Starting download…", expanded=True)
            bar = status.progress(0.0)
            line = status.empty()
            finished_files: list[str] = []

            def progress_hook(d: dict) -> None:
                name = Path(d.get("filename", "")).name
                if d["status"] == "downloading":
                    total = d.get("total_bytes") or d.get("total_bytes_estimate")
                    done = d.get("downloaded_bytes", 0)
                    if total:
                        bar.progress(min(done / total, 1.0))
                    speed = d.get("speed")
                    eta = d.get("eta")
                    line.markdown(
                        f"**{name}**  \n"
                        f"<span class='pill'>{human_size(done)} / {human_size(total)}</span>"
                        f"<span class='pill'>{human_size(speed)}/s</span>"
                        f"<span class='pill'>ETA {eta if eta is not None else '?'}s</span>",
                        unsafe_allow_html=True,
                    )
                elif d["status"] == "finished":
                    bar.progress(1.0)
                    line.markdown(f"**{name}** downloaded — processing…")

            def pp_hook(d: dict) -> None:
                if d["status"] == "started":
                    status.update(label=f"Post-processing ({d.get('postprocessor', '')})…")

            opts = build_ydl_opts(fmt, QUALITY_OPTIONS[quality_label], bitrate, playlist)
            opts["progress_hooks"] = [progress_hook]
            opts["postprocessor_hooks"] = [pp_hook]
            opts["post_hooks"] = [finished_files.append]

            try:
                status.update(label="Fetching media info…")
                with yt_dlp.YoutubeDL(opts) as ydl:
                    info = ydl.extract_info(url.strip(), download=True)
                status.update(label=f"Done — {len(finished_files)} file(s) saved", state="complete", expanded=False)
                st.toast("Download complete!", icon="✅")
                with st.container(border=True):
                    thumb = info.get("thumbnail") if info else None
                    cols = st.columns([1, 2]) if thumb else [st.container()]
                    if thumb:
                        cols[0].image(thumb, use_container_width=True)
                    target = cols[-1]
                    target.markdown(f"#### {info.get('title', 'Download')}")
                    if info.get("uploader"):
                        target.caption(info["uploader"])
                    for f in finished_files:
                        p = Path(f)
                        size = human_size(p.stat().st_size) if p.exists() else "?"
                        target.success(f"{p.name}  ·  {size}", icon="💾")
            except yt_dlp.utils.DownloadError as e:
                status.update(label="Download failed", state="error")
                st.error(f"Download failed: {str(e).replace('ERROR: ', '')}", icon="❌")
            except Exception as e:  # noqa: BLE001 - surface any failure to the UI
                status.update(label="Download failed", state="error")
                st.error(f"Unexpected error: {e}", icon="❌")

# --------------------------------------------------------------------------- #
# Converter
# --------------------------------------------------------------------------- #


def kind_of(ext: str) -> str | None:
    if ext in IMAGE_EXTS:
        return "image"
    if ext in VIDEO_EXTS:
        return "video"
    if ext in AUDIO_EXTS:
        return "audio"
    return None


def unique_path(folder: Path, stem: str, ext: str) -> Path:
    p = folder / f"{stem}.{ext}"
    i = 1
    while p.exists():
        p = folder / f"{stem} ({i}).{ext}"
        i += 1
    return p


def convert_image(src: Path, dst: Path, target: str, quality: int) -> None:
    with Image.open(src) as im:
        if target in ("JPG", "BMP"):
            # No alpha support: flatten transparency onto white.
            if im.mode in ("RGBA", "LA", "P"):
                im = im.convert("RGBA")
                bg = Image.new("RGB", im.size, (255, 255, 255))
                bg.paste(im, mask=im.getchannel("A"))
                im = bg
            else:
                im = im.convert("RGB")
        save_kwargs: dict = {}
        if target == "JPG":
            save_kwargs = {"quality": quality, "optimize": True}
        elif target == "WEBP":
            save_kwargs = {"quality": quality, "method": 6}
        elif target == "PNG":
            save_kwargs = {"optimize": True}
        im.save(dst, format="JPEG" if target == "JPG" else target, **save_kwargs)


def ffmpeg_output_args(target: str, crf: int, bitrate: str) -> dict:
    if target in ("MP4", "MOV", "MKV"):
        args = {"vcodec": "libx264", "crf": crf, "preset": "medium", "pix_fmt": "yuv420p", "acodec": "aac", "audio_bitrate": "192k"}
        if target in ("MP4", "MOV"):
            args["movflags"] = "+faststart"
        return args
    if target == "MP3":
        return {"vn": None, "acodec": "libmp3lame", "audio_bitrate": f"{bitrate}k"}
    if target == "WAV":
        return {"vn": None, "acodec": "pcm_s16le"}
    if target == "FLAC":
        return {"vn": None, "acodec": "flac"}
    if target == "M4A":
        return {"vn": None, "acodec": "aac", "audio_bitrate": f"{bitrate}k"}
    raise ValueError(target)


def convert_media(src: Path, dst: Path, target: str, crf: int, bitrate: str, on_progress) -> None:
    """Run ffmpeg with machine-readable progress on stdout, reporting a 0..1 fraction."""
    try:
        duration = float(ffmpeg.probe(str(src))["format"].get("duration", 0))
    except (ffmpeg.Error, KeyError, ValueError):
        duration = 0.0

    stream = ffmpeg.input(str(src)).output(str(dst), **ffmpeg_output_args(target, crf, bitrate))
    stream = stream.global_args("-progress", "pipe:1", "-nostats", "-hide_banner", "-loglevel", "error")
    cmd = stream.overwrite_output().compile(cmd=FFMPEG or "ffmpeg")

    with tempfile.TemporaryFile() as err:
        creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err, text=True, creationflags=creationflags)
        assert proc.stdout is not None
        for raw in proc.stdout:
            key, _, val = raw.strip().partition("=")
            if key == "out_time_us" and duration and val.isdigit():
                on_progress(min(int(val) / 1e6 / duration, 1.0))
        proc.wait()
        if proc.returncode != 0:
            err.seek(0)
            msg = err.read().decode(errors="replace").strip().splitlines()
            raise RuntimeError(msg[-1] if msg else f"ffmpeg exited with code {proc.returncode}")
    on_progress(1.0)


with tab_conv:
    uploads = st.file_uploader(
        "Drag & drop files here",
        type=sorted(IMAGE_EXTS | VIDEO_EXTS | AUDIO_EXTS),
        accept_multiple_files=True,
        help="Images: PNG, JPG, WEBP, BMP, GIF · Video: MP4, MOV, MKV, WEBM, AVI · Audio: MP3, WAV, M4A, FLAC, OGG, AAC",
    )

    if uploads:
        kinds = {kind_of(Path(u.name).suffix.lstrip(".").lower()) for u in uploads}

        st.markdown("##### Target formats")
        cols = st.columns(len(kinds))
        targets: dict[str, str] = {}
        for col, k in zip(cols, sorted(kinds)):
            opts_for_kind = {"image": IMAGE_TARGETS, "video": VIDEO_TARGETS, "audio": AUDIO_TARGETS}[k]
            targets[k] = col.selectbox(f"{k.title()} files →", opts_for_kind, key=f"target_{k}")

        with st.expander("⚙️ Quality settings"):
            img_quality = st.slider("Image quality (JPG/WEBP)", 50, 100, 90)
            crf = st.slider("Video quality — CRF (lower = better, bigger)", 16, 32, 23)
            conv_bitrate = st.selectbox("Audio bitrate kbps (MP3/M4A)", AUDIO_BITRATES, index=2, key="conv_bitrate")

        st.markdown("##### Queue")
        for u in uploads:
            ext = Path(u.name).suffix.lstrip(".").lower()
            k = kind_of(ext)
            st.markdown(
                f"<span class='pill'>{k}</span> **{u.name}** <span class='pill'>{human_size(u.size)}</span>"
                f"→ <span class='pill'>{targets[k]}</span>",
                unsafe_allow_html=True,
            )

        if st.button("🔄  Convert all", type="primary", use_container_width=True):
            CONVERTED_DIR.mkdir(parents=True, exist_ok=True)
            results: list[tuple[str, Path | None, str]] = []
            overall = st.progress(0.0, text="Starting…")

            for idx, u in enumerate(uploads):
                ext = Path(u.name).suffix.lstrip(".").lower()
                k = kind_of(ext)
                target = targets[k]
                out_ext = "jpg" if target == "JPG" else target.lower()
                dst = unique_path(CONVERTED_DIR, Path(u.name).stem, out_ext)

                def report(frac: float, idx=idx, name=u.name) -> None:
                    overall.progress((idx + frac) / len(uploads), text=f"Converting {name} ({idx + 1}/{len(uploads)}) — {frac:.0%}")

                report(0.0)
                started = time.time()
                with tempfile.TemporaryDirectory() as tmp:
                    src = Path(tmp) / f"input.{ext}"
                    src.write_bytes(u.getbuffer())
                    try:
                        if ext == out_ext or (ext == "jpeg" and out_ext == "jpg"):
                            raise ValueError(f"File is already {target}")
                        if k == "image":
                            convert_image(src, dst, target, img_quality)
                        else:
                            if not FFMPEG:
                                raise RuntimeError("FFmpeg not found")
                            convert_media(src, dst, target, crf, conv_bitrate, report)
                        results.append((u.name, dst, f"{time.time() - started:.1f}s"))
                    except Exception as e:  # noqa: BLE001 - report per-file failure
                        if dst.exists():
                            dst.unlink()
                        results.append((u.name, None, str(e)))
                report(1.0)

            ok = [r for r in results if r[1]]
            failed = [r for r in results if not r[1]]
            overall.progress(1.0, text=f"Finished — {len(ok)} succeeded, {len(failed)} failed")
            if ok:
                st.toast(f"Converted {len(ok)} file(s)", icon="✅")
            if failed:
                st.toast(f"{len(failed)} conversion(s) failed", icon="❌")

            for name, dst, detail in results:
                with st.container(border=True):
                    if dst:
                        c1, c2 = st.columns([3, 1])
                        c1.success(f"**{name}** → {dst.name}  ·  {human_size(dst.stat().st_size)}  ·  {detail}", icon="✅")
                        c2.download_button("Save", dst.read_bytes(), file_name=dst.name, key=f"dl_{dst}", use_container_width=True)
                    else:
                        st.error(f"**{name}** failed: {detail}", icon="❌")
            if ok:
                st.caption(f"Converted files saved to `{CONVERTED_DIR}`")
    else:
        st.info("Drop images, videos or audio files above to get started.", icon="📁")
