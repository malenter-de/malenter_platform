"""Unit tests for election-day state prefix resolution and former-key DB/check paths."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from malenter.instance import AreaConfig, FormerAreaKey, SourceHeader
from wahlen.answers import get_election, prepare_wahlen_data
from wahlen.checks import run_election_checks
from wahlen.db_read import read_election_inputs_from_db
from wahlen.instance import (
    ElectionDecl,
    ElectionsInstanceConfig,
    ElectionSourceDecl,
)
from wahlen.load import load_election_input
from wahlen.load_source import PublisherSourceConfig
from wahlen.model import (
    AreaKeyNotFoundError,
    BilingualText,
    ContestRow,
    ElectionInput,
    NoteRow,
    OptionRow,
    SourceMeta,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)
from wahlen.parties import load_party_registry
from wahlen.places import PlaceDef, PlacePeriod, PlacesConfig
from wahlen.references import (
    ReferenceAreaDef,
    ReferenceBasisInput,
    ReferenceContestInput,
    ReferenceOptionInput,
    ReferenceTotalInput,
)

pytestmark = pytest.mark.unit


def _make_alliance_election(
    slug: str,
    *,
    election_date: date,
    unit_area_key: str,
    source_id: str,
) -> ElectionInput:
    return ElectionInput(
        slug=slug,
        kind="federal",
        election_date=election_date,
        round=1,
        title=BilingualText(de=f"Wahl {slug}", en=f"Election {slug}"),
        result_status="final",
        contests=(
            ContestRow(
                kind="second_vote",
                position=1,
                options=(
                    OptionRow(1, "list", "CDU/CSU", "CDU/CSU", "CDU/CSU"),
                    OptionRow(2, "list", "SPD", "SPD", "SPD"),
                ),
            ),
        ),
        units=(
            UnitRow(
                area_key=unit_area_key,
                number="001",
                printed_name="Wahlbezirk 1",
                kind="ballot_box",
                postal_mode="included",
                source_ref=f"{slug}.csv:line 2",
                contests=(
                    UnitContestRow(
                        contest_kind="second_vote",
                        contest_position=1,
                        turnout=TurnoutRow(entitled=300, voters=202, invalid=2, valid=200),
                        votes=(VoteRow(1, votes=110), VoteRow(2, votes=90)),
                    ),
                ),
            ),
        ),
        printed_totals=(),
        notes=(),
        sources=(
            SourceMeta(
                id=source_id,
                publisher="Wahlamt",
                title=f"Datei {slug}",
                official_url=f"https://example.invalid/{slug}.zip",
                sha256=(source_id.encode("utf-8").hex() * 8)[:64],
                retrieved_on=date(2026, 12, 25),
                licence="DL-DE-BY-2.0",
                channel="official",
                role="primary",
            ),
        ),
    )


def test_state_prefix_follows_election_day_key_for_alliance_mapping(
    helpers: Any,
) -> None:
    """When a former key carries another state prefix, CDU/CSU resolves per election date."""
    area = AreaConfig(
        ars="039990016016",
        name="Grenzbach",
        level="municipality",
        former_keys=(
            FormerAreaKey(
                ars="099990012012",
                valid_to=date(2016, 10, 31),
                evidence="Länderwechsel im Test.",
                evidence_en="State border change in test.",
            ),
        ),
    )
    el_before = _make_alliance_election(
        "bundestagswahl-2013",
        election_date=date(2013, 9, 22),
        unit_area_key="099990012012",
        source_id="src13",
    )
    el_after = _make_alliance_election(
        "bundestagswahl-2017",
        election_date=date(2017, 9, 24),
        unit_area_key="039990016016",
        source_id="src17",
    )

    prepared = prepare_wahlen_data(
        release=helpers.test_release,
        area=area,
        elections=(el_before, el_after),
        places_config=PlacesConfig(
            places=(
                PlaceDef(
                    slug="ort",
                    name="Grenzbach",
                    periods=(
                        PlacePeriod(
                            from_date=date(2010, 1, 1),
                            to_date=None,
                            numbers=("001",),
                            evidence=BilingualText(de="Register.", en="Register."),
                            comparable_with_next=True,
                            break_reason=None,
                        ),
                    ),
                ),
            ),
            unresolved=(),
        ),
        party_registry=load_party_registry(),
    )

    ans_13 = get_election(prepared, area.ars, "bundestagswahl-2013")
    ans_17 = get_election(prepared, area.ars, "bundestagswahl-2017")
    keys_13 = [opt["party_key"] for opt in ans_13["result"][0]["options"]]
    keys_17 = [opt["party_key"] for opt in ans_17["result"][0]["options"]]
    assert keys_13 == ["csu", "spd"]
    assert keys_17 == ["cdu", "spd"]


def test_db_load_and_read_back_resolve_state_references_by_election_day_prefix(
    tmp_path: Path,
    fake_wahlen_conn_factory: Any,
) -> None:
    """State references loaded under a former state prefix are read back with ``area=cfg.area``."""
    area = AreaConfig(
        ars="039990016016",
        name="Grenzbach",
        level="municipality",
        former_keys=(
            FormerAreaKey(
                ars="099990012012",
                valid_to=date(2016, 10, 31),
                evidence="Länderwechsel im Test.",
                evidence_en="State border change in test.",
            ),
        ),
    )
    el_before = _make_alliance_election(
        "landtagswahl-2013",
        election_date=date(2013, 9, 15),
        unit_area_key="099990012012",
        source_id="src-ltw-13",
    )
    sha13 = el_before.sources[0].sha256
    bavaria_ref = ReferenceTotalInput(
        area=ReferenceAreaDef(
            level="state",
            key="090000000000",
            name=BilingualText(de="Bayern", en="Bavaria"),
            prefix="09",
        ),
        election_kind="state",
        election_date=date(2013, 9, 15),
        round=1,
        source_key="src-ltw-13",
        sha256=sha13,
        result_status="final",
        contests=(
            ReferenceContestInput(
                contest_kind="second_vote",
                contest_position=1,
                bases=(
                    ReferenceBasisInput(
                        basis="all",
                        districts=10,
                        entitled=3000,
                        entitled_with_card=300,
                        voters=2020,
                        voters_with_card=250,
                        invalid=20,
                        valid=2000,
                        options=(
                            ReferenceOptionInput(1, "CDU/CSU", "CDU/CSU", "list", 1100),
                            ReferenceOptionInput(2, "SPD", "SPD", "list", 900),
                        ),
                    ),
                ),
            ),
        ),
        filename="ltw13.xlsx",
    )
    el_state = ElectionInput(
        slug=el_before.slug,
        kind="state",
        election_date=el_before.election_date,
        round=1,
        title=el_before.title,
        result_status="final",
        contests=el_before.contests,
        units=el_before.units,
        printed_totals=(),
        notes=(),
        sources=el_before.sources,
        references=(bavaria_ref,),
    )
    src_decl = ElectionSourceDecl(
        meta=el_before.sources[0],
        format="state_workbook",
        file="ltw13.xlsx",
    )
    elec_decl = ElectionDecl(
        slug="landtagswahl-2013",
        kind="state",
        election_date=date(2013, 9, 15),
        round=1,
        title=el_before.title,
        sources=(src_decl,),
    )
    cfg = ElectionsInstanceConfig(
        root=tmp_path,
        area=area,
        licence="CC-BY-4.0",
        elections=(elec_decl,),
        places=PlacesConfig(
            places=(
                PlaceDef(
                    slug="ort",
                    name="Grenzbach",
                    periods=(
                        PlacePeriod(
                            from_date=date(2010, 1, 1),
                            to_date=None,
                            numbers=("001",),
                            evidence=BilingualText(de="Register.", en="Register."),
                            comparable_with_next=True,
                            break_reason=None,
                        ),
                    ),
                ),
            ),
            unresolved=(),
        ),
        parties=load_party_registry(),
        gaps=(),
        accepted_checks=(),
    )
    pub = PublisherSourceConfig(
        toml_path=tmp_path / "sources" / "pub.toml",
        header=SourceHeader(
            id="pub",
            title="Wahlamt",
            publisher="Wahlamt",
            address="https://example.invalid/pub",
            licence="DL-DE-BY-2.0",
            terms=None,
        ),
    )

    conn = fake_wahlen_conn_factory()
    res = load_election_input(
        conn,
        el_state,
        cfg=cfg,
        publisher_source=pub,
        source_decl=src_decl,
        filename="ltw13.xlsx",
        sha256=sha13,
        file_bytes=1024,
        fetched_at="2026-12-25",
    )
    assert res.action == "inserted"

    # Reading back with area=cfg.area resolves the election-day prefix (09) and returns Bavaria.
    loaded_inputs = read_election_inputs_from_db(conn, ars=area.ars, area=area)
    assert len(loaded_inputs) == 1
    assert [r.area.key for r in loaded_inputs[0].references] == ["090000000000"]


def test_missing_key_on_second_source_raises_area_key_not_found(helpers: Any) -> None:
    """A ``key_not_found`` note on a second source stops checks with AreaKeyNotFoundError."""
    sec = helpers.make_election(
        "bundestagswahl-2013",
        election_date=date(2013, 9, 22),
        notes=(
            NoteRow(
                code="key_not_found",
                message="Official key '990790016016' matched no rows in second.xlsx",
            ),
        ),
    )
    primary = helpers.make_election(
        "bundestagswahl-2013",
        election_date=date(2013, 9, 22),
        units=(helpers.make_unit("001"),),
        second_source=sec,
    )
    with pytest.raises(AreaKeyNotFoundError) as exc_info:
        run_election_checks(
            primary,
            places_config=PlacesConfig(
                places=(
                    PlaceDef(
                        slug="ort",
                        name="Grenzbach",
                        periods=(
                            PlacePeriod(
                                from_date=date(2010, 1, 1),
                                to_date=None,
                                numbers=("001",),
                                evidence=BilingualText(de="Register.", en="Register."),
                                comparable_with_next=True,
                                break_reason=None,
                            ),
                        ),
                    ),
                ),
                unresolved=(),
            ),
            party_registry=load_party_registry(),
        )
    msg = str(exc_info.value)
    assert "990790016016" in msg
    assert "second.xlsx" in msg
    assert "bundestagswahl-2013" in msg
    assert "2013-09-22" in msg
    assert "[[area.former_keys]]" in msg
