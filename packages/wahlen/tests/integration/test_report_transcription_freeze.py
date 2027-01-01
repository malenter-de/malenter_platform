"""Integration tests for ``report_transcription`` freeze, references, and seats-only council."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from election_files import ElectionFileError
from wahlen.answers import get_council, get_election, prepare_wahlen_data
from wahlen.freeze import (
    SourceHashMismatchError,
    default_release_meta,
    freeze_instance,
    load_election_inputs_from_archive,
)
from wahlen.instance import load_elections_instance

pytestmark = [pytest.mark.integration, pytest.mark.timeout(60)]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_json(path: Path, payload: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def _build_invented_instance(tmp_path: Path) -> tuple[Path, Path]:
    """Create a minimal invented Musterstadt instance with 3 report_transcription elections."""
    archive = tmp_path / "archive"
    archive.mkdir()
    pdf_ltw = archive / "LTW_1988.pdf"
    pdf_ltw.write_bytes(b"%PDF-1.4\n% invented state report\n%%EOF\n")
    pdf_ew = archive / "EW_1989.pdf"
    pdf_ew.write_bytes(b"%PDF-1.4\n% invented european report\n%%EOF\n")
    pdf_gw = archive / "KW_1986.pdf"
    pdf_gw.write_bytes(b"%PDF-1.4\n% invented municipal report\n%%EOF\n")

    inst = tmp_path / "instance"
    elec = inst / "elections"
    trans = elec / "transcriptions"
    trans.mkdir(parents=True)

    (inst / "instance.toml").write_text(
        "\n".join(
            [
                "[area]",
                'ars = "910110001001"',
                'name = "Musterstadt"',
                'level = "municipality"',
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    (elec / "places.toml").write_text("# Municipality-only test instance\n", encoding="utf-8")

    (elec / "parties.toml").write_text(
        "\n".join(
            [
                "parties = [",
                '  { key = "alp", short_name = "ALP", name = "Alpha Partei", kind = "party", aliases = ["ALP"] },',
                '  { key = "blp", short_name = "BLP", name = "Beta Partei", kind = "party", aliases = ["BLP"] },',
                "]",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    (elec / "council.toml").write_text(
        "\n".join(
            [
                "as_of = 2026-01-01",
                'election = "gemeindewahl-2023"',
                "total = 3",
                'source_url = "https://musterstadt.example/council"',
                "[[group]]",
                'name = "ALP"',
                'party = "alp"',
                "seats = 2",
                "[[group]]",
                'name = "BLP"',
                'party = "blp"',
                "seats = 1",
                "[[member]]",
                'name = "Person Eins"',
                'group = "ALP"',
                "[[member]]",
                'name = "Person Zwei"',
                'group = "ALP"',
                "[[member]]",
                'name = "Person Drei"',
                'group = "BLP"',
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    _write_json(
        trans / "landtagswahl-1988.json",
        {
            "schema_version": 1,
            "format": "report_transcription",
            "report": {
                "file": "LTW_1988.pdf",
                "sha256": _sha256(pdf_ltw),
                "title": "Landtagswahl 1988",
                "publisher": "Statistisches Landesamt Musterland",
                "table": "6. Gemeinden",
                "pdf_pages": [52],
                "printed_pages": ["52"],
                "pdf_page_count": 80,
            },
            "election": {
                "kind": "state",
                "election_date": "1988-05-08",
                "year": 1988,
                "round": 1,
                "result_status": "final",
            },
            "evidence": {
                "postal": {
                    "basis": "included",
                    "pdf_page": 4,
                    "printed_page": "4",
                    "quote": "Briefwähler sind enthalten.",
                }
            },
            "contests": [
                {
                    "kind": "single",
                    "position": 1,
                    "headings": [
                        {"column": "Wahlberechtigte", "role": "entitled"},
                        {"column": "Wähler", "role": "voters"},
                        {"column": "Ungültige", "role": "invalid"},
                        {"column": "Gültige", "role": "valid"},
                        {"column": "ALP", "role": "option", "option_kind": "list"},
                        {"column": "BLP", "role": "option", "option_kind": "list"},
                    ],
                    "rows": [
                        {
                            "row_kind": "municipality_total",
                            "area_key": "910110001001",
                            "printed_key": "11 001",
                            "printed_name": "Musterstadt",
                            "postal_mode": "included",
                            "pdf_pages": [52],
                            "printed_pages": ["52"],
                            "table": "6. Gemeinden",
                            "counts": {
                                "Wahlberechtigte": 1000,
                                "Wähler": 800,
                                "Ungültige": 10,
                                "Gültige": 790,
                                "ALP": 400,
                                "BLP": 390,
                            },
                            "printed_percents": {"Wähler": "80,0", "ALP": "50,6", "BLP": "49,4"},
                            "remarks": [],
                        }
                    ],
                }
            ],
            "reference_tables": [
                {
                    "area_key": "910000000000",
                    "printed_name": "Musterland",
                    "contest_kind": "single",
                    "contest_position": 1,
                    "postal_mode": "included",
                    "table": "1. Landesergebnis",
                    "pdf_pages": [5],
                    "printed_pages": ["5"],
                    "headings": [
                        {"column": "Wahlberechtigte", "role": "entitled"},
                        {"column": "Wähler", "role": "voters"},
                        {"column": "Ungültige", "role": "invalid"},
                        {"column": "Gültige", "role": "valid"},
                        {"column": "ALP", "role": "option", "option_kind": "list"},
                        {"column": "BLP", "role": "option", "option_kind": "list"},
                    ],
                    "counts": {
                        "Wahlberechtigte": 50000,
                        "Wähler": 40000,
                        "Ungültige": 500,
                        "Gültige": 39500,
                        "ALP": 20000,
                        "BLP": 19500,
                    },
                    "printed_percents": {"Wähler": "80,0", "ALP": "50,6", "BLP": "49,4"},
                    "remarks": [],
                }
            ],
        },
    )

    _write_json(
        trans / "europawahl-1989.json",
        {
            "schema_version": 1,
            "format": "report_transcription",
            "report": {
                "file": "EW_1989.pdf",
                "sha256": _sha256(pdf_ew),
                "title": "Europawahl 1989",
                "publisher": "Statistisches Landesamt Musterland",
                "table": "6. Gemeinden / 7. Ämter",
                "pdf_pages": [50, 120],
                "printed_pages": ["50", "120"],
                "pdf_page_count": 150,
            },
            "election": {
                "kind": "european",
                "election_date": "1989-06-18",
                "year": 1989,
                "round": 1,
                "result_status": "final",
            },
            "evidence": {
                "postal": {
                    "basis": "included",
                    "pdf_page": 4,
                    "printed_page": "4",
                    "quote": "Tabelle 7 enthält die Briefwahl.",
                },
                "amt_equivalence": {
                    "pdf_page": 120,
                    "printed_page": "120",
                    "quote": "Identische Wahlberechtigte (1000).",
                },
            },
            "contests": [
                {
                    "kind": "single",
                    "position": 1,
                    "headings": [
                        {"column": "Wahlberechtigte", "role": "entitled"},
                        {"column": "Wähler", "role": "voters"},
                        {"column": "Ungültige", "role": "invalid"},
                        {"column": "Gültige", "role": "valid"},
                        {"column": "ALP", "role": "option", "option_kind": "list"},
                        {"column": "BLP", "role": "option", "option_kind": "list"},
                    ],
                    "rows": [
                        {
                            "row_kind": "municipality_ballot_box",
                            "area_key": "910110001001",
                            "printed_key": "11 001",
                            "printed_name": "Musterstadt",
                            "postal_mode": "excluded",
                            "pdf_pages": [50],
                            "printed_pages": ["50"],
                            "table": "6. Gemeinden",
                            "counts": {
                                "Wahlberechtigte": 1000,
                                "Wähler": 500,
                                "Ungültige": 10,
                                "Gültige": 490,
                                "ALP": 300,
                                "BLP": 190,
                            },
                            "printed_percents": {"Wähler": "50,0", "ALP": "61,2", "BLP": "38,8"},
                            "remarks": [],
                        },
                        {
                            "row_kind": "amt_total",
                            "area_key": "910110001001",
                            "printed_key": "11 49",
                            "printed_name": "Musterstadt",
                            "postal_mode": "included",
                            "pdf_pages": [120],
                            "printed_pages": ["120"],
                            "table": "7. Ämter",
                            "counts": {
                                "Wahlberechtigte": 1000,
                                "Wähler": 600,
                                "Ungültige": 12,
                                "Gültige": 588,
                                "ALP": 360,
                                "BLP": 228,
                            },
                            "printed_percents": {"Wähler": "60,0", "ALP": "61,2", "BLP": "38,8"},
                            "remarks": [],
                        },
                        {
                            "row_kind": "amt_postal",
                            "area_key": "910110001001",
                            "printed_key": "11 49 BRIEF.",
                            "printed_name": "DARUNTER BRIEFWAEHLER",
                            "postal_mode": None,
                            "pdf_pages": [120],
                            "printed_pages": ["120"],
                            "table": "7. Ämter (Briefwähler)",
                            "counts": {
                                "Wahlberechtigte": None,
                                "Wähler": 100,
                                "Ungültige": 2,
                                "Gültige": 98,
                                "ALP": 60,
                                "BLP": 38,
                            },
                            "printed_percents": {"ALP": "61,2", "BLP": "38,8"},
                            "remarks": [],
                        },
                    ],
                }
            ],
        },
    )

    _write_json(
        trans / "gemeindewahl-1986.json",
        {
            "schema_version": 1,
            "format": "report_transcription",
            "report": {
                "file": "KW_1986.pdf",
                "sha256": _sha256(pdf_gw),
                "title": "Gemeindewahl 1986",
                "publisher": "Statistisches Landesamt Musterland",
                "table": "3. Gemeinden (Zeile 3)",
                "pdf_pages": [70],
                "printed_pages": ["70"],
                "pdf_page_count": 100,
            },
            "election": {
                "kind": "municipal_council",
                "election_date": "1986-03-02",
                "year": 1986,
                "round": 1,
                "result_status": "final",
            },
            "evidence": {
                "election_kind": {
                    "pdf_page": 4,
                    "printed_page": "4",
                    "quote": "3. Zeile: Sitzverteilung der Gemeindewahl.",
                }
            },
            "contests": [
                {
                    "kind": "single",
                    "position": 1,
                    "headings": [
                        {"column": "Sitze insgesamt", "role": "seats_total"},
                        {"column": "ALP", "role": "seats_option", "option_kind": "list"},
                        {"column": "BLP", "role": "seats_option", "option_kind": "list"},
                        {
                            "column": "WAEHLERGRUPPEN",
                            "role": "seats_option",
                            "option_kind": "group",
                        },
                    ],
                    "rows": [
                        {
                            "row_kind": "municipality_seats",
                            "area_key": "910110001001",
                            "printed_key": "11 001",
                            "printed_name": "Musterstadt",
                            "pdf_pages": [70],
                            "printed_pages": ["70"],
                            "table": "3. Gemeinden (Zeile 3)",
                            "seats": {
                                "Sitze insgesamt": 19,
                                "ALP": 10,
                                "BLP": 7,
                                "WAEHLERGRUPPEN": 2,
                            },
                            "direct_seats": {
                                "Sitze insgesamt": 10,
                                "ALP": 8,
                                "BLP": 2,
                                "WAEHLERGRUPPEN": None,
                            },
                            "missing": {
                                "WAEHLERGRUPPEN": "Printed as '2/' (blank after slash; 0 proven by total 10)."
                            },
                            "remarks": ["Printed as '19/10', '10/8', '7/2', '2/'."],
                        }
                    ],
                }
            ],
        },
    )

    (elec / "sources.toml").write_text(
        "\n".join(
            [
                "[[election]]",
                'slug = "landtagswahl-1988"',
                'kind = "state"',
                "date = 1988-05-08",
                "round = 1",
                'title = { de = "Landtagswahl 1988", en = "State Election 1988" }',
                "[[election.source]]",
                'id = "src-ltw-1988"',
                'format = "report_transcription"',
                'file = "LTW_1988.pdf"',
                'transcription = "transcriptions/landtagswahl-1988.json"',
                'publisher = "Statistisches Landesamt Musterland"',
                'title = "Landtagswahl 1988"',
                'official_url = "https://reports.example/LTW_1988.pdf"',
                f'sha256 = "{_sha256(pdf_ltw)}"',
                "retrieved_on = 2026-12-25",
                'licence = "other-closed"',
                'channel = "transcribed"',
                'role = "primary"',
                'note = { de = "Zweimal aus dem Scan gelesen (S. 52).", en = "Read twice from scan (p. 52)." }',
                "",
                "[[election]]",
                'slug = "europawahl-1989"',
                'kind = "european"',
                "date = 1989-06-18",
                "round = 1",
                'title = { de = "Europawahl 1989", en = "European Election 1989" }',
                "[[election.source]]",
                'id = "src-ew-1989"',
                'format = "report_transcription"',
                'file = "EW_1989.pdf"',
                'transcription = "transcriptions/europawahl-1989.json"',
                'publisher = "Statistisches Landesamt Musterland"',
                'title = "Europawahl 1989"',
                'official_url = "https://reports.example/EW_1989.pdf"',
                f'sha256 = "{_sha256(pdf_ew)}"',
                "retrieved_on = 2026-12-25",
                'licence = "other-closed"',
                'channel = "transcribed"',
                'role = "primary"',
                'note = { de = "Zweimal aus dem Scan gelesen (S. 50, 120).", en = "Read twice from scan (pp. 50, 120)." }',
                "",
                "[[election]]",
                'slug = "gemeindewahl-1986"',
                'kind = "municipal_council"',
                "date = 1986-03-02",
                "round = 1",
                'title = { de = "Gemeindewahl 1986", en = "Municipal Council Election 1986" }',
                "[[election.source]]",
                'id = "src-gw-1986"',
                'format = "report_transcription"',
                'file = "KW_1986.pdf"',
                'transcription = "transcriptions/gemeindewahl-1986.json"',
                'publisher = "Statistisches Landesamt Musterland"',
                'title = "Gemeindewahl 1986"',
                'official_url = "https://reports.example/KW_1986.pdf"',
                f'sha256 = "{_sha256(pdf_gw)}"',
                "retrieved_on = 2026-12-25",
                'licence = "other-closed"',
                'channel = "transcribed"',
                'role = "primary"',
                'note = { de = "Zweimal aus dem Scan gelesen (S. 70).", en = "Read twice from scan (p. 70)." }',
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    return inst, archive


def test_freeze_report_transcription_state_europe_and_seats_only_council(
    tmp_path: Path,
    empty_catalogue: Path,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """Freeze validates contract, split European basis, seats-only council, and hash/proof guards."""
    inst, archive = _build_invented_instance(tmp_path)
    out_dir = tmp_path / "frozen"
    written = freeze_instance(inst, archive, out_dir, catalogue_dir=empty_catalogue)
    assert written

    # 1. European split-table produces both all (600) and ballot_box (500)
    ew = json.loads(
        (out_dir / "v1/elections/910110001001/elections/europawahl-1989.json").read_text("utf-8")
    )
    assert ew["election"]["coverage"] == "municipality"
    assert ew["result"][0]["turnout"]["basis"] == "all"
    assert ew["result"][0]["turnout"]["voters"] == 600
    assert ew["ballot_box_result"][0]["turnout"]["basis"] == "ballot_box"
    assert ew["ballot_box_result"][0]["turnout"]["voters"] == 500
    assert ew["references"] == []
    assert ew["references_reason"] is not None

    # 2. Seats-only municipal election has coverage='seats_only', result=[], and joins council.earlier
    gw = json.loads(
        (out_dir / "v1/elections/910110001001/elections/gemeindewahl-1986.json").read_text("utf-8")
    )
    assert gw["election"]["coverage"] == "seats_only"
    assert gw["result"] == []
    assert gw["seats"]["total"] == 19
    wg_group = next(g for g in gw["seats"]["groups"] if g["name"] == "Wählergruppen")
    assert wg_group["direct_seats"] == 0
    council = json.loads((out_dir / "v1/elections/910110001001/council.json").read_text("utf-8"))
    earlier_1986 = next(e for e in council["earlier"] if e["election"] == "gemeindewahl-1986")
    assert earlier_1986["source_url"] == "https://reports.example/KW_1986.pdf"
    assert earlier_1986["seats"]["total"] == 19

    # 3. Verify state election loaded cleanly via prepare_wahlen_data
    cfg = load_elections_instance(inst, catalogue_dir=empty_catalogue)
    inputs = load_election_inputs_from_archive(cfg, archive)
    data = prepare_wahlen_data(
        release=default_release_meta(cfg),
        area=cfg.area,
        elections=inputs,
        places_config=cfg.places,
        party_registry=cfg.parties,
        council=cfg.council,
    )
    ltw = get_election(data, "910110001001", "landtagswahl-1988")
    assert ltw["election"]["coverage"] == "municipality"
    assert ltw["result"][0]["turnout"]["voters"] == 800
    assert get_council(data, "910110001001")["earlier"][0]["election"] == "gemeindewahl-1986"

    # 4. Tampered PDF fails SHA-256 verification before reading transcription
    (archive / "LTW_1988.pdf").write_bytes(b"%PDF-1.4\n% tampered\n%%EOF\n")
    with pytest.raises(SourceHashMismatchError):
        load_election_inputs_from_archive(cfg, archive)

    # Restore PDF, tamper with printed percent in transcription -> fails proof check
    (archive / "LTW_1988.pdf").write_bytes(b"%PDF-1.4\n% invented state report\n%%EOF\n")
    bad_t_path = inst / "elections/transcriptions/landtagswahl-1988.json"
    bad_t = json.loads(bad_t_path.read_text("utf-8"))
    bad_t["contests"][0]["rows"][0]["printed_percents"]["ALP"] = "50,7"
    bad_t_path.write_text(json.dumps(bad_t), encoding="utf-8")
    with pytest.raises(ElectionFileError, match="printed"):
        load_election_inputs_from_archive(cfg, archive)
