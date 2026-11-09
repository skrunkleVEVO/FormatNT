"""Smart media downloader on top of yt-dlp (1000+ sites, playlists, subs, metadata)."""

from __future__ import annotations

import shutil
import threading
import time
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from . import ffmpeg
from .config import get_settings, output_dir
from .ffmpeg import Cancelled
from .jobs import JobContext

AudioFormat = Literal["mp3", "flac", "aac", "m4a", "opus", "wav", "best"]
NO_THUMB_EMBED = {"wav", "webm", "aac"}  # containers yt-dlp can't embed cover art into


class DownloadItem(BaseModel):
    url: str
    title: str = "Untitled"
    ie_key: str | None = None
    thumbnail: str | None = None


class DownloadRequest(BaseModel):
    items: list[DownloadItem] = Field(min_length=1, max_length=2000)
    folder: str | None = None  # sub-folder (playlist title)
    mode: Literal["video", "audio"] = "video"
    max_height: int | None = Field(None, ge=144, le=4320)  # None = best available (up to 8K)
    container: Literal["mp4", "mkv", "webm"] = "mp4"
    compat: bool = True  # prefer H.264/AAC so files play everywhere
    audio_format: AudioFormat = "mp3"
    audio_kbps: int = Field(192, ge=64, le=320)
    subtitles: bool = False
    subtitle_langs: list[str] = ["en.*"]
    auto_subtitles: bool = True
    embed_thumbnail: bool = True
    embed_metadata: bool = True
    embed_chapters: bool = True
    sponsorblock: bool = False


# --------------------------------------------------------------------------- #
# Inspect
# --------------------------------------------------------------------------- #

_cache: dict[str, tuple[float, dict]] = {}
_cache_lock = threading.Lock()
CACHE_TTL = 900


def _best_thumb(info: dict) -> str | None:
    thumbs = [t for t in (info.get("thumbnails") or []) if t.get("url")]
    return thumbs[-1]["url"] if thumbs else info.get("thumbnail")


def inspect(url: str) -> dict:
    import yt_dlp  # imported on first use: it's the slowest import at startup (see server.warm_up)

    """Metadata without downloading. Playlists are listed flat (fast, like --flat-playlist)."""
    with _cache_lock:
        hit = _cache.get(url)
        if hit and time.time() - hit[0] < CACHE_TTL:
            return hit[1]
    opts = {"quiet": True, "no_warnings": True, "skip_download": True, "extract_flat": "in_playlist", "noplaylist": False}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    result = _summarise(info, url)
    with _cache_lock:
        _cache[url] = (time.time(), result)
    return result


def _summarise(info: dict, url: str) -> dict:
    if info.get("_type") in ("playlist", "multi_video") or "entries" in info:
        entries = []
        for e in info.get("entries") or []:
            if not e or not (e.get("url") or e.get("webpage_url")):
                continue
            entries.append({
                "id": e.get("id"), "title": e.get("title") or e.get("id") or "Untitled",
                "url": e.get("url") or e.get("webpage_url"), "ie_key": e.get("ie_key"),
                "duration": e.get("duration"), "thumbnail": _best_thumb(e), "uploader": e.get("uploader"),
            })  # fmt: skip
        return {
            "type": "playlist", "title": info.get("title") or "Playlist", "url": url,
            "uploader": info.get("uploader") or info.get("channel"), "extractor": info.get("extractor_key"),
            "thumbnail": _best_thumb(info) or next((e["thumbnail"] for e in entries if e["thumbnail"]), None),
            "entries": entries,
        }  # fmt: skip

    heights: set[int] = set()
    audio_kbps = 0
    formats = []
    for f in info.get("formats") or []:
        v, a = f.get("vcodec") or "none", f.get("acodec") or "none"
        if v == "none" and a == "none":
            continue  # storyboards
        if v != "none" and f.get("height"):
            heights.add(int(f["height"]))
        if v == "none" and f.get("abr"):
            audio_kbps = max(audio_kbps, int(f["abr"]))
        formats.append({
            "id": f.get("format_id"), "ext": f.get("ext"), "height": f.get("height"), "fps": f.get("fps"),
            "vcodec": None if v == "none" else v, "acodec": None if a == "none" else a,
            "size": f.get("filesize") or f.get("filesize_approx"), "tbr": round(f["tbr"]) if f.get("tbr") else None,
        })  # fmt: skip
    subs = sorted(set(info.get("subtitles") or {}))
    auto = sorted(set(info.get("automatic_captions") or {}))
    return {
        "type": "video", "title": info.get("title") or "Untitled", "url": info.get("webpage_url") or url,
        "ie_key": info.get("extractor_key"), "extractor": info.get("extractor_key"),
        "uploader": info.get("uploader") or info.get("channel"), "thumbnail": _best_thumb(info),
        "duration": info.get("duration"), "upload_date": info.get("upload_date"), "view_count": info.get("view_count"),
        "heights": sorted(heights, reverse=True), "best_audio_kbps": audio_kbps, "formats": formats,
        "subtitles": subs, "auto_subtitles": auto[:60], "chapters": len(info.get("chapters") or []),
        "is_live": bool(info.get("is_live")),
    }  # fmt: skip


# --------------------------------------------------------------------------- #
# Download
# --------------------------------------------------------------------------- #


def build_opts(req: DownloadRequest, out: Path) -> dict:
    opts: dict = {
        "paths": {"home": str(out)},
        "outtmpl": get_settings().filename_template,
        "windowsfilenames": True, "noplaylist": True, "quiet": True, "no_warnings": True, "noprogress": True,
        "ffmpeg_location": ffmpeg.FFMPEG, "concurrent_fragment_downloads": 4, "retries": 5,
    }  # fmt: skip
    pps: list[dict] = []
    if req.mode == "video":
        opts["format"] = "bv*+ba/b"
        sort = [f"res:{req.max_height}"] if req.max_height else []
        if req.compat and req.container == "mp4":
            sort += ["vcodec:h264", "acodec:aac", "ext:mp4:m4a"]
        elif req.container == "webm":
            sort += ["vcodec:vp9", "acodec:opus"]
        opts["format_sort"] = sort
        opts["merge_output_format"] = req.container
        if req.subtitles:
            opts |= {"writesubtitles": True, "writeautomaticsub": req.auto_subtitles, "subtitleslangs": req.subtitle_langs}
            if req.container == "mp4":
                pps.append({"key": "FFmpegSubtitlesConvertor", "format": "srt", "when": "before_dl"})
            pps.append({"key": "FFmpegEmbedSubtitle", "already_have_subtitle": False})
        thumb_ok = req.container not in NO_THUMB_EMBED
    else:
        opts["format"] = "ba/b"
        quality = "0" if req.audio_format in ("flac", "wav") else str(req.audio_kbps)
        pps.append({"key": "FFmpegExtractAudio", "preferredcodec": req.audio_format, "preferredquality": quality})
        thumb_ok = req.audio_format not in NO_THUMB_EMBED

    if req.sponsorblock:
        cats = ["sponsor", "selfpromo", "interaction", "intro", "outro"]
        pps.insert(0, {"key": "SponsorBlock", "categories": cats, "when": "after_filter"})
        pps.append({"key": "ModifyChapters", "remove_sponsor_segments": cats})
    if req.embed_metadata or req.embed_chapters:
        pps.append({"key": "FFmpegMetadata", "add_metadata": req.embed_metadata, "add_chapters": req.embed_chapters})
    if req.embed_thumbnail and thumb_ok:
        opts["writethumbnail"] = True
        pps.append({"key": "FFmpegThumbnailsConvertor", "format": "jpg", "when": "before_dl"})
        pps.append({"key": "EmbedThumbnail", "already_have_thumbnail": False})
    opts["postprocessors"] = pps
    return opts


def download_job(item: DownloadItem, req: DownloadRequest):
    """Return a JobFn that downloads one item."""

    def fn(ctx: JobContext) -> list[Path]:
        import yt_dlp

        if not ffmpeg.FFMPEG:
            raise RuntimeError("FFmpeg is required for downloads - install it and restart formatnt")
        out = output_dir(yt_dlp.utils.sanitize_filename(req.folder)[:120] if req.folder else None)
        # Each job works in its own folder: parallel jobs for the same video (e.g. video + audio)
        # would otherwise share thumbnail/metadata temp files and delete each other's.
        work = out / f".formatnt-{ctx.job.id}"
        finished: list[str] = []
        files_seen: list[str] = []

        def on_progress(d: dict) -> None:
            if ctx.cancelled.is_set():
                raise yt_dlp.utils.DownloadCancelled()
            name = d.get("filename") or ""
            if name and name not in files_seen:
                files_seen.append(name)
            parts = len((d.get("info_dict") or {}).get("requested_formats") or []) or 1
            idx = max(files_seen.index(name), 0) if name in files_seen else 0
            if d["status"] == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate")
                frac = min(d.get("downloaded_bytes", 0) / total, 1.0) if total else 0.0
                part = f" · part {idx + 1}/{parts}" if parts > 1 else ""
                ctx.update(
                    progress=min((idx + frac) / parts, 1.0) * 0.92,
                    stage=f"Downloading{part}",
                    speed=f"{human_size(d.get('speed'))}/s" if d.get("speed") else None,
                    eta=d.get("eta"),
                )
            elif d["status"] == "finished":
                ctx.update(progress=min((idx + 1) / parts, 1.0) * 0.92, stage="Downloaded", speed=None, eta=None)

        def on_pp(d: dict) -> None:
            if d["status"] == "started":
                ctx.update(stage=_pp_label(d.get("postprocessor", "")), progress=max(ctx.job.progress, 0.93))
                ctx.log(f"post-process: {d.get('postprocessor')}")

        opts = build_opts(req, work) | {
            "progress_hooks": [on_progress], "postprocessor_hooks": [on_pp], "post_hooks": [finished.append],
            "logger": _Logger(ctx),
        }  # fmt: skip
        ctx.update(stage="Resolving formats", progress=0.0)
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.extract_info(item.url, download=True, ie_key=item.ie_key)
            if not finished:
                raise RuntimeError("yt-dlp finished without producing a file")
            results = []
            for f in dict.fromkeys(finished):
                src = Path(f)
                dst = _unique(out / src.name)
                shutil.move(str(src), dst)
                results.append(dst)
            return results
        except yt_dlp.utils.DownloadCancelled as e:
            raise Cancelled() from e
        except yt_dlp.utils.DownloadError as e:
            if ctx.cancelled.is_set():
                raise Cancelled() from e
            raise RuntimeError(str(e).replace("ERROR: ", "")) from e
        finally:
            shutil.rmtree(work, ignore_errors=True)

    return fn


def _unique(p: Path) -> Path:
    i, cand = 1, p
    while cand.exists():
        cand = p.with_name(f"{p.stem} ({i}){p.suffix}")
        i += 1
    return cand


def _pp_label(name: str) -> str:
    return {
        "Merger": "Merging streams", "ExtractAudio": "Extracting audio", "EmbedThumbnail": "Embedding cover art",
        "Metadata": "Writing metadata & chapters", "EmbedSubtitle": "Embedding subtitles",
        "SubtitlesConvertor": "Converting subtitles", "ThumbnailsConvertor": "Preparing thumbnail",
        "SponsorBlock": "Fetching SponsorBlock segments", "ModifyChapters": "Cutting sponsor segments",
    }.get(name.replace("FFmpeg", ""), f"Post-processing ({name})")  # fmt: skip


class _Logger:
    def __init__(self, ctx: JobContext) -> None:
        self.ctx = ctx

    def debug(self, msg: str) -> None:
        if not msg.startswith("[debug]"):
            self.ctx.log(msg)

    def info(self, msg: str) -> None:
        self.ctx.log(msg)

    def warning(self, msg: str) -> None:
        self.ctx.log(f"warning: {msg}")

    def error(self, msg: str) -> None:
        self.ctx.log(msg)


def human_size(n: float | None) -> str:
    if not n:
        return "?"
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"
