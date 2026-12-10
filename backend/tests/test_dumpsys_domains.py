"""Domain dumpsys services: thermalservice, bluetooth_manager, car_service, audio."""

from __future__ import annotations

from pathlib import Path

import pytest

from ala.engine import analyze
from ala.model import Severity
from ala.parsers.dumpsys import parser_for
from ala.parsers.dumpsys.splitter import split_dumpsys
from tests.conftest import FIXTURES

D = FIXTURES / "dumpsys"


def parse(service: str, text: str | None = None) -> dict:
    return parser_for(service)(
        text if text is not None else (D / f"{service}.txt").read_text(encoding="utf-8"), 1
    )


def test_thermalservice() -> None:
    p = parse("thermalservice")
    assert (p["status"], p["status_name"], p["override"], p["hal_ready"]) == (
        3,
        "SEVERE",
        False,
        True,
    )
    # the HAL list wins over the cached one
    assert [(t["name"], t["type"], t["value"], t["status_name"]) for t in p["temperatures"]] == [
        ("cpu0", "CPU", 78.4, "SEVERE"),
        ("gpu", "GPU", 71.2, "MODERATE"),
        ("battery", "BATTERY", 39.0, "NONE"),
        ("skin", "SKIN", None, "NONE"),
    ]
    assert [c["name"] for c in p["cooling"]] == ["cpu_freq", "fan"]
    assert p["temperatures"][0]["line"] == 18


def test_bluetooth_manager_keeps_no_personal_data() -> None:
    p = parse("bluetooth_manager")
    assert (p["enabled"], p["state"], p["crash_count"], p["ble_apps"], p["bonded_devices"]) == (
        True,
        "ON",
        2,
        2,
        2,
    )
    assert p["crash_line"] == 15
    assert [e["event"] for e in p["enable_log"]][1] == "Disabled due to CRASH by android"
    flat = repr(p)
    assert "Demo Car" not in flat and "00:11:22" not in flat and "Demo Phone" not in flat


def test_car_service_and_audio() -> None:
    car = parse("car_service")
    assert car["power_state"] == "ON" and car["garage_mode"] is False
    assert car["driving_state"] == "PARKED" and car["current_user"] == 10
    assert "CarPowerManagementService" in car["services"]
    audio = parse("audio")
    assert [(f["package"], f["gain"], f["usage"]) for f in audio["focus"]] == [
        ("com.example.media", "GAIN", "USAGE_MEDIA"),
        ("com.example.nav", "GAIN_TRANSIENT_MAY_DUCK", "USAGE_ASSISTANCE_NAVIGATION_GUIDANCE"),
    ]
    assert audio["ringer_mode"] == "NORMAL"
    music = next(s for s in audio["streams"] if s["name"] == "STREAM_MUSIC")
    assert (music["muted"], music["index"], music["max"], music["device"]) == (
        True,
        0,
        40,
        "speaker",
    )


@pytest.mark.parametrize("service", ["thermalservice", "bluetooth_manager", "car_service", "audio"])
def test_empty_and_garbage_input_never_fails(service: str) -> None:
    assert parse(service, "")["kind"] == service
    assert (
        parse(service, "garbage\n\x00\nTemperature{mValue=x}\n- STREAM_MUSIC:\n")["kind"] == service
    )


def test_findings_from_domain_dumps() -> None:
    res = analyze(
        [
            D / "thermalservice.txt",
            D / "bluetooth_manager.txt",
            D / "car_service.txt",
            D / "audio.txt",
        ]
    )
    try:
        by_rule = {f.rule_id: f for f in res.session.findings}
        thermal = by_rule["dumpsys.thermal.status"]
        assert thermal.severity is Severity.HIGH
        assert thermal.title == "Thermal status SEVERE in dumpsys thermalservice"
        assert (
            "cpu0 78.4 °C (SEVERE)" in thermal.description
            and "gpu 71.2 °C (MODERATE)" in thermal.description
        )
        bt = by_rule["dumpsys.bluetooth.crashed"]
        assert (bt.severity, bt.count) == (Severity.HIGH, 2)
        assert bt.evidence[0].start_line == 15
        assert set(by_rule) == {
            "dumpsys.thermal.status",
            "dumpsys.bluetooth.crashed",
        }  # car/audio: data only
        kinds = sorted((s.parsed or {}).get("kind", "") for s in res.session.dumpsys)
        assert kinds == ["audio", "bluetooth_manager", "car_service", "thermalservice"]
    finally:
        res.close()


def test_override_and_calm_states_give_no_finding(tmp_path: Path) -> None:
    forced = tmp_path / "thermal_forced.txt"
    forced.write_text("IsStatusOverride: true\nThermal Status: 5\n", encoding="utf-8")
    calm = tmp_path / "thermal_calm.txt"
    calm.write_text("IsStatusOverride: false\nThermal Status: 1\n", encoding="utf-8")
    bt = tmp_path / "bt.txt"
    bt.write_text("Bluetooth Status\n  enabled: false\n  state: OFF\n", encoding="utf-8")
    res = analyze([forced, calm, bt])
    try:
        assert res.session.findings == []
    finally:
        res.close()


def test_full_dumpsys_routes_domain_sections() -> None:
    text = "".join(
        f"-------------------------------------------------------------------------------\n"
        f"DUMP OF SERVICE {svc}:\n{(D / f'{svc}.txt').read_text(encoding='utf-8')}"
        f"--------- 0.010s was the duration of dumpsys {svc}, ending at: 2026-12-10 09:30:00\n"
        for svc in ("thermalservice", "bluetooth_manager")
    )
    sections = split_dumpsys(text, "full.txt")
    assert [s.service for s in sections] == ["thermalservice", "bluetooth_manager"]


# Real Android 14 AAOS emulator output (sdk_gcar_x86_64), trimmed to the relevant lines.
AAOS14_CAR = """*Dump car service*
  *CarDrivingStateService*
  Driving State Clients:
    callbacks: 2
  Driving state change log:
  08-01 16:10:03 CarDrivingStateService Boot: changed from -1 to 0
  Current Driving State: 0
  *PowerManagementService*
  mCurrentState: CpmsState canPostpone=false, carPowerStateListenerState=6, mShutdownType=0, CpmsState=ON(1)
  *GarageModeService*
  GarageModeInProgress false
  GarageMode is not active
  GarageModeRecorder is active
"""


def test_car_service_android14_wording() -> None:
    car = parse("car_service", AAOS14_CAR)
    assert (car["power_state"], car["driving_state"], car["garage_mode"]) == ("ON", "PARKED", False)
    assert "PowerManagementService" in car["services"]
    moving = parse(
        "car_service", AAOS14_CAR.replace("Current Driving State: 0", "Current Driving State: 2")
    )
    assert moving["driving_state"] == "MOVING"
    garage = parse("car_service", "*GarageModeService*\n  Current garage mode: GARAGE_MODE_ON\n")
    assert garage["garage_mode"] is True
