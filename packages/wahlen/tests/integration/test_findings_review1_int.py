"""Integration tests reproducing and guarding review_1 findings."""

from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
import sys
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

import pytest

from malenter.instance import load_instance
from malenter.release import ReleaseError
from wahlen.load import load_election_file
from wahlen.release import release

pytestmark = pytest.mark.integration

_ARS = "039990009020"


def _load_fake_release_conn() -> type[Any]:
    path = Path(__file__).resolve().parents[1] / "fake_wahlen_release_db.py"
    spec = importlib.util.spec_from_file_location("_wahlen_fake_rel_r1", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_wahlen_fake_rel_r1"] = mod
    spec.loader.exec_module(mod)
    return mod.FakeWahlenReleaseConn


def _col_letters(idx: int) -> str:
    out = ""
    n = idx + 1
    while n > 0:
        n, rem = divmod(n - 1, 26)
        out = chr(65 + rem) + out
    return out


def _write_minimal_xlsx(path: Path, sheet_name: str, rows: list[list[str]]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    xml_rows: list[str] = []
    for r_idx, row in enumerate(rows, start=1):
        cells = [
            f'<c r="{_col_letters(c_idx)}{r_idx}" t="inlineStr"><is><t>{xml_escape(val)}</t></is></c>'
            for c_idx, val in enumerate(row)
        ]
        xml_rows.append(f'<row r="{r_idx}">{"".join(cells)}</row>')
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{''.join(xml_rows)}</sheetData></worksheet>"
    )
    wb_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets><sheet name="{xml_escape(sheet_name)}" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        "</Relationships>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    ct = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        "</Types>"
    )
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", ct)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", wb_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", rels)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_council_election_seats_midterm_change_source_url_and_seats_csv(
    tmp_path: Path,
    empty_catalogue: Path,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """Review 1 Finding 7: election seats keep election-day counts, cite source_url, and populate seats.csv."""
    del sandbox_worker_if_no_bwrap
    arch = tmp_path / "arch"
    h23_comp = _write_minimal_xlsx(
        arch / "gw2023_comp.xlsx",
        "Gemeindewahl",
        [
            [
                "Gemeinde",
                "Regionalschlüssel",
                "Feld",
                "Wahlvorschlag Kurzbezeichnung",
                "Wahlvorschlag Langbezeichnung",
            ],
            ["Wechselort", _ARS, "D1", "CDU", "Christlich Demokratische Union Deutschlands"],
            ["", "", "D2", "SPD", "Sozialdemokratische Partei Deutschlands"],
            ["", "", "D3", "FW Ort", "Freie Wähler Wechselort"],
        ],
    )
    gw23_path = arch / "gw2023.csv"
    gw23_path.write_text(
        "Gemeinde;Wahlkreisnummer;Erfassungsgebietsnummer;Erfassungsgebietsart;"
        "Ausgezaehlt abweichend Gebiet;Ausgezaehlt abweichend AGS;Ausbleibend;"
        "Wahlberechtigte gesamt (A);Wahlberechtigte ohne Wahlschein (A1);"
        "Wahlberechtigte mit Wahlschein (A2);Wahlberechtigte nicht im WVZ (A3);"
        "Waehlende gesamt (B);Waehlende ohne Wahlschein;Waehlende mit Wahlschein;"
        "Urnenwaehlende mit Wahlschein in Urnenwahllokal;"
        "Briefwaehlende mit Wahlschein in Urnenwahllokal;"
        "Stimmen ungueltige (C);Stimmen gueltige (D);D1;D2;D3;\n"
        f"{_ARS};01;99020001;STIMMBEZIRK;;;N;600;500;100;0;300;250;50;0;50;0;300;140;90;70;\n",
        encoding="utf-8-sig",
    )
    h23 = hashlib.sha256(gw23_path.read_bytes()).hexdigest()

    inst = tmp_path / "wechselort"
    (inst / "elections").mkdir(parents=True, exist_ok=True)
    (inst / "sources").mkdir(parents=True, exist_ok=True)
    (inst / "instance.toml").write_text(
        f'[area]\nars = "{_ARS}"\nname = "Wechselort"\nlevel = "municipality"\n',
        encoding="utf-8",
    )
    (inst / "sources" / "wahlen_test.toml").write_text(
        'id = "wahlen_test"\ndataset = "wahlen"\ntitle = "Test"\n'
        'publisher = "Test"\naddress = "https://example.invalid"\n'
        'licence = "CC-BY-4.0"\n[load]\norder = 10\n',
        encoding="utf-8",
    )
    (inst / "elections" / "parties.toml").write_text(
        '[[party]]\nkey = "fw-ort"\nkind = "voter_group"\n'
        'name = "Freie Wähler Wechselort"\nshort_name = "FW Ort"\n'
        'aliases = ["FW Ort"]\n',
        encoding="utf-8",
    )
    (inst / "elections" / "places.toml").write_text(
        '[[place]]\nslug = "mitte"\nname = "Mitte"\n'
        '[[place.units]]\nelections = { from = 2020-01-01 }\nnumbers = ["001"]\n'
        'evidence = { de = "Bezirk 001.", en = "District 001." }\n',
        encoding="utf-8",
    )
    notice_url = "https://wechselort.example.invalid/bekanntmachung-gw2023.pdf"
    (inst / "elections" / "council.toml").write_text(
        'election = "gemeindewahl-2023"\n'
        "as_of = 2026-01-15\n"
        "total = 7\n"
        'source_url = "https://wechselort.example.invalid/rat"\n'
        f'election_notice_url = "{notice_url}"\n\n'
        # Current council after a mid-term switch from CDU (3 -> 2) to SPD (2 -> 3):
        '[[group]]\nname = "SPD"\nparty = "spd"\nseats = 3\n\n'
        '[[group]]\nname = "CDU"\nparty = "cdu"\nseats = 2\n\n'
        '[[group]]\nname = "FW Ort"\nseats = 2\n\n'
        # Election-day seats as announced in election_notice_url:
        '[[election_group]]\nname = "CDU"\nparty = "cdu"\nseats = 3\ndirect_seats = 3\n\n'
        '[[election_group]]\nname = "SPD"\nparty = "spd"\nseats = 2\ndirect_seats = 1\n\n'
        '[[election_group]]\nname = "FW Ort"\nseats = 2\ndirect_seats = 0\n\n'
        '[[member]]\nname = "M1"\ngroup = "SPD"\n'
        '[[member]]\nname = "M2"\ngroup = "SPD"\n'
        '[[member]]\nname = "M3"\ngroup = "SPD"\n'
        '[[member]]\nname = "M4"\ngroup = "CDU"\n'
        '[[member]]\nname = "M5"\ngroup = "CDU"\n'
        '[[member]]\nname = "M6"\ngroup = "FW Ort"\n'
        '[[member]]\nname = "M7"\ngroup = "FW Ort"\n',
        encoding="utf-8",
    )
    (inst / "elections" / "sources.toml").write_text(
        '[[election]]\nslug = "gemeindewahl-2023"\nkind = "municipal_council"\ndate = 2023-05-14\nround = 1\n'
        'title = { de = "Gemeindewahl 2023", en = "Municipal election 2023" }\n'
        '[[election.source]]\nid = "gw23"\nformat = "wahlen_sh_csv"\nfile = "gw2023.csv"\n'
        f'companion = "gw2023_comp.xlsx"\ncompanion_sha256 = "{h23_comp}"\n'
        'publisher = "Test"\ntitle = "GW 23"\nofficial_url = "https://example.invalid/gw23"\n'
        f'sha256 = "{h23}"\nretrieved_on = 2026-12-28\nlicence = "CC-BY-4.0"\nchannel = "official"\nrole = "primary"\n',
        encoding="utf-8",
    )

    conn = _load_fake_release_conn()()
    conn.datasets["wahlen"] = {"licence": "CC-BY-4.0"}
    load_election_file(
        conn,
        instance_dir=inst,
        source_id="wahlen_test",
        election_source_id="gw23",
        file_path=gw23_path,
        companion=arch / "gw2023_comp.xlsx",
        fetched_at=datetime(2026, 12, 28, 0, 0, tzinfo=UTC),
        catalogue_dir=empty_catalogue,
    )
    rel_dir = tmp_path / "release"
    res = release(
        conn,
        load_instance(inst),
        released_by="tester",
        out_dir=rel_dir,
        released_at=datetime(2026, 12, 29, 0, 0, tzinfo=UTC),
        catalogue_dir=empty_catalogue,
    )

    api_prefix = res.out_dir / "api" / "v1" / "elections" / _ARS
    council = json.loads((api_prefix / "council.json").read_text(encoding="utf-8"))
    gw23 = json.loads(
        (api_prefix / "elections" / "gemeindewahl-2023.json").read_text(encoding="utf-8")
    )
    # Council shows current mid-term composition (SPD 3, CDU 2, FW Ort 2).
    assert [(g["party_key"], g["seats"]) for g in council["seats"]["groups"]] == [
        ("spd", 3),
        ("cdu", 2),
        ("fw-ort", 2),
    ]
    # ElectionDetail.seats keeps election-day composition (CDU 3, SPD 2, FW Ort 2) and cites notice_url.
    assert gw23["seats"] is not None
    assert gw23["seats"]["source_url"] == notice_url
    assert [(g["party_key"], g["seats"], g["direct_seats"]) for g in gw23["seats"]["groups"]] == [
        ("cdu", 3, 3),
        ("spd", 2, 1),
        ("fw-ort", 2, 0),
    ]
    # seats.csv carries the election-day seat rows matching ElectionDetail.seats.
    with (res.out_dir / "seats.csv").open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert [(r["election_slug"], int(r["option_position"]), int(r["seats"])) for r in rows] == [
        ("gemeindewahl-2023", 1, 3),
        ("gemeindewahl-2023", 2, 2),
        ("gemeindewahl-2023", 3, 2),
    ]


def test_release_stops_when_council_seat_group_matches_no_ballot_option(
    tmp_path: Path,
    empty_catalogue: Path,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """Review 2 Finding 4 & 8: unmatched council group stops release naming the group."""
    del sandbox_worker_if_no_bwrap
    ars = "039990009021"
    arch = tmp_path / "arch"
    h23_comp = _write_minimal_xlsx(
        arch / "gw2023_comp.xlsx",
        "Gemeindewahl",
        [
            [
                "Gemeinde",
                "Regionalschlüssel",
                "Feld",
                "Wahlvorschlag Kurzbezeichnung",
                "Wahlvorschlag Langbezeichnung",
            ],
            ["Sitzort", ars, "D1", "CDU", "Christlich Demokratische Union Deutschlands"],
            ["", "", "D2", "SPD", "Sozialdemokratische Partei Deutschlands"],
            ["", "", "D3", "Lena Brandt", "Lena Brandt"],
        ],
    )
    gw23_path = arch / "gw2023.csv"
    gw23_path.write_text(
        "Gemeinde;Wahlkreisnummer;Erfassungsgebietsnummer;Erfassungsgebietsart;"
        "Ausgezaehlt abweichend Gebiet;Ausgezaehlt abweichend AGS;Ausbleibend;"
        "Wahlberechtigte gesamt (A);Wahlberechtigte ohne Wahlschein (A1);"
        "Wahlberechtigte mit Wahlschein (A2);Wahlberechtigte nicht im WVZ (A3);"
        "Waehlende gesamt (B);Waehlende ohne Wahlschein;Waehlende mit Wahlschein;"
        "Urnenwaehlende mit Wahlschein in Urnenwahllokal;"
        "Briefwaehlende mit Wahlschein in Urnenwahllokal;"
        "Stimmen ungueltige (C);Stimmen gueltige (D);D1;D2;D3;\n"
        f"{ars};01;99021001;STIMMBEZIRK;;;N;600;500;100;0;300;250;50;0;50;0;300;140;90;70;\n",
        encoding="utf-8-sig",
    )
    h23 = hashlib.sha256(gw23_path.read_bytes()).hexdigest()

    inst = tmp_path / "sitzort"
    (inst / "elections").mkdir(parents=True, exist_ok=True)
    (inst / "sources").mkdir(parents=True, exist_ok=True)
    (inst / "instance.toml").write_text(
        f'[area]\nars = "{ars}"\nname = "Sitzort"\nlevel = "municipality"\n',
        encoding="utf-8",
    )
    (inst / "sources" / "wahlen_test.toml").write_text(
        'id = "wahlen_test"\ndataset = "wahlen"\ntitle = "Test"\n'
        'publisher = "Test"\naddress = "https://example.invalid"\n'
        'licence = "CC-BY-4.0"\n[load]\norder = 10\n',
        encoding="utf-8",
    )
    (inst / "elections" / "parties.toml").write_text(
        'no_party = ["Lena Brandt"]\n',
        encoding="utf-8",
    )
    (inst / "elections" / "places.toml").write_text(
        '[[place]]\nslug = "mitte"\nname = "Mitte"\n'
        '[[place.units]]\nelections = { from = 2020-01-01 }\nnumbers = ["001"]\n'
        'evidence = { de = "Bezirk 001.", en = "District 001." }\n',
        encoding="utf-8",
    )
    (inst / "elections" / "sources.toml").write_text(
        '[[election]]\nslug = "gemeindewahl-2023"\nkind = "municipal_council"\ndate = 2023-05-14\nround = 1\n'
        'title = { de = "Gemeindewahl 2023", en = "Municipal election 2023" }\n'
        '[[election.source]]\nid = "gw23"\nformat = "wahlen_sh_csv"\nfile = "gw2023.csv"\n'
        f'companion = "gw2023_comp.xlsx"\ncompanion_sha256 = "{h23_comp}"\n'
        'publisher = "Test"\ntitle = "GW 23"\nofficial_url = "https://example.invalid/gw23"\n'
        f'sha256 = "{h23}"\nretrieved_on = 2026-12-28\nlicence = "CC-BY-4.0"\nchannel = "official"\nrole = "primary"\n',
        encoding="utf-8",
    )

    def _write_council(group_name: str) -> None:
        (inst / "elections" / "council.toml").write_text(
            'election = "gemeindewahl-2023"\n'
            "as_of = 2026-01-15\n"
            "total = 5\n"
            'source_url = "https://sitzort.example.invalid/rat"\n'
            'election_notice_url = "https://sitzort.example.invalid/notice.pdf"\n\n'
            '[[group]]\nname = "CDU"\nparty = "cdu"\nseats = 2\n\n'
            '[[group]]\nname = "SPD"\nparty = "spd"\nseats = 2\n\n'
            f'[[group]]\nname = "{group_name}"\nseats = 1\n\n'
            '[[member]]\nname = "M1"\ngroup = "CDU"\n'
            '[[member]]\nname = "M2"\ngroup = "CDU"\n'
            '[[member]]\nname = "M3"\ngroup = "SPD"\n'
            '[[member]]\nname = "M4"\ngroup = "SPD"\n'
            f'[[member]]\nname = "Lena Brandt"\ngroup = "{group_name}"\n',
            encoding="utf-8",
        )

    conn = _load_fake_release_conn()()
    conn.datasets["wahlen"] = {"licence": "CC-BY-4.0"}
    load_election_file(
        conn,
        instance_dir=inst,
        source_id="wahlen_test",
        election_source_id="gw23",
        file_path=gw23_path,
        companion=arch / "gw2023_comp.xlsx",
        fetched_at=datetime(2026, 12, 28, 0, 0, tzinfo=UTC),
        catalogue_dir=empty_catalogue,
    )

    _write_council("Brandt")
    with pytest.raises(ReleaseError, match="Brandt"):
        release(
            conn,
            load_instance(inst),
            released_by="tester",
            out_dir=tmp_path / "rel_bad",
            released_at=datetime(2026, 12, 29, 0, 0, tzinfo=UTC),
            catalogue_dir=empty_catalogue,
        )
    assert not (tmp_path / "rel_bad").exists()

    # Once council.toml names the ballot's printed option ("Lena Brandt"), release writes all rows.
    _write_council("Lena Brandt")
    res = release(
        conn,
        load_instance(inst),
        released_by="tester",
        out_dir=tmp_path / "rel_ok",
        released_at=datetime(2026, 12, 29, 0, 0, tzinfo=UTC),
        catalogue_dir=empty_catalogue,
    )
    with (res.out_dir / "seats.csv").open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert [(r["election_slug"], int(r["option_position"]), int(r["seats"])) for r in rows] == [
        ("gemeindewahl-2023", 1, 2),
        ("gemeindewahl-2023", 2, 2),
        ("gemeindewahl-2023", 3, 1),
    ]
