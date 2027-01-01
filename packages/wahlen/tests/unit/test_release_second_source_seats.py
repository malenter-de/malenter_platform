"""Unit tests for second-source seat rows in ``wahlen.release``."""

from __future__ import annotations

import csv
import importlib.util
import json
import logging
import sys
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from malenter.instance import load_instance
from malenter.release import ReleaseError
from wahlen._release_rows import build_council_backfilled_seat_rows
from wahlen.instance import load_elections_instance
from wahlen.load import load_election_input
from wahlen.model import (
    ContestRow,
    OptionRow,
    OptionSeatRow,
    SeatAllocationRow,
    SeatGroupRow,
    SeatsRow,
    SourceMeta,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)
from wahlen.release import release

pytestmark = pytest.mark.unit
_TS = datetime(2026, 12, 26, 12, 0, 0, tzinfo=UTC)


def _load_helper(name: str, filename: str) -> Any:
    path = Path(__file__).resolve().parents[1] / filename
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


FakeWahlenReleaseConn = _load_helper(
    "_second_source_fake_db", "fake_wahlen_release_db.py"
).FakeWahlenReleaseConn
_PARITY = _load_helper("_second_source_parity", "release_parity.py")


def _decl_for(cfg: Any, source_id: str) -> Any:
    for decl in cfg.elections:
        for src in decl.sources:
            if src.meta.id == source_id:
                return src
    raise AssertionError(f"Source {source_id!r} not found")


def test_release_succeeds_when_second_source_seats_pool_voter_groups(
    tmp_path: Path,
    invented_municipality: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A second-source seat table with a pooled sum group omits seats.csv rows cleanly and passes parity."""
    assert not (invented_municipality.instance_dir / "elections" / "council.toml").exists()
    sources_toml = invented_municipality.instance_dir / "elections" / "sources.toml"
    sec_sha = "7" * 64
    parts = sources_toml.read_text(encoding="utf-8").split("[[election]]\n")
    council_block = next(b for b in parts[1:] if '"gemeinderatswahl-2021"' in b)
    sources_toml.write_text(
        parts[0] + "[[election]]\n" + council_block + "\n[[election.source]]\n"
        'id = "ni-grw-2021-second"\n'
        'role = "second_source"\n'
        'publisher = "Landeswahlleitung Niedersachsen"\n'
        'title = "Gemeinderatswahl 2021 Zweitquelle"\n'
        'official_url = "https://example.invalid/ni/grw21_second.xlsx"\n'
        f'sha256 = "{sec_sha}"\n'
        'retrieved_on = "2026-12-25"\n'
        'licence = "DL-DE-BY-2.0"\n'
        'channel = "official"\n'
        'format = "state_workbook"\n'
        'file = "grw21_second.xlsx"\n',
        encoding="utf-8",
    )

    cfg = load_elections_instance(
        invented_municipality.instance_dir, catalogue_dir=invented_municipality.catalogue_dir
    )
    conn = FakeWahlenReleaseConn()
    conn.register_dataset("wahlen", "CC-BY-4.0")

    # Primary prints votes for CDU, SPD and an independent candidate, but no seat table.
    primary_tot = invented_municipality.council.printed_totals[0]
    council_primary = replace(
        invented_municipality.council,
        contests=(
            ContestRow(
                "single",
                1,
                (
                    OptionRow(1, "list", "CDU", "CDU", "CDU"),
                    OptionRow(2, "list", "SPD", "SPD", "SPD"),
                    OptionRow(3, "candidate", "Einzelbewerber", None, None),
                ),
                votes_per_voter=3,
            ),
        ),
        printed_totals=(
            replace(
                primary_tot,
                contests=(replace(primary_tot.contests[0], seats=None),),
            ),
        ),
    )

    # Agreeing second source pools local voter groups under WAEHLERGRUPP. and prints seats.
    sec_decl = _decl_for(cfg, "ni-grw-2021-second")
    sec_meta = SourceMeta(
        id=sec_decl.meta.id,
        role="second_source",
        publisher=sec_decl.meta.publisher,
        title=sec_decl.meta.title,
        official_url=sec_decl.meta.official_url,
        sha256=sec_decl.meta.sha256,
        retrieved_on=sec_decl.meta.retrieved_on,
        licence=sec_decl.meta.licence,
        channel=sec_decl.meta.channel,
    )
    council_second = replace(
        council_primary,
        contests=(
            ContestRow(
                "single",
                1,
                (
                    OptionRow(1, "list", "CDU", "CDU", "CDU"),
                    OptionRow(2, "list", "SPD", "SPD", "SPD"),
                    OptionRow(3, "group", "WAEHLERGRUPP.", "WAEHLERGRUPP.", None),
                ),
                votes_per_voter=3,
            ),
        ),
        printed_totals=(
            UnitRow(
                area_key=invented_municipality.ars,
                number="",
                printed_name="Musterhausen",
                kind="total",
                postal_mode="included",
                source_ref="grw21_second.xlsx:row 4",
                contests=(
                    UnitContestRow(
                        contest_kind="single",
                        contest_position=1,
                        turnout=TurnoutRow(entitled=600, voters=360, invalid=5, valid=1050),
                        votes=(
                            VoteRow(1, 480),
                            VoteRow(2, 360),
                            VoteRow(3, 210),
                        ),
                        seats=SeatAllocationRow(
                            regular=19,
                            awarded=21,
                            options=(
                                OptionSeatRow(1, seats=10),
                                OptionSeatRow(2, seats=7),
                                OptionSeatRow(3, seats=4),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        sources=(sec_meta,),
    )

    for inp, sid, fname in (
        (council_primary, "ni-grw-2021", "grw21.xlsx"),
        (council_second, "ni-grw-2021-second", "grw21_second.xlsx"),
    ):
        decl = _decl_for(cfg, sid)
        load_election_input(
            conn,
            inp,
            cfg=cfg,
            publisher_source=invented_municipality.publisher_source,
            source_decl=decl,
            filename=fname,
            sha256=decl.meta.sha256,
            file_bytes=2048,
            fetched_at="2026-12-25",
        )

    with caplog.at_level(logging.WARNING, logger="wahlen._release_rows"):
        res = release(
            conn,
            load_instance(invented_municipality.instance_dir),
            released_by="second-source-seat-test",
            out_dir=tmp_path / "rel",
            released_at=_TS,
            catalogue_dir=invented_municipality.catalogue_dir,
        )
    assert res.out_dir is not None

    with (res.out_dir / "seats.csv").open(encoding="utf-8", newline="") as handle:
        seat_rows = [
            r for r in csv.DictReader(handle) if r["election_slug"] == "gemeinderatswahl-2021"
        ]
    assert seat_rows == []

    with (res.out_dir / "council_earlier.csv").open(encoding="utf-8", newline="") as handle:
        assert list(csv.DictReader(handle)) == []

    expected_api_addr = (
        f"api/v1/elections/{invented_municipality.ars}/elections/gemeinderatswahl-2021.json"
    )
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any(
        "gemeinderatswahl-2021" in msg
        and expected_api_addr in msg
        and "council.toml" in msg
        and "remain in council_earlier.csv" not in msg
        for msg in warnings
    ), f"Expected truthful omission warning naming {expected_api_addr!r}; got {warnings!r}"

    api_detail = json.loads((res.out_dir / expected_api_addr).read_text(encoding="utf-8"))
    assert api_detail["seats"]["total"] == 21
    assert [g["name"] for g in api_detail["seats"]["groups"]] == [
        "CDU",
        "SPD",
        "Wählergruppen",
    ]

    _PARITY.assert_council_and_notes_api_matches_csv(res.out_dir, ars=invented_municipality.ars)


def test_duplicate_second_source_seat_group_error_names_second_source_not_council_toml() -> None:
    """A duplicate second-source seat mapping names the second source, never council.toml."""
    opt_cdu = SimpleNamespace(
        party_key="cdu",
        option=OptionRow(1, "list", "CDU", "CDU", "CDU"),
    )
    lead_agg = SimpleNamespace(
        leads=True,
        contest=SimpleNamespace(kind="single", position=1),
        options=(opt_cdu,),
    )
    pe = SimpleNamespace(
        election=SimpleNamespace(slug="gemeinderatswahl-2021"),
        result_contests=(lead_agg,),
        seats=SeatsRow(
            regular=19,
            total=10,
            majority=6,
            groups=(
                SeatGroupRow(name="CDU", party_key="cdu", seats=6),
                SeatGroupRow(name="CDU Liste", party_key="cdu", seats=4),
            ),
            source_url=None,
        ),
    )
    prepared = SimpleNamespace(elections=(pe,))
    active_options = [
        ("033550000001", "gemeinderatswahl-2021", "single", 1, "list", "CDU", "CDU", 1)
    ]

    with pytest.raises(ReleaseError) as exc_info:
        build_council_backfilled_seat_rows(1, "033550000001", prepared, active_options, frozenset())
    msg = str(exc_info.value)
    assert "second source" in msg.lower() or "second-source" in msg.lower()
    assert "council.toml" not in msg
    assert "council group" not in msg.lower()
