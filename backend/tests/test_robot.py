"""Robot Framework library: keywords called directly and from a real .robot suite."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from ala.robot import AndroidLogAnalyzer
from tests.conftest import FIXTURES
from tests.fakes import FakeAdb
from tests.test_live import CRASH, QUIET, wait_for

AAOS = FIXTURES / "logcat" / "threadtime_aaos.txt"
MIXED = FIXTURES / "logcat" / "threadtime_mixed.txt"


@pytest.fixture
def lib(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AndroidLogAnalyzer:
    monkeypatch.setenv("ALA_HOME", str(tmp_path / "home"))
    library = AndroidLogAnalyzer(year=2026)
    yield library  # type: ignore[misc]
    library.close_log_analysis()


def test_file_keywords(lib: AndroidLogAnalyzer, tmp_path: Path) -> None:
    assert lib.analyze_logs(str(AAOS)) == 24
    lib.finding_count_should_be(9, severity="high")
    lib.finding_count_should_be(1, category="selinux", severity="medium")
    lib.finding_count_should_be(2, rule="car.power.*")
    with pytest.raises(
        AssertionError,
        match=r"expected 1 finding\(s\) with severity >= critical, rule bt\.\*, found 0",
    ) as exc:
        lib.finding_count_should_be(1, severity="critical", rule="bt.*")
    assert "found 0" in str(exc.value)
    lib.findings_should_not_contain(severity="critical")
    with pytest.raises(AssertionError, match=r"\[high\] Bluetooth stack died"):
        lib.findings_should_not_contain(category="bluetooth")
    lib.log_should_not_contain_crashes()  # the AAOS fixture has no crash/ANR
    lib.analyze_logs(str(MIXED))
    with pytest.raises(AssertionError, match=r"2 crash/ANR finding\(s\)"):
        lib.log_should_not_contain_crashes()
    items = lib.get_findings(severity="high")
    assert {i["rule_id"] for i in items} == {"crash.java", "anr"}
    with pytest.raises(ValueError, match="unknown severity"):
        lib.get_findings(severity="urgent")
    with pytest.raises(ValueError, match="not a valid Category"):
        lib.get_findings(category="radio")
    report = Path(lib.write_log_report(str(tmp_path / "r.xml")))
    assert "<testsuites" in report.read_text(encoding="utf-8")


def test_nothing_analyzed(lib: AndroidLogAnalyzer) -> None:
    with pytest.raises(RuntimeError, match="nothing analyzed yet"):
        lib.get_findings()
    with pytest.raises(RuntimeError, match="no live analysis"):
        lib.stop_live_analysis()


def test_live_keywords_with_marks(lib: AndroidLogAnalyzer, tmp_path: Path) -> None:
    adb = FakeAdb(QUIET + CRASH)
    lib._adb_factory = lambda: adb
    folder = Path(lib.start_live_analysis(dumpsys=""))
    assert folder.parent == tmp_path / "home" / "sessions"
    assert lib._live is not None
    wait_for(lambda: lib._live.lines >= 6)
    mark = lib.mark_findings()
    assert [n for k, n in mark.items() if k.startswith("crash.java:")] == [1]
    lib.findings_should_not_contain(since=mark)  # nothing new since the mark
    with pytest.raises(AssertionError, match=r"Crash com\.example\.media"):
        lib.log_should_not_contain_crashes()
    with pytest.raises(RuntimeError, match=r"Stop Live Analysis first"):
        lib.analyze_logs(str(MIXED))
    report = Path(lib.stop_live_analysis())
    assert report.name == "report.html" and report.exists()
    lib.finding_count_should_be(1, rule="crash.java")  # findings stay after stop
    lib.analyze_logs(str(AAOS))  # a stopped live session gives way to a file analysis
    lib.finding_count_should_be(0, rule="crash.java")


def test_live_device_selection(lib: AndroidLogAnalyzer) -> None:
    from ala.live import AdbError
    from ala.live.adb import Device

    two = [
        Device("A", "device", "x"),
        Device("B", "device", "y"),
        Device("C", "unauthorized", None),
    ]
    lib._adb_factory = lambda: FakeAdb(devices=two)
    with pytest.raises(AdbError, match="several devices"):
        lib.start_live_analysis()
    with pytest.raises(AdbError, match="device C is unauthorized"):
        lib.start_live_analysis(serial="C")
    with pytest.raises(AdbError, match="device Z is not connected"):
        lib.start_live_analysis(serial="Z")


def test_robot_suite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    robot = pytest.importorskip("robot")
    monkeypatch.setenv("ALA_HOME", str(tmp_path / "home"))
    suite = tmp_path / "logs.robot"
    suite.write_text(
        f"""*** Settings ***
Library    ala.robot.AndroidLogAnalyzer    year=2026

*** Test Cases ***
AAOS log has no critical findings
    ${{count}}=    Analyze Logs    {AAOS.as_posix()}
    Should Be Equal As Integers    ${{count}}    24
    Findings Should Not Contain    severity=critical
    Finding Count Should Be    1    category=bluetooth    rule=bt.stack_restart
    ${{high}}=    Get Findings    severity=high    category=car
    Length Should Be    ${{high}}    5

Mixed log has a crash
    Analyze Logs    {MIXED.as_posix()}
    Run Keyword And Expect Error    *Crash com.example.media*    Log Should Not Contain Crashes
    Write Log Report    {(tmp_path / "mixed.md").as_posix()}
    [Teardown]    Close Log Analysis
""",
        encoding="utf-8",
    )
    started = time.monotonic()
    rc = robot.run(
        str(suite), outputdir=str(tmp_path / "out"), output="NONE", report="NONE", log="NONE",
        stdout=open(tmp_path / "robot.txt", "w", encoding="utf-8"),  # noqa: SIM115
    )  # fmt: skip
    out = (tmp_path / "robot.txt").read_text(encoding="utf-8")
    assert rc == 0, out
    assert "2 tests, 2 passed, 0 failed" in out
    assert (tmp_path / "mixed.md").exists()
    assert time.monotonic() - started < 30
