"""Helpers shared by analyzers."""

from __future__ import annotations

import re
from collections.abc import Sequence
from itertools import groupby

from ala.model import Evidence, LogEntry

MAX_EVIDENCE_RANGES = 20

CRITICAL_PROCESSES = frozenset(
    {
        "system_server",
        "surfaceflinger",
        "zygote",
        "zygote64",
        "init",
        "servicemanager",
        "hwservicemanager",
        "vndservicemanager",
        "vold",
        "netd",
        "logd",
        "lmkd",
        "audioserver",
        "cameraserver",
        "mediaserver",
        "com.android.systemui",
        "com.android.phone",
        "com.android.car",
        "com.android.bluetooth",
    }
)

_DIGITS = re.compile(r"\d+")
_HEX = re.compile(r"0x[0-9a-fA-F]+")


def process_base(name: str) -> str:
    """``/vendor/bin/hw/android.hardware.audio.service`` → ``android.hardware.audio.service``."""
    return name.rsplit("/", 1)[-1]


def is_critical_process(name: str | None, pid: int | None = None) -> bool:
    """A process whose failure hurts the whole system.

    ``init`` counts only as PID 1: children forked by init carry the name ``init`` until they
    exec their real binary, and their crashes are ordinary service failures.
    """
    if not name:
        return False
    base = process_base(name)
    if base == "init" and pid is not None and pid != 1:
        return False
    return base in CRITICAL_PROCESSES or base.startswith(("android.hardware.", "vendor."))


def normalize_numbers(text: str) -> str:
    """Replace hex and decimal numbers with ``N`` so similar messages share a signature."""
    return _DIGITS.sub("N", _HEX.sub("N", text))


def evidence(entries: Sequence[LogEntry]) -> list[Evidence]:
    """Contiguous line ranges covering the given entries, per source file."""
    result: list[Evidence] = []
    ordered = sorted(entries, key=lambda e: (e.source_file, e.line_no))
    for source, group in groupby(ordered, key=lambda e: e.source_file):
        lines = [e.line_no for e in group]
        start = prev = lines[0]
        for n in lines[1:]:
            if n > prev + 1:
                result.append(Evidence(source, start, prev))
                start = n
            prev = n
        result.append(Evidence(source, start, prev))
    return result[:MAX_EVIDENCE_RANGES]


def ts_bounds(entries: Sequence[LogEntry]) -> tuple[int | None, int | None]:
    stamps = [e.ts_ns for e in entries if e.ts_ns is not None]
    return (min(stamps), max(stamps)) if stamps else (None, None)


def short_class(name: str) -> str:
    """``java.lang.IllegalStateException`` → ``IllegalStateException``."""
    return name.rsplit(".", 1)[-1]
