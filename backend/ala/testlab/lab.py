"""Test Lab orchestration: download suites and run Tradefed on allowed devices, then import.

Running tests **changes the device** (Tradefed installs APKs, changes settings, pushes files).
That is the opposite of the rest of the tool, which only reads, so the target is checked by
``allowed_target``: emulators (``emulator-NNNN``) only, unless a device is listed in
``ALA_TESTLAB_DEVICES`` on purpose. Devices of a shared bench must never be listed there.
"""

from __future__ import annotations

import os
import re
import time
from pathlib import PurePosixPath
from typing import Any

from ala.testlab.catalog import SUITES, Suite, suite
from ala.testlab.host import Host, HostError, quote
from ala.testlab.jobs import PERCENT, Job, JobError, JobManager
from ala.testlab.store import RunStore

ENV_DEVICES = "ALA_TESTLAB_DEVICES"
_EMULATOR = re.compile(r"^emulator-\d+$")
# Module and test names: CtsGestureTestCases, android.gesture.cts.GestureTest#testX,
# parameterized tests like testFoo[1] or Class$Inner.
_NAME = re.compile(r"^[A-Za-z0-9_.$#\[\]:-]{1,300}$")
RESULT_MARK = "@@ala-result="
# "I/ModuleListener: [253/630] emulator-5560 ..." : tests finished in the current module
TEST_COUNTER = re.compile(r"ModuleListener: \[(\d+)/(\d+)\]")
STATUS_TTL_S = 10.0

# Tradefed console lines -> stage shown in the UI (first match wins, stages only move forward).
STAGES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("starting", re.compile(r"Android Compatibility Test Suite|Starting invocation|cts-tradefed")),
    ("preconditions", re.compile(r"[Pp]recondition|DeviceInfo|Setting up|setUp", re.I)),
    ("installing", re.compile(r"[Ii]nstall(ing|ed)? .*\.apk|TestAppInstallSetup")),
    ("running", re.compile(r"Starting \S+ with \d+ test|=+ Results of Invocation|\[\d+/\d+\]")),
    ("collecting", re.compile(r"Saved log|logcat-on-failure|bugreport|Collecting")),
    (
        "reporting",
        re.compile(
            r"Test Result:|test_result\.xml|Results saved|ResultReporter|Invocation finished"
        ),
    ),
)
STAGE_ORDER = [s for s, _ in STAGES]


def allowed_target(serial: str) -> bool:
    """Emulators, or devices the user listed in ALA_TESTLAB_DEVICES (comma-separated)."""
    if _EMULATOR.match(serial):
        return True
    listed = {s.strip() for s in os.environ.get(ENV_DEVICES, "").split(",") if s.strip()}
    return serial in listed


def check_name(value: str, what: str) -> str:
    if not _NAME.match(value):
        raise JobError(f"invalid {what} {value!r} (letters, digits and . _ $ # [ ] : - only)")
    return value


class TestLab:
    __test__ = False  # not a pytest test class

    def __init__(
        self,
        store: RunStore,
        host: Host | None = None,
        jobs: JobManager | None = None,
        analyze_logs: Any = None,  # callable(list[Path]) -> session id | None
    ) -> None:
        self.store = store
        self._host = host
        self.jobs = jobs or JobManager()
        self.analyze_logs = analyze_logs
        self._status: dict[str, Any] | None = None
        self._status_at = 0.0

    @property
    def host(self) -> Host:
        if self._host is None:
            self._host = Host()
        return self._host

    # -- state ----------------------------------------------------------------------------

    def status(self, refresh: bool = False) -> dict[str, Any]:
        if refresh or self._status is None or time.monotonic() - self._status_at > STATUS_TTL_S:
            try:
                self._status = self.host.status()
            except HostError as exc:
                self._status = {"ok": False, "problems": [str(exc)], "suites": {}, "devices": []}
            self._status_at = time.monotonic()
        status = dict(self._status)
        status["targets"] = [d for d in status.get("devices", []) if allowed_target(d)]
        status["catalog"] = [
            s.to_dict() | {"installed": status.get("suites", {}).get(s.id, False)} for s in SUITES
        ]
        return status

    def _ready(self) -> dict[str, Any]:
        status = self.status(refresh=True)
        if not status.get("ok"):
            raise JobError("the Linux host is not ready: " + "; ".join(status["problems"]))
        return status

    # -- download -------------------------------------------------------------------------

    def download(self, suite_id: str) -> Job:
        try:
            s = suite(suite_id)
        except KeyError as exc:
            raise JobError(str(exc)) from None
        status = self._ready()
        target = self.host.suite_dir(status["home"], s)
        zip_name = PurePosixPath(s.url).name
        script = (
            f"set -e; mkdir -p {quote(target)}; cd {quote(target)}; "
            f"echo '== downloading {zip_name} ({s.size_mb} MB)'; "
            f"wget -c --progress=dot:giga -O {quote(zip_name)} {quote(s.url)}; "
            f"echo '== unpacking'; rm -rf {quote(s.folder)}; unzip -q {quote(zip_name)}; "
            f"rm -f {quote(zip_name)}; echo '== installed {s.folder}'"
        )

        def on_line(job: Job, line: str) -> None:
            if line.startswith("== unpacking"):
                job.stage, job.progress = "unpacking", 0.95
            elif line.startswith("== installed"):
                job.stage, job.progress = "installed", 1.0
            elif job.stage in ("", "downloading"):
                m = PERCENT.search(line)
                job.stage = "downloading"
                if m:
                    job.progress = min(int(m.group(1)), 100) / 100 * 0.95

        def on_done(job: Job) -> None:
            self._status = None  # the suite list changed

        return self.jobs.start(
            "download", f"Download {s.name} {s.version}", script,
            lambda: self.host.popen(script), on_line, on_done,
        )  # fmt: skip

    # -- run ------------------------------------------------------------------------------

    def command(
        self,
        s: Suite,
        serial: str,
        module: str,
        test: str | None = None,
        bugreport: bool = False,
    ) -> list[str]:
        """The Tradefed command line (shown to the user before running)."""
        args = [f"./{s.folder}/{s.launcher}", "run", "commandAndExit", s.plan]
        args += ["-m", check_name(module, "module")]
        if test:
            args += ["-t", check_name(test, "test")]
        args += ["-s", serial, "--logcat-on-failure"]
        if bugreport:
            args.append("--bugreport-on-failure")
        return args

    def run(
        self,
        suite_id: str,
        serial: str,
        module: str,
        test: str | None = None,
        bugreport: bool = False,
    ) -> Job:
        try:
            s = suite(suite_id)
        except KeyError as exc:
            raise JobError(str(exc)) from None
        if not allowed_target(serial):
            raise JobError(
                f"{serial} is not an emulator: tests install apps and change settings, so they "
                f"run only on emulators or on devices listed in {ENV_DEVICES}"
            )
        args = self.command(s, serial, module, test, bugreport)
        status = self._ready()
        if not status["suites"].get(s.id):
            raise JobError(
                f"{s.name} {s.version} is not installed on the Linux host: download it first"
            )
        if serial not in status["devices"]:
            raise JobError(f"{serial} is not visible to adb on the Linux host")
        folder = self.host.suite_dir(status["home"], s)
        script = (
            f"cd {quote(folder)} && {' '.join(quote(a) for a in args)}; code=$?; "
            f'echo "{RESULT_MARK}$(ls -t {quote(s.folder)}/results/*.zip 2>/dev/null | head -1)"; '
            "exit $code"
        )
        shown = f"cd {folder} && {' '.join(args)}"
        started = time.time()

        def on_line(job: Job, line: str) -> None:
            if line.startswith(RESULT_MARK):
                job.result["result_zip"] = line[len(RESULT_MARK) :].strip()
                return
            m = TEST_COUNTER.search(line)
            if m and int(m.group(2)):
                job.progress = int(m.group(1)) / int(m.group(2))
                job.result["tests_done"], job.result["tests_total"] = (
                    int(m.group(1)),
                    int(m.group(2)),
                )
            for stage, pattern in STAGES:
                if pattern.search(line):
                    if not job.stage or STAGE_ORDER.index(stage) > STAGE_ORDER.index(job.stage):
                        job.stage = stage
                    break

        def on_done(job: Job) -> None:
            self._import_result(job, folder, s, started)

        return self.jobs.start(
            "run", f"{s.name} {module}{'#' + test if test else ''} on {serial}", shown,
            lambda: self.host.popen(script), on_line, on_done,
        )  # fmt: skip

    def _import_result(self, job: Job, folder: str, s: Suite, started: float) -> None:
        rel = job.result.get("result_zip") or ""
        if not rel:
            job.state = "failed"
            job.error = "Tradefed wrote no result" + (f" ({job.error})" if job.error else "")
            return
        zip_path = self.host.windows_path(f"{folder}/{rel}")
        if zip_path.stat().st_mtime < started - 5:
            job.state = "failed"
            job.error = job.error or "Tradefed wrote no new result (the newest one is older)"
            return
        logs = self.host.windows_path(f"{folder}/{s.folder}/logs/{PurePosixPath(rel).stem}")
        paths = [zip_path] + ([logs] if logs.is_dir() else [])
        job.stage = "importing"
        run_id, run = self.store.import_paths(paths)
        job.result.update({"run_id": run_id, "summary": run.summary})
        log_files = self.store.log_files(run_id)
        if log_files and self.analyze_logs is not None:
            session_id = self.analyze_logs(log_files)
            if session_id:
                self.store.set_session(run_id, session_id)
                job.result["session_id"] = session_id
        job.stage = "imported"
        job.state, job.error = "done", None  # failed tests are a result, not a job failure
