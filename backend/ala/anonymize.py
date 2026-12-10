"""Masking personal data in logs and reports with consistent pseudonyms.

The same value always gets the same pseudonym within one ``Anonymizer`` (one run), so a
masked MAC address can still be followed through the log. Pseudonyms keep the shape of the
original where tools rely on it: a MAC stays a MAC (locally administered ``02:…``), an IP
address becomes a documentation address (``192.0.2.x``), digits stay digits.

Detection is pattern based. It catches MAC and IP addresses, e-mails, phone numbers,
IMEI/IMSI/ICCID/MEID, serial numbers, VINs, Wi-Fi network names and GPS coordinates. It
does not recognise free-form personal text such as contact or device names.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

KINDS = ("mac", "ip", "email", "phone", "imei", "serial", "vin", "ssid", "location")

_MAC = re.compile(
    r"(?<![0-9A-Fa-f])(?<![0-9A-Fa-f][:-])(?:[0-9A-Fa-f]{2}([:-]))(?:[0-9A-Fa-f]{2}\1){4}"
    r"[0-9A-Fa-f]{2}(?![0-9A-Fa-f])(?![:-][0-9A-Fa-f])"
)
_IPV4 = re.compile(
    r"(?<![\w.])(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?![\w.])"
)
_EMAIL = re.compile(
    r"(?<![\w.+-])[\w.+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}(?![\w-])"
)
_PHONE_INTL = re.compile(r"(?<![\w+])\+\d{1,3}(?:[ -]?\d){7,12}(?![\d-])")
_PHONE_CTX = re.compile(
    r"(?i)(?P<key>\b(?:phone ?number|phonenumber|number|phone|msisdn|caller(?: ?id)?|tel)"
    r"\s*[=:]\s*[\"']?|\btel:)(?P<value>\+?\d{6,15})\b"
)
_IMEI = re.compile(
    r"(?i)(?P<key>\b(?:imei|imsi|iccid|meid)\b\W{0,3})(?P<value>[0-9A-Fa-f]{14,20})\b"
)
_SERIAL = re.compile(
    r"(?i)(?P<key>\b(?:ro\.(?:boot\.)?serialno\]?|androidboot\.serialno|serial(?:no|number)?"
    r"|serial number)\s*\]?\s*[:=]\s*\[?\s*)(?P<value>[A-Za-z0-9]{6,32})\b"
)
_VIN = re.compile(
    r"(?<![A-Za-z0-9])(?=[A-HJ-NPR-Z0-9]{17}(?![A-Za-z0-9]))(?=[A-Z0-9]*\d)(?=[0-9]*[A-HJ-NPR-Z])[A-HJ-NPR-Z0-9]{17}"
)
_SSID = re.compile(r"(?i)(?P<key>\bssid\s*[=:]\s*)(?P<q>\\?\")(?P<value>[^\"\\]{1,64})(?P=q)")
_LOCATION = re.compile(
    r"Location\[(?P<p>\w+) (?P<lat>-?\d{1,3}\.\d{3,}),(?P<lon>-?\d{1,3}\.\d{3,})"
)
_LATLON = re.compile(
    r"(?i)(?P<key>\b(?:lat|latitude|lon|lng|longitude)\s*[=:]\s*)(?P<value>-?\d{1,3}\.\d{3,})"
)

_KEEP_IP = re.compile(r"^(?:0\.0\.0\.0|127\.|255\.|192\.0\.2\.|198\.51\.100\.|203\.0\.113\.)")
_KEEP_MAC = frozenset({"00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff"})
_TEST_NETS = ("192.0.2", "198.51.100", "203.0.113")


@dataclass
class Anonymizer:
    """Replaces personal data in text; one instance keeps pseudonyms consistent."""

    kinds: frozenset[str] = frozenset(KINDS)
    mapping: dict[str, dict[str, str]] = field(default_factory=lambda: defaultdict(dict))
    counts: dict[str, int] = field(default_factory=lambda: defaultdict(int))

    def __post_init__(self) -> None:
        unknown = set(self.kinds) - set(KINDS)
        if unknown:
            raise ValueError(
                f"unknown kind(s): {', '.join(sorted(unknown))} (use {', '.join(KINDS)})"
            )
        steps: list[tuple[str, Callable[[str], str]]] = [
            (
                "email",
                lambda t: _EMAIL.sub(lambda m: self._pseudo("email", m[0].lower(), self._email), t),
            ),
            ("mac", lambda t: _MAC.sub(self._mac, t)),
            ("ssid", lambda t: _SSID.sub(self._ssid, t)),
            ("location", self._location),
            ("serial", lambda t: _SERIAL.sub(lambda m: self._keyed(m, "serial", self._serial), t)),
            ("imei", lambda t: _IMEI.sub(lambda m: self._keyed(m, "imei", _digits_like), t)),
            ("phone", self._phone),
            ("vin", lambda t: _VIN.sub(lambda m: self._pseudo("vin", m[0], self._vin), t)),
            ("ip", lambda t: _IPV4.sub(self._ip, t)),
        ]
        self._steps = [fn for kind, fn in steps if kind in self.kinds]
        self._issued: set[str] = set()

    # -- public ------------------------------------------------------------------------------

    def text(self, text: str) -> str:
        for step in self._steps:
            text = step(text)
        return text

    def data(self, obj: Any) -> Any:
        """Anonymize every string in nested dicts / lists (e.g. report data)."""
        if isinstance(obj, str):
            return self.text(obj)
        if isinstance(obj, list):
            return [self.data(v) for v in obj]
        if isinstance(obj, tuple):
            return tuple(self.data(v) for v in obj)
        if isinstance(obj, dict):
            return {k: self.data(v) for k, v in obj.items()}
        return obj

    def summary(self) -> dict[str, tuple[int, int]]:
        """Per kind: (distinct values, replacements)."""
        return {k: (len(self.mapping.get(k, {})), self.counts[k]) for k in KINDS if self.counts[k]}

    # -- helpers -----------------------------------------------------------------------------

    def _pseudo(self, kind: str, key: str, make: Callable[[str, int], str]) -> str:
        if key in self._issued:  # already a pseudonym (matched again by a later pattern)
            return key
        self.counts[kind] += 1
        table = self.mapping[kind]
        value = table.get(key)
        if value is None:
            value = table[key] = make(key, len(table) + 1)
            self._issued.add(value)
            self._issued.add(re.sub(r"[ -]", "", value))
        return value

    def _keyed(self, m: re.Match[str], kind: str, make: Callable[[str, int], str]) -> str:
        return m["key"] + self._pseudo(kind, m["value"], make)

    def _mac(self, m: re.Match[str]) -> str:
        raw = m[0]
        key = raw.lower().replace("-", ":")
        if key in _KEEP_MAC:
            return raw
        sep = m[1]
        value = self._pseudo(
            "mac",
            key,
            lambda _k, n: f"02:00:00:{n >> 16 & 255:02x}:{n >> 8 & 255:02x}:{n & 255:02x}",
        )
        value = value.replace(":", sep)
        return value.upper() if raw.isupper() or raw.upper() == raw else value

    def _ip(self, m: re.Match[str]) -> str:
        raw = m[0]
        if _KEEP_IP.match(raw):
            return raw
        return self._pseudo("ip", raw, _test_ip)

    def _ssid(self, m: re.Match[str]) -> str:
        value = self._pseudo("ssid", m["value"], lambda _k, n: f"ssid-{n}")
        return f"{m['key']}{m['q']}{value}{m['q']}"

    def _location(self, text: str) -> str:
        def full(m: re.Match[str]) -> str:
            self.counts["location"] += 1
            return f"Location[{m['p']} 0.000000,0.000000"

        def single(m: re.Match[str]) -> str:
            self.counts["location"] += 1
            return m["key"] + "0.000000"

        return _LATLON.sub(single, _LOCATION.sub(full, text))

    def _phone(self, text: str) -> str:
        text = _PHONE_CTX.sub(lambda m: self._keyed(m, "phone", _phone_like), text)
        return _PHONE_INTL.sub(
            lambda m: self._pseudo("phone", re.sub(r"[ -]", "", m[0]), _phone_like), text
        )

    @staticmethod
    def _email(_key: str, n: int) -> str:
        return f"user{n}@example.com"

    @staticmethod
    def _serial(_key: str, n: int) -> str:
        return f"SERIAL{n:06d}"

    @staticmethod
    def _vin(_key: str, n: int) -> str:
        return f"ANONVIN{n:010d}"


def _digits_like(original: str, n: int) -> str:
    """Same length, all digits: ``490154203237518`` → ``000000000000001``."""
    return str(n).rjust(len(original), "0")[-len(original) :]


def _phone_like(original: str, n: int) -> str:
    plus = "+" if original.startswith("+") else ""
    digits = len(original) - len(plus)
    return plus + ("0" * digits + str(n))[-digits:] if digits > len(str(n)) else plus + str(n)


def _test_ip(_key: str, n: int) -> str:
    net = _TEST_NETS[(n - 1) // 254 % len(_TEST_NETS)]
    return f"{net}.{(n - 1) % 254 + 1}"
