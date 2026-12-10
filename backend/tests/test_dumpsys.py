from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ala.api.app import create_app
from ala.api.sessions import SessionManager
from ala.engine import analyze
from ala.ingest import detect_lines
from ala.model import Severity, SourceKind
from ala.parsers.dumpsys import parse_section, split_dumpsys
from tests.fakes import FakeAdb

DUMPS = Path(__file__).parent / "fixtures" / "dumpsys"


def parsed(name: str, service: str | None = None) -> dict:  # type: ignore[type-arg]
    [section] = split_dumpsys((DUMPS / name).read_text(encoding="utf-8"), name, service)
    return parse_section(section).parsed or {}


@pytest.mark.parametrize(
    ("name", "service"),
    [
        ("meminfo.txt", "meminfo"),
        ("cpuinfo.txt", "cpuinfo"),
        ("gfxinfo.txt", "gfxinfo"),
        ("package.txt", "package"),
        ("activity_processes.txt", "activity"),
        ("full_dumpsys.txt", "full"),
    ],
)
def test_detection(name: str, service: str) -> None:
    lines = (DUMPS / name).read_text(encoding="utf-8").splitlines()
    d = detect_lines(lines)
    assert (d.kind, d.format) == (SourceKind.DUMPSYS, service)


def test_split_full_dumpsys() -> None:
    text = (DUMPS / "full_dumpsys.txt").read_text(encoding="utf-8")
    sections = split_dumpsys(text, "full_dumpsys.txt")
    assert [(s.service, s.start_line, s.end_line, s.time) for s in sections] == [
        ("cpuinfo", 7, 10, "2026-12-10 10:00:05"),
        ("meminfo", 14, 20, "2026-12-10 10:00:06"),
        ("example_service", 24, 25, None),
    ]
    lines = text.splitlines()
    assert lines[6] == sections[0].raw_text.splitlines()[0]  # line numbers are exact
    assert sections[2].raw_text == "  state=RUNNING\n  connections=2"


def test_meminfo() -> None:
    p = parsed("meminfo.txt")
    assert p["metric"] == "pss"
    assert [(x["name"], x["pid"], x["kb"]) for x in p["processes"]] == [
        ("system", 1200, 402500),
        ("com.example.launcher", 2100, 221300),
        ("com.example.media", 2300, 150250),
        ("com.example.work", 2400, 12000),
    ]
    assert p["processes"][1]["activities"] and p["processes"][3]["user"] == 10
    assert len(p["rss"]) == 3
    assert [g["name"] for g in p["by_oom"]] == ["Native", "System", "Foreground", "Cached"]
    assert [g["name"] for g in p["by_category"]] == ["Native", "Dalvik", ".so mmap"]
    t = p["totals"]
    assert (t["total_ram_kb"], t["free_ram_kb"], t["used_ram_kb"], t["lost_ram_kb"]) == (
        3_800_000,
        250_000,
        3_300_000,
        250_000,
    )
    assert (t["status"], t["zram_physical_kb"], t["swap_total_kb"]) == (
        "critical",
        400_000,
        2_000_000,
    )


def test_cpuinfo() -> None:
    p = parsed("cpuinfo.txt")
    assert p["load"] == [9.1, 8.2, 7.95]
    assert p["window"]["from_ms"] == 60000
    assert [(x["name"], x["pct"], x["state"]) for x in p["processes"]] == [
        ("com.example.media", 95.0, "running"),
        ("system_server", 31.0, "running"),
        ("crtc_commit:173", 12.0, "running"),
        ("com.example.new", 0.0, "new"),
    ]
    assert p["total"] == {
        "pct": 45.0,
        "line": 7,
        "user": 25.0,
        "kernel": 14.0,
        "iowait": 12.0,
        "irq": 2.5,
        "softirq": 0.5,
    }


def test_gfxinfo_package_activity() -> None:
    launcher, media = parsed("gfxinfo.txt")["apps"]
    assert (
        launcher["frames"],
        launcher["janky_pct"],
        launcher["p99"],
        launcher["slow_ui_thread"],
    ) == (
        600,
        25.0,
        81,
        70,
    )
    assert media["frames"] == 40
    pkgs = parsed("package.txt")["packages"]
    assert [(p["name"], p["version_name"], p["version_code"], p["system"]) for p in pkgs] == [
        ("com.example.launcher", "3.4.1", 341, True),
        ("com.example.media", "1.2.0-beta", 1200, False),
    ]
    assert pkgs[0]["installer"] is None and pkgs[1]["installer"] == "com.example.store"
    act = parsed("activity_processes.txt")
    assert act["resumed"] == act["focused"] == "com.example.launcher/.Home"
    assert [(x["adj"], x["state"], x["name"], x["reason"]) for x in act["lru"]] == [
        ("sys", "PER", "system", "fixed"),
        ("fg", "TOP", "com.example.launcher", "top-activity"),
        ("prcp", "BFGS", "com.example.media", "service"),
        ("cch+", "SVC", "com.example.work", "service"),
    ]


def test_parser_error_does_not_break_analysis() -> None:
    from ala.model import DumpsysSection

    s = DumpsysSection("meminfo", "Total RAM: notanumber K", "f", 1, 1)
    assert parse_section(s).parsed is not None


def test_findings_from_dumpsys_files() -> None:
    files = [DUMPS / n for n in ("meminfo.txt", "cpuinfo.txt", "gfxinfo.txt")]
    result = analyze(files)
    try:
        found = {f.rule_id: f for f in result.session.findings}
        low = found["dumpsys.meminfo.low_free_ram"]
        assert low.severity is Severity.MEDIUM and low.title.startswith("Low free RAM: 7%")
        cpu = found["dumpsys.cpuinfo.high_cpu"]
        assert cpu.process == "com.example.media" and "95%" in cpu.title
        assert found["dumpsys.cpuinfo.iowait"].severity is Severity.LOW
        jank = found["dumpsys.gfxinfo.jank"]
        assert jank.process == "com.example.launcher" and jank.severity is Severity.MEDIUM
        # evidence points into the dumpsys file and resolves to its lines
        ev = cpu.evidence[0]
        [line] = result.store.lines(ev.source_file, ev.start_line, ev.end_line)
        assert "95% 2300/com.example.media" in line.message
        assert [i.note for i in result.session.inputs] == [
            "dumpsys: meminfo",
            "dumpsys: cpuinfo",
            "dumpsys: gfxinfo",
        ]
    finally:
        result.close()


def test_memory_growth_across_snapshots(tmp_path: Path) -> None:
    files = []
    for i, kb in enumerate([200_000, 260_000, 330_000, 420_000]):
        f = tmp_path / f"meminfo_{i}.txt"
        f.write_text(
            "Applications Memory Usage (in Kilobytes):\n\nTotal PSS by process:\n"
            f"    {kb:,}K: com.example.leaky (pid 3000)\n"
            f"    {100_000 + i:,}K: com.example.steady (pid 3100)\n\n"
            "Total RAM: 8,000,000K (status normal)\n Free RAM: 4,000,000K\n",
            encoding="utf-8",
        )
        files.append(f)
    result = analyze(files)
    try:
        [growth] = [f for f in result.session.findings if f.rule_id == "dumpsys.meminfo.growth"]
        assert growth.process == "com.example.leaky" and growth.count == 4
        assert "+215 MB" in growth.title
    finally:
        result.close()


def test_memory_growth_from_zero_and_per_pid(tmp_path: Path) -> None:
    files = []
    for i, (a, b) in enumerate([(0, 200_000), (90_000, 210_000), (180_000, 215_000)]):
        f = tmp_path / f"m{i}.txt"
        f.write_text(
            "Applications Memory Usage (in Kilobytes):\n\nTotal PSS by process:\n"
            f"    {a:,}K: com.example.svc (pid 100)\n"
            f"    {b:,}K: com.example.svc (pid 200)\n",
            encoding="utf-8",
        )
        files.append(f)
    result = analyze(files)
    try:
        growth = [f for f in result.session.findings if f.rule_id == "dumpsys.meminfo.growth"]
        assert sorted(f.signature for f in growth) == ["com.example.svc|100"]
        assert "(+" not in growth[0].description  # no percentage from a zero start
    finally:
        result.close()


def test_api_dumpsys_and_trends(tmp_path: Path) -> None:
    app = create_app(SessionManager(root=tmp_path), ui_dir=None, adb=FakeAdb())  # type: ignore[arg-type]
    with TestClient(app) as client:
        files = [
            ("files", (n, (DUMPS / n).read_bytes(), "text/plain"))
            for n in ("full_dumpsys.txt", "meminfo.txt")
        ]
        sid = client.post("/api/sessions", files=files).json()["id"]
        for _ in range(200):
            status = client.get(f"/api/sessions/{sid}/status").json()
            if status["state"] == "ready":
                break
        assert status["snapshots"] == 4
        sections = client.get(f"/api/sessions/{sid}/dumpsys").json()["sections"]
        assert [(s["service"], s["kind"]) for s in sections] == [
            ("cpuinfo", "cpuinfo"),
            ("meminfo", "meminfo"),
            ("example_service", "generic"),
            ("meminfo", "meminfo"),
        ]
        assert client.get(f"/api/sessions/{sid}/dumpsys/2").text.startswith("  state=RUNNING")
        assert (
            client.get(f"/api/sessions/{sid}/dumpsys/1/parsed").json()["totals"]["status"]
            == "normal"
        )
        trend = client.get(f"/api/sessions/{sid}/trends").json()
        assert trend["memory"]["free_ram_kb"] == [2_000_000, 250_000]
        assert trend["memory"]["processes"][0] == {"name": "system", "values": [100_000, 402_500]}
        assert trend["cpu"]["total_pct"] == [6.0]
        report = client.get(f"/api/sessions/{sid}").json()["report"]
        low = next(f for f in report["findings"] if f["rule_id"] == "dumpsys.meminfo.low_free_ram")
        ev = low["evidence"][0]
        rows = client.get(
            f"/api/sessions/{sid}/lines",
            params={
                "source_file": ev["source_file"],
                "start": ev["start_line"],
                "end": ev["end_line"],
            },
        ).json()["rows"]
        assert rows[0]["message"].startswith("Total RAM: 3,800,000K")
