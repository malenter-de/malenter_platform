"""Unit tests for core.organisation config, validation, alias matching, holdings reading and state labels."""

from __future__ import annotations

from dataclasses import replace as dc_replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import MappingProxyType

import pytest

from haushaltsrecht import SCHLESWIG_HOLSTEIN
from malenter._sandbox_codec import dumps_typed, loads_typed
from malenter.holdings_reading import HoldingsFact, HoldingsReading, HoldingsSumCheck
from malenter.organisations import (
    ORGANISATION_KINDS,
    OrganisationEntry,
    OrganisationError,
    OrganisationRelationEntry,
    OrganisationsConfig,
    load_organisations_config,
    match_printed_organisation,
    normalize_printed_organisation_name,
    validate_organisations_config,
)

pytestmark = pytest.mark.unit


def _base_muni(key: str = "stadt-a", ars: str = "991620000000") -> OrganisationEntry:
    return OrganisationEntry(
        key=key,
        kind="municipality",
        name=f"Gemeinde {key}",
        purpose_de="Selbstverwaltung der Gemeinde.",
        purpose_en="Municipal self-government.",
        seat_ars=ars,
        area_ars=ars,
    )


def _base_co(
    key: str = "werke-gmbh",
    *,
    kind: str = "company",
    valid_from: date | None = None,
    valid_to: date | None = None,
    aliases: tuple[str, ...] = (),
) -> OrganisationEntry:
    return OrganisationEntry(
        key=key,
        register_key="Amtsgericht Musterstadt, HRB 100",
        kind=kind,
        name="Werke GmbH",
        purpose_de="Energieversorgung.",
        purpose_en="Energy supply.",
        seat_ars="991620000000",
        valid_from=valid_from,
        valid_to=valid_to,
        aliases=aliases,
    )


def test_unknown_organisation_kind_raises_sentence() -> None:
    cfg = OrganisationsConfig(
        organisations=(
            _base_muni(),
            _base_co(kind="foundation_unknown"),
        )
    )
    with pytest.raises(OrganisationError, match=r"unknown kind 'foundation_unknown'"):
        validate_organisations_config(cfg)


def test_share_sum_above_100_percent_raises_sentence() -> None:
    cfg = OrganisationsConfig(
        organisations=(
            _base_muni("stadt-a", "991620000001"),
            _base_muni("stadt-b", "991620000002"),
            _base_co("shared-gmbh"),
        ),
        relations=(
            OrganisationRelationEntry(
                holder="stadt-a",
                held="shared-gmbh",
                kind="share",
                share_pct=Decimal("60"),
                valid_from=date(2020, 1, 1),
            ),
            OrganisationRelationEntry(
                holder="stadt-b",
                held="shared-gmbh",
                kind="share",
                share_pct=Decimal("45"),
                valid_from=date(2022, 1, 1),
            ),
        ),
    )
    with pytest.raises(OrganisationError, match=r"sum to 105% \(above 100%\)"):
        validate_organisations_config(cfg)


def test_non_overlapping_100_percent_shares_succeed() -> None:
    """Transferring 100% ownership from one holder to another on adjacent dates is valid."""
    cfg = OrganisationsConfig(
        organisations=(
            _base_muni("stadt-a", "991620000001"),
            _base_muni("stadt-b", "991620000002"),
            _base_co("shared-gmbh"),
        ),
        relations=(
            OrganisationRelationEntry(
                holder="stadt-a",
                held="shared-gmbh",
                kind="share",
                share_pct=Decimal("100"),
                valid_from=date(2020, 1, 1),
                valid_to=date(2023, 12, 31),
            ),
            OrganisationRelationEntry(
                holder="stadt-b",
                held="shared-gmbh",
                kind="share",
                share_pct=Decimal("100"),
                valid_from=date(2024, 1, 1),
            ),
        ),
    )
    validated = validate_organisations_config(cfg)
    assert len(validated.relations) == 2


def test_overlapping_organisation_period_raises_sentence() -> None:
    cfg = OrganisationsConfig(
        organisations=(
            _base_muni(),
            _base_co("werke", valid_from=date(2019, 1, 1), valid_to=date(2023, 12, 31)),
            _base_co(
                "werke",
                kind="public_institution",
                valid_from=date(2023, 6, 1),
                valid_to=None,
            ),
        )
    )
    with pytest.raises(OrganisationError, match=r"overlapping validity periods"):
        validate_organisations_config(cfg)


def test_overlapping_relation_period_raises_sentence() -> None:
    cfg = OrganisationsConfig(
        organisations=(_base_muni(), _base_co("werke")),
        relations=(
            OrganisationRelationEntry(
                holder="stadt-a",
                held="werke",
                kind="share",
                share_pct=Decimal("50"),
                valid_from=date(2020, 1, 1),
                valid_to=date(2024, 12, 31),
            ),
            OrganisationRelationEntry(
                holder="stadt-a",
                held="werke",
                kind="share",
                share_pct=Decimal("50"),
                valid_from=date(2024, 1, 1),
            ),
        ),
    )
    with pytest.raises(OrganisationError, match=r"overlapping validity periods"):
        validate_organisations_config(cfg)


def test_missing_holder_raises_sentence() -> None:
    cfg = OrganisationsConfig(
        organisations=(_base_muni(), _base_co("werke")),
        relations=(
            OrganisationRelationEntry(
                holder="nonexistent-holder",
                held="werke",
                kind="share",
                share_pct=Decimal("50"),
            ),
        ),
    )
    with pytest.raises(
        OrganisationError, match=r"names holder 'nonexistent-holder', which does not exist"
    ):
        validate_organisations_config(cfg)


def test_toml_load_and_printed_name_matching(tmp_path: Path) -> None:
    toml_path = tmp_path / "organisations.toml"
    toml_path.write_text(
        """
[[organisations]]
key = "stadt-muster"
kind = "municipality"
name = "Stadt Musterstadt"
purpose_de = "Selbstverwaltung."
purpose_en = "Self-government."
seat_ars = "991620000001"

[[organisations]]
key = "stadtwerke-aoer"
register_key = "Amtsgericht Musterstadt, HRA 42"
kind = "public_institution"
name = "Stadtwerke Musterstadt AöR"
purpose_de = "Wasserversorgung."
purpose_en = "Water supply."
seat_ars = "991620000001"
aliases = ["Stadtwerke AÖR", "Stadtwerke Musterstadt AÖR"]

[[relations]]
holder = "stadt-muster"
held = "stadtwerke-aoer"
kind = "share"
share_pct = "100"
capital_eur = 1000000
valid_from = "2020-01-01"
source = "Haushaltsplan 2026, S. 70"
""",
        encoding="utf-8",
    )
    cfg = load_organisations_config(toml_path)
    assert len(cfg.organisations) == 2
    assert len(cfg.relations) == 1
    assert normalize_printed_organisation_name("1) Stadtwerke AÖR **") == "stadtwerke aör"
    matched = match_printed_organisation(cfg, "1) Stadtwerke Musterstadt AÖR 2)")
    assert matched.key == "stadtwerke-aoer"

    with pytest.raises(OrganisationError, match=r"matches no organisation"):
        match_printed_organisation(cfg, "Unbekannte Gesellschaft mbH")


def test_neutral_kinds_labeled_differently_by_another_state_profile() -> None:
    """Requirement 3: neutral codes get state-law labels from the handed StateProfile."""
    bavaria_profile = dc_replace(
        SCHLESWIG_HOLSTEIN,
        code="BY",
        name_de="Bayern",
        name_en="Bavaria",
        organisation_kind_labels_de=MappingProxyType(
            {
                "municipality": "Gemeinde (BayGO)",
                "municipal_enterprise": "Eigenbetrieb nach Art. 88 GO",
                "public_institution": "Kommunalunternehmen nach Art. 89 GO",
                "company": "Unternehmen in Privatrechtsform",
                "cooperative": "Eingetragene Genossenschaft",
                "special_purpose_association": "Zweckverband (KommZG)",
                "special_fund": "Sondervermögen (Art. 88 GO)",
            }
        ),
        organisation_kind_labels_en=MappingProxyType(
            {
                "municipality": "Municipality (Bavaria)",
                "municipal_enterprise": "Municipal enterprise (Art. 88 BayGO)",
                "public_institution": "Public-law municipal enterprise (Art. 89 BayGO)",
                "company": "Private-law company",
                "cooperative": "Cooperative",
                "special_purpose_association": "Special-purpose association (KommZG)",
                "special_fund": "Special fund",
            }
        ),
    )

    for kind in ORGANISATION_KINDS:
        assert SCHLESWIG_HOLSTEIN.organisation_kind_label(kind, lang="de")
        assert SCHLESWIG_HOLSTEIN.organisation_kind_label(kind, lang="en")
        assert bavaria_profile.organisation_kind_label(kind, lang="de")
        assert bavaria_profile.organisation_kind_label(kind, lang="en")

    assert "§ 106a GO" in SCHLESWIG_HOLSTEIN.organisation_kind_label(
        "public_institution", lang="de"
    )
    assert "Art. 89 GO" in bavaria_profile.organisation_kind_label("public_institution", lang="de")


def test_l4_state_profile_defaults_do_not_silently_inherit_sh_labels_or_form() -> None:
    """LOW-4: StateProfile defaults must be empty/None rather than silently copying SH rules."""
    from dataclasses import fields

    from haushaltsrecht import StateProfile

    by_name = {f.name: f for f in fields(StateProfile)}
    assert by_name["organisation_kind_labels_de"].default == MappingProxyType({})
    assert by_name["organisation_kind_labels_en"].default == MappingProxyType({})
    assert by_name["holdings_overview_form"].default is None

    unlabelled = dc_replace(
        SCHLESWIG_HOLSTEIN,
        code="XX",
        organisation_kind_labels_de=MappingProxyType({}),
        organisation_kind_labels_en=MappingProxyType({}),
        holdings_overview_form=None,
    )
    with pytest.raises(ValueError, match="XX"):
        unlabelled.organisation_kind_label("public_institution", lang="de")


def test_holdings_reading_evidence_invariant_and_sandbox_codec_roundtrip() -> None:
    fact = HoldingsFact(
        printed_name="Stadtwerke AöR",
        section="IV. Kommunalunternehmen",
        fiscal_year=2025,
        metric="loans",
        basis="plan",
        value=Decimal("6784000"),
        unit="EUR",
        precision_eur=1000,
        overview="nr15_loans",
        page=72,
    )
    chk = HoldingsSumCheck(
        overview="nr17_total_debt",
        check_kind="total_debt_i",
        subject="2026",
        fiscal_year=2026,
        printed_value=Decimal("50000000"),
        computed_value=Decimal("49990000"),
        tolerance=Decimal("25000"),
        status="rounding",
        page=74,
        note="Mio. EUR rounding",
    )
    reading = HoldingsReading(
        document_kind="budget_plan",
        document_year=2026,
        facts=(fact,),
        sum_checks=(chk,),
        pages=100,
    )
    encoded = dumps_typed(reading)
    decoded = loads_typed(encoded, HoldingsReading)
    assert decoded == reading

    with pytest.raises(ValueError, match="exactly one of page or source_line"):
        HoldingsFact(
            printed_name="Stadtwerke AöR",
            section=None,
            fiscal_year=2025,
            metric="loans",
            basis="plan",
            value=Decimal("1000"),
            unit="EUR",
            precision_eur=1000,
            overview="nr15_loans",
            page=1,
            source_line=1,
        )


def test_r4_l2_unknown_keys_in_organisations_toml_are_refused(tmp_path: Path) -> None:
    """R4 LOW-2: unknown keys at top level, [[organisations]], or [[relations]] raise OrganisationError."""
    bad_org_key = tmp_path / "bad_org.toml"
    bad_org_key.write_text(
        """
[[organisations]]
key = "stadt-a"
kind = "municipality"
name = "Gemeinde A"
purpose_de = "Selbstverwaltung."
purpose_en = "Self-government."
area_ars = "991620000001"
vaild_to = "2023-12-31"
""",
        encoding="utf-8",
    )
    with pytest.raises(OrganisationError, match=r"unknown key.*vaild_to"):
        load_organisations_config(bad_org_key)

    bad_rel_key = tmp_path / "bad_rel.toml"
    bad_rel_key.write_text(
        """
[[organisations]]
key = "stadt-a"
kind = "municipality"
name = "Gemeinde A"
purpose_de = "Selbstverwaltung."
purpose_en = "Self-government."
area_ars = "991620000001"

[[organisations]]
key = "werke-gmbh"
kind = "company"
name = "Werke GmbH"
purpose_de = "Energie."
purpose_en = "Energy."

[[relations]]
holder = "stadt-a"
held = "werke-gmbh"
kind = "share"
share = 150
""",
        encoding="utf-8",
    )
    with pytest.raises(OrganisationError, match=r"unknown key.*share"):
        load_organisations_config(bad_rel_key)


def test_r4_l2_relation_outside_party_periods_negative_capital_and_successor_cycle() -> None:
    """R4 LOW-2: relation outside periods, negative capital, successor cycle, and missing held are refused."""
    cfg_outside = OrganisationsConfig(
        organisations=(
            _base_muni("stadt-a", "991620000001"),
            _base_co("old-holding", valid_to=date(2020, 12, 31)),
            _base_co("sub-gmbh"),
        ),
        relations=(
            OrganisationRelationEntry(
                holder="old-holding",
                held="sub-gmbh",
                kind="share",
                share_pct=Decimal("100"),
                valid_from=date(2021, 1, 1),
            ),
        ),
    )
    with pytest.raises(OrganisationError, match=r"period|validity|outside"):
        validate_organisations_config(cfg_outside)

    cfg_neg_cap = OrganisationsConfig(
        organisations=(_base_muni(), _base_co()),
        relations=(
            OrganisationRelationEntry(
                holder="stadt-a",
                held="werke-gmbh",
                kind="share",
                share_pct=Decimal("100"),
                capital_eur=-1000,
            ),
        ),
    )
    with pytest.raises(OrganisationError, match=r"capital_eur.*negative|>= 0"):
        validate_organisations_config(cfg_neg_cap)

    cfg_cycle = OrganisationsConfig(
        organisations=(
            _base_muni(),
            _base_co("org-a", valid_to=date(2022, 12, 31)),
            _base_co("org-b", valid_from=date(2023, 1, 1)),
        ),
        relations=(
            OrganisationRelationEntry(
                holder="org-a", held="org-b", kind="successor", valid_from=date(2023, 1, 1)
            ),
            OrganisationRelationEntry(
                holder="org-b", held="org-a", kind="successor", valid_from=date(2022, 1, 1)
            ),
        ),
    )
    with pytest.raises(OrganisationError, match=r"successor.*cycle|cycle"):
        validate_organisations_config(cfg_cycle)

    cfg_missing_held = OrganisationsConfig(
        organisations=(_base_muni(),),
        relations=(
            OrganisationRelationEntry(
                holder="stadt-a", held="does-not-exist", kind="share", share_pct=Decimal("50")
            ),
        ),
    )
    with pytest.raises(
        OrganisationError, match=r"held organisation 'does-not-exist'.*does not exist"
    ):
        validate_organisations_config(cfg_missing_held)


def test_r4_l2_three_equal_rounded_third_shares_are_accepted() -> None:
    """R4 LOW-2: three shares of 33.3334% (sum 100.0002%) are accepted within rounding tolerance."""
    cfg = OrganisationsConfig(
        organisations=(
            _base_muni("stadt-a", "991620000001"),
            _base_muni("stadt-b", "991620000002"),
            _base_muni("stadt-c", "991620000003"),
            _base_co("shared-gmbh"),
        ),
        relations=(
            OrganisationRelationEntry(
                holder="stadt-a", held="shared-gmbh", kind="share", share_pct=Decimal("33.3334")
            ),
            OrganisationRelationEntry(
                holder="stadt-b", held="shared-gmbh", kind="share", share_pct=Decimal("33.3334")
            ),
            OrganisationRelationEntry(
                holder="stadt-c", held="shared-gmbh", kind="share", share_pct=Decimal("33.3334")
            ),
        ),
    )
    validated = validate_organisations_config(cfg)
    assert len(validated.relations) == 3


def test_r4_m3_validity_period_disambiguates_printed_name_across_conversion() -> None:
    """R4 MED-3 (m2a): fiscal_year resolves an alias claimed by predecessor and successor in adjacent periods."""
    cfg = OrganisationsConfig(
        organisations=(
            _base_muni(),
            _base_co(
                "stadtwerke-eb",
                kind="municipal_enterprise",
                valid_to=date(2023, 12, 31),
                aliases=("Stadtwerke",),
            ),
            _base_co(
                "stadtwerke-aoer",
                kind="public_institution",
                valid_from=date(2024, 1, 1),
                aliases=("Stadtwerke",),
            ),
        )
    )
    validate_organisations_config(cfg)
    assert match_printed_organisation(cfg, "Stadtwerke", fiscal_year=2023).key == "stadtwerke-eb"
    assert match_printed_organisation(cfg, "Stadtwerke", fiscal_year=2024).key == "stadtwerke-aoer"
