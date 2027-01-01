"""Unit tests proving comparisons rely on structured note fields, never message wording."""

from __future__ import annotations

import ast
import zipfile
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from election_files import (
    area_totals_from_dict,
    area_totals_to_dict,
    read_federal_zip,
    read_wahlen_sh_csv,
    reading_from_dict,
    reading_to_dict,
    total_federal_zip,
)
from wahlen._db_read_load import read_load_as_election_input
from wahlen._db_read_ref import read_reference_load
from wahlen._references_notes import ballots_voters_mismatch_reason, mixed_postal_contests
from wahlen.anomalies import inspect_anomalies
from wahlen.answers import get_election, prepare_wahlen_data
from wahlen.model import (
    BilingualText,
    NoteRow,
    UnitRow,
    reading_to_election_input,
)
from wahlen.parties import load_party_registry
from wahlen.places import parse_places_config
from wahlen.references import (
    area_totals_to_reference_input,
    load_reference_registry,
)

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[4]

_BTW_MERGED_HEADER = (
    "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;"
    "Wahlbezirk;Bezirksart;Kennziffer Urnenwahlbezirke nach § 68 BWO;"
    "Wahlberechtigte (A);Wahlberechtigte ohne Sperrvermerk (A1);"
    "Wahlberechtigte mit Sperrvermerk (A2);Wahlberechtigte nach § 25 Abs. 2 BWO (A3);"
    "Wählende (B);Wählende mit Wahlschein (B1);"
    "Ungültige - Erststimmen;Gültige - Erststimmen;CDU - Erststimmen;SPD - Erststimmen;"
    "Ungültige - Zweitstimmen;Gültige - Zweitstimmen;CDU - Zweitstimmen;SPD - Zweitstimmen"
)


def _rewrite_note_messages(notes: tuple[NoteRow, ...]) -> tuple[NoteRow, ...]:
    """Replace every structured note's prose sentence with unrelated text."""
    return tuple(
        replace(n, message=f"completely rewritten note text #{idx}")
        for idx, n in enumerate(notes, start=1)
    )


def test_rewriting_merged_ballot_box_message_keeps_identical_place_comparisons(
    tmp_path: Path,
    helpers: Any,
) -> None:
    """Changing the English wording of merged_ballot_box notes (federal & wahlen-sh) keeps identical comparisons."""
    h = helpers
    csv_text = "\n".join(
        [
            "Bundestagswahl 2021",
            _BTW_MERGED_HEADER,
            # District 001 zeroed, counted in 002 (same § 68 code 01)
            "52;03;1;59;0016;016;001;0;01;0;0;0;0;0;0;0;0;0;0;0;0;0;0",
            "52;03;1;59;0016;016;002;0;01;400;360;40;0;250;0;2;248;148;100;2;248;148;100",
            "52;03;1;59;0016;016;003;0;00;200;180;20;0;120;0;0;120;70;50;0;120;70;50",
            "52;03;1;59;0016;016;901;5;00;0;0;0;0;60;60;0;60;35;25;0;60;35;25",
        ]
    )
    zp = tmp_path / "btw21_merged.zip"
    h.write_federal_zip(zp, csv_member="btw21_wbz_ergebnisse.csv", csv_text=csv_text)

    reading = read_federal_zip(zp, key=h.invented_ars)
    merged = [n for n in reading.notes if n.code == "merged_ballot_box"]
    assert len(merged) == 1
    assert merged[0].partner_area == h.invented_ars
    assert merged[0].partner_number == "002"

    # Round-trip through JSON codec preserving structured fields.
    assert reading_from_dict(reading_to_dict(reading)) == reading

    places = parse_places_config(
        {
            "place": [
                {
                    "slug": slug,
                    "name": slug.upper(),
                    "units": [
                        {
                            "elections": {"from": date(2015, 1, 1)},
                            "numbers": [num],
                            "evidence": {"de": f"Bezirk {num}.", "en": f"District {num}."},
                        }
                    ],
                }
                for slug, num in (("a", "1"), ("b", "2"), ("c", "3"))
            ]
        },
        tmp_path / "places.toml",
    )
    reg = load_party_registry()
    prev = h.make_election(
        "bundestagswahl-2017",
        election_date=date(2017, 9, 24),
        units=(
            h.make_unit(
                "001", entitled=200, voters=100, invalid=0, valid=100, votes=((1, 60), (2, 40))
            ),
            h.make_unit(
                "002", entitled=200, voters=110, invalid=0, valid=110, votes=((1, 65), (2, 45))
            ),
            h.make_unit(
                "003", entitled=200, voters=115, invalid=0, valid=115, votes=((1, 65), (2, 50))
            ),
        ),
    )
    curr_original = reading_to_election_input(
        reading,
        slug="bundestagswahl-2021",
        kind="federal",
        election_date=date(2021, 9, 26),
        round_no=1,
        title=BilingualText("Bundestagswahl 2021", "Federal election 2021"),
        sources=(h.make_source("btw-2021"),),
    )
    curr_rewritten = replace(curr_original, notes=_rewrite_note_messages(curr_original.notes))

    det_orig = get_election(
        prepare_wahlen_data(
            release=h.test_release,
            area=h.invented_area,
            elections=(prev, curr_original),
            places_config=places,
            party_registry=reg,
        ),
        h.invented_ars,
        "bundestagswahl-2021",
    )
    det_rewritten = get_election(
        prepare_wahlen_data(
            release=h.test_release,
            area=h.invented_area,
            elections=(prev, curr_rewritten),
            places_config=places,
            party_registry=reg,
        ),
        h.invented_ars,
        "bundestagswahl-2021",
    )
    assert det_orig == det_rewritten
    by_slug = {p["slug"]: p for p in det_rewritten["places"]}
    assert by_slug["a"]["contests"][0]["options"][0]["comparison"]["with"] is None
    assert by_slug["b"]["contests"][0]["options"][0]["comparison"]["with"] is None
    assert by_slug["c"]["contests"][0]["options"][0]["comparison"]["with"] == "bundestagswahl-2017"

    # Also verify wahlen_sh_csv populates partner_area & partner_number and survives message rewrite.
    from openpyxl import Workbook

    comp = tmp_path / "comp.xlsx"
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Feldbezeichnungen"
    ws.append(["Landtagswahl 2022 in Testland"])
    ws.append(["Wahlkreis", "D1", "D2"])
    ws.append(["1", "CDU", "SPD"])
    wb.save(comp)

    sh_csv = tmp_path / "sh_merged.csv"
    sh_csv.write_text(
        "Wahlkreis;Wahlbezirk;Wahlbezirksart;Ausbleibend;Ausgezaehlt abweichend Gebiet;"
        "Ausgezaehlt abweichend AGS;Wahlberechtigte gesamt (A);Waehlende gesamt (B);"
        "Stimmen ungueltige (C);Stimmen gueltige (D);D1;D2\n"
        f"1;59016001;STIMMBEZIRK;J;002;{h.invented_ars};0;0;0;0;0;0\n"
        "1;59016002;STIMMBEZIRK;;;;400;250;2;248;148;100\n"
        "1;59016003;STIMMBEZIRK;;;;200;120;0;120;70;50\n",
        encoding="utf-8",
    )
    sh_reading = read_wahlen_sh_csv(sh_csv, companion=comp, key=h.invented_ars, state_prefix="031")
    sh_merged = [n for n in sh_reading.notes if n.code == "merged_ballot_box"]
    assert len(sh_merged) == 1
    assert sh_merged[0].partner_area == h.invented_ars
    assert sh_merged[0].partner_number == "002"
    sh_input = reading_to_election_input(
        sh_reading,
        slug="landtagswahl-2022",
        kind="state",
        election_date=date(2022, 5, 8),
        round_no=1,
        title=BilingualText("Landtagswahl 2022", "State election 2022"),
        sources=(h.make_source("sh-2022"),),
    )
    assert inspect_anomalies(sh_input.notes, sh_input.units) == inspect_anomalies(
        _rewrite_note_messages(sh_input.notes), sh_input.units
    )


def test_rewriting_reference_note_messages_keeps_identical_reasons_and_splits(
    tmp_path: Path,
) -> None:
    """Changing the English wording of ballots_voters_mismatch and municipality_level_mixed_postal notes keeps identical outputs."""
    first_hdr = (
        "Wahlkreis;Land;Regierungsbezirk;Kreis;Gemeinde;Wahlbezirk;Bezirksart;"
        "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;CDU;SPD"
    )
    first_csv = "\n".join(
        [
            "Bundestagswahl 1998 (Erststimmen)",
            first_hdr,
            # voters=150, invalid=5, valid=135 -> -10 ballots short of voters
            "1;91;0;01;001;000;0;200;150;5;135;80;55",
        ]
    )
    second_csv = "\n".join(
        [
            "Bundestagswahl 1998 (Zweitstimmen)",
            first_hdr,
            "1;91;0;01;001;001;0;200;100;0;100;60;40",
            "1;91;0;01;001;901;5;0;50;0;50;30;20",
        ]
    )
    zp = tmp_path / "btw98_notes.zip"
    with zipfile.ZipFile(zp, "w") as zf:
        zf.writestr("BTW98_Erststimmen_Gemeinden.csv", first_csv.encode("utf-8"))
        zf.writestr("BTW98_Zweitstimmen_Wahlbezirke.csv", second_csv.encode("utf-8"))

    totals = total_federal_zip(zp)
    assert area_totals_from_dict(area_totals_to_dict(totals)) == totals

    mm = [n for n in totals.notes if n.code == "ballots_voters_mismatch"]
    assert len(mm) == 1
    assert mm[0].amount == -10
    assert mm[0].contest == "first_vote"

    mp = [n for n in totals.notes if n.code == "municipality_level_mixed_postal"]
    assert len(mp) == 1
    assert mp[0].contest == "first_vote"

    ref_in = area_totals_to_reference_input(
        totals,
        area=load_reference_registry().country,
        election_kind="federal",
        election_date=date(1998, 9, 27),
        round_no=1,
        source_key="bwl-1998",
        reader="federal_zip_totals 0.1.0",
    )
    rewritten_notes = _rewrite_note_messages(ref_in.notes)
    assert ballots_voters_mismatch_reason(ref_in.notes) == ballots_voters_mismatch_reason(
        rewritten_notes
    )
    assert mixed_postal_contests(
        ref_in.notes, all_contests=("first_vote", "second_vote")
    ) == mixed_postal_contests(rewritten_notes, all_contests=("first_vote", "second_vote"))
    assert mixed_postal_contests(
        rewritten_notes, all_contests=("first_vote", "second_vote")
    ) == frozenset({"first_vote"})


def test_older_notes_without_structured_fields_stay_readable_and_safe(
    tmp_path: Path,
    helpers: Any,
    fake_wahlen_conn_factory: Any,
) -> None:
    """Older v1 AreaTotals JSON and pre-0047 database rows without note fields stay readable and fail safe."""
    # 1. Older AreaTotals v1 JSON without the 4 note keys decodes cleanly.
    zp = tmp_path / "btw_v1.zip"
    helpers.write_federal_zip(
        zp,
        csv_member="btw21_wbz_ergebnisse.csv",
        csv_text=(
            "Bundestagswahl 2021\n"
            "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;"
            "Wahlbezirk;Bezirksart;Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;CDU;SPD\n"
            "52;03;1;59;0016;016;001;0;200;100;2;98;60;38\n"
        ),
    )
    totals = total_federal_zip(zp)
    v1_dict = area_totals_to_dict(totals)
    v1_dict["schema_version"] = 1
    v1_dict["notes"] = [
        {"code": "ballots_voters_mismatch", "message": "legacy text only", "source_ref": "x:1"}
    ]
    decoded = area_totals_from_dict(v1_dict)
    assert decoded.notes[0].amount is None
    assert decoded.notes[0].contest is None

    # 2. Fresh merged_ballot_box note whose receiving district number carries a separator
    #    (such as "002/1") withholds comparison only for the merged pair, not every ballot box.
    def _bb_unit(number: str, ref: str) -> UnitRow:
        return UnitRow(
            area_key="031590016016",
            number=number,
            printed_name=f"District {number}",
            kind="ballot_box",
            postal_mode="separate",
            source_ref=ref,
            contests=(),
        )

    sep_merged = NoteRow(
        code="merged_ballot_box",
        message="Ballot box 001 (code 12) was counted in 002/1 (031590016016)",
        source_ref="btw.csv:line 2",
        partner_area="031590016016",
        partner_number="002/1",
    )
    units_sep = (
        _bb_unit("001", "btw.csv:line 2"),
        _bb_unit("002/1", "btw.csv:line 3"),
        _bb_unit("003", "btw.csv:line 4"),
    )
    anomalies_sep = inspect_anomalies((sep_merged,), units_sep)
    assert anomalies_sep.counted_with_other_all_ballot_boxes is False
    assert anomalies_sep.counted_with_other_refs == frozenset({"btw.csv:line 2", "btw.csv:line 3"})
    assert anomalies_sep.unit_counted_with_other("btw.csv:line 4") is False

    # 3. Pre-0047 database rows (dict lacking the 4 columns) stay readable via DB readers.
    conn = fake_wahlen_conn_factory()
    conn.sources["s1"] = {
        "id": "s1",
        "publisher": "Pub",
        "title": "T",
        "address": "https://example.invalid",
    }
    conn.documents.append(
        {
            "id": 1,
            "source_id": "s1",
            "title": "Doc",
            "official_url": "https://example.invalid/doc.zip",
            "filename": "doc.zip",
            "sha256": "a" * 64,
            "fetched_at": date(2026, 12, 25),
        }
    )
    conn.elections.append(
        {
            "id": 1,
            "area_id": 1,
            "slug": "bundestagswahl-2021",
            "kind": "federal",
            "election_date": date(2021, 9, 26),
            "round": 1,
            "title": "Bundestagswahl 2021",
            "title_en": "Federal election 2021",
            "note_de": None,
            "note_en": None,
        }
    )
    conn.loads.append(
        {
            "id": 1,
            "election_id": 1,
            "document_id": 1,
            "source_key": "src-1",
            "role": "primary",
            "result_status": "final",
            "channel": "official",
            "licence": None,
            "reference_error": None,
        }
    )
    conn.notes.append(
        {
            "id": 1,
            "load_id": 1,
            "position": 1,
            "code": "merged_ballot_box",
            "message": "legacy row without structured columns",
            "source_ref": "x:2",
        }
    )
    with conn.cursor() as cur:
        el_back = read_load_as_election_input(cur, load_id=1)
    assert el_back.notes == (
        NoteRow(
            code="merged_ballot_box",
            message="legacy row without structured columns",
            source_ref="x:2",
        ),
    )

    conn.reference_loads.append(
        {
            "id": 1,
            "election_kind": "federal",
            "election_date": date(2021, 9, 26),
            "round": 1,
            "area_level": "country",
            "area_key": "000000000000",
            "area_name_de": "Deutschland",
            "area_name_en": "Germany",
            "document_id": 1,
            "source_key": "src-1",
            "sha256": "a" * 64,
            "reader": "federal_zip_totals 0.1.0",
            "result_status": "final",
            "is_current": True,
        }
    )
    conn.reference_notes.append(
        {
            "id": 1,
            "reference_load_id": 1,
            "position": 1,
            "code": "ballots_voters_mismatch",
            "message": "legacy ref note",
            "source_ref": "x:3",
        }
    )
    with conn.cursor() as cur:
        ref_back = read_reference_load(cur, reference_load_id=1)
    assert ref_back.notes == (
        NoteRow(code="ballots_voters_mismatch", message="legacy ref note", source_ref="x:3"),
    )


def test_wahlen_note_modules_contain_no_regex_or_message_text_parsing() -> None:
    """Neither ``anomalies.py`` nor ``_references_notes.py`` imports ``re`` or reads ``.message``."""
    wahlen_src = REPO_ROOT / "packages" / "wahlen" / "src" / "wahlen"
    for filename in ("anomalies.py", "_references_notes.py"):
        source = (wahlen_src / filename).read_text(encoding="utf-8")
        tree = ast.parse(source, filename=filename)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name != "re", f"{filename}:{node.lineno} must not import re"
            elif isinstance(node, ast.ImportFrom):
                assert node.module != "re", f"{filename}:{node.lineno} must not import from re"
            elif isinstance(node, ast.Attribute):
                assert node.attr != "message", (
                    f"{filename}:{node.lineno} must not inspect note.message"
                )
