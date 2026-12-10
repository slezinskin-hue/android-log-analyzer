import json
from datetime import datetime
from pathlib import Path

import pytest

from ala.live import AdbError, ReadOnlyViolationError, ensure_read_only
from ala.live.collect import collect, default_folder
from ala.parsers.dumpsys.splitter import split_dumpsys
from tests.fakes import GETPROP

LOGCAT = "2026-12-10 10:00:00.000  1000  1000 I ActivityManager: Start proc 123:com.example/u0a1\n"


class FakeCollector:
    def __init__(self, fail: set[str] | None = None) -> None:
        self.fail = fail or set()
        self.calls: list[str] = []

    def _check(self, name: str) -> None:
        self.calls.append(name)
        if name in self.fail:
            raise AdbError(f"{name} failed")

    def getprop(self, serial: str) -> str:
        self._check("getprop")
        return GETPROP

    def dumpsys(self, serial: str, service: str) -> str:
        self._check(f"dumpsys {service}")
        if service == "missing":
            return "Can't find service: missing\n"
        return f"{service} state:\n  value=1\n"

    def dmesg(self, serial: str) -> str:
        self._check("dmesg")
        return "[    1.000000] init: hello\n"

    def dump_logcat(self, serial: str, path: Path) -> int:
        self._check("logcat")
        path.write_text(LOGCAT, encoding="utf-8")
        return path.stat().st_size

    def bugreport(self, serial: str, path: Path) -> Path:
        self._check("bugreport")
        path.write_bytes(b"PK\x05\x06" + b"\0" * 18)
        return path


def test_collect_writes_files_and_manifest(tmp_path: Path) -> None:
    adb = FakeCollector(fail={"dmesg"})
    out = tmp_path / "run"
    result = collect(adb, "FAKE01", out, ["meminfo", "car_service", "missing"], bugreport=True)

    names = sorted(p.name for p in out.iterdir())
    assert names == [
        "bugreport.zip",
        "collect.json",
        "dumpsys_car_service.txt",
        "dumpsys_meminfo.txt",
        "getprop.txt",
        "logcat.txt",
    ]
    assert [s.name for s in result.failed] == ["dmesg", "dumpsys missing"]
    assert result.device["model"] == "Demo Phone"
    manifest = json.loads((out / "collect.json").read_text(encoding="utf-8"))
    assert manifest["serial"] == "FAKE01"
    assert {s["name"]: s["ok"] for s in manifest["steps"]}["logcat"] is True

    # The added header makes each dump a named section for the analyzer.
    text = (out / "dumpsys_car_service.txt").read_text(encoding="utf-8")
    sections = split_dumpsys(text, "dumpsys_car_service.txt")
    assert [s.service for s in sections] == ["car_service"]


def test_collect_continues_after_failures(tmp_path: Path) -> None:
    adb = FakeCollector(fail={"getprop", "logcat"})
    result = collect(adb, "FAKE01", tmp_path, ["cpuinfo"])
    assert "bugreport" not in adb.calls
    assert adb.calls == ["getprop", "logcat", "dmesg", "dumpsys cpuinfo"]
    assert not (tmp_path / "logcat.txt").exists()
    assert {s.name for s in result.failed} == {"getprop", "logcat"}


def test_collect_refuses_unsafe_service_before_touching_device(tmp_path: Path) -> None:
    adb = FakeCollector()
    with pytest.raises(ReadOnlyViolationError):
        collect(adb, "FAKE01", tmp_path, ["battery unplug"])
    assert adb.calls == []


def test_default_folder_uses_safe_model_name() -> None:
    folder = default_folder(
        Path("logs"), "emulator-5554", "Car on x86/64", datetime(2026, 1, 2, 3, 4, 5)
    )
    assert folder == Path("logs") / "Car_on_x86_64_20260102-030405"


@pytest.mark.parametrize(
    "args",
    [
        ["bugreport"],
        ["bugreport", "-d"],
        ["bugreport", "a.zip", "b.zip"],
        ["shell", "dumpsys", "--bugreport"],
        ["shell", "dumpsys", "-h"],
    ],
)
def test_collect_commands_stay_read_only(args: list[str]) -> None:
    with pytest.raises(ReadOnlyViolationError):
        ensure_read_only(args)


def test_bugreport_to_local_file_is_allowed() -> None:
    ensure_read_only(["bugreport", "C:/logs/bugreport.zip"])
    ensure_read_only(["shell", "dmesg"])


def test_several_devices_ask_which_one(monkeypatch: pytest.MonkeyPatch) -> None:
    import ala.cli as cli
    from ala.live import Adb, Device

    adb = Adb("adb")
    two = [Device("emulator-5554", "device", "Car"), Device("10.0.0.7:5555", "device", "IVI")]
    monkeypatch.setattr(adb, "devices", lambda: two)

    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: False)
    with pytest.raises(AdbError, match="choose one with --serial"):
        cli._pick_device(adb)

    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(cli.typer, "prompt", lambda *a, **k: 2)
    assert cli._pick_device(adb) == "10.0.0.7:5555"
    monkeypatch.setattr(cli.typer, "prompt", lambda *a, **k: 3)
    with pytest.raises(AdbError, match="no device number 3"):
        cli._pick_device(adb)
