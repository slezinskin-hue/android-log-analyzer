import json
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from ala.live import (
    Adb,
    LiveOptions,
    LiveSession,
    ReadOnlyViolationError,
    ensure_read_only,
    parse_devices,
    parse_getprop,
)
from ala.model import Finding
from tests.fakes import GETPROP, FakeAdb

CRASH = [
    "--------- beginning of crash",
    "2026-12-10 08:00:21.731  1488  1488 E AndroidRuntime: FATAL EXCEPTION: main",
    "2026-12-10 08:00:21.731  1488  1488 E AndroidRuntime: Process: com.example.media, PID: 1488",
    "2026-12-10 08:00:21.731  1488  1488 E AndroidRuntime: java.lang.IllegalStateException: boom",
    "2026-12-10 08:00:21.731  1488  1488 E AndroidRuntime:     at com.example.media.A.b(A.java:1)",
]
QUIET = ["2026-12-10 08:00:30.000   800   820 I ActivityManager: Displayed com.x/.Main"]
FAST = LiveOptions(tick_s=0.05, findings_every_s=0.05, reconnect_delay_s=0.05)


def wait_for(cond: Callable[[], bool], timeout: float = 5.0) -> None:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return
        time.sleep(0.02)
    raise AssertionError("condition not met in time")


def make(tmp_path: Path, adb: FakeAdb, **kw: object) -> LiveSession:
    options = kw.pop("options", FAST)
    return LiveSession(adb, "FAKE01", tmp_path, "live-test", options, **kw)  # type: ignore[arg-type]


def test_live_session_end_to_end(tmp_path: Path) -> None:
    seen: list[Finding] = []
    adb = FakeAdb(CRASH + QUIET)
    options = LiveOptions(
        dumpsys_services=["meminfo", "broken"],
        dumpsys_interval_s=5,
        tick_s=0.05,
        findings_every_s=0.05,
    )
    live = make(tmp_path, adb, options=options, on_finding=seen.append)
    live.start()
    wait_for(lambda: len(live.session.findings) == 1 and len(live.snapshots) == 2)
    assert live.state == "streaming"
    assert [f.title for f in seen] == ["Crash com.example.media: IllegalStateException"]
    assert live.session.device.model == "Demo Phone"
    assert live.session.device.timezone == "Europe/Warsaw"
    live.stop()

    status = live.status()
    assert status["state"] == "stopped" and status["lines"] == 6
    recording = (tmp_path / "logcat.txt").read_text(encoding="utf-8").splitlines()
    assert recording == CRASH + QUIET
    [finding] = live.session.findings
    assert [(e.source_file, e.start_line, e.end_line) for e in finding.evidence] == [
        ("logcat.txt", 2, 5)
    ]
    ok, broken = live.snapshot_list()
    assert ok["service"] == "meminfo" and (tmp_path / ok["file"]).read_text().startswith("DUMP")
    assert broken["error"] == "dumpsys broken failed" and broken["file"] == ""
    assert (tmp_path / "getprop.txt").read_text() == GETPROP
    meta = json.loads((tmp_path / "meta.json").read_text(encoding="utf-8"))
    assert meta["report"]["findings"][0]["rule_id"] == "crash.java"
    live.close()


def test_reconnect_drops_replayed_buffer(tmp_path: Path) -> None:
    first = CRASH[:3]
    second = CRASH + QUIET  # device buffer replayed after reconnecting, plus new lines
    live = make(tmp_path, FakeAdb(first, second))
    live.start()
    wait_for(lambda: live.lines == 6 and live.state == "streaming" and len(live.gaps) == 1)
    live.close()
    assert (tmp_path / "logcat.txt").read_text(encoding="utf-8").splitlines() == CRASH + QUIET
    assert live.gaps[0].after_line == 3
    [finding] = live.session.findings
    assert finding.count == 1


def test_finding_callback_on_growth(tmp_path: Path) -> None:
    seen: list[int] = []
    again = [line.replace("21.731", "50.000").replace("1488", "1500") for line in CRASH[1:]]
    adb = FakeAdb(CRASH + QUIET, again + QUIET)
    # A slow reconnect leaves time to report the first crash before the second arrives.
    options = LiveOptions(tick_s=0.05, findings_every_s=0.05, reconnect_delay_s=1.0)
    live = make(tmp_path, adb, options=options, on_finding=lambda f: seen.append(f.count))
    live.start()
    wait_for(lambda: seen == [1, 2])
    live.close()


def test_finalize_is_repeatable(tmp_path: Path) -> None:
    live = make(tmp_path, FakeAdb(CRASH + QUIET))
    live.start()
    wait_for(lambda: len(live.session.findings) == 1)
    with live._lock:
        first = [(f.id, f.count) for f in live.session.findings]
        live._recompute()
        live._recompute()
        assert [(f.id, f.count) for f in live.session.findings] == first
    live.close()


@pytest.mark.parametrize(
    "args",
    [
        ["logcat", "-b", "all", "-v", "threadtime", "-v", "year"],
        ["logcat", "-d"],
        ["logcat", "-T", "1"],
        ["shell", "dumpsys", "meminfo"],
        ["shell", "dumpsys", "activity", "processes"],
        ["shell", "dumpsys", "package", "packages"],
        ["shell", "dumpsys", "meminfo", "-a"],
        ["shell", "dumpsys", "android.hardware.power.IPower/default"],
        ["shell", "dmesg", "-T"],
        ["shell", "getprop", "ro.build.fingerprint"],
        ["logcat", "-b", "all", "-T", "12-10 08:00:01.000"],
        ["shell", "getprop"],
        ["shell", "dmesg"],
    ],
)
def test_read_only_commands_allowed(args: list[str]) -> None:
    ensure_read_only(args)


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["logcat", "-c"],
        ["logcat", "-b", "all", "-c"],
        ["logcat", "-G", "16M"],
        ["logcat", "-f", "/sdcard/x"],
        ["logcat", "--clear"],
        ["logcat", "foo"],
        ["shell", "reboot"],
        ["shell", "am", "force-stop", "com.x"],
        ["shell", "dumpsys", "meminfo;reboot"],
        ["shell", "dumpsys", "$(reboot)"],
        ["shell", "dumpsys", "battery", "unplug"],
        ["shell", "dumpsys", "battery", "set", "level", "5"],
        ["shell", "dumpsys", "battery", "--reset"],
        ["shell", "dumpsys", "deviceidle", "force-idle"],
        ["shell", "dumpsys", "gfxinfo", "com.example", "reset"],
        ["shell", "dumpsys"],
        ["shell", "dmesg", "-c"],
        ["shell", "getprop", "a", "b"],
        ["logcat", "-d", "foo"],
        ["logcat", "-b"],
        ["shell"],
        ["reboot"],
        ["install", "x.apk"],
        ["push", "a", "/sdcard"],
    ],
)
def test_state_changing_commands_refused(args: list[str]) -> None:
    with pytest.raises(ReadOnlyViolationError):
        ensure_read_only(args)


def test_adb_refuses_unsafe_dumpsys_before_running(tmp_path: Path) -> None:
    adb = Adb(executable=str(tmp_path / "does-not-exist"))
    with pytest.raises(ReadOnlyViolationError):
        adb.dumpsys("X", "meminfo; reboot")


def test_live_options_validation() -> None:
    with pytest.raises(ValueError, match="invalid dumpsys service"):
        LiveOptions(dumpsys_services=["meminfo;reboot"])
    with pytest.raises(ValueError, match="at least 5 s"):
        LiveOptions(dumpsys_interval_s=1)
    with pytest.raises(ValueError, match="may change the device"):
        LiveOptions(dumpsys_services=["battery set level 5"])
    LiveOptions(dumpsys_services=["activity processes", "car_service"])


def test_parse_devices_and_getprop() -> None:
    out = """List of devices attached
* daemon started successfully
0123456789ABCDEF       device usb:1-1 product:demo model:Demo_Phone device:demo transport_id:1
192.168.1.20:5555      device product:ivi model:IVI_Unit device:ivi transport_id:2
emulator-5554          unauthorized transport_id:3
"""
    usb, wifi, emu = parse_devices(out)
    assert (usb.serial, usb.model, usb.transport, usb.ready) == (
        "0123456789ABCDEF",
        "Demo Phone",
        "usb",
        True,
    )
    assert (wifi.transport, wifi.model) == ("network", "IVI Unit")
    assert (emu.state, emu.ready) == ("unauthorized", False)
    assert parse_getprop(GETPROP)["ro.build.version.sdk"] == "34"


def test_device_without_output_explains_itself(tmp_path: Path) -> None:
    live = make(tmp_path, FakeAdb([], []))
    live.start()
    wait_for(lambda: live.error is not None and "authorized" in live.error)
    live.close()


def test_refresh_findings_reports_through_callback(tmp_path: Path) -> None:
    seen: list[Finding] = []
    slow = LiveOptions(tick_s=60, findings_every_s=60, reconnect_delay_s=0.05)
    live = make(tmp_path, FakeAdb(CRASH + QUIET), options=slow, on_finding=seen.append)
    live.start()
    try:
        wait_for(lambda: live.lines >= len(CRASH + QUIET) - 1)
        assert [f.rule_id for f in live.refresh_findings()] == ["crash.java"]
        assert [f.rule_id for f in seen] == ["crash.java"]  # not lost to the slow periodic update
    finally:
        live.close()
