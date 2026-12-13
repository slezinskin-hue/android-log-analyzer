"""Command-line interface: ``ala ...`` (or ``python -m ala ...``)."""

from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from ala import __version__
from ala.live.adb import parse_getprop
from ala.live.collect import COLLECT_DUMPSYS
from ala.live.session import DEFAULT_DUMPSYS as DEFAULT_DUMPSYS_SERVICES
from ala.model import Finding, InputFile, Severity, SourceKind

if TYPE_CHECKING:
    from ala.baseline import Baseline
    from ala.rules import Rule
    from ala.testlab import TestRun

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

BaselineOption = Annotated[
    Path | None,
    typer.Option(
        "--baseline",
        help="YAML file of known problems: they are marked 'known' and do not fail CI.",
    ),
]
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


def _load_baseline(path: Path | None) -> Baseline | None:
    from ala.baseline import Baseline, BaselineError

    if path is None:
        return None
    try:
        baseline = Baseline.load(path)
    except BaselineError as exc:
        raise typer.BadParameter(str(exc), param_hint="--baseline") from None
    for entry in baseline.expired:
        what = entry.id or entry.rule
        err.print(f"[yellow]Known-problem entry expired on {entry.until}: {what}[/yellow]")
    return baseline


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
        Path | None,
        typer.Option("--output", "-o", help="Write a report (.html, .json, .md or JUnit .xml)."),
    ] = None,
    fmt: Annotated[
        str | None,
        typer.Option("--format", "-f", help="Report format: html, json, md or junit."),
    ] = None,
    junit: Annotated[
        Path | None,
        typer.Option(
            help="Also write findings as JUnit XML (failures from --fail-on, default high)."
        ),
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
    anonymize: Annotated[
        bool,
        typer.Option(
            "--anonymize",
            help="Mask personal data (MAC, IP, phone numbers, e-mails …) in the written report.",
        ),
    ] = False,
    baseline: BaselineOption = None,
    write_baseline: Annotated[
        Path | None,
        typer.Option(
            "--write-baseline",
            help="Save all findings of this log as known problems (a starting baseline).",
        ),
    ] = None,
) -> None:
    """Analyze log files and print the problems found."""
    from ala.analyzers import default_analyzers
    from ala.engine import analyze as run_analysis
    from ala.report import write_report

    threshold = _parse_severity(fail_on)
    if output is not None:
        from ala.report.render import REPORT_FORMATS

        report_fmt = (fmt or output.suffix.lstrip(".") or "html").lower()
        if report_fmt not in REPORT_FORMATS:
            raise typer.BadParameter(
                f"unknown report format {report_fmt!r}: use .html, .json, .md or .xml "
                "(or --format)",
                param_hint="--output/--format",
            )
    if db is not None and db.exists():
        raise typer.BadParameter(
            f"{db} already exists; choose a new file so old data is not mixed in",
            param_hint="--db",
        )
    rule_set = _use_rules(rules)
    known = _load_baseline(baseline)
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
        _print_findings(session.findings, limit, known)
        _print_health(session.findings)
        from ala.anonymize import Anonymizer

        anon = Anonymizer() if anonymize else None
        fail_at = threshold if threshold is not None else Severity.HIGH
        if output is not None:
            written = write_report(result, output, fmt, anon, fail_at, known)
            console.print(f"{written.upper()} report: [bold]{output}[/bold]")
        if junit is not None:
            write_report(result, junit, "junit", anon, fail_at, known)
            console.print(f"JUnit report: [bold]{junit}[/bold]")
        if anon is not None and (output is not None or junit is not None):
            _print_masked(anon)
        if write_baseline is not None:
            from datetime import date

            from ala.baseline import Baseline as _Baseline

            saved = _Baseline.from_findings(
                session.findings,
                f"baseline from {', '.join(p.name for p in paths)} ({date.today()})",
            ).save(write_baseline)
            console.print(
                f"Baseline with {len(session.findings)} known problem(s): [bold]{saved}[/bold]"
            )
    finally:
        result.close()

    failing = [
        f
        for f in session.findings
        if threshold is not None
        and f.severity >= threshold
        and (known is None or not known.match(f))
    ]
    if failing:
        raise typer.Exit(EXIT_FINDINGS)


def _print_inputs(inputs: list[InputFile]) -> None:
    table = Table(title="Inputs", title_justify="left", show_edge=False)
    for col in ("File", "Format", "Lines", "Notes"):
        table.add_column(col, justify="right" if col == "Lines" else "left")
    for item in inputs:
        fmt = item.format or (item.kind.value if item.kind else "?")
        table.add_row(item.path, fmt, f"{item.lines_parsed:,}", item.note or "")
    console.print(table)


HEALTH_STYLE = {"good": "green", "fair": "yellow", "poor": "red", "bad": "bold red"}


def _print_health(findings: list[Finding]) -> None:
    from ala.report.health import health

    h = health(findings)
    style = HEALTH_STYLE[h["grade"]]
    worst = ", ".join(f"{k} -{v:g}" for k, v in list(h["by_category"].items())[:3])
    console.print(
        f"Health score: [{style}]{h['score']}/100 ({h['grade']})[/{style}]"
        + (f" [dim]· most points lost: {worst}[/dim]" if worst else "")
    )


def _print_findings(findings: list[Finding], limit: int, known: Baseline | None = None) -> None:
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
            f.title + (" [dim](known)[/dim]" if known is not None and known.match(f) else ""),
            str(f.count),
        )
    console.print(table)
    if len(findings) > limit:
        console.print(f"[dim]… and {len(findings) - limit} more (full list in the report)[/dim]")


@app.command()
def compare(
    base: Annotated[
        Path,
        typer.Argument(exists=True, help="Reference log: file, folder or archive (the good run)."),
    ],
    new: Annotated[
        Path,
        typer.Argument(
            exists=True, help="Log to check: file, folder or archive (the failing run)."
        ),
    ],
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="Write the comparison (.html, .json or .md)."),
    ] = None,
    fmt: Annotated[
        str | None, typer.Option("--format", "-f", help="Report format: html, json or md.")
    ] = None,
    year: Annotated[
        int | None, typer.Option(help="Year of the logs, if timestamps have none.")
    ] = None,
    fail_on_new: Annotated[
        str | None,
        typer.Option(
            "--fail-on-new",
            help="Exit with code 1 if a finding of at least this severity is new or got worse.",
        ),
    ] = None,
    limit: Annotated[int, typer.Option(help="Findings to list in the console.")] = 40,
    rules: RulesOption = None,
    anonymize: Annotated[
        bool, typer.Option("--anonymize", help="Mask personal data in the written report.")
    ] = False,
    baseline: BaselineOption = None,
) -> None:
    """Compare two logs: new, gone and changed findings, tags and boot KPIs."""
    from ala.analyzers import default_analyzers
    from ala.anonymize import Anonymizer
    from ala.engine import analyze as run_analysis
    from ala.report.compare import compare_data, regressions, write_compare

    threshold = _parse_severity(fail_on_new)
    if output is not None:
        report_fmt = (fmt or output.suffix.lstrip(".") or "html").lower()
        if report_fmt not in ("html", "htm", "json", "md", "markdown"):
            raise typer.BadParameter(
                f"unknown report format {report_fmt!r}: use .html, .json or .md (or --format)",
                param_hint="--output/--format",
            )
    rule_set = _use_rules(rules)
    known = _load_baseline(baseline)
    with console.status("Analyzing base…"):
        res_base = run_analysis([base], year=year, analyzers=default_analyzers(rule_set))
    try:
        with console.status("Analyzing new…"):
            res_new = run_analysis([new], year=year, analyzers=default_analyzers(rule_set))
        try:
            data = compare_data(res_base, res_new)
            if known is not None:
                known.mark(data["findings"])
        finally:
            res_new.close()
    finally:
        res_base.close()

    b, n, summary = data["base"], data["new"], data["summary"]
    console.print(
        f"Base: {b['entries']:,} lines, {b['findings']} findings, health {b['health']['score']}"
        f" · New: {n['entries']:,} lines, {n['findings']} findings, health {n['health']['score']}"
    )
    console.print(
        f"[red]new {summary.get('new', 0)}[/red] · [yellow]changed {summary.get('changed', 0)}"
        f"[/yellow] · [blue]gone {summary.get('gone', 0)}[/blue] · same {summary.get('same', 0)}"
    )
    shown = [r for r in data["findings"] if r["status"] != "same"][:limit]
    if shown:
        table = Table(show_edge=False)
        for col in ("Status", "Severity", "Finding", "Base", "New"):
            table.add_column(col, justify="right" if col in ("Base", "New") else "left")
        for r in shown:
            sev = Severity.parse(r["severity"])
            style = SEVERITY_STYLE[sev]
            label = r["severity"]
            if r["base_severity"] and r["new_severity"] and r["base_severity"] != r["new_severity"]:
                label = f"{r['base_severity']} → {r['new_severity']}"
            table.add_row(
                r["status"],
                f"[{style}]{label}[/{style}]",
                r["title"],
                str(r["base_count"]),
                str(r["new_count"]),
            )
        console.print(table)
    if data["tags"]:
        tags = ", ".join(
            f"{t['tag']}{' (E/F)' if t['errors'] else ''} {t['change']}"
            + (f" ×{t['factor']}" if t["factor"] else "")
            for t in data["tags"][:8]
        )
        console.print(f"Tags: {tags}")
    if output is not None:
        anon = Anonymizer() if anonymize else None
        written = write_compare(data, output, fmt, anon)
        console.print(f"{written.upper()} comparison: [bold]{output}[/bold]")
    if threshold is not None and regressions(data, threshold):
        raise typer.Exit(EXIT_FINDINGS)


@app.command()
def anonymize(
    paths: Annotated[
        list[Path], typer.Argument(exists=True, help="Log files, folders or .zip/.gz archives.")
    ],
    output: Annotated[
        Path,
        typer.Option(
            "--output",
            "-o",
            help="Output file (one input file) or folder (several files, folders, archives).",
        ),
    ],
    keep: Annotated[
        list[str] | None,
        typer.Option(help="Kind of data to leave as is (repeatable): mac, ip, email, phone, …"),
    ] = None,
    map_file: Annotated[
        Path | None,
        typer.Option(
            "--map",
            help="Also write the original → pseudonym table as JSON (contains the real data!).",
        ),
    ] = None,
) -> None:
    """Mask personal data in logs before sharing them; the same value gets the same pseudonym."""
    import json

    from ala.anonymize import KINDS, Anonymizer
    from ala.ingest import InputSource, expand_inputs, open_text
    from ala.ingest import detect as detect_source

    unknown = sorted(set(keep or []) - set(KINDS))
    if unknown:
        raise typer.BadParameter(
            f"unknown kind(s): {', '.join(unknown)} (use {', '.join(KINDS)})", param_hint="--keep"
        )
    anon = Anonymizer(kinds=frozenset(KINDS) - set(keep or []))
    jobs: list[tuple[InputSource, Path]] = []
    for root in paths:
        for src in expand_inputs([root]):
            if src.member is not None:
                rel = Path(src.path.stem) / src.member
            elif root.is_dir():
                rel = src.path.relative_to(root)
            else:
                rel = Path(src.path.name)
            jobs.append((src, rel))
    single = len(jobs) == 1 and len(paths) == 1 and not paths[0].is_dir()
    if single and output.is_dir():
        single = False
    written: list[Path] = []
    skipped: list[str] = []
    used: set[Path] = set()
    inputs = {p.resolve() for p in paths}
    for src, rel in jobs:
        name = rel.with_suffix("") if rel.suffix == ".gz" else rel
        dest = output if single else output / name
        n = 1
        while dest in used:
            n += 1
            dest = dest.with_name(f"{name.stem}_{n}{name.suffix}")
        used.add(dest)
        if dest.resolve() in inputs or dest.resolve() == src.path.resolve():
            raise typer.BadParameter(f"{dest} is an input file; choose another output")
        det = detect_source(src)
        with open_text(src, det.encoding) as fh:
            first = fh.read(65536)
            if "\x00" in first:
                skipped.append(src.name)
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("w", encoding="utf-8", newline="\n") as out:
                pending = first
                while pending:
                    *complete, pending = pending.split("\n")
                    for line in complete:
                        out.write(anon.text(line) + "\n")
                    chunk = fh.read(1 << 20)
                    if not chunk:
                        if pending:
                            out.write(anon.text(pending))
                        break
                    pending += chunk
        written.append(dest)
    for d in written:
        console.print(f"Written: {d}")
    for skipped_name in skipped:
        err.print(f"[yellow]Skipped (not text): {skipped_name}[/yellow]")
    _print_masked(anon)
    if map_file is not None:
        map_file.write_text(
            json.dumps({k: dict(v) for k, v in anon.mapping.items()}, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        err.print(
            f"[yellow]{map_file} maps pseudonyms back to the real data: keep it private.[/yellow]"
        )


def _print_masked(anon: object) -> None:
    from ala.anonymize import Anonymizer

    assert isinstance(anon, Anonymizer)
    summary = anon.summary()
    if not summary:
        console.print("No personal data patterns found.")
        return
    table = Table(title="Masked", title_justify="left", show_edge=False)
    for col in ("Kind", "Distinct values", "Replacements"):
        table.add_column(col, justify="left" if col == "Kind" else "right")
    for kind, (distinct, total) in summary.items():
        table.add_row(kind, str(distinct), str(total))
    console.print(table)
    console.print(
        "[dim]Pattern based: names of contacts, devices or accounts are not detected. "
        "Check the result before sharing it.[/dim]"
    )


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
        serial = _ready_serial(adb, serial, connect)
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
    if not sys.stdin.isatty():
        raise AdbError(f"several devices connected ({names}): choose one with --serial")
    # Never guess on a shared bench: ask which one.
    console.print("Several devices are connected:")
    for i, d in enumerate(ready, 1):
        console.print(f"  {i}. {d.serial}  {d.model or ''}  ({d.transport})")
    choice = int(typer.prompt("Device number", type=int))
    if not 1 <= choice <= len(ready):
        raise AdbError(f"no device number {choice}")
    return ready[choice - 1].serial


def _ready_serial(adb: object, serial: str | None, connect: str | None) -> str:
    """Connect if asked, pick the device and check it is usable (raises AdbError)."""
    from ala.live import Adb, AdbError

    assert isinstance(adb, Adb)
    if connect:
        console.print(adb.connect(connect))
        serial = serial or (connect if ":" in connect else f"{connect}:5555")
    serial = serial or _pick_device(adb)
    state = {d.serial: d.state for d in adb.devices()}.get(serial)
    if state != "device":
        raise AdbError(
            f"device {serial} is {state or 'not connected'}"
            + (": accept the USB debugging prompt on the device" if state == "unauthorized" else "")
        )
    return serial


@app.command()
def collect(
    serial: Annotated[
        str | None, typer.Option("--serial", "-s", help="Device serial (see 'ala devices').")
    ] = None,
    connect: Annotated[
        str | None, typer.Option(help="First run 'adb connect HOST[:PORT]' (Wi-Fi debugging).")
    ] = None,
    out: Annotated[
        Path | None,
        typer.Option("--out", "-o", help="Folder to write to (default: logs/<model>_<date-time>)."),
    ] = None,
    dumpsys: Annotated[
        str, typer.Option(help="Comma-separated dumpsys services ('none' for none).")
    ] = ",".join(COLLECT_DUMPSYS),
    bugreport: Annotated[
        bool, typer.Option("--bugreport/--no-bugreport", help="Also take a bugreport (slow).")
    ] = False,
    analyze_after: Annotated[
        bool, typer.Option("--analyze", help="Analyze the collected logs and write report.html.")
    ] = False,
) -> None:
    """Collect logs from a device into a folder (read-only): logcat, dmesg, getprop, dumpsys."""
    from ala.live import Adb, AdbError
    from ala.live.collect import Step, default_folder
    from ala.live.collect import collect as run_collect

    adb = Adb()
    try:
        serial = _ready_serial(adb, serial, connect)
        model = parse_getprop(adb.getprop(serial)).get("ro.product.model")
    except AdbError as exc:
        err.print(f"[red]{exc}[/red]")
        raise typer.Exit(EXIT_NO_INPUT) from None
    services = [s.strip() for s in dumpsys.split(",") if s.strip() and s.strip() != "none"]
    folder = out or default_folder(Path("logs"), serial, model, datetime.now())
    console.print(f"Collecting from [bold]{serial}[/bold] ({model or 'unknown model'}) to {folder}")

    def started(name: str) -> None:
        hint = " (this takes a few minutes)" if name == "bugreport" else ""
        console.print(f"  {name}...{hint}", end="\r" if not hint else "\n")

    def done(step: Step) -> None:
        if step.ok:
            console.print(f"  [green]ok[/green]    {step.name:28} {step.bytes / 1024:10,.0f} KB")
        else:
            reason = (step.error or "").splitlines()[0][:90] if step.error else ""
            console.print(f"  [yellow]skip[/yellow]  {step.name:28} {reason}")

    try:
        result = run_collect(adb, serial, folder, services, bugreport, done, started)
    except AdbError as exc:  # invalid --dumpsys
        raise typer.BadParameter(str(exc)) from None
    ok = [s for s in result.steps if s.ok]
    console.print(f"Saved {len(ok)} of {len(result.steps)} items to [bold]{folder}[/bold]")
    if not any(s.ok for s in result.steps if s.name == "logcat"):
        err.print("[red]logcat could not be collected[/red]")
        raise typer.Exit(EXIT_NO_INPUT)
    # A bugreport already holds logcat, dmesg, getprop and all dumpsys: analyze it alone.
    taken = [s for s in ok if s.name == "bugreport" and s.file]
    targets = [folder / taken[0].file] if taken and taken[0].file else [folder]
    report = folder / "report.html"
    if analyze_after:
        analyze(targets, output=report)
    else:
        quoted = " ".join(f'"{t}"' for t in targets)
        console.print(f'Analyze with: ala analyze {quoted} -o "{report}"')


@app.command()
def serve(
    host: Annotated[str, typer.Option(help="Interface to bind.")] = "127.0.0.1",
    port: Annotated[int, typer.Option(help="Port to listen on.")] = 8000,
    reload: Annotated[bool, typer.Option(help="Auto-reload on code changes (dev).")] = False,
    open_browser: Annotated[
        bool, typer.Option("--open/--no-open", help="Open the web UI in the browser.")
    ] = True,
    rules: RulesOption = None,
    baseline: Annotated[
        Path | None,
        typer.Option(
            "--baseline",
            help="Known-problems file shown and edited in the UI (default: ALA_HOME/known.yaml).",
        ),
    ] = None,
) -> None:
    """Start the local web UI / API server."""
    import threading
    import webbrowser

    import uvicorn

    rule_set = _use_rules(rules)
    console.print(f"{len(rule_set)} YAML rules loaded.")
    if baseline is not None:
        _load_baseline(baseline) if baseline.exists() else None
        os.environ["ALA_BASELINE"] = str(baseline.resolve())
    from ala.api.app import default_baseline_path

    console.print(f"Known problems: {default_baseline_path()}")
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


testlab_app = typer.Typer(
    help="Results of Google test suites (CTS, VTS, CATBox): import, show, compare "
    "(docs/CTS_VTS.md).",
    no_args_is_help=True,
)
app.add_typer(testlab_app, name="testlab")


def _load_run(ref: str) -> tuple[str, TestRun]:
    """A stored run id, or a test_result.xml / results zip / folder read without importing."""
    from ala.testlab import ResultError, RunStore, parse_path

    path = Path(ref)
    try:
        if path.exists():
            return parse_path(path)
        return ref, RunStore().load(ref)
    except ResultError as exc:
        err.print(f"[red]{exc}[/red]")
        raise typer.Exit(EXIT_NO_INPUT) from None


def _print_run(
    name: str, run: TestRun, links: dict[str, list[dict[str, Any]]] | None = None
) -> None:
    s, b = run.summary, run.build
    suite = " ".join(filter(None, [run.suite.get("name"), run.suite.get("version")])) or "?"
    console.print(f"[bold]{suite}[/bold] plan {run.suite.get('plan', '?')} · {name}")
    if b:
        console.print(
            f"Device: {b.get('build_model', '?')} · {b.get('build_type', '?')} · "
            f"{b.get('build_fingerprint', '')}"
        )
    console.print(
        f"Tests: {s.get('tests', 0)} · [green]pass {s.get('pass', 0)}[/green] · "
        f"[red]failed {s.get('failed', 0)}[/red] · ignored {s.get('ignored', 0)} · "
        f"not applicable {s.get('assumption_failure', 0)} · incomplete {s.get('incomplete', 0)} · "
        f"modules done {s.get('modules_done', 0)}/{s.get('modules_total', 0)}"
    )
    table = Table(title="Modules", title_justify="left", show_edge=False)
    for col in ("Module", "ABI", "Passed", "Failed", "Done", "Time"):
        table.add_column(col, justify="left" if col in ("Module", "ABI", "Done") else "right")
    for m in sorted(run.modules, key=lambda m: (m.done, -m.failed, m.name)):
        table.add_row(
            escape(m.name),  # "Module[instant]" is not rich markup
            m.abi,
            f"{m.passed}/{m.total}",
            f"[red]{m.failed}[/red]" if m.failed else "0",
            "yes" if m.done else f"[red]no[/red] {(m.reason or {}).get('message', '')[:60]}",
            f"{m.runtime_ms / 1000:.0f} s",
        )
    console.print(table)
    for f in run.failures[:50]:
        console.print(
            f"[red]{f.status:10}[/red] "
            + escape(f"{f.module} {f.test_case.rsplit('.', 1)[-1]}#{f.test}")
        )
        if f.message:
            console.print(f"           [dim]{escape(f.message[:150])}[/dim]")
        for lf in f.logs:
            if lf.stored:
                console.print(f"           [dim]{lf.kind}: {lf.stored}[/dim]")
        for hit in (links or {}).get(f.key, [])[:5]:
            console.print(f"           log: {hit['severity']} {escape(hit['title'])}")
    if len(run.failures) > 50:
        console.print(f"… and {len(run.failures) - 50} more failures")


@testlab_app.command("import")
def lab_import(
    paths: Annotated[
        list[Path],
        typer.Argument(
            exists=True,
            help="Results zip, test_result.xml or results folder, plus optional logs folders/zips.",
        ),
    ],
    analyze_logs: Annotated[
        bool, typer.Option("--analyze/--no-analyze", help="Analyze the failures' logs.")
    ] = True,
) -> None:
    """Import a test run (CTS, VTS, CATBox ...) so it can be viewed in the UI and compared."""
    from ala.api.sessions import SessionManager
    from ala.testlab import ResultError, RunStore, link_findings

    store = RunStore()
    try:
        run_id, run = store.import_paths(paths)
    except ResultError as exc:
        err.print(f"[red]{exc}[/red]")
        raise typer.Exit(EXIT_NO_INPUT) from None
    links: dict[str, list[dict[str, Any]]] = {}
    logs = store.log_files(run_id)
    if analyze_logs and logs:
        manager = SessionManager()
        with console.status(f"Analyzing {len(logs)} log file(s) of failed tests…"):
            session = manager.analyze_paths(logs, kind="testlab", wait=True)
        store.set_session(run_id, session.id)
        links = link_findings(run, session.report())
        manager.close_all()
    _print_run(run_id, run, links)
    linked = sum(1 for f in run.failures if any(lf.stored for lf in f.logs))
    console.print(
        f"Imported as [bold]{run_id}[/bold]; logs found for {linked} of "
        f"{len(run.failures)} failures."
    )


@testlab_app.command("list")
def lab_list() -> None:
    """Imported test runs, newest first."""
    from ala.testlab import RunStore

    runs = RunStore().list()
    if not runs:
        console.print("No test runs imported yet: ala testlab import <results zip>")
        return
    table = Table(show_edge=False)
    for col in ("Run", "Suite", "Device", "Started", "Pass", "Failed", "Modules"):
        table.add_column(col)
    for r in runs:
        s = r["summary"]
        table.add_row(
            r["id"],
            f"{r['suite'].get('name', '?')} {r['suite'].get('version', '')}",
            r["device"],
            r["start"] or "",
            str(s.get("pass", 0)),
            str(s.get("failed", 0)),
            f"{s.get('modules_done', 0)}/{s.get('modules_total', 0)}",
        )
    console.print(table)


@testlab_app.command("show")
def lab_show(
    run: Annotated[
        str, typer.Argument(help="Run id (ala testlab list) or a result file/zip/folder.")
    ],
) -> None:
    """Summary, modules and failures of one run."""
    name, loaded = _load_run(run)
    _print_run(name, loaded)


@testlab_app.command("compare")
def lab_compare(
    base: Annotated[str, typer.Argument(help="Earlier run: id or result file/zip/folder.")],
    new: Annotated[str, typer.Argument(help="Later run: id or result file/zip/folder.")],
    fail_on_new: Annotated[
        bool, typer.Option("--fail-on-new", help="Exit with code 1 if a test newly fails.")
    ] = False,
) -> None:
    """Test by test: new failures, fixed tests, tests failing in both runs."""
    from ala.testlab import compare_runs

    _, a = _load_run(base)
    _, b = _load_run(new)
    data = compare_runs(a, b)
    console.print(" · ".join(f"{k.replace('_', ' ')}: {v}" for k, v in data["summary"].items()))
    style = {"new_failure": "red", "fixed": "green", "still_failing": "yellow"}
    table = Table(show_edge=False)
    for col in ("Change", "Module", "Test", "Base", "New"):
        table.add_column(col)
    for r in data["rows"][:200]:
        st = style.get(r["change"], "dim")
        table.add_row(
            f"[{st}]{r['change'].replace('_', ' ')}[/{st}]",
            f"{r['module']} {r['abi']}",
            r["test"],
            r["base_status"] or "-",
            r["new_status"] or "-",
        )
    console.print(table)
    if fail_on_new and data["summary"]["new_failure"]:
        raise typer.Exit(EXIT_FINDINGS)


def _lab() -> Any:
    from ala.api.sessions import SessionManager
    from ala.testlab import RunStore
    from ala.testlab.lab import TestLab

    manager = SessionManager()

    def analyze(paths: list[Path]) -> str | None:
        session = manager.analyze_paths(paths, kind="testlab", wait=True)
        return session.id

    return TestLab(RunStore(), analyze_logs=analyze)


def _follow(job: Any) -> None:
    """Print a job's output as it comes, until it ends."""
    import time

    shown = 0
    while True:
        status = job.status(tail=0)
        lines = status["lines"]
        total = status["line_count"]
        new = lines[len(lines) - (total - shown) :] if total > shown else []
        for line in new:
            console.print(line, markup=False, highlight=False)
        shown = total
        if not job.active:
            break
        time.sleep(0.5)
    job.join()


@testlab_app.command("host")
def lab_host() -> None:
    """Is the Linux host (WSL) ready to run Tradefed: Java, adb, devices, installed suites."""
    status = _lab().status(refresh=True)
    console.print(
        f"Host: {status.get('platform', '?')} {status.get('distro') or ''} · "
        + ("[green]ready[/green]" if status.get("ok") else "[red]not ready[/red]")
    )
    for key in ("java", "adb", "adb_server_socket"):
        console.print(f"  {key}: {status.get(key) or '-'}")
    console.print(f"  devices: {', '.join(status.get('devices', [])) or '-'}")
    console.print(f"  allowed targets: {', '.join(status.get('targets', [])) or '-'}")
    for s in status.get("catalog", []):
        state = "[green]installed[/green]" if s["installed"] else f"{s['size_mb']:,} MB to download"
        console.print(f"  suite {s['id']}: {s['name']} {s['version']} · {state}")
    for problem in status.get("problems", []):
        err.print(f"[red]{problem}[/red]")
    if not status.get("ok"):
        raise typer.Exit(EXIT_NO_INPUT)


@testlab_app.command("download")
def lab_download(
    suite_id: Annotated[
        str, typer.Argument(help="Suite id, e.g. cts-14 (see 'ala testlab host').")
    ],
) -> None:
    """Download and unpack a prebuilt suite from dl.google.com on the Linux host."""
    from ala.testlab.jobs import JobError

    try:
        job = _lab().download(suite_id)
    except JobError as exc:
        err.print(f"[red]{exc}[/red]")
        raise typer.Exit(EXIT_NO_INPUT) from None
    console.print(f"[dim]$ {job.command}[/dim]")
    _follow(job)
    if job.state != "done":
        err.print(f"[red]Download {job.state}: {job.error or ''}[/red]")
        raise typer.Exit(EXIT_NO_INPUT)


@testlab_app.command("run")
def lab_run(
    module: Annotated[
        str, typer.Option("--module", "-m", help="Module, e.g. CtsGestureTestCases.")
    ],
    serial: Annotated[
        str, typer.Option("--serial", "-s", help="Emulator serial, e.g. emulator-5554.")
    ],
    suite_id: Annotated[str, typer.Option("--suite", help="Suite id.")] = "cts-14",
    test: Annotated[
        str | None, typer.Option("--test", "-t", help="One test: <Class>#<method>.")
    ] = None,
    bugreport: Annotated[
        bool, typer.Option("--bugreport", help="Also take a bugreport for each failure.")
    ] = False,
) -> None:
    """Run one module (or one test) with Tradefed on an emulator, then import the result.

    Tradefed installs apps and changes settings on the device, so only emulators (or devices
    listed in ALA_TESTLAB_DEVICES) are accepted.
    """
    from ala.testlab.jobs import JobError

    lab = _lab()
    try:
        job = lab.run(suite_id, serial, module, test, bugreport)
    except JobError as exc:
        err.print(f"[red]{exc}[/red]")
        raise typer.Exit(EXIT_NO_INPUT) from None
    console.print(f"[dim]$ {job.command}[/dim]")
    _follow(job)
    run_id = job.result.get("run_id")
    if job.state != "done" or not run_id:
        err.print(f"[red]Run {job.state}: {job.error or ''}[/red]")
        raise typer.Exit(EXIT_NO_INPUT)
    from ala.testlab import link_findings
    from ala.testlab.store import RunStore

    loaded = RunStore().load(run_id)
    links: dict[str, list[dict[str, Any]]] = {}
    session_id = job.result.get("session_id")
    if session_id:
        from ala.api.sessions import SessionManager

        links = link_findings(loaded, SessionManager().get(session_id).report())
    _print_run(run_id, loaded, links)
    console.print(f"Imported as [bold]{run_id}[/bold] (ala testlab show {run_id}).")


@testlab_app.command("retry")
def lab_retry(
    run: Annotated[str, typer.Argument(help="Run id with failures (ala testlab list).")],
    serial: Annotated[str, typer.Option("--serial", "-s", help="Emulator serial.")],
    bugreport: Annotated[
        bool, typer.Option("--bugreport", help="Also take a bugreport for each failure.")
    ] = False,
) -> None:
    """Run again only the failed tests of a run; tells flaky tests from reproducible ones."""
    from ala.testlab import ResultError
    from ala.testlab.jobs import JobError

    lab = _lab()
    try:
        job = lab.retry(run, serial, bugreport)
    except (JobError, ResultError) as exc:
        err.print(f"[red]{exc}[/red]")
        raise typer.Exit(EXIT_NO_INPUT) from None
    console.print(f"[dim]$ {job.command}[/dim]")
    _follow(job)
    outcome = job.result.get("retry")
    if job.state != "done" or outcome is None:
        err.print(f"[red]Retry {job.state}: {job.error or ''}[/red]")
        raise typer.Exit(EXIT_NO_INPUT)
    console.print(
        f"[green]Passed this time (flaky): {len(outcome['flaky'])}[/green] · "
        f"[red]failed again: {len(outcome['failed_again'])}[/red] · "
        f"not run: {len(outcome['not_run'])}"
    )
    for name in outcome["flaky"]:
        console.print(f"  [green]flaky[/green]  {escape(name)}")
    for name in outcome["failed_again"]:
        console.print(f"  [red]again[/red]  {escape(name)}")
    console.print(f"Retry imported as [bold]{job.result['run_id']}[/bold].")


@testlab_app.command("lessons")
def lab_lessons() -> None:
    """Guided lessons and which are done (checked against the imported runs)."""
    from ala.testlab import RunStore
    from ala.testlab.lessons import LessonProgress

    for lesson in LessonProgress().status(RunStore().list()):
        mark = "[green]done[/green]" if lesson["done"] else "[dim]todo[/dim]"
        console.print(f"{mark}  [bold]{lesson['title']}[/bold]: {lesson['goal']}")
        if not lesson["done"]:
            for step in lesson["steps"]:
                console.print(f"        - {step}")


@testlab_app.command("hals")
def lab_hals(
    serial: Annotated[str, typer.Option("--serial", "-s", help="Device serial.")],
    car_only: Annotated[bool, typer.Option("--car", help="Only car HALs.")] = False,
) -> None:
    """The device's HALs as VTS would test them (read-only: service list, lshal)."""
    from ala.live import Adb, AdbError
    from ala.testlab.hals import parse_hals

    try:
        services, hidl = Adb().hals(serial)
    except AdbError as exc:
        err.print(f"[red]{exc}[/red]")
        raise typer.Exit(EXIT_NO_INPUT) from None
    hals = [h for h in parse_hals(services, hidl) if h.car or not car_only]
    table = Table(show_edge=False)
    for col in ("Kind", "HAL", "VTS module (by convention)"):
        table.add_column(col)
    for h in hals:
        table.add_row(h.kind, ("[bold]" if h.car else "") + escape(h.name), h.vts_module)
    console.print(table)
    console.print(f"{len(hals)} HAL(s). VTS is not published prebuilt: it is built from AOSP.")
