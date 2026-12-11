"""One-shot, read-only collection of logs from a device into a folder (``ala collect``).

The folder holds ``logcat.txt`` (``logcat -d -b all``), ``dmesg.txt`` (if the build allows it),
``getprop.txt``, one ``dumpsys_<service>.txt`` per service and optionally a bugreport zip, plus
``collect.json`` describing what was taken and what failed. Nothing on the device is changed:
every command passes ``ensure_read_only``. A failed step is recorded and the rest continues.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Protocol

from ala.live.adb import AdbError, ensure_read_only, parse_getprop

# Services IVI work needs most; car_service is missing on phones and then just fails softly.
COLLECT_DUMPSYS = (
    "meminfo",
    "cpuinfo",
    "car_service",
    "audio",
    "thermalservice",
    "bluetooth_manager",
)
DUMPSYS_SEPARATOR = "-" * 79
_UNSAFE_NAME = re.compile(r"[^A-Za-z0-9_.-]+")


class Collector(Protocol):
    """What collection needs from adb; tests provide a fake."""

    def getprop(self, serial: str) -> str: ...

    def dumpsys(self, serial: str, service: str) -> str: ...

    def dmesg(self, serial: str) -> str: ...

    def dump_logcat(self, serial: str, path: Path) -> int: ...

    def bugreport(self, serial: str, path: Path) -> Path: ...


@dataclass(slots=True)
class Step:
    name: str
    file: str | None = None
    ok: bool = True
    error: str | None = None
    bytes: int = 0
    seconds: float = 0.0


@dataclass(slots=True)
class CollectResult:
    directory: Path
    serial: str
    started: str
    device: dict[str, str] = field(default_factory=dict)
    steps: list[Step] = field(default_factory=list)

    @property
    def failed(self) -> list[Step]:
        return [s for s in self.steps if not s.ok]


def safe_name(text: str) -> str:
    return _UNSAFE_NAME.sub("_", text).strip("_") or "device"


def default_folder(base: Path, serial: str, model: str | None, now: datetime) -> Path:
    """``base/<model or serial>_<YYYYmmdd-HHMMSS>``."""
    return base / f"{safe_name(model or serial)}_{now:%Y%m%d-%H%M%S}"


def validate_services(services: list[str]) -> None:
    for svc in services:
        ensure_read_only(["shell", "dumpsys", *svc.split()])


def collect(
    adb: Collector,
    serial: str,
    directory: Path,
    services: list[str] | tuple[str, ...] = COLLECT_DUMPSYS,
    bugreport: bool = False,
    on_step: Callable[[Step], None] | None = None,
    on_start: Callable[[str], None] | None = None,
) -> CollectResult:
    """Collect everything into ``directory`` (created if needed) and write ``collect.json``."""
    validate_services(list(services))
    directory.mkdir(parents=True, exist_ok=True)
    result = CollectResult(directory, serial, datetime.now().astimezone().isoformat("T", "seconds"))

    def run(name: str, file: str | None, action: Callable[[], int]) -> None:
        if on_start:
            on_start(name)
        step = Step(name, file)
        t0 = time.monotonic()
        try:
            step.bytes = action()
        except (AdbError, OSError) as exc:
            step.ok, step.error = False, str(exc).strip()
            target = directory / file if file else None
            if target is not None and target.exists() and target.stat().st_size > 0:
                step.bytes = target.stat().st_size  # keep a partial file (e.g. logcat timeout)
            else:
                if target is not None:
                    target.unlink(missing_ok=True)
                step.file = None
        step.seconds = round(time.monotonic() - t0, 1)
        result.steps.append(step)
        if on_step:
            on_step(step)

    def write(file: str, text: str) -> int:
        data = text.encode("utf-8")
        (directory / file).write_bytes(data)
        return len(data)

    def getprop() -> int:
        text = adb.getprop(serial)
        props = parse_getprop(text)
        for key, label in (
            ("ro.product.manufacturer", "manufacturer"),
            ("ro.product.model", "model"),
            ("ro.build.fingerprint", "fingerprint"),
            ("ro.build.version.release", "android"),
            ("ro.build.type", "build_type"),
        ):
            if props.get(key):
                result.device[label] = props[key]
        return write("getprop.txt", text)

    def dumpsys(service: str) -> Callable[[], int]:
        def action() -> int:
            text = adb.dumpsys(serial, service)
            if not text.strip() or text.lstrip().startswith("Can't find service"):
                raise AdbError(text.strip() or f"dumpsys {service} returned nothing")
            # A full-dumpsys header makes the file self-describing for 'ala analyze'.
            header = f"{DUMPSYS_SEPARATOR}\nDUMP OF SERVICE {service}:\n"
            return write(f"dumpsys_{safe_name(service)}.txt", header + text)

        return action

    produced: list[Path] = []

    def bugreport_action() -> int:
        path = adb.bugreport(serial, directory / "bugreport.zip")
        produced.append(path)
        return path.stat().st_size

    run("getprop", "getprop.txt", getprop)
    run("logcat", "logcat.txt", lambda: adb.dump_logcat(serial, directory / "logcat.txt"))
    run("dmesg", "dmesg.txt", lambda: write("dmesg.txt", adb.dmesg(serial)))
    for service in services:
        run(f"dumpsys {service}", f"dumpsys_{safe_name(service)}.txt", dumpsys(service))
    if bugreport:
        run("bugreport", "bugreport.zip", bugreport_action)
        if produced:
            result.steps[-1].file = produced[0].name

    manifest = {
        "serial": serial,
        "started": result.started,
        "device": result.device,
        "steps": [asdict(s) for s in result.steps],
        "note": (
            "Collected read-only by 'ala collect'. bugreport.zip repeats most of the other "
            "files: analyze it on its own or the folder without it."
        ),
    }
    (directory / "collect.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return result
