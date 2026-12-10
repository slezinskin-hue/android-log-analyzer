"""Process lifecycle: restart loops and crashed services being restarted over and over."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

from ala.analyzers.base import AnalysisContext, BaseAnalyzer
from ala.analyzers.common import evidence, is_critical_process, ts_bounds
from ala.model import Category, Finding, LogEntry, Severity, TimelineEvent
from ala.timefmt import NS_PER_S, format_duration

LOOP_DEATHS = 3
LOOP_WINDOW_NS = 120 * NS_PER_S
SERVICE_RESTARTS = 3

_DIED = re.compile(r"^Process (?P<name>\S+) \(pid (?P<pid>\d+)\) has died(?::\s*(?P<state>.*))?")
_KILL = re.compile(r"Kill(?:ing)? '[^']+' \((?P<pid>\d+)\)")
_SVC_RESTART = re.compile(r"Scheduling restart of crashed service (?P<svc>\S+) in (?P<ms>\d+)ms")


@dataclass(frozen=True, slots=True)
class _Death:
    entry: LogEntry
    name: str
    pid: int
    state: str


class ProcessAnalyzer(BaseAnalyzer):
    id = "process"
    tag_filter = frozenset({"ActivityManager", "lowmemorykiller", "lmkd"})

    def __init__(self) -> None:
        self._deaths: list[_Death] = []
        self._lmk_pids: set[tuple[int | None, int]] = set()
        self._svc_restarts: dict[str, list[LogEntry]] = defaultdict(list)

    def feed(self, entry: LogEntry) -> None:
        msg = entry.message
        if entry.tag != "ActivityManager":
            m = _KILL.search(msg)
            if m:
                self._lmk_pids.add((entry.boot_id, int(m["pid"])))
            return
        if m := _DIED.match(msg):
            self._deaths.append(_Death(entry, m["name"], int(m["pid"]), (m["state"] or "").strip()))
        elif m := _SVC_RESTART.search(msg):
            self._svc_restarts[m["svc"]].append(entry)

    def finalize(self, ctx: AnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        by_name: dict[str, list[_Death]] = defaultdict(list)
        for d in self._deaths:
            if d.state.startswith("cch") or (d.entry.boot_id, d.pid) in self._lmk_pids:
                continue  # cached-process cleanup or LMK kill: reported elsewhere
            by_name[d.name].append(d)

        for name, deaths in by_name.items():
            timed = sorted((d for d in deaths if d.entry.ts_ns is not None), key=_ts)
            window = _densest_window(timed)
            if len(window) < LOOP_DEATHS:
                continue
            span = _ts(window[-1]) - _ts(window[0])
            entries = [d.entry for d in deaths]
            first_ts, last_ts = ts_bounds(entries)
            finding = Finding(
                rule_id="process.restart_loop",
                category=Category.PROCESS,
                severity=Severity.CRITICAL if is_critical_process(name) else Severity.HIGH,
                title=f"Restart loop: {name}",
                signature=name,
                description=(
                    f"The process died {len(window)} times within {format_duration(span)} "
                    f"({len(deaths)} times in the whole log)."
                ),
                count=len(deaths),
                first_ts_ns=first_ts,
                last_ts_ns=last_ts,
                process=name,
                hint=(
                    "The process dies right after starting and the system restarts it. The cause "
                    "is usually a crash during initialization: see this process's crash nearby."
                ),
                evidence=evidence(entries),
            )
            ctx.emit_event(
                TimelineEvent(_ts(window[0]), "process", "restart_loop", finding.title, finding.id)
            )
            findings.append(finding)

        for svc, entries in self._svc_restarts.items():
            if len(entries) < SERVICE_RESTARTS:
                continue
            first_ts, last_ts = ts_bounds(entries)
            findings.append(
                Finding(
                    rule_id="process.service_restart",
                    category=Category.PROCESS,
                    severity=Severity.MEDIUM,
                    title=f"Service repeatedly restarted after crashing: {svc}",
                    signature=svc,
                    description=f"The system scheduled a restart of {svc} {len(entries)} times.",
                    count=len(entries),
                    first_ts_ns=first_ts,
                    last_ts_ns=last_ts,
                    process=svc.split("/", 1)[0],
                    hint=(
                        "The service keeps crashing and being restarted. "
                        "See the crash of its process."
                    ),
                    evidence=evidence(entries),
                )
            )
        return findings


def _ts(d: _Death) -> int:
    assert d.entry.ts_ns is not None
    return d.entry.ts_ns


def _densest_window(deaths: list[_Death]) -> list[_Death]:
    """Largest run of deaths that fits within ``LOOP_WINDOW_NS``."""
    best: list[_Death] = []
    start = 0
    for end in range(len(deaths)):
        while _ts(deaths[end]) - _ts(deaths[start]) > LOOP_WINDOW_NS:
            start += 1
        if end - start + 1 > len(best):
            best = deaths[start : end + 1]
    return best
