"""Independent archive-gated statement-page coverage test for ``budget_pdf.plans``.

Searches every page of a budget plan, supplementary budget, or annual accounts
PDF with its own plain-text statement-title matcher (independent of
``budget_pdf.plans.title`` and ``classify_non_statement_page``) and verifies
that every matching page either:

- belongs to a table read into ``Reading.tables``,
- is collected as ``Reading.outlined``,
- is listed in ``Reading.skipped`` with an explicit reason, or
- is genuinely a section divider, table of contents, or footnote sheet (never a
  memo page carrying figures or a Teilfinanzplan B project list).

Also proves the coverage check goes red when a read table or a memo page is
dropped from the reading.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path

import pytest

from budget_pdf.plans import INTENTIONAL_SKIP_REASONS, read_tables
from budget_pdf.text import Line, Page, Word, read_pages
from haushaltsrecht import SCHLESWIG_HOLSTEIN
from malenter.reading import Reading

pytestmark = pytest.mark.integration

# Independent plain-text statement title matcher (never calls budget_pdf.plans.title).
_STATEMENT_TITLE_RE = re.compile(
    r"^\s*(?:Teil)?(?:Ergebnis|Finanz)(?:plan|rechnung)\b",
    re.IGNORECASE,
)
_AMOUNT_RE = re.compile(r"(?:^|\s)-?\d{1,3}(?:\.\d{3})+(?:,\d{2}-?)?(?:\s|$)|\d+,\d{2}-?")
_TOC_ENTRY_RE = re.compile(r"\s\d{1,4}$")
_FOOTNOTE_START_RE = re.compile(r"^\d+\s+[A-ZÄÖÜ]")
_DIVIDER_FOOTER_RE = re.compile(
    r"^(?:\d+(?:\s*/\s*\d+)?|Seite\s+\d+(?:\s+von\s+\d+)?|erstellt\s+am\b.*|\ufffd+)$",
    re.IGNORECASE,
)


def _is_excused_non_statement_page(page: Page, title_idx: int) -> bool:
    """Excuse ONLY dividers, tables of contents, and footnote sheets (never memo or Teilfinanzplan B)."""
    lines = [ln.text.strip() for ln in page.lines if ln.text.strip()]
    if not lines:
        return True
    low_joined = " ".join(lines[:15]).lower()
    # Never excuse memo pages or Teilfinanzplan B project lists: those must appear in Reading.skipped.
    if "nachrichtlich" in low_joined:
        return False
    if any(
        re.match(
            r"^Teilfinanzplan(?:\s+(?:19|20)\d{2})?(?:\s*[,–-]\s*|\s+)B\.?(?:\s+.*)?$",
            ln,
            re.IGNORECASE,
        )
        for ln in lines[:10]
    ):
        return False

    has_amounts = any(_AMOUNT_RE.search(ln) for ln in lines)

    # 1. Table of contents: explicit heading, or multiple TOC-style lines with trailing page numbers
    #    (or multiple bare statement headings like Ergebnisplan + Finanzplan without amounts).
    if "inhaltsverzeichnis" in low_joined or any(ln.lower() == "inhalt" for ln in lines[:5]):
        return True
    if not has_amounts:
        toc_lines = sum(1 for ln in lines if _TOC_ENTRY_RE.search(ln))
        if toc_lines >= 3:
            return True
        bare_overall = {ln for ln in lines if ln in ("Ergebnisplan", "Finanzplan")}
        if len(bare_overall) >= 2 and "in EUR" not in " ".join(lines):
            return True

    # 2. Section divider: very short page (<= 4 non-empty lines) with no amounts and only title/footer.
    if not has_amounts and len(lines) <= 4:
        first_word = page.lines[title_idx].text.strip().split()[0]
        others = [ln for i, ln in enumerate(page.lines) if i != title_idx and ln.text.strip()]
        if all(
            _DIVIDER_FOOTER_RE.match(ln.text.strip()) or ln.text.strip().startswith(first_word)
            for ln in others
        ):
            return True

    # 3. Footnote sheet (e.g. annual accounts footnote page): no amounts, no "in EUR" header,
    #    first body line after title / "Monate:" starts with a numbered footnote ("1 Bei Ämtern...").
    if not has_amounts and "in EUR" not in " ".join(lines[:15]):
        after = [ln.text.strip() for ln in page.lines[title_idx + 1 :] if ln.text.strip()]
        body = [ln for ln in after if not ln.lower().startswith("monate:")]
        if body and _FOOTNOTE_START_RE.match(body[0]):
            return True

    return False


def find_uncovered_statement_pages(
    pages: Sequence[Page],
    reading: Reading,
) -> list[tuple[int, str]]:
    """Return ``(page_number, title_text)`` for any statement-titled page unaccounted for."""
    read_pages_set = {p for table in reading.tables for p in table.pages}
    outlined_set = set(reading.outlined)
    skipped_set = {p for p, _reason in reading.skipped}
    uncovered: list[tuple[int, str]] = []

    for page in pages:
        if page.number in outlined_set or page.outlined:
            continue
        if page.number in read_pages_set or page.number in skipped_set:
            continue
        match_idx: int | None = None
        for idx, ln in enumerate(page.lines[:8]):
            txt = ln.text.strip()
            if _STATEMENT_TITLE_RE.match(txt) and len(txt) < 80:
                match_idx = idx
                break
        if match_idx is None:
            continue
        if _is_excused_non_statement_page(page, match_idx):
            continue
        uncovered.append((page.number, page.lines[match_idx].text.strip()))
    return uncovered


def test_statement_coverage_goes_red_when_a_table_is_dropped(sheet, table_rows) -> None:
    """Dropping one table from a Reading must fail the independent statement-page coverage check."""
    ov_fin = sheet("financial", 2025, units=()).rows(table_rows("financial")).page(10)
    ov_fin.lines[0].words[0].text = "Finanzplan"
    partial = (
        sheet("result", 2025, units=(("Budgetgruppe", "1201", "1.1.1", "Verwaltung"),))
        .rows(table_rows("result"))
        .page(20)
    )
    pages = [ov_fin, partial]
    reading = read_tables(pages, profile=SCHLESWIG_HOLSTEIN)

    assert find_uncovered_statement_pages(pages, reading) == []

    dropped = Reading(
        tables=[t for t in reading.tables if not (t.overall and t.statement == "financial")],
        skipped=list(reading.skipped),
        outlined=list(reading.outlined),
        pages=reading.pages,
    )
    uncovered = find_uncovered_statement_pages(pages, dropped)
    assert uncovered == [(10, "Finanzplan 2025")]


def test_independent_coverage_goes_red_when_memo_page_is_unlisted() -> None:
    """M3: a memo page NOT listed in Reading.skipped must fail the independent coverage check."""
    lines_text = [
        "Finanzrechnung 2024",
        "Monate: 1 bis 13",
        "nachrichtlich davon:",
        "Fremde Finanzmittel nach § 14 GemHVO-Doppik in EUR",
        "Bestand Vorjahr 1.892.915,97",
    ]
    lines: list[Line] = []
    for idx, text in enumerate(lines_text):
        y = 750.0 - idx * 14.0
        x = 50.0
        words: list[Word] = []
        for tok in text.split():
            words.append(Word(tok, x, x + len(tok) * 6.0, y, y + 10.0))
            x += len(tok) * 6.0 + 8.0
        lines.append(Line(words=words))
    memo_page = Page(number=92, lines=lines)

    reading = read_tables([memo_page], profile=SCHLESWIG_HOLSTEIN)
    assert find_uncovered_statement_pages([memo_page], reading) == []

    without_skip = Reading(tables=[], skipped=[], outlined=[], pages=1)
    assert find_uncovered_statement_pages([memo_page], without_skip) == [
        (92, "Finanzrechnung 2024")
    ]


def _archive_statement_pdfs(archive: Path) -> list[Path]:
    pdfs: list[Path] = []
    for pdf in sorted(archive.rglob("*.pdf")):
        if not pdf.is_file():
            continue
        low = pdf.name.lower()
        if (
            low.startswith("haushaltsplan_")
            or (low.startswith("jahresabschluss_") and "kurverwaltung" not in low)
            or "nachtragshaushaltsplan" in low
        ):
            pdfs.append(pdf)
    return pdfs


@pytest.mark.parametrize("shard", range(8))
@pytest.mark.timeout(600)
def test_every_archived_statement_page_is_read_classified_or_skipped(
    archive: Path, shard: int
) -> None:
    """Every statement-titled page across all archived plans, supplements and accounts is accounted for."""
    all_pdfs = _archive_statement_pdfs(archive)
    assert len(all_pdfs) >= 16, f"expected >= 16 archived budget PDFs, found {len(all_pdfs)}"

    for pdf in all_pdfs[shard::8]:
        pages = list(read_pages(pdf))
        reading = read_tables(pages, profile=SCHLESWIG_HOLSTEIN)
        unexpected_skipped = [
            (pg, reason) for pg, reason in reading.skipped if reason not in INTENTIONAL_SKIP_REASONS
        ]
        assert unexpected_skipped == [], (
            f"{pdf.name}: unexpected skipped pages {unexpected_skipped}"
        )
        uncovered = find_uncovered_statement_pages(pages, reading)
        assert uncovered == [], f"{pdf.name}: uncovered statement-titled pages {uncovered}"

        # For every yearly budget plan, verify both overall result and overall financial plans exist.
        if pdf.name.lower().startswith("haushaltsplan_"):
            overall_stmts = {t.statement for t in reading.tables if t.overall}
            assert overall_stmts == {"result", "financial"}, (
                f"{pdf.name}: expected overall result & financial plans, got {overall_stmts}"
            )
