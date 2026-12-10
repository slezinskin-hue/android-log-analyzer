"""Indexing the main text of a bugreport (``dumpstate`` output) into its sections.

A bugreport is a long text made of sections::

    ------ SYSTEM LOG (logcat -v threadtime -v printable -v uid -d *:v) ------
    ...
    ------ 0.120s was the duration of 'SYSTEM LOG' ------

Indexing is a single pass that records line ranges only, so huge bugreports are not held in
memory; each section is read again later by its consumer.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

_HEADER = re.compile(r"^------ (?P<title>[^(]+?)(?: \((?P<cmd>.*)\))? ------\s*$")
_DURATION = re.compile(r"^------ [\d.]+s was the duration of '(?P<title>.*)' ------\s*$")
_DUMPSTATE = re.compile(r"^== dumpstate: (?P<time>.+?)\s*$")
_INFO = {
    "build": re.compile(r"^Build: (.+)$"),
    "build_fingerprint": re.compile(r"^Build fingerprint: '(.+)'$"),
    "kernel": re.compile(r"^Kernel: (.+)$"),
    "uptime": re.compile(r"^Uptime: (.+)$"),
    "format": re.compile(r"^Bugreport format version: (.+)$"),
}


@dataclass(slots=True)
class BugreportSection:
    title: str
    command: str
    start_line: int  # first content line (1-based)
    end_line: int  # last content line (inclusive)

    @property
    def kind(self) -> str:
        title, cmd = self.title.upper(), self.command
        if cmd.startswith("logcat"):
            return "logcat"
        if title.startswith(("KERNEL LOG", "LAST KMSG")) or cmd.startswith("dmesg"):
            return "kernel"
        if title.startswith("SYSTEM PROPERTIES"):
            return "props"
        if title.startswith("DUMPSYS"):
            return "dumpsys"
        if title.startswith("VM TRACES") or "/data/anr/anr_" in cmd or "/DATA/ANR/ANR_" in title:
            return "anr"
        if title.startswith("TOMBSTONE") or "/data/tombstones/" in cmd:
            return "tombstone"
        return "other"

    @property
    def name(self) -> str:
        return f"{self.title} ({self.command})" if self.command else self.title


@dataclass(slots=True)
class BugreportIndex:
    info: dict[str, str] = field(default_factory=dict)
    sections: list[BugreportSection] = field(default_factory=list)
    total_lines: int = 0

    def of_kind(self, kind: str) -> list[BugreportSection]:
        return [s for s in self.sections if s.kind == kind]


def index_bugreport(lines: Iterable[str]) -> BugreportIndex:
    index = BugreportIndex()
    current: BugreportSection | None = None
    n = 0
    for n, raw in enumerate(lines, 1):
        line = raw.rstrip("\r\n")
        if line.startswith("------ "):
            if _DURATION.match(line):
                if current is not None:
                    current.end_line = n - 1
                    index.sections.append(current)
                    current = None
                continue
            m = _HEADER.match(line)
            if m:
                if current is not None:
                    current.end_line = n - 1
                    index.sections.append(current)
                current = BugreportSection(m["title"].strip(), (m["cmd"] or "").strip(), n + 1, n)
                continue
        if current is None and not index.sections:
            if m := _DUMPSTATE.match(line):
                index.info["dumpstate_time"] = m["time"]
            for key, pattern in _INFO.items():
                if key not in index.info and (im := pattern.match(line)):
                    index.info[key] = im[1].strip()
    if current is not None:
        current.end_line = n
        index.sections.append(current)
    index.total_lines = n
    index.sections = [s for s in index.sections if s.end_line >= s.start_line]
    return index


def read_lines(path_lines: list[str], section: BugreportSection) -> list[tuple[int, str]]:
    """(line number, text) pairs of a section from an in-memory list of all lines."""
    return [
        (n, path_lines[n - 1].rstrip("\r\n"))
        for n in range(section.start_line, section.end_line + 1)
        if n - 1 < len(path_lines)
    ]
