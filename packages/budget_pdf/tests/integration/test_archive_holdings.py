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
from decimal import Decimal
from pathlib import Path

import pytest

from budget_pdf.holdings import read_holdings_overviews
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


@pytest.mark.timeout(120)
def test_archived_malente_holdings_overviews_read_match_and_pass_sum_checks(
    archive: Path,
) -> None:
    """Every archived Malente PDF reads whole, resolves all names, checks precision, and passes sums."""
    malente_dir = REPO_ROOT / "instances" / "malente"
    inst_raw = tomllib.loads((malente_dir / "instance.toml").read_text(encoding="utf-8"))
    state = str(inst_raw["state"])
    org_config = load_organisations_config(malente_dir / "organisations.toml")

    by_name = {p.name: p for p in archive.rglob("*.pdf")}
    total_facts = 0
    total_checks = 0
    matched_org_keys: set[str] = set()
    years_by_metric: dict[str, set[int]] = {}
    pinned_seen: dict[tuple[str, str, str, int, str, str], Decimal] = {}
    pinned_footnotes: dict[tuple[str, str, str, int, str], str | None] = {}
    unstated_by_key: dict[tuple[str, int, str], list[tuple[int, Decimal]]] = {}
    accounts_by_key: dict[tuple[str, int, str], list[tuple[int, Decimal]]] = {}

    for fname, kind, year in _ARCHIVE_DOCS:
        pdf_path = by_name.get(fname)
        assert pdf_path is not None, f"Archived PDF {fname!r} missing under {archive}"
        reading = read_holdings_overviews(
            pdf_path,
            document_kind=kind,
            document_year=year,
            state=state,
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
            # LOW-6 invariant: no inferred actual outside Nr. 16 subtables anywhere in the archive
            assert not (
                fact.basis == "actual"
                and fact.basis_inferred
                and fact.overview != "nr16_investments"
            ), f"{fname} p.{fact.page}: unexpected inferred actual in {fact.overview}"
            years_by_metric.setdefault(fact.metric, set()).add(fact.fiscal_year)
            if fact.unit == "EUR":
                assert fact.precision_eur is not None and fact.precision_eur >= 1
                assert int(fact.value) % fact.precision_eur == 0, (
                    f"{fname} p.{fact.page}: value {fact.value} not divisible by "
                    f"precision_eur={fact.precision_eur} ({fact.printed_name} {fact.metric})"
                )
            if fact.is_municipality_total:
                org_key = ""
                pinned_seen[
                    (fname, fact.overview, "", fact.fiscal_year, fact.metric, fact.basis)
                ] = fact.value
                pinned_footnotes[(fname, fact.overview, "", fact.fiscal_year, fact.metric)] = (
                    fact.footnote
                )
            else:
                entry = match_printed_organisation(
                    org_config, fact.printed_name, fiscal_year=fact.fiscal_year
                )
                org_key = entry.key
                matched_org_keys.add(org_key)
                pinned_seen[
                    (fname, fact.overview, org_key, fact.fiscal_year, fact.metric, fact.basis)
                ] = fact.value
                pinned_footnotes[(fname, fact.overview, org_key, fact.fiscal_year, fact.metric)] = (
                    fact.footnote
                )

            if kind == "annual_accounts":
                accounts_by_key.setdefault((org_key, fact.fiscal_year, fact.metric), []).append(
                    (year, fact.value)
                )
            elif fact.basis == "unstated":
                unstated_by_key.setdefault((org_key, fact.fiscal_year, fact.metric), []).append(
                    (year, fact.value)
                )

        if fname == "Haushaltsplan_2022.pdf":
            assert [pno for pno, _reason in reading.skipped] == [73, 75]
        elif fname == "Haushaltsplan_2024.pdf":
            assert len(reading.skipped) == 1
            assert reading.skipped[0][0] == 55 and "'2'" in reading.skipped[0][1]
        elif fname == "Jahresabschluss_2022_ohne_Teilrechnungen.pdf":
            assert len(reading.skipped) == 1
            assert reading.skipped[0][0] == 54 and "'1'" in reading.skipped[0][1]
        elif fname == "Jahresabschluss_2023_ohne_Teilrechnungen.pdf":
            assert len(reading.skipped) == 1
            assert reading.skipped[0][0] == 36 and "'1'" in reading.skipped[0][1]
        else:
            assert reading.skipped == (), (
                f"Unexpected skipped entries for {fname}: {reading.skipped}"
            )

    assert total_facts == 1065
    assert total_checks >= 150
    # LOW-7: verify 2019-2029 span honestly per metric rather than across unrelated metrics.
    for full_span_metric in ("loans", "investments", "total_debt_core", "total_debt_i"):
        metric_years = years_by_metric[full_span_metric]
        assert set(range(2019, 2030)).issubset(metric_years), (
            f"Metric {full_span_metric!r} missing years from 2019..2029: "
            f"{sorted(set(range(2019, 2030)) - metric_years)}"
        )
    # LOW-2 / LOW-1: count unstated figures & keys beside annual accounts accurately (latest vs latest
    # and per-figure against latest annual accounts, rather than conflating multi-plan sets).
    unstated_keys_with_accounts = sorted(set(unstated_by_key) & set(accounts_by_key))
    latest_accounts = {k: max(accounts_by_key[k])[1] for k in unstated_keys_with_accounts}
    latest_unstated_differ = [
        k for k in unstated_keys_with_accounts if max(unstated_by_key[k])[1] != latest_accounts[k]
    ]
    no_reading_matches_accounts = [
        k
        for k in unstated_keys_with_accounts
        if not ({v for _yr, v in unstated_by_key[k]} & {v for _yr, v in accounts_by_key[k]})
    ]
    unstated_figures_beside_accounts = [
        (k, yr, val) for k in unstated_keys_with_accounts for yr, val in unstated_by_key[k]
    ]
    unstated_figures_differing = [
        item for item in unstated_figures_beside_accounts if item[2] != latest_accounts[item[0]]
    ]
    assert len(unstated_keys_with_accounts) == 39, (
        f"Expected 39 unstated keys beside annual accounts, got {len(unstated_keys_with_accounts)}"
    )
    assert len(latest_unstated_differ) == 16, (
        f"Expected 16 keys where latest unstated reading differs from latest accounts, got {len(latest_unstated_differ)}"
    )
    assert len(no_reading_matches_accounts) == 10, (
        f"Expected 10 keys where no unstated reading equals any accounts value, got {len(no_reading_matches_accounts)}"
    )
    assert len(unstated_figures_beside_accounts) == 96, (
        f"Expected 96 unstated figures beside annual accounts, got {len(unstated_figures_beside_accounts)}"
    )
    assert len(unstated_figures_differing) == 45, (
        f"Expected 45 of 96 unstated figures differing from latest annual accounts, got {len(unstated_figures_differing)}"
    )
    # Every non-municipality holding in organisations.toml appears in the archive
    expected_holdings = {o.key for o in org_config.organisations if o.kind != "municipality"}
    assert matched_org_keys == expected_holdings

    # Pin verified real figures across every overview and layout (LOW-6, MED-2, LOW-3, LOW-2):
    expected_pinned: dict[tuple[str, str, str, int, str, str], Decimal] = {
        # Nr. 13 overview (Plan 2024 p. 54)
        (
            "Haushaltsplan_2024.pdf",
            "nr13_overview",
            "kurverwaltung-malente",
            2024,
            "capital",
            "plan",
        ): Decimal("350000"),
        # Annex 4.4 (JA 2025 p. 35 — MED-2 Kurverwaltung row)
        (
            "Jahresabschluss_2025_ohne_Teilrechnungen.pdf",
            "annex44_overview",
            "kurverwaltung-malente",
            2023,
            "holder_payment",
            "actual",
        ): Decimal("-135000"),
        (
            "Jahresabschluss_2025_ohne_Teilrechnungen.pdf",
            "annex44_overview",
            "kurverwaltung-malente",
            2023,
            "result",
            "actual",
        ): Decimal("-134000"),
        # Nr. 14 single-org layout (Plan 2020 p. 60, unlabelled equity -> unstated) and matrix layout (Plan 2023 p. 66)
        (
            "haushaltsplan_2020.pdf",
            "nr14_financial_position",
            "kurverwaltung-malente",
            2018,
            "equity",
            "unstated",
        ): Decimal("1037000"),
        (
            "Haushaltsplan_2023.pdf",
            "nr14_financial_position",
            "gemeindewerke-malente-gmbh",
            2023,
            "result",
            "plan",
        ): Decimal("0"),
        # Nr. 15 loans (Plan 2021 p. 51 and Plan 2026 p. 72)
        (
            "Haushaltsplan_2021.pdf",
            "nr15_loans",
            "kurverwaltung-malente",
            2017,
            "loans",
            "actual",
        ): Decimal("689000"),
        (
            "Haushaltsplan_2026.pdf",
            "nr15_loans",
            "kurverwaltung-malente",
            2023,
            "loans",
            "actual",
        ): Decimal("245000"),
        # Nr. 16 investments (Plan 2021 p. 52 and Plan 2026 p. 73)
        (
            "Haushaltsplan_2021.pdf",
            "nr16_investments",
            "kurverwaltung-malente",
            2017,
            "investments",
            "plan",
        ): Decimal("163000"),
        (
            "Haushaltsplan_2026.pdf",
            "nr16_investments",
            "mats-gmbh",
            2022,
            "investments",
            "actual",
        ): Decimal("2000"),
        # Nr. 17 total debt horizontal (Plan 2020 p. 68, Plan 2021 p. 53) and transposed (Plan 2026 p. 74): unlabelled -> unstated
        (
            "haushaltsplan_2020.pdf",
            "nr17_total_debt",
            "",
            2018,
            "total_debt_i",
            "unstated",
        ): Decimal("14300000"),
        (
            "Haushaltsplan_2021.pdf",
            "nr17_total_debt",
            "",
            2017,
            "total_debt_core",
            "unstated",
        ): Decimal("7080000"),
        (
            "Haushaltsplan_2026.pdf",
            "nr17_total_debt",
            "",
            2023,
            "total_debt_core",
            "unstated",
        ): Decimal("16020000"),
    }
    for key, expected_val in expected_pinned.items():
        assert pinned_seen.get(key) == expected_val, (
            f"Pinned archive figure mismatch for {key}: got {pinned_seen.get(key)!r}"
        )

    # Req 1: pin real footnotes that change what figures mean across the archive
    fn_2023_eq = pinned_footnotes.get(
        (
            "Haushaltsplan_2023.pdf",
            "nr14_financial_position",
            "kurverwaltung-malente",
            2021,
            "equity",
        )
    )
    assert fn_2023_eq is not None and "vorläufige Werte" in fn_2023_eq

    for gwm_key in ("gemeindewerke-malente-aoer", "gemeindewerke-malente-gmbh"):
        fn_2026 = pinned_footnotes.get(
            ("Haushaltsplan_2026.pdf", "nr14_financial_position", gwm_key, 2024, "equity")
        )
        assert fn_2026 is not None and "dem Wirtschaftsplan 2025 entnommen" in fn_2026

    fn_2020_kam = pinned_footnotes.get(
        ("haushaltsplan_2020.pdf", "nr13_overview", "kurverwaltung-malente", 2018, "holder_payment")
    )
    assert fn_2020_kam is not None and "kameralistischem Haushalt" in fn_2020_kam

    fn_2020_nr17 = pinned_footnotes.get(
        ("haushaltsplan_2020.pdf", "nr17_total_debt", "", 2018, "total_debt_i")
    )
    assert fn_2020_nr17 is not None and "kameralistischem Haushalt" in fn_2020_nr17

    fn_ja2025_dissolved = pinned_footnotes.get(
        (
            "Jahresabschluss_2025_ohne_Teilrechnungen.pdf",
            "annex44_overview",
            "kurverwaltung-malente",
            2023,
            "holder_payment",
        )
    )
    assert fn_ja2025_dissolved is not None and "aufgelöst" in fn_ja2025_dissolved
