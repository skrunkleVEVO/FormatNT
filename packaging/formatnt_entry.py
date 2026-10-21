"""PyInstaller entry point for the portable formatnt.exe: the desktop app (its own window, no console)."""

import multiprocessing

if __name__ == "__main__":
    multiprocessing.freeze_support()  # child processes (SVG tracing) re-run this exe: let them do their work and exit
    from formatnt.desktop import main

    main()
