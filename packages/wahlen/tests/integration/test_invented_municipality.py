"""End-to-end integration test for an invented municipality of another state.

Exercises the full ``election_files`` -> ``wahlen`` -> frozen JSON pipeline on
Musterhausen (Lower Saxony, ARS ``031590016016``) with:
- two postal districts in one election;
- a merged polling district with a comparability break;
- a renamed national party (``PDS`` -> ``DIE LINKE`` -> ``Die Linke``) and a
  renamed local voter group (``UWG Alt`` -> ``UWG Neu``);
- an election that cannot be resolved into places (``[[unresolved]]``);
- a second election kind (European Parliament);
- byte-identical determinism across runs and SHA-256 tamper refusal.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from malenter.freeze import ContractValidator
from wahlen.cli import main as wahlen_main

pytestmark = pytest.mark.integration

_HEADER_BTW = (
    "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;"
    "Wahlbezirk;Bezirksart;"
    "Wahlberechtigte (A);Wahlberechtigte ohne Sperrvermerk (A1);"
    "Wahlberechtigte mit Sperrvermerk (A2);Wahlberechtigte nach § 25 Abs. 2 BWO (A3);"
    "Wählende (B);Wählende mit Wahlschein (B1);"
    "Ungültige - Erststimmen;Gültige - Erststimmen;"
    "CDU - Erststimmen;SPD - Erststimmen;{left} - Erststimmen;{local} - Erststimmen;"
    "Ungültige - Zweitstimmen;Gültige - Zweitstimmen;"
    "CDU - Zweitstimmen;SPD - Zweitstimmen;{left} - Zweitstimmen;{local} - Zweitstimmen"
)

_HEADER_EU = (
    "Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;"
    "Wahlbezirk;Bezirksart;"
    "Wahlberechtigte (A);Wahlberechtigte ohne Sperrvermerk (A1);"
    "Wahlberechtigte mit Sperrvermerk (A2);Wahlberechtigte nach § 25 Abs. 2 BWO (A3);"
    "Wähler (B);Wähler mit Wahlschein (B1);"
    "Ungültig;Gültig;CDU;SPD;Die Linke;UWG Neu"
)


def _btw_row(
    wbz: str,
    b_art: str,
    a: int,
    a2: int,
    b: int,
    b1: int,
    inv: int,
    votes: tuple[int, int, int, int],
) -> str:
    val = b - inv
    assert sum(votes) == val
    a1 = a - a2
    v_str = ";".join(str(x) for x in votes)
    return (
        f"52;03;1;59;0016;016;{wbz};{b_art};"
        f"{a};{a1};{a2};0;{b};{b1};"
        f"{inv};{val};{v_str};"
        f"{inv};{val};{v_str}"
    )


def _eu_row(
    wbz: str,
    b_art: str,
    a: int,
    a2: int,
    b: int,
    b1: int,
    inv: int,
    votes: tuple[int, int, int, int],
) -> str:
    val = b - inv
    assert sum(votes) == val
    a1 = a - a2
    v_str = ";".join(str(x) for x in votes)
    return f"03;1;59;0016;016;{wbz};{b_art};{a};{a1};{a2};0;{b};{b1};{inv};{val};{v_str}"


def _build_invented_fixture(tmp_path: Path, helpers: Any) -> tuple[Path, Path]:
    INVENTED_ARS = helpers.invented_ars
    write_federal_zip = helpers.write_federal_zip
    archive = tmp_path / "archive"
    inst = tmp_path / "musterhausen"
    (inst / "elections").mkdir(parents=True)

    # 1. 2013 federal (unresolved districts, uses 'PDS' and 'UWG Alt')
    csv_2013 = "\n".join(
        [
            "Bundestagswahl 2013",
            _HEADER_BTW.format(left="PDS", local="UWG Alt"),
            _btw_row("001", "0", 300, 30, 200, 0, 2, (80, 70, 30, 18)),
            _btw_row("002", "0", 300, 30, 200, 0, 2, (75, 75, 28, 20)),
            _btw_row("901", "5", 0, 0, 60, 60, 0, (25, 20, 10, 5)),
        ]
    )
    sha_2013 = write_federal_zip(
        archive / "btw13.zip",
        csv_member="btw13_wbz_ergebnisse.csv",
        csv_text=csv_2013,
    )

    # 2. 2017 federal (3 ballot boxes: 001 Nord, 002 Süd, 003 West; 1 postal: 901; 'DIE LINKE', 'UWG Alt')
    csv_2017 = "\n".join(
        [
            "Bundestagswahl 2017",
            _HEADER_BTW.format(left="DIE LINKE", local="UWG Alt"),
            _btw_row("001", "0", 200, 30, 130, 0, 2, (50, 40, 20, 18)),
            _btw_row("002", "0", 180, 20, 120, 0, 0, (45, 35, 20, 20)),
            _btw_row("003", "0", 250, 40, 160, 0, 0, (60, 50, 30, 20)),
            _btw_row("901", "5", 0, 0, 90, 90, 0, (40, 25, 15, 10)),
        ]
    )
    sha_2017 = write_federal_zip(
        archive / "btw17.zip",
        csv_member="btw17_wbz_ergebnisse.csv",
        csv_text=csv_2017,
    )

    # 3. 2021 federal (MERGED district 001 = Nord+Süd, 002 = West; TWO postal districts 901 + 902;
    #    renamed 'Die Linke' + 'UWG Neu')
    csv_2021 = "\n".join(
        [
            "Bundestagswahl 2021",
            _HEADER_BTW.format(left="Die Linke", local="UWG Neu"),
            _btw_row("001", "0", 380, 70, 230, 0, 2, (90, 70, 40, 28)),
            _btw_row("002", "0", 260, 50, 170, 0, 0, (70, 50, 35, 15)),
            _btw_row("901", "5", 0, 0, 70, 70, 0, (30, 20, 12, 8)),
            _btw_row("902", "5", 0, 0, 50, 50, 0, (20, 15, 10, 5)),
        ]
    )
    sha_2021 = write_federal_zip(
        archive / "btw21.zip",
        csv_member="btw21_wbz_ergebnisse.csv",
        csv_text=csv_2021,
    )

    # 4. 2024 European election (different kind, 2 ballot boxes + 1 postal)
    csv_2024 = "\n".join(
        [
            "Europawahl 2024",
            _HEADER_EU,
            _eu_row("001", "0", 390, 60, 200, 0, 0, (80, 60, 30, 30)),
            _eu_row("002", "0", 265, 45, 150, 0, 0, (60, 45, 25, 20)),
            _eu_row("901", "5", 0, 0, 100, 100, 0, (45, 25, 15, 15)),
        ]
    )
    sha_2024 = write_federal_zip(
        archive / "ew24.zip",
        csv_member="ew24_wbz_ergebnisse.csv",
        csv_text=csv_2024,
    )

    (inst / "instance.toml").write_text(
        f"""
[area]
ars = "{INVENTED_ARS}"
name = "Musterhausen"
level = "municipality"
""",
        encoding="utf-8",
    )
    (inst / "elections" / "parties.toml").write_text(
        """
[[party]]
key = "uwg-musterhausen"
short_name = "UWG"
name = "Unabhängige Wählergemeinschaft Musterhausen"
kind = "voter_group"
aliases = ["UWG Alt", "UWG Neu"]
""",
        encoding="utf-8",
    )
    (inst / "elections" / "places.toml").write_text(
        """
[[place]]
slug = "nord-sued"
name = "Norddorf und Süddorf"

[[place.units]]
elections = { from = 2017-01-01, to = 2019-12-31 }
numbers = ["1", "2"]
evidence = "Districts 1 and 2 in 2017."
comparable_with_next = false
break_reason = { de = "Wahlbezirke 1 und 2 wurden 2021 mit neuem Zuschnitt zusammengelegt.", en = "Districts 1 and 2 were merged with redrawn boundaries in 2021." }

[[place.units]]
elections = { from = 2020-01-01 }
numbers = ["1"]
evidence = "Merged district 1 from 2021 onward."

[[place]]
slug = "westfeld"
name = "Westfeld"

[[place.units]]
elections = { from = 2017-01-01, to = 2019-12-31 }
numbers = ["3"]
evidence = "District 3 in 2017."
comparable_with_next = true

[[place.units]]
elections = { from = 2020-01-01 }
numbers = ["2"]
evidence = "Renumbered to district 2 in 2021 without boundary change."

[[unresolved]]
election = "bundestagswahl-2013"
reason = { de = "Wahlbezirke 2013 sind keinem Ort zuzuordnen.", en = "2013 polling districts cannot be resolved into places." }
""",
        encoding="utf-8",
    )
    (inst / "elections" / "gaps.toml").write_text(
        """
[[gap]]
kind = "european"
from = 2019-05-26
to = 2019-05-26
missing = "everything"
note = { de = "Europawahl 2019 fehlt im Beispielarchiv.", en = "2019 European election missing in fixture archive." }
""",
        encoding="utf-8",
    )
    (inst / "elections" / "sources.toml").write_text(
        f"""
[[election]]
slug = "bundestagswahl-2013"
kind = "federal"
date = 2013-09-22
round = 1
title = {{ de = "Bundestagswahl 2013", en = "Federal election 2013" }}

[[election.source]]
id = "test-btw-2013"
format = "federal_zip"
file = "btw13.zip"
publisher = "Test Office"
title = "BTW 2013"
official_url = "https://example.invalid/btw13.zip"
sha256 = "{sha_2013}"
retrieved_on = 2026-12-25
channel = "official"
role = "primary"

[[election]]
slug = "bundestagswahl-2017"
kind = "federal"
date = 2017-09-24
round = 1
title = {{ de = "Bundestagswahl 2017", en = "Federal election 2017" }}

[[election.source]]
id = "test-btw-2017"
format = "federal_zip"
file = "btw17.zip"
publisher = "Test Office"
title = "BTW 2017"
official_url = "https://example.invalid/btw17.zip"
sha256 = "{sha_2017}"
retrieved_on = 2026-12-25
channel = "official"
role = "primary"

[[election]]
slug = "bundestagswahl-2021"
kind = "federal"
date = 2021-09-26
round = 1
title = {{ de = "Bundestagswahl 2021", en = "Federal election 2021" }}

[[election.source]]
id = "test-btw-2021"
format = "federal_zip"
file = "btw21.zip"
publisher = "Test Office"
title = "BTW 2021"
official_url = "https://example.invalid/btw21.zip"
sha256 = "{sha_2021}"
retrieved_on = 2026-12-25
channel = "official"
role = "primary"

[[election]]
slug = "europawahl-2024"
kind = "european"
date = 2024-06-09
round = 1
title = {{ de = "Europawahl 2024", en = "European election 2024" }}

[[election.source]]
id = "test-ew-2024"
format = "federal_zip"
file = "ew24.zip"
publisher = "Test Office"
title = "EW 2024"
official_url = "https://example.invalid/ew24.zip"
sha256 = "{sha_2024}"
retrieved_on = 2026-12-25
channel = "official"
role = "primary"
""",
        encoding="utf-8",
    )
    return inst, archive


def test_invented_municipality_end_to_end_freeze_determinism_and_sha_refusal(
    tmp_path: Path,
    wahlen_validator: ContractValidator,
    capsys: pytest.CaptureFixture[str],
    helpers: Any,
) -> None:
    INVENTED_ARS = helpers.invented_ars
    inst, archive = _build_invented_fixture(tmp_path, helpers)
    out1 = tmp_path / "out1"
    out2 = tmp_path / "out2"

    assert (
        wahlen_main(
            ["freeze", "--instance", str(inst), "--archive", str(archive), "--out", str(out1)]
        )
        == 0
    )
    assert (
        wahlen_main(
            ["freeze", "--instance", str(inst), "--archive", str(archive), "--out", str(out2)]
        )
        == 0
    )

    # Determinism: exact same paths and exact same bytes
    files1 = sorted(p.relative_to(out1) for p in out1.rglob("*.json"))
    files2 = sorted(p.relative_to(out2) for p in out2.rglob("*.json"))
    assert files1 == files2
    for rel in files1:
        assert (out1 / rel).read_bytes() == (out2 / rel).read_bytes()

    base = out1 / "v1" / "elections" / INVENTED_ARS

    # Validate every file against spec/api/wahlen.openapi.yaml
    expected_ops = [
        ("listElectionAreas", "/v1/elections", out1 / "v1" / "elections.json"),
        (
            "getElections",
            f"/v1/elections/{INVENTED_ARS}",
            out1 / "v1" / "elections" / f"{INVENTED_ARS}.json",
        ),
        ("getTurnoutHistory", f"/v1/elections/{INVENTED_ARS}/turnout", base / "turnout.json"),
        ("listPlaces", f"/v1/elections/{INVENTED_ARS}/places", base / "places.json"),
        (
            "getHistory",
            f"/v1/elections/{INVENTED_ARS}/history/federal",
            base / "history" / "federal.json",
        ),
        (
            "getHistory",
            f"/v1/elections/{INVENTED_ARS}/history/european",
            base / "history" / "european.json",
        ),
        (
            "getElection",
            f"/v1/elections/{INVENTED_ARS}/elections/bundestagswahl-2013",
            base / "elections" / "bundestagswahl-2013.json",
        ),
        (
            "getElection",
            f"/v1/elections/{INVENTED_ARS}/elections/bundestagswahl-2017",
            base / "elections" / "bundestagswahl-2017.json",
        ),
        (
            "getElection",
            f"/v1/elections/{INVENTED_ARS}/elections/bundestagswahl-2021",
            base / "elections" / "bundestagswahl-2021.json",
        ),
        (
            "getElection",
            f"/v1/elections/{INVENTED_ARS}/elections/europawahl-2024",
            base / "elections" / "europawahl-2024.json",
        ),
        (
            "getPlace",
            f"/v1/elections/{INVENTED_ARS}/places/nord-sued",
            base / "places" / "nord-sued.json",
        ),
        (
            "getPlace",
            f"/v1/elections/{INVENTED_ARS}/places/westfeld",
            base / "places" / "westfeld.json",
        ),
    ]
    assert len(files1) == len(expected_ops)
    for op_id, address, file_path in expected_ops:
        wahlen_validator.validate(op_id, address, json.loads(file_path.read_text(encoding="utf-8")))

    # 1. Two postal districts in 2021
    d2021 = json.loads(
        (base / "elections" / "bundestagswahl-2021.json").read_text(encoding="utf-8")
    )
    postal_units = [u for u in d2021["units"] if u["basis"] == "postal"]
    assert [u["number"] for u in postal_units] == ["901", "902"]
    lead_all = next(c for c in d2021["result"] if c["leads"])
    lead_bb = next(c for c in d2021["ballot_box_result"] if c["leads"])
    assert lead_all["turnout"]["voters"] == 520  # 230 + 170 + 70 + 50
    assert lead_all["turnout"]["turnout_percent"] == 81.3  # 520 / 640
    assert lead_all["turnout"]["with_card_percent"] == 18.8  # 120 / 640
    assert lead_bb["turnout"]["voters"] == 400  # 230 + 170 (ballot boxes only)
    assert lead_bb["turnout"]["ballot_box_percent"] == 62.5  # 400 / 640
    assert lead_bb["turnout"]["with_card_percent"] == 18.8  # 120 / 640

    # 2. Renamed national ('DIE LINKE' -> 'Die Linke') and local ('UWG Alt' -> 'UWG Neu') parties
    linke_21 = next(o for o in lead_all["options"] if o["party_key"] == "die-linke")
    uwg_21 = next(o for o in lead_all["options"] if o["party_key"] == "uwg-musterhausen")
    assert linke_21["printed_name"] == "Die Linke"
    assert linke_21["share_percent"] == 18.7  # 97 / 518
    assert linke_21["folded"] is False
    assert linke_21["comparison"]["with"] == "bundestagswahl-2017"
    assert linke_21["comparison"]["votes"] == (40 + 35 + 12 + 10) - (20 + 20 + 30 + 15)
    assert linke_21["comparison"]["points"] == 1.7  # 97/518 - 85/498
    assert uwg_21["printed_name"] == "UWG Neu"
    assert uwg_21["comparison"]["with"] == "bundestagswahl-2017"

    hist_fed = json.loads((base / "history" / "federal.json").read_text(encoding="utf-8"))
    linke_series = next(
        s
        for s in hist_fed["series"]
        if s["party"]["key"] == "die-linke" and s["contest"] == "second_vote"
    )
    assert [p["election"] for p in linke_series["points"]] == [
        "bundestagswahl-2013",
        "bundestagswahl-2017",
        "bundestagswahl-2021",
    ]
    assert [p["joined"] for p in linke_series["points"]] == [False, True, True]

    # 3. Merged district break on nord-sued vs comparable westfeld
    ns_21 = next(p for p in d2021["places"] if p["slug"] == "nord-sued")
    wf_21 = next(p for p in d2021["places"] if p["slug"] == "westfeld")
    assert ns_21["contests"][0]["options"][0]["comparison"]["with"] is None
    assert "merged" in ns_21["contests"][0]["options"][0]["comparison"]["reason"]["en"].lower()
    assert wf_21["contests"][0]["options"][0]["comparison"]["with"] == "bundestagswahl-2017"

    ns_detail = json.loads((base / "places" / "nord-sued.json").read_text(encoding="utf-8"))
    ns_fed = next(k for k in ns_detail["kinds"] if k["kind"] == "federal")
    assert ns_fed["turnout"]["points"][1]["joined"] is False
    assert all(
        p["basis"] == "ballot_box" for s in ns_fed["municipality_series"] for p in s["points"]
    )

    # 4. Unresolved election 2013
    d2013 = json.loads(
        (base / "elections" / "bundestagswahl-2013.json").read_text(encoding="utf-8")
    )
    assert d2013["places"] == []
    places_list = json.loads((base / "places.json").read_text(encoding="utf-8"))
    assert [u["election"] for u in places_list["unresolved"]] == ["bundestagswahl-2013"]

    # 5. Tampered SHA-256 refuses the run
    (archive / "btw21.zip").write_bytes((archive / "btw21.zip").read_bytes() + b"\x00")
    capsys.readouterr()
    rc = wahlen_main(
        [
            "freeze",
            "--instance",
            str(inst),
            "--archive",
            str(archive),
            "--out",
            str(tmp_path / "out3"),
        ]
    )
    assert rc == 1
    assert "SHA-256 mismatch" in capsys.readouterr().err
