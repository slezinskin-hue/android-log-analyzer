"""Turning user-supplied paths into readable text streams.

Handles directories, ``.gz`` and ``.zip`` archives, rotated logcat files and text encodings
(including UTF-16, which PowerShell 5 produces for ``adb logcat > file``).
"""

from __future__ import annotations

import gzip
import io
import re
import zipfile
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, TextIO

SNIFF_BYTES = 64 * 1024


@dataclass(frozen=True, slots=True)
class InputSource:
    """One logical input file, possibly inside an archive."""

    path: Path
    member: str | None = None  # entry name inside a .zip
    size: int = 0
    mtime: float | None = None

    @property
    def name(self) -> str:
        """Display name, e.g. ``logs.zip!logcat.txt``."""
        return f"{self.path}!{self.member}" if self.member else str(self.path)

    @property
    def file_name(self) -> str:
        return Path(self.member).name if self.member else self.path.name


def expand_inputs(paths: Iterable[Path]) -> list[InputSource]:
    """Expand directories and archives into individual input sources."""
    sources: list[InputSource] = []
    for path in paths:
        files = sorted(p for p in path.rglob("*") if p.is_file()) if path.is_dir() else [path]
        for file in files:
            sources.extend(_expand_file(file))
    return order_rotated(sources)


def _expand_file(path: Path) -> list[InputSource]:
    stat = path.stat()
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as zf:
            members = [
                InputSource(path, info.filename, info.file_size, stat.st_mtime)
                for info in zf.infolist()
                if not info.is_dir() and not _skip_member(info.filename)
            ]
        return order_rotated(members)
    return [InputSource(path, None, stat.st_size, stat.st_mtime)]


# Archive members that are never text logs (bugreport zips carry protos, screenshots, ...).
_SKIP_SUFFIXES = (".proto", ".pb", ".png", ".jpg", ".jpeg", ".zip", ".bin", ".apk", ".so", ".db")
_SKIP_NAMES = frozenset({"version.txt", "main_entry.txt", "dumpstate_log.txt"})


def _skip_member(name: str) -> bool:
    lower = name.lower()
    base = lower.rsplit("/", 1)[-1]
    return (
        lower.endswith(_SKIP_SUFFIXES)
        or lower.startswith("proto/")
        or "/proto/" in lower
        or base in _SKIP_NAMES
    )


_ROTATED = re.compile(r"^(?P<base>.+?)\.(?P<n>\d{1,3})$")


def order_rotated(sources: list[InputSource]) -> list[InputSource]:
    """Put rotated files oldest first: ``logcat.3, logcat.2, logcat.1, logcat``.

    Files that are not part of a rotation keep their relative order.
    """

    def rotation(src: InputSource) -> tuple[str, int] | None:
        m = _ROTATED.match(src.file_name)
        if m:
            return m["base"], int(m["n"])
        return None

    bases = {r[0] for s in sources if (r := rotation(s))}
    if not bases:
        return sources

    def key(indexed: tuple[int, InputSource]) -> tuple[int, int]:
        idx, src = indexed
        r = rotation(src)
        if r is not None:
            first = min(i for i, s in enumerate(sources) if _base_of(s) == r[0])
            return first, -r[1]
        if src.file_name in bases:
            first = min(i for i, s in enumerate(sources) if _base_of(s) == src.file_name)
            return first, 0  # the live file is the newest
        return idx, 0

    return [s for _, s in sorted(enumerate(sources), key=key)]


def _base_of(src: InputSource) -> str:
    m = _ROTATED.match(src.file_name)
    return m["base"] if m else src.file_name


@contextmanager
def open_binary(src: InputSource) -> Iterator[BinaryIO]:
    if src.member is not None:
        with zipfile.ZipFile(src.path) as zf, zf.open(src.member) as fh:
            yield _maybe_gunzip(fh, src.member)  # type: ignore[arg-type]
        return
    with open(src.path, "rb") as fh:
        yield _maybe_gunzip(fh, src.path.name)


def _maybe_gunzip(fh: BinaryIO, name: str) -> BinaryIO:
    if name.endswith(".gz"):
        return gzip.GzipFile(fileobj=fh)  # type: ignore[return-value]
    return fh


def read_head(src: InputSource, size: int = SNIFF_BYTES) -> bytes:
    with open_binary(src) as fh:
        return fh.read(size)


def sniff_encoding(head: bytes) -> str:
    """Pick a text encoding from the first bytes of a file."""
    if head.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    if head.startswith((b"\xff\xfe", b"\xfe\xff")):
        return "utf-16"
    sample = head[:4096]
    if len(sample) >= 4:
        even_zeros = sample[0::2].count(0)
        odd_zeros = sample[1::2].count(0)
        half = len(sample) / 2
        if odd_zeros > 0.3 * half and even_zeros < 0.05 * half:
            return "utf-16-le"
        if even_zeros > 0.3 * half and odd_zeros < 0.05 * half:
            return "utf-16-be"
    return "utf-8"


@contextmanager
def open_text(src: InputSource, encoding: str) -> Iterator[TextIO]:
    """Open a source as text. Undecodable bytes become U+FFFD instead of failing."""
    with open_binary(src) as fh:
        text = io.TextIOWrapper(fh, encoding=encoding, errors="replace", newline=None)
        try:
            yield text
        finally:
            text.detach()


def head_lines(head: bytes, encoding: str, max_lines: int = 500) -> list[str]:
    """Decode the first lines of a file from its first bytes (see ``read_head``)."""
    text = head.decode(encoding, errors="replace")
    lines = text.splitlines()
    if len(head) >= SNIFF_BYTES and lines:
        lines = lines[:-1]  # last line may be cut in half
    return lines[:max_lines]
