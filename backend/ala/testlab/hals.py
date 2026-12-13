"""The HALs of a device, as VTS sees them (read-only: ``service list`` and ``lshal --neat``).

VTS tests each HAL against its interface with one test module per HAL. Module names follow
AOSP's convention (e.g. ``android.hardware.automotive.vehicle`` → ``VtsHalAutomotiveVehicle_
TargetTest``); the name shown here is derived from that convention, not looked up in a suite.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any

# "21	android.hardware.automotive.audiocontrol.IAudioControl/default: []"
_AIDL = re.compile(r"^\d+\s+(?P<pkg>[a-z0-9_.]+)\.(?P<iface>I[A-Za-z0-9_]+)/(?P<inst>\S+?):")
# "DM,FC Y android.hardware.atrace@1.0::IAtraceDevice/default   N/A 194"
_HIDL = re.compile(
    r"^\S*\s+\S\s+(?P<pkg>[a-z0-9_.]+)@(?P<ver>\d+\.\d+)::(?P<iface>I[A-Za-z0-9_]+)/(?P<inst>\S+)"
)
CAR_PREFIX = "android.hardware.automotive."


@dataclass(frozen=True, slots=True)
class Hal:
    kind: str  # aidl, hidl
    package: str  # android.hardware.automotive.vehicle
    interface: str  # IVehicle
    instance: str  # default
    version: str | None  # HIDL only
    vts_module: str  # convention-based name of the VTS test module
    car: bool

    @property
    def name(self) -> str:
        if self.kind == "hidl":
            return f"{self.package}@{self.version}::{self.interface}/{self.instance}"
        return f"{self.package}.{self.interface}/{self.instance}"


def vts_module(package: str, kind: str, version: str | None = None) -> str:
    """``android.hardware.automotive.vehicle`` → ``VtsHalAutomotiveVehicle_TargetTest``."""
    rest = package.removeprefix("android.hardware.")
    camel = "".join(part[:1].upper() + part[1:] for part in re.split(r"[._]", rest) if part)
    if kind == "hidl" and version:
        return f"VtsHal{camel}V{version.replace('.', '_')}TargetTest"
    return f"VtsHal{camel}_TargetTest"


def parse_hals(service_list: str, lshal: str) -> list[Hal]:
    """HALs (packages under android.hardware.*) from both outputs, AIDL first."""
    found: dict[str, Hal] = {}
    for line in service_list.splitlines():
        m = _AIDL.match(line.strip())
        if not m or not m["pkg"].startswith("android.hardware."):
            continue
        hal = Hal(
            "aidl", m["pkg"], m["iface"], m["inst"], None,
            vts_module(m["pkg"], "aidl"), m["pkg"].startswith(CAR_PREFIX),
        )  # fmt: skip
        found.setdefault(hal.name, hal)
    for line in lshal.splitlines():
        m = _HIDL.match(line.strip())
        if not m or not m["pkg"].startswith("android.hardware."):
            continue
        hal = Hal(
            "hidl", m["pkg"], m["iface"], m["inst"], m["ver"],
            vts_module(m["pkg"], "hidl", m["ver"]), m["pkg"].startswith(CAR_PREFIX),
        )  # fmt: skip
        found.setdefault(hal.name, hal)
    return sorted(found.values(), key=lambda h: (not h.car, h.kind, h.package, h.instance))


def hals_data(hals: list[Hal]) -> dict[str, Any]:
    return {
        "hals": [asdict(h) | {"name": h.name} for h in hals],
        "counts": {
            "aidl": sum(1 for h in hals if h.kind == "aidl"),
            "hidl": sum(1 for h in hals if h.kind == "hidl"),
            "car": sum(1 for h in hals if h.car),
        },
    }
