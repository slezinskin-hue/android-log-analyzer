"""ANR traces (``/data/anr/traces.txt``, ``anr_*`` files): thread stacks at the time of an ANR."""

from __future__ import annotations

import re
from typing import Any

from ala.timefmt import wall_to_ns

_PROC_START = re.compile(
    r"^----- pid (?P<pid>\d+) at (?P<y>\d{4})-(?P<mo>\d\d)-(?P<d>\d\d) "
    r"(?P<h>\d\d):(?P<mi>\d\d):(?P<s>\d\d)(?:\.(?P<frac>\d+))?"
)
_BARE_PID = re.compile(r"^pid: (?P<pid>\d+)(?:, tid: \d+, name: .*?)?\s+>>> ")
_CRASH_TIME = re.compile(
    r"^Crash time: '(?P<y>\d{4})-(?P<mo>\d\d)-(?P<d>\d\d)T(?P<h>\d\d):(?P<mi>\d\d):(?P<s>\d\d)"
    r"(?:\.(?P<frac>\d+))?"
)
_PROC_END = re.compile(r"^----- end (?P<pid>\d+) -----")
_CMDLINE = re.compile(r"^Cmd line: (?P<cmd>.+)$")
_THREAD = re.compile(r'^"(?P<name>[^"]*)"(?: daemon)? prio=\d+ tid=(?P<tid>\d+) (?P<state>\w+)')
_SYSTID = re.compile(r"\|\s*sysTid=(?P<systid>\d+)")
_JAVA_FRAME = re.compile(r"^\s+at (?P<frame>.+?)\s*$")
_NATIVE_FRAME = re.compile(r"^\s+native: #\d+ pc \S+\s+(?P<frame>.+)$")
_WAITING = re.compile(
    r"^\s+- waiting to lock <(?P<lock>[^>]+)> \(a (?P<cls>[^)]+)\)"
    r"(?: held by thread (?P<held>\d+))?"
)
MAX_FRAMES = 20


def parse_traces(text: str, source_file: str, first_line: int = 1) -> list[dict[str, Any]]:
    """One entry per process dump, with its threads and the main thread's situation."""
    procs: list[dict[str, Any]] = []
    proc: dict[str, Any] | None = None
    thread: dict[str, Any] | None = None
    seen_pid: int | None = None  # for dumps without a "----- pid" header (crash reporters)
    seen_time: tuple[str, int | None] | None = None
    for offset, line in enumerate(text.splitlines()):
        n = first_line + offset
        if proc is None and not procs:
            if (m := _BARE_PID.match(line)) and seen_pid is None:
                seen_pid = int(m["pid"])
            elif (m := _CRASH_TIME.match(line)) and seen_time is None:
                seen_time = _time(m)
            elif line.startswith("Cmd line:") and seen_pid is not None:
                proc = _new_proc(seen_pid, seen_time, source_file, n)
                procs.append(proc)
        if m := _PROC_START.match(line):
            proc = _new_proc(int(m["pid"]), _time(m), source_file, n)
            procs.append(proc)
            thread = None
            continue
        if proc is None:
            continue
        if _PROC_END.match(line):
            proc, thread = None, None
            continue
        if (m := _CMDLINE.match(line)) and proc["process"] is None:
            proc["process"] = m["cmd"].strip()
        elif m := _THREAD.match(line):
            thread = {
                "name": m["name"],
                "tid": int(m["tid"]),
                "state": m["state"],
                "sys_tid": None,
                "frames": [],
                "waiting_lock": None,
                "held_by": None,
                "line": n,
            }
            proc["threads"].append(thread)
        elif thread is not None:
            if (m := _SYSTID.search(line)) and thread["sys_tid"] is None:
                thread["sys_tid"] = int(m["systid"])
            elif m := _WAITING.match(line):
                thread["waiting_lock"] = f"<{m['lock']}> ({m['cls']})"
                thread["held_by"] = int(m["held"]) if m["held"] else None
            elif (m := _JAVA_FRAME.match(line) or _NATIVE_FRAME.match(line)) and len(
                thread["frames"]
            ) < MAX_FRAMES:
                thread["frames"].append(m["frame"].strip())
    for p in procs:
        p["main"] = next((t for t in p["threads"] if t["tid"] == 1), None)
        p["deadlock"] = _deadlock(p["threads"])
    return procs


def _time(m: re.Match[str]) -> tuple[str, int | None]:
    frac = m["frac"] or "0"
    try:
        ts = wall_to_ns(
            int(m["y"]), int(m["mo"]), int(m["d"]), int(m["h"]), int(m["mi"]), int(m["s"]), frac
        )
    except ValueError:
        ts = None
    return f"{m['y']}-{m['mo']}-{m['d']} {m['h']}:{m['mi']}:{m['s']}.{frac[:3]:0<3}", ts


def _new_proc(
    pid: int, when: tuple[str, int | None] | None, source_file: str, line: int
) -> dict[str, Any]:
    return {
        "pid": pid,
        "process": None,
        "time": when[0] if when else None,
        "ts_ns": when[1] if when else None,
        "source_file": source_file,
        "line": line,
        "threads": [],
    }


def _deadlock(threads: list[dict[str, Any]]) -> list[str] | None:
    """Names of threads in a lock cycle that includes the main thread, if any."""
    by_tid = {t["tid"]: t for t in threads}
    start = by_tid.get(1)
    if start is None or start.get("held_by") is None:
        return None
    seen: list[int] = []
    current: dict[str, Any] | None = start
    while current is not None and current.get("held_by") is not None:
        if current["tid"] in seen:
            break
        seen.append(current["tid"])
        current = by_tid.get(current["held_by"])
        if current is not None and current["tid"] == 1:
            return [by_tid[tid]["name"] for tid in seen]
    return None
