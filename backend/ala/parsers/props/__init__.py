"""getprop output parser."""

from __future__ import annotations

import re


def parse_getprop(output: str) -> dict[str, str]:
    """Parse ``getprop`` output: ``[key]: [value]`` per line."""
    props: dict[str, str] = {}
    for m in re.finditer(r"^\[([^\]]+)\]: \[(.*)\]\s*$", output, re.M):
        props[m[1]] = m[2]
    return props
