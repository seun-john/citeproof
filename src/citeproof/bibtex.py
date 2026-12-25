"""A small BibTeX reader that produces CiteProof reference records.

It handles the common case: `@article{key, field = {value}, field = "value", year = 2020}`.
It does not expand @string macros or cross-references, and it ignores @comment and @preamble.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from .core import InputError

ENTRY = re.compile(r"@(\w+)\s*\{\s*([^,\s]+)\s*,", re.S)
SKIP = {"comment", "preamble", "string"}


# LaTeX accent commands and the Unicode combining mark each stands for.
ACCENTS = {
    "'": "\u0301",
    "`": "\u0300",
    '"': "\u0308",
    "^": "\u0302",
    "~": "\u0303",
    ".": "\u0307",
    "=": "\u0304",
    "d": "\u0323",
    "c": "\u0327",
    "u": "\u0306",
    "v": "\u030c",
    "H": "\u030b",
    "b": "\u0331",
    "k": "\u0328",
}
ACCENT = re.compile(
    r"""\\(?:(['`"^~.=])|([dcuvHbk])(?=[\s{]))\s*(?:\{\s*(\\[ij]|[A-Za-z])\s*\}|(\\[ij]|[A-Za-z]))"""
)


def _accents(text: str) -> str:
    """Ad{\\'e}bayo, Ad\\'{e}bayo and Ol\\d{o} become Adébayo and Olọ."""

    def repl(m: re.Match[str]) -> str:
        letter = (m.group(3) or m.group(4)).lstrip("\\")
        return letter + ACCENTS[m.group(1) or m.group(2)]

    return unicodedata.normalize("NFC", ACCENT.sub(repl, text))


def _clean(value: str) -> str:
    return re.sub(r"\s+", " ", _accents(value).replace("{", "").replace("}", "")).strip()


def _split_authors(value: str) -> list[str]:
    """Split on ' and ' outside braces only: {Food and Agriculture Organization} is one author."""
    names, depth, start = [], 0, 0
    for m in re.finditer(r"[{}]|\s+and\s+", value):
        token = m.group()
        if token == "{":
            depth += 1
        elif token == "}":
            depth -= 1
        elif depth == 0:
            names.append(value[start : m.start()])
            start = m.end()
    names.append(value[start:])
    return [n for n in (_clean(n) for n in names) if n]


def _balanced(text: str, start: int) -> int:
    """Index just after the brace that closes the one opened at `start`."""
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return i + 1
    raise InputError("Unbalanced braces in BibTeX input")


def _fields(body: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    pos = 0
    key = re.compile(r"\s*,?\s*([A-Za-z][\w-]*)\s*=\s*", re.S)
    while True:
        m = key.match(body, pos)
        if not m:
            break
        name, i = m.group(1).lower(), m.end()
        if i >= len(body):
            break
        if body[i] == "{":
            end = _balanced(body, i)
            value = body[i + 1 : end - 1]
        elif body[i] == '"':
            end = body.index('"', i + 1) + 1
            value = body[i + 1 : end - 1]
        else:
            m2 = re.compile(r"[^,}]+").match(body, i)
            if not m2:
                break
            end, value = m2.end(), m2.group().strip()
        fields[name] = value  # braces are kept until the author list has been split
        pos = end
    return fields


def parse_bibtex(text: str) -> list[dict[str, Any]]:
    """Return reference records: id, title, authors, year, journal, doi (when present)."""
    refs: list[dict[str, Any]] = []
    for m in ENTRY.finditer(text):
        if m.group(1).lower() in SKIP:
            continue
        open_at = text.index("{", m.start())
        end = _balanced(text, open_at)
        fields = _fields(text[m.end() : end - 1])
        ref: dict[str, Any] = {"id": m.group(2)}
        if "title" in fields:
            ref["title"] = _clean(fields["title"])
        if "author" in fields:
            ref["authors"] = _split_authors(fields["author"])
        if "year" in fields:
            ref["year"] = _clean(fields["year"])
        journal = _clean(fields.get("journal") or fields.get("booktitle") or "")
        if journal:
            ref["journal"] = journal
        if "doi" in fields:
            ref["doi"] = _clean(fields["doi"])
        refs.append(ref)
    return refs
