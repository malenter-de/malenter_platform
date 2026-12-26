"""Unit tests for the ``python -m beteiligungen`` CLI (DB-1).

Drives :func:`beteiligungen.__main__.main` end-to-end for ``load`` across all
three document kinds (``budget_plan``, ``supplementary_budget``,
``annual_accounts``), ``release``, and ``freeze``, replacing only the sandbox
reader subprocess and the psycopg connection with the in-memory harness.
"""

from __future__ import annotations

from collections.abc import Sequence
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg
import pytest

from beteiligungen import __main__ as bt_cli
from beteiligungen import load as bt_load
from malenter import config as malenter_config
from malenter.holdings_reading import HoldingsFact, HoldingsReading, HoldingsSumCheck

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[4]
SPEC_API_PATH = REPO_ROOT / "spec" / "api" / "beteiligungen.openapi.yaml"

_INSTANCE_TOML = """
state = "SH"

[area]
ars = "991620000001"
name = "Nordhausen-Muster"
level = "municipality"

[project]
name = "CLI Test Platform"

[datasets.beteiligungen]
title = "Beteiligungen Nordhausen-Muster"
description = "CLI test holdings dataset."
licence = "CC-BY-4.0"
cadence = "yearly"
"""

_ORGS_TOML = """
[[organisations]]
key = "stadt-nord"
kind = "municipality"
name = "Nordhausen-Muster"
purpose_de = "Musterkommune Nord."
purpose_en = "Invented municipality North."
seat_ars = "991620000001"
area_ars = "991620000001"

[[organisations]]
key = "verbundwerk-gmbh"
kind = "company"
name = "Verbundwerk GmbH"
purpose_de = "Gemeinsame Energiegesellschaft."
purpose_en = "Joint energy utility."
seat_ars = "991620000001"

[[relations]]
holder = "stadt-nord"
held = "verbundwerk-gmbh"
kind = "share"
share_pct = "100"
capital_eur = 1000000
"""

_SOURCE_TOML = """
id = "nord_holdings"
dataset = "beteiligungen"
title = "Beteiligungsübersichten Nordhausen-Muster"
publisher = "Stadt Nordhausen-Muster"
address = "https://nord.example.invalid/finanzen"

[load]
archive = "budget"
order = 80
reader = "budget_pdf.holdings"

[[load.documents]]
path = "2026-12-26/plan_2025.pdf"
fetched_at = "2026-12-26"
kind = "budget_plan"
year = 2025
order = 1
title = "Haushaltsplan 2025"
official_url = "https://nord.example.invalid/plan_2025.pdf"

[[load.documents]]
path = "2026-12-26/nachtrag_2026.pdf"
fetched_at = "2026-12-26"
kind = "supplementary_budget"
year = 2026
order = 2
title = "1. Nachtragshaushaltsplan 2026"
official_url = "https://nord.example.invalid/nachtrag_2026.pdf"

[[load.documents]]
path = "2026-12-26/ja_2024.pdf"
fetched_at = "2026-12-26"
kind = "annual_accounts"
year = 2024
order = 3
title = "Jahresabschluss 2024"
official_url = "https://nord.example.invalid/ja_2024.pdf"
"""


def _make_fake_reading(kind: str, year: int) -> HoldingsReading:
    basis = "actual" if kind == "annual_accounts" else "plan"
    overview = "annex44_overview" if kind == "annual_accounts" else "nr13_overview"
    return HoldingsReading(
        document_kind=kind,
        document_year=year,
        pages=40,
        facts=(
            HoldingsFact(
                printed_name="Verbundwerk GmbH",
                section="III. Gesellschaften",
                fiscal_year=year,
                metric="capital",
                basis=basis,
                value=Decimal("1000000"),
                unit="EUR",
                precision_eur=1000,
                overview=overview,
                page=20,
            ),
        ),
        sum_checks=(
            HoldingsSumCheck(
                overview=overview,
                check_kind="share_capital",
                subject=f"Verbundwerk GmbH:{year}",
                fiscal_year=year,
                printed_value=Decimal("100"),
                computed_value=Decimal("100"),
                tolerance=Decimal("0.05"),
                status="exact",
                page=20,
            ),
        ),
    )


def test_db1_cli_main_loads_all_three_document_kinds_releases_and_freezes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """DB-1: python -m beteiligungen load/release/freeze runs end-to-end for all three document kinds."""
    import sys

    unit_dir = str(Path(__file__).resolve().parent)
    if unit_dir not in sys.path:
        sys.path.insert(0, unit_dir)
    from test_loader_release_contracts import _InMemoryHoldingsDB

    inst_dir = tmp_path / "instance"
    (inst_dir / "sources").mkdir(parents=True)
    (inst_dir / "instance.toml").write_text(_INSTANCE_TOML, encoding="utf-8")
    (inst_dir / "organisations.toml").write_text(_ORGS_TOML, encoding="utf-8")
    (inst_dir / "sources" / "nord_holdings.toml").write_text(_SOURCE_TOML, encoding="utf-8")

    files_dir = tmp_path / "pdfs"
    files_dir.mkdir()
    doc_cases: Sequence[tuple[str, str, int, str]] = (
        ("plan_2025.pdf", "--plan-year", 2025, "budget_plan"),
        ("nachtrag_2026.pdf", "--supplement-year", 2026, "supplementary_budget"),
        ("ja_2024.pdf", "--accounts-year", 2024, "annual_accounts"),
    )
    for fname, _flag, _year, _kind in doc_cases:
        (files_dir / fname).write_bytes(f"%PDF-1.4 {fname}\n%%EOF\n".encode())

    db = _InMemoryHoldingsDB()

    @contextmanager
    def _fake_connect(_conninfo: str) -> Any:
        yield db.connection()

    seen_reader_calls: list[tuple[str, int]] = []

    def _fake_sandbox(
        path: Path,
        *,
        target: str,
        kwargs: dict[str, Any] | None = None,
        **_rest: Any,
    ) -> HoldingsReading:
        assert path.is_file()
        assert target == "budget_pdf.holdings:read_holdings_overviews"
        assert kwargs is not None
        kind = str(kwargs["document_kind"])
        year = int(kwargs["document_year"])
        seen_reader_calls.append((kind, year))
        return _make_fake_reading(kind, year)

    monkeypatch.setattr(
        malenter_config,
        "database_url",
        lambda: "postgresql://user:pass@127.0.0.1:5433/malenter",
    )
    monkeypatch.setattr(psycopg, "connect", _fake_connect)
    monkeypatch.setattr(bt_load, "run_reader_in_sandbox", _fake_sandbox)

    for fname, flag, year, expected_kind in doc_cases:
        rc = bt_cli.main(
            [
                "load",
                "--instance",
                str(inst_dir),
                "--source",
                "nord_holdings",
                "--fetched-at",
                "2026-12-26",
                flag,
                str(year),
                str(files_dir / fname),
            ]
        )
        captured = capsys.readouterr()
        assert rc == 0, f"load failed for {expected_kind} {year}: {captured.err}"
        assert f"{fname} ({expected_kind} {year}): loaded" in captured.out

    assert seen_reader_calls == [
        ("budget_plan", 2025),
        ("supplementary_budget", 2026),
        ("annual_accounts", 2024),
    ]
    assert len(db.holding_facts) == 3

    rel_out = tmp_path / "releases"
    rc_rel = bt_cli.main(
        [
            "release",
            "--instance",
            str(inst_dir),
            "--out",
            str(rel_out),
            "--released-by",
            "cli-tester",
        ]
    )
    captured_rel = capsys.readouterr()
    assert rc_rel == 0, f"release failed: {captured_rel.err}"
    assert "beteiligungen" in captured_rel.out

    api_out = tmp_path / "api"
    rc_freeze = bt_cli.main(
        [
            "freeze",
            "--release",
            "latest",
            "--out",
            str(api_out),
            "--spec",
            str(SPEC_API_PATH),
        ]
    )
    captured_freeze = capsys.readouterr()
    assert rc_freeze == 0, f"freeze failed: {captured_freeze.err}"
    assert "wrote 4 files" in captured_freeze.out
    assert (api_out / "v1" / "organisations" / "index.json").is_file()
