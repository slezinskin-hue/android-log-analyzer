"""Input handling: archive extraction, encoding and format detection."""

from ala.ingest.detect import Detection, detect, detect_lines
from ala.ingest.source import InputSource, expand_inputs, open_text, sniff_encoding

__all__ = [
    "Detection",
    "InputSource",
    "detect",
    "detect_lines",
    "expand_inputs",
    "open_text",
    "sniff_encoding",
]
