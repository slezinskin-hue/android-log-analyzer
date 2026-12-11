"""The analysis pipeline: inputs → parse → normalize → store + analyzers → session.

Inputs can be logcat files, dumpsys dumps, kernel logs, tombstones, ANR traces and whole
bugreports (whose sections are routed to the same parsers).
"""

from __future__ import annotations

import heapq
import re
import uuid
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from ala.analyzers import AnalysisContext, Analyzer, default_analyzers
from ala.correlate import correlate
from ala.ingest import detect, detect_lines, expand_inputs, open_text
from ala.ingest.source import InputSource
from ala.model import DumpsysSection, Finding, InputFile, LogEntry, Session, SourceKind
from ala.normalize import Normalizer
from ala.parsers.anr import parse_traces
from ala.parsers.bugreport import BugreportSection, index_bugreport
from ala.parsers.dumpsys import parse_section, split_dumpsys
from ala.parsers.kernel import parse_dmesg
from ala.parsers.logcat import LogcatParser, ParseStats
from ala.parsers.props import parse_getprop
from ala.parsers.tombstone import Tombstone, java_report_entries, parse_tombstone
from ala.store import Store

UNKNOWN_NOTE = "unrecognized file format"
BUGREPORT_LOGCAT_DEFAULT_FORMAT = "threadtime-uid"

ProgressCallback = Callable[[str, int], None]  # (input name, lines parsed so far)


@dataclass(slots=True)
class AnalysisResult:
    session: Session
    store: Store

    def close(self) -> None:
        self.store.close()


def analyze(
    paths: Iterable[Path],
    *,
    year: int | None = None,
    db_path: Path | None = None,
    analyzers: list[Analyzer] | None = None,
    progress: ProgressCallback | None = None,
) -> AnalysisResult:
    sources = expand_inputs(paths)
    session = Session(id=uuid.uuid4().hex[:12])
    store = Store(db_path)
    try:
        pipeline = _Pipeline(session, store, year, analyzers or default_analyzers(), progress)
        pipeline.run(sources)
    except BaseException:
        store.close()
        raise
    return AnalysisResult(session, store)


@dataclass
class _Pipeline:
    session: Session
    store: Store
    year: int | None
    analyzers: list[Analyzer]
    progress: ProgressCallback | None
    tombstones: list[Tombstone] = field(default_factory=list)
    anr_traces: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.by_tag: dict[str, list[Analyzer]] = defaultdict(list)
        self.for_all: list[Analyzer] = []
        for a in self.analyzers:
            if a.tag_filter is None:
                self.for_all.append(a)
            else:
                for tag in a.tag_filter:
                    self.by_tag[tag].append(a)
        self.parser = LogcatParser()
        self.normalizer = Normalizer(year=self.year)
        self.writer = self.store.writer()
        self.consumed = 0

    # -- driver ----------------------------------------------------------------------------

    def run(self, sources: list[InputSource]) -> None:
        for src in sources:
            det = detect(src)
            info = InputFile(
                path=src.name,
                kind=det.kind,
                format=det.format,
                encoding=det.encoding,
                size_bytes=src.size,
            )
            self.session.inputs.append(info)
            kind = det.kind
            if kind is SourceKind.LOGCAT and det.format:
                self._logcat_file(src, det.encoding, det.format, info)
            elif kind is SourceKind.DUMPSYS:
                self._dumpsys_file(src, det.encoding, det.format, info)
            elif kind is SourceKind.BUGREPORT:
                self._bugreport(src, det.encoding, info)
            elif kind is SourceKind.KERNEL:
                self._kernel_file(src, det.encoding, info)
            elif kind is SourceKind.TOMBSTONE:
                self._tombstone_file(src, det.encoding, info)
            elif kind is SourceKind.ANR_TRACES:
                self._traces_file(src, det.encoding, info)
            else:
                info.note = UNKNOWN_NOTE
        self._finish()

    def _finish(self) -> None:
        n, s = self.normalizer, self.session
        self.writer.close()
        n.finish()
        self.store.apply_process_names(n.pid_names)
        s.boots = n.boots
        s.clock_jumps = n.clock_jumps
        s.clock = n.clock
        s.start_ts_ns = n.start_ts_ns
        s.end_ts_ns = n.end_ts_ns
        s.entry_count = n.entry_count

        ctx = AnalysisContext(
            session=s, store=self.store, tombstones=self.tombstones, anr_traces=self.anr_traces
        )
        findings: list[Finding] = []
        for a in self.analyzers:
            findings.extend(a.finalize(ctx))
        s.findings = merge_findings(findings)
        s.timeline = sorted(ctx.timeline, key=lambda ev: ev.ts_ns)
        correlate(s)

    # -- entries ---------------------------------------------------------------------------

    def consume(self, entries: Iterable[LogEntry], name: str) -> None:
        normalizer, writer = self.normalizer, self.writer
        by_tag, for_all, nobody = self.by_tag, self.for_all, ()
        for entry in entries:
            normalizer.process(entry)
            writer.add(entry)
            for a in by_tag.get(entry.tag, nobody):
                a.feed(entry)
            for a in for_all:
                a.feed(entry)
            self.consumed += 1
            if self.progress is not None and self.consumed % 100_000 == 0:
                self.progress(name, self.consumed)

    def _raw_section(self, name: str, text: str, source_file: str, first_line: int) -> None:
        """Keep a non-dumpsys text (tombstone, traces) browsable and usable as evidence."""
        self._add_section(
            DumpsysSection(
                service=name,
                raw_text=text.rstrip("\n"),
                source_file=source_file,
                start_line=first_line,
                end_line=first_line + max(0, _line_count(text) - 1),
            )
        )

    def _add_section(self, section: DumpsysSection) -> None:
        parse_section(section)
        self.session.dumpsys.append(section)
        self.store.add_dumpsys(section)

    # -- single-kind files -----------------------------------------------------------------

    def _logcat_file(self, src: InputSource, encoding: str, fmt: str, info: InputFile) -> None:
        self.normalizer.start_file(src.mtime)
        stats = ParseStats()
        with open_text(src, encoding) as fh:
            self.consume(self.parser.parse(fh, src.name, fmt, stats), src.name)
        _fill_stats(info, stats)

    def _dumpsys_file(
        self, src: InputSource, encoding: str, service: str | None, info: InputFile
    ) -> None:
        text = _read(src, encoding)
        default = None if service in (None, "full") else service
        sections = split_dumpsys(text, src.name, default_service=default)
        for section in sections:
            self._add_section(section)
        info.lines_total = info.lines_parsed = _line_count(text)
        services = sorted({s.service for s in sections})
        info.note = f"dumpsys: {', '.join(services[:8])}" + (" …" if len(services) > 8 else "")

    def _kernel_file(self, src: InputSource, encoding: str, info: InputFile) -> None:
        with open_text(src, encoding) as fh:
            numbered = ((n, line.rstrip("\r\n")) for n, line in enumerate(fh, 1))
            before = self.consumed
            self.consume(parse_dmesg(numbered, src.name), src.name)
        info.lines_parsed = self.consumed - before
        info.lines_total = info.lines_parsed

    def _tombstone_file(self, src: InputSource, encoding: str, info: InputFile) -> None:
        text = _read(src, encoding)
        tomb = parse_tombstone(text, src.name)
        info.lines_total = _line_count(text)
        self._raw_section(f"crash report {src.file_name}", text, src.name, 1)
        if tomb is not None:
            self.tombstones.append(tomb)
            info.lines_parsed = info.lines_total
            info.note = f"native crash of {tomb.name or tomb.pid} ({tomb.signal or '?'})"
            return
        # Crash reporters also write ANR thread dumps and Java crashes in the same wrapper.
        procs = parse_traces(text, src.name)
        if procs:
            self._add_traces(procs, from_anr=True, subject=_anr_subject(text))
            info.format, info.lines_parsed = "traces", info.lines_total
            info.note = (
                f"ANR traces of {', '.join(sorted({p['process'] or str(p['pid']) for p in procs}))}"
            )
            return
        entries = java_report_entries(text, src.name, self.parser.new_group())
        if entries:
            self.consume(entries, src.name)
            info.format, info.lines_parsed = "java crash", len(entries)
            info.note = f"Java crash report ({entries[2].message if len(entries) > 2 else '?'})"
            return
        info.note = "no crash report found"

    def _traces_file(self, src: InputSource, encoding: str, info: InputFile) -> None:
        text = _read(src, encoding)
        procs = self._add_traces(parse_traces(text, src.name), True, _anr_subject(text))
        self._raw_section(f"ANR traces {src.file_name}", text, src.name, 1)
        info.lines_total = info.lines_parsed = _line_count(text)
        info.note = (
            f"ANR traces of {', '.join(sorted({p['process'] or str(p['pid']) for p in procs}))}"
        )

    def _add_traces(
        self, procs: list[dict[str, Any]], from_anr: bool, subject: str | None = None
    ) -> list[dict[str, Any]]:
        """Keep thread dumps; ``from_anr`` marks dumps taken because of an ANR (not, e.g., the
        bugreport's "VM TRACES JUST NOW" snapshot).

        An ANR file holds the process that stopped responding (named in its "Subject:" line,
        else the first dump) and, only as context, system_server, surfaceflinger, ... A frozen
        app may have no dump at all, so with a subject only a dump it names counts.
        """
        known = {(p["pid"], p["time"]): p for p in self.anr_traces}
        for i, p in enumerate(procs):
            if subject is not None:
                name = p.get("process") or ""
                p["from_anr"] = from_anr and bool(name) and _names_process(subject, name)
            else:
                p["from_anr"] = from_anr and i == 0
            twin = known.get((p["pid"], p["time"]))
            if twin is None:  # traces.txt in the bugreport and anr_* files hold the same dump
                self.anr_traces.append(p)
                known[(p["pid"], p["time"])] = p
            elif from_anr:
                twin["from_anr"] = True
        return procs

    # -- bugreport -------------------------------------------------------------------------

    def _bugreport(self, src: InputSource, encoding: str, info: InputFile) -> None:
        # Read once: sections are visited out of order (logcat buffers are merged by time).
        # Line by line, so the whole text is never held as one string next to its lines.
        with open_text(src, encoding) as fh:
            all_lines = [line.rstrip("\r\n") for line in fh]
        index = index_bugreport(all_lines)
        reference = _parse_dumpstate_time(index.info.get("dumpstate_time"))
        self.normalizer.start_file(src.mtime, reference=reference)
        device = self.session.device
        device.build_fingerprint = device.build_fingerprint or index.info.get("build_fingerprint")
        device.kernel_version = device.kernel_version or index.info.get("kernel")
        info.lines_total = index.total_lines

        counts: dict[str, int] = defaultdict(int)
        logcat = index.of_kind("logcat")
        # When logcat already carries the kernel buffer, a dmesg-style KERNEL LOG repeats it.
        kernel_in_logcat = any(
            _BUFFER_START.match(all_lines[n - 1]) and "of kernel" in all_lines[n - 1]
            for section in logcat
            if " -L" not in f" {section.command}"
            for n in range(section.start_line, min(section.end_line, len(all_lines)) + 1)
        )
        if logcat:
            stats = ParseStats()
            self.consume(self._merged_logcat(src.name, all_lines, logcat, stats), src.name)
            _fill_stats(info, stats)
            counts["logcat"] = len(logcat)
        for section in index.sections:
            kind = section.kind
            if kind == "logcat":
                continue
            counts[kind] += 1
            lines = _slice(all_lines, section)
            if kind == "kernel" and (
                not kernel_in_logcat or section.title.upper().startswith("LAST KMSG")
            ):
                self.consume(parse_dmesg(lines, src.name), src.name)
                continue
            text = "\n".join(line for _, line in lines)
            if kind == "props":
                _apply_props(self.session, parse_getprop(text))
            elif kind == "dumpsys":
                time = index.info.get("dumpstate_time")
                for part in split_dumpsys(text, src.name, first_line=section.start_line):
                    part.time = part.time or time
                    self._add_section(part)
                continue
            elif kind == "anr":
                at_anr = (
                    "AT LAST ANR" in section.title.upper() or "/data/anr/anr_" in section.command
                )
                self._add_traces(
                    parse_traces(text, src.name, section.start_line), at_anr, _anr_subject(text)
                )
            elif kind == "tombstone":
                tomb = parse_tombstone(text, src.name, section.start_line)
                if tomb is not None:
                    self.tombstones.append(tomb)
            # every section (props included) stays browsable in the dumpsys explorer
            self._add_section(
                DumpsysSection(
                    service=section.name,
                    raw_text=text,
                    source_file=src.name,
                    start_line=section.start_line,
                    end_line=section.end_line,
                    time=index.info.get("dumpstate_time"),
                )
            )
        info.note = "bugreport: " + ", ".join(f"{n} {k}" for k, n in sorted(counts.items()))

    def _merged_logcat(
        self,
        name: str,
        all_lines: list[str],
        sections: list[BugreportSection],
        stats: ParseStats,
    ) -> Iterator[LogEntry]:
        """Entries of all logcat sections, merged by time (main, system, events, ...).

        A section prints its buffers one after another ("beginning of main", "... of kernel",
        ...), each sorted on its own, so every buffer becomes its own stream for the merge.
        A buffer already read from an earlier section is skipped: since Android 14 the
        kernel buffer is both in SYSTEM LOG and in KERNEL LOG (logcat -b kernel), and reading
        it twice doubled every kernel event and looked like an extra boot. LAST LOGCAT (-L,
        the previous boot) is kept apart from the current boot's buffers.
        """
        streams = []
        seen: set[tuple[bool, str]] = set()
        for section in sections:
            if " -S" in f" {section.command}":  # LOG STATISTICS: a table, not log lines
                continue
            previous_boot = " -L" in f" {section.command}"
            if previous_boot:
                self.session.previous_boot_logs.append((name, section.start_line, section.end_line))
            numbered = _slice(all_lines, section)
            det = detect_lines([line for _, line in numbered[:200]])
            fmt = det.format if det.kind is SourceKind.LOGCAT and det.format else None
            if fmt is None or fmt == "long":
                fmt = BUGREPORT_LOGCAT_DEFAULT_FORMAT
            for buffer, part in _split_buffers(numbered):
                key = (previous_boot, buffer)
                if buffer and key in seen:
                    continue
                seen.add(key)
                feeder = self.parser.feeder(name, fmt, stats)
                streams.append(_feed(feeder.feed, part))
        return heapq.merge(*streams, key=_sort_key)


def _feed(
    feed: Callable[[str, int], LogEntry | None], lines: Iterable[tuple[int, str]]
) -> Iterator[LogEntry]:
    for n, line in lines:
        entry = feed(line, n)
        if entry is not None:
            yield entry


_BUFFER_START = re.compile(r"^-{9} beginning of (\S+)")


def _split_buffers(
    numbered: list[tuple[int, str]],
) -> list[tuple[str, list[tuple[int, str]]]]:
    """Cut a logcat dump at its "--------- beginning of <buffer>" lines (marker kept)."""
    parts: list[tuple[str, list[tuple[int, str]]]] = [("", [])]
    for n, line in numbered:
        m = _BUFFER_START.match(line)
        if m:
            parts.append((m.group(1), []))
        parts[-1][1].append((n, line))
    return [(buffer, lines) for buffer, lines in parts if lines]


def _sort_key(entry: LogEntry) -> str:
    # "MM-DD HH:MM:SS.mmm" and "YYYY-MM-DD ..." both sort as text within one section's format
    return entry.ts_raw


def _slice(all_lines: list[str], section: BugreportSection) -> list[tuple[int, str]]:
    """(line number, text) pairs of one bugreport section."""
    end = min(section.end_line, len(all_lines))
    return [(n, all_lines[n - 1]) for n in range(section.start_line, end + 1)]


def _apply_props(session: Session, props: dict[str, str]) -> None:
    d = session.device
    d.build_fingerprint = d.build_fingerprint or props.get("ro.build.fingerprint")
    d.manufacturer = d.manufacturer or props.get("ro.product.manufacturer")
    d.model = d.model or props.get("ro.product.model")
    d.android_version = d.android_version or props.get("ro.build.version.release")
    sdk = props.get("ro.build.version.sdk", "")
    d.sdk_int = d.sdk_int or (int(sdk) if sdk.isdigit() else None)
    d.timezone = d.timezone or props.get("persist.sys.timezone")


def _parse_dumpstate_time(text: str | None) -> datetime | None:
    if not text:
        return None
    try:
        return datetime.strptime(text[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def _read(src: InputSource, encoding: str) -> str:
    with open_text(src, encoding) as fh:
        return fh.read()


def _line_count(text: str) -> int:
    return text.count("\n") + (1 if text and not text.endswith("\n") else 0)


def _fill_stats(info: InputFile, stats: ParseStats) -> None:
    info.lines_total = max(info.lines_total, stats.lines_total)
    info.lines_parsed = stats.parsed
    info.lines_continuation = stats.continuation
    info.lines_skipped = stats.skipped + stats.separators


def merge_findings(findings: list[Finding]) -> list[Finding]:
    """Fold findings with the same id together; most severe and most frequent first."""
    merged: dict[str, Finding] = {}
    for f in findings:
        existing = merged.get(f.id)
        if existing is None:
            merged[f.id] = f
        else:
            existing.merge(f)
    return sorted(
        merged.values(),
        key=lambda f: (-f.severity, f.first_ts_ns is None, f.first_ts_ns or 0, f.title),
    )


def _anr_subject(text: str) -> str | None:
    """The "Subject: ..." line an ANR file starts with (Android 11+), if any."""
    for line in text.splitlines()[:5]:
        if line.startswith("Subject: "):
            return line[len("Subject: ") :]
    return None


def _names_process(subject: str, process: str) -> bool:
    # "Input dispatching timed out (4510d07 com.example/com.example.Main (server) ..."
    return re.search(rf"(?<![\w.]){re.escape(process)}(?![\w.])", subject) is not None
