"""Report renderers: HTML and JSON (Markdown, JUnit XML and Jira in later phases)."""

from ala.report.data import add_lines, report_data
from ala.report.render import render_html, to_html, to_json, write_report

__all__ = ["add_lines", "render_html", "report_data", "to_html", "to_json", "write_report"]
