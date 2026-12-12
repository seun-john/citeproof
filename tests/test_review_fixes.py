"""Regression tests for the December 2026 review."""

from __future__ import annotations

import json
import unicodedata
from pathlib import Path
from typing import Any

import pytest

from citeproof.bibtex import parse_bibtex
from citeproof.claims import claimtrace
from citeproof.cli import main
from citeproof.core import InputError, load, norm
from citeproof.references import citeproof, normalise_doi
from citeproof.runner import render_html

TITLE = "Determinants of antenatal care utilisation in Nigeria"


def ref(**kw: Any) -> dict[str, Any]:
    base = {
        "id": "1",
        "doi": "10.1186/s12884-019-2650-0",
        "title": TITLE,
        "authors": ["Adewuyi, E. O.", "Auta, A."],
        "year": "2019",
        "journal": "BMC Pregnancy and Childbirth",
    }
    return {**base, **kw}


def rec(**kw: Any) -> dict[str, Any]:
    base = {**ref(), "authors": ["Emmanuel O. Adewuyi", "Asa Auta"], "retracted": False}
    base.pop("id")
    return {**base, **kw}


def run(
    refs: list[dict[str, Any]], records: list[dict[str, Any]], cites: list[Any]
) -> dict[str, Any]:
    return citeproof({"references": refs, "catalogue": records, "citations": cites})


def statuses(result: dict[str, Any]) -> list[str]:
    return [f["status"] for f in result["findings"]]


def first(result: dict[str, Any]) -> dict[str, Any]:
    return result["findings"][0]


# ------------------------------------------------------------------ bug 1: initials


@pytest.mark.parametrize(
    ("authors", "by_initial"),
    [
        (["Adewuyi, E. O.", "Auta, A."], True),  # APA
        (["Adewuyi EO", "Auta A"], True),  # Vancouver
        (["E. O. Adewuyi", "A. Auta"], True),
        (["Adewuyi, Emmanuel O.", "Auta, Asa"], False),  # the same full names
    ],
)
def test_initials_and_full_given_names_are_the_same_people(
    authors: list[str], by_initial: bool
) -> None:
    result = run([ref(authors=authors)], [rec()], ["1"])
    assert statuses(result) == ["VERIFIED"]
    notes = first(result)["evidence"].get("accepted_equivalences", [])
    assert notes == (["authors: matched on surname and first initial"] if by_initial else [])


def test_a_different_first_initial_is_still_a_different_author() -> None:
    result = run([ref(authors=["Adewuyi, K.", "Auta, A."])], [rec()], ["1"])
    note = first(result)["evidence"]["differences"]["authors"]["note"]
    assert note == "different authors"


def test_raw_crossref_author_objects() -> None:
    crossref = rec(
        authors=[{"given": "Emmanuel O.", "family": "Adewuyi"}, {"given": "Asa", "family": "Auta"}]
    )
    assert statuses(run([ref()], [crossref], ["1"])) == ["VERIFIED"]


# ------------------------------------------------------------------ bug 2: APA strings


@pytest.mark.parametrize(
    "text",
    [
        "Adewuyi, E. O., Auta, A., & Khanal, V.",
        "Adewuyi, E. O., Auta, A. and Khanal, V.",
        "Adewuyi EO, Auta A, Khanal V",
    ],
)
def test_author_strings_in_apa_and_vancouver_are_split(text: str) -> None:
    record = rec(authors=["Emmanuel O. Adewuyi", "Asa Auta", "Vishnu Khanal"])
    assert statuses(run([ref(authors=text)], [record], ["1"])) == ["VERIFIED"]


# ------------------------------------------------------------------ bug 3: DOI spellings


@pytest.mark.parametrize(
    "raw",
    [
        "https://www.doi.org/10.1/x",
        "DOI 10.1/x",
        "10.1/x​",
        " 10.1/x ",
        "https://doi.org/10.1/x.",
        "doi.org/10.1/x",
    ],
)
def test_more_doi_spellings_are_equivalent(raw: str) -> None:
    assert normalise_doi(raw) == "10.1/x"


def test_a_closing_bracket_that_belongs_to_the_doi_is_kept() -> None:
    assert normalise_doi("10.1002/(sici)1097-4636(199707)36") == "10.1002/(sici)1097-4636(199707)36"
    assert normalise_doi("(see 10.1/x)") == "10.1/x"


# ------------------------------------------------------------------ bug 4: duplicates


def test_the_same_work_with_and_without_a_doi_is_a_duplicate() -> None:
    refs = [
        {"id": "a", "doi": "10.1/x", "title": "A Study of Things"},
        {"id": "b", "title": "A study of things."},
    ]
    result = run(refs, [], ["a", "b"])
    dup = [f for f in result["findings"] if f["status"] == "DUPLICATE"]
    assert len(dup) == 1 and dup[0]["evidence"] == {"reference": "b", "duplicate_of": "a"}


# ------------------------------------------------------------------ bugs 5, 6: BibTeX


def test_bibtex_corporate_author_with_and_stays_one_author() -> None:
    refs = parse_bibtex(
        "@report{fao, author = {{Food and Agriculture Organization}}, title = {Food}}\n"
        "@report{npc, author = {{National Population Commission} and {ICF}}, title = {NDHS}}\n"
        "@article{x, author = {Adewuyi, Emmanuel O. and Auta, Asa}, title = {T}, year = 2019}"
    )
    assert refs[0]["authors"] == ["Food and Agriculture Organization"]
    assert refs[1]["authors"] == ["National Population Commission", "ICF"]
    assert refs[2]["authors"] == ["Adewuyi, Emmanuel O.", "Auta, Asa"]


@pytest.mark.parametrize(
    ("latex", "text"),
    [
        (r"Ad{\'e}bayo", "Adébayo"),
        (r"Ad\'{e}bayo", "Adébayo"),
        (r"M\"{u}ller", "Müller"),
        (r"Ol\d{o}", "Olọ"),
        (r"Fran\c{c}ois", "François"),
        (r"Pe\~na", "Peña"),
    ],
)
def test_bibtex_latex_accents_become_unicode(latex: str, text: str) -> None:
    refs = parse_bibtex("@article{k, author = {" + latex + ", A.}, title = {T}}")
    assert refs[0]["authors"] == [unicodedata.normalize("NFC", text) + ", A."]


# ------------------------------------------------------------------ bug 7: Unicode forms


def test_nfc_and_nfd_text_compare_equal() -> None:
    nfc = "Effet de l'élevage sur Adébáyọ̀"
    assert norm(unicodedata.normalize("NFC", nfc)) == norm(unicodedata.normalize("NFD", nfc))
    assert norm("Adébáyọ̀") == norm("Adebayo")


def test_tone_marked_yoruba_author_matches_in_either_form() -> None:
    name = "Adébáyọ̀, A."
    result = run(
        [ref(authors=[unicodedata.normalize("NFD", name)])],
        [rec(authors=[unicodedata.normalize("NFC", "Ayọ̀ Adébáyọ̀")])],
        ["1"],
    )
    assert statuses(result) == ["VERIFIED"]


# ------------------------------------------------------------------ bug 8: numeric citations


def test_numeric_endnote_citations_match_string_ids() -> None:
    result = run([ref(id="1")], [rec()], [1])
    assert statuses(result) == ["VERIFIED"]


def test_numeric_reference_ids_are_accepted() -> None:
    result = run([ref(id=1)], [rec()], ["1"])
    assert statuses(result) == ["VERIFIED"]


def test_a_citation_that_is_not_a_string_or_number_is_an_error() -> None:
    with pytest.raises(InputError):
        run([ref()], [rec()], [{"id": "1"}])


# ------------------------------------------------------------------ bug 9: DOI-less records


def test_a_catalogue_record_without_a_doi_does_not_stop_the_run() -> None:
    book = {
        "title": "The ecology of human development",
        "authors": ["Urie Bronfenbrenner"],
        "year": 1979,
        "retracted": False,
    }
    refs = [
        ref(),
        {
            "id": "2",
            "title": "The ecology of human development",
            "authors": ["Bronfenbrenner, U."],
            "year": "1979",
        },
    ]
    result = run(refs, [rec(), book], ["1", "2"])
    assert statuses(result) == ["VERIFIED", "VERIFIED"]
    assert result["findings"][1]["evidence"]["matched_by"] == "title"
    assert result["coverage"]["decided"] == 2


def test_a_reference_with_a_doi_is_still_matched_to_a_doi_less_record_by_title() -> None:
    report = {
        "title": "Nigeria Demographic and Health Survey 2018",
        "authors": ["National Population Commission"],
        "year": 2019,
        "retracted": False,
    }
    r = {
        "id": "1",
        "doi": "10.9/unknown",
        "title": "Nigeria Demographic and Health Survey 2018",
        "authors": ["National Population Commission"],
        "year": 2019,
    }
    result = run([r], [report], ["1"])
    assert statuses(result) == ["VERIFIED"]


def test_a_doi_not_in_the_catalogue_names_a_record_with_the_same_title() -> None:
    result = run([ref(doi="10.9/other")], [rec()], ["1"])
    f = first(result)
    assert f["status"] == "NEEDS_REVIEW"
    assert f["evidence"]["same_title_in_catalogue"] == "10.1186/s12884-019-2650-0"


def test_a_book_without_a_journal_on_either_side_can_be_verified() -> None:
    book = {
        "title": "The ecology of human development",
        "authors": ["Urie Bronfenbrenner"],
        "year": 1979,
        "doi": "10.2/book",
        "retracted": False,
    }
    r = {
        "id": "1",
        "doi": "10.2/book",
        "title": "The ecology of human development",
        "authors": ["Bronfenbrenner, U."],
        "year": "1979",
    }
    assert statuses(run([r], [book], ["1"])) == ["VERIFIED"]


def test_a_subtitle_left_out_is_noted_not_a_different_title() -> None:
    result = run([ref(title=TITLE + ": a multilevel analysis")], [rec()], ["1"])
    assert statuses(result) == ["VERIFIED"]
    assert (
        "title: subtitle left out on one side" in first(result)["evidence"]["accepted_equivalences"]
    )


def test_missing_retraction_flags_are_one_finding_not_one_per_reference() -> None:
    records = [rec(doi=f"10.1/{i}") for i in range(3)]
    for r in records:
        r.pop("retracted")
    refs = [ref(id=str(i), doi=f"10.1/{i}") for i in range(3)]
    result = run(refs, records, ["0", "1", "2"])
    unknown = [f for f in result["findings"] if "Retraction status" in f["message"]]
    assert len(unknown) == 1 and unknown[0]["evidence"]["references"] == ["0", "1", "2"]


# ------------------------------------------------------------------ bugs 10, 11: claim numbers


def claim(text: str, passage: str) -> dict[str, Any]:
    out = claimtrace({"claims": [{"text": text, "source": {"id": "s", "passage": passage}}]})
    return out["findings"][0]["evidence"]


@pytest.mark.parametrize(
    ("text", "passage", "missing"),
    [
        ("significant (p = .03)", "significant (p = .30)", ["0.03"]),
        ("r = −0.45", "r = 0.45", ["-0.45"]),
        ("r = –0.45", "r = 0.45", ["-0.45"]),
        ("p = .03", "p = 0.03", []),
        ("45.2%", "45.2 per cent of mothers", []),
        ("45.2 percent", "45.2% of mothers", []),
        ("N = 1 200", "N = 1,200", []),
        ("N = 1 200", "N = 1200", []),
        ("aged 18–35", "aged 18-35", []),
    ],
)
def test_claim_numbers(text: str, passage: str, missing: list[str]) -> None:
    assert claim(text, passage)["numbers_missing_from_passage"] == missing


def test_curly_quotes_and_dashes_do_not_stop_an_exact_match() -> None:
    assert claim("Women 'rarely' attend aged 18-35", "Women ‘rarely’ attend aged 18–35 in Oyo")[
        "exact_text"
    ]


# ------------------------------------------------------------------ input files


def test_json_with_a_utf8_bom_or_utf16_is_read(tmp_path: Path) -> None:
    data = {"references": [], "catalogue": [], "citations": []}
    bom = tmp_path / "bom.json"
    bom.write_bytes(b"\xef\xbb\xbf" + json.dumps(data).encode())
    utf16 = tmp_path / "utf16.json"
    utf16.write_text(json.dumps(data), encoding="utf-16")
    assert load(bom) == data and load(utf16) == data


def test_html_report_opens_with_counts_by_status() -> None:
    result = run([ref(), ref(id="2", doi="10.9/none")], [rec()], ["1", "2"])
    page = render_html(result)
    assert "1 VERIFIED" in page and "1 NEEDS_REVIEW" in page


# ------------------------------------------------------------------ security


def test_from_bibtex_refuses_to_write_its_input_over_the_report(tmp_path: Path) -> None:
    bib = tmp_path / "refs.bib"
    bib.write_text("@article{a, title = {T}}", encoding="utf-8")
    out = tmp_path / "out.json"
    code = main(["from-bibtex", str(bib), "--input-out", str(out), "--output", str(out)])
    assert code == 2


def test_a_huge_doi_value_is_trimmed_quickly() -> None:
    import time

    start = time.perf_counter()
    assert normalise_doi("10.1/x" + ")" * 200_000) == "10.1/x"
    assert time.perf_counter() - start < 2
