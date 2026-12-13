"""Test suites the Test Lab can download and run (prebuilt packages from dl.google.com only)."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class Suite:
    id: str
    name: str
    version: str
    android: str  # Android version of the devices it tests
    url: str
    size_mb: int  # download size
    folder: str  # top folder inside the zip (must keep its name)
    launcher: str  # relative to the folder
    plan: str  # plan passed to "run commandAndExit <plan>"
    description: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


SUITES: tuple[Suite, ...] = (
    Suite(
        id="cts-14",
        name="CTS",
        version="14_r14",
        android="14",
        url="https://dl.google.com/dl/android/cts/android-cts-14_r14-linux_x86-x86.zip",
        size_mb=10_918,
        folder="android-cts",
        launcher="tools/cts-tradefed",
        plan="cts",
        description="Compatibility Test Suite for Android 14 on x86/x86_64 devices "
        "(the ala_aaos emulator).",
    ),
    Suite(
        id="catbox-14",
        name="CATBox",
        version="14",
        android="14",
        url="https://dl.google.com/android/catbox/android-catbox-14-x86-64.zip",
        size_mb=670,
        folder="android-catbox",
        launcher="tools/catbox-tradefed",
        plan="catbox",
        description="Automotive functional tests driven through the UI (settings, media, "
        "dialer, ...); not a compatibility suite.",
    ),
)


def suite(suite_id: str) -> Suite:
    for s in SUITES:
        if s.id == suite_id:
            return s
    raise KeyError(f"unknown suite {suite_id!r} (known: {', '.join(s.id for s in SUITES)})")
