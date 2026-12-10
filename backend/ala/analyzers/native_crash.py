"""Native crashes: ``libc: Fatal signal`` and the ``DEBUG`` tombstone dump in logcat."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ala.analyzers.base import AnalysisContext, BaseAnalyzer
from ala.analyzers.common import (
    evidence,
    is_critical_process,
    normalize_numbers,
    process_base,
    ts_bounds,
)
from ala.model import Category, Finding, LogEntry, Severity, TimelineEvent

_FATAL = re.compile(
    r"Fatal signal (?P<signo>\d+) \((?P<sig>\w+)\)"
    r"(?:, code -?\d+(?: \((?P<code>[^)]*)\))?)?"
    r"(?:, fault addr (?P<addr>\S+))?"
    r".*? in tid (?P<tid>\d+) \((?P<thread>[^)]*)\), pid (?P<pid>\d+) \((?P<name>[^)]*)\)"
)
_DUMP_START = "*** *** ***"
_PID_LINE = re.compile(
    r"pid: (?P<pid>\d+), tid: (?P<tid>\d+), name: (?P<thread>.*?)\s+>>> (?P<name>\S+) <<<"
)
_SIGNAL_LINE = re.compile(
    r"signal (?P<signo>\d+) \((?P<sig>\w+)\)(?:, code -?\d+(?: \((?P<code>[^)]*)\))?)?"
    r"(?:, fault addr (?P<addr>\S+))?"
)
_ABORT = re.compile(r"Abort message: '(?P<msg>.*)'")
_FINGERPRINT = re.compile(r"Build fingerprint: '(?P<fp>[^']+)'")
_FRAME = re.compile(
    r"#(?P<n>\d+) pc (?P<pc>[0-9a-fA-F]+)\s+(?P<lib>\S+)"
    r"(?: \((?P<func>.+?)\))?(?: \(BuildId: [^)]*\))?\s*$"
)
_LIBC_INTERNAL = frozenset({"libc.so", "libbase.so", "liblog.so"})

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
class _Dump:
    entries: list[LogEntry] = field(default_factory=list)
    pid: int | None = None
    name: str | None = None
    thread: str | None = None
    signal: str | None = None
    code: str | None = None
    addr: str | None = None
    abort: str | None = None
    fingerprint: str | None = None
    frames: list[tuple[str, str | None]] = field(default_factory=list)  # (lib, func)


class NativeCrashAnalyzer(BaseAnalyzer):
    id = "crash.native"
    tag_filter = frozenset({"DEBUG", "libc", "crash_dump32", "crash_dump64"})

    def __init__(self) -> None:
        self._dumps: list[_Dump] = []
        self._open: dict[int | None, _Dump] = {}  # crash_dump pid -> dump in progress
        self._fatal: list[tuple[LogEntry, re.Match[str]]] = []

    def feed(self, entry: LogEntry) -> None:
        msg = entry.message
        if entry.tag == "libc" or entry.tag.startswith("crash_dump"):
            m = _FATAL.search(msg)
            if m:
                self._fatal.append((entry, m))
            return
        # tag == "DEBUG"
        stripped = msg.strip()
        if stripped.startswith(_DUMP_START):
            dump = _Dump([entry])
            self._open[entry.pid] = dump
            self._dumps.append(dump)
            return
        current = self._open.get(entry.pid)
        if current is None:
            return
        dump = current
        dump.entries.append(entry)
        if (m := _PID_LINE.search(stripped)) and dump.pid is None:
            dump.pid, dump.name, dump.thread = int(m["pid"]), m["name"], m["thread"]
        elif (m := _SIGNAL_LINE.match(stripped)) and dump.signal is None:
            dump.signal, dump.code, dump.addr = m["sig"], m["code"], m["addr"]
        elif m := _ABORT.search(stripped):
            dump.abort = m["msg"]
        elif m := _FINGERPRINT.search(stripped):
            dump.fingerprint = m["fp"]
        elif (m := _FRAME.match(stripped)) and len(dump.frames) < 64:
            if m["n"] == "00" and dump.frames:
                self._open.pop(entry.pid, None)  # second backtrace (other thread): stop
                return
            func = m["func"]
            if func and func.startswith("BuildId"):
                func = None
            dump.frames.append((m["lib"], func.split("+", 1)[0] if func else None))

    def finalize(self, ctx: AnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        dumped = {(d.entries[0].boot_id, d.pid) for d in self._dumps if d.pid is not None}
        for dump in self._dumps:
            if dump.pid is None and dump.signal is None:
                continue
            if dump.fingerprint and ctx.session.device.build_fingerprint is None:
                ctx.session.device.build_fingerprint = dump.fingerprint
            findings.append(self._finding(dump, dump.entries, ctx))
        for entry, m in self._fatal:
            if (entry.boot_id, int(m["pid"])) in dumped:
                continue
            dump = _Dump(
                [entry],
                pid=int(m["pid"]),
                name=m["name"],
                thread=m["thread"],
                signal=m["sig"],
                code=m["code"],
                addr=m["addr"],
            )
            findings.append(self._finding(dump, [entry], ctx))
        return findings

    def _finding(self, dump: _Dump, entries: list[LogEntry], ctx: AnalysisContext) -> Finding:
        name = dump.name or (f"pid {dump.pid}" if dump.pid is not None else "?")
        signal = dump.signal or "?"
        frame = next(
            (f for f in dump.frames if process_base(f[0]) not in _LIBC_INTERNAL),
            dump.frames[0] if dump.frames else None,
        )
        frame_text = (
            f"{process_base(frame[0])} ({frame[1]})"
            if frame and frame[1]
            else (process_base(frame[0]) if frame else "")
        )
        abort_sig = normalize_numbers(dump.abort)[:120] if dump.abort else ""
        signature = "|".join([process_base(name), signal, frame_text or abort_sig])

        lines = [f"Signal: {signal}" + (f" ({dump.code})" if dump.code else "")]
        if dump.addr:
            lines.append(f"Fault address: {dump.addr}")
        if dump.thread:
            lines.append(f"Thread: {dump.thread}")
        if dump.abort:
            lines.append(f"Abort message: {dump.abort}")
        if dump.frames:
            lines.append("Backtrace:")
            lines.extend(
                f"  #{i:02d} {lib}" + (f" ({func})" if func else "")
                for i, (lib, func) in enumerate(dump.frames[:10])
            )

        hint = HINTS.get(signal)
        if signal == "SIGSEGV" and dump.addr and _is_near_null(dump.addr):
            hint = NULL_DEREF_HINT

        first_ts, last_ts = ts_bounds(entries)
        title = f"Native crash {process_base(name)}: {signal}"
        if frame_text:
            title += f" in {frame_text}"
        finding = Finding(
            rule_id=self.id,
            category=Category.NATIVE_CRASH,
            severity=(Severity.CRITICAL if is_critical_process(name, dump.pid) else Severity.HIGH),
            title=title,
            signature=signature,
            description="\n".join(lines),
            first_ts_ns=first_ts,
            last_ts_ns=last_ts,
            process=name,
            hint=hint,
            evidence=evidence(entries),
        )
        if first_ts is not None:
            ctx.emit_event(TimelineEvent(first_ts, "crash", "native_crash", title, finding.id))
        return finding


def _is_near_null(addr: str) -> bool:
    try:
        return int(addr, 16) < 0x1000
    except ValueError:
        return False
