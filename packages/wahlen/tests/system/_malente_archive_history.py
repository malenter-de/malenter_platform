"""Historical printed-report assertions shared by ``test_malente_archive.py``."""

from __future__ import annotations

import json
import re
from pathlib import Path

_NUMS_RE = re.compile(
    r"(?:read|mirror|transcribed)\b[^|]*?(?P<entitled>[\d,]+)\s*/\s*(?P<voters>[\d,]+)\s*/\s*(?P<valid>[\d,]+)"
)
_FILE_TO_SLUG = {
    "B_VII_1_5_1972.pdf": "bundestagswahl-1972",
    "B_VII_1_5_1976.pdf": "bundestagswahl-1976",
    "btw80_wbz.zip": "bundestagswahl-1980",
    "btw83_wbz.zip": "bundestagswahl-1983",
    "btw87_wbz.zip": "bundestagswahl-1987",
    "btw90_wbz.zip": "bundestagswahl-1990",
    "btw94_wbz.zip": "bundestagswahl-1994",
    "btw98_wbz.zip": "bundestagswahl-1998",
    "btw02_wbz.zip": "bundestagswahl-2002",
    "btw05_wbz.zip": "bundestagswahl-2005",
    "btw09_wbz.zip": "bundestagswahl-2009",
    "btw13_wbz.zip": "bundestagswahl-2013",
    "btw17_wbz.zip": "bundestagswahl-2017",
    "btw21_wbz.zip": "bundestagswahl-2021",
    "btw25_wbz.zip": "bundestagswahl-2025",
    "B_VII_5_5_1984.pdf": "europawahl-1984",
    "B_VII_5_5_1989.pdf": "europawahl-1989",
    "B_VII_5_5_1994.pdf": "europawahl-1994",
    "B_VII_5_5_1999.pdf": "europawahl-1999",
    "B_VII_5_5_04_S.pdf": "europawahl-2004",
    "ew09_wbz.zip": "europawahl-2009",
    "ew14_wbz.zip": "europawahl-2014",
    "ew19_wbz.zip": "europawahl-2019",
    "ew24_wbz.zip": "europawahl-2024",
    "1226-1-7-80-9-54.pdf": "landtagswahl-1954",
    "B_VII_2_5_1979.pdf": "landtagswahl-1979",
    "B_VII_2_5_1983.pdf": "landtagswahl-1983",
    "B_VII_2_5_1987.pdf": "landtagswahl-1987",
    "B_VII_2_5_1988.pdf": "landtagswahl-1988",
    "B_VII_2_5_1992.pdf": "landtagswahl-1992",
    "Schleswig-Holstein_1996_Landtagswahl_Infodat.xlsx": "landtagswahl-1996",
    "Schleswig-Holstein_2000_Landtagswahl.xls": "landtagswahl-2000",
    "Landtagswahl_2005_in_Schleswig-Holstein_Ergebnisse_der_Wahlbezirke.xlsx": "landtagswahl-2005",
    "DatenL2009Wb.xls": "landtagswahl-2009",
    "Schleswig-Holstein_2012_Landtag.xls": "landtagswahl-2012",
    "LTW2017_e_Inter_Down_5.xlsx": "landtagswahl-2017",
    "ltw_2022/ergebnis-download.csv": "landtagswahl-2022",
    "B_VII_3_5_1974.pdf": "kreiswahl-1974",
    "B_VII_3_5_1978.pdf": "kreiswahl-1978",
    "B_VII_3_5_1982.pdf": "kreiswahl-1982",
    "B_VII_3_5_1986.pdf": "kreiswahl-1986",
    "B_VII_3_5_1990.pdf": "kreiswahl-1990",
    "sh_1994.xlsx": "kreiswahl-1994",
    "sh_1998.xlsx": "kreiswahl-1998",
    "sh_2003.xlsx": "kreiswahl-2003",
    "DatenK2008Wb.xls": "kreiswahl-2008",
    "sh_gemeindewahlen_2013.xlsx": "kreiswahl-2013",
    "SH-WB-Kommunalwahl-2018-endgueltige-Ergebnisse_erg%C3%A4nzt.xlsx": "kreiswahl-2018",
    "ergebnis-download-kreiswahl.csv": "kreiswahl-2023",
    "GW2008/malente.htm": "gemeindewahl-2008",
    "ergebniszusammenstellung_gemeindewahl_2018_001.pdf": "gemeindewahl-2018",
    "grw/ergebnis-download-gemeindewahl.csv": "gemeindewahl-2023",
    "bw2016.js": "buergermeisterwahl-2016",
    "finales_ergebnis_der_bm-wahl_am_08.05.2022.pdf": "buergermeisterwahl-2022",
}


def expected_vote_elections(research_note: Path) -> dict[str, tuple[int, int, int]]:
    """Read expected (entitled, voters, valid) totals for all 54 vote elections from the research note."""
    expected: dict[str, tuple[int, int, int]] = {}
    for line in research_note.read_text(encoding="utf-8").splitlines():
        nums = _NUMS_RE.search(line)
        if not nums:
            continue
        for token, slug in _FILE_TO_SLUG.items():
            if token in line:
                expected[slug] = (
                    int(nums.group("entitled").replace(",", "")),
                    int(nums.group("voters").replace(",", "")),
                    int(nums.group("valid").replace(",", "")),
                )
                break
    assert len(expected) == 54, (
        f"expected 54 vote elections in research note, got {sorted(expected)}"
    )
    return expected


def assert_historical_report_elections(base: Path) -> None:
    """Assert provenance, postal bases, references and seats for the 25 transcribed-report elections."""
    council = json.loads((base / "council.json").read_text(encoding="utf-8"))
    assert [e["election"] for e in council["earlier"]] == [
        "gemeindewahl-2018",
        "gemeindewahl-2013",
        "gemeindewahl-2008",
        "gemeindewahl-2003",
        "gemeindewahl-1998",
        "gemeindewahl-1994",
        "gemeindewahl-1990",
        "gemeindewahl-1986",
        "gemeindewahl-1982",
        "gemeindewahl-1978",
        "gemeindewahl-1974",
    ]

    for slug in (
        "gemeindewahl-1974",
        "gemeindewahl-1978",
        "gemeindewahl-1982",
        "gemeindewahl-1986",
        "gemeindewahl-1990",
        "gemeindewahl-1994",
        "gemeindewahl-1998",
    ):
        detail = json.loads((base / "elections" / f"{slug}.json").read_text(encoding="utf-8"))
        assert detail["election"]["coverage"] == "seats_only", slug
        assert detail["result"] == [], slug
        assert detail["seats"] is not None and detail["seats"]["total"] in (19, 23), slug
        assert detail["sources"][0]["channel"] == "transcribed", slug
        assert all(c["passed"] is True for c in detail["checks"]), slug

    kw74 = json.loads((base / "elections" / "kreiswahl-1974.json").read_text(encoding="utf-8"))
    assert kw74["result"][0]["turnout"]["basis"] == "unknown"
    assert kw74["sources"][0]["channel"] == "transcribed"
    for slug in ("kreiswahl-1978", "kreiswahl-1982", "kreiswahl-1986", "kreiswahl-1990"):
        kw_h = json.loads((base / "elections" / f"{slug}.json").read_text(encoding="utf-8"))
        assert kw_h["result"][0]["turnout"]["basis"] == "all", slug
        assert kw_h["sources"][0]["channel"] == "transcribed", slug
        assert kw_h["seats"] is None, slug

    pre_reunification_name = {
        "de": "Bundesgebiet ohne Berlin",
        "en": "Federal territory excluding Berlin",
    }
    germany_name = {"de": "Deutschland", "en": "Germany"}

    for slug in ("bundestagswahl-1972", "bundestagswahl-1976"):
        bw_h = json.loads((base / "elections" / f"{slug}.json").read_text(encoding="utf-8"))
        assert [c["turnout"]["basis"] for c in bw_h["result"]] == [
            "without_postal",
            "without_postal",
        ], slug
        assert len(bw_h["references"]) == 1 and bw_h["references_reason"] is None, slug
        ref = bw_h["references"][0]
        assert ref["area"]["name"] == pre_reunification_name, slug
        assert [c["turnout"]["basis"] for c in ref["result"]] == ["all", "all"], slug
        assert all(c["turnout"]["turnout_percent"] is not None for c in ref["result"]), slug
        for c in bw_h["result"]:
            for opt in c["options"]:
                ag = opt["against"][0]
                assert ag["points"] is None, slug
                assert ag["reason"] is not None, slug
            cdu = next(o for o in c["options"] if o["party_key"] == "cdu")
            assert cdu["against"][0]["name"] == "CDU/CSU", slug
            assert cdu["against"][0]["share_percent"] is not None, slug
            assert "CDU/CSU" in cdu["against"][0]["reason"]["de"], slug
            assert "CDU/CSU" in cdu["against"][0]["reason"]["en"], slug
        prim_src = next(s for s in bw_h["sources"] if s["role"] == "primary")
        ref_src = next(s for s in bw_h["sources"] if s["role"] == "reference")
        assert prim_src["channel"] == "transcribed", slug
        assert ref_src["channel"] == "official", slug

    expected_eu_postal = {
        "europawahl-1984": (364, pre_reunification_name),
        "europawahl-1989": (482, pre_reunification_name),
        "europawahl-1994": (462, germany_name),
        "europawahl-1999": (397, germany_name),
        "europawahl-2004": (362, germany_name),
    }
    for slug, (exp_postal, exp_area_name) in expected_eu_postal.items():
        eu_h = json.loads((base / "elections" / f"{slug}.json").read_text(encoding="utf-8"))
        assert eu_h["result"][0]["turnout"]["basis"] == "all", slug
        assert eu_h["ballot_box_result"][0]["turnout"]["basis"] == "ballot_box", slug
        assert (
            eu_h["result"][0]["turnout"]["voters"]
            - eu_h["ballot_box_result"][0]["turnout"]["voters"]
            == exp_postal
        ), slug
        assert len(eu_h["references"]) == 1 and eu_h["references_reason"] is None, slug
        ref = eu_h["references"][0]
        assert ref["area"]["name"] == exp_area_name, slug
        assert ref["result"][0]["turnout"]["basis"] == "all", slug
        assert ref["result"][0]["turnout"]["turnout_percent"] is not None, slug
        cdu_opt = next(o for o in eu_h["result"][0]["options"] if o["party_key"] == "cdu")
        assert cdu_opt["against"][0]["points"] is not None, slug
        prim_src = next(s for s in eu_h["sources"] if s["role"] == "primary")
        ref_src = next(s for s in eu_h["sources"] if s["role"] == "reference")
        assert prim_src["channel"] == "transcribed", slug
        assert ref_src["channel"] == "official", slug


EXPECTED_MALENTE_NOTE_KINDS: dict[str, tuple[str, ...]] = {
    "buergermeisterwahl-2016": ("reading", "valid_votes_summed"),
    "buergermeisterwahl-2022": ("reading",),
    "bundestagswahl-1972": ("provenance",),
    "bundestagswahl-1976": ("provenance",),
    "bundestagswahl-1980": ("provenance",),
    "bundestagswahl-1983": ("provenance",),
    "bundestagswahl-1987": ("provenance",),
    "bundestagswahl-1990": ("provenance",),
    "bundestagswahl-1994": ("provenance",),
    "bundestagswahl-1998": ("provenance",),
    "europawahl-1984": ("provenance",),
    "europawahl-1989": ("provenance",),
    "europawahl-1994": ("provenance",),
    "europawahl-1999": ("provenance",),
    "europawahl-2004": ("provenance",),
    "gemeindewahl-1974": ("provenance",),
    "gemeindewahl-1978": ("provenance",),
    "gemeindewahl-1982": ("provenance",),
    "gemeindewahl-1986": ("provenance",),
    "gemeindewahl-1990": ("provenance",),
    "gemeindewahl-1994": ("provenance",),
    "gemeindewahl-1998": ("provenance",),
    "kreiswahl-1974": ("reading",),
    "kreiswahl-1978": ("reading",),
    "kreiswahl-1982": ("reading",),
    "kreiswahl-1986": ("reading",),
    "kreiswahl-1990": ("reading",),
    "kreiswahl-1994": ("reading",),
    "kreiswahl-1998": ("reading",),
    "kreiswahl-2003": ("reading",),
    "kreiswahl-2008": ("reading",),
    "kreiswahl-2013": ("reading",),
    "kreiswahl-2018": ("reading",),
    "kreiswahl-2023": ("reading",),
    "landtagswahl-1954": ("reading", "provenance"),
    "landtagswahl-1979": ("reading", "provenance"),
    "landtagswahl-1983": ("reading", "provenance"),
    "landtagswahl-1987": ("reading", "provenance"),
    "landtagswahl-1988": ("reading", "provenance"),
    "landtagswahl-1992": ("reading", "provenance"),
    "landtagswahl-1996": ("reading", "reading"),
    "landtagswahl-2000": ("reading",),
    "landtagswahl-2012": ("reading",),
}


def assert_malente_election_note_kinds(base: Path) -> None:
    """Assert the exact note ``kind`` tuple for every published Malente election."""
    actual: dict[str, tuple[str, ...]] = {}
    for path in sorted((base / "elections").glob("*.json")):
        detail = json.loads(path.read_text(encoding="utf-8"))
        notes = detail.get("notes", [])
        if notes:
            actual[path.stem] = tuple(n["kind"] for n in notes)
    assert actual == EXPECTED_MALENTE_NOTE_KINDS
