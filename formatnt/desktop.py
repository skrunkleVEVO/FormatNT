"""Desktop app: the formatnt server in a background thread, the UI in a native window (pywebview / WebView2).

Closing the window cancels running jobs, stops the server and exits. On Windows the process also puts itself in a
kill-on-close Job Object, so FFmpeg and other children die with it even if formatnt crashes or is killed.
"""

from __future__ import annotations

import os
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

from . import APP_NAME, __version__
from .config import data_dir

PREFERRED_PORT = 8765
BACKGROUND = "#0a0b0d"
WEBVIEW2_URL = "https://developer.microsoft.com/microsoft-edge/webview2/#download"
SPLASH = f"""<!doctype html><html><body style="margin:0;height:100vh;display:grid;place-items:center;
background:{BACKGROUND};color:#8a8f98;font:14px system-ui,sans-serif">Starting {APP_NAME}...</body></html>"""

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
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


def _redirect_output() -> None:
    """A windowed build has no console (sys.stdout/stderr are None, which breaks uvicorn's logging): log to a file."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    log = open(data_dir() / "formatnt.log", "w", encoding="utf-8", buffering=1)  # noqa: SIM115 - lives until exit
    sys.stdout = sys.stderr = log


def _error_box(text: str) -> None:
    if sys.platform == "win32":
        ctypes.windll.user32.MessageBoxW(None, text, APP_NAME, 0x10)  # MB_ICONERROR
    else:
        print(text, file=sys.stderr)


def _bind() -> socket.socket:
    """Listen on the usual port, or any free one if it's taken (e.g. by a browser-mode formatnt)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", PREFERRED_PORT))
    except OSError:
        sock.bind(("127.0.0.1", 0))
    return sock


def _icon() -> str | None:
    # A frozen exe shows its own embedded icon; running from source, use the repo's.
    icon = Path(__file__).resolve().parent.parent / "assets" / "icon.ico"
    return str(icon) if icon.is_file() and not getattr(sys, "frozen", False) else None


class _DetachedBrowser(webbrowser.BaseBrowser):
    """Open links (target=_blank in the UI) in the default browser outside our Job Object, so it survives us."""

    def open(self, url: str, new: int = 0, autoraise: bool = True) -> bool:
        from .server import detached

        detached(["rundll32", "url.dll,FileProtocolHandler", url])
        return True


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


def main() -> None:
    _redirect_output()
    _kill_children_on_exit()
    try:
        _run()
    except Exception as e:  # noqa: BLE001 - a windowed app has nowhere else to show a crash
        import traceback

        traceback.print_exc()
        _error_box(f"{APP_NAME} crashed: {e}\n\nDetails are in {data_dir() / 'formatnt.log'}")
        sys.exit(1)


def _run() -> None:
    import webview

    webbrowser.register("formatnt-detached", None, _DetachedBrowser(), preferred=True)
    if sys.platform == "win32":
        from webview.platforms import winforms

        if winforms.renderer != "edgechromium":
            _error_box(
                f"{APP_NAME} needs the Microsoft Edge WebView2 Runtime, which isn't installed.\n\n"
                "It ships with Windows 11 and current Windows 10. The download page will open now; "
                f"install the Evergreen runtime and start {APP_NAME} again."
            )
            webbrowser.open(WEBVIEW2_URL)
            sys.exit(1)

    sock = _bind()
    url = f"http://127.0.0.1:{sock.getsockname()[1]}"
    window = webview.create_window(
        # The UI is laid out to fit the window without scrolling down to a 1100x700 viewport (see .shell in styles.css).
        f"{APP_NAME} {__version__}", html=SPLASH, width=1320, height=860, min_size=(1120, 760),
        background_color=BACKGROUND, text_select=True,
    )
    started: dict = {}

    def boot() -> None:  # runs once the window is up, so the splash shows while the server imports
        try:
            server, thread = _start_server(sock)
            started.update(server=server, thread=thread)
            for _ in range(600):
                if server.started or not thread.is_alive():
                    break
                time.sleep(0.05)
            if not server.started:
                raise RuntimeError("the local server didn't start - see formatnt.log in " + str(data_dir()))
            window.load_url(url)
        except Exception as e:  # noqa: BLE001 - surface any startup failure instead of a blank window
            _error_box(f"{APP_NAME} couldn't start: {e}")
            window.destroy()

    webview.start(boot, private_mode=False, storage_path=str(data_dir() / "webview"), icon=_icon())
    # The window is closed.
    if started:
        _shutdown(started["server"], started["thread"])
    # Any worker still alive now only holds daemon threads; the Job Object reaps child processes as we exit.


if __name__ == "__main__":
    main()
