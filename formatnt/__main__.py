"""`python -m formatnt` - start the local server and open the UI."""

from __future__ import annotations

import argparse
import os
import threading
import time
import urllib.request
import webbrowser


def main() -> None:
    ap = argparse.ArgumentParser(prog="formatnt", description="Local media toolkit")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true", default=bool(os.environ.get("FORMATNT_NO_BROWSER")))
    args = ap.parse_args()
    url = f"http://{'localhost' if args.host in ('127.0.0.1', '0.0.0.0') else args.host}:{args.port}"

    if not args.no_browser:

        def open_when_ready() -> None:
            for _ in range(120):
                try:
                    urllib.request.urlopen(f"{url}/api/health", timeout=1)
                    webbrowser.open(url)
                    return
                except OSError:
                    time.sleep(0.5)

        threading.Thread(target=open_when_ready, daemon=True).start()

    import uvicorn

    from formatnt.server import app  # imported directly (not by string) so frozen builds work

    print(f"\n  formatnt running at {url}  (Ctrl+C to stop)\n")
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
