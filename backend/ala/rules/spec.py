"""Rule definitions read from YAML: parsing and validation.

A rule file holds a list of rules (or a mapping with a ``rules`` list). Every rule has an
``id``, a ``type`` (``match``, ``threshold``, ``sequence``, ``absence`` or ``rate``), a
category, a severity and a title; the remaining keys depend on the type. Unknown keys are
errors, so typos do not silently disable a rule. See ``docs/RULES.md`` for the format.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

import yaml

from ala.model import Category, Level, LogEntry, Severity

RULE_TYPES = ("match", "threshold", "sequence", "absence", "rate")
BUILTIN_DIR = Path(__file__).parent / "builtin"
ENV_RULES = "ALA_RULES"
BUILTIN_SOURCE = "builtin"

# Fields of an entry usable in group_by and templates next to the message's named groups.
ENTRY_FIELDS = ("tag", "process", "pid")

_ID = re.compile(r"^[a-z0-9_]+(?:\.[a-z0-9_]+)*$")
_DURATION = re.compile(r"^(\d+(?:\.\d+)?)\s*(ms|s|m|min|h)?$")
_COMPARISON = re.compile(r"^(>=|<=|==|!=|>|<|=)?\s*(-?\d+(?:\.\d+)?)$")
_LEVEL = re.compile(r"^(>=|<=|>|<|=)?\s*([VDIWEFA])$", re.I)
_UNIT_NS = {"ms": 1_000_000, "s": 1_000_000_000, "m": 60_000_000_000, "min": 60_000_000_000}
_UNIT_NS["h"] = 3_600_000_000_000

_COMMON_KEYS = {
    "id", "type", "category", "severity", "title", "description", "hint", "tags", "enabled",
    "timeline", "finding",
}  # fmt: skip
_TYPE_KEYS = {
    "match": {"match", "group_by", "count"},
    "threshold": {"match", "group_by", "count", "window"},
    "rate": {"match", "group_by", "rate"},
    "sequence": {"steps", "group_by"},
    "absence": {"expect", "when", "scope", "after"},
}
_MATCH_KEYS = {"tag", "level", "message", "process", "where"}
_STEP_KEYS = _MATCH_KEYS | {"within", "expect"}


class RuleError(ValueError):
    """A rule file that cannot be loaded; the message names the file and the rule."""


@dataclass(frozen=True, slots=True)
class Comparison:
    """``>= 3``, ``< 10`` … applied to a number."""

    op: str
    value: float

    def test(self, x: float) -> bool:
        op, v = self.op, self.value
        if op == ">=":
            return x >= v
        if op == ">":
            return x > v
        if op == "<=":
            return x <= v
        if op == "<":
            return x < v
        if op == "!=":
            return x != v
        return x == v

    def __str__(self) -> str:
        num = int(self.value) if self.value.is_integer() else self.value
        return f"{self.op} {num}"


@dataclass(slots=True)
class Matcher:
    """Conditions one log entry must meet. Tags are matched before ``match`` is called."""

    tags: frozenset[str] = frozenset()  # exact tags
    tag_globs: tuple[str, ...] = ()  # tags with * ? [ ]
    level: Comparison | None = None
    message: re.Pattern[str] | None = None
    process: tuple[str, ...] = ()  # globs
    where: dict[str, Comparison] = field(default_factory=dict)

    @property
    def any_tag(self) -> bool:
        return not self.tags and not self.tag_globs

    def tag_matches(self, tag: str) -> bool:
        if self.any_tag or tag in self.tags:
            return True
        return any(fnmatchcase(tag, g) for g in self.tag_globs)

    def match(self, entry: LogEntry) -> dict[str, str] | None:
        """Named groups of the message (empty dict when there are none), or ``None``."""
        if self.level is not None and not self.level.test(entry.level):
            return None
        if self.process:
            name = entry.process
            if not name or not any(fnmatchcase(name, p) for p in self.process):
                return None
        groups: dict[str, str] = {}
        if self.message is not None:
            m = self.message.search(entry.message)
            if m is None:
                return None
            groups = {k: v for k, v in m.groupdict().items() if v is not None}
        for name, cond in self.where.items():
            raw = groups.get(name)
            try:
                number = float(raw) if raw is not None else None
            except ValueError:
                number = None
            if number is None or not cond.test(number):
                return None
        return groups


@dataclass(slots=True)
class Step:
    matcher: Matcher
    within_ns: int | None = None  # since the previous step
    absent: bool = False  # the step must NOT happen within ``within``


@dataclass(slots=True)
class Rule:
    id: str
    type: str
    category: Category
    severity: Severity
    title: str
    source: str = BUILTIN_SOURCE
    description: str = ""
    hint: str | None = None
    tags: tuple[str, ...] = ()
    enabled: bool = True
    timeline: str | None = None  # lane for one timeline event per occurrence
    finding: bool = True  # False: only timeline events, no finding
    match: Matcher | None = None
    group_by: tuple[str, ...] = ()
    count: Comparison = field(default_factory=lambda: Comparison(">=", 1))
    window_ns: int | None = None
    rate_window_ns: int = 0
    rate_max: float | None = None
    rate_factor: float | None = None
    steps: tuple[Step, ...] = ()
    expect: Matcher | None = None
    when: Matcher | None = None
    scope: str = "log"
    after_ns: int = 0

    def matchers(self) -> Iterator[Matcher]:
        if self.match is not None:
            yield self.match
        for step in self.steps:
            yield step.matcher
        if self.expect is not None:
            yield self.expect
        if self.when is not None:
            yield self.when


# -- loading ----------------------------------------------------------------------------------


def rule_files(paths: Iterable[Path]) -> list[Path]:
    """YAML files named by ``paths``; directories are searched recursively, in name order."""
    files: list[Path] = []
    for p in paths:
        if p.is_dir():
            files.extend(sorted(f for f in p.rglob("*") if f.suffix in (".yaml", ".yml")))
        elif p.is_file():
            files.append(p)
        else:
            raise RuleError(f"{p}: rule file or folder not found")
    return files


def env_rule_paths() -> list[Path]:
    """Paths from ``ALA_RULES`` (separated like ``PATH``: ``;`` on Windows, ``:`` elsewhere)."""
    raw = os.environ.get(ENV_RULES, "")
    return [Path(p) for p in raw.split(os.pathsep) if p.strip()]


def load_rules(paths: Iterable[Path] = (), *, builtin: bool = True, env: bool = True) -> list[Rule]:
    """Built-in rules, then ``ALA_RULES``, then ``paths``; later files override by id.

    A rule given as just ``{id: x, enabled: false}`` switches off rule ``x``.
    """
    by_id: dict[str, Rule] = {}
    sources: list[tuple[Path, str | None]] = []
    if builtin:
        sources.extend((f, BUILTIN_SOURCE) for f in rule_files([BUILTIN_DIR]))
    extra = [*(env_rule_paths() if env else []), *paths]
    sources.extend((f, None) for f in rule_files(extra))
    for path, label in sources:
        for item in _read_file(path):
            rule_id = item.get("id")
            if set(item) == {"id", "enabled"} and item["enabled"] is False:
                by_id.pop(str(rule_id), None)
                continue
            rule = parse_rule(item, label or str(path))
            by_id.pop(rule.id, None)  # keep the order of the latest definition
            by_id[rule.id] = rule
    return [r for r in by_id.values() if r.enabled]


def load_rule_file(path: Path) -> list[Rule]:
    """Rules of one file, validated, without built-ins (used by ``ala rules test``)."""
    return [parse_rule(item, str(path)) for item in _read_file(path)]


def _read_file(path: Path) -> list[dict[str, Any]]:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError) as exc:
        raise RuleError(f"{path}: cannot read: {exc}") from None
    except yaml.YAMLError as exc:
        raise RuleError(f"{path}: invalid YAML: {exc}") from None
    if data is None:
        return []
    if isinstance(data, dict) and set(data) == {"rules"}:
        data = data["rules"]
    if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
        raise RuleError(f"{path}: expected a list of rules (or 'rules:' with a list)")
    seen: set[str] = set()
    for item in data:
        rid = str(item.get("id"))
        if rid in seen:
            raise RuleError(f"{path}: rule {rid}: defined twice in this file")
        seen.add(rid)
    return data


# -- parsing ----------------------------------------------------------------------------------


def parse_rule(data: dict[str, Any], source: str = BUILTIN_SOURCE) -> Rule:
    rid = data.get("id")
    where = f"{source}: rule {rid}" if rid else f"{source}: rule without id"
    try:
        return _parse_rule(data, source)
    except RuleError as exc:
        raise RuleError(f"{where}: {exc}") from None


def _parse_rule(d: dict[str, Any], source: str) -> Rule:
    rid = d.get("id")
    if not isinstance(rid, str) or not _ID.match(rid):
        raise RuleError("'id' must be lowercase words separated by dots, e.g. bt.hfp.timeout")
    rtype = d.get("type", "match")
    if rtype not in RULE_TYPES:
        raise RuleError(f"unknown type {rtype!r} (use {', '.join(RULE_TYPES)})")
    unknown = set(d) - _COMMON_KEYS - _TYPE_KEYS[rtype]
    if unknown:
        raise RuleError(f"unknown key(s) for a {rtype} rule: {', '.join(sorted(unknown))}")
    for key in ("category", "severity", "title"):
        if key not in d:
            raise RuleError(f"missing '{key}'")
    try:
        category = Category(str(d["category"]).lower())
    except ValueError:
        names = ", ".join(c.value for c in Category)
        raise RuleError(f"unknown category {d['category']!r} (use one of: {names})") from None
    try:
        severity = Severity.parse(str(d["severity"]))
    except ValueError as exc:
        raise RuleError(str(exc)) from None
    tags = d.get("tags", [])
    if not isinstance(tags, list):
        raise RuleError("'tags' must be a list")
    timeline = d.get("timeline")
    if timeline is not None and not (isinstance(timeline, str) and _ID.match(timeline)):
        raise RuleError("'timeline' must be a lane name such as power or bluetooth")
    rule = Rule(
        id=rid,
        type=rtype,
        category=category,
        severity=severity,
        title=_text(d, "title"),
        source=source,
        description=_text(d, "description", ""),
        hint=_text(d, "hint", "") or None,
        tags=tuple(str(t) for t in tags),
        enabled=_bool(d, "enabled", True),
        timeline=timeline,
        finding=_bool(d, "finding", True),
    )
    if not rule.finding and not rule.timeline:
        raise RuleError("'finding: false' needs 'timeline', otherwise the rule shows nothing")

    if rtype in ("match", "threshold", "rate"):
        rule.match = _matcher(d.get("match"), "match")
        rule.group_by = _group_by(d, [rule.match])
        if "count" in d:
            rule.count = _comparison(d["count"], "count")
    if rtype == "threshold":
        if "window" not in d:
            raise RuleError("a threshold rule needs 'window' (e.g. 60s)")
        rule.window_ns = _duration(d["window"], "window")
        if "count" not in d:
            raise RuleError("a threshold rule needs 'count' (e.g. '>=5')")
    elif rtype == "rate":
        _parse_rate(rule, d.get("rate"))
    elif rtype == "sequence":
        _parse_steps(rule, d.get("steps"))
        rule.group_by = _group_by(d, [s.matcher for s in rule.steps])
    elif rtype == "absence":
        rule.expect = _matcher(d.get("expect"), "expect")
        rule.when = _matcher(d["when"], "when") if "when" in d else None
        rule.scope = str(d.get("scope", "log"))
        if rule.scope not in ("log", "boot"):
            raise RuleError("'scope' must be log or boot")
        if "after" not in d:
            raise RuleError("an absence rule needs 'after' (how long to wait, e.g. 120s)")
        rule.after_ns = _duration(d["after"], "after")
    return rule


def _parse_rate(rule: Rule, spec: Any) -> None:
    if not isinstance(spec, dict) or "window" not in spec:
        raise RuleError("a rate rule needs 'rate: {window: 10s, max: 100}' (or 'factor')")
    unknown = set(spec) - {"window", "max", "factor"}
    if unknown:
        raise RuleError(f"unknown key(s) in 'rate': {', '.join(sorted(unknown))}")
    rule.rate_window_ns = _duration(spec["window"], "rate.window")
    if "max" not in spec and "factor" not in spec:
        raise RuleError("'rate' needs 'max' (entries per window) and/or 'factor'")
    for key in ("max", "factor"):
        if key in spec:
            value = spec[key]
            if isinstance(value, bool) or not isinstance(value, int | float) or value <= 0:
                raise RuleError(f"'rate.{key}' must be a positive number")
            setattr(rule, f"rate_{key}", float(value))


def _parse_steps(rule: Rule, raw: Any) -> None:
    if not isinstance(raw, list) or len(raw) < 2:
        raise RuleError("a sequence rule needs 'steps' with at least two steps")
    steps: list[Step] = []
    for i, spec in enumerate(raw):
        name = f"steps[{i}]"
        if not isinstance(spec, dict):
            raise RuleError(f"{name} must be a mapping")
        unknown = set(spec) - _STEP_KEYS
        if unknown:
            raise RuleError(f"unknown key(s) in {name}: {', '.join(sorted(unknown))}")
        expect = spec.get("expect", "present")
        if expect not in ("present", "absent"):
            raise RuleError(f"{name}.expect must be present or absent")
        within = _duration(spec["within"], f"{name}.within") if "within" in spec else None
        if i == 0 and (within is not None or expect == "absent"):
            raise RuleError("the first step cannot have 'within' or 'expect: absent'")
        if expect == "absent" and (within is None or i != len(raw) - 1):
            raise RuleError("only the last step can be 'expect: absent', and it needs 'within'")
        matcher = _matcher({k: v for k, v in spec.items() if k in _MATCH_KEYS}, name)
        steps.append(Step(matcher, within, expect == "absent"))
    rule.steps = tuple(steps)


def _matcher(spec: Any, name: str) -> Matcher:
    if not isinstance(spec, dict) or not spec:
        raise RuleError(f"'{name}' must be a mapping with tag, level, message, process, where")
    unknown = set(spec) - _MATCH_KEYS
    if unknown:
        raise RuleError(f"unknown key(s) in '{name}': {', '.join(sorted(unknown))}")
    m = Matcher()
    tags = _str_list(spec.get("tag"), f"{name}.tag")
    m.tags = frozenset(t for t in tags if not _is_glob(t))
    m.tag_globs = tuple(t for t in tags if _is_glob(t))
    if "level" in spec:
        lm = _LEVEL.match(str(spec["level"]).strip())
        if not lm:
            raise RuleError(f"'{name}.level' must look like '>=W' or 'E'")
        m.level = Comparison(lm[1] or "=", float(Level.from_char(lm[2])))
    if "message" in spec:
        try:
            m.message = re.compile(str(spec["message"]))
        except re.error as exc:
            raise RuleError(f"'{name}.message' is not a valid regular expression: {exc}") from None
    m.process = tuple(_str_list(spec.get("process"), f"{name}.process"))
    where = spec.get("where", {})
    if not isinstance(where, dict):
        raise RuleError(f"'{name}.where' must map named groups to conditions like '>=30'")
    groups = set(m.message.groupindex) if m.message else set()
    for group, cond in where.items():
        if group not in groups:
            raise RuleError(f"'{name}.where' uses {group!r}, which is not a named group")
        m.where[str(group)] = _comparison(cond, f"{name}.where.{group}")
    return m


def _group_by(d: dict[str, Any], matchers: list[Matcher]) -> tuple[str, ...]:
    names = _str_list(d.get("group_by"), "group_by")
    known = set(ENTRY_FIELDS)
    for m in matchers:
        if m.message is not None:
            known |= set(m.message.groupindex)
    for n in names:
        if n not in known:
            raise RuleError(
                f"group_by uses {n!r}: neither a named group of 'message' nor tag, process or pid"
            )
    return tuple(names)


def _comparison(value: Any, name: str) -> Comparison:
    if isinstance(value, bool):
        raise RuleError(f"'{name}' must be a number or a condition like '>=5'")
    m = _COMPARISON.match(str(value).strip())
    if not m:
        raise RuleError(f"'{name}' must be a number or a condition like '>=5'")
    op = {"=": "==", None: ">="}.get(m[1], m[1])
    return Comparison(op, float(m[2]))


def _duration(value: Any, name: str) -> int:
    if isinstance(value, bool):
        raise RuleError(f"'{name}' must be a duration such as 500ms, 30s, 5m or 1h")
    m = _DURATION.match(str(value).strip())
    if not m or float(m[1]) <= 0:
        raise RuleError(f"'{name}' must be a duration such as 500ms, 30s, 5m or 1h")
    return int(float(m[1]) * _UNIT_NS[m[2] or "s"])


def _str_list(value: Any, name: str) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list) and all(isinstance(v, str | int) for v in value):
        return [str(v) for v in value]
    raise RuleError(f"'{name}' must be a string or a list of strings")


def _text(d: dict[str, Any], key: str, default: str | None = None) -> str:
    value = d.get(key, default)
    if not isinstance(value, str) or (default is None and not value.strip()):
        raise RuleError(f"'{key}' must be text")
    return value.strip()


def _bool(d: dict[str, Any], key: str, default: bool) -> bool:
    value = d.get(key, default)
    if not isinstance(value, bool):
        raise RuleError(f"'{key}' must be true or false")
    return value


def _is_glob(text: str) -> bool:
    return any(c in text for c in "*?[")
