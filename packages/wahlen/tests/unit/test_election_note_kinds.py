"""Unit tests for ``ElectionDetail.notes[].kind`` and TOML note ``kind`` validation."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from malenter.instance import AreaConfig, InstanceConfigError
from wahlen._instance_sources_parse import parse_instance_sources_file
from wahlen._sources_parse import parse_catalogue_elections_file
from wahlen.anomalies import inspect_anomalies
from wahlen.answers import get_election
from wahlen.model import (
    BilingualText,
    ContestRow,
    ElectionInput,
    NoteRow,
    OptionRow,
    ReleaseMeta,
    SourceMeta,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)
from wahlen.parties import load_party_registry
from wahlen.places import PlacesConfig, UnresolvedElection
from wahlen.prepare import prepare_wahlen_data

pytestmark = pytest.mark.unit

_SHA = "a" * 64


def _base_source_block(sid: str = "s1") -> str:
    return f"""
id = "{sid}"
format = "federal_zip"
file = "btw.zip"
publisher = "Amt"
title = "Test"
official_url = "https://example.invalid/btw.zip"
sha256 = "{_SHA}"
retrieved_on = 2026-12-25
licence = "DL-DE-BY-2.0"
channel = "official"
role = "primary"
"""


def test_toml_note_kinds_defaults_and_refusals(tmp_path: Path) -> None:
    """TOML notes accept optional ``kind`` with documented defaults and refuse unknown kinds."""
    # 1. [[election]] default kind is "reading"; explicit "provenance" is preserved; source default is "provenance".
    cat_path = tmp_path / "elections_federal.toml"
    cat_path.write_text(
        f"""
[[election]]
slug = "bundestagswahl-2021"
kind = "federal"
date = 2021-09-26
title = {{ de = "Bundestagswahl 2021", en = "Federal election 2021" }}
note = {{ de = "Hinweis lesen.", en = "Reading note." }}
[[election.source]]
{_base_source_block("s-2021")}
note = {{ de = "Quellhinweis.", en = "Source note." }}

[[election]]
slug = "bundestagswahl-2025"
kind = "federal"
date = 2025-02-23
title = {{ de = "Bundestagswahl 2025", en = "Federal election 2025" }}
note = {{ de = "Aus Bericht.", en = "From report.", kind = "provenance" }}
[[election.source]]
{_base_source_block("s-2025")}
note = {{ de = "Quellhinweis.", en = "Source note.", kind = "provenance" }}
""",
        encoding="utf-8",
    )
    decls = parse_catalogue_elections_file(cat_path)
    assert decls[0].note is not None
    assert decls[0].note.kind == "reading"  # type: ignore[attr-defined]
    assert decls[0].sources[0].meta.note is not None
    assert decls[0].sources[0].meta.note.kind == "provenance"  # type: ignore[attr-defined]
    assert decls[0].sources[0].meta.to_dict()["note"] == {
        "de": "Quellhinweis.",
        "en": "Source note.",
    }
    assert decls[1].note is not None
    assert decls[1].note.kind == "provenance"  # type: ignore[attr-defined]

    # 2. [[addition]] and [[source_addition]] accept optional kind with defaults.
    inst_path = tmp_path / "sources.toml"
    inst_path.write_text(
        """
[[addition]]
slug = "bundestagswahl-2021"
note = { de = "Aus dem gedruckten Bericht.", en = "From the printed report.", kind = "provenance" }

[[addition]]
slug = "bundestagswahl-2025"
note = { de = "Anteil der Gemeinde.", en = "Municipality share." }

[[source_addition]]
id = "s-2021"
note = { de = "Kopie geprüft.", en = "Copy checked." }
""",
        encoding="utf-8",
    )
    parsed = parse_instance_sources_file(inst_path)
    assert parsed.additions[0].note is not None
    assert parsed.additions[0].note.kind == "provenance"  # type: ignore[attr-defined]
    assert parsed.additions[1].note is not None
    assert parsed.additions[1].note.kind == "reading"  # type: ignore[attr-defined]
    assert parsed.source_additions[0].note is not None
    assert parsed.source_additions[0].note.kind == "provenance"  # type: ignore[attr-defined]

    # 3. Unknown kind is refused with file and field in every TOML note position.
    bad_cases = [
        (
            "bad_election.toml",
            parse_catalogue_elections_file,
            "election[0].note.kind",
            f"""
[[election]]
slug = "bundestagswahl-2025"
kind = "federal"
date = 2025-02-23
title = {{ de = "Bundestagswahl 2025", en = "Federal election 2025" }}
note = {{ de = "X", en = "Y", kind = "footnote" }}
[[election.source]]
{_base_source_block("s1")}
""",
        ),
        (
            "bad_source.toml",
            parse_catalogue_elections_file,
            "election[0].source[0].note.kind",
            f"""
[[election]]
slug = "bundestagswahl-2025"
kind = "federal"
date = 2025-02-23
title = {{ de = "Bundestagswahl 2025", en = "Federal election 2025" }}
[[election.source]]
{_base_source_block("s1")}
note = {{ de = "X", en = "Y", kind = "mystery" }}
""",
        ),
        (
            "bad_addition.toml",
            parse_instance_sources_file,
            "addition[0].note.kind",
            """
[[addition]]
slug = "bundestagswahl-2025"
note = { de = "X", en = "Y", kind = "other" }
""",
        ),
        (
            "bad_source_addition.toml",
            parse_instance_sources_file,
            "source_addition[0].note.kind",
            """
[[source_addition]]
id = "s1"
note = { de = "X", en = "Y", kind = "bogus" }
""",
        ),
    ]
    for filename, parser, expected_field, body in bad_cases:
        p = tmp_path / filename
        p.write_text(body, encoding="utf-8")
        with pytest.raises(InstanceConfigError) as exc_info:
            parser(p)
        msg = str(exc_info.value)
        assert filename in msg, f"Expected filename {filename!r} in {msg!r}"
        assert expected_field in msg, f"Expected field {expected_field!r} in {msg!r}"


def test_code_written_election_notes_carry_expected_kinds() -> None:
    """Generated valid-votes-summed, anomaly, county-default and continuation notes set ``kind``."""
    area = AreaConfig(ars="031590016016", name="Musterhausen", level="municipality")
    src = SourceMeta(
        id="src-1",
        publisher="Amt",
        title="Test",
        official_url="https://example.invalid/test.csv",
        sha256=_SHA,
        retrieved_on=date(2026, 12, 25),
        licence="DL-DE-BY-2.0",
        channel="official",
        role="primary",
    )
    opts = (
        OptionRow(1, "list", "CDU", "CDU", "CDU"),
        OptionRow(2, "list", "SPD", "SPD", "SPD"),
    )
    contest = ContestRow(kind="single", position=1, options=opts)
    # District council election with valid=None (derived from options) and unstated postal mode.
    unit = UnitRow(
        area_key=area.ars,
        number="001",
        printed_name="Wahlbezirk 1",
        kind="ballot_box",
        postal_mode=None,
        source_ref="row 1",
        contests=(
            UnitContestRow(
                contest_kind="single",
                contest_position=1,
                turnout=TurnoutRow(entitled=200, voters=100, invalid=None, valid=None),
                votes=(VoteRow(1, 60), VoteRow(2, 40)),
            ),
        ),
    )
    el = ElectionInput(
        slug="kreiswahl-2023",
        kind="district_council",
        election_date=date(2023, 5, 14),
        round=1,
        title=BilingualText(de="Kreiswahl 2023", en="County council election 2023"),
        result_status="final",
        contests=(contest,),
        units=(unit,),
        printed_totals=(),
        notes=(),
        sources=(src,),
    )
    data = prepare_wahlen_data(
        release=ReleaseMeta(
            label="2026-12-25.1", released_at="2026-12-25T00:00:00Z", licence="CC-BY-4.0"
        ),
        area=area,
        elections=(el,),
        places_config=PlacesConfig(
            places=(),
            unresolved=(
                UnresolvedElection(
                    election="kreiswahl-2023",
                    reason=BilingualText(de="Ohne Zuordnung.", en="Unmapped."),
                ),
            ),
        ),
        party_registry=load_party_registry(),
    )
    detail = get_election(data, area.ars, "kreiswahl-2023")
    notes = detail.get("notes", [])
    assert len(notes) == 3
    kinds = [n["kind"] for n in notes]
    assert kinds == ["reading", "reading", "valid_votes_summed"]

    # Mixed-election-kinds anomaly note is provenance (explains source file coverage).
    mixed = inspect_anomalies(
        (NoteRow(code="mixed_election_kinds", message="combined municipal and county rows"),),
        (unit,),
    )
    mixed_notes = mixed.reader_notes()
    mixed_note = next(n for n in mixed_notes if "Wahlart" in n.de)
    assert mixed_note.kind == "provenance"  # type: ignore[attr-defined]
