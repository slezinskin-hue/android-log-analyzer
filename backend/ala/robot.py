"""Robot Framework library: check device logs from test suites.

Import with ``Library    ala.robot.AndroidLogAnalyzer`` (Robot Framework itself is not a
dependency of this package). Two ways to use it:

* **Files**: ``Analyze Logs    ${OUTPUT DIR}/logcat.txt`` after a test pulled the log.
* **Live**: ``Start Live Analysis`` in the suite setup, ``Mark Findings`` at the start of each
  test and ``Findings Should Not Contain    severity=high    since=${mark}`` at its end, so
  each test is checked only for what happened during it. Live mode is read-only, like
  ``ala live``.

Filters used by the check keywords: ``severity`` is a minimum (``high`` means high or
critical), ``category`` is exact (``bluetooth``), ``rule`` accepts wildcards (``car.power.*``).
"""

from __future__ import annotations

import os
from collections.abc import Callable
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

from ala import __version__
from ala.analyzers import default_analyzers
from ala.engine import AnalysisResult, analyze
from ala.model import Category, Finding, Severity
from ala.report.data import finding_data

CRASH_RULES = ("crash.java", "crash.native", "anr", "system.watchdog", "system.framework_restart")

Mark = dict[str, int]


class AndroidLogAnalyzer:
    """Analyze Android logs (files or a live device) and assert on the findings."""

    ROBOT_LIBRARY_SCOPE = "GLOBAL"
    ROBOT_LIBRARY_VERSION = __version__
    ROBOT_LIBRARY_DOC_FORMAT = "TEXT"

    def __init__(
        self, rules: str | None = None, year: int | None = None, baseline: str | None = None
    ) -> None:
        """``rules``: extra YAML rule files or folders, separated by ``;`` or the OS path
        separator (like ``--rules``). ``year``: year for logs whose timestamps have none.
        ``baseline``: known-problems YAML file; known findings do not fail the checks."""
        from ala.baseline import Baseline
        from ala.rules import load_rules

        self._baseline = Baseline.load(Path(baseline)) if baseline else None

        paths = [Path(p) for p in (rules or "").replace(";", os.pathsep).split(os.pathsep) if p]
        self._rules = load_rules(paths)
        self._year = year
        self._result: AnalysisResult | None = None
        self._live: Any = None  # ala.live.LiveSession
        self._adb_factory: Callable[[], Any] | None = None  # tests inject a fake adb

    # -- file analysis -----------------------------------------------------------------------

    def analyze_logs(self, *paths: str) -> int:
        """Analyze log files, folders or archives; returns the number of findings.

        Replaces the result of a previous ``Analyze Logs`` (not a running live analysis).
        """
        if not paths:
            raise ValueError("Analyze Logs needs at least one path")
        self._drop_stopped_live()
        self._close_result()
        self._result = analyze(
            [Path(p) for p in paths], year=self._year, analyzers=default_analyzers(self._rules)
        )
        findings = self._result.session.findings
        print(f"*INFO* {len(findings)} finding(s) in {', '.join(paths)}")
        return len(findings)

    # -- live analysis -----------------------------------------------------------------------

    def start_live_analysis(
        self,
        serial: str | None = None,
        dumpsys: str = "meminfo,cpuinfo",
        interval: float = 60.0,
    ) -> str:
        """Start a read-only live analysis of a device (``adb logcat``, dumpsys snapshots).

        ``serial`` is needed when several devices are connected (e.g. an IVI over Wi-Fi and a
        phone over USB). Returns the session folder, where the recording is kept.
        """
        from ala.live import Adb, AdbError, LiveOptions, LiveSession
        from ala.workspace import new_session_dir

        self._drop_stopped_live()
        self._close_result()
        adb = self._adb_factory() if self._adb_factory else Adb()
        devices = {d.serial: d for d in adb.devices()}
        if serial is None:
            ready = [d.serial for d in devices.values() if d.ready]
            if len(ready) != 1:
                raise AdbError(
                    "no device connected"
                    if not ready
                    else f"several devices connected ({', '.join(ready)}): pass serial="
                )
            serial = ready[0]
        elif serial not in devices or not devices[serial].ready:
            state = devices[serial].state if serial in devices else "not connected"
            raise AdbError(f"device {serial} is {state}")
        services = [s.strip() for s in dumpsys.split(",") if s.strip()]
        options = LiveOptions(dumpsys_services=services, dumpsys_interval_s=float(interval))
        session_id, folder = new_session_dir("robot")
        self._live = LiveSession(
            adb, serial, folder, session_id, options, analyzers=default_analyzers(self._rules)
        )
        self._live.start()
        print(f"*INFO* Live analysis of {serial}, recording to {folder}")
        return str(folder)

    def stop_live_analysis(self) -> str:
        """Stop the live analysis and write ``report.html`` into its folder; returns the path.

        The findings stay available to the check keywords until the next start or analysis.
        """
        from ala.report import render_html

        live = self._require_live()
        live.stop()
        report = Path(live.directory) / "report.html"
        report.write_text(render_html(live.report(), live.store), encoding="utf-8")
        print(f'*HTML* Live analysis report: <a href="{report.as_uri()}">{report.name}</a>')
        return str(report)

    def mark_findings(self) -> Mark:
        """Remember the current findings; pass the result as ``since=`` to later checks."""
        return {f.id: f.count for f in self._findings()}

    # -- checks ------------------------------------------------------------------------------

    def get_findings(
        self,
        severity: str | None = None,
        category: str | None = None,
        rule: str | None = None,
        since: Mark | None = None,
        include_known: bool = False,
    ) -> list[dict[str, Any]]:
        """Findings matching the filters, as dictionaries (id, rule_id, severity, title, …).

        With ``since``, only findings that are new or occurred again after that mark; their
        ``count`` is then the number of new occurrences.
        """
        min_sev = Severity.parse(severity) if severity else None
        if category is not None:
            Category(category.lower())  # raises on unknown names
        findings = self._findings()
        session = self._session()
        out = []
        for f in findings:
            if min_sev is not None and f.severity < min_sev:
                continue
            if category is not None and f.category.value != category.lower():
                continue
            if rule is not None and not fnmatchcase(f.rule_id, rule):
                continue
            known = self._baseline.match(f) if self._baseline is not None else None
            if known is not None and not include_known:
                continue
            item = finding_data(f, session)
            item["known"] = known.reason if known is not None else None
            if since is not None:
                new = f.count - int(since.get(f.id, 0))
                if new <= 0:
                    continue
                item["count"] = new
            out.append(item)
        return out

    def finding_count_should_be(
        self,
        expected: int,
        severity: str | None = None,
        category: str | None = None,
        rule: str | None = None,
        since: Mark | None = None,
        include_known: bool = False,
    ) -> None:
        """Fail unless exactly ``expected`` findings match the filters."""
        found = self.get_findings(severity, category, rule, since, include_known)
        if len(found) != int(expected):
            raise AssertionError(
                f"expected {expected} finding(s){_filters(severity, category, rule, since)}, "
                f"found {len(found)}{_list(found)}"
            )

    def findings_should_not_contain(
        self,
        severity: str | None = "high",
        category: str | None = None,
        rule: str | None = None,
        since: Mark | None = None,
        include_known: bool = False,
    ) -> None:
        """Fail if any finding matches the filters (default: severity high or critical).

        Known problems from the library's ``baseline`` are ignored unless ``include_known``.
        """
        found = self.get_findings(severity, category, rule, since, include_known)
        if found:
            raise AssertionError(
                f"{len(found)} finding(s){_filters(severity, category, rule, since)}:{_list(found)}"
            )

    def log_should_not_contain_crashes(
        self, since: Mark | None = None, include_known: bool = False
    ) -> None:
        """Fail on Java or native crashes, ANRs, Watchdog kills or framework restarts."""
        found = [
            f
            for f in self.get_findings(since=since, include_known=include_known)
            if f["rule_id"] in CRASH_RULES
        ]
        if found:
            raise AssertionError(f"{len(found)} crash/ANR finding(s):{_list(found)}")

    def write_log_report(self, path: str, anonymize: bool = False) -> str:
        """Write the current findings as a report (.html, .json, .md or JUnit .xml)."""
        from ala.anonymize import Anonymizer
        from ala.report import render_html, write_report

        target = Path(path)
        anon = Anonymizer() if anonymize else None
        if self._live is None and self._result is not None:
            write_report(self._result, target, None, anon, baseline=self._baseline)
        else:
            live = self._require_live()
            if target.suffix.lower() not in (".html", ".htm"):
                raise ValueError("a live analysis report can only be written as .html")
            target.write_text(
                render_html(live.report(), live.store, anon, self._baseline), encoding="utf-8"
            )
        return str(target)

    # -- cleanup -----------------------------------------------------------------------------

    def close_log_analysis(self) -> None:
        """Stop a live analysis (if running) and free the analysis data."""
        self._close_result()
        if self._live is not None:
            self._live.close()
            self._live = None

    # -- helpers -----------------------------------------------------------------------------

    def _close_result(self) -> None:
        if self._result is not None:
            self._result.close()
            self._result = None

    def _drop_stopped_live(self) -> None:
        if self._live is None:
            return
        if self._live.state != "stopped":
            raise RuntimeError("a live analysis is running; call Stop Live Analysis first")
        self._live.close()
        self._live = None

    def _require_live(self) -> Any:
        if self._live is None:
            raise RuntimeError("no live analysis: call Start Live Analysis first")
        return self._live

    def _findings(self) -> list[Finding]:
        if self._live is not None:
            findings: list[Finding] = self._live.refresh_findings()
            return findings
        if self._result is not None:
            return list(self._result.session.findings)
        raise RuntimeError("nothing analyzed yet: call Analyze Logs or Start Live Analysis")

    def _session(self) -> Any:
        if self._live is not None:
            return self._live.session
        assert self._result is not None
        return self._result.session


def _filters(
    severity: str | None, category: str | None, rule: str | None, since: Mark | None
) -> str:
    parts = []
    if severity:
        parts.append(f"severity >= {severity}")
    if category:
        parts.append(f"category {category}")
    if rule:
        parts.append(f"rule {rule}")
    if since is not None:
        parts.append("since the mark")
    return f" with {', '.join(parts)}" if parts else ""


def _list(found: list[dict[str, Any]]) -> str:
    lines = [
        f"\n  [{f['severity']}] {f['title']}" + (f" ({f['count']}x)" if f["count"] > 1 else "")
        for f in found[:20]
    ]
    if len(found) > 20:
        lines.append(f"\n  … and {len(found) - 20} more")
    return "".join(lines)
