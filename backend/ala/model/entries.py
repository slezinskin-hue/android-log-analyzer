"""Parsed log data: single log lines and dumpsys sections."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ala.model.enums import Level, LogBuffer


@dataclass(slots=True)
class LogEntry:
    """One logical logcat entry.

    ``ts_ns`` is the normalized timestamp (nanoseconds since the Unix epoch) filled in by the
    normalization step; parsers only set ``ts_raw``. Multi-line entries (e.g. stack traces
    printed line by line) share a ``group_id``.
    """

    ts_raw: str
    level: Level
    tag: str
    message: str
    source_file: str
    line_no: int
    pid: int | None = None
    tid: int | None = None
    uid: str | None = None
    buffer: LogBuffer = LogBuffer.UNKNOWN
    ts_ns: int | None = None
    boot_id: int | None = None
    process: str | None = None
    group_id: int | None = None


@dataclass(slots=True)
class DumpsysSection:
    """Output of one ``dumpsys`` service.

    ``parsed`` holds the structured result of a service-specific parser, or ``None`` when the
    service is not (yet) supported and only ``raw_text`` is available.
    """

    service: str
    raw_text: str
    source_file: str
    start_line: int
    end_line: int
    ts_ns: int | None = None
    time: str | None = None  # human-readable time of the snapshot, if known
    parsed: dict[str, Any] | None = field(default=None)
