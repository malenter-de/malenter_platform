"""Parity tests between frozen ``api/`` answers and published CSV files for an invented instance."""

from __future__ import annotations

import csv
import importlib.util
import json
import sys
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from malenter.instance import load_instance
from wahlen.instance import load_elections_instance
from wahlen.load import load_election_input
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


def _decl_for(cfg: Any, source_id: str) -> Any:
    for decl in cfg.elections:
        for src in decl.sources:
            if src.meta.id == source_id:
                return src
    raise AssertionError(f"Source {source_id!r} not found")


def _write_rich_records(instance_dir: Path) -> None:
    """Populate contest-scoped + whole-election gaps, full votes.toml, council.toml and source note."""
    ed = instance_dir / "elections"
    (ed / "gaps.toml").write_text(
        """
[[gap]]
kind = "federal"
from = 2021-09-26
to = 2021-09-26
missing = "votes"
contest = "first_vote"
note = { de = "Nur Zweitstimmen vorhanden; Erststimmen fehlen.", en = "Second votes only; first votes are absent." }

[[gap]]
kind = "european"
from = 2019-05-26
to = 2019-05-26
missing = "everything"
note = { de = "Europawahl 2019 liegt nicht vor.", en = "2019 European election is not on file." }

[[gap]]
kind = "municipal_referendum"
from = 2015-04-12
to = 2015-04-12
missing = "everything"
note = { de = "Bürgerentscheid 2015 ohne amtliches Ergebnis.", en = "2015 municipal referendum without official result." }
""",
        encoding="utf-8",
    )
    (ed / "votes.toml").write_text(
        """
[[vote]]
kind = "state_referendum"
date = 2022-05-15
title = { de = "Volksentscheid Beispiel", en = "State referendum example" }
question_note = { de = "Ob Regel A gilt.", en = "Whether rule A applies." }
scope = "state"
outcome = "accepted"
note = { de = "Am Tag der Landtagswahl abgestimmt.", en = "Held on state election day." }
source_url = "https://example.invalid/ni/ref-2022"
source_title = { de = "Landeswahlleitung Niedersachsen", en = "Lower Saxony Returning Officer" }
checked_on = 2026-12-25

[[vote.option]]
name = { de = "Entwurf A", en = "Draft A" }
text = { de = "Text A.", en = "Text A." }

[[vote.option]]
name = { de = "Entwurf B", en = "Draft B" }
text = { de = "Text B.", en = "Text B." }

[[vote.option]]
name = { de = "Ablehnung", en = "Reject both" }
text = { de = "Keiner der Entwürfe.", en = "Neither draft." }

[[vote.result]]
area_name = { de = "Niedersachsen", en = "Lower Saxony" }
area_level = "state"
entitled = 1000
voters = 600
invalid = 10
valid = 590
votes = [350, 140, 100]
source_url = "https://example.invalid/ni/ref-2022-table"
source_title = { de = "Amtlicher Bericht 2022", en = "Official report 2022" }
source_ref = "S. 12"

[[vote.result]]
area_name = { de = "Landkreis Musterland", en = "Musterland County" }
area_level = "county"
entitled = 200
voters = 120
invalid = 2
valid = 118
votes = [70, 30, 18]
source_url = "https://example.invalid/ni/ref-2022-table"
source_title = { de = "Amtlicher Bericht 2022", en = "Official report 2022" }
source_ref = "S. 13"

[[vote]]
kind = "state_referendum"
date = 2020-03-08
title = { de = "Volksentscheid ohne Einzelstimmen", en = "State referendum without option counts" }
question_note = { de = "Ob Regel B gilt.", en = "Whether rule B applies." }
scope = "state"
outcome = "quorum_missed"
source_url = "https://example.invalid/ni/ref-2020"
source_title = { de = "Landeswahlleitung Niedersachsen", en = "Lower Saxony Returning Officer" }
checked_on = 2026-12-25

[[vote.option]]
name = { de = "Ja", en = "Yes" }
text = { de = "Zustimmung.", en = "Approve." }

[[vote.option]]
name = { de = "Nein", en = "No" }
text = { de = "Ablehnung.", en = "Reject." }

[[vote.result]]
area_name = { de = "Niedersachsen", en = "Lower Saxony" }
area_level = "state"
entitled = 1000
voters = 250
invalid = 5
valid = 245
source_url = "https://example.invalid/ni/ref-2020-table"
source_title = { de = "Amtlicher Bericht 2020", en = "Official report 2020" }
source_ref = "S. 4"

[[vote]]
kind = "municipal_referendum"
date = 2015-04-12
title = { de = "Bürgerentscheid 2015", en = "Municipal referendum 2015" }
question_note = { de = "Ob das Bad saniert wird.", en = "Whether the pool is renovated." }
scope = "municipality"
outcome = "unknown"
note = { de = "Nur aus der Presse bekannt.", en = "Known from press reports only." }
checked_on = 2026-12-25

[[petition]]
date = 2023-06-15
title = { de = "Bürgerbegehren Parkplatz", en = "Citizens' petition on parking" }
note = { de = "Vom Rat für unzulässig erklärt.", en = "Held inadmissible by the council." }
source_url = "https://example.invalid/ni/petition-2023"
source_title = { de = "Amtliche Bekanntmachung 2023", en = "Official notice 2023" }
checked_on = 2026-12-25

[[petition]]
year = 2018
title = { de = "Bürgerbegehren Haushalt", en = "Citizens' petition on budget" }
note = { de = "Haushaltssatzungen sind ausgeschlossen.", en = "Budget bylaws are excluded." }
source_url = "https://example.invalid/ni/petition-2018"
source_title = { de = "Amtliche Bekanntmachung 2018", en = "Official notice 2018" }

[[rule]]
level = "municipality"
title = { de = "So kommt ein Bürgerentscheid zustande", en = "How a municipal referendum comes about" }
source_url = "https://example.invalid/ni/rules-muni"
source_title = { de = "Landesportal Kommunalrecht", en = "State municipal law portal" }
as_of = 2025-01-01
checked_on = 2026-12-25
steps = [
  { de = "Schritt eins.", en = "Step one." },
  { de = "Schritt zwei.", en = "Step two." },
]

[[rule]]
level = "state"
title = { de = "So kommt ein Volksentscheid zustande", en = "How a state referendum comes about" }
source_url = "https://example.invalid/ni/rules-state"
source_title = { de = "Landesportal Volksabstimmungen", en = "State referendum portal" }
as_of = 2025-01-01
checked_on = 2026-12-25
steps = [
  { de = "Landesschritt eins.", en = "State step one." },
]
""",
        encoding="utf-8",
    )

    members: list[str] = []
    idx = 0
    for grp, count in (("CDU", 10), ("SPD", 7), ("BLM", 4)):
        for n in range(1, count + 1):
            idx += 1
            members.append(
                f'[[member]]\nname = "Mitglied {grp} {n}"\ngroup = "{grp}"\n'
                "since = 2021-09-12\n"
                'since_url = "https://example.invalid/ni/notice-2021.pdf"\n'
                f'profile_url = "https://example.invalid/ni/council/{idx}"\n'
            )
    (ed / "council.toml").write_text(
        'as_of = 2026-12-25\nelection = "gemeinderatswahl-2021"\ntotal = 21\n'
        'source_url = "https://example.invalid/ni/council"\n'
        'election_notice_url = "https://example.invalid/ni/notice-2021.pdf"\n\n'
        '[[group]]\nname = "CDU"\nparty = "cdu"\nseats = 10\n\n'
        '[[group]]\nname = "SPD"\nparty = "spd"\nseats = 7\n\n'
        '[[group]]\nname = "BLM"\nparty = "buergerliste-musterhausen"\nseats = 4\n\n'
        '[[election_group]]\nname = "CDU"\nparty = "cdu"\nseats = 10\n\n'
        '[[election_group]]\nname = "SPD"\nparty = "spd"\nseats = 7\n\n'
        '[[election_group]]\nname = "BLM"\nparty = "buergerliste-musterhausen"\nseats = 4\n\n'
        + "\n".join(members)
        + """
[[change]]
date = 2024-04-01
group = "SPD"
source_url = "https://example.invalid/ni/change-2024.pdf"

[[change]]
group = "CDU"
note = { de = "Ein Sitz neu besetzt; Bekanntmachung fehlt.", en = "One seat refilled; notice absent." }

[[earlier]]
election = "gemeinderatswahl-2016"
date = 2016-09-11
total = 19
source_url = "https://example.invalid/ni/council-2016.pdf"
groups = [
  { name = "CDU", party = "cdu", seats = 9, direct_seats = 6 },
  { name = "SPD", party = "spd", seats = 7, direct_seats = 3 },
  { name = "Wählergruppen", seats = 3 },
]

[[elsewhere]]
level = "district"
title = { de = "Kreistag Musterland", en = "Musterland county council" }
url = "https://example.invalid/ni/county-council"

[[elsewhere]]
level = "state"
title = { de = "Landtag Niedersachsen", en = "Lower Saxony state parliament" }
url = "https://example.invalid/ni/state-parliament"
""",
        encoding="utf-8",
    )

    sources_toml = ed / "sources.toml"
    raw = sources_toml.read_text(encoding="utf-8")
    sources_toml.write_text(
        raw.replace(
            'channel = "official"\n',
            'channel = "official"\n'
            'note = { de = "Quellenhinweis Deutsch.", en = "Source provenance note." }\n',
            1,
        ),
        encoding="utf-8",
    )


def _load_invented(bundle: Any, conn: Any) -> Any:
    cfg = load_elections_instance(bundle.instance_dir)
    conn.register_dataset("wahlen", "CC-BY-4.0")
    fed_decl = _decl_for(cfg, "ni-btw-2025")
    fed_primary = replace(bundle.federal_primary, sources=(fed_decl.meta,))
    for inp, sid, fname in (
        (fed_primary, "ni-btw-2025", "btw25_wbz.zip"),
        (bundle.federal_second, "ni-btw-2025-second", "btw25_second.xlsx"),
        (bundle.mayor_round1, "ni-bm-2024-r1", "bm24_r1.xlsx"),
        (bundle.mayor_round2, "ni-bm-2024-r2", "bm24_r2.xlsx"),
        (bundle.referendum_primary, "ni-be-2024", "be24.xlsx"),
        (bundle.referendum_second, "ni-be-2024-second", "be24_second.xlsx"),
        (bundle.council, "ni-grw-2021", "grw21.xlsx"),
    ):
        src_decl = _decl_for(cfg, sid)
        load_election_input(
            conn,
            inp,
            cfg=cfg,
            publisher_source=bundle.publisher_source,
            source_decl=src_decl,
            filename=fname,
            sha256=src_decl.meta.sha256,
            file_bytes=2048,
            fetched_at="2026-12-25",
        )
    return cfg


def test_gaps_direct_votes_council_and_notes_match_api_for_invented_instance(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """Published CSVs match api/ for contest-scoped gaps, direct votes, petitions, rules, earlier councils and notes."""
    _write_rich_records(invented_municipality.instance_dir)
    conn = FakeWahlenReleaseConn()
    _load_invented(invented_municipality, conn)

    res = release(
        conn,
        load_instance(invented_municipality.instance_dir),
        released_by="parity-test",
        out_dir=tmp_path / "rel",
        released_at=_TS,
    )
    assert res.out_dir is not None
    release_dir = res.out_dir

    # Every newly added table and trailing column must carry real values before comparing.
    def _rows(name: str) -> list[dict[str, str]]:
        with (release_dir / name).open(encoding="utf-8", newline="") as handle:
            return list(csv.DictReader(handle))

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
        assert _rows(csv_name), f"{csv_name} must be non-empty in the parity fixture"

    elecs = _rows("elections.csv")
    assert any(r["places_unresolved_reason_de"] and r["places_unresolved_reason_en"] for r in elecs)
    assert any(r["references_reason_de"] and r["references_reason_en"] for r in elecs)
    assert any(r["note_de"] and r["note_en"] for r in _rows("sources.csv"))
    assert any(r["reason_de"] and r["reason_en"] for r in _rows("reference_turnout.csv"))
    seats = _rows("seats.csv")
    assert any(r["source_url"] for r in seats)
    assert any(r["election_slug"] == "gemeinderatswahl-2016" and not r["source_url"] for r in seats)

    _PARITY.assert_gaps_api_matches_csv(release_dir, ars=invented_municipality.ars)
    _PARITY.assert_direct_votes_api_matches_csv(release_dir, ars=invented_municipality.ars)
    _PARITY.assert_council_and_notes_api_matches_csv(release_dir, ars=invented_municipality.ars)

    # Contest-scoped gap keeps contest='first_vote'; whole-election gap keeps empty contest.
    by_kind_date = {(r["kind"], r["from_date"]): r for r in _rows("gaps.csv")}
    assert by_kind_date[("federal", "2021-09-26")]["contest"] == "first_vote"
    assert by_kind_date[("european", "2019-05-26")]["contest"] == ""

    # Earlier council not in elections.csv still appears in council_earlier.csv.
    elec_slugs = {r["slug"] for r in elecs}
    earlier_slugs = {r["election_slug"] for r in _rows("council_earlier.csv")}
    assert earlier_slugs - elec_slugs, "expected an earlier council declared only in council.toml"


def test_instance_without_direct_votes_releases_empty_tables_and_header_only_csvs(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """An instance without votes.toml releases empty direct-vote tables and header-only CSV files."""
    votes_path = invented_municipality.instance_dir / "elections" / "votes.toml"
    if votes_path.exists():
        votes_path.unlink()
    conn = FakeWahlenReleaseConn()
    _load_invented(invented_municipality, conn)

    res = release(
        conn,
        load_instance(invented_municipality.instance_dir),
        released_by="parity-test",
        out_dir=tmp_path / "rel",
        released_at=_TS,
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


def test_parity_checks_fail_when_any_gap_or_direct_vote_field_is_dropped(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """Dropping a field on either the CSV side or the API side fails the parity checks."""
    _write_rich_records(invented_municipality.instance_dir)
    conn = FakeWahlenReleaseConn()
    _load_invented(invented_municipality, conn)
    res = release(
        conn,
        load_instance(invented_municipality.instance_dir),
        released_by="parity-test",
        out_dir=tmp_path / "rel",
        released_at=_TS,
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
