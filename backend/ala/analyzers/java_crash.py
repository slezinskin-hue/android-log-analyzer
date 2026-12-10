"""Java/Kotlin crashes: ``AndroidRuntime: FATAL EXCEPTION``."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ala.analyzers.base import AnalysisContext, BaseAnalyzer
from ala.analyzers.common import evidence, is_critical_process, short_class, ts_bounds
from ala.model import Category, Finding, LogEntry, Severity, TimelineEvent

_PROCESS = re.compile(r"^Process: ([^,\s]+), PID: (\d+)")
_FRAME = re.compile(r"^\s*at\s+([^(\s]+)")
_EXC_HEAD = re.compile(r"^(?:Caused by: )?([A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)+)(?::|$)")
_STACK_PREFIXES = (
    "\tat ",
    "at ",
    "    at ",
    "Caused by:",
    "\t... ",
    "... ",
    "Process: ",
    "Suppressed: ",
    "\tSuppressed: ",
)
_ANON = re.compile(r"\$\d+|lambda\$[\w$]*?\$\d+")
FRAMES_IN_SIGNATURE = 3

_MISSING_CLASS = "Missing class: mismatched library versions, R8/ProGuard rules or a broken build."

HINTS: dict[str, str] = {
    "NullPointerException": (
        "A null object was dereferenced. Start with the first app frame in the stack."
    ),
    "IllegalStateException": (
        "A method was called in the wrong object or lifecycle state "
        "(e.g. after onDestroy, before initialization)."
    ),
    "IllegalArgumentException": "An invalid argument was passed to a method.",
    "OutOfMemoryError": "The Java heap ran out: possible memory leak or oversized bitmaps.",
    "SecurityException": "Missing permission or a call to a protected API.",
    "DeadObjectException": (
        "The process on the other side of the binder call is dead. Check whether a service "
        "or system_server crashed just before."
    ),
    "DeadSystemException": "system_server is dead: the app failed while the system was restarting.",
    "ClassNotFoundException": _MISSING_CLASS,
    "NoClassDefFoundError": _MISSING_CLASS,
    "UnsatisfiedLinkError": (
        "A native library (.so) failed to load: file missing, wrong ABI or missing dependency."
    ),
    "ActivityNotFoundException": "No activity handles this Intent.",
    "RemoteServiceException": (
        "The system reported an app error, e.g. a foreground service did not call "
        "startForeground() in time."
    ),
    "ForegroundServiceDidNotStartInTimeException": (
        "A foreground service did not call startForeground() within a few seconds of starting."
    ),
    "FileNotFoundException": "The file does not exist or is not accessible.",
    "ConcurrentModificationException": (
        "A collection was modified while being iterated, often a threading issue."
    ),
    "IndexOutOfBoundsException": "List index out of range.",
    "ArrayIndexOutOfBoundsException": "Array index out of range.",
    "NumberFormatException": "Text is not a valid number.",
    "ClassCastException": "Invalid type cast.",
    "TransactionTooLargeException": (
        "Too much data in a binder call (limit about 1 MB), e.g. a large Bundle."
    ),
    "BadTokenException": (
        "A window was shown with an invalid context (e.g. a dialog after the activity finished)."
    ),
    "NetworkOnMainThreadException": "Network operation on the main thread.",
}


_PLATFORM_PREFIXES = (
    "java.",
    "javax.",
    "android.",
    "androidx.",
    "kotlin.",
    "kotlinx.",
    "libcore.",
    "dalvik.",
    "sun.",
    "com.android.internal.",
)


def _app_frames(frames: list[str]) -> list[str]:
    """Frames outside the platform and standard libraries, i.e. most likely app code."""
    return [f for f in frames if not f.startswith(_PLATFORM_PREFIXES)]


@dataclass(slots=True)
class _Section:
    header: str
    frames: list[str] = field(default_factory=list)

    @property
    def exc_type(self) -> str:
        m = _EXC_HEAD.match(self.header)
        return m[1] if m else self.header.removeprefix("Caused by: ")[:80]


@dataclass(slots=True)
class _Crash:
    entries: list[LogEntry]

    @property
    def group(self) -> int | None:
        return self.entries[0].group_id


class JavaCrashAnalyzer(BaseAnalyzer):
    id = "crash.java"
    tag_filter = frozenset({"AndroidRuntime"})

    def __init__(self) -> None:
        self._open: dict[int | None, _Crash] = {}
        self._done: list[_Crash] = []

    def feed(self, entry: LogEntry) -> None:
        msg = entry.message
        if msg.startswith("FATAL EXCEPTION"):
            self._close(entry.pid)
            self._open[entry.pid] = _Crash([entry])
            return
        crash = self._open.get(entry.pid)
        if crash is None:
            return
        if entry.group_id == crash.group or msg.startswith(_STACK_PREFIXES) or _EXC_HEAD.match(msg):
            crash.entries.append(entry)
        else:
            self._close(entry.pid)

    def _close(self, pid: int | None) -> None:
        crash = self._open.pop(pid, None)
        if crash is not None:
            self._done.append(crash)

    def finalize(self, ctx: AnalysisContext) -> list[Finding]:
        # Pure: may be called repeatedly (live mode); crashes still being read are included.
        crashes = [*self._done, *self._open.values()]
        return [self._finding(c, ctx) for c in crashes]

    def _finding(self, crash: _Crash, ctx: AnalysisContext) -> Finding:
        first = crash.entries[0]
        head = first.message
        thread = head.split(":", 1)[1].strip() if ":" in head else "?"
        process = first.process
        sections: list[_Section] = []
        for e in crash.entries[1:]:
            msg = e.message
            pm = _PROCESS.match(msg)
            if pm:
                process = pm[1]
                continue
            fm = _FRAME.match(msg)
            if fm:
                if sections:
                    sections[-1].frames.append(_ANON.sub("$N", fm[1]))
                continue
            stripped = msg.strip()
            if stripped.startswith("...") or not stripped:
                continue
            if not sections or msg.startswith("Caused by:") or _EXC_HEAD.match(msg):
                if sections and not msg.startswith("Caused by:") and not sections[-1].frames:
                    sections[-1].header += " " + stripped  # wrapped exception message
                    continue
                sections.append(_Section(stripped))
            else:
                sections[-1].header += " " + stripped

        process = process or (f"pid {first.pid}" if first.pid is not None else "?")
        system = "IN SYSTEM PROCESS" in head or process == "system_server"
        top = sections[0] if sections else _Section("?")
        root = sections[-1] if sections else top
        sig_frames = (
            _app_frames(root.frames) or _app_frames(top.frames) or root.frames or top.frames
        )
        signature = "|".join(
            [process, top.exc_type, root.exc_type, ";".join(sig_frames[:FRAMES_IN_SIGNATURE])]
        )

        lines = [f"Thread: {thread}", f"Exception: {top.header}"]
        if root is not top:
            lines.append(f"Root cause: {root.header}")
        if top.frames:
            lines.append("Exception stack:")
            lines.extend(f"  at {f}" for f in top.frames[:6])
        if root is not top and root.frames:
            lines.append("Root cause stack:")
            lines.extend(f"  at {f}" for f in root.frames[:6])

        first_ts, last_ts = ts_bounds(crash.entries)
        finding = Finding(
            rule_id=self.id,
            category=Category.CRASH,
            severity=Severity.CRITICAL if system or is_critical_process(process) else Severity.HIGH,
            title=f"Crash {process}: {short_class(root.exc_type)}",
            signature=signature,
            description="\n".join(lines),
            first_ts_ns=first_ts,
            last_ts_ns=last_ts,
            process=process,
            hint=HINTS.get(short_class(root.exc_type)) or HINTS.get(short_class(top.exc_type)),
            evidence=evidence(crash.entries),
        )
        if first_ts is not None:
            ctx.emit_event(
                TimelineEvent(first_ts, "crash", "java_crash", finding.title, finding.id)
            )
        return finding
