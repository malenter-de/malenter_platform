"""Integration tests (Req. 10 & 13) for an invented two-state country and two municipalities.

Covers:
- An invented country (``900000000000``) of two states (``91``, ``92``)
- An alliance (``union``: ``partei-a`` in state 91 + ``partei-b`` in state 92 -> ``A/B``)
- A party standing in state 91 only (``nur-nord``)
- A district omitting a figure (``None`` in reference, never smaller)
- A place with pooled postal votes (``ballot_box`` compared only with ``ballot_box``)
- A local election with no reference (``references == []`` + bilingual ``references_reason``)
- Two municipalities sharing the same ``wahlen.reference_load`` row in one database
- Byte-for-byte parity between file-based freeze and database freeze
- Release folder containing ``reference_turnout.csv`` and ``references.csv``
- Full OpenAPI 0.2.0 contract validation on every answer
"""

from __future__ import annotations

import csv
import importlib.util
import json
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from election_files import total_federal_zip
from malenter.freeze import load_contract_validator
from malenter.instance import AreaConfig, load_instance
from wahlen.answers import get_election, get_history, get_place, prepare_wahlen_data
from wahlen.db_read import freeze_from_db
from wahlen.freeze import DEFAULT_SPEC_PATH, freeze_instance, freeze_prepared_data
from wahlen.instance import load_elections_instance
from wahlen.load import load_election_input
from wahlen.load_source import load_publisher_source
from wahlen.model import (
    BilingualText,
    ContestRow,
    ElectionInput,
    OptionRow,
    ReleaseMeta,
    SourceMeta,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)
from wahlen.parties import PartyAlliance, PartyIdentity, build_party_registry
from wahlen.places import PlaceDef, PlacePeriod, PlacesConfig
from wahlen.references import (
    ElectionKindReferenceRule,
    OfficialExpectedTotal,
    ReferenceAreaDef,
    ReferenceRegistry,
    area_totals_to_reference_input,
)
from wahlen.release import release

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[4]

_HEADER_BTW25 = (
    "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;Wahlbezirk;Bezirksart;"
    "Wahlberechtigte (A);Wahlberechtigte ohne Sperrvermerk (A1);"
    "Wahlberechtigte mit Sperrvermerk (A2);Wahlberechtigte nach § 25 Abs. 2 BWO (A3);"
    "Wählende (B);Wählende mit Wahlschein (B1);"
    "Ungültige - Erststimmen;Gültige - Erststimmen;"
    "Partei A - Erststimmen;Partei B - Erststimmen;Nur Nord - Erststimmen;Sonst - Erststimmen;"
    "Ungültige - Zweitstimmen;Gültige - Zweitstimmen;"
    "Partei A - Zweitstimmen;Partei B - Zweitstimmen;Nur Nord - Zweitstimmen;Sonst - Zweitstimmen"
)


def _load_fake_release_conn() -> type[Any]:
    path = Path(__file__).resolve().parents[1] / "fake_wahlen_release_db.py"
    spec = importlib.util.spec_from_file_location("_wahlen_fake_rel_ref_test", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod.FakeWahlenReleaseConn


def _invented_registry() -> tuple[ReferenceRegistry, Any]:
    country = ReferenceAreaDef(
        level="country",
        key="900000000000",
        name=BilingualText(de="Testrepublik", en="Test Republic"),
    )
    st91 = ReferenceAreaDef(
        level="state",
        key="910000000000",
        name=BilingualText(de="Nordland", en="Northland"),
        prefix="91",
    )
    st92 = ReferenceAreaDef(
        level="state",
        key="920000000000",
        name=BilingualText(de="Südland", en="Southland"),
        prefix="92",
    )
    ref_reg = ReferenceRegistry(
        country=country,
        states_by_prefix={"91": st91, "92": st92},
        rules_by_kind={
            "federal": ElectionKindReferenceRule(level="country"),
            "municipal_council": ElectionKindReferenceRule(
                level="none",
                reason=BilingualText(
                    de="Für eine Gemeindewahl gibt es kein Ergebnis für ganz Deutschland: Jede Gemeinde wählt ihre eigene Vertretung.",
                    en="There is no nationwide result for a municipal council election: each municipality elects its own council.",
                ),
            ),
        },
    )
    party_reg = build_party_registry(
        [
            PartyIdentity("partei-a", "A", "Partei A", "party", ("Partei A", "A")),
            PartyIdentity("partei-b", "B", "Partei B", "party", ("Partei B", "B")),
            PartyIdentity("nur-nord", "NN", "Nur Nord", "party", ("Nur Nord", "NN")),
            PartyIdentity("sonst", "SO", "Sonst", "party", ("Sonst", "SO")),
        ],
        alliances=[
            PartyAlliance(
                key="union",
                printed_short="A/B",
                name="Partei A / Partei B",
                members=("partei-a", "partei-b"),
                reason=BilingualText(
                    de="Partei A und Partei B treten nie im selben Land an und werden im Vergleich zusammen als A/B gezählt.",
                    en="Party A and Party B never stand in the same state and are counted together as A/B in comparisons.",
                ),
            )
        ],
    )
    return ref_reg, party_reg


def test_invented_two_state_country_basis_alliance_missing_figure_and_local_election(
    tmp_path: Path,
    helpers: Any,
) -> None:
    """End-to-end check of basis separation, alliance, single-state party, missing figure, and local election."""
    ref_reg, party_reg = _invented_registry()

    # Build a two-state federal ZIP where:
    # - Municipality 910010001001 (in state 91) has 2 ballot-box districts (place "norddorf" has pooled postal!) + 1 postal district
    # - State 92 has 1 ballot-box district + 1 postal district, where Partei B stands and Nur Nord gets 0
    # - Second election (2029) has a missing option vote in state 92 (Partei B omitted -> union total is None!)
    csv_2025 = "\n".join(
        [
            "Bundestagswahl 2025",
            _HEADER_BTW25,
            # State 91 (Partei A & Nur Nord stand, Partei B = 0)
            "1;91;0;01;0001;001;001;0;400;300;100;0;200;4;0;200;100;0;60;40;0;200;100;0;60;40",
            "1;91;0;01;0001;001;901;5;0;0;0;0;100;100;0;100;30;0;50;20;0;100;30;0;50;20",
            # State 92 (Partei B stands, Partei A = 0, Nur Nord = 0)
            "2;92;0;01;0001;001;001;0;500;400;100;0;300;6;0;300;0;180;0;120;0;300;0;180;0;120",
            "2;92;0;01;0001;001;901;5;0;0;0;0;100;100;0;100;0;40;0;60;0;100;0;40;0;60",
        ]
    )
    zp_2025 = tmp_path / "btw25.zip"
    sha_2025 = helpers.write_federal_zip(
        zp_2025, csv_member="btw25_wbz_ergebnisse.csv", csv_text=csv_2025
    )

    csv_2029_missing = "\n".join(
        [
            "Bundestagswahl 2029",
            _HEADER_BTW25,
            "1;91;0;01;0001;001;001;0;400;300;100;0;200;4;0;200;110;0;50;40;0;200;110;0;50;40",
            "1;91;0;01;0001;001;901;5;0;0;0;0;100;100;0;100;40;0;40;20;0;100;40;0;40;20",
            # State 92 ballot box omits Partei B vote (present sum 120 < valid 300 -> missing!)
            "2;92;0;01;0001;001;001;0;;400;100;0;300;6;0;300;0;;0;120;0;300;0;;0;120",
            "2;92;0;01;0001;001;901;5;0;0;0;0;100;100;0;100;0;40;0;60;0;100;0;40;0;60",
        ]
    )
    zp_2029 = tmp_path / "btw29.zip"
    sha_2029 = helpers.write_federal_zip(
        zp_2029, csv_member="btw29_wbz_ergebnisse.csv", csv_text=csv_2029_missing
    )

    tot_2025 = total_federal_zip(zp_2025)
    tot_2025_st91 = total_federal_zip(zp_2025, area_key_prefix="91")
    tot_2029 = total_federal_zip(zp_2029)

    ref_2025 = area_totals_to_reference_input(
        tot_2025,
        area=ref_reg.country,
        election_kind="federal",
        election_date=date(2025, 2, 23),
        round_no=1,
        source_key="src-2025",
        party_registry=party_reg,
    )
    ref_2029 = area_totals_to_reference_input(
        tot_2029,
        area=ref_reg.country,
        election_kind="federal",
        election_date=date(2029, 9, 23),
        round_no=1,
        source_key="src-2029",
        party_registry=party_reg,
    )
    # Single-state total (state 91): only Partei A stands -> alliance MUST NOT activate!
    ref_st91 = area_totals_to_reference_input(
        tot_2025_st91,
        area=ref_reg.states_by_prefix["91"],
        election_kind="federal",
        election_date=date(2025, 2, 23),
        round_no=1,
        source_key="src-2025",
        party_registry=party_reg,
    )

    from election_files import read_federal_zip
    from wahlen.model import reading_to_election_input

    def _make_source(sid: str, sha: str) -> SourceMeta:
        return SourceMeta(
            id=sid,
            publisher="Test Office",
            title=sid,
            official_url=f"https://example.invalid/{sid}",
            sha256=sha,
            retrieved_on=date(2026, 12, 28),
            licence="CC-BY-4.0",
            channel="official",
            role="primary",
        )

    el_2025_base = reading_to_election_input(
        read_federal_zip(zp_2025, key="910010001001"),
        slug="bundestagswahl-2025",
        kind="federal",
        election_date=date(2025, 2, 23),
        round_no=1,
        title=BilingualText(de="Bundestagswahl 2025", en="Federal election 2025"),
        sources=(_make_source("src-2025", sha_2025),),
    )
    el_2025 = ElectionInput(**{**el_2025_base.__dict__, "references": (ref_2025, ref_st91)})

    el_2029_base = reading_to_election_input(
        read_federal_zip(zp_2029, key="910010001001"),
        slug="bundestagswahl-2029",
        kind="federal",
        election_date=date(2029, 9, 23),
        round_no=1,
        title=BilingualText(de="Bundestagswahl 2029", en="Federal election 2029"),
        sources=(_make_source("src-2029", sha_2029),),
    )
    el_2029 = ElectionInput(**{**el_2029_base.__dict__, "references": (ref_2029,)})

    # Local election with NO reference
    el_local = ElectionInput(
        slug="gemeindewahl-2023",
        kind="municipal_council",
        election_date=date(2023, 5, 14),
        round=1,
        title=BilingualText(de="Gemeindewahl 2023", en="Municipal election 2023"),
        result_status="final",
        contests=(
            ContestRow(
                "single",
                1,
                (
                    OptionRow(1, "list", "Partei A", "A", "A"),
                    OptionRow(2, "list", "Nur Nord", "NN", "NN"),
                ),
            ),
        ),
        units=(
            UnitRow(
                area_key="910010001001",
                number="001",
                printed_name=None,
                kind="ballot_box",
                postal_mode="separate",
                source_ref="row 1",
                contests=(
                    UnitContestRow(
                        "single",
                        1,
                        TurnoutRow(entitled=400, voters=200, invalid=0, valid=200),
                        (VoteRow(1, 120), VoteRow(2, 80)),
                    ),
                ),
            ),
            UnitRow(
                area_key="910010001001",
                number="901",
                printed_name=None,
                kind="postal",
                postal_mode=None,
                source_ref="row 2",
                contests=(
                    UnitContestRow(
                        "single",
                        1,
                        TurnoutRow(entitled=0, voters=100, invalid=0, valid=100),
                        (VoteRow(1, 50), VoteRow(2, 50)),
                    ),
                ),
            ),
        ),
        printed_totals=(),
        notes=(),
        sources=(_make_source("src-local", "b" * 64),),
    )

    places_cfg = PlacesConfig(
        places=(
            PlaceDef(
                slug="norddorf",
                name="Norddorf",
                periods=(
                    PlacePeriod(
                        from_date=date(2020, 1, 1),
                        to_date=None,
                        numbers=("001",),
                        evidence=BilingualText(de="Bezirk 001.", en="District 001."),
                        comparable_with_next=True,
                        break_reason=None,
                    ),
                ),
            ),
        ),
        unresolved=(),
    )
    official_2025 = {
        ("900000000000", "federal", 2025): OfficialExpectedTotal(
            area_key="900000000000",
            election_kind="federal",
            year=2025,
            contest_kind="second_vote",
            official_url="https://example.invalid/off25",
            entitled=900,
            voters=700,
            invalid=0,
            valid=700,
            votes_by_party={"partei-a": 130, "partei-b": 220, "nur-nord": 110, "sonst": 240},
        )
    }
    data = prepare_wahlen_data(
        release=ReleaseMeta("2026-12-28.1", "2026-12-28T00:00:00Z", "CC-BY-4.0"),
        area=AreaConfig(ars="910010001001", name="Nordstadt", level="municipality"),
        elections=(el_local, el_2025, el_2029),
        places_config=places_cfg,
        party_registry=party_reg,
        reference_registry=ref_reg,
        official_totals=official_2025,
    )

    # Validate EVERY frozen answer against OpenAPI 0.2.0
    out_dir = tmp_path / "frozen"
    written = freeze_prepared_data(data, out_dir, spec_path=REPO_ROOT / DEFAULT_SPEC_PATH)
    assert len(written) >= 8
    validator = load_contract_validator(REPO_ROOT / DEFAULT_SPEC_PATH)
    d25 = get_election(data, "910010001001", "bundestagswahl-2025")
    validator.validate(
        "getElection", "/v1/elections/910010001001/elections/bundestagswahl-2025", d25
    )

    # 1. Municipality own result NEVER applies alliance: Partei A stays Partei A (130 / 300 = 43.3 %)
    muni_sec = next(c for c in d25["result"] if c["kind"] == "second_vote")
    muni_a = next(o for o in muni_sec["options"] if o["party_key"] == "partei-a")
    assert muni_a["votes"] == 130 and muni_a["share_percent"] == 43.3
    # Against country (basis=all): A/B has (130+220)/700 = 50.0 %, diff = 43.333... - 50.0 = -6.7 pp
    ag_country_all = next(a for a in muni_a["against"] if a["area_key"] == "900000000000")
    assert ag_country_all["name"] == "A/B"
    assert ag_country_all["share_percent"] == 50.0
    assert ag_country_all["points"] == -6.7
    assert ag_country_all["reason"] is not None  # alliance explanation
    # Against single state 91 (basis=all): Partei B did not stand -> Partei A alone, NO alliance!
    ag_st91_all = next(a for a in muni_a["against"] if a["area_key"] == "910000000000")
    assert ag_st91_all["name"] == "Partei A"
    assert ag_st91_all["points"] == 0.0
    assert ag_st91_all["reason"] is None

    # 2. Place with pooled postal votes (basis=ballot_box) compares ONLY with ballot_box!
    # Norddorf ballot_box: A = 100/200 = 50.0 %.
    # Country ballot_box: A/B = (100+180)/500 = 56.0 % (NOT 50.0 % of all!). Diff = 50.0 - 56.0 = -6.0 pp!
    place_nord = next(p for p in d25["places"] if p["slug"] == "norddorf")
    assert place_nord["basis"] == "ballot_box"
    place_sec = next(c for c in place_nord["contests"] if c["kind"] == "second_vote")
    place_a = next(o for o in place_sec["options"] if o["party_key"] == "partei-a")
    # Against municipality ballot_box (same district -> 50.0 %, diff 0.0)
    ag_muni_bb = next(a for a in place_a["against"] if a["area_key"] == "910010001001")
    assert ag_muni_bb["share_percent"] == 50.0 and ag_muni_bb["points"] == 0.0
    # Against country ballot_box (56.0 %, NOT 50.0 %!)
    ag_country_bb = next(a for a in place_a["against"] if a["area_key"] == "900000000000")
    assert ag_country_bb["name"] == "A/B"
    assert ag_country_bb["share_percent"] == 56.0
    assert ag_country_bb["points"] == -6.0

    # 3. Units (single districts) get NO "against" field at all
    for u in d25["units"]:
        for c in u["contests"]:
            for o in c["options"]:
                assert "against" not in o

    # 4. Missing figure in 2029 makes reference entitled AND union alliance votes NULL (never smaller)
    d29 = get_election(data, "910010001001", "bundestagswahl-2029")
    ref29_sec = next(c for c in d29["references"][0]["result"] if c["kind"] == "second_vote")
    assert ref29_sec["turnout"]["entitled"] is None
    ref29_union = next(o for o in ref29_sec["options"] if o["alliance_key"] == "union")
    assert ref29_union["votes"] is None and ref29_union["share_percent"] is None
    muni29_a = next(
        o
        for c in d29["result"]
        if c["kind"] == "second_vote"
        for o in c["options"]
        if o["party_key"] == "partei-a"
    )
    ag29 = next(a for a in muni29_a["against"] if a["area_key"] == "900000000000")
    assert ag29["points"] is None and ag29["reason"] is not None

    # 5. Local election gets empty references + bilingual references_reason; place still compares with municipality
    d_loc = get_election(data, "910010001001", "gemeindewahl-2023")
    assert d_loc["references"] == []
    assert d_loc["references_reason"] is not None
    assert "Gemeindewahl" in d_loc["references_reason"]["de"]
    loc_place_a = next(
        o for o in d_loc["places"][0]["contests"][0]["options"] if o["party_key"] == "partei-a"
    )
    assert [a["area_key"] for a in loc_place_a["against"]] == ["910010001001"]

    # 6. History and PlaceDetail carry reference_series on matching basis with printed_name="A/B"
    hist = get_history(data, "910010001001", "federal")
    country_rs = next(r for r in hist["reference_series"] if r["area"]["key"] == "900000000000")
    rs_a_sec = next(
        s
        for s in country_rs["series"]
        if s["party"]["key"] == "partei-a" and s["contest"] == "second_vote"
    )
    assert rs_a_sec["points"][0]["basis"] == "all"
    assert rs_a_sec["points"][0]["share_percent"] == 50.0
    assert rs_a_sec["points"][0]["printed_name"] == "A/B"
    assert rs_a_sec["points"][1]["votes"] is None

    place_detail = get_place(data, "910010001001", "norddorf")
    fed_kind = next(k for k in place_detail["kinds"] if k["kind"] == "federal")
    p_country_rs = next(
        r for r in fed_kind["reference_series"] if r["area"]["key"] == "900000000000"
    )
    prs_a_sec = next(
        s
        for s in p_country_rs["series"]
        if s["party"]["key"] == "partei-a" and s["contest"] == "second_vote"
    )
    assert prs_a_sec["points"][0]["basis"] == "ballot_box"
    assert prs_a_sec["points"][0]["share_percent"] == 56.0
    assert prs_a_sec["points"][0]["printed_name"] == "A/B"


def test_two_municipalities_share_reference_load_in_db_and_release_exports_references(
    tmp_path: Path,
    helpers: Any,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """Two municipalities loading the same federal archive share 1 reference_load row and export references.csv."""
    del sandbox_worker_if_no_bwrap
    FakeReleaseConn = _load_fake_release_conn()
    conn = FakeReleaseConn()
    conn.register_dataset("wahlen", "CC-BY-4.0")

    csv_2025 = "\n".join(
        [
            "Bundestagswahl 2025",
            "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;Wahlbezirk;Bezirksart;"
            "Wahlberechtigte (A);Wahlberechtigte ohne Sperrvermerk (A1);"
            "Wahlberechtigte mit Sperrvermerk (A2);Wahlberechtigte nach § 25 Abs. 2 BWO (A3);"
            "Wählende (B);Wählende mit Wahlschein (B1);"
            "Ungültige - Erststimmen;Gültige - Erststimmen;CDU - Erststimmen;CSU - Erststimmen;SPD - Erststimmen;"
            "Ungültige - Zweitstimmen;Gültige - Zweitstimmen;CDU - Zweitstimmen;CSU - Zweitstimmen;SPD - Zweitstimmen",
            # Municipality 1 in SH (01)
            "1;01;0;55;0028;028;001;0;200;160;40;0;120;2;0;120;70;0;50;0;120;72;0;48",
            "1;01;0;55;0028;028;901;5;0;0;0;0;60;60;0;60;30;0;30;0;60;28;0;32",
            # Municipality 2 in BY (09)
            "2;09;1;62;0000;000;001;0;300;240;60;0;180;3;0;180;0;110;70;0;180;0;108;72",
            "2;09;1;62;0000;000;901;5;0;0;0;0;40;40;0;40;0;25;15;0;40;0;22;18",
        ]
    )
    arch = tmp_path / "archive"
    zp = arch / "btw25.zip"
    sha = helpers.write_federal_zip(zp, csv_member="btw25_wbz_ergebnisse.csv", csv_text=csv_2025)

    def _make_inst(name: str, ars: str, source_id: str) -> Path:
        inst = tmp_path / name
        (inst / "elections").mkdir(parents=True)
        (inst / "sources").mkdir(parents=True)
        (inst / "instance.toml").write_text(
            f'[area]\nars = "{ars}"\nname = "{name}"\nlevel = "municipality"\n', encoding="utf-8"
        )
        (inst / "sources" / "wahlen_bwl.toml").write_text(
            'id = "wahlen_bwl"\ndataset = "wahlen"\ntitle = "Bundeswahlleiterin"\npublisher = "Die Bundeswahlleiterin"\n'
            'address = "https://example.invalid/bwl"\nlicence = "DL-DE-BY-2.0"\n[load]\norder = 10\n',
            encoding="utf-8",
        )
        (inst / "elections" / "places.toml").write_text(
            '[[place]]\nslug = "mitte"\nname = "Mitte"\n[[place.units]]\nelections = { from = 2020-01-01 }\n'
            'numbers = ["001"]\nevidence = { de = "Bezirk 001.", en = "District 001." }\n',
            encoding="utf-8",
        )
        (inst / "elections" / "checks.toml").write_text(
            '[[accepted]]\nelection = "bundestagswahl-2025"\ncheck = "reference_official_total"\n'
            'reason = { de = "Synthetisch.", en = "Synthetic." }\n',
            encoding="utf-8",
        )
        (inst / "elections" / "sources.toml").write_text(
            '[[election]]\nslug = "bundestagswahl-2025"\nkind = "federal"\ndate = 2025-02-23\nround = 1\n'
            'title = { de = "Bundestagswahl 2025", en = "Federal election 2025" }\n\n'
            f'[[election.source]]\nid = "{source_id}"\nformat = "federal_zip"\nfile = "btw25.zip"\n'
            f'publisher = "Die Bundeswahlleiterin"\ntitle = "BTW 2025"\nofficial_url = "https://example.invalid/btw25.zip"\n'
            f'sha256 = "{sha}"\nretrieved_on = 2026-12-28\nlicence = "DL-DE-BY-2.0"\nchannel = "official"\nrole = "primary"\n',
            encoding="utf-8",
        )
        return inst

    inst1 = _make_inst("nordheim", "010550028028", "nord-btw-2025")
    inst2 = _make_inst("suedheim", "091620000000", "sued-btw-2025")
    from wahlen.freeze import read_verified_election_source

    for inst in (inst1, inst2):
        cfg, pub = load_elections_instance(inst), load_publisher_source(inst, "wahlen_bwl")
        decl = cfg.elections[0]
        sdecl = decl.sources[0]
        el_in, actual_sha, fbytes = read_verified_election_source(
            decl,
            sdecl,
            file_path=zp,
            companion_path=None,
            ars=cfg.area.ars,
            area_name=cfg.area.name,
            party_registry=cfg.parties,
        )
        load_election_input(
            conn,
            el_in,
            cfg=cfg,
            publisher_source=pub,
            source_decl=sdecl,
            filename="btw25.zip",
            sha256=actual_sha,
            file_bytes=fbytes,
            fetched_at="2026-12-28",
        )

    # TWO elections in DB, ONE shared wahlen.reference_load row!
    assert len(conn.elections) == 2
    assert len(conn.reference_loads) == 1
    assert conn.reference_loads[0]["area_key"] == "000000000000"

    # Both municipalities freeze from DB byte-for-byte equal to file freeze, each with its own source_id!
    for inst, expected_sid in ((inst1, "nord-btw-2025"), (inst2, "sued-btw-2025")):
        out_f = tmp_path / f"{inst.name}_files"
        out_d = tmp_path / f"{inst.name}_db"
        fp = freeze_instance(
            inst, arch, out_f, release_label="2026-12-28.1", released_at="2026-12-28T00:00:00Z"
        )
        dp = freeze_from_db(
            conn, inst, out_d, release_label="2026-12-28.1", released_at="2026-12-28T00:00:00Z"
        )
        assert [p.relative_to(out_f) for p in fp] == [p.relative_to(out_d) for p in dp]
        for f_file, d_file in zip(fp, dp, strict=True):
            assert f_file.read_bytes() == d_file.read_bytes()
        el_json = json.loads(
            (
                out_d
                / "v1"
                / "elections"
                / load_elections_instance(inst).area.ars
                / "elections"
                / "bundestagswahl-2025.json"
            ).read_text("utf-8")
        )
        assert el_json["references"][0]["source_id"] == expected_sid
        sec = next(c for c in el_json["references"][0]["result"] if c["kind"] == "second_vote")
        union_opt = next(o for o in sec["options"] if o["alliance_key"] == "cdu-csu")
        assert union_opt["votes"] == 230  # 72 + 28 + 108 + 22

    # Release for municipality 1 writes reference_turnout.csv & references.csv + datapackage.json
    rel_out = tmp_path / "release_out"
    res = release(
        conn,
        load_instance(inst1),
        released_by="test",
        out_dir=rel_out,
        released_at=datetime(2026, 12, 28, 12, 0, 0, tzinfo=UTC),
    )
    assert res.out_dir is not None
    rt_rows = list(csv.DictReader((res.out_dir / "reference_turnout.csv").open(encoding="utf-8")))
    rf_rows = list(csv.DictReader((res.out_dir / "references.csv").open(encoding="utf-8")))
    assert len(rt_rows) == 6  # 2 contests * 3 bases
    assert any(r["alliance_key"] == "cdu-csu" and r["votes"] == "230" for r in rf_rows)
    dp_json = json.loads((res.out_dir / "datapackage.json").read_text("utf-8"))
    res_names = {r["name"] for r in dp_json["resources"]}
    assert {"reference_turnout", "references"}.issubset(res_names)
