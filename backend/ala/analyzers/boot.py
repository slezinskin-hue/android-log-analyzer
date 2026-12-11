"""Reboots, incomplete boots and clock jumps (from the normalizer's boot segmentation)."""

from __future__ import annotations

from itertools import pairwise

from ala.analyzers.base import AnalysisContext, BaseAnalyzer
from ala.model import BootSegment, Category, ClockKind, Evidence, Finding, Severity, TimelineEvent
from ala.timefmt import NS_PER_S, format_duration, format_ts

INCOMPLETE_BOOT_NS = 180 * NS_PER_S
LINES_BEFORE_REBOOT = 20
MAX_LISTED = 10

HINT_REBOOT = (
    "Check the last lines before the restart: system_server crash, Watchdog, kernel panic "
    "or power loss. The exact reason (sys.boot.reason) is in the bugreport."
)
HINT_SOFT_RESTART = (
    "The kernel kept running but system_server/zygote started again (the screen goes black "
    "and every app restarts). Usually a system_server crash or a Watchdog kill: see the "
    "findings just before it."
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


def _in_previous_boot_log(prev: BootSegment, ranges: list[tuple[str, int, int]]) -> bool:
    return any(
        prev.last_source_file == name and start <= prev.last_line <= end
        for name, start, end in ranges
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

        # A bugreport's LAST LOGCAT is the tail of the boot before the one that took the
        # report: that restart is expected (ignition off/on), so it is only noted.
        expected = [
            (prev, boot)
            for prev, boot in pairwise(boots)
            if _in_previous_boot_log(prev, session.previous_boot_logs)
        ]
        if expected:
            prev, boot = expected[0]
            findings.append(
                Finding(
                    rule_id="boot.previous",
                    category=Category.BOOT,
                    severity=Severity.INFO,
                    title="Previous boot in the bugreport (LAST LOGCAT)",
                    signature="previous",
                    description=(
                        f"The bugreport keeps the end of the previous boot "
                        f"(until {format_ts(prev.end_ts_ns, clock)}); the current boot starts "
                        f"{format_ts(boot.start_ts_ns, clock)}. Look at its last lines if that "
                        "boot ended unexpectedly."
                    ),
                    first_ts_ns=boot.start_ts_ns,
                    last_ts_ns=boot.start_ts_ns,
                    evidence=[
                        Evidence(prev.last_source_file, prev.last_line, prev.last_line),
                        Evidence(boot.source_file, boot.first_line, boot.first_line),
                    ],
                )
            )
        skip = {id(boot) for _, boot in expected}
        for soft in (False, True):
            restart = _restarts(
                [
                    (p, b)
                    for p, b in pairwise(boots)
                    if id(b) not in skip and b.soft_restart is soft
                ],
                soft,
                clock,
            )
            if restart is not None:
                findings.append(restart)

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


def _restarts(
    pairs: list[tuple[BootSegment, BootSegment]], soft: bool, clock: ClockKind | None
) -> Finding | None:
    """One finding for all device reboots, or for all Android runtime (soft) restarts."""
    if not pairs:
        return None
    evidence: list[Evidence] = []
    lines: list[str] = []
    for prev, boot in pairs:
        if prev.last_line:
            start = max(1, prev.last_line - LINES_BEFORE_REBOOT)
            evidence.append(Evidence(prev.last_source_file, start, prev.last_line))
        evidence.append(Evidence(boot.source_file, boot.first_line, boot.first_line))
        lines.append(
            f"Boot #{boot.boot_id}: {format_ts(boot.start_ts_ns, clock)} "
            f"(line {boot.first_line}), previous segment ends {format_ts(prev.end_ts_ns, clock)}"
        )
    boots = [b for _, b in pairs]
    return Finding(
        rule_id="boot.soft_restart" if soft else "boot.reboot",
        category=Category.BOOT,
        severity=Severity.HIGH,
        title=(
            f"Android restarted without a reboot (soft reboot, {len(boots)}×)"
            if soft
            else f"Device rebooted ({len(boots)}×)"
        ),
        signature="soft_restart" if soft else "reboot",
        description="\n".join(lines),
        count=len(boots),
        first_ts_ns=boots[0].start_ts_ns,
        last_ts_ns=boots[-1].start_ts_ns,
        hint=HINT_SOFT_RESTART if soft else HINT_REBOOT,
        evidence=evidence[:20],
    )
