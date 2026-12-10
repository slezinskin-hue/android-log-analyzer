"""Reboots, incomplete boots and clock jumps (from the normalizer's boot segmentation)."""

from __future__ import annotations

from itertools import pairwise

from ala.analyzers.base import AnalysisContext, BaseAnalyzer
from ala.model import Category, Evidence, Finding, Severity, TimelineEvent
from ala.timefmt import NS_PER_S, format_duration, format_ts

INCOMPLETE_BOOT_NS = 180 * NS_PER_S
LINES_BEFORE_REBOOT = 20
MAX_LISTED = 10

HINT_REBOOT = (
    "Check the last lines before the restart: system_server crash, Watchdog, kernel panic "
    "or power loss. The exact reason (sys.boot.reason) is in the bugreport."
)
HINT_INCOMPLETE = (
    "The system started, but the screen was never enabled (no boot_progress_enable_screen) "
    "and sys.boot_completed was not set. Boot may have stalled: check crashes and errors "
    "from that period."
)
HINT_CLOCK = (
    "The clock jumped, usually after boot when time is set from the RTC, network or GPS. "
    "Timestamps before the jump may be unreliable; compare events within one segment."
)


class BootAnalyzer(BaseAnalyzer):
    id = "boot"

    def finalize(self, ctx: AnalysisContext) -> list[Finding]:
        session = ctx.session
        clock = session.clock
        findings: list[Finding] = []
        boots = session.boots

        for boot in boots:
            if boot.started_in_log and boot.start_ts_ns is not None:
                ctx.emit_event(
                    TimelineEvent(boot.start_ts_ns, "boot", "boot_start", f"Boot #{boot.boot_id}")
                )

        reboots = boots[1:]
        if reboots:
            evidence: list[Evidence] = []
            lines: list[str] = []
            for prev, boot in pairwise(boots):
                if prev.last_line:
                    start = max(1, prev.last_line - LINES_BEFORE_REBOOT)
                    evidence.append(Evidence(prev.last_source_file, start, prev.last_line))
                evidence.append(Evidence(boot.source_file, boot.first_line, boot.first_line))
                lines.append(
                    f"Boot #{boot.boot_id}: {format_ts(boot.start_ts_ns, clock)} "
                    f"(line {boot.first_line}), previous segment ends "
                    f"{format_ts(prev.end_ts_ns, clock)}"
                )
            findings.append(
                Finding(
                    rule_id="boot.reboot",
                    category=Category.BOOT,
                    severity=Severity.HIGH,
                    title=f"Device rebooted ({len(reboots)}×)",
                    signature="reboot",
                    description="\n".join(lines),
                    count=len(reboots),
                    first_ts_ns=reboots[0].start_ts_ns,
                    last_ts_ns=reboots[-1].start_ts_ns,
                    hint=HINT_REBOOT,
                    evidence=evidence[:20],
                )
            )

        for boot in boots:
            stuck = (
                boot.started_in_log
                and boot.enable_screen_ms is None
                and not boot.boot_completed
                and boot.start_ts_ns is not None
                and boot.end_ts_ns is not None
                and boot.end_ts_ns - boot.start_ts_ns > INCOMPLETE_BOOT_NS
            )
            if stuck:
                findings.append(
                    Finding(
                        rule_id="boot.incomplete",
                        category=Category.BOOT,
                        severity=Severity.MEDIUM,
                        title=f"Boot #{boot.boot_id} did not complete",
                        signature=f"boot{boot.boot_id}",
                        description=(
                            f"Segment lasts {format_duration(boot.end_ts_ns - boot.start_ts_ns)}"  # type: ignore[operator]
                            " without the screen being enabled."
                        ),
                        first_ts_ns=boot.start_ts_ns,
                        last_ts_ns=boot.end_ts_ns,
                        hint=HINT_INCOMPLETE,
                        evidence=[Evidence(boot.source_file, boot.first_line, boot.first_line)],
                    )
                )

        jumps = session.clock_jumps
        if jumps:
            lines = [
                f"line {j.line_no}: {format_ts(j.from_ts_ns, clock)} → "
                f"{format_ts(j.to_ts_ns, clock)} ({format_duration(j.delta_ns)})"
                for j in jumps[:MAX_LISTED]
            ]
            if len(jumps) > MAX_LISTED:
                lines.append(f"… and {len(jumps) - MAX_LISTED} more")
            for j in jumps:
                ctx.emit_event(
                    TimelineEvent(j.to_ts_ns, "boot", "clock_jump", format_duration(j.delta_ns))
                )
            findings.append(
                Finding(
                    rule_id="clock.jump",
                    category=Category.SYSTEM,
                    severity=Severity.INFO,
                    title=f"Clock jumps in the log ({len(jumps)})",
                    signature="clock",
                    description="\n".join(lines),
                    count=len(jumps),
                    hint=HINT_CLOCK,
                    evidence=[Evidence(j.source_file, j.line_no, j.line_no) for j in jumps[:20]],
                )
            )
        return findings
