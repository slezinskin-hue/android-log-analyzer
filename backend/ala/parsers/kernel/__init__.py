"""Kernel log (``dmesg`` / kmsg) parser."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from datetime import datetime

from ala.model import Level, LogBuffer, LogEntry

_PLAIN = re.compile(r"^(?:<(?P<prio>\d)>)?\[\s*(?P<mono>\d+\.\d+)\]\s?(?P<msg>.*)$")
_HUMAN = re.compile(
    r"^(?:<(?P<prio>\d)>)?"
    r"\[(?P<human>[A-Z][a-z]{2} [A-Z][a-z]{2} +\d+ \d\d:\d\d:\d\d \d{4})\]\s?(?P<msg>.*)$"
)
_PRIO_LEVEL = {
    "0": Level.FATAL,
    "1": Level.FATAL,
    "2": Level.FATAL,
    "3": Level.ERROR,
    "4": Level.WARN,
    "5": Level.INFO,
    "6": Level.INFO,
    "7": Level.DEBUG,
}
KERNEL_TAG = "kernel"


def parse_dmesg(lines: Iterable[tuple[int, str]], source_file: str) -> Iterator[LogEntry]:
    """``dmesg`` lines → entries tagged ``kernel``.

    Plain ``dmesg`` has seconds since boot only: such entries get no wall-clock timestamp and
    keep the uptime at the start of the message. ``dmesg -T`` lines get a wall-clock time.
    """
    for line_no, line in lines:
        ts_raw = ""
        m = _PLAIN.match(line)
        if m:
            message = f"[{float(m['mono']):>12.6f}] {m['msg']}"
        else:
            m = _HUMAN.match(line)
            if not m:
                continue
            try:
                when = datetime.strptime(" ".join(m["human"].split()), "%a %b %d %H:%M:%S %Y")
            except ValueError:
                continue
            ts_raw = when.strftime("%Y-%m-%d %H:%M:%S.000")
            message = m["msg"]
        yield LogEntry(
            ts_raw=ts_raw,
            level=_PRIO_LEVEL.get(m["prio"] or "", Level.INFO),
            tag=KERNEL_TAG,
            message=message,
            source_file=source_file,
            line_no=line_no,
            buffer=LogBuffer.KERNEL,
        )
