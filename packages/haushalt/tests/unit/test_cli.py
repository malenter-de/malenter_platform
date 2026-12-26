"""Unit tests for ``python -m haushalt`` CLI validation and output formatting."""

from __future__ import annotations

from pathlib import Path

import pytest

from haushalt.__main__ import format_summary, main
from haushalt.load import LoadResult

pytestmark = pytest.mark.unit


def test_format_summary_includes_load_id_counts_and_all_statuses() -> None:
    result = LoadResult(
        load_id=7,
        area_id=1,
        source_id="musterstadt_budget_documents",
        document_id=3,
        units=5,
        tables=4,
        lines=119,
        amounts=738,
        statuses={"exact": 2, "rounding": 1, "failed": 0, "incomplete": 1},
    )
    line = format_summary(result)
    assert "\n" not in line
    assert line == (
        "load 7: 5 units, 4 tables "
        "(2 exact, 1 rounding, 0 sums_only, 0 unchecked, 0 failed, 1 incomplete), "
        "119 lines, 738 amounts"
    )


def test_cli_exits_1_when_database_url_is_unset(
    tmp_path: Path,
    musterstadt_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    pdf = tmp_path / "Haushaltsplan_2026.pdf"
    pdf.write_bytes(b"%PDF-1.7\n")
    monkeypatch.delenv("MALENTER_DATABASE_URL", raising=False)

    code = main(
        [
            "load",
            "--instance",
            str(musterstadt_dir),
            "--source",
            "budget_documents",
            "--plan-year",
            "2026",
            "--fetched-at",
            "2026-12-16",
            str(pdf),
        ]
    )
    captured = capsys.readouterr()

    assert code == 1
    assert captured.out == ""
    assert "MALENTER_DATABASE_URL" in captured.err


def test_cli_exits_1_when_file_not_in_source_state(
    tmp_path: Path,
    musterstadt_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    pdf = tmp_path / "Unbekannt_2026.pdf"
    pdf.write_bytes(b"%PDF-1.7\n")
    monkeypatch.setenv("MALENTER_DATABASE_URL", "postgresql://u:p@127.0.0.1:5433/malenter")

    code = main(
        [
            "load",
            "--instance",
            str(musterstadt_dir),
            "--source",
            "budget_documents",
            "--plan-year",
            "2026",
            "--fetched-at",
            "2026-12-16",
            str(pdf),
        ]
    )
    captured = capsys.readouterr()

    assert code == 1
    assert captured.out == ""
    assert "Unbekannt_2026.pdf" in captured.err


def test_cli_exits_1_on_invalid_fetched_at_or_missing_pdf(
    tmp_path: Path,
    musterstadt_dir: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    pdf = tmp_path / "Haushaltsplan_2026.pdf"
    pdf.write_bytes(b"%PDF-1.7\n")

    code_date = main(
        [
            "load",
            "--instance",
            str(musterstadt_dir),
            "--source",
            "budget_documents",
            "--plan-year",
            "2026",
            "--fetched-at",
            "not-a-date",
            str(pdf),
        ]
    )
    assert code_date == 1
    assert "fetched_at" in capsys.readouterr().err

    code_missing = main(
        [
            "load",
            "--instance",
            str(musterstadt_dir),
            "--source",
            "budget_documents",
            "--plan-year",
            "2026",
            "--fetched-at",
            "2026-12-16",
            str(tmp_path / "missing.pdf"),
        ]
    )
    assert code_missing == 1
    assert "missing.pdf" in capsys.readouterr().err


def test_cli_rejects_database_url_flag(tmp_path: Path, musterstadt_dir: Path) -> None:
    pdf = tmp_path / "Haushaltsplan_2026.pdf"
    pdf.write_bytes(b"%PDF-1.7\n")
    with pytest.raises(SystemExit) as exc_info:
        main(
            [
                "load",
                "--instance",
                str(musterstadt_dir),
                "--source",
                "budget_documents",
                "--plan-year",
                "2026",
                "--fetched-at",
                "2026-12-16",
                "--database-url",
                "postgresql://u:p@127.0.0.1:5433/malenter",
                str(pdf),
            ]
        )
    assert exc_info.value.code == 2


def test_cli_prints_one_line_error_without_traceback_on_corrupt_pdf(
    tmp_path: Path,
    musterstadt_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    pdf = tmp_path / "Haushaltsplan_2026.pdf"
    pdf.write_bytes(b"not a valid pdf at all")
    monkeypatch.setenv("MALENTER_DATABASE_URL", "postgresql://u:p@127.0.0.1:5433/malenter")

    code = main(
        [
            "load",
            "--instance",
            str(musterstadt_dir),
            "--source",
            "budget_documents",
            "--plan-year",
            "2026",
            "--fetched-at",
            "2026-12-16",
            str(pdf),
        ]
    )
    captured = capsys.readouterr()

    assert code == 1
    assert captured.out == ""
    assert captured.err.startswith("error:")
    assert "Traceback" not in captured.err


def test_cli_accepts_fiscal_year_alias_for_plan_year() -> None:
    from haushalt.__main__ import _build_parser

    args = _build_parser().parse_args(
        [
            "load",
            "--instance",
            "/tmp/inst",
            "--source",
            "budget_documents",
            "--fiscal-year",
            "2024",
            "--fetched-at",
            "2026-12-16",
            "Jahresabschluss_2024_ohne_Teilrechnungen.pdf",
        ]
    )
    assert args.plan_year == 2024


def test_cli_exits_1_when_reader_reads_no_tables(
    tmp_path: Path,
    musterstadt_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from haushalt import load
    from malenter.reading import Reading

    pdf = tmp_path / "Haushaltsplan_2026.pdf"
    pdf.write_bytes(b"%PDF-1.7\n")
    monkeypatch.setenv("MALENTER_DATABASE_URL", "postgresql://u:p@127.0.0.1:5433/malenter")
    monkeypatch.setattr(load, "run_reader_in_sandbox", lambda *_a, **_kw: Reading(pages=4))

    code = main(
        [
            "load",
            "--instance",
            str(musterstadt_dir),
            "--source",
            "budget_documents",
            "--plan-year",
            "2026",
            "--fetched-at",
            "2026-12-16",
            str(pdf),
        ]
    )
    captured = capsys.readouterr()

    assert code == 1
    assert captured.out == ""
    assert captured.err.startswith("error:")
    assert "no tables" in captured.err


def test_cli_exits_1_with_sentence_on_unknown_state_in_instance_toml(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    inst_dir = tmp_path / "inst"
    inst_dir.mkdir()
    (inst_dir / "instance.toml").write_text(
        'state = "BW"\n'
        'root_levels = ["Gesamtbudget"]\n'
        '[area]\nars = "999990000000"\nname = "Musterstadt"\nlevel = "municipality"\n',
        encoding="utf-8",
    )
    pdf = tmp_path / "Haushaltsplan_2026.pdf"
    pdf.write_bytes(b"%PDF-1.7\n")

    code = main(
        [
            "load",
            "--instance",
            str(inst_dir),
            "--source",
            "budget_documents",
            "--plan-year",
            "2026",
            "--fetched-at",
            "2026-12-16",
            str(pdf),
        ]
    )
    captured = capsys.readouterr()

    assert code == 1
    assert captured.out == ""
    assert captured.err.startswith("error:")
    assert "'BW'" in captured.err
    assert "SH" in captured.err


def test_f5_budget_pdf_recipe_and_haushalt_read_subcommand_use_sandbox(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """F5: just budget-pdf routes through sandboxed ``python -m haushalt read``."""
    from haushalt import __main__ as haushalt_cli

    repo_root = Path(__file__).resolve().parents[4]
    local_just = (repo_root / "local.just").read_text(encoding="utf-8")
    assert "python -m haushalt read" in local_just
    assert "python -m budget_pdf" not in local_just

    pdf = tmp_path / "plan_2026.pdf"
    pdf.write_bytes(b"%PDF-1.7\n%%EOF\n")
    out_dir = tmp_path / "out"

    seen: list[tuple[Path, str, str | None]] = []

    def _fake_sandbox(
        path: Path,
        target: str,
        return_type: object,
        *,
        kind: str | None = None,
        **_kwargs: object,
    ) -> object:
        seen.append((path, target, kind))
        assert callable(return_type)
        return return_type(
            sha256="a" * 64,
            table_fields=("table", "status"),
            table_rows=({"table": 1, "status": "exact"},),
            amount_fields=("table", "amount"),
            amount_rows=({"table": 1, "amount": 100},),
            outlined_fields=("document_sha256", "page"),
            outlined_rows=(),
            header_prefix="plan_2026.pdf: [plan 2026] 1 pages, 1 tables (1 exact, 0 rounding, 0 failed, 0 incomplete); 0 characters repaired, 0 unknown, 0 outlined",
            detail_lines=(),
            attention=False,
        )

    monkeypatch.setattr(haushalt_cli, "run_reader_in_sandbox", _fake_sandbox)
    code = main(["read", "--out", str(out_dir), str(pdf)])
    captured = capsys.readouterr()

    assert code == 0
    assert seen == [(pdf, "budget_pdf.__main__:inspect_document", "pdf")]
    assert (out_dir / "plan_2026.tables.csv").is_file()
    assert (out_dir / "plan_2026.amounts.csv").is_file()
    assert (out_dir / "plan_2026.outlined.csv").is_file()
    assert "plan_2026.tables.csv" in captured.out
