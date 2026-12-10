"""Native crash reports: tombstone files and the ``DEBUG`` dump that crash_dump writes to logcat.

Both use the same lines, so the same ``apply_line`` builds a ``Tombstone`` from either.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ala.model import Level, LogEntry
from ala.timefmt import wall_to_ns

DUMP_START = "*** *** ***"
PID_LINE = re.compile(
    r"pid: (?P<pid>\d+)(?:, tid: (?P<tid>\d+), name: (?P<thread>.*?))?\s+>>> (?P<name>\S+) <<<"
)
SIGNAL_LINE = re.compile(
    r"signal (?P<signo>\d+) \((?P<sig>\w+)\)(?:, code -?\d+(?: \((?P<code>[^)]*)\))?)?"
    r"(?:, fault addr (?P<addr>\S+))?"
)
ABORT = re.compile(r"Abort message: '(?P<msg>.*)'")
FINGERPRINT = re.compile(r"Build fingerprint: '(?P<fp>[^']+)'")
FRAME = re.compile(
    r"#(?P<n>\d+) pc (?P<pc>[0-9a-fA-F]+)\s+(?P<lib>\S+)"
    r"(?: \((?P<func>.+?)\))?(?: \(BuildId: [^)]*\))?\s*$"
)
TIMESTAMP = re.compile(
    r"^(?:Timestamp: |Crash time: ')"  # debuggerd / xCrash-style reports
    r"(?P<y>\d{4})-(?P<mo>\d\d)-(?P<d>\d\d)[ T](?P<h>\d\d):(?P<mi>\d\d):(?P<s>\d\d)"
    r"(?:\.(?P<frac>\d+))?"
)
CRASH_TYPE = re.compile(r"^Crash type: '(?P<type>\w+)'")
MAX_FRAMES = 64


@dataclass(slots=True)
class Tombstone:
    pid: int | None = None
    tid: int | None = None
    name: str | None = None
    thread: str | None = None
    signal: str | None = None
    code: str | None = None
    addr: str | None = None
    abort: str | None = None
    fingerprint: str | None = None
    time: str | None = None
    ts_ns: int | None = None
    frames: list[tuple[str, str | None]] = field(default_factory=list)  # (lib, function)
    source_file: str | None = None
    first_line: int | None = None
    last_line: int | None = None
    done: bool = False  # the first backtrace ended (later ones belong to other threads)
    crash_type: str | None = None  # some app crash reporters write java/anr reports too

    def apply_line(self, line: str) -> None:
        """Take what a single report line says (already stripped of any logcat header)."""
        text = line.strip()
        if (m := PID_LINE.search(text)) and self.pid is None:
            self.pid = int(m["pid"])
            self.tid = int(m["tid"]) if m["tid"] else None
            self.name, self.thread = m["name"], m["thread"]
        elif (m := CRASH_TYPE.match(text)) and self.crash_type is None:
            self.crash_type = m["type"].lower()
        elif (m := SIGNAL_LINE.match(text)) and self.signal is None:
            self.signal, self.code, self.addr = m["sig"], m["code"], m["addr"]
        elif m := ABORT.search(text):
            self.abort = m["msg"]
        elif m := FINGERPRINT.search(text):
            self.fingerprint = self.fingerprint or m["fp"]
        elif (m := TIMESTAMP.match(text)) and self.time is None:
            frac = m["frac"] or "0"
            self.time = f"{m['y']}-{m['mo']}-{m['d']} {m['h']}:{m['mi']}:{m['s']}.{frac[:3]:0<3}"
            try:
                self.ts_ns = wall_to_ns(
                    int(m["y"]),
                    int(m["mo"]),
                    int(m["d"]),
                    int(m["h"]),
                    int(m["mi"]),
                    int(m["s"]),
                    frac,
                )
            except ValueError:
                self.ts_ns = None
        elif (m := FRAME.match(text)) and not self.done and len(self.frames) < MAX_FRAMES:
            if m["n"] == "00" and self.frames:
                self.done = True
                return
            func = m["func"]
            if func and func.startswith("BuildId"):
                func = None
            self.frames.append((m["lib"], func.split("+", 1)[0] if func else None))

    def as_dict(self) -> dict[str, Any]:
        return {
            "pid": self.pid,
            "tid": self.tid,
            "name": self.name,
            "thread": self.thread,
            "signal": self.signal,
            "abort": self.abort,
            "time": self.time,
            "frames": [f"{lib} ({func})" if func else lib for lib, func in self.frames[:10]],
            "source_file": self.source_file,
            "line": self.first_line,
        }


def parse_tombstone(text: str, source_file: str, first_line: int = 1) -> Tombstone | None:
    """Parse a tombstone file (or a section with one); ``None`` if it is not one."""
    t = Tombstone(source_file=source_file, first_line=first_line)
    started = False
    lines = text.splitlines()
    for offset, line in enumerate(lines):
        if not started:
            if DUMP_START in line or line.startswith(("Build fingerprint:", "pid: ")):
                started = True
            else:
                continue
        t.apply_line(line)
        t.last_line = first_line + offset
    if t.pid is None and t.signal is None:
        return None
    if t.crash_type not in (None, "native"):
        return None  # a Java crash or ANR report, not a native crash
    return t


def java_report_entries(text: str, source_file: str, group_id: int) -> list[LogEntry]:
    """A crash reporter's ``java stacktrace:`` block as ``AndroidRuntime`` log entries.

    The entries look like the FATAL EXCEPTION block in logcat, so the Java crash analyzer
    handles them; line numbers point into the report file.
    """
    lines = text.splitlines()
    report = Tombstone()
    start = None
    for i, line in enumerate(lines):
        if line.strip() == "java stacktrace:":
            start = i
            break
        report.apply_line(line)
    if start is None or report.pid is None:
        return []
    ts = report.time or ""

    def entry(message: str, line_no: int) -> LogEntry:
        return LogEntry(
            ts_raw=ts,
            level=Level.ERROR,
            tag="AndroidRuntime",
            message=message,
            source_file=source_file,
            line_no=line_no,
            pid=report.pid,
            tid=report.tid,
            group_id=group_id,
        )

    out = [
        entry(f"FATAL EXCEPTION: {report.thread or 'main'}", start + 1),
        entry(f"Process: {report.name or report.pid}, PID: {report.pid}", start + 1),
    ]
    for i in range(start + 1, len(lines)):
        if not lines[i].strip():
            break
        out.append(entry(lines[i], i + 1))
    return out if len(out) > 2 else []
