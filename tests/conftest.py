import os
import subprocess
import tempfile
import threading
from pathlib import Path

import pytest

os.environ.setdefault("FORMATNT_DATA_DIR", tempfile.mkdtemp(prefix="formatnt-test-"))

from formatnt import ffmpeg  # noqa: E402
from formatnt.jobs import Job, JobContext  # noqa: E402

needs_ffmpeg = pytest.mark.skipif(not ffmpeg.FFMPEG, reason="ffmpeg not installed")


class _Engine:
    def emit(self, job, force=False):
        pass


@pytest.fixture
def ctx():
    job = Job(kind="test", title="test", fn=lambda c: [])
    return JobContext(_Engine(), job)


def _make(path: Path, *args: str) -> Path:
    subprocess.run([ffmpeg.FFMPEG, "-v", "error", "-y", *args, str(path)], check=True)
    return path


@pytest.fixture(scope="session")
def media(tmp_path_factory):
    if not ffmpeg.FFMPEG:
        pytest.skip("ffmpeg not installed")
    d = tmp_path_factory.mktemp("media")
    video = _make(
        d / "clip.mp4",
        "-f", "lavfi", "-i", "testsrc2=s=1920x1080:r=30:d=12",
        "-f", "lavfi", "-i", "sine=f=440:d=12:sample_rate=48000",
        "-c:v", "libx264", "-crf", "16", "-preset", "veryfast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-shortest",
    )  # fmt: skip
    audio = _make(d / "tone.wav", "-f", "lavfi", "-i", "sine=f=330:d=8")
    image = _make(d / "frame.png", "-f", "lavfi", "-i", "testsrc2=s=1280x720", "-frames:v", "1")
    return {"video": video, "audio": audio, "image": image}


@pytest.fixture
def out(tmp_path):
    return tmp_path


__all__ = ["needs_ffmpeg", "threading"]
