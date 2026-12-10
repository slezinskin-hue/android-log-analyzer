"""Splitting ``dumpsys`` output into per-service sections and recognising single dumps."""

from __future__ import annotations

import re
from collections.abc import Sequence

from ala.model import DumpsysSection

_SERVICE_HEADER = re.compile(
    r"^DUMP OF SERVICE (?:(?:CRITICAL|HIGH|NORMAL) )?(?P<service>.+?):\s*$"
)
_SEPARATOR = re.compile(r"^-{20,}\s*$")
_DURATION = re.compile(
    r"^-{3,} [\d.]+s was the duration of dumpsys (?P<service>[^,\s]+)"
    r"(?:, ending at: (?P<end>\d{4}-\d\d-\d\d \d\d:\d\d:\d\d))?"
)
_VENDOR_TIME = re.compile(r"^---- TIME (\d\d)\.(\d\d)\.(\d{4}) (\d\d:\d\d:\d\d) ----")

# First lines that identify a single-service dump (``adb shell dumpsys <service>``).
_SIGNATURES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("meminfo", re.compile(r"^Applications Memory Usage|^Total (?:PSS|RSS) by process:")),
    ("cpuinfo", re.compile(r"^CPU usage from \d+ms to")),
    (
        "gfxinfo",
        re.compile(r"^Applications Graphics Acceleration Info:|^\*\* Graphics info for pid"),
    ),
    ("activity", re.compile(r"^ACTIVITY MANAGER ")),
    ("package", re.compile(r"^Packages:$|^Database versions:$|^Activity Resolver Table:$")),
    ("batterystats", re.compile(r"^Battery History |^Statistics since last charge:")),
    ("SurfaceFlinger", re.compile(r"^Build configuration:.*\b(?:HWC|SF)\b|^SurfaceFlinger ")),
    ("thermalservice", re.compile(r"^IsStatusOverride: (?:true|false)$|^Thermal Status: \d$")),
    ("bluetooth_manager", re.compile(r"^Bluetooth Status$")),
    ("car_service", re.compile(r"^\*Dump car service\*$|^\*CarPowerManagementService\*$")),
    ("audio", re.compile(r"^MediaFocusControl dump time:|^Audio Focus stack entries")),
)


def detect_service(lines: Sequence[str]) -> str | None:
    """Which service a single dump comes from, judging by its first lines."""
    for line in lines[:40]:
        text = line.rstrip()
        for service, pattern in _SIGNATURES:
            if pattern.search(text):
                return service
    return None


def is_full_dumpsys(lines: Sequence[str]) -> bool:
    return any(
        _SERVICE_HEADER.match(line) or line.startswith("Currently running services:")
        for line in lines[:200]
    )


def split_dumpsys(
    text: str, source_file: str, default_service: str | None = None, first_line: int = 1
) -> list[DumpsysSection]:
    """Cut a dumpsys file into sections.

    A full ``adb shell dumpsys`` has ``DUMP OF SERVICE x:`` headers; anything else is treated
    as one section of ``default_service`` (or the service recognised from its content).
    Line numbers are 1-based and refer to ``source_file``.
    """
    lines = text.splitlines()
    time = _snapshot_time(lines)
    sections: list[DumpsysSection] = []
    current: str | None = None
    start = 0
    body: list[str] = []

    def close(end: int) -> None:
        if current is not None:
            while body and (not body[-1].strip() or _SEPARATOR.match(body[-1])):
                body.pop()
            sections.append(
                DumpsysSection(
                    service=current,
                    raw_text="\n".join(body),
                    source_file=source_file,
                    start_line=start,
                    end_line=max(start, start + len(body) - 1),
                    time=time,
                )
            )

    if not any(_SERVICE_HEADER.match(line) for line in lines):
        service = default_service or detect_service(lines) or "unknown"
        return [
            DumpsysSection(
                service=service,
                raw_text=text.rstrip("\n"),
                source_file=source_file,
                start_line=first_line,
                end_line=first_line + max(0, len(lines) - 1),
                time=time,
            )
        ]

    for i, line in enumerate(lines, 1):
        m = _SERVICE_HEADER.match(line)
        if m:
            close(i - 1)
            current, start, body = m["service"].strip(), i + 1, []
            continue
        d = _DURATION.match(line)
        if d and current is not None:
            close(i - 1)
            if d["end"]:
                sections[-1].time = d["end"]
            current, body = None, []
            continue
        if current is not None and not (_SEPARATOR.match(line) and not body):
            body.append(line)
    close(len(lines))
    result = [s for s in sections if s.raw_text.strip()]
    if first_line != 1:
        for s in result:
            s.start_line += first_line - 1
            s.end_line += first_line - 1
    return result


def _snapshot_time(lines: Sequence[str]) -> str | None:
    for line in lines[:5]:
        m = _VENDOR_TIME.match(line)
        if m:
            day, month, year, clock = m.groups()
            return f"{year}-{month}-{day} {clock}"
    return None
