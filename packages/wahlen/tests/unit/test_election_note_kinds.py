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
    assert decls[0].note.kind == "reading"
    assert decls[0].sources[0].meta.note is not None
    assert decls[0].sources[0].meta.note.kind == "provenance"
    assert decls[0].sources[0].meta.to_dict()["note"] == {
        "de": "Quellhinweis.",
        "en": "Source note.",
    }
    assert decls[1].note is not None
    assert decls[1].note.kind == "provenance"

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
    assert parsed.additions[0].note.kind == "provenance"
    assert parsed.additions[1].note is not None
    assert parsed.additions[1].note.kind == "reading"
    assert parsed.source_additions[0].note is not None
    assert parsed.source_additions[0].note.kind == "provenance"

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
    assert mixed_note.kind == "provenance"


def test_db_readback_preserves_declared_provenance_note_kind(
    invented_municipality: object,
    tmp_path: Path,
) -> None:
    """Release DB read-back preserves an election note's declared ``kind`` into frozen api/."""
    import importlib.util
    import json
    import sys
    from dataclasses import replace
    from datetime import UTC, datetime

    from malenter.instance import load_instance
    from wahlen.instance import load_elections_instance
    from wahlen.load import load_election_input
    from wahlen.release import release

    bundle: object = invented_municipality
    # Load FakeWahlenReleaseConn without polluting sys.path.
    fake_path = Path(__file__).resolve().parents[1] / "fake_wahlen_release_db.py"
    spec = importlib.util.spec_from_file_location("_wahlen_fake_release_db_note_kind", fake_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)

    instance_dir: Path = getattr(bundle, "instance_dir")  # noqa: B009
    catalogue_dir: Path = getattr(bundle, "catalogue_dir")  # noqa: B009
    council: ElectionInput = getattr(bundle, "council")  # noqa: B009
    publisher_source = getattr(bundle, "publisher_source")  # noqa: B009

    sources_toml = instance_dir / "elections" / "sources.toml"
    raw = sources_toml.read_text(encoding="utf-8")
    marker = f'slug = "{council.slug}"'
    idx = raw.index(marker)
    block_start = raw.rindex("[[election]]", 0, idx)
    grw_block = raw[block_start:]
    note_line = (
        'note = { de = "Aus dem gedruckten Bericht gelesen.", '
        'en = "Read from the printed report.", kind = "provenance" }\n'
    )
    first_src = grw_block.index("[[election.source]]")
    grw_block = grw_block[:first_src] + note_line + grw_block[first_src:]
    sources_toml.write_text(grw_block, encoding="utf-8")

    cfg = load_elections_instance(instance_dir, catalogue_dir=catalogue_dir)
    decl = cfg.elections[0]
    assert decl.note is not None and decl.note.kind == "provenance"
    src_decl = decl.sources[0]

    conn = mod.FakeWahlenReleaseConn()
    conn.register_dataset("wahlen", "CC-BY-4.0")
    grw_input = replace(council, reader_notes=(decl.note,), sources=(src_decl.meta,))
    res = load_election_input(
        conn,
        grw_input,
        cfg=cfg,
        publisher_source=publisher_source,
        source_decl=src_decl,
        filename="grw21.xlsx",
        sha256=src_decl.meta.sha256,
        file_bytes=2048,
        fetched_at="2026-12-25",
    )
    assert res.action == "inserted"

    out_dir = tmp_path / "release_out"
    rel = release(
        conn,
        load_instance(instance_dir),
        out_dir=out_dir,
        released_by="Test",
        released_at=datetime(2026, 12, 25, 12, 0, tzinfo=UTC),
        catalogue_dir=catalogue_dir,
    )
    assert rel.out_dir is not None
    detail_path = (
        rel.out_dir
        / "api"
        / "v1"
        / "elections"
        / cfg.area.ars
        / "elections"
        / f"{council.slug}.json"
    )
    detail = json.loads(detail_path.read_text(encoding="utf-8"))
    assert detail["notes"] == [
        {
            "kind": "provenance",
            "de": "Aus dem gedruckten Bericht gelesen.",
            "en": "Read from the printed report.",
        }
    ]


def test_election_note_requires_explicit_kind_and_all_note_constants_declare_expected_kinds() -> (
    None
):
    """``ElectionNote`` has no silent default ``kind``, and every note constant declares its kind."""
    from wahlen import _anomaly_texts
    from wahlen.model import ElectionNote
    from wahlen.prepare import READER_NOTE_VALID_DERIVED_FROM_OPTIONS

    # Code constructing ElectionNote must pass kind explicitly (no silent default).
    with pytest.raises(TypeError):
        ElectionNote(de="Hinweis.", en="Note.")  # type: ignore[missing-argument]

    expected_anomaly_kinds: dict[str, str] = {
        "READER_NOTE_POSTAL_EXCEEDS_CARDS": "reading",
        "READER_NOTE_UNLINKED_POSTAL": "reading",
        "READER_NOTE_OTHER_MUNICIPALITY_POSTAL": "reading",
        "READER_NOTE_COLLECTS_OTHER_POSTAL": "reading",
        "READER_NOTE_INTRA_MUNICIPALITY_POSTAL_OVERFLOW": "reading",
        "READER_NOTE_MIXED_ELECTION_KINDS": "provenance",
        "READER_NOTE_POSTAL_IN_BALLOT_BOX": "reading",
        "READER_NOTE_AREA_KEY_MISMATCH": "reading",
        "READER_NOTE_UNSTATED_POSTAL_MODE": "reading",
        "READER_NOTE_INCLUDED_WITH_POSTAL": "reading",
        "READER_NOTE_MIXED_POSTAL_WITHOUT_POSTAL": "reading",
    }
    actual_names = {name for name in vars(_anomaly_texts) if name.startswith("READER_NOTE_")}
    assert actual_names == set(expected_anomaly_kinds), (
        f"Uncovered or removed anomaly note constant: {actual_names ^ set(expected_anomaly_kinds)}"
    )
    for name, expected_kind in expected_anomaly_kinds.items():
        note = getattr(_anomaly_texts, name)
        assert isinstance(note, ElectionNote), f"{name} must be ElectionNote"
        assert note.kind == expected_kind, f"{name}: expected {expected_kind!r}, got {note.kind!r}"

    assert isinstance(READER_NOTE_VALID_DERIVED_FROM_OPTIONS, ElectionNote)
    assert READER_NOTE_VALID_DERIVED_FROM_OPTIONS.kind == "valid_votes_summed"


def test_read_load_as_election_input_preserves_declared_note_kind(
    invented_municipality: object,
) -> None:
    """``read_load_as_election_input`` carries a caller's declared note ``kind`` onto ``reader_notes``."""
    import importlib.util
    import sys
    from dataclasses import replace

    from wahlen.db_read import read_load_as_election_input
    from wahlen.instance import load_elections_instance
    from wahlen.load import load_election_input
    from wahlen.model import ElectionNote

    bundle: object = invented_municipality
    fake_path = Path(__file__).resolve().parents[1] / "fake_wahlen_release_db.py"
    spec = importlib.util.spec_from_file_location("_wahlen_fake_db_read_load_kind", fake_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)

    instance_dir: Path = getattr(bundle, "instance_dir")  # noqa: B009
    catalogue_dir: Path = getattr(bundle, "catalogue_dir")  # noqa: B009
    council: ElectionInput = getattr(bundle, "council")  # noqa: B009
    publisher_source = getattr(bundle, "publisher_source")  # noqa: B009

    cfg = load_elections_instance(instance_dir, catalogue_dir=catalogue_dir)
    decl = next(d for d in cfg.elections if d.slug == council.slug)
    src_decl = decl.sources[0]
    prov_note = ElectionNote(
        de="Aus dem gedruckten Bericht gelesen.",
        en="Read from the printed report.",
        kind="provenance",
    )

    conn = mod.FakeWahlenReleaseConn()
    conn.register_dataset("wahlen", "CC-BY-4.0")
    res = load_election_input(
        conn,
        replace(council, reader_notes=(prov_note,), sources=(src_decl.meta,)),
        cfg=cfg,
        publisher_source=publisher_source,
        source_decl=src_decl,
        filename="grw21.xlsx",
        sha256=src_decl.meta.sha256,
        file_bytes=2048,
        fetched_at="2026-12-25",
    )
    assert res.load_id is not None

    with conn.cursor() as cur:
        read_back = read_load_as_election_input(
            cur,
            load_id=res.load_id,
            election_note_kind="provenance",
        )
    assert read_back.reader_notes == (prov_note,)
