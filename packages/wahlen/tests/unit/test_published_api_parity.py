"""Parity tests between frozen ``api/`` answers and published CSV files for an invented instance."""

from __future__ import annotations

import csv
import importlib.util
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from malenter.instance import load_instance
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
    "_parity_fake_db", "fake_wahlen_release_db.py"
).FakeWahlenReleaseConn
_PARITY = _load_helper("_parity_checks", "release_parity.py")
_FIX = _load_helper("_parity_fixture", "release_parity_fixture.py")


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def test_gaps_direct_votes_council_and_notes_match_api_for_invented_instance(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """Published CSVs match api/ for contest-scoped gaps, direct votes, petitions, rules, earlier councils and notes."""
    conn = FakeWahlenReleaseConn()
    _FIX.prepare_and_load_rich_parity_instance(conn, invented_municipality)

    res = release(
        conn,
        load_instance(invented_municipality.instance_dir),
        released_by="parity-test",
        out_dir=tmp_path / "rel",
        released_at=_TS,
        catalogue_dir=invented_municipality.catalogue_dir,
    )
    assert res.out_dir is not None
    release_dir = res.out_dir

    # Every newly added table and trailing column must carry real values before comparing.
    for csv_name in (
        "direct_votes.csv",
        "direct_vote_options.csv",
        "direct_vote_results.csv",
        "direct_vote_counts.csv",
        "direct_vote_rules.csv",
        "council_earlier.csv",
        "council_changes.csv",
        "council_elsewhere.csv",
        "election_notes.csv",
        "reference_turnout.csv",
        "references.csv",
    ):
        assert _read_csv(release_dir / csv_name), (
            f"{csv_name} must be non-empty in the parity fixture"
        )

    elecs = _read_csv(release_dir / "elections.csv")
    assert any(r["places_unresolved_reason_de"] and r["places_unresolved_reason_en"] for r in elecs)
    assert any(r["references_reason_de"] and r["references_reason_en"] for r in elecs)
    assert any(r["note_de"] and r["note_en"] for r in _read_csv(release_dir / "sources.csv"))
    assert any(
        r["reason_de"] and r["reason_en"] for r in _read_csv(release_dir / "reference_turnout.csv")
    )
    seats = _read_csv(release_dir / "seats.csv")
    assert any(r["source_url"] for r in seats)
    assert any(r["election_slug"] == "gemeinderatswahl-2016" and not r["source_url"] for r in seats)
    assert any(r["direct_seats"] for r in seats), "seats.csv must include direct_seats"
    assert any(r["women"] and r["men"] for r in seats), "seats.csv must include women and men"
    earlier = _read_csv(release_dir / "council_earlier.csv")
    assert any(r["women"] and r["men"] for r in earlier), (
        "council_earlier.csv must include women and men"
    )

    _PARITY.assert_gaps_api_matches_csv(release_dir, ars=invented_municipality.ars)
    _PARITY.assert_direct_votes_api_matches_csv(release_dir, ars=invented_municipality.ars)
    _PARITY.assert_council_and_notes_api_matches_csv(release_dir, ars=invented_municipality.ars)
    dp = json.loads((release_dir / "datapackage.json").read_text(encoding="utf-8"))
    en_res = next(r for r in dp["resources"] if r["name"] == "election_notes")
    en_fields = en_res["schema"]["fields"]
    assert [f["name"] for f in en_fields] == [
        "ars",
        "election_slug",
        "position",
        "note_de",
        "note_en",
        "kind",
    ]
    kind_field = en_fields[-1]
    assert kind_field["constraints"]["enum"] == ["reading", "valid_votes_summed", "provenance"]
    assert kind_field["constraints"].get("required") is not True
    assert "0050" in kind_field["description"]
    non_boundary_breaks = _PARITY.assert_unit_place_comparability_matches_api(
        release_dir, ars=invented_municipality.ars
    )
    assert any(eslug == "bundestagswahl-2025" for _, eslug in non_boundary_breaks)

    # Contest-scoped gap keeps contest='first_vote'; whole-election gap keeps empty contest.
    by_kind_date = {(r["kind"], r["from_date"]): r for r in _read_csv(release_dir / "gaps.csv")}
    assert by_kind_date[("federal", "2021-09-26")]["contest"] == "first_vote"
    assert by_kind_date[("european", "2019-05-26")]["contest"] == ""

    # Earlier council not in elections.csv still appears in council_earlier.csv alongside 2016.
    elec_slugs = {r["slug"] for r in elecs}
    earlier_slugs = {r["election_slug"] for r in _read_csv(release_dir / "council_earlier.csv")}
    assert "gemeinderatswahl-2011" in earlier_slugs - elec_slugs
    assert "gemeinderatswahl-2016" in earlier_slugs & elec_slugs


def test_instance_without_direct_votes_releases_empty_tables_and_header_only_csvs(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """An instance without votes.toml releases empty direct-vote tables and header-only CSV files."""
    conn = FakeWahlenReleaseConn()
    _FIX.prepare_and_load_rich_parity_instance(conn, invented_municipality, include_votes=False)

    res = release(
        conn,
        load_instance(invented_municipality.instance_dir),
        released_by="parity-test",
        out_dir=tmp_path / "rel",
        released_at=_TS,
        catalogue_dir=invented_municipality.catalogue_dir,
    )
    assert res.out_dir is not None
    release_dir = res.out_dir

    for tbl in (
        "wahlen_direct_vote",
        "wahlen_direct_vote_option",
        "wahlen_direct_vote_result",
        "wahlen_direct_vote_count",
        "wahlen_direct_vote_rule",
    ):
        assert conn.pub_tables.get(tbl, []) == []

    for csv_name in (
        "direct_votes.csv",
        "direct_vote_options.csv",
        "direct_vote_results.csv",
        "direct_vote_counts.csv",
        "direct_vote_rules.csv",
    ):
        lines = (release_dir / csv_name).read_text(encoding="utf-8").splitlines()
        assert len(lines) == 1, f"{csv_name} should contain header line only"

    _PARITY.assert_direct_votes_api_matches_csv(release_dir, ars=invented_municipality.ars)


def test_parity_checks_fail_when_any_gap_direct_vote_note_or_seat_field_is_dropped(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """Dropping a field on either the CSV side or the API side fails the parity checks."""
    conn = FakeWahlenReleaseConn()
    _FIX.prepare_and_load_rich_parity_instance(conn, invented_municipality)
    res = release(
        conn,
        load_instance(invented_municipality.instance_dir),
        released_by="parity-test",
        out_dir=tmp_path / "rel",
        released_at=_TS,
        catalogue_dir=invented_municipality.catalogue_dir,
    )
    assert res.out_dir is not None
    release_dir = res.out_dir
    ars = invented_municipality.ars

    # 1. Drop contest value in gaps.csv -> fails.
    gaps_path = release_dir / "gaps.csv"
    orig_gaps = gaps_path.read_text(encoding="utf-8")
    gaps_path.write_text(orig_gaps.replace(",first_vote\n", ",\n"), encoding="utf-8")
    with pytest.raises(AssertionError):
        _PARITY.assert_gaps_api_matches_csv(release_dir, ars=ars)
    gaps_path.write_text(orig_gaps, encoding="utf-8")

    # 2. Drop a column header from gaps.csv -> fails.
    lines = orig_gaps.splitlines()
    dropped_col = "\n".join(",".join(line.split(",")[:-1]) for line in lines) + "\n"
    gaps_path.write_text(dropped_col, encoding="utf-8")
    with pytest.raises(AssertionError):
        _PARITY.assert_gaps_api_matches_csv(release_dir, ars=ars)
    gaps_path.write_text(orig_gaps, encoding="utf-8")

    # 3. Drop contest field from API catalogue gap -> fails.
    cat_path = release_dir / "api" / "v1" / "elections" / f"{ars}.json"
    orig_cat = cat_path.read_text(encoding="utf-8")
    cat_data = json.loads(orig_cat)
    del cat_data["gaps"][0]["contest"]
    cat_path.write_text(json.dumps(cat_data), encoding="utf-8")
    with pytest.raises(AssertionError):
        _PARITY.assert_gaps_api_matches_csv(release_dir, ars=ars)
    cat_path.write_text(orig_cat, encoding="utf-8")

    # 4. Drop a value in direct_votes.csv -> fails.
    dv_csv = release_dir / "direct_votes.csv"
    orig_dv_csv = dv_csv.read_text(encoding="utf-8")
    dv_csv.write_text(orig_dv_csv.replace("State referendum example", ""), encoding="utf-8")
    with pytest.raises(AssertionError):
        _PARITY.assert_direct_votes_api_matches_csv(release_dir, ars=ars)
    dv_csv.write_text(orig_dv_csv, encoding="utf-8")

    # 5. Drop a count value in direct_vote_counts.csv -> fails.
    cnt_csv = release_dir / "direct_vote_counts.csv"
    orig_cnt_csv = cnt_csv.read_text(encoding="utf-8")
    cnt_csv.write_text(orig_cnt_csv.replace(",350\n", ",\n"), encoding="utf-8")
    with pytest.raises(AssertionError):
        _PARITY.assert_direct_votes_api_matches_csv(release_dir, ars=ars)
    cnt_csv.write_text(orig_cnt_csv, encoding="utf-8")

    # 6. Drop a field on the API side (direct-votes.json) -> fails.
    dv_json = release_dir / "api" / "v1" / "elections" / ars / "direct-votes.json"
    orig_dv_json = dv_json.read_text(encoding="utf-8")
    dv_data = json.loads(orig_dv_json)
    del dv_data["votes"][0]["question_note"]
    dv_json.write_text(json.dumps(dv_data), encoding="utf-8")
    with pytest.raises(AssertionError):
        _PARITY.assert_direct_votes_api_matches_csv(release_dir, ars=ars)
    dv_json.write_text(orig_dv_json, encoding="utf-8")

    # 7. Drop an election note from election_notes.csv -> fails.
    en_csv = release_dir / "election_notes.csv"
    orig_en = en_csv.read_text(encoding="utf-8")
    en_csv.write_text("\n".join(orig_en.splitlines()[:-1]) + "\n", encoding="utf-8")
    with pytest.raises(AssertionError):
        _PARITY.assert_council_and_notes_api_matches_csv(release_dir, ars=ars)
    en_csv.write_text(orig_en, encoding="utf-8")

    # 8. Clear places_unresolved_reason in elections.csv -> fails.
    el_csv = release_dir / "elections.csv"
    orig_el = el_csv.read_text(encoding="utf-8")
    el_csv.write_text(
        orig_el.replace("Nur Gemeindesumme ohne Wahlbezirke.", "").replace(
            "Municipal total without polling districts.", ""
        ),
        encoding="utf-8",
    )
    with pytest.raises(AssertionError):
        _PARITY.assert_council_and_notes_api_matches_csv(release_dir, ars=ars)
    el_csv.write_text(orig_el, encoding="utf-8")

    # 9. Clear reason in reference_turnout.csv -> fails.
    rt_csv = release_dir / "reference_turnout.csv"
    orig_rt = rt_csv.read_text(encoding="utf-8")
    rt_rows = _read_csv(rt_csv)
    with rt_csv.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rt_rows[0]))
        writer.writeheader()
        for row in rt_rows:
            writer.writerow({**row, "reason_de": "", "reason_en": ""})
    with pytest.raises(AssertionError):
        _PARITY.assert_council_and_notes_api_matches_csv(release_dir, ars=ars)
    rt_csv.write_text(orig_rt, encoding="utf-8")

    # 10. Clear seats.source_url, seat numbers, or option_position -> fails; dropping second-source seats -> fails.
    seats_csv = release_dir / "seats.csv"
    orig_seats = seats_csv.read_text(encoding="utf-8")
    seats_csv.write_text(
        orig_seats.replace("https://example.invalid/ni/notice-2021.pdf", ""),
        encoding="utf-8",
    )
    with pytest.raises(AssertionError):
        _PARITY.assert_council_and_notes_api_matches_csv(release_dir, ars=ars)
    seats_csv.write_text(orig_seats, encoding="utf-8")
    for target_slug, col in (
        ("gemeinderatswahl-2021", "seats"),
        ("gemeinderatswahl-2016", "direct_seats"),
        ("gemeinderatswahl-2016", "women"),
        ("gemeinderatswahl-2016", "men"),
        ("gemeinderatswahl-2016", "regular_seats"),
        ("gemeinderatswahl-2016", "awarded_seats"),
        ("gemeinderatswahl-2016", "option_position"),
    ):
        seat_rows = _read_csv(seats_csv)
        with seats_csv.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(seat_rows[0]))
            writer.writeheader()
            for row in seat_rows:
                if row["election_slug"] == target_slug and row[col]:
                    writer.writerow({**row, col: ""})
                else:
                    writer.writerow(row)
        with pytest.raises((AssertionError, ValueError)):
            _PARITY.assert_council_and_notes_api_matches_csv(release_dir, ars=ars)
        seats_csv.write_text(orig_seats, encoding="utf-8")
    seats_csv.write_text(
        "\n".join(line for line in orig_seats.splitlines() if "gemeinderatswahl-2016" not in line)
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(AssertionError):
        _PARITY.assert_council_and_notes_api_matches_csv(release_dir, ars=ars)
    seats_csv.write_text(orig_seats, encoding="utf-8")


def test_parity_checks_catch_blanked_positions_keys_and_unexpected_earlier_keys(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """Blanking order/key columns or adding an unknown key in council.json earlier[] fails parity."""
    conn = FakeWahlenReleaseConn()
    _FIX.prepare_and_load_rich_parity_instance(conn, invented_municipality)
    res = release(
        conn,
        load_instance(invented_municipality.instance_dir),
        released_by="parity-test",
        out_dir=tmp_path / "rel",
        released_at=_TS,
        catalogue_dir=invented_municipality.catalogue_dir,
    )
    assert res.out_dir is not None
    release_dir = res.out_dir
    ars = invented_municipality.ars

    def _blank_col(csv_name: str, col: str, check_fn: Any) -> None:
        path = release_dir / csv_name
        orig = path.read_text(encoding="utf-8")
        rows = _read_csv(path)
        assert rows, f"{csv_name} unexpectedly empty"
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerow({**rows[0], col: ""})
            writer.writerows(rows[1:])
        try:
            with pytest.raises((AssertionError, ValueError)):
                check_fn(release_dir, ars=ars)
        finally:
            path.write_text(orig, encoding="utf-8")

    _blank_col(
        "direct_vote_rules.csv", "step_position", _PARITY.assert_direct_votes_api_matches_csv
    )
    for csv_name, col in (
        ("council_earlier.csv", "group_position"),
        ("council_earlier.csv", "ars"),
        ("council_changes.csv", "position"),
        ("council_changes.csv", "election_slug"),
        ("council_changes.csv", "ars"),
        ("council_elsewhere.csv", "ars"),
        ("election_notes.csv", "position"),
        ("election_notes.csv", "ars"),
        ("election_notes.csv", "kind"),
    ):
        _blank_col(csv_name, col, _PARITY.assert_council_and_notes_api_matches_csv)

    council_json = release_dir / "api" / "v1" / "elections" / ars / "council.json"
    orig_council = council_json.read_text(encoding="utf-8")
    for mutate in (
        lambda d: d["earlier"][0].__setitem__("extra_field", True),
        lambda d: d["earlier"][0]["seats"]["groups"][0].__setitem__("extra_field", True),
    ):
        doc = json.loads(orig_council)
        mutate(doc)
        council_json.write_text(json.dumps(doc), encoding="utf-8")
        try:
            with pytest.raises(AssertionError):
                _PARITY.assert_council_and_notes_api_matches_csv(release_dir, ars=ars)
        finally:
            council_json.write_text(orig_council, encoding="utf-8")
