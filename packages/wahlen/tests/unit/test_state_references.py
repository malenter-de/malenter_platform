"""Unit tests for state-level references, country-only alliances and per-area official totals.

All fixtures use invented municipalities, states and parties (``Musterland`` /
``Sample State``, key ``910000000000``, municipality ``910110001001``).
"""

from __future__ import annotations

import importlib.util
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from malenter.instance import InstanceConfigError
from wahlen._db_read_ref import read_reference_load
from wahlen._load_ref_db import write_references_to_db
from wahlen._references_notes import REASON_REFERENCE_MIXED_POSTAL
from wahlen.answers import (
    get_election,
    get_history,
    get_place,
    prepare_wahlen_data,
)
from wahlen.checks_reference import evaluate_reference_official_totals
from wahlen.instance import AreaConfig
from wahlen.model import (
    BilingualText,
    ContestRow,
    ElectionInput,
    NoteRow,
    OptionRow,
    ReleaseMeta,
    SourceMeta,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)
from wahlen.parties import (
    PartyAlliance,
    PartyIdentity,
    PartyRegistry,
    build_party_registry,
    load_party_registry,
)
from wahlen.places import PlaceDef, PlacePeriod, PlacesConfig
from wahlen.references import (
    ElectionKindReferenceRule,
    OfficialExpectedTotal,
    ReferenceAreaDef,
    ReferenceBasisInput,
    ReferenceContestInput,
    ReferenceOptionInput,
    ReferenceRegistry,
    ReferenceTotalInput,
    load_official_totals,
    parse_official_totals_entries,
)
from wahlen.references_compare import prepare_reference

pytestmark = pytest.mark.unit

SAMPLE_STATE = ReferenceAreaDef(
    level="state",
    key="910000000000",
    name=BilingualText(de="Musterland", en="Sample State"),
    prefix="91",
)
SAMPLE_COUNTRY = ReferenceAreaDef(
    level="country",
    key="000000000000",
    name=BilingualText(de="Testbund", en="Sample Country"),
    prefix=None,
)
SAMPLE_AREA = AreaConfig(
    ars="910110001001",
    name="Neuburg",
    level="municipality",
)


def _registry_with_alliance() -> PartyRegistry:
    return build_party_registry(
        [
            PartyIdentity("alp", "ALP", "Alpha Partei", "party", ("ALP",)),
            PartyIdentity("blp", "BLP", "Beta Partei", "party", ("BLP",)),
            PartyIdentity("clp", "CLP", "Gamma Partei", "party", ("CLP",)),
        ],
        alliances=[
            PartyAlliance(
                key="alp-blp",
                printed_short="ALP/BLP",
                name="Alpha / Beta",
                members=("alp", "blp"),
                levels=("country",),
                reason=BilingualText(de="Bund-Allianz.", en="Country alliance."),
                default_member="alp",
                state_members={"92": "blp"},
            )
        ],
        unaligned_labels={"Einzelbewerber"},
    )


def _sample_ref_registry() -> ReferenceRegistry:
    return ReferenceRegistry(
        country=SAMPLE_COUNTRY,
        states_by_prefix={"91": SAMPLE_STATE},
        rules_by_kind={
            "federal": ElectionKindReferenceRule(level="country"),
            "state": ElectionKindReferenceRule(
                level="state",
                pending_reason=BilingualText(de="Noch kein Landeswert.", en="State total pending."),
            ),
            "municipal_council": ElectionKindReferenceRule(
                level="none",
                reason=BilingualText(de="Kein übergeordneter Wert.", en="No higher-level total."),
            ),
        },
    )


def _make_state_ref(
    *,
    election_date: date,
    alp_s: int,
    blp_s: int,
    clp_s: int,
    alp_f: int | None = None,
    blp_f: int | None = None,
    clp_f: int | None = None,
    indep_f: int | None = None,
    split_bb: bool = True,
    notes: tuple[NoteRow, ...] = (),
    area: ReferenceAreaDef = SAMPLE_STATE,
) -> ReferenceTotalInput:
    sec_valid = alp_s + blp_s + clp_s
    sec_opts = (
        ReferenceOptionInput(1, "ALP", "ALP", "list", alp_s),
        ReferenceOptionInput(2, "BLP", "BLP", "list", blp_s),
        ReferenceOptionInput(3, "CLP", "CLP", "list", clp_s),
    )
    sec_bases: list[ReferenceBasisInput] = [
        ReferenceBasisInput("all", 4, 2000, 300, sec_valid + 10, 300, 10, sec_valid, sec_opts)
    ]
    if split_bb:
        bb_opts = (
            ReferenceOptionInput(1, "ALP", "ALP", "list", alp_s - 20),
            ReferenceOptionInput(2, "BLP", "BLP", "list", blp_s - 10),
            ReferenceOptionInput(3, "CLP", "CLP", "list", clp_s - 10),
        )
        po_opts = (
            ReferenceOptionInput(1, "ALP", "ALP", "list", 20),
            ReferenceOptionInput(2, "BLP", "BLP", "list", 10),
            ReferenceOptionInput(3, "CLP", "CLP", "list", 10),
        )
        sec_bases.append(
            ReferenceBasisInput(
                "ballot_box", 2, 2000, 300, sec_valid - 35, 0, 5, sec_valid - 40, bb_opts
            )
        )
        sec_bases.append(ReferenceBasisInput("postal", 2, 0, 0, 45, 45, 5, 40, po_opts))
    contests: list[ReferenceContestInput] = [
        ReferenceContestInput("second_vote", 2, tuple(sec_bases))
    ]
    if alp_f is not None and blp_f is not None and clp_f is not None:
        f_opts: list[ReferenceOptionInput] = [
            ReferenceOptionInput(1, "ALP", "ALP", "candidate", alp_f),
            ReferenceOptionInput(2, "BLP", "BLP", "candidate", blp_f),
            ReferenceOptionInput(3, "CLP", "CLP", "candidate", clp_f),
        ]
        f_valid = alp_f + blp_f + clp_f
        if indep_f is not None:
            f_opts.append(ReferenceOptionInput(4, "Einzelbewerber", "EzB", "group", indep_f))
            f_valid += indep_f
        contests.insert(
            0,
            ReferenceContestInput(
                "first_vote",
                1,
                (
                    ReferenceBasisInput(
                        "all", 4, 2000, 300, f_valid + 10, 300, 10, f_valid, tuple(f_opts)
                    ),
                ),
            ),
        )
    return ReferenceTotalInput(
        area=area,
        election_kind="state",
        election_date=election_date,
        round=1,
        source_key=f"src-ltw-{election_date.year}",
        sha256="a" * 64,
        result_status="final",
        contests=tuple(contests),
        notes=notes,
        reader="state_workbook_totals 0.1.0",
        filename=f"ltw_{election_date.year}.xlsx",
    )


def test_country_only_alliance_does_not_apply_to_state_reference() -> None:
    """Country-level alliances sum on level='country' but stay separate on level='state'."""
    reg = _registry_with_alliance()
    state_ref = _make_state_ref(election_date=date(2020, 5, 10), alp_s=500, blp_s=300, clp_s=200)
    country_ref = _make_state_ref(
        election_date=date(2020, 5, 10),
        alp_s=500,
        blp_s=300,
        clp_s=200,
        area=SAMPLE_COUNTRY,
    )

    prep_state = prepare_reference(state_ref, reg)
    state_sec = prep_state.contest_for("second_vote", "all")
    assert state_sec is not None
    assert prep_state.reason is None
    assert all(o.alliance_key is None for o in state_sec.options)
    assert [o.party_key for o in state_sec.options] == ["alp", "blp", "clp"]
    assert state_sec.by_lookup_party["alp"].printed_short == "ALP"
    assert state_sec.by_lookup_party["alp"].alliance_reason is None

    prep_country = prepare_reference(country_ref, reg)
    country_sec = prep_country.contest_for("second_vote", "all")
    assert country_sec is not None
    assert country_sec.by_lookup_party["alp"].alliance_key == "alp-blp"
    assert country_sec.by_lookup_party["alp"].printed_short == "ALP/BLP"
    assert country_sec.by_lookup_party["alp"].votes == 800

    # Real shipped CDU/CSU alliance is strictly country-only
    real_reg = load_party_registry()
    cdu_csu = real_reg.alliances_by_key["cdu-csu"]
    assert cdu_csu.levels == ("country",)
    assert cdu_csu.applies_to_level("country") is True
    assert cdu_csu.applies_to_level("state") is False


def test_official_totals_multi_contest_independent_votes_and_file_loading(tmp_path: Path) -> None:
    """Multi-contest official totals check first_vote, second_vote, and independent_votes."""
    reg = _registry_with_alliance()
    ref_in = _make_state_ref(
        election_date=date(2020, 5, 10),
        alp_s=500,
        blp_s=300,
        clp_s=200,
        alp_f=510,
        blp_f=290,
        clp_f=190,
        indep_f=10,
    )
    catalogue = {
        ("910000000000", "state", 2020, "first_vote"): OfficialExpectedTotal(
            area_key="910000000000",
            election_kind="state",
            year=2020,
            contest_kind="first_vote",
            official_url=None,
            report="Report_2020.pdf",
            page=7,
            sha256="b" * 64,
            entitled=2000,
            voters=1010,
            invalid=10,
            valid=1000,
            votes_by_party={"alp": 510, "blp": 290, "clp": 190},
            independent_votes=10,
        ),
        ("910000000000", "state", 2020, "second_vote"): OfficialExpectedTotal(
            area_key="910000000000",
            election_kind="state",
            year=2020,
            contest_kind="second_vote",
            official_url=None,
            report="Report_2020.pdf",
            page=7,
            sha256="b" * 64,
            entitled=2000,
            voters=1010,
            invalid=10,
            valid=1000,
            votes_by_party={"alp": 500, "blp": 300, "clp": 200},
        ),
    }

    ok = evaluate_reference_official_totals([ref_in], party_registry=reg, official_totals=catalogue)
    assert ok is not None and ok.status == "passed" and ok.passed is True

    # Off-by-one in independent_votes fails loudly citing report + page + sha256
    bad_indep = dict(catalogue)
    bad_indep[("910000000000", "state", 2020, "first_vote")] = OfficialExpectedTotal(
        area_key="910000000000",
        election_kind="state",
        year=2020,
        contest_kind="first_vote",
        official_url=None,
        report="Report_2020.pdf",
        page=7,
        sha256="b" * 64,
        entitled=2000,
        voters=1010,
        invalid=10,
        valid=1000,
        votes_by_party={"alp": 510, "blp": 290, "clp": 190},
        independent_votes=11,
    )
    fail = evaluate_reference_official_totals(
        [ref_in], party_registry=reg, official_totals=bad_indep
    )
    assert fail is not None and fail.status == "failed" and fail.passed is False
    assert fail.note is not None
    assert "independent" in fail.note
    assert "Report_2020.pdf" in fail.note and "p. 7" in fail.note

    # Missing year returns not_compared
    not_comp = evaluate_reference_official_totals([ref_in], party_registry=reg, official_totals={})
    assert not_comp is not None and not_comp.status == "not_compared" and not_comp.passed is None

    # Area-key mismatch against filename is refused
    with pytest.raises(InstanceConfigError, match="must match filename area key"):
        parse_official_totals_entries(
            {
                "official_total": [
                    {
                        "area_key": "920000000000",
                        "election_kind": "state",
                        "year": 2020,
                        "contest_kind": "second_vote",
                        "report": "R.pdf",
                        "page": 1,
                        "sha256": "c" * 64,
                        "entitled": 100,
                        "voters": 80,
                        "invalid": 1,
                        "valid": 79,
                        "votes": {"alp": 79},
                    }
                ]
            },
            tmp_path / "official_totals_910000000000.toml",
            expected_area_key="910000000000",
        )

    # Shipped package data loads both national and state files
    shipped = load_official_totals()
    assert len(shipped) >= 20


def test_state_reference_end_to_end_findings_places_spreads_series_and_reasons() -> None:
    """State references drive findings, place spreads, reference_series, and honest reasons."""
    reg = _registry_with_alliance()
    ref_reg = _sample_ref_registry()
    ev = BilingualText(de="Testbeleg", en="Test evidence")
    places_cfg = PlacesConfig(
        places=(
            PlaceDef(
                "nord",
                "Norddorf",
                (PlacePeriod(date(2010, 1, 1), None, ("001",), ev, True, None),),
            ),
            PlaceDef(
                "sued",
                "Süddorf",
                (PlacePeriod(date(2010, 1, 1), None, ("002",), ev, True, None),),
            ),
        ),
        unresolved=(),
    )

    def _state_el(
        year: int,
        *,
        ref: ReferenceTotalInput | None,
        n_votes: tuple[int, int, int],
        s_votes: tuple[int, int, int],
        p_votes: tuple[int, int, int] | None = (20, 10, 10),
    ) -> ElectionInput:
        opts = (
            OptionRow(1, "list", "ALP", "ALP", "F1"),
            OptionRow(2, "list", "BLP", "BLP", "F2"),
            OptionRow(3, "list", "CLP", "CLP", "F3"),
        )
        contest = ContestRow("second_vote", 2, opts)
        pmode = "separate" if p_votes is not None else "included"
        units: list[UnitRow] = [
            UnitRow(
                area_key=SAMPLE_AREA.ars,
                number="001",
                printed_name="Norddorf",
                kind="ballot_box",
                postal_mode=pmode,
                source_ref="s:1",
                contests=(
                    UnitContestRow(
                        "second_vote",
                        2,
                        TurnoutRow(
                            entitled=200, voters=sum(n_votes), invalid=0, valid=sum(n_votes)
                        ),
                        tuple(VoteRow(i + 1, v) for i, v in enumerate(n_votes)),
                    ),
                ),
            ),
            UnitRow(
                area_key=SAMPLE_AREA.ars,
                number="002",
                printed_name="Süddorf",
                kind="ballot_box",
                postal_mode=pmode,
                source_ref="s:2",
                contests=(
                    UnitContestRow(
                        "second_vote",
                        2,
                        TurnoutRow(
                            entitled=200, voters=sum(s_votes), invalid=0, valid=sum(s_votes)
                        ),
                        tuple(VoteRow(i + 1, v) for i, v in enumerate(s_votes)),
                    ),
                ),
            ),
        ]
        if p_votes is not None:
            units.append(
                UnitRow(
                    area_key=SAMPLE_AREA.ars,
                    number="901",
                    printed_name="Briefwahl",
                    kind="postal",
                    postal_mode=None,
                    source_ref="s:3",
                    contests=(
                        UnitContestRow(
                            "second_vote",
                            2,
                            TurnoutRow(
                                entitled=0, voters=sum(p_votes), invalid=0, valid=sum(p_votes)
                            ),
                            tuple(VoteRow(i + 1, v) for i, v in enumerate(p_votes)),
                        ),
                    ),
                )
            )
        return ElectionInput(
            slug=f"landtagswahl-{year}",
            kind="state",
            election_date=date(year, 5, 10),
            round=1,
            title=BilingualText(de=f"Landtagswahl {year}", en=f"State Election {year}"),
            result_status="final",
            contests=(contest,),
            units=tuple(units),
            printed_totals=(),
            notes=(),
            sources=(
                SourceMeta(
                    id=f"src-ltw-{year}",
                    title=f"LTW {year}",
                    publisher="Landesamt",
                    official_url=f"https://example.invalid/ltw-{year}",
                    retrieved_on=date(2026, 1, 1),
                    licence="CC BY 4.0",
                    sha256="a" * 64,
                    role="primary",
                    channel="official",
                ),
            ),
            references=(ref,) if ref is not None else (),
        )

    # 2015: clean ballot-box/postal split state reference
    ref_2015 = _make_state_ref(
        election_date=date(2015, 5, 10), alp_s=500, blp_s=300, clp_s=200, split_bb=True
    )
    # 2020: mixed_postal_basis state reference (all only; places get REASON_REFERENCE_MIXED_POSTAL)
    ref_2020 = _make_state_ref(
        election_date=date(2020, 5, 10),
        alp_s=450,
        blp_s=350,
        clp_s=200,
        split_bb=False,
        notes=(NoteRow("mixed_postal_basis", "Mixed postal rows", "ltw_2020.xlsx"),),
    )
    # 2025: no reference loaded (simulates sub-state file -> pending_reason stays true)
    el_2015 = _state_el(2015, ref=ref_2015, n_votes=(80, 10, 10), s_votes=(20, 60, 20))
    el_2020 = _state_el(2020, ref=ref_2020, n_votes=(70, 20, 10), s_votes=(30, 50, 20))
    el_2025 = _state_el(2025, ref=None, n_votes=(60, 25, 15), s_votes=(40, 40, 20))
    # Local election keeps its own "no higher-level total" reason
    el_local = ElectionInput(
        slug="gemeindewahl-2023",
        kind="municipal_council",
        election_date=date(2023, 5, 14),
        round=1,
        title=BilingualText(de="Gemeindewahl 2023", en="Municipal Election 2023"),
        result_status="final",
        contests=el_2015.contests,
        units=el_2015.units,
        printed_totals=(),
        notes=(),
        sources=el_2015.sources,
    )

    data = prepare_wahlen_data(
        release=ReleaseMeta("test-1", datetime(2026, 1, 1, tzinfo=UTC), "CC BY 4.0"),
        area=SAMPLE_AREA,
        elections=[el_2015, el_2020, el_2025, el_local],
        places_config=places_cfg,
        party_registry=reg,
        reference_registry=ref_reg,
        official_totals={},
    )

    # 2015: state reference attached, references_reason cleared, findings + spreads + places work
    a_2015 = get_election(data, SAMPLE_AREA.ars, "landtagswahl-2015")
    assert a_2015["references_reason"] is None
    assert len(a_2015["references"]) == 1
    assert a_2015["references"][0]["area"]["level"] == "state"
    assert a_2015["references"][0]["area"]["name"]["de"] == "Musterland"
    assert a_2015["result"][0]["findings"]["against"][0]["area_key"] == "910000000000"
    assert a_2015["places_findings"][0]["parties"][0]["references"][0]["area_key"] == "910000000000"

    # 2020: mixed_postal_basis -> all works, places against[] carries REASON_REFERENCE_MIXED_POSTAL
    a_2020 = get_election(data, SAMPLE_AREA.ars, "landtagswahl-2020")
    assert a_2020["references_reason"] is None
    assert a_2020["references"][0]["reason"] is not None
    nord_opt = a_2020["places"][0]["contests"][0]["options"][0]
    state_against = next(a for a in nord_opt["against"] if a["area_key"] == "910000000000")
    assert state_against["points"] is None
    assert state_against["reason"] == REASON_REFERENCE_MIXED_POSTAL.to_dict()

    # 2025: absent state reference keeps pending_reason; local keeps local reason
    a_2025 = get_election(data, SAMPLE_AREA.ars, "landtagswahl-2025")
    assert a_2025["references"] == []
    assert a_2025["references_reason"] == {
        "de": "Noch kein Landeswert.",
        "en": "State total pending.",
    }
    a_local = get_election(data, SAMPLE_AREA.ars, "gemeindewahl-2023")
    assert a_local["references"] == []
    assert a_local["references_reason"] == {
        "de": "Kein übergeordneter Wert.",
        "en": "No higher-level total.",
    }

    # History & Place carry state reference_series
    hist = get_history(data, SAMPLE_AREA.ars, "state")
    assert len(hist["reference_series"]) == 1
    assert hist["reference_series"][0]["area"]["key"] == "910000000000"
    assert hist["reference_series"][0]["series"]
    place = get_place(data, SAMPLE_AREA.ars, "nord")
    state_entry = next(e for e in place["kinds"] if e["kind"] == "state")
    assert len(state_entry["reference_series"]) == 1
    assert state_entry["reference_series"][0]["area"]["key"] == "910000000000"


def test_state_reference_db_roundtrip_via_fake_conn() -> None:
    """``write_references_to_db`` and ``read_reference_load`` round-trip state level."""
    fake_path = Path(__file__).resolve().parents[1] / "fake_wahlen_release_db.py"
    spec = importlib.util.spec_from_file_location("_fake_wahlen_db_state_ref", fake_path)
    assert spec is not None and spec.loader is not None
    mod: Any = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)

    conn = mod.FakeWahlenReleaseConn()
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO core.source (id, title, publisher, address, licence, terms) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            ("src-ltw-2020", "Landesamt", "Landesamt", "https://example.invalid", None, None),
        )
        row = cur.execute(
            "INSERT INTO core.document (source_id, filename, sha256, bytes) "
            "VALUES (%s, %s, %s, %s) RETURNING id",
            ("src-ltw-2020", "ltw_2020.xlsx", "a" * 64, 1234),
        ).fetchone()
        assert row is not None
        doc_id = int(row[0])
        ref_in = _make_state_ref(election_date=date(2020, 5, 10), alp_s=500, blp_s=300, clp_s=200)
        written = write_references_to_db(cur, references=(ref_in,), document_id=doc_id)
        assert len(written) == 1
        got = read_reference_load(cur, reference_load_id=written[0])
    assert got.area.level == "state"
    assert got.area.key == "910000000000"
    assert got.area.prefix == "91"
    assert got.contests[0].by_basis("all") is not None
