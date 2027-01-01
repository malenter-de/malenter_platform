"""Integration tests for local readers (.js, .html, .htm, .pdf), L4, and mayor answers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from election_files import reading_from_json
from malenter.freeze import ContractValidator
from wahlen.cli import main as wahlen_main
from wahlen.freeze import freeze_instance
from wahlen.reader import read_election_file_sandboxed

from ._local_fixtures import (
    write_mayor_js,
    write_municipal_2008_htm,
    write_municipal_2018_pdf,
    write_pcwahl_county_html,
    write_pcwahl_state_js,
)
from ._xlsx_writer import write_minimal_xlsx

pytestmark = [pytest.mark.integration, pytest.mark.timeout(60)]


def test_req1_reader_and_cli_read_js_html_htm_and_pdf_through_sandbox(
    tmp_path: Path,
    helpers: Any,
    capsys: pytest.CaptureFixture[str],
    sandbox_worker_without_bwrap: None,
) -> None:
    """Req 1: wahlen.reader and python -m wahlen read support .js, .html, .htm, .pdf with --area-name."""
    _ = sandbox_worker_without_bwrap
    ars = helpers.invented_ars
    name = helpers.invented_area.name

    js_path = tmp_path / "ltw2012.js"
    html_path = tmp_path / "kw2013.html"
    htm_path = tmp_path / "gw2008.htm"
    pdf_path = tmp_path / "gw2018.pdf"
    write_pcwahl_state_js(js_path)
    write_pcwahl_county_html(html_path)
    write_municipal_2008_htm(htm_path)
    write_municipal_2018_pdf(pdf_path)

    for fpath in (js_path, html_path, htm_path, pdf_path):
        direct = read_election_file_sandboxed(fpath, key=ars, area_name=name)
        rc = wahlen_main(["read", str(fpath), "--key", ars, "--area-name", name])
        captured = capsys.readouterr()
        assert rc == 0, f"{fpath.name}: {captured.err}"
        cli_reading = reading_from_json(captured.out)
        assert cli_reading == direct, fpath.name


def test_local_formats_municipality_part_second_source_seats_and_mayor_freeze(
    tmp_path: Path,
    helpers: Any,
    empty_catalogue: Path,
    wahlen_validator: ContractValidator,
    sandbox_worker_without_bwrap: None,
) -> None:
    """Invented municipality end-to-end freeze covering .js, .html, .htm, .pdf, L4 partial, and mayor."""
    _ = sandbox_worker_without_bwrap
    ars = helpers.invented_ars
    name = helpers.invented_area.name
    arch_county = tmp_path / "arch_county"
    arch_muni = tmp_path / "arch_muni"
    arch_state = tmp_path / "arch_state"
    arch_county.mkdir()
    arch_muni.mkdir()
    arch_state.mkdir()

    sha_ltw12 = write_pcwahl_state_js(arch_county / "ltw2012.js")
    sha_kw13 = write_pcwahl_county_html(arch_county / "kw2013.html")
    sha_gw08 = write_municipal_2008_htm(arch_county / "gw2008.htm")
    sha_gw18_pdf = write_municipal_2018_pdf(arch_muni / "gw2018.pdf")
    sha_bm16_r1 = write_mayor_js(
        arch_muni / "bm2016_r1.js",
        title="Bürgermeisterwahl 2016",
        status="Vorläufiges Endergebnis",
        c1=(45, 50),
        c2=(55, 45),
    )
    sha_bm16_r2 = write_mayor_js(
        arch_muni / "bm2016_r2.js",
        title="Bürgermeisterwahl 2016 Stichwahl",
        status="Endergebnis",
        c1=(60, 58),
        c2=(38, 39),
    )

    # Statewide municipal 2018 second source with seats + foreign zero-vote local group (L1!)
    ags = int(ars[:5] + ars[9:])
    gw18_xlsx_rows = [
        ["Kommunalwahl 2018"],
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
            "SPD",
            "Partei",
            3,
            "WG Nachbardorf",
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
            name,
            ags,
            name,
            11,
            11,
            "bis 10.000",
            400,
            200,
            40,
            4,
            196,
            100,
            2,
            4,
            96,
            2,
            3,
            0,
            0,
            0,
        ],
    ]
    gw18_xlsx = arch_state / "gw2018.xlsx"
    sha_gw18_xlsx = write_minimal_xlsx(gw18_xlsx, [("Tabelle1", gw18_xlsx_rows)])

    inst = tmp_path / "inst"
    el_dir = inst / "elections"
    el_dir.mkdir(parents=True)
    (inst / "instance.toml").write_text(
        f'state = "NI"\n\n[area]\nars = "{ars}"\nname = "{name}"\nlevel = "municipality"\n',
        encoding="utf-8",
    )
    (el_dir / "places.toml").write_text(
        """
[[place]]
slug = "nord"
name = "Dorf Nord"
[[place.units]]
elections = { from = 2000-01-01 }
numbers = ["1"]
evidence = { de = "Wahlbezirk 1: Dorf Nord.", en = "District 1: Dorf Nord." }

[[place]]
slug = "sued"
name = "Dorf Süd"
[[place.units]]
elections = { from = 2000-01-01 }
numbers = ["2"]
evidence = { de = "Wahlbezirk 2: Dorf Süd.", en = "District 2: Dorf Süd." }
""",
        encoding="utf-8",
    )
    (el_dir / "gaps.toml").write_text("", encoding="utf-8")
    (el_dir / "sources.toml").write_text(
        f"""
[[election]]
slug = "gemeindewahl-2008"
kind = "municipal_council"
date = 2008-05-25
round = 1
title = {{ de = "Gemeindewahl 2008", en = "Municipal council election 2008" }}
[[election.source]]
id = "county-gw-2008"
archive = "county"
format = "html_table"
file = "gw2008.htm"
publisher = "Kreis Muster"
title = "Gemeindewahl 2008"
official_url = "https://example.invalid/gw2008.htm"
sha256 = "{sha_gw08}"
retrieved_on = 2026-12-25
channel = "official"
role = "primary"

[[election]]
slug = "landtagswahl-2012"
kind = "state"
date = 2012-05-06
round = 1
title = {{ de = "Landtagswahl 2012", en = "State election 2012" }}
[[election.source]]
id = "county-ltw-2012"
archive = "county"
format = "pcwahl_js"
file = "ltw2012.js"
publisher = "Kreis Muster"
title = "Landtagswahl 2012"
official_url = "https://example.invalid/ltw2012.js"
sha256 = "{sha_ltw12}"
retrieved_on = 2026-12-25
channel = "official"
role = "primary"

[[election]]
slug = "kreiswahl-2013"
kind = "district_council"
date = 2013-05-26
round = 1
title = {{ de = "Kreistagswahl 2013", en = "County council election 2013" }}
[[election.source]]
id = "county-kw-2013"
archive = "county"
format = "pcwahl_html"
file = "kw2013.html"
publisher = "Kreis Muster"
title = "Kreistagswahl 2013"
official_url = "https://example.invalid/kw2013.html"
sha256 = "{sha_kw13}"
retrieved_on = 2026-12-25
channel = "official"
role = "primary"

[[election]]
slug = "buergermeisterwahl-2016"
kind = "mayor"
date = 2016-05-29
round = 1
title = {{ de = "Bürgermeisterwahl 2016 (1. Wahlgang)", en = "Mayoral election 2016 (first ballot)" }}
[[election.source]]
id = "muni-bm-2016-r1"
archive = "muni"
format = "pcwahl_js"
file = "bm2016_r1.js"
publisher = "Gemeinde Musterhausen"
title = "Bürgermeisterwahl 2016"
official_url = "https://example.invalid/bm2016_r1.js"
sha256 = "{sha_bm16_r1}"
retrieved_on = 2026-12-25
channel = "archived"
role = "primary"

[[election]]
slug = "buergermeisterwahl-2016-stichwahl"
kind = "mayor"
date = 2016-06-19
round = 2
title = {{ de = "Bürgermeisterwahl 2016 (Stichwahl)", en = "Mayoral election 2016 (run-off)" }}
[[election.source]]
id = "muni-bm-2016-r2"
archive = "muni"
format = "pcwahl_js"
file = "bm2016_r2.js"
publisher = "Gemeinde Musterhausen"
title = "Bürgermeisterwahl 2016 Stichwahl"
official_url = "https://example.invalid/bm2016_r2.js"
sha256 = "{sha_bm16_r2}"
retrieved_on = 2026-12-25
channel = "official"
role = "primary"

[[election]]
slug = "gemeindewahl-2018"
kind = "municipal_council"
date = 2018-05-06
round = 1
title = {{ de = "Gemeindewahl 2018", en = "Municipal council election 2018" }}
votes_per_voter = 1
votes_per_voter_source = "Test statute"
[[election.source]]
id = "muni-gw-2018"
archive = "muni"
format = "pdf_table"
file = "gw2018.pdf"
publisher = "Gemeinde Musterhausen"
title = "Gemeindewahl 2018"
official_url = "https://example.invalid/gw2018.pdf"
sha256 = "{sha_gw18_pdf}"
retrieved_on = 2026-12-25
channel = "official"
role = "primary"
[[election.source]]
id = "state-gw-2018"
archive = "state"
format = "municipal_table"
file = "gw2018.xlsx"
publisher = "Landesamt"
title = "Gemeindewahlen 2018"
official_url = "https://example.invalid/gw2018.xlsx"
sha256 = "{sha_gw18_xlsx}"
retrieved_on = 2026-12-25
channel = "official"
role = "second_source"
""",
        encoding="utf-8",
    )

    out_dir = tmp_path / "frozen"
    freeze_instance(
        inst,
        {"county": arch_county, "muni": arch_muni, "state": arch_state},
        out_dir,
        catalogue_dir=empty_catalogue,
    )

    base = out_dir / "v1" / "elections" / ars
    # Validate every frozen JSON against OpenAPI
    for path in sorted(out_dir.rglob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        rel = path.relative_to(out_dir).as_posix()
        if rel == "v1/elections.json":
            wahlen_validator.validate("listElectionAreas", "/v1/elections", payload)
        elif rel == f"v1/elections/{ars}.json":
            wahlen_validator.validate("getElections", f"/v1/elections/{ars}", payload)
        elif path == base / "turnout.json":
            wahlen_validator.validate("getTurnoutHistory", f"/v1/elections/{ars}/turnout", payload)
        elif path == base / "places.json":
            wahlen_validator.validate("listPlaces", f"/v1/elections/{ars}/places", payload)
        elif path.parent == base / "elections":
            wahlen_validator.validate(
                "getElection", f"/v1/elections/{ars}/elections/{path.stem}", payload
            )
        elif path.parent == base / "history":
            wahlen_validator.validate(
                "getHistory", f"/v1/elections/{ars}/history/{path.stem}", payload
            )
        elif path.parent == base / "places":
            wahlen_validator.validate(
                "getPlace", f"/v1/elections/{ars}/places/{path.stem}", payload
            )

    # 1. Municipal 2008: municipality coverage, unknown basis, 11 seats
    gw08 = json.loads((base / "elections/gemeindewahl-2008.json").read_text(encoding="utf-8"))
    assert gw08["election"]["coverage"] == "municipality"
    assert gw08["result"][0]["turnout"]["basis"] == "unknown"
    assert gw08["seats"]["total"] == 11

    # 2. State 2012: PC-Wahl JS derived valid=236, shares computed, basis=unknown
    ltw12 = json.loads((base / "elections/landtagswahl-2012.json").read_text(encoding="utf-8"))
    lead12 = next(c for c in ltw12["result"] if c["leads"])
    assert (
        lead12["turnout"]["entitled"],
        lead12["turnout"]["voters"],
        lead12["turnout"]["valid"],
    ) == (400, 240, 236)
    assert lead12["turnout"]["basis"] == "unknown"
    assert all(o["share_percent"] is not None for o in lead12["options"])

    # 3. County 2013: municipality_part units summed to municipality total
    kw13 = json.loads((base / "elections/kreiswahl-2013.json").read_text(encoding="utf-8"))
    assert kw13["election"]["coverage"] == "municipality"
    assert (
        kw13["result"][0]["turnout"]["entitled"],
        kw13["result"][0]["turnout"]["voters"],
        kw13["result"][0]["turnout"]["valid"],
    ) == (780, 400, 390)
    assert kw13["seats"] is None

    # 4. Municipal 2018: PDF primary + statewide second_source with seats & L4 partial bilingual reason
    gw18 = json.loads((base / "elections/gemeindewahl-2018.json").read_text(encoding="utf-8"))
    assert gw18["election"]["coverage"] == "districts"
    assert gw18["result"][0]["turnout"]["basis"] == "all"
    assert gw18["seats"]["total"] == 11
    assert gw18["seats"]["regular"] == 11
    sec = next(c for c in gw18["checks"] if c["name"] == "second_source")
    assert sec["passed"] is True
    assert sec["status"] == "partial"
    assert "Wahlbezirke nicht verglichen" in sec["reason"]["de"]
    assert "polling districts not compared" in sec["reason"]["en"]

    # 5. Mayor 2016 round 1 + round 2: candidates named as printed, party_key=None
    bm1 = json.loads((base / "elections/buergermeisterwahl-2016.json").read_text(encoding="utf-8"))
    bm2 = json.loads(
        (base / "elections/buergermeisterwahl-2016-stichwahl.json").read_text(encoding="utf-8")
    )
    assert bm1["election"]["round"] == 1
    assert bm1["election"]["result_status"] == "preliminary"
    assert bm2["election"]["round"] == 2
    assert bm2["election"]["result_status"] == "final"
    assert {o["printed_name"] for o in bm1["result"][0]["options"]} == {
        "Weber, Anna",
        "Klein, Jonas",
    }
    assert all(o["party_key"] is None for o in bm1["result"][0]["options"])
    assert all(o["share_percent"] is not None for o in bm1["result"][0]["options"])
