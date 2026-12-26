"""End-to-end PostgreSQL system test for ``beteiligungen`` (Req 1, 4, 6, 8).

Runs migrations up to ``head``, registers the dataset, loads the Req 8 transfer
topology (two municipalities, joint ownership, enterprise -> public institution
conversion, grandchild subsidiary, conflicting readings) under ``malenter_loader``,
releases into ``published.*`` under ``malenter_release``, verifies ``malenter_api``
reads ``published.*`` only (and is refused on ``core`` and ``beteiligungen``),
and freezes OpenAPI-validated JSON answers.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest

from beteiligungen.answers import get_organisation, list_organisation_areas, list_organisations
from beteiligungen.freeze import freeze_release
from beteiligungen.instance import HoldingsSourceConfig, load_instance
from beteiligungen.load import load_holdings_reading
from beteiligungen.release import release
from malenter import db
from malenter.holdings_reading import HoldingsFact, HoldingsReading, HoldingsSumCheck
from malenter.organisations import load_organisations_config
from malenter.register import register_datasets

pytestmark = pytest.mark.system

REPO_ROOT = Path(__file__).resolve().parents[4]
SPEC_PATH = REPO_ROOT / "spec" / "api" / "beteiligungen.openapi.yaml"

_TRANSFER_INSTANCE_TOML = """
state = "SH"

[area]
ars = "999990000001"
name = "Nordhausen-Muster"
level = "municipality"

[project]
name = "Transfer Test Platform"

[datasets.beteiligungen]
title = "Beteiligungen Nordhausen-Muster"
description = "Transfer test holdings dataset."
licence = "CC-BY-4.0"
cadence = "yearly"
"""

_TRANSFER_ORGS_TOML = """
[[organisations]]
key = "stadt-nord"
kind = "municipality"
name = "Gemeinde Nordhausen-Muster"
purpose_de = "Musterkommune Nord."
purpose_en = "Invented municipality North."
seat_ars = "999990000001"
area_ars = "999990000001"

[[organisations]]
key = "stadt-sued"
kind = "municipality"
name = "Stadt Suedhausen-Muster"
purpose_de = "Musterkommune Süd."
purpose_en = "Invented municipality South."
seat_ars = "999990000002"
area_ars = "999990000002"

[[organisations]]
key = "verbundwerk-gmbh"
register_key = "Amtsgericht Musterstadt HRB 1001"
kind = "company"
name = "Verbundwerk Nord-Süd GmbH"
purpose_de = "Gemeinsame Energiegesellschaft."
purpose_en = "Joint energy utility."
seat_ars = "999990000001"
aliases = ["Verbundwerk GmbH"]

[[organisations]]
key = "stadtwerke-eb"
kind = "municipal_enterprise"
name = "Stadtwerke Nord Eigenbetrieb"
purpose_de = "Eigenbetrieb bis 2023."
purpose_en = "Municipal enterprise through 2023."
seat_ars = "999990000001"
valid_to = "2023-12-31"

[[organisations]]
key = "stadtwerke-aoer"
kind = "public_institution"
name = "Stadtwerke Nord AöR"
purpose_de = "Kommunalunternehmen ab 2024."
purpose_en = "Public-law institution from 2024."
seat_ars = "999990000001"
valid_from = "2024-01-01"

[[organisations]]
key = "holding-gmbh"
kind = "company"
name = "Nord Holding GmbH"
purpose_de = "Holding."
purpose_en = "Holding company."

[[organisations]]
key = "tochter-gmbh"
kind = "company"
name = "Nord Netz GmbH"
purpose_de = "Tochter."
purpose_en = "Subsidiary."

[[organisations]]
key = "enkel-gmbh"
kind = "company"
name = "Nord Glasfaser GmbH"
purpose_de = "Enkelgesellschaft."
purpose_en = "Second-tier subsidiary."

[[relations]]
holder = "stadt-nord"
held = "verbundwerk-gmbh"
kind = "share"
share_pct = "60"
capital_eur = 600000

[[relations]]
holder = "stadt-sued"
held = "verbundwerk-gmbh"
kind = "share"
share_pct = "40"
capital_eur = 400000

[[relations]]
holder = "stadt-nord"
held = "stadtwerke-eb"
kind = "share"
share_pct = "100"
valid_to = "2023-12-31"

[[relations]]
holder = "stadtwerke-eb"
held = "stadtwerke-aoer"
kind = "successor"
valid_from = "2024-01-01"

[[relations]]
holder = "stadt-nord"
held = "stadtwerke-aoer"
kind = "share"
share_pct = "100"
valid_from = "2024-01-01"

[[relations]]
holder = "stadt-nord"
held = "holding-gmbh"
kind = "share"
share_pct = "100"

[[relations]]
holder = "holding-gmbh"
held = "tochter-gmbh"
kind = "share"
share_pct = "100"

[[relations]]
holder = "tochter-gmbh"
held = "enkel-gmbh"
kind = "share"
share_pct = "75"
"""


def test_beteiligungen_end_to_end_database_release_and_api_isolation(
    database_url: str,
    tmp_path: Path,
) -> None:
    """Load, release, enforce malenter_api isolation, and freeze answers in PostgreSQL."""
    db.upgrade(database_url, "head")

    inst_dir = tmp_path / "instance"
    inst_dir.mkdir()
    (inst_dir / "instance.toml").write_text(_TRANSFER_INSTANCE_TOML, encoding="utf-8")
    (inst_dir / "organisations.toml").write_text(_TRANSFER_ORGS_TOML, encoding="utf-8")

    instance = load_instance(inst_dir)
    org_config = load_organisations_config(inst_dir / "organisations.toml")
    source = HoldingsSourceConfig(
        id="nord_holdings",
        title="Beteiligungsübersichten Nordhausen-Muster",
        publisher="Stadt Nordhausen-Muster",
        address="https://nord.example.invalid/finanzen",
        licence="CC-BY-4.0",
        terms=None,
        reader="budget_pdf.holdings",
        reader_target="budget_pdf.holdings:read_holdings_overviews",
        documents_by_filename={},
    )

    plan_reading = HoldingsReading(
        document_kind="budget_plan",
        document_year=2025,
        pages=50,
        facts=(
            HoldingsFact(
                printed_name="Verbundwerk GmbH",
                section="III. Gesellschaften",
                fiscal_year=2023,
                metric="result",
                basis="actual",
                value=Decimal("120000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr13_overview",
                page=30,
            ),
            HoldingsFact(
                printed_name="Nord Glasfaser GmbH",
                section="III. Gesellschaften",
                fiscal_year=2025,
                metric="investments",
                basis="plan",
                value=Decimal("300000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr16_investments",
                page=32,
            ),
            HoldingsFact(
                printed_name="",
                section=None,
                fiscal_year=2025,
                metric="total_debt_i",
                basis="plan",
                value=Decimal("4000000"),
                unit="EUR",
                precision_eur=10_000,
                overview="nr17_total_debt",
                page=33,
                is_municipality_total=True,
            ),
        ),
        sum_checks=(
            HoldingsSumCheck(
                overview="nr17_total_debt",
                check_kind="total_debt_i",
                subject="total_debt_i:2025",
                fiscal_year=2025,
                printed_value=Decimal("4000000"),
                computed_value=Decimal("4000000"),
                tolerance=Decimal("10000"),
                status="exact",
                page=33,
            ),
        ),
    )

    accounts_reading = HoldingsReading(
        document_kind="annual_accounts",
        document_year=2024,
        pages=40,
        facts=(
            HoldingsFact(
                printed_name="Verbundwerk Nord-Süd GmbH",
                section="III. Gesellschaften",
                fiscal_year=2023,
                metric="result",
                basis="actual",
                value=Decimal("135000"),
                unit="EUR",
                precision_eur=1000,
                overview="annex44_overview",
                page=28,
            ),
        ),
    )

    with psycopg.connect(database_url) as conn:
        register_datasets(conn, instance)
        # Pre-seed plan_2025.pdf with source_date=NULL under a different source_id,
        # matching what ``haushalt load`` writes before ``beteiligungen load`` runs.
        with conn.transaction():
            conn.execute("SET LOCAL ROLE malenter_loader")
            conn.execute(
                """
                INSERT INTO core.source (id, title, publisher, address, licence, terms)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (id) DO NOTHING
                """,
                (
                    "nord_budget_docs",
                    "Budget Plans",
                    "Stadt Nordhausen-Muster",
                    "https://nord.example.invalid/haushalt",
                    "CC-BY-4.0",
                    None,
                ),
            )
            conn.execute(
                """
                INSERT INTO core.document (
                    source_id, kind, title, official_url, filename, sha256,
                    bytes, pages, fetched_at, source_date, source_lines
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, NULL, NULL)
                """,
                (
                    "nord_budget_docs",
                    "budget_plan",
                    "Haushaltsplan 2025",
                    "https://nord.example.invalid/plan_2025.pdf",
                    "plan_2025.pdf",
                    "1" * 64,
                    1024,
                    50,
                    datetime(2026, 12, 26, tzinfo=UTC),
                ),
            )

        res1 = load_holdings_reading(
            conn,
            instance=instance,
            org_config=org_config,
            source=source,
            reading=plan_reading,
            filename="plan_2025.pdf",
            sha256="1" * 64,
            file_bytes=1024,
            fetched_at="2026-12-26",
            official_url="https://nord.example.invalid/plan_2025.pdf",
            document_title="Haushaltsplan 2025",
        )
        res2 = load_holdings_reading(
            conn,
            instance=instance,
            org_config=org_config,
            source=source,
            reading=accounts_reading,
            filename="ja_2024.pdf",
            sha256="2" * 64,
            file_bytes=1024,
            fetched_at="2026-12-26",
            official_url="https://nord.example.invalid/ja_2024.pdf",
            document_title="Jahresabschluss 2024",
        )
        assert res1.facts_loaded == 3
        assert res2.facts_loaded == 1

        # MED-2: holdings loader must never invent a publisher source_date on core.document.
        ja_source_date = conn.execute(
            "SELECT source_date FROM core.document WHERE sha256 = %s",
            ("2" * 64,),
        ).fetchone()
        assert ja_source_date is not None and ja_source_date[0] is None
        conn.commit()

        # Verify reloading after editing valid_to / register_key / valid_from and removing a relation
        # reconciles cleanly in PostgreSQL (MED-1).
        updated_orgs_toml = (
            _TRANSFER_ORGS_TOML.replace(
                'key = "holding-gmbh"\nkind = "company"',
                'key = "holding-gmbh"\nregister_key = "Amtsgericht Musterstadt HRB 9999"\nkind = "company"\nvalid_from = "2010-01-01"\nvalid_to = "2026-12-31"',
            )
            .replace(
                '[[relations]]\nholder = "tochter-gmbh"\nheld = "enkel-gmbh"\nkind = "share"\nshare_pct = "75"\n',
                "",
            )
            .replace(
                '[[relations]]\nholder = "stadt-nord"\nheld = "verbundwerk-gmbh"\nkind = "share"\nshare_pct = "60"\ncapital_eur = 600000',
                '[[relations]]\nholder = "stadt-nord"\nheld = "verbundwerk-gmbh"\nkind = "share"\nshare_pct = "60"\ncapital_eur = 600000\nvalid_from = "2015-01-01"\nsource_document = "ja_2024.pdf"',
            )
        )
        (inst_dir / "organisations.toml").write_text(updated_orgs_toml, encoding="utf-8")
        org_config_updated = load_organisations_config(inst_dir / "organisations.toml")
        res_reload = load_holdings_reading(
            conn,
            instance=instance,
            org_config=org_config_updated,
            source=source,
            reading=accounts_reading,
            filename="ja_2024.pdf",
            sha256="2" * 64,
            file_bytes=1024,
            fetched_at="2026-12-26",
            official_url="https://nord.example.invalid/ja_2024.pdf",
            document_title="Jahresabschluss 2024",
        )
        assert res_reload.action == "reloaded"

        # Verify a second municipality loading into the same database with a colliding local key
        # does not overwrite the first municipality's organisations (MED-2 / Req 8).
        sued_dir = tmp_path / "sued"
        sued_dir.mkdir()
        (sued_dir / "instance.toml").write_text(
            _TRANSFER_INSTANCE_TOML.replace("999990000001", "999990000002").replace(
                "Nordhausen-Muster", "Suedhausen-Muster"
            ),
            encoding="utf-8",
        )
        (sued_dir / "organisations.toml").write_text(
            """
[[organisations]]
key = "stadt-sued"
kind = "municipality"
name = "Stadt Suedhausen-Muster"
purpose_de = "Musterkommune Süd."
purpose_en = "Invented municipality South."
seat_ars = "999990000002"
area_ars = "999990000002"

[[organisations]]
key = "holding-gmbh"
kind = "cooperative"
name = "Süd Wohnbau Holding eG"
purpose_de = "Wohnungsbaugenossenschaft Süd."
purpose_en = "Housing cooperative South."

[[relations]]
holder = "stadt-sued"
held = "holding-gmbh"
kind = "share"
share_pct = "100"
""",
            encoding="utf-8",
        )
        sued_inst = load_instance(sued_dir)
        sued_cfg = load_organisations_config(sued_dir / "organisations.toml")
        sued_reading = HoldingsReading(
            document_kind="budget_plan",
            document_year=2025,
            pages=20,
            facts=(
                HoldingsFact(
                    printed_name="Süd Wohnbau Holding eG",
                    section="III. Genossenschaften",
                    fiscal_year=2025,
                    metric="capital",
                    basis="plan",
                    value=Decimal("500000"),
                    unit="EUR",
                    precision_eur=1000,
                    overview="nr13_overview",
                    page=10,
                ),
            ),
        )
        load_holdings_reading(
            conn,
            instance=sued_inst,
            org_config=sued_cfg,
            source=source,
            reading=sued_reading,
            filename="sued_plan_2025.pdf",
            sha256="3" * 64,
            file_bytes=1024,
            fetched_at="2026-12-26",
            official_url="https://sued.example.invalid/plan_2025.pdf",
            document_title="Haushaltsplan Süd 2025",
        )

        rel_out = tmp_path / "releases"
        rel_result = release(
            conn,
            instance,
            released_by="test-runner",
            out_dir=rel_out,
            released_at=datetime(2026, 12, 26, 12, 0, tzinfo=UTC),
        )
        assert rel_result.organisations == 8
        assert rel_result.relations == 7  # tochter->enkel removed on reload
        assert rel_result.facts == 4
        assert rel_result.checks == 2  # 1 sum check + 1 conflict check
        assert rel_result.out_dir is not None
        assert (rel_result.out_dir / "organisations.csv").is_file()
        assert (rel_result.out_dir / "organisation_relations.csv").is_file()
        assert (rel_result.out_dir / "facts.csv").is_file()
        assert (rel_result.out_dir / "checks.csv").is_file()

        # Verify malenter_api reads published.* and is blocked on internal schemas
        with conn.transaction():
            conn.execute("SET LOCAL ROLE malenter_api")
            areas = list_organisation_areas(conn, release=rel_result.label)
            assert [a["ars"] for a in areas["areas"]] == ["999990000001"]
            org_list = list_organisations(conn, "999990000001", release=rel_result.label)
            assert len(org_list["organisations"]) == 8
            holding = get_organisation(
                conn, "999990000001", "holding-gmbh", release=rel_result.label
            )
            assert holding["current"]["name"] == "Nord Holding GmbH"
            assert holding["current"]["kind"] == "company"
            verbund = get_organisation(
                conn, "999990000001", "verbundwerk-gmbh", release=rel_result.label
            )
            assert len(verbund["relations"]["held_by"]) == 2
            nord_rel = next(
                r for r in verbund["relations"]["held_by"] if r["other"]["key"] == "stadt-nord"
            )
            assert nord_rel["document_sha256"] == "2" * 64
            assert verbund["facts"][0]["conflict_status"] == "differs"
            assert verbund["facts"][0]["value"] == "135000"
            assert len(verbund["facts"][0]["readings"]) == 2

            api_out = tmp_path / "api"
            written = freeze_release(conn, api_out, release=rel_result.label, spec_path=SPEC_PATH)
            assert len(written) == 10

            with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
                conn.execute("SELECT * FROM core.organisation LIMIT 1")
            with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
                conn.execute("SELECT * FROM beteiligungen.holding_fact LIMIT 1")
