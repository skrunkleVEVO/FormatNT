"""Background batch engine: a resizable worker pool with live, throttled job events.

Jobs are plain callables `fn(ctx) -> list[Path]`. They report through a `JobContext`
(progress, stage, speed, ETA, log lines) and are cancellable at any point. Events fan
out to every connected UI over Server-Sent Events.
"""

from __future__ import annotations

import asyncio
import queue
import threading
import time
import traceback
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .ffmpeg import Cancelled, Progress

JobFn = Callable[["JobContext"], list[Path]]
MAX_LOG = 400
EMIT_INTERVAL = 0.15


@dataclass
class Job:
    kind: str
    title: str
    fn: JobFn
    meta: dict[str, Any] = field(default_factory=dict)
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    status: str = "queued"  # queued | running | done | failed | canceled
    progress: float = 0.0
    stage: str = "Queued"
    speed: str | None = None
    eta: float | None = None
    created: float = field(default_factory=time.time)
    started: float | None = None
    finished: float | None = None
    outputs: list[dict] = field(default_factory=list)
    error: str | None = None
    log: list[str] = field(default_factory=list)
    cancel: threading.Event = field(default_factory=threading.Event)

    def public(self, with_log: bool = False) -> dict:
        d = {
            k: getattr(self, k)
            for k in ("id", "kind", "title", "meta", "status", "progress", "stage", "speed", "eta",
                      "created", "started", "finished", "outputs", "error")
        }  # fmt: skip
        d["log_size"] = len(self.log)
        if with_log:
            d["log"] = self.log
        return d


class JobContext:
    def __init__(self, engine: "JobQueue", job: Job) -> None:
        self._engine, self.job = engine, job

    @property
    def cancelled(self) -> threading.Event:
        return self.job.cancel

    def check(self) -> None:
        if self.job.cancel.is_set():
            raise Cancelled()

    def update(self, *, progress: float | None = None, stage: str | None = None,
               speed: str | None = ..., eta: float | None = ...) -> None:  # type: ignore[assignment]  # fmt: skip
        j = self.job
        force = stage is not None and stage != j.stage
        if progress is not None:
            j.progress = max(0.0, min(progress, 1.0))
        if stage is not None:
            j.stage = stage
        if speed is not ...:
            j.speed = speed
        if eta is not ...:
            j.eta = eta
        self._engine.emit(j, force=force)

    def log(self, line: str) -> None:
        self.job.log.append(line)
        del self.job.log[:-MAX_LOG]

    def ffmpeg_progress(self, start: float = 0.0, span: float = 1.0) -> Callable[[Progress], None]:
        """Map an FFmpeg run's 0..1 onto [start, start+span] of the job's overall progress."""

        def on(p: Progress) -> None:
            self.update(
                progress=start + span * p.fraction,
                speed=f"{p.speed:.2f}x" if p.speed else None,
                eta=p.eta,
            )

        return on


class JobQueue:
    def __init__(self, workers: int = 2) -> None:
        self.jobs: OrderedDict[str, Job] = OrderedDict()
        self._q: queue.Queue[str] = queue.Queue()
        self._lock = threading.Lock()
        self._target = 0
        self._alive = 0
        self._listeners: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = []
        self._last_emit: dict[str, float] = {}
        self.set_workers(workers)

    # ---- pool ----------------------------------------------------------- #
    def set_workers(self, n: int) -> None:
        with self._lock:
            self._target = max(1, n)
            while self._alive < self._target:
                self._alive += 1
                threading.Thread(target=self._worker, daemon=True, name=f"formatnt-worker-{self._alive}").start()

    def _worker(self) -> None:
        while True:
            with self._lock:
                if self._alive > self._target:
                    self._alive -= 1
                    return
            try:
                job_id = self._q.get(timeout=0.5)
            except queue.Empty:
                continue
            job = self.jobs.get(job_id)
            if job and job.status == "queued":
                self._run(job)

    def _run(self, job: Job) -> None:
        ctx = JobContext(self, job)
        job.status, job.started, job.stage = "running", time.time(), "Starting"
        self.emit(job, force=True)
        try:
            outputs = job.fn(ctx)
            job.outputs = [{"path": str(p), "name": p.name, "size": p.stat().st_size} for p in outputs if p.exists()]
            job.status, job.progress, job.stage = "done", 1.0, "Done"
        except Cancelled:
            job.status, job.stage = "canceled", "Canceled"
        except Exception as e:  # noqa: BLE001 - every failure must reach the UI
            job.status, job.stage, job.error = "failed", "Failed", str(e) or e.__class__.__name__
            job.log.extend(traceback.format_exc().splitlines()[-6:])
        job.finished, job.speed, job.eta = time.time(), None, None
        self.emit(job, force=True)

    # ---- api ------------------------------------------------------------ #
    def submit(self, kind: str, title: str, fn: JobFn, meta: dict | None = None) -> Job:
        job = Job(kind=kind, title=title, fn=fn, meta=meta or {})
        self.jobs[job.id] = job
        self._q.put(job.id)
        self.emit(job, force=True)
        return job

    def cancel(self, job_id: str) -> Job | None:
        job = self.jobs.get(job_id)
        if job and job.status in ("queued", "running"):
            job.cancel.set()
            if job.status == "queued":
                job.status, job.stage, job.finished = "canceled", "Canceled", time.time()
            self.emit(job, force=True)
        return job

    def retry(self, job_id: str) -> Job | None:
        old = self.jobs.get(job_id)
        if not old or old.status not in ("failed", "canceled"):
            return None
        return self.submit(old.kind, old.title, old.fn, old.meta)

    def clear(self) -> list[str]:
        removed = [j.id for j in self.jobs.values() if j.status in ("done", "failed", "canceled")]
        for jid in removed:
            self.jobs.pop(jid, None)
            self._last_emit.pop(jid, None)
        self._broadcast({"type": "removed", "ids": removed})
        return removed

    def snapshot(self) -> list[dict]:
        return [j.public() for j in self.jobs.values()]

    # ---- events --------------------------------------------------------- #
    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=2000)
        self._listeners.append((asyncio.get_running_loop(), q))
        return q

    @property
    def listeners(self) -> int:
        """Open UI pages (each holds one /api/events stream)."""
        return len(self._listeners)

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._listeners = [(lp, lq) for lp, lq in self._listeners if lq is not q]

    def emit(self, job: Job, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self._last_emit.get(job.id, 0) < EMIT_INTERVAL:
            return
        self._last_emit[job.id] = now
        self._broadcast({"type": "job", "job": job.public()})

    def _broadcast(self, event: dict) -> None:
        for loop, q in list(self._listeners):
            try:
                loop.call_soon_threadsafe(_put, q, event)
            except RuntimeError:  # loop closed
                self.unsubscribe(q)


def _put(q: asyncio.Queue, event: dict) -> None:
    try:
        q.put_nowait(event)
    except asyncio.QueueFull:
        pass
