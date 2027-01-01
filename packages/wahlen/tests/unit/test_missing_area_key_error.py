"""Tests for named missing-key refusal during election load, freeze and checks."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from election_files.federal import read_federal_zip
from malenter.load import LoadError
from wahlen.checks import run_election_checks
from wahlen.cli import main as wahlen_cli_main
from wahlen.freeze import freeze_instance
from wahlen.load import load_election_file
from wahlen.math_rules import UnknownNoteCodeError
from wahlen.model import AreaKeyNotFoundError, NoteRow
from wahlen.parties import load_party_registry
from wahlen.places import PlacesConfig

pytestmark = pytest.mark.unit

CURRENT_ARS = "990790016016"
FORMER_ARS = "990710012012"

_BTW13_CSV = (
    "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;"
    "Kennziffer Urnenwahlbezirke nach § 68 BWO;Kennziffer Briefwahlzugehörigkeit;"
    "Gemeindename;Wahlbezirk;Bezirksart;Wahlberechtigte (A);"
    "Wahlberechtigte ohne Sperrvermerk (A1);Wahlberechtigte mit Sperrvermerk (A2);"
    "Wahlberechtigte nach § 25 Abs. 2 BWO (A3);Wählende (B);Wählende mit Wahlschein (B1);"
    "Ungültige - Erststimmen;Gültige - Erststimmen;CDU - Erststimmen;SPD - Erststimmen;"
    "Ungültige - Zweitstimmen;Gültige - Zweitstimmen;CDU - Zweitstimmen;SPD - Zweitstimmen;"
    "Ungekürzte Wahlbezirksbezeichnung\n"
    "901;99;0;71;0012;012;0000;00;Wiesenbach;000001;0;400;340;60;0;300;0;4;296;160;136;"
    "2;298;155;143;000001\n"
)


def _setup_missing_key_fixture(tmp_path: Path, helpers: Any) -> tuple[Path, Path, Path]:
    archive_dir = tmp_path / "archive"
    zip_path = archive_dir / "btw13.zip"
    sha = helpers.write_federal_zip(
        zip_path,
        csv_member="btw13_wbz_ergebnisse.csv",
        csv_text=_BTW13_CSV,
    )

    inst = tmp_path / "inst"
    (inst / "elections").mkdir(parents=True)
    (inst / "sources").mkdir(parents=True)
    (inst / "instance.toml").write_text(
        f'[area]\nars = "{CURRENT_ARS}"\nname = "Wiesenbach"\nlevel = "municipality"\n',
        encoding="utf-8",
    )
    (inst / "sources" / "wahlen_bund.toml").write_text(
        'id = "wahlen_bund"\ndataset = "wahlen"\ntitle = "Bund"\n'
        'publisher = "Bundeswahlleiterin"\naddress = "https://example.invalid/bund"\n'
        'licence = "DL-DE-BY-2.0"\n\n[load]\norder = 10\n',
        encoding="utf-8",
    )
    (inst / "elections" / "places.toml").write_text(
        '[[place]]\nslug = "wiesenbach"\nname = "Wiesenbach"\n'
        '[[place.units]]\nelections = { from = 2010-01-01 }\nnumbers = ["000001"]\n'
        'evidence = { de = "Wahlbezirksverzeichnis.", en = "District register." }\n',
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
id = "bund-btw-2013"
format = "federal_zip"
file = "btw13.zip"
publisher = "Bundeswahlleiterin"
title = "Bundestagswahl 2013"
official_url = "https://example.invalid/btw13.zip"
sha256 = "{sha}"
retrieved_on = 2026-12-25
licence = "DL-DE-BY-2.0"
channel = "official"
role = "primary"
""".strip()
        + "\n",
        encoding="utf-8",
    )
    return inst, archive_dir, zip_path


def test_missing_municipality_key_stops_load_and_freeze_with_named_error(
    tmp_path: Path,
    helpers: Any,
    fake_wahlen_conn_factory: Any,
    sandbox_worker_without_bwrap: None,
    empty_catalogue: Path,
) -> None:
    """A missing key stops load and freeze naming key, file, election, date and former_keys."""
    _ = sandbox_worker_without_bwrap
    inst, archive_dir, zip_path = _setup_missing_key_fixture(tmp_path, helpers)

    conn = fake_wahlen_conn_factory()
    with pytest.raises(LoadError) as load_exc:
        load_election_file(
            conn,
            instance_dir=inst,
            source_id="wahlen_bund",
            file_path=zip_path,
            fetched_at="2026-12-25",
            catalogue_dir=empty_catalogue,
        )
    load_msg = str(load_exc.value)
    assert CURRENT_ARS in load_msg
    assert "btw13.zip" in load_msg
    assert "bundestagswahl-2013" in load_msg
    assert "2013-09-22" in load_msg
    assert "[[area.former_keys]]" in load_msg

    with pytest.raises(LoadError) as freeze_exc:
        freeze_instance(inst, archive_dir, tmp_path / "frozen", catalogue_dir=empty_catalogue)
    freeze_msg = str(freeze_exc.value)
    assert CURRENT_ARS in freeze_msg
    assert "btw13.zip" in freeze_msg
    assert "bundestagswahl-2013" in freeze_msg
    assert "2013-09-22" in freeze_msg
    assert "[[area.former_keys]]" in freeze_msg


def test_direct_checks_name_key_not_found_without_swallowing_other_unknown_codes(
    helpers: Any,
) -> None:
    """Direct checks raise LoadError for key_not_found and keep UnknownNoteCodeError for others."""
    missing = helpers.make_election(
        "bundestagswahl-2013",
        election_date=date(2013, 9, 22),
        notes=(
            NoteRow(
                code="key_not_found",
                message=f"Official key '{CURRENT_ARS}' matched no rows in btw13.zip",
            ),
        ),
    )
    with pytest.raises(LoadError) as exc_info:
        run_election_checks(
            missing,
            places_config=PlacesConfig(places=(), unresolved=()),
            party_registry=load_party_registry(),
        )
    msg = str(exc_info.value)
    assert CURRENT_ARS in msg
    assert "btw13.zip" in msg
    assert "bundestagswahl-2013" in msg
    assert "2013-09-22" in msg
    assert "[[area.former_keys]]" in msg

    other_unknown = helpers.make_election(
        "bundestagswahl-2013",
        election_date=date(2013, 9, 22),
        notes=(NoteRow(code="mystery_note_code", message="Something unexpected"),),
    )
    with pytest.raises(UnknownNoteCodeError, match="mystery_note_code"):
        run_election_checks(
            other_unknown,
            places_config=PlacesConfig(places=(), unresolved=()),
            party_registry=load_party_registry(),
        )


def test_reader_note_and_read_cli_keep_key_not_found_behaviour(
    tmp_path: Path,
    helpers: Any,
    capsys: pytest.CaptureFixture[str],
    sandbox_worker_without_bwrap: None,
) -> None:
    """The election_files reader note and ``wahlen read`` CLI keep emitting key_not_found."""
    _ = sandbox_worker_without_bwrap
    _, _, zip_path = _setup_missing_key_fixture(tmp_path, helpers)

    reading = read_federal_zip(zip_path, key=CURRENT_ARS)
    assert any(n.code == "key_not_found" and CURRENT_ARS in n.message for n in reading.notes)

    rc = wahlen_cli_main(["read", str(zip_path), "--key", CURRENT_ARS])
    captured = capsys.readouterr()
    assert rc == 1
    payload = json.loads(captured.out)
    assert any(n["code"] == "key_not_found" for n in payload["notes"])
    assert CURRENT_ARS in captured.err


def test_missing_key_error_keeps_what_a_reader_selecting_by_name_tried() -> None:
    error = AreaKeyNotFoundError(
        election="landtagswahl-2012",
        election_date=date(2012, 5, 6),
        key=CURRENT_ARS,
        filename="ltw12.js",
        reader_message="Area 'Musterhausen, Stadt' matched no units",
    )
    assert "Area 'Musterhausen, Stadt' matched no units" in str(error)
    assert "area_name" in str(error)
    assert "[[area.former_keys]]" in str(error)
