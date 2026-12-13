from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ala.api.app import create_app
from ala.api.sessions import SessionManager
from ala.live import ReadOnlyViolationError, ensure_read_only
from ala.testlab import RunStore
from ala.testlab.hals import parse_hals, vts_module
from ala.testlab.lab import RESULT_MARK, TestLab, retry_outcome
from ala.testlab.lessons import LESSONS, LessonProgress
from ala.testlab.results import parse_path
from tests.test_testlab_runner import RESULT, FakeHost, install_cts

SERVICE_LIST = """Found 288 services:
20	android.hardware.authsecret.IAuthSecret/default: []
21	android.hardware.automotive.audiocontrol.IAudioControl/default: []
26	android.hardware.automotive.vehicle.IVehicle/default: []
27	android.hardware.bluetooth.IBluetoothHci/default: []
100	activity: [android.app.IActivityManager]
"""
LSHAL = """FM    ? android.frameworks.sensorservice@1.0::ISensorManager/default             N/A N/A
DM,FC Y android.hardware.atrace@1.0::IAtraceDevice/default                       N/A 194
DM,FC ? android.hardware.automotive.evs@1.1::IEvsEnumerator/default              N/A N/A
"""


def test_parse_hals() -> None:
    hals = parse_hals(SERVICE_LIST, LSHAL)
    names = [h.name for h in hals]
    assert names[:3] == [
        "android.hardware.automotive.audiocontrol.IAudioControl/default",
        "android.hardware.automotive.vehicle.IVehicle/default",
        "android.hardware.automotive.evs@1.1::IEvsEnumerator/default",
    ]  # car HALs first
    assert "activity" not in " ".join(names)
    assert not any("frameworks" in n for n in names)
    vhal = hals[1]
    assert (vhal.kind, vhal.vts_module, vhal.car) == (
        "aidl",
        "VtsHalAutomotiveVehicle_TargetTest",
        True,
    )
    assert vts_module("android.hardware.thermal", "hidl", "2.0") == "VtsHalThermalV2_0TargetTest"


@pytest.mark.parametrize(
    "args",
    [
        ["shell", "service", "call", "activity", "1"],
        ["shell", "service"],
        ["shell", "lshal", "debug", "x"],
    ],
)
def test_hal_commands_stay_read_only(args: list[str]) -> None:
    with pytest.raises(ReadOnlyViolationError):
        ensure_read_only(args)
    ensure_read_only(["shell", "service", "list"])
    ensure_read_only(["shell", "lshal", "--neat"])


def test_retry_runs_only_failures_and_finds_flaky(tmp_path: Path) -> None:
    home = tmp_path / "home"
    install_cts(home)
    store = RunStore(tmp_path / "runs")
    base_id, _ = store.import_paths([RESULT])
    # the retry result: the failed gesture test passes this time
    retry_xml = RESULT.read_text(encoding="utf-8").replace(
        '<Test result="fail" name="testGetStrokes">',
        '<Test result="pass" name="testGetStrokes"><X>',
    )
    retry_xml = retry_xml.replace(
        "</Screenshot>\n      </Test>", "</Screenshot></X>\n      </Test>"
    )
    results = home / "testlab/suites/cts-14/android-cts/results"
    import zipfile

    with zipfile.ZipFile(results / "2026.12.13_11.00.00.zip", "w") as zf:
        zf.writestr("test_result.xml", retry_xml)
    host = FakeHost(home, [f"{RESULT_MARK}android-cts/results/2026.12.13_11.00.00.zip"])
    lab = TestLab(store, host=host)
    job = lab.retry(base_id, "emulator-5554")
    job.join(10)
    assert job.state == "done", job.error
    assert (
        "--include-filter 'x86_64 CtsGestureTestCases android.gesture.cts.GestureTest#testGetStrokes'"
        in host.scripts[0]
    )
    assert " -m " not in host.scripts[0]
    assert job.result["retry"] == {
        "flaky": ["x86_64 CtsGestureTestCases android.gesture.cts.GestureTest#testGetStrokes"],
        "failed_again": [],
        "not_run": [],
    }
    assert store.meta(job.result["run_id"])["retry_of"] == base_id
    assert job.kind == "retry"


def test_retry_outcome_failed_again_and_not_run() -> None:
    _, base = parse_path(RESULT)
    out = retry_outcome(base, base)
    assert out["failed_again"] and not out["flaky"]
    empty = type(base)()
    assert retry_outcome(base, empty)["not_run"] == out["failed_again"]


def test_retry_refusals(tmp_path: Path) -> None:
    store = RunStore(tmp_path / "runs")
    lab = TestLab(store, host=FakeHost(tmp_path, []))
    run_id, _ = store.import_paths([RESULT])
    from ala.testlab.jobs import JobError

    with pytest.raises(JobError, match="not an emulator"):
        lab.retry(run_id, "R58M12ABC")
    clean = tmp_path / "clean.xml"
    clean.write_text(
        RESULT.read_text(encoding="utf-8").replace('result="fail"', 'result="pass"'),
        encoding="utf-8",
    )
    clean_id, _ = store.import_paths([clean])
    with pytest.raises(JobError, match="no failed tests"):
        lab.retry(clean_id, "emulator-5554")
    vts = tmp_path / "vts.xml"
    vts.write_text(
        RESULT.read_text(encoding="utf-8").replace('suite_name="CTS"', 'suite_name="VTS"'),
        encoding="utf-8",
    )
    vts_id, _ = store.import_paths([vts])
    with pytest.raises(JobError, match="cannot run"):
        lab.retry(vts_id, "emulator-5554")


def test_lessons_progress(tmp_path: Path) -> None:
    progress = LessonProgress(tmp_path / "lessons.json")
    runs = [
        {
            "id": "a",
            "command_line": "cts -m CtsGestureTestCases -s emulator-5554",
            "summary": {"tests": 58},
            "failures": 0,
        },
        {
            "id": "b",
            "command_line": "cts -m CtsCarTestCases",
            "summary": {"tests": 630},
            "failures": 2,
        },
        {
            "id": "c",
            "command_line": "cts --include-filter x",
            "summary": {"tests": 2},
            "failures": 1,
            "retry_of": "b",
        },
    ]
    status = {lesson["id"]: lesson for lesson in progress.status(runs)}
    assert status["first-module"]["done"] and status["first-module"]["proof_run"] == "a"
    assert not status["one-test"]["done"]
    assert status["car-api"]["proof_run"] == "b"
    assert status["read-failure"]["proof_run"] == "b"
    assert status["retry"]["proof_run"] == "c"
    assert not status["compare"]["done"] and not status["compare"]["auto"]
    progress.mark("compare", True)
    assert {lesson["id"]: lesson for lesson in progress.status(runs)}["compare"]["done"]
    with pytest.raises(KeyError):
        progress.mark("nope", True)
    assert len(LESSONS) == 7


def test_api_lessons_hals_retry(tmp_path: Path) -> None:
    class FakeAdb:
        def hals(self, serial: str) -> tuple[str, str]:
            return SERVICE_LIST, LSHAL

        def devices(self) -> list[object]:
            return []

    store = RunStore(tmp_path / "runs")
    manager = SessionManager(root=tmp_path / "sessions")
    lab = TestLab(store, host=FakeHost(tmp_path, []))
    client = TestClient(
        create_app(manager=manager, testruns=store, testlab=lab, adb=FakeAdb())  # type: ignore[arg-type]
    )
    lessons = client.get("/api/testlab/lessons").json()
    assert next(lesson["id"] for lesson in lessons) == "first-module"
    marked = client.post("/api/testlab/lessons/vts-hals", json={"done": True}).json()
    assert next(lesson for lesson in marked if lesson["id"] == "vts-hals")["done"]
    assert client.post("/api/testlab/lessons/nope", json={"done": True}).status_code == 404
    hals = client.get("/api/testlab/hals?serial=emulator-5554").json()
    assert hals["counts"] == {"aidl": 4, "hidl": 2, "car": 3}
    run_id, _ = store.import_paths([RESULT])
    refused = client.post(f"/api/testlab/runs/{run_id}/retry", json={"serial": "R58M12ABC"})
    assert refused.status_code == 400
    assert (
        client.post("/api/testlab/runs/nope/retry", json={"serial": "emulator-5554"}).status_code
        == 404
    )
    manager.close_all()
