"""Real-PostgreSQL system test for shared reference-area loading, freeze parity and release.

Skipped automatically when ``MALENTER_TEST_DATABASE_URL`` is unset (the same
convention as ``test_load_db.py`` and ``test_release_db.py``).
"""

from __future__ import annotations

import csv
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg
import pytest

from malenter import db
from malenter.instance import load_instance
from malenter.register import register_datasets
from wahlen.db_read import freeze_from_db
from wahlen.freeze import freeze_instance
from wahlen.load import load_election_file
from wahlen.release import release

pytestmark = pytest.mark.system


@pytest.mark.timeout(60)
def test_postgres_two_municipalities_share_reference_totals_and_release(
    database_url: str,
    tmp_path: Path,
    helpers: Any,
    empty_catalogue: Path,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """Two municipalities share one ``wahlen.reference_load`` row in Postgres and release cleanly."""
    del sandbox_worker_if_no_bwrap
    db.upgrade(database_url, "head")
    csv_text = "\n".join(
        [
            "Bundestagswahl 2025",
            "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;Wahlbezirk;Bezirksart;"
            "Wahlberechtigte (A);Wahlberechtigte ohne Sperrvermerk (A1);"
            "Wahlberechtigte mit Sperrvermerk (A2);Wahlberechtigte nach § 25 Abs. 2 BWO (A3);"
            "Wählende (B);Wählende mit Wahlschein (B1);"
            "Ungültige - Erststimmen;Gültige - Erststimmen;CDU - Erststimmen;CSU - Erststimmen;SPD - Erststimmen;"
            "Ungültige - Zweitstimmen;Gültige - Zweitstimmen;CDU - Zweitstimmen;CSU - Zweitstimmen;SPD - Zweitstimmen",
            "1;01;0;55;0028;028;001;0;200;160;40;0;120;2;0;120;70;0;50;0;120;72;0;48",
            "1;01;0;55;0028;028;901;5;0;0;0;0;60;60;0;60;30;0;30;0;60;28;0;32",
            "2;09;1;62;0000;000;001;0;300;240;60;0;180;3;0;180;0;110;70;0;180;0;108;72",
            "2;09;1;62;0000;000;901;5;0;0;0;0;40;40;0;40;0;25;15;0;40;0;22;18",
        ]
    )
    arch = tmp_path / "archive"
    zp = arch / "btw25.zip"
    sha = helpers.write_federal_zip(zp, csv_member="btw25_wbz_ergebnisse.csv", csv_text=csv_text)

    def _make_inst(name: str, ars: str, source_id: str) -> Path:
        inst = tmp_path / name
        (inst / "elections").mkdir(parents=True)
        (inst / "sources").mkdir(parents=True)
        (inst / "instance.toml").write_text(
            f'[area]\nars = "{ars}"\nname = "{name}"\nlevel = "municipality"\n'
            '[datasets.wahlen]\ntitle = "Wahlen"\ndescription = "Invented."\n'
            'licence = "CC-BY-4.0"\ncadence = "yearly"\n',
            encoding="utf-8",
        )
        (inst / "sources" / "wahlen_bwl.toml").write_text(
            'id = "wahlen_bwl"\ndataset = "wahlen"\ntitle = "Bundeswahlleiterin"\n'
            'publisher = "Die Bundeswahlleiterin"\naddress = "https://example.invalid/bwl"\n'
            'licence = "DL-DE-BY-2.0"\n[load]\norder = 10\n',
            encoding="utf-8",
        )
        (inst / "elections" / "places.toml").write_text(
            '[[place]]\nslug = "mitte"\nname = "Mitte"\n'
            '[[place.units]]\nelections = { from = 2020-01-01 }\nnumbers = ["001"]\n'
            'evidence = { de = "Bezirk 001.", en = "District 001." }\n',
            encoding="utf-8",
        )
        (inst / "elections" / "checks.toml").write_text(
            '[[accepted]]\nelection = "bundestagswahl-2025"\ncheck = "reference_official_total"\n'
            'reason = { de = "Synthetisches Zweigemeinden-Archiv.", en = "Synthetic two-municipality archive." }\n',
            encoding="utf-8",
        )
        (inst / "elections" / "sources.toml").write_text(
            '[[election]]\nslug = "bundestagswahl-2025"\nkind = "federal"\n'
            "date = 2025-02-23\nround = 1\n"
            'title = { de = "Bundestagswahl 2025", en = "Federal election 2025" }\n\n'
            f'[[election.source]]\nid = "{source_id}"\nformat = "federal_zip"\n'
            f'file = "btw25.zip"\npublisher = "Die Bundeswahlleiterin"\n'
            f'title = "BTW 2025"\nofficial_url = "https://example.invalid/btw25.zip"\n'
            f'sha256 = "{sha}"\nretrieved_on = 2026-12-28\nlicence = "DL-DE-BY-2.0"\n'
            'channel = "official"\nrole = "primary"\n',
            encoding="utf-8",
        )
        return inst

    inst1 = _make_inst("nordheim", "010550028028", "nord-btw-2025")
    inst2 = _make_inst("suedheim", "091620000000", "sued-btw-2025")

    with psycopg.connect(database_url) as conn:
        register_datasets(conn, load_instance(inst1))
        for inst in (inst1, inst2):
            load_election_file(
                conn,
                instance_dir=inst,
                source_id="wahlen_bwl",
                file_path=zp,
                fetched_at="2026-12-28",
                catalogue_dir=empty_catalogue,
            )
        with conn.cursor() as cur:
            row = cur.execute(
                "SELECT COUNT(*) FROM wahlen.reference_load WHERE is_current"
            ).fetchone()
            assert row is not None and int(row[0]) == 1

        out_f = tmp_path / "out_files"
        out_d = tmp_path / "out_db"
        fp = freeze_instance(
            inst1,
            arch,
            out_f,
            release_label="2026-12-28.1",
            released_at="2026-12-28T00:00:00Z",
            catalogue_dir=empty_catalogue,
        )
        dp = freeze_from_db(
            conn,
            inst1,
            out_d,
            release_label="2026-12-28.1",
            released_at="2026-12-28T00:00:00Z",
            catalogue_dir=empty_catalogue,
        )
        assert [p.relative_to(out_f) for p in fp] == [p.relative_to(out_d) for p in dp]
        for f_file, d_file in zip(fp, dp, strict=True):
            assert f_file.read_bytes() == d_file.read_bytes()

        conn.commit()
        res = release(
            conn,
            load_instance(inst1),
            released_by="test",
            out_dir=tmp_path / "rel",
            released_at=datetime(2026, 12, 28, 12, 0, 0, tzinfo=UTC),
            catalogue_dir=empty_catalogue,
        )
        assert res.out_dir is not None
        rf_rows = list(csv.DictReader((res.out_dir / "references.csv").open(encoding="utf-8")))
        assert any(r["alliance_key"] == "cdu-csu" and r["votes"] == "230" for r in rf_rows)
