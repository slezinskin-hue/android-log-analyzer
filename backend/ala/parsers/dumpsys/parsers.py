"""Structured parsers for common ``dumpsys`` services.

Each parser takes the section text and the file line number of its first line and returns
plain JSON-serialisable data with ``kind`` set; items that findings may point to carry an
absolute ``line``. Unknown services fall back to ``generic``.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

Parsed = dict[str, Any]


def _kb(text: str) -> int:
    return int(text.replace(",", "").rstrip("Kk"))


# -- meminfo ----------------------------------------------------------------------------

_MEM_PROC = re.compile(
    r"^\s*(?P<kb>[\d,]+)K: (?P<name>.+?) \(pid (?P<pid>\d+)(?P<act> / activities)?\)"
    r"(?: \(user (?P<user>\d+)\))?\s*$"
)
_MEM_GROUP = re.compile(r"^\s*(?P<kb>[\d,]+)K: (?P<name>[^(]+?)\s*$")
_MEM_TOTAL = re.compile(r"^\s*Total RAM: (?P<kb>[\d,]+)K(?: \(status (?P<status>[^)]+)\))?")
_MEM_FREE = re.compile(r"^\s*Free RAM: (?P<kb>-?[\d,]+)K")
_MEM_USED = re.compile(r"^\s*Used RAM: (?P<kb>-?[\d,]+)K")
_MEM_LOST = re.compile(r"^\s*Lost RAM: (?P<kb>-?[\d,]+)K")
_MEM_ZRAM = re.compile(
    r"^\s*ZRAM: (?P<phys>[\d,]+)K physical used for (?P<swap>[\d,]+)K in swap"
    r"(?: \((?P<total>[\d,]+)K total swap\))?"
)


def parse_meminfo(text: str, first_line: int) -> Parsed:
    lists: dict[str, list[dict[str, Any]]] = {"pss": [], "rss": []}
    groups: dict[str, list[dict[str, Any]]] = {"oom": [], "category": []}
    totals: dict[str, Any] = {}
    section: tuple[str, str] | None = None  # (pss|rss, process|oom|category)
    for offset, line in enumerate(text.splitlines()):
        n = first_line + offset
        header = re.match(r"^Total (PSS|RSS) by (process|OOM adjustment|category):", line)
        if header:
            section = (header[1].lower(), header[2].split()[0].lower())
            continue
        if m := _MEM_TOTAL.match(line):
            totals["total_ram_kb"] = _kb(m["kb"])
            totals["status"] = m["status"]
            totals["line"] = n
            section = None
            continue
        for key, pattern in (
            ("free_ram_kb", _MEM_FREE),
            ("used_ram_kb", _MEM_USED),
            ("lost_ram_kb", _MEM_LOST),
        ):
            if m := pattern.match(line):
                totals[key] = _kb(m["kb"])
                break
        else:
            if m := _MEM_ZRAM.match(line):
                totals["zram_physical_kb"] = _kb(m["phys"])
                totals["swap_used_kb"] = _kb(m["swap"])
                if m["total"]:
                    totals["swap_total_kb"] = _kb(m["total"])
                continue
        if section is None or not line.strip():
            continue
        kind, by = section
        if by == "process" and (m := _MEM_PROC.match(line)):
            lists[kind].append(
                {
                    "name": m["name"],
                    "pid": int(m["pid"]),
                    "kb": _kb(m["kb"]),
                    "activities": bool(m["act"]),
                    "user": int(m["user"]) if m["user"] else 0,
                    "line": n,
                }
            )
        elif by in ("oom", "category") and kind == "pss" and (m := _MEM_GROUP.match(line)):
            target = groups["oom" if by == "oom" else "category"]
            target.append({"name": m["name"].strip(), "kb": _kb(m["kb"])})
    return {
        "kind": "meminfo",
        "totals": totals,
        "processes": lists["pss"] or lists["rss"],
        "metric": "pss" if lists["pss"] else "rss",
        "rss": lists["rss"],
        "by_oom": groups["oom"],
        "by_category": groups["category"],
    }


# -- cpuinfo ----------------------------------------------------------------------------

_CPU_LOAD = re.compile(r"^Load: ([\d.]+) / ([\d.]+) / ([\d.]+)")
_CPU_WINDOW = re.compile(
    r"^CPU usage from (?P<from>\d+)ms to (?P<to>-?\d+)ms ago(?: \((?P<span>.+)\))?:"
)
_CPU_PROC = re.compile(
    r"^\s+(?P<sign>[+-])?(?P<pct>[\d.]+)% (?P<pid>\d+)/(?P<name>.+?): "
    r"(?P<user>[\d.]+)% user \+ (?P<kernel>[\d.]+)% kernel"
)
_CPU_TOTAL = re.compile(r"^\s*(?P<pct>[\d.]+)% TOTAL: (?P<rest>.*)$")


def parse_cpuinfo(text: str, first_line: int) -> Parsed:
    out: Parsed = {"kind": "cpuinfo", "load": None, "window": None, "processes": [], "total": None}
    for offset, line in enumerate(text.splitlines()):
        n = first_line + offset
        if (m := _CPU_LOAD.match(line)) and out["load"] is None:
            out["load"] = [float(m[1]), float(m[2]), float(m[3])]
        elif (m := _CPU_WINDOW.match(line)) and out["window"] is None:
            out["window"] = {
                "from_ms": int(m["from"]),
                "to_ms": int(m["to"]),
                "span": m["span"],
            }
        elif m := _CPU_PROC.match(line):
            out["processes"].append(
                {
                    "pid": int(m["pid"]),
                    "name": m["name"],
                    "pct": float(m["pct"]),
                    "user": float(m["user"]),
                    "kernel": float(m["kernel"]),
                    "state": {"+": "new", "-": "gone"}.get(m["sign"] or "", "running"),
                    "line": n,
                }
            )
        elif m := _CPU_TOTAL.match(line):
            total: dict[str, Any] = {"pct": float(m["pct"]), "line": n}
            for part in m["rest"].split("+"):
                pm = re.match(r"\s*([\d.]+)% (\w+)", part)
                if pm:
                    total[pm[2]] = float(pm[1])
            out["total"] = total
            break  # vendor-specific tables may follow
    return out


# -- gfxinfo ----------------------------------------------------------------------------

_GFX_APP = re.compile(r"^\*\* Graphics info for pid (?P<pid>\d+) \[(?P<name>[^\]]+)\] \*\*")
_GFX_FIELDS = {
    "frames": re.compile(r"^Total frames rendered: (\d+)"),
    "janky": re.compile(r"^Janky frames: (\d+) \(([\d.]+)%\)"),
    "p50": re.compile(r"^50th percentile: (\d+)ms"),
    "p90": re.compile(r"^90th percentile: (\d+)ms"),
    "p95": re.compile(r"^95th percentile: (\d+)ms"),
    "p99": re.compile(r"^99th percentile: (\d+)ms"),
    "missed_vsync": re.compile(r"^Number Missed Vsync: (\d+)"),
    "slow_ui_thread": re.compile(r"^Number Slow UI thread: (\d+)"),
    "deadline_missed": re.compile(r"^Number Frame deadline missed: (\d+)"),
}


def parse_gfxinfo(text: str, first_line: int) -> Parsed:
    apps: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for offset, line in enumerate(text.splitlines()):
        if m := _GFX_APP.match(line):
            current = {"pid": int(m["pid"]), "name": m["name"], "line": first_line + offset}
            apps.append(current)
            continue
        if current is None:
            continue
        for key, pattern in _GFX_FIELDS.items():
            if key in current:
                continue
            fm = pattern.match(line)
            if fm:
                current[key] = int(fm[1])
                if key == "janky":
                    current["janky_pct"] = float(fm[2])
                break
    return {"kind": "gfxinfo", "apps": [a for a in apps if "frames" in a]}


# -- package ----------------------------------------------------------------------------

_PKG_START = re.compile(r"^  Package \[(?P<name>[^\]]+)\] \(")
_PKG_FIELDS = {
    "version_code": re.compile(r"^\s+versionCode=(\d+)"),
    "version_name": re.compile(r"^\s+versionName=(.*)$"),
    "first_install": re.compile(r"^\s+firstInstallTime=(.*)$"),
    "last_update": re.compile(r"^\s+lastUpdateTime=(.*)$"),
    "installer": re.compile(r"^\s+installerPackageName=(.*)$"),
    "code_path": re.compile(r"^\s+codePath=(.*)$"),
    "flags": re.compile(r"^\s+pkgFlags=\[(.*)\]"),
    "target_sdk": re.compile(r"^\s+versionCode=\d+ minSdk=\d+ targetSdk=(\d+)"),
}


def parse_package(text: str, first_line: int) -> Parsed:
    packages: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    in_packages = False
    for offset, line in enumerate(text.splitlines()):
        if line.startswith("Packages:"):
            in_packages = True
            continue
        if in_packages and line and not line.startswith(" "):
            break  # the next top-level section (Hidden system packages, Queries, ...)
        if m := _PKG_START.match(line):
            current = {"name": m["name"], "line": first_line + offset}
            packages.append(current)
            continue
        if current is None:
            continue
        for key, pattern in _PKG_FIELDS.items():
            if key in current:
                continue
            fm = pattern.match(line)
            if fm:
                value = fm[1].strip()
                current[key] = int(value) if key in ("version_code", "target_sdk") else value
    for p in packages:
        flags = str(p.pop("flags", ""))
        p["system"] = "SYSTEM" in flags.split()
        if p.get("installer") == "null":
            p["installer"] = None
    return {"kind": "package", "packages": packages}


# -- activity ---------------------------------------------------------------------------

_ACT_LRU = re.compile(
    r"#\s*(?P<idx>\d+): (?P<adj>[A-Za-z]+\+?)(?:\s*\+?\s*\d+)?\s+"
    r"(?P<sched>[^/\s]*)/(?P<ui>[^/]?)/(?P<state>\S+)"
    r".*?\s(?P<pid>\d+):(?P<name>[^/\s]+)/(?P<uid>\S+)(?:\s+\((?P<reason>[^)]*)\))?\s*$"
)
_ACT_RESUMED = re.compile(
    r"(?:topResumedActivity=|mResumedActivity: |ResumedActivity: )"
    r"ActivityRecord\{\S+ u\d+ (?P<comp>\S+)"
)
_ACT_FOCUSED = re.compile(
    r"mFocusedApp=(?:AppWindowToken\{\S+ token=Token\{\S+ )?"
    r"ActivityRecord\{\S+ u\d+ (?P<comp>\S+)"
)


def parse_activity(text: str, first_line: int) -> Parsed:
    out: Parsed = {"kind": "activity", "resumed": None, "focused": None, "lru": []}
    in_lru = False
    for offset, line in enumerate(text.splitlines()):
        if out["resumed"] is None and (m := _ACT_RESUMED.search(line)):
            out["resumed"] = m["comp"]
        if out["focused"] is None and (m := _ACT_FOCUSED.search(line)):
            out["focused"] = m["comp"]
        if "Process LRU list" in line:
            in_lru = True
            continue
        if in_lru:
            m = _ACT_LRU.search(line)
            if m:
                out["lru"].append(
                    {
                        "index": int(m["idx"]),
                        "adj": m["adj"],
                        "state": m["state"],
                        "pid": int(m["pid"]),
                        "name": m["name"],
                        "uid": m["uid"],
                        "reason": m["reason"],
                        "line": first_line + offset,
                    }
                )
            elif line.strip() and not line.startswith("    "):
                in_lru = False
    return out


def parse_generic(text: str, first_line: int) -> Parsed:
    return {"kind": "generic", "lines": len(text.splitlines())}


from ala.parsers.dumpsys.domains import (  # noqa: E402 (domain parsers use the helpers above)
    parse_audio,
    parse_bluetooth_manager,
    parse_car_service,
    parse_thermalservice,
)

PARSERS: dict[str, Callable[[str, int], Parsed]] = {
    "meminfo": parse_meminfo,
    "cpuinfo": parse_cpuinfo,
    "gfxinfo": parse_gfxinfo,
    "package": parse_package,
    "activity": parse_activity,
    "thermalservice": parse_thermalservice,
    "bluetooth_manager": parse_bluetooth_manager,
    "car_service": parse_car_service,
    "audio": parse_audio,
}


def parser_for(service: str) -> Callable[[str, int], Parsed]:
    return PARSERS.get(service.split()[0] if service.strip() else "", parse_generic)
