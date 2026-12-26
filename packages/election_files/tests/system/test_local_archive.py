"""Archive proof tests for local county result pages and municipal election tables.

Skipped cleanly when ``ELECTION_FILES_KREIS_PLOEN_ARCHIVE``,
``ELECTION_FILES_KREIS_OH_ARCHIVE``, ``ELECTION_FILES_MALENTE_ARCHIVE``, or
``ELECTION_FILES_STATISTIK_NORD_ARCHIVE`` is unset. When set, verifies:
1. Every one of the eight archived local files reads cleanly through
   ``read_election_file`` and matches ``entitled / voters / valid`` in
   ``docs/research/elections-2026-12.md``.
2. State 2017 (``ltw2017.js``) equals the statistical office's workbook
   unit by unit and party by party (first and second votes).
3. County 2018 (``KW2018/wahl.html``) equals the statistical office's workbook
   unit by unit and party by party.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

from election_files import (
    Reading,
    read_election_file,
    reading_from_json,
    reading_to_json,
)

pytestmark = pytest.mark.system

REPO_ROOT = Path(__file__).resolve().parents[4]
RESEARCH_NOTE = REPO_ROOT / "docs" / "research" / "elections-2026-12.md"
INSTANCE_TOML = REPO_ROOT / "instances" / "malente" / "instance.toml"

_PARTY_NAME_MAP: dict[str, str] = {
    "FWG": "Freie Wählergemeinschaft",
    "ufoh": "Unabhängig für Ostholstein",
    "FW FREIE WÄHLER": "FREIE WÄHLER",
    "BÜNDNIS 90/DIE GRÜNEN": "GRÜNE",
    "Bündnis 90/Die Grünen": "GRÜNE",
    "Die Linke": "DIE LINKE",
}


def _load_instance_area() -> tuple[str, str, str]:
    """Return ``(municipality_ars, district_key, area_name)`` from instance.toml."""
    data = tomllib.loads(INSTANCE_TOML.read_text(encoding="utf-8"))
    ars = str(data["area"]["ars"])
    name = str(data["area"]["name"])
    assert len(ars) == 12
    return ars, ars[:5], name


def _parse_research_totals_by_token() -> dict[str, tuple[int, int, int]]:
    """Extract ``entitled / voters / valid`` triples from ``docs/research/elections-2026-12.md``."""
    pattern = re.compile(r"(?P<entitled>[\d,]+)\s*/\s*(?P<voters>[\d,]+)\s*/\s*(?P<valid>[\d,]+)")
    tokens = (
        "ltw2012.js",
        "LTW2017_e_Inter_Down_5.xlsx",
        "bw2016.js",
        "KW2013/wahl.html",
        "SH-WB-Kommunalwahl-2018-endgueltige-Ergebnisse_erg",
        "GW2008/malente.htm",
        "ergebniszusammenstellung_gemeindewahl_2018_001.pdf",
        "finales_ergebnis_der_bm-wahl_am_08.05.2022.pdf",
    )
    out: dict[str, tuple[int, int, int]] = {}
    for line in RESEARCH_NOTE.read_text(encoding="utf-8").splitlines():
        for tok in tokens:
            if tok in line:
                m = pattern.search(line)
                if m is not None:
                    out[tok] = (
                        int(m.group("entitled").replace(",", "")),
                        int(m.group("voters").replace(",", "")),
                        int(m.group("valid").replace(",", "")),
                    )
    return out


def _reading_totals(reading: Reading) -> tuple[int, int, int]:
    """Return ``(entitled, voters, valid)`` for the primary/second-vote contest."""
    source = reading.units if reading.units else reading.printed_totals
    cidx = len(reading.contests) - 1
    entitled = sum(u.contests[cidx].turnout.entitled or 0 for u in source)
    voters = sum(u.contests[cidx].turnout.voters or 0 for u in source)
    valid = sum(
        u.contests[cidx].turnout.valid
        if u.contests[cidx].turnout.valid is not None
        else sum(v.votes or 0 for v in u.contests[cidx].votes)
        for u in source
    )
    return entitled, voters, valid


def _norm_party(name: str) -> str:
    joined = re.sub(r"-\s*\n\s*", "", name).replace("\n", " ")
    cleaned = " ".join(joined.split())
    return _PARTY_NAME_MAP.get(cleaned, cleaned).upper()


def _norm_venue(name: str | None) -> str:
    """Normalize venue spelling differences (punctuation and spacing around hyphens)."""
    text = (name or "").replace('"', "").replace("„", "").replace("“", "").replace(",", "")
    text = re.sub(r"\s*-\s*", "-", text)
    return " ".join(text.split()).lower()


def test_kreis_ploen_local_archives_match_research_note(kreis_ploen_archive: Path) -> None:
    """State 2012 and State 2017 PC-Wahl JS files match research totals and round-trip."""
    ars, _district, area_name = _load_instance_area()
    expected = _parse_research_totals_by_token()

    ltw12 = kreis_ploen_archive / "2026-12-25/ltw2012.js"
    assert ltw12.is_file(), f"Missing archive file: {ltw12}"
    r12 = read_election_file(ltw12, key=ars, area_name=area_name)
    assert reading_from_json(reading_to_json(r12)) == r12
    assert r12.election.kind == "state" and r12.election.year == 2012
    assert r12.result_status == "final"
    assert len(r12.contests) == 2
    assert len(r12.units) == 16
    assert all(u.area_key_source == "supplied" for u in r12.units)
    assert _reading_totals(r12) == expected["ltw2012.js"]

    ltw17 = kreis_ploen_archive / "2026-12-25/ltw2017.js"
    assert ltw17.is_file(), f"Missing archive file: {ltw17}"
    r17 = read_election_file(ltw17, key=ars, area_name=area_name)
    assert reading_from_json(reading_to_json(r17)) == r17
    assert r17.election.kind == "state" and r17.election.year == 2017
    assert r17.result_status == "final"
    assert len(r17.units) == 17
    assert any(u.kind == "postal" for u in r17.units)
    assert all(u.postal_mode == "separate" for u in r17.units if u.kind == "ballot_box")
    assert _reading_totals(r17) == expected["LTW2017_e_Inter_Down_5.xlsx"]


def test_kreis_oh_local_archives_match_research_note(kreis_oh_archive: Path) -> None:
    """County 2013, County 2018, and Municipal 2008 match research totals and structure."""
    ars, district, area_name = _load_instance_area()
    expected = _parse_research_totals_by_token()

    kw13 = kreis_oh_archive / "2026-12-25/KW2013/wahl.html"
    assert kw13.is_file(), f"Missing archive file: {kw13}"
    r13 = read_election_file(kw13, key=ars, area_name=area_name)
    assert reading_from_json(reading_to_json(r13)) == r13
    assert r13.election.kind == "district_council" and r13.election.year == 2013
    assert r13.result_status == "final"
    assert len(r13.units) == 2
    assert all(u.kind == "municipality_part" for u in r13.units)
    assert r13.printed_totals == ()
    assert _reading_totals(r13) == expected["KW2013/wahl.html"]

    # County-level read also carries the whole-county seat allocation.
    r13_county = read_election_file(kw13, key=district)
    assert len(r13_county.printed_totals) == 1
    assert r13_county.printed_totals[0].contests[0].seats is not None

    kw18 = kreis_oh_archive / "2026-12-25/KW2018/wahl.html"
    assert kw18.is_file(), f"Missing archive file: {kw18}"
    r18 = read_election_file(kw18, key=ars, area_name=area_name)
    assert reading_from_json(reading_to_json(r18)) == r18
    assert r18.election.kind == "district_council" and r18.election.year == 2018
    assert r18.result_status == "final"
    assert len(r18.units) == 16
    assert _reading_totals(r18) == expected["SH-WB-Kommunalwahl-2018-endgueltige-Ergebnisse_erg"]

    gw08 = kreis_oh_archive / "2026-12-25/GW2008/malente.htm"
    assert gw08.is_file(), f"Missing archive file: {gw08}"
    r08 = read_election_file(gw08, key=ars, area_name=area_name)
    assert reading_from_json(reading_to_json(r08)) == r08
    assert r08.election.kind == "municipal_council" and r08.election.year == 2008
    assert r08.result_status == "unstated"
    assert r08.units == () and len(r08.printed_totals) == 1
    assert r08.printed_totals[0].contests[0].seats is not None
    assert r08.printed_totals[0].contests[0].seats.awarded == 27
    assert _reading_totals(r08) == expected["GW2008/malente.htm"]


def test_municipality_local_archives_match_research_note(malente_archive: Path) -> None:
    """Mayor 2016 JS, Municipal 2018 PDF, and Mayor 2022 PDF match research totals."""
    ars, _district, area_name = _load_instance_area()
    expected = _parse_research_totals_by_token()

    bm16 = malente_archive / "2026-12-25/archiv/bw2016.js"
    assert bm16.is_file(), f"Missing archive file: {bm16}"
    r16 = read_election_file(bm16, key=ars, area_name=area_name)
    assert reading_from_json(reading_to_json(r16)) == r16
    assert r16.election.kind == "mayor" and r16.election.year == 2016
    assert r16.result_status == "preliminary"
    assert all(o.kind == "candidate" for o in r16.contests[0].options)
    assert [u.number for u in r16.units] == [str(i) for i in range(1, 17)]
    assert _reading_totals(r16) == expected["bw2016.js"]

    gw18 = malente_archive / "2026-12-25/archiv/ergebniszusammenstellung_gemeindewahl_2018_001.pdf"
    assert gw18.is_file(), f"Missing archive file: {gw18}"
    rg18 = read_election_file(gw18, key=ars, area_name=area_name)
    assert reading_from_json(reading_to_json(rg18)) == rg18
    assert rg18.result_status == "unstated"
    assert len(rg18.units) == 16 and len(rg18.printed_totals) == 1
    assert all(u.postal_mode == "included" for u in rg18.units)
    assert _reading_totals(rg18) == expected["ergebniszusammenstellung_gemeindewahl_2018_001.pdf"]

    bm22 = (
        malente_archive
        / "2026-12-25/Wahlen/BuergermeisterWahl_2022/finales_ergebnis_der_bm-wahl_am_08.05.2022.pdf"
    )
    assert bm22.is_file(), f"Missing archive file: {bm22}"
    rb22 = read_election_file(bm22, key=ars, area_name=area_name)
    assert reading_from_json(reading_to_json(rb22)) == rb22
    assert rb22.election.kind == "mayor" and str(rb22.election.election_date) == "2022-05-08"
    assert rb22.result_status == "final"
    assert len(rb22.units) == 16 and len(rb22.printed_totals) == 1
    assert [(o.printed_name, o.kind) for o in rb22.contests[0].options] == [
        ("Godow", "candidate"),
        ("Rönck", "candidate"),
    ]
    assert [(v.option_position, v.votes) for v in rb22.printed_totals[0].contests[0].votes] == [
        (1, 3239),
        (2, 2159),
    ]
    assert any(
        n.code == "source_remark" and "Side summary ignored" in n.message for n in rb22.notes
    )
    assert _reading_totals(rb22) == expected["finales_ergebnis_der_bm-wahl_am_08.05.2022.pdf"]


def test_state_2017_js_equals_statistical_office_workbook_unit_by_unit(
    kreis_ploen_archive: Path, statistik_nord_archive: Path
) -> None:
    """Proof: ltw2017.js matches LTW2017_e_Inter_Down_5.xlsx unit by unit and party by party."""
    ars, _district, area_name = _load_instance_area()
    js_path = kreis_ploen_archive / "2026-12-25/ltw2017.js"
    xlsx_path = statistik_nord_archive / "landtag-2017/LTW2017_e_Inter_Down_5.xlsx"
    assert js_path.is_file() and xlsx_path.is_file()

    r_js = read_election_file(js_path, key=ars, area_name=area_name)
    r_office = read_election_file(xlsx_path, key=ars)
    assert len(r_js.units) == len(r_office.units) == 17

    expected_office_only_first_vote = frozenset(
        {"SSW", "FAMILIE", "FREIE WÄHLER", "LKR", "DIE PARTEI", "Z.SH", "EZB"}
    )
    for cidx in (0, 1):
        js_by_num = {
            u.number: (
                u.contests[cidx].turnout.entitled or 0,
                u.contests[cidx].turnout.voters or 0,
                {
                    _norm_party(r_js.contests[cidx].options[v.option_position - 1].printed_name): (
                        v.votes or 0
                    )
                    for v in u.contests[cidx].votes
                },
            )
            for u in r_js.units
        }
        off_by_num = {
            ("B1" if u.kind == "postal" else u.number.lstrip("0") or "0"): (
                u.contests[cidx].turnout.entitled or 0,
                u.contests[cidx].turnout.voters or 0,
                {
                    _norm_party(
                        r_office.contests[cidx].options[v.option_position - 1].printed_name
                    ): (v.votes or 0)
                    for v in u.contests[cidx].votes
                },
            )
            for u in r_office.units
        }
        assert set(js_by_num) == set(off_by_num)
        office_only_parties: set[str] = set()
        js_only_parties: set[str] = set()
        for unit_num in sorted(js_by_num):
            ent_js, vot_js, v_js = js_by_num[unit_num]
            ent_off, vot_off, v_off = off_by_num[unit_num]
            assert (ent_js, vot_js) == (ent_off, vot_off), (
                f"Contest {cidx} unit {unit_num}: js={(ent_js, vot_js)} off={(ent_off, vot_off)}"
            )
            office_only_parties |= set(v_off) - set(v_js)
            js_only_parties |= set(v_js) - set(v_off)
            for party in set(v_js) | set(v_off):
                assert v_js.get(party, 0) == v_off.get(party, 0), (
                    f"Contest {cidx} unit {unit_num} party {party}: "
                    f"js={v_js.get(party)} off={v_off.get(party)}"
                )
        assert js_only_parties == set()
        if cidx == 0:
            assert office_only_parties == expected_office_only_first_vote
        else:
            assert office_only_parties == set()


def test_county_2018_html_equals_statistical_office_workbook_unit_by_unit(
    kreis_oh_archive: Path, statistik_nord_archive: Path
) -> None:
    """Proof: KW2018/wahl.html matches Statistikamt Nord workbook unit by unit and party by party."""
    ars, _district, area_name = _load_instance_area()
    html_path = kreis_oh_archive / "2026-12-25/KW2018/wahl.html"
    xlsx_path = (
        statistik_nord_archive
        / "kommunal-2018/SH-WB-Kommunalwahl-2018-endgueltige-Ergebnisse_ergänzt.xlsx"
    )
    assert html_path.is_file() and xlsx_path.is_file()

    r_html = read_election_file(html_path, key=ars, area_name=area_name)
    r_office = read_election_file(xlsx_path, key=ars)
    assert len(r_html.units) == len(r_office.units) == 16

    # Match units by normalized venue name (wahl.html groups by county constituency,
    # whereas the statistical office workbook orders strictly by district number).
    html_by_venue = {_norm_venue(u.printed_name): u for u in r_html.units}
    off_by_venue = {_norm_venue(u.printed_name): u for u in r_office.units}
    assert set(html_by_venue) == set(off_by_venue)
    for venue_key in sorted(html_by_venue):
        u_html = html_by_venue[venue_key]
        u_off = off_by_venue[venue_key]
        assert u_html.contests[0].turnout.entitled == u_off.contests[0].turnout.entitled
        assert u_html.contests[0].turnout.voters == u_off.contests[0].turnout.voters
        v_html = {
            _norm_party(r_html.contests[0].options[v.option_position - 1].printed_name): (
                v.votes or 0
            )
            for v in u_html.contests[0].votes
        }
        v_off = {
            _norm_party(r_office.contests[0].options[v.option_position - 1].printed_name): (
                v.votes or 0
            )
            for v in u_off.contests[0].votes
        }
        for party in set(v_html) | set(v_off):
            assert v_html.get(party, 0) == v_off.get(party, 0), (
                f"Unit {u_html.printed_name} party {party}: html={v_html.get(party)} office={v_off.get(party)}"
            )

    html_parties = {_norm_party(o.printed_name) for o in r_html.contests[0].options}
    off_parties = {_norm_party(o.printed_name) for o in r_office.contests[0].options}
    assert html_parties <= off_parties
    # Extra county-wide options listed only in the statistical office workbook all have 0 votes in Malente.
    office_only = off_parties - html_parties
    assert len(office_only) == 33
    for u_off in r_office.units:
        for v in u_off.contests[0].votes:
            nm = _norm_party(r_office.contests[0].options[v.option_position - 1].printed_name)
            if nm in office_only:
                assert (v.votes or 0) == 0
