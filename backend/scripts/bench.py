"""Performance check on large synthetic inputs: analysis speed, peak memory, query latency.

Usage: python scripts/bench.py WORK_DIR [MILLION_LINES]   (default 3)

Creates (once) a logcat of N million lines and a bugreport of the same size in WORK_DIR,
then runs each case in a fresh process and prints time, lines/s and peak memory. The query
case opens the DuckDB file written by the logcat case and times the log browser queries.
No real device data is involved.
"""

from __future__ import annotations

import ctypes
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def peak_memory_mb() -> float:
    """Peak working set of this process (Windows); max RSS elsewhere."""
    if sys.platform == "win32":

        class Counters(ctypes.Structure):
            _fields_ = [
                ("cb", ctypes.c_ulong),
                ("PageFaultCount", ctypes.c_ulong),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        c = Counters()
        c.cb = ctypes.sizeof(c)
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        psapi = ctypes.windll.psapi  # type: ignore[attr-defined]
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p  # 64-bit pseudo handle
        psapi.GetProcessMemoryInfo.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(Counters),
            ctypes.c_ulong,
        ]
        if not psapi.GetProcessMemoryInfo(kernel32.GetCurrentProcess(), ctypes.byref(c), c.cb):
            return float("nan")
        return c.PeakWorkingSetSize / 2**20
    import resource

    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def make_inputs(work: Path, millions: float) -> tuple[Path, Path]:
    work.mkdir(parents=True, exist_ok=True)
    lines = int(millions * 1_000_000)
    logcat = work / f"logcat_{millions:g}M.txt"
    if not logcat.exists():
        subprocess.run(
            [sys.executable, str(HERE / "gen_logcat.py"), str(logcat), str(lines)], check=True
        )
    bugreport = work / f"bugreport_{millions:g}M.txt"
    if not bugreport.exists():
        with (
            bugreport.open("w", encoding="utf-8", newline="\n") as out,
            logcat.open(encoding="utf-8") as src,
        ):
            out.write("========================================================\n")
            out.write("== dumpstate: 2026-12-10 10:05:00\n")
            out.write(
                "========================================================\n\nBuild: BENCH.1\n\n"
            )
            out.write(
                "------ SYSTEM LOG (logcat -v threadtime -v printable -v uid -d *:v) ------\n"
            )
            for line in src:
                out.write(line)
            out.write("------ 9.000s was the duration of 'SYSTEM LOG' ------\n")
            out.write("------ KERNEL LOG (dmesg) ------\n")
            for i in range(20_000):
                out.write(f"<6>[{i / 10:12.6f}] bench: kernel line {i}\n")
            out.write("------ 0.100s was the duration of 'KERNEL LOG (dmesg)' ------\n")
            out.write("------ DUMPSYS (/system/bin/dumpsys) ------\n")
            out.write("-" * 79 + "\nDUMP OF SERVICE thermalservice:\nThermal Status: 0\n")
            out.write("--------- 0.001s was the duration of dumpsys thermalservice\n")
            out.write("------ 1.000s was the duration of 'DUMPSYS' ------\n")
    return logcat, bugreport


def case_analyze(path: str, db: str | None) -> dict[str, object]:
    from ala.engine import analyze

    t = time.perf_counter()
    res = analyze([Path(path)], year=2026, db_path=Path(db) if db else None)
    elapsed = time.perf_counter() - t
    n = res.session.entry_count
    out = {
        "lines": n,
        "seconds": round(elapsed, 1),
        "lines_per_s": round(n / elapsed),
        "findings": len(res.session.findings),
        "peak_mb": round(peak_memory_mb()),
    }
    res.close()
    return out


def case_queries(db: str) -> dict[str, object]:
    from ala.query import compile_query
    from ala.store import Store

    store = Store(Path(db))
    total = store.count()
    timings: dict[str, object] = {"rows": total}

    def timed(name: str, q: str, offset: int = 0) -> None:
        compiled = compile_query(q)
        where, params = compiled.where, compiled.params
        t = time.perf_counter()
        store.query_logs(where, params, offset, 200)
        page = time.perf_counter() - t
        t = time.perf_counter()
        n = store.count_logs(where, params)
        count = time.perf_counter() - t
        timings[name] = {
            "page_ms": round(page * 1000),
            "count_ms": round(count * 1000),
            "matches": n,
        }

    timed("all, first page", "")
    timed("all, last page", "", max(0, total - 200))
    timed("level:E", "level:E")
    timed("tag + text", 'tag:ActivityManager "Start proc"')
    timed("regex", "/fail(ed|ure)/")
    t = time.perf_counter()
    store.per_minute()
    timings["rate chart ms"] = round((time.perf_counter() - t) * 1000)
    timings["peak_mb"] = round(peak_memory_mb())
    store.close()
    return timings


def main() -> None:
    if len(sys.argv) >= 3 and sys.argv[1] == "--case":
        kind, *args = sys.argv[2:]
        result = (
            case_analyze(args[0], args[1] if len(args) > 1 else None)
            if kind == "analyze"
            else case_queries(args[0])
        )
        print(json.dumps(result))
        return
    work = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("bench-data")
    millions = float(sys.argv[2]) if len(sys.argv) > 2 else 3.0
    logcat, bugreport = make_inputs(work, millions)
    db = work / "bench.duckdb"
    db.unlink(missing_ok=True)
    cases = [
        ("logcat, in memory", ["analyze", str(logcat)]),
        ("logcat, DuckDB file", ["analyze", str(logcat), str(db)]),
        ("bugreport (text)", ["analyze", str(bugreport)]),
        ("log browser queries", ["queries", str(db)]),
    ]
    for name, args in cases:
        size = Path(args[1]).stat().st_size / 2**20 if args[0] == "analyze" else None
        proc = subprocess.run(
            [sys.executable, str(Path(__file__)), "--case", *args],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            print(f"{name}: FAILED\n{proc.stderr[-2000:]}")
            continue
        result = json.loads(proc.stdout.strip().splitlines()[-1])
        label = f"{name} ({size:,.0f} MB)" if size else name
        print(f"{label}: {json.dumps(result)}")


if __name__ == "__main__":
    main()
