"""A deliberately read-only adb client.

The tool is used on shared test benches, so it must never change device state. Every command
goes through ``ensure_read_only``, an allow-list:

* ``logcat`` with only ``-b``/``-v``/``-T`` (each with a value) and ``-d``/``-D``;
* ``shell dumpsys <service>`` with only the dump-selecting words in ``DUMPSYS_SAFE_ARGS``
  (many services *act* on extra arguments, e.g. ``battery unplug`` or ``gfxinfo <pkg> reset``);
* ``shell getprop [name]`` and ``shell dmesg [-T]`` (``dmesg -c`` would clear the buffer);
* ``bugreport <local file>`` (runs dumpstate and copies the zip to this computer).

Arguments are restricted to safe characters because ``adb shell`` hands them to the device
shell unquoted.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from ala.parsers.props import parse_getprop as parse_getprop

DEFAULT_TIMEOUT_S = 60
ADB_MISSING = "adb not found: install Android platform-tools or add adb to PATH"

_SAFE_ARG = re.compile(r"^[A-Za-z0-9_.,:/=+-]+$")
_SERVICE_NAME = re.compile(r"^[A-Za-z0-9_.@/][A-Za-z0-9_.@/-]*$")
_SAFE_ADDRESS = re.compile(r"^[A-Za-z0-9_.-]+(?::\d{1,5})?$")
_SHELL_READ_COMMANDS = frozenset({"dumpsys", "getprop", "dmesg", "service", "lshal"})
_LOGCAT_FORBIDDEN = frozenset(
    {"-c", "--clear", "-G", "--buffer-size", "-P", "--prune", "-f", "--file", "-r", "-n"}
)
_LOGCAT_WITH_VALUE = frozenset({"-b", "-v", "-T"})
_LOGCAT_FLAGS = frozenset({"-d", "-D"})
# Words that only choose what a service dumps. Anything else (e.g. "unplug", "reset",
# "set", "force-idle", a package name followed by a command) is refused.
DUMPSYS_SAFE_ARGS = frozenset(
    {
        "processes",
        "activities",
        "services",
        "broadcasts",
        "providers",
        "recents",
        "lru",
        "oom",
        "lmk",
        "intents",
        "permissions",
        "packages",
        "-a",
        "-c",
        "--checkin",
    }
)
_DMESG_SAFE_ARGS = frozenset({"-T"})


class AdbError(RuntimeError):
    """adb is missing, failed, or a command was refused."""


class ReadOnlyViolationError(AdbError):
    """A command that could change the device was requested."""


def ensure_read_only(args: list[str]) -> None:
    """Raise ``ReadOnlyViolationError`` unless ``args`` (after ``-s SERIAL``) only read data."""
    if not args:
        raise ReadOnlyViolationError("empty adb command")
    command, rest = args[0], args[1:]
    if command == "logcat":
        i = 0
        while i < len(rest):
            arg = rest[i]
            if arg in _LOGCAT_FORBIDDEN:
                raise ReadOnlyViolationError(f"logcat {arg} would change the device log buffer")
            if arg in _LOGCAT_WITH_VALUE:
                if i + 1 >= len(rest) or not _SAFE_ARG.match(rest[i + 1].replace(" ", "")):
                    raise ReadOnlyViolationError(f"logcat {arg} needs a plain value")
                i += 2
                continue
            if arg not in _LOGCAT_FLAGS:
                raise ReadOnlyViolationError(
                    f"logcat argument {arg!r} is not on the read-only list"
                )
            i += 1
        return
    if command == "shell":
        if not rest or rest[0] not in _SHELL_READ_COMMANDS:
            raise ReadOnlyViolationError(
                f"only {sorted(_SHELL_READ_COMMANDS)} may run in adb shell"
            )
        tool, params = rest[0], rest[1:]
        for arg in params:
            if not _SAFE_ARG.match(arg):
                raise ReadOnlyViolationError(f"unsafe shell argument {arg!r}")
        if tool == "dumpsys":
            if not params or not _SERVICE_NAME.match(params[0]):
                raise ReadOnlyViolationError("dumpsys needs a service name")
            extra = [a for a in params[1:] if a not in DUMPSYS_SAFE_ARGS]
            if extra:
                raise ReadOnlyViolationError(
                    f"dumpsys {params[0]} {' '.join(extra)}: arguments other than "
                    f"{', '.join(sorted(DUMPSYS_SAFE_ARGS))} may change the device"
                )
        elif tool == "dmesg":
            if any(a not in _DMESG_SAFE_ARGS for a in params):
                raise ReadOnlyViolationError("dmesg options other than -T are not allowed")
        elif tool == "service" and params != ["list"]:
            # "service call" sends raw binder transactions: only the list is allowed
            raise ReadOnlyViolationError('only "service list" is allowed')
        elif tool == "lshal" and params not in ([], ["--neat"]):
            raise ReadOnlyViolationError('only "lshal" and "lshal --neat" are allowed')
        elif tool == "getprop" and len(params) > 1:
            raise ReadOnlyViolationError("getprop takes at most one property name")
        return
    if command == "bugreport":
        if len(rest) != 1 or rest[0].startswith("-"):
            raise ReadOnlyViolationError("bugreport takes exactly one local output path")
        return
    raise ReadOnlyViolationError(f"adb {command} is not allowed (read-only tool)")


@dataclass(frozen=True, slots=True)
class Device:
    serial: str
    state: str  # device, offline, unauthorized, ...
    model: str | None = None
    product: str | None = None
    transport: str = "usb"  # usb or network

    @property
    def ready(self) -> bool:
        return self.state == "device"


def parse_devices(output: str) -> list[Device]:
    """Parse ``adb devices -l``."""
    devices: list[Device] = []
    for line in output.splitlines():
        line = line.strip()
        if not line or line.startswith(("List of devices", "*")):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        serial, state = parts[0], parts[1]
        props = dict(p.split(":", 1) for p in parts[2:] if ":" in p)
        transport = "network" if _SAFE_ADDRESS.match(serial) and ":" in serial else "usb"
        devices.append(
            Device(
                serial,
                state,
                model=props.get("model", "").replace("_", " ") or None,
                product=props.get("product"),
                transport=transport,
            )
        )
    return devices


class LineStream(Protocol):
    def __iter__(self) -> Iterator[str]: ...

    def close(self) -> None: ...


class AdbLike(Protocol):
    """What a live session needs from adb; tests provide a fake."""

    def logcat(self, serial: str) -> LineStream: ...

    def dumpsys(self, serial: str, service: str) -> str: ...

    def getprop(self, serial: str) -> str: ...


class _ProcessStream:
    def __init__(self, proc: subprocess.Popen[str]) -> None:
        self._proc = proc

    def __iter__(self) -> Iterator[str]:
        assert self._proc.stdout is not None
        yield from self._proc.stdout

    def close(self) -> None:
        if self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._proc.kill()


class Adb:
    """Runs the real ``adb`` executable."""

    LOGCAT_ARGS = ("logcat", "-b", "all", "-v", "threadtime", "-v", "year")

    def __init__(self, executable: str | None = None) -> None:
        self.executable = executable or os.environ.get("ALA_ADB") or shutil.which("adb") or "adb"

    def _run(self, args: list[str], timeout: float = DEFAULT_TIMEOUT_S, check: bool = True) -> str:
        try:
            proc = subprocess.run(
                [self.executable, *args],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                check=False,
            )
        except FileNotFoundError:
            raise AdbError(ADB_MISSING) from None
        except subprocess.TimeoutExpired:
            raise AdbError(f"adb {' '.join(args)} timed out after {timeout:.0f} s") from None
        if proc.returncode != 0 and (check or not proc.stdout.strip()):
            message = (proc.stderr or proc.stdout).strip() or f"exit code {proc.returncode}"
            raise AdbError(f"adb {' '.join(args)}: {message}")
        return proc.stdout

    def _device(
        self, serial: str, args: list[str], timeout: float = DEFAULT_TIMEOUT_S, check: bool = True
    ) -> str:
        ensure_read_only(args)
        return self._run(["-s", serial, *args], timeout, check)

    # -- host side -----------------------------------------------------------------------

    def version(self) -> str:
        return self._run(["version"]).splitlines()[0]

    def devices(self) -> list[Device]:
        return parse_devices(self._run(["devices", "-l"]))

    def connect(self, address: str) -> str:
        """``adb connect host[:port]`` (Wi-Fi debugging). Changes only the host's adb state."""
        if not _SAFE_ADDRESS.match(address):
            raise AdbError(f"invalid address {address!r} (expected host or host:port)")
        if ":" not in address:
            address += ":5555"
        out = self._run(["connect", address], timeout=20).strip()
        if "connected" not in out or "cannot" in out or "failed" in out:
            raise AdbError(out or f"could not connect to {address}")
        return out

    # -- device side (read-only) ---------------------------------------------------------

    def getprop(self, serial: str) -> str:
        return self._device(serial, ["shell", "getprop"])

    def dumpsys(self, serial: str, service: str) -> str:
        args = ["shell", "dumpsys", *service.split()]
        return self._device(serial, args, timeout=120)

    def hals(self, serial: str) -> tuple[str, str]:
        """`service list` (AIDL HALs and services) and `lshal --neat` (HIDL HALs)."""
        services = self._device(serial, ["shell", "service", "list"])
        try:
            # without root lshal warns about HALs it cannot query and exits non-zero
            hidl = self._device(serial, ["shell", "lshal", "--neat"], check=False)
        except AdbError:  # lshal may be missing or need root on some builds
            hidl = ""
        return services, hidl

    def dmesg(self, serial: str) -> str:
        return self._device(serial, ["shell", "dmesg"])

    def dump_logcat(self, serial: str, path: Path) -> int:
        """Write the whole current log (``logcat -d -b all``) to ``path``; returns its size."""
        args = [*self.LOGCAT_ARGS, "-d"]
        ensure_read_only(args)
        try:
            with path.open("wb") as out:
                proc = subprocess.run(
                    [self.executable, "-s", serial, *args],
                    stdout=out,
                    stderr=subprocess.PIPE,
                    stdin=subprocess.DEVNULL,
                    timeout=300,
                    check=False,
                )
        except FileNotFoundError:
            raise AdbError(ADB_MISSING) from None
        except subprocess.TimeoutExpired:
            raise AdbError("adb logcat -d timed out after 300 s") from None
        if proc.returncode != 0:
            message = proc.stderr.decode("utf-8", "replace").strip()
            raise AdbError(f"adb logcat -d: {message or f'exit code {proc.returncode}'}")
        return path.stat().st_size

    def bugreport(self, serial: str, path: Path) -> Path:
        """Take a bugreport into ``path`` (a .zip). Takes one to several minutes."""
        self._device(serial, ["bugreport", str(path)], timeout=900)
        if not path.exists():  # very old adb writes a .txt next to the requested name
            alt = path.with_suffix(".txt")
            if alt.exists():
                return alt
            raise AdbError(f"adb bugreport did not create {path}")
        return path

    def logcat(self, serial: str) -> LineStream:
        args = list(self.LOGCAT_ARGS)
        ensure_read_only(args)
        try:
            proc = subprocess.Popen(
                [self.executable, "-s", serial, *args],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )
        except FileNotFoundError:
            raise AdbError(ADB_MISSING) from None
        return _ProcessStream(proc)
