"""Compare a reference list with a catalogue of known records.

The catalogue is data you supply (for example an export from Crossref, a library manager
or a database you trust). CiteProof never looks anything up online, so a reference that is
missing from the catalogue is "needs review", not "fabricated".
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any

from .core import InputError, coverage, finding, norm, report, require

DOI_PREFIX = re.compile(r"^(?:https?://)?(?:www\.)?(?:dx\.)?doi\.org/|^doi\s*[:\s]\s*", re.I)
DOI_IN_TEXT = re.compile(r"10\.\d{1,9}/\S+")
# Characters Word and PDFs paste into DOIs: zero-width spaces and joiners, byte-order marks,
# soft hyphens, and non-breaking spaces.
INVISIBLE = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff\u00ad"), None)
TITLE_NEAR = 0.9


def normalise_doi(value: Any) -> str:
    """Lowercase DOI without URL or 'doi:' prefix and without trailing punctuation.

    A closing bracket at the end is dropped only when it has no opening partner in the DOI,
    so '10.1002/(sici)...(199707)36' keeps its brackets and '(see 10.1/x)' loses the last one.
    """
    text = str(value or "").translate(INVISIBLE).replace("\u00a0", " ").strip()
    found = DOI_IN_TEXT.search(text)
    text = found.group() if found else DOI_PREFIX.sub("", text)
    opened, closed = text.count("("), text.count(")")
    end = len(text)
    while end and (text[end - 1] in ".,;" or (text[end - 1] == ")" and closed > opened)):
        closed -= text[end - 1] == ")"
        end -= 1
    return text[:end].lower()


def _person(name: Any) -> tuple[str, str]:
    """(family, given) for one author written in any common form.

    'Lovelace, Ada', 'Ada Lovelace', 'Lovelace A' (Vancouver), 'A. Lovelace' and a Crossref
    object {'given': 'Ada', 'family': 'Lovelace'} all give ('Lovelace', 'Ada') or ('Lovelace',
    'A'). A name with no given part (an organisation) gives (name, '').
    """
    if isinstance(name, dict):
        family = name.get("family") or name.get("name") or name.get("literal") or ""
        return str(family).strip(), str(name.get("given") or "").strip()
    text = str(name).strip()
    family, comma, given = text.partition(",")
    if comma and "," not in given:
        return family.strip(), given.strip()
    words = text.split()
    if len(words) >= 2 and re.fullmatch(r"[A-Z]{1,4}", words[-1]):  # Vancouver: Adewuyi EO
        return " ".join(words[:-1]), words[-1]
    if len(words) >= 2:
        return words[-1], " ".join(words[:-1])
    return text, ""


def _full(name: Any) -> str:
    """'Lovelace, Ada' and 'Ada Lovelace' are the same person."""
    family, given = _person(name)
    return norm(f"{given} {family}")


def _short(name: Any) -> str:
    """Last word of the family name plus the first initial: 'adewuyi e'. Initials in a citation
    ('Adewuyi, E. O.') and full names in a catalogue ('Emmanuel O. Adewuyi') meet here."""
    family, given = _person(name)
    fam = norm(family).split()
    initial = norm(given)[:1]
    return f"{fam[-1] if fam else ''} {initial}".strip()


# An APA author string: 'Adewuyi, E. O., Auta, A., & Khanal, V.'
APA_LIST = re.compile(r"[A-Z]\.\s*,\s+\S")
VANCOUVER_NAME = re.compile(r"^\S.*\s[A-Z]{1,4}$")


def _split_names(value: str) -> list[str]:
    value = value.strip().rstrip(";")
    if APA_LIST.search(value):
        parts = re.split(r"(?<=\.)\s*,\s*(?:&\s*|and\s+)?|\s+&\s+|\s+and\s+|\s*;\s*", value)
    else:
        pieces = [p.strip() for p in re.split(r"\s*,\s*(?:&\s*|and\s+)?", value.rstrip("."))]
        if len(pieces) > 1 and all(VANCOUVER_NAME.match(p) for p in pieces if p):
            parts = pieces
        else:
            parts = re.split(r"\s*(?:;|\band\b|&)\s*", value)
    return [p.strip() for p in parts if p.strip()]


def _author_list(value: Any) -> list[Any]:
    if isinstance(value, str):
        value = _split_names(value)
    if not isinstance(value, list):
        raise InputError("authors must be a list or a string")
    return [a for a in value if isinstance(a, dict) or str(a).strip()]


def _authors(value: Any) -> list[str]:
    return [_full(a) for a in _author_list(value)]


def _year(value: Any) -> str:
    match = re.search(r"\d{4}", str(value))
    return match.group() if match else norm(value)


NOTICE_PREFIX = re.compile(r"^\s*(?:retracted|retraction|withdrawn)\s*[:\-–—]\s*", re.I)
JOURNAL_FILLER = frozenset(
    {"of", "the", "and", "for", "in", "on", "de", "la", "le", "du", "des", "und", "der", "di", "et"}
)


# Standard abbreviations that drop letters from the middle of the word, so are not prefixes.
# Kept short on purpose: matching on letter subsequences alone would accept 'Nat Med' for
# 'Nature Methods'.
NON_PREFIX_ABBREVIATIONS = {
    "natl": "national",
    "intl": "international",
    "mgmt": "management",
    "govt": "government",
    "engrg": "engineering",
}


def _strip_notice(title: Any) -> str:
    """Publishers prefix a retracted paper's title with 'RETRACTED:'; the citation does not."""
    return NOTICE_PREFIX.sub("", str(title))


def _journal_tokens(name: Any) -> list[str]:
    return [t for t in norm(name).split() if t not in JOURNAL_FILLER]


def journal_abbreviates(short: Any, full: Any) -> bool:
    """True when `short` reads as a standard abbreviation of `full`.

    'Nat Prod Rep' abbreviates 'Natural Product Reports'; 'J Am Chem Soc' abbreviates 'Journal
    of the American Chemical Society'. Every word must be the same word, a prefix of it, or one
    of a few standard abbreviations such as 'Natl', and the word count must match once filler
    words (of, the, and) are dropped, so 'Nature' does not match 'Nature Medicine'. A one-letter
    word counts as 'J' for Journal, anywhere before the end, or inside a closing run of at least
    two letters ('U S A'). A single closing letter must match exactly, so 'Phys Rev A' does not
    match 'Physical Review Applied'. A subtitle after a colon in `full` ('Proceedings of the Royal
    Society B: Biological Sciences') may be left out.
    """
    a = _journal_tokens(short)
    candidates = [full, str(full).split(":", 1)[0]]
    return any(_tokens_abbreviate(list(a), _journal_tokens(c)) for c in candidates)


def _tokens_abbreviate(a: list[str], b: list[str]) -> bool:
    if not a or not b:
        return False
    while len(a) > len(b) and len(a[-1]) == 1:
        a.pop()
    if len(a) != len(b):
        return False
    run_start = len(a)  # start of the closing run of one-letter words
    while run_start > 0 and len(a[run_start - 1]) == 1:
        run_start -= 1
    for i, (x, y) in enumerate(zip(a, b, strict=True)):
        if x == y:
            continue
        if not y.startswith(x) and NON_PREFIX_ABBREVIATIONS.get(x) != y:
            return False
        if len(x) == 1:
            in_closing_run = i >= run_start and len(a) - run_start >= 2
            if not (in_closing_run or i < len(a) - 1 or (x == "j" and y == "journal")):
                return False
    return True


def compare_metadata(
    ref: dict[str, Any], record: dict[str, Any], notes: list[str] | None = None
) -> dict[str, Any]:
    """Field-by-field differences between a reference and its catalogue record.

    Equivalences that were accepted rather than ignored (an abbreviated journal name, a
    'RETRACTED:' title prefix) are appended to `notes` so the caller can show them.
    """
    differences: dict[str, Any] = {}
    for field in ("title", "authors", "year", "journal"):
        if field not in ref and field not in record:
            # a book, report or thesis has no journal on either side; nothing to compare
            if notes is not None:
                notes.append(f"{field}: not given on either side, not compared")
            continue
        if field not in ref or field not in record:
            differences[field] = {"reason": "missing metadata"}
            continue
        if field == "authors":
            mine, theirs = _authors(ref[field]), _authors(record[field])
            if mine == theirs:
                continue
            short_mine = [_short(a) for a in _author_list(ref[field])]
            short_theirs = [_short(a) for a in _author_list(record[field])]
            if short_mine == short_theirs:
                if notes is not None:
                    notes.append("authors: matched on surname and first initial")
                continue
            same_people = sorted(short_mine) == sorted(short_theirs)
            differences[field] = {
                "reference": ref[field],
                "catalogue": record[field],
                "note": "same authors in a different order" if same_people else "different authors",
            }
        elif field == "year":
            if _year(ref[field]) != _year(record[field]):
                differences[field] = {"reference": ref[field], "catalogue": record[field]}
        else:
            mine, theirs = ref[field], record[field]
            if norm(mine) == norm(theirs):
                continue
            if field == "title":
                mine, theirs = _strip_notice(mine), _strip_notice(theirs)
                if norm(mine) == norm(theirs):
                    if notes is not None:
                        notes.append("title: retraction or withdrawal prefix ignored")
                    continue
                if _main_title(mine) == _main_title(theirs) and len(_main_title(mine).split()) >= 3:
                    # Crossref keeps a subtitle in a separate field, so one side often lacks it
                    if notes is not None:
                        notes.append("title: subtitle left out on one side")
                    continue
            if field == "journal" and (
                journal_abbreviates(ref[field], record[field])
                or journal_abbreviates(record[field], ref[field])
            ):
                if notes is not None:
                    notes.append("journal: abbreviation accepted")
                continue
            diff: dict[str, Any] = {"reference": ref[field], "catalogue": record[field]}
            if field == "title":
                ratio = SequenceMatcher(None, norm(mine), norm(theirs)).ratio()
                diff["similarity"] = round(ratio, 3)
                diff["note"] = (
                    "near match, probably a typo" if ratio >= TITLE_NEAR else "different title"
                )
            differences[field] = diff
    return differences


def _main_title(title: Any) -> str:
    """The title before a subtitle (after a colon)."""
    return norm(str(title).split(":", 1)[0])


def _title_key(title: Any) -> str:
    return norm(_strip_notice(title or ""))


def _id(value: Any, what: str) -> str:
    """Endnote numbers are naturally typed as numbers; 1 and "1" are the same id."""
    if isinstance(value, str):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    raise InputError(f"{what} must be a string or a whole number, not {value!r}")


def citeproof(data: dict[str, Any]) -> dict[str, Any]:
    refs = require(data, "references", list)
    records = require(data, "catalogue", list)
    citations = [_id(c, "A citation") for c in require(data, "citations", list)]
    if not all(isinstance(r, dict) for r in refs):
        raise InputError("Each reference must be an object")
    ids = [_id(r.get("id"), "A reference 'id'") for r in refs]
    if len(set(ids)) != len(ids):
        raise InputError("Reference ids must be unique")
    catalogue: dict[str, dict[str, Any]] = {}
    # Every record is also indexed by title, so books, theses and reports (which have no
    # DOI) can be matched. A title held by two records is ambiguous and matches neither.
    by_title: dict[str, dict[str, Any] | None] = {}
    for record in records:
        if not isinstance(record, dict):
            raise InputError("Each catalogue record must be an object")
        raw_doi = record.get("doi")
        if raw_doi not in (None, "") and not isinstance(raw_doi, str):
            raise InputError("A catalogue record's 'doi' must be a string")
        doi = normalise_doi(raw_doi)
        if not doi and not record.get("title"):
            raise InputError("A catalogue record needs a 'doi' or a 'title'")
        if doi:
            if doi in catalogue:
                raise InputError(f"Catalogue DOI appears twice: {doi}")
            catalogue[doi] = record
        key = _title_key(record.get("title"))
        if key:
            by_title[key] = None if key in by_title else record

    out: list[dict[str, Any]] = []
    seen_doi: dict[str, str] = {}
    seen_title: dict[str, str] = {}
    undecided = {"no_doi": 0, "not_in_catalogue": 0}
    retraction_unknown: list[str] = []
    for ref, ref_id in zip(refs, ids, strict=True):
        doi = normalise_doi(ref.get("doi"))
        title = _title_key(ref.get("title"))
        # The same work is often cited once with a DOI and once without, so both are checked.
        earlier = seen_doi.get(doi) if doi else None
        earlier = earlier or (seen_title.get(title) if title else None)
        if earlier:
            out.append(
                finding(
                    "DUPLICATE",
                    "Same DOI or normalised title as an earlier reference.",
                    reference=ref_id,
                    duplicate_of=earlier,
                )
            )
        if doi:
            seen_doi.setdefault(doi, ref_id)
        if title:
            seen_title.setdefault(title, ref_id)
        record = catalogue.get(doi) if doi else None
        matched_by = "doi"
        if record is None and title:
            candidate = by_title.get(title)
            # A reference with a DOI the catalogue lacks is matched by title only to a record
            # with no DOI; a record under a different DOI is named, not matched.
            if candidate is not None and (not doi or not normalise_doi(candidate.get("doi"))):
                record, matched_by = candidate, "title"
        if record is None:
            undecided["no_doi" if not doi else "not_in_catalogue"] += 1
            reason = "has no DOI" if not doi else "is not in the supplied catalogue"
            hint: dict[str, Any] = {}
            other = by_title.get(title) if title else None
            if other is not None and normalise_doi(other.get("doi")):
                hint["same_title_in_catalogue"] = normalise_doi(other.get("doi"))
            out.append(
                finding(
                    "NEEDS_REVIEW",
                    f"Reference {reason}; this does not show it is fabricated.",
                    reference=ref_id,
                    **hint,
                )
            )
        else:
            notes: list[str] = []
            differences = compare_metadata(ref, record, notes)
            extra: dict[str, Any] = {"accepted_equivalences": notes} if notes else {}
            message = "Compared with the supplied catalogue only."
            if matched_by == "title":
                extra["matched_by"] = "title"
                message = (
                    f"Reference {'has no DOI' if not doi else 'has a DOI the catalogue lacks'}; "
                    "matched to a catalogue record by its title. " + message
                )
            out.append(
                finding(
                    "METADATA_MISMATCH" if differences else "VERIFIED",
                    message,
                    reference=ref_id,
                    doi=normalise_doi(record.get("doi")) or doi,
                    differences=differences,
                    provenance=record.get("provenance", "unspecified"),
                    **extra,
                )
            )
            if record.get("retracted") is True:
                out.append(
                    finding(
                        "RETRACTED",
                        "The catalogue marks this work as retracted; check the flag's source.",
                        reference=ref_id,
                    )
                )
            elif "retracted" not in record:
                retraction_unknown.append(ref_id)
        if ref_id not in citations:
            out.append(
                finding(
                    "UNCITED_REFERENCE",
                    "In the bibliography but not cited in the text.",
                    reference=ref_id,
                )
            )
    if retraction_unknown:
        # One finding for all of them: a catalogue exported from Crossref carries no flag, and
        # a line per reference buries the findings that matter.
        out.append(
            finding(
                "NEEDS_REVIEW",
                f"Retraction status was not supplied for {len(retraction_unknown)} reference(s).",
                references=retraction_unknown,
            )
        )
    for cite in sorted(set(citations) - set(ids)):
        out.append(
            finding(
                "MISSING_REFERENCE", "Cited in the text but not in the bibliography.", citation=cite
            )
        )
    notes = []
    if undecided["not_in_catalogue"] or undecided["no_doi"]:
        notes.append(
            "a reference with no record in the supplied catalogue is undecided, not fabricated; "
            "this tool never looks anything up online"
        )
    if retraction_unknown:
        notes.append(
            f"{len(retraction_unknown)} reference(s) matched a record that carries no retraction "
            "flag, so their retraction status is unknown"
        )
    return report(
        "CiteProof",
        out,
        coverage=coverage(
            "references",
            len(refs),
            len(refs) - sum(undecided.values()),
            undecided,
            notes=notes,
        ),
        scope="comparison with a catalogue you supply; no online lookup, no manuscript parsing",
    )
