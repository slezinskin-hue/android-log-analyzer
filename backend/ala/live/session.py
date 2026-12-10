"""Live analysis of a device over adb: logcat stream, periodic dumpsys, recording.

Everything is recorded in the session folder (``logcat.txt``, ``dumpsys/``, ``getprop.txt``)
so a live session can later be reopened like a file. Line numbers in findings refer to
``logcat.txt``.
"""

from __future__ import annotations

import json
import re
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, TextIO

from ala.analyzers import AnalysisContext, Analyzer, default_analyzers
from ala.correlate import correlate
from ala.engine import merge_findings
from ala.live.adb import AdbError, AdbLike, LineStream, ReadOnlyViolationError, ensure_read_only
from ala.model import DumpsysSection, Finding, InputFile, Session, SourceKind
from ala.normalize import Normalizer
from ala.parsers.dumpsys import parse_section
from ala.parsers.logcat import LogcatParser, ParseStats
from ala.parsers.props import parse_getprop
from ala.report.data import report_data
from ala.store import Store

RECORDING = "logcat.txt"
LOGCAT_FORMAT = "threadtime"  # adb logcat -v threadtime -v year
DEFAULT_DUMPSYS = ("meminfo", "cpuinfo")
DEDUP_WINDOW = 300_000  # lines remembered to drop the buffer replay after a reconnect
_SERVICE = re.compile(r"^[A-Za-z0-9_.-]+(?: [A-Za-z0-9_.,:=+-]+)*$")


@dataclass(slots=True)
class LiveOptions:
    dumpsys_services: list[str] = field(default_factory=lambda: list(DEFAULT_DUMPSYS))
    dumpsys_interval_s: float = 60.0
    tick_s: float = 1.0
    findings_every_s: float = 2.0
    reconnect_delay_s: float = 2.0

    def __post_init__(self) -> None:
        for svc in self.dumpsys_services:
            if not _SERVICE.match(svc):
                raise ValueError(f"invalid dumpsys service {svc!r}")
            try:
                ensure_read_only(["shell", "dumpsys", *svc.split()])
            except ReadOnlyViolationError as exc:
                raise ValueError(str(exc)) from None
        if self.dumpsys_interval_s < 5:
            raise ValueError("dumpsys interval must be at least 5 s")


@dataclass(frozen=True, slots=True)
class Snapshot:
    time: str  # host wall clock, ISO
    service: str
    file: str  # relative to the session folder
    size: int
    error: str | None = None


@dataclass(frozen=True, slots=True)
class Gap:
    time: str
    after_line: int
    reason: str


FindingCallback = Callable[[Finding], None]


class LiveSession:
    def __init__(
        self,
        adb: AdbLike,
        serial: str,
        directory: Path,
        session_id: str,
        options: LiveOptions | None = None,
        on_finding: FindingCallback | None = None,
        analyzers: list[Analyzer] | None = None,
    ) -> None:
        self.adb = adb
        self.serial = serial
        self.directory = directory
        self.id = session_id
        self.options = options or LiveOptions()
        self.on_finding = on_finding

        self.session = Session(id=session_id)
        self.session.inputs.append(
            InputFile(path=RECORDING, kind=SourceKind.LOGCAT, format=LOGCAT_FORMAT)
        )
        self.store = Store(directory / "session.duckdb")
        self.state = "created"
        self.error: str | None = None
        self.started_at: str | None = None
        self.stopped_at: str | None = None
        self.lines = 0
        self.version = 0
        self.snapshots: list[Snapshot] = []
        self.gaps: list[Gap] = []

        self._analyzers = analyzers or default_analyzers()
        self._by_tag: dict[str, list[Analyzer]] = {}
        self._for_all: list[Analyzer] = []
        for a in self._analyzers:
            if a.tag_filter is None:
                self._for_all.append(a)
            else:
                for tag in a.tag_filter:
                    self._by_tag.setdefault(tag, []).append(a)
        self._parser = LogcatParser()
        self._stats = ParseStats()
        self._feeder = self._parser.feeder(RECORDING, LOGCAT_FORMAT, self._stats)
        self._normalizer = Normalizer()
        self._normalizer.start_file(time.time())
        self._writer = self.store.writer(batch_size=20_000)

        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._stream: LineStream | None = None
        self._recording: TextIO | None = None
        self._recent: deque[int] = deque(maxlen=DEDUP_WINDOW)
        self._recent_set: set[int] = set()
        self._dirty = False
        self._last_findings = 0.0
        self._rate_samples: deque[tuple[float, int]] = deque(maxlen=10)
        self._known: dict[str, int] = {}

    # -- lifecycle -----------------------------------------------------------------------

    def start(self) -> None:
        self.state = "connecting"
        self.started_at = _now()
        self._recording = (self.directory / RECORDING).open("a", encoding="utf-8", newline="\n")
        for target, name in (
            (self._read_logcat, "logcat"),
            (self._tick, "tick"),
            (self._collect_dumpsys, "dumpsys"),
        ):
            thread = threading.Thread(target=target, name=f"ala-{name}-{self.id}", daemon=True)
            thread.start()
            self._threads.append(thread)

    def stop(self) -> None:
        if self._stop.is_set():
            return
        self._stop.set()
        stream = self._stream
        if stream is not None:
            stream.close()
        for thread in self._threads:
            thread.join(timeout=10)
        with self._lock:
            self._writer.flush()
            self._recompute()
            if self._recording is not None:
                self._recording.close()
            self.state = "stopped"
            self.stopped_at = _now()
            self._write_meta()

    def close(self) -> None:
        self.stop()
        self.store.close()

    def refresh_findings(self) -> list[Finding]:
        """Findings for everything received so far (not only up to the last periodic update)."""
        changed: list[Finding] = []
        with self._lock:
            if not self._stop.is_set():
                self._writer.flush()
                changed = self._recompute()
            findings = list(self.session.findings)
        if self.on_finding is not None:  # what the next periodic update would have reported
            for f in changed:
                self.on_finding(f)
        return findings

    def wait(self, timeout: float | None = None) -> bool:
        """Wait until the session stops; True if it has."""
        return self._stop.wait(timeout)

    # -- logcat --------------------------------------------------------------------------

    def _read_logcat(self) -> None:
        self._read_getprop()
        connections = 0
        while not self._stop.is_set():
            self.state = "connecting" if connections == 0 else "reconnecting"
            try:
                stream = self.adb.logcat(self.serial)
            except AdbError as exc:
                self.error = str(exc)
                self._stop.wait(self.options.reconnect_delay_s)
                continue
            self._stream = stream
            replay = connections > 0
            connections += 1
            self.state = "streaming"
            self.error = None
            got = 0
            try:
                for raw in stream:
                    if self._stop.is_set():
                        break
                    got += 1
                    self._handle(raw.rstrip("\r\n"), replay)
            except (OSError, ValueError) as exc:  # pipe closed while stopping
                if not self._stop.is_set():
                    self.error = str(exc)
            finally:
                stream.close()
                self._stream = None
            if self._stop.is_set():
                break
            if got == 0:
                self.error = (
                    "logcat ended without output: is the device connected and authorized? "
                    "(adb devices)"
                )
            self.gaps.append(Gap(_now(), self.lines, "logcat stream ended (device disconnected?)"))
            self.state = "reconnecting"
            self._stop.wait(self.options.reconnect_delay_s)

    def _handle(self, line: str, replay: bool) -> None:
        h = hash(line)
        if replay and h in self._recent_set:
            return  # buffer replayed after reconnecting
        if len(self._recent) == self._recent.maxlen:
            self._recent_set.discard(self._recent[0])
        self._recent.append(h)
        self._recent_set.add(h)

        assert self._recording is not None
        self._recording.write(line + "\n")
        with self._lock:
            self.lines += 1
            entry = self._feeder.feed(line, self.lines)
            if entry is None:
                return
            self._normalizer.process(entry)
            self._writer.add(entry)
            for a in self._by_tag.get(entry.tag, ()):
                a.feed(entry)
            for a in self._for_all:
                a.feed(entry)
            self._dirty = True

    # -- periodic work -------------------------------------------------------------------

    def _tick(self) -> None:
        while not self._stop.wait(self.options.tick_s):
            new: list[Finding] = []
            with self._lock:
                self._writer.flush()
                if self._recording is not None:
                    self._recording.flush()
                self._rate_samples.append((time.monotonic(), self.lines))
                due = time.monotonic() - self._last_findings >= self.options.findings_every_s
                if self._dirty and due:
                    new = self._recompute()
            if self.on_finding is not None:
                for f in new:
                    self.on_finding(f)

    def _recompute(self) -> list[Finding]:
        """Rebuild findings from the analyzers' state; returns new or grown findings."""
        n = self._normalizer
        s = self.session
        s.boots = list(n.boots)
        s.clock_jumps = list(n.clock_jumps)
        s.clock = n.clock
        s.start_ts_ns, s.end_ts_ns = n.start_ts_ns, n.end_ts_ns
        s.entry_count = n.entry_count
        info = s.inputs[0]
        info.lines_total = self._stats.lines_total
        info.lines_parsed = self._stats.parsed
        info.lines_continuation = self._stats.continuation
        info.lines_skipped = self._stats.skipped + self._stats.separators

        self.store.apply_process_names(n.pid_names)
        ctx = AnalysisContext(session=s, store=self.store)
        findings: list[Finding] = []
        for a in self._analyzers:
            findings.extend(a.finalize(ctx))
        s.findings = merge_findings(findings)
        s.timeline = sorted(ctx.timeline, key=lambda ev: ev.ts_ns)
        correlate(s)
        self._dirty = False
        self._last_findings = time.monotonic()

        changed = [f for f in s.findings if self._known.get(f.id) != f.count]
        if changed:
            self.version += 1
        self._known = {f.id: f.count for f in s.findings}
        return changed

    def _read_getprop(self) -> None:
        try:
            text = self.adb.getprop(self.serial)
        except AdbError as exc:
            self.error = f"getprop: {exc}"
            return
        (self.directory / "getprop.txt").write_text(text, encoding="utf-8")
        props = parse_getprop(text)
        d = self.session.device
        d.build_fingerprint = props.get("ro.build.fingerprint")
        d.manufacturer = props.get("ro.product.manufacturer")
        d.model = props.get("ro.product.model")
        d.android_version = props.get("ro.build.version.release")
        sdk = props.get("ro.build.version.sdk", "")
        d.sdk_int = int(sdk) if sdk.isdigit() else None
        d.timezone = props.get("persist.sys.timezone")

    def _collect_dumpsys(self) -> None:
        services = self.options.dumpsys_services
        if not services:
            return
        folder = self.directory / "dumpsys"
        folder.mkdir(exist_ok=True)
        while not self._stop.is_set():
            for service in services:
                if self._stop.is_set():
                    return
                stamp = datetime.now()
                name = f"{stamp:%Y%m%d-%H%M%S}_{service.replace(' ', '_')}.txt"
                try:
                    text = self.adb.dumpsys(self.serial, service)
                    error = None
                except AdbError as exc:
                    text, error = "", str(exc)
                if not error:
                    (folder / name).write_text(text, encoding="utf-8")
                    self._add_section(service, f"dumpsys/{name}", text, stamp)
                self.snapshots.append(
                    Snapshot(
                        stamp.isoformat(timespec="seconds"),
                        service,
                        f"dumpsys/{name}" if not error else "",
                        len(text),
                        error,
                    )
                )
            self._stop.wait(self.options.dumpsys_interval_s)

    def _add_section(self, service: str, file: str, text: str, stamp: datetime) -> None:
        section = DumpsysSection(
            service=service,
            raw_text=text.rstrip("\n"),
            source_file=file,
            start_line=1,
            end_line=max(1, text.count("\n")),
            time=stamp.isoformat(sep=" ", timespec="seconds"),
        )
        parse_section(section)
        with self._lock:
            self.session.dumpsys.append(section)
            self.store.add_dumpsys(section)
            self._dirty = True

    # -- views ---------------------------------------------------------------------------

    def line_rate(self) -> float:
        samples = list(self._rate_samples)
        if len(samples) < 2:
            return 0.0
        (t0, n0), (t1, n1) = samples[0], samples[-1]
        return (n1 - n0) / (t1 - t0) if t1 > t0 else 0.0

    def status(self) -> dict[str, Any]:
        d = self.session.device
        return {
            "id": self.id,
            "kind": "live",
            "serial": self.serial,
            "state": self.state,
            "error": self.error,
            "started_at": self.started_at,
            "stopped_at": self.stopped_at,
            "lines": self.lines,
            "rate": round(self.line_rate(), 1) if self.state != "stopped" else 0.0,
            "findings": len(self.session.findings),
            "version": self.version,
            "gaps": [asdict(g) for g in self.gaps],
            "snapshots": len(self.snapshots),
            "sections": len(self.session.dumpsys),
            "dumpsys_services": self.options.dumpsys_services,
            "dumpsys_interval_s": self.options.dumpsys_interval_s,
            "directory": str(self.directory),
            "device": {
                "model": d.model,
                "manufacturer": d.manufacturer,
                "android_version": d.android_version,
                "build_fingerprint": d.build_fingerprint,
                "timezone": d.timezone,
            },
        }

    def report(self) -> dict[str, Any]:
        with self._lock:
            return report_data(self.session, self.store)

    def snapshot_list(self) -> list[dict[str, Any]]:
        return [
            {"time": s.time, "service": s.service, "file": s.file, "size": s.size, "error": s.error}
            for s in self.snapshots
        ]

    def _write_meta(self) -> None:
        meta = {
            "status": self.status(),
            "report": report_data(self.session, self.store),
            "snapshots": self.snapshot_list(),
        }
        (self.directory / "meta.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
        )


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")
