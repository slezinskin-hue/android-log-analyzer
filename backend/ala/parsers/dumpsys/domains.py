"""Parsers for domain services: thermalservice, bluetooth_manager, car_service, audio.

Based on what AOSP prints; vendor builds add and rename lines, so every field is optional
and the parsers never fail on unknown content. ``car_service`` and ``audio`` are parsed
best-effort (their dumps change a lot between releases). Nothing personal is extracted:
the Bluetooth adapter name/address and bonded device names are skipped.
"""

from __future__ import annotations

import re
from typing import Any

Parsed = dict[str, Any]

# -- thermalservice ---------------------------------------------------------------------------

THERMAL_STATUS = ("NONE", "LIGHT", "MODERATE", "SEVERE", "CRITICAL", "EMERGENCY", "SHUTDOWN")
TEMPERATURE_TYPES = {
    -1: "UNKNOWN", 0: "CPU", 1: "GPU", 2: "BATTERY", 3: "SKIN", 4: "USB_PORT",
    5: "POWER_AMPLIFIER", 6: "BCL_VOLTAGE", 7: "BCL_CURRENT", 8: "BCL_PERCENTAGE", 9: "NPU",
    10: "TPU", 11: "DISPLAY", 12: "MODEM", 13: "SOC", 14: "WIFI", 15: "CAMERA", 16: "FLASHLIGHT",
    17: "SPEAKER", 18: "AMBIENT", 19: "POGO",
}  # fmt: skip
_TEMP = re.compile(
    r"Temperature\{mValue=(?P<value>-?[\d.]+|NaN), mType=(?P<type>-?\d+), "
    r"mName=(?P<name>[^,}]+), mStatus=(?P<status>-?\d+)\}"
)
_COOLING = re.compile(
    r"CoolingDevice\{mValue=(?P<value>-?\d+), mType=(?P<type>-?\d+), mName=(?P<name>[^,}]+)\}"
)
_THERMAL_STATUS = re.compile(r"^\s*Thermal Status:\s*(?P<s>\d)")
_THERMAL_OVERRIDE = re.compile(r"^\s*IsStatusOverride:\s*(?P<v>true|false)")
_HAL_READY = re.compile(r"^\s*HAL Ready:\s*(?P<v>true|false)")


def _status_name(status: int | None) -> str | None:
    if status is None:
        return None
    return THERMAL_STATUS[status] if 0 <= status < len(THERMAL_STATUS) else str(status)


def parse_thermalservice(text: str, first_line: int) -> Parsed:
    out: Parsed = {
        "kind": "thermalservice",
        "status": None,
        "status_name": None,
        "override": None,
        "hal_ready": None,
        "temperatures": [],
        "cooling": [],
    }
    cached: list[dict[str, Any]] = []
    from_hal: list[dict[str, Any]] = []
    target = cached
    for offset, line in enumerate(text.splitlines()):
        if (m := _THERMAL_STATUS.match(line)) and out["status"] is None:
            out["status"] = int(m["s"])
        elif m := _THERMAL_OVERRIDE.match(line):
            out["override"] = m["v"] == "true"
        elif m := _HAL_READY.match(line):
            out["hal_ready"] = m["v"] == "true"
        if "temperatures from HAL" in line:
            target = from_hal
        elif "Cached temperatures" in line:
            target = cached
        for m in _TEMP.finditer(line):
            status = int(m["status"])
            target.append(
                {
                    "name": m["name"].strip(),
                    "type": TEMPERATURE_TYPES.get(int(m["type"]), m["type"]),
                    "value": None if m["value"] == "NaN" else float(m["value"]),
                    "status": status,
                    "status_name": _status_name(status),
                    "line": first_line + offset,
                }
            )
        for m in _COOLING.finditer(line):
            out["cooling"].append(
                {"name": m["name"].strip(), "value": int(m["value"]), "line": first_line + offset}
            )
    out["temperatures"] = from_hal or cached
    out["status_name"] = _status_name(out["status"])
    return out


# -- bluetooth_manager ------------------------------------------------------------------------

_BT_ENABLED = re.compile(r"^\s*enabled:\s*(?P<v>true|false)\s*$")
_BT_STATE = re.compile(r"^\s*state:\s*(?P<v>[A-Z_]+)\s*$")
_BT_CRASHED = re.compile(r"Bluetooth crashed (?P<n>\d+) times?")
_BT_BLE_APPS = re.compile(r"(?P<n>\d+) BLE apps? registered")
_BT_ENABLE_LOG = re.compile(r"^\s*(?P<ts>\d\d-\d\d \d\d:\d\d:\d\d(?:\.\d+)?)\s+(?P<what>.+?)\s*$")
_BT_BONDED_HEAD = re.compile(r"^\s*Bonded devices:\s*$")
MAX_ENABLE_LOG = 20


def parse_bluetooth_manager(text: str, first_line: int) -> Parsed:
    out: Parsed = {
        "kind": "bluetooth_manager",
        "enabled": None,
        "state": None,
        "crash_count": None,
        "crash_line": None,
        "ble_apps": None,
        "bonded_devices": None,
        "enable_log": [],
    }
    section = ""
    for offset, line in enumerate(text.splitlines()):
        stripped = line.strip()
        if stripped.startswith("Enable log:"):
            section = "enable"
            continue
        if _BT_BONDED_HEAD.match(line):
            section, out["bonded_devices"] = "bonded", 0
            continue
        if not stripped:
            section = ""
            continue
        if section == "enable":
            if m := _BT_ENABLE_LOG.match(line):
                out["enable_log"].append({"time": m["ts"], "event": _strip_names(m["what"])})
                continue
            section = ""
        elif section == "bonded":
            if line.startswith((" ", "\t")):
                out["bonded_devices"] += 1  # names and addresses are not kept
                continue
            section = ""
        if out["enabled"] is None and (m := _BT_ENABLED.match(line)):
            out["enabled"] = m["v"] == "true"
        elif out["state"] is None and (m := _BT_STATE.match(line)):
            out["state"] = m["v"]
        if m := _BT_CRASHED.search(line):
            out["crash_count"] = int(m["n"])
            out["crash_line"] = first_line + offset
        elif m := _BT_BLE_APPS.search(line):
            out["ble_apps"] = int(m["n"])
    out["enable_log"] = out["enable_log"][-MAX_ENABLE_LOG:]
    return out


_MAC_LIKE = re.compile(r"(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}")


def _strip_names(text: str) -> str:
    return _MAC_LIKE.sub("XX:XX:XX:XX:XX:XX", text)


# -- car_service ------------------------------------------------------------------------------

CAR_POWER_STATES = (
    "WAIT_FOR_VHAL", "ON", "SHUTDOWN_PREPARE", "SHUTDOWN_CANCELLED", "SHUTDOWN_ENTER",
    "SUSPEND_ENTER", "SUSPEND_EXIT", "HIBERNATION_ENTER", "HIBERNATION_EXIT",
    "PRE_SHUTDOWN_PREPARE", "POST_SHUTDOWN_ENTER", "POST_SUSPEND_ENTER", "POST_HIBERNATION_ENTER",
)  # fmt: skip
_CAR_SERVICE_HEAD = re.compile(r"^\s*\*(?P<name>[A-Za-z][\w.]*)\*\s*$")
_CAR_POWER = re.compile(
    r"(?i)\b(?:mCurrentState|current ?state|power ?state)\b[^\n]*?\b(?P<s>"
    + "|".join(sorted(CAR_POWER_STATES, key=len, reverse=True))
    + r")\b"
)
_CAR_GARAGE = re.compile(
    r"(?i)garage ?mode ?(?:\b(?:is ?running|running|in ?progress)\b\s*[:=]?\s*"
    r"(?P<v>true|false|yes|no)\b|is (?P<not>not )?active\b)"
)
_CAR_GARAGE_STATE = re.compile(r"Current garage mode: GARAGE_MODE_(?P<s>ON|OFF)\b")
# CarDrivingStateEvent: -1 UNKNOWN, 0 PARKED, 1 IDLING, 2 MOVING (AAOS prints the number)
DRIVING_STATES = {"-1": "UNKNOWN", "0": "PARKED", "1": "IDLING", "2": "MOVING"}
_CAR_DRIVING = re.compile(
    r"(?i)(?:current )?driving ?state\b\s*[:=]?\s*(?:\S*\s)??"
    r"(?P<s>PARKED|IDLING|MOVING|UNKNOWN|-1|[0-2])\b"
)
_CAR_USER = re.compile(r"(?i)\b(?:current ?user(?: ?id)?|mCurrentUser(?:Id)?)\s*[:=]\s*(?P<u>\d+)")


def parse_car_service(text: str, first_line: int) -> Parsed:
    out: Parsed = {
        "kind": "car_service",
        "services": [],
        "power_state": None,
        "power_line": None,
        "garage_mode": None,
        "driving_state": None,
        "current_user": None,
    }
    current = ""
    for offset, line in enumerate(text.splitlines()):
        if m := _CAR_SERVICE_HEAD.match(line):
            current = m["name"]
            if current not in out["services"] and current.lower() != "dump":
                out["services"].append(current)
            continue
        in_power = "Power" in current or not out["services"]
        if out["power_state"] is None and in_power and (m := _CAR_POWER.search(line)):
            out["power_state"] = m["s"].upper()
            out["power_line"] = first_line + offset
        if out["garage_mode"] is None:
            if m := _CAR_GARAGE.search(line):
                out["garage_mode"] = (
                    m["v"].lower() in ("true", "yes") if m["v"] else m["not"] is None
                )
            elif m := _CAR_GARAGE_STATE.search(line):
                out["garage_mode"] = m["s"] == "ON"
        if out["driving_state"] is None and (m := _CAR_DRIVING.search(line)):
            out["driving_state"] = DRIVING_STATES.get(m["s"], m["s"].upper())
        if out["current_user"] is None and (m := _CAR_USER.search(line)):
            out["current_user"] = int(m["u"])
    return out


# -- audio ------------------------------------------------------------------------------------

_AUDIO_FOCUS = re.compile(
    r"pack: (?P<pack>\S+)(?:.*?-- gain: (?P<gain>\w+))?(?:.*?-- loss: (?P<loss>\w+))?"
    r"(?:.*?usage=(?P<usage>\w+))?"
)
_AUDIO_RINGER = re.compile(r"^\s*- mode \(internal\) = (?P<m>\w+)")
_AUDIO_STREAM = re.compile(r"^- (?P<name>STREAM_\w+):\s*$")
_AUDIO_MUTED = re.compile(r"^\s+Muted: (?P<v>true|false)")
_AUDIO_CURRENT = re.compile(r"^\s+Current: (?P<dev>\S+) \((?P<devname>[^)]+)\): (?P<idx>\d+)")
_AUDIO_RANGE = re.compile(r"^\s+Max: (?P<max>\d+)")


def parse_audio(text: str, first_line: int) -> Parsed:
    out: Parsed = {"kind": "audio", "focus": [], "ringer_mode": None, "streams": []}
    in_focus = False
    stream: dict[str, Any] | None = None
    for offset, line in enumerate(text.splitlines()):
        if "Audio Focus stack entries" in line or line.strip() == "Focus Stack:":
            in_focus = True
            continue
        if in_focus:
            if "pack:" in line and (m := _AUDIO_FOCUS.search(line)):
                out["focus"].append(
                    {
                        "package": m["pack"],
                        "gain": m["gain"],
                        "loss": m["loss"],
                        "usage": m["usage"],
                        "line": first_line + offset,
                    }
                )
                continue
            if not line.strip() or not line.startswith((" ", "\t", "source")):
                in_focus = False
        if out["ringer_mode"] is None and (m := _AUDIO_RINGER.match(line)):
            out["ringer_mode"] = m["m"]
        if m := _AUDIO_STREAM.match(line):
            stream = {"name": m["name"], "muted": None, "index": None, "max": None, "device": None}
            out["streams"].append(stream)
            continue
        if stream is not None:
            if m := _AUDIO_MUTED.match(line):
                stream["muted"] = m["v"] == "true"
            elif (m := _AUDIO_CURRENT.match(line)) and stream["index"] is None:
                stream["index"], stream["device"] = int(m["idx"]), m["devname"]
            elif m := _AUDIO_RANGE.match(line):
                stream["max"] = int(m["max"])
            elif line.strip() and not line.startswith((" ", "\t")):
                stream = None
    return out
