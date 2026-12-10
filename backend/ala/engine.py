"""The analysis pipeline: inputs → parse → normalize → store + analyzers → session."""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from ala.analyzers import AnalysisContext, Analyzer, default_analyzers
from ala.ingest import detect, expand_inputs, open_text
from ala.ingest.source import InputSource
from ala.model import Finding, InputFile, Session, SourceKind
from ala.normalize import Normalizer
from ala.parsers.dumpsys import parse_section, split_dumpsys
from ala.parsers.logcat import LogcatParser, ParseStats
from ala.store import Store

PHASE_NOTES = {
    SourceKind.BUGREPORT: "bugreport is not supported yet (phase 4)",
    SourceKind.KERNEL: "kernel log (dmesg) is not supported yet (phase 4)",
}
UNKNOWN_NOTE = "unrecognized file format"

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
        _run(sources, session, store, year, analyzers or default_analyzers(), progress)
    except BaseException:
        store.close()
        raise
    return AnalysisResult(session, store)


def _run(
    sources: list[InputSource],
    session: Session,
    store: Store,
    year: int | None,
    analyzers: list[Analyzer],
    progress: ProgressCallback | None,
) -> None:
    by_tag: dict[str, list[Analyzer]] = defaultdict(list)
    for_all: list[Analyzer] = []
    for a in analyzers:
        if a.tag_filter is None:
            for_all.append(a)
        else:
            for tag in a.tag_filter:
                by_tag[tag].append(a)
    no_one: list[Analyzer] = []

    parser = LogcatParser()
    normalizer = Normalizer(year=year)
    writer = store.writer()

    for src in sources:
        det = detect(src)
        info = InputFile(
            path=src.name,
            kind=det.kind,
            format=det.format,
            encoding=det.encoding,
            size_bytes=src.size,
        )
        session.inputs.append(info)
        if det.kind is SourceKind.DUMPSYS:
            _ingest_dumpsys(src, det.encoding, det.format, info, session, store)
            continue
        if det.kind is not SourceKind.LOGCAT or det.format is None:
            info.note = PHASE_NOTES.get(det.kind, UNKNOWN_NOTE) if det.kind else UNKNOWN_NOTE
            continue

        normalizer.start_file(src.mtime)
        stats = ParseStats()
        with open_text(src, det.encoding) as fh:
            for n, entry in enumerate(parser.parse(fh, src.name, det.format, stats), 1):
                normalizer.process(entry)
                writer.add(entry)
                for a in by_tag.get(entry.tag, no_one):
                    a.feed(entry)
                for a in for_all:
                    a.feed(entry)
                if progress is not None and n % 100_000 == 0:
                    progress(src.name, n)
        info.lines_total = stats.lines_total
        info.lines_parsed = stats.parsed
        info.lines_continuation = stats.continuation
        info.lines_skipped = stats.skipped + stats.separators

    writer.close()
    normalizer.finish()
    store.apply_process_names(normalizer.pid_names)

    session.boots = normalizer.boots
    session.clock_jumps = normalizer.clock_jumps
    session.clock = normalizer.clock
    session.start_ts_ns = normalizer.start_ts_ns
    session.end_ts_ns = normalizer.end_ts_ns
    session.entry_count = normalizer.entry_count

    ctx = AnalysisContext(session=session, store=store)
    findings: list[Finding] = []
    for a in analyzers:
        findings.extend(a.finalize(ctx))
    session.findings = merge_findings(findings)
    session.timeline = sorted(ctx.timeline, key=lambda ev: ev.ts_ns)


def _ingest_dumpsys(
    src: InputSource,
    encoding: str,
    service: str | None,
    info: InputFile,
    session: Session,
    store: Store,
) -> None:
    with open_text(src, encoding) as fh:
        text = fh.read()
    default = None if service in (None, "full") else service
    sections = split_dumpsys(text, src.name, default_service=default)
    for section in sections:
        parse_section(section)
        session.dumpsys.append(section)
        store.add_dumpsys(section)
    info.lines_total = info.lines_parsed = text.count("\n") + (not text.endswith("\n"))
    services = sorted({s.service for s in sections})
    info.note = f"dumpsys: {', '.join(services[:8])}" + (" …" if len(services) > 8 else "")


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
