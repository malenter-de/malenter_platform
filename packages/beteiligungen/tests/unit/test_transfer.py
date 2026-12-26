"""Unit tests for holdings name resolution, conflict selection, answer rendering and OpenAPI freeze.

Exercises an invented two-municipality topology under a second federal state's
profile (Bavaria ``BY``) without any database:
- two municipalities (``stadt-nord`` and ``stadt-sued``);
- a company owned by both municipalities (60 % / 40 %) with relations readable
  from both sides;
- a municipal enterprise transforming into a public-law institution via a
  ``successor`` relation;
- a subsidiary of a subsidiary (``stadt-nord`` -> ``holding-gmbh`` ->
  ``tochter-gmbh`` -> ``enkel-gmbh``);
- conflicting readings across two documents for the same fact (both kept
  readable, later actual / later plan marked ``selected`` and recorded in
  ``checks``), with actual and planned figures strictly separated;
- unmatched printed name aborting resolution with a clear sentence;
- frozen JSON generation validated against ``spec/api/beteiligungen.openapi.yaml``.

End-to-end ``load_holdings_reading`` -> ``release`` -> ``answers`` -> ``freeze``
execution runs in ``test_loader_release_contracts.py`` (emulated harness) and
``tests/system/test_beteiligungen_db.py`` (PostgreSQL).
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import MappingProxyType

import pytest

from beteiligungen.answers import (
    PublishedCheckRow,
    PublishedFactRow,
    PublishedHoldingsRelease,
    PublishedOrganisationRow,
    PublishedRelationRow,
    get_organisation,
    list_organisation_areas,
    list_organisations,
)
from beteiligungen.freeze import build_frozen_answers, freeze_release
from beteiligungen.instance import load_holdings_source
from beteiligungen.load import resolve_reading_organisations
from beteiligungen.release import FactSelectionInput, resolve_fact_selections
from haushaltsrecht import SCHLESWIG_HOLSTEIN
from malenter.freeze import ProblemError, ReleaseRow
from malenter.holdings_reading import HoldingsFact, HoldingsReading, HoldingsSumCheck
from malenter.load import LoadError
from malenter.organisations import load_organisations_config
from malenter.release import SourceRow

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


def test_transfer_two_municipalities_joint_owner_conversion_and_grandchild(tmp_path: Path) -> None:
    """Req 8: transfer test passes load resolution, conflict selection, API answers and OpenAPI freeze."""
    orgs_path = tmp_path / "organisations.toml"
    orgs_path.write_text(_TRANSFER_ORGS_TOML, encoding="utf-8")
    org_config = load_organisations_config(orgs_path)

    # Simulate two documents reporting on Verbundwerk GmbH, Stadtwerke EB/AöR, and Enkel GmbH,
    # with a deliberate disagreement on Verbundwerk's 2023 actual result (budget_plan 2025 vs annual_accounts 2024).
    doc_plan = HoldingsReading(
        document_kind="budget_plan",
        document_year=2025,
        pages=80,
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
                page=40,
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
                basis="plan",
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
            ),
        ),
    )

    resolved_plan, checks_plan = resolve_reading_organisations(
        doc_plan, org_config, reporting_municipality_key="stadt-nord"
    )
    resolved_accounts, _ = resolve_reading_organisations(
        doc_accounts, org_config, reporting_municipality_key="stadt-nord"
    )

    # Combine into selection inputs and run release conflict resolution
    sha_plan = "a" * 64
    sha_acc = "b" * 64
    all_resolved: list[tuple[int, str, int, str, str, str, HoldingsFact, str, str | None]] = []
    rid = 1
    for item in resolved_plan:
        all_resolved.append(
            (
                rid,
                "budget_plan",
                2025,
                "Haushaltsplan 2025",
                "https://nord.example.invalid/plan-2025.pdf",
                sha_plan,
                item.fact,
                item.organisation_key,
                item.holder_key,
            )
        )
        rid += 1
    for item in resolved_accounts:
        all_resolved.append(
            (
                rid,
                "annual_accounts",
                2024,
                "Jahresabschluss 2024",
                "https://nord.example.invalid/ja-2024.pdf",
                sha_acc,
                item.fact,
                item.organisation_key,
                item.holder_key,
            )
        )
        rid += 1

    sel_inputs = [
        FactSelectionInput(
            row_id=r[0],
            ars="991620000001",
            organisation_key=r[7],
            holder_key=r[8],
            fiscal_year=r[6].fiscal_year,
            metric=r[6].metric,
            basis=r[6].basis,
            value=r[6].value,
            overview=r[6].overview,
            document_year=r[2],
            document_kind=r[1],
            document_sha256=r[5],
            page=r[6].page,
            source_line=r[6].source_line,
        )
        for r in all_resolved
    ]
    selected_by_id, status_by_id, conflict_checks = resolve_fact_selections(sel_inputs)

    # Annual accounts (135000) beats budget plan (120000) on 2023 actual result; both stay readable!
    assert len(conflict_checks) == 1
    assert conflict_checks[0].status == "differs"
    assert conflict_checks[0].selected_value == Decimal("135000")

    pub_orgs = tuple(
        PublishedOrganisationRow(
            key=o.key,
            register_key=o.register_key,
            kind=o.kind,
            kind_label_de=_BAVARIA_PROFILE.organisation_kind_label(o.kind, lang="de"),
            kind_label_en=_BAVARIA_PROFILE.organisation_kind_label(o.kind, lang="en"),
            name=o.name,
            purpose_de=o.purpose_de,
            purpose_en=o.purpose_en,
            seat_area_key_scheme="ars" if o.seat_ars else None,
            seat_area_key=o.seat_ars,
            seat_area_name=o.name if o.kind == "municipality" else None,
            area_ars=o.area_ars,
            valid_from=o.valid_from,
            valid_to=o.valid_to,
        )
        for o in org_config.organisations
    )
    pub_rels = tuple(
        PublishedRelationRow(
            holder_key=rel.holder,
            held_key=rel.held,
            kind=rel.kind,
            share_pct=rel.share_pct,
            capital_eur=rel.capital_eur,
            valid_from=rel.valid_from,
            valid_to=rel.valid_to,
            document_sha256=None,
            official_url=None,
            source_note=rel.source_note,
        )
        for rel in org_config.relations
    )
    pub_facts = tuple(
        PublishedFactRow(
            ars="991620000001",
            area_name="Stadt Nordhausen-Muster",
            organisation_key=r[7],
            holder_key=r[8],
            fiscal_year=r[6].fiscal_year,
            metric=r[6].metric,
            basis=r[6].basis,
            value=r[6].value,
            unit=r[6].unit,
            precision_eur=r[6].precision_eur,
            overview=r[6].overview,
            printed_name=r[6].printed_name,
            document_year=r[2],
            document_kind=r[1],
            document_title=r[3],
            official_url=r[4],
            document_sha256=r[5],
            page=r[6].page,
            source_line=r[6].source_line,
            selected=selected_by_id[r[0]],
            conflict_status=status_by_id[r[0]],
        )
        for r in all_resolved
    )
    pub_checks = (
        *(
            PublishedCheckRow(
                ars="991620000001",
                check_group="sum",
                overview=c.overview,
                check_kind=c.check_kind,
                subject=c.subject,
                fiscal_year=c.fiscal_year,
                printed_value=c.printed_value,
                computed_value=c.computed_value,
                tolerance=c.tolerance,
                status=c.status,
                document_sha256=sha_plan,
                page=c.page,
                source_line=c.source_line,
                note=c.note,
            )
            for c in checks_plan
        ),
        *(
            PublishedCheckRow(
                ars=c.ars,
                check_group="conflict",
                overview="cross_document",
                check_kind="multi_document_fact",
                subject=c.subject,
                fiscal_year=c.fiscal_year,
                printed_value=c.selected_value,
                computed_value=Decimal(c.distinct_count),
                tolerance=None,
                status=c.status,
                document_sha256=None,
                page=None,
                source_line=None,
                note=c.note,
            )
            for c in conflict_checks
        ),
    )
    snapshot = PublishedHoldingsRelease(
        release=ReleaseRow(
            release_id=1,
            dataset_id="beteiligungen",
            label="2026-12-26.1",
            released_at=datetime(2026, 12, 26, 12, 0, tzinfo=UTC),
            licence="CC-BY-4.0",
            ars="991620000001",
            area_name="Stadt Nordhausen-Muster",
        ),
        organisations=pub_orgs,
        relations=pub_rels,
        facts=pub_facts,
        checks=pub_checks,
        sources=(
            SourceRow(
                source_id="nord_holdings",
                title="Beteiligungsübersichten Stadt Nord",
                publisher="Stadt Nordhausen-Muster",
                address="https://nord.example.invalid/finanzen",
                licence="CC-BY-4.0",
            ),
        ),
    )

    # Verify relations readable from BOTH sides across every topology case:
    areas = list_organisation_areas(snapshot)
    assert [a["ars"] for a in areas["areas"]] == ["991620000001"]

    org_list = list_organisations(snapshot, "991620000001")
    assert len(org_list["organisations"]) == 8

    # 1. Company owned by TWO municipalities: readable from verbundwerk, stadt-nord AND stadt-sued!
    verbund = get_organisation(snapshot, "991620000001", "verbundwerk-gmbh")
    assert sorted((r["other"]["key"], r["share_pct"]) for r in verbund["relations"]["held_by"]) == [
        ("stadt-nord", "60"),
        ("stadt-sued", "40"),
    ]
    nord = get_organisation(snapshot, "991620000001", "stadt-nord")
    sued = get_organisation(snapshot, "991620000001", "stadt-sued")
    assert any(r["other"]["key"] == "verbundwerk-gmbh" for r in nord["relations"]["holds"])
    assert any(r["other"]["key"] == "verbundwerk-gmbh" for r in sued["relations"]["holds"])

    # 2. Bavaria state-law labels appear directly in API answers
    aoer = get_organisation(snapshot, "991620000001", "stadtwerke-aoer")
    assert aoer["current"]["kind"] == "public_institution"
    assert aoer["current"]["kind_label_de"] == "Kommunalunternehmen (AöR nach Art. 89 BayGO)"
    assert aoer["relations"]["predecessors"][0]["other"]["key"] == "stadtwerke-eb"
    eb = get_organisation(snapshot, "991620000001", "stadtwerke-eb")
    assert eb["relations"]["successors"][0]["other"]["key"] == "stadtwerke-aoer"
    assert eb["current"]["valid_to"] == "2023-12-31"

    # 3. Subsidiary of a subsidiary: holding -> tochter -> enkel readable from both sides
    tochter = get_organisation(snapshot, "991620000001", "tochter-gmbh")
    assert [r["other"]["key"] for r in tochter["relations"]["held_by"]] == ["holding-gmbh"]
    assert [r["other"]["key"] for r in tochter["relations"]["holds"]] == ["enkel-gmbh"]
    enkel = get_organisation(snapshot, "991620000001", "enkel-gmbh")
    assert [r["other"]["key"] for r in enkel["relations"]["held_by"]] == ["tochter-gmbh"]

    # 4. Conflicting readings both stay readable; actual and plan stay separate
    verbund_facts = {(f["fiscal_year"], f["metric"], f["basis"]): f for f in verbund["facts"]}
    actual_2023 = verbund_facts[(2023, "result", "actual")]
    assert actual_2023["conflict_status"] == "differs"
    assert actual_2023["value"] == "135000"
    assert len(actual_2023["readings"]) == 2
    assert {r["value"] for r in actual_2023["readings"]} == {"135000", "120000"}
    assert (2025, "result", "plan") in verbund_facts

    # 5. Unknown area / organisation raise ProblemError
    with pytest.raises(ProblemError, match="unknown_area"):
        list_organisations(snapshot, "999999999999")
    with pytest.raises(ProblemError, match="unknown_organisation"):
        get_organisation(snapshot, "991620000001", "does-not-exist")

    # 6. Full OpenAPI 3.1 validation & frozen JSON write
    answers = build_frozen_answers(snapshot, spec_path=SPEC_PATH)
    routes = {route for _op, route, _payload in answers}
    assert "/v1/organisations" in routes
    assert "/v1/organisations/991620000001" in routes
    assert "/v1/organisations/991620000001/verbundwerk-gmbh" in routes
    assert "/v1/organisations/991620000001/enkel-gmbh" in routes

    out_dir = tmp_path / "frozen"
    written = freeze_release(snapshot, out_dir, spec_path=SPEC_PATH)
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
    from malenter.instance import load_instance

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
