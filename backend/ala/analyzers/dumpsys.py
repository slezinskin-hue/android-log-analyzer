"""Findings from parsed dumpsys snapshots: memory, CPU, UI jank, thermal and Bluetooth."""

from __future__ import annotations

from collections import defaultdict
from itertools import pairwise
from typing import Any

from ala.analyzers.base import AnalysisContext, BaseAnalyzer
from ala.model import Category, DumpsysSection, Evidence, Finding, Severity, SourceKind

LOW_FREE_RAM = 0.10  # free / total
CPU_HOG_PCT = 80.0
CPU_SUSTAINED_PCT = 50.0
CPU_SUSTAINED_SNAPSHOTS = 3
IOWAIT_PCT = 10.0
JANK_MIN_FRAMES = 300
JANK_MEDIUM_PCT = 20.0
JANK_LOW_PCT = 10.0
LEAK_MIN_SNAPSHOTS = 3
LEAK_MIN_GROWTH_KB = 50 * 1024
LEAK_MIN_GROWTH_RATIO = 0.3
LEAK_RISING_SHARE = 0.75
THERMAL_SEVERITY = {  # ThermalStatus → finding severity (from MODERATE up)
    2: Severity.MEDIUM,
    3: Severity.HIGH,
    4: Severity.HIGH,
    5: Severity.CRITICAL,
    6: Severity.CRITICAL,
}


def _sections(ctx: AnalysisContext, kind: str) -> list[DumpsysSection]:
    return [s for s in ctx.session.dumpsys if s.parsed and s.parsed.get("kind") == kind]


def _ev(section: DumpsysSection, line: int | None) -> Evidence:
    n = line or section.start_line
    return Evidence(section.source_file, n, n)


def _pct(growth: float, base: float) -> str:
    return f" (+{growth / base:.0%})" if base > 0 else ""


def _mb(kb: float) -> str:
    return f"{kb / 1024:,.0f} MB"


class DumpsysAnalyzer(BaseAnalyzer):
    id = "dumpsys"
    sources = frozenset({SourceKind.DUMPSYS})

    def finalize(self, ctx: AnalysisContext) -> list[Finding]:
        return [
            *self._low_memory(ctx),
            *self._memory_growth(ctx),
            *self._cpu(ctx),
            *self._jank(ctx),
            *self._thermal(ctx),
            *self._bluetooth(ctx),
        ]

    # -- memory --------------------------------------------------------------------------

    def _low_memory(self, ctx: AnalysisContext) -> list[Finding]:
        low: list[tuple[DumpsysSection, dict[str, Any]]] = []
        for s in _sections(ctx, "meminfo"):
            assert s.parsed is not None
            t = s.parsed["totals"]
            total, free = t.get("total_ram_kb"), t.get("free_ram_kb")
            if total and free is not None and free / total < LOW_FREE_RAM:
                low.append((s, t))
        if not low:
            return []
        _, worst = min(low, key=lambda x: x[1]["free_ram_kb"] / x[1]["total_ram_kb"])
        pct = worst["free_ram_kb"] / worst["total_ram_kb"] * 100
        return [
            Finding(
                rule_id="dumpsys.meminfo.low_free_ram",
                category=Category.MEMORY,
                severity=Severity.MEDIUM,
                title=f"Low free RAM: {pct:.0f}% of {_mb(worst['total_ram_kb'])}",
                signature="low_free_ram",
                description=(
                    f"Free RAM below {LOW_FREE_RAM:.0%} of total in {len(low)} meminfo "
                    f"snapshot(s); "
                    f"lowest {_mb(worst['free_ram_kb'])}"
                    + (f" (status {worst['status']})" if worst.get("status") else "")
                    + "."
                ),
                count=len(low),
                hint=(
                    "The system is close to killing background processes. Check the biggest "
                    "consumers in the meminfo snapshot and look for LMK kills in the log."
                ),
                evidence=[_ev(s, t.get("line")) for s, t in low][:20],
            )
        ]

    def _memory_growth(self, ctx: AnalysisContext) -> list[Finding]:
        snaps = _sections(ctx, "meminfo")
        if len(snaps) < LEAK_MIN_SNAPSHOTS:
            return []
        series: dict[tuple[str, int], list[tuple[DumpsysSection, dict[str, Any]]]] = defaultdict(
            list
        )
        for s in snaps:
            assert s.parsed is not None
            for p in s.parsed["processes"]:
                series[(p["name"], p["pid"])].append((s, p))
        findings: list[Finding] = []
        for (name, pid), points in series.items():
            if len(points) < LEAK_MIN_SNAPSHOTS:
                continue
            values = [p["kb"] for _, p in points]
            growth = values[-1] - values[0]
            rising = sum(b >= a for a, b in pairwise(values))
            if (
                growth < LEAK_MIN_GROWTH_KB
                or growth < values[0] * LEAK_MIN_GROWTH_RATIO
                or rising < LEAK_RISING_SHARE * (len(values) - 1)
            ):
                continue
            first_s, last_s = points[0][0], points[-1][0]
            metric = (first_s.parsed or {}).get("metric", "pss").upper()
            findings.append(
                Finding(
                    rule_id="dumpsys.meminfo.growth",
                    category=Category.MEMORY,
                    severity=Severity.MEDIUM,
                    title=f"Memory of {name} keeps growing (+{_mb(growth)})",
                    signature=f"{name}|{pid}",
                    description=(
                        f"{metric} of {name} (pid {pid}) grew from {_mb(values[0])} to "
                        f"{_mb(values[-1])}{_pct(growth, values[0])} over {len(values)} "
                        f"snapshots ({first_s.time or '?'} → {last_s.time or '?'})."
                    ),
                    count=len(values),
                    process=name,
                    hint=(
                        "Steady growth across snapshots suggests a leak. Take a heap dump "
                        "(Android Studio profiler or `am dumpheap`) and compare over time."
                    ),
                    evidence=[
                        _ev(points[0][0], points[0][1]["line"]),
                        _ev(last_s, points[-1][1]["line"]),
                    ],
                )
            )
        return findings

    # -- cpu -----------------------------------------------------------------------------

    def _cpu(self, ctx: AnalysisContext) -> list[Finding]:
        snaps = _sections(ctx, "cpuinfo")
        findings: list[Finding] = []
        hogs: dict[str, list[tuple[DumpsysSection, dict[str, Any]]]] = defaultdict(list)
        busy: dict[str, list[tuple[DumpsysSection, dict[str, Any]]]] = defaultdict(list)
        iowait: list[tuple[DumpsysSection, dict[str, Any]]] = []
        for s in snaps:
            assert s.parsed is not None
            for p in s.parsed["processes"]:
                if p["pct"] >= CPU_HOG_PCT:
                    hogs[p["name"]].append((s, p))
                if p["pct"] >= CPU_SUSTAINED_PCT:
                    busy[p["name"]].append((s, p))
            total = s.parsed.get("total") or {}
            if total.get("iowait", 0) >= IOWAIT_PCT:
                iowait.append((s, total))

        names = set(hogs) | {n for n, pts in busy.items() if len(pts) >= CPU_SUSTAINED_SNAPSHOTS}
        for name in sorted(names):
            points = hogs.get(name) or busy[name]
            peak = max(p["pct"] for _, p in points)
            sustained = len(busy.get(name, [])) >= CPU_SUSTAINED_SNAPSHOTS
            findings.append(
                Finding(
                    rule_id="dumpsys.cpuinfo.high_cpu",
                    category=Category.PERFORMANCE,
                    severity=Severity.MEDIUM,
                    title=f"High CPU usage: {name} (up to {peak:.0f}%)",
                    signature=name,
                    description=(
                        f"{name} used {peak:.0f}% CPU"
                        + (
                            f" and stayed above {CPU_SUSTAINED_PCT:.0f}% in "
                            f"{len(busy[name])} snapshots"
                            if sustained
                            else ""
                        )
                        + ". 100% means one full core."
                    ),
                    count=len(points),
                    process=name,
                    hint=(
                        "A busy process slows the whole system and heats the device. Check "
                        "whether it is expected (e.g. video decoding) or a busy loop; "
                        "`top -H -p <pid>` shows the hottest threads."
                    ),
                    evidence=[_ev(s, p["line"]) for s, p in points][:20],
                )
            )
        if iowait:
            peak = max(t["iowait"] for _, t in iowait)
            findings.append(
                Finding(
                    rule_id="dumpsys.cpuinfo.iowait",
                    category=Category.PERFORMANCE,
                    severity=Severity.LOW,
                    title=f"High I/O wait ({peak:.0f}%)",
                    signature="iowait",
                    description=(
                        f"CPU time waiting for storage reached {peak:.0f}% in "
                        f"{len(iowait)} snapshot(s)."
                    ),
                    count=len(iowait),
                    hint="Slow or busy storage (flash wear, heavy logging, indexing, updates).",
                    evidence=[_ev(s, t.get("line")) for s, t in iowait][:20],
                )
            )
        return findings

    # -- jank ----------------------------------------------------------------------------

    def _jank(self, ctx: AnalysisContext) -> list[Finding]:
        worst: dict[str, tuple[DumpsysSection, dict[str, Any]]] = {}
        for s in _sections(ctx, "gfxinfo"):
            assert s.parsed is not None
            for app in s.parsed["apps"]:
                if app.get("frames", 0) < JANK_MIN_FRAMES or app.get("janky_pct", 0) < JANK_LOW_PCT:
                    continue
                current = worst.get(app["name"])
                if current is None or app["janky_pct"] > current[1]["janky_pct"]:
                    worst[app["name"]] = (s, app)
        findings = []
        for name, (s, app) in sorted(worst.items()):
            pct = app["janky_pct"]
            findings.append(
                Finding(
                    rule_id="dumpsys.gfxinfo.jank",
                    category=Category.PERFORMANCE,
                    severity=Severity.MEDIUM if pct >= JANK_MEDIUM_PCT else Severity.LOW,
                    title=f"UI jank in {name}: {pct:.0f}% janky frames",
                    signature=name,
                    description=(
                        f"{app.get('janky', '?')} of {app['frames']} frames were janky "
                        f"({pct:.1f}%). "
                        f"Frame time p50 {app.get('p50', '?')} ms, p90 {app.get('p90', '?')} ms, "
                        f"p99 {app.get('p99', '?')} ms."
                    ),
                    process=name,
                    hint=(
                        "Frames took longer than the display refresh. Look for work on the "
                        "main thread and 'Skipped frames' / 'Davey' lines in the log; a "
                        "Perfetto trace shows the cause."
                    ),
                    evidence=[_ev(s, app.get("line"))],
                )
            )
        return findings

    # -- thermal -------------------------------------------------------------------------

    def _thermal(self, ctx: AnalysisContext) -> list[Finding]:
        worst: tuple[int, DumpsysSection] | None = None
        hot: dict[str, dict[str, Any]] = {}
        snapshots = 0
        for s in _sections(ctx, "thermalservice"):
            assert s.parsed is not None
            status = s.parsed.get("status")
            if status is not None and s.parsed.get("override"):
                continue  # forced from the shell for testing, not a real state
            if status is not None and status >= 2:
                snapshots += 1
                if worst is None or status > worst[0]:
                    worst = (status, s)
            for t in s.parsed.get("temperatures", []):
                if t["status"] >= 2 and t["status"] >= hot.get(t["name"], {}).get("status", -1):
                    hot[t["name"]] = t
        if worst is None:
            return []
        status, section = worst
        name = (section.parsed or {}).get("status_name") or str(status)
        sensors = sorted(hot.values(), key=lambda t: (-t["status"], -(t["value"] or 0)))
        details = ", ".join(
            f"{t['name']} {t['value']:g} °C ({t['status_name']})" for t in sensors[:6] if t["value"]
        )
        return [
            Finding(
                rule_id="dumpsys.thermal.status",
                category=Category.THERMAL,
                severity=THERMAL_SEVERITY.get(status, Severity.CRITICAL),
                title=f"Thermal status {name} in dumpsys thermalservice",
                signature="status",
                description=(
                    f"Thermal status {name} ({status}) in {snapshots} snapshot(s)"
                    + ((section.time and f", worst at {section.time}") or "")
                    + "."
                    + (f" Hottest sensors: {details}." if details else "")
                ),
                count=snapshots,
                hint=(
                    "The framework is throttling (MODERATE and up slows the CPU/GPU, EMERGENCY "
                    "and SHUTDOWN turn things off). Check the cooling of the unit and which "
                    "sensor is hot; compare with 'Thermal throttling' findings from the log."
                ),
                evidence=[_ev(section, None)],
            )
        ]

    # -- bluetooth -----------------------------------------------------------------------

    def _bluetooth(self, ctx: AnalysisContext) -> list[Finding]:
        best: tuple[int, DumpsysSection] | None = None
        for s in _sections(ctx, "bluetooth_manager"):
            assert s.parsed is not None
            n = s.parsed.get("crash_count")
            if n and (best is None or n > best[0]):
                best = (n, s)
        if best is None:
            return []
        n, section = best
        return [
            Finding(
                rule_id="dumpsys.bluetooth.crashed",
                category=Category.BLUETOOTH,
                severity=Severity.HIGH,
                title=f"Bluetooth stack crashed {n} time(s) (dumpsys bluetooth_manager)",
                signature="crashed",
                description=(
                    f"BluetoothManagerService counted {n} crash(es) of the Bluetooth process "
                    "since the device started."
                    + (f" Snapshot at {section.time}." if section.time else "")
                ),
                count=n,
                hint=(
                    "The Bluetooth stack restarted after crashing. Look for a crash of "
                    "com.android.bluetooth in the log or tombstones, and for HCI errors; the "
                    "'Enable log' in the snapshot shows when it was restarted."
                ),
                evidence=[_ev(section, (section.parsed or {}).get("crash_line"))],
            )
        ]
