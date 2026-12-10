"""Application Not Responding: ``ActivityManager: ANR in ...`` and ``am_anr`` events."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

from ala.analyzers.base import AnalysisContext, BaseAnalyzer
from ala.analyzers.common import evidence, is_critical_process, normalize_numbers, ts_bounds
from ala.model import Category, Finding, LogEntry, Severity, TimelineEvent
from ala.timefmt import NS_PER_S

DEDUP_WINDOW_NS = 15 * NS_PER_S

_ANR_IN = re.compile(r"^ANR in (?P<proc>\S+)(?: \((?P<comp>[^)]*)\))?")
_PID = re.compile(r"^PID: (\d+)")
_REASON = re.compile(r"^Reason: (.*)")

HINT_INPUT = (
    "The app's main thread did not handle an input event for about 5 s. Look for a lock or a "
    "long operation on the main thread (I/O, binder, lock) in traces.txt from that moment."
)
HINT_BROADCAST = "onReceive() took too long (about 10 s in foreground, 60 s in background)."
HINT_SERVICE = (
    "The service did not finish onCreate()/onStartCommand() in time (about 20 s in foreground, "
    "200 s in background)."
)
HINT_PROVIDER = "A ContentProvider did not respond in time."
HINT_FGS = "A foreground service did not call startForeground() in time."


@dataclass(slots=True)
class _Anr:
    entries: list[LogEntry]
    process: str
    pid: int | None = None
    component: str | None = None
    reason: str | None = None
    detailed: bool = False  # from ActivityManager (has Reason line), not only the event

    @property
    def ts(self) -> int | None:
        return self.entries[0].ts_ns


class AnrAnalyzer(BaseAnalyzer):
    id = "anr"
    tag_filter = frozenset({"ActivityManager", "am_anr"})

    def __init__(self) -> None:
        self._anrs: list[_Anr] = []
        self._open: _Anr | None = None

    def feed(self, entry: LogEntry) -> None:
        if entry.tag == "am_anr":
            self._event(entry)
            return
        msg = entry.message
        m = _ANR_IN.match(msg)
        if m:
            self._open = _Anr([entry], m["proc"], component=m["comp"], detailed=True)
            self._anrs.append(self._open)
            return
        anr = self._open
        if anr is None or entry.group_id != anr.entries[0].group_id:
            self._open = None
            return
        anr.entries.append(entry)
        if (pm := _PID.match(msg)) and anr.pid is None:
            anr.pid = int(pm[1])
        elif (rm := _REASON.match(msg)) and anr.reason is None:
            anr.reason = rm[1].strip()

    def _event(self, entry: LogEntry) -> None:
        # am_anr: [user,pid,process,flags,reason]
        body = entry.message.strip().removeprefix("[").removesuffix("]")
        parts = body.split(",", 4)
        if len(parts) < 5:
            return
        pid = int(parts[1]) if parts[1].strip().isdigit() else None
        self._anrs.append(_Anr([entry], parts[2].strip(), pid=pid, reason=parts[4].strip()))

    def finalize(self, ctx: AnalysisContext) -> list[Finding]:
        # Pure: works on copies so it may be called repeatedly (live mode).
        merged: list[_Anr] = []
        for original in sorted(self._anrs, key=lambda a: (a.ts is None, a.ts or 0)):
            anr = replace(original, entries=list(original.entries))
            twin = next((m for m in reversed(merged) if _same(m, anr)), None)
            if twin is None:
                merged.append(anr)
                continue
            twin.entries.extend(anr.entries)
            if anr.detailed and not twin.detailed:
                twin.reason, twin.component, twin.detailed = anr.reason, anr.component, True
            twin.reason = twin.reason or anr.reason
            twin.pid = twin.pid or anr.pid
        return [self._finding(a, ctx) for a in merged]

    def _finding(self, anr: _Anr, ctx: AnalysisContext) -> Finding:
        kind, hint = classify(anr.reason)
        first_ts, last_ts = ts_bounds(anr.entries)
        lines = [f"Process: {anr.process}" + (f" (PID {anr.pid})" if anr.pid is not None else "")]
        if anr.component:
            lines.append(f"Component: {anr.component}")
        if anr.reason:
            lines.append(f"Reason: {anr.reason}")
        finding = Finding(
            rule_id=self.id,
            category=Category.ANR,
            severity=Severity.CRITICAL if is_critical_process(anr.process) else Severity.HIGH,
            title=f"ANR in {anr.process}: {kind}",
            signature=f"{anr.process}|{kind}",
            description="\n".join(lines),
            first_ts_ns=first_ts,
            last_ts_ns=last_ts,
            process=anr.process,
            hint=hint,
            evidence=evidence(anr.entries),
        )
        if first_ts is not None:
            ctx.emit_event(TimelineEvent(first_ts, "crash", "anr", finding.title, finding.id))
        return finding


def _same(a: _Anr, b: _Anr) -> bool:
    if a.process != b.process or a.ts is None or b.ts is None:
        return False
    return abs(a.ts - b.ts) <= DEDUP_WINDOW_NS and a.entries[0].boot_id == b.entries[0].boot_id


def classify(reason: str | None) -> tuple[str, str | None]:
    """Short, stable ANR kind for grouping plus a hint."""
    r = (reason or "").strip()
    if not r:
        return "unknown reason", None
    if r.startswith("Input dispatching timed out"):
        return "Input dispatching timed out", HINT_INPUT
    if r.startswith("Broadcast of Intent"):
        act = re.search(r"act=(\S+)", r)
        return f"Broadcast {act[1] if act else ''}".strip(), HINT_BROADCAST
    if "executing service" in r:
        svc = re.search(r"executing service (\S+)", r)
        return f"executing service {svc[1] if svc else ''}".strip(), HINT_SERVICE
    if r.startswith("ContentProvider not responding"):
        return "ContentProvider not responding", HINT_PROVIDER
    if "startForeground" in r:
        return "startForeground not called", HINT_FGS
    return normalize_numbers(r.split("(", 1)[0]).strip()[:80], None
