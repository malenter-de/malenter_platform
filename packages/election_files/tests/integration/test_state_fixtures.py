"""Integration tests for state, county, municipal and portal readers using invented fixtures.

Every fixture uses invented municipalities in state 99:
- ``Neuburg am See`` (county 77, association 0042, municipality 042 -> ARS ``990770042042``, AGS ``99077042``)
- ``Altdorf-West`` (twin ending in county 78 -> ARS ``990787877042``, AGS ``99078042``)
- ``Seestadt`` (independent city / kreisfreie Stadt -> 5-digit ``99001``, AGS ``99001000``)
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from election_files import (
    ElectionFileError,
    HeaderlessColumn,
    HeaderlessLayout,
    read_election_file,
    reading_from_json,
    reading_to_json,
)
from election_files.zip_io import sha256_file

from ._xlsx_helper import CITY_KEY, TARGET_AGS, TARGET_ARS, write_minimal_xlsx

pytestmark = pytest.mark.integration

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"
HEADERLESS_XLS = FIXTURES_DIR / "invented_headerless.xls"


def _invented_headerless_layout(digest: str) -> HeaderlessLayout:
    cols = (
        HeaderlessColumn("statistical_key", "EF1", "Statistische Kennziffer"),
        HeaderlessColumn("district_name", "EF2", "Kreisname"),
        HeaderlessColumn("municipality_name", "EF3", "Gemeindename"),
        HeaderlessColumn("unit_name", "EF4", "Name bzw. Bezeichnung des Wahlbezirkes"),
        HeaderlessColumn("association_code", "EF5", "Ämterschlüssel"),
        HeaderlessColumn("association_name", "EF6", "Ämtername"),
        HeaderlessColumn("entitled_without_card", "A1", "A1"),
        HeaderlessColumn("entitled_with_card", "A2", "A2"),
        HeaderlessColumn("entitled_added", "A3", "A3"),
        HeaderlessColumn("entitled", "A", "A"),
        HeaderlessColumn("voters_without_card", "B1", "B1"),
        HeaderlessColumn("voters_ballot_box_with_card", "B2a", "B2a"),
        HeaderlessColumn("voters_postal", "B2b", "B2b"),
        HeaderlessColumn("voters", "B", "B"),
        HeaderlessColumn("single_invalid", "C", "C"),
        HeaderlessColumn("single_valid", "D", "D"),
        HeaderlessColumn("single_option", "D1", "ALP"),
        HeaderlessColumn("single_option", "D2", "BVP"),
        HeaderlessColumn("single_option", "D3", "CVP"),
        HeaderlessColumn("single_option", "D4", "Wählergruppen", option_kind="group"),
    )
    return HeaderlessLayout(
        sha256=digest,
        description_document="InventedInfo.pdf",
        description_page=3,
        election_kind="district_council",
        mixed_kreisfreie=True,
        election_date=date(2008, 5, 25),
        year=2008,
        result_status="final",
        state_prefix="990",
        note=None,
        columns=cols,
    )


def test_headerless_binary_xls_fixture_and_unknown_headerless_refusal() -> None:
    assert HEADERLESS_XLS.is_file()
    digest = sha256_file(HEADERLESS_XLS)

    # Without a declared layout matching its SHA-256, headerless workbooks are refused.
    with pytest.raises(ElectionFileError, match="no declared column layout"):
        read_election_file(HEADERLESS_XLS)

    layout = _invented_headerless_layout(digest)
    full = read_election_file(HEADERLESS_XLS, extra_headerless_layouts={digest: layout})
    assert full.election.kind is None
    assert any(n.code == "mixed_election_kinds" for n in full.notes)
    assert any(n.code == "headerless_layout" and "p. 3" in n.message for n in full.notes)
    by_area = {u.area_key: u.election_kind for u in full.units}
    assert by_area["99001000"] == "municipal_council"
    assert by_area["99077042"] == "district_council"
    assert by_area["99078042"] == "district_council"
    assert reading_from_json(reading_to_json(full)) == full

    # Filtering to Neuburg am See excludes twin-ending Altdorf-West (99078042).
    neuburg = read_election_file(
        HEADERLESS_XLS, key=TARGET_ARS, extra_headerless_layouts={digest: layout}
    )
    assert neuburg.election.kind == "district_council"
    assert [u.number for u in neuburg.units] == ["001", "002"]
    assert all(u.area_key == TARGET_AGS and u.postal_mode == "included" for u in neuburg.units)

    city = read_election_file(
        HEADERLESS_XLS, key=CITY_KEY, extra_headerless_layouts={digest: layout}
    )
    assert city.election.kind == "municipal_council"
    assert len(city.units) == 1 and city.units[0].election_kind == "municipal_council"


def test_headed_state_workbook_with_merged_headers_and_postal_linking(tmp_path: Path) -> None:
    # Two-vote state workbook with separate single-municipality postal row (77942001)
    # and twin-ending county 78 row (78042001).
    rows = [
        ["Endgültige Ergebnisse der Landtagswahl in Testland 2017"],
        [
            "Statistische Kennziffer",
            "Kreisname",
            "Gemeindename",
            "Name bzw. Bezeichnung des Wahlbezirkes",
            "Ämterschlüssel",
            "Ämtername",
            "Wahlberechtigte ohne Sperrvermerk",
            "Wahlberechtigte mit Sperrvermerk",
            "Wahlberechtigte gem. § 17 Abs. 3 LWO",
            "Wahlberechtigte insgesamt",
            "Urnenwähler lt. Stimmabgabevermerk",
            "Urnenwähler mit Wahlschein",
            "Briefwähler",
            "Wähler insgesamt",
            "Ungültige Erststimmen",
            "Gültige Erststimmen",
            "ALP Erststimmen",
            "BVP Erststimmen",
            "Ungültige Zweitstimmen",
            "Gültige Zweitstimmen",
            "ALP Zweitstimmen",
            "BVP Zweitstimmen",
        ],
        [
            "",
            "",
            "",
            "",
            "",
            "",
            "A1",
            "A2",
            "A3",
            "A",
            "B1",
            "B2a",
            "B2b",
            "B",
            "C",
            "D",
            "D1",
            "D2",
            "E",
            "F",
            "F1",
            "F2",
        ],
        [
            "77042001",
            "Seelandkreis",
            "Neuburg am See",
            "Dorfsaal",
            42,
            "Neuburg",
            260,
            40,
            0,
            300,
            150,
            0,
            0,
            150,
            2,
            148,
            90,
            58,
            1,
            149,
            88,
            61,
        ],
        [
            "77942001",
            "Seelandkreis",
            "",
            "Neuburg Briefwahl",
            42,
            "Neuburg",
            0,
            0,
            0,
            0,
            0,
            0,
            35,
            35,
            1,
            34,
            20,
            14,
            0,
            35,
            19,
            16,
        ],
        [
            "78042001",
            "Nachbarkreis",
            "Altdorf-West",
            "Rathaus",
            77,
            "Altdorf",
            190,
            10,
            0,
            200,
            110,
            0,
            8,
            118,
            1,
            117,
            60,
            57,
            2,
            116,
            61,
            55,
        ],
    ]
    wb_path = write_minimal_xlsx(tmp_path / "state_headed.xlsx", [("2017", rows, ["A1:F1"], None)])

    reading = read_election_file(wb_path, key=TARGET_ARS, state_prefix="990")
    assert reading.election.kind == "state"
    assert reading.election.year == 2017
    assert reading.result_status == "final"
    assert [(u.kind, u.postal_mode, u.number) for u in reading.units] == [
        ("ballot_box", "separate", "001"),
        ("postal", None, "001"),
    ]
    assert any(n.code == "duplicate_unit_number_across_kinds" for n in reading.notes)
    assert sum(u.contests[1].turnout.valid or 0 for u in reading.units) == 184
    assert reading_from_json(reading_to_json(reading)) == reading


def test_independent_city_postal_9xx_without_amt_maps_to_city(tmp_path: Path) -> None:
    """Reproduce H1: city postal row ``01912950`` without Amt belongs to city ``99001000``."""
    rows = [
        ["Endgültiges Ergebnis der Landtagswahl 2017 in Testland"],
        [
            "Statistische Kennziffer",
            "Kreisname",
            "Gemeindename",
            "Name bzw. Bezeichnung des Wahlbezirkes",
            "Ämterschlüssel",
            "Ämtername",
            "Wahlberechtigte ohne Sperrvermerk",
            "Wahlberechtigte mit Sperrvermerk",
            "Wahlberechtigte nach § 16",
            "Wahlberechtigte insgesamt",
            "Wähler ohne Wahlschein",
            "Wähler mit Wahlschein Urne",
            "Briefwähler",
            "Wähler insgesamt",
            "Ungültige Stimmen",
            "Gültige Stimmen",
            "ALP",
            "BVP",
        ],
        [
            "",
            "",
            "",
            "",
            "",
            "",
            "A1",
            "A2",
            "A3",
            "A",
            "B1",
            "B2a",
            "B2b",
            "B",
            "C",
            "D",
            "D1",
            "D2",
        ],
        [
            "01000001",
            "Seestadt",
            "Seestadt",
            "Seestadt 001",
            "",
            "",
            300,
            60,
            0,
            360,
            200,
            0,
            0,
            200,
            2,
            198,
            110,
            88,
        ],
        [
            "01912950",
            "Seestadt",
            "",
            "Seestadt 950",
            "",
            "",
            0,
            0,
            0,
            0,
            0,
            0,
            50,
            50,
            1,
            49,
            29,
            20,
        ],
    ]
    wb_path = write_minimal_xlsx(tmp_path / "city_postal_912.xlsx", [("2017", rows, None, None)])

    reading = read_election_file(wb_path, key=CITY_KEY, state_prefix="990")
    assert [(u.area_key, u.kind, u.postal_mode, u.number) for u in reading.units] == [
        (CITY_KEY, "ballot_box", "separate", "001"),
        (CITY_KEY, "postal", None, "950"),
    ]
    assert not any(n.code == "postal_mode_unstated" for n in reading.notes)


def test_zero_entitled_postal_row_under_municipality_key_is_postal(tmp_path: Path) -> None:
    """Reproduce H2: ``A=0, B=B2b>0`` row keyed ``01000951`` is postal, ballot box is separate."""
    rows = [
        ["Endgültige Ergebnisse der Kommunalwahlen 2018 in Testland"],
        [
            "Statistische Kennziffer",
            "Kreisname",
            "Gemeindename",
            "Wahlberechtigte ohne Sperrvermerk",
            "Wahlberechtigte mit Sperrvermerk",
            "Wahlberechtigte nach § 16",
            "Wahlberechtigte insgesamt",
            "Wähler ohne Wahlschein",
            "Wähler mit Wahlschein Urne",
            "Briefwähler",
            "Wähler insgesamt",
            "Ungültige Stimmen",
            "Gültige Stimmen",
            "ALP",
            "BVP",
        ],
        [
            "",
            "",
            "",
            "A1",
            "A2",
            "A3",
            "A",
            "B1",
            "B2a",
            "B2b",
            "B",
            "C",
            "D",
            "D1",
            "D2",
        ],
        [
            "01000001",
            "Seestadt",
            "Seestadt",
            250,
            50,
            0,
            300,
            150,
            0,
            0,
            150,
            2,
            148,
            80,
            68,
        ],
        [
            "01000951",
            "Seestadt",
            "Seestadt",
            0,
            0,
            0,
            0,
            0,
            0,
            45,
            45,
            1,
            44,
            24,
            20,
        ],
    ]
    wb_path = write_minimal_xlsx(tmp_path / "county_postal_000.xlsx", [("2018", rows, None, None)])

    reading = read_election_file(wb_path, key=CITY_KEY, state_prefix="990")
    assert [(u.area_key, u.kind, u.postal_mode, u.number) for u in reading.units] == [
        (CITY_KEY, "ballot_box", "separate", "001"),
        (CITY_KEY, "postal", None, "951"),
    ]
    assert not any(n.code == "postal_mode_unstated" for n in reading.notes)


def test_municipal_seat_table_reads_seats_and_skips_state_formula_footer(tmp_path: Path) -> None:
    rows = [
        ["Kommunalwahl Testland am 6. Mai 2018"],
        ["Endgültige Ergebnisse der Gemeindewahlen"],
        [],
        [
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            1,
            "ALP",
            "Partei",
            2,
            "Bürgerliste",
            "Wählergruppe",
            3,
            "Müller, Eva",
            "Einzelkandidat/in",
        ],
        [
            "Lfd. Nr",
            "Ämterschlüssel",
            "Gemeinde / Amt",
            "Gemeindekennziffer",
            "Gemeindename",
            "Regulär zu vergebende Sitze nach § 8 GKWG",
            "Tatsächlich vergebene Sitze",
            "Gemeindegrößenklasse",
            "Wahlberechtigte",
            "Wähler insgesamt",
            "darunter Briefwähler",
            "ungültige Stimmen",
            "gültige Stimmen",
            "Stimmen",
            "Mandate Frauen",
            "Mandate Männer",
            "Stimmen",
            "Mandate Frauen",
            "Mandate Männer",
            "Stimmen",
            "Mandate Frauen",
            "Mandate Männer",
        ],
        # Multi-vote municipality: valid (870) > voters (300); votes_per_voter stays None.
        [
            1,
            7742,
            "Neuburg am See",
            99077042,
            "Neuburg am See",
            19,
            21,
            "bis 10.000",
            500,
            300,
            60,
            10,
            870,
            500,
            4,
            8,
            370,
            3,
            6,
            0,
            0,
            0,
        ],
        [
            2,
            7877,
            "Altdorf-West",
            99078042,
            "Altdorf-West",
            11,
            11,
            "bis 5.000",
            250,
            150,
            20,
            3,
            147,
            90,
            2,
            5,
            50,
            1,
            2,
            7,
            1,
            0,
        ],
        [],
        [
            "Testland gesamt",
            "",
            "",
            "",
            "",
            30,
            32,
            "",
            750,
            450,
            80,
            13,
            1017,
            590,
            6,
            13,
            420,
            4,
            8,
            7,
            1,
            0,
        ],
        ["Hinweis: Erhoben per Onlineerhebung."],
    ]
    # Put SUM formula ONLY on the skipped state summary row (row 9), matching the real file.
    footer_formulas = {(9, 5): "SUM(F6:F7)", (9, 8): "SUM(I6:I7)"}
    wb_path = write_minimal_xlsx(
        tmp_path / "municipal_seats.xlsx", [("Tabelle1", rows, None, footer_formulas)]
    )

    reading = read_election_file(wb_path, key=TARGET_ARS)
    assert reading.election.kind == "municipal_council"
    assert reading.election.election_date == date(2018, 5, 6)
    assert reading.contests[0].votes_per_voter is None
    assert len(reading.printed_totals) == 1
    total = reading.printed_totals[0]
    assert total.area_key == TARGET_AGS
    assert total.postal_mode == "included"
    assert any(a.level == "association" and a.key == "9907742" for a in total.areas)
    uc = total.contests[0]
    assert uc.turnout.valid == 870 and uc.turnout.voters == 300
    assert uc.seats is not None
    assert (uc.seats.regular, uc.seats.awarded) == (19, 21)
    # Never sums women + men into OptionSeat.seats.
    assert [(s.option_position, s.seats, s.women, s.men) for s in uc.seats.options] == [
        (1, None, 4, 8),
        (2, None, 3, 6),
        (3, None, 0, 0),
    ]
    assert any(n.code == "source_remark" for n in reading.notes)
    assert reading_from_json(reading_to_json(reading)) == reading
