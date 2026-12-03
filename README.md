# formatnt

**A local, keyboard-driven media toolkit.** Download from 1000+ sites, convert anything to anything, compress to an exact file size, and trim, crop, rotate or speed up clips. Everything runs on your machine, GPU-accelerated when you have one.

[![CI](https://github.com/skrunkleVEVO/FormatNT/actions/workflows/ci.yml/badge.svg)](https://github.com/skrunkleVEVO/FormatNT/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/skrunkleVEVO/FormatNT)](https://github.com/skrunkleVEVO/FormatNT/releases/latest)

![The Editor: a clip trimmed between the in/out handles, cropped to 9:16, with the hover preview on the timeline](docs/screenshots/editor.png)

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/workspace.png" alt="Workspace"><br><b>Workspace</b>: drop files or paste a link; formatnt suggests what to do next.</td>
    <td width="50%"><img src="docs/screenshots/compressor.png" alt="Compressor"><br><b>Compressor</b>: pick a target size and see the bitrate plan and predicted quality before you start.</td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/converter.png" alt="Converter"><br><b>Converter</b>: any format to any format, with one-click presets.</td>
    <td><img src="docs/screenshots/queue.png" alt="Batch Queue"><br><b>Batch Queue</b>: background jobs with progress, results and logs.</td>
  </tr>
  <tr>
    <td colspan="2" align="center"><img src="docs/screenshots/command-palette.png" alt="Command palette" width="50%"><br><b>Ctrl K</b> searches every action, page and preset.</td>
  </tr>
</table>

## Install

| Way | Steps | Needs |
| --- | --- | --- |
| **Installer (Windows, recommended)** | Download `formatnt-…-setup.exe` from [Releases](https://github.com/skrunkleVEVO/FormatNT/releases/latest) and run it. Installs for your user only (no admin prompt), adds a Start menu shortcut, and uninstalls from Settings → Apps. | Nothing: FFmpeg is included, and the window is Microsoft Edge in app mode, which every Windows 10/11 PC has |
| **Portable (Windows)** | Download `formatnt-…-windows-x64.zip`, unzip, double-click `formatnt\formatnt.exe`. Keep the folder together. | Same as above |
| **pipx (any OS)** | `pipx install https://github.com/skrunkleVEVO/FormatNT/releases/download/v1.4.1/formatnt-1.4.1-py3-none-any.whl` then run `formatnt` | Python 3.10+, FFmpeg on PATH |
| **From source (Windows)** | `git clone https://github.com/skrunkleVEVO/FormatNT && cd FormatNT && start.bat` | Python 3.10+, Node 20.19+ (first run builds the UI); offers to install FFmpeg via winget |

> **"Windows protected your PC"?** formatnt isn't code-signed yet, so SmartScreen warns about any new download. Click **More info → Run anyway**. With the installer that happens once, at install time; the installed app opens without warnings.

The Windows app is a desktop app: closing its window stops everything, including running encodes. The pipx and source installs open in your browser at <http://localhost:8765>; `formatnt --port 9000 --no-browser` changes the port or skips opening the browser, and `formatnt-desktop` opens it in its own window instead (Edge or Chrome in app mode). Either way it only listens on your own machine.

---

## Features

| Module | What it does |
| --- | --- |
| **Workspace** | One drop zone for files *and* links. Detects video / audio / image / URL and suggests next steps ("Fit for Discord", "Make a vertical short", "Vectorize to SVG"…). Drop or paste anywhere in the app. |
| **Downloader** | yt-dlp: videos, audio and playlists (with an item picker). Quality caps up to 8K, MP3/M4A/AAC/Opus/FLAC/WAV extraction, subtitles, embedded cover art, metadata and chapters, SponsorBlock. |
| **Converter** | MP4 · WebM · MKV · MOV · AVI · GIF · animated WebP / MP3 · WAV · FLAC · AAC · OGG · M4A · Opus / PNG · JPG · WebP · AVIF · SVG (true vector tracing) · ICO · BMP · TIFF. Opens iPhone HEIC photos; animated GIFs and WebPs stay animated, or convert to video. Built-in presets plus your own saved workflows. |
| **Compressor** | **Target size**: "make this 200 MB clip ≤ 25 MB", with the bitrate plan, resolution and predicted quality shown live before you start. **Target quality**: one 0–100 slider mapped to each encoder's native scale (CRF / CQ / QP / global_quality). Resize presets (4K…480p, 1:1, 9:16, 16:9) or custom size with an aspect-ratio lock. |
| **Editor / Tools** | Filmstrip timeline with in/out handles (`I` / `O`), frame stepping, a draggable aspect-locked crop box (1:1, 9:16, 16:9, 4:5…), rotate / flip, 0.5×–2× speed, strip audio, grab a frame as PNG. |
| **Batch Queue** | Background worker pool (1–8 parallel jobs) with live progress, speed, ETA, logs, cancel and retry, streamed over Server-Sent Events. |
| **Command palette** | `Ctrl/⌘ K` searches every action, page and preset with fuzzy matching. |
| **Hardware acceleration** | Detects NVENC, AMF, Quick Sync and VideoToolbox by **running a real test encode** (being compiled into FFmpeg isn't enough), then falls back to CPU automatically if a GPU encode fails. |

### Keyboard

`Ctrl K` palette · `Ctrl U` add files · `Ctrl V` paste a link anywhere · `Ctrl J` queue panel · `Alt 1–7` switch module · Editor: `Space` play, `I`/`O` in/out, `←`/`→` step frame (`Shift` = 1 s)

---

## Architecture

```
┌──────────────────────── web/ (React + TypeScript + Vite) ────────────────────────┐
│  Shell: Sidebar · Topbar · Queue dock · Command palette · Global drop · Toasts   │
│  Pages: Workspace · Downloader · Converter · Compressor · Editor · Queue · Settings│
│  State: zustand store  ◄── SSE /api/events (live jobs)                           │
└───────────────┬──────────────────────────────────────────────────────────────────┘
                │ JSON over HTTP (localhost only)
┌───────────────▼──────────────────── formatnt/ (Python) ──────────────────────────┐
│ server.py      FastAPI routes, workspace uploads, thumbnails, SSE, static UI     │
│ jobs.py        JobQueue: resizable worker pool, cancel/retry, throttled events   │
│ spec.py        ProcessSpec: ONE declarative description of an operation          │
│ pipeline.py    ProcessSpec + probe ─► FFmpeg args (video / audio / GIF / frame)  │
│ compressor.py  Target-size planner + verify-and-retry encoder                    │
│ geometry.py    crop ─► rotate/flip ─► resize math shared by FFmpeg & Pillow      │
│ images.py      Pillow pipeline, AVIF/ICO, vtracer SVG, size-targeted encoding    │
│ hardware.py    GPU encoder detection + per-encoder rate-control arguments        │
│ downloader.py  yt-dlp inspect/download with progress, isolation, postprocessors  │
│ presets.py     built-in + user presets (= saved ProcessSpecs)                    │
└──────────────────────────────────────────────────────────────────────────────────┘
```

**One spec, every module.** Converter, Compressor, Editor and presets all produce the same `ProcessSpec` (format, codec, rate mode, trim, crop, rotate, resize, speed, audio…). The pipeline compiles it into a **single FFmpeg pass**. A preset is just a saved spec, so any workflow you build can be saved, and adding a feature means adding one field.

**Why this stack.** FastAPI keeps the proven yt-dlp / FFmpeg / Pillow core in Python. React gives a real app shell (sidebar, palette, drag-and-drop, live queue) that Streamlit couldn't. The UI is plain CSS design tokens (dark by default, six neon accents, glass surfaces), with fonts bundled so it works fully offline. The server binds to `127.0.0.1` only.

### How the target-size compressor works

1. **Budget**: target (decimal MB, so it's safe for limits measured in MiB too) × 0.965 minus a fixed container reserve.
2. **Split**: audio scales with the budget (≤ 12% of it, never above the source bitrate, 32–192 kbps), and video gets the rest.
3. **Sanity**: codec-normalised bits-per-pixel predicts quality (*Excellent / Good / Fair / Low*). If the budget can't carry the resolution, it steps down the ladder (2160 → 1440 → 1080 → 720 → 540…) and caps fps at 30, keeping custom boxes like 9:16 intact. Never inflates a file beyond its source bitrate.
4. **Encode**: true two-pass on x264/x265/VP9, internal multipass VBR on NVENC/AMF.
5. **Verify**: measures the output. On overshoot, the video bitrate is corrected by the measured error and the encode retried (max 3), so **the result is always ≤ target**. If the target is impossible, it says so up front with the minimum achievable size.

Measured on an RTX 4090 with a 1080p30 test clip: 34.3 MB → 9.89 MB under a 10 MB target (NVENC); CPU two-pass lands within ~4% under target on the first attempt.

---

## Development

```bash
python -m venv venv && venv\Scripts\pip install -r requirements-dev.txt
venv\Scripts\python -m formatnt --no-browser     # API on :8765
cd web && npm install && npm run dev             # UI on :5173 with hot reload (proxies /api)
```

```bash
venv\Scripts\python -m pytest                    # 36 tests: planning math + real FFmpeg encodes + API
cd web && npm run build                          # type-check + production build into formatnt/web (served by the API)
```

```bash
venv\Scripts\pip install -r requirements-desktop.txt pyinstaller
venv\Scripts\python -m formatnt.desktop           # the desktop window, from source
venv\Scripts\pyinstaller --noconfirm packaging/formatnt.spec   # dist/formatnt/formatnt.exe (needs the UI built first)
```

### Releasing

Bump `__version__` in `formatnt/__init__.py`, then `git tag v1.x.y && git push --tags`. The [Release workflow](.github/workflows/release.yml) builds the UI, the wheel, a one-folder, windowed `formatnt.exe` ([packaging/formatnt.spec](packaging/formatnt.spec), with a PyInstaller bootloader compiled from source to keep antivirus false positives down), then the portable zip and the per-user installer ([packaging/installer.iss](packaging/installer.iss), Inno Setup), both with FFmpeg, and attaches them to a GitHub release. CI runs the tests and the UI build on every push.

- API docs: <http://localhost:8765/docs> (OpenAPI, auto-generated)
- Data (settings, presets, 7-day upload workspace): `%APPDATA%\formatnt` (override with `FORMATNT_DATA_DIR`)
- Output: `~/Downloads/formatnt` by default (Settings)

### Roadmap

- Native window via pywebview/Tauri (the UI is already a self-contained SPA)
- Watch folders → presets for hands-free batch pipelines
- VMAF-guided quality mode
