"""A deliberately read-only adb client.

The tool is used on shared test benches, so it must never change device state. Every command
goes through ``ensure_read_only``: only ``logcat`` (without clear/resize/prune options) and
``shell`` running ``dumpsys``, ``getprop`` or ``dmesg`` are allowed, with arguments restricted
to safe characters because ``adb shell`` hands them to the device shell unquoted.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Protocol

DEFAULT_TIMEOUT_S = 60
ADB_MISSING = "adb not found: install Android platform-tools or add adb to PATH"

_SAFE_ARG = re.compile(r"^[A-Za-z0-9_.,:/=+-]+$")
_SAFE_ADDRESS = re.compile(r"^[A-Za-z0-9_.-]+(?::\d{1,5})?$")
_SHELL_READ_COMMANDS = frozenset({"dumpsys", "getprop", "dmesg"})
_LOGCAT_FORBIDDEN = frozenset(
    {"-c", "--clear", "-G", "--buffer-size", "-P", "--prune", "-f", "--file", "-r", "-n"}
)
_LOGCAT_ALLOWED = frozenset({"-b", "-v", "-T", "-d", "-D"})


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
        for i, arg in enumerate(rest):
            if arg in _LOGCAT_FORBIDDEN:
                raise ReadOnlyViolationError(f"logcat {arg} would change the device log buffer")
            if arg.startswith("-") and arg not in _LOGCAT_ALLOWED:
                raise ReadOnlyViolationError(f"logcat option {arg} is not on the read-only list")
            if not arg.startswith("-") and (i == 0 or rest[i - 1] not in _LOGCAT_ALLOWED):
                raise ReadOnlyViolationError(f"unexpected logcat argument {arg!r}")
        return
    if command == "shell":
        if not rest or rest[0] not in _SHELL_READ_COMMANDS:
            raise ReadOnlyViolationError(
                f"only {sorted(_SHELL_READ_COMMANDS)} may run in adb shell"
            )
        for arg in rest[1:]:
            if not _SAFE_ARG.match(arg):
                raise ReadOnlyViolationError(f"unsafe shell argument {arg!r}")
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


def parse_getprop(output: str) -> dict[str, str]:
    """Parse ``getprop`` output: ``[key]: [value]`` per line."""
    props: dict[str, str] = {}
    for m in re.finditer(r"^\[([^\]]+)\]: \[(.*)\]\s*$", output, re.M):
        props[m[1]] = m[2]
    return props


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

    def _run(self, args: list[str], timeout: float = DEFAULT_TIMEOUT_S) -> str:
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
        if proc.returncode != 0:
            message = (proc.stderr or proc.stdout).strip() or f"exit code {proc.returncode}"
            raise AdbError(f"adb {' '.join(args)}: {message}")
        return proc.stdout

    def _device(self, serial: str, args: list[str], timeout: float = DEFAULT_TIMEOUT_S) -> str:
        ensure_read_only(args)
        return self._run(["-s", serial, *args], timeout)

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
