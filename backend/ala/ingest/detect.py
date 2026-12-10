"""Recognising what kind of file we were given and, for logcat, which output format."""

from __future__ import annotations

import re
from dataclasses import dataclass

from ala.ingest.source import InputSource, head_lines, read_head, sniff_encoding
from ala.model import SourceKind
from ala.parsers.dumpsys.splitter import detect_service
from ala.parsers.logcat.formats import LINE_FORMATS, LONG_HEADER, SEPARATOR, strip_ansi

MIN_LINE_FORMAT_SHARE = 0.6
MIN_LONG_HEADER_SHARE = 0.15

_KERNEL = re.compile(r"^(?:<\d+>)?\[\s*\d+\.\d+\]")
_DUMPSYS_MARKERS = ("DUMP OF SERVICE ", "Currently running services:")
_BUGREPORT_MARKERS = ("== dumpstate: ", "Bugreport format version:")


@dataclass(frozen=True, slots=True)
class Detection:
    kind: SourceKind | None
    format: str | None
    encoding: str
    confidence: float  # share of sampled lines matching the chosen format, 0..1


def detect(src: InputSource) -> Detection:
    head = read_head(src)
    encoding = sniff_encoding(head)
    lines = head_lines(head, encoding)
    return detect_lines(lines, encoding)


def detect_lines(lines: list[str], encoding: str = "utf-8") -> Detection:
    sample = [strip_ansi(line.rstrip("\r\n")) for line in lines]
    sample = [line for line in sample if line.strip() and not SEPARATOR.match(line)]

    if any(line.startswith(_BUGREPORT_MARKERS) for line in sample[:50]):
        return Detection(SourceKind.BUGREPORT, None, encoding, 1.0)
    if any(line.startswith(_DUMPSYS_MARKERS) for line in sample[:200]):
        return Detection(SourceKind.DUMPSYS, "full", encoding, 1.0)
    service = detect_service(sample)
    if service is not None:
        return Detection(SourceKind.DUMPSYS, service, encoding, 1.0)
    if not sample:
        return Detection(None, None, encoding, 0.0)

    best_fmt, best_share = None, 0.0
    for fmt, pattern in LINE_FORMATS.items():  # ordered most to least specific
        share = sum(1 for line in sample if pattern.match(line)) / len(sample)
        if share > best_share:
            best_fmt, best_share = fmt, share
    if best_fmt is not None and best_share >= MIN_LINE_FORMAT_SHARE:
        return Detection(SourceKind.LOGCAT, best_fmt, encoding, best_share)

    long_share = sum(1 for line in sample if LONG_HEADER.match(line)) / len(sample)
    if long_share >= MIN_LONG_HEADER_SHARE:
        return Detection(SourceKind.LOGCAT, "long", encoding, long_share)

    kernel_share = sum(1 for line in sample if _KERNEL.match(line)) / len(sample)
    if kernel_share >= MIN_LINE_FORMAT_SHARE:
        return Detection(SourceKind.KERNEL, None, encoding, kernel_share)

    return Detection(None, None, encoding, best_share)
