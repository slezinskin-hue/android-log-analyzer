"""Linking findings that belong together, and adding context from what happened around them.

Runs after all analyzers. It only adds ``related`` ids and short context lines; it never
changes severities or removes findings.
"""

from __future__ import annotations

from collections.abc import Iterable

from ala.model import Finding, Session, Severity
from ala.timefmt import NS_PER_S, format_ts

BEFORE_ANR_NS = 30 * NS_PER_S
BEFORE_REBOOT_NS = 120 * NS_PER_S
AFTER_FRAMEWORK_DEATH_NS = 15 * NS_PER_S
PRESSURE_KILLS = 2
CRASH_RULES = ("crash.java", "crash.native")
MAX_CONTEXT = 6


def correlate(session: Session) -> None:
    findings = session.findings
    clock = session.clock
    _restart_loops(findings)
    _deadlocks(findings)
    _memory_pressure(session, findings)
    _framework_death(findings)
    _before_reboots(session, findings, clock)


def link(a: Finding, b: Finding) -> None:
    if a is b:
        return
    if b.id not in a.related:
        a.related.append(b.id)
    if a.id not in b.related:
        b.related.append(a.id)


def _of(findings: Iterable[Finding], *rules: str) -> list[Finding]:
    return [f for f in findings if f.rule_id in rules]


def _restart_loops(findings: list[Finding]) -> None:
    for loop in _of(findings, "process.restart_loop", "process.service_restart"):
        for crash in _of(findings, *CRASH_RULES):
            if crash.process and loop.process and crash.process.startswith(loop.process):
                link(loop, crash)


def _deadlocks(findings: list[Finding]) -> None:
    for dead in _of(findings, "anr.deadlock"):
        for anr in _of(findings, "anr"):
            if anr.process == dead.process:
                link(anr, dead)


def _memory_pressure(session: Session, findings: list[Finding]) -> None:
    kills = sorted(ev.ts_ns for ev in session.timeline if ev.kind == "lmk_kill")
    if not kills:
        return
    lmk = _of(findings, "memory.lmk", "kernel.oom_kill")
    for f in _of(findings, "anr", *CRASH_RULES):
        if f.first_ts_ns is None:
            continue
        start = f.first_ts_ns - BEFORE_ANR_NS
        n = sum(start <= t <= f.first_ts_ns for t in kills)
        if n < PRESSURE_KILLS:
            continue
        f.description += f"\nContext: {n} low-memory kills in the 30 s before (memory pressure)."
        for m in lmk:
            if _overlaps(m, start, f.first_ts_ns):
                link(f, m)


def _framework_death(findings: list[Finding]) -> None:
    for dead in _of(findings, "system.framework_restart", "system.watchdog"):
        if dead.first_ts_ns is None:
            continue
        end = dead.first_ts_ns + AFTER_FRAMEWORK_DEATH_NS
        for f in _of(findings, *CRASH_RULES, "anr"):
            if f.first_ts_ns is not None and dead.first_ts_ns <= f.first_ts_ns <= end:
                link(dead, f)
    for wd in _of(findings, "system.watchdog"):
        for restart in _of(findings, "system.framework_restart"):
            link(wd, restart)


def _before_reboots(session: Session, findings: list[Finding], clock: object) -> None:
    for rule_id, soft in (("boot.reboot", False), ("boot.soft_restart", True)):
        reboot = next(iter(_of(findings, rule_id)), None)
        if reboot is not None:
            _describe_before(session, findings, reboot, soft)


def _describe_before(
    session: Session, findings: list[Finding], reboot: Finding, soft: bool
) -> None:
    lines: list[str] = []
    for prev, boot in zip(session.boots, session.boots[1:], strict=False):
        if prev.end_ts_ns is None or boot.soft_restart is not soft:
            continue
        start = prev.end_ts_ns - BEFORE_REBOOT_NS
        suspects = [
            f
            for f in findings
            if f is not reboot
            and f.severity >= Severity.HIGH
            and not f.rule_id.startswith(("boot.", "clock."))
            and _overlaps(f, start, prev.end_ts_ns)
        ]
        suspects.sort(key=lambda f: (-f.severity, f.last_ts_ns or 0))
        for f in suspects[:MAX_CONTEXT]:
            when = format_ts(f.last_ts_ns or f.first_ts_ns, session.clock)
            lines.append(f"Before boot #{boot.boot_id}: {f.title} ({when})")
            link(reboot, f)
    if lines:
        reboot.description += "\n" + "\n".join(lines)


def _overlaps(f: Finding, start: int, end: int) -> bool:
    first = f.first_ts_ns if f.first_ts_ns is not None else f.last_ts_ns
    last = f.last_ts_ns if f.last_ts_ns is not None else f.first_ts_ns
    if first is None or last is None:
        return False
    return first <= end and last >= start
