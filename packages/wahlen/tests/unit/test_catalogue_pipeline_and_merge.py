"""Unit tests for catalogue exclusions, dormant reporting, state-country merge, check coexistence and error paths."""

from __future__ import annotations

import hashlib
import importlib.util
import logging
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from malenter.datasets import discover_datasets
from malenter.instance import InstanceConfigError
from malenter.load import LoadError
from malenter.pipeline import build_steps, format_plan, validate_archives
from malenter.release import ReleaseError
from wahlen._release_verify import (
    verify_declared_elections_loaded,
    verify_declared_votes_per_voter,
)
from wahlen.catalogue import default_catalogue_dir
from wahlen.instance import load_elections_instance
from wahlen.load import load_election_input
from wahlen.load_source import PublisherSourceConfig, SourceHeader, load_publisher_source
from wahlen.model import (
    ContestRow,
    ElectionInput,
    OptionRow,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)
from wahlen.pipeline_sources import collect_wahlen_pipeline_sources

pytestmark = pytest.mark.unit


def _sha(tag: str) -> str:
    return hashlib.sha256(tag.encode("utf-8")).hexdigest()


def _load_fake_conn() -> type[Any]:
    path = Path(__file__).resolve().parents[1] / "fake_wahlen_release_db.py"
    spec = importlib.util.spec_from_file_location("_cat_merge_fake_db", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod.FakeWahlenReleaseConn


def _write_instance(
    inst: Path,
    *,
    ars: str,
    sources_toml: str = "",
    checks_toml: str | None = None,
) -> Path:
    (inst / "elections").mkdir(parents=True, exist_ok=True)
    (inst / "sources").mkdir(parents=True, exist_ok=True)
    (inst / "instance.toml").write_text(
        f'[area]\nars = "{ars}"\nname = "Teststadt"\nlevel = "municipality"\n\n'
        '[datasets.wahlen]\ntitle = "Wahlen"\ndescription = "Test."\n'
        'licence = "CC-BY-4.0"\ncadence = "yearly"\n',
        encoding="utf-8",
    )
    (inst / "elections" / "places.toml").write_text(
        '[[place]]\nslug = "mitte"\nname = "Mitte"\n'
        '[[place.units]]\nelections = { from = 1950-01-01 }\nnumbers = ["001"]\n'
        'evidence = { de = "Bezirk 001.", en = "District 001." }\n',
        encoding="utf-8",
    )
    if sources_toml:
        (inst / "elections" / "sources.toml").write_text(sources_toml, encoding="utf-8")
    if checks_toml is not None:
        (inst / "elections" / "checks.toml").write_text(checks_toml, encoding="utf-8")
    return inst


def _build_catalogue_with_exclusions_and_dormants(root: Path) -> Path:
    cat = root / "catalogue"
    (cat / "country" / "publishers").mkdir(parents=True)
    (cat / "states" / "91" / "publishers").mkdir(parents=True)

    (cat / "country" / "publishers" / "wahlen_bund_t.toml").write_text(
        'id = "wahlen_bund_t"\ndataset = "wahlen"\ntitle = "Bund"\n'
        'publisher = "Bundesamt"\naddress = "https://example.invalid/bund"\n'
        'licence = "DL-DE-BY-2.0"\n[load]\narchive = "bund"\norder = 80\n',
        encoding="utf-8",
    )
    (cat / "country" / "elections_federal.toml").write_text(
        '[[election]]\nslug = "bundestagswahl-1980"\nkind = "federal"\n'
        "date = 1980-10-05\nround = 1\n"
        'title = { de = "Bundestagswahl 1980", en = "Federal election 1980" }\n'
        '[[election.source]]\nid = "bund-btw-1980"\narchive = "bund"\nformat = "federal_zip"\n'
        'file = "btw80.zip"\npublisher = "Bundesamt"\ntitle = "BTW 1980"\n'
        'official_url = "https://example.invalid/btw80.zip"\n'
        f'sha256 = "{_sha("btw80")}"\nretrieved_on = 2026-12-25\n'
        'licence = "DL-DE-BY-2.0"\nchannel = "official"\nrole = "primary"\n\n'
        '[[election]]\nslug = "bundestagswahl-2025"\nkind = "federal"\n'
        "date = 2025-02-23\nround = 1\n"
        'title = { de = "Bundestagswahl 2025", en = "Federal election 2025" }\n'
        '[[election.source]]\nid = "bund-btw-2025"\narchive = "bund"\nformat = "federal_zip"\n'
        'file = "btw25.zip"\npublisher = "Bundesamt"\ntitle = "BTW 2025"\n'
        'official_url = "https://example.invalid/btw25.zip"\n'
        f'sha256 = "{_sha("btw25")}"\nretrieved_on = 2026-12-25\n'
        'licence = "DL-DE-BY-2.0"\nchannel = "official"\nrole = "primary"\n',
        encoding="utf-8",
    )

    (cat / "states" / "91" / "publishers" / "wahlen_st91.toml").write_text(
        'id = "wahlen_st91"\ndataset = "wahlen"\ntitle = "Land 91"\n'
        'publisher = "Landesamt 91"\naddress = "https://example.invalid/st91"\n'
        'licence = "DL-DE-BY-2.0"\n[load]\narchive = "st91"\norder = 90\n',
        encoding="utf-8",
    )
    (cat / "states" / "91" / "publishers" / "wahlen_hist91.toml").write_text(
        'id = "wahlen_hist91"\ndataset = "wahlen"\ntitle = "Archiv 91"\n'
        'publisher = "Landesarchiv 91"\naddress = "https://example.invalid/hist91"\n'
        'licence = "other-closed"\nterms = "Historic reports."\n'
        '[load]\narchive = "hist91"\norder = 95\n',
        encoding="utf-8",
    )
    (cat / "states" / "91" / "elections_federal.toml").write_text(
        '[[election]]\nslug = "bundestagswahl-2025"\nkind = "federal"\n'
        "date = 2025-02-23\nround = 1\n"
        'title = { de = "Bundestagswahl 2025", en = "Federal election 2025" }\n'
        '[[election.source]]\nid = "st91-btw-2025"\narchive = "st91"\nformat = "wahlen_sh_csv"\n'
        'file = "btw25_st91.csv"\ncompanion = "btw25_st91_comp.xlsx"\n'
        f'companion_sha256 = "{_sha("btw25-comp")}"\n'
        'publisher = "Landesamt 91"\ntitle = "BTW 2025 Land 91"\n'
        'official_url = "https://example.invalid/st91/btw25.csv"\n'
        f'sha256 = "{_sha("btw25-st91")}"\nretrieved_on = 2026-12-25\n'
        'licence = "DL-DE-BY-2.0"\nchannel = "official"\nrole = "second_source"\n',
        encoding="utf-8",
    )
    (cat / "states" / "91" / "elections_european.toml").write_text(
        '[[election]]\nslug = "europawahl-2004"\nkind = "european"\n'
        "date = 2004-06-13\nround = 1\n"
        'title = { de = "Europawahl 2004", en = "European election 2004" }\n'
        '[[election.source]]\nid = "st91-ew-2004"\narchive = "st91"\n'
        'format = "report_transcription"\nfile = "ew04.pdf"\n'
        'publisher = "Landesamt 91"\ntitle = "EW 2004 Bericht"\n'
        'official_url = "https://example.invalid/st91/ew04.pdf"\n'
        f'sha256 = "{_sha("ew04")}"\nretrieved_on = 2026-12-25\n'
        'licence = "other-closed"\nchannel = "transcribed"\nrole = "primary"\n',
        encoding="utf-8",
    )
    (cat / "states" / "91" / "elections_state.toml").write_text(
        '[[election]]\nslug = "landtagswahl-1975"\nkind = "state"\n'
        "date = 1975-04-13\nround = 1\n"
        'title = { de = "Landtagswahl 1975", en = "State election 1975" }\n'
        '[[election.source]]\nid = "hist91-ltw-1975"\narchive = "hist91"\n'
        'format = "report_transcription"\nfile = "ltw75.pdf"\n'
        'publisher = "Landesarchiv 91"\ntitle = "LTW 1975 Bericht"\n'
        'official_url = "https://example.invalid/hist91/ltw75.pdf"\n'
        f'sha256 = "{_sha("ltw75")}"\nretrieved_on = 2026-12-25\n'
        'licence = "other-closed"\nchannel = "transcribed"\nrole = "primary"\n',
        encoding="utf-8",
    )
    return cat


def test_pipeline_plans_excluded_and_dormant_catalogue_files_with_reasons(tmp_path: Path) -> None:
    """Excluded ([[without]] by slug/id + companions) and dormant report files pass archive check and print reasons."""
    cat = _build_catalogue_with_exclusions_and_dormants(tmp_path)
    inst = _write_instance(
        tmp_path / "muni_91",
        ars="910010001001",
        sources_toml=(
            '[[without]]\nslug = "bundestagswahl-1980"\n'
            'reason = { de = "Gemeinde 1980 noch nicht gegründet.", en = "Municipality not founded in 1980." }\n\n'
            '[[without]]\nid = "st91-btw-2025"\n'
            'reason = { de = "Zweitquelle für Test ausgelassen.", en = "Second source omitted for test." }\n'
        ),
    )

    arch_bund = tmp_path / "arch" / "bund"
    arch_st91 = tmp_path / "arch" / "st91"
    arch_hist91 = tmp_path / "arch" / "hist91"
    for d in (arch_bund, arch_st91, arch_hist91):
        d.mkdir(parents=True)
    # All files exist in the shared archives on disk, including excluded + dormant + companion!
    (arch_bund / "btw80.zip").write_bytes(b"zip80")
    (arch_bund / "btw25.zip").write_bytes(b"zip25")
    (arch_st91 / "btw25_st91.csv").write_bytes(b"csv")
    (arch_st91 / "btw25_st91_comp.xlsx").write_bytes(b"xlsx")
    (arch_st91 / "ew04.pdf").write_bytes(b"pdf04")
    (arch_hist91 / "ltw75.pdf").write_bytes(b"pdf75")
    archives = {"bund": arch_bund, "st91": arch_st91, "hist91": arch_hist91}

    wahlen_entry = discover_datasets().require("wahlen")
    specs = collect_wahlen_pipeline_sources(inst, archives, wahlen_entry, catalogue_dir=cat)

    # Every file on disk is accounted for (no ArchiveError!), even for publishers with 0 active loads.
    validate_archives(specs, archives)
    steps = build_steps(inst, specs, archives, out_dir=tmp_path / "out", released_by="test")
    plan = format_plan(steps, specs)

    assert "btw25.zip" in plan
    assert "btw80.zip" in plan and "Municipality not founded in 1980." in plan
    assert "btw25_st91.csv" in plan and "Second source omitted for test." in plan
    assert "btw25_st91_comp.xlsx" in plan
    assert "ew04.pdf" in plan
    assert "ltw75.pdf" in plan

    # Removing excluded/dormant files from disk still succeeds (never forces downloading omitted files).
    (arch_bund / "btw80.zip").unlink()
    (arch_st91 / "ew04.pdf").unlink()
    (arch_hist91 / "ltw75.pdf").unlink()
    specs_partial = collect_wahlen_pipeline_sources(inst, archives, wahlen_entry, catalogue_dir=cat)
    validate_archives(specs_partial, archives)


def test_dormant_catalogue_elections_are_reported_with_slugs_and_missing_requirement(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Loading a state-01 instance without transcriptions reports all dormant elections, slugs and what is missing."""
    inst = _write_instance(tmp_path / "fresh_sh", ars="010550032032")
    with caplog.at_level(logging.INFO, logger="wahlen.catalogue"):
        cfg = load_elections_instance(inst, catalogue_dir=default_catalogue_dir())

    dormant = getattr(cfg, "dormant_sources", None)
    assert dormant, "Expected dormant catalogue entries to be recorded on cfg.dormant_sources"
    dormant_slugs = {d.slug for d in dormant}
    assert len(dormant_slugs) == 25
    assert "landtagswahl-1954" in dormant_slugs
    assert "europawahl-2004" in dormant_slugs
    assert "bundestagswahl-1972" in dormant_slugs
    by_id = {d.source_id: d for d in dormant}
    assert by_id["sb-ltw-1954"].missing == "transcription"
    assert by_id["sn-ew-2004"].missing == "transcription"
    assert by_id["bwl-kerg-btw-1972"].missing == "primary_source"
    assert any(
        "dormant" in rec.getMessage().lower() and "landtagswahl-1954" in rec.getMessage()
        for rec in caplog.records
    )


def test_state_catalogue_entry_for_country_election_refuses_conflicting_or_extra_fields(
    tmp_path: Path,
) -> None:
    """A state catalogue entry for a country election must not silently drop votes_per_voter/title or overwrite note."""
    for tag, extra_line, expected_field in (
        (
            "vpv",
            'votes_per_voter = 2\nvotes_per_voter_source = "State statute"\n',
            "votes_per_voter",
        ),
        (
            "title",
            'title = { de = "Abweichender Titel", en = "Different title" }\n',
            "title",
        ),
        (
            "note",
            'note = { de = "Landesnotiz", en = "State note" }\n',
            "note",
        ),
    ):
        cat = tmp_path / f"cat_{tag}"
        (cat / "country").mkdir(parents=True)
        (cat / "states" / "91").mkdir(parents=True)
        (cat / "country" / "elections_federal.toml").write_text(
            '[[election]]\nslug = "bundestagswahl-2025"\nkind = "federal"\n'
            "date = 2025-02-23\nround = 1\n"
            'title = { de = "Bundestagswahl 2025", en = "Federal election 2025" }\n'
            'note = { de = "Bundesnotiz", en = "Country note" }\n'
            '[[election.source]]\nid = "bund-25"\nformat = "federal_zip"\nfile = "b.zip"\n'
            'publisher = "Bund"\ntitle = "B"\nofficial_url = "https://example.invalid/b"\n'
            f'sha256 = "{_sha("b")}"\nretrieved_on = 2026-12-25\nchannel = "official"\nrole = "primary"\n',
            encoding="utf-8",
        )
        state_title = (
            ""
            if tag == "title"
            else 'title = { de = "Bundestagswahl 2025", en = "Federal election 2025" }\n'
        )
        (cat / "states" / "91" / "elections_federal.toml").write_text(
            '[[election]]\nslug = "bundestagswahl-2025"\nkind = "federal"\n'
            "date = 2025-02-23\nround = 1\n"
            f"{state_title}{extra_line}"
            '[[election.source]]\nid = "st91-25"\nformat = "state_workbook"\nfile = "s.xlsx"\n'
            'publisher = "Land"\ntitle = "S"\nofficial_url = "https://example.invalid/s"\n'
            f'sha256 = "{_sha("s")}"\nretrieved_on = 2026-12-25\nchannel = "official"\nrole = "second_source"\n',
            encoding="utf-8",
        )
        inst = _write_instance(tmp_path / f"inst_{tag}", ars="910010001001")
        with pytest.raises(
            InstanceConfigError,
            match=rf"elections_federal\.toml.*bundestagswahl-2025.*{expected_field}",
        ):
            load_elections_instance(inst, catalogue_dir=cat)


def test_instance_acceptance_coexists_with_catalogue_acceptance_on_distinct_units(
    tmp_path: Path,
) -> None:
    """Shared and instance accepted differences for one (election, check) merge on distinct units and refuse overlaps."""
    cat = _build_catalogue_with_exclusions_and_dormants(tmp_path)
    (cat / "country" / "checks.toml").write_text(
        '[[accepted]]\nelection = "bundestagswahl-2025"\ncheck = "second_source"\n'
        'reason = { de = "Bund-Abweichung.", en = "Country difference." }\n'
        '[[accepted.difference]]\nunit = "000000000000"\ncontest = "second_vote"\n'
        'field = "cdu"\nprimary = 100\nsecond = 101\n',
        encoding="utf-8",
    )
    inst_ok = _write_instance(
        tmp_path / "coexist_ok",
        ars="920010001001",
        checks_toml=(
            '[[accepted]]\nelection = "bundestagswahl-2025"\ncheck = "second_source"\n'
            'reason = { de = "Lokale Abweichung Bezirk 1.", en = "Local difference unit 1." }\n'
            '[[accepted.difference]]\nunit = "unit 1"\ncontest = "second_vote"\n'
            'field = "spd"\nprimary = 50\nsecond = 51\n'
        ),
    )
    cfg = load_elections_instance(inst_ok, catalogue_dir=cat)
    assert len(cfg.accepted_checks) == 1
    acc = cfg.accepted_checks[0]
    assert {(d.unit, d.contest, d.field) for d in acc.differences} == {
        ("000000000000", "second_vote", "cdu"),
        ("unit 1", "second_vote", "spd"),
    }
    assert "Country difference." in acc.reason.en and "Local difference unit 1." in acc.reason.en

    inst_overlap = _write_instance(
        tmp_path / "coexist_overlap",
        ars="920010001001",
        checks_toml=(
            '[[accepted]]\nelection = "bundestagswahl-2025"\ncheck = "second_source"\n'
            'reason = { de = "Kollision.", en = "Overlap." }\n'
            '[[accepted.difference]]\nunit = "000000000000"\ncontest = "second_vote"\n'
            'field = "cdu"\nprimary = 100\nsecond = 102\n'
        ),
    )
    with pytest.raises(InstanceConfigError, match=r"checks\.toml.*bundestagswahl-2025"):
        load_elections_instance(inst_overlap, catalogue_dir=cat)


def test_catalogue_error_messages_name_catalogue_file_not_instance_sources_toml(
    tmp_path: Path,
) -> None:
    """Loader, verifier and merge errors for catalogue entries name the catalogue file, not elections/sources.toml."""
    cat = _build_catalogue_with_exclusions_and_dormants(tmp_path)
    inst = _write_instance(tmp_path / "err_muni", ars="920010001001")
    cfg = load_elections_instance(inst, catalogue_dir=cat)
    decl = next(e for e in cfg.elections if e.slug == "bundestagswahl-2025")
    src = decl.sources[0]
    pub = load_publisher_source(inst, "wahlen_bund_t", catalogue_dir=cat)

    sample_in = ElectionInput(
        slug=decl.slug,
        kind=decl.kind,
        election_date=decl.election_date,
        round=decl.round,
        title=decl.title,
        result_status="final",
        contests=(
            ContestRow(
                "second_vote",
                1,
                (OptionRow(1, "list", "CDU", "CDU", "CDU"),),
                votes_per_voter=2,
            ),
        ),
        units=(
            UnitRow(
                area_key=cfg.area.ars,
                number="001",
                printed_name="Mitte",
                kind="ballot_box",
                postal_mode="included",
                source_ref="btw25.csv:2",
                contests=(
                    UnitContestRow(
                        "second_vote",
                        1,
                        TurnoutRow(entitled=100, voters=50, invalid=0, valid=50),
                        (VoteRow(1, 50),),
                    ),
                ),
            ),
        ),
        printed_totals=(),
        notes=(),
        sources=(src.meta,),
    )
    conn = _load_fake_conn()()
    conn.register_dataset("wahlen", "CC-BY-4.0")

    # 1. load.py fetched_at mismatch names elections_federal.toml (catalogue), not elections/sources.toml.
    with pytest.raises(LoadError) as exc_dt:
        load_election_input(
            conn,
            sample_in,
            cfg=cfg,
            publisher_source=pub,
            source_decl=src,
            filename="btw25.zip",
            sha256=src.meta.sha256,
            file_bytes=1024,
            fetched_at="2026-12-20",
        )
    assert "elections_federal.toml" in str(exc_dt.value)
    assert "elections/sources.toml" not in str(exc_dt.value)

    # 2. load.py publisher mismatch names elections_federal.toml, not elections/sources.toml.
    wrong_pub = PublisherSourceConfig(
        toml_path=pub.toml_path,
        header=SourceHeader(pub.id, pub.title, "Other Office", pub.address, pub.licence, pub.terms),
    )
    with pytest.raises(LoadError) as exc_pub:
        load_election_input(
            conn,
            sample_in,
            cfg=cfg,
            publisher_source=wrong_pub,
            source_decl=src,
            filename="btw25.zip",
            sha256=src.meta.sha256,
            file_bytes=1024,
            fetched_at="2026-12-25",
        )
    assert "elections_federal.toml" in str(exc_pub.value)
    assert "elections/sources.toml" not in str(exc_pub.value)

    # 3. _release_verify.py outdated election and votes_per_voter name elections_federal.toml.
    stale_row = (
        cfg.area.ars,
        decl.slug,
        decl.kind,
        decl.election_date,
        decl.round,
        "Old German Title",
        decl.title.en,
        None,
        None,
        "final",
        "districts",
        None,
        None,
    )
    with pytest.raises(ReleaseError) as exc_el:
        verify_declared_elections_loaded(cfg=cfg, loaded_elections=(stale_row,))
    assert "elections_federal.toml" in str(exc_el.value)
    assert "elections/sources.toml" not in str(exc_el.value)

    cfg_vpv = replace(cfg, elections=(replace(decl, votes_per_voter=1),))
    with pytest.raises(ReleaseError) as exc_vpv:
        verify_declared_votes_per_voter(cfg=cfg_vpv, inputs=(sample_in,))
    assert "elections_federal.toml" in str(exc_vpv.value)
    assert "elections/sources.toml" not in str(exc_vpv.value)


def test_pipeline_plan_names_dormant_files_when_archive_not_configured_and_lists_all_shared_slugs(
    tmp_path: Path,
) -> None:
    """Dormant files appear in --plan even when their archive is omitted, naming every election on a shared PDF."""
    cat = _build_catalogue_with_exclusions_and_dormants(tmp_path)
    # Add a second dormant election sharing the exact same PDF (ltw75.pdf) in archive 'hist91'.
    (cat / "states" / "91" / "elections_municipal.toml").write_text(
        '[[election]]\nslug = "gemeindewahl-1975"\nkind = "municipal_council"\n'
        "date = 1975-04-13\nround = 1\n"
        'title = { de = "Gemeindewahl 1975", en = "Municipal election 1975" }\n'
        '[[election.source]]\nid = "hist91-gw-1975"\narchive = "hist91"\n'
        'format = "report_transcription"\nfile = "ltw75.pdf"\n'
        'publisher = "Landesarchiv 91"\ntitle = "GW 1975 Bericht"\n'
        'official_url = "https://example.invalid/hist91/ltw75.pdf"\n'
        f'sha256 = "{_sha("ltw75")}"\nretrieved_on = 2026-12-25\n'
        'licence = "other-closed"\nchannel = "transcribed"\nrole = "primary"\n',
        encoding="utf-8",
    )
    inst = _write_instance(tmp_path / "muni_no_hist", ars="910010001001")

    arch_bund = tmp_path / "arch" / "bund"
    arch_st91 = tmp_path / "arch" / "st91"
    for d in (arch_bund, arch_st91):
        d.mkdir(parents=True)
    (arch_bund / "btw80.zip").write_bytes(b"zip80")
    (arch_bund / "btw25.zip").write_bytes(b"zip25")
    (arch_st91 / "btw25_st91.csv").write_bytes(b"csv")
    (arch_st91 / "btw25_st91_comp.xlsx").write_bytes(b"xlsx")
    (arch_st91 / "ew04.pdf").write_bytes(b"pdf04")

    # Deliberately omit 'hist91' from archives: it must NOT become mandatory, yet --plan must name both slugs.
    archives_without_hist = {"bund": arch_bund, "st91": arch_st91}
    wahlen_entry = discover_datasets().require("wahlen")
    specs = collect_wahlen_pipeline_sources(
        inst, archives_without_hist, wahlen_entry, catalogue_dir=cat
    )
    validate_archives(specs, archives_without_hist)
    steps = build_steps(
        inst, specs, archives_without_hist, out_dir=tmp_path / "out", released_by="test"
    )
    plan = format_plan(steps, specs)

    assert "ltw75.pdf" in plan
    assert "landtagswahl-1975" in plan
    assert "gemeindewahl-1975" in plan
    assert "not configured" in plan.lower()

    # Also with 'hist91' configured on disk, both elections sharing ltw75.pdf must be named.
    arch_hist91 = tmp_path / "arch" / "hist91"
    arch_hist91.mkdir(parents=True)
    (arch_hist91 / "ltw75.pdf").write_bytes(b"pdf75")
    archives_all = {**archives_without_hist, "hist91": arch_hist91}
    specs_all = collect_wahlen_pipeline_sources(inst, archives_all, wahlen_entry, catalogue_dir=cat)
    validate_archives(specs_all, archives_all)
    steps_all = build_steps(
        inst, specs_all, archives_all, out_dir=tmp_path / "out2", released_by="t"
    )
    plan_all = format_plan(steps_all, specs_all)

    assert "ltw75.pdf" in plan_all
    assert "landtagswahl-1975" in plan_all
    assert "gemeindewahl-1975" in plan_all


def test_addition_source_restating_shared_file_with_different_checksum_is_refused(
    tmp_path: Path,
) -> None:
    """[[addition.source]] restating a catalogue (archive, file) with a different sha256 fails naming file, slug and field."""
    cat = _build_catalogue_with_exclusions_and_dormants(tmp_path)
    inst = _write_instance(
        tmp_path / "muni_bad_sha",
        ars="910010001001",
        sources_toml=(
            '[[addition]]\nslug = "bundestagswahl-2025"\n'
            '[[addition.source]]\nid = "copy-btw-2025"\narchive = "bund"\nformat = "federal_zip"\n'
            'file = "btw25.zip"\npublisher = "Bundesamt"\ntitle = "BTW 2025 copy"\n'
            'official_url = "https://example.invalid/btw25.zip"\n'
            f'sha256 = "{_sha("wrong-checksum")}"\nretrieved_on = 2026-12-25\n'
            'licence = "DL-DE-BY-2.0"\nchannel = "official"\nrole = "second_source"\n'
        ),
    )
    with pytest.raises(
        InstanceConfigError,
        match=r"sources\.toml.*bundestagswahl-2025.*btw25\.zip.*sha256|sources\.toml.*sha256.*bundestagswahl-2025.*btw25\.zip",
    ):
        load_elections_instance(inst, catalogue_dir=cat)
