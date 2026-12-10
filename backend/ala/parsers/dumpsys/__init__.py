"""Dumpsys section splitter and per-service parser registry."""

from __future__ import annotations

from ala.model import DumpsysSection
from ala.parsers.dumpsys.parsers import PARSERS, parser_for
from ala.parsers.dumpsys.splitter import detect_service, is_full_dumpsys, split_dumpsys


def parse_section(section: DumpsysSection) -> DumpsysSection:
    """Fill ``section.parsed``; a parser failure leaves a ``generic`` result with the error."""
    try:
        section.parsed = parser_for(section.service)(section.raw_text, section.start_line)
    except Exception as exc:  # one odd dump must not break the whole analysis
        section.parsed = {"kind": "generic", "error": f"{type(exc).__name__}: {exc}"}
    return section


__all__ = [
    "PARSERS",
    "detect_service",
    "is_full_dumpsys",
    "parse_section",
    "parser_for",
    "split_dumpsys",
]
