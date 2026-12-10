"""Framework-level failures: Watchdog killing system_server, Zygote restarting the framework."""

from __future__ import annotations

import re

from ala.analyzers.base import AnalysisContext, BaseAnalyzer
from ala.analyzers.common import evidence, normalize_numbers
from ala.model import Category, Finding, LogEntry, Severity, TimelineEvent

_WATCHDOG = re.compile(r"\*\*\* WATCHDOG KILLING SYSTEM PROCESS: (?P<reason>.*)")
_ZYGOTE = re.compile(r"System server process \d+ has died")

HINT_WATCHDOG = (
    "system_server was blocked for about 60 s (deadlock or a long operation on a system "
    "thread). Look for 'Blocked in' earlier in the log and for system_server thread stacks "
    "in traces.txt."
)
HINT_ZYGOTE = (
    "system_server exited and the whole Android framework restarted. Look for the cause just "
    "before this point: a crash in system_server, the Watchdog or a kill."
)


class SystemServerAnalyzer(BaseAnalyzer):
    id = "system"
    tag_filter = frozenset({"Watchdog", "Zygote", "zygote", "zygote64"})

    def __init__(self) -> None:
        self._hits: list[tuple[str, LogEntry, str]] = []  # (kind, entry, detail)

    def feed(self, entry: LogEntry) -> None:
        if entry.tag == "Watchdog":
            m = _WATCHDOG.search(entry.message)
            if m:
                self._hits.append(("watchdog", entry, m["reason"].strip()))
        elif _ZYGOTE.search(entry.message):
            self._hits.append(("framework_restart", entry, ""))

    def finalize(self, ctx: AnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for kind, entry, detail in self._hits:
            if kind == "watchdog":
                finding = Finding(
                    rule_id="system.watchdog",
                    category=Category.SYSTEM,
                    severity=Severity.CRITICAL,
                    title="Watchdog killed system_server",
                    signature=normalize_numbers(detail)[:160],
                    description=f"Reason: {detail}",
                    first_ts_ns=entry.ts_ns,
                    last_ts_ns=entry.ts_ns,
                    process="system_server",
                    hint=HINT_WATCHDOG,
                    evidence=evidence([entry]),
                )
            else:
                finding = Finding(
                    rule_id="system.framework_restart",
                    category=Category.SYSTEM,
                    severity=Severity.CRITICAL,
                    title="Framework restart: system_server died",
                    signature="system_server",
                    description=entry.message,
                    first_ts_ns=entry.ts_ns,
                    last_ts_ns=entry.ts_ns,
                    process="system_server",
                    hint=HINT_ZYGOTE,
                    evidence=evidence([entry]),
                )
            if entry.ts_ns is not None:
                ctx.emit_event(
                    TimelineEvent(entry.ts_ns, "system", kind, finding.title, finding.id)
                )
            findings.append(finding)
        return findings
