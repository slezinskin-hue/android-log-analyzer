"""Kernel and init problems: panics, oopses, lockups, OOM kills, storage errors, service crashes."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

from ala.analyzers.base import AnalysisContext, BaseAnalyzer
from ala.analyzers.common import evidence, is_critical_process, normalize_numbers, ts_bounds
from ala.model import Category, Finding, LogEntry, Severity, TimelineEvent


@dataclass(frozen=True, slots=True)
class _Rule:
    id: str
    pattern: re.Pattern[str]
    category: Category
    severity: Severity
    title: str  # may use {group} names of the pattern
    hint: str


RULES: tuple[_Rule, ...] = (
    _Rule(
        "kernel.panic",
        re.compile(r"Kernel panic - not syncing: (?P<reason>.*)"),
        Category.SYSTEM,
        Severity.CRITICAL,
        "Kernel panic: {reason}",
        "The kernel stopped and the device rebooted. The lines just before the panic show the "
        "faulting driver; the previous boot's kmsg (LAST KMSG / pstore) usually has them.",
    ),
    _Rule(
        "kernel.oops",
        re.compile(
            r"Unable to handle kernel (?P<what>NULL pointer dereference|paging request)"
            r"|Internal error: (?P<err>Oops[^:]*)"
        ),
        Category.SYSTEM,
        Severity.CRITICAL,
        "Kernel crash (oops)",
        "A driver accessed invalid memory. The call trace that follows names the module.",
    ),
    _Rule(
        "kernel.lockup",
        re.compile(
            r"(?:watchdog: )?BUG: (?P<kind>soft lockup|hard LOCKUP)[^\[]*(?:\[(?P<proc>[^\]]+)\])?"
        ),
        Category.SYSTEM,
        Severity.HIGH,
        "Kernel {kind}",
        "A CPU was stuck in kernel code for many seconds. Look at the stack printed with it.",
    ),
    _Rule(
        "kernel.hung_task",
        re.compile(r"INFO: task (?P<task>\S+?):\d+ blocked for more than (?P<secs>\d+) seconds"),
        Category.SYSTEM,
        Severity.HIGH,
        "Hung task: {task} blocked for more than {secs} s",
        "A kernel task waited too long, often on storage or a stuck driver lock.",
    ),
    _Rule(
        "kernel.oom_kill",
        re.compile(r"Out of memory: Kill(?:ed)? process \d+ \((?P<proc>[^)]+)\)"),
        Category.MEMORY,
        Severity.HIGH,
        "Kernel OOM killer killed {proc}",
        "The kernel ran out of memory before lmkd could free it. Check memory usage and "
        "lmkd configuration.",
    ),
    _Rule(
        "kernel.bug",
        re.compile(r"^(?:\[[^\]]*\] )?BUG: (?P<what>(?!soft lockup|hard LOCKUP).+)"),
        Category.SYSTEM,
        Severity.HIGH,
        "Kernel BUG: {what}",
        "The kernel detected an internal error. The call trace names the module.",
    ),
    _Rule(
        "kernel.warning",
        re.compile(r"WARNING: CPU: \d+ PID: \d+ at (?P<where>\S+)"),
        Category.SYSTEM,
        Severity.LOW,
        "Kernel warning at {where}",
        "A driver hit a WARN_ON. Often harmless, but repeated warnings point to a driver bug.",
    ),
    _Rule(
        "kernel.thermal",
        re.compile(r"(?i)(?:critical temperature reached|thermal.*(?:shutdown|critical))"),
        Category.THERMAL,
        Severity.HIGH,
        "Thermal emergency",
        "The device reached a critical temperature and may shut down or throttle hard.",
    ),
    _Rule(
        "kernel.storage",
        re.compile(r"(?P<what>EXT4-fs error|F2FS-fs.*error|I/O error|mmc\d+: .*(?:timeout|error))"),
        Category.SYSTEM,
        Severity.MEDIUM,
        "Storage error: {what}",
        "The flash storage or file system reported errors; corruption or wear is possible.",
    ),
    _Rule(
        "init.service_crash",
        re.compile(
            r"Service '(?P<svc>[^']+)' \(pid \d+\) (?P<how>crashed|killed by signal (?P<sig>\d+)|"
            r"exited with status (?P<status>\d+))(?P<rest>.*)"
        ),
        Category.PROCESS,
        Severity.MEDIUM,
        "Native service {svc} {how}",
        "init restarts the service; a crash loop of a critical service can reboot the device "
        "into recovery. Look for its tombstone.",
    ),
)
# One-shot init commands ("exec N (cmd)", oneshot services) that ended with an error.
COMMAND_FAILED = _Rule(
    "init.command_failed",
    re.compile(r"$^"),  # produced from init.service_crash matches, never matched directly
    Category.PROCESS,
    Severity.LOW,
    "Init command failed: {svc} ({how})",
    "A one-shot command or service run by init (from an .rc file) ended with an error. Often "
    "harmless on devices without that hardware (e.g. a missing kernel module); check the "
    "command when the feature it sets up does not work.",
)
_EXEC = re.compile(r"^exec \d+ \((?P<cmd>.*)\)$")
RESTART_LOOP_EXITS = 3  # status-0 exits of a regular service before it is reported


class KernelAnalyzer(BaseAnalyzer):
    id = "kernel"
    tag_filter = frozenset({"kernel", "init"})

    def __init__(self) -> None:
        self._hits: dict[tuple[str, str], list[tuple[LogEntry, dict[str, str]]]] = defaultdict(list)

    def feed(self, entry: LogEntry) -> None:
        msg = entry.message
        if msg.startswith("["):  # dmesg uptime prefix
            msg = msg.split("] ", 1)[-1]
        for rule in RULES:
            if rule.id.startswith("init.") and entry.tag == "kernel" and "init:" not in msg:
                continue
            m = rule.pattern.search(msg)
            if m:
                groups = {k: (v or "").strip() for k, v in m.groupdict().items()}
                target: _Rule | None = rule
                if rule.id == "init.service_crash":
                    target = _classify_init(groups)
                if target is None:
                    return  # normal end of a service (status 0)
                key = normalize_numbers(_title(target, groups))
                self._hits[(target.id, key)].append((entry, groups))
                return

    def finalize(self, ctx: AnalysisContext) -> list[Finding]:
        rules = {r.id: r for r in (*RULES, COMMAND_FAILED)}
        findings = []
        for (rule_id, key), hits in self._hits.items():
            rule = rules[rule_id]
            entries = [e for e, _ in hits]
            first_ts, last_ts = ts_bounds(entries)
            title = _title(rule, hits[0][1])
            lines = [e.message for e in entries[:5]]
            if len(entries) > 5:
                lines.append(f"… and {len(entries) - 5} more")
            min_count = max(int(g.get("_min_count", "1")) for _, g in hits)
            if len(hits) < min_count:
                continue
            severity = max(
                (Severity[g["_severity"]] for _, g in hits if g.get("_severity")),
                default=rule.severity,
            )
            finding = Finding(
                rule_id=rule_id,
                category=rule.category,
                severity=severity,
                title=title,
                signature=key,
                description="\n".join(lines),
                count=len(entries),
                first_ts_ns=first_ts,
                last_ts_ns=last_ts,
                hint=rule.hint,
                evidence=evidence(entries),
            )
            if first_ts is not None and severity >= Severity.HIGH:
                ctx.emit_event(TimelineEvent(first_ts, "system", rule_id, title, finding.id))
            findings.append(finding)
        return findings


def _classify_init(groups: dict[str, str]) -> _Rule | None:
    """Which rule an init "Service '…' (pid N) …" line belongs to; None for a normal exit."""
    status = groups.get("status")
    exec_cmd = _EXEC.match(groups["svc"])
    if exec_cmd:
        groups["svc"] = exec_cmd["cmd"].split()[0] if exec_cmd["cmd"] else groups["svc"]
    oneshot = bool(exec_cmd) or "oneshot" in groups.get("rest", "")
    if status == "0":
        if oneshot:
            return None  # a one-shot command that finished normally
        groups["_min_count"] = str(RESTART_LOOP_EXITS)  # only a restart loop is a problem
    if status is not None and oneshot:
        groups["how"] = f"status {status}"
        return COMMAND_FAILED
    base = groups["svc"].rsplit("/", 1)[-1]
    if is_critical_process(base):
        groups["_severity"] = Severity.HIGH.name
    return next(r for r in RULES if r.id == "init.service_crash")


def _title(rule: _Rule, groups: dict[str, str]) -> str:
    try:
        text = rule.title.format(**groups)
    except (KeyError, IndexError):
        text = rule.title
    return text if len(text) <= 120 else text[:117] + "…"
