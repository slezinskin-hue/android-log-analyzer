"""Regular expressions for every ``logcat -v`` output format.

Timestamp variants covered: default ``MM-DD HH:MM:SS.mmm``, ``year`` (``YYYY-MM-DD ...``),
``usec``/``nsec`` (more fraction digits), ``zone`` (``+0100`` suffix, ignored), ``epoch`` and
``monotonic`` (``seconds.fraction``). ``uid`` adds a UID column; ``color`` adds ANSI codes,
which are stripped before matching.
"""

from __future__ import annotations

import re

_TS = (
    r"(?P<ts>(?:\d{4}-)?\d\d-\d\d \d\d:\d\d:\d\d\.\d{3,9}|\d+\.\d{3,9})"
    r"(?: [+-]\d{4})?"
)
_LEVEL = r"(?P<level>[VDIWEFAS])"
_UID = r"(?P<uid>[A-Za-z0-9_.-]+)"
_TAG_MSG = r"(?P<tag>.*?)\s*:(?: (?P<msg>.*))?$"
_PID_PAREN = rf"\(\s*(?:{_UID}:\s*)?(?P<pid>\d+)\)"

# Ordered from most to least specific: detection breaks ties by this order.
LINE_FORMATS: dict[str, re.Pattern[str]] = {
    "threadtime": re.compile(rf"^\s*{_TS}\s+(?P<pid>\d+)\s+(?P<tid>\d+)\s+{_LEVEL}\s+{_TAG_MSG}"),
    "threadtime-uid": re.compile(
        rf"^\s*{_TS}\s+{_UID}\s+(?P<pid>\d+)\s+(?P<tid>\d+)\s+{_LEVEL}\s+{_TAG_MSG}"
    ),
    "time": re.compile(rf"^\s*{_TS}\s+{_LEVEL}/(?P<tag>.*?){_PID_PAREN}:(?: (?P<msg>.*))?$"),
    "brief": re.compile(rf"^{_LEVEL}/(?P<tag>.*?){_PID_PAREN}:(?: (?P<msg>.*))?$"),
    "process": re.compile(
        rf"^{_LEVEL}\(\s*(?:{_UID}:\s*)?(?P<pid>\d+)\) (?P<msg>.*?)\s*\((?P<tag>[^()]*)\)\s*$"
    ),
    "tag": re.compile(rf"^{_LEVEL}/{_TAG_MSG}"),
}

LONG_HEADER = re.compile(
    rf"^\[ {_TS}\s+(?:{_UID}\s+)?(?P<pid>\d+):\s*(?P<tid>0x[0-9a-fA-F]+|\d+) "
    rf"{_LEVEL}/(?P<tag>.*?)\s*\]$"
)

SUPPORTED_FORMATS: tuple[str, ...] = (*LINE_FORMATS, "long")

SEPARATOR = re.compile(r"^-{9} (?:beginning of|switch to) (?P<buffer>\w+)")

_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def strip_ansi(line: str) -> str:
    return _ANSI.sub("", line) if "\x1b" in line else line
