import json
from pathlib import Path

from typer.testing import CliRunner

from ala.cli import app
from ala.report import report_data, to_html
from tests.conftest import FIXTURES, RunLog

MIXED = FIXTURES / "logcat" / "threadtime_mixed.txt"
MULTIBOOT = FIXTURES / "logcat" / "threadtime_multiboot.txt"
runner = CliRunner()


def test_report_data_and_html_escaping(run_log: RunLog) -> None:
    r = run_log(
        """
        12-10 08:00:21.731  1488  1488 E AndroidRuntime: FATAL EXCEPTION: main
        12-10 08:00:21.731  1488  1488 E AndroidRuntime: Process: com.x, PID: 1488
        12-10 08:00:21.731  1488  1488 E AndroidRuntime: java.lang.IllegalStateException: <script>alert(1)</script>
        """
    )
    data = report_data(r.session, r.store, with_lines=True)
    [f] = data["findings"]
    assert f["severity"] == "high" and f["first_ts"] == "2026-12-10 08:00:21.731"
    assert any("FATAL EXCEPTION" in line for line in f["lines"])
    assert data["stats"]["levels"] == {"error": 3}
    html = to_html(r)
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "<script>alert" not in html


def test_cli_analyze_writes_html_and_json(tmp_path: Path) -> None:
    html, js = tmp_path / "r.html", tmp_path / "r.json"
    res = runner.invoke(app, ["analyze", str(MIXED), "--year", "2026", "-o", str(html)])
    assert res.exit_code == 0, res.output
    assert "Crash com.example.media" in html.read_text(encoding="utf-8")

    res = runner.invoke(app, ["analyze", str(MULTIBOOT), "--year", "2026", "-o", str(js)])
    assert res.exit_code == 0, res.output
    data = json.loads(js.read_text(encoding="utf-8"))
    assert data["session"]["boots"] == 2
    assert {b["enable_screen_ms"] for b in data["boots"]} == {20100, 25500}


def test_cli_fail_on(tmp_path: Path) -> None:
    assert runner.invoke(app, ["analyze", str(MIXED), "--fail-on", "high"]).exit_code == 1
    assert runner.invoke(app, ["analyze", str(MIXED), "--fail-on", "critical"]).exit_code == 0
    bad = runner.invoke(app, ["analyze", str(MIXED), "--fail-on", "urgent"])
    assert bad.exit_code == 2


def test_cli_unsupported_input(tmp_path: Path) -> None:
    other = tmp_path / "notes.txt"
    other.write_text("just some notes\nnothing to see\n", encoding="utf-8")
    res = runner.invoke(app, ["analyze", str(other)])
    assert res.exit_code == 2
    assert "unrecognized file format" in res.output


def test_cli_rejects_bad_report_format_and_existing_db(tmp_path: Path) -> None:
    res = runner.invoke(app, ["analyze", str(MIXED), "-o", str(tmp_path / "r.txt")])
    assert res.exit_code == 2 and "unknown report format" in res.output
    db = tmp_path / "old.duckdb"
    db.write_bytes(b"")
    res = runner.invoke(app, ["analyze", str(MIXED), "--db", str(db)])
    assert res.exit_code == 2 and "already exists" in res.output


def test_cli_detect() -> None:
    res = runner.invoke(app, ["detect", str(MIXED)])
    assert res.exit_code == 0 and "threadtime" in res.output


def test_cli_db_option_persists(tmp_path: Path) -> None:
    import duckdb

    db = tmp_path / "s.duckdb"
    assert runner.invoke(app, ["analyze", str(MIXED), "--db", str(db)]).exit_code == 0
    con = duckdb.connect(str(db))
    try:
        assert con.execute("SELECT count(*) FROM log").fetchall()[0][0] == 29
        procs = con.execute(
            "SELECT DISTINCT process FROM log WHERE pid = 1488 AND process IS NOT NULL"
        ).fetchall()
        assert procs == [("com.example.media",)]
    finally:
        con.close()
