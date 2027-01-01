"""Integration test proving an invented CSV format loads and freezes via the registry alone."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from election_files import FormatSpec, registered_format
from wahlen.db_read import freeze_from_db
from wahlen.freeze import freeze_instance
from wahlen.load import load_election_file

pytestmark = [pytest.mark.integration, pytest.mark.timeout(60)]

_INVENTED_READER_SOURCE = '''
"""Test-only invented CSV publisher reader."""

from __future__ import annotations

import csv
import hashlib
from datetime import date
from pathlib import Path

from election_files import (
    AreaRef,
    Contest,
    DocumentMeta,
    ElectionFileError,
    ElectionMeta,
    Option,
    OptionVote,
    Reading,
    Turnout,
    Unit,
    UnitContestResult,
)


def read_invented_portal_csv(
    path: Path,
    *,
    key: str | None = None,
    publisher_url: str | None = None,
) -> Reading:
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    rows = list(csv.DictReader(raw.decode("utf-8").splitlines(), delimiter=";"))
    required = {"ars", "district", "entitled", "voters", "invalid", "valid", "CDU", "SPD"}
    if not rows or not required.issubset(set(rows[0])):
        raise ElectionFileError(
            f"File {path.name!r} does not fit format 'invented_portal_csv'"
        )
    options = (
        Option(1, "list", "CDU", "CDU", "CDU"),
        Option(2, "list", "SPD", "SPD", "SPD"),
    )
    contest = Contest(kind="single", position=1, options=options)
    units: list[Unit] = []
    for idx, row in enumerate(rows, start=2):
        ars = row["ars"].strip()
        if key is not None and ars != key:
            continue
        units.append(
            Unit(
                area_key=ars,
                number=row["district"].strip(),
                printed_name=f"Bezirk {row['district'].strip()}",
                kind="ballot_box",
                postal_mode="included",
                source_ref=f"{path.name}:line {idx}",
                areas=(AreaRef("municipality", ars, "Musterhausen"),),
                contests=(
                    UnitContestResult(
                        contest_kind="single",
                        contest_position=1,
                        turnout=Turnout(
                            entitled=int(row["entitled"]),
                            voters=int(row["voters"]),
                            invalid=int(row["invalid"]),
                            valid=int(row["valid"]),
                        ),
                        votes=(
                            OptionVote(1, votes=int(row["CDU"])),
                            OptionVote(2, votes=int(row["SPD"])),
                        ),
                    ),
                ),
            )
        )
    return Reading(
        document=DocumentMeta(sha256=digest, filename=path.name, publisher_url=publisher_url),
        election=ElectionMeta(kind="municipal_council", election_date=date(2026, 5, 10), year=2026, round=1),
        result_status="final",
        contests=(contest,),
        units=tuple(units),
    )
'''


def test_invented_csv_format_loads_and_freezes_without_changing_other_modules(
    tmp_path: Path,
    helpers: Any,
    empty_catalogue: Path,
    fake_wahlen_conn_factory: Any,
    sandbox_worker_without_bwrap: None,
) -> None:
    """Registering a new CSV format inside a test lets load and freeze run end to end."""
    _ = sandbox_worker_without_bwrap

    reader_dir = tmp_path / "custom_readers"
    reader_dir.mkdir()
    (reader_dir / "invented_portal_reader.py").write_text(
        _INVENTED_READER_SOURCE,
        encoding="utf-8",
    )

    archive_dir = tmp_path / "archive"
    archive_dir.mkdir()
    csv_path = archive_dir / "council_2026.csv"
    csv_path.write_text(
        "ars;district;entitled;voters;invalid;valid;CDU;SPD\n"
        f"{helpers.invented_ars};001;400;250;5;245;140;105\n"
        f"{helpers.invented_ars};002;350;200;4;196;96;100\n",
        encoding="utf-8",
    )
    csv_sha = hashlib.sha256(csv_path.read_bytes()).hexdigest()

    inst = tmp_path / "musterhausen"
    (inst / "elections").mkdir(parents=True)
    (inst / "sources").mkdir(parents=True)
    (inst / "instance.toml").write_text(
        f'[area]\nars = "{helpers.invented_ars}"\nname = "Musterhausen"\nlevel = "municipality"\n',
        encoding="utf-8",
    )
    (inst / "sources" / "wahlen_invented.toml").write_text(
        'id = "wahlen_invented"\n'
        'dataset = "wahlen"\n'
        'title = "Invented Portal"\n'
        'publisher = "Invented Office"\n'
        'address = "https://example.invalid/invented"\n'
        'licence = "CC-BY-4.0"\n',
        encoding="utf-8",
    )
    (inst / "elections" / "places.toml").write_text(
        "[[place]]\n"
        'slug = "zentrum"\n'
        'name = "Zentrum"\n'
        "[[place.units]]\n"
        "elections = { from = 2020-01-01 }\n"
        'numbers = ["1", "2"]\n'
        'evidence = { de = "Wahlbezirke 1 und 2.", en = "Districts 1 and 2." }\n',
        encoding="utf-8",
    )
    (inst / "elections" / "sources.toml").write_text(
        f"""
[[election]]
slug = "gemeindewahl-2026"
kind = "municipal_council"
date = 2026-05-10
round = 1
title = {{ de = "Gemeindewahl 2026", en = "Municipal council election 2026" }}

[[election.source]]
id = "inv-gw-2026"
format = "invented_portal_csv"
file = "council_2026.csv"
publisher = "Invented Office"
title = "Municipal council 2026"
official_url = "https://example.invalid/council_2026.csv"
sha256 = "{csv_sha}"
retrieved_on = 2026-12-25
channel = "official"
role = "primary"
""",
        encoding="utf-8",
    )

    invented_spec = FormatSpec(
        name="invented_portal_csv",
        file_kinds=("csv",),
        reader="invented_portal_reader:read_invented_portal_csv",
        options=frozenset({"key", "publisher_url"}),
        extra_ro_binds=(reader_dir,),
    )

    with registered_format(invented_spec):
        # 1. Freeze directly from files through the sandbox.
        out_files = tmp_path / "frozen_files"
        written_files = freeze_instance(
            inst,
            archive_dir,
            out_files,
            release_label="2026-12-25.1",
            released_at="2026-12-25T00:00:00Z",
            catalogue_dir=empty_catalogue,
        )
        assert written_files

        # 2. Load into the database (fake connection) and freeze from DB.
        conn = fake_wahlen_conn_factory()
        res = load_election_file(
            conn,
            instance_dir=inst,
            source_id="wahlen_invented",
            file_path=csv_path,
            fetched_at="2026-12-25",
            catalogue_dir=empty_catalogue,
        )
        assert res.action == "inserted"
        assert res.election_slug == "gemeindewahl-2026"

        out_db = tmp_path / "frozen_db"
        written_db = freeze_from_db(
            conn,
            inst,
            out_db,
            release_label="2026-12-25.1",
            released_at="2026-12-25T00:00:00Z",
            catalogue_dir=empty_catalogue,
        )
        assert [p.relative_to(out_files) for p in written_files] == [
            p.relative_to(out_db) for p in written_db
        ]
        for fp, dp in zip(written_files, written_db, strict=True):
            assert fp.read_bytes() == dp.read_bytes()

        detail = json.loads(
            (
                out_files / f"v1/elections/{helpers.invented_ars}/elections/gemeindewahl-2026.json"
            ).read_text(encoding="utf-8")
        )
        by_party = {opt["party_key"]: opt["votes"] for opt in detail["result"][0]["options"]}
        assert by_party == {"cdu": 236, "spd": 205}
