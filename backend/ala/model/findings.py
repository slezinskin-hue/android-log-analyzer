"""Analysis results: findings and timeline events."""

from __future__ import annotations

from dataclasses import dataclass, field

from ala.model.enums import Category, Severity


@dataclass(frozen=True, slots=True)
class Evidence:
    """A range of lines in a source file that supports a finding (inclusive, 1-based)."""

    source_file: str
    start_line: int
    end_line: int

    def __post_init__(self) -> None:
        if self.start_line < 1 or self.end_line < self.start_line:
            raise ValueError(f"invalid line range {self.start_line}-{self.end_line}")


@dataclass(slots=True)
class Finding:
    """One detected problem, possibly aggregated from many occurrences.

    Occurrences with the same ``signature`` (e.g. exception type + normalized top frames) are
    merged into a single finding with a ``count``.
    """

    rule_id: str
    category: Category
    severity: Severity
    title: str
    signature: str
    description: str = ""
    count: int = 1
    first_ts_ns: int | None = None
    last_ts_ns: int | None = None
    process: str | None = None
    hint: str | None = None
    evidence: list[Evidence] = field(default_factory=list)
    related: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.count < 1:
            raise ValueError("count must be >= 1")
        if (
            self.first_ts_ns is not None
            and self.last_ts_ns is not None
            and self.last_ts_ns < self.first_ts_ns
        ):
            raise ValueError("last_ts_ns must not be earlier than first_ts_ns")

    @property
    def id(self) -> str:
        """Stable identifier: the same problem in the same log always gets the same id."""
        return f"{self.rule_id}:{self.signature}"

    def merge(self, other: Finding) -> None:
        """Fold another occurrence of the same problem into this finding."""
        if other.id != self.id:
            raise ValueError(f"cannot merge {other.id} into {self.id}")
        self.count += other.count
        self.severity = max(self.severity, other.severity)
        self.first_ts_ns = _min_opt(self.first_ts_ns, other.first_ts_ns)
        self.last_ts_ns = _max_opt(self.last_ts_ns, other.last_ts_ns)
        self.evidence.extend(e for e in other.evidence if e not in self.evidence)


@dataclass(frozen=True, slots=True)
class TimelineEvent:
    """A point on the unified timeline (boot, crash, BT connect, power state change …)."""

    ts_ns: int
    lane: str
    kind: str
    label: str
    finding_id: str | None = None


def _min_opt(a: int | None, b: int | None) -> int | None:
    if a is None:
        return b
    if b is None:
        return a
    return min(a, b)


def _max_opt(a: int | None, b: int | None) -> int | None:
    if a is None:
        return b
    if b is None:
        return a
    return max(a, b)
