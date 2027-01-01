"""The recount on invented originals: it agrees, it turns red, it uses nothing of ours."""

from __future__ import annotations

import ast
import importlib
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from wahlen.freeze import freeze_instance

from ._xlsx_writer import write_minimal_xlsx

pytestmark = [pytest.mark.integration, pytest.mark.timeout(60)]

SYSTEM = Path(__file__).resolve().parents[1] / "system"
sys.path.insert(0, str(SYSTEM))
recount = importlib.import_module("recount")
sources = importlib.import_module("recount_sources")
sums = importlib.import_module("recount_sums")

_SLUGS = ("bundestagswahl-2013", "bundestagswahl-2017", "bundestagswahl-2021", "europawahl-2024")


def _frozen(
    tmp_path: Path, build: Callable[[Path], tuple[Path, Path]], catalogue_dir: Path
) -> tuple[Path, Path, Path]:
    instance, archive = build(tmp_path)
    (instance / "elections" / "recount.toml").write_text(
        "".join(f'[[election]]\nslug = "{slug}"\nreader = "federal_zip"\n' for slug in _SLUGS),
        encoding="utf-8",
    )
    out = tmp_path / "out"
    freeze_instance(instance, archive, out, catalogue_dir=catalogue_dir)
    return instance, archive, out


def _answer(out: Path, slug: str) -> Path:
    return next(out.glob(f"v1/elections/*/elections/{slug}.json"))


def _edit(path: Path, change: Callable[[dict[str, Any]], None]) -> None:
    answer = json.loads(path.read_text("utf-8"))
    change(answer)
    path.write_text(json.dumps(answer), encoding="utf-8")


def test_recount_agrees_and_turns_red_on_one_changed_figure(
    tmp_path: Path,
    empty_catalogue: Path,
    build_invented_municipality: Callable[[Path], tuple[Path, Path]],
    sandbox_worker_if_no_bwrap: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    instance, archive, out = _frozen(tmp_path, build_invented_municipality, empty_catalogue)
    argv = [
        "--answers",
        str(out),
        "--instance",
        str(instance),
        "--catalogue",
        str(empty_catalogue),
        "--archive",
        str(archive),
    ]

    assert recount.main([*argv, "--seed", "5"]) == 0
    text = capsys.readouterr().out
    assert "recount seed 5" in text
    assert "0 differences." in text
    tallies = recount.recount(
        out, instance, {"default": archive}, districts=0, catalogue_dir=empty_catalogue
    )
    assert [t.slug for t in tallies] == list(_SLUGS)
    assert all(t.figures > 20 and not t.differences for t in tallies)
    drawn = [
        t.drawn
        for t in recount.recount(
            out, instance, {"default": archive}, districts=2, catalogue_dir=empty_catalogue
        )
    ]
    again = [
        t.drawn
        for t in recount.recount(
            out, instance, {"default": archive}, districts=2, catalogue_dir=empty_catalogue
        )
    ]
    assert drawn == again and all(len(d) == 2 for d in drawn)

    def one_vote(answer: dict[str, Any]) -> None:
        answer["units"][0]["contests"][0]["options"][0]["votes"] += 1

    _edit(_answer(out, "bundestagswahl-2017"), one_vote)
    red = recount.recount(
        out, instance, {"default": archive}, districts=0, catalogue_dir=empty_catalogue
    )
    assert [t.slug for t in red if t.differences] == ["bundestagswahl-2017"]
    assert recount.main([*argv, "--districts", "0"]) == 1


def test_recount_recomputes_the_shares_of_a_place(
    tmp_path: Path,
    empty_catalogue: Path,
    build_invented_municipality: Callable[[Path], tuple[Path, Path]],
    sandbox_worker_if_no_bwrap: None,
) -> None:
    instance, archive, out = _frozen(tmp_path, build_invented_municipality, empty_catalogue)

    def one_share(answer: dict[str, Any]) -> None:
        options = answer["places"][0]["contests"][0]["options"]
        next(o for o in options if o["share_percent"])["share_percent"] += 10

    _edit(_answer(out, "bundestagswahl-2017"), one_share)
    red = recount.recount(
        out, instance, {"default": archive}, districts=0, catalogue_dir=empty_catalogue
    )
    assert [t.slug for t in red if t.differences] == ["bundestagswahl-2017"]


def test_place_sums_hold_where_the_municipality_lacks_postal_votes(
    tmp_path: Path,
    empty_catalogue: Path,
    build_invented_municipality: Callable[[Path], tuple[Path, Path]],
    sandbox_worker_if_no_bwrap: None,
) -> None:
    _, _, out = _frozen(tmp_path, build_invented_municipality, empty_catalogue)
    path = _answer(out, "europawahl-2024")
    answer = json.loads(path.read_text("utf-8"))
    # The postal votes were counted elsewhere: the ballot boxes are all there is.
    answer["units"] = [u for u in answer["units"] if u["basis"] != "postal"]
    answer["result"], answer["ballot_box_result"] = answer["ballot_box_result"], []
    for contest in answer["result"]:
        contest["turnout"]["basis"] = "without_postal"
    outcome = sums.check_election(answer)
    assert outcome.figures > 5 and not outcome.differences
    answer["places"][0]["contests"][0]["turnout"]["voters"] += 1
    assert sums.check_election(answer).differences


def test_place_sums_hold_and_turn_red(
    tmp_path: Path,
    empty_catalogue: Path,
    build_invented_municipality: Callable[[Path], tuple[Path, Path]],
    sandbox_worker_if_no_bwrap: None,
) -> None:
    _, _, out = _frozen(tmp_path, build_invented_municipality, empty_catalogue)
    outcomes = {s.slug: s for s in sums.check_answers(out)}
    assert not any(s.differences for s in outcomes.values())
    assert outcomes["bundestagswahl-2017"].figures > 10
    # 2013 is declared unresolved: no places, and the list says so.
    assert outcomes["bundestagswahl-2013"].figures == 0
    assert outcomes["bundestagswahl-2013"].not_compared

    def one_voter(answer: dict[str, Any]) -> None:
        answer["places"][0]["contests"][0]["turnout"]["voters"] += 1

    _edit(_answer(out, "europawahl-2024"), one_voter)
    red = [s for s in sums.check_answers(out) if s.differences]
    assert [s.slug for s in red] == ["europawahl-2024"]
    assert "voters" in red[0].differences[0]


def test_repeated_figures_hold_and_turn_red(
    tmp_path: Path,
    empty_catalogue: Path,
    build_invented_municipality: Callable[[Path], tuple[Path, Path]],
    sandbox_worker_if_no_bwrap: None,
) -> None:
    _, _, out = _frozen(tmp_path, build_invented_municipality, empty_catalogue)
    repeats = sums.check_repeats(out)
    assert not [d for s in repeats for d in s.differences]
    assert {s.slug.split("/")[0] for s in repeats} == {"history", "turnout", "places"}
    assert sum(s.figures for s in repeats) > 100

    def one_voter(history: dict[str, Any]) -> None:
        history["turnout"]["points"][0]["turnout"]["voters"] += 1

    def one_vote(place: dict[str, Any]) -> None:
        points = place["kinds"][0]["series"][0]["points"]
        next(p for p in points if p["votes"] is not None)["votes"] += 1

    _edit(next(out.glob("v1/elections/*/history/federal.json")), one_voter)
    _edit(next(out.glob("v1/elections/*/places/westfeld.json")), one_vote)
    red = [s.slug for s in sums.check_repeats(out) if s.differences]
    assert red == ["history/federal", "places/westfeld"]


def test_recount_shares_no_code_with_the_readers() -> None:
    for name in (
        "recount.py",
        "recount_catalogue.py",
        "recount_references.py",
        "recount_sources.py",
        "recount_sums.py",
    ):
        tree = ast.parse((SYSTEM / name).read_text(encoding="utf-8"))
        imported = {
            (node.module if isinstance(node, ast.ImportFrom) else alias.name).split(".")[0]
            for node in ast.walk(tree)
            if isinstance(node, ast.Import | ast.ImportFrom)
            for alias in node.names
        }
        assert not imported & {"election_files", "wahlen", "malenter", "python_calamine"}, name


_CODED = {
    "number": "Nr",
    "name": "Name",
    "name_row": 0,
    "header_row": 1,
    "match": [{"column": "Gemeinde", "equals": "Musterhausen"}],
    "turnout": {"entitled": "A", "with_card": "A2", "voters": "B"},
    "contest": [{"kind": "single", "invalid": "C", "valid": "D", "option_prefix": "D"}],
}


def test_reads_a_workbook_by_codes_and_by_letters(tmp_path: Path) -> None:
    path = tmp_path / "table.xlsx"
    write_minimal_xlsx(
        path,
        [
            (
                "Sheet",
                [
                    ["", "", "", "", "", "", "", "", "", "CDU\nErststimmen", "Frei-\nWahl"],
                    ["Nr", "Gemeinde", "Name", *[""] * 8],
                    ["", "", "", "A", "A2", "B", "", "C", "D", "D1", "D2"],
                    [1001, "Musterhausen", "Nord", 100, 10, 60, "", 2, 58, 40, 18],
                    [2001, "Anderswo", "Süd", 90, 9, 50, "", 0, 50, 25, 25],
                ],
            )
        ],
    )
    rows = next(iter(sources.xlsx_sheets(path).values()))
    coded = sources.read_coded(rows, _CODED)
    letters = sources.read_letters(
        rows,
        {
            "number": "A",
            "name": "C",
            "match": [{"column": "B", "equals": "Musterhausen"}],
            "turnout": {"entitled": "D", "with_card": "E", "voters": "F"},
            "contest": [
                {
                    "kind": "single",
                    "invalid": "H",
                    "valid": "I",
                    "first": "J",
                    "options": ["CDU", "FreiWahl"],
                }
            ],
        },
    )
    assert coded.districts == letters.districts
    (row,) = coded.districts
    assert (row.number, row.name, row.postal) == ("001", "Nord", False)
    assert row.contests["single"].turnout == {
        "entitled": 100,
        "with_card": 10,
        "voters": 60,
        "invalid": 2,
        "valid": 58,
    }
    assert row.contests["single"].votes == {"CDU": 40, "FreiWahl": 18}


def test_reads_a_portal_csv_with_its_field_description(tmp_path: Path) -> None:
    csv = tmp_path / "portal.csv"
    csv.write_text(
        ";".join(["Gemeinde", "Nr", "A", "A2", "B", "C", "D", "D1", "D2"])
        + "\n0315900160160001;7;100;10;60;2;58;58;\n",
        encoding="utf-8",
    )
    companion = tmp_path / "fields.xlsx"
    write_minimal_xlsx(
        companion,
        [
            (
                "Kreis",
                [
                    ["Gemeinde", "Schlüssel", "Feld", "Kurz", "Lang"],
                    ["Musterhausen", "1059", "D1", "CDU", "Christlich "],
                    ["", "", "D2", "SPD", "Sozial "],
                    ["Anderswo", "1060", "D1", "X", "Anderes"],
                ],
            ),
            ("Land", [["", "", "CDU", "SPD"], ["Gemeinde", "Nr", "D1", "D2"]]),
        ],
    )
    by_key = sources.companion_names(companion, {"sheet": "Kreis", "key": "1059"})
    assert by_key == {"D1": "Christlich", "D2": "Sozial"}
    by_row = sources.companion_names(companion, {"sheet": "Land", "name_row": 0, "code_row": 1})
    assert by_row == {"D1": "CDU", "D2": "SPD"}
    layout = {
        "number": "Nr",
        "match": [{"column": "Gemeinde", "prefix": "031590016016"}],
        "turnout": {"entitled": "A", "with_card": "A2", "voters": "B"},
        "contest": [{"kind": "single", "invalid": "C", "valid": "D", "option_prefix": "D"}],
    }
    (row,) = sources.read_coded(sources.csv_rows(csv), layout, by_key).districts
    assert row.number == "7"
    assert row.contests["single"].votes == {"Christlich": 58}


def test_reads_the_arrays_of_a_result_script(tmp_path: Path) -> None:
    script = tmp_path / "result.js"
    script.write_bytes(
        b"var beznamen=new Array('Anderswo (16.2.1)',\n'Musterhausen 3 (16.15.3)');\n"
        b"pnamen=new Array('CDU','GR&Uuml;NE',\"W\\u00E4hler/<BR>innen\","
        b'"Wahlbe-<BR>rechtigte");\n'
        b"vglerg=new Array(1,2,3,4);\nerg=new Array(1,2,3,4,\n30,20,51,99);\n"
    )
    layout = {
        "row": r"^Musterhausen (\d+) \(",
        "contest": [{"kind": "single", "names": "pnamen", "values": "erg"}],
    }
    (row,) = sources.read_pcwahl(script, layout).districts
    assert row.number == "3"
    assert row.contests["single"].turnout == {"voters": 51, "entitled": 99}
    assert row.contests["single"].votes == {"CDU": 30, "GRÜNE": 20}


def test_reads_a_page_with_one_table(tmp_path: Path) -> None:
    lines = [
        ["Wahlberechtigte", "1.200", ""],
        ["Wähler", "700", "58,3%"],
        ["Ungültig", "10", "1,4%"],
        ["Gültig", "690", "98,6%"],
        ["CDU", "400", "58,0%", "7"],
        ["SPD", "290", "42,0%", "4"],
        ["Gesamt", "690", "100,0%", "11"],
    ]
    page = tmp_path / "page.htm"
    page.write_text(
        "<table>"
        + "".join(f"<tr>{''.join(f'<td>{c}</td>' for c in line)}</tr>" for line in lines)
        + "</table>",
        encoding="utf-8",
    )
    read = sources.read_html_total(
        page,
        {
            "kind": "single",
            "turnout": {
                "entitled": "Wahlberechtigte",
                "voters": "Wähler",
                "invalid": "Ungültig",
                "valid": "Gültig",
            },
        },
    )
    (total,) = read.totals
    assert total.contests["single"].turnout == {
        "entitled": 1200,
        "voters": 700,
        "invalid": 10,
        "valid": 690,
    }
    assert total.contests["single"].votes == {"CDU": 400, "SPD": 290}
    assert read.seats == {"total": 11, "by_name": {"CDU": 7, "SPD": 4}}


def test_reads_the_lines_of_a_printed_table() -> None:
    text = """
                                  Wahlber.  Wähler  CDU   SPD
   1    Oberdorf                      310     200   120    70     64,52%     Stimmen
                                                                             1111   2222
   9    Ort 9 - Haus am See           900     500   300   180     55,56%
     in %                            90,0    10,0
 Gesamtstimmen                      1.210     700   420   250
"""
    read = sources.parse_pdf_table(
        text, {"kind": "single", "columns": ["entitled", "voters", "=CDU", "=SPD"]}
    )
    assert [(r.number, r.name) for r in read.districts] == [
        ("1", "Oberdorf"),
        ("9", "Ort 9 - Haus am See"),
    ]
    assert read.districts[1].contests["single"].votes == {"CDU": 300, "SPD": 180}
    assert read.totals[0].contests["single"].turnout == {"entitled": 1210, "voters": 700}


def test_reads_a_total_with_seats_of_women_and_men() -> None:
    rows = [
        ["Key", "Regulär", "Gesamt", "A", "B", "C", "D", "1", "CDU", "", "2", "SPD"],
        ["7", "23", "28", "900", "400", "6", "394", "300", "2", "7", "94", "4", "2"],
    ]
    read = sources.read_group_total(
        rows,
        {
            "kind": "single",
            "match": {"column": "A"},
            "equals": "7",
            "name_row": 0,
            "first": "H",
            "seats_regular": "B",
            "seats_total": "C",
            "turnout": {"entitled": "D", "voters": "E", "invalid": "F", "valid": "G"},
        },
    )
    assert read.totals[0].contests["single"].votes == {"CDU": 300, "SPD": 94}
    assert read.seats == {"regular": 23, "total": 28, "women_men": {"CDU": (2, 7), "SPD": (4, 2)}}
