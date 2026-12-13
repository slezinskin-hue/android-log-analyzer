import io
import shutil
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from ala.api.app import create_app
from ala.api.sessions import SessionManager
from ala.cli import app as cli_app
from ala.engine import analyze
from ala.report.data import report_data
from ala.testlab import ResultError, RunStore, compare_runs, link_findings, parse_path
from ala.testlab.results import parse_result

BASE = Path(__file__).parent / "fixtures" / "testlab" / "base"
RESULT = BASE / "results" / "2026.12.13_10.00.00" / "test_result.xml"
LOGS = BASE / "logs"


def new_result(tmp_path: Path) -> Path:
    """The same modules one build later: the gesture test fixed, a car test newly failing."""
    text = RESULT.read_text(encoding="utf-8")
    text = text.replace(
        '<Test result="fail" name="testGetStrokes">',
        '<Test result="pass" name="testGetStrokes"><X>',
    )
    text = text.replace("</Logcat>\n        <Screenshot", "</Logcat><Screenshot").replace(
        "</Screenshot>\n      </Test>", "</Screenshot></X>\n      </Test>"
    )
    text = text.replace(
        '<Test result="pass" name="testGetVolumeGroupCount" />',
        '<Test result="fail" name="testGetVolumeGroupCount"><Failure message="boom">'
        "<StackTrace>java.lang.AssertionError: boom</StackTrace></Failure></Test>"
        '\n      <Test result="pass" name="testNewApi" />',
    )
    out = tmp_path / "new" / "test_result.xml"
    out.parent.mkdir()
    out.write_text(text, encoding="utf-8")
    return out


def test_parse_result() -> None:
    name, run = parse_path(BASE)
    assert name.endswith("test_result.xml")
    assert run.suite == {
        "name": "CTS",
        "variant": "CTS",
        "version": "14_r14",
        "plan": "cts",
        "build_number": "12345678",
    }
    assert run.build["build_type"] == "userdebug"
    assert run.summary["pass"] == 4 and run.summary["failed"] == 1
    assert run.summary["tests"] == 7
    assert (run.summary["ignored"], run.summary["assumption_failure"]) == (1, 1)
    assert run.summary["modules_done"] == 1 and run.summary["modules_total"] == 2
    car, gesture = run.modules
    assert not car.done and car.reason is not None
    assert car.reason["error_name"] == "INSTRUMENTATION_CRASH"
    assert (
        car.tests["android.car.cts.CarPropertyManagerTest#testHvacPowerOn"] == "assumption_failure"
    )
    assert gesture.failed == 1 and gesture.total == 3
    (f,) = run.failures
    assert (f.module, f.test_case, f.test, f.status) == (
        "CtsGestureTestCases",
        "android.gesture.cts.GestureTest",
        "testGetStrokes",
        "fail",
    )
    assert f.message.startswith("java.lang.AssertionError: expected:<2>")
    assert "GestureTest.java:88" in f.stack
    assert [lf.kind for lf in f.logs] == ["logcat", "screenshot"]
    assert f.logs[0].url.endswith("logcat-on-failure_8841.txt")


def test_not_a_result(tmp_path: Path) -> None:
    bad = tmp_path / "x.xml"
    bad.write_text("<?xml version='1.0'?><Other/>", encoding="utf-8")
    with pytest.raises(ResultError, match="no <Result>"):
        parse_path(bad)
    with pytest.raises(ResultError, match="not a valid"):
        parse_result(io.BytesIO(b"<Result><Module"))
    with pytest.raises(ResultError, match=r"no test_result\.xml"):
        parse_path(tmp_path)


def test_import_folder_copies_failure_logs(tmp_path: Path) -> None:
    store = RunStore(tmp_path / "runs")
    run_id, run = store.import_paths([BASE])
    (f,) = run.failures
    assert f.logs[0].stored == "0001-logcat.txt"
    assert f.logs[1].stored is None  # the screenshot is not in the fixture
    logs = store.log_files(run_id)
    assert [p.name for p in logs] == [f.logs[0].stored]
    assert store.load(run_id).failures[0].logs[0].stored == f.logs[0].stored
    (summary,) = store.list()
    assert summary["id"] == run_id and summary["device"] == "Car on x86_64 emulator"
    assert summary["failures"] == 1


def test_import_results_zip_and_logs_zip(tmp_path: Path) -> None:
    results = tmp_path / "2026.12.13_10.00.00.zip"
    with zipfile.ZipFile(results, "w") as zf:
        zf.write(RESULT, "test_result.xml")
        zf.writestr("test_result.html", "<html/>")
    logs = tmp_path / "logs.zip"
    shutil.make_archive(str(logs.with_suffix("")), "zip", LOGS)
    store = RunStore(tmp_path / "runs")
    run_id, run = store.import_paths([logs, results])  # order does not matter
    assert run.failures[0].logs[0].stored
    assert len(store.log_files(run_id)) == 1


def test_failure_linked_to_crash_in_its_logcat(tmp_path: Path) -> None:
    store = RunStore(tmp_path / "runs")
    run_id, run = store.import_paths([BASE])
    result = analyze(store.log_files(run_id))
    try:
        links = link_findings(run, report_data(result.session, result.store))
    finally:
        result.close()
    (hits,) = links.values()
    assert any(h["rule_id"] == "crash.java" and "IllegalStateException" in h["title"] for h in hits)


def test_compare_runs(tmp_path: Path) -> None:
    _, base = parse_path(BASE)
    _, new = parse_path(new_result(tmp_path))
    data = compare_runs(base, new)
    assert data["summary"] == {
        "new_failure": 1,
        "fixed": 1,
        "still_failing": 0,
        "new_test": 1,
        "removed": 0,
    }
    first = data["rows"][0]
    assert (first["change"], first["test"], first["message"]) == (
        "new_failure",
        "android.car.cts.CarAudioManagerTest#testGetVolumeGroupCount",
        "boom",
    )
    assert data["rows"][1]["change"] == "fixed"


def test_cli_import_show_compare(tmp_path: Path) -> None:
    runner = CliRunner()
    res = runner.invoke(cli_app, ["testlab", "import", str(BASE)])
    assert res.exit_code == 0, res.output
    assert "Imported as" in res.output and "logs found for 1 of 1" in res.output
    assert "Crash android.gesture.cts" in res.output  # finding from the failure's logcat
    res = runner.invoke(cli_app, ["testlab", "list"])
    assert res.exit_code == 0 and "CTS 14_r14" in res.output
    res = runner.invoke(cli_app, ["testlab", "show", str(RESULT)])
    assert res.exit_code == 0 and "CtsGestureTestCases" in res.output
    newer = new_result(tmp_path)
    res = runner.invoke(cli_app, ["testlab", "compare", str(RESULT), str(newer), "--fail-on-new"])
    assert res.exit_code == 1 and "new failure: 1" in res.output
    res = runner.invoke(cli_app, ["testlab", "show", "no-such-run"])
    assert res.exit_code == 2


def test_api(tmp_path: Path) -> None:
    manager = SessionManager(root=tmp_path / "sessions")
    client = TestClient(create_app(manager=manager, testruns=RunStore(tmp_path / "runs")))
    assert "suites" in client.get("/api/testlab/learn").json()
    logcat = next(LOGS.rglob("*.txt"))
    res = client.post(
        "/api/testlab/runs",
        files=[
            ("files", ("test_result.xml", RESULT.read_bytes(), "text/xml")),
            ("files", (logcat.name, logcat.read_bytes(), "text/plain")),
        ],
    )
    assert res.status_code == 200, res.text
    run_id = res.json()["id"]
    session_id = res.json()["session_id"]
    assert session_id
    manager.get(session_id).join()  # type: ignore[attr-defined]
    detail = client.get(f"/api/testlab/runs/{run_id}").json()
    assert detail["logs_state"] == "ready"
    (failure,) = detail["run"]["failures"]
    assert any(f["rule_id"] == "crash.java" for f in failure["findings"])
    assert "tests" not in detail["run"]["modules"][0]
    assert [r["id"] for r in client.get("/api/testlab/runs").json()] == [run_id]

    bad = client.post("/api/testlab/runs", files=[("files", ("a.txt", b"hello", "text/plain"))])
    assert bad.status_code == 400
    assert client.get("/api/testlab/runs/nope").status_code == 404
    same = client.get(f"/api/testlab/compare?base={run_id}&new={run_id}").json()
    assert same["rows"][0]["change"] == "still_failing"
    manager.close_all()


def test_logs_matched_by_test_name_without_references(tmp_path: Path) -> None:
    # CTS 14 r14 (ATS console) writes no <Logcat> into test_result.xml but saves
    # "<Class>#<method>-<serial>-logcat-on-failure_<n>.txt" in the logs folder.
    text = RESULT.read_text(encoding="utf-8")
    start, end = text.index("        <Logcat"), text.index("</Screenshot>") + len("</Screenshot>")
    results = tmp_path / "results"
    results.mkdir()
    (results / "test_result.xml").write_text(text[:start] + text[end:], encoding="utf-8")
    logs = tmp_path / "logs" / "CtsGestureTestCases"
    logs.mkdir(parents=True)
    logcat = next(LOGS.rglob("*.txt")).read_text(encoding="utf-8")
    name = "android.gesture.cts.GestureTest#testGetStrokes-emulator-5554-logcat-on-failure_42.txt"
    (logs / name).write_text(logcat, encoding="utf-8")
    (
        logs / "android.gesture.cts.GestureTest#testGetBoundingBox-emulator-5554-logcat_1.txt"
    ).write_text("x", encoding="utf-8")  # a passing test: not linked
    store = RunStore(tmp_path / "runs")
    run_id, run = store.import_paths([results, tmp_path / "logs"])
    (f,) = run.failures
    assert [(lf.kind, lf.name, lf.stored) for lf in f.logs] == [("logcat", name, "0001-logcat.txt")]
    assert len(store.log_files(run_id)) == 1
