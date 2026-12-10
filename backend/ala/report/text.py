"""Text reports: Markdown (whole analysis or one finding), Jira wiki markup and JUnit XML.

All functions take report data as built by ``report_data(..., with_lines=True)`` (findings
with their evidence ``lines``), so they can be anonymized beforehand like the other reports.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import Any

from ala.model import Severity

MD_LINES = 20  # evidence lines per finding in Markdown / Jira
# Characters XML 1.0 does not allow (log lines may carry escape codes and other controls).
_XML_INVALID = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")


def _meta(f: dict[str, Any]) -> list[tuple[str, str]]:
    items = [("Rule", f["rule_id"]), ("Category", f["category"]), ("Count", str(f["count"]))]
    if f.get("process"):
        items.append(("Process", f["process"]))
    if f.get("first_ts"):
        seen = f["first_ts"]
        if f.get("last_ts") and f["last_ts"] != f["first_ts"]:
            seen += f" – {f['last_ts']}"
        items.append(("Seen", seen))
    return items


def _evidence(f: dict[str, Any], limit: int = MD_LINES) -> list[str]:
    lines: list[str] = list(f.get("lines") or [])
    if len(lines) > limit:
        return [*lines[:limit], f"… ({len(lines) - limit} more lines in the full report)"]
    return lines


# -- Markdown ---------------------------------------------------------------------------------


def finding_markdown(f: dict[str, Any], level: int = 3) -> str:
    head = "#" * level
    known = " (known)" if f.get("known") else ""
    out = [f"{head} [{f['severity'].upper()}]{known} {f['title']}", ""]
    if f.get("known"):
        out += [f"*Known problem: {_inline(f['known'])}*", ""]
    out.append(" · ".join(f"**{k}:** {_inline(v)}" for k, v in _meta(f)))
    desc = f.get("description") or ""
    if "\n" in desc:
        out += ["", "```text", desc, "```"]
    elif desc:
        out += ["", desc]
    if f.get("hint"):
        out += ["", "> " + f["hint"].replace("\n", "\n> ")]
    lines = _evidence(f)
    if lines:
        fence = "````" if any("```" in line for line in lines) else "```"
        out += ["", fence + "text", *lines, fence]
    return "\n".join(out) + "\n"


def markdown_report(data: dict[str, Any]) -> str:
    s = data["session"]
    dev = s.get("device") or {}
    out = [
        "# Log analysis report",
        "",
        f"Android Log Analyzer {data['tool']['version']} · session {s['id']}",
        "",
        "| | |",
        "|---|---|",
        f"| Inputs | {_cell(', '.join(i['path'] for i in data['inputs']))} |",
        f"| Log entries | {s['entries']:,} |",
        f"| Time | {s.get('start_ts') or '-'} – {s.get('end_ts') or '-'} |",
        f"| Boots | {s['boots']} |",
    ]
    if dev.get("build_fingerprint"):
        out.append(f"| Build | {_cell(dev['build_fingerprint'])} |")
    by_sev = data["summary"]["by_severity"]
    counts = ", ".join(
        f"{sev.name.lower()}: {by_sev[sev.name.lower()]}"
        for sev in sorted(Severity, reverse=True)
        if by_sev.get(sev.name.lower())
    )
    out += [
        "",
        f"**Findings:** {data['summary']['findings']}" + (f" ({counts})" if counts else ""),
    ]
    if data.get("health"):
        h = data["health"]
        out += ["", f"**Health score:** {h['score']}/100 ({h['grade']})"]
    out.append("")
    if not data["findings"]:
        out.append("No problems found.")
    for f in data["findings"]:
        out += [finding_markdown(f, 3)]
    return "\n".join(out).rstrip() + "\n"


# -- Jira wiki markup -------------------------------------------------------------------------


def finding_jira(f: dict[str, Any]) -> str:
    """One finding as Jira wiki markup (Jira Server / Data Center, also pasted into Cloud)."""
    out = [f"h3. [{f['severity'].upper()}] {_jira_inline(f['title'])}", ""]
    if f.get("known"):
        out += [f"_Known problem: {_jira_inline(f['known'])}_", ""]
    out.append(" | ".join(f"*{k}:* {_jira_inline(v)}" for k, v in _meta(f)))
    if f.get("description"):
        out += ["", "{noformat}", f["description"], "{noformat}"]
    if f.get("hint"):
        out += ["", "*Hint:* " + _jira_inline(f["hint"])]
    lines = _evidence(f)
    if lines:
        out += ["", "*Log:*", "{noformat}", *lines, "{noformat}"]
    out += ["", "_Found by Android Log Analyzer._"]
    return "\n".join(out) + "\n"


# -- JUnit XML --------------------------------------------------------------------------------


def junit_xml(data: dict[str, Any], fail_at: Severity = Severity.HIGH) -> str:
    """Findings as JUnit test cases: failures at or above ``fail_at``, passes below it.

    Jenkins and GitLab show each failing finding as a failed test with its log lines.
    """
    findings = data["findings"]
    known = [f for f in findings if f.get("known")]
    failures = [
        f for f in findings if Severity.parse(f["severity"]) >= fail_at and not f.get("known")
    ]
    name = "android-log-analyzer: " + ", ".join(i["path"] for i in data["inputs"])
    root = ET.Element("testsuites", name="android-log-analyzer")
    suite = ET.SubElement(
        root,
        "testsuite",
        name=_xml(name),
        tests=str(max(1, len(findings))),
        failures=str(len(failures)),
        errors="0",
        skipped=str(len(known)),
    )
    props = ET.SubElement(suite, "properties")
    for key, value in (
        ("fail_at", fail_at.name.lower()),
        ("entries", str(data["session"]["entries"])),
        ("build", (data["session"].get("device") or {}).get("build_fingerprint") or ""),
        ("health_score", str((data.get("health") or {}).get("score", ""))),
    ):
        ET.SubElement(props, "property", name=key, value=_xml(value))
    for f in findings:
        case = ET.SubElement(
            suite,
            "testcase",
            classname=_xml(f"ala.{f['category']}"),
            name=_xml(f"[{f['severity']}] {f['title']}"),
        )
        body = "\n".join(
            part
            for part in (
                " · ".join(f"{k}: {v}" for k, v in _meta(f)),
                f.get("description") or "",
                ("Hint: " + f["hint"]) if f.get("hint") else "",
                "\n".join(_evidence(f, 40)),
            )
            if part
        )
        if f.get("known"):
            skip = ET.SubElement(case, "skipped", message=_xml(f"known: {f['known']}"))
            skip.text = _xml(body)
        elif f in failures:
            fail = ET.SubElement(case, "failure", message=_xml(f["title"]), type=_xml(f["rule_id"]))
            fail.text = _xml(body)
        else:
            out = ET.SubElement(case, "system-out")
            out.text = _xml(body)
    if not findings:
        ET.SubElement(suite, "testcase", classname="ala", name="no problems found")
    ET.indent(root)
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


# -- helpers ----------------------------------------------------------------------------------


def _xml(text: str) -> str:
    return _XML_INVALID.sub("�", text)


def _inline(text: str) -> str:
    return text.replace("\n", " ")


def _cell(text: str) -> str:
    return _inline(text).replace("|", "\\|")


def _jira_inline(text: str) -> str:
    # braces start macros and | splits tables in wiki markup
    return re.sub(r"([{}|\[\]])", r"\\\1", text)
