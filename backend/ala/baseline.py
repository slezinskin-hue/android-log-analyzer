"""Known problems (a baseline): findings that are accepted for now and must not fail CI.

A baseline is a YAML file with a ``known`` list. Each entry matches findings by their exact
``id`` (rule + signature, as in the JSON report) or by ``rule`` (wildcards allowed),
optionally narrowed by ``title`` and ``process`` wildcards. Entries carry a ``reason`` and
may expire with ``until: YYYY-MM-DD``, after which they no longer apply. Matched findings are
not removed: they are marked ``known`` so reports still show them.

    known:
      - id: "crash.java:com.example.media|java.io.FileNotFoundException|…"
        reason: "BUG-123, fixed in build 42"
        until: 2027-01-31
      - rule: "bt.profile_disconnects"
        reason: "phone model X drops HFP; tracked in BUG-77"
      - rule: "selinux.*"
        title: "*vendor_file*"
        reason: "vendor policy update pending"
"""

from __future__ import annotations

import datetime as dt
import threading
from collections.abc import Iterable
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any, Protocol

import yaml

_KEYS = {"id", "rule", "title", "process", "reason", "until"}


class BaselineError(ValueError):
    """A baseline file that cannot be used; the message names the file and entry."""


class FindingLike(Protocol):
    @property
    def id(self) -> str: ...

    @property
    def rule_id(self) -> str: ...

    @property
    def title(self) -> str: ...

    @property
    def process(self) -> str | None: ...


@dataclass(frozen=True, slots=True)
class KnownEntry:
    reason: str
    id: str | None = None
    rule: str | None = None
    title: str | None = None
    process: str | None = None
    until: dt.date | None = None

    def expired(self, today: dt.date) -> bool:
        return self.until is not None and today > self.until

    def matches(self, fid: str, rule_id: str, title: str, process: str | None) -> bool:
        if self.id is not None and self.id != fid:
            return False
        if self.rule is not None and not fnmatchcase(rule_id, self.rule):
            return False
        if self.title is not None and not fnmatchcase(title, self.title):
            return False
        return self.process is None or (process is not None and fnmatchcase(process, self.process))

    def to_yaml(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for key in ("id", "rule", "title", "process"):
            value = getattr(self, key)
            if value is not None:
                out[key] = value
        out["reason"] = self.reason
        if self.until is not None:
            out["until"] = self.until
        return out


@dataclass
class Baseline:
    entries: list[KnownEntry] = field(default_factory=list)
    path: Path | None = None
    today: dt.date = field(default_factory=dt.date.today)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    # -- loading and saving ----------------------------------------------------------------

    @classmethod
    def load(cls, path: Path, *, missing_ok: bool = False) -> Baseline:
        if not path.exists():
            if missing_ok:
                return cls(path=path)
            raise BaselineError(f"{path}: baseline file not found")
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeDecodeError) as exc:
            raise BaselineError(f"{path}: cannot read: {exc}") from None
        except yaml.YAMLError as exc:
            raise BaselineError(f"{path}: invalid YAML: {exc}") from None
        if data is None:
            return cls(path=path)
        if not isinstance(data, dict) or not isinstance(data.get("known", []), list):
            raise BaselineError(f"{path}: expected 'known:' with a list of entries")
        entries = [
            _entry(item, f"{path}: known[{i}]") for i, item in enumerate(data.get("known") or [])
        ]
        return cls(entries=entries, path=path)

    def save(self, path: Path | None = None) -> Path:
        target = path or self.path
        if target is None:
            raise BaselineError("no file to save the baseline to")
        header = (
            "# Known problems: findings listed here are marked 'known' and do not fail CI\n"
            "# (--fail-on, JUnit, compare --fail-on-new).\n"
            "# Format: docs/USER_GUIDE.md#znane-problemy\n"
        )
        body = yaml.safe_dump(
            {"known": [e.to_yaml() for e in self.entries]},
            allow_unicode=True,
            sort_keys=False,
            width=100,
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(header + body, encoding="utf-8")
        self.path = target
        return target

    # -- matching --------------------------------------------------------------------------

    @property
    def active(self) -> list[KnownEntry]:
        return [e for e in self.entries if not e.expired(self.today)]

    @property
    def expired(self) -> list[KnownEntry]:
        return [e for e in self.entries if e.expired(self.today)]

    def match(self, finding: FindingLike) -> KnownEntry | None:
        return self.match_values(finding.id, finding.rule_id, finding.title, finding.process)

    def match_values(
        self, fid: str, rule_id: str, title: str, process: str | None
    ) -> KnownEntry | None:
        for entry in self.active:
            if entry.matches(fid, rule_id, title, process):
                return entry
        return None

    def mark(self, findings: Iterable[dict[str, Any]]) -> int:
        """Set ``known`` (the reason) on report finding dicts; returns how many matched."""
        n = 0
        for f in findings:
            entry = self.match_values(f["id"], f["rule_id"], f["title"], f.get("process"))
            f["known"] = entry.reason if entry is not None else None
            n += entry is not None
        return n

    # -- editing (UI) ----------------------------------------------------------------------

    def add(self, fid: str, reason: str, until: dt.date | None = None) -> KnownEntry:
        if not reason.strip():
            raise BaselineError("a known problem needs a reason")
        with self._lock:
            self.entries = [e for e in self.entries if e.id != fid or e.rule is not None]
            entry = KnownEntry(reason=reason.strip(), id=fid, until=until)
            self.entries.append(entry)
            self.save()
        return entry

    def remove(self, fid: str) -> bool:
        """Remove exact-id entries for ``fid``; rule entries can only be edited in the file."""
        with self._lock:
            kept = [e for e in self.entries if not (e.id == fid and e.rule is None)]
            changed = len(kept) != len(self.entries)
            if changed:
                self.entries = kept
                self.save()
        return changed

    @classmethod
    def from_findings(
        cls, findings: Iterable[FindingLike], reason: str, until: dt.date | None = None
    ) -> Baseline:
        return cls(entries=[KnownEntry(reason=reason, id=f.id, until=until) for f in findings])


def _entry(item: Any, where: str) -> KnownEntry:
    if not isinstance(item, dict):
        raise BaselineError(f"{where}: must be a mapping")
    unknown = set(item) - _KEYS
    if unknown:
        raise BaselineError(f"{where}: unknown key(s): {', '.join(sorted(unknown))}")
    if "id" not in item and "rule" not in item:
        raise BaselineError(f"{where}: needs 'id' or 'rule'")
    reason = item.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        raise BaselineError(f"{where}: needs a 'reason'")
    for key in ("id", "rule", "title", "process"):
        if key in item and not isinstance(item[key], str):
            raise BaselineError(f"{where}: '{key}' must be text")
    until = item.get("until")
    if until is not None:
        if isinstance(until, str):
            try:
                until = dt.date.fromisoformat(until)
            except ValueError:
                raise BaselineError(f"{where}: 'until' must be a date like 2027-01-31") from None
        elif not isinstance(until, dt.date):
            raise BaselineError(f"{where}: 'until' must be a date like 2027-01-31")
    return KnownEntry(
        reason=reason.strip(),
        id=item.get("id"),
        rule=item.get("rule"),
        title=item.get("title"),
        process=item.get("process"),
        until=until,
    )
