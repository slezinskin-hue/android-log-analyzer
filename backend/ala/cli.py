"""Command-line interface: ``ala ...`` (or ``python -m ala ...``)."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from ala import __version__
from ala.model import Finding, InputFile, Severity, SourceKind

app = typer.Typer(
    name="ala",
    help="Android Log Analyzer - analysis of logcat, dumpsys and bugreport files.",
    no_args_is_help=True,
    add_completion=False,
)
console = Console()
err = Console(stderr=True)

SEVERITY_STYLE = {
    Severity.CRITICAL: "bold red",
    Severity.HIGH: "red",
    Severity.MEDIUM: "yellow",
    Severity.LOW: "blue",
    Severity.INFO: "dim",
}
EXIT_FINDINGS = 1
EXIT_NO_INPUT = 2


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"ala {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: Annotated[
        bool,
        typer.Option(
            "--version", "-V", callback=_version_callback, is_eager=True, help="Show version."
        ),
    ] = False,
) -> None:
    """Android Log Analyzer."""


def _parse_severity(value: str | None) -> Severity | None:
    if value is None:
        return None
    try:
        return Severity.parse(value)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc


@app.command()
def analyze(
    paths: Annotated[
        list[Path],
        typer.Argument(exists=True, help="Log files, directories or .zip/.gz archives."),
    ],
    output: Annotated[
        Path | None, typer.Option("--output", "-o", help="Write a report (.html or .json).")
    ] = None,
    fmt: Annotated[
        str | None, typer.Option("--format", "-f", help="Report format: html or json.")
    ] = None,
    year: Annotated[
        int | None, typer.Option(help="Year of the log, if timestamps have none.")
    ] = None,
    db: Annotated[Path | None, typer.Option(help="Keep parsed data in this DuckDB file.")] = None,
    fail_on: Annotated[
        str | None,
        typer.Option(
            "--fail-on",
            help="Exit with code 1 if a finding has at least this severity "
            "(critical, high, medium, low, info).",
        ),
    ] = None,
    limit: Annotated[int, typer.Option(help="Findings to list in the console.")] = 25,
) -> None:
    """Analyze log files and print the problems found."""
    from ala.engine import analyze as run_analysis
    from ala.report import write_report

    threshold = _parse_severity(fail_on)
    with console.status("Analyzing…") as status:
        result = run_analysis(
            paths,
            year=year,
            db_path=db,
            progress=lambda name, n: status.update(f"Analyzing {name}: {n:,} lines…"),
        )
    try:
        session = result.session
        _print_inputs(session.inputs)
        if not any(i.kind is SourceKind.LOGCAT and i.format for i in session.inputs):
            err.print("[red]None of the inputs is a supported logcat file.[/red]")
            raise typer.Exit(EXIT_NO_INPUT)
        _print_findings(session.findings, limit)
        if output is not None:
            written = write_report(result, output, fmt)
            console.print(f"{written.upper()} report: [bold]{output}[/bold]")
    finally:
        result.close()

    if threshold is not None and any(f.severity >= threshold for f in session.findings):
        raise typer.Exit(EXIT_FINDINGS)


def _print_inputs(inputs: list[InputFile]) -> None:
    table = Table(title="Inputs", title_justify="left", show_edge=False)
    for col in ("File", "Format", "Lines", "Notes"):
        table.add_column(col, justify="right" if col == "Lines" else "left")
    for item in inputs:
        fmt = item.format or (item.kind.value if item.kind else "?")
        table.add_row(item.path, fmt, f"{item.lines_parsed:,}", item.note or "")
    console.print(table)


def _print_findings(findings: list[Finding], limit: int) -> None:
    if not findings:
        console.print("[green]No problems found.[/green]")
        return
    table = Table(title=f"Findings ({len(findings)})", title_justify="left", show_edge=False)
    table.add_column("Severity")
    table.add_column("Category")
    table.add_column("Finding", overflow="fold")
    table.add_column("Count", justify="right")
    for f in findings[:limit]:
        style = SEVERITY_STYLE[f.severity]
        table.add_row(
            f"[{style}]{f.severity.name.lower()}[/{style}]",
            f.category.value,
            f.title,
            str(f.count),
        )
    console.print(table)
    if len(findings) > limit:
        console.print(f"[dim]… and {len(findings) - limit} more (full list in the report)[/dim]")


@app.command()
def detect(
    paths: Annotated[list[Path], typer.Argument(exists=True, help="Files to inspect.")],
) -> None:
    """Show what kind of file each input is (format, encoding)."""
    from ala.ingest import detect as detect_source
    from ala.ingest import expand_inputs

    table = Table(show_edge=False)
    for col in ("File", "Kind", "Format", "Encoding", "Confidence"):
        table.add_column(col)
    for src in expand_inputs(paths):
        d = detect_source(src)
        table.add_row(
            src.name,
            d.kind.value if d.kind else "?",
            d.format or "-",
            d.encoding,
            f"{d.confidence:.0%}",
        )
    console.print(table)


@app.command()
def serve(
    host: Annotated[str, typer.Option(help="Interface to bind.")] = "127.0.0.1",
    port: Annotated[int, typer.Option(help="Port to listen on.")] = 8000,
    reload: Annotated[bool, typer.Option(help="Auto-reload on code changes (dev).")] = False,
) -> None:
    """Start the local web UI / API server."""
    import uvicorn

    uvicorn.run("ala.api.app:create_app", factory=True, host=host, port=port, reload=reload)
