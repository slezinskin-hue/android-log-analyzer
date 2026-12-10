"""Contract every analyzer plugin implements.

Analysis is a single streaming pass: each parsed ``LogEntry`` is offered to every analyzer
whose ``tag_filter`` matches (``None`` means "all entries"), then ``finalize`` is called once
to produce findings. Analyzers that need aggregates query the session store via the context.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from ala.model import DumpsysSection, Finding, LogEntry, Session, SourceKind, TimelineEvent


@dataclass(slots=True)
class AnalysisContext:
    """What an analyzer can see and emit while finalizing."""

    session: Session
    dumpsys: dict[str, DumpsysSection] = field(default_factory=dict)
    timeline: list[TimelineEvent] = field(default_factory=list)

    def emit_event(self, event: TimelineEvent) -> None:
        self.timeline.append(event)


@runtime_checkable
class Analyzer(Protocol):
    id: str
    sources: frozenset[SourceKind]
    tag_filter: frozenset[str] | None

    def feed(self, entry: LogEntry) -> None: ...

    def finalize(self, ctx: AnalysisContext) -> list[Finding]: ...
