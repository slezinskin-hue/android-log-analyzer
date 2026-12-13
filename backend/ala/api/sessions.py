"""Sessions served by the API: analyzed files, live devices, and sessions reopened from disk."""

from __future__ import annotations

import json
import shutil
import threading
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any, BinaryIO, Protocol

from ala.engine import AnalysisResult, analyze
from ala.live import Adb, AdbLike, LiveOptions, LiveSession
from ala.report.data import report_data
from ala.store import Store
from ala.workspace import new_session_dir, sessions_dir

META = "meta.json"


class SessionError(Exception):
    """A request about a session that cannot be served (message meant for the user)."""


class SessionHandle(Protocol):
    id: str
    directory: Path

    @property
    def store(self) -> Store | None: ...

    def status(self) -> dict[str, Any]: ...

    def report(self) -> dict[str, Any] | None: ...

    def snapshot_list(self) -> list[dict[str, Any]]: ...

    def stop(self) -> None: ...

    def close(self) -> None: ...


class FileSession:
    """Uploaded files analyzed in a background thread."""

    def __init__(self, session_id: str, directory: Path, files: list[Path]) -> None:
        self.id = session_id
        self.directory = directory
        self.files = files
        self.state = "analyzing"
        self.error: str | None = None
        self.progress_lines = 0
        self.created_at = _now()
        self.result: AnalysisResult | None = None
        self._report: dict[str, Any] | None = None
        self._thread = threading.Thread(target=self._run, name=f"ala-analyze-{session_id}")
        self._thread.daemon = True

    def start(self) -> None:
        self._thread.start()

    def join(self) -> None:
        self._thread.join()

    def _run(self) -> None:
        def progress(_name: str, n: int) -> None:
            self.progress_lines = n

        try:
            self.result = analyze(
                self.files, db_path=self.directory / "session.duckdb", progress=progress
            )
            self._report = report_data(self.result.session, self.result.store)
            self.progress_lines = self.result.session.entry_count
            self.state = "ready"
            _write_meta(self.directory, self.status(), self._report, [])
        except Exception as exc:  # reported to the UI, not raised in a worker thread
            self.state = "error"
            self.error = f"{type(exc).__name__}: {exc}"

    @property
    def store(self) -> Store | None:
        return self.result.store if self.result is not None else None

    def status(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": "file",
            "state": self.state,
            "error": self.error,
            "created_at": self.created_at,
            "files": [f.name for f in self.files],
            "lines": self.progress_lines,
            "findings": len(self._report["findings"]) if self._report else 0,
            "version": 1 if self._report else 0,
            "snapshots": len(self.result.session.dumpsys) if self.result else 0,
            "directory": str(self.directory),
        }

    def report(self) -> dict[str, Any] | None:
        return self._report

    def snapshot_list(self) -> list[dict[str, Any]]:
        return []

    def stop(self) -> None:
        return None

    def close(self) -> None:
        self._thread.join(timeout=1)
        if self.result is not None:
            self.result.close()


class LiveHandle:
    """Adapter giving a ``LiveSession`` the common handle interface."""

    def __init__(self, live: LiveSession) -> None:
        self.live = live
        self.id = live.id
        self.directory = live.directory
        self.created_at = _now()

    @property
    def store(self) -> Store | None:
        return self.live.store

    def status(self) -> dict[str, Any]:
        return {**self.live.status(), "created_at": self.created_at}

    def report(self) -> dict[str, Any] | None:
        return self.live.report()

    def snapshot_list(self) -> list[dict[str, Any]]:
        return self.live.snapshot_list()

    def stop(self) -> None:
        self.live.stop()

    def close(self) -> None:
        self.live.close()


class StoredSession:
    """A finished session reopened from its folder (after a server restart)."""

    def __init__(self, directory: Path) -> None:
        meta = json.loads((directory / META).read_text(encoding="utf-8"))
        self.id = directory.name
        self.directory = directory
        self._status: dict[str, Any] = {**meta["status"], "state": "stopped"}
        if meta["status"].get("kind") == "file":
            self._status["state"] = "ready"
        self._report: dict[str, Any] = meta["report"]
        self._snapshots: list[dict[str, Any]] = meta.get("snapshots", [])
        self._store = Store(directory / "session.duckdb")

    @property
    def store(self) -> Store | None:
        return self._store

    def status(self) -> dict[str, Any]:
        return self._status

    def report(self) -> dict[str, Any] | None:
        return self._report

    def snapshot_list(self) -> list[dict[str, Any]]:
        return self._snapshots

    def stop(self) -> None:
        return None

    def close(self) -> None:
        self._store.close()


class SessionManager:
    def __init__(
        self,
        root: Path | None = None,
        adb_factory: Callable[[], AdbLike] = Adb,
    ) -> None:
        self.root = root
        self.adb_factory = adb_factory
        self._sessions: dict[str, SessionHandle] = {}
        self._lock = threading.Lock()

    def _new_dir(self, kind: str) -> tuple[str, Path]:
        if self.root is None:
            return new_session_dir(kind)
        session_id = f"{datetime.now():%Y%m%d-%H%M%S}-{kind}-{len(self._sessions):04d}"
        path = self.root / session_id
        path.mkdir(parents=True)
        return session_id, path

    @property
    def folder(self) -> Path:
        return self.root if self.root is not None else sessions_dir()

    def create_file_session(self, uploads: list[tuple[str, BinaryIO]]) -> SessionHandle:
        if not uploads:
            raise SessionError("no files uploaded")
        session_id, directory = self._new_dir("file")
        inputs = directory / "inputs"
        inputs.mkdir()
        paths: list[Path] = []
        for name, fh in uploads:
            safe = Path(name.replace("\\", "/")).name or "upload.txt"
            target = inputs / safe
            n = 1
            while target.exists():
                target = inputs / f"{target.stem}_{n}{target.suffix}"
                n += 1
            with target.open("wb") as out:
                shutil.copyfileobj(fh, out, length=1024 * 1024)
            paths.append(target)
        session = FileSession(session_id, directory, paths)
        with self._lock:
            self._sessions[session_id] = session
        session.start()
        return session

    def analyze_paths(
        self, paths: list[Path], kind: str = "file", wait: bool = False
    ) -> FileSession:
        """Analyze files already on disk (e.g. a test run's logs) in a new session."""
        if not paths:
            raise SessionError("no files to analyze")
        session_id, directory = self._new_dir(kind)
        session = FileSession(session_id, directory, paths)
        with self._lock:
            self._sessions[session_id] = session
        session.start()
        if wait:
            session.join()
        return session

    def start_live(self, serial: str, options: LiveOptions) -> SessionHandle:
        session_id, directory = self._new_dir("live")
        live = LiveSession(self.adb_factory(), serial, directory, session_id, options)
        handle = LiveHandle(live)
        with self._lock:
            self._sessions[session_id] = handle
        live.start()
        return handle

    def get(self, session_id: str) -> SessionHandle:
        with self._lock:
            handle = self._sessions.get(session_id)
            if handle is not None:
                return handle
            directory = self.folder / session_id
            if "/" in session_id or "\\" in session_id or not (directory / META).is_file():
                raise SessionError(f"unknown session {session_id}")
            stored = StoredSession(directory)
            self._sessions[session_id] = stored
            return stored

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            items = {sid: h.status() for sid, h in self._sessions.items()}
        for directory in self.folder.iterdir():
            if directory.name in items or not (directory / META).is_file():
                continue
            try:
                meta = json.loads((directory / META).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            status = meta.get("status", {})
            status["id"] = directory.name
            status["state"] = "ready" if status.get("kind") == "file" else "stopped"
            items[directory.name] = status
        return sorted(items.values(), key=lambda s: s.get("id", ""), reverse=True)

    def close_all(self) -> None:
        with self._lock:
            handles = list(self._sessions.values())
            self._sessions.clear()
        for h in handles:
            h.close()


def _write_meta(
    directory: Path,
    status: dict[str, Any],
    report: dict[str, Any],
    snapshots: list[dict[str, Any]],
) -> None:
    meta = {"status": status, "report": report, "snapshots": snapshots}
    (directory / META).write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")
