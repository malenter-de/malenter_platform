"""Integration test (Req. 6): a second municipality in an invented state for free.

Builds an invented municipality with ONLY ``instance.toml``, ``places.toml``,
one local election file (and its local publisher), plus a small invented
catalogue (country + invented state ``99``) passed in — NOT the shipped one.
Verifies end-to-end loading, freezing, DB-freeze parity, pipeline derivation
without ``[[load.documents]]``, and full release.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from malenter.datasets import discover_datasets
from malenter.freeze import format_iso_utc
from malenter.instance import load_instance
from wahlen.db_read import freeze_from_db
from wahlen.freeze import freeze_instance
from wahlen.instance import load_elections_instance
from wahlen.load import load_election_file
from wahlen.pipeline_sources import collect_wahlen_pipeline_sources
from wahlen.release import release

from ._xlsx_writer import write_minimal_xlsx

pytestmark = [pytest.mark.integration, pytest.mark.timeout(60)]

_ARS = "990120003003"
_STATE = "99"


def _load_fake_release_conn() -> type[Any]:
    path = Path(__file__).resolve().parents[1] / "fake_wahlen_release_db.py"
    spec = importlib.util.spec_from_file_location("_second_muni_fake_db", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod.FakeWahlenReleaseConn


def _make_state_workbook(path: Path, *, title: str, cdu: int, spd: int) -> str:
    valid = cdu + spd
    voters = valid + 2
    rows = [
        [title],
        [
            "Statistische Kennziffer",
            "Gemeindename",
            "Wahlberechtigte ohne Sperrvermerk",
            "Wahlberechtigte mit Sperrvermerk",
            "Wahlberechtigte insgesamt",
            "Briefwähler",
            "Wähler insgesamt",
            "Ungültige Stimmen",
            "Gültige Stimmen",
            "CDU",
            "SPD",
        ],
        ["", "", "A1", "A2", "A", "B2b", "B", "C", "D", "D1", "D2"],
        ["12003001", "Neuhausen Mitte", 320, 80, 400, 40, voters, 2, valid, cdu, spd],
    ]
    return write_minimal_xlsx(path, [("Daten", rows)])


def test_second_municipality_in_invented_state_loads_freezes_and_releases_from_invented_catalogue(
    tmp_path: Path,
    helpers: Any,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """Req. 6: instance with only instance.toml, places.toml and one own file loads, freezes and releases."""
    _ = sandbox_worker_if_no_bwrap

    # 1. Real archive files: 1 country federal ZIP, 1 state-99 workbook, 1 local council workbook.
    arch_bund = tmp_path / "archives" / "bund"
    arch_land99 = tmp_path / "archives" / "land99"
    arch_local = tmp_path / "archives" / "neuhausen"
    arch_bund.mkdir(parents=True)
    arch_land99.mkdir(parents=True)
    arch_local.mkdir(parents=True)

    btw_csv = (
        "Bundestagswahl 2025\n"
        "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;Wahlbezirk;Bezirksart;"
        "Wahlberechtigte (A);Wahlberechtigte ohne Sperrvermerk (A1);"
        "Wahlberechtigte mit Sperrvermerk (A2);Wahlberechtigte nach § 25 Abs. 2 BWO (A3);"
        "Wählende (B);Wählende mit Wahlschein (B1);"
        "Ungültige - Erststimmen;Gültige - Erststimmen;CDU - Erststimmen;SPD - Erststimmen;"
        "Ungültige - Zweitstimmen;Gültige - Zweitstimmen;CDU - Zweitstimmen;SPD - Zweitstimmen\n"
        "1;99;0;12;0003;003;001;0;400;320;80;0;220;5;2;218;130;88;1;219;125;94\n"
        "1;99;0;12;0003;003;901;5;0;0;0;0;60;60;0;60;35;25;0;60;32;28\n"
    )
    sha_btw = helpers.write_federal_zip(
        arch_bund / "btw25_wbz.zip", csv_member="btw25_wbz_ergebnisse.csv", csv_text=btw_csv
    )
    sha_ltw = _make_state_workbook(
        arch_land99 / "ltw24_st99.xlsx",
        title="Endgültige Ergebnisse der Landtagswahl in Testland 2024",
        cdu=140,
        spd=110,
    )
    sha_gw = _make_state_workbook(
        arch_local / "gw23_neuhausen.xlsx",
        title="Endgültige Ergebnisse der Gemeindewahl in Neuhausen 2023",
        cdu=135,
        spd=105,
    )

    # 2. Small invented catalogue (country + invented state "99"), zero [[load.documents]].
    cat = tmp_path / "invented_catalogue"
    (cat / "country" / "publishers").mkdir(parents=True)
    (cat / "states" / _STATE / "publishers").mkdir(parents=True)

    (cat / "country" / "publishers" / "wahlen_bund_inv.toml").write_text(
        'id = "wahlen_bund_inv"\ndataset = "wahlen"\ntitle = "Bundesamt (Invented)"\n'
        'publisher = "Die Bundeswahlleiterin"\naddress = "https://example.invalid/bund"\n'
        'licence = "DL-DE-BY-2.0"\n[load]\narchive = "bund"\norder = 80\n',
        encoding="utf-8",
    )
    (cat / "country" / "elections_federal.toml").write_text(
        '[[election]]\nslug = "bundestagswahl-2025"\nkind = "federal"\n'
        "date = 2025-02-23\nround = 1\n"
        'title = { de = "Bundestagswahl 2025", en = "Federal election 2025" }\n'
        '[[election.source]]\nid = "inv-btw-2025"\narchive = "bund"\nformat = "federal_zip"\n'
        'file = "btw25_wbz.zip"\npublisher = "Die Bundeswahlleiterin"\n'
        'title = "Bundestagswahl 2025"\nofficial_url = "https://example.invalid/btw25.zip"\n'
        f'sha256 = "{sha_btw}"\nretrieved_on = 2026-12-25\nlicence = "DL-DE-BY-2.0"\n'
        'channel = "official"\nrole = "primary"\n',
        encoding="utf-8",
    )
    (cat / "country" / "checks.toml").write_text(
        '[[accepted]]\nelection = "bundestagswahl-2025"\ncheck = "reference_official_total"\n'
        'reason = { de = "Synthetisches Testarchiv.", en = "Synthetic test archive." }\n',
        encoding="utf-8",
    )

    (cat / "states" / _STATE / "publishers" / "wahlen_land99.toml").write_text(
        'id = "wahlen_land99"\ndataset = "wahlen"\ntitle = "Landesamt 99"\n'
        'publisher = "Statistisches Amt 99"\naddress = "https://example.invalid/land99"\n'
        'licence = "DL-DE-BY-2.0"\n[load]\narchive = "land99"\norder = 90\n',
        encoding="utf-8",
    )
    (cat / "states" / _STATE / "elections_state.toml").write_text(
        '[[election]]\nslug = "landtagswahl-2024"\nkind = "state"\n'
        "date = 2024-06-09\nround = 1\n"
        'title = { de = "Landtagswahl 2024", en = "State election 2024" }\n'
        '[[election.source]]\nid = "inv-ltw-2024"\narchive = "land99"\n'
        'format = "state_workbook"\nfile = "ltw24_st99.xlsx"\nstate_prefix = "990"\n'
        'publisher = "Statistisches Amt 99"\ntitle = "Landtagswahl 2024"\n'
        'official_url = "https://example.invalid/ltw24.xlsx"\n'
        f'sha256 = "{sha_ltw}"\nretrieved_on = 2026-12-25\nlicence = "DL-DE-BY-2.0"\n'
        'channel = "official"\nrole = "primary"\n',
        encoding="utf-8",
    )

    # 3. Minimal municipality instance: instance.toml, places.toml, and ONLY its own local file.
    inst = tmp_path / "neuhausen"
    (inst / "elections").mkdir(parents=True)
    (inst / "sources").mkdir(parents=True)
    (inst / "instance.toml").write_text(
        f'[area]\nars = "{_ARS}"\nname = "Neuhausen"\nlevel = "municipality"\n\n'
        '[datasets.wahlen]\ntitle = "Wahlen in Neuhausen"\n'
        'description = "Amtliche Wahlergebnisse."\nlicence = "CC-BY-4.0"\ncadence = "yearly"\n',
        encoding="utf-8",
    )
    (inst / "sources" / "wahlen_neuhausen.toml").write_text(
        'id = "wahlen_neuhausen"\ndataset = "wahlen"\ntitle = "Gemeinde Neuhausen"\n'
        'publisher = "Gemeinde Neuhausen"\naddress = "https://example.invalid/neuhausen"\n'
        'licence = "CC-BY-4.0"\n[load]\narchive = "neuhausen"\norder = 100\n',
        encoding="utf-8",
    )
    (inst / "elections" / "places.toml").write_text(
        '[[place]]\nslug = "mitte"\nname = "Mitte"\n'
        '[[place.units]]\nelections = { from = 2020-01-01 }\nnumbers = ["001"]\n'
        'evidence = { de = "Bezirk 001.", en = "District 001." }\n',
        encoding="utf-8",
    )
    (inst / "elections" / "sources.toml").write_text(
        '[[election]]\nslug = "gemeindewahl-2023"\nkind = "municipal_council"\n'
        "date = 2023-05-14\nround = 1\n"
        'title = { de = "Gemeindewahl 2023", en = "Municipal council election 2023" }\n'
        '[[election.source]]\nid = "neuhausen-gw-2023"\narchive = "neuhausen"\n'
        'format = "state_workbook"\nfile = "gw23_neuhausen.xlsx"\nstate_prefix = "990"\n'
        'publisher = "Gemeinde Neuhausen"\ntitle = "Gemeindewahl 2023"\n'
        'official_url = "https://example.invalid/gw23.xlsx"\n'
        f'sha256 = "{sha_gw}"\nretrieved_on = 2026-12-25\nlicence = "CC-BY-4.0"\n'
        'channel = "official"\nrole = "primary"\n',
        encoding="utf-8",
    )

    archives = {"bund": arch_bund, "land99": arch_land99, "neuhausen": arch_local}

    # Inherits country + state 99 elections and accepted checks automatically.
    cfg = load_elections_instance(inst, catalogue_dir=cat)
    assert [e.slug for e in cfg.elections] == [
        "gemeindewahl-2023",
        "landtagswahl-2024",
        "bundestagswahl-2025",
    ]
    assert len(cfg.accepted_checks) == 1

    # Pipeline provider derives all 3 publishers and documents without [[load.documents]].
    wahlen_entry = discover_datasets().require("wahlen")
    pipe_sources = collect_wahlen_pipeline_sources(inst, archives, wahlen_entry, catalogue_dir=cat)
    assert [
        (s.source_id, s.order, [d.archive_path for d in s.documents]) for s in pipe_sources
    ] == [
        ("wahlen_bund_inv", 80, ["btw25_wbz.zip"]),
        ("wahlen_land99", 90, ["ltw24_st99.xlsx"]),
        ("wahlen_neuhausen", 100, ["gw23_neuhausen.xlsx"]),
    ]

    # Load all 3 files into DB (first insert, second unchanged).
    conn = _load_fake_release_conn()()
    conn.register_dataset("wahlen", "CC-BY-4.0")
    for expected_action in ("inserted", "unchanged"):
        for src in pipe_sources:
            for doc in src.documents:
                assert doc.fetched_at is not None
                res = load_election_file(
                    conn,
                    instance_dir=inst,
                    source_id=src.source_id,
                    file_path=archives[src.archive_key] / doc.archive_path,
                    fetched_at=doc.fetched_at,
                    catalogue_dir=cat,
                )
                assert res.action == expected_action

    # Freeze from files, freeze from DB, and release -> all three API trees byte-identical.
    rel = release(
        conn,
        load_instance(inst),
        released_by="test",
        out_dir=tmp_path / "releases",
        released_at=datetime(2026, 12, 29, 12, 0, tzinfo=UTC),
        catalogue_dir=cat,
    )
    assert rel.out_dir is not None
    stamp = {
        "release_label": rel.label,
        "released_at": format_iso_utc(rel.released_at),
        "catalogue_dir": cat,
    }
    out_files = tmp_path / "frozen_files"
    out_db = tmp_path / "frozen_db"
    f_paths = freeze_instance(inst, archives, out_files, **stamp)
    d_paths = freeze_from_db(conn, inst, out_db, **stamp)

    rel_api_dir = rel.out_dir / "api"
    rel_api_files = sorted(p.relative_to(rel_api_dir) for p in rel_api_dir.rglob("*.json"))
    assert rel_api_files == sorted(p.relative_to(out_files) for p in f_paths)
    assert rel_api_files == sorted(p.relative_to(out_db) for p in d_paths)
    for rel_p in rel_api_files:
        expected_bytes = (out_files / rel_p).read_bytes()
        assert (out_db / rel_p).read_bytes() == expected_bytes, str(rel_p)
        assert (rel_api_dir / rel_p).read_bytes() == expected_bytes, str(rel_p)

    # Overview lists all 3 elections and LICENSE.txt credits all 3 publishers.
    overview = json.loads((rel_api_dir / "v1" / "elections" / f"{_ARS}.json").read_text("utf-8"))
    assert [e["slug"] for e in overview["elections"]] == [
        "bundestagswahl-2025",
        "landtagswahl-2024",
        "gemeindewahl-2023",
    ]
    lic = (rel.out_dir / "LICENSE.txt").read_text(encoding="utf-8")
    for pub_name in ("Die Bundeswahlleiterin", "Statistisches Amt 99", "Gemeinde Neuhausen"):
        assert pub_name in lic
