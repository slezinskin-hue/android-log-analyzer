"""Parse Trade Federation suite results (``test_result.xml`` of CTS, VTS, CATBox, ...).

The format is written by Tradefed's ``XmlSuiteResultFormatter``::

    <Result start=".." end=".." start_display=".." end_display=".." command_line_args=".."
            suite_name="CTS" suite_version="14_r14" suite_plan="cts" ... devices="emulator-5554"
            host_name=".." os_name=".." java_version="..">
      <Build build_fingerprint=".." build_model=".." build_type=".." ... />
      <RunHistory><Run start=".." end=".." pass=".." failed=".." .../></RunHistory>
      <Summary pass="10" failed="1" modules_done="1" modules_total="1" />
      <Module name="CtsGestureTestCases" abi="x86_64" runtime="1234" done="true" pass="10"
              total_tests="11">
        <Reason message=".." error_name=".." error_code=".." />      (module not done)
        <TestCase name="android.gesture.cts.GestureTest">
          <Test result="pass|fail|IGNORED|ASSUMPTION_FAILURE|INCOMPLETE" name="testX"
                skipped="true">                                       (skipped: IGNORED only)
            <Failure message="first line" error_name=".." error_code="..">
              <StackTrace>...</StackTrace>
            </Failure>
            <Logcat file_name="key">path or URL</Logcat>   (also BugReport, Screenshot)
            <Metric key="k">value</Metric>
          </Test>
        </TestCase>
      </Module>
    </Result>

The file can be hundreds of MB for a full CTS run, so it is read with ``iterparse`` and only
failures keep their details.
"""

from __future__ import annotations

import io
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import IO, Any

RESULT_FILE = "test_result.xml"
# Statuses as written by Tradefed, normalized to lower case.
PASS, FAIL = "pass", "fail"
IGNORED, ASSUMPTION_FAILURE, INCOMPLETE = "ignored", "assumption_failure", "incomplete"
# Statuses that count as passed in a compatibility report ("not applicable to this device").
PASSING = frozenset({PASS, IGNORED, ASSUMPTION_FAILURE})
LOG_TAGS = {"Logcat": "logcat", "BugReport": "bugreport", "Screenshot": "screenshot"}
MAX_STACK = 20_000


class ResultError(ValueError):
    """The input holds no readable Tradefed result."""


@dataclass(slots=True)
class LoggedFile:
    kind: str  # logcat, bugreport, screenshot
    name: str  # Tradefed's key (file_name attribute)
    url: str  # where Tradefed saved it (local path or URL)
    stored: str | None = None  # file name in the run folder, when it was found and copied


@dataclass(slots=True)
class Failure:
    module: str
    abi: str
    test_case: str
    test: str
    status: str
    message: str = ""
    stack: str = ""
    error_name: str | None = None
    logs: list[LoggedFile] = field(default_factory=list)

    @property
    def key(self) -> str:
        return failure_key(self.module, self.abi, self.test_case, self.test)


@dataclass(slots=True)
class ModuleResult:
    name: str
    abi: str
    runtime_ms: int = 0
    done: bool = True
    passed: int = 0
    total: int = 0
    failed: int = 0
    reason: dict[str, str] | None = None
    tests: dict[str, str] = field(default_factory=dict)  # "Class#method" -> status


@dataclass(slots=True)
class TestRun:
    __test__ = False  # not a pytest test class
    suite: dict[str, str] = field(default_factory=dict)  # name, version, plan, build_number
    attributes: dict[str, str] = field(default_factory=dict)  # all <Result> attributes
    build: dict[str, str] = field(default_factory=dict)  # <Build> attributes (device info)
    summary: dict[str, int] = field(default_factory=dict)
    modules: list[ModuleResult] = field(default_factory=list)
    failures: list[Failure] = field(default_factory=list)
    run_history: list[dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_dict(data: dict[str, Any]) -> TestRun:
        return TestRun(
            suite=data.get("suite", {}),
            attributes=data.get("attributes", {}),
            build=data.get("build", {}),
            summary=data.get("summary", {}),
            modules=[ModuleResult(**m) for m in data.get("modules", [])],
            failures=[
                Failure(**{**f, "logs": [LoggedFile(**lf) for lf in f.get("logs", [])]})
                for f in data.get("failures", [])
            ],
            run_history=data.get("run_history", []),
        )


def failure_key(module: str, abi: str, test_case: str, test: str) -> str:
    return f"{abi} {module} {test_case}#{test}"


def normalize_status(value: str | None) -> str:
    return (value or "").strip().lower() or "unknown"


def parse_result(source: str | Path | IO[bytes]) -> TestRun:
    """Parse one ``test_result.xml`` (path or binary stream)."""
    run = TestRun()
    counts = {PASS: 0, FAIL: 0, IGNORED: 0, ASSUMPTION_FAILURE: 0, INCOMPLETE: 0}
    module: ModuleResult | None = None
    case = ""
    seen_root = False
    try:
        for event, elem in ET.iterparse(source, events=("start", "end")):
            tag = elem.tag
            if event == "start":
                if tag == "Result":
                    seen_root = True
                    run.attributes = dict(elem.attrib)
                    run.suite = {
                        k[len("suite_") :]: v
                        for k, v in elem.attrib.items()
                        if k.startswith("suite_")
                    }
                elif tag == "Module":
                    a = elem.attrib
                    module = ModuleResult(
                        name=a.get("name", "?"),
                        abi=a.get("abi", ""),
                        runtime_ms=_int(a.get("runtime")),
                        done=a.get("done", "true").lower() == "true",
                        passed=_int(a.get("pass")),
                        total=_int(a.get("total_tests")),
                    )
                elif tag == "TestCase":
                    case = elem.attrib.get("name", "?")
                continue
            # end events
            if tag == "Build":
                run.build = dict(elem.attrib)
            elif tag == "Run":
                run.run_history.append(dict(elem.attrib))
            elif tag == "Summary":
                run.summary = {k: _int(v) for k, v in elem.attrib.items()}
            elif tag == "Reason" and module is not None:
                module.reason = dict(elem.attrib)
            elif tag == "Test" and module is not None:
                status = normalize_status(elem.attrib.get("result"))
                name = elem.attrib.get("name", "?")
                module.tests[f"{case}#{name}"] = status
                counts[status] = counts.get(status, 0) + 1
                if status not in PASSING:
                    module.failed += 1
                    run.failures.append(_failure(elem, module, case, name, status))
                elem.clear()
            elif tag == "TestCase":
                elem.clear()
            elif tag == "Module" and module is not None:
                run.modules.append(module)
                module = None
                elem.clear()
    except ET.ParseError as exc:
        raise ResultError(f"not a valid test_result.xml: {exc}") from None
    if not seen_root:
        raise ResultError("no <Result> element: not a Tradefed test_result.xml")
    run.summary.setdefault("pass", counts[PASS])
    run.summary.setdefault("failed", counts[FAIL])
    run.summary.setdefault("modules_done", sum(1 for m in run.modules if m.done))
    run.summary.setdefault("modules_total", len(run.modules))
    run.summary["ignored"] = counts[IGNORED]
    run.summary["assumption_failure"] = counts[ASSUMPTION_FAILURE]
    run.summary["incomplete"] = counts[INCOMPLETE]
    run.summary["tests"] = sum(counts.values())
    return run


def _failure(elem: ET.Element, module: ModuleResult, case: str, name: str, status: str) -> Failure:
    f = Failure(module.name, module.abi, case, name, status)
    failure = elem.find("Failure")
    if failure is not None:
        f.message = failure.attrib.get("message", "")
        f.error_name = failure.attrib.get("error_name")
        stack = failure.findtext("StackTrace") or ""
        f.stack = stack[:MAX_STACK]
    for child in elem:
        kind = LOG_TAGS.get(child.tag)
        if kind:
            f.logs.append(
                LoggedFile(kind, child.attrib.get("file_name", ""), (child.text or "").strip())
            )
    return f


def _int(value: str | None) -> int:
    try:
        return int(value or 0)
    except ValueError:
        return 0


# -- finding the result in what the user gives ----------------------------------------------


def find_result(path: Path) -> tuple[str, bytes]:
    """The ``test_result.xml`` in a file, results zip or folder: (display name, content)."""
    if path.is_dir():
        found = sorted(path.rglob(RESULT_FILE), key=lambda p: len(p.parts))
        if not found:
            raise ResultError(f"no {RESULT_FILE} in {path}")
        return str(found[0]), found[0].read_bytes()
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as zf:
            names = [n for n in zf.namelist() if n.rsplit("/", 1)[-1] == RESULT_FILE]
            if not names:
                raise ResultError(f"no {RESULT_FILE} in {path.name}")
            name = min(names, key=lambda n: n.count("/"))
            return f"{path.name}!{name}", zf.read(name)
    head = path.read_bytes()[:4096]
    if b"<Result" not in head and b"<?xml" not in head:
        raise ResultError(f"{path.name} is not a test_result.xml or a results zip")
    return str(path), path.read_bytes()


def parse_path(path: Path) -> tuple[str, TestRun]:
    name, data = find_result(path)
    return name, parse_result(io.BytesIO(data))


def iter_files(paths: list[Path]) -> Iterator[tuple[str, Path, str | None]]:
    """Every file in the given files, folders and zips: (base name, container, zip member)."""
    for path in paths:
        if path.is_dir():
            for p in path.rglob("*"):
                if p.is_file():
                    yield from _file_entries(p)
        elif path.is_file():
            yield from _file_entries(path)


def _file_entries(path: Path) -> Iterator[tuple[str, Path, str | None]]:
    if path.suffix.lower() == ".zip" and zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as zf:
            for info in zf.infolist():
                if not info.is_dir():
                    yield info.filename.rsplit("/", 1)[-1], path, info.filename
    else:
        yield path.name, path, None
