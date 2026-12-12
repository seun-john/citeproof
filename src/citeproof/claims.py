"""Attach source passages to claims and flag what a person must check.

Nothing here decides whether a source supports a claim. Similar wording or matching numbers
never prove support, so every claim that has usable evidence is routed to human review.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from .core import InputError, coverage, finding, report, require

# A number: an optional sign, then either thousands separated by spaces ("1 200", as
# journals print them) or ordinary digits with commas, an optional decimal part, and APA's
# leading-dot form (".03"); then an optional percent sign.
SPACES = " \u00a0\u2009\u202f"
NUMBER = re.compile(
    rf"(?<![\w.])[+-]?(?:\d{{1,3}}(?:[{SPACES}]\d{{3}})+(?![\d,]|\.\d)(?:\.\d+)?"
    r"|(?:\d[\d,]*)?\.?\d+)\s?%?"
)
# A minus sign (U+2212) or an en dash used as one, before a digit and not between two numbers.
MINUS = re.compile(r"(?<![\w.])[\u2212\u2013\u2012\u2010](?=\.?\d)")
PERCENT_WORDS = re.compile(r"(\d)\s*(?:per\s?cent|percent|pct)\b", re.I)


def _plain(text: str) -> str:
    """Turn typographic signs and words into the forms the number pattern reads."""
    text = MINUS.sub("-", text)
    return PERCENT_WORDS.sub(r"\1%", text)


def normalise_number(raw: str) -> str:
    """12.50%, 12.5 % and 12.5% are the same number; so are 1,000, 1 000 and 1000, and
    .03 and 0.03."""
    text = re.sub(rf"[,{SPACES}]", "", raw)
    percent = text.endswith("%")
    try:
        value = float(text.rstrip("%"))
    except ValueError:
        return raw.strip()
    return f"{value:g}" + ("%" if percent else "")


def numbers(text: str) -> Counter[str]:
    return Counter(normalise_number(m.group()) for m in NUMBER.finditer(_plain(text)))


TYPOGRAPHY = str.maketrans(
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u201a": "'",
        "\u2032": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u201e": '"',
        "\u2033": '"',
        "\u2010": "-",
        "\u2011": "-",
        "\u2012": "-",
        "\u2013": "-",
        "\u2014": "-",
        "\u2212": "-",
    }
)


def _squash(text: str) -> str:
    """Case, spacing, curly quotes and dashes do not stop an exact match."""
    return re.sub(r"\s+", " ", text.translate(TYPOGRAPHY)).strip().casefold()


def claimtrace(data: dict[str, Any]) -> dict[str, Any]:
    out: list[dict[str, Any]] = []
    claims = require(data, "claims", list)
    undecided: dict[str, int] = {}

    def undecided_because(reason: str) -> None:
        undecided[reason] = undecided.get(reason, 0) + 1

    for claim in claims:
        text = require(claim, "text", str)
        source = claim.get("source")
        if not source:
            out.append(finding("NO_CITATION", "No source was supplied for this claim.", claim=text))
            continue
        if not isinstance(source, dict):
            raise InputError("A claim's 'source' must be an object")
        passage = source.get("passage")
        if not passage:
            undecided_because("no_source_passage")
            out.append(finding("SOURCE_UNAVAILABLE", "No source passage was supplied.", claim=text))
            continue
        if source.get("kind", "full_text") != "full_text":
            undecided_because("abstract_or_snippet_only")
            out.append(
                finding(
                    "HUMAN_REVIEW_REQUIRED",
                    "A title, abstract or snippet cannot establish support.",
                    claim=text,
                )
            )
            continue
        exact = _squash(text) in _squash(passage)
        missing = sorted((numbers(text) - numbers(passage)).elements())
        if exact:
            message = "The claim's exact wording is in the passage; check attribution and context."
        elif missing:
            message = (
                "Numbers in the claim do not appear in the passage; "
                "possible overstatement. Review required."
            )
        else:
            message = "A source passage is attached; whether it supports the claim needs a person."
        undecided_because("needs_human_judgement")
        out.append(
            finding(
                "HUMAN_REVIEW_REQUIRED",
                message,
                claim=text,
                source=source.get("id"),
                page=source.get("page"),
                passage=passage,
                exact_text=exact,
                numbers_missing_from_passage=missing,
            )
        )
    return report(
        "ClaimTrace",
        out,
        coverage=coverage(
            "claims",
            len(claims),
            len(claims) - sum(undecided.values()),
            undecided,
            notes=[
                "only a missing citation is decided here; whether a passage supports a claim "
                "is never decided and is left to a person"
            ],
        ),
        scope="evidence routing only; support is never decided",
    )
