"""Known problems (baseline): file format, matching, CLI, JUnit, compare, API and Robot."""

from __future__ import annotations

import datetime as dt
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from ala.api.app import create_app
from ala.api.sessions import SessionManager
from ala.baseline import Baseline, BaselineError, KnownEntry
from ala.cli import app
from ala.engine import analyze
from ala.robot import AndroidLogAnalyzer
from tests.conftest import FIXTURES
from tests.fakes import FakeAdb
from tests.test_api import upload, wait_status

runner = CliRunner()
MIXED = FIXTURES / "logcat" / "threadtime_mixed.txt"
CRASH_ID_PREFIX = "crash.java:com.example.media|"


@pytest.fixture(scope="module")
def mixed_ids() -> list[str]:
    res = analyze([MIXED], year=2026)
    try:
        return [f.id for f in res.session.findings]
    finally:
        res.close()


def _write(path: Path, entries: list[dict]) -> Path:
    path.write_text(yaml.safe_dump({"known": entries}), encoding="utf-8")
    return path


def test_matching_by_id_rule_title_and_process() -> None:
    b = Baseline(
        entries=[
            KnownEntry(reason="by id", id="anr:x"),
            KnownEntry(reason="by rule", rule="selinux.*", title="*vendor_file*"),
            KnownEntry(reason="by process", rule="crash.*", process="com.example.*"),
        ]
    )
    assert b.match_values("anr:x", "anr", "t", None).reason == "by id"  # type: ignore[union-attr]
    assert b.match_values("anr:y", "anr", "t", None) is None
    assert (
        b.match_values("s:1", "selinux.denial", "SELinux … on vendor_file:dir", None).reason
        == "by rule"
    )  # type: ignore[union-attr]
    assert b.match_values("s:2", "selinux.denial", "SELinux … on sysfs:file", None) is None
    assert b.match_values("c:1", "crash.java", "Crash", "com.example.media").reason == "by process"  # type: ignore[union-attr]
    assert b.match_values("c:2", "crash.java", "Crash", None) is None


def test_expiry_and_mark() -> None:
    b = Baseline(
        entries=[
            KnownEntry(reason="old", rule="anr", until=dt.date(2026, 1, 1)),
            KnownEntry(reason="valid", rule="crash.*", until=dt.date(2027, 1, 1)),
        ],
        today=dt.date(2026, 12, 10),
    )
    assert [e.reason for e in b.expired] == ["old"]
    findings = [
        {"id": "anr:x", "rule_id": "anr", "title": "ANR"},
        {"id": "crash.java:y", "rule_id": "crash.java", "title": "Crash", "process": "p"},
    ]
    assert b.mark(findings) == 1
    assert [f["known"] for f in findings] == [None, "valid"]


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("- id: x\n", "expected 'known:'"),
        ("known:\n  - reason: r\n", "needs 'id' or 'rule'"),
        ("known:\n  - id: x\n", "needs a 'reason'"),
        ("known:\n  - id: x\n    reason: r\n    colour: red\n", "unknown key"),
        ("known:\n  - id: x\n    reason: r\n    until: soon\n", "'until' must be a date"),
        ("known: [unclosed\n", "invalid YAML"),
    ],
)
def test_invalid_files(tmp_path: Path, content: str, message: str) -> None:
    f = tmp_path / "known.yaml"
    f.write_text(content, encoding="utf-8")
    with pytest.raises(BaselineError, match=message):
        Baseline.load(f)


def test_add_remove_save_roundtrip(tmp_path: Path) -> None:
    f = tmp_path / "sub" / "known.yaml"
    b = Baseline.load(f, missing_ok=True)
    b.add("anr:x", "BUG-1", dt.date(2027, 3, 1))
    b.add("anr:x", "BUG-2")  # replaces the id entry
    b.entries.append(KnownEntry(reason="rule", rule="selinux.*"))
    b.save()
    again = Baseline.load(f)
    assert [(e.id, e.rule, e.reason, e.until) for e in again.entries] == [
        ("anr:x", None, "BUG-2", None),
        (None, "selinux.*", "rule", None),
    ]
    assert again.remove("anr:x") is True
    assert again.remove("selinux.denial:z") is False  # rule entries are edited in the file
    assert f.read_text(encoding="utf-8").startswith("# Known problems")
    with pytest.raises(BaselineError, match="reason"):
        again.add("x", "  ")


def test_cli_write_baseline_then_fail_on_passes(tmp_path: Path, mixed_ids: list[str]) -> None:
    known = tmp_path / "known.yaml"
    res = runner.invoke(
        app, ["analyze", str(MIXED), "--year", "2026", "--write-baseline", str(known)]
    )
    assert res.exit_code == 0, res.output
    assert {e.id for e in Baseline.load(known).entries} == set(mixed_ids)
    assert (
        runner.invoke(app, ["analyze", str(MIXED), "--year", "2026", "--fail-on", "high"]).exit_code
        == 1
    )
    xml = tmp_path / "r.xml"
    ok = runner.invoke(
        app,
        [
            "analyze",
            str(MIXED),
            "--year",
            "2026",
            "--fail-on",
            "high",
            "--baseline",
            str(known),
            "--junit",
            str(xml),
        ],
        env={"COLUMNS": "200"},
    )
    assert ok.exit_code == 0, ok.output
    assert "(known)" in ok.output
    suite = ET.parse(xml).getroot().find("testsuite")
    assert (
        suite is not None
        and suite.get("failures") == "0"
        and suite.get("skipped") == str(len(mixed_ids))
    )
    skipped = suite.find("testcase/skipped")
    assert skipped is not None and skipped.get("message", "").startswith(
        "known: baseline from threadtime_mixed.txt"
    )


def test_cli_partial_and_expired_baseline(tmp_path: Path, mixed_ids: list[str]) -> None:
    crash = next(i for i in mixed_ids if i.startswith(CRASH_ID_PREFIX))
    only_crash = _write(tmp_path / "k.yaml", [{"id": crash, "reason": "BUG-9"}])
    res = runner.invoke(
        app,
        [
            "analyze",
            str(MIXED),
            "--year",
            "2026",
            "--fail-on",
            "high",
            "--baseline",
            str(only_crash),
        ],
    )
    assert res.exit_code == 1  # the ANR (high) is still not known
    expired = _write(tmp_path / "e.yaml", [{"rule": "*", "reason": "all", "until": "2020-01-01"}])
    res = runner.invoke(
        app,
        ["analyze", str(MIXED), "--year", "2026", "--fail-on", "high", "--baseline", str(expired)],
    )
    assert res.exit_code == 1
    assert "expired on 2020-01-01" in res.output
    bad = tmp_path / "bad.yaml"
    bad.write_text("known:\n  - reason: x\n", encoding="utf-8")
    assert runner.invoke(app, ["analyze", str(MIXED), "--baseline", str(bad)]).exit_code == 2


def test_compare_fail_on_new_respects_baseline(tmp_path: Path) -> None:
    base = tmp_path / "base.txt"
    base.write_text("12-10 10:00:00.000   100   100 I Demo    : quiet\n", encoding="utf-8")
    new = tmp_path / "new.txt"
    new.write_text(
        "12-10 10:00:00.000  1000  1100 W CarServiceHelperService: Car service has crashed\n",
        encoding="utf-8",
    )
    assert (
        runner.invoke(app, ["compare", str(base), str(new), "--fail-on-new", "high"]).exit_code == 1
    )
    known = _write(tmp_path / "k.yaml", [{"rule": "car.service_restart", "reason": "BUG-5"}])
    res = runner.invoke(
        app,
        [
            "compare",
            str(base),
            str(new),
            "--fail-on-new",
            "high",
            "--baseline",
            str(known),
            "-o",
            str(tmp_path / "d.html"),
        ],
    )
    assert res.exit_code == 0, res.output
    assert ">known</span>" in (tmp_path / "d.html").read_text(encoding="utf-8")


def test_api_known_endpoints(tmp_path: Path) -> None:
    adb = FakeAdb()
    known_file = tmp_path / "known.yaml"
    manager = SessionManager(root=tmp_path / "sessions", adb_factory=lambda: adb)
    with TestClient(create_app(manager, ui_dir=None, adb=adb, baseline_path=known_file)) as client:  # type: ignore[arg-type]
        sid = upload(client, MIXED)
        wait_status(client, sid, {"ready"})
        report = client.get(f"/api/sessions/{sid}").json()["report"]
        crash = next(f for f in report["findings"] if f["rule_id"] == "crash.java")
        assert crash["known"] is None
        assert (
            client.post(
                "/api/known",
                json={"finding_id": crash["id"], "reason": "BUG-1", "until": "2027-01-31"},
            ).status_code
            == 200
        )
        assert (
            client.post(
                "/api/known", json={"finding_id": crash["id"], "reason": "x", "until": "soon"}
            ).status_code
            == 422
        )
        assert client.get("/api/known").json()["entries"] == [
            {"id": crash["id"], "reason": "BUG-1", "until": "2027-01-31", "expired": False}
        ]
        again = client.get(f"/api/sessions/{sid}").json()["report"]
        assert next(f for f in again["findings"] if f["id"] == crash["id"])["known"] == "BUG-1"
        assert "known</span>" in client.get(f"/api/sessions/{sid}/report.html").text
        assert (
            "_Known problem: BUG-1_"
            in client.get(f"/api/sessions/{sid}/export", params={"finding": crash["id"]}).text
        )
        assert client.delete("/api/known", params={"finding": crash["id"]}).status_code == 200
        assert client.delete("/api/known", params={"finding": crash["id"]}).status_code == 404
        assert "known:" in known_file.read_text(encoding="utf-8")


def test_robot_baseline(tmp_path: Path, mixed_ids: list[str]) -> None:
    crash = next(i for i in mixed_ids if i.startswith(CRASH_ID_PREFIX))
    known = _write(
        tmp_path / "k.yaml", [{"id": crash, "reason": "BUG-9"}, {"rule": "anr", "reason": "BUG-10"}]
    )
    lib = AndroidLogAnalyzer(year=2026, baseline=str(known))
    try:
        lib.analyze_logs(str(MIXED))
        lib.log_should_not_contain_crashes()  # both crash and ANR are known
        lib.findings_should_not_contain(severity="high")
        with pytest.raises(AssertionError, match=r"Crash com\.example\.media"):
            lib.log_should_not_contain_crashes(include_known=True)
        known_items = [
            f for f in lib.get_findings(severity="high", include_known=True) if f["known"]
        ]
        assert sorted(f["known"] for f in known_items) == ["BUG-10", "BUG-9"]
    finally:
        lib.close_log_analysis()


def test_compare_respects_process_scoped_baseline(tmp_path: Path) -> None:
    base = tmp_path / "base.txt"
    base.write_text("12-10 10:00:00.000   100   100 I Demo    : quiet\n", encoding="utf-8")
    new = tmp_path / "new.txt"
    new.write_text(
        "12-10 10:00:00.000  1000  1020 I ActivityManager: Start proc 2100:com.example.radio/u0a80 for service x\n"
        "12-10 10:00:01.000  2100  2100 E AndroidRuntime: FATAL EXCEPTION: main\n"
        "12-10 10:00:01.000  2100  2100 E AndroidRuntime: Process: com.example.radio, PID: 2100\n"
        "12-10 10:00:01.000  2100  2100 E AndroidRuntime: java.lang.IllegalStateException: boom\n",
        encoding="utf-8",
    )
    known = _write(
        tmp_path / "k.yaml", [{"rule": "crash.java", "process": "com.example.*", "reason": "BUG-1"}]
    )
    assert (
        runner.invoke(
            app, ["analyze", str(new), "--fail-on", "high", "--baseline", str(known)]
        ).exit_code
        == 0
    )
    res = runner.invoke(
        app, ["compare", str(base), str(new), "--fail-on-new", "high", "--baseline", str(known)]
    )
    assert res.exit_code == 0, res.output


def test_api_unmark_explains_rule_entries(tmp_path: Path) -> None:
    known_file = _write(
        tmp_path / "known.yaml", [{"rule": "selinux.*", "title": "*vendor_file*", "reason": "X"}]
    )
    adb = FakeAdb()
    manager = SessionManager(root=tmp_path / "sessions", adb_factory=lambda: adb)
    with TestClient(create_app(manager, ui_dir=None, adb=adb, baseline_path=known_file)) as client:  # type: ignore[arg-type]
        res = client.delete(
            "/api/known",
            params={
                "finding": "selinux.denial:a|b|c",
                "rule_id": "selinux.denial",
                "title": "SELinux … on vendor_file:dir",
            },
        )
        assert res.status_code == 404 and "matched by a rule entry" in res.json()["detail"]
