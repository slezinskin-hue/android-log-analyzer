"""Logging health: lines collapsed or dropped by logd, and log storms."""

from __future__ import annotations

import re
from statistics import median

from ala.analyzers.base import AnalysisContext, BaseAnalyzer
from ala.analyzers.common import evidence, ts_bounds
from ala.model import Category, Finding, LogEntry, Severity
from ala.timefmt import format_ts

_IDENTICAL = re.compile(r"identical (\d+) lines?")
_EXPIRE = re.compile(r"expire (\d+) lines?")

STORM_FACTOR = 10
STORM_MIN_LINES = 3000
STORM_MIN_MINUTES = 5
NS_PER_MIN = 60_000_000_000


class LoggingAnalyzer(BaseAnalyzer):
    id = "logging"
    tag_filter = frozenset({"chatty"})

    def __init__(self) -> None:
        self._identical: list[tuple[LogEntry, int]] = []
        self._expired: list[tuple[LogEntry, int]] = []

    def feed(self, entry: LogEntry) -> None:
        if m := _EXPIRE.search(entry.message):
            self._expired.append((entry, int(m[1])))
        elif m := _IDENTICAL.search(entry.message):
            self._identical.append((entry, int(m[1])))

    def finalize(self, ctx: AnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        if self._expired:
            total = sum(n for _, n in self._expired)
            entries = [e for e, _ in self._expired]
            first_ts, last_ts = ts_bounds(entries)
            findings.append(
                Finding(
                    rule_id="logging.dropped",
                    category=Category.LOGGING,
                    severity=Severity.MEDIUM,
                    title=f"Log loss: logd dropped {total} lines",
                    signature="expire",
                    description=(
                        "The logd buffer overflowed and the oldest lines of the chattiest "
                        f"processes were removed ({len(entries)} 'expire' messages)."
                    ),
                    count=len(entries),
                    first_ts_ns=first_ts,
                    last_ts_ns=last_ts,
                    hint=(
                        "The log is incomplete: a missing event does not mean it did not happen. "
                        "Increase the buffer (adb logcat -G 16M) or reduce chatty tags."
                    ),
                    evidence=evidence(entries),
                )
            )
        if self._identical:
            total = sum(n for _, n in self._identical)
            entries = [e for e, _ in self._identical]
            first_ts, last_ts = ts_bounds(entries)
            findings.append(
                Finding(
                    rule_id="logging.chatty",
                    category=Category.LOGGING,
                    severity=Severity.INFO,
                    title=f"logd collapsed {total} repeated lines (chatty)",
                    signature="identical",
                    description="Identical consecutive lines were replaced by a single summary.",
                    count=len(entries),
                    first_ts_ns=first_ts,
                    last_ts_ns=last_ts,
                    evidence=evidence(entries),
                )
            )
        if ctx.store is not None:
            storm = self._storms(ctx)
            if storm:
                findings.append(storm)
        return findings

    def _storms(self, ctx: AnalysisContext) -> Finding | None:
        assert ctx.store is not None
        buckets = ctx.store.per_minute()
        if len(buckets) < STORM_MIN_MINUTES:
            return None
        threshold = max(STORM_FACTOR * median(b.total for b in buckets), STORM_MIN_LINES)
        storms = [b for b in buckets if b.total >= threshold]
        if not storms:
            return None
        lines = []
        for b in storms[:10]:
            start = b.minute * NS_PER_MIN
            tags = ctx.store.top_tags_between(start, start + NS_PER_MIN)
            top = ", ".join(f"{t} ({n})" for t, n in tags)
            lines.append(f"{format_ts(start, ctx.session.clock)}: {b.total} lines; top: {top}")
        return Finding(
            rule_id="logging.storm",
            category=Category.LOGGING,
            severity=Severity.LOW,
            title=f"Log storm ({len(storms)} min)",
            signature="storm",
            description="\n".join(lines),
            count=len(storms),
            first_ts_ns=storms[0].minute * NS_PER_MIN,
            last_ts_ns=storms[-1].minute * NS_PER_MIN,
            hint=(
                "In these minutes the line rate was many times higher than usual. A chatty "
                "tag often points to an error loop; a storm can also push important lines "
                "out of the buffer."
            ),
        )
