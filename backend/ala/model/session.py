"""An analysis session: input files, device info, boots and results."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from ala.model.entries import DumpsysSection
from ala.model.enums import Severity, SourceKind
from ala.model.findings import Finding, TimelineEvent


class ClockKind(StrEnum):
    """What the timestamps in a log mean."""

    WALL = "wall"  # calendar date/time, as printed by the device (no timezone conversion)
    EPOCH = "epoch"  # seconds since the Unix epoch (logcat -v epoch)
    MONOTONIC = "monotonic"  # seconds since boot (logcat -v monotonic)


@dataclass(slots=True)
class DeviceInfo:
    """Device and build metadata (from bugreport header, getprop or log lines)."""

    build_fingerprint: str | None = None
    android_version: str | None = None
    sdk_int: int | None = None
    manufacturer: str | None = None
    model: str | None = None
    kernel_version: str | None = None
    timezone: str | None = None


@dataclass(slots=True)
class InputFile:
    """One input and what happened to it during ingestion."""

    path: str
    kind: SourceKind | None
    format: str | None = None  # e.g. "threadtime" for logcat
    encoding: str | None = None
    size_bytes: int = 0
    lines_total: int = 0
    lines_parsed: int = 0
    lines_continuation: int = 0  # lines without a header, attached to the previous entry
    lines_skipped: int = 0
    note: str | None = None  # why the file was skipped, if it was


@dataclass(slots=True)
class BootSegment:
    """A continuous run of the device between two (re)boots, as seen in the log."""

    boot_id: int
    source_file: str
    first_line: int
    last_source_file: str = ""
    last_line: int = 0
    started_in_log: bool = False  # the boot itself (init / boot_progress_start) is in the log
    start_ts_ns: int | None = None
    end_ts_ns: int | None = None
    entry_count: int = 0
    max_stage: int | None = None
    enable_screen_ms: int | None = None  # boot_progress_enable_screen, ms since kernel start
    boot_completed: bool = False
    # Android restarted without the kernel (system_server/zygote died): a soft reboot
    soft_restart: bool = False


@dataclass(frozen=True, slots=True)
class ClockJump:
    """The log clock went backwards or leapt forwards between two consecutive entries."""

    source_file: str
    line_no: int
    from_ts_ns: int
    to_ts_ns: int

    @property
    def delta_ns(self) -> int:
        return self.to_ts_ns - self.from_ts_ns


@dataclass(slots=True)
class Session:
    """Everything known about one analysis run."""

    id: str
    inputs: list[InputFile] = field(default_factory=list)
    device: DeviceInfo = field(default_factory=DeviceInfo)
    findings: list[Finding] = field(default_factory=list)
    timeline: list[TimelineEvent] = field(default_factory=list)
    boots: list[BootSegment] = field(default_factory=list)
    clock_jumps: list[ClockJump] = field(default_factory=list)
    # (file, first line, last line) of bugreport LAST LOGCAT sections: the previous boot's log
    previous_boot_logs: list[tuple[str, int, int]] = field(default_factory=list)
    dumpsys: list[DumpsysSection] = field(default_factory=list)
    clock: ClockKind | None = None
    start_ts_ns: int | None = None
    end_ts_ns: int | None = None
    entry_count: int = 0

    @property
    def boot_count(self) -> int:
        return len(self.boots)

    def findings_at_least(self, severity: Severity) -> list[Finding]:
        """Findings with the given severity or worse, most severe first."""
        hits = [f for f in self.findings if f.severity >= severity]
        return sorted(hits, key=lambda f: (-f.severity, -f.count))
