"""Logcat parsers (threadtime, brief, time, long, process, tag) and multi-line grouping."""

from ala.parsers.logcat.formats import SUPPORTED_FORMATS
from ala.parsers.logcat.parser import LogcatParser, ParseStats

__all__ = ["SUPPORTED_FORMATS", "LogcatParser", "ParseStats"]
