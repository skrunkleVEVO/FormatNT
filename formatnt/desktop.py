"""Desktop app: the formatnt server in a background thread, the UI in its own window (Edge or Chrome in app mode).

App mode (--app=URL) is a bare window, no tabs or address bar, with a private profile in formatnt's data folder.
Edge ships with Windows 10/11, so there's nothing extra to install and no .NET bridge to break (pywebview's pythonnet
failed to load on some machines). Closing the window cancels running jobs, stops the server and exits. On Windows the
process also puts itself in a kill-on-close Job Object, so FFmpeg, the browser window and other children die with it
even if formatnt crashes or is killed.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

from . import APP_NAME, __version__
from .config import data_dir

PREFERRED_PORT = 8765
WINDOW_SIZE = "1320,860"  # the UI is laid out to fit down to 1100x700 without scrolling (see .shell in styles.css)

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]

    class _BasicLimits(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD),
        ]

    class _ExtendedLimits(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _BasicLimits), ("IoInfo", ctypes.c_uint64 * 6),
            ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]


def _kill_children_on_exit() -> None:
    """Join a Job Object that kills every process in it once our last handle closes, i.e. when we exit.

    BREAKAWAY_OK lets programs that should outlive us (Explorer, the browser) opt out: see server.detached().
    """
    if sys.platform != "win32":
        return
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        return
    info = _ExtendedLimits()
    info.BasicLimitInformation.LimitFlags = 0x2000 | 0x800  # KILL_ON_JOB_CLOSE | BREAKAWAY_OK
    if kernel32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):  # ExtendedLimitInformation
        kernel32.AssignProcessToJobObject(job, kernel32.GetCurrentProcess())
    # The handle is deliberately never closed: the OS closes it when the process ends, which triggers the kill.


def _already_running() -> bool:
    """True if another formatnt window is open. The named mutex lives until this process exits."""
    if sys.platform != "win32":
        return False
    kernel32.CreateMutexW(None, False, f"Local\\{APP_NAME}-desktop")
    return ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS


def _redirect_output() -> None:
    """A windowed build has no console (sys.stdout/stderr are None, which breaks uvicorn's logging): log to a file."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    log = open(data_dir() / "formatnt.log", "w", encoding="utf-8", buffering=1)  # noqa: SIM115 - lives until exit
    sys.stdout = sys.stderr = log


def _message_box(text: str, icon: int = 0x10) -> None:  # MB_ICONERROR
    if sys.platform == "win32":
        ctypes.windll.user32.MessageBoxW(None, text, APP_NAME, icon)
    else:
        print(text, file=sys.stderr)


def _bind() -> socket.socket:
    """Listen on the usual port, or any free one if it's taken (e.g. by a browser-mode formatnt).

    Listening right away means the window can open while the server is still importing: its first request waits in
    the backlog instead of failing.
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", PREFERRED_PORT))
    except OSError:
        sock.bind(("127.0.0.1", 0))
    sock.listen(128)
    return sock


# Shown while the server imports (a cold start of the packaged app takes seconds), instead of a blank white window.
# It polls /api/health: the splash answers that with this page, not JSON, so the reload happens once the real
# server is up. Colours match styles.css.
SPLASH = (
    "<!doctype html><html><head><meta charset=utf-8><title>formatnt</title><meta name=color-scheme content=dark>"
    "<style>html,body{height:100%;margin:0;background:#07080a;color:#686e79;font:13px system-ui,sans-serif;"
    "display:grid;place-items:center}i{display:block;width:30px;height:30px;margin:0 auto 12px;border-radius:9px;"
    "background:#c6ff3d;animation:p 1.2s ease-in-out infinite}@keyframes p{50%{opacity:.35}}</style></head>"
    "<body><div><i></i>Starting…</div><script>(function poll(){fetch('/api/health',{cache:'no-store'})"
    ".then(function(r){return r.json()}).then(function(){location.reload()})"
    ".catch(function(){setTimeout(poll,120)})})()</script></body></html>"
).encode()


def _serve_splash(sock: socket.socket, stop: threading.Event) -> None:
    """Answer every request with SPLASH until the real server is ready (it then accepts on the same socket)."""
    import select

    response = (
        b"HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\nCache-Control: no-store\r\n"
        b"Connection: close\r\nContent-Length: " + str(len(SPLASH)).encode() + b"\r\n\r\n" + SPLASH
    )
    while not stop.is_set():
        try:
            if not select.select([sock], [], [], 0.1)[0] or stop.is_set():
                continue
            conn, _ = sock.accept()
        except (BlockingIOError, InterruptedError):  # uvicorn won the race for that connection
            continue
        except OSError:  # the socket was closed
            return
        try:
            conn.settimeout(2)
            conn.recv(65536)
            conn.sendall(response)
        except OSError:
            pass
        finally:
            conn.close()


def _find_browser() -> str | None:
    """Edge first (it's part of Windows), then Chrome / Chromium."""
    if sys.platform == "win32":
        import winreg

        for exe in ("msedge.exe", "chrome.exe"):
            for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                try:
                    key = winreg.OpenKey(root, rf"Software\Microsoft\Windows\CurrentVersion\App Paths\{exe}")
                    path = winreg.QueryValue(key, None)
                    if path and os.path.isfile(path):
                        return path
                except OSError:
                    pass
        bases = [os.environ.get(v, "") for v in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
        candidates = [os.path.join(b, "Microsoft", "Edge", "Application", "msedge.exe") for b in bases]
        candidates += [os.path.join(b, "Google", "Chrome", "Application", "chrome.exe") for b in bases]
    elif sys.platform == "darwin":
        candidates = [f"/Applications/{app}.app/Contents/MacOS/{app}"
                      for app in ("Microsoft Edge", "Google Chrome", "Chromium", "Brave Browser")]
    else:
        names = ("microsoft-edge", "google-chrome", "google-chrome-stable", "chromium", "chromium-browser")
        candidates = [p for n in names if (p := shutil.which(n))]
    return next((c for c in candidates if c and os.path.isfile(c)), None)


def _app_window(browser: str, url: str) -> list[str]:
    return [
        browser, f"--app={url}", f"--user-data-dir={data_dir() / 'window'}", f"--window-size={WINDOW_SIZE}",
        # A clean, quiet window: no first-run pages, default-browser nags, sign-in or translate prompts, and no
        # background process left behind once the window closes (that would keep formatnt running).
        "--no-first-run", "--no-default-browser-check", "--disable-background-mode", "--disable-sync",
        # Faster start: no extensions to load, no update checks or other background traffic for a local page.
        "--disable-extensions", "--disable-background-networking", "--disable-component-update",
        "--disable-features=Translate,msEdgeSidebarV2,msUndersideButton,msImplicitSignin,EdgeCollections",
    ]


def _start_server(sock: socket.socket) -> tuple[object, threading.Thread]:
    import uvicorn

    from .server import app  # imported directly (not by string) so frozen builds work

    server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True, name="formatnt-server")
    thread.start()
    return server, thread


def _shutdown(server: object, thread: threading.Thread) -> None:
    from .server import engine

    active = [j.id for j in engine.jobs.values() if j.status in ("queued", "running")]
    for job_id in active:
        engine.cancel(job_id)
    deadline = time.monotonic() + 5  # let workers kill FFmpeg and remove partial outputs
    while time.monotonic() < deadline and any(j.status == "running" for j in engine.jobs.values()):
        time.sleep(0.1)
    server.should_exit = True  # type: ignore[attr-defined]
    thread.join(timeout=5)


def _wait_until_closed(window: subprocess.Popen, thread: threading.Thread) -> None:
    """Return once the formatnt window is gone.

    The Edge process we started isn't always the one showing the window: if a browser process for this profile is
    already running (a previous window still closing, or Edge relaunching itself after an update), it hands the
    window over and exits at once. Waiting on it alone shut the server down under a window that was still open.
    So the window also counts as open while a page is connected to /api/events, which every formatnt page is.
    """
    from .server import engine

    last_seen, seen_page = time.monotonic(), False
    while thread.is_alive():
        now = time.monotonic()
        if engine.listeners:
            last_seen, seen_page = now, True
        elif window.poll() is None:
            last_seen = now
        # Grace: a reload or reconnect takes a moment; a handed-over window still has to load the UI the first time.
        elif now - last_seen > (4 if seen_page else 30):
            return
        time.sleep(0.25)


def main() -> None:
    _redirect_output()
    try:
        _run()
    except Exception as e:  # noqa: BLE001 - a windowed app has nowhere else to show a crash
        import traceback

        traceback.print_exc()
        _message_box(f"{APP_NAME} crashed: {e}\n\nDetails are in {data_dir() / 'formatnt.log'}")
        sys.exit(1)


def _run() -> None:
    port_file = data_dir() / "desktop.port"
    browser = _find_browser()
    if _already_running():
        # Bring up another window onto the running instance rather than starting a second server.
        try:
            url = f"http://127.0.0.1:{int(port_file.read_text())}"
        except (OSError, ValueError):
            return
        from .server import detached

        detached(_app_window(browser, url)) if browser else webbrowser.open(url)
        return

    _kill_children_on_exit()
    sock = _bind()
    port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    port_file.write_text(str(port))
    print(f"{APP_NAME} {__version__} on {url}, window: {browser or 'default browser'}")

    # Open the window first, on the splash page, while the server imports in parallel.
    splash_done = threading.Event()
    splash = threading.Thread(target=_serve_splash, args=(sock, splash_done), daemon=True, name="splash")
    splash.start()
    window = subprocess.Popen(_app_window(browser, url)) if browser else None
    server, thread = _start_server(sock)
    for _ in range(1200):
        if server.started or not thread.is_alive():
            break
        time.sleep(0.025)
    splash_done.set()
    if not server.started:
        raise RuntimeError("the local server didn't start")

    if window:
        _wait_until_closed(window, thread)
    else:
        webbrowser.open(url)
        _message_box(f"{APP_NAME} is open in your browser at {url}.\n\nClick OK to quit {APP_NAME}.", 0x40)
    _shutdown(server, thread)
    # Any worker still alive now only holds daemon threads; the Job Object reaps child processes as we exit.


if __name__ == "__main__":
    main()
