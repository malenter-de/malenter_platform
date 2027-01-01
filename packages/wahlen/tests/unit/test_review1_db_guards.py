"""Unit guard tests for ``load.py`` and ``_release_verify.py`` state/date party scoping (Review 1 Finding 11)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from malenter.instance import AreaConfig, SourceHeader
from wahlen._release_verify import verify_loaded_matches_instance
from wahlen.instance import ElectionDecl, ElectionsInstanceConfig, ElectionSourceDecl
from wahlen.load import load_election_input
from wahlen.load_source import PublisherSourceConfig
from wahlen.model import (
    BilingualText,
    ContestRow,
    ElectionInput,
    OptionRow,
    SourceMeta,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)
from wahlen.parties import load_party_registry
from wahlen.places import parse_places_config

pytestmark = pytest.mark.unit


def _bavaria_1990_fixture() -> tuple[AreaConfig, SourceMeta, ElectionInput]:
    bavaria = AreaConfig(ars="091620000000", name="Musterstadt", level="municipality")
    src_meta = SourceMeta(
        id="bwl-1990",
        title="Source bwl-1990",
        publisher="Test Returning Officer",
        official_url="https://example.invalid/file.zip",
        sha256="a" * 64,
        retrieved_on=date(2026, 12, 25),
        licence="dl-de/by-2-0",
        channel="official",
        role="primary",
    )
    el = ElectionInput(
        slug="bundestagswahl-1990",
        kind="federal",
        election_date=date(1990, 12, 2),
        round=1,
        title=BilingualText(de="BTW 1990", en="BTW 1990"),
        result_status="final",
        contests=(
            ContestRow(
                "second_vote",
                1,
                (
                    OptionRow(1, "list", "CDU/CSU", "CDU/CSU", "CDU/CSU"),
                    OptionRow(2, "list", "DIE GRAUEN", "DIE GRAUEN", "DIE GRAUEN"),
                ),
            ),
        ),
        units=(),
        printed_totals=(
            UnitRow(
                area_key=bavaria.ars,
                kind="total",
                postal_mode="included",
                number="",
                printed_name="Total",
                source_ref="btw90.csv:2",
                contests=(
                    UnitContestRow(
                        "second_vote",
                        1,
                        TurnoutRow(entitled=100, voters=80, invalid=0, valid=80),
                        (VoteRow(1, 70), VoteRow(2, 10)),
                    ),
                ),
            ),
        ),
        notes=(),
        sources=(src_meta,),
    )
    return bavaria, src_meta, el


def test_verify_loaded_matches_instance_uses_state_prefix_and_date() -> None:
    """Finding 11: _release_verify passes state_prefix and election_date when verifying stored options."""
    reg = load_party_registry()
    bavaria, _src, el = _bavaria_1990_fixture()
    places = parse_places_config({"place": []}, Path("places.toml"))
    cfg = ElectionsInstanceConfig(
        root=Path("instances/muster"),
        area=bavaria,
        licence="CC-BY-4.0",
        elections=(),
        places=places,
        parties=reg,
        gaps=(),
        accepted_checks=(),
    )
    csu = reg.parties_by_key["csu"]
    graue = reg.parties_by_key["graue"]
    loaded_by_table = {
        "places": (),
        "elections": ((1, el.slug, el.kind, el.election_date, 1, "BTW", "BTW", None, None, None),),
        "units": (),
        "options": (
            (
                1,
                el.slug,
                "second_vote",
                1,
                None,
                None,
                None,
                1,
                "list",
                "CDU/CSU",
                "CDU/CSU",
                "CDU/CSU",
                csu.key,
                csu.name,
                csu.short_name,
                csu.kind,
                csu.successor_of,
            ),
            (
                2,
                el.slug,
                "second_vote",
                1,
                None,
                None,
                None,
                2,
                "list",
                "DIE GRAUEN",
                "DIE GRAUEN",
                "DIE GRAUEN",
                graue.key,
                graue.name,
                graue.short_name,
                graue.kind,
                graue.successor_of,
            ),
        ),
    }
    verify_loaded_matches_instance(
        cfg=cfg,
        inputs=(el,),
        loaded_by_table=loaded_by_table,
        active_by_slug={el.slug: {("second_vote", 1): frozenset({1, 2})}},
    )


def test_load_election_input_uses_state_prefix_for_cdu_csu(
    fake_wahlen_conn_factory: Any,
) -> None:
    """Finding 11: load_election_input resolves CDU/CSU using cfg.area.ars[:2] (csu in Bavaria)."""
    reg = load_party_registry()
    bavaria, src_meta, el = _bavaria_1990_fixture()
    places = parse_places_config({"place": []}, Path("places.toml"))
    src_decl = ElectionSourceDecl(
        meta=src_meta,
        format="federal_zip",
        file="bundestag-1990/btw90_wbz.zip",
        archive="bundeswahlleiterin",
    )
    el_decl = ElectionDecl(
        slug="bundestagswahl-1990",
        kind="federal",
        election_date=date(1990, 12, 2),
        round=1,
        title=BilingualText(de="BTW 1990", en="BTW 1990"),
        sources=(src_decl,),
    )
    cfg = ElectionsInstanceConfig(
        root=Path("instances/muster"),
        area=bavaria,
        licence="CC-BY-4.0",
        elections=(el_decl,),
        places=places,
        parties=reg,
        gaps=(),
        accepted_checks=(),
    )
    pub = PublisherSourceConfig(
        toml_path=Path("sources/wahlen_bundeswahlleiterin.toml"),
        header=SourceHeader(
            id="wahlen_bundeswahlleiterin",
            title="Bundeswahlleiterin",
            publisher=src_meta.publisher,
            address="https://example.invalid",
            licence="dl-de/by-2-0",
            terms=None,
        ),
        archive="bundeswahlleiterin",
    )
    conn = fake_wahlen_conn_factory()
    res = load_election_input(
        conn,
        el,
        cfg=cfg,
        publisher_source=pub,
        source_decl=src_decl,
        filename="btw90_wbz.zip",
        sha256=src_meta.sha256,
        file_bytes=1234,
        fetched_at=date(2026, 12, 25),
    )
    assert res.action == "inserted"
    assert {conn.parties[opt["party_id"]]["key"] for opt in conn.options} == {"csu", "graue"}
