"""Comparison of two logs, Markdown / JUnit / Jira reports and the export API."""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from ala.api.app import create_app
from ala.api.sessions import SessionManager
from ala.cli import app
from ala.engine import analyze
from ala.model import Severity
from ala.report.compare import compare_data, regressions
from ala.report.render import text_data
from ala.report.text import finding_jira, finding_markdown, junit_xml, markdown_report
from tests.conftest import FIXTURES, dedent
from tests.fakes import FakeAdb
from tests.test_api import upload, wait_status

runner = CliRunner()
MIXED = FIXTURES / "logcat" / "threadtime_mixed.txt"

BASE = """
    12-10 10:00:00.000     1     1 I init    : init first stage started!
    12-10 10:00:20.000   800   830 I boot_progress_enable_screen: 20000
    12-10 10:00:30.000  1000  1100 W CarPropertyService: getProperty failed, propertyId=0x11600207 status=NOT_AVAILABLE
    12-10 10:00:40.000  2100  2100 E JavaBinder: !!! FAILED BINDER TRANSACTION !!!
    12-10 10:00:50.000  2100  2100 I Radio   : tuned
"""
NEW = """
    12-10 11:00:00.000     1     1 I init    : init first stage started!
    12-10 11:00:30.000   800   830 I boot_progress_enable_screen: 30000
    12-10 11:00:31.000  1000  1100 W CarPropertyService: getProperty failed, propertyId=0x11600207 status=NOT_AVAILABLE
    12-10 11:00:32.000  1000  1100 W CarPropertyService: getProperty failed, propertyId=0x11600207 status=NOT_AVAILABLE
    12-10 11:00:40.000  1000  1100 W CarServiceHelperService: Car service has crashed
"""


@pytest.fixture
def pair(tmp_path: Path) -> tuple[Path, Path]:
    base, new = tmp_path / "base.txt", tmp_path / "new.txt"
    base.write_text(dedent(BASE), encoding="utf-8")
    new.write_text(
        dedent(NEW)
        + "".join(f"12-10 11:01:{i:02d}.000  3000  3000 I Spammy  : x\n" for i in range(40)),
        encoding="utf-8",
    )
    return base, new


def test_compare_data(pair: tuple[Path, Path]) -> None:
    rb, rn = analyze([pair[0]], year=2026), analyze([pair[1]], year=2026)
    try:
        data = compare_data(rb, rn)
    finally:
        rb.close()
        rn.close()
    by_rule = {r["rule_id"]: r for r in data["findings"]}
    assert by_rule["car.service_restart"]["status"] == "new"
    assert by_rule["binder.transaction_failed"]["status"] == "gone"
    vhal = by_rule["car.vhal.error"]
    assert (vhal["status"], vhal["base_count"], vhal["new_count"]) == ("changed", 1, 2)
    assert [r["status"] for r in data["findings"]][:1] == ["new"]  # new first
    assert {k: data["summary"].get(k, 0) for k in ("new", "changed", "gone")} == {
        "new": 1,
        "changed": 1,
        "gone": 1,
    }
    assert data["base"]["enable_screen_ms_median"] == 20000
    assert data["new"]["enable_screen_ms_median"] == 30000
    tags = {(t["tag"], t["errors"]): t["change"] for t in data["tags"]}
    assert tags[("Spammy", False)] == "new"
    assert tags[("JavaBinder", True)] == "gone"
    assert [r["rule_id"] for r in regressions(data, Severity.HIGH)] == ["car.service_restart"]
    assert regressions(data, Severity.CRITICAL) == []


def test_compare_cli(tmp_path: Path, pair: tuple[Path, Path]) -> None:
    html, md, js = tmp_path / "d.html", tmp_path / "d.md", tmp_path / "d.json"
    res = runner.invoke(
        app,
        ["compare", str(pair[0]), str(pair[1]), "--year", "2026", "-o", str(html)],
        env={"COLUMNS": "200"},
    )
    assert res.exit_code == 0, res.output
    assert "new 1" in res.output and "CarService died or was restarted" in res.output
    content = html.read_text(encoding="utf-8")
    assert "Log Comparison" in content and "st-new" in content
    assert runner.invoke(app, ["compare", str(pair[0]), str(pair[1]), "-o", str(md)]).exit_code == 0
    assert "| new | high | CarService died or was restarted | 0 | 1 |" in md.read_text(
        encoding="utf-8"
    )
    assert runner.invoke(app, ["compare", str(pair[0]), str(pair[1]), "-o", str(js)]).exit_code == 0
    assert json.loads(js.read_text(encoding="utf-8"))["summary"]["new"] == 1
    failing = runner.invoke(app, ["compare", str(pair[0]), str(pair[1]), "--fail-on-new", "high"])
    assert failing.exit_code == 1
    swapped = runner.invoke(app, ["compare", str(pair[1]), str(pair[0]), "--fail-on-new", "high"])
    assert swapped.exit_code == 0  # only gone / lower findings
    bad = runner.invoke(app, ["compare", str(pair[0]), str(pair[1]), "-o", str(tmp_path / "x.pdf")])
    assert bad.exit_code == 2


# -- text reports -----------------------------------------------------------------------------


@pytest.fixture(scope="module")
def mixed_data() -> dict:
    res = analyze([MIXED], year=2026)
    try:
        return text_data(res)
    finally:
        res.close()


def test_markdown_report(mixed_data: dict) -> None:
    md = markdown_report(mixed_data)
    assert md.startswith("# Log analysis report")
    assert "### [HIGH] Crash com.example.media: FileNotFoundException" in md
    assert "**Rule:** crash.java" in md
    assert "```text" in md and "FATAL EXCEPTION" in md


def test_junit_xml(mixed_data: dict) -> None:
    root = ET.fromstring(junit_xml(mixed_data, Severity.HIGH))
    suite = root.find("testsuite")
    assert suite is not None
    cases = suite.findall("testcase")
    failed = [c for c in cases if c.find("failure") is not None]
    assert int(suite.get("tests", "0")) == len(cases) == len(mixed_data["findings"])
    assert int(suite.get("failures", "0")) == len(failed) == 2
    crash = next(c for c in failed if "Crash" in (c.get("name") or ""))
    assert crash.get("classname") == "ala.crash"
    failure = crash.find("failure")
    assert failure is not None and failure.get("type") == "crash.java"
    assert "FATAL EXCEPTION" in (failure.text or "")
    low = ET.fromstring(junit_xml(mixed_data, Severity.INFO)).find("testsuite")
    assert low is not None and low.get("failures") == str(len(cases))


def test_junit_xml_without_findings_and_with_control_chars() -> None:
    data = {
        "inputs": [{"path": "x.txt"}],
        "session": {"entries": 1, "device": {}},
        "findings": [],
    }
    root = ET.fromstring(junit_xml(data))
    assert [c.get("name") for c in root.iter("testcase")] == ["no problems found"]
    item = {
        "id": "a:b", "rule_id": "a", "category": "other", "severity": "high",
        "title": "bad \x1b[31mcolour\x00", "description": "", "hint": None, "count": 1,
        "process": None, "first_ts": None, "last_ts": None, "lines": ["\x07bell"],
    }  # fmt: skip
    root = ET.fromstring(junit_xml({**data, "findings": [item]}))  # parses: control chars replaced
    case = root.find("testsuite/testcase")
    assert case is not None and "\ufffd" in case.get("name", "")


def test_analyze_cli_junit_and_md(tmp_path: Path) -> None:
    xml, md = tmp_path / "r.xml", tmp_path / "r.md"
    res = runner.invoke(
        app,
        [
            "analyze",
            str(MIXED),
            "--year",
            "2026",
            "-o",
            str(md),
            "--junit",
            str(xml),
            "--fail-on",
            "medium",
        ],
    )
    assert res.exit_code == 1  # --fail-on medium
    assert md.read_text(encoding="utf-8").startswith("# Log analysis report")
    suite = ET.parse(xml).getroot().find("testsuite")
    assert suite is not None and suite.get("failures") == "3"  # high x2 + medium x1
    res = runner.invoke(
        app, ["analyze", str(MIXED), "-o", str(tmp_path / "r.junit"), "--format", "junit"]
    )
    assert res.exit_code == 0, res.output


def test_finding_jira_and_markdown_escape(mixed_data: dict) -> None:
    item = next(f for f in mixed_data["findings"] if f["rule_id"] == "selinux.denial")
    jira = finding_jira(item)
    assert jira.startswith("h3. [MEDIUM] SELinux denied \\{read\\} for mediacodec")
    assert "{noformat}" in jira and "avc: denied" in jira
    md = finding_markdown(item)
    assert md.startswith("### [MEDIUM] SELinux denied {read}")


# -- API --------------------------------------------------------------------------------------


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    adb = FakeAdb()
    manager = SessionManager(root=tmp_path, adb_factory=lambda: adb)
    with TestClient(create_app(manager, ui_dir=None, adb=adb)) as c:  # type: ignore[arg-type]
        yield c


def test_export_api(client: TestClient, tmp_path: Path) -> None:
    log = tmp_path / "bt.txt"
    log.write_text(
        "12-10 10:00:00.000  1500  1560 I A2dpSinkStateMachine: Connection state 00:11:22:AA:BB:01: CONNECTING->DISCONNECTED\n",
        encoding="utf-8",
    )
    sid = upload(client, log)
    wait_status(client, sid, {"ready"})
    fid = client.get(f"/api/sessions/{sid}").json()["report"]["findings"][0]["id"]
    jira = client.get(f"/api/sessions/{sid}/export", params={"finding": fid})
    assert jira.status_code == 200 and jira.text.startswith("h3. [MEDIUM] Bluetooth profile")
    assert "00:11:22:AA:BB:01" in jira.text
    md = client.get(
        f"/api/sessions/{sid}/export",
        params={"finding": fid, "format": "markdown", "anonymize": True},
    )
    assert (
        md.text.startswith("### [MEDIUM]")
        and "02:00:00:00:00:01" in md.text
        and "00:11:22:AA" not in md.text
    )
    assert client.get(f"/api/sessions/{sid}/export", params={"finding": "nope"}).status_code == 404
    assert (
        client.get(
            f"/api/sessions/{sid}/export", params={"finding": fid, "format": "pdf"}
        ).status_code
        == 422
    )
    html = client.get(f"/api/sessions/{sid}/report.html", params={"anonymize": True}).text
    assert "00:11:22:AA" not in html and "02:00:00:00:00:01" in html


def test_compare_api(client: TestClient, pair: tuple[Path, Path]) -> None:
    ids = []
    for path in pair:
        sid = upload(client, path)
        wait_status(client, sid, {"ready"})
        ids.append(sid)
    data = client.get("/api/compare", params={"base": ids[0], "new": ids[1]}).json()
    assert data["base"]["session_id"] == ids[0] and data["new"]["session_id"] == ids[1]
    assert data["summary"]["new"] == 1
    assert {"score", "grade", "by_category"} <= set(data["new"]["health"])
    html = client.get("/api/compare", params={"base": ids[0], "new": ids[1], "format": "html"})
    assert html.status_code == 200 and "Log Comparison" in html.text and "Health score" in html.text
    assert client.get("/api/compare", params={"base": ids[0], "new": "nope"}).status_code == 404


# -- health score -----------------------------------------------------------------------------


def test_health_score() -> None:
    from ala.model import Category, Finding
    from ala.report.health import health, report_health

    def f(sev: Severity, count: int = 1, cat: Category = Category.CRASH, sig: str = "x") -> Finding:
        return Finding(
            rule_id="r", category=cat, severity=sev, title="t", signature=sig, count=count
        )

    assert health([]) == {"score": 100, "grade": "good", "by_category": {}}
    assert health([f(Severity.INFO)])["score"] == 100
    assert health([f(Severity.MEDIUM)])["score"] == 94
    assert health([f(Severity.HIGH)]) == {
        "score": 85,
        "grade": "fair",
        "by_category": {"crash": 10.0},
    }
    assert health([f(Severity.CRITICAL)])["grade"] == "poor"  # 66
    assert health([f(Severity.HIGH, 10)])["by_category"] == {"crash": 20.0}  # repeats: up to 2x
    many = health([f(Severity.CRITICAL, sig=str(i)) for i in range(10)])
    assert many["grade"] == "bad" and 0 < many["score"] < 5  # never exactly 0
    mixed = health([f(Severity.HIGH), f(Severity.LOW, cat=Category.AUDIO, sig="a")])
    assert list(mixed["by_category"]) == ["crash", "audio"]  # most points lost first
    old_report = {"findings": [{"severity": "high", "count": 1, "category": "crash"}]}
    assert report_health(old_report)["score"] == 85  # saved before the health score existed


def test_health_in_reports(mixed_data: dict) -> None:
    assert mixed_data["health"]["score"] == 65
    assert "**Health score:** 65/100 (poor)" in markdown_report(mixed_data)
    root = ET.fromstring(junit_xml(mixed_data))
    props = {p.get("name"): p.get("value") for p in root.iter("property")}
    assert props["health_score"] == "65"
