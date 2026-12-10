"""Command-line interface: ``ala ...`` (or ``python -m ala ...``)."""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import typer
from rich.console import Console
from rich.table import Table

from ala import __version__
from ala.live.session import DEFAULT_DUMPSYS as DEFAULT_DUMPSYS_SERVICES
from ala.model import Finding, InputFile, Severity, SourceKind

if TYPE_CHECKING:
    from ala.rules import Rule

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

RulesOption = Annotated[
    list[Path] | None,
    typer.Option(
        "--rules",
        help="Extra YAML rule file or folder (repeatable). Also read from ALA_RULES.",
    ),
]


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


def _use_rules(paths: list[Path] | None) -> list[Rule]:
    """Add ``--rules`` to ``ALA_RULES`` (so the web server sees them too) and load all rules."""
    from ala.rules import ENV_RULES, RuleError, load_rules

    if paths:
        existing = os.environ.get(ENV_RULES, "")
        os.environ[ENV_RULES] = os.pathsep.join(
            [*([existing] if existing else []), *(str(p.resolve()) for p in paths)]
        )
    try:
        return load_rules()
    except RuleError as exc:
        raise typer.BadParameter(str(exc), param_hint="--rules/ALA_RULES") from None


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
    rules: RulesOption = None,
) -> None:
    """Analyze log files and print the problems found."""
    from ala.analyzers import default_analyzers
    from ala.engine import analyze as run_analysis
    from ala.report import write_report

    threshold = _parse_severity(fail_on)
    if output is not None:
        report_fmt = (fmt or output.suffix.lstrip(".") or "html").lower()
        if report_fmt not in ("html", "htm", "json"):
            raise typer.BadParameter(
                f"unknown report format {report_fmt!r}: use .html or .json (or --format)",
                param_hint="--output/--format",
            )
    if db is not None and db.exists():
        raise typer.BadParameter(
            f"{db} already exists; choose a new file so old data is not mixed in",
            param_hint="--db",
        )
    rule_set = _use_rules(rules)
    with console.status("Analyzing…") as status:
        result = run_analysis(
            paths,
            year=year,
            db_path=db,
            analyzers=default_analyzers(rule_set),
            progress=lambda name, n: status.update(f"Analyzing {name}: {n:,} lines…"),
        )
    try:
        session = result.session
        _print_inputs(session.inputs)
        if not any(
            i.kind is not None and (i.kind is not SourceKind.LOGCAT or i.format)
            for i in session.inputs
        ):
            err.print("[red]None of the inputs is a log file this tool understands.[/red]")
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
def devices(
    connect: Annotated[
        str | None, typer.Option(help="First run 'adb connect HOST[:PORT]' (Wi-Fi debugging).")
    ] = None,
) -> None:
    """List devices visible to adb."""
    from ala.live import Adb, AdbError

    adb = Adb()
    try:
        if connect:
            console.print(adb.connect(connect))
        found = adb.devices()
    except AdbError as exc:
        err.print(f"[red]{exc}[/red]")
        raise typer.Exit(EXIT_NO_INPUT) from None
    if not found:
        console.print("No devices. Connect one over USB or use --connect HOST.")
        return
    table = Table(show_edge=False)
    for col in ("Serial", "State", "Model", "Transport"):
        table.add_column(col)
    for d in found:
        table.add_row(d.serial, d.state, d.model or "-", d.transport)
    console.print(table)


@app.command()
def live(
    serial: Annotated[
        str | None, typer.Option("--serial", "-s", help="Device serial (see 'ala devices').")
    ] = None,
    connect: Annotated[
        str | None, typer.Option(help="First run 'adb connect HOST[:PORT]' (Wi-Fi debugging).")
    ] = None,
    dumpsys: Annotated[
        str, typer.Option(help="Comma-separated dumpsys services to snapshot ('' for none).")
    ] = ",".join(DEFAULT_DUMPSYS_SERVICES),
    interval: Annotated[float, typer.Option(help="Seconds between dumpsys snapshots.")] = 60.0,
    duration: Annotated[
        float | None, typer.Option(help="Stop after this many seconds (default: until Ctrl+C).")
    ] = None,
    rules: RulesOption = None,
) -> None:
    """Analyze a connected device live (read-only); findings are printed as they appear."""
    from ala.analyzers import default_analyzers
    from ala.live import Adb, AdbError, LiveOptions, LiveSession
    from ala.report import render_html
    from ala.workspace import new_session_dir

    rule_set = _use_rules(rules)
    adb = Adb()
    try:
        if connect:
            console.print(adb.connect(connect))
            serial = serial or (connect if ":" in connect else f"{connect}:5555")
        serial = serial or _pick_device(adb)
        state = {d.serial: d.state for d in adb.devices()}.get(serial)
        if state != "device":
            raise AdbError(
                f"device {serial} is {state or 'not connected'}"
                + (
                    ": accept the USB debugging prompt on the device"
                    if state == "unauthorized"
                    else ""
                )
            )
    except AdbError as exc:
        err.print(f"[red]{exc}[/red]")
        raise typer.Exit(EXIT_NO_INPUT) from None

    services = [s.strip() for s in dumpsys.split(",") if s.strip()]
    try:
        options = LiveOptions(dumpsys_services=services, dumpsys_interval_s=interval)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from None
    session_id, folder = new_session_dir("live")

    def show(f: Finding) -> None:
        style = SEVERITY_STYLE[f.severity]
        console.print(
            f"[dim]{datetime.now():%H:%M:%S}[/dim] [{style}]{f.severity.name.lower():8}[/{style}] "
            f"{f.title}" + (f" [dim]({f.count}x)[/dim]" if f.count > 1 else "")
        )

    session = LiveSession(
        adb,
        serial,
        folder,
        session_id,
        options,
        analyzers=default_analyzers(rule_set),
        on_finding=show,
    )
    console.print(f"Live session [bold]{session_id}[/bold] on {serial}. Press Ctrl+C to stop.")
    console.print(f"Recording to {folder}")
    session.start()
    try:
        session.wait(duration)
    except KeyboardInterrupt:
        pass
    finally:
        session.stop()
    status = session.status()
    report = folder / "report.html"
    report.write_text(render_html(session.report(), session.store), encoding="utf-8")
    session.close()
    console.print(
        f"Stopped: {status['lines']:,} lines, {status['findings']} findings, "
        f"{status['snapshots']} dumpsys snapshots."
    )
    console.print(f"HTML report: [bold]{report}[/bold]")


def _pick_device(adb: object) -> str:
    from ala.live import Adb, AdbError

    assert isinstance(adb, Adb)
    ready = [d for d in adb.devices() if d.ready]
    if len(ready) == 1:
        return ready[0].serial
    if not ready:
        raise AdbError("no device connected (see 'ala devices')")
    names = ", ".join(d.serial for d in ready)
    raise AdbError(f"several devices connected ({names}): choose one with --serial")


@app.command()
def serve(
    host: Annotated[str, typer.Option(help="Interface to bind.")] = "127.0.0.1",
    port: Annotated[int, typer.Option(help="Port to listen on.")] = 8000,
    reload: Annotated[bool, typer.Option(help="Auto-reload on code changes (dev).")] = False,
    open_browser: Annotated[
        bool, typer.Option("--open/--no-open", help="Open the web UI in the browser.")
    ] = True,
    rules: RulesOption = None,
) -> None:
    """Start the local web UI / API server."""
    import threading
    import webbrowser

    import uvicorn

    rule_set = _use_rules(rules)
    console.print(f"{len(rule_set)} YAML rules loaded.")
    if open_browser:
        url = f"http://{'127.0.0.1' if host in ('0.0.0.0', '::') else host}:{port}/"
        threading.Timer(1.5, webbrowser.open, [url]).start()

    uvicorn.run("ala.api.app:create_app", factory=True, host=host, port=port, reload=reload)


rules_app = typer.Typer(
    help="List and test YAML analysis rules (format: docs/RULES.md).", no_args_is_help=True
)
app.add_typer(rules_app, name="rules")


@rules_app.command("list")
def rules_list(rules: RulesOption = None) -> None:
    """Show the active rules: built-in ones, then ALA_RULES and --rules (later ones win)."""
    rule_set = _use_rules(rules)
    table = Table(title=f"Rules ({len(rule_set)})", title_justify="left", show_edge=False)
    for col in ("Id", "Type", "Category", "Severity", "Output", "Source"):
        table.add_column(col, overflow="fold")
    for r in rule_set:
        style = SEVERITY_STYLE[r.severity]
        parts = (["finding"] if r.finding else []) + (
            [f"timeline:{r.timeline}"] if r.timeline else []
        )
        output = " + ".join(parts)
        table.add_row(
            r.id,
            r.type,
            r.category.value,
            f"[{style}]{r.severity.name.lower()}[/{style}]",
            output,
            r.source,
        )
    console.print(table)


@rules_app.command("test")
def rules_test(
    rule_file: Annotated[
        Path, typer.Argument(exists=True, help="YAML rule file (or folder) to test.")
    ],
    paths: Annotated[
        list[Path], typer.Argument(exists=True, help="Log files the rules should run on.")
    ],
    year: Annotated[
        int | None, typer.Option(help="Year of the log, if timestamps have none.")
    ] = None,
    limit: Annotated[int, typer.Option(help="Findings to list in the console.")] = 50,
) -> None:
    """Run only the given rules on logs and show what each one found.

    Exit code 1 if a rule found nothing, so the command can guard a rule in CI.
    """
    from ala.engine import analyze as run_analysis
    from ala.rules import RuleAnalyzer, RuleError, load_rule_file
    from ala.rules.spec import rule_files

    try:
        rule_set = [r for f in rule_files([rule_file]) for r in load_rule_file(f)]
    except RuleError as exc:
        err.print(f"[red]{exc}[/red]")
        raise typer.Exit(EXIT_NO_INPUT) from None
    if not rule_set:
        err.print(f"[red]{rule_file}: no rules[/red]")
        raise typer.Exit(EXIT_NO_INPUT)
    console.print(f"{len(rule_set)} rule(s) are valid.")
    result = run_analysis(paths, year=year, analyzers=[RuleAnalyzer(rule_set)])
    try:
        session = result.session
        _print_inputs(session.inputs)
        _print_findings(session.findings, limit)
        events: dict[str, int] = {}
        for ev in session.timeline:
            events[ev.kind] = events.get(ev.kind, 0) + 1
        table = Table(title="Per rule", title_justify="left", show_edge=False)
        for col in ("Rule", "Findings", "Occurrences", "Timeline events"):
            table.add_column(col, justify="left" if col == "Rule" else "right")
        silent = []
        for r in rule_set:
            mine = [f for f in session.findings if f.rule_id == r.id]
            n_events = events.get(r.id, 0)
            if not mine and not n_events:
                silent.append(r.id)
            table.add_row(r.id, str(len(mine)), str(sum(f.count for f in mine)), str(n_events))
        console.print(table)
    finally:
        result.close()
    if silent:
        err.print(f"[yellow]No result from: {', '.join(silent)}[/yellow]")
        raise typer.Exit(EXIT_FINDINGS)
