"""Unit tests for holdings transfer across a second state's profile via real load -> release -> freeze.

Exercises an invented two-municipality topology under a second federal state's
profile (Bavaria ``BY``) end-to-end through :func:`beteiligungen.load.load_holdings_reading`,
:func:`beteiligungen.release.release`, :mod:`beteiligungen.answers` and
:func:`beteiligungen.freeze.freeze_release` without hand-built published rows:
- two municipalities (``stadt-nord`` and ``stadt-sued``);
- a company owned by both municipalities (60 % / 40 %) with relations readable
  from both sides;
- a municipal enterprise transforming into a public-law institution via a
  ``successor`` relation;
- a subsidiary of a subsidiary (``stadt-nord`` -> ``holding-gmbh`` ->
  ``tochter-gmbh`` -> ``enkel-gmbh``);
- conflicting readings across two documents for the same fact, plus an
  ``unstated`` reading beaten by a printed ``actual`` and an ``unstated``-only
  reading carrying its German note;
- verbatim footnote propagation from ``HoldingsFact`` into frozen answers;
- a fact outside every validity period of its organisation carrying a German
  note (LOW-8);
- unmatched printed name aborting resolution with a clear sentence;
- frozen JSON generation validated against ``spec/api/beteiligungen.openapi.yaml``.
"""

from __future__ import annotations

import json
import sys
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import MappingProxyType

import pytest

from beteiligungen import release as bt_release
from beteiligungen.answers import (
    get_organisation,
    list_organisation_areas,
    list_organisations,
    load_release,
)
from beteiligungen.freeze import build_frozen_answers, freeze_release
from beteiligungen.instance import HoldingsSourceConfig, load_holdings_source, load_instance
from beteiligungen.load import load_holdings_reading, resolve_reading_organisations
from haushaltsrecht import SCHLESWIG_HOLSTEIN
from malenter.freeze import ProblemError
from malenter.holdings_reading import HoldingsFact, HoldingsReading, HoldingsSumCheck
from malenter.load import LoadError
from malenter.organisations import load_organisations_config

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[4]
SPEC_PATH = REPO_ROOT / "spec" / "api" / "beteiligungen.openapi.yaml"

_BAVARIA_LABELS_DE = MappingProxyType(
    {
        "municipality": "Gemeinde (BayGO)",
        "municipal_enterprise": "Eigenbetrieb (Art. 88 BayGO)",
        "public_institution": "Kommunalunternehmen (AöR nach Art. 89 BayGO)",
        "company": "Kapitalgesellschaft",
        "cooperative": "Genossenschaft",
        "special_purpose_association": "Zweckverband (KommZG)",
        "special_fund": "Sondervermögen",
    }
)
_BAVARIA_LABELS_EN = MappingProxyType(
    {
        "municipality": "Municipality (BayGO)",
        "municipal_enterprise": "Municipal enterprise (Art. 88 BayGO)",
        "public_institution": "Public-law municipal institution (Art. 89 BayGO)",
        "company": "Company",
        "cooperative": "Cooperative",
        "special_purpose_association": "Special-purpose association (KommZG)",
        "special_fund": "Special fund",
    }
)
_BAVARIA_PROFILE = replace(
    SCHLESWIG_HOLSTEIN,
    code="BY",
    name_de="Bayern",
    name_en="Bavaria",
    legal_basis="BayGO / KommHV-Doppik",
    organisation_kind_labels_de=_BAVARIA_LABELS_DE,
    organisation_kind_labels_en=_BAVARIA_LABELS_EN,
)

_TRANSFER_INSTANCE_TOML = """
state = "BY"

[area]
ars = "991620000001"
name = "Stadt Nordhausen-Muster"
level = "municipality"

[project]
name = "Transfer Test Platform"

[datasets.beteiligungen]
title = "Beteiligungen Stadt Nordhausen-Muster"
description = "Transfer test holdings dataset under Bavaria profile."
licence = "CC-BY-4.0"
cadence = "yearly"
"""

_TRANSFER_ORGS_TOML = """
[[organisations]]
key = "stadt-nord"
kind = "municipality"
name = "Stadt Nordhausen-Muster"
purpose_de = "Musterkommune Nord."
purpose_en = "Invented municipality North."
seat_ars = "991620000001"
area_ars = "991620000001"

[[organisations]]
key = "stadt-sued"
kind = "municipality"
name = "Stadt Suedhausen-Muster"
purpose_de = "Musterkommune Süd."
purpose_en = "Invented municipality South."
seat_ars = "991620000002"
area_ars = "991620000002"

[[organisations]]
key = "verbundwerk-gmbh"
register_key = "Amtsgericht Musterstadt HRB 1001"
kind = "company"
name = "Verbundwerk Nord-Süd GmbH"
purpose_de = "Gemeinsame Energiegesellschaft beider Städte."
purpose_en = "Joint energy utility owned by both municipalities."
seat_ars = "991620000001"
aliases = ["Verbundwerk GmbH"]

[[organisations]]
key = "stadtwerke-eb"
kind = "municipal_enterprise"
name = "Stadtwerke Nord Eigenbetrieb"
purpose_de = "Eigenbetrieb bis zur Umwandlung in eine AöR."
purpose_en = "Municipal enterprise prior to conversion into a public-law institution."
seat_ars = "991620000001"
valid_to = "2023-12-31"
aliases = ["Stadtwerke EB"]

[[organisations]]
key = "stadtwerke-aoer"
register_key = "Amtsgericht Musterstadt HRA 2002"
kind = "public_institution"
name = "Stadtwerke Nord AöR"
purpose_de = "Kommunalunternehmen als Rechtsnachfolger des Eigenbetriebs."
purpose_en = "Public-law municipal institution succeeding the municipal enterprise."
seat_ars = "991620000001"
valid_from = "2024-01-01"
aliases = ["Stadtwerke AöR"]

[[organisations]]
key = "holding-gmbh"
register_key = "Amtsgericht Musterstadt HRB 3001"
kind = "company"
name = "Nord Beteiligungs-Holding GmbH"
purpose_de = "Dachgesellschaft der städtischen Tochterunternehmen."
purpose_en = "Holding company for municipal subsidiaries."
seat_ars = "991620000001"

[[organisations]]
key = "tochter-gmbh"
register_key = "Amtsgericht Musterstadt HRB 3002"
kind = "company"
name = "Nord Netz GmbH"
purpose_de = "Tochtergesellschaft der Holding."
purpose_en = "Subsidiary of the holding company."
seat_ars = "991620000001"

[[organisations]]
key = "enkel-gmbh"
register_key = "Amtsgericht Musterstadt HRB 3003"
kind = "company"
name = "Nord Glasfaser GmbH"
purpose_de = "Enkelgesellschaft (Tochter der Tochtergesellschaft)."
purpose_en = "Second-tier subsidiary (subsidiary of a subsidiary)."
seat_ars = "991620000001"
aliases = ["Glasfaser GmbH"]

[[relations]]
holder = "stadt-nord"
held = "verbundwerk-gmbh"
kind = "share"
share_pct = "60"
capital_eur = 600000
source_note = "Beteiligungsübersicht Stadt Nord 2024"

[[relations]]
holder = "stadt-sued"
held = "verbundwerk-gmbh"
kind = "share"
share_pct = "40"
capital_eur = 400000
source_note = "Beteiligungsübersicht Stadt Süd 2024"

[[relations]]
holder = "stadt-nord"
held = "stadtwerke-eb"
kind = "share"
share_pct = "100"
capital_eur = 500000
valid_to = "2023-12-31"

[[relations]]
holder = "stadtwerke-eb"
held = "stadtwerke-aoer"
kind = "successor"
valid_from = "2024-01-01"
source_note = "Umwandlungsbeschluss zum 01.01.2024"

[[relations]]
holder = "stadt-nord"
held = "stadtwerke-aoer"
kind = "share"
share_pct = "100"
capital_eur = 500000
valid_from = "2024-01-01"

[[relations]]
holder = "stadt-nord"
held = "holding-gmbh"
kind = "share"
share_pct = "100"
capital_eur = 100000

[[relations]]
holder = "holding-gmbh"
held = "tochter-gmbh"
kind = "share"
share_pct = "100"
capital_eur = 50000

[[relations]]
holder = "tochter-gmbh"
held = "enkel-gmbh"
kind = "share"
share_pct = "75"
capital_eur = 37500
"""


def test_transfer_two_municipalities_joint_owner_conversion_and_grandchild(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Transfer test drives real load_holdings_reading -> release -> answers -> freeze under BY profile."""
    unit_dir = str(Path(__file__).resolve().parent)
    if unit_dir not in sys.path:
        sys.path.insert(0, unit_dir)
    from test_loader_release_contracts import _InMemoryHoldingsDB

    inst_dir = tmp_path / "instance"
    inst_dir.mkdir()
    (inst_dir / "instance.toml").write_text(_TRANSFER_INSTANCE_TOML, encoding="utf-8")
    (inst_dir / "organisations.toml").write_text(_TRANSFER_ORGS_TOML, encoding="utf-8")
    instance = load_instance(inst_dir)
    org_config = load_organisations_config(inst_dir / "organisations.toml")
    source = HoldingsSourceConfig(
        id="nord_holdings",
        title="Beteiligungsübersichten Stadt Nord",
        publisher="Stadt Nordhausen-Muster",
        address="https://nord.example.invalid/finanzen",
        licence="CC-BY-4.0",
        terms=None,
        reader="budget_pdf.holdings",
        reader_target="budget_pdf.holdings:read_holdings_overviews",
        documents_by_filename={},
    )

    doc_plan = HoldingsReading(
        document_kind="budget_plan",
        document_year=2025,
        pages=80,
        facts=(
            # Unstated reading for 2023 result that will be beaten by printed actual in doc_accounts
            HoldingsFact(
                printed_name="Verbundwerk GmbH",
                section="III. Gesellschaften",
                fiscal_year=2023,
                metric="result",
                basis="unstated",
                value=Decimal("120000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr14_financial_position",
                page=40,
                footnote="vorläufige Werte aus dem Wirtschaftsplan",
            ),
            # Unstated-only reading (no printed plan/actual beside it) -> selected with German note
            HoldingsFact(
                printed_name="Verbundwerk GmbH",
                section="III. Gesellschaften",
                fiscal_year=2022,
                metric="equity",
                basis="unstated",
                value=Decimal("950000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr14_financial_position",
                page=40,
                footnote="Der Jahresabschluss 2022 liegt noch nicht vor",
            ),
            HoldingsFact(
                printed_name="Verbundwerk GmbH",
                section="III. Gesellschaften",
                fiscal_year=2025,
                metric="result",
                basis="plan",
                value=Decimal("150000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr14_financial_position",
                page=41,
            ),
            HoldingsFact(
                printed_name="Stadtwerke EB",
                section="I. Sondervermögen",
                fiscal_year=2023,
                metric="loans",
                basis="actual",
                value=Decimal("900000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr15_loans",
                page=42,
            ),
            # LOW-8: fact for 2024 on stadtwerke-eb (valid_to = 2023-12-31) carries outside-period note
            HoldingsFact(
                printed_name="Stadtwerke EB",
                section="I. Sondervermögen",
                fiscal_year=2024,
                metric="loans",
                basis="plan",
                value=Decimal("0"),
                unit="EUR",
                precision_eur=1000,
                overview="nr15_loans",
                page=42,
                footnote="Auflösung zum 31.12.2023",
            ),
            HoldingsFact(
                printed_name="Stadtwerke AöR",
                section="IV. Kommunalunternehmen",
                fiscal_year=2024,
                metric="loans",
                basis="plan",
                value=Decimal("1100000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr15_loans",
                page=42,
            ),
            HoldingsFact(
                printed_name="Glasfaser GmbH",
                section="III. Gesellschaften",
                fiscal_year=2024,
                metric="investments",
                basis="plan",
                value=Decimal("250000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr16_investments",
                page=43,
            ),
            HoldingsFact(
                printed_name="",
                section=None,
                fiscal_year=2024,
                metric="total_debt_i",
                basis="unstated",
                value=Decimal("5200000"),
                unit="EUR",
                precision_eur=10_000,
                overview="nr17_total_debt",
                page=44,
                is_municipality_total=True,
            ),
        ),
        sum_checks=(
            HoldingsSumCheck(
                overview="nr17_total_debt",
                check_kind="total_debt_i",
                subject="total_debt_i:2024",
                fiscal_year=2024,
                printed_value=Decimal("5200000"),
                computed_value=Decimal("5200000"),
                tolerance=Decimal("10000"),
                status="exact",
                page=44,
            ),
        ),
    )

    doc_accounts = HoldingsReading(
        document_kind="annual_accounts",
        document_year=2024,
        pages=60,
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
                page=30,
                footnote="Jahresergebnis des letzten festgestellten Jahresabschlusses",
            ),
        ),
    )

    db = _InMemoryHoldingsDB()
    conn = db.connection()
    load_holdings_reading(
        conn,
        instance=instance,
        org_config=org_config,
        source=source,
        reading=doc_plan,
        filename="plan-2025.pdf",
        sha256="a" * 64,
        file_bytes=4096,
        fetched_at="2026-12-26",
        official_url="https://nord.example.invalid/plan-2025.pdf",
        document_title="Haushaltsplan 2025",
    )
    load_holdings_reading(
        conn,
        instance=instance,
        org_config=org_config,
        source=source,
        reading=doc_accounts,
        filename="ja-2024.pdf",
        sha256="b" * 64,
        file_bytes=4096,
        fetched_at="2026-12-26",
        official_url="https://nord.example.invalid/ja-2024.pdf",
        document_title="Jahresabschluss 2024",
    )

    # Patch Bavaria profile on release so real release() resolves BY state-law labels without hand-built rows
    monkeypatch.setattr(
        bt_release,
        "get_state_profile",
        lambda code: _BAVARIA_PROFILE if code == "BY" else SCHLESWIG_HOLSTEIN,
    )
    rel = bt_release.release(
        conn,
        instance,
        released_by="transfer-test",
        out_dir=tmp_path / "release_out",
        released_at=datetime(2026, 12, 26, 12, 0, tzinfo=UTC),
    )
    assert rel.organisations == 8
    assert rel.relations == 8
    assert rel.facts == 9

    # Verify relations readable from BOTH sides across every topology case:
    areas = list_organisation_areas(conn, release=rel.label)
    assert [a["ars"] for a in areas["areas"]] == ["991620000001"]

    org_list = list_organisations(conn, "991620000001", release=rel.label)
    assert len(org_list["organisations"]) == 8

    # 1. Company owned by TWO municipalities: readable from verbundwerk, stadt-nord AND stadt-sued!
    verbund = get_organisation(conn, "991620000001", "verbundwerk-gmbh", release=rel.label)
    assert sorted((r["other"]["key"], r["share_pct"]) for r in verbund["relations"]["held_by"]) == [
        ("stadt-nord", "60"),
        ("stadt-sued", "40"),
    ]
    nord = get_organisation(conn, "991620000001", "stadt-nord", release=rel.label)
    sued = get_organisation(conn, "991620000001", "stadt-sued", release=rel.label)
    assert any(r["other"]["key"] == "verbundwerk-gmbh" for r in nord["relations"]["holds"])
    assert any(r["other"]["key"] == "verbundwerk-gmbh" for r in sued["relations"]["holds"])

    # 2. Bavaria state-law labels come from real release() + outside-period note on stadtwerke-eb 2024
    aoer = get_organisation(conn, "991620000001", "stadtwerke-aoer", release=rel.label)
    assert aoer["current"]["kind"] == "public_institution"
    assert aoer["current"]["kind_label_de"] == "Kommunalunternehmen (AöR nach Art. 89 BayGO)"
    assert aoer["relations"]["predecessors"][0]["other"]["key"] == "stadtwerke-eb"
    eb = get_organisation(conn, "991620000001", "stadtwerke-eb", release=rel.label)
    assert eb["relations"]["successors"][0]["other"]["key"] == "stadtwerke-aoer"
    assert eb["current"]["valid_to"] == "2023-12-31"
    eb_2024 = next(f for f in eb["facts"] if f["fiscal_year"] == 2024)
    assert eb_2024["footnote"] == "Auflösung zum 31.12.2023"
    assert eb_2024["note"] is not None and "31.12.2023" in eb_2024["note"]

    # 3. Subsidiary of a subsidiary: holding -> tochter -> enkel readable from both sides
    tochter = get_organisation(conn, "991620000001", "tochter-gmbh", release=rel.label)
    assert [r["other"]["key"] for r in tochter["relations"]["held_by"]] == ["holding-gmbh"]
    assert [r["other"]["key"] for r in tochter["relations"]["holds"]] == ["enkel-gmbh"]
    enkel = get_organisation(conn, "991620000001", "enkel-gmbh", release=rel.label)
    assert [r["other"]["key"] for r in enkel["relations"]["held_by"]] == ["tochter-gmbh"]

    # 4. Printed actual beats unstated (both readable with footnotes); unstated-only carries German note
    verbund_facts = {(f["fiscal_year"], f["metric"], f["basis"]): f for f in verbund["facts"]}
    actual_2023 = verbund_facts[(2023, "result", "actual")]
    assert actual_2023["conflict_status"] == "differs"
    assert actual_2023["value"] == "135000"
    assert actual_2023["footnote"] == "Jahresergebnis des letzten festgestellten Jahresabschlusses"
    assert len(actual_2023["readings"]) == 2
    by_val = {r["value"]: r for r in actual_2023["readings"]}
    assert by_val["135000"]["basis"] == "actual"
    assert by_val["135000"]["selected"] is True
    assert by_val["120000"]["basis"] == "unstated"
    assert by_val["120000"]["selected"] is False
    assert by_val["120000"]["footnote"] == "vorläufige Werte aus dem Wirtschaftsplan"
    assert (2023, "result", "unstated") not in verbund_facts

    unstated_2022 = verbund_facts[(2022, "equity", "unstated")]
    assert unstated_2022["value"] == "950000"
    assert unstated_2022["footnote"] == "Der Jahresabschluss 2022 liegt noch nicht vor"
    assert unstated_2022["note"] is not None
    assert "Plan-" in unstated_2022["note"] and "Ist-" in unstated_2022["note"]
    assert (2025, "result", "plan") in verbund_facts

    # 5. Unknown area / organisation raise ProblemError
    with pytest.raises(ProblemError, match="unknown_area"):
        list_organisations(conn, "999999999999", release=rel.label)
    with pytest.raises(ProblemError, match="unknown_organisation"):
        get_organisation(conn, "991620000001", "does-not-exist", release=rel.label)

    # 6. Full OpenAPI 3.1 validation & frozen JSON write
    snapshot = load_release(conn, rel.label)
    answers = build_frozen_answers(snapshot, spec_path=SPEC_PATH)
    routes = {route for _op, route, _payload in answers}
    assert "/v1/organisations" in routes
    assert "/v1/organisations/991620000001" in routes
    assert "/v1/organisations/991620000001/verbundwerk-gmbh" in routes
    assert "/v1/organisations/991620000001/enkel-gmbh" in routes

    out_dir = tmp_path / "frozen"
    written = freeze_release(conn, out_dir, release=rel.label, spec_path=SPEC_PATH)
    assert len(written) == 10  # areas + area list + 8 orgs
    reloaded = json.loads(
        (out_dir / "v1/organisations/991620000001/verbundwerk-gmbh.json").read_text("utf-8")
    )
    assert reloaded == verbund


def test_unmatched_printed_name_aborts_load_with_clear_error(tmp_path: Path) -> None:
    """Req 5: any printed name missing from organisations.toml fails the load cleanly."""
    orgs_path = tmp_path / "organisations.toml"
    orgs_path.write_text(_TRANSFER_ORGS_TOML, encoding="utf-8")
    org_config = load_organisations_config(orgs_path)

    reading = HoldingsReading(
        document_kind="budget_plan",
        document_year=2025,
        pages=10,
        facts=(
            HoldingsFact(
                printed_name="Unbekannte Firma GmbH",
                section="III. Gesellschaften",
                fiscal_year=2025,
                metric="capital",
                basis="plan",
                value=Decimal("25000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr13_overview",
                page=7,
            ),
        ),
    )
    with pytest.raises(LoadError, match=r"Unbekannte Firma GmbH.*organisations\.toml"):
        resolve_reading_organisations(reading, org_config, reporting_municipality_key="stadt-nord")


def test_malente_instance_organisations_and_source_config_validate() -> None:
    """Malente's checked-in organisations.toml and holdings_overviews.toml validate cleanly."""
    malente_dir = REPO_ROOT / "instances" / "malente"
    inst = load_instance(malente_dir)
    org_config = load_organisations_config(malente_dir / "organisations.toml")
    muni = org_config.municipality_for_ars(inst.area.ars)
    assert muni is not None
    assert muni.key == "gemeinde-malente"
    assert len(org_config.organisations) == 10
    assert any(
        r.kind == "successor" and r.holder == "kurverwaltung-malente" for r in org_config.relations
    )

    source = load_holdings_source(malente_dir, "holdings_overviews")
    assert source.id == "malente_holdings_overviews"
    assert source.reader == "budget_pdf.holdings"
    assert source.licence is None
    assert len(source.documents_by_filename) == 12
