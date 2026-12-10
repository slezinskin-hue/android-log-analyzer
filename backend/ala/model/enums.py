"""Enumerations shared across parsers, analyzers and reports."""

from __future__ import annotations

from enum import IntEnum, StrEnum


class Level(IntEnum):
    """Android log priority. Values match ``android_LogPriority`` so they sort naturally."""

    VERBOSE = 2
    DEBUG = 3
    INFO = 4
    WARN = 5
    ERROR = 6
    FATAL = 7
    SILENT = 8

    @property
    def char(self) -> str:
        return _LEVEL_TO_CHAR[self]

    @classmethod
    def from_char(cls, c: str) -> Level:
        """Parse a logcat level letter (``V D I W E F S``, also ``A`` for assert)."""
        try:
            return _CHAR_TO_LEVEL[c.upper()]
        except KeyError:
            raise ValueError(f"unknown log level: {c!r}") from None


_LEVEL_TO_CHAR = {
    Level.VERBOSE: "V",
    Level.DEBUG: "D",
    Level.INFO: "I",
    Level.WARN: "W",
    Level.ERROR: "E",
    Level.FATAL: "F",
    Level.SILENT: "S",
}
_CHAR_TO_LEVEL = {c: lvl for lvl, c in _LEVEL_TO_CHAR.items()} | {"A": Level.FATAL}


class Severity(IntEnum):
    """How serious a finding is. Ordered, so ``severity >= Severity.HIGH`` works."""

    INFO = 0
    LOW = 1
    MEDIUM = 2
    HIGH = 3
    CRITICAL = 4

    @classmethod
    def parse(cls, value: str) -> Severity:
        try:
            return cls[value.strip().upper()]
        except KeyError:
            names = ", ".join(s.name.lower() for s in cls)
            raise ValueError(f"unknown severity {value!r}, expected one of: {names}") from None


class SourceKind(StrEnum):
    """Kind of input a piece of data came from."""

    LOGCAT = "logcat"
    DUMPSYS = "dumpsys"
    BUGREPORT = "bugreport"
    KERNEL = "kernel"
    TOMBSTONE = "tombstone"
    ANR_TRACES = "anr_traces"
    PROPS = "props"


class LogBuffer(StrEnum):
    """Logcat ring buffers (``logcat -b``)."""

    MAIN = "main"
    SYSTEM = "system"
    CRASH = "crash"
    EVENTS = "events"
    RADIO = "radio"
    KERNEL = "kernel"
    SECURITY = "security"
    STATS = "stats"
    UNKNOWN = "unknown"


class Category(StrEnum):
    """Area a finding belongs to. Used for grouping, filtering and health score."""

    CRASH = "crash"
    NATIVE_CRASH = "native_crash"
    ANR = "anr"
    SYSTEM = "system"
    BOOT = "boot"
    PROCESS = "process"
    MEMORY = "memory"
    PERFORMANCE = "performance"
    BINDER = "binder"
    STRICT_MODE = "strict_mode"
    LOGGING = "logging"
    BLUETOOTH = "bluetooth"
    AUDIO = "audio"
    CAR = "car"
    POWER = "power"
    THERMAL = "thermal"
    NETWORK = "network"
    SELINUX = "selinux"
    PACKAGE = "package"
    INPUT_DISPLAY = "input_display"
    OTHER = "other"
