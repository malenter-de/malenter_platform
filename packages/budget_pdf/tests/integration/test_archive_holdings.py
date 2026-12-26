"""Archive-gated integration test verifying all archived Malente holdings overviews.

Reads all 12 archived Malente PDFs whole (budget plans 2020–2026, 1st
supplementary budget 2026, and annual accounts 2022–2025) through
:func:`budget_pdf.holdings.read_holdings_overviews`, verifies zero failed
printed-sum checks, verifies ``precision_eur`` divides every EUR value cleanly,
and verifies every single printed organisation name resolves against
``instances/malente/organisations.toml``.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from budget_pdf.holdings import read_holdings_overviews
from haushaltsrecht import get_state_profile
from malenter.organisations import load_organisations_config, match_printed_organisation

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[4]

# All 12 archived PDFs with readable holdings overviews, read whole (no page slices).
_ARCHIVE_DOCS: tuple[tuple[str, str, int], ...] = (
    ("haushaltsplan_2020.pdf", "budget_plan", 2020),
    ("Haushaltsplan_2021.pdf", "budget_plan", 2021),
    ("Haushaltsplan_2022.pdf", "budget_plan", 2022),
    ("Haushaltsplan_2023.pdf", "budget_plan", 2023),
    ("Haushaltsplan_2024.pdf", "budget_plan", 2024),
    ("Haushaltsplan_2025.pdf", "budget_plan", 2025),
    ("Haushaltsplan_2026.pdf", "budget_plan", 2026),
    (
        "1._Nachtragshaushaltssatzung_und_1._Nachtragshaushaltsplan_2026_Seite_1-236.pdf",
        "supplementary_budget",
        2026,
    ),
    ("Jahresabschluss_2022_ohne_Teilrechnungen.pdf", "annual_accounts", 2022),
    ("Jahresabschluss_2023_ohne_Teilrechnungen.pdf", "annual_accounts", 2023),
    ("Jahresabschluss_2024_ohne_Teilrechnungen.pdf", "annual_accounts", 2024),
    ("Jahresabschluss_2025_ohne_Teilrechnungen.pdf", "annual_accounts", 2025),
)


def test_archived_malente_holdings_overviews_read_match_and_pass_sum_checks(
    archive: Path,
) -> None:
    """Every archived Malente PDF reads whole, resolves all names, checks precision, and passes sums."""
    malente_dir = REPO_ROOT / "instances" / "malente"
    inst_raw = tomllib.loads((malente_dir / "instance.toml").read_text(encoding="utf-8"))
    profile = get_state_profile(str(inst_raw["state"]))
    org_config = load_organisations_config(malente_dir / "organisations.toml")

    by_name = {p.name: p for p in archive.rglob("*.pdf")}
    total_facts = 0
    total_checks = 0
    matched_org_keys: set[str] = set()
    years_seen: set[int] = set()

    for fname, kind, year in _ARCHIVE_DOCS:
        pdf_path = by_name.get(fname)
        assert pdf_path is not None, f"Archived PDF {fname!r} missing under {archive}"
        reading = read_holdings_overviews(
            pdf_path,
            document_kind=kind,
            document_year=year,
            profile=profile,
        )
        assert len(reading.facts) > 0, f"{fname} yielded no holdings facts"
        total_facts += len(reading.facts)
        total_checks += len(reading.sum_checks)

        for chk in reading.sum_checks:
            assert chk.status in ("exact", "rounding"), (
                f"{fname} p.{chk.page}: failed check {chk.check_kind} {chk.subject} "
                f"(printed={chk.printed_value}, computed={chk.computed_value}, tol={chk.tolerance})"
            )

        for fact in reading.facts:
            years_seen.add(fact.fiscal_year)
            if fact.unit == "EUR":
                assert fact.precision_eur is not None and fact.precision_eur >= 1
                assert int(fact.value) % fact.precision_eur == 0, (
                    f"{fname} p.{fact.page}: value {fact.value} not divisible by "
                    f"precision_eur={fact.precision_eur} ({fact.printed_name} {fact.metric})"
                )
            if fact.is_municipality_total:
                continue
            entry = match_printed_organisation(
                org_config, fact.printed_name, fiscal_year=fact.fiscal_year
            )
            matched_org_keys.add(entry.key)

        if fname == "Haushaltsplan_2022.pdf":
            assert [pno for pno, _reason in reading.skipped] == [73, 75]

    assert total_facts >= 1000
    assert total_checks >= 150
    # Covers 2019 through 2029 (Req 4)
    assert min(years_seen) <= 2019
    assert max(years_seen) >= 2029
    # Every non-municipality holding in organisations.toml appears in the archive
    expected_holdings = {o.key for o in org_config.organisations if o.kind != "municipality"}
    assert matched_org_keys == expected_holdings
