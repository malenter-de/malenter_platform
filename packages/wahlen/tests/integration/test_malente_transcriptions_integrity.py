"""Integrity tests for checked-in Malente printed-report transcriptions and references.

Verifies machine-decidable invariants across checked-in files without reading
external archives:
- Finding 1: 1954 Malente entitled voters equal the Kreis Eutin column remainder
  (61,992 minus the nine other municipalities = 7,234) in both the transcription
  JSON and ``docs/research/elections-2026-12.md``.
- Finding 3: every page reference cited beside a transcribed report in
  ``docs/research/elections-2026-12.md`` matches ``report.pdf_pages`` or
  ``report.printed_pages`` in the corresponding transcription JSON.
- Finding 8: every statewide ``[[official_total]]`` entry in
  ``official_totals_010000000000.toml`` comes from a different PDF (distinct
  SHA-256) than the transcription it is compared against.
"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[4]
TRANSCRIPTIONS_DIR = REPO_ROOT / "instances" / "malente" / "elections" / "transcriptions"
RESEARCH_NOTE = REPO_ROOT / "docs" / "research" / "elections-2026-12.md"
OFFICIAL_TOTALS = (
    REPO_ROOT
    / "packages"
    / "wahlen"
    / "src"
    / "wahlen"
    / "data"
    / "official_totals_010000000000.toml"
)

_PAGE_REF_RE = re.compile(r"\bpp?\.\s*(\d+)(?:\s*[–-]\s*(\d+))?")
_KREIS_EUTIN_TOTAL_1954 = 61_992
_KREIS_EUTIN_OTHER_NINE_1954 = (5398, 10276, 2294, 11663, 5017, 5494, 6210, 2938, 5468)


def test_1954_entitled_voters_match_kreis_eutin_column_sum() -> None:
    """Finding 1: 1954 Malente entitled voters must equal Kreis Eutin column remainder (7,234)."""
    expected = _KREIS_EUTIN_TOTAL_1954 - sum(_KREIS_EUTIN_OTHER_NINE_1954)
    assert expected == 7234

    doc = json.loads((TRANSCRIPTIONS_DIR / "landtagswahl-1954.json").read_text(encoding="utf-8"))
    entitled = doc["contests"][0]["rows"][0]["counts"]["Wahlberechtigte"]
    assert entitled == expected, f"landtagswahl-1954.json entitled={entitled}, expected {expected}"

    note_lines = [
        line
        for line in RESEARCH_NOTE.read_text(encoding="utf-8").splitlines()
        if "1226-1-7-80-9-54.pdf" in line and "|" in line
    ]
    assert len(note_lines) == 1
    assert "7,234" in note_lines[0], (
        f"research note line disagrees with column sum: {note_lines[0]}"
    )


def test_research_note_page_numbers_match_transcriptions() -> None:
    """Finding 3: every page cited beside a transcribed PDF in the research note matches its JSON."""
    pages_by_file: dict[str, set[int]] = {}
    for path in sorted(TRANSCRIPTIONS_DIR.glob("*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        fname = doc["report"]["file"]
        allowed = pages_by_file.setdefault(fname, set())
        allowed.update(int(p) for p in doc["report"]["pdf_pages"])
        allowed.update(int(p) for p in doc["report"].get("printed_pages", []) if p.isdigit())

    mismatches: list[str] = []
    for line_no, line in enumerate(RESEARCH_NOTE.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.startswith("|"):
            continue
        matched_files = [fn for fn in pages_by_file if fn in line]
        if len(matched_files) != 1:
            continue
        fname = matched_files[0]
        allowed = pages_by_file[fname]
        # Only inspect the primary source (before any parenthetical verification note)
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 4:
            continue
        src_cell = cells[3].split("(", 1)[0]
        if fname not in src_cell:
            continue
        for m in _PAGE_REF_RE.finditer(src_cell):
            start_p = int(m.group(1))
            end_p = int(m.group(2)) if m.group(2) else start_p
            cited = set(range(start_p, end_p + 1))
            if not cited.issubset(allowed):
                mismatches.append(
                    f"line {line_no} ({fname}): cited {sorted(cited)} not subset of {sorted(allowed)}"
                )

    assert not mismatches, "Research note page mismatches:\n" + "\n".join(mismatches)


def test_official_totals_do_not_compare_transcription_against_same_report() -> None:
    """Finding 8: official state totals for transcribed elections must cite an independent report."""
    raw = tomllib.loads(OFFICIAL_TOTALS.read_text(encoding="utf-8"))
    by_year = {int(entry["year"]): entry for entry in raw["official_total"]}

    circular: list[str] = []
    for path in sorted(TRANSCRIPTIONS_DIR.glob("landtagswahl-*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        year = int(doc["election"]["year"])
        if year not in by_year:
            continue
        entry = by_year[year]
        if str(entry["sha256"]).lower() == str(doc["report"]["sha256"]).lower():
            circular.append(
                f"{year}: official_totals cites the same report {entry['report']} "
                f"({entry['sha256'][:12]}) as {path.name}"
            )

    assert not circular, "Circular official_totals comparisons:\n" + "\n".join(circular)
