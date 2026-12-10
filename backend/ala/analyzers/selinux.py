"""SELinux denials (``avc: denied``) grouped by source, target and class, with policy hints.

Denials show up in dmesg (``type=1400 audit(...)``), in logcat under ``auditd``, ``SELinux``
or the denied process's own tag. A bugreport carries the same denial in several places, so
copies with the same audit serial number are counted once.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ala.analyzers.base import AnalysisContext, BaseAnalyzer
from ala.analyzers.common import MAX_EVIDENCE_RANGES, evidence
from ala.model import Category, Finding, LogEntry, Severity

_AVC = re.compile(
    r"avc:\s+denied\s+\{\s*(?P<perms>[^}]*?)\s*\}"
    r".*?\bscontext=(?P<scontext>\S+)"
    r".*?\btcontext=(?P<tcontext>\S+)"
    r".*?\btclass=(?P<tclass>\S+)"
)
_PERMISSIVE = re.compile(r"\bpermissive=(?P<p>[01])")
_SERIAL = re.compile(r"audit\(\s*[\d.]+:(?P<serial>\d+)\)")
_DETAIL = re.compile(r'\b(?P<key>comm|name|path|interface|service)="?(?P<value>[^"\s]+)"?')
MAX_SAMPLES = 40
MAX_EXAMPLES = 5

HINT = (
    "SELinux blocked this access{mode}. If the access is legitimate, the policy needs a rule "
    "like the one below (audit2allow style; prefer a narrower target type or an existing "
    "macro, and check neverallow rules). If it is not expected, fix the code that tries it.\n"
    "{rule}"
)


def selinux_type(context: str) -> str:
    """``u:r:hal_audio_default:s0`` → ``hal_audio_default``."""
    parts = context.split(":")
    return parts[2] if len(parts) >= 3 else context


@dataclass(slots=True)
class _Denial:
    source: str
    target: str
    tclass: str
    perms: set[str] = field(default_factory=set)
    count: int = 0
    enforcing: bool = False
    first_ts: int | None = None
    last_ts: int | None = None
    samples: list[LogEntry] = field(default_factory=list)
    examples: dict[str, list[str]] = field(default_factory=dict)

    def policy(self) -> str:
        perms = sorted(self.perms)
        joined = perms[0] if len(perms) == 1 else "{ " + " ".join(perms) + " }"
        return f"allow {self.source} {self.target}:{self.tclass} {joined};"


class SelinuxAnalyzer(BaseAnalyzer):
    id = "selinux"
    tag_filter = None  # denials are logged under many tags

    def __init__(self) -> None:
        self._groups: dict[tuple[str, str, str], _Denial] = {}
        self._seen: set[tuple[str, ...]] = set()

    def feed(self, entry: LogEntry) -> None:
        msg = entry.message
        if "avc:" not in msg:
            return
        m = _AVC.search(msg)
        if m is None:
            return
        key = (selinux_type(m["scontext"]), selinux_type(m["tcontext"]), m["tclass"])
        serial = _SERIAL.search(msg)
        if serial is not None:  # the same denial copied to dmesg, auditd and the app's tag
            dedup = (serial["serial"], *key, m["perms"])
            if dedup in self._seen:
                return
            self._seen.add(dedup)
        d = self._groups.get(key)
        if d is None:
            d = self._groups[key] = _Denial(*key)
        d.perms.update(m["perms"].split())
        d.count += 1
        permissive = _PERMISSIVE.search(msg)
        if permissive is None or permissive["p"] == "0":
            d.enforcing = True
        ts = entry.ts_ns
        if ts is not None:
            d.first_ts = ts if d.first_ts is None else min(d.first_ts, ts)
            d.last_ts = ts if d.last_ts is None else max(d.last_ts, ts)
        if len(d.samples) < MAX_SAMPLES:
            d.samples.append(entry)
        for dm in _DETAIL.finditer(msg[m.end("perms") :]):
            values = d.examples.setdefault(dm["key"], [])
            if dm["value"] not in values and len(values) < MAX_EXAMPLES:
                values.append(dm["value"])

    def finalize(self, ctx: AnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for d in sorted(self._groups.values(), key=lambda x: -x.count):
            perms = " ".join(sorted(d.perms))
            details = "; ".join(f"{k}: {', '.join(v)}" for k, v in sorted(d.examples.items()))
            mode = "enforcing (access was blocked)" if d.enforcing else "permissive (only logged)"
            findings.append(
                Finding(
                    rule_id="selinux.denial",
                    category=Category.SELINUX,
                    severity=Severity.MEDIUM if d.enforcing else Severity.LOW,
                    title=f"SELinux denied {{{perms}}} for {d.source} on {d.target}:{d.tclass}",
                    signature=f"{d.source}|{d.target}|{d.tclass}",
                    description=f"Mode: {mode}." + (f"\nSeen with {details}." if details else ""),
                    count=d.count,
                    first_ts_ns=d.first_ts,
                    last_ts_ns=d.last_ts,
                    hint=HINT.format(
                        mode="" if d.enforcing else " in permissive mode (nothing was blocked)",
                        rule=d.policy(),
                    ),
                    evidence=evidence(d.samples)[:MAX_EVIDENCE_RANGES],
                    tags=["selinux"],
                )
            )
        if len(self._groups) > 1:
            rules = "\n".join(d.policy() for d in sorted(self._groups.values(), key=_order))
            findings.append(
                Finding(
                    rule_id="selinux.policy_proposal",
                    category=Category.SELINUX,
                    severity=Severity.INFO,
                    title=f"SELinux: {len(self._groups)} denied accesses, proposed policy rules",
                    signature="all",
                    description="All denials as audit2allow-style rules, by source domain.",
                    count=sum(d.count for d in self._groups.values()),
                    hint="Review every rule before adding it; many denials point at bugs.\n"
                    + rules,
                    tags=["selinux"],
                )
            )
        return findings


def _order(d: _Denial) -> tuple[str, str, str]:
    return (d.source, d.target, d.tclass)
