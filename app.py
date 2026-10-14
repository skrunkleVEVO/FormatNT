"""MediaConvDown - local media downloader and file converter (Streamlit + yt-dlp + FFmpeg + Pillow)."""

from __future__ import annotations

import glob
import hashlib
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

IMAGE_EXTS = {"png", "jpg", "jpeg", "webp", "bmp", "gif", "tif", "tiff", "ico"}
VIDEO_EXTS = {"mp4", "mov", "mkv", "webm", "avi"}
AUDIO_EXTS = {"mp3", "wav", "aac", "flac", "m4a", "ogg", "opus"}

IMAGE_TARGETS = ["PNG", "JPG", "JPEG", "WEBP", "BMP", "TIFF", "ICO", "GIF"]
VIDEO_TARGETS = ["MP4", "MKV", "MOV", "AVI", "WEBP (animated)", "GIF", "MP3 (audio only)", "WAV (audio only)"]
AUDIO_TARGETS = ["MP3", "WAV", "AAC", "FLAC", "M4A", "OGG"]

QUALITY_OPTIONS = {"Best available": None, "2160p (4K)": 2160, "1440p": 1440, "1080p": 1080, "720p": 720, "480p": 480, "360p": 360}
AUDIO_BITRATES = ["320", "256", "192", "128"]

# --------------------------------------------------------------------------- #
# Page setup & styling
# --------------------------------------------------------------------------- #

APP_ICON = Path(__file__).parent / "assets" / "icon.png"
st.set_page_config(page_title="MediaConvDown", page_icon=str(APP_ICON) if APP_ICON.exists() else "🎬", layout="wide")

st.markdown(
    """
    <style>
      .block-container { padding: 2rem 3rem 3rem; }
      h1 { font-weight: 800; letter-spacing: -0.03em; margin-bottom: 0; }
      h4, h5 { letter-spacing: -0.01em; }
      .subtitle { color: #8b95a7; margin: 0.2rem 0 1.4rem; font-size: 1.05rem; }

      /* Tabs */
      .stTabs [data-baseweb="tab-list"] { gap: 0.5rem; border-bottom: 1px solid #222a38; }
      .stTabs [data-baseweb="tab"] {
          background: transparent; border-radius: 10px 10px 0 0; padding: 0.75rem 1.4rem;
          font-size: 1.02rem; font-weight: 600; color: #8b95a7;
      }
      .stTabs [aria-selected="true"] { background: #161b26; color: #e6edf3; }

      /* Cards */
      div[data-testid="stVerticalBlockBorderWrapper"] {
          background: #11161f; border-color: #222a38 !important; border-radius: 16px;
      }

      /* Bigger, sleeker buttons */
      .stButton button, .stDownloadButton button {
          min-height: 3rem; padding: 0.6rem 1.4rem; border-radius: 12px;
          font-size: 1.02rem; font-weight: 650; border: 1px solid #2a3344;
          transition: transform .08s ease, box-shadow .2s ease, filter .2s ease;
      }
      .stButton button:hover, .stDownloadButton button:hover { transform: translateY(-1px); filter: brightness(1.08); }
      .stButton button[kind="primary"] {
          background: linear-gradient(135deg, #7c5cff 0%, #4f8cff 100%); border: none;
          box-shadow: 0 6px 22px rgba(124, 92, 255, .28);
      }
      .stButton button[kind="primary"]:disabled { background: #252d3d; box-shadow: none; }

      /* Inputs */
      .stTextInput input { min-height: 3rem; font-size: 1.02rem; border-radius: 12px; }
      div[data-baseweb="select"] > div { border-radius: 10px; }

      /* Animated striped progress bars */
      @keyframes mcd-stripes { from { background-position: 1.25rem 0; } to { background-position: 0 0; } }
      [data-testid="stProgress"] [role="progressbar"] > div > div {
          height: 0.7rem; border-radius: 999px; background: #1c2230;
      }
      [data-testid="stProgress"] [role="progressbar"] > div > div > div {
          border-radius: 999px;
          background-color: #6d6cff;
          background-image: linear-gradient(45deg, rgba(255,255,255,.18) 25%, transparent 25%,
              transparent 50%, rgba(255,255,255,.18) 50%, rgba(255,255,255,.18) 75%, transparent 75%, transparent);
          background-size: 1.25rem 1.25rem;
          animation: mcd-stripes .8s linear infinite;
          transition: width .25s ease;
      }

      .pill {
          display: inline-block; padding: 0.15rem 0.65rem; border-radius: 999px;
          background: #1c2230; color: #c9d1dd; font-size: 0.8rem; margin: 0 0.35rem 0.2rem 0;
      }
      .muted { color: #8b95a7; font-size: 0.9rem; }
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
    if st.button("📂 Open folder", width="stretch"):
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


def human_duration(sec: float | None) -> str:
    if not sec:
        return "–"
    sec = int(sec)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


tab_dl, tab_conv = st.tabs(["⬇️  Media Downloader", "🔄  File Converter"])

# --------------------------------------------------------------------------- #
# Downloader
# --------------------------------------------------------------------------- #


@st.cache_data(ttl=900, show_spinner=False)
def fetch_metadata(url: str) -> dict:
    """Fetch metadata without downloading. Playlists are listed flat (like --flat-playlist)."""
    opts = {"quiet": True, "no_warnings": True, "skip_download": True, "extract_flat": "in_playlist", "noplaylist": False}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)

    if info.get("_type") in ("playlist", "multi_video") or "entries" in info:
        entries = []
        for e in info.get("entries") or []:
            if not e:
                continue
            thumbs = e.get("thumbnails") or []
            entries.append(
                {
                    "id": e.get("id"),
                    "title": e.get("title") or e.get("id") or "Untitled",
                    "url": e.get("url") or e.get("webpage_url"),
                    "ie_key": e.get("ie_key"),
                    "duration": e.get("duration"),
                    "thumbnail": thumbs[-1]["url"] if thumbs else e.get("thumbnail"),
                }
            )
        thumbs = info.get("thumbnails") or []
        return {
            "type": "playlist",
            "title": info.get("title") or "Playlist",
            "uploader": info.get("uploader") or info.get("channel"),
            "thumbnail": (thumbs[-1]["url"] if thumbs else None) or next((e["thumbnail"] for e in entries if e["thumbnail"]), None),
            "entries": [e for e in entries if e["url"]],
        }

    formats = []
    heights: set[int] = set()
    for f in info.get("formats") or []:
        vcodec, acodec = f.get("vcodec") or "none", f.get("acodec") or "none"
        if vcodec == "none" and acodec == "none":
            continue  # storyboards etc.
        if vcodec != "none" and f.get("height"):
            heights.add(int(f["height"]))
        formats.append(
            {
                "ID": f.get("format_id"),
                "Ext": f.get("ext"),
                "Resolution": f.get("resolution") or ("audio only" if vcodec == "none" else "?"),
                "FPS": f.get("fps"),
                "Video codec": None if vcodec == "none" else vcodec,
                "Audio codec": None if acodec == "none" else acodec,
                "Size": human_size(f.get("filesize") or f.get("filesize_approx")),
                "Bitrate (kbps)": round(f["tbr"]) if f.get("tbr") else None,
            }
        )
    return {
        "type": "video",
        "title": info.get("title") or "Untitled",
        "uploader": info.get("uploader") or info.get("channel"),
        "thumbnail": info.get("thumbnail"),
        "duration": info.get("duration"),
        "url": info.get("webpage_url") or url,
        "extractor": info.get("extractor_key"),
        "heights": sorted(heights, reverse=True),
        "formats": formats,
    }


def build_ydl_opts(fmt: str, quality: int | None, bitrate: str, out_dir: Path) -> dict:
    opts: dict = {
        "outtmpl": str(out_dir / "%(title).150B [%(id)s].%(ext)s"),
        "windowsfilenames": True,
        "noplaylist": True,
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
        opts["format"] = "ba/b"
        opts["postprocessors"] = [
            {"key": "FFmpegExtractAudio", "preferredcodec": fmt.lower(), "preferredquality": bitrate},
            {"key": "FFmpegMetadata"},
        ]
    return opts


def run_downloads(items: list[dict], opts: dict) -> list[tuple[str, str | None, str]]:
    """Download items sequentially with an overall bar and a live per-item bar.

    Returns (title, filepath or None, detail) per item.
    """
    total = len(items)
    status = st.status(f"Downloading {total} item(s)…", expanded=True)
    overall = status.progress(0.0, text=f"Overall: 0/{total}") if total > 1 else None
    item_bar = status.progress(0.0, text="Preparing…")
    line = status.empty()
    results: list[tuple[str, str | None, str]] = []

    for idx, item in enumerate(items):
        title = item["title"]
        prefix = f"[{idx + 1}/{total}] " if total > 1 else ""
        finished: list[str] = []

        def progress_hook(d: dict, prefix=prefix, title=title) -> None:
            if d["status"] == "downloading":
                total_b = d.get("total_bytes") or d.get("total_bytes_estimate")
                done = d.get("downloaded_bytes", 0)
                frac = min(done / total_b, 1.0) if total_b else 0.0
                item_bar.progress(frac, text=f"{prefix}{title} — {frac:.0%}")
                eta = d.get("eta")
                line.markdown(
                    f"<span class='pill'>{human_size(done)} / {human_size(total_b)}</span>"
                    f"<span class='pill'>⚡ {human_size(d.get('speed'))}/s</span>"
                    f"<span class='pill'>⏱ ETA {human_duration(eta) if eta else '?'}</span>",
                    unsafe_allow_html=True,
                )
            elif d["status"] == "finished":
                item_bar.progress(1.0, text=f"{prefix}{title} — downloaded, processing…")

        def pp_hook(d: dict, prefix=prefix, title=title) -> None:
            if d["status"] == "started":
                item_bar.progress(1.0, text=f"{prefix}{title} — {d.get('postprocessor', 'post-processing')}…")

        item_opts = dict(opts, progress_hooks=[progress_hook], postprocessor_hooks=[pp_hook], post_hooks=[finished.append])
        status.update(label=f"{prefix}Downloading: {title}")
        item_bar.progress(0.0, text=f"{prefix}{title} — starting…")
        try:
            with yt_dlp.YoutubeDL(item_opts) as ydl:
                ydl.extract_info(item["url"], download=True, ie_key=item.get("ie_key"))
            for f in finished:
                p = Path(f)
                results.append((title, f, human_size(p.stat().st_size) if p.exists() else "?"))
            if not finished:
                results.append((title, None, "No file produced"))
        except yt_dlp.utils.DownloadError as e:
            results.append((title, None, str(e).replace("ERROR: ", "")))
        except Exception as e:  # noqa: BLE001 - surface any failure to the UI
            results.append((title, None, str(e)))
        if overall:
            overall.progress((idx + 1) / total, text=f"Overall: {idx + 1}/{total}")

    ok = sum(1 for r in results if r[1])
    failed = len(results) - ok
    line.empty()
    status.update(
        label=f"Finished — {ok} saved" + (f", {failed} failed" if failed else ""),
        state="complete" if not failed else ("error" if not ok else "complete"),
        expanded=False,
    )
    if ok:
        st.toast(f"Downloaded {ok} file(s)", icon="✅")
    if failed:
        st.toast(f"{failed} download(s) failed", icon="❌")
    return results


def show_results(results: list[tuple[str, str | None, str]]) -> None:
    for title, path, detail in results:
        if path:
            st.success(f"**{Path(path).name}**  ·  {detail}", icon="💾")
        else:
            st.error(f"**{title}** failed: {detail}", icon="❌")


def set_all(keys: list[str], value: bool) -> None:
    for k in keys:
        st.session_state[k] = value


with tab_dl:
    # A plain text_input (no form): Enter/blur only fetches metadata — downloads need an explicit button.
    url = st.text_input(
        "Media URL",
        placeholder="Paste a link from YouTube, TikTok, Instagram, X and 1000+ other sites — metadata loads automatically",
        key="dl_url",
    ).strip()

    if not url:
        st.info("Paste a video or playlist URL above. Details, available formats and playlist items will load automatically.", icon="🔗")
    else:
        meta = None
        try:
            with st.spinner("Fetching media info…"):
                meta = fetch_metadata(url)
        except yt_dlp.utils.DownloadError as e:
            st.error(f"Couldn't read that URL: {str(e).replace('ERROR: ', '')}", icon="❌")
        except Exception as e:  # noqa: BLE001
            st.error(f"Unexpected error while fetching info: {e}", icon="❌")

        if meta:
            left, right = st.columns([3, 2], gap="large")

            # ---- Preview -------------------------------------------------- #
            with left:
                with st.container(border=True):
                    pc1, pc2 = st.columns([2, 3]) if meta.get("thumbnail") else (None, st.container())
                    if pc1 is not None:
                        pc1.image(meta["thumbnail"], width="stretch")
                    with pc2:
                        st.markdown(f"#### {meta['title']}")
                        pills = []
                        if meta.get("uploader"):
                            pills.append(f"👤 {meta['uploader']}")
                        if meta["type"] == "playlist":
                            pills.append(f"📃 Playlist · {len(meta['entries'])} items")
                        else:
                            pills.append(f"⏱ {human_duration(meta.get('duration'))}")
                            if meta.get("extractor"):
                                pills.append(f"🌐 {meta['extractor']}")
                            if meta.get("heights"):
                                pills.append(f"🎞 up to {meta['heights'][0]}p")
                        st.markdown("".join(f"<span class='pill'>{p}</span>" for p in pills), unsafe_allow_html=True)

                if meta["type"] == "video" and meta["formats"]:
                    with st.expander(f"📋 Available formats ({len(meta['formats'])})"):
                        st.dataframe(meta["formats"], width="stretch", hide_index=True)

                # ---- Playlist picker -------------------------------------- #
                selected: list[dict] = []
                if meta["type"] == "playlist":
                    prefix = "pl_" + hashlib.md5(url.encode()).hexdigest()[:10] + "_"
                    keys = [f"{prefix}{i}" for i in range(len(meta["entries"]))]
                    for k in keys:
                        st.session_state.setdefault(k, True)

                    with st.container(border=True):
                        h1, h2, h3 = st.columns([3, 1, 1])
                        h1.markdown("##### Playlist items")
                        h2.button("☑ Select all", key=prefix + "all", on_click=set_all, args=(keys, True), width="stretch")
                        h3.button("☐ Deselect all", key=prefix + "none", on_click=set_all, args=(keys, False), width="stretch")
                        with st.container(height=420, border=False):
                            for i, (k, e) in enumerate(zip(keys, meta["entries"])):
                                st.checkbox(f"{i + 1}. {e['title']}  ·  {human_duration(e['duration'])}", key=k)
                    selected = [e for k, e in zip(keys, meta["entries"]) if st.session_state[k]]

            # ---- Download options ----------------------------------------- #
            with right:
                with st.container(border=True):
                    st.markdown("##### Download options")
                    fmt = st.segmented_control("Format", ["MP4", "MP3", "WAV"], default="MP4", key="dl_fmt") or "MP4"
                    quality = None
                    bitrate = "192"
                    if fmt == "MP4":
                        if meta["type"] == "video" and meta.get("heights"):
                            q_opts = {"Best available": None} | {f"{h}p": h for h in meta["heights"]}
                        else:
                            q_opts = QUALITY_OPTIONS
                        q_label = st.selectbox("Video quality", list(q_opts), key="dl_quality")
                        quality = q_opts[q_label]
                    elif fmt == "MP3":
                        bitrate = st.selectbox("Audio bitrate (kbps)", AUDIO_BITRATES, index=2, key="dl_bitrate")
                    else:
                        st.caption("WAV is lossless 16-bit PCM — files are large.")

                    if meta["type"] == "playlist":
                        n = len(selected)
                        st.markdown(f"<p class='muted'>{n} of {len(meta['entries'])} items selected</p>", unsafe_allow_html=True)
                        start = st.button(
                            f"⬇️  Start Download ({n})", type="primary", width="stretch", disabled=n == 0 or not FFMPEG
                        )
                    else:
                        start = st.button("⬇️  Start Download", type="primary", width="stretch", disabled=not FFMPEG)
                    if not FFMPEG:
                        st.caption("FFmpeg is required for downloads.")

            if start:
                if meta["type"] == "playlist":
                    out_dir = OUTPUT_DIR / yt_dlp.utils.sanitize_filename(meta["title"])[:120]
                    items = selected
                else:
                    out_dir = OUTPUT_DIR
                    items = [{"title": meta["title"], "url": meta["url"]}]
                out_dir.mkdir(parents=True, exist_ok=True)
                results = run_downloads(items, build_ydl_opts(fmt, quality, bitrate, out_dir))
                show_results(results)
                st.caption(f"Saved to `{out_dir}`")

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


def target_ext(target: str) -> str:
    """'WEBP (animated)' -> 'webp', 'MP3 (audio only)' -> 'mp3', 'JPEG' -> 'jpeg'."""
    return target.split()[0].lower()


def unique_path(folder: Path, stem: str, ext: str) -> Path:
    p = folder / f"{stem}.{ext}"
    i = 1
    while p.exists():
        p = folder / f"{stem} ({i}).{ext}"
        i += 1
    return p


def convert_image(src: Path, dst: Path, target: str, quality: int) -> None:
    with Image.open(src) as im:
        im.load()
        if target in ("JPG", "JPEG", "BMP"):
            # No alpha support: flatten transparency onto white.
            if im.mode in ("RGBA", "LA", "P", "PA"):
                im = im.convert("RGBA")
                bg = Image.new("RGB", im.size, (255, 255, 255))
                bg.paste(im, mask=im.getchannel("A"))
                im = bg
            elif im.mode != "RGB":
                im = im.convert("RGB")
        elif im.mode not in ("RGB", "RGBA", "L", "LA"):
            im = im.convert("RGBA")

        save_kwargs: dict = {}
        pil_format = {"JPG": "JPEG", "TIFF": "TIFF"}.get(target, target)
        if target in ("JPG", "JPEG"):
            save_kwargs = {"quality": quality, "optimize": True}
        elif target == "WEBP":
            save_kwargs = {"quality": quality, "method": 6}
        elif target == "PNG":
            save_kwargs = {"optimize": True}
        elif target == "TIFF":
            save_kwargs = {"compression": "tiff_lzw"}
        elif target == "ICO":
            # Icons must be square: centre the image on a transparent square canvas.
            side = max(im.size)
            canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
            canvas.paste(im.convert("RGBA"), ((side - im.width) // 2, (side - im.height) // 2))
            im = canvas
            side = min(side, 256)
            save_kwargs = {"sizes": [(s, s) for s in (16, 24, 32, 48, 64, 128, 256) if s <= side] or [(side, side)]}
        im.save(dst, format=pil_format, **save_kwargs)


def build_ffmpeg_stream(src: Path, dst: Path, target: str, s: dict):
    """Build an ffmpeg-python output node for the given target and settings."""
    inp = ffmpeg.input(str(src))
    base = target.split()[0]
    if base in ("GIF", "WEBP"):
        v = inp.video.filter("fps", s["anim_fps"]).filter("scale", s["anim_width"], -2, flags="lanczos")
        if base == "GIF":
            split = v.split()
            palette = split[1].filter("palettegen", stats_mode="diff")
            v = ffmpeg.filter([split[0], palette], "paletteuse", dither="sierra2_4a")
            return ffmpeg.output(v, str(dst), loop=0)
        return ffmpeg.output(v, str(dst), vcodec="libwebp_anim", loop=0, quality=s["img_quality"], compression_level=4, an=None)

    args: dict
    if base in ("MP4", "MOV", "MKV"):
        args = {"vcodec": "libx264", "crf": s["crf"], "preset": "medium", "pix_fmt": "yuv420p", "acodec": "aac", "audio_bitrate": "192k"}
        if base in ("MP4", "MOV"):
            args["movflags"] = "+faststart"
    elif base == "AVI":
        # MPEG-4 Part 2 + MP3 is the most widely playable AVI combination.
        args = {"vcodec": "mpeg4", "qscale:v": 3, "acodec": "libmp3lame", "audio_bitrate": "192k"}
    elif base == "MP3":
        args = {"vn": None, "acodec": "libmp3lame", "audio_bitrate": f"{s['bitrate']}k"}
    elif base == "WAV":
        args = {"vn": None, "acodec": "pcm_s16le"}
    elif base == "FLAC":
        args = {"vn": None, "acodec": "flac"}
    elif base in ("M4A", "AAC"):
        args = {"vn": None, "acodec": "aac", "audio_bitrate": f"{s['bitrate']}k"}
    elif base == "OGG":
        args = {"vn": None, "acodec": "libvorbis", "audio_bitrate": f"{s['bitrate']}k"}
    else:
        raise ValueError(f"Unsupported target {target}")
    return inp.output(str(dst), **args)


def convert_media(src: Path, dst: Path, target: str, settings: dict, on_progress) -> None:
    """Run ffmpeg with machine-readable progress on stdout, reporting a 0..1 fraction."""
    try:
        duration = float(ffmpeg.probe(str(src))["format"].get("duration", 0))
    except (ffmpeg.Error, KeyError, ValueError):
        duration = 0.0

    stream = build_ffmpeg_stream(src, dst, target, settings)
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
        help="Images: PNG, JPG, JPEG, WEBP, BMP, TIFF, ICO, GIF · Video: MP4, MOV, MKV, WEBM, AVI · "
        "Audio: MP3, WAV, AAC, FLAC, M4A, OGG, OPUS",
    )

    if not uploads:
        st.info("Drop images, videos or audio files above to get started.", icon="📁")
    else:
        kinds = sorted({kind_of(Path(u.name).suffix.lstrip(".").lower()) for u in uploads})
        left, right = st.columns([3, 2], gap="large")

        with right:
            with st.container(border=True):
                st.markdown("##### Target formats")
                targets: dict[str, str] = {}
                for k in kinds:
                    opts_for_kind = {"image": IMAGE_TARGETS, "video": VIDEO_TARGETS, "audio": AUDIO_TARGETS}[k]
                    targets[k] = st.selectbox(f"{k.title()} files →", opts_for_kind, key=f"target_{k}")

                with st.expander("⚙️ Quality settings"):
                    settings = {
                        "img_quality": st.slider("Image / animated WEBP quality", 50, 100, 90),
                        "crf": st.slider("Video quality — CRF (lower = better, bigger)", 16, 32, 23),
                        "bitrate": st.selectbox("Audio bitrate kbps (MP3/AAC/M4A/OGG)", AUDIO_BITRATES, index=2, key="conv_bitrate"),
                        "anim_fps": st.slider("GIF / animated WEBP frame rate", 5, 30, 12),
                        "anim_width": st.select_slider("GIF / animated WEBP width (px)", [240, 320, 480, 640, 800, 1080], value=480),
                    }
                convert = st.button("🔄  Convert all", type="primary", width="stretch")

        with left:
            with st.container(border=True):
                st.markdown(f"##### Queue · {len(uploads)} file(s)")
                for u in uploads:
                    k = kind_of(Path(u.name).suffix.lstrip(".").lower())
                    st.markdown(
                        f"<span class='pill'>{k}</span> **{u.name}** <span class='pill'>{human_size(u.size)}</span>"
                        f"→ <span class='pill'>{targets[k]}</span>",
                        unsafe_allow_html=True,
                    )

        if convert:
            CONVERTED_DIR.mkdir(parents=True, exist_ok=True)
            results: list[tuple[str, Path | None, str]] = []
            status = st.status(f"Converting {len(uploads)} file(s)…", expanded=True)
            overall = status.progress(0.0, text=f"Overall: 0/{len(uploads)}")
            file_bar = status.progress(0.0, text="Preparing…")

            for idx, u in enumerate(uploads):
                ext = Path(u.name).suffix.lstrip(".").lower()
                k = kind_of(ext)
                target = targets[k]
                out_ext = target_ext(target)
                dst = unique_path(CONVERTED_DIR, Path(u.name).stem, out_ext)
                label = f"[{idx + 1}/{len(uploads)}] {u.name} → {target}"

                def report(frac: float, label=label) -> None:
                    file_bar.progress(frac, text=f"{label} — {frac:.0%}")

                status.update(label=f"Converting {label}")
                report(0.0)
                started = time.time()
                with tempfile.TemporaryDirectory() as tmp:
                    src = Path(tmp) / f"input.{ext}"
                    src.write_bytes(u.getbuffer())
                    try:
                        same = {ext, out_ext} <= {"jpg", "jpeg"} or {ext, out_ext} <= {"tif", "tiff"} or ext == out_ext
                        if same and k != "video":
                            raise ValueError(f"File is already {target}")
                        if k == "image":
                            convert_image(src, dst, target, settings["img_quality"])
                        else:
                            if not FFMPEG:
                                raise RuntimeError("FFmpeg not found")
                            convert_media(src, dst, target, settings, report)
                        results.append((u.name, dst, f"{time.time() - started:.1f}s"))
                    except Exception as e:  # noqa: BLE001 - report per-file failure
                        if dst.exists():
                            dst.unlink()
                        results.append((u.name, None, str(e)))
                report(1.0)
                overall.progress((idx + 1) / len(uploads), text=f"Overall: {idx + 1}/{len(uploads)}")

            ok = [r for r in results if r[1]]
            failed = [r for r in results if not r[1]]
            status.update(
                label=f"Finished — {len(ok)} succeeded" + (f", {len(failed)} failed" if failed else ""),
                state="error" if failed and not ok else "complete",
                expanded=False,
            )
            if ok:
                st.toast(f"Converted {len(ok)} file(s)", icon="✅")
            if failed:
                st.toast(f"{len(failed)} conversion(s) failed", icon="❌")

            for name, dst, detail in results:
                with st.container(border=True):
                    if dst:
                        c1, c2 = st.columns([5, 1])
                        c1.success(f"**{name}** → {dst.name}  ·  {human_size(dst.stat().st_size)}  ·  {detail}", icon="✅")
                        c2.download_button("Save", dst.read_bytes(), file_name=dst.name, key=f"dl_{dst}", width="stretch")
                    else:
                        st.error(f"**{name}** failed: {detail}", icon="❌")
            if ok:
                st.caption(f"Converted files saved to `{CONVERTED_DIR}`")
