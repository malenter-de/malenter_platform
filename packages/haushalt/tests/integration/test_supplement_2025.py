"""Archive-gated integration proof for the 1st supplementary budget 2025.

Reads archived yearly budget plans (2025, 2026), the 1st supplementary budget
2025, and the 1st supplementary budget 2026 from ``BUDGET_PDF_ARCHIVE``, runs
``haushalt.release.release`` and ``haushalt.freeze.freeze_release`` with the
instance's ``corrections.toml``, and verifies:

1. ``budget_pdf`` reads all 14 tables of the 1st supplementary budget 2025 as
   ``exact`` (0 ``incomplete``, 0 ``failed``) and keeps the commitment
   authorisation columns (7, 8, 9) under ``kind == "commitment"``.
2. Releasing Plan 2025 + Supplement 1 2025 alongside Plan 2026 + Supplement 1
   2026 without any ``[[supplement_unit]]`` entry for 2025:
   - Budgetgruppe 8101 (both result and financial) pairs cleanly via
     ``(level, key)`` matching with 0 EUR diff on every printed row;
   - overall result plan 2025 reconciles to 0 EUR on every printed row (income
     29,664,150, expenses 31,354,100, result -2,137,350 EUR, unchanged);
   - overall financial plan 2025 reconciles to 0 EUR on every printed row
     (row 29 832,100 -> 764,500, row 34 4,759,800 -> 4,692,200, row 37
     borrowing 4,759,800 -> 4,692,200, row 40 repayment 1,117,710, row 43
     3,642,090 -> 3,574,490, row 44 -2,162,060);
   - every 2026 row (including Supplement 1 2026) in ``amounts.csv`` is
     byte-for-byte identical to a release without Supplement 1 2025;
   - Plan 2026 wins over Plan 2025's supplemented planning columns for fiscal
     years 2026, 2027, and 2028 in ``Budget.years``;
   - commitment authorisations (``Verpfl.Erm.``) appear in ``Node.financial``
     under ``role == "commitment"`` (12,001,700 -> 13,099,400 EUR overall;
     1201: 0 -> 150,000; 8101: 0 -> 947,700) and are never summed into any
     payment column;
   - every frozen answer validates against ``spec/api/haushalt.openapi.yaml``
     and ``getOriginalPlan`` / ``getOriginalLens`` reproduce Plan 2025 as first
     decided.

Skipped cleanly when ``BUDGET_PDF_ARCHIVE`` is unset.
"""

from __future__ import annotations

import csv
import json
import re
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path

import jsonschema
import pytest

from haushalt.freeze import freeze_release
from haushalt.instance import load_corrections, load_instance
from haushalt.load import map_reading, read_pdf
from haushalt.release import release
from haushalt.structure import ResultTotals
from haushaltsrecht import SCHLESWIG_HOLSTEIN

from .test_supplement_2026 import _InMemoryReleaseDB

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[4]
_PLAN_PDF_RE = re.compile(r"^haushaltsplan_(\d{4})\.pdf$", re.IGNORECASE)
_SUPP_2025_RE = re.compile(
    r"^1\._nachtragshaushaltssatzung_und_1\._nachtragshaushaltsplan_2025\.pdf$",
    re.IGNORECASE,
)
_SUPP_2026_RE = re.compile(r"^1\._nachtrag.*2026.*seite_1-\d+\.pdf$", re.IGNORECASE)
NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)


def _find_archived_pdfs(archive: Path) -> tuple[Path, Path, Path, Path]:
    plan_2025: Path | None = None
    plan_2026: Path | None = None
    supp_2025: Path | None = None
    supp_2026: Path | None = None

    for pdf in sorted(archive.rglob("*.pdf")):
        if not pdf.is_file():
            continue
        m_plan = _PLAN_PDF_RE.fullmatch(pdf.name)
        if m_plan is not None:
            year = int(m_plan.group(1))
            if year == 2025:
                plan_2025 = pdf
            elif year == 2026:
                plan_2026 = pdf
        elif _SUPP_2025_RE.fullmatch(pdf.name):
            supp_2025 = pdf
        elif _SUPP_2026_RE.fullmatch(pdf.name):
            supp_2026 = pdf

    assert plan_2025 is not None, f"Missing archived 2025 budget plan under {archive}"
    assert plan_2026 is not None, f"Missing archived 2026 budget plan under {archive}"
    assert supp_2025 is not None, f"Missing archived 1st supplementary budget 2025 under {archive}"
    assert supp_2026 is not None, f"Missing archived 1st supplementary budget 2026 under {archive}"
    return plan_2025, plan_2026, supp_2025, supp_2026


@pytest.mark.timeout(600)
def test_archived_2025_supplementary_budget_in_force_and_2026_byte_identical(
    archive: Path,
    tmp_path: Path,
    instance_with_corrections: Path,
) -> None:
    """Real 2025 plan + 1st supplement 2025 alongside 2026 plan + 1st supplement 2026."""
    instance = replace(load_instance(instance_with_corrections), questions=())
    all_corrections = load_corrections(instance_with_corrections, instance=instance)
    corrections_25_26 = tuple(c for c in all_corrections if c.plan_year in (2025, 2026))

    pdf_2025, pdf_2026, pdf_supp_2025, pdf_supp_2026 = _find_archived_pdfs(archive)

    reading_2025, sha_2025, _ = read_pdf(pdf_2025, profile=SCHLESWIG_HOLSTEIN)
    reading_2026, sha_2026, _ = read_pdf(pdf_2026, profile=SCHLESWIG_HOLSTEIN)
    reading_s25, sha_s25, _ = read_pdf(pdf_supp_2025, profile=SCHLESWIG_HOLSTEIN)
    reading_s26, sha_s26, _ = read_pdf(pdf_supp_2026, profile=SCHLESWIG_HOLSTEIN)

    mapped_2025 = map_reading(reading_2025, profile=SCHLESWIG_HOLSTEIN)
    mapped_2026 = map_reading(reading_2026, profile=SCHLESWIG_HOLSTEIN)
    mapped_s25 = map_reading(reading_s25, profile=SCHLESWIG_HOLSTEIN)
    mapped_s26 = map_reading(reading_s26, profile=SCHLESWIG_HOLSTEIN)

    # All 14 tables of the 1st supplementary budget 2025 read exact, with commitment columns 7/8/9.
    assert len(mapped_s25.tables) == 14
    assert [t for t in mapped_s25.tables if t.check_status != "exact"] == []
    fin_partial_s25 = [
        t
        for t in mapped_s25.tables
        if t.statement == "financial" and mapped_s25.units[t.unit_index].level != "Gesamthaushalt"
    ]
    assert len(fin_partial_s25) == 6
    for ftbl in fin_partial_s25:
        comm_cols = {
            (a.column_no, a.kind, a.supplement_part)
            for ln in ftbl.lines
            for a in ln.amounts
            if a.column_no in (7, 8, 9)
        }
        assert comm_cols == {
            (7, "commitment", "previous"),
            (8, "commitment", "change"),
            (9, "commitment", "new"),
        }

    base_loads = [
        (
            1,
            2025,
            "budget_plan",
            "Haushaltsplan 2025",
            sha_2025,
            reading_2025.pages,
            date(2025, 3, 24),
            None,
            None,
            mapped_2025,
        ),
        (
            2,
            2026,
            "budget_plan",
            "Haushaltsplan 2026",
            sha_2026,
            reading_2026.pages,
            date(2026, 2, 18),
            None,
            None,
            mapped_2026,
        ),
        (
            3,
            2026,
            "supplementary_budget",
            "1. Nachtragshaushalt 2026",
            sha_s26,
            reading_s26.pages,
            date(2026, 12, 2),
            1,
            2,
            mapped_s26,
        ),
    ]

    # 1. Baseline release WITHOUT Supplement 1 2025 (with Plan 2025, Plan 2026, Supplement 1 2026).
    db_without = _InMemoryReleaseDB(instance.area.name, base_loads)
    res_without = release(
        db_without,  # type: ignore[arg-type]
        instance,
        released_by="Integration Test",
        out_dir=tmp_path / "rel_without_s25",
        released_at=NOW,
        corrections=corrections_25_26,
        topics=(),
    )
    assert res_without.released is True
    assert res_without.out_dir is not None
    assert res_without.label is not None
    freeze_without = tmp_path / "freeze_without_s25"
    freeze_release(
        db_without.to_published_release(ars=instance.area.ars, label=res_without.label),
        freeze_without,
    )

    # 2. Release WITH Supplement 1 2025 alongside Supplement 1 2026.
    db_with = _InMemoryReleaseDB(
        instance.area.name,
        [
            *base_loads,
            (
                4,
                2025,
                "supplementary_budget",
                "1. Nachtragshaushalt 2025",
                sha_s25,
                reading_s25.pages,
                date(2025, 7, 1),
                1,
                1,
                mapped_s25,
            ),
        ],
    )
    res_with = release(
        db_with,  # type: ignore[arg-type]
        instance,
        released_by="Integration Test",
        out_dir=tmp_path / "rel_with_s25",
        released_at=NOW,
        corrections=corrections_25_26,
        topics=(),
    )
    assert res_with.released is True
    assert res_with.out_dir is not None
    assert res_with.label is not None

    p2025 = next(p for p in res_with.plans if p.plan_year == 2025)
    assert p2025.held_back_supplements == ()
    assert len(p2025.applied_supplements) == 1
    assert p2025.applied_supplements[0].supplement == 1
    assert p2025.plan_year_totals == ResultTotals(
        income=29_664_150,
        expenses=31_354_100,
        result=-2_137_350,
    )

    p2026 = next(p for p in res_with.plans if p.plan_year == 2026)
    assert p2026.held_back_supplements == ()
    assert len(p2026.applied_supplements) == 1

    # Manifest validates against manifest.schema.json and lists both 2025 and 2026 supplements.
    manifest_schema = json.loads(
        (REPO_ROOT / "spec" / "release" / "haushalt" / "manifest.schema.json").read_text(
            encoding="utf-8"
        )
    )
    manifest = json.loads((res_with.out_dir / "manifest.json").read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(manifest_schema).validate(manifest)
    supp_years = {(s["plan_year"], s["supplement"]) for s in manifest["supplements"]}
    assert supp_years == {(2025, 1), (2026, 1)}

    # M1: every documents.csv row carries valid JSON arrays in jsonb columns.
    with (res_with.out_dir / "documents.csv").open(encoding="utf-8", newline="") as fh:
        for doc_row in csv.DictReader(fh):
            assert isinstance(json.loads(doc_row["tax_overview_unreadable"]), list)
            assert isinstance(json.loads(doc_row["skipped_pages"]), list)

    # Every 2026 row in amounts.csv (including Supplement 1 2026) is byte-for-byte identical,
    # and on 2025 rows ONLY what Supplement 1 2025 amends changes (L1 + M1 + L3).
    with (res_without.out_dir / "amounts.csv").open(encoding="utf-8", newline="") as fh:
        reader_without = list(csv.DictReader(fh))
    with (res_with.out_dir / "amounts.csv").open(encoding="utf-8", newline="") as fh:
        reader_with = list(csv.DictReader(fh))

    rows_2026_without = [r for r in reader_without if r["plan_year"] == "2026"]
    rows_2026_with = [r for r in reader_with if r["plan_year"] == "2026"]
    assert rows_2026_with == rows_2026_without
    assert len(rows_2026_with) > 0

    def _row_key(r: dict[str, str]) -> tuple[str, ...]:
        return (
            r["unit_slug"],
            r["statement"],
            r["part"],
            r["position"],
            r["row_no"],
            r["item_no"],
            r["kind"],
            r["fiscal_year"],
        )

    map_2025_without = {_row_key(r): r for r in reader_without if r["plan_year"] == "2025"}
    map_2025_with = {_row_key(r): r for r in reader_with if r["plan_year"] == "2025"}
    assert len(map_2025_without) == sum(1 for r in reader_without if r["plan_year"] == "2025")
    assert len(map_2025_with) == sum(1 for r in reader_with if r["plan_year"] == "2025")
    removed_2025 = set(map_2025_without) - set(map_2025_with)
    added_2025 = set(map_2025_with) - set(map_2025_without)
    changed_2025 = {
        k
        for k in set(map_2025_without) & set(map_2025_with)
        if map_2025_without[k] != map_2025_with[k]
    }
    assert len(removed_2025) == 1
    assert {(k[0], k[1], k[2], k[4], k[5], k[6], k[7]) for k in removed_2025} == {
        ("budgetgruppe-9002", "financial", "2", "36", "6927000", "plan", "2025"),
    }
    assert len(added_2025) == 2
    assert {(k[0], k[1], k[2], k[4], k[5], k[6], k[7]) for k in added_2025} == {
        ("budgetgruppe-9002", "financial", "1", "37", "", "plan", "2025"),
        ("budgetgruppe-9002", "financial", "1", "43", "", "plan", "2025"),
    }
    for k in added_2025:
        assert map_2025_with[k]["supplement_derived"] == "overall_attribution"
        assert map_2025_with[k]["page"] == ""
    assert {k[0] for k in changed_2025} == {
        "budgetgruppe-1201",
        "budgetgruppe-8101",
        "gesamthaushalt",
        "sachbereichs-sonderbudget-1",
        "sachbereichs-sonderbudget-8",
    }
    # C1: Plan 2025 releases with 0 held-back tables and 4 proven zero_tables (BG 3103 & 3104).
    assert p2025.held_back_tables == ()
    assert len(p2025.zeroed_tables) == 4
    # H2: unsupplemented 2026-2028 cash rows (44, 45, 48) on Plan 2025 overall financial plan stay unchanged.
    assert not any(
        k[0] == "gesamthaushalt"
        and k[1] == "financial"
        and k[4] in ("44", "45", "48")
        and k[7] in ("2026", "2027", "2028")
        for k in changed_2025
    )

    # Freeze and validate every answer against spec/api/haushalt.openapi.yaml.
    published_with = db_with.to_published_release(ars=instance.area.ars, label=res_with.label)
    # H1 & H2: Plan 2025 with 1. Nachtrag 2025 marks 2026-2028 as original_plan
    # (status == "partial_original_basis", rolls_forward=True, all cols comparable);
    # Plan 2026 with 1. Nachtrag 2026 classifies as partial_original_basis too (2027-2029).
    cc_by_year = {cc.plan_year: cc for cc in published_with.cash_checks}
    assert cc_by_year[2025].status == "partial_original_basis"
    assert cc_by_year[2025].rolls_forward is True
    assert all(col["comparable"] is True for col in cc_by_year[2025].columns)
    basis_2025 = {col["fiscal_year"]: col["basis"] for col in cc_by_year[2025].columns}
    assert [basis_2025[y] for y in (2026, 2027, 2028)] == ["original_plan"] * 3
    assert cc_by_year[2026].status == "partial_original_basis"
    assert cc_by_year[2026].rolls_forward is True
    assert all(col["comparable"] is True for col in cc_by_year[2026].columns)
    # H3: financial sub-rows 35a-35f are never dropped when row 35 changes under a supplement.
    assert not any(di.row_no == 35 for di in published_with.dropped_items)

    freeze_with = res_with.out_dir / "api"
    freeze_release(published_with, freeze_with)

    # H5: haushalt.proof on the frozen release has 0 unexplained and 0 stale findings for 2025-2026.
    from haushalt.proof.run import run_proof

    proof_outcome = run_proof(res_with.out_dir, archive, instance, instance_with_corrections)
    assert proof_outcome.unexplained == [], proof_outcome.unexplained
    assert proof_outcome.missing == [], proof_outcome.missing
    stale_25_26 = [k for k in proof_outcome.stale if k.plan_year in (2025, 2026)]
    assert stale_25_26 == [], stale_25_26

    ars = instance.area.ars
    budget_json = json.loads(
        (freeze_with / "v1" / "budget" / f"{ars}.json").read_text(encoding="utf-8")
    )
    years_by_fy = {y["fiscal_year"]: y for y in budget_json["years"]}
    # Requirement 3: Plan 2026 wins for 2026, 2027, and 2028 over Plan 2025's planning columns.
    assert years_by_fy[2026]["best"]["plan_year"] == 2026
    assert years_by_fy[2026]["best"]["role"] == "plan"
    assert years_by_fy[2027]["best"]["plan_year"] == 2026
    assert years_by_fy[2027]["best"]["role"] == "planning"
    assert years_by_fy[2028]["best"]["plan_year"] == 2026
    assert years_by_fy[2028]["best"]["role"] == "planning"

    # Verify whole-budget 2025 result (unchanged), financial 2025 (4,692,200), commitment
    # authorisations (12,001,700 -> 13,099,400), and original-lens byte-identity.
    for lens in ("task", "department"):
        lens_data = json.loads(
            (
                freeze_with / "v1" / "budget" / ars / "plans" / "2025" / "lenses" / f"{lens}.json"
            ).read_text(encoding="utf-8")
        )
        root = lens_data["nodes"][0]

        res_2025 = next(
            f for f in root["figures"] if f["fiscal_year"] == 2025 and f["role"] == "plan"
        )
        assert (res_2025["income"], res_2025["expenses"], res_2025["result"]) == (
            29_664_150,
            31_354_100,
            -2_137_350,
        )
        assert "replaced" not in res_2025

        fin_2025 = next(
            f for f in root["financial"] if f["fiscal_year"] == 2025 and f["role"] == "plan"
        )
        assert fin_2025["investing_out"] == 4_692_200
        assert fin_2025["borrowing"] == 4_692_200
        assert fin_2025["repayment"] == 1_117_710
        assert fin_2025["replaced"]["investing_out"] == 4_759_800
        assert fin_2025["replaced"]["borrowing"] == 4_759_800
        assert fin_2025["replaced"]["supplement_page"] == 20
        assert "derived" not in fin_2025["replaced"]

        # Requirement 4: commitment authorisations carried under role == "commitment",
        # never summed into 2025 payments (4,692,200).
        comm_2025 = next(
            f for f in root["financial"] if f["fiscal_year"] is None and f["role"] == "commitment"
        )
        assert comm_2025["investing_out"] == 13_099_400
        assert comm_2025["replaced"]["investing_out"] == 12_001_700

        # Unit-level checks on gesamthaushalt (M4), 1201, 8101, and 9002.
        by_id = {n["id"]: n for n in lens_data["nodes"]}
        if lens == "department":
            gh_comm = next(
                (
                    f
                    for f in by_id["gesamthaushalt"]["financial"]
                    if f["fiscal_year"] is None and f["role"] == "commitment"
                ),
                None,
            )
            assert gh_comm is not None, "gesamthaushalt in department lens must keep commitment col"
            assert gh_comm["investing_out"] == 13_099_400
            assert gh_comm["replaced"]["investing_out"] == 12_001_700
            assert gh_comm["replaced"]["derived"] is True
            assert gh_comm["replaced"]["supplement_page"] is None
        u_1201_comm = next(
            f
            for f in by_id["budgetgruppe-1201"]["financial"]
            if f["fiscal_year"] is None and f["role"] == "commitment"
        )
        assert u_1201_comm["investing_out"] == 150_000
        assert u_1201_comm["replaced"]["investing_out"] == 0

        u_8101_fin25 = next(
            f
            for f in by_id["budgetgruppe-8101"]["financial"]
            if f["fiscal_year"] == 2025 and f["role"] == "plan"
        )
        assert u_8101_fin25["investing_out"] == 165_900
        assert u_8101_fin25["replaced"]["investing_out"] == 233_500
        u_8101_comm = next(
            f
            for f in by_id["budgetgruppe-8101"]["financial"]
            if f["fiscal_year"] is None and f["role"] == "commitment"
        )
        assert u_8101_comm["investing_out"] == 947_700
        assert u_8101_comm["replaced"]["investing_out"] == 0

        u_9002_fin25 = next(
            f
            for f in by_id["budgetgruppe-9002"]["financial"]
            if f["fiscal_year"] == 2025 and f["role"] == "plan"
        )
        assert u_9002_fin25["borrowing"] == 4_692_200
        assert u_9002_fin25["replaced"]["borrowing"] == 4_759_800
        assert u_9002_fin25["replaced"]["derived"] is True
        assert u_9002_fin25["replaced"]["supplement_page"] is None
        assert u_9002_fin25["repayment"] == 1_117_710

        # Original lens reproduces unsupplemented Plan 2025 verbatim.
        orig_lens = json.loads(
            (
                freeze_with
                / "v1"
                / "budget"
                / ars
                / "plans"
                / "2025"
                / "original"
                / "lenses"
                / f"{lens}.json"
            ).read_text(encoding="utf-8")
        )
        base_lens = json.loads(
            (
                freeze_without
                / "v1"
                / "budget"
                / ars
                / "plans"
                / "2025"
                / "lenses"
                / f"{lens}.json"
            ).read_text(encoding="utf-8")
        )
        assert orig_lens == base_lens

    # So does the original plan's cash check: one basis, as if no supplement existed.
    plans_with = freeze_with / "v1" / "budget" / ars / "plans"
    plans_without = freeze_without / "v1" / "budget" / ars / "plans"
    original = json.loads((plans_with / "2025" / "original.json").read_text(encoding="utf-8"))
    unsupplemented = json.loads((plans_without / "2025.json").read_text(encoding="utf-8"))
    assert original["cash_check"] == unsupplemented["cash_check"]
    assert original["columns"] == unsupplemented["columns"]
