"""Shared M2 complete hand-written expected row assertions for fake and PostgreSQL tests."""

from __future__ import annotations

import csv
import json
from decimal import Decimal
from pathlib import Path

import polars as pl


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def assert_m2_complete_release_rows(
    release_dir: Path,
    *,
    ars: str,
    sha_by_source: dict[str, str],
) -> None:
    """Assert complete hand-written expected row dicts across all 12 CSVs and Parquet files."""
    # 1. elections.csv (all 13 columns)
    elecs = {r["slug"]: r for r in _read_csv(release_dir / "elections.csv")}
    assert elecs["bundestagswahl-2025"] == {
        "ars": ars,
        "slug": "bundestagswahl-2025",
        "kind": "federal",
        "election_date": "2025-02-23",
        "round": "1",
        "title": "Bundestagswahl 2025",
        "title_en": "Federal election 2025",
        "coverage": "districts",
        "result_status": "final",
        "runs_after_slug": "",
        "primary_source_id": "ni-btw-2025",
        "note_de": "Hinweis Deutsch 2025.",
        "note_en": "English note 2025.",
        "places_unresolved_reason_de": "",
        "places_unresolved_reason_en": "",
        "references_reason_de": "Für diese Wahl liegt kein Vergleichsergebnis eines größeren Gebiets vor.",
        "references_reason_en": "No larger-area reference result is on file for this election.",
    }
    assert elecs["buergermeisterwahl-2024-stichwahl"] == {
        "ars": ars,
        "slug": "buergermeisterwahl-2024-stichwahl",
        "kind": "mayor",
        "election_date": "2024-09-22",
        "round": "2",
        "title": "Bürgermeisterwahl 2024 (Stichwahl)",
        "title_en": "Mayoral election 2024 (run-off)",
        "coverage": "districts",
        "result_status": "final",
        "runs_after_slug": "buergermeisterwahl-2024",
        "primary_source_id": "ni-bm-2024-r2",
        "note_de": "",
        "note_en": "",
        "places_unresolved_reason_de": "",
        "places_unresolved_reason_en": "",
        "references_reason_de": "Für eine Bürgermeisterwahl gibt es kein Ergebnis für ganz Deutschland: Jede Gemeinde wählt ihr eigenes Gemeindeoberhaupt.",
        "references_reason_en": "There is no nationwide result for a mayoral election: each municipality elects its own mayor.",
    }

    # 2. options.csv (all 17 columns) + parity with api/
    opts_list = _read_csv(release_dir / "options.csv")
    opts = {(r["election_slug"], r["option_position"]): r for r in opts_list}
    assert opts[("gemeinderatswahl-2021", "3")] == {
        "ars": ars,
        "election_slug": "gemeinderatswahl-2021",
        "contest_kind": "single",
        "contest_position": "1",
        "contest_leads": "true",
        "votes_per_voter": "3",
        "question": "",
        "option_position": "3",
        "option_kind": "list",
        "printed_name": "BLM",
        "printed_short": "BLM",
        "source_column": "BLM",
        "party_key": "buergerliste-musterhausen",
        "party_name": "Bürgerliste Musterhausen",
        "party_short_name": "BLM",
        "party_kind": "voter_group",
        "party_successor_of": "buergerliste-alt",
    }
    assert opts[("buergerentscheid-2024", "1")] == {
        "ars": ars,
        "election_slug": "buergerentscheid-2024",
        "contest_kind": "question",
        "contest_position": "1",
        "contest_leads": "true",
        "votes_per_voter": "1",
        "question": "Soll das Freibad Musterhausen saniert werden?",
        "option_position": "1",
        "option_kind": "answer",
        "printed_name": "Ja",
        "printed_short": "Ja",
        "source_column": "Ja",
        "party_key": "",
        "party_name": "",
        "party_short_name": "",
        "party_kind": "",
        "party_successor_of": "",
    }
    for slug in elecs:
        api_doc = json.loads(
            (
                release_dir / "api" / "v1" / "elections" / ars / "elections" / f"{slug}.json"
            ).read_text(encoding="utf-8")
        )
        assert elecs[slug]["result_status"] == api_doc["election"]["result_status"]
        assert sorted(
            (r["contest_kind"], r["printed_name"]) for r in opts_list if r["election_slug"] == slug
        ) == sorted((c["kind"], o["printed_name"]) for c in api_doc["result"] for o in c["options"])

    # 3. places.csv (all 5 columns)
    assert _read_csv(release_dir / "places.csv") == [
        {
            "ars": ars,
            "place_slug": "norddorf",
            "area_key": f"{ars}:norddorf",
            "name": "Norddorf",
            "position": "1",
        },
        {
            "ars": ars,
            "place_slug": "sueddorf",
            "area_key": f"{ars}:sueddorf",
            "name": "Süddorf",
            "position": "2",
        },
    ]

    # 4. units.csv (all 17 columns)
    units = {(r["election_slug"], r["number"]): r for r in _read_csv(release_dir / "units.csv")}
    assert units[("buergermeisterwahl-2024-stichwahl", "003")] == {
        "ars": ars,
        "election_slug": "buergermeisterwahl-2024-stichwahl",
        "unit_key": f"{ars}:buergermeisterwahl-2024-stichwahl:polling:003",
        "area_key": f"{ars}:buergermeisterwahl-2024-stichwahl:polling:003",
        "unit_position": "3",
        "is_printed_total": "false",
        "kind": "ballot_box",
        "postal_mode": "included",
        "number": "003",
        "printed_name": "Süddorf",
        "place_slug": "sueddorf",
        "place_comparable": "false",
        "place_break_reason_de": "Neuer Zuschnitt vor der Stichwahl.",
        "place_break_reason_en": "Boundary changed before run-off.",
        "place_evidence_de": "Geändertes Verzeichnis Süddorf.",
        "place_evidence_en": "Updated Süddorf register.",
        "source_ref": "bm24_r2.xlsx:row 4",
    }
    assert units[("gemeinderatswahl-2021", "")]["is_printed_total"] == "true"
    assert units[("gemeinderatswahl-2021", "")]["kind"] == "total"

    # 5. turnout.csv & turnout.parquet (all 16 columns, 11 distinct turnout figures)
    t_map = {(r["election_slug"], r["unit_key"]): r for r in _read_csv(release_dir / "turnout.csv")}
    m1_u001_key = f"{ars}:buergermeisterwahl-2024:polling:001"
    assert t_map[("buergermeisterwahl-2024", m1_u001_key)] == {
        "ars": ars,
        "election_slug": "buergermeisterwahl-2024",
        "unit_key": m1_u001_key,
        "contest_kind": "single",
        "contest_position": "1",
        "entitled": "500",
        "entitled_without_card": "413",
        "entitled_with_card": "82",
        "entitled_added": "5",
        "voters": "371",
        "voters_without_card": "301",
        "voters_with_card": "70",
        "voters_ballot_box_with_card": "19",
        "voters_postal": "51",
        "invalid": "11",
        "valid": "360",
    }
    t_pq = pl.read_parquet(release_dir / "turnout.parquet").filter(
        pl.col("unit_key") == m1_u001_key
    )
    assert t_pq.to_dicts() == [
        {
            "ars": ars,
            "election_slug": "buergermeisterwahl-2024",
            "unit_key": m1_u001_key,
            "contest_kind": "single",
            "contest_position": 1,
            "entitled": 500,
            "entitled_without_card": 413,
            "entitled_with_card": 82,
            "entitled_added": 5,
            "voters": 371,
            "voters_without_card": 301,
            "voters_with_card": 70,
            "voters_ballot_box_with_card": 19,
            "voters_postal": 51,
            "invalid": 11,
            "valid": 360,
        }
    ]

    # 6. votes.csv (all columns; printed_share & negative_note covered in companion share/neg test)
    votes_map = {
        (r["election_slug"], r["unit_key"], r["option_position"]): r
        for r in _read_csv(release_dir / "votes.csv")
    }
    assert votes_map[("buergermeisterwahl-2024", m1_u001_key, "1")] == {
        "ars": ars,
        "election_slug": "buergermeisterwahl-2024",
        "unit_key": m1_u001_key,
        "contest_kind": "single",
        "contest_position": "1",
        "option_position": "1",
        "votes": "170",
        "printed_share": "",
        "negative_note": "",
    }

    # 7. seats.csv (all 12 columns)
    seats = {r["option_position"]: r for r in _read_csv(release_dir / "seats.csv")}
    assert seats["1"] == {
        "ars": ars,
        "election_slug": "gemeinderatswahl-2021",
        "contest_kind": "single",
        "contest_position": "1",
        "option_position": "1",
        "unit_key": f"{ars}:gemeinderatswahl-2021:total",
        "regular_seats": "19",
        "awarded_seats": "21",
        "seats": "10",
        "direct_seats": "7",
        "women": "4",
        "men": "6",
        "source_url": "",
    }

    # 8. gaps.csv (all 9 columns)
    assert _read_csv(release_dir / "gaps.csv") == [
        {
            "ars": ars,
            "position": "1",
            "kind": "european",
            "from_date": "2019-05-26",
            "to_date": "2019-05-26",
            "missing": "everything",
            "note_de": "Europawahl 2019 fehlt im Test.",
            "note_en": "2019 European election missing in test.",
            "contest": "",
        }
    ]

    # 9. dates.csv (all 15 columns across window + announced rows)
    assert _read_csv(release_dir / "dates.csv") == [
        {
            "ars": ars,
            "position": "1",
            "kind": "state",
            "title_de": "Landtagswahl Niedersachsen",
            "title_en": "Lower Saxony state election",
            "certainty": "window",
            "year": "2027",
            "when_de": "Herbst 2027",
            "when_en": "autumn 2027",
            "from_date": "2027-09-01",
            "to_date": "2027-10-31",
            "note_de": "Vorläufiger Zeitraum.",
            "note_en": "Provisional window.",
            "source_url": "https://example.invalid/ni/dates-window",
            "checked_on": "2026-12-25",
        },
        {
            "ars": ars,
            "position": "2",
            "kind": "european",
            "title_de": "Europawahl 2029",
            "title_en": "European election 2029",
            "certainty": "announced",
            "year": "2029",
            "when_de": "Frühjahr 2029",
            "when_en": "spring 2029",
            "from_date": "",
            "to_date": "",
            "note_de": "",
            "note_en": "",
            "source_url": "https://example.invalid/ni/dates-eu",
            "checked_on": "2026-12-25",
        },
    ]

    # 10. council.csv (all 13 columns)
    council = _read_csv(release_dir / "council.csv")
    assert len(council) == 21
    assert council[0] == {
        "ars": ars,
        "seat_position": "1",
        "election_slug": "gemeinderatswahl-2021",
        "as_of": "2026-12-25",
        "group_name": "CDU",
        "party_key": "cdu",
        "member_name": "Mitglied CDU 1",
        "role_de": "Ratsvorsitzende",
        "role_en": "Council chair",
        "since": "2021-09-12",
        "since_url": "https://example.invalid/ni/notice-2021.pdf",
        "profile_url": "https://example.invalid/ni/council/1",
        "source_url": "https://example.invalid/ni/council",
    }

    # 11. sources.csv (all 15 columns across primary & second_source)
    srcs = {r["source_id"]: r for r in _read_csv(release_dir / "sources.csv")}
    assert srcs["ni-btw-2025"] == {
        "ars": ars,
        "election_slug": "bundestagswahl-2025",
        "source_id": "ni-btw-2025",
        "core_source_id": "wahlen_bund_test",
        "role": "primary",
        "publisher": "Die Bundeswahlleiterin",
        "title": "Amtliches Ergebnis ni-btw-2025",
        "official_url": "https://example.invalid/ni/ni-btw-2025.csv",
        "sha256": sha_by_source["ni-btw-2025"],
        "retrieved_on": "2026-12-25",
        "licence": "",
        "channel": "official",
        "result_status": "final",
        "reader": "federal_zip 0.1.0",
        "load_version": "1",
        "note_de": "",
        "note_en": "",
    }
    assert srcs["ni-btw-2025-second"] == {
        "ars": ars,
        "election_slug": "bundestagswahl-2025",
        "source_id": "ni-btw-2025-second",
        "core_source_id": "wahlen_niedersachsen",
        "role": "second_source",
        "publisher": "Landeswahlleitung Niedersachsen",
        "title": "Amtliches Ergebnis ni-btw-2025-second",
        "official_url": "https://example.invalid/ni/ni-btw-2025-second.csv",
        "sha256": sha_by_source["ni-btw-2025-second"],
        "retrieved_on": "2026-12-25",
        "licence": "DL-DE-BY-2.0",
        "channel": "official",
        "result_status": "final",
        "reader": "state_workbook 0.1.0",
        "load_version": "1",
        "note_de": "",
        "note_en": "",
    }

    # 12. checks.csv (all 9 columns across passed and accepted failed)
    chks = {
        (r["election_slug"], r["source_id"], r["name"]): r
        for r in _read_csv(release_dir / "checks.csv")
    }
    assert chks[("gemeinderatswahl-2021", "ni-grw-2021", "votes_equal_valid")] == {
        "ars": ars,
        "election_slug": "gemeinderatswahl-2021",
        "source_id": "ni-grw-2021",
        "name": "votes_equal_valid",
        "passed": "true",
        "status": "passed",
        "accepted": "false",
        "accepted_reason": "",
        "note": "",
    }
    assert chks[("buergerentscheid-2024", "ni-be-2024", "votes_equal_valid")] == {
        "ars": ars,
        "election_slug": "buergerentscheid-2024",
        "source_id": "ni-be-2024",
        "name": "votes_equal_valid",
        "passed": "false",
        "status": "failed",
        "accepted": "true",
        "accepted_reason": (
            "Amtliche Berichtigung: gültige Stimmen um einen Zettel falsch. | "
            "Official erratum: printed valid total off by one ballot."
        ),
        "note": (
            "unit 001 (be24.xlsx:row 2) question: option sum 101 != valid 100 "
            "(accepted: Official erratum: printed valid total off by one ballot.)"
        ),
    }


def assert_share_and_negative_rows(release_dir: Path, *, ars: str) -> None:
    """Assert complete vote rows for printed_share (votes=None) and negative_note (votes=-1)."""
    total_key = f"{ars}:gemeinderatswahl-2021:total"
    unit_key = f"{ars}:gemeinderatswahl-2021:polling:001"
    by_key = {
        (r["unit_key"], r["option_position"]): r for r in _read_csv(release_dir / "votes.csv")
    }
    assert by_key[(total_key, "1")] == {
        "ars": ars,
        "election_slug": "gemeinderatswahl-2021",
        "unit_key": total_key,
        "contest_kind": "single",
        "contest_position": "1",
        "option_position": "1",
        "votes": "",
        "printed_share": "62.500000",
        "negative_note": "",
    }
    assert by_key[(unit_key, "2")] == {
        "ars": ars,
        "election_slug": "gemeinderatswahl-2021",
        "unit_key": unit_key,
        "contest_kind": "single",
        "contest_position": "1",
        "option_position": "2",
        "votes": "-1",
        "printed_share": "",
        "negative_note": "Correction from returning officer notice",
    }
    pq_map = {
        (r["unit_key"], r["option_position"]): r
        for r in pl.read_parquet(release_dir / "votes.parquet").iter_rows(named=True)
    }
    assert pq_map[(total_key, 1)]["votes"] is None
    assert pq_map[(total_key, 1)]["printed_share"] == Decimal("62.500000")
    assert pq_map[(unit_key, 2)]["votes"] == -1
    assert pq_map[(unit_key, 2)]["negative_note"] == "Correction from returning officer notice"

    # M2: municipality_part units carry <ars>:<slug>:part:<n>, area_key=<ars>, empty number/place_slug.
    part_units = [
        r for r in _read_csv(release_dir / "units.csv") if r["election_slug"] == "kreiswahl-2013"
    ]
    assert part_units == [
        {
            "ars": ars,
            "election_slug": "kreiswahl-2013",
            "unit_key": f"{ars}:kreiswahl-2013:part:1",
            "area_key": ars,
            "unit_position": "1",
            "is_printed_total": "false",
            "kind": "municipality_part",
            "postal_mode": "included",
            "number": "",
            "printed_name": "Musterhausen WK 1 bis 4",
            "place_slug": "",
            "place_comparable": "",
            "place_break_reason_de": "",
            "place_break_reason_en": "",
            "place_evidence_de": "",
            "place_evidence_en": "",
            "source_ref": "kw13.xlsx:row 2",
        },
        {
            "ars": ars,
            "election_slug": "kreiswahl-2013",
            "unit_key": f"{ars}:kreiswahl-2013:part:2",
            "area_key": ars,
            "unit_position": "2",
            "is_printed_total": "false",
            "kind": "municipality_part",
            "postal_mode": "included",
            "number": "",
            "printed_name": "Musterhausen WK 5 bis 8",
            "place_slug": "",
            "place_comparable": "",
            "place_break_reason_de": "",
            "place_break_reason_en": "",
            "place_evidence_de": "",
            "place_evidence_en": "",
            "source_ref": "kw13.xlsx:row 3",
        },
    ]
