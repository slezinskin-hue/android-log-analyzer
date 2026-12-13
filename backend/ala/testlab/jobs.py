"""Long Test Lab jobs on the Linux host: downloading a suite, running Tradefed.

One job at a time: Tradefed cannot run two invocations of the same suite on one host, and a
10 GB download next to a test run helps nobody. The job reads the process output line by line,
keeps the last lines for the UI, and works out a progress value and a stage from them.
"""

from __future__ import annotations

import re
import subprocess
import threading
import time
from collections import deque
from collections.abc import Callable
from datetime import datetime
from typing import Any

MAX_LINES = 3000

LineHook = Callable[["Job", str], None]
DoneHook = Callable[["Job"], None]


class JobError(RuntimeError):
    """A job cannot be started (message meant for the user)."""


class Job:
    def __init__(
        self,
        job_id: str,
        kind: str,
        title: str,
        command: str,
        start: Callable[[], subprocess.Popen[str]],
        on_line: LineHook | None = None,
        on_done: DoneHook | None = None,
    ) -> None:
        self.id = job_id
        self.kind = kind  # download, run
        self.title = title
        self.command = command  # shown to the user: what is executed on the Linux host
        self.state = "running"  # running, done, failed, stopped
        self.stage = ""
        self.progress: float | None = None  # 0..1 when known
        self.error: str | None = None
        self.result: dict[str, Any] = {}
        self.started_at = datetime.now().isoformat(timespec="seconds")
        self.finished_at: str | None = None
        self.exit_code: int | None = None
        self.lines: deque[str] = deque(maxlen=MAX_LINES)
        self.line_count = 0
        self._start = start
        self._on_line = on_line
        self._on_done = on_done
        self._proc: subprocess.Popen[str] | None = None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name=f"ala-job-{job_id}", daemon=True)
        self._t0 = time.monotonic()

    def start(self) -> None:
        self._thread.start()

    def join(self, timeout: float | None = None) -> None:
        self._thread.join(timeout)

    @property
    def active(self) -> bool:
        return self.state == "running"

    def stop(self) -> None:
        self._stop.set()
        proc = self._proc
        if proc is not None and proc.poll() is None:
            proc.terminate()

    def _run(self) -> None:
        try:
            self._proc = self._start()
            assert self._proc.stdout is not None
            for raw in self._proc.stdout:
                line = raw.rstrip("\r\n")
                self.lines.append(line)
                self.line_count += 1
                if self._on_line:
                    self._on_line(self, line)
            self.exit_code = self._proc.wait()
            if self._stop.is_set():
                self.state = "stopped"
            elif self.exit_code != 0:
                self.state = "failed"
                self.error = self.error or f"exit code {self.exit_code}"
            else:
                self.state = "done"
            if self._on_done and self.state != "stopped":
                self._on_done(self)  # may change state, e.g. a result imported after a failure
        except Exception as exc:  # reported to the UI, never raised in the worker thread
            self.state = "failed"
            self.error = f"{type(exc).__name__}: {exc}"
        finally:
            self.finished_at = datetime.now().isoformat(timespec="seconds")

    def status(self, tail: int = 200) -> dict[str, Any]:
        lines = list(self.lines)
        return {
            "id": self.id,
            "kind": self.kind,
            "title": self.title,
            "command": self.command,
            "state": self.state,
            "stage": self.stage,
            "progress": self.progress,
            "error": self.error,
            "result": self.result,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "elapsed_s": round(time.monotonic() - self._t0),
            "exit_code": self.exit_code,
            "line_count": self.line_count,
            "lines": lines[-tail:] if tail else lines,
        }


class JobManager:
    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._n = 0

    def start(
        self,
        kind: str,
        title: str,
        command: str,
        start: Callable[[], subprocess.Popen[str]],
        on_line: LineHook | None = None,
        on_done: DoneHook | None = None,
    ) -> Job:
        with self._lock:
            busy = next((j for j in self._jobs.values() if j.active), None)
            if busy is not None:
                raise JobError(f"another Test Lab job is running: {busy.title} (stop it first)")
            self._n += 1
            job_id = f"{datetime.now():%Y%m%d-%H%M%S}-{kind}-{self._n}"
            job = Job(job_id, kind, title, command, start, on_line, on_done)
            self._jobs[job_id] = job
        job.start()
        return job

    def get(self, job_id: str) -> Job:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise JobError(f"unknown job {job_id}")
        return job

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            jobs = list(self._jobs.values())
        return [j.status(tail=0) | {"lines": []} for j in reversed(jobs)]

    def stop_all(self) -> None:
        with self._lock:
            jobs = list(self._jobs.values())
        for j in jobs:
            if j.active:
                j.stop()


PERCENT = re.compile(r"(\d{1,3})%")
