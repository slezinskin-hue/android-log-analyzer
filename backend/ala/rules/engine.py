"""Running YAML rules as one analyzer in the streaming pass.

Each rule keeps a small state object. Entries are routed by tag: exact tags through a dict,
tag globs and tag-less rules through a per-tag cache, so one entry costs one dict lookup
for tags no rule cares about. ``finalize`` only reads the states, so it can be called again
and again in live mode.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field

from ala.analyzers.base import AnalysisContext, BaseAnalyzer
from ala.analyzers.common import MAX_EVIDENCE_RANGES, evidence
from ala.model import Finding, LogEntry, TimelineEvent
from ala.rules.spec import Matcher, Rule
from ala.timefmt import NS_PER_S

MAX_SAMPLES = 40  # entries kept per group for evidence
MAX_TIMELINE = 300  # timeline events per rule
MAX_PENDING = 500  # open sequences per rule
_PLACEHOLDER = re.compile(r"\{(\w+)\}")
UNKNOWN_PROCESS = "unknown process"  # {process} when the PID has no known name

Handler = Callable[[LogEntry, dict[str, str]], None]
GroupKey = tuple[str, ...]


def render(template: str, values: dict[str, object]) -> str:
    """``{name}`` replaced by values; unknown names become ``?``."""
    return _PLACEHOLDER.sub(lambda m: str(values.get(m[1], "?")), template)


def _fields(entry: LogEntry, groups: dict[str, str]) -> dict[str, object]:
    values: dict[str, object] = {"tag": entry.tag, "process": entry.process or UNKNOWN_PROCESS}
    values["pid"] = entry.pid if entry.pid is not None else "?"
    values.update(groups)
    return values


def _key(rule: Rule, values: dict[str, object]) -> GroupKey:
    return tuple(str(values.get(name, "?")) for name in rule.group_by)


def _duration_text(ns: int) -> str:
    s = ns / NS_PER_S
    if s >= 3600 and s % 3600 == 0:
        return f"{int(s // 3600)} h"
    if s >= 60 and s % 60 == 0:
        return f"{int(s // 60)} min"
    return f"{s:g} s"


@dataclass(slots=True)
class _Group:
    values: dict[str, object]
    count: int = 0
    first_ts: int | None = None
    last_ts: int | None = None
    samples: list[LogEntry] = field(default_factory=list)
    times: list[int] = field(default_factory=list)

    def add(self, entry: LogEntry, keep_time: bool = False) -> None:
        self.count += 1
        ts = entry.ts_ns
        if ts is not None:
            self.first_ts = ts if self.first_ts is None else min(self.first_ts, ts)
            self.last_ts = ts if self.last_ts is None else max(self.last_ts, ts)
            if keep_time:
                self.times.append(ts)
        if len(self.samples) < MAX_SAMPLES:
            self.samples.append(entry)


class _State:
    """Base for one rule's running state."""

    def __init__(self, rule: Rule) -> None:
        self.rule = rule
        self.events: list[tuple[int, str]] = []  # (ts, label) for the timeline

    def subscriptions(self) -> list[tuple[Matcher, Handler]]:
        raise NotImplementedError

    def findings(self, ctx: AnalysisContext) -> list[Finding]:
        """Findings from the state so far; must not change the state (live mode repeats it)."""
        raise NotImplementedError

    def timeline(self, ctx: AnalysisContext) -> list[tuple[int, str]]:
        return self.events

    def note_event(self, entry: LogEntry, values: dict[str, object]) -> None:
        if self.rule.timeline and entry.ts_ns is not None and len(self.events) < MAX_TIMELINE:
            self.events.append((entry.ts_ns, render(self.rule.title, values)))

    def make(self, values: dict[str, object], group: _Group, extra: str = "") -> Finding:
        rule = self.rule
        values = {**values, "count": group.count}
        description = render(rule.description, values) if rule.description else ""
        if extra:
            description = f"{description}\n{extra}".strip()
        process = values.get("process")
        if not isinstance(process, str) or process == UNKNOWN_PROCESS:
            names = [e.process for e in group.samples if e.process]
            process = max(set(names), key=names.count) if names else None
        signature = "|".join(_key(rule, values)) or "all"
        return Finding(
            rule_id=rule.id,
            category=rule.category,
            severity=rule.severity,
            title=render(rule.title, values),
            signature=signature,
            description=description,
            count=max(1, group.count),
            first_ts_ns=group.first_ts,
            last_ts_ns=group.last_ts,
            process=process,
            hint=render(rule.hint, values) if rule.hint else None,
            evidence=evidence(group.samples)[:MAX_EVIDENCE_RANGES],
            tags=["rule", *rule.tags],
        )


class _CountState(_State):
    """``match`` and ``threshold``: occurrences per group, optionally in a sliding window."""

    def __init__(self, rule: Rule) -> None:
        super().__init__(rule)
        self.groups: dict[GroupKey, _Group] = {}

    def subscriptions(self) -> list[tuple[Matcher, Handler]]:
        assert self.rule.match is not None
        return [(self.rule.match, self.on_entry)]

    def on_entry(self, entry: LogEntry, groups: dict[str, str]) -> None:
        values = _fields(entry, groups)
        key = _key(self.rule, values)
        group = self.groups.get(key)
        if group is None:
            group = self.groups[key] = _Group(values)
        group.add(entry, keep_time=self.rule.window_ns is not None)
        self.note_event(entry, values)

    def findings(self, ctx: AnalysisContext) -> list[Finding]:
        rule, out = self.rule, []
        for group in self.groups.values():
            extra = ""
            if rule.window_ns is not None:
                peak = _peak_in_window(group.times, rule.window_ns)
                if not rule.count.test(peak):
                    continue
                window = _duration_text(rule.window_ns)
                values = {**group.values, "peak": peak, "window": window}
                extra = f"Up to {peak} occurrences within {window} ({group.count} in total)."
            else:
                if not rule.count.test(group.count):
                    continue
                values = group.values
            out.append(self.make(values, group, extra))
        return out


class _RateState(_State):
    """``rate``: entries per fixed time window above ``max`` or ``factor`` × median."""

    def __init__(self, rule: Rule) -> None:
        super().__init__(rule)
        self.groups: dict[GroupKey, _Group] = {}
        self.buckets: dict[GroupKey, dict[int, int]] = defaultdict(lambda: defaultdict(int))
        self.bucket_samples: dict[GroupKey, dict[int, list[LogEntry]]] = defaultdict(dict)

    def subscriptions(self) -> list[tuple[Matcher, Handler]]:
        assert self.rule.match is not None
        return [(self.rule.match, self.on_entry)]

    def on_entry(self, entry: LogEntry, groups: dict[str, str]) -> None:
        if entry.ts_ns is None:
            return
        values = _fields(entry, groups)
        key = _key(self.rule, values)
        group = self.groups.get(key)
        if group is None:
            group = self.groups[key] = _Group(values)
        group.count += 1
        bucket = entry.ts_ns // self.rule.rate_window_ns
        self.buckets[key][bucket] += 1
        kept = self.bucket_samples[key].setdefault(bucket, [])
        if len(kept) < 5:
            kept.append(entry)
        self.note_event(entry, values)

    def findings(self, ctx: AnalysisContext) -> list[Finding]:
        rule, out = self.rule, []
        width = rule.rate_window_ns
        for key, group in self.groups.items():
            counts = self.buckets[key]
            if not counts:
                continue
            lo, hi = min(counts), max(counts)
            limit = rule.rate_max if rule.rate_max is not None else 0.0
            if rule.rate_factor is not None:
                median = _median_with_zeros(list(counts.values()), hi - lo + 1)
                limit = max(limit, rule.rate_factor * max(1.0, median))
            over = sorted(b for b, n in counts.items() if n > limit)
            if not over:
                continue
            peak_bucket = max(over, key=lambda b: counts[b])
            peak = counts[peak_bucket]
            hits = _Group(group.values)
            for b in over:
                for e in self.bucket_samples[key].get(b, []):
                    if len(hits.samples) < MAX_SAMPLES:
                        hits.samples.append(e)
            hits.count = sum(counts[b] for b in over)
            hits.first_ts = over[0] * width
            hits.last_ts = (over[-1] + 1) * width - 1
            window = _duration_text(width)
            values = {**group.values, "peak": peak, "window": window}
            extra = (
                f"Peak: {peak} entries in {window} (limit {limit:g}); "
                f"{len(over)} window(s) over the limit, {group.count} entries in total."
            )
            out.append(self.make(values, hits, extra))
        return out


@dataclass(slots=True)
class _Partial:
    step: int  # index of the next step to wait for
    ts: int | None  # time of the last matched step
    boot: int | None
    values: dict[str, object]
    entries: list[LogEntry]


class _SequenceState(_State):
    """``sequence``: steps in order, each within its time limit of the previous one."""

    def __init__(self, rule: Rule) -> None:
        super().__init__(rule)
        self.pending: list[_Partial] = []
        self.done: dict[GroupKey, _Group] = {}

    def subscriptions(self) -> list[tuple[Matcher, Handler]]:
        return [(step.matcher, self._step_handler(i)) for i, step in enumerate(self.rule.steps)]

    def _step_handler(self, index: int) -> Handler:
        def handle(entry: LogEntry, groups: dict[str, str]) -> None:
            self.on_step(index, entry, groups)

        return handle

    def _expired(self, p: _Partial, ts: int | None, boot: int | None) -> bool:
        within = self.rule.steps[p.step].within_ns
        if boot is not None and p.boot is not None and boot != p.boot:
            return True  # the device restarted in between
        return within is not None and ts is not None and p.ts is not None and ts - p.ts > within

    def _consistent(self, p: _Partial, values: dict[str, object], groups: dict[str, str]) -> bool:
        return all(p.values.get(k) == v for k, v in groups.items() if k in p.values)

    def on_step(self, index: int, entry: LogEntry, groups: dict[str, str]) -> None:
        steps = self.rule.steps
        values = _fields(entry, groups)
        still: list[_Partial] = []
        for p in self.pending:
            if self._expired(p, entry.ts_ns, entry.boot_id):
                if steps[p.step].absent:
                    self._complete(p)  # the expected step did not come in time
                continue
            if p.step == index and self._consistent(p, values, groups):
                if steps[index].absent:
                    continue  # it came in time: no problem
                p.step += 1
                p.ts, p.boot = entry.ts_ns, entry.boot_id
                p.values.update(groups)
                p.entries.append(entry)
                if p.step == len(steps):
                    self._complete(p)
                    continue
            still.append(p)
        self.pending = still
        if index == 0:
            waiting = any(p.step == 1 and self._consistent(p, values, groups) for p in still)
            if not waiting:  # repeated first steps while one is open count once
                self.pending.append(_Partial(1, entry.ts_ns, entry.boot_id, values, [entry]))
                if len(self.pending) > MAX_PENDING:
                    del self.pending[0]

    def _complete(self, p: _Partial) -> None:
        key = _key(self.rule, p.values)
        group = self.done.get(key)
        if group is None:
            group = self.done[key] = _Group(dict(p.values))
        for e in p.entries:
            group.add(e)
        group.count += 1 - len(p.entries)  # one occurrence per completed sequence
        self.note_event(p.entries[0], p.values)

    def findings(self, ctx: AnalysisContext) -> list[Finding]:
        steps = self.rule.steps
        done = {k: _copy(g) for k, g in self.done.items()}
        for p in self._overdue(ctx):
            key = _key(self.rule, p.values)
            group = done.setdefault(key, _Group(dict(p.values)))
            for e in p.entries:
                group.add(e)
            group.count += 1 - len(p.entries)
        out = []
        for group in done.values():
            if group.count < 1:
                continue
            last = steps[-1]
            extra = ""
            if last.absent and last.within_ns is not None:
                extra = (
                    f"Seen {group.count} time(s): the last step did not follow within "
                    f"{_duration_text(last.within_ns)}."
                )
            out.append(self.make(group.values, group, extra))
        return out

    def _overdue(self, ctx: AnalysisContext) -> list[_Partial]:
        """Open sequences whose missing last step is overdue at the end of the log."""
        end, steps = ctx.session.end_ts_ns, self.rule.steps
        last_boot = max((b.boot_id for b in ctx.session.boots), default=None)
        return [
            p for p in self.pending if steps[p.step].absent and self._expired(p, end, last_boot)
        ]

    def timeline(self, ctx: AnalysisContext) -> list[tuple[int, str]]:
        extra = [
            (ts, render(self.rule.title, p.values))
            for p in self._overdue(ctx)
            if (ts := p.entries[0].ts_ns) is not None
        ]
        return [*self.events, *extra][:MAX_TIMELINE]


class _AbsenceState(_State):
    """``absence``: an expected entry never appeared (in the log or in a boot)."""

    def __init__(self, rule: Rule) -> None:
        super().__init__(rule)
        self.seen: set[int | None] = set()  # boots (or None for the whole log) with 'expect'
        self.when: dict[int | None, LogEntry] = {}  # first 'when' entry per scope

    def _scope(self, entry: LogEntry) -> int | None:
        return entry.boot_id if self.rule.scope == "boot" else None

    def subscriptions(self) -> list[tuple[Matcher, Handler]]:
        assert self.rule.expect is not None
        subs: list[tuple[Matcher, Handler]] = [(self.rule.expect, self.on_expect)]
        if self.rule.when is not None:
            subs.append((self.rule.when, self.on_when))
        return subs

    def on_expect(self, entry: LogEntry, groups: dict[str, str]) -> None:
        self.seen.add(self._scope(entry))

    def on_when(self, entry: LogEntry, groups: dict[str, str]) -> None:
        self.when.setdefault(self._scope(entry), entry)

    def findings(self, ctx: AnalysisContext) -> list[Finding]:
        rule, s = self.rule, ctx.session
        scopes: list[tuple[int | None, int | None, int | None, bool]] = []  # id, start, end, full
        if rule.scope == "boot":
            scopes = [(b.boot_id, b.start_ts_ns, b.end_ts_ns, b.started_in_log) for b in s.boots]
        else:
            scopes = [(None, s.start_ts_ns, s.end_ts_ns, True)]
        out = []
        for scope_id, start, end, full in scopes:
            if scope_id in self.seen or end is None:
                continue
            trigger = self.when.get(scope_id)
            if rule.when is not None:
                if trigger is None or trigger.ts_ns is None:
                    continue
                start = trigger.ts_ns
            elif not full:
                continue  # the log starts in the middle of this boot
            if start is None or end - start < rule.after_ns:
                continue
            group = _Group({"boot": scope_id if scope_id is not None else "-"})
            if trigger is not None:
                group.add(trigger)
            else:
                group.count = 1
                group.first_ts = group.last_ts = start
            waited = _duration_text(end - start)
            where = f"boot #{scope_id}" if scope_id is not None else "the log"
            extra = f"Not seen in {where} ({waited} of log after the start point)."
            out.append(self.make(group.values, group, extra))
        return out


def _copy(g: _Group) -> _Group:
    return _Group(dict(g.values), g.count, g.first_ts, g.last_ts, list(g.samples), list(g.times))


def _median_with_zeros(counts: list[int], slots: int) -> float:
    """Median over ``slots`` windows of which only ``counts`` are non-empty.

    Never builds the full series: a log with a clock jump (RTC unset → 1970) can span
    millions of windows.
    """
    zeros = max(0, slots - len(counts))
    ordered = sorted(counts)

    def at(i: int) -> int:  # i-th value of zeros followed by the sorted counts
        return 0 if i < zeros else ordered[i - zeros]

    n = zeros + len(ordered)
    if n == 0:
        return 0.0
    mid = n // 2
    return float(at(mid)) if n % 2 else (at(mid - 1) + at(mid)) / 2


def _peak_in_window(times: list[int], window: int) -> int:
    ordered = sorted(times)
    best = lo = 0
    for hi, t in enumerate(ordered):
        while t - ordered[lo] > window:
            lo += 1
        best = max(best, hi - lo + 1)
    return best


_STATES: dict[str, type[_State]] = {
    "match": _CountState,
    "threshold": _CountState,
    "rate": _RateState,
    "sequence": _SequenceState,
    "absence": _AbsenceState,
}


class RuleAnalyzer(BaseAnalyzer):
    """All YAML rules of a run, fed in one pass."""

    id = "rules"

    def __init__(self, rules: list[Rule]) -> None:
        self.rules = [r for r in rules if r.enabled]
        self._states = [_STATES[r.type](r) for r in self.rules]
        self._exact: dict[str, list[tuple[Matcher, Handler]]] = defaultdict(list)
        self._other: list[tuple[Matcher, Handler]] = []  # tag globs and tag-less matchers
        for state in self._states:
            for matcher, handler in state.subscriptions():
                if matcher.tags and not matcher.tag_globs:
                    for tag in matcher.tags:
                        self._exact[tag].append((matcher, handler))
                else:
                    self._other.append((matcher, handler))
        self._route: dict[str, list[tuple[Matcher, Handler]]] = {}
        self.tag_filter = None if self._other else frozenset(self._exact)

    def _routes(self, tag: str) -> list[tuple[Matcher, Handler]]:
        route = self._route.get(tag)
        if route is None:
            route = list(self._exact.get(tag, ()))
            route.extend(mh for mh in self._other if mh[0].tag_matches(tag))
            self._route[tag] = route
        return route

    def feed(self, entry: LogEntry) -> None:
        for matcher, handler in self._routes(entry.tag):
            groups = matcher.match(entry)
            if groups is not None:
                handler(entry, groups)

    def finalize(self, ctx: AnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for state in self._states:
            rule = state.rule
            produced = state.findings(ctx)
            finding_id = produced[0].id if len(produced) == 1 and rule.finding else None
            if rule.timeline:
                for ts, label in state.timeline(ctx):
                    ctx.emit_event(TimelineEvent(ts, rule.timeline, rule.id, label, finding_id))
            if rule.finding:
                findings.extend(produced)
        return findings
