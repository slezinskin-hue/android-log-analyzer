"""Report renderers: HTML and JSON (Markdown, JUnit XML and Jira in later phases)."""

from ala.report.data import report_data
from ala.report.render import to_html, to_json, write_report

__all__ = ["report_data", "to_html", "to_json", "write_report"]
