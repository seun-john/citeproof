# Changelog

## Unreleased

- `check` and `claims` reports have a `coverage` block (references with or without a catalogue record; claims that need a person), a one-line summary on stderr and in the HTML report.
- `--min-coverage PCT`: exit 3 when fewer than PCT percent of items were decided and nothing else failed.
- `check`: an abbreviated journal name (`Nat Prod Rep`) is accepted as the catalogue's full name (`Natural Product Reports`), and a `RETRACTED:` / `Retraction:` / `Withdrawn:` prefix on the catalogue title is ignored in the title comparison. Both are listed in `accepted_equivalences` on the finding. Different journals are still `METADATA_MISMATCH`.
- Add a static browser demo in `docs/` that runs CiteProof's Python with Pyodide (`scripts/sync_citeproof.py` keeps its copy identical to `src/citeproof`). The demo does not change the CiteProof package.

- `check`: authors match on surname and first initial (`Adewuyi, E. O.` = `Emmanuel O. Adewuyi`); APA and Vancouver author strings and Crossref author objects are read; text is compared without accents (NFC/NFD, Yoruba tone marks); more DOI spellings are recognised; duplicates are found across DOI and title; numeric citation and reference ids are accepted; catalogue records without a DOI are matched by title instead of stopping the run; a field missing on both sides and a subtitle left out on one side are not mismatches; a missing retraction flag is one finding.
- `from-bibtex`: a corporate author containing "and" stays one author; LaTeX accents become Unicode; `--input-out` may not be the same file as `--output` or `--html`.
- `claims`: `.03`, minus signs, en-dash signs, "per cent" and space-separated thousands are read; curly quotes and dashes do not stop an exact-wording match.
- JSON input with a UTF-8 byte-order mark or in UTF-16 is accepted. The HTML report opens with counts by status.

## 0.1.0

First release.

- `citeproof check`: compare references with a catalogue you supply (DOI, title, authors, year, journal), find duplicates, uncited references, missing bibliography entries and supplied retraction flags.
- `citeproof claims`: attach source passages to claims and flag missing citations, unavailable passages, abstract-only evidence and number discrepancies.
- `citeproof from-bibtex`: turn a .bib file into check input.
