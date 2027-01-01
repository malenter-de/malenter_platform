"""Independent recount of invented statewide workbook and CSV files (review_1 Finding 3)."""

from __future__ import annotations

import hashlib
import importlib
import json
import sys
from pathlib import Path
from typing import Any

import pytest

import wahlen.prepare as prepare_mod
import wahlen.verified_sources as verified_sources_mod
from wahlen.freeze import freeze_instance
from wahlen.model import BilingualText
from wahlen.references import (
    ElectionKindReferenceRule,
    ReferenceAreaDef,
    ReferenceRegistry,
)

from ._xlsx_writer import write_minimal_xlsx

pytestmark = [pytest.mark.integration, pytest.mark.timeout(60)]

SYSTEM = Path(__file__).resolve().parents[1] / "system"
if str(SYSTEM) not in sys.path:
    sys.path.insert(0, str(SYSTEM))
recount = importlib.import_module("recount")


def test_recount_catches_tampered_state_reference_in_workbook_and_csv(
    tmp_path: Path,
    empty_catalogue: Path,
    monkeypatch: pytest.MonkeyPatch,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """Independent recount must sum statewide workbook and CSV files and catch tampered totals."""
    state_reg = ReferenceRegistry(
        country=ReferenceAreaDef(
            level="country",
            key="000000000000",
            name=BilingualText(de="Testbund", en="Sample Country"),
        ),
        states_by_prefix={
            "91": ReferenceAreaDef(
                level="state",
                key="910000000000",
                name=BilingualText(de="Musterland", en="Sample State"),
                prefix="91",
            )
        },
        rules_by_kind={"state": ElectionKindReferenceRule(level="state")},
    )
    monkeypatch.setattr(verified_sources_mod, "load_reference_registry", lambda: state_reg)
    monkeypatch.setattr(prepare_mod, "load_reference_registry", lambda: state_reg)

    archive = tmp_path / "archive"
    archive.mkdir()
    wb_path = archive / "ltw_2020.xlsx"
    write_minimal_xlsx(
        wb_path,
        [
            (
                "Tabelle1",
                [
                    ["Landtagswahl am 14.05.2020 - Endgültiges Ergebnis"],
                    [
                        "Landesschlüssel",
                        "Statistische Kennziffer",
                        "Gemeindename",
                        "Wahlberechtigte insgesamt",
                        "Wahlberechtigte mit Sperrvermerk",
                        "Wähler insgesamt",
                        "Briefwähler",
                        "Ungültige Erststimmen",
                        "Gültige Erststimmen",
                        "ALP Erststimmen",
                        "BLP Erststimmen",
                        "Ungültige Zweitstimmen",
                        "Gültige Zweitstimmen",
                        "ALP Zweitstimmen",
                        "BLP Zweitstimmen",
                    ],
                    ["", "", "", "A", "A2", "B", "B2b", "C", "D", "D1", "D2", "E", "F", "F1", "F2"],
                    [
                        "910",
                        "11001001",
                        "Nordstadt",
                        200,
                        40,
                        120,
                        20,
                        2,
                        118,
                        70,
                        48,
                        1,
                        119,
                        68,
                        51,
                    ],
                    [
                        "910",
                        "12002001",
                        "Osthausen",
                        300,
                        50,
                        180,
                        30,
                        3,
                        177,
                        100,
                        77,
                        2,
                        178,
                        95,
                        83,
                    ],
                ],
            )
        ],
    )
    comp_path = archive / "ltw_2022_comp.xlsx"
    write_minimal_xlsx(
        comp_path,
        [
            (
                "Feldbezeichnungen",
                [
                    ["Landtagswahl 2022", "", "", ""],
                    ["ALP", "BLP", "ALP", "BLP"],
                    ["D1", "D2", "F1", "F2"],
                ],
            )
        ],
    )
    csv_path = archive / "ltw_2022.csv"
    csv_path.write_text(
        "\n".join(
            [
                (
                    "Gemeinde/Amt Nr.;Wahlbezirk Nr.;Erfassungsgebietsart;Gemeinde;"
                    "Wahlberechtigte gesamt (A);Wahlberechtigte mit Wahlschein (A2);"
                    "Waehlende gesamt (B);Briefwaehlende (B2b);"
                    "Direktstimmen ungueltige (C);Direktstimmen gueltige (D);D1;D2;"
                    "Listenstimmen ungueltige (E);Listenstimmen gueltige (F);F1;F2"
                ),
                "910110001001;11001001;STIMMBEZIRK;Nordstadt;200;40;110;0;1;109;60;49;2;108;58;50",
                "910110001001;11001901;BRIEFWAHLBEZIRK;Nordstadt;0;0;35;35;0;35;20;15;0;35;19;16",
                "910120002002;12002001;STIMMBEZIRK;Osthausen;250;50;130;0;2;128;70;58;1;129;69;60",
                "910120002002;12002901;BRIEFWAHLBEZIRK;Osthausen;0;0;45;45;0;45;25;20;0;45;24;21",
            ]
        ),
        encoding="utf-8",
    )

    wb_sha = hashlib.sha256(wb_path.read_bytes()).hexdigest()
    csv_sha = hashlib.sha256(csv_path.read_bytes()).hexdigest()
    comp_sha = hashlib.sha256(comp_path.read_bytes()).hexdigest()

    instance = tmp_path / "instance"
    (instance / "elections").mkdir(parents=True)
    (instance / "instance.toml").write_text(
        'state = "SH"\n[area]\nars = "910110001001"\nname = "Nordstadt"\nlevel = "municipality"\n',
        encoding="utf-8",
    )
    (instance / "elections" / "parties.toml").write_text(
        '[[party]]\nkey = "alp"\nshort_name = "ALP"\nname = "Alpha Partei"\n'
        'kind = "party"\naliases = ["ALP"]\n'
        '[[party]]\nkey = "blp"\nshort_name = "BLP"\nname = "Beta Partei"\n'
        'kind = "party"\naliases = ["BLP"]\n',
        encoding="utf-8",
    )
    (instance / "elections" / "places.toml").write_text(
        '[[place]]\nslug = "nordstadt"\nname = "Nordstadt"\n'
        '[[place.units]]\nelections = { from = 2000-01-01 }\nnumbers = ["001"]\n'
        'evidence = { de = "Test", en = "Test" }\ncomparable_with_next = true\n',
        encoding="utf-8",
    )
    (instance / "elections" / "sources.toml").write_text(
        f"""licence = "CC-BY-4.0"

[[election]]
slug = "landtagswahl-2020"
kind = "state"
date = 2020-05-14
title = {{ de = "Landtagswahl 2020", en = "State Election 2020" }}

[[election.source]]
id = "src-2020"
role = "primary"
format = "state_workbook"
file = "ltw_2020.xlsx"
sha256 = "{wb_sha}"
state_prefix = "910"
publisher = "Landesamt"
title = "LTW 2020"
official_url = "https://example.invalid/2020"
retrieved_on = 2026-01-01
licence = "CC-BY-4.0"
channel = "official"

[[election]]
slug = "landtagswahl-2022"
kind = "state"
date = 2022-05-08
title = {{ de = "Landtagswahl 2022", en = "State Election 2022" }}

[[election.source]]
id = "src-2022"
role = "primary"
format = "wahlen_sh_csv"
file = "ltw_2022.csv"
sha256 = "{csv_sha}"
companion = "ltw_2022_comp.xlsx"
companion_sha256 = "{comp_sha}"
state_prefix = "910"
publisher = "Landesamt"
title = "LTW 2022"
official_url = "https://example.invalid/2022"
retrieved_on = 2026-01-01
licence = "CC-BY-4.0"
channel = "official"
""",
        encoding="utf-8",
    )
    (instance / "elections" / "recount.toml").write_text(
        """[[election]]
slug = "landtagswahl-2020"
reader = "letters"
number = "B"
name = "C"
match = [{ column = "C", equals = "Nordstadt" }]
turnout = { entitled = "D", with_card = "E", voters = "F" }

[[election.contest]]
kind = "first_vote"
invalid = "H"
valid = "I"
first = "J"
options = ["ALP", "BLP"]

[[election.contest]]
kind = "second_vote"
invalid = "L"
valid = "M"
first = "N"
options = ["ALP", "BLP"]

[[election]]
slug = "landtagswahl-2022"
reader = "coded"
number = "Wahlbezirk Nr."
match = [{ column = "Gemeinde/Amt Nr.", prefix = "910110001001" }]
postal = { column = "Erfassungsgebietsart", contains = "BRIEF" }
turnout = { entitled = "Wahlberechtigte gesamt (A)", with_card = "Wahlberechtigte mit Wahlschein (A2)", voters = "Waehlende gesamt (B)" }
companion = { sheet = "Feldbezeichnungen", name_row = 1, code_row = 2 }

[[election.contest]]
kind = "first_vote"
invalid = "Direktstimmen ungueltige (C)"
valid = "Direktstimmen gueltige (D)"
option_prefix = "D"

[[election.contest]]
kind = "second_vote"
invalid = "Listenstimmen ungueltige (E)"
valid = "Listenstimmen gueltige (F)"
option_prefix = "F"
""",
        encoding="utf-8",
    )

    out = tmp_path / "out"
    freeze_instance(instance, archive, out, catalogue_dir=empty_catalogue)

    clean = recount.recount(
        out, instance, {"default": archive}, districts=0, catalogue_dir=empty_catalogue
    )
    assert all(not t.differences for t in clean), [t.differences for t in clean]

    # Tamper with ONE statewide reference entitled figure on both elections (invisible to check_against)
    for slug in ("landtagswahl-2020", "landtagswahl-2022"):
        ans_path = next(out.glob(f"v1/elections/*/elections/{slug}.json"))
        answer: dict[str, Any] = json.loads(ans_path.read_text("utf-8"))
        answer["references"][0]["result"][0]["turnout"]["entitled"] += 1
        ans_path.write_text(json.dumps(answer), encoding="utf-8")

    red = recount.recount(
        out, instance, {"default": archive}, districts=0, catalogue_dir=empty_catalogue
    )
    assert [t.slug for t in red if t.differences] == ["landtagswahl-2020", "landtagswahl-2022"]
    for t in red:
        assert any("ref 910000000000" in d for d in t.differences), t.differences
