"""Low memory killer (lmkd / kernel lowmemorykiller) kills."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

from ala.analyzers.base import AnalysisContext, BaseAnalyzer
from ala.analyzers.common import evidence, ts_bounds
from ala.model import Category, Finding, LogEntry, Severity, TimelineEvent

_KILL = re.compile(
    r"Kill(?:ing)? '(?P<name>[^']+)' \((?P<pid>\d+)\)"
    r"(?:, uid (?P<uid>\d+))?"
    r"(?:, (?:oom_score_adj|oom_adj|adj) (?P<adj>-?\d+))?"
    r"(?: to free (?P<rss>\d+) ?kB(?: rss)?)?"
    r"(?:, (?P<swap>\d+) ?kB swap)?"
    r"(?:; reason: (?P<reason>.*))?"
)
MANY_CACHED_KILLS = 30


@dataclass(frozen=True, slots=True)
class Band:
    key: str
    label: str
    severity: Severity
    hint: str


BAND_SYSTEM = Band(
    "system",
    "system/persistent process",
    Severity.CRITICAL,
    "A system or persistent process was killed: memory is critically low. Check who uses RAM "
    "(dumpsys meminfo) and look for leaks.",
)
BAND_FOREGROUND = Band(
    "foreground",
    "foreground app",
    Severity.HIGH,
    "The app the user is using was killed. Memory ran out even after killing background processes.",
)
BAND_VISIBLE = Band(
    "visible",
    "visible/perceptible process",
    Severity.HIGH,
    "A process visible or perceptible to the user was killed (e.g. audio playback, "
    "navigation). The user will notice the interruption.",
)
BAND_SERVICE = Band(
    "service",
    "service or previous app",
    Severity.MEDIUM,
    "A background service or recently used app was killed. If this happens often, "
    "check memory usage.",
)
BAND_CACHED = Band(
    "cached",
    "cached process",
    Severity.LOW,
    "Killing cached processes is normal memory management. It only becomes a problem when "
    "many happen in a short time.",
)


def band_for(adj: int | None) -> Band:
    if adj is None:
        return BAND_SERVICE
    if adj < 0:
        return BAND_SYSTEM
    if adj == 0:
        return BAND_FOREGROUND
    if adj <= 250:
        return BAND_VISIBLE
    if adj < 900:
        return BAND_SERVICE
    return BAND_CACHED


@dataclass(frozen=True, slots=True)
class _Kill:
    entry: LogEntry
    name: str
    pid: int
    adj: int | None
    rss_kb: int | None
    reason: str | None


class LmkAnalyzer(BaseAnalyzer):
    id = "memory.lmk"
    tag_filter = frozenset({"lowmemorykiller", "lmkd"})

    def __init__(self) -> None:
        self._kills: list[_Kill] = []

    def feed(self, entry: LogEntry) -> None:
        m = _KILL.search(entry.message)
        if not m:
            return
        self._kills.append(
            _Kill(
                entry,
                m["name"],
                int(m["pid"]),
                int(m["adj"]) if m["adj"] is not None else None,
                int(m["rss"]) if m["rss"] is not None else None,
                m["reason"].strip() if m["reason"] else None,
            )
        )

    def finalize(self, ctx: AnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        by_key: dict[tuple[str, str], list[_Kill]] = defaultdict(list)
        cached: list[_Kill] = []
        for kill in self._kills:
            band = band_for(kill.adj)
            if band is BAND_CACHED:
                cached.append(kill)
            else:
                by_key[(kill.name, band.key)].append(kill)
            if kill.entry.ts_ns is not None:
                label = f"LMK: {kill.name} (adj {kill.adj})"
                ctx.emit_event(TimelineEvent(kill.entry.ts_ns, "memory", "lmk_kill", label))

        for (name, _), kills in by_key.items():
            band = band_for(kills[0].adj)
            findings.append(self._finding(f"LMK killed {name} ({band.label})", name, band, kills))

        if cached:
            names = {k.name for k in cached}
            severity = Severity.MEDIUM if len(cached) >= MANY_CACHED_KILLS else Severity.LOW
            findings.append(
                self._finding(
                    f"LMK killed cached processes ({len(names)} distinct)",
                    None,
                    BAND_CACHED,
                    cached,
                    severity=severity,
                )
            )
        return findings

    def _finding(
        self,
        title: str,
        process: str | None,
        band: Band,
        kills: list[_Kill],
        severity: Severity | None = None,
    ) -> Finding:
        lines = [
            f"{k.name} (pid {k.pid}, adj {k.adj if k.adj is not None else '?'}"
            + (f", freed {k.rss_kb} kB" if k.rss_kb is not None else "")
            + ")"
            + (f": {k.reason}" if k.reason else "")
            for k in kills[:15]
        ]
        if len(kills) > 15:
            lines.append(f"… and {len(kills) - 15} more")
        entries = [k.entry for k in kills]
        first_ts, last_ts = ts_bounds(entries)
        return Finding(
            rule_id=self.id,
            category=Category.MEMORY,
            severity=severity or band.severity,
            title=title,
            signature=f"{process or '*'}|{band.key}",
            description="\n".join(lines),
            count=len(kills),
            first_ts_ns=first_ts,
            last_ts_ns=last_ts,
            process=process,
            hint=band.hint,
            evidence=evidence(entries),
        )
