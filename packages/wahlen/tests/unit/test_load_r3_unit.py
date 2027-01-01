"""Red-first unit tests for Review 3 findings (M1, L3, L4, L5, L6, L7, L8)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from malenter.load import LoadError
from wahlen.cli import _build_parser
from wahlen.db_read import freeze_from_db, read_election_inputs_from_db
from wahlen.freeze import freeze_instance
from wahlen.load import load_election_file, load_election_input
from wahlen.model import NoteRow, VoteRow, _convert_unit

pytestmark = pytest.mark.unit


def _decl_for(bundle_cfg: Any, source_id: str) -> Any:
    for decl in bundle_cfg.elections:
        for src in decl.sources:
            if src.meta.id == source_id:
                return src
    raise AssertionError(f"Source {source_id!r} not found")


def test_r3_m1_reloading_with_updated_retrieved_on_updates_db_and_freeze(
    invented_municipality: Any,
    fake_wahlen_conn_factory: Any,
) -> None:
    """M1: moving retrieved_on and --fetched-at on an unchanged file updates core.document."""
    bundle = invented_municipality
    d1 = _decl_for(bundle.cfg, "ni-bm-2024-r1")
    conn = fake_wahlen_conn_factory()

    r1 = load_election_input(
        conn,
        bundle.mayor_round1,
        cfg=bundle.cfg,
        publisher_source=bundle.publisher_source,
        source_decl=d1,
        filename="bm24_r1.xlsx",
        sha256=d1.meta.sha256,
        file_bytes=1024,
        fetched_at="2026-12-25",
    )
    assert r1.action == "inserted"

    new_date = date(2027, 1, 10)
    d1_new = replace(d1, meta=replace(d1.meta, retrieved_on=new_date))
    in_new = replace(bundle.mayor_round1, sources=(d1_new.meta,))
    r2 = load_election_input(
        conn,
        in_new,
        cfg=bundle.cfg,
        publisher_source=bundle.publisher_source,
        source_decl=d1_new,
        filename="bm24_r1.xlsx",
        sha256=d1.meta.sha256,
        file_bytes=1024,
        fetched_at="2027-01-10",
    )
    assert (r2.action, r2.load_id, r2.version) == ("unchanged", r1.load_id, 1)
    loaded = read_election_inputs_from_db(conn, ars=bundle.ars)
    assert loaded[0].sources[0].retrieved_on == new_date


def test_r3_l3_negative_vote_note_for_another_unit_does_not_excuse_this_unit(
    invented_municipality: Any,
    fake_wahlen_conn_factory: Any,
) -> None:
    """L3: a negative_vote_count note for unit A must not excuse a negative vote in unit B."""
    bundle = invented_municipality
    d1 = _decl_for(bundle.cfg, "ni-be-2024")
    conn = fake_wahlen_conn_factory()

    # Unit 0 has a negative_vote_count note, while unit 2 (different source_ref) has votes=-2.
    u0_ref = bundle.referendum_primary.units[0].source_ref
    u2 = bundle.referendum_primary.units[2]
    neg_u2 = replace(
        u2,
        contests=(
            replace(
                u2.contests[0],
                votes=(VoteRow(1, votes=-2), VoteRow(2, votes=111)),
            ),
        ),
    )
    reading = replace(
        bundle.referendum_primary,
        units=(bundle.referendum_primary.units[0], bundle.referendum_primary.units[1], neg_u2),
        notes=(
            NoteRow(
                code="negative_vote_count",
                message="Only unit 001 has an adjustment.",
                source_ref=u0_ref,
            ),
        ),
    )
    with pytest.raises(LoadError, match=r"003.*negative_vote_count"):
        load_election_input(
            conn,
            reading,
            cfg=bundle.cfg,
            publisher_source=bundle.publisher_source,
            source_decl=d1,
            filename="be24.xlsx",
            sha256=d1.meta.sha256,
            file_bytes=2048,
            fetched_at="2026-12-25",
        )


def test_r3_l4_fetched_at_with_tz_offset_crossing_utc_midnight_is_refused(
    invented_municipality: Any,
    fake_wahlen_conn_factory: Any,
) -> None:
    """L4: 2026-12-25T00:30:00+01:00 resolves to UTC 2026-12-24 and must be refused."""
    bundle = invented_municipality
    d1 = _decl_for(bundle.cfg, "ni-bm-2024-r1")
    conn = fake_wahlen_conn_factory()

    with pytest.raises(LoadError, match=r"2026-12-24.*2026-12-25"):
        load_election_input(
            conn,
            bundle.mayor_round1,
            cfg=bundle.cfg,
            publisher_source=bundle.publisher_source,
            source_decl=d1,
            filename="bm24_r1.xlsx",
            sha256=d1.meta.sha256,
            file_bytes=1024,
            fetched_at="2026-12-25T00:30:00+01:00",
        )


def test_r3_l5_removed_source_retired_on_reload_and_excluded_from_declared_read(
    invented_municipality: Any,
    fake_wahlen_conn_factory: Any,
) -> None:
    """L5: dropping a second_source from elections/sources.toml retires it on reload and excludes it."""
    bundle = invented_municipality
    prim_decl = _decl_for(bundle.cfg, "ni-be-2024")
    sec_decl = _decl_for(bundle.cfg, "ni-be-2024-second")
    conn = fake_wahlen_conn_factory()

    load_election_input(
        conn,
        bundle.referendum_primary,
        cfg=bundle.cfg,
        publisher_source=bundle.publisher_source,
        source_decl=prim_decl,
        filename="be24.xlsx",
        sha256=prim_decl.meta.sha256,
        file_bytes=2048,
        fetched_at="2026-12-25",
    )
    load_election_input(
        conn,
        bundle.referendum_second,
        cfg=bundle.cfg,
        publisher_source=bundle.publisher_source,
        source_decl=sec_decl,
        filename="be24_second.xlsx",
        sha256=sec_decl.meta.sha256,
        file_bytes=1024,
        fetched_at="2026-12-25",
    )

    # Even before reload, read-back with explicit declared source_order excludes removed sources.
    filtered = read_election_inputs_from_db(
        conn,
        ars=bundle.ars,
        source_order={"buergerentscheid-2024": ("ni-be-2024",)},
    )
    assert [s.id for s in filtered[0].sources] == ["ni-be-2024"]
    assert filtered[0].second_sources == ()

    # Drop ni-be-2024-second from cfg and reload primary -> old second_source loses is_current.
    trimmed_elections = tuple(
        replace(e, sources=tuple(s for s in e.sources if s.meta.id != "ni-be-2024-second"))
        if e.slug == "buergerentscheid-2024"
        else e
        for e in bundle.cfg.elections
    )
    cfg_trimmed = replace(bundle.cfg, elections=trimmed_elections)
    load_election_input(
        conn,
        bundle.referendum_primary,
        cfg=cfg_trimmed,
        publisher_source=bundle.publisher_source,
        source_decl=prim_decl,
        filename="be24.xlsx",
        sha256=prim_decl.meta.sha256,
        file_bytes=2048,
        fetched_at="2026-12-25",
    )
    loaded = read_election_inputs_from_db(conn, ars=bundle.ars)
    assert [s.id for s in loaded[0].sources] == ["ni-be-2024"]
    assert loaded[0].second_sources == ()
    sec_rows = [ld for ld in conn.loads if ld["source_key"] == "ni-be-2024-second"]
    assert sec_rows and all(not ld["is_current"] for ld in sec_rows)


def test_r3_l6_cli_load_accepts_election_source_flag() -> None:
    """L6: python -m wahlen load accepts --election-source to disambiguate shared files."""
    parser = _build_parser()
    parsed = parser.parse_args(
        [
            "load",
            "--instance",
            "instances/malente",
            "--source",
            "wahlen_sh",
            "--fetched-at",
            "2026-12-25",
            "--election-source",
            "wsh-kw-2023",
            "shared.xlsx",
        ]
    )
    assert parsed.election_source == "wsh-kw-2023"


def test_r3_l7_convert_unit_reads_split_turnout_fields_directly() -> None:
    """L7: _convert_unit does not silently swallow missing split turnout attributes."""
    incomplete_turnout = SimpleNamespace(
        entitled=100,
        entitled_without_card=80,
        entitled_with_card=20,
        entitled_added=0,
        voters=70,
        voters_with_card=10,
        invalid=1,
        valid=69,
    )
    fake_unit = SimpleNamespace(
        area_key="031590016016",
        number="001",
        printed_name="Schule",
        kind="ballot_box",
        postal_mode="separate",
        source_ref="row 1",
        election_kind=None,
        contests=(
            SimpleNamespace(
                contest_kind="single",
                contest_position=1,
                turnout=incomplete_turnout,
                votes=(),
                seats=None,
            ),
        ),
    )
    with pytest.raises(AttributeError, match="voters_without_card"):
        _convert_unit(fake_unit)  # type: ignore[arg-type]


def test_r3_l8_invented_real_zip_file_to_db_freeze_equals_file_freeze(
    tmp_path: Path,
    helpers: Any,
    empty_catalogue: Path,
    fake_wahlen_conn_factory: Any,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """L8: real invented Lower Saxony federal ZIP through reader + loader equals file freeze."""
    _ = sandbox_worker_if_no_bwrap
    ni_ars = helpers.invented_ars
    arch_dir = tmp_path / "arch"
    zip_path = arch_dir / "bundestag-2025" / "btw25_wbz.zip"
    csv_text = (
        "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;"
        "Wahlbezirk;Bezirksart;"
        "Wahlberechtigte (A);Wahlberechtigte ohne Sperrvermerk (A1);"
        "Wahlberechtigte mit Sperrvermerk (A2);Wahlberechtigte nach § 25 Abs. 2 BWO (A3);"
        "Wählende (B);Wählende mit Wahlschein (B1);"
        "Ungültige - Erststimmen;Gültige - Erststimmen;CDU - Erststimmen;SPD - Erststimmen;"
        "Ungültige - Zweitstimmen;Gültige - Zweitstimmen;CDU - Zweitstimmen;SPD - Zweitstimmen\n"
        "53;03;1;59;0016;016;001;0;200;160;40;0;120;5;1;119;60;59;2;118;65;53\n"
        "53;03;1;59;0016;016;002;0;150;120;30;0;90;4;0;90;45;45;1;89;49;40\n"
        "53;03;1;59;0016;016;901;5;0;0;0;0;65;65;1;64;32;32;1;64;34;30\n"
    )
    sha = helpers.write_federal_zip(
        zip_path, csv_member="btw25_wbz_ergebnisse.csv", csv_text=csv_text
    )

    inst = tmp_path / "instances" / "ni_zip"
    (inst / "elections").mkdir(parents=True)
    (inst / "sources").mkdir(parents=True)
    (inst / "instance.toml").write_text(
        f'state = "NI"\n[area]\nars = "{ni_ars}"\nname = "Musterhausen"\nlevel = "municipality"\n',
        encoding="utf-8",
    )
    (inst / "sources" / "wahlen_ni.toml").write_text(
        'id = "wahlen_ni"\ndataset = "wahlen"\ntitle = "Bund NI"\n'
        'publisher = "Die Bundeswahlleiterin"\naddress = "https://example.invalid/ni"\n'
        '[load]\narchive = "ni"\norder = 100\n',
        encoding="utf-8",
    )
    (inst / "elections" / "places.toml").write_text(
        '[[place]]\nslug = "norddorf"\nname = "Norddorf"\n'
        '[[place.units]]\nelections = { from = 2020-01-01 }\nnumbers = ["001", "002"]\n'
        'evidence = { de = "Register.", en = "Register." }\n',
        encoding="utf-8",
    )
    (inst / "elections" / "sources.toml").write_text(
        f"""
[[election]]
slug = "bundestagswahl-2025"
kind = "federal"
date = 2025-02-23
round = 1
title = {{ de = "Bundestagswahl 2025", en = "Federal election 2025" }}

[[election.source]]
id = "ni-btw-2025"
archive = "ni"
format = "federal_zip"
file = "bundestag-2025/btw25_wbz.zip"
publisher = "Die Bundeswahlleiterin"
title = "BTW 2025 NI"
official_url = "https://example.invalid/btw25_wbz.zip"
sha256 = "{sha}"
retrieved_on = 2026-12-25
licence = "DL-DE-BY-2.0"
channel = "official"
role = "primary"
""".strip()
        + "\n",
        encoding="utf-8",
    )

    (inst / "elections" / "checks.toml").write_text(
        '[[accepted]]\nelection = "bundestagswahl-2025"\ncheck = "reference_official_total"\n'
        'reason = { de = "Synthetisches Testarchiv ohne bundesweite Bezirke.", '
        'en = "Synthetic test archive without nationwide districts." }\n',
        encoding="utf-8",
    )

    conn = fake_wahlen_conn_factory()
    res = load_election_file(
        conn,
        instance_dir=inst,
        source_id="wahlen_ni",
        file_path=zip_path,
        fetched_at="2026-12-25",
        catalogue_dir=empty_catalogue,
    )
    assert res.action == "inserted"

    out_files = tmp_path / "out_files"
    out_db = tmp_path / "out_db"
    f_paths = freeze_instance(
        inst,
        {"ni": arch_dir},
        out_files,
        release_label="2026-12-25.1",
        released_at="2026-12-25T00:00:00Z",
        catalogue_dir=empty_catalogue,
    )
    d_paths = freeze_from_db(
        conn,
        inst,
        out_db,
        release_label="2026-12-25.1",
        released_at="2026-12-25T00:00:00Z",
        catalogue_dir=empty_catalogue,
    )
    assert [p.relative_to(out_files) for p in f_paths] == [p.relative_to(out_db) for p in d_paths]
    for fp, dp in zip(f_paths, d_paths, strict=True):
        assert fp.read_bytes() == dp.read_bytes(), str(fp.relative_to(out_files))


def test_freeze_instance_and_freeze_from_db_share_output_writer_and_coming_notice(
    tmp_path: Path,
    helpers: Any,
    empty_catalogue: Path,
    fake_wahlen_conn_factory: Any,
    sandbox_worker_if_no_bwrap: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """File freeze and DB freeze share one freeze_prepared_data writer and emit identical files and stderr notices."""
    import wahlen.db_read as db_read_mod
    import wahlen.freeze as freeze_mod

    _ = sandbox_worker_if_no_bwrap
    ni_ars = helpers.invented_ars
    arch_dir = tmp_path / "arch"
    zip_path = arch_dir / "bundestag-2025" / "btw25_wbz.zip"
    csv_text = (
        "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;"
        "Wahlbezirk;Bezirksart;"
        "Wahlberechtigte (A);Wahlberechtigte ohne Sperrvermerk (A1);"
        "Wahlberechtigte mit Sperrvermerk (A2);Wahlberechtigte nach § 25 Abs. 2 BWO (A3);"
        "Wählende (B);Wählende mit Wahlschein (B1);"
        "Ungültige - Erststimmen;Gültige - Erststimmen;CDU - Erststimmen;SPD - Erststimmen;"
        "Ungültige - Zweitstimmen;Gültige - Zweitstimmen;CDU - Zweitstimmen;SPD - Zweitstimmen\n"
        "53;03;1;59;0016;016;001;0;200;160;40;0;120;5;1;119;60;59;2;118;65;53\n"
        "53;03;1;59;0016;016;901;5;0;0;0;0;65;65;1;64;32;32;1;64;34;30\n"
    )
    sha = helpers.write_federal_zip(
        zip_path, csv_member="btw25_wbz_ergebnisse.csv", csv_text=csv_text
    )

    inst = tmp_path / "instances" / "ni_coming"
    (inst / "elections").mkdir(parents=True)
    (inst / "sources").mkdir(parents=True)
    (inst / "instance.toml").write_text(
        f'state = "NI"\n[area]\nars = "{ni_ars}"\nname = "Musterhausen"\nlevel = "municipality"\n',
        encoding="utf-8",
    )
    (inst / "sources" / "wahlen_ni.toml").write_text(
        'id = "wahlen_ni"\ndataset = "wahlen"\ntitle = "Bund NI"\n'
        'publisher = "Die Bundeswahlleiterin"\naddress = "https://example.invalid/ni"\n'
        '[load]\narchive = "ni"\norder = 100\n',
        encoding="utf-8",
    )
    (inst / "elections" / "places.toml").write_text(
        '[[place]]\nslug = "norddorf"\nname = "Norddorf"\n'
        '[[place.units]]\nelections = { from = 2020-01-01 }\nnumbers = ["001"]\n'
        'evidence = { de = "Register.", en = "Register." }\n',
        encoding="utf-8",
    )
    (inst / "elections" / "sources.toml").write_text(
        f"""
[[election]]
slug = "bundestagswahl-2025"
kind = "federal"
date = 2025-02-23
round = 1
title = {{ de = "Bundestagswahl 2025", en = "Federal election 2025" }}

[[election.source]]
id = "ni-btw-2025"
archive = "ni"
format = "federal_zip"
file = "bundestag-2025/btw25_wbz.zip"
publisher = "Die Bundeswahlleiterin"
title = "BTW 2025 NI"
official_url = "https://example.invalid/btw25_wbz.zip"
sha256 = "{sha}"
retrieved_on = 2026-12-25
licence = "DL-DE-BY-2.0"
channel = "official"
role = "primary"
""".strip()
        + "\n",
        encoding="utf-8",
    )
    (inst / "elections" / "checks.toml").write_text(
        '[[accepted]]\nelection = "bundestagswahl-2025"\ncheck = "reference_official_total"\n'
        'reason = { de = "Synthetisches Testarchiv ohne bundesweite Bezirke.", '
        'en = "Synthetic test archive without nationwide districts." }\n',
        encoding="utf-8",
    )
    (inst / "elections" / "coming.toml").write_text(
        '[[coming]]\nkind = "mayor"\ncertainty = "fixed"\ndate = 2026-06-14\n'
        'title = { de = "Vergangene Wahl", en = "Past election" }\n'
        'when = { de = "Sonntag, 14. Juni 2026", en = "Sunday, 14 June 2026" }\n'
        'source_url = "https://example.invalid/coming"\nchecked_on = 2026-01-10\n\n'
        '[[coming]]\nkind = "state"\ncertainty = "fixed"\ndate = 2027-04-18\n'
        'title = { de = "Landtagswahl", en = "State election" }\n'
        'when = { de = "Sonntag, 18. April 2027", en = "Sunday, 18 April 2027" }\n'
        'source_url = "https://example.invalid/coming"\nchecked_on = 2026-12-25\n',
        encoding="utf-8",
    )

    conn = fake_wahlen_conn_factory()
    res = load_election_file(
        conn,
        instance_dir=inst,
        source_id="wahlen_ni",
        file_path=zip_path,
        fetched_at="2026-12-25",
        catalogue_dir=empty_catalogue,
    )
    assert res.action == "inserted"

    out_files = tmp_path / "out_files"
    out_db = tmp_path / "out_db"
    capsys.readouterr()
    f_paths = freeze_instance(
        inst,
        {"ni": arch_dir},
        out_files,
        release_label="2026-12-25.1",
        released_at="2026-12-25T00:00:00Z",
        catalogue_dir=empty_catalogue,
    )
    stderr_files = capsys.readouterr().err

    d_paths = freeze_from_db(
        conn,
        inst,
        out_db,
        release_label="2026-12-25.1",
        released_at="2026-12-25T00:00:00Z",
        catalogue_dir=empty_catalogue,
    )
    stderr_db = capsys.readouterr().err

    assert [p.relative_to(out_files) for p in f_paths] == [p.relative_to(out_db) for p in d_paths]
    for fp, dp in zip(f_paths, d_paths, strict=True):
        assert fp.read_bytes() == dp.read_bytes(), str(fp.relative_to(out_files))
    assert stderr_files.strip(), "expected omitted-coming notice on stderr"
    assert stderr_db == stderr_files
    assert getattr(db_read_mod, "freeze_prepared_data", None) is freeze_mod.freeze_prepared_data
