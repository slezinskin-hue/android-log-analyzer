"""A small query language for filtering log lines, compiled to a SQL ``WHERE`` clause.

Terms are separated by spaces and AND-ed together; ``-`` in front of a term negates it::

    level:E                  level E or higher (also level>=W, level<I, level=D)
    tag:ActivityManager      exact tag, case-insensitive; wildcards: tag:Bt*  tag:?udio*
    proc:com.example.*       process name (same wildcards)
    pid:1234  tid:1234       numbers, also with > < >= <= =
    boot:1  buffer:crash  uid:u0_a51
    msg:timeout              message contains text
    "connection lost"        message or tag contains the phrase
    timeout                  message or tag contains the word
    /fail(ed|ure)/           regular expression on the message
    -tag:chatty              negation of any term

Values may be quoted: ``tag:"Bt Stack"``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ala.model import Level


class QueryError(ValueError):
    """The query could not be understood; the message is meant for the user."""


@dataclass(slots=True)
class CompiledQuery:
    where: str = "TRUE"
    params: list[Any] = field(default_factory=list)


_LEVEL_NAMES = {
    "v": Level.VERBOSE,
    "verbose": Level.VERBOSE,
    "d": Level.DEBUG,
    "debug": Level.DEBUG,
    "i": Level.INFO,
    "info": Level.INFO,
    "w": Level.WARN,
    "warn": Level.WARN,
    "warning": Level.WARN,
    "e": Level.ERROR,
    "error": Level.ERROR,
    "f": Level.FATAL,
    "fatal": Level.FATAL,
    "a": Level.FATAL,
    "assert": Level.FATAL,
}
_FIELD_ALIASES = {
    "level": "level",
    "lvl": "level",
    "tag": "tag",
    "proc": "process",
    "process": "process",
    "pid": "pid",
    "tid": "tid",
    "boot": "boot_id",
    "buffer": "buffer",
    "uid": "uid",
    "msg": "message",
    "message": "message",
}
_NUMERIC = {"level", "pid", "tid", "boot_id"}
_OPS = (">=", "<=", "!=", ">", "<", "=", ":")
_FIELD_RE = re.compile(r"^([A-Za-z]+)(>=|<=|!=|>|<|=|:)(.*)$", re.S)


@dataclass(frozen=True, slots=True)
class _Token:
    text: str
    negated: bool
    kind: str  # "word", "phrase", "regex"


def compile_query(query: str) -> CompiledQuery:
    conditions: list[str] = []
    params: list[Any] = []
    for token in _tokenize(query):
        sql, values = _condition(token)
        sql = f"coalesce(({sql}), FALSE)"
        conditions.append(f"NOT {sql}" if token.negated else sql)
        params.extend(values)
    if not conditions:
        return CompiledQuery()
    return CompiledQuery(" AND ".join(conditions), params)


def _tokenize(query: str) -> list[_Token]:
    tokens: list[_Token] = []
    i, n = 0, len(query)
    while i < n:
        if query[i].isspace():
            i += 1
            continue
        negated = query[i] == "-" and i + 1 < n and not query[i + 1].isspace()
        if negated:
            i += 1
        ch = query[i]
        if ch == '"':
            end = query.find('"', i + 1)
            if end < 0:
                raise QueryError("unterminated quote")
            tokens.append(_Token(query[i + 1 : end], negated, "phrase"))
            i = end + 1
        elif ch == "/":
            j = i + 1
            while j < n and not (query[j] == "/" and query[j - 1] != "\\"):
                j += 1
            if j >= n:
                raise QueryError("unterminated regular expression (missing closing /)")
            tokens.append(_Token(query[i + 1 : j], negated, "regex"))
            i = j + 1
        else:
            j = i
            while j < n and not query[j].isspace():
                if query[j] == '"':  # quoted value: tag:"Bt Stack"
                    end = query.find('"', j + 1)
                    if end < 0:
                        raise QueryError("unterminated quote")
                    j = end
                j += 1
            tokens.append(_Token(query[i:j], negated, "word"))
            i = j
    return tokens


def _condition(token: _Token) -> tuple[str, list[Any]]:
    if token.kind == "regex":
        try:
            re.compile(token.text)
        except re.error as exc:
            raise QueryError(f"invalid regular expression /{token.text}/: {exc}") from None
        return "regexp_matches(message, ?)", [token.text]
    if token.kind == "phrase":
        return _contains_any(token.text)

    m = _FIELD_RE.match(token.text)
    if not m or m[1].lower() not in _FIELD_ALIASES:
        return _contains_any(token.text)  # plain word, also "http://..." style text
    column = _FIELD_ALIASES[m[1].lower()]
    op, value = m[2], m[3]
    if len(value) >= 2 and value[0] == value[-1] == '"':
        value = value[1:-1]
    if not value:
        raise QueryError(f"missing value in '{token.text}'")

    if column in _NUMERIC:
        number = _level(value) if column == "level" else _int(value, token.text)
        sql_op = {":": ">=" if column == "level" else "=", "!=": "<>"}.get(op, op)
        return f"{column} {sql_op} ?", [number]
    if op not in (":", "=", "!="):
        raise QueryError(f"'{op}' only works with level, pid, tid and boot")
    if column == "message":
        sql, params = "message ILIKE ? ESCAPE '\\'", [f"%{_escape_like(value)}%"]
    elif column in ("tag", "process"):
        sql, params = _glob(column, value)
    else:
        sql, params = f"{column} = ?", [value]
    return (f"NOT ({sql})", params) if op == "!=" else (sql, params)


def _contains_any(text: str) -> tuple[str, list[Any]]:
    pattern = f"%{_escape_like(text)}%"
    return "(message ILIKE ? ESCAPE '\\' OR tag ILIKE ? ESCAPE '\\')", [pattern, pattern]


def _glob(column: str, value: str) -> tuple[str, list[Any]]:
    if "*" in value or "?" in value:
        pattern = _escape_like(value).replace("*", "%").replace("?", "_")
        return f"{column} ILIKE ? ESCAPE '\\'", [pattern]
    return f"lower({column}) = lower(?)", [value]


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _level(value: str) -> int:
    level = _LEVEL_NAMES.get(value.lower())
    if level is None:
        raise QueryError(f"unknown level '{value}' (use V, D, I, W, E or F)")
    return int(level)


def _int(value: str, term: str) -> int:
    try:
        return int(value)
    except ValueError:
        raise QueryError(f"'{term}' needs a number") from None
