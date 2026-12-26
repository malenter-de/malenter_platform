"""Integration tests: synthetic PDF -> budget_pdf reader -> haushalt mapping."""

from __future__ import annotations

import filecmp
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from budget_pdf.__main__ import main as budget_pdf_main
from budget_pdf.export import amount_lines
from budget_pdf.plans import read_document
from haushalt.__main__ import main as haushalt_main
from haushalt.instance import load_instance, load_source
from haushalt.load import map_reading, read_pdf
from haushalt.proof.text import pdf_pages, split_pages
from haushaltsrecht import SCHLESWIG_HOLSTEIN
from malenter.sandbox import bwrap_available

# Several sandbox starts per test; five seconds are too short on a busy machine.
pytestmark = [pytest.mark.integration, pytest.mark.timeout(60)]


def _require_bwrap() -> None:
    ok, reason = bwrap_available()
    if not ok:
        pytest.skip(f"bwrap user namespaces unavailable in this environment: {reason}")


def test_synthetic_budget_pdf_parses_and_maps_without_loss(
    tmp_path: Path,
    musterstadt_dir: Path,
    sheet: type[Any],
    table_rows: Callable[..., dict[int, list[int]]],
    plan_pdf: Callable[[Path, list[Any], str], Path],
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """Build a multi-page synthetic PDF, parse it with budget_pdf and verify full mapping."""
    _ = sandbox_worker_if_no_bwrap
    res_rows = table_rows("result", base=100)
    page1 = (
        sheet(
            "result",
            year=2026,
            units=(
                ("Budgetgruppe", "1203", "Bauen"),
                ("Produktgruppe", "551", "5.5.1", "Gruenflaechen"),
            ),
        )
        .rows(res_rows)
        .page(1)
    )

    # Detailed table for the same unit with breakdown items under row 1 and an extra item under row 26.
    s2 = sheet(
        "result",
        year=2026,
        units=(
            ("Budgetgruppe", "1203", "Bauen"),
            ("Produktgruppe", "551", "5.5.1", "Gruenflaechen"),
        ),
    )
    for number, values in res_rows.items():
        s2.row(number, f"Zeile {number}", list(values))
        if number == 1:
            part_a = [v // 2 for v in values]
            part_b = [v - a for v, a in zip(values, part_a, strict=True)]
            s2.item("4012000", "Ertrag A", list(part_a))
            s2.item("4013000", "Ertrag B", list(part_b))
        if number == 26:
            s2.item("3161000", "Kreditaufnahme", [None, None, 5000, None, None, None])
    page2 = s2.page(2)

    # Second unit sharing level + key below a different parent, as a financial statement.
    fin_rows = table_rows("financial", base=80)
    page3 = (
        sheet(
            "financial",
            year=2026,
            units=(
                ("Budgetgruppe", "1204", "Schulen"),
                ("Produktgruppe", "551", "5.5.1", "Gruenflaechen"),
            ),
        )
        .rows(fin_rows)
        .page(3)
    )

    # Incomplete financial table (missing total row 36).
    incomplete_rows = dict(table_rows("financial", base=50))
    del incomplete_rows[36]
    page4 = (
        sheet(
            "financial",
            year=2026,
            units=(("Produktbudget", "120101", "1.1.1.20", "Hauptamt"),),
        )
        .rows(incomplete_rows)
        .page(4)
    )

    pdf_path = plan_pdf(tmp_path / "Haushaltsplan_2026.pdf", [page1, page2, page3, page4], "plain")

    instance = load_instance(musterstadt_dir)
    source = load_source(musterstadt_dir, "budget_documents")
    state_doc = source.find_document(pdf_path.name)
    assert instance.area.ars == "999990000000"
    assert state_doc.kind == "budget_plan"

    reading, digest, file_bytes = read_pdf(pdf_path, profile=SCHLESWIG_HOLSTEIN)
    assert reading == read_document(pdf_path, state=SCHLESWIG_HOLSTEIN.code)
    assert len(digest) == 64
    assert file_bytes == pdf_path.stat().st_size
    assert reading.pages == 4
    assert len(reading.tables) == 4

    mapped = map_reading(reading, profile=SCHLESWIG_HOLSTEIN)
    slugs = {unit.slug for unit in mapped.units}
    assert slugs == {
        "budgetgruppe-1203",
        "1203-produktgruppe-551",
        "budgetgruppe-1204",
        "1204-produktgruppe-551",
        "produktbudget-120101",
    }
    assert mapped.status_counts == {
        "exact": 3,
        "rounding": 0,
        "sums_only": 0,
        "unchecked": 0,
        "failed": 0,
        "incomplete": 1,
    }
    assert [t.part for t in mapped.tables[:2]] == [1, 2]
    assert mapped.tables[1].detailed is True

    reader_amount_count = sum(
        len(amount_lines(idx, tbl)) for idx, tbl in enumerate(reading.tables, start=1)
    )
    assert mapped.amount_count == reader_amount_count


def test_synthetic_pdf_financing_rows_and_unheaded_loan_items_reach_answers(
    tmp_path: Path,
    sheet: type[Any],
    table_rows: Callable[..., dict[int, list[int]]],
    plan_pdf: Callable[[Path, list[Any], str], Path],
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """Synthetic PDF -> budget_pdf -> map_reading -> get_lens for both financing layouts."""
    _ = sandbox_worker_if_no_bwrap
    from datetime import UTC, datetime

    from haushalt.answers import AmountRow, DocumentRow, PublishedRelease, UnitRow, get_lens
    from malenter.freeze import ReleaseRow

    res_rows = table_rows("result", base=100)
    fin_base = table_rows("financial", base=80)

    # Unit A (6.1.2.00): summary (part=1) ends at row 36; detailed (part=2) prints
    # financing account items directly below row 36 without rows 37..43.
    unit_a = (("Produktbudget", "900201", "6.1.2.00", "Sonstige allgemeine Finanzwirtschaft"),)
    p_a_res = sheet("result", year=2026, units=unit_a).rows(res_rows).page(1)
    p_a_fin1 = sheet("financial", year=2026, units=unit_a).rows(fin_base).page(2)
    s_a_fin2 = sheet("financial", year=2026, units=unit_a).rows(fin_base)
    s_a_fin2.item("6927000", "Kreditaufn. Investitionen", [100, 200, 14_000, 0, 500, 600, 700])
    s_a_fin2.item("7922000", "Tilg. Kreis/Gem.", [10, 20, 700, 0, 30, 40, 50])
    s_a_fin2.item("7926000", "Tilg. sonst. oeff. Bereich", [20, 30, 1_200, 0, 40, 50, 60])
    s_a_fin2.item("7927000", "Tilg. Kreditinstitute", [30, 40, 15_000, 0, 50, 60, 70])
    p_a_fin2 = s_a_fin2.page(3)

    # Unit B (6.1.1.00): rows 1..36 only, no financing rows or items.
    unit_b = (("Produktbudget", "900101", "6.1.1.00", "Steuern und Zuweisungen"),)
    p_b_res = sheet("result", year=2026, units=unit_b).rows(res_rows).page(4)
    p_b_fin = sheet("financial", year=2026, units=unit_b).rows(fin_base).page(5)

    # Unit C (6.1.3.00): explicit rows 37..43 with breakdown items below 37 and 40.
    unit_c = (("Produktbudget", "900301", "6.1.3.00", "Sonderfinanzierung"),)
    p_c_res = sheet("result", year=2026, units=unit_c).rows(res_rows).page(6)
    s_c_fin = sheet("financial", year=2026, units=unit_c).rows(fin_base)
    r37 = [1_000, 2_000, 3_000, 0, 4_000, 5_000, 6_000]
    r40 = [300, 400, 500, 0, 600, 700, 800]
    zeros = [0] * 7
    r43 = [a - b for a, b in zip(r37, r40, strict=True)]
    s_c_fin.row(37, "Aufnahme von Krediten", r37)
    s_c_fin.item("6927000", "Kreditinstitut", r37)
    s_c_fin.row(38, "Rueckfluesse Darlehen", zeros)
    s_c_fin.row(39, "Aufnahme Kassenkredite", zeros)
    s_c_fin.row(40, "Tilgung von Krediten", r40)
    s_c_fin.item("7922000", "Tilg. Kreis", [100] * 3 + [0] + [100] * 3)
    s_c_fin.item(
        "7927000", "Tilg. Kreditinstitut", [v - (0 if i == 3 else 100) for i, v in enumerate(r40)]
    )
    s_c_fin.row(41, "Gewaehrung Darlehen", zeros)
    s_c_fin.row(42, "Tilgung Kassenkredite", zeros)
    s_c_fin.row(43, "Saldo aus Finanzierungstaetigkeit", r43)
    p_c_fin = s_c_fin.page(7)

    pdf_path = plan_pdf(
        tmp_path / "Haushaltsplan_2026.pdf",
        [p_a_res, p_a_fin1, p_a_fin2, p_b_res, p_b_fin, p_c_res, p_c_fin],
        "plain",
    )
    reading, digest, _ = read_pdf(pdf_path, profile=SCHLESWIG_HOLSTEIN)
    mapped = map_reading(reading, profile=SCHLESWIG_HOLSTEIN)
    assert mapped.status_counts == {
        "exact": 7,
        "rounding": 0,
        "sums_only": 0,
        "unchecked": 0,
        "failed": 0,
        "incomplete": 0,
    }

    ars = "999990000000"
    unit_rows = tuple(
        UnitRow(
            plan_year=2026,
            slug=u.slug,
            level=u.level,
            key=u.key,
            code=u.code,
            name=u.name,
            parent_slug=None if u.parent_index is None else mapped.units[u.parent_index].slug,
        )
        for u in mapped.units
    )
    amount_rows = tuple(
        AmountRow(
            ars=ars,
            plan_year=2026,
            statement=tbl.statement,
            unit_slug=mapped.units[tbl.unit_index].slug,
            part=tbl.part,
            position=ln.position,
            row_no=ln.row_no,
            item_no=ln.item_no,
            breakdown=ln.breakdown,
            is_total=ln.is_total,
            account_groups=ln.account_groups,
            label=ln.label,
            column_no=a.column_no,
            kind=a.kind,
            fiscal_year=a.fiscal_year,
            amount_eur=a.amount_eur,
            check_status=tbl.check_status,
            document_sha256=digest,
            page=ln.page,
        )
        for tbl in mapped.tables
        for ln in tbl.lines
        for a in ln.amounts
    )
    rel = PublishedRelease(
        release=ReleaseRow(
            release_id=1,
            dataset_id="haushalt",
            label="2026-12-18.1",
            released_at=datetime(2026, 12, 18, 9, 0, tzinfo=UTC),
            licence="CC-BY-4.0",
            ars=ars,
            area_name="Musterstadt",
        ),
        documents=(
            DocumentRow(
                plan_year=2026,
                kind="budget_plan",
                title="Haushaltsplan 2026",
                official_url="https://example.invalid/plan_2026.pdf",
                sha256=digest,
                pages=7,
                fetched_at=datetime(2026, 12, 16, 12, 0, tzinfo=UTC),
                tables=7,
                held_back=0,
            ),
        ),
        units=unit_rows,
        amounts=amount_rows,
        profile=SCHLESWIG_HOLSTEIN,
    )

    by_id = {node["id"]: node for node in get_lens(rel, ars, 2026, "task")["nodes"]}
    fin_a = next(f for f in by_id["produktbudget-900201"]["financial"] if f["fiscal_year"] == 2026)
    assert (fin_a["borrowing"], fin_a["repayment"]) == (14_000, 16_900)

    fin_b = next(f for f in by_id["produktbudget-900101"]["financial"] if f["fiscal_year"] == 2026)
    assert (fin_b["borrowing"], fin_b["repayment"]) == (None, None)

    fin_c = next(f for f in by_id["produktbudget-900301"]["financial"] if f["fiscal_year"] == 2026)
    assert (fin_c["borrowing"], fin_c["repayment"]) == (3_000, 500)

    fin_root = next(f for f in by_id["root"]["financial"] if f["fiscal_year"] == 2026)
    assert (fin_root["borrowing"], fin_root["repayment"]) == (17_000, 17_400)


def test_sandbox_read_pdf_and_pdftotext_parity(
    tmp_path: Path,
    sheet: type[Any],
    table_rows: Callable[..., dict[int, list[int]]],
    plan_pdf: Callable[[Path, list[Any], str], Path],
) -> None:
    """Real bwrap parity: sandboxed read_pdf and proof pdftotext match direct runs."""
    _require_bwrap()
    page1 = (
        sheet(
            "result",
            year=2026,
            units=(("Produktbudget", "120101", "1.1.1.20", "Hauptamt"),),
        )
        .rows(table_rows("result", base=100))
        .page(1)
    )
    pdf_path = plan_pdf(tmp_path / "Haushaltsplan_2026.pdf", [page1], "plain")

    reading, _digest, _file_bytes = read_pdf(pdf_path, profile=SCHLESWIG_HOLSTEIN)
    assert reading == read_document(pdf_path, state=SCHLESWIG_HOLSTEIN.code)

    direct_out = subprocess.run(
        ["pdftotext", "-layout", str(pdf_path), "-"],
        check=True,
        capture_output=True,
    )
    assert pdf_pages(pdf_path) == split_pages(direct_out.stdout.decode("utf-8", errors="replace"))


def test_haushalt_read_matches_budget_pdf_cli_on_synthetic_pdf(
    tmp_path: Path,
    sheet: type[Any],
    table_rows: Callable[..., dict[int, list[int]]],
    plan_pdf: Callable[[Path, list[Any], str], Path],
    capsys: pytest.CaptureFixture[str],
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """N5: ``python -m haushalt read`` runs inspect_document via the worker and matches ``budget_pdf``."""
    _ = sandbox_worker_if_no_bwrap
    exact_page = (
        sheet(
            "result",
            year=2026,
            units=(("Produktbudget", "120101", "1.1.1.20", "Hauptamt"),),
        )
        .rows(table_rows("result", base=100))
        .page(1)
    )
    incomplete_rows = dict(table_rows("financial", base=50))
    del incomplete_rows[36]
    incomplete_page = (
        sheet(
            "financial",
            year=2026,
            units=(("Produktbudget", "120102", "1.1.1.30", "Kämmerei"),),
        )
        .rows(incomplete_rows)
        .page(2)
    )

    for stem, pages, expected_rc in (
        ("exact_plan", [exact_page], 0),
        ("mixed_plan", [exact_page, incomplete_page], 1),
    ):
        pdf_path = plan_pdf(tmp_path / f"{stem}.pdf", pages, "plain")
        new_out = tmp_path / f"haushalt_{stem}"
        old_out = tmp_path / f"budget_pdf_{stem}"

        rc_new = haushalt_main(["read", "--out", str(new_out), str(pdf_path)])
        out_new = capsys.readouterr().out
        rc_old = budget_pdf_main([str(pdf_path), "--out", str(old_out)])
        out_old = capsys.readouterr().out

        assert rc_new == expected_rc
        assert rc_old == expected_rc
        assert out_new.replace(str(new_out), "<OUT>") == out_old.replace(str(old_out), "<OUT>")
        for suffix in (".tables.csv", ".amounts.csv", ".outlined.csv"):
            assert filecmp.cmp(
                new_out / f"{stem}{suffix}",
                old_out / f"{stem}{suffix}",
                shallow=False,
            )
