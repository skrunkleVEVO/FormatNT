# PyInstaller spec for the windowed formatnt.exe, as a one-folder app (formatnt.exe + _internal/).
#   cd web && npm run build && cd ..
#   pip install -r requirements-desktop.txt pyinstaller
#   pyinstaller --noconfirm packaging/formatnt.spec        ->  dist/formatnt/formatnt.exe
#
# Not one-file on purpose: a one-file exe unpacks ~90 MB to %TEMP% on every launch (slow, and antivirus rescans it
# every time), and its self-extracting bootloader is what antivirus heuristics flag most. One-folder starts at once.

import os
import sys

from PyInstaller.utils.hooks import collect_all, collect_submodules
from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct, StringTable,
                                                 VarFileInfo, VarStruct, VSVersionInfo)

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
sys.path.insert(0, ROOT)
import formatnt  # noqa: E402 - only for the version number

if not os.path.isfile(os.path.join(ROOT, "formatnt", "web", "index.html")):
    raise SystemExit("The web UI isn't built: run `npm ci && npm run build` in web/ first.")

vt_datas, vt_binaries, vt_hidden = collect_all("vtracer")
hf_datas, hf_binaries, hf_hidden = collect_all("pillow_heif")  # HEIC: no PyInstaller hook ships for it

a = Analysis(
    [os.path.join(SPECPATH, "formatnt_entry.py")],
    pathex=[ROOT],
    datas=[(os.path.join(ROOT, "formatnt", "web"), "formatnt/web"), *vt_datas, *hf_datas],
    binaries=[*vt_binaries, *hf_binaries],
    hiddenimports=[*collect_submodules("formatnt"), *vt_hidden, *hf_hidden],
    excludes=[
        # Never used at runtime
        "tkinter", "_tkinter", "test", "unittest", "pydoc_data", "lib2to3", "idlelib", "ensurepip", "pytest",
        # Optional extras that Pillow etc. pick up when present in the build environment (numpy alone is ~26 MB)
        "numpy", "pandas", "scipy", "matplotlib", "IPython",
        # The window is Edge/Chrome in app mode (desktop.py): never bundle pywebview or its .NET bridge
        "webview", "clr", "clr_loader", "pythonnet",
    ],
)

ver = tuple(int(p) for p in formatnt.__version__.split(".")[:3]) + (0,)
version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=ver, prodvers=ver),
    kids=[
        StringFileInfo([StringTable("040904B0", [
            StringStruct("ProductName", "formatnt"),
            StringStruct("FileDescription", "formatnt - local media toolkit"),
            StringStruct("FileVersion", formatnt.__version__),
            StringStruct("ProductVersion", formatnt.__version__),
            StringStruct("OriginalFilename", "formatnt.exe"),
            StringStruct("InternalName", "formatnt"),
        ])]),
        VarFileInfo([VarStruct("Translation", [0x0409, 1200])]),
    ],
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="formatnt",
    console=False,  # windowed: no console window, ever
    icon=os.path.join(ROOT, "assets", "icon.ico"),
    version=version_info,
    upx=False,  # UPX barely shrinks this and makes antivirus false positives far more likely
    strip=False,
)

coll = COLLECT(exe, a.binaries, a.datas, name="formatnt", upx=False, strip=False)
