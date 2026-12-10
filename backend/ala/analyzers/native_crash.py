"""Native crashes: ``libc: Fatal signal``, the ``DEBUG`` dump in logcat and tombstone files.

The same crash usually shows up in several places (libc line, DEBUG dump, tombstone file);
they are merged by PID and time so it is reported once, with the richest details.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

from ala.analyzers.base import AnalysisContext, BaseAnalyzer
from ala.analyzers.common import (
    evidence,
    is_critical_process,
    normalize_numbers,
    process_base,
    ts_bounds,
)
from ala.model import Category, Evidence, Finding, LogEntry, Severity, TimelineEvent
from ala.parsers.tombstone import DUMP_START, Tombstone
from ala.timefmt import NS_PER_S

_FATAL = re.compile(
    r"Fatal signal (?P<signo>\d+) \((?P<sig>\w+)\)"
    r"(?:, code -?\d+(?: \((?P<code>[^)]*)\))?)?"
    r"(?:, fault addr (?P<addr>\S+))?"
    r".*? in tid (?P<tid>\d+) \((?P<thread>[^)]*)\), pid (?P<pid>\d+) \((?P<name>[^)]*)\)"
)
_LIBC_INTERNAL = frozenset({"libc.so", "libbase.so", "liblog.so"})
SAME_CRASH_NS = 120 * NS_PER_S

HINTS: dict[str, str] = {
    "SIGSEGV": "Invalid memory access: use-after-free, buffer overflow or a bad pointer.",
    "SIGABRT": (
        "The process aborted itself (abort, assert, CHECK, uncaught C++ exception). "
        "The reason is usually in the 'Abort message'."
    ),
    "SIGBUS": "Misaligned access or access to a memory-mapped file that was truncated.",
    "SIGILL": "Illegal instruction: wrong library architecture or corrupted code.",
    "SIGFPE": "Arithmetic error, e.g. integer division by zero.",
    "SIGSYS": "System call blocked by seccomp.",
    "SIGTRAP": "Trap (breakpoint, __builtin_trap) in native code.",
}
NULL_DEREF_HINT = "Null pointer dereference (fault address close to zero)."


@dataclass(slots=True)
class _Crash:
    report: Tombstone
    entries: list[LogEntry] = field(default_factory=list)  # log lines behind it
    files: list[Evidence] = field(default_factory=list)  # tombstone file ranges
    boot_id: int | None = None

    @property
    def ts(self) -> int | None:
        stamps = [e.ts_ns for e in self.entries if e.ts_ns is not None]
        return min(stamps) if stamps else self.report.ts_ns


class NativeCrashAnalyzer(BaseAnalyzer):
    id = "crash.native"
    tag_filter = frozenset({"DEBUG", "libc", "crash_dump32", "crash_dump64"})

    def __init__(self) -> None:
        self._dumps: list[_Crash] = []
        self._open: dict[int | None, _Crash] = {}  # crash_dump pid -> DEBUG dump in progress
        self._fatal: list[tuple[LogEntry, re.Match[str]]] = []

    def feed(self, entry: LogEntry) -> None:
        msg = entry.message
        if entry.tag == "libc" or entry.tag.startswith("crash_dump"):
            m = _FATAL.search(msg)
            if m:
                self._fatal.append((entry, m))
            return
        if msg.strip().startswith(DUMP_START):
            crash = _Crash(Tombstone(), [entry], boot_id=entry.boot_id)
            self._open[entry.pid] = crash
            self._dumps.append(crash)
            return
        current = self._open.get(entry.pid)
        if current is None:
            return
        current.entries.append(entry)
        current.report.apply_line(msg)
        if current.report.done:
            self._open.pop(entry.pid, None)

    def finalize(self, ctx: AnalysisContext) -> list[Finding]:
        # Pure: builds fresh crash objects each time (live mode calls it repeatedly).
        crashes = [
            _Crash(d.report, list(d.entries), boot_id=d.boot_id)
            for d in self._dumps
            if d.report.pid is not None or d.report.signal is not None
        ]
        for entry, m in self._fatal:
            pid = int(m["pid"])
            twin = self._match(crashes, pid, entry.ts_ns, entry.boot_id)
            if twin is not None:
                twin.entries.append(entry)
                continue
            report = Tombstone(
                pid=pid,
                tid=int(m["tid"]),
                name=m["name"],
                thread=m["thread"],
                signal=m["sig"],
                code=m["code"],
                addr=m["addr"],
            )
            crashes.append(_Crash(report, [entry], boot_id=entry.boot_id))
        for t in ctx.tombstones:
            files = []
            if t.source_file and t.first_line:
                files.append(Evidence(t.source_file, t.first_line, t.last_line or t.first_line))
            twin = self._match(crashes, t.pid, t.ts_ns, None)
            if twin is None:
                crashes.append(_Crash(t, files=files))
                continue
            twin.files.extend(files)
            if len(t.frames) > len(twin.report.frames) or twin.report.signal is None:
                abort = t.abort or twin.report.abort
                twin.report = replace(t, abort=abort)
        findings = []
        for crash in crashes:
            if crash.report.fingerprint and ctx.session.device.build_fingerprint is None:
                ctx.session.device.build_fingerprint = crash.report.fingerprint
            findings.append(self._finding(crash, ctx))
        return findings

    @staticmethod
    def _match(
        crashes: list[_Crash], pid: int | None, ts: int | None, boot_id: int | None
    ) -> _Crash | None:
        for c in crashes:
            if pid is None or c.report.pid != pid:
                continue
            if boot_id is not None and c.boot_id is not None and boot_id != c.boot_id:
                continue
            if ts is None or c.ts is None or abs(c.ts - ts) <= SAME_CRASH_NS:
                return c
        return None

    def _finding(self, crash: _Crash, ctx: AnalysisContext) -> Finding:
        d = crash.report
        name = d.name or (f"pid {d.pid}" if d.pid is not None else "?")
        signal = d.signal or "?"
        frame = next(
            (f for f in d.frames if process_base(f[0]) not in _LIBC_INTERNAL),
            d.frames[0] if d.frames else None,
        )
        if frame and frame[1]:
            frame_text = f"{process_base(frame[0])} ({frame[1]})"
        else:
            frame_text = process_base(frame[0]) if frame else ""
        abort_sig = normalize_numbers(d.abort)[:120] if d.abort else ""
        signature = "|".join([process_base(name), signal, frame_text or abort_sig])

        lines = [f"Signal: {signal}" + (f" ({d.code})" if d.code else "")]
        if d.addr:
            lines.append(f"Fault address: {d.addr}")
        if d.thread:
            lines.append(f"Thread: {d.thread}")
        if d.abort:
            lines.append(f"Abort message: {d.abort}")
        if crash.files:
            lines.append("Tombstone: " + ", ".join(sorted({e.source_file for e in crash.files})))
        if d.frames:
            lines.append("Backtrace:")
            lines.extend(
                f"  #{i:02d} {lib}" + (f" ({func})" if func else "")
                for i, (lib, func) in enumerate(d.frames[:10])
            )

        hint = HINTS.get(signal)
        if signal == "SIGSEGV" and d.addr and _is_near_null(d.addr):
            hint = NULL_DEREF_HINT

        first_ts, last_ts = ts_bounds(crash.entries)
        if first_ts is None:
            first_ts = last_ts = d.ts_ns
        title = f"Native crash {process_base(name)}: {signal}"
        if frame_text:
            title += f" in {frame_text}"
        finding = Finding(
            rule_id=self.id,
            category=Category.NATIVE_CRASH,
            severity=(Severity.CRITICAL if is_critical_process(name, d.pid) else Severity.HIGH),
            title=title,
            signature=signature,
            description="\n".join(lines),
            first_ts_ns=first_ts,
            last_ts_ns=last_ts,
            process=name,
            hint=hint,
            evidence=[*evidence(crash.entries), *crash.files][:20],
        )
        if first_ts is not None:
            ctx.emit_event(TimelineEvent(first_ts, "crash", "native_crash", title, finding.id))
        return finding


def _is_near_null(addr: str) -> bool:
    try:
        return int(addr, 16) < 0x1000
    except ValueError:
        return False
