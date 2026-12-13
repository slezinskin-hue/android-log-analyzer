"""Imported test runs on disk: ``ALA_HOME/testruns/<id>/`` with ``run.json`` and ``logs/``.

Importing copies the ``test_result.xml`` and the log files Tradefed recorded for failed tests
(logcat, bugreport) when they are among the given files, folders or zips, so the logs can be
analyzed and shown next to the failure.
"""

from __future__ import annotations

import json
import re
import secrets
import shutil
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

from ala.testlab.results import (
    Failure,
    LoggedFile,
    ResultError,
    TestRun,
    find_result,
    iter_files,
    parse_result,
)
from ala.workspace import data_dir

RUN_FILE = "run.json"
_ID = re.compile(r"^[A-Za-z0-9_.-]+$")
_UNSAFE = re.compile(r"[^A-Za-z0-9_.#-]+")
ANALYZED_KINDS = ("logcat", "bugreport")
MAX_LOG_BYTES = 2 * 1024**3


def runs_dir(root: Path | None = None) -> Path:
    path = root or data_dir() / "testruns"
    path.mkdir(parents=True, exist_ok=True)
    return path


class RunStore:
    def __init__(self, root: Path | None = None) -> None:
        self.root = runs_dir(root)

    # -- import ---------------------------------------------------------------------------

    def import_paths(self, paths: list[Path]) -> tuple[str, TestRun]:
        """Find the result among ``paths``, copy it and the failures' logs into a new run."""
        result_name: str | None = None
        data: bytes | None = None
        errors: list[str] = []
        for p in paths:
            try:
                result_name, data = find_result(p)
                break
            except ResultError as exc:
                errors.append(str(exc))
        if data is None or result_name is None:
            raise ResultError("; ".join(errors) or "nothing to import")
        import io

        run = parse_result(io.BytesIO(data))
        run_id = self._new_id(run)
        folder = self.root / run_id
        (folder / "logs").mkdir(parents=True)
        (folder / "test_result.xml").write_bytes(data)
        self._copy_logs(run, paths, folder / "logs")
        meta = {
            "id": run_id,
            "imported_at": datetime.now().isoformat(timespec="seconds"),
            "source": [p.name for p in paths],
            "result_file": result_name,
            "session_id": None,
            "run": run.to_dict(),
        }
        self._write(folder, meta)
        return run_id, run

    def _new_id(self, run: TestRun) -> str:
        suite = _UNSAFE.sub("_", (run.suite.get("name") or "suite").lower())
        return f"{datetime.now():%Y%m%d-%H%M%S}-{suite}-{secrets.token_hex(2)}"

    def _copy_logs(self, run: TestRun, paths: list[Path], target: Path) -> None:
        """Copy each failure's logs and record the stored name.

        Logs are matched by the file name the result refers to (<Logcat>, <BugReport>). CTS 14
        r14 (OmniLab ATS console) writes no such references, but still saves the files as
        ``<Class>#<method>-<serial>-logcat-on-failure_<n>.txt``: those are matched by the test
        name at the start of the file name.
        """
        by_test = {f"{f.test_case}#{f.test}": f for f in run.failures}
        if not by_test:
            return
        for base, _, _ in iter_files(paths):
            kind = _log_kind(base)
            if kind is None or "#" not in base:
                continue
            for test, f in by_test.items():
                if base.startswith((test + "-", test + "_")) and not any(
                    lf.kind == kind for lf in f.logs
                ):
                    f.logs.append(LoggedFile(kind, base, base))
        wanted: dict[str, list[tuple[Failure, int]]] = {}
        for f in run.failures:
            for i, lf in enumerate(f.logs):
                for key in _candidates(lf.url, lf.name):
                    wanted.setdefault(key, []).append((f, i))
        if not wanted:
            return
        used: set[str] = set()
        total = 0
        for base, container, member in iter_files(paths):
            hits = wanted.get(base)
            if not hits:
                continue
            for failure, i in hits:
                lf = failure.logs[i]
                if lf.stored:
                    continue
                name = _stored_name(lf.kind, base, used)
                size = _copy(container, member, target / name)
                total += size
                lf.stored = name
                used.add(name)
                if total > MAX_LOG_BYTES:
                    return

    # -- reading --------------------------------------------------------------------------

    def folder(self, run_id: str) -> Path:
        if not _ID.match(run_id) or not (self.root / run_id / RUN_FILE).is_file():
            raise ResultError(f"unknown test run {run_id}")
        return self.root / run_id

    def meta(self, run_id: str) -> dict[str, Any]:
        data: dict[str, Any] = json.loads(
            (self.folder(run_id) / RUN_FILE).read_text(encoding="utf-8")
        )
        return data

    def load(self, run_id: str) -> TestRun:
        return TestRun.from_dict(self.meta(run_id)["run"])

    def set_meta(self, run_id: str, key: str, value: Any) -> None:
        meta = self.meta(run_id)
        meta[key] = value
        self._write(self.folder(run_id), meta)

    def set_session(self, run_id: str, session_id: str | None) -> None:
        meta = self.meta(run_id)
        meta["session_id"] = session_id
        self._write(self.folder(run_id), meta)

    def log_files(self, run_id: str) -> list[Path]:
        """Copied logs worth analyzing (logcat, bugreport), in failure order."""
        folder = self.folder(run_id) / "logs"
        run = self.load(run_id)
        seen: list[Path] = []
        for f in run.failures:
            for lf in f.logs:
                if lf.stored and lf.kind in ANALYZED_KINDS:
                    p = folder / lf.stored
                    if p.is_file() and p not in seen:
                        seen.append(p)
        return seen

    def list(self) -> list[dict[str, Any]]:
        items = []
        for folder in sorted(self.root.iterdir(), reverse=True):
            if not (folder / RUN_FILE).is_file():
                continue
            try:
                meta = json.loads((folder / RUN_FILE).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            items.append(summary_of(meta))
        return items

    @staticmethod
    def _write(folder: Path, meta: dict[str, Any]) -> None:
        (folder / RUN_FILE).write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")


def summary_of(meta: dict[str, Any]) -> dict[str, Any]:
    """The short form of a stored run (lists)."""
    run = meta["run"]
    build = run.get("build", {})
    attrs = run.get("attributes", {})
    return {
        "id": meta["id"],
        "imported_at": meta.get("imported_at"),
        "source": meta.get("source", []),
        "session_id": meta.get("session_id"),
        "retry_of": meta.get("retry_of"),
        "suite": run.get("suite", {}),
        "plan": run.get("suite", {}).get("plan"),
        "command_line": attrs.get("command_line_args", ""),
        "start": attrs.get("start_display"),
        "devices": attrs.get("devices", ""),
        "device": build.get("build_model") or build.get("build_product") or "",
        "fingerprint": build.get("build_fingerprint", ""),
        "summary": run.get("summary", {}),
        "modules": len(run.get("modules", [])),
        "failures": len(run.get("failures", [])),
    }


def _log_kind(name: str) -> str | None:
    lower = name.lower()
    if "logcat" in lower:
        return "logcat"
    if "bugreport" in lower:
        return "bugreport"
    return None


def _candidates(url: str, key: str) -> list[str]:
    """File names under which a logged file may be found among the imported files."""
    out = []
    base = re.split(r"[\\/]", url.rstrip("/\\"))[-1] if url else ""
    for name in (base, key):
        if name:
            out.append(name)
            for ext in (".txt", ".txt.gz", ".gz", ".zip"):
                if not name.endswith(ext):
                    out.append(name + ext)
    return out


def _stored_name(kind: str, base: str, used: set[str]) -> str:
    """Short (Windows paths are limited to 260 characters), keeping the extension the
    analyzer needs (.gz, .zip)."""
    lower = base.lower()
    ext = next((e for e in (".txt.gz", ".gz", ".zip", ".txt") if lower.endswith(e)), ".txt")
    n = len(used) + 1
    name = f"{n:04d}-{kind}{ext}"
    while name in used:
        n += 1
        name = f"{n:04d}-{kind}{ext}"
    return name


def _copy(container: Path, member: str | None, target: Path) -> int:
    if member is None:
        shutil.copyfile(container, target)
    else:
        with zipfile.ZipFile(container) as zf, zf.open(member) as src, target.open("wb") as out:
            shutil.copyfileobj(src, out, length=1024 * 1024)
    return target.stat().st_size
