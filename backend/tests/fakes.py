"""Test doubles for adb."""

from __future__ import annotations

import threading
from collections.abc import Iterator

from ala.live import AdbError, Device

GETPROP = """[ro.build.fingerprint]: [example/demo/demo:14/AP1A/1:userdebug/test-keys]
[ro.product.manufacturer]: [Example]
[ro.product.model]: [Demo Phone]
[ro.build.version.release]: [14]
[ro.build.version.sdk]: [34]
[persist.sys.timezone]: [Europe/Warsaw]
"""


class FakeStream:
    """Yields its lines, then (if ``hold``) blocks like a quiet device until closed."""

    def __init__(self, lines: list[str], hold: bool) -> None:
        self.lines = lines
        self.hold = hold
        self.closed = threading.Event()

    def __iter__(self) -> Iterator[str]:
        for line in self.lines:
            if self.closed.is_set():
                return
            yield line + "\n"
        if self.hold:
            self.closed.wait(30)

    def close(self) -> None:
        self.closed.set()


class FakeAdb:
    """Each ``logcat()`` call returns the next batch; the last one stays open."""

    def __init__(self, *batches: list[str], devices: list[Device] | None = None) -> None:
        self.batches = list(batches) or [[]]
        self.calls = 0
        self.dumpsys_calls: list[str] = []
        self._devices = devices if devices is not None else [Device("FAKE01", "device", "Demo")]
        self.connected: list[str] = []

    def logcat(self, serial: str) -> FakeStream:
        batch = self.batches[min(self.calls, len(self.batches) - 1)]
        last = self.calls >= len(self.batches) - 1
        self.calls += 1
        return FakeStream(batch, hold=last)

    def dumpsys(self, serial: str, service: str) -> str:
        self.dumpsys_calls.append(service)
        if service == "broken":
            raise AdbError("dumpsys broken failed")
        return f"DUMP OF SERVICE {service}:\n  fake data\n"

    def getprop(self, serial: str) -> str:
        return GETPROP

    def devices(self) -> list[Device]:
        return self._devices

    def connect(self, address: str) -> str:
        self.connected.append(address)
        return f"connected to {address}"
