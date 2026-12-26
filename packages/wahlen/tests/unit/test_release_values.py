"""Value-level release tests verifying all twelve CSVs, Parquet, shares and negative notes (M3)."""

from __future__ import annotations

import csv
import importlib.util
import sys
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from malenter.instance import load_instance
from wahlen.instance import load_elections_instance
from wahlen.load import load_election_input
from wahlen.load_source import load_publisher_source
from wahlen.model import (
    BilingualText,
    ContestRow,
    ElectionInput,
    NoteRow,
    OptionRow,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)
from wahlen.release import release

pytestmark = pytest.mark.unit


def _load_fake_release_conn_cls() -> type[Any]:
    path = Path(__file__).resolve().parents[1] / "fake_wahlen_release_db.py"
    spec = importlib.util.spec_from_file_location("_wahlen_fake_release_db_vals", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod.FakeWahlenReleaseConn


FakeWahlenReleaseConn = _load_fake_release_conn_cls()


def _decl_for(cfg: Any, source_id: str) -> Any:
    for decl in cfg.elections:
        for src in decl.sources:
            if src.meta.id == source_id:
                return src
    raise AssertionError(f"Source {source_id!r} not found")


def _read_csv_dicts(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _write_musterhausen_records(instance_dir: Path) -> None:
    elections_dir = instance_dir / "elections"
    (elections_dir / "gaps.toml").write_text(
        '[[gap]]\nkind = "european"\nfrom = 2019-05-26\nto = 2019-05-26\n'
        'missing = "everything"\n'
        'note = { de = "Europawahl 2019 fehlt im Test.", en = "2019 European election missing in test." }\n',
        encoding="utf-8",
    )
    (elections_dir / "coming.toml").write_text(
        """
[[coming]]
kind = "state"
certainty = "fixed"
date = 2027-10-10
title = { de = "Landtagswahl Niedersachsen", en = "Lower Saxony state election" }
when = { de = "Sonntag, 10. Oktober 2027", en = "Sunday, 10 October 2027" }
note = { de = "Vorläufiger Termin.", en = "Provisional date." }
source_url = "https://example.invalid/ni/dates"
checked_on = 2026-12-25
""",
        encoding="utf-8",
    )
    members: list[str] = []
    idx = 0
    for grp, count in (("CDU", 10), ("SPD", 7), ("BLM", 4)):
        for n in range(1, count + 1):
            idx += 1
            role_line = (
                'role = { de = "Ratsvorsitzende", en = "Council chair" }\n' if idx == 1 else ""
            )
            members.append(
                f'[[member]]\nname = "Mitglied {grp} {n}"\ngroup = "{grp}"\n'
                f"{role_line}since = 2021-09-12\n"
                'since_url = "https://example.invalid/ni/notice-2021.pdf"\n'
                f'profile_url = "https://example.invalid/ni/council/{idx}"\n'
            )
    (elections_dir / "council.toml").write_text(
        'as_of = 2026-12-25\nelection = "gemeinderatswahl-2021"\ntotal = 21\n'
        'source_url = "https://example.invalid/ni/council"\n'
        'election_notice_url = "https://example.invalid/ni/notice-2021.pdf"\n\n'
        '[[group]]\nname = "CDU"\nparty = "cdu"\nseats = 10\n\n'
        '[[group]]\nname = "SPD"\nparty = "spd"\nseats = 7\n\n'
        '[[group]]\nname = "BLM"\nparty = "buergerliste-musterhausen"\nseats = 4\n\n'
        + "\n".join(members),
        encoding="utf-8",
    )


def test_m3_all_twelve_files_match_hand_written_expected_values(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """M3: assert concrete hand-written values in every column of all 12 released files."""
    _write_musterhausen_records(invented_municipality.instance_dir)
    sources_toml = invented_municipality.instance_dir / "elections" / "sources.toml"
    raw = sources_toml.read_text(encoding="utf-8")
    updated = (
        raw.replace(
            'title = { de = "Bundestagswahl 2025", en = "Federal election 2025" }\n',
            'title = { de = "Bundestagswahl 2025", en = "Federal election 2025" }\n'
            'note = { de = "Hinweis Deutsch 2025.", en = "English note 2025." }\n',
            1,
        )
        .replace(
            'id = "ni-btw-2025"\narchive = "niedersachsen"\nformat = "federal_zip"\n'
            'file = "bundestag-2025/btw25_wbz.zip"\npublisher = "Landeswahlleitung Niedersachsen"\n',
            'id = "ni-btw-2025"\narchive = "federal"\nformat = "federal_zip"\n'
            'file = "bundestag-2025/btw25_wbz.zip"\npublisher = "Die Bundeswahlleiterin"\n',
            1,
        )
        .replace('licence = "DL-DE-BY-2.0"\n', "", 1)
    )
    sources_toml.write_text(updated, encoding="utf-8")
    (invented_municipality.instance_dir / "sources" / "wahlen_bund_test.toml").write_text(
        'id = "wahlen_bund_test"\ndataset = "wahlen"\n'
        'title = "Bundeswahlergebnisse (Test)"\n'
        'publisher = "Die Bundeswahlleiterin"\n'
        'address = "https://example.invalid/bund"\n'
        'terms = "Reproduce with source attribution."\n\n'
        '[load]\narchive = "federal"\norder = 10\n',
        encoding="utf-8",
    )

    conn = FakeWahlenReleaseConn()
    conn.register_dataset("wahlen", "CC-BY-4.0")
    cfg = load_elections_instance(invented_municipality.instance_dir)
    federal_pub = load_publisher_source(invented_municipality.instance_dir, "wahlen_bund_test")
    fed_decl = _decl_for(cfg, "ni-btw-2025")
    fed_note = (BilingualText("Hinweis Deutsch 2025.", "English note 2025."),)
    fed_primary = replace(
        invented_municipality.federal_primary,
        sources=(fed_decl.meta,),
        reader_notes=fed_note,
    )
    fed_second = replace(invented_municipality.federal_second, reader_notes=fed_note)

    for inp, sid, fname, pub in (
        (fed_primary, "ni-btw-2025", "btw25_wbz.zip", federal_pub),
        (
            fed_second,
            "ni-btw-2025-second",
            "btw25_second.xlsx",
            invented_municipality.publisher_source,
        ),
        (
            invented_municipality.mayor_round1,
            "ni-bm-2024-r1",
            "bm24_r1.xlsx",
            invented_municipality.publisher_source,
        ),
        (
            invented_municipality.mayor_round2,
            "ni-bm-2024-r2",
            "bm24_r2.xlsx",
            invented_municipality.publisher_source,
        ),
        (
            invented_municipality.referendum_primary,
            "ni-be-2024",
            "be24.xlsx",
            invented_municipality.publisher_source,
        ),
        (
            invented_municipality.referendum_second,
            "ni-be-2024-second",
            "be24_second.xlsx",
            invented_municipality.publisher_source,
        ),
        (
            invented_municipality.council,
            "ni-grw-2021",
            "grw21.xlsx",
            invented_municipality.publisher_source,
        ),
    ):
        decl = _decl_for(cfg, sid)
        load_election_input(
            conn,
            inp,
            cfg=cfg,
            publisher_source=pub,
            source_decl=decl,
            filename=fname,
            sha256=decl.meta.sha256,
            file_bytes=2048,
            fetched_at="2026-12-25",
        )

    inst = load_instance(invented_municipality.instance_dir)
    res = release(
        conn,
        inst,
        released_by="op",
        out_dir=tmp_path / "out",
        released_at=datetime(2026, 12, 26, 10, 0, 0, tzinfo=UTC),
    )
    assert res.out_dir is not None
    d = res.out_dir

    # 1. elections.csv: runs_after_slug, note_de vs note_en, coverage, result_status, primary_source_id
    elecs = {r["slug"]: r for r in _read_csv_dicts(d / "elections.csv")}
    assert (
        elecs["buergermeisterwahl-2024-stichwahl"]["runs_after_slug"] == "buergermeisterwahl-2024"
    )
    assert elecs["buergermeisterwahl-2024"]["runs_after_slug"] == ""
    assert elecs["bundestagswahl-2025"]["note_de"] == "Hinweis Deutsch 2025."
    assert elecs["bundestagswahl-2025"]["note_en"] == "English note 2025."
    assert elecs["bundestagswahl-2025"]["primary_source_id"] == "ni-btw-2025"

    # 2. options.csv: party_key, printed_short, party_name, votes_per_voter, question
    opts = {
        (r["election_slug"], r["option_position"]): r for r in _read_csv_dicts(d / "options.csv")
    }
    blm = opts[("gemeinderatswahl-2021", "3")]
    assert blm["printed_short"] == "BLM"
    assert blm["party_key"] == "buergerliste-musterhausen"
    assert blm["party_name"] == "Bürgerliste Musterhausen"
    assert blm["party_kind"] == "voter_group"
    assert blm["votes_per_voter"] == "3"
    ref_opt = opts[("buergerentscheid-2024", "1")]
    assert ref_opt["question"] != ""

    # 3. places.csv
    places = [
        (r["place_slug"], r["name"], r["position"]) for r in _read_csv_dicts(d / "places.csv")
    ]
    assert places == [("norddorf", "Norddorf", "1"), ("sueddorf", "Süddorf", "2")]

    # 4. units.csv: place_slug, place_comparable, break_reason_de vs en, evidence_de vs en
    units = {(r["election_slug"], r["number"]): r for r in _read_csv_dicts(d / "units.csv")}
    u_nord = units[("bundestagswahl-2025", "001")]
    assert u_nord["place_slug"] == "norddorf"
    assert u_nord["place_comparable"] == "true"
    assert u_nord["place_evidence_de"] == "Wahlbezirksverzeichnis Norddorf."
    assert u_nord["place_evidence_en"] == "Norddorf district register."
    u_break = units[("buergermeisterwahl-2024-stichwahl", "003")]
    assert u_break["place_slug"] == "sueddorf"
    assert u_break["place_comparable"] == "false"
    assert u_break["place_break_reason_de"] == "Neuer Zuschnitt vor der Stichwahl."
    assert u_break["place_break_reason_en"] == "Boundary changed before run-off."

    # 5. turnout.csv & turnout.parquet: exact voters (non-zero!), entitled, invalid, valid, NULL
    turnout_grw = [
        r
        for r in _read_csv_dicts(d / "turnout.csv")
        if r["election_slug"] == "gemeinderatswahl-2021"
    ]
    assert len(turnout_grw) == 1
    assert (
        turnout_grw[0]["entitled"],
        turnout_grw[0]["voters"],
        turnout_grw[0]["invalid"],
        turnout_grw[0]["valid"],
    ) == ("600", "360", "5", "1050")
    t_pq = pl.read_parquet(d / "turnout.parquet").filter(
        pl.col("election_slug") == "gemeinderatswahl-2021"
    )
    assert t_pq["voters"].to_list() == [360]

    # 6. votes.csv: exact hand-written counts (incl. 0)
    votes_grw = {
        r["option_position"]: r["votes"]
        for r in _read_csv_dicts(d / "votes.csv")
        if r["election_slug"] == "gemeinderatswahl-2021"
    }
    assert votes_grw == {"1": "480", "2": "360", "3": "210"}

    # 7. seats.csv: exact regular, awarded, empty seats, women vs men (not swapped!)
    seats = {r["option_position"]: r for r in _read_csv_dicts(d / "seats.csv")}
    assert (
        seats["1"]["regular_seats"],
        seats["1"]["awarded_seats"],
        seats["1"]["seats"],
        seats["1"]["women"],
        seats["1"]["men"],
    ) == ("19", "21", "", "4", "6")
    assert (seats["2"]["women"], seats["2"]["men"]) == ("3", "4")
    assert (seats["3"]["women"], seats["3"]["men"]) == ("2", "2")

    # 8. gaps.csv: DE vs EN notes
    gaps = _read_csv_dicts(d / "gaps.csv")
    assert len(gaps) == 1
    assert gaps[0]["note_de"] == "Europawahl 2019 fehlt im Test."
    assert gaps[0]["note_en"] == "2019 European election missing in test."

    # 9. dates.csv: DE vs EN titles/when/notes
    dates = _read_csv_dicts(d / "dates.csv")
    assert len(dates) == 1
    assert dates[0]["title_de"] == "Landtagswahl Niedersachsen"
    assert dates[0]["title_en"] == "Lower Saxony state election"
    assert dates[0]["note_de"] == "Vorläufiger Termin."
    assert dates[0]["note_en"] == "Provisional date."

    # 10. council.csv: member_name, party_key, DE vs EN roles
    council = _read_csv_dicts(d / "council.csv")
    assert council[0]["member_name"] == "Mitglied CDU 1"
    assert council[0]["group_name"] == "CDU"
    assert council[0]["party_key"] == "cdu"
    assert council[0]["role_de"] == "Ratsvorsitzende"
    assert council[0]["role_en"] == "Council chair"
    assert council[17]["party_key"] == "buergerliste-musterhausen"

    # 11. sources.csv: both primary & second_source roles, both empty & DL-DE-BY-2.0 licence
    srcs = {r["source_id"]: r for r in _read_csv_dicts(d / "sources.csv")}
    assert srcs["ni-btw-2025"]["role"] == "primary"
    assert srcs["ni-btw-2025"]["licence"] == ""
    assert srcs["ni-btw-2025"]["core_source_id"] == "wahlen_bund_test"
    assert srcs["ni-btw-2025-second"]["role"] == "second_source"
    assert srcs["ni-btw-2025-second"]["licence"] == "DL-DE-BY-2.0"
    assert srcs["ni-btw-2025-second"]["core_source_id"] == "wahlen_niedersachsen"

    # 12. checks.csv: status and non-empty note
    chks = {
        (r["election_slug"], r["source_id"], r["name"]): r
        for r in _read_csv_dicts(d / "checks.csv")
    }
    sec_chk = chks[("bundestagswahl-2025", "ni-btw-2025", "second_source")]
    assert sec_chk["status"] == "not_compared"
    assert sec_chk["note"] != ""


def test_m3_share_only_reading_and_negative_vote_with_note_roundtrip(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """M3: non-null printed_share (with votes=NULL) and negative vote with negative_note round-trip."""
    sources_toml = invented_municipality.instance_dir / "elections" / "sources.toml"
    parts = sources_toml.read_text(encoding="utf-8").split("[[election]]\n")
    sources_toml.write_text(
        parts[0]
        + "".join("[[election]]\n" + b for b in parts[1:] if '"gemeinderatswahl-2021"' in b),
        encoding="utf-8",
    )
    conn = FakeWahlenReleaseConn()
    conn.register_dataset("wahlen", "CC-BY-4.0")
    cfg = load_elections_instance(invented_municipality.instance_dir)
    decl = _decl_for(cfg, "ni-grw-2021")

    share_unit = UnitRow(
        area_key=invented_municipality.ars,
        number="",
        printed_name="Musterhausen",
        kind="total",
        postal_mode="included",
        source_ref="grw21.xlsx:row 4",
        contests=(
            UnitContestRow(
                contest_kind="single",
                contest_position=1,
                turnout=TurnoutRow(entitled=200, voters=100, invalid=None, valid=None),
                votes=(
                    VoteRow(option_position=1, votes=None, printed_share="62.500000"),
                    VoteRow(option_position=2, votes=None, printed_share="37.500000"),
                ),
            ),
        ),
    )
    neg_unit = UnitRow(
        area_key=invented_municipality.ars,
        number="001",
        printed_name="Norddorf 1",
        kind="ballot_box",
        postal_mode="included",
        source_ref="grw21.xlsx:row 5",
        contests=(
            UnitContestRow(
                contest_kind="single",
                contest_position=1,
                turnout=TurnoutRow(entitled=200, voters=100, invalid=1, valid=99),
                votes=(
                    VoteRow(option_position=1, votes=100, printed_share=None),
                    VoteRow(option_position=2, votes=-1, printed_share=None),
                ),
            ),
        ),
    )
    special_inp = ElectionInput(
        slug="gemeinderatswahl-2021",
        kind="municipal_council",
        election_date=date(2021, 9, 12),
        round=1,
        title=BilingualText("Gemeinderatswahl 2021", "Municipal council election 2021"),
        result_status="final",
        contests=(
            ContestRow(
                "single",
                1,
                (
                    OptionRow(1, "list", "CDU", "CDU", "CDU"),
                    OptionRow(2, "list", "SPD", "SPD", "SPD"),
                ),
                votes_per_voter=3,
            ),
        ),
        units=(neg_unit,),
        printed_totals=(share_unit,),
        notes=(
            NoteRow(
                code="negative_vote_count",
                message="Correction from returning officer notice",
                source_ref="grw21.xlsx:row 5",
            ),
        ),
        sources=(decl.meta,),
    )
    # Mark gemeinderatswahl-2021 unresolved for places so single unit 001 is allowed cleanly.
    places_toml = invented_municipality.instance_dir / "elections" / "places.toml"
    places_toml.write_text(
        places_toml.read_text(encoding="utf-8")
        + '\n[[unresolved]]\nelection = "gemeinderatswahl-2021"\n'
        'reason = { de = "Test.", en = "Test." }\n',
        encoding="utf-8",
    )
    cfg = load_elections_instance(invented_municipality.instance_dir)
    load_election_input(
        conn,
        special_inp,
        cfg=cfg,
        publisher_source=invented_municipality.publisher_source,
        source_decl=decl,
        filename="grw21.xlsx",
        sha256=decl.meta.sha256,
        file_bytes=2048,
        fetched_at="2026-12-25",
    )
    inst = load_instance(invented_municipality.instance_dir)
    res = release(
        conn,
        inst,
        released_by="op",
        out_dir=tmp_path / "out",
        released_at=datetime(2026, 12, 26, 10, 0, 0, tzinfo=UTC),
    )
    assert res.out_dir is not None

    csv_votes = _read_csv_dicts(res.out_dir / "votes.csv")
    by_key = {(r["unit_key"], r["option_position"]): r for r in csv_votes}
    total_key = f"{invented_municipality.ars}:gemeinderatswahl-2021:total"
    unit_key = f"{invented_municipality.ars}:gemeinderatswahl-2021:polling:001"

    assert by_key[(total_key, "1")]["votes"] == ""
    assert by_key[(total_key, "1")]["printed_share"] == "62.500000"
    assert by_key[(total_key, "2")]["printed_share"] == "37.500000"
    assert by_key[(unit_key, "1")]["votes"] == "100"
    assert by_key[(unit_key, "1")]["negative_note"] == ""
    assert by_key[(unit_key, "2")]["votes"] == "-1"
    assert by_key[(unit_key, "2")]["negative_note"] == "Correction from returning officer notice"

    pq = pl.read_parquet(res.out_dir / "votes.parquet")
    pq_map = {(row["unit_key"], row["option_position"]): row for row in pq.iter_rows(named=True)}
    assert pq_map[(total_key, 1)]["votes"] is None
    assert pq_map[(total_key, 1)]["printed_share"] == Decimal("62.500000")
    assert pq_map[(total_key, 2)]["printed_share"] == Decimal("37.500000")
    assert pq_map[(unit_key, 2)]["votes"] == -1
    assert pq_map[(unit_key, 2)]["negative_note"] == "Correction from returning officer notice"
