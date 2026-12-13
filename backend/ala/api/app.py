"""FastAPI application: REST API for the web UI, plus the built UI itself when available."""

from __future__ import annotations

import os
import shutil
import threading
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, Literal

import duckdb
from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from ala import __version__
from ala.api.sessions import SessionError, SessionHandle, SessionManager
from ala.live import Adb, AdbError, LiveOptions
from ala.live.session import DEFAULT_DUMPSYS
from ala.query import QueryError, compile_query
from ala.report import render_html
from ala.store import Store
from ala.testlab import RunStore
from ala.testlab.lab import TestLab, allowed_target
from ala.trends import cpu_trend, memory_trend

MAX_PAGE = 2000


class ConnectRequest(BaseModel):
    address: str


class LiveRequest(BaseModel):
    serial: str
    dumpsys_services: list[str] = Field(default_factory=lambda: list(DEFAULT_DUMPSYS))
    dumpsys_interval_s: float = 60.0


def _checked[T](run: Callable[[], T]) -> T:
    """Run a filtered query; errors from the database (e.g. a regex RE2 does not support)
    are the user's input, not a server fault."""
    try:
        return run()
    except duckdb.Error as exc:
        message = str(exc).splitlines()[0]
        raise HTTPException(400, f"cannot run this filter: {message}") from None


def default_ui_dir() -> Path | None:
    env = os.environ.get("ALA_UI_DIR")
    candidate = Path(env) if env else Path(__file__).resolve().parents[3] / "frontend" / "dist"
    return candidate if (candidate / "index.html").is_file() else None


ENV_BASELINE = "ALA_BASELINE"


def default_baseline_path() -> Path:
    """``ALA_BASELINE`` (set by ``ala serve --baseline``) or ``ALA_HOME/known.yaml``."""
    from ala.workspace import data_dir

    env = os.environ.get(ENV_BASELINE)
    return Path(env) if env else data_dir() / "known.yaml"


class TestRunRequest(BaseModel):
    suite: str = "cts-14"
    serial: str
    module: str
    test: str | None = None
    bugreport: bool = False


class RetryRequest(BaseModel):
    serial: str
    bugreport: bool = False


class LessonRequest(BaseModel):
    done: bool = True


class KnownRequest(BaseModel):
    finding_id: str = Field(min_length=1)
    reason: str = Field(min_length=1, max_length=500)
    until: str | None = None  # YYYY-MM-DD


def create_app(
    manager: SessionManager | None = None,
    ui_dir: Path | None = None,
    adb: Adb | None = None,
    baseline_path: Path | None = None,
    testruns: RunStore | None = None,
    testlab: TestLab | None = None,
) -> FastAPI:
    import datetime as dt

    from ala.baseline import Baseline, BaselineError

    sessions = manager or SessionManager()
    known_path = baseline_path or default_baseline_path()
    known_lock = threading.Lock()  # edits read, change and write the file as one step

    def baseline() -> Baseline:
        try:
            return Baseline.load(known_path, missing_ok=True)
        except BaselineError as exc:
            raise HTTPException(500, str(exc)) from None

    def marked(report: dict[str, Any] | None) -> dict[str, Any] | None:
        """The report with known problems marked (a copy; stored reports stay as they are)."""
        if report is None:
            return None
        out = {**report, "findings": [dict(f) for f in report["findings"]]}
        baseline().mark(out["findings"])
        return out

    adb_client = adb or Adb()
    lab_holder: list[TestLab] = []  # set below; the lifespan stops its jobs on shutdown

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        for running in lab_holder:
            running.jobs.stop_all()
        sessions.close_all()

    app = FastAPI(title="Android Log Analyzer", version=__version__, lifespan=lifespan)

    def handle(session_id: str) -> SessionHandle:
        try:
            return sessions.get(session_id)
        except SessionError as exc:
            raise HTTPException(404, str(exc)) from None

    def store_of(session_id: str) -> Store:
        store = handle(session_id).store
        if store is None:
            raise HTTPException(409, "the session is still being analyzed")
        return store

    def compiled(q: str) -> tuple[str, list[Any]]:
        try:
            query = compile_query(q)
        except QueryError as exc:
            raise HTTPException(400, str(exc)) from None
        return query.where, query.params

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    # -- devices ---------------------------------------------------------------------------

    @app.get("/api/devices")
    def devices() -> dict[str, Any]:
        try:
            found = adb_client.devices()
        except AdbError as exc:
            return {"error": str(exc), "devices": []}
        return {
            "error": None,
            "devices": [
                {
                    "serial": d.serial,
                    "state": d.state,
                    "model": d.model,
                    "product": d.product,
                    "transport": d.transport,
                    "ready": d.ready,
                }
                for d in found
            ],
        }

    @app.post("/api/devices/connect")
    def connect(req: ConnectRequest) -> dict[str, str]:
        try:
            return {"message": adb_client.connect(req.address.strip())}
        except AdbError as exc:
            raise HTTPException(400, str(exc)) from None

    # -- sessions --------------------------------------------------------------------------

    @app.get("/api/sessions")
    def list_sessions() -> list[dict[str, Any]]:
        return sessions.list()

    @app.post("/api/sessions")
    def upload(files: Annotated[list[UploadFile], File()]) -> dict[str, Any]:
        try:
            created = sessions.create_file_session(
                [(f.filename or "upload.txt", f.file) for f in files]
            )
        except SessionError as exc:
            raise HTTPException(400, str(exc)) from None
        return created.status()

    @app.post("/api/live")
    def start_live(req: LiveRequest) -> dict[str, Any]:
        try:
            options = LiveOptions(
                dumpsys_services=req.dumpsys_services, dumpsys_interval_s=req.dumpsys_interval_s
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        try:
            ready = {d.serial for d in adb_client.devices() if d.ready}
        except AdbError as exc:
            raise HTTPException(400, str(exc)) from None
        if req.serial not in ready:
            raise HTTPException(
                400,
                f"device {req.serial!r} is not connected and authorized (see the device list)",
            )
        return sessions.start_live(req.serial, options).status()

    @app.get("/api/sessions/{session_id}")
    def get_session(session_id: str) -> dict[str, Any]:
        h = handle(session_id)
        return {"status": h.status(), "report": marked(h.report())}

    @app.get("/api/known")
    def get_known() -> dict[str, Any]:
        """The known-problems file the UI edits, with its entries."""
        b = baseline()
        return {
            "path": str(known_path),
            "entries": [{**e.to_yaml(), "expired": e.expired(b.today)} for e in b.entries],
        }

    @app.post("/api/known")
    def add_known(req: KnownRequest) -> dict[str, Any]:
        until = None
        if req.until:
            try:
                until = dt.date.fromisoformat(req.until)
            except ValueError:
                raise HTTPException(422, "until must be a date like 2027-01-31") from None
        try:
            with known_lock:
                entry = baseline().add(req.finding_id, req.reason, until)
        except BaselineError as exc:
            raise HTTPException(422, str(exc)) from None
        return entry.to_yaml() | {"until": str(entry.until) if entry.until else None}

    @app.delete("/api/known")
    def remove_known(
        finding: str,
        rule_id: str | None = None,
        title: str = "",
        process: str | None = None,
    ) -> dict[str, Any]:
        """Remove the finding's own entry; ``rule_id``/``title``/``process`` (optional) let the
        error say when a rule entry in the file still matches it."""
        with known_lock:
            b = baseline()
            removed = b.remove(finding)
        if not removed:
            rule = rule_id or finding.split(":", 1)[0]
            rule_based = b.match_values(finding, rule, title, process)
            detail = (
                "this finding is matched by a rule entry; edit the file to change it"
                if rule_based
                else "no known-problem entry for this finding"
            )
            raise HTTPException(404, f"{detail}: {known_path}")
        return {"removed": finding}

    @app.get("/api/sessions/{session_id}/status")
    def get_status(session_id: str) -> dict[str, Any]:
        return handle(session_id).status()

    @app.post("/api/sessions/{session_id}/stop")
    def stop(session_id: str) -> dict[str, Any]:
        h = handle(session_id)
        h.stop()
        return h.status()

    @app.get("/api/sessions/{session_id}/logs")
    def logs(
        session_id: str,
        q: str = "",
        offset: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=MAX_PAGE)] = 200,
    ) -> dict[str, Any]:
        store = store_of(session_id)
        where, params = compiled(q)
        return {
            "total": _checked(lambda: store.count_logs(where, params)),
            "offset": offset,
            "rows": _checked(lambda: store.query_logs(where, params, offset, limit)),
        }

    @app.get("/api/sessions/{session_id}/logs/locate")
    def locate(session_id: str, source_file: str, line: int, q: str = "") -> dict[str, Any]:
        store = store_of(session_id)
        where, params = compiled(q)
        return {"index": _checked(lambda: store.locate(where, params, source_file, line))}

    @app.get("/api/sessions/{session_id}/lines")
    def lines(session_id: str, source_file: str, start: int, end: int) -> dict[str, Any]:
        store = store_of(session_id)
        where = "source_file = ? AND line_no BETWEEN ? AND ?"
        rows = store.query_logs(where, [source_file, start, end], 0, MAX_PAGE)
        return {"rows": rows or store.dumpsys_rows(source_file, start, end, MAX_PAGE)}

    @app.get("/api/sessions/{session_id}/rate")
    def rate(session_id: str) -> list[dict[str, int]]:
        store = store_of(session_id)
        buckets = store.per_minute()
        return [{"minute": b.minute, "total": b.total, "errors": b.errors} for b in buckets]

    @app.get("/api/sessions/{session_id}/dumpsys")
    def dumpsys_list(session_id: str) -> dict[str, Any]:
        h = handle(session_id)
        store = h.store
        return {
            "sections": store.dumpsys_list() if store is not None else [],
            "errors": [s for s in h.snapshot_list() if s.get("error")],
        }

    @app.get("/api/sessions/{session_id}/dumpsys/{index}", response_class=PlainTextResponse)
    def dumpsys_text(session_id: str, index: int) -> str:
        text = store_of(session_id).dumpsys_text(index)
        if text is None:
            raise HTTPException(404, "no such dumpsys section")
        return text

    @app.get("/api/sessions/{session_id}/dumpsys/{index}/parsed")
    def dumpsys_parsed(session_id: str, index: int) -> dict[str, Any]:
        parsed = store_of(session_id).dumpsys_parsed(index)
        if parsed is None:
            raise HTTPException(404, "no such dumpsys section")
        return parsed

    @app.get("/api/sessions/{session_id}/trends")
    def trends(session_id: str) -> dict[str, Any]:
        store = store_of(session_id)
        return {"memory": memory_trend(store), "cpu": cpu_trend(store)}

    @app.get("/api/sessions/{session_id}/report.html", response_class=HTMLResponse)
    def report_html(session_id: str, anonymize: bool = False) -> str:
        from ala.anonymize import Anonymizer

        h = handle(session_id)
        report = h.report()
        store = h.store
        if report is None or store is None:
            raise HTTPException(409, "the session is still being analyzed")
        return render_html(report, store, Anonymizer() if anonymize else None, baseline())

    @app.get("/api/compare", response_model=None)
    def compare_sessions(
        base: str,
        new: str,
        format: Literal["json", "html"] = "json",
    ) -> dict[str, Any] | HTMLResponse:
        """Compare two sessions: new, gone and changed findings, tags, boot KPIs, health."""
        from ala.report.compare import compare_reports, render_compare_html

        sides = []
        for sid in (base, new):
            h = handle(sid)
            report, store = h.report(), h.store
            if report is None or store is None:
                raise HTTPException(409, f"session {sid} is still being analyzed")
            sides.append((report, store))
        data = compare_reports(sides[0][0], sides[0][1], sides[1][0], sides[1][1])
        baseline().mark(data["findings"])
        data["base"]["session_id"], data["new"]["session_id"] = base, new
        if format == "html":
            return HTMLResponse(render_compare_html(data))
        return data

    @app.get("/api/sessions/{session_id}/export", response_class=PlainTextResponse)
    def export_finding(
        session_id: str,
        finding: str,
        format: Literal["jira", "markdown"] = "jira",
        anonymize: bool = False,
    ) -> str:
        """One finding as text for a bug report: Jira wiki markup or Markdown."""
        from ala.anonymize import Anonymizer
        from ala.report.data import evidence_lines
        from ala.report.text import finding_jira, finding_markdown

        h = handle(session_id)
        report = h.report()
        store = h.store
        if report is None or store is None:
            raise HTTPException(409, "the session is still being analyzed")
        item = next((f for f in report["findings"] if f["id"] == finding), None)
        if item is None:
            raise HTTPException(404, f"no finding {finding!r} in this session")
        item = {**item, "lines": evidence_lines(item["evidence"], store)}
        baseline().mark([item])
        if anonymize:
            item = Anonymizer().data(item)
        return finding_jira(item) if format == "jira" else finding_markdown(item)

    # -- test lab (CTS / VTS / CATBox results) -----------------------------------------------

    from ala.testlab import ResultError, compare_runs, link_findings, summary_of
    from ala.testlab.learn import learn_content

    runs = testruns or RunStore()

    def run_meta(run_id: str) -> dict[str, Any]:
        try:
            return runs.meta(run_id)
        except ResultError as exc:
            raise HTTPException(404, str(exc)) from None

    @app.get("/api/testlab/learn")
    def testlab_learn() -> dict[str, Any]:
        return learn_content()

    @app.get("/api/testlab/runs")
    def testlab_runs() -> list[dict[str, Any]]:
        return runs.list()

    @app.post("/api/testlab/runs")
    def testlab_import(files: Annotated[list[UploadFile], File()]) -> dict[str, Any]:
        """Import uploaded results (zip or test_result.xml) and logs; analyze the logs."""
        import tempfile

        from ala.workspace import data_dir

        if not files:
            raise HTTPException(400, "no files uploaded")
        with tempfile.TemporaryDirectory(dir=data_dir()) as tmp:
            paths = []
            for i, f in enumerate(files):
                name = Path((f.filename or "upload").replace("\\", "/")).name or "upload"
                folder = Path(tmp) / f"{i:03d}"  # keep the name: logs are matched by it
                folder.mkdir()
                target = folder / name
                with target.open("wb") as out:
                    shutil.copyfileobj(f.file, out, length=1024 * 1024)
                paths.append(target)
            try:
                run_id, _ = runs.import_paths(paths)
            except ResultError as exc:
                raise HTTPException(400, str(exc)) from None
        logs = runs.log_files(run_id)
        if logs:
            session = sessions.analyze_paths(logs, kind="testlab")
            runs.set_session(run_id, session.id)
        return summary_of(runs.meta(run_id))

    @app.get("/api/testlab/runs/{run_id}")
    def testlab_run(run_id: str) -> dict[str, Any]:
        """A run without the per-test status lists (large for a full CTS), with failures linked
        to findings from their logs once those are analyzed."""
        meta = run_meta(run_id)
        run = runs.load(run_id)
        session_id = meta.get("session_id")
        logs_state = None
        links: dict[str, list[dict[str, Any]]] = {}
        if session_id:
            try:
                h = sessions.get(session_id)
                logs_state = h.status().get("state")
                links = link_findings(run, h.report())
            except SessionError:
                logs_state = "missing"
        data = run.to_dict()
        for m in data["modules"]:
            m.pop("tests", None)
        for f, raw in zip(run.failures, data["failures"], strict=True):
            raw["key"] = f.key
            raw["findings"] = links.get(f.key, [])
        return {**summary_of(meta), "logs_state": logs_state, "run": data}

    @app.get("/api/testlab/compare")
    def testlab_compare(base: str, new: str) -> dict[str, Any]:
        run_meta(base), run_meta(new)
        data = compare_runs(runs.load(base), runs.load(new))
        data["base"]["id"], data["new"]["id"] = base, new
        return data

    # Running suites on the Linux host (WSL). Changes the device: emulators only.
    from ala.testlab.catalog import suite as find_suite
    from ala.testlab.jobs import JobError

    lab = testlab or TestLab(
        runs, analyze_logs=lambda paths: sessions.analyze_paths(paths, kind="testlab").id
    )
    lab_holder.append(lab)

    def job_of(job_id: str) -> Any:
        try:
            return lab.jobs.get(job_id)
        except JobError as exc:
            raise HTTPException(404, str(exc)) from None

    @app.get("/api/testlab/host")
    def testlab_host(refresh: bool = False) -> dict[str, Any]:
        return lab.status(refresh=refresh)

    @app.get("/api/testlab/command")
    def testlab_command(
        suite: str, serial: str, module: str, test: str | None = None, bugreport: bool = False
    ) -> dict[str, Any]:
        """The Tradefed command a run would execute (shown before starting)."""
        try:
            args = lab.command(find_suite(suite), serial, module, test or None, bugreport)
        except (KeyError, JobError) as exc:
            raise HTTPException(400, str(exc).strip("'\"")) from None
        return {"command": " ".join(args), "allowed": allowed_target(serial)}

    @app.post("/api/testlab/suites/{suite_id}/download")
    def testlab_download(suite_id: str) -> dict[str, Any]:
        try:
            return dict(lab.download(suite_id).status())
        except JobError as exc:
            raise HTTPException(400, str(exc)) from None

    @app.post("/api/testlab/jobs")
    def testlab_start(req: TestRunRequest) -> dict[str, Any]:
        try:
            job = lab.run(req.suite, req.serial, req.module, req.test or None, req.bugreport)
        except JobError as exc:
            raise HTTPException(400, str(exc)) from None
        return dict(job.status())

    @app.get("/api/testlab/jobs")
    def testlab_jobs() -> list[dict[str, Any]]:
        return lab.jobs.list()

    @app.get("/api/testlab/jobs/{job_id}")
    def testlab_job(job_id: str, tail: int = Query(300, ge=0, le=3000)) -> dict[str, Any]:
        return dict(job_of(job_id).status(tail=tail))

    @app.post("/api/testlab/runs/{run_id}/retry")
    def testlab_retry(run_id: str, req: RetryRequest) -> dict[str, Any]:
        run_meta(run_id)
        try:
            return dict(lab.retry(run_id, req.serial, req.bugreport).status())
        except JobError as exc:
            raise HTTPException(400, str(exc)) from None

    @app.get("/api/testlab/lessons")
    def testlab_lessons() -> list[dict[str, Any]]:
        from ala.testlab.lessons import LessonProgress

        return LessonProgress().status(runs.list())

    @app.post("/api/testlab/lessons/{lesson_id}")
    def testlab_mark_lesson(lesson_id: str, req: LessonRequest) -> list[dict[str, Any]]:
        from ala.testlab.lessons import LessonProgress

        progress = LessonProgress()
        try:
            progress.mark(lesson_id, req.done)
        except KeyError as exc:
            raise HTTPException(404, str(exc).strip("'\"")) from None
        return progress.status(runs.list())

    @app.get("/api/testlab/hals")
    def testlab_hals(serial: str) -> dict[str, Any]:
        """The device's HALs as VTS would test them (read-only adb: service list, lshal)."""
        from ala.testlab.hals import hals_data, parse_hals

        try:
            services, hidl = adb_client.hals(serial)
        except AdbError as exc:
            raise HTTPException(400, str(exc)) from None
        return {"serial": serial, **hals_data(parse_hals(services, hidl))}

    @app.post("/api/testlab/jobs/{job_id}/stop")
    def testlab_stop(job_id: str) -> dict[str, Any]:
        job = job_of(job_id)
        job.stop()
        return dict(job.status(tail=0))

    ui = ui_dir if ui_dir is not None else default_ui_dir()
    if ui is not None:
        app.mount("/", StaticFiles(directory=ui, html=True), name="ui")
    else:

        @app.get("/", response_class=HTMLResponse)
        def no_ui() -> str:
            return (
                "<p>Android Log Analyzer API is running. The web UI is not built: run "
                "<code>npm run build</code> in <code>frontend/</code>, or use "
                "<code>npm run dev</code> and open http://localhost:5173.</p>"
            )

    return app
