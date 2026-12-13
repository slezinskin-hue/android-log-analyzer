import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from ala.api.app import create_app
from ala.api.sessions import SessionManager
from ala.testlab import RunStore
from ala.testlab.host import Host
from ala.testlab.jobs import JobError, JobManager
from ala.testlab.lab import RESULT_MARK, TestLab, allowed_target, check_name

FIXTURE = Path(__file__).parent / "fixtures" / "testlab" / "base"
RESULT = FIXTURE / "results" / "2026.12.13_10.00.00" / "test_result.xml"


class FakeHost(Host):
    """A Linux host whose home is a temporary folder and whose commands are Python scripts."""

    def __init__(
        self, home: Path, lines: list[str], code: int = 0, devices: list[str] | None = None
    ) -> None:
        super().__init__()
        self.home = home
        self.lines = lines
        self.code = code
        self.devices = devices if devices is not None else ["emulator-5554", "R58M12ABC"]
        self.scripts: list[str] = []

    def status(self) -> dict[str, Any]:
        installed = (self.home / "testlab/suites/cts-14/android-cts").is_dir()
        return {
            "platform": "wsl",
            "distro": "Ubuntu",
            "ok": True,
            "problems": [],
            "home": "/home/u",
            "java": "openjdk 11",
            "adb": "37",
            "adb_server_socket": "tcp:127.0.0.1:5037",
            "devices": self.devices,
            "suites": {"cts-14": installed, "catbox-14": False},
        }

    def popen(self, script: str) -> subprocess.Popen[str]:
        self.scripts.append(script)
        code = f"import sys\nfor l in {self.lines!r}: print(l, flush=True)\nsys.exit({self.code})"
        return subprocess.Popen(
            [sys.executable, "-c", code],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )

    def windows_path(self, linux_path: str) -> Path:
        return self.home / Path(linux_path).relative_to("/home/u")


def install_cts(home: Path) -> Path:
    suite = home / "testlab/suites/cts-14/android-cts"
    (suite / "results").mkdir(parents=True)
    with zipfile.ZipFile(suite / "results" / "2026.12.13_10.00.00.zip", "w") as zf:
        zf.write(RESULT, "test_result.xml")
    logs = suite / "logs" / "2026.12.13_10.00.00"  # flat: pytest temp paths are long already
    logs.mkdir(parents=True)
    for log in (FIXTURE / "logs").rglob("*.txt"):
        shutil.copy(log, logs / log.name)
    return suite


def test_allowed_targets(monkeypatch: pytest.MonkeyPatch) -> None:
    assert allowed_target("emulator-5554")
    assert not allowed_target("R58M12ABC")
    assert not allowed_target("192.168.1.20:5555")
    monkeypatch.setenv("ALA_TESTLAB_DEVICES", "R58M12ABC, other")
    assert allowed_target("R58M12ABC")


@pytest.mark.parametrize("bad", ["Cts;reboot", "a b", "$(id)", "x`y`", "", "a" * 301])
def test_names_are_checked(bad: str) -> None:
    with pytest.raises(JobError):
        check_name(bad, "module")


def test_command_line() -> None:
    lab = TestLab(RunStore(Path("unused")), host=FakeHost(Path("."), []))
    from ala.testlab.catalog import suite

    args = lab.command(suite("cts-14"), "emulator-5554", "CtsGestureTestCases", "a.B#c[1]", True)
    assert args == [
        "./android-cts/tools/cts-tradefed", "run", "commandAndExit", "cts",
        "-m", "CtsGestureTestCases", "-t", "a.B#c[1]", "-s", "emulator-5554",
        "--logcat-on-failure", "--bugreport-on-failure",
    ]  # fmt: skip


def test_run_imports_result_and_analyzes_logs(tmp_path: Path) -> None:
    home = tmp_path / "home"
    install_cts(home)
    host = FakeHost(
        home,
        [
            "Android Compatibility Test Suite 14_r14",
            "Starting CtsGestureTestCases with 3 test",
            "Invocation finished",
            f"{RESULT_MARK}android-cts/results/2026.12.13_10.00.00.zip",
        ],
    )
    analyzed: list[list[Path]] = []
    store = RunStore(tmp_path / "runs")
    lab = TestLab(store, host=host, analyze_logs=lambda paths: analyzed.append(paths) or "s1")
    job = lab.run("cts-14", "emulator-5554", "CtsGestureTestCases")
    job.join(10)
    assert job.state == "done", job.error
    assert job.stage == "imported"
    run_id = job.result["run_id"]
    assert store.load(run_id).summary["failed"] == 1
    assert job.result["session_id"] == "s1" and len(analyzed[0]) == 1
    assert (
        "cts-tradefed run commandAndExit cts -m CtsGestureTestCases -s emulator-5554" in job.command
    )
    assert "'CtsGestureTestCases'" in host.scripts[0] or "CtsGestureTestCases" in host.scripts[0]


def test_run_refuses_non_emulators_and_missing_suite(tmp_path: Path) -> None:
    lab = TestLab(RunStore(tmp_path / "runs"), host=FakeHost(tmp_path, []))
    with pytest.raises(JobError, match="not an emulator"):
        lab.run("cts-14", "R58M12ABC", "CtsGestureTestCases")
    with pytest.raises(JobError, match="not installed"):
        lab.run("cts-14", "emulator-5554", "CtsGestureTestCases")
    install_cts(tmp_path)
    with pytest.raises(JobError, match="not visible"):
        lab.run("cts-14", "emulator-5556", "CtsGestureTestCases")
    with pytest.raises(JobError, match="unknown suite"):
        lab.run("vts", "emulator-5554", "X")


def test_run_without_result_fails(tmp_path: Path) -> None:
    install_cts(tmp_path)
    host = FakeHost(tmp_path, ["no device", RESULT_MARK], code=1)
    lab = TestLab(RunStore(tmp_path / "runs"), host=host)
    job = lab.run("cts-14", "emulator-5554", "CtsGestureTestCases")
    job.join(10)
    assert job.state == "failed" and "no result" in (job.error or "")


def test_one_job_at_a_time(tmp_path: Path) -> None:
    jobs = JobManager()
    slow = [sys.executable, "-c", "import time; time.sleep(5)"]
    first = jobs.start(
        "run", "slow", "x", lambda: subprocess.Popen(slow, stdout=subprocess.PIPE, text=True)
    )
    with pytest.raises(JobError, match="another Test Lab job"):
        jobs.start(
            "run", "second", "y", lambda: subprocess.Popen(slow, stdout=subprocess.PIPE, text=True)
        )
    first.stop()
    first.join(10)
    assert first.state == "stopped"


def test_download_progress(tmp_path: Path) -> None:
    lines = [
        "== downloading android-cts.zip (10918 MB)",
        "  1048576K ........ ........ ........ ........ 10% 30M 5m",
        "  9437184K ........ ........ ........ ........ 90% 30M 1m",
        "== unpacking",
        "== installed android-cts",
    ]
    seen: list[tuple[str, float | None]] = []
    lab = TestLab(RunStore(tmp_path / "runs"), host=FakeHost(tmp_path, lines))
    job = lab.download("cts-14")
    orig = job._on_line
    assert orig is not None

    job.join(10)
    seen.append((job.stage, job.progress))
    assert job.state == "done"
    assert seen[-1] == ("installed", 1.0)
    assert "wget -c" in host_script(lab)


def host_script(lab: TestLab) -> str:
    host = lab.host
    assert isinstance(host, FakeHost)
    return host.scripts[-1]


def test_api_run_flow(tmp_path: Path) -> None:
    home = tmp_path / "home"
    install_cts(home)
    host = FakeHost(home, [f"{RESULT_MARK}android-cts/results/2026.12.13_10.00.00.zip"])
    store = RunStore(tmp_path / "runs")
    manager = SessionManager(root=tmp_path / "sessions")
    lab = TestLab(store, host=host)
    client = TestClient(create_app(manager=manager, testruns=store, testlab=lab))

    status = client.get("/api/testlab/host").json()
    assert status["targets"] == ["emulator-5554"]  # the phone is not offered
    assert [s["installed"] for s in status["catalog"]] == [True, False]
    cmd = client.get(
        "/api/testlab/command?suite=cts-14&serial=emulator-5554&module=CtsGestureTestCases"
    ).json()
    assert cmd["command"].endswith("-s emulator-5554 --logcat-on-failure") and cmd["allowed"]
    assert client.get("/api/testlab/command?suite=cts-14&serial=x&module=a;b").status_code == 400

    refused = client.post(
        "/api/testlab/jobs", json={"serial": "R58M12ABC", "module": "CtsGestureTestCases"}
    )
    assert refused.status_code == 400 and "not an emulator" in refused.json()["detail"]
    job = client.post(
        "/api/testlab/jobs", json={"serial": "emulator-5554", "module": "CtsGestureTestCases"}
    ).json()
    lab.jobs.get(job["id"]).join(10)
    done = client.get(f"/api/testlab/jobs/{job['id']}").json()
    assert done["state"] == "done" and done["result"]["run_id"]
    assert [j["id"] for j in client.get("/api/testlab/jobs").json()] == [job["id"]]
    assert client.get("/api/testlab/jobs/nope").status_code == 404
    manager.close_all()
