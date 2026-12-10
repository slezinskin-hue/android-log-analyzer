import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from ala.api.app import create_app
from ala.api.sessions import SessionManager
from tests.conftest import FIXTURES
from tests.fakes import FakeAdb
from tests.test_live import CRASH, QUIET

MIXED = FIXTURES / "logcat" / "threadtime_mixed.txt"


@pytest.fixture
def adb() -> FakeAdb:
    return FakeAdb(CRASH + QUIET)


@pytest.fixture
def client(tmp_path: Path, adb: FakeAdb) -> Iterator[TestClient]:
    manager = SessionManager(root=tmp_path, adb_factory=lambda: adb)
    app = create_app(manager, ui_dir=None, adb=adb)  # type: ignore[arg-type]
    with TestClient(app) as c:
        yield c


def wait_status(client: TestClient, sid: str, states: set[str]) -> dict[str, Any]:
    end = time.monotonic() + 10
    while time.monotonic() < end:
        status = client.get(f"/api/sessions/{sid}/status").json()
        if status["state"] in states:
            return status  # type: ignore[no-any-return]
        time.sleep(0.05)
    raise AssertionError(f"session never reached {states}")


def upload(client: TestClient, path: Path = MIXED) -> str:
    with path.open("rb") as fh:
        res = client.post("/api/sessions", files=[("files", (path.name, fh, "text/plain"))])
    assert res.status_code == 200, res.text
    return str(res.json()["id"])


def test_file_session_flow(client: TestClient) -> None:
    sid = upload(client)
    status = wait_status(client, sid, {"ready", "error"})
    assert status["state"] == "ready" and status["files"] == ["threadtime_mixed.txt"]

    body = client.get(f"/api/sessions/{sid}").json()
    titles = [f["title"] for f in body["report"]["findings"]]
    assert "Crash com.example.media: FileNotFoundException" in titles

    logs = client.get(f"/api/sessions/{sid}/logs", params={"q": "level:E", "limit": 3}).json()
    assert logs["total"] == 12 and len(logs["rows"]) == 3
    assert logs["rows"][0]["tag"] == "AndroidRuntime"

    crash = next(f for f in body["report"]["findings"] if f["rule_id"] == "crash.java")
    ev = crash["evidence"][0]
    lines = client.get(
        f"/api/sessions/{sid}/lines",
        params={"source_file": ev["source_file"], "start": ev["start_line"], "end": ev["end_line"]},
    ).json()["rows"]
    assert lines[0]["message"] == "FATAL EXCEPTION: main"

    idx = client.get(
        f"/api/sessions/{sid}/logs/locate",
        params={"source_file": ev["source_file"], "line": ev["start_line"], "q": "level:E"},
    ).json()["index"]
    assert idx == 0

    assert len(client.get(f"/api/sessions/{sid}/rate").json()) == 2
    html = client.get(f"/api/sessions/{sid}/report.html")
    assert html.status_code == 200 and "FATAL EXCEPTION" in html.text

    listed = client.get("/api/sessions").json()
    assert [s["id"] for s in listed] == [sid]


def test_session_reopened_from_disk(tmp_path: Path, client: TestClient, adb: FakeAdb) -> None:
    sid = upload(client)
    wait_status(client, sid, {"ready"})
    fresh = create_app(SessionManager(root=tmp_path), ui_dir=None, adb=adb)  # type: ignore[arg-type]
    client.close()  # closes the first app and its database before reopening
    with TestClient(fresh) as other:
        assert other.get("/api/sessions").json()[0]["state"] == "ready"
        logs = other.get(f"/api/sessions/{sid}/logs", params={"q": "tag:chatty"}).json()
        assert logs["total"] == 1


def test_errors(client: TestClient) -> None:
    sid = upload(client)
    wait_status(client, sid, {"ready"})
    bad = client.get(f"/api/sessions/{sid}/logs", params={"q": "level:X"})
    assert bad.status_code == 400 and "unknown level" in bad.json()["detail"]
    assert client.get("/api/sessions/nope/status").status_code == 404
    assert client.get("/api/sessions/..%2F..%2Fetc/status").status_code == 404
    assert client.post("/api/sessions", files=[]).status_code in (400, 422)


def test_live_session_flow(client: TestClient, adb: FakeAdb) -> None:
    devices = client.get("/api/devices").json()
    assert devices["devices"][0]["serial"] == "FAKE01"
    assert client.post("/api/devices/connect", json={"address": "10.0.0.5"}).json() == {
        "message": "connected to 10.0.0.5"
    }

    res = client.post(
        "/api/live",
        json={"serial": "FAKE01", "dumpsys_services": ["meminfo"], "dumpsys_interval_s": 30},
    )
    assert res.status_code == 200, res.text
    sid = res.json()["id"]
    end = time.monotonic() + 10
    while client.get(f"/api/sessions/{sid}/status").json()["findings"] < 1:
        assert time.monotonic() < end, "no live finding"
        time.sleep(0.05)
    end = time.monotonic() + 10
    while not client.get(f"/api/sessions/{sid}/dumpsys").json()["sections"]:
        assert time.monotonic() < end, "no dumpsys section"
        time.sleep(0.05)
    dumps = client.get(f"/api/sessions/{sid}/dumpsys").json()
    assert dumps["sections"][0]["service"] == "meminfo"
    assert dumps["sections"][0]["kind"] == "meminfo"
    assert client.get(f"/api/sessions/{sid}/dumpsys/0/parsed").json()["kind"] == "meminfo"
    assert client.get(f"/api/sessions/{sid}/dumpsys/0").text.startswith("DUMP OF SERVICE")
    assert client.get(f"/api/sessions/{sid}/dumpsys/5").status_code == 404
    logs = client.get(f"/api/sessions/{sid}/logs").json()
    assert logs["rows"][0]["source_file"] == "logcat.txt"

    stopped = client.post(f"/api/sessions/{sid}/stop").json()
    assert stopped["state"] == "stopped"
    assert client.get(f"/api/sessions/{sid}/report.html").status_code == 200


def test_live_rejects_unknown_device(client: TestClient) -> None:
    res = client.post("/api/live", json={"serial": "NOPE", "dumpsys_services": []})
    assert res.status_code == 400 and "not connected" in res.json()["detail"]


def test_unsupported_regex_is_a_400(client: TestClient) -> None:
    sid = upload(client)
    wait_status(client, sid, {"ready"})
    res = client.get(f"/api/sessions/{sid}/logs", params={"q": "/(?=FATAL)/"})
    assert res.status_code == 400 and "cannot run this filter" in res.json()["detail"]


def test_live_rejects_unsafe_service(client: TestClient) -> None:
    res = client.post("/api/live", json={"serial": "X", "dumpsys_services": ["a;reboot"]})
    assert res.status_code == 400
