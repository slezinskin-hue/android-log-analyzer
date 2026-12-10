"""Sanity checks for the fixture library itself (privacy guard)."""

import re
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"

# Anything that looks like real personal data must not be committed.
_FORBIDDEN = {
    # a letter-led domain with a letter TLD, so HAL versions like provider@2.7 do not match
    "email": re.compile(
        r"[\w.+-]+@(?!example\.(com|org)\b)[A-Za-z][\w-]*(?:\.[\w-]+)*\.[A-Za-z]{2,}\b"
    ),
    "phone": re.compile(r"\+\d{2}[\s-]?\d{3}[\s-]?\d{3}[\s-]?\d{3}"),
    "imei": re.compile(r"\bIMEI\W+\d{15}\b", re.IGNORECASE),
}
# Synthetic MACs must use the documentation-style prefix 00:11:22.
_MAC = re.compile(r"\b(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}\b")


def _fixture_files() -> list[Path]:
    return [p for p in FIXTURES.rglob("*") if p.is_file() and p.name != "README.md"]


@pytest.mark.parametrize(
    ("text", "flagged"),
    [
        ("contact jan.kowalski@firma.pl now", True),
        ("user@mail.example.com", True),
        ("dev@example.com", False),
        ("android.hardware.camera.provider@2.7-service", False),
    ],
)
def test_email_guard(text: str, flagged: bool) -> None:
    assert bool(_FORBIDDEN["email"].search(text)) is flagged


def test_fixture_library_not_empty() -> None:
    assert _fixture_files()


@pytest.mark.parametrize("path", _fixture_files(), ids=lambda p: p.name)
def test_fixture_has_no_personal_data(path: Path) -> None:
    text = path.read_text(encoding="utf-8", errors="replace")
    for name, pattern in _FORBIDDEN.items():
        assert not pattern.search(text), f"{path.name} contains something like a real {name}"
    for mac in _MAC.findall(text):
        assert mac.upper().startswith("00:11:22"), f"{path.name}: non-synthetic MAC {mac}"
