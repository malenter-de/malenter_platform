"""End-to-end invented-municipality tests for findings, series comparisons, councils and freeze."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import zipfile
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

import pytest

from malenter.freeze import ContractValidator
from malenter.instance import AreaConfig
from wahlen.answers import (
    get_election,
    get_history,
    get_place,
    get_turnout_history,
    prepare_wahlen_data,
)
from wahlen.db_read import freeze_from_db
from wahlen.freeze import freeze_instance
from wahlen.load import load_election_file
from wahlen.model import BilingualText, ContestRow
from wahlen.parties import load_party_registry
from wahlen.places import PlaceDef, PlacePeriod, PlacesConfig

pytestmark = pytest.mark.integration

_ARS = "039990009001"

_CSV_FED_HEADER = (
    "Bundestagswahl\n"
    "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;Wahlbezirk;Bezirksart;"
    "Wahlberechtigte (A);Wahlberechtigte ohne Sperrvermerk (A1);"
    "Wahlberechtigte mit Sperrvermerk (A2);Wahlberechtigte nach § 25 Abs. 2 BWO (A3);"
    "Wählende (B);Wählende mit Wahlschein (B1);"
    "Ungültige - Erststimmen;Gültige - Erststimmen;CDU - Erststimmen;CSU - Erststimmen;"
    "SPD - Erststimmen;FDP - Erststimmen;"
    "Ungültige - Zweitstimmen;Gültige - Zweitstimmen;CDU - Zweitstimmen;CSU - Zweitstimmen;"
    "SPD - Zweitstimmen;FDP - Zweitstimmen\n"
)

# Municipality Nordmark (ARS 039990009001): 1,000 valid votes in both 2021 and 2025.
# 2021: CDU leads in Nordmark (550 > 400), while Germany has SPD leading (700 > 600).
# 2025: CDU leads in both Nordmark (520 > 445) and Germany (820 > 525); FDP drops to 3.5% (folded).
# Place 001 (Altdorf) has < 1,000 valid votes (one_vote_matters=True); Place 002 (Neudorf) has a break.
_FED_2021_ROWS = (
    "1;03;9;99;0009;001;001;0;600;480;120;0;450;5;0;450;250;0;180;20;0;450;250;0;180;20",
    "1;03;9;99;0009;001;002;0;500;420;80;0;350;3;0;350;200;0;130;20;0;350;200;0;130;20",
    "1;03;9;99;0009;001;901;5;0;0;0;0;200;200;0;200;100;0;90;10;0;200;100;0;90;10",
    "2;09;1;62;0000;000;001;0;1000;800;200;0;400;10;0;400;0;50;300;50;0;400;0;50;300;50",
)

_FED_2025_ROWS = (
    "1;03;9;99;0009;001;001;0;600;480;120;0;460;5;0;460;270;0;175;15;0;460;270;0;175;15",
    "1;03;9;99;0009;001;002;0;500;420;80;0;340;3;0;340;140;0;190;10;0;340;140;0;190;10",
    "1;03;9;99;0009;001;901;5;0;0;0;0;200;200;0;200;110;0;80;10;0;200;110;0;80;10",
    "2;09;1;62;0000;000;001;0;1000;800;200;0;400;10;0;400;0;300;80;20;0;400;0;300;80;20",
)


def _load_fake_release_conn() -> type[Any]:
    path = Path(__file__).resolve().parents[1] / "fake_wahlen_release_db.py"
    spec = importlib.util.spec_from_file_location("_wahlen_fake_rel_inv", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_wahlen_fake_rel_inv"] = mod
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


def _write_invented_instance(tmp_path: Path, helpers: Any) -> tuple[Path, Path]:
    arch = tmp_path / "arch"
    h21 = helpers.write_federal_zip(
        arch / "btw21.zip",
        csv_member="btw21_wbz.csv",
        csv_text=_CSV_FED_HEADER + "\n".join(_FED_2021_ROWS),
    )
    h25 = helpers.write_federal_zip(
        arch / "btw25.zip",
        csv_member="btw25_wbz.csv",
        csv_text=_CSV_FED_HEADER + "\n".join(_FED_2025_ROWS),
    )

    # Municipal 2018: printed seats via html_table (NOT listed in council.toml earlier!).
    gw18_path = arch / "gw2018.htm"
    gw18_path.write_text(
        """<!DOCTYPE html>
<html><head><title>Gemeindewahl 2018</title></head><body>
<table>
<tr><td>Gemeindewahl am 06.05.2018</td></tr>
<tr><td>Nordmark</td></tr>
<tr><th>Partei</th><th>Stimmen</th><th>in %</th><th>Sitze</th></tr>
<tr><td>Wahlberechtigte</td><td>1000</td><td></td><td></td></tr>
<tr><td>Wähler</td><td>500</td><td>50,0%</td><td></td></tr>
<tr><td>Ungültige Stimmen</td><td>10</td><td>2,0%</td><td></td></tr>
<tr><td>Gültige Stimmen</td><td>490</td><td>98,0%</td><td></td></tr>
<tr><td>CDU</td><td>200</td><td>40,8%</td><td>3</td></tr>
<tr><td>SPD</td><td>140</td><td>28,6%</td><td>2</td></tr>
<tr><td>FW Nordmark</td><td>100</td><td>20,4%</td><td>1</td></tr>
<tr><td>GRÜNE</td><td>50</td><td>10,2%</td><td>1</td></tr>
<tr><td>Gesamt</td><td>490</td><td>100,0%</td><td>7</td></tr>
</table></body></html>
""",
        encoding="utf-8",
    )
    h18 = hashlib.sha256(gw18_path.read_bytes()).hexdigest()

    # Municipal 2023: district CSV without printed seats (filled from council.toml!).
    # Companion xlsx names the local voter group "FW Nordmark".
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
            ["Nordmark", _ARS, "D1", "CDU", "Christlich Demokratische Union Deutschlands"],
            ["", "", "D2", "SPD", "Sozialdemokratische Partei Deutschlands"],
            ["", "", "D3", "FW Nordmark", "Freie Wählergemeinschaft Nordmark"],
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
        f"{_ARS};01;99001001;STIMMBEZIRK;;;N;600;500;100;0;300;250;50;0;50;0;300;150;75;75;\n"
        f"{_ARS};01;99001002;STIMMBEZIRK;;;N;400;340;60;0;180;150;30;0;30;0;180;90;45;45;\n",
        encoding="utf-8-sig",
    )
    h23 = hashlib.sha256(gw23_path.read_bytes()).hexdigest()

    inst = tmp_path / "nordmark"
    (inst / "elections").mkdir(parents=True, exist_ok=True)
    (inst / "sources").mkdir(parents=True, exist_ok=True)
    (inst / "instance.toml").write_text(
        f'[area]\nars = "{_ARS}"\nname = "Nordmark"\nlevel = "municipality"\n', encoding="utf-8"
    )
    (inst / "sources" / "wahlen_test.toml").write_text(
        'id = "wahlen_test"\ndataset = "wahlen"\ntitle = "Test"\n'
        'publisher = "Test"\naddress = "https://example.invalid"\n'
        'licence = "CC-BY-4.0"\n[load]\norder = 10\n',
        encoding="utf-8",
    )
    (inst / "elections" / "parties.toml").write_text(
        '[[party]]\nkey = "fw-nordmark"\nkind = "voter_group"\n'
        'name = "Freie Wählergemeinschaft Nordmark"\nshort_name = "FW Nordmark"\n'
        'aliases = ["FW Nordmark", "FWN", "Freie Wählergemeinschaft Nordmark"]\n',
        encoding="utf-8",
    )
    (inst / "elections" / "places.toml").write_text(
        '[[place]]\nslug = "altdorf"\nname = "Altdorf"\n'
        '[[place.units]]\nelections = { from = 2020-01-01 }\nnumbers = ["001"]\n'
        'evidence = { de = "Bezirk 001.", en = "District 001." }\n\n'
        '[[place]]\nslug = "neudorf"\nname = "Neudorf"\n'
        '[[place.units]]\nelections = { from = 2020-01-01, to = 2022-12-31 }\nnumbers = ["002"]\n'
        'evidence = { de = "Zuschnitt bis 2022.", en = "Boundary until 2022." }\n'
        "comparable_with_next = false\n"
        'break_reason = { de = "Neuer Zuschnitt ab 2023.", en = "New boundary from 2023." }\n'
        '[[place.units]]\nelections = { from = 2023-01-01 }\nnumbers = ["002"]\n'
        'evidence = { de = "Zuschnitt ab 2023.", en = "Boundary from 2023." }\n',
        encoding="utf-8",
    )
    (inst / "elections" / "council.toml").write_text(
        'election = "gemeindewahl-2023"\n'
        "as_of = 2026-01-15\n"
        "total = 7\n"
        'source_url = "https://nordmark.example.invalid/rat"\n\n'
        '[[group]]\nname = "CDU"\nparty = "cdu"\nseats = 3\n\n'
        '[[group]]\nname = "SPD"\nparty = "spd"\nseats = 2\n\n'
        # Intentionally omit `party` on FW Nordmark to verify resolution from parties.toml!
        '[[group]]\nname = "FW Nordmark"\nseats = 2\n\n'
        '[[member]]\nname = "M1"\ngroup = "CDU"\n'
        '[[member]]\nname = "M2"\ngroup = "CDU"\n'
        '[[member]]\nname = "M3"\ngroup = "CDU"\n'
        '[[member]]\nname = "M4"\ngroup = "SPD"\n'
        '[[member]]\nname = "M5"\ngroup = "SPD"\n'
        '[[member]]\nname = "M6"\ngroup = "FW Nordmark"\n'
        '[[member]]\nname = "M7"\ngroup = "FW Nordmark"\n\n'
        '[[earlier]]\nelection = "gemeindewahl-2013"\ndate = 2013-05-26\ntotal = 7\n'
        'source_url = "https://nordmark.example.invalid/gw2013"\n'
        "groups = [\n"
        '  { name = "CDU", party = "cdu", seats = 3 },\n'
        '  { name = "SPD", party = "spd", seats = 2 },\n'
        '  { name = "FWN", seats = 2 },\n'
        "]\n\n"
        '[[earlier]]\nelection = "gemeindewahl-2008"\ndate = 2008-05-25\ntotal = 7\n'
        'source_url = "https://nordmark.example.invalid/gw2008"\n'
        "groups = [\n"
        '  { name = "CDU", party = "cdu", seats = 4 },\n'
        '  { name = "SPD", party = "spd", seats = 1 },\n'
        '  { name = "Wählergruppen", seats = 2 },\n'
        "]\n",
        encoding="utf-8",
    )
    (inst / "elections" / "checks.toml").write_text(
        '[[accepted]]\nelection = "bundestagswahl-2021"\ncheck = "reference_official_total"\n'
        'reason = { de = "Synthetisches Archiv.", en = "Synthetic archive." }\n\n'
        '[[accepted]]\nelection = "bundestagswahl-2025"\ncheck = "reference_official_total"\n'
        'reason = { de = "Synthetisches Archiv.", en = "Synthetic archive." }\n',
        encoding="utf-8",
    )
    (inst / "elections" / "sources.toml").write_text(
        '[[election]]\nslug = "bundestagswahl-2021"\nkind = "federal"\ndate = 2021-09-26\nround = 1\n'
        'title = { de = "Bundestagswahl 2021", en = "Federal election 2021" }\n'
        '[[election.source]]\nid = "btw21"\nformat = "federal_zip"\nfile = "btw21.zip"\n'
        'publisher = "Test"\ntitle = "BTW 21"\nofficial_url = "https://example.invalid/21"\n'
        f'sha256 = "{h21}"\nretrieved_on = 2026-12-28\nlicence = "CC-BY-4.0"\nchannel = "official"\nrole = "primary"\n\n'
        '[[election]]\nslug = "bundestagswahl-2025"\nkind = "federal"\ndate = 2025-02-23\nround = 1\n'
        'title = { de = "Bundestagswahl 2025", en = "Federal election 2025" }\n'
        'note = { de = "Aus dem Beispielbericht.", en = "From the sample report.", kind = "provenance" }\n'
        '[[election.source]]\nid = "btw25"\nformat = "federal_zip"\nfile = "btw25.zip"\n'
        'publisher = "Test"\ntitle = "BTW 25"\nofficial_url = "https://example.invalid/25"\n'
        f'sha256 = "{h25}"\nretrieved_on = 2026-12-28\nlicence = "CC-BY-4.0"\nchannel = "official"\nrole = "primary"\n\n'
        '[[election]]\nslug = "gemeindewahl-2018"\nkind = "municipal_council"\ndate = 2018-05-06\nround = 1\n'
        'title = { de = "Gemeindewahl 2018", en = "Municipal election 2018" }\n'
        '[[election.source]]\nid = "gw18"\nformat = "html_table"\nfile = "gw2018.htm"\n'
        'publisher = "Test"\ntitle = "GW 18"\nofficial_url = "https://example.invalid/gw18"\n'
        f'sha256 = "{h18}"\nretrieved_on = 2026-12-28\nlicence = "CC-BY-4.0"\nchannel = "official"\nrole = "primary"\n\n'
        '[[election]]\nslug = "gemeindewahl-2023"\nkind = "municipal_council"\ndate = 2023-05-14\nround = 1\n'
        'title = { de = "Gemeindewahl 2023", en = "Municipal election 2023" }\n'
        '[[election.source]]\nid = "gw23"\nformat = "wahlen_sh_csv"\nfile = "gw2023.csv"\n'
        f'companion = "gw2023_comp.xlsx"\ncompanion_sha256 = "{h23_comp}"\n'
        'publisher = "Test"\ntitle = "GW 23"\nofficial_url = "https://example.invalid/gw23"\n'
        f'sha256 = "{h23}"\nretrieved_on = 2026-12-28\nlicence = "CC-BY-4.0"\nchannel = "official"\nrole = "primary"\n',
        encoding="utf-8",
    )
    return inst, arch


def test_invented_municipality_findings_councils_series_and_db_freeze_parity(
    tmp_path: Path,
    helpers: Any,
    empty_catalogue: Path,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """Full end-to-end check: findings, series comparisons, councils, and file == DB freeze."""
    del sandbox_worker_if_no_bwrap
    inst_dir, arch_dir = _write_invented_instance(tmp_path, helpers)

    out_files = tmp_path / "frozen_files"
    freeze_instance(
        inst_dir,
        arch_dir,
        out_files,
        release_label="2026-12-29.1",
        released_at="2026-12-29T00:00:00Z",
        catalogue_dir=empty_catalogue,
    )

    # Load into fake DB and freeze from DB; assert byte-for-byte parity across every JSON file!
    conn = _load_fake_release_conn()()
    fetched = datetime(2026, 12, 28, 0, 0, tzinfo=UTC)
    for src_id, fname, comp in (
        ("btw21", "btw21.zip", None),
        ("btw25", "btw25.zip", None),
        ("gw18", "gw2018.htm", None),
        ("gw23", "gw2023.csv", "gw2023_comp.xlsx"),
    ):
        load_election_file(
            conn,
            instance_dir=inst_dir,
            source_id="wahlen_test",
            election_source_id=src_id,
            file_path=arch_dir / fname,
            companion=None if comp is None else arch_dir / comp,
            fetched_at=fetched,
            catalogue_dir=empty_catalogue,
        )

    out_db = tmp_path / "frozen_db"
    freeze_from_db(
        conn,
        inst_dir,
        out_db,
        release_label="2026-12-29.1",
        released_at="2026-12-29T00:00:00Z",
        catalogue_dir=empty_catalogue,
    )

    f_files = {p.relative_to(out_files): p.read_bytes() for p in out_files.rglob("*.json")}
    db_files = {p.relative_to(out_db): p.read_bytes() for p in out_db.rglob("*.json")}
    assert set(f_files) == set(db_files)
    for rel, raw in f_files.items():
        assert db_files[rel] == raw, f"Mismatch between file freeze and DB freeze in {rel}"

    # Inspect frozen JSON answers in detail.
    prefix = out_files / "v1" / "elections" / _ARS
    btw25 = json.loads(
        (prefix / "elections" / "bundestagswahl-2025.json").read_text(encoding="utf-8")
    )
    assert {"de": "Aus dem Beispielbericht.", "en": "From the sample report."}.items() <= (
        btw25["notes"][0].items()
    )
    assert btw25["notes"][0]["kind"] == "provenance"
    sv = btw25["result"][0]
    assert sv["folded_rest"] == {"count": 1, "votes": 35, "share_percent": 3.5}
    assert sv["findings"]["most_votes"][0]["party_key"] == "cdu"
    assert sv["findings"]["change_state"] == "compared"
    assert sv["findings"]["largest_gain"][0]["option"]["party_key"] == "spd"
    assert sv["findings"]["largest_loss"][0]["option"]["party_key"] == "cdu"
    assert sv["findings"]["one_vote_matters"] is False
    assert sv["findings"]["turnout_of_100"] == 91
    assert sv["findings"]["against"][0]["area_key"] == "000000000000"

    # Place 001 (Altdorf) has 460 valid votes (< 1,000) -> one_vote_matters=True, turnout_of_100=None (ballot_box).
    altdorf_c = next(p for p in btw25["places"] if p["slug"] == "altdorf")["contests"][0]
    assert altdorf_c["findings"]["one_vote_matters"] is True
    assert altdorf_c["findings"]["turnout_of_100"] is None
    assert btw25["places_findings"][0]["places_count"] == 2
    assert [(x["party_key"], x["count"]) for x in btw25["places_findings"][0]["led"]] == [
        ("cdu", 1),
        ("spd", 1),
    ]

    # History: SeriesPoint.comparison equals OptionResult.comparison, and reference leader differs in 2021.
    hist = json.loads((prefix / "history" / "federal.json").read_text(encoding="utf-8"))
    assert hist["findings"][0]["elections_count"] == 2
    assert hist["findings"][0]["compared_elections_count"] == 1
    assert [(x["party"]["key"], x["count"]) for x in hist["findings"][0]["led"]] == [("cdu", 2)]
    ref_led = hist["reference_series"][0]["findings"][0]["led"]
    assert {(x["party"]["key"], x["count"]) for x in ref_led} == {("cdu", 1), ("spd", 1)}
    cdu_sv_25 = next(o for o in sv["options"] if o["party_key"] == "cdu")["comparison"]
    cdu_hist_25 = next(
        pt["comparison"]
        for s in hist["series"]
        if s["contest"] == "second_vote" and s["party"]["key"] == "cdu"
        for pt in s["points"]
        if pt["election"] == "bundestagswahl-2025"
    )
    assert cdu_hist_25 == cdu_sv_25

    # Place Neudorf has a break between 2021 and 2025 -> comparison.with is None with reason, compared=0.
    neudorf = json.loads((prefix / "places" / "neudorf.json").read_text(encoding="utf-8"))
    neu_fed = next(k for k in neudorf["kinds"] if k["kind"] == "federal")
    assert neu_fed["findings"][0]["compared_elections_count"] == 0
    neu_cdu_25 = next(
        pt["comparison"]
        for s in neu_fed["series"]
        if s["contest"] == "second_vote" and s["party"]["key"] == "cdu"
        for pt in s["points"]
        if pt["election"] == "bundestagswahl-2025"
    )
    assert neu_cdu_25["with"] is None and neu_cdu_25["reason"] is not None

    # Place Altdorf has no break -> SeriesPoint.comparison equals ElectionDetail place OptionResult.comparison.
    altdorf = json.loads((prefix / "places" / "altdorf.json").read_text(encoding="utf-8"))
    alt_fed = next(k for k in altdorf["kinds"] if k["kind"] == "federal")
    assert alt_fed["findings"][0]["compared_elections_count"] == 1
    alt_cdu_25_place = next(o for o in altdorf_c["options"] if o["party_key"] == "cdu")[
        "comparison"
    ]
    alt_cdu_25_series = next(
        pt["comparison"]
        for s in alt_fed["series"]
        if s["contest"] == "second_vote" and s["party"]["key"] == "cdu"
        for pt in s["points"]
        if pt["election"] == "bundestagswahl-2025"
    )
    assert alt_cdu_25_series == alt_cdu_25_place

    # Turnout history carries turnout_of_100 (None for unknown-basis gw18, int for others).
    turnout = json.loads((prefix / "turnout.json").read_text(encoding="utf-8"))
    muni_t = next(s for s in turnout["series"] if s["kind"] == "municipal_council")["points"]
    assert {pt["election"]: pt["turnout_of_100"] for pt in muni_t} == {
        "gemeindewahl-2018": None,
        "gemeindewahl-2023": 48,
    }

    # Council: earlier merges 2018 from loaded election, FW Nordmark gets party_key="fw-nordmark"
    # everywhere, seat_change is None after 2008's unseparated Wählergruppen, and gw23.seats is filled!
    council = json.loads((prefix / "council.json").read_text(encoding="utf-8"))
    assert [e["election"] for e in council["earlier"]] == [
        "gemeindewahl-2018",
        "gemeindewahl-2013",
        "gemeindewahl-2008",
    ]
    # Current 2023 (vs 2018: CDU 3->3 (0), SPD 2->2 (0), FW Nordmark 1->2 (+1))
    assert [(g["name"], g["party_key"], g["seat_change"]) for g in council["seats"]["groups"]] == [
        ("CDU", "cdu", 0),
        ("SPD", "spd", 0),
        ("FW Nordmark", "fw-nordmark", 1),
    ]
    # 2018 (vs 2013: CDU 3->3 (0), SPD 2->2 (0), FW Nordmark 2->1 (-1), GRÜNE 0->1 (+1))
    assert [
        (g["party_key"], g["seat_change"]) for g in council["earlier"][0]["seats"]["groups"]
    ] == [
        ("cdu", 0),
        ("spd", 0),
        ("fw-nordmark", -1),
        ("gruene", 1),
    ]
    # 2013 (vs 2008 with unseparated Wählergruppen: CDU 4->3 (-1), SPD 1->2 (+1), FWN -> None!)
    assert [
        (g["party_key"], g["seat_change"]) for g in council["earlier"][1]["seats"]["groups"]
    ] == [
        ("cdu", -1),
        ("spd", 1),
        ("fw-nordmark", None),
    ]
    # 2008 (oldest): all None
    assert [g["seat_change"] for g in council["earlier"][2]["seats"]["groups"]] == [
        None,
        None,
        None,
    ]

    # ElectionDetail.seats filled for gemeindewahl-2023 from council.toml!
    gw23 = json.loads((prefix / "elections" / "gemeindewahl-2023.json").read_text(encoding="utf-8"))
    assert gw23["seats"] is not None
    assert gw23["seats"]["total"] == 7
    assert gw23["seats"]["majority"] == 4
    assert [g["party_key"] for g in gw23["seats"]["groups"]] == ["cdu", "spd", "fw-nordmark"]


def test_invented_edge_cases_via_prepare_and_answers(
    helpers: Any,
    wahlen_validator: ContractValidator,
) -> None:
    """Req 8 end-to-end edge cases: ties, no gain, no loss, no comparison, group rise, one place."""
    reg = load_party_registry()
    places_cfg = PlacesConfig(
        places=(
            PlaceDef(
                slug="einzelort",
                name="Einzelort",
                periods=(
                    PlacePeriod(
                        from_date=date(2015, 1, 1),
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
    opts = (
        helpers.make_option(1, "CDU"),
        helpers.make_option(2, "SPD"),
        helpers.make_option(3, "FDP"),
        helpers.make_option(4, "Sonstige", kind="group"),
    )
    # e1: no comparison, CDU 400, SPD 400 (tie at top!), FDP 100, Sonstige 100
    e1 = helpers.make_election(
        "landtagswahl-2017",
        kind="state",
        election_date=date(2017, 5, 7),
        contests=(ContestRow(kind="second_vote", position=1, options=opts),),
        units=(
            helpers.make_unit(
                "001",
                contest_kind="second_vote",
                entitled=2000,
                voters=1000,
                invalid=0,
                valid=1000,
                votes=((1, 400), (2, 400), (3, 100), (4, 100)),
            ),
        ),
    )
    # e2: group ("Sonstige") has the largest rise (+30pp -> 400), CDU & SPD both lose (-15pp each -> tie),
    # FDP unchanged (100 -> 0pp) => change_state="no_gain", group excluded!
    e2 = helpers.make_election(
        "landtagswahl-2022",
        kind="state",
        election_date=date(2022, 5, 8),
        contests=(ContestRow(kind="second_vote", position=1, options=opts),),
        units=(
            helpers.make_unit(
                "001",
                contest_kind="second_vote",
                entitled=2000,
                voters=1000,
                invalid=0,
                valid=1000,
                votes=((1, 250), (2, 250), (3, 100), (4, 400)),
            ),
        ),
    )
    data = prepare_wahlen_data(
        area=AreaConfig(ars="039990009002", name="Eindorf", level="municipality"),
        elections=(e1, e2),
        party_registry=reg,
        places_config=places_cfg,
        release=helpers.test_release,
    )
    d1 = get_election(data, "039990009002", "landtagswahl-2017")
    d2 = get_election(data, "039990009002", "landtagswahl-2022")
    hist = get_history(data, "039990009002", "state")
    pl = get_place(data, "039990009002", "einzelort")
    t_hist = get_turnout_history(data, "039990009002")

    for op_id, addr, payload in (
        ("getElection", "/v1/elections/039990009002/elections/landtagswahl-2017", d1),
        ("getElection", "/v1/elections/039990009002/elections/landtagswahl-2022", d2),
        ("getHistory", "/v1/elections/039990009002/history/state", hist),
        ("getPlace", "/v1/elections/039990009002/places/einzelort", pl),
        ("getTurnoutHistory", "/v1/elections/039990009002/turnout", t_hist),
    ):
        wahlen_validator.validate(op_id, addr, payload)

    # e1: tie at top, not_compared, one place only in places_findings
    f1 = d1["result"][0]["findings"]
    assert [o["party_key"] for o in f1["most_votes"]] == ["cdu", "spd"]
    assert f1["change_state"] == "not_compared"
    assert d1["places_findings"][0]["places_count"] == 1
    assert d1["places_findings"][0]["led"][0]["places"][0]["tied"] is True

    # e2: Sonstige (group) has 400 votes and +30pp rise, yet is excluded from most_votes & largest_gain!
    f2 = d2["result"][0]["findings"]
    assert [o["party_key"] for o in f2["most_votes"]] == ["cdu", "spd"]
    assert f2["change_state"] == "no_gain"
    assert f2["largest_gain"] == []
    assert [g["option"]["party_key"] for g in f2["largest_loss"]] == ["cdu", "spd"]

    # Two elections only in history & place
    assert hist["findings"][0]["elections_count"] == 2
    assert hist["findings"][0]["compared_elections_count"] == 1
    assert pl["kinds"][0]["findings"][0]["elections_count"] == 2
    assert pl["kinds"][0]["findings"][0]["compared_elections_count"] == 1
