"""Archive-gated integration test for annual accounts single-account items.

Reads archived annual accounts PDFs from ``BUDGET_PDF_ARCHIVE`` (skipped cleanly
when unset), maps them through ``haushalt.load.map_reading`` into a
:class:`PublishedRelease`, freezes them via ``haushalt.freeze.freeze_release``
against ``spec/api/haushalt.openapi.yaml``, and verifies:

- every archived annual accounts year freezes cleanly with zero item-sum
  mismatch warnings;
- for 2025, rows 1, 2, 4, 5 and 7 in ``accounts/2025.json`` match every
  released single-account figure (account number, printed label, page, and
  column-aligned euro amounts) in exact printed order, and every row's items
  sum to its row total within half a euro per item;
- statements and rows without single accounts (such as ``financial``) carry
  ``items: []``.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from haushalt.answers import (
    ACCOUNTS_UNIT_SLUG,
    AccountsItemsMismatch,
    AmountRow,
    DocumentRow,
    PublishedRelease,
    UnitRow,
    accounts_column_role,
)
from haushalt.caveats import compute_caveat_checks
from haushalt.freeze import freeze_release, load_contract_validator
from haushalt.income import compute_income_checks
from haushalt.load import map_reading, read_pdf
from haushalt.schedules import reconcile_schedules
from haushalt.statement_checks import compute_accounts_column_checks, compute_cash_checks
from haushaltsrecht import SCHLESWIG_HOLSTEIN
from malenter.freeze import ReleaseRow

pytestmark = pytest.mark.integration

_ACCOUNTS_PDF_RE = re.compile(r"^jahresabschluss_(\d{4})_.*\.pdf$", re.IGNORECASE)
_SYNTHETIC_ARS = "999990000000"
_NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)


def _find_archived_accounts_pdfs(archive: Path) -> dict[int, Path]:
    found: dict[int, Path] = {}
    for pdf in sorted(archive.rglob("*.pdf")):
        if not pdf.is_file():
            continue
        match = _ACCOUNTS_PDF_RE.fullmatch(pdf.name)
        if match is not None:
            found[int(match.group(1))] = pdf
    return found


def _published_release_for_accounts(
    pdfs_by_year: dict[int, Path],
) -> tuple[PublishedRelease, dict[int, tuple[AmountRow, ...]]]:
    docs: list[DocumentRow] = []
    units: list[UnitRow] = []
    all_amounts: list[AmountRow] = []
    amounts_by_year: dict[int, tuple[AmountRow, ...]] = {}

    for year in sorted(pdfs_by_year):
        pdf = pdfs_by_year[year]
        reading, digest, _ = read_pdf(pdf, profile=SCHLESWIG_HOLSTEIN)
        mapped = map_reading(reading, profile=SCHLESWIG_HOLSTEIN)
        passing = [t for t in mapped.tables if t.check_status in ("exact", "rounding")]
        held_back = len(mapped.tables) - len(passing)
        docs.append(
            DocumentRow(
                plan_year=year,
                kind="annual_accounts",
                title=f"Jahresabschluss {year}",
                official_url=f"https://example.invalid/jahresabschluss-{year}.pdf",
                sha256=digest,
                pages=reading.pages,
                fetched_at=_NOW,
                tables=len(passing),
                held_back=held_back,
            )
        )
        units.append(
            UnitRow(
                plan_year=year,
                slug=ACCOUNTS_UNIT_SLUG,
                level="Jahresabschluss",
                key=None,
                code=None,
                name="Jahresabschluss",
                parent_slug=None,
            )
        )
        year_amounts: list[AmountRow] = []
        for tbl in passing:
            unit_slug = mapped.units[tbl.unit_index].slug
            for ln in tbl.lines:
                for amt in ln.amounts:
                    year_amounts.append(
                        AmountRow(
                            ars=_SYNTHETIC_ARS,
                            plan_year=year,
                            statement=tbl.statement,
                            unit_slug=unit_slug,
                            part=tbl.part,
                            position=ln.position,
                            row_no=ln.row_no,
                            item_no=ln.item_no,
                            breakdown=ln.breakdown,
                            is_total=ln.is_total,
                            account_groups=ln.account_groups,
                            label=ln.label,
                            column_no=amt.column_no,
                            kind=amt.kind,
                            fiscal_year=amt.fiscal_year,
                            amount_eur=amt.amount_eur,
                            check_status=tbl.check_status,
                            document_sha256=digest,
                            page=ln.page,
                        )
                    )
        amounts_by_year[year] = tuple(year_amounts)
        all_amounts.extend(year_amounts)

    release = PublishedRelease(
        release=ReleaseRow(
            release_id=1,
            dataset_id="haushalt",
            label="2026-12-22.1",
            released_at=_NOW,
            licence="CC-BY-4.0",
            ars=_SYNTHETIC_ARS,
            area_name="Testgemeinde",
        ),
        documents=tuple(docs),
        units=tuple(units),
        amounts=tuple(all_amounts),
        schedule_checks=reconcile_schedules((), profile=SCHLESWIG_HOLSTEIN).checks,
        profile=SCHLESWIG_HOLSTEIN,
    )
    release = replace(release, income_checks=compute_income_checks(release))
    release = replace(release, caveat_checks=compute_caveat_checks(release))
    release = replace(release, accounts_column_checks=compute_accounts_column_checks(release))
    release = replace(release, cash_checks=compute_cash_checks(release))
    return release, amounts_by_year


@pytest.mark.timeout(180)
def test_archived_accounts_2025_rows_1_2_4_5_7_match_released_figures(
    archive: Path,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """Archived annual accounts 2019-2025 freeze cleanly and 2025 rows 1, 2, 4, 5, 7 match released items."""
    pdfs = _find_archived_accounts_pdfs(archive)
    assert 2025 in pdfs, f"Missing archived 2025 annual accounts PDF under {archive}"

    published, amounts_by_year = _published_release_for_accounts(pdfs)
    out_dir = tmp_path / "api"
    warnings: list[AccountsItemsMismatch] = []
    freeze_release(
        published,
        out_dir,
        spec_path=haushalt_openapi_spec,
        warnings=warnings,
    )
    assert warnings == [], f"Unexpected accounts item-sum mismatches: {warnings}"

    validator = load_contract_validator(haushalt_openapi_spec)
    for year in sorted(pdfs):
        acc_path = out_dir / f"v1/budget/{_SYNTHETIC_ARS}/accounts/{year}.json"
        payload = json.loads(acc_path.read_text(encoding="utf-8"))
        validator.validate("getAccounts", f"/v1/budget/{_SYNTHETIC_ARS}/accounts/{year}", payload)
        assert all(isinstance(row["items"], list) for row in payload["result"])
        assert all(row["items"] == [] for row in payload["financial"])
        if year == 2019:
            col_2018 = next(
                c for c in payload["columns"] if c["fiscal_year"] == 2018 and c["role"] == "actual"
            )
            assert col_2018.get("unfilled") is True, (
                "JA 2019 prior-year 2018 column must be flagged unfilled"
            )

    acc_2025 = json.loads(
        (out_dir / f"v1/budget/{_SYNTHETIC_ARS}/accounts/2025.json").read_text(encoding="utf-8")
    )
    col_keys = [(col["fiscal_year"], col["role"]) for col in acc_2025["columns"]]
    actual_2025_idx = col_keys.index((2025, "actual"))

    # Group the released single-account rows of 2025 result part 2 by row and printed position.
    released_by_row_pos: dict[int, dict[int, list[AmountRow]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for row in amounts_by_year[2025]:
        if (
            row.statement == "result"
            and row.unit_slug == ACCOUNTS_UNIT_SLUG
            and row.item_no is not None
            and row.breakdown is True
        ):
            released_by_row_pos[row.row_no][row.position].append(row)

    by_row = {entry["row"]: entry for entry in acc_2025["result"]}

    for target_row in (1, 2, 4, 5, 7):
        row_entry = by_row[target_row]
        expected_positions = released_by_row_pos[target_row]
        assert expected_positions, f"Expected released items for 2025 result row {target_row}"

        expected_items = []
        for pos in sorted(expected_positions):
            pos_rows = sorted(expected_positions[pos], key=lambda r: r.column_no)
            first = pos_rows[0]
            by_col = {
                (r.fiscal_year, accounts_column_role(r.kind, r.fiscal_year, 2025)): r.amount_eur
                for r in pos_rows
            }
            expected_items.append(
                {
                    "item": first.item_no,
                    "label": first.label,
                    "page": first.page,
                    "amounts": [by_col.get(key) for key in col_keys],
                }
            )

        actual_core_items = [
            {k: it[k] for k in ("item", "label", "page", "amounts")} for it in row_entry["items"]
        ]
        assert actual_core_items == expected_items, (
            f"2025 result row {target_row} items differ from released figures"
        )
        for it in row_entry["items"]:
            for chart_key in (
                "display_label",
                "label_truncated",
                "cash_effect",
                "cash_effect_code",
                "chart_source",
            ):
                assert chart_key in it, (
                    f"2025 result row {target_row} item {it['item']} missing {chart_key}"
                )

        # Verify per-column sum rule within rounding (half a euro per item).
        for col_idx, row_amount in enumerate(row_entry["amounts"]):
            vals = [
                it["amounts"][col_idx]
                for it in row_entry["items"]
                if it["amounts"][col_idx] is not None
            ]
            if row_amount is None:
                assert sum(vals) == 0
            else:
                assert abs(sum(vals) - row_amount) * 2 <= len(vals)

    # Spot-check headline 2025 tax accounts on row 1 (page 74).
    row1_by_item = {it["item"]: it for it in by_row[1]["items"]}
    assert row1_by_item["4021000"]["page"] == 74
    assert row1_by_item["4021000"]["amounts"][actual_2025_idx] == 6_024_078
    assert row1_by_item["4012000"]["amounts"][actual_2025_idx] == 2_427_477
    assert row1_by_item["4013000"]["amounts"][actual_2025_idx] == 2_401_931

    # 2020 prints account 4162001 without a name (`label == ""`); verify it survives freeze cleanly.
    assert 2020 in pdfs, f"Missing archived 2020 annual accounts PDF under {archive}"
    acc_2020 = json.loads(
        (out_dir / f"v1/budget/{_SYNTHETIC_ARS}/accounts/2020.json").read_text(encoding="utf-8")
    )
    row2_2020 = next(entry for entry in acc_2020["result"] if entry["row"] == 2)
    item_4162001 = next(it for it in row2_2020["items"] if it["item"] == "4162001")
    assert item_4162001["label"] == ""
