"""An analysis session: input files, device info and results."""

from __future__ import annotations

from dataclasses import dataclass, field

from ala.model.enums import Severity, SourceKind
from ala.model.findings import Finding, TimelineEvent


@dataclass(slots=True)
class DeviceInfo:
    """Device and build metadata (from bugreport header, getprop or log lines)."""

    build_fingerprint: str | None = None
    android_version: str | None = None
    sdk_int: int | None = None
    manufacturer: str | None = None
    model: str | None = None
    kernel_version: str | None = None


@dataclass(frozen=True, slots=True)
class InputFile:
    path: str
    kind: SourceKind
    format: str | None = None  # e.g. "threadtime" for logcat
    size_bytes: int = 0


@dataclass(slots=True)
class Session:
    """Everything known about one analysis run."""

    id: str
    inputs: list[InputFile] = field(default_factory=list)
    device: DeviceInfo = field(default_factory=DeviceInfo)
    findings: list[Finding] = field(default_factory=list)
    timeline: list[TimelineEvent] = field(default_factory=list)
    start_ts_ns: int | None = None
    end_ts_ns: int | None = None
    boot_count: int = 0

    def findings_at_least(self, severity: Severity) -> list[Finding]:
        """Findings with the given severity or worse, most severe first."""
        hits = [f for f in self.findings if f.severity >= severity]
        return sorted(hits, key=lambda f: (-f.severity, -f.count))
