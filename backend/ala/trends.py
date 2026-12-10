"""Time series from dumpsys snapshots (memory and CPU over a session)."""

from __future__ import annotations

from typing import Any

from ala.store import Store

TOP_SERIES = 6


def memory_trend(store: Store, top: int = TOP_SERIES) -> dict[str, Any]:
    snaps = store.dumpsys_by_kind("meminfo")
    times = [t or f"#{i}" for i, t, _ in snaps]
    free = [p["totals"].get("free_ram_kb") for _, _, p in snaps]
    totals = [p["totals"].get("total_ram_kb") for _, _, p in snaps]
    per_name: list[dict[str, int]] = []
    for _, _, p in snaps:
        sums: dict[str, int] = {}
        for proc in p["processes"]:
            sums[proc["name"]] = sums.get(proc["name"], 0) + proc["kb"]
        per_name.append(sums)
    return {
        "times": times,
        "metric": snaps[-1][2].get("metric", "pss") if snaps else None,
        "total_ram_kb": next((t for t in reversed(totals) if t), None),
        "free_ram_kb": free,
        "processes": _top_series(per_name, top),
    }


def cpu_trend(store: Store, top: int = TOP_SERIES) -> dict[str, Any]:
    snaps = store.dumpsys_by_kind("cpuinfo")
    per_name: list[dict[str, float]] = []
    for _, _, p in snaps:
        sums: dict[str, float] = {}
        for proc in p["processes"]:
            sums[proc["name"]] = sums.get(proc["name"], 0.0) + proc["pct"]
        per_name.append(sums)
    return {
        "times": [t or f"#{i}" for i, t, _ in snaps],
        "total_pct": [(p.get("total") or {}).get("pct") for _, _, p in snaps],
        "processes": _top_series(per_name, top),
    }


def _top_series(points: list[dict[str, Any]], top: int) -> list[dict[str, Any]]:
    peak: dict[str, float] = {}
    for sums in points:
        for name, value in sums.items():
            peak[name] = max(peak.get(name, 0), value)
    names = sorted(peak, key=lambda n: -peak[n])[:top]
    return [{"name": n, "values": [sums.get(n) for sums in points]} for n in names]
