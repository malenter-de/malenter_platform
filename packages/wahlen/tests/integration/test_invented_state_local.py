"""Integration test for state, county, municipal elections and wrong second source (Req 9)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from malenter.freeze import ContractValidator
from wahlen.cli import main as wahlen_main

from ._xlsx_writer import write_minimal_xlsx

pytestmark = [pytest.mark.integration, pytest.mark.timeout(60)]


def _write_state_and_local_archives(
    tmp_path: Path,
    ars: str,
) -> tuple[dict[str, Path], dict[str, str]]:
    """Build invented state_workbook, municipal_table and wahlen_sh_csv archives for Musterhausen."""
    state_office = tmp_path / "archive_state_office"
    portal = tmp_path / "archive_portal"
    state_office.mkdir(parents=True, exist_ok=True)
    portal.mkdir(parents=True, exist_ok=True)

    # 1. State election 2022 (state_workbook .xlsx) with postal votes INSIDE the districts
    ltw_rows = [
        ["Endgültige Ergebnisse der Landtagswahl 2022"],
        [
            "Statistische Kennziffer",
            "Kreisname",
            "Gemeindename",
            "Name bzw. Bezeichnung des Wahlbezirkes",
            "Ämterschlüssel",
            "Ämtername",
            "Wahlberechtigte ohne Sperrvermerk",
            "Wahlberechtigte mit Sperrvermerk",
            "Wahlberechtigte nach § 17",
            "Wahlberechtigte insgesamt",
            "Urnenwähler ohne Wahlschein",
            "Urnenwähler mit Wahlschein",
            "Briefwähler",
            "Wähler insgesamt",
            "Ungültige Erststimmen",
            "Gültige Erststimmen",
            "CDU Erststimmen",
            "SPD Erststimmen",
            "Ungültige Zweitstimmen",
            "Gültige Zweitstimmen",
            "CDU Zweitstimmen",
            "SPD Zweitstimmen",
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
            "59016001",
            "Musterkreis",
            "Musterhausen",
            "Nord-Süd Halle",
            16,
            "Musterhausen",
            320,
            60,
            0,
            380,
            200,
            0,
            50,
            250,
            2,
            248,
            130,
            118,
            2,
            248,
            132,
            116,
        ],
        [
            "59016002",
            "Musterkreis",
            "Musterhausen",
            "Westfeld Schule",
            16,
            "Musterhausen",
            220,
            40,
            0,
            260,
            140,
            0,
            30,
            170,
            0,
            170,
            95,
            75,
            0,
            170,
            90,
            80,
        ],
    ]
    sha_ltw = write_minimal_xlsx(state_office / "ltw2022.xlsx", [("2022", ltw_rows)])

    # 2. Municipal council 2021 (municipal_table .xlsx): 3 votes/voter (valid 840 > voters 300),
    # local group "Bürgerliste Musterhausen" + "UWG Neu", official seats with women/men.
    gw_rows = [
        ["Kommunalwahl 2021"],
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
            "CDU",
            "Partei",
            2,
            "UWG Neu",
            "Wählergruppe",
            3,
            "Bürgerliste Musterhausen",
            "Wählergruppe",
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
        [
            1,
            5916,
            "Musterhausen",
            3159016,
            "Musterhausen",
            19,
            21,
            "bis 10.000",
            640,
            300,
            60,
            10,
            840,
            420,
            4,
            7,
            252,
            2,
            4,
            168,
            2,
            2,
        ],
    ]
    sha_gw = write_minimal_xlsx(state_office / "gw2021.xlsx", [("Tabelle1", gw_rows)])

    # 3. County council 2021 (wahlen_sh_csv + companion .xlsx, postal included)
    sha_kw_comp = write_minimal_xlsx(
        portal / "kw2021_comp.xlsx",
        [
            (
                "Kreiswahl",
                [
                    [
                        "Gemeinde",
                        "Regionalschlüssel",
                        "Feld",
                        "Wahlvorschlag Kurzbezeichnung",
                        "Wahlvorschlag Langbezeichnung",
                    ],
                    ["Musterhausen", ars, "D1", "CDU", "Christlich Demokratische Union"],
                    ["", "", "D2", "SPD", "Sozialdemokratische Partei Deutschlands"],
                ],
            )
        ],
    )
    kw_csv = portal / "ergebnis-download-kreiswahl.csv"
    kw_csv.write_text(
        "Gemeinde;Wahlkreisnummer;Erfassungsgebietsnummer;Erfassungsgebietsart;"
        "Ausgezaehlt abweichend Gebiet;Ausgezaehlt abweichend AGS;Ausbleibend;"
        "Wahlberechtigte gesamt (A);Wahlberechtigte ohne Wahlschein (A1);"
        "Wahlberechtigte mit Wahlschein (A2);Wahlberechtigte nicht im WVZ (A3);"
        "Waehlende gesamt (B);Waehlende ohne Wahlschein;Waehlende mit Wahlschein;"
        "Urnenwaehlende mit Wahlschein in Urnenwahllokal;"
        "Briefwaehlende mit Wahlschein in Urnenwahllokal;"
        "Stimmen ungueltige (C);Stimmen gueltige (D);D1;D2;\n"
        f"{ars};{ars}01;59016001;STIMMBEZIRK;;;N;380;320;60;0;220;180;40;0;40;2;218;120;98;\n"
        f"{ars};{ars}01;59016002;STIMMBEZIRK;;;N;260;220;40;0;150;120;30;0;30;0;150;85;65;\n",
        encoding="utf-8-sig",
    )
    sha_kw_csv = hashlib.sha256(kw_csv.read_bytes()).hexdigest()

    # 4. Second source for Europawahl 2024 with a WRONG figure in district 1 (+1/-1 swapped so
    # municipality total still matches, proving unit-by-unit checking catches it!).
    sha_ew_comp = write_minimal_xlsx(
        portal / "ew2024_comp.xlsx",
        [
            (
                "Europawahl",
                [
                    [
                        "Gemeinde",
                        "Regionalschlüssel",
                        "Feld",
                        "Wahlvorschlag Kurzbezeichnung",
                        "Wahlvorschlag Langbezeichnung",
                    ],
                    ["Musterhausen", ars, "D1", "CDU", "Christlich Demokratische Union"],
                    ["", "", "D2", "SPD", "Sozialdemokratische Partei Deutschlands"],
                    ["", "", "D3", "Die Linke", "Die Linke"],
                    ["", "", "D4", "UWG Neu", "Unabhängige Wählergemeinschaft Musterhausen"],
                ],
            )
        ],
    )
    ew_csv = portal / "ergebnis-download-europawahl_2024_sh.csv"
    ew_csv.write_text(
        "Gemeinde;Wahlkreisnummer;Erfassungsgebietsnummer;Erfassungsgebietsart;"
        "Ausgezaehlt abweichend Gebiet;Ausgezaehlt abweichend AGS;Ausbleibend;"
        "Wahlberechtigte gesamt (A);Wahlberechtigte ohne Wahlschein (A1);"
        "Wahlberechtigte mit Wahlschein (A2);Wahlberechtigte nicht im WVZ (A3);"
        "Waehlende gesamt (B);Waehlende ohne Wahlschein;Waehlende mit Wahlschein;"
        "Urnenwaehlende mit Wahlschein in Urnenwahllokal;"
        "Briefwaehlende mit Wahlschein in Urnenwahllokal;"
        "Stimmen ungueltige (C);Stimmen gueltige (D);D1;D2;D3;D4;\n"
        # District 1: CDU 81 (primary 80), SPD 59 (primary 60)
        f"{ars};01;59016001;STIMMBEZIRK;;;N;390;330;60;0;200;200;0;0;0;0;200;81;59;30;30;\n"
        # District 2: CDU 59 (primary 60), SPD 46 (primary 45)
        f"{ars};01;59016002;STIMMBEZIRK;;;N;265;220;45;0;150;150;0;0;0;0;150;59;46;25;20;\n"
        f"{ars};01;59916001;BRIEFWAHLBEZIRK;;;N;0;0;0;0;100;0;100;0;100;0;100;45;25;15;15;\n",
        encoding="utf-8-sig",
    )
    sha_ew_csv = hashlib.sha256(ew_csv.read_bytes()).hexdigest()

    return (
        {"state_office": state_office, "portal": portal},
        {
            "ltw": sha_ltw,
            "gw": sha_gw,
            "kw_csv": sha_kw_csv,
            "kw_comp": sha_kw_comp,
            "ew_csv": sha_ew_csv,
            "ew_comp": sha_ew_comp,
        },
    )


def test_invented_municipality_all_kinds_named_archives_and_wrong_second_source(
    tmp_path: Path,
    empty_catalogue: Path,
    wahlen_validator: ContractValidator,
    capsys: pytest.CaptureFixture[str],
    helpers: Any,
    build_invented_municipality: Callable[[Path], tuple[Path, Path]],
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """Req 9: state/county/municipal kinds, postal inside, multi-vote + local group, bad 2nd source."""
    _ = sandbox_worker_if_no_bwrap
    ars = helpers.invented_ars
    inst, federal_archive = build_invented_municipality(tmp_path)
    extra_archives, shas = _write_state_and_local_archives(tmp_path, ars)

    # Register the second local group separately (never joined with UWG)
    parties_path = inst / "elections" / "parties.toml"
    parties_path.write_text(
        parties_path.read_text(encoding="utf-8")
        + '\n[[party]]\nkey = "buergerliste-musterhausen"\nshort_name = "BLM"\n'
        'name = "Bürgerliste Musterhausen"\nkind = "voter_group"\n'
        'aliases = ["Bürgerliste Musterhausen"]\n',
        encoding="utf-8",
    )

    # Tag existing federal sources with archive="federal" and add state, county, municipal + bad 2nd
    sources_path = inst / "elections" / "sources.toml"
    orig_sources = sources_path.read_text(encoding="utf-8").replace(
        'format = "federal_zip"',
        'archive = "federal"\nformat = "federal_zip"',
    )
    sources_path.write_text(
        orig_sources
        + f"""
[[election.source]]
id = "portal-ew-2024"
archive = "portal"
format = "wahlen_sh_csv"
file = "ergebnis-download-europawahl_2024_sh.csv"
companion = "ew2024_comp.xlsx"
companion_sha256 = "{shas["ew_comp"]}"
state_prefix = "031"
publisher = "Portal Office"
title = "EW 2024 Portal"
official_url = "https://example.invalid/ew24_portal.csv"
sha256 = "{shas["ew_csv"]}"
retrieved_on = 2026-12-25
channel = "official"
role = "second_source"

[[election]]
slug = "landtagswahl-2022"
kind = "state"
date = 2022-05-08
round = 1
title = {{ de = "Landtagswahl 2022", en = "State election 2022" }}

[[election.source]]
id = "so-ltw-2022"
archive = "state_office"
format = "state_workbook"
file = "ltw2022.xlsx"
state_prefix = "031"
publisher = "State Statistical Office"
title = "LTW 2022"
official_url = "https://example.invalid/ltw2022.xlsx"
sha256 = "{shas["ltw"]}"
retrieved_on = 2026-12-25
channel = "official"
role = "primary"

[[election]]
slug = "kreiswahl-2021"
kind = "district_council"
date = 2021-09-12
round = 1
title = {{ de = "Kreistagswahl 2021 (Anteil Musterhausen)", en = "County council election 2021 (Musterhausen share)" }}

[[election.source]]
id = "portal-kw-2021"
archive = "portal"
format = "wahlen_sh_csv"
file = "ergebnis-download-kreiswahl.csv"
companion = "kw2021_comp.xlsx"
companion_sha256 = "{shas["kw_comp"]}"
state_prefix = "031"
publisher = "Portal Office"
title = "KW 2021"
official_url = "https://example.invalid/kw2021.csv"
sha256 = "{shas["kw_csv"]}"
retrieved_on = 2026-12-25
channel = "official"
role = "primary"

[[election]]
slug = "gemeindewahl-2021"
kind = "municipal_council"
date = 2021-09-12
round = 1
title = {{ de = "Gemeindewahl 2021", en = "Municipal council election 2021" }}
votes_per_voter = 3
votes_per_voter_source = "§ 36 Abs. 1 NKWG (3 Stimmen je wahlberechtigter Person)"

[[election.source]]
id = "so-gw-2021"
archive = "state_office"
format = "municipal_table"
file = "gw2021.xlsx"
publisher = "State Statistical Office"
title = "GW 2021"
official_url = "https://example.invalid/gw2021.xlsx"
sha256 = "{shas["gw"]}"
retrieved_on = 2026-12-25
channel = "official"
role = "primary"
""",
        encoding="utf-8",
    )

    archive_args = [
        "--catalogue",
        str(empty_catalogue),
        "--archive",
        f"federal={federal_archive}",
        "--archive",
        f"state_office={extra_archives['state_office']}",
        "--archive",
        f"portal={extra_archives['portal']}",
    ]

    # 1. Without checks.toml, the wrong district figure in portal-ew-2024 stops the freeze
    capsys.readouterr()
    rc_fail = wahlen_main(
        ["freeze", "--instance", str(inst), *archive_args, "--out", str(tmp_path / "fail_out")]
    )
    assert rc_fail == 1
    err_text = capsys.readouterr().err
    assert "second_source" in err_text
    assert "unit 1" in err_text
    assert "primary 80 != second 81" in err_text

    # 2. Accepting every known discrepancy with reason and both figures lets the freeze complete
    (inst / "elections" / "checks.toml").write_text(
        """
[[accepted]]
election = "bundestagswahl-2013"
check = "reference_official_total"
reason = { de = "Synthetisches Testarchiv ohne bundesweite Bezirke.", en = "Synthetic test archive without nationwide districts." }

[[accepted]]
election = "bundestagswahl-2017"
check = "reference_official_total"
reason = { de = "Synthetisches Testarchiv ohne bundesweite Bezirke.", en = "Synthetic test archive without nationwide districts." }

[[accepted]]
election = "bundestagswahl-2021"
check = "reference_official_total"
reason = { de = "Synthetisches Testarchiv ohne bundesweite Bezirke.", en = "Synthetic test archive without nationwide districts." }

[[accepted]]
election = "europawahl-2024"
check = "reference_official_total"
reason = { de = "Synthetisches Testarchiv ohne bundesweite Bezirke.", en = "Synthetic test archive without nationwide districts." }

[[accepted]]
election = "europawahl-2024"
check = "second_source"
reason = { de = "Bekannter Zahlendreher im Testbestand (Bezirk 1, CDU: 80 gegen 81).", en = "Known district transposition in test fixture (unit 1 CDU primary 80 vs second 81)." }

[[accepted.difference]]
unit = "unit 1"
contest = "single"
field = "cdu"
primary = 80
second = 81

[[accepted.difference]]
unit = "unit 1"
contest = "single"
field = "spd"
primary = 60
second = 59

[[accepted.difference]]
unit = "unit 2"
contest = "single"
field = "cdu"
primary = 60
second = 59

[[accepted.difference]]
unit = "unit 2"
contest = "single"
field = "spd"
primary = 45
second = 46
""",
        encoding="utf-8",
    )
    out = tmp_path / "full_out"
    assert wahlen_main(["freeze", "--instance", str(inst), *archive_args, "--out", str(out)]) == 0

    base = out / "v1" / "elections" / ars
    for slug in ("landtagswahl-2022", "kreiswahl-2021", "gemeindewahl-2021", "europawahl-2024"):
        payload = json.loads((base / "elections" / f"{slug}.json").read_text(encoding="utf-8"))
        wahlen_validator.validate("getElection", f"/v1/elections/{ars}/elections/{slug}", payload)
    for kind in ("state", "district_council", "municipal_council"):
        payload = json.loads((base / "history" / f"{kind}.json").read_text(encoding="utf-8"))
        wahlen_validator.validate("getHistory", f"/v1/elections/{ars}/history/{kind}", payload)

    # State 2022: postal votes inside -> places have basis='all' and turnout_percent
    ltw = json.loads((base / "elections" / "landtagswahl-2022.json").read_text(encoding="utf-8"))
    assert ltw["ballot_box_result"] == []
    assert all(p["basis"] == "all" for p in ltw["places"])
    assert ltw["places"][0]["contests"][0]["turnout"]["turnout_percent"] == 65.8  # 250 / 380

    # County 2021: municipality-share note and no seats
    kw = json.loads((base / "elections" / "kreiswahl-2021.json").read_text(encoding="utf-8"))
    assert kw["seats"] is None
    assert kw.get("notes") and "Kreistag" in kw["notes"][0]["de"]

    # Municipal 2021: 3 votes/voter, shares of valid votes (840), local group separate, women/men seats
    gw = json.loads((base / "elections" / "gemeindewahl-2021.json").read_text(encoding="utf-8"))
    assert gw["result"][0]["votes_per_voter"] == 3
    by_key = {o["party_key"]: o for o in gw["result"][0]["options"]}
    assert by_key["cdu"]["share_percent"] == 50.0  # 420 / 840
    assert by_key["uwg-musterhausen"]["share_percent"] == 30.0  # 252 / 840
    assert by_key["buergerliste-musterhausen"]["share_percent"] == 20.0  # 168 / 840
    assert gw["seats"]["regular"] == 19
    assert gw["seats"]["total"] == 21
    blm_seats = next(
        g for g in gw["seats"]["groups"] if g["party_key"] == "buergerliste-musterhausen"
    )
    assert (blm_seats["seats"], blm_seats["women"], blm_seats["men"]) == (4, 2, 2)

    # Europawahl 2024: accepted second_source stays passed=False with both figures and reason
    ew = json.loads((base / "elections" / "europawahl-2024.json").read_text(encoding="utf-8"))
    sec = next(c for c in ew["checks"] if c["name"] == "second_source")
    assert sec["passed"] is False
    assert "primary 80 != second 81" in sec["note"]
    assert "Known district transposition" in sec["note"]

    # 3. Removing a district from places.toml ends the freeze naming the unmapped unit
    places_path = inst / "elections" / "places.toml"
    places_path.write_text(
        places_path.read_text(encoding="utf-8").replace('numbers = ["2"]', 'numbers = ["99"]'),
        encoding="utf-8",
    )
    capsys.readouterr()
    rc_unmapped = wahlen_main(
        ["freeze", "--instance", str(inst), *archive_args, "--out", str(tmp_path / "unmapped_out")]
    )
    assert rc_unmapped == 1
    assert "002" in capsys.readouterr().err
