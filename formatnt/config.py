"""Paths and persisted user settings."""

from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path

from pydantic import BaseModel, Field

from . import APP_NAME


def downloads_dir() -> Path:
    """The user's real Downloads folder (honours OneDrive/redirected folders on Windows)."""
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


def data_dir() -> Path:
    """Per-user app data: settings, presets and the upload workspace."""
    if override := os.environ.get("FORMATNT_DATA_DIR"):
        base = Path(override)
    elif sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home())) / APP_NAME
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support" / APP_NAME
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / APP_NAME
    base.mkdir(parents=True, exist_ok=True)
    return base


DATA_DIR = data_dir()
WORKSPACE_DIR = DATA_DIR / "workspace"
SETTINGS_FILE = DATA_DIR / "settings.json"
PRESETS_FILE = DATA_DIR / "presets.json"
WEB_DIST = Path(__file__).resolve().parent / "web"  # built by `npm run build` in web/


class Settings(BaseModel):
    output_dir: str = str(downloads_dir() / APP_NAME)
    max_workers: int = Field(default=2, ge=1, le=8)
    hw_accel: bool = True
    filename_template: str = "%(title).150B [%(id)s].%(ext)s"
    accent: str = "lime"


_lock = threading.Lock()
_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    with _lock:
        if _settings is None:
            try:
                _settings = Settings.model_validate_json(SETTINGS_FILE.read_text("utf-8"))
            except (OSError, ValueError):
                _settings = Settings()
        return _settings


def save_settings(new: Settings) -> Settings:
    global _settings
    with _lock:
        SETTINGS_FILE.write_text(json.dumps(new.model_dump(), indent=2), "utf-8")
        _settings = new
    return new


def output_dir(sub: str | None = None) -> Path:
    path = Path(get_settings().output_dir)
    if sub:
        path = path / sub
    path.mkdir(parents=True, exist_ok=True)
    return path
