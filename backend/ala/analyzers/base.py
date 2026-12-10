"""Contract every analyzer plugin implements.

Analysis is a single streaming pass: each parsed ``LogEntry`` is offered to every analyzer
whose ``tag_filter`` contains the entry's tag (``None`` means "all entries"), then ``finalize``
is called once to produce findings. Analyzers that need aggregates query the store via the
context.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from ala.model import DumpsysSection, Finding, LogEntry, Session, SourceKind, TimelineEvent
from ala.parsers.tombstone import Tombstone

if TYPE_CHECKING:
    from ala.store import Store


@dataclass(slots=True)
class AnalysisContext:
    """What an analyzer can see and emit while finalizing."""

    session: Session
    store: Store | None = None
    dumpsys: dict[str, DumpsysSection] = field(default_factory=dict)
    timeline: list[TimelineEvent] = field(default_factory=list)
    tombstones: list[Tombstone] = field(default_factory=list)  # tombstone files
    anr_traces: list[dict[str, Any]] = field(default_factory=list)  # parsed traces.txt / anr_*

    def emit_event(self, event: TimelineEvent) -> None:
        self.timeline.append(event)


@runtime_checkable
class Analyzer(Protocol):
    @property
    def id(self) -> str: ...

    @property
    def sources(self) -> frozenset[SourceKind]: ...

    @property
    def tag_filter(self) -> frozenset[str] | None:
        """Tags to receive in ``feed``; ``None`` means every entry."""
        ...

    def feed(self, entry: LogEntry) -> None: ...

    def finalize(self, ctx: AnalysisContext) -> list[Finding]: ...


class BaseAnalyzer:
    """Convenience base: logcat source, no streaming input unless ``tag_filter`` is set."""

    id: str = "base"
    sources: frozenset[SourceKind] = frozenset({SourceKind.LOGCAT})
    tag_filter: frozenset[str] | None = frozenset()

    def feed(self, entry: LogEntry) -> None:
        return None

    def finalize(self, ctx: AnalysisContext) -> list[Finding]:
        return []
