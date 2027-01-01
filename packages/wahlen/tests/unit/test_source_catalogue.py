"""Unit tests for the shared elections source catalogue, merging, ordering and validation."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import tomllib
from pathlib import Path

import pytest

from election_files import registered_format_names
from malenter.datasets import discover_datasets
from malenter.instance import InstanceConfigError
from malenter.pipeline import ArchiveError, run_pipeline
from wahlen.catalogue import (
    default_catalogue_dir,
    list_applicable_publishers,
    load_catalogue,
    parse_publisher_toml,
)
from wahlen.freeze import freeze_instance
from wahlen.instance import load_elections_instance
from wahlen.pipeline_sources import collect_wahlen_pipeline_sources

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[4]
MALENTE_INSTANCE = REPO_ROOT / "instances" / "malente"
_PRE_MOVE_SOURCES_DATA = Path(__file__).resolve().parent / "data" / "malente_pre_move_sources.json"
_SHA64_RE = re.compile(r"^[0-9a-f]{64}$")


def _sha(tag: str) -> str:
    return hashlib.sha256(tag.encode("utf-8")).hexdigest()


def _write_minimal_instance(
    inst: Path,
    *,
    ars: str,
    name: str = "Testort",
    former_keys_toml: str = "",
    sources_toml: str = "",
    checks_toml: str | None = None,
) -> Path:
    (inst / "elections").mkdir(parents=True, exist_ok=True)
    (inst / "sources").mkdir(parents=True, exist_ok=True)
    (inst / "instance.toml").write_text(
        f'[area]\nars = "{ars}"\nname = "{name}"\nlevel = "municipality"\n'
        f"{former_keys_toml}\n"
        '[datasets.wahlen]\ntitle = "Wahlen"\ndescription = "Test."\n'
        'licence = "CC-BY-4.0"\ncadence = "yearly"\n',
        encoding="utf-8",
    )
    (inst / "elections" / "places.toml").write_text(
        '[[place]]\nslug = "mitte"\nname = "Mitte"\n'
        '[[place.units]]\nelections = { from = 1990-01-01 }\nnumbers = ["001"]\n'
        'evidence = { de = "Bezirk 001.", en = "District 001." }\n',
        encoding="utf-8",
    )
    if sources_toml:
        (inst / "elections" / "sources.toml").write_text(sources_toml, encoding="utf-8")
    if checks_toml is not None:
        (inst / "elections" / "checks.toml").write_text(checks_toml, encoding="utf-8")
    return inst


def _build_two_state_catalogue(root: Path) -> Path:
    cat = root / "catalogue"
    (cat / "country" / "publishers").mkdir(parents=True)
    (cat / "states" / "91" / "publishers").mkdir(parents=True)
    (cat / "states" / "92" / "publishers").mkdir(parents=True)

    (cat / "country" / "publishers" / "wahlen_bund_test.toml").write_text(
        'id = "wahlen_bund_test"\ndataset = "wahlen"\ntitle = "Bund"\n'
        'publisher = "Bundesamt"\naddress = "https://example.invalid/bund"\n'
        'licence = "DL-DE-BY-2.0"\n[load]\narchive = "bund"\norder = 80\n',
        encoding="utf-8",
    )
    (cat / "country" / "elections_federal.toml").write_text(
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
    (cat / "country" / "checks.toml").write_text(
        '[[accepted]]\nelection = "bundestagswahl-2025"\ncheck = "reference_official_total"\n'
        'reason = { de = "Test-Akzeptanz Bund.", en = "Country test acceptance." }\n',
        encoding="utf-8",
    )

    (cat / "states" / "91" / "publishers" / "wahlen_st91.toml").write_text(
        'id = "wahlen_st91"\ndataset = "wahlen"\ntitle = "Land 91"\n'
        'publisher = "Landesamt 91"\naddress = "https://example.invalid/st91"\n'
        'licence = "DL-DE-BY-2.0"\n[load]\narchive = "st91"\norder = 90\n',
        encoding="utf-8",
    )
    (cat / "states" / "91" / "elections_state.toml").write_text(
        '[[election]]\nslug = "landtagswahl-2020"\nkind = "state"\n'
        "date = 2020-05-10\nround = 1\n"
        'title = { de = "Landtagswahl 2020 (Land 91)", en = "State election 2020 (State 91)" }\n'
        '[[election.source]]\nid = "st91-ltw-2020"\narchive = "st91"\nformat = "state_workbook"\n'
        'file = "ltw20_91.xlsx"\npublisher = "Landesamt 91"\ntitle = "LTW 2020 (91)"\n'
        'official_url = "https://example.invalid/st91/ltw20.xlsx"\n'
        f'sha256 = "{_sha("ltw20-91")}"\nretrieved_on = 2026-12-25\n'
        'licence = "DL-DE-BY-2.0"\nchannel = "official"\nrole = "primary"\n',
        encoding="utf-8",
    )
    (cat / "states" / "91" / "checks.toml").write_text(
        '[[accepted]]\nelection = "landtagswahl-2020"\ncheck = "units_equal_total"\n'
        'reason = { de = "Test-Akzeptanz Land 91.", en = "State 91 test acceptance." }\n',
        encoding="utf-8",
    )

    (cat / "states" / "92" / "publishers" / "wahlen_st92.toml").write_text(
        'id = "wahlen_st92"\ndataset = "wahlen"\ntitle = "Land 92"\n'
        'publisher = "Landesamt 92"\naddress = "https://example.invalid/st92"\n'
        'licence = "DL-DE-BY-2.0"\n[load]\narchive = "st92"\norder = 92\n',
        encoding="utf-8",
    )
    (cat / "states" / "92" / "elections_state.toml").write_text(
        '[[election]]\nslug = "landtagswahl-2020"\nkind = "state"\n'
        "date = 2020-05-10\nround = 1\n"
        'title = { de = "Landtagswahl 2020 (Land 92)", en = "State election 2020 (State 92)" }\n'
        '[[election.source]]\nid = "st92-ltw-2020"\narchive = "st92"\nformat = "state_workbook"\n'
        'file = "ltw20_92.xlsx"\npublisher = "Landesamt 92"\ntitle = "LTW 2020 (92)"\n'
        'official_url = "https://example.invalid/st92/ltw20.xlsx"\n'
        f'sha256 = "{_sha("ltw20-92")}"\nretrieved_on = 2026-12-25\n'
        'licence = "DL-DE-BY-2.0"\nchannel = "official"\nrole = "primary"\n\n'
        '[[election]]\nslug = "landtagswahl-2024"\nkind = "state"\n'
        "date = 2024-06-09\nround = 1\n"
        'title = { de = "Landtagswahl 2024 (Land 92)", en = "State election 2024 (State 92)" }\n'
        '[[election.source]]\nid = "st92-ltw-2024"\narchive = "st92"\nformat = "state_workbook"\n'
        'file = "ltw24_92.xlsx"\npublisher = "Landesamt 92"\ntitle = "LTW 2024 (92)"\n'
        'official_url = "https://example.invalid/st92/ltw24.xlsx"\n'
        f'sha256 = "{_sha("ltw24-92")}"\nretrieved_on = 2026-12-25\n'
        'licence = "DL-DE-BY-2.0"\nchannel = "official"\nrole = "primary"\n',
        encoding="utf-8",
    )
    (cat / "states" / "92" / "checks.toml").write_text(
        '[[accepted]]\nelection = "landtagswahl-2020"\ncheck = "units_equal_total"\n'
        'reason = { de = "Test-Akzeptanz Land 92.", en = "State 92 test acceptance." }\n',
        encoding="utf-8",
    )
    return cat


def _validate_catalogue_dir(cat_root: Path) -> None:
    cat = load_catalogue(cat_root)

    assert cat.country.elections, "country catalogue must not be empty"
    assert "01" in cat.states, "state 01 catalogue must exist"

    seen_source_ids: set[str] = set()
    all_areas = [("country", cat.country), *((f"states/{k}", v) for k, v in cat.states.items())]
    all_slugs: set[str] = set()
    for area_label, area_cat in all_areas:
        area_slugs: set[str] = set()
        for decl in area_cat.elections:
            assert decl.slug not in area_slugs, f"duplicate slug {decl.slug} in {area_label}"
            area_slugs.add(decl.slug)
            all_slugs.add(decl.slug)
            assert decl.sources, f"{area_label}:{decl.slug} has no sources"
            for src in decl.sources:
                assert src.meta.id not in seen_source_ids, f"duplicate source id {src.meta.id}"
                seen_source_ids.add(src.meta.id)
                assert _SHA64_RE.match(src.meta.sha256), f"bad sha256 on {src.meta.id}"
                if src.companion_sha256 is not None:
                    assert _SHA64_RE.match(src.companion_sha256), (
                        f"bad companion_sha256 on {src.meta.id}"
                    )
                assert src.meta.official_url.startswith("https://"), (
                    f"non-https URL on {src.meta.id}: {src.meta.official_url}"
                )
                assert src.format in registered_format_names(), (
                    f"unregistered format {src.format!r} on {src.meta.id}"
                )
                assert src.transcription is None, (
                    f"catalogue source {src.meta.id} must not declare a municipality transcription"
                )
        for acc in area_cat.accepted_checks:
            assert acc.election in area_slugs or acc.election in all_slugs

    assert seen_source_ids, "catalogue must declare at least one source"

    pub_files = sorted(cat_root.rglob("publishers/wahlen_*.toml"))
    assert pub_files, "catalogue must declare shared publishers"
    for pfile in pub_files:
        cov = "country" if "country" in pfile.parts else f"state:{pfile.parts[-3]}"
        pub = parse_publisher_toml(pfile, coverage=cov)
        assert pub.header.address.startswith("https://"), (
            f"non-https publisher address in {pfile.name}"
        )
        raw = tomllib.loads(pfile.read_text(encoding="utf-8"))
        assert "documents" not in raw.get("load", {}), f"{pfile.name} must not have load.documents"
        assert raw.get("manual_check", {}).get("reason"), f"{pfile.name} missing manual_check"
        assert "data/catalogue/" in raw.get("ingest", {}).get("file", ""), (
            f"{pfile.name} ingest.file must point to the catalogue"
        )

    # Every file shipped under data/catalogue stays at or below 600 lines.
    for toml_file in sorted(cat_root.rglob("*.toml")):
        line_count = len(toml_file.read_text(encoding="utf-8").splitlines())
        assert line_count <= 600, f"{toml_file.name} has {line_count} lines (> 600)"


def test_shipped_catalogue_entries_checksums_urls_formats_and_publishers_are_valid() -> None:
    """Req. 6: shipped catalogue parses cleanly with unique ids/slugs, 64-hex SHAs, https URLs and registered formats."""
    _validate_catalogue_dir(default_catalogue_dir())


def test_shipped_catalogue_plus_one_added_election_passes_catalogue_checks(tmp_path: Path) -> None:
    """Adding one well-formed official election to the shipped catalogue keeps all checks green."""
    cat_copy = tmp_path / "catalogue"
    shutil.copytree(default_catalogue_dir(), cat_copy)
    fed_path = cat_copy / "country" / "elections_federal.toml"
    fed_path.write_text(
        fed_path.read_text(encoding="utf-8")
        + '\n[[election]]\nslug = "bundestagswahl-2029"\nkind = "federal"\n'
        "date = 2029-09-23\nround = 1\n"
        'title = { de = "Bundestagswahl 2029", en = "Federal election 2029" }\n'
        '[[election.source]]\nid = "bwl-btw-2029"\narchive = "bundeswahlleiterin"\n'
        'format = "federal_zip"\nfile = "bundestag-2029/btw29_wbz.zip"\n'
        'publisher = "Die Bundeswahlleiterin"\ntitle = "Bundestagswahl 2029"\n'
        'official_url = "https://www.bundeswahlleiterin.de/dam/jcr/btw29_wbz.zip"\n'
        f'sha256 = "{_sha("btw29")}"\nretrieved_on = 2029-10-01\n'
        'licence = "DL-DE-BY-2.0"\nchannel = "official"\nrole = "primary"\n',
        encoding="utf-8",
    )

    _validate_catalogue_dir(cat_copy)
    cfg = load_elections_instance(MALENTE_INSTANCE, catalogue_dir=cat_copy)
    assert any(e.slug == "bundestagswahl-2029" for e in cfg.elections)
    declared = {
        (e.slug, s.meta.id, s.meta.role, s.archive, s.file, s.meta.sha256)
        for e in cfg.elections
        for s in e.sources
    }
    recorded = {
        (r["slug"], r["id"], r["role"], r["archive"], r["file"], r["sha256"])
        for r in json.loads(_PRE_MOVE_SOURCES_DATA.read_text(encoding="utf-8"))
    }
    assert recorded <= declared


def test_instance_merges_country_and_election_day_state_across_border_change(
    tmp_path: Path,
) -> None:
    """Req. 2 & 5: election-day state (via [[area.former_keys]]) selects catalogue entries and checks."""
    cat = _build_two_state_catalogue(tmp_path)
    inst = _write_minimal_instance(
        tmp_path / "border_town",
        ars="920010001001",
        former_keys_toml=(
            '\n[[area.former_keys]]\nars = "910010001001"\nvalid_to = 2022-12-31\n'
            'evidence = "Gebietswechsel zum 1.1.2023."\n'
            'evidence_en = "State transfer on 2023-01-01."\n'
        ),
    )

    cfg = load_elections_instance(inst, catalogue_dir=cat)
    assert [e.slug for e in cfg.elections] == [
        "landtagswahl-2020",
        "landtagswahl-2024",
        "bundestagswahl-2025",
    ]
    by_slug = {e.slug: e for e in cfg.elections}
    # 2020 election day was in state 91 -> gets state 91 file, NOT state 92 file!
    assert [s.meta.id for s in by_slug["landtagswahl-2020"].sources] == ["st91-ltw-2020"]
    # 2024 election day was in state 92 -> gets state 92 file!
    assert [s.meta.id for s in by_slug["landtagswahl-2024"].sources] == ["st92-ltw-2024"]
    assert [s.meta.id for s in by_slug["bundestagswahl-2025"].sources] == ["bund-btw-2025"]

    # Both country and state-91 checks apply (state-91 applied on 2020-05-10, NOT state-92).
    checks_by_pair = {(a.election, a.check): a for a in cfg.accepted_checks}
    assert set(checks_by_pair) == {
        ("bundestagswahl-2025", "reference_official_total"),
        ("landtagswahl-2020", "units_equal_total"),
    }
    assert checks_by_pair[("landtagswahl-2020", "units_equal_total")].reason.en == (
        "State 91 test acceptance."
    )
    pubs = list_applicable_publishers(cfg.area, instance_dir=inst, catalogue_dir=cat)
    assert [p.id for p in pubs] == ["wahlen_bund_test", "wahlen_st91", "wahlen_st92"]


def test_catalogue_merge_refuses_duplicates_unknown_targets_shared_mutations_and_two_primaries(
    tmp_path: Path,
) -> None:
    """Req. 2 & 5: every invalid merge or override fails naming file, slug/id and field."""
    cat = _build_two_state_catalogue(tmp_path)

    def _expect_error(
        tag: str,
        *,
        sources_toml: str = "",
        checks_toml: str | None = None,
        match: str,
    ) -> None:
        inst = _write_minimal_instance(
            tmp_path / tag,
            ars="920010001001",
            sources_toml=sources_toml,
            checks_toml=checks_toml,
        )
        with pytest.raises(InstanceConfigError, match=match):
            load_elections_instance(inst, catalogue_dir=cat)

    # 1. Duplicate slug colliding with catalogue election.
    _expect_error(
        "dup_slug",
        sources_toml=(
            '[[election]]\nslug = "bundestagswahl-2025"\nkind = "federal"\n'
            "date = 2025-02-23\nround = 1\n"
            'title = { de = "BTW", en = "Fed" }\n'
            '[[election.source]]\nid = "own-btw"\nformat = "federal_zip"\nfile = "a.zip"\n'
            'publisher = "P"\ntitle = "T"\nofficial_url = "https://example.invalid/a"\n'
            f'sha256 = "{_sha("a")}"\nretrieved_on = 2026-12-25\nchannel = "official"\nrole = "primary"\n'
        ),
        match=r"sources\.toml.*bundestagswahl-2025",
    )

    # 2. Duplicate source id colliding with catalogue source.
    _expect_error(
        "dup_id",
        sources_toml=(
            '[[addition]]\nslug = "bundestagswahl-2025"\n'
            '[[addition.source]]\nid = "bund-btw-2025"\nformat = "federal_zip"\nfile = "b.zip"\n'
            'publisher = "P"\ntitle = "T"\nofficial_url = "https://example.invalid/b"\n'
            f'sha256 = "{_sha("b")}"\nretrieved_on = 2026-12-25\nchannel = "official"\nrole = "second_source"\n'
        ),
        match=r"sources\.toml.*bund-btw-2025",
    )

    # 3. Addition to unknown catalogue slug (with a real field so the merge refusal triggers).
    _expect_error(
        "unknown_addition",
        sources_toml=(
            '[[addition]]\nslug = "nonexistent-2099"\nnote = { de = "Hinweis.", en = "Note." }\n'
        ),
        match=r"sources\.toml.*nonexistent-2099.*not in the catalogue",
    )

    # 4. Source addition to unknown source id.
    _expect_error(
        "unknown_src_add",
        sources_toml='[[source_addition]]\nid = "ghost-src"\nrole = "second_source"\n',
        match=r"sources\.toml.*ghost-src",
    )

    # 5. Without targeting unknown slug or missing bilingual reason.
    _expect_error(
        "unknown_without",
        sources_toml=(
            '[[without]]\nslug = "ghost-2099"\nreason = { de = "Nicht da.", en = "Not there." }\n'
        ),
        match=r"sources\.toml.*ghost-2099",
    )
    _expect_error(
        "without_no_reason",
        sources_toml='[[without]]\nslug = "bundestagswahl-2025"\n',
        match=r"sources\.toml.*reason",
    )

    # 6. Addition changing shared date/kind/round, or source_addition changing sha256/url/date.
    _expect_error(
        "add_changes_date",
        sources_toml='[[addition]]\nslug = "bundestagswahl-2025"\ndate = 2025-02-24\n',
        match=r"sources\.toml.*date",
    )
    for field, val in (
        ("sha256", f'"{_sha("other")}"'),
        ("official_url", '"https://example.invalid/changed"'),
        ("retrieved_on", "2026-12-26"),
    ):
        _expect_error(
            f"src_add_changes_{field}",
            sources_toml=f'[[source_addition]]\nid = "bund-btw-2025"\n{field} = {val}\n',
            match=rf"sources\.toml.*{field}.*bund-btw-2025",
        )

    # 7. Two primary sources without a decision -> refused; demoting or omitting resolves cleanly.
    two_primaries = (
        '[[addition]]\nslug = "bundestagswahl-2025"\n'
        '[[addition.source]]\nid = "local-btw-2025"\nformat = "pcwahl_js"\nfile = "btw25.js"\n'
        'publisher = "Local"\ntitle = "Local BTW 25"\nofficial_url = "https://example.invalid/l"\n'
        f'sha256 = "{_sha("l")}"\nretrieved_on = 2026-12-25\nchannel = "official"\nrole = "primary"\n'
    )
    _expect_error(
        "two_primaries", sources_toml=two_primaries, match=r"bundestagswahl-2025.*primary"
    )

    inst_demote = _write_minimal_instance(
        tmp_path / "demote_ok",
        ars="920010001001",
        sources_toml=(
            two_primaries + '\n[[source_addition]]\nid = "bund-btw-2025"\nrole = "second_source"\n'
        ),
    )
    cfg_demote = load_elections_instance(inst_demote, catalogue_dir=cat)
    btw = next(e for e in cfg_demote.elections if e.slug == "bundestagswahl-2025")
    assert [(s.meta.id, s.meta.role) for s in btw.sources] == [
        ("local-btw-2025", "primary"),
        ("bund-btw-2025", "second_source"),
    ]

    inst_without = _write_minimal_instance(
        tmp_path / "without_ok",
        ars="920010001001",
        sources_toml=(
            two_primaries
            + '\n[[without]]\nid = "bund-btw-2025"\n'
            + 'reason = { de = "Lokaldatei bevorzugt.", en = "Local file preferred." }\n'
        ),
    )
    cfg_without = load_elections_instance(inst_without, catalogue_dir=cat)
    btw_w = next(e for e in cfg_without.elections if e.slug == "bundestagswahl-2025")
    assert [s.meta.id for s in btw_w.sources] == ["local-btw-2025"]

    # 8. Duplicate accepted check colliding with catalogue checks.toml, plus [[without]] checks.
    _expect_error(
        "dup_check",
        checks_toml=(
            '[[accepted]]\nelection = "bundestagswahl-2025"\ncheck = "reference_official_total"\n'
            'reason = { de = "Doppelt.", en = "Duplicate." }\n'
        ),
        match=r"checks\.toml.*bundestagswahl-2025.*reference_official_total",
    )
    _expect_error(
        "unknown_check_without",
        checks_toml=(
            '[[without]]\nelection = "bundestagswahl-2025"\ncheck = "units_equal_total"\n'
            'reason = { de = "Nicht im Katalog.", en = "Not in catalogue." }\n'
        ),
        match=r"checks\.toml.*units_equal_total.*not in the catalogue",
    )
    inst_check_without = _write_minimal_instance(
        tmp_path / "check_without_ok",
        ars="920010001001",
        checks_toml=(
            '[[without]]\nelection = "bundestagswahl-2025"\ncheck = "reference_official_total"\n'
            'reason = { de = "Eigene Prüfung aktiv.", en = "Own check active." }\n'
        ),
    )
    cfg_check_without = load_elections_instance(inst_check_without, catalogue_dir=cat)
    remaining_pairs = {(a.election, a.check) for a in cfg_check_without.accepted_checks}
    assert ("bundestagswahl-2025", "reference_official_total") not in remaining_pairs
    assert ("landtagswahl-2020", "units_equal_total") in remaining_pairs

    # 9. Catalogue file itself declaring transcription is refused.
    bad_cat = tmp_path / "bad_cat"
    (bad_cat / "country").mkdir(parents=True)
    (bad_cat / "country" / "elections_bad.toml").write_text(
        '[[election]]\nslug = "bundestagswahl-1980"\nkind = "federal"\n'
        "date = 1980-10-05\nround = 1\n"
        'title = { de = "BTW 1980", en = "Fed 1980" }\n'
        '[[election.source]]\nid = "bad-tx"\nformat = "report_transcription"\nfile = "r.pdf"\n'
        'transcription = "transcriptions/btw80.json"\n'
        'publisher = "P"\ntitle = "T"\nofficial_url = "https://example.invalid/r.pdf"\n'
        f'sha256 = "{_sha("r")}"\nretrieved_on = 2026-12-25\nchannel = "transcribed"\nrole = "primary"\n',
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError, match=r"elections_bad\.toml.*transcription"):
        load_catalogue(bad_cat)


def test_canonical_election_and_source_order_is_independent_of_file_position(
    tmp_path: Path,
) -> None:
    """Req. 3: election order (date, round, slug) and source order (role, id) ignore file position."""
    cat = _build_two_state_catalogue(tmp_path)

    def _src_block(sid: str, fmt: str, fname: str, role: str, extra: str = "") -> str:
        return (
            f'[[election.source]]\nid = "{sid}"\nformat = "{fmt}"\nfile = "{fname}"\n{extra}'
            f'publisher = "P"\ntitle = "{sid}"\nofficial_url = "https://example.invalid/{sid}"\n'
            f'sha256 = "{_sha(sid)}"\nretrieved_on = 2026-12-25\nchannel = "official"\nrole = "{role}"\n'
        )

    sources_toml = (
        '[[election]]\nslug = "gemeindewahl-2023"\nkind = "municipal_council"\n'
        'date = 2023-05-14\nround = 1\ntitle = { de = "GW 2023", en = "MC 2023" }\n'
        + _src_block("z-ref", "federal_kerg_zip", "z.zip", "reference", 'member = "kerg.csv"\n')
        + _src_block("b-second", "state_workbook", "b.xlsx", "second_source")
        + _src_block("a-second", "state_workbook", "a.xlsx", "second_source")
        + _src_block("m-primary", "state_workbook", "m.xlsx", "primary")
        + '[[election]]\nslug = "buergermeisterwahl-2023-stichwahl"\nkind = "mayor"\n'
        'date = 2023-05-14\nround = 2\ntitle = { de = "BM Stichwahl", en = "Mayor runoff" }\n'
        + _src_block("bm-r2", "state_workbook", "bm2.xlsx", "primary")
    )
    inst = _write_minimal_instance(
        tmp_path / "order_test", ars="920010001001", sources_toml=sources_toml
    )
    cfg = load_elections_instance(inst, catalogue_dir=cat)
    assert [e.slug for e in cfg.elections] == [
        "landtagswahl-2020",
        "gemeindewahl-2023",
        "buergermeisterwahl-2023-stichwahl",
        "landtagswahl-2024",
        "bundestagswahl-2025",
    ]
    gw = next(e for e in cfg.elections if e.slug == "gemeindewahl-2023")
    assert [(s.meta.role, s.meta.id) for s in gw.sources] == [
        ("primary", "m-primary"),
        ("second_source", "a-second"),
        ("second_source", "b-second"),
        ("reference", "z-ref"),
    ]


def test_missing_catalogue_archive_file_is_never_skipped_silently(tmp_path: Path) -> None:
    """Req. 2: a new municipality lacking a catalogue archive file fails loudly."""
    cat = _build_two_state_catalogue(tmp_path)
    inst = _write_minimal_instance(tmp_path / "fresh_muni", ars="920010001001")
    empty_arch = tmp_path / "empty_archives"
    empty_arch.mkdir()
    archives = {"bund": empty_arch, "st92": empty_arch}

    with pytest.raises(FileNotFoundError, match=r"ltw20_92\.xlsx|btw25\.zip"):
        freeze_instance(inst, archives, tmp_path / "out", catalogue_dir=cat)

    wahlen_entry = discover_datasets().require("wahlen")
    srcs = collect_wahlen_pipeline_sources(inst, archives, wahlen_entry, catalogue_dir=cat)
    assert any(d.archive_path == "btw25.zip" for s in srcs for d in s.documents)

    # Against the shipped catalogue, a fresh municipality with empty archives hits ArchiveError.
    inst_shipped = _write_minimal_instance(tmp_path / "fresh_ni", ars="031590016016")
    inst_toml = inst_shipped / "instance.toml"
    inst_toml.write_text(
        inst_toml.read_text(encoding="utf-8")
        + f'\n[archives]\nbundeswahlleiterin = "{empty_arch}"\n'
        + f'bundeswahlleiterin_laender = "{empty_arch}"\n',
        encoding="utf-8",
    )
    with pytest.raises(ArchiveError, match=r"absent from archive"):
        run_pipeline(
            inst_shipped,
            out_dir=tmp_path / "rel",
            released_by="test",
            plan_only=True,
        )


def test_malente_declarations_include_recorded_pre_move_sources_and_publishers() -> None:
    """Req. 4 & 8: the 82 pre-move malente files and 9 publishers remain a subset of what malente declares."""
    cfg = load_elections_instance(MALENTE_INSTANCE)
    all_sources = [s for e in cfg.elections for s in e.sources]
    assert len({s.meta.id for s in all_sources}) == len(all_sources)

    recorded_rows = json.loads(_PRE_MOVE_SOURCES_DATA.read_text(encoding="utf-8"))
    recorded = {
        (r["slug"], r["id"], r["role"], r["archive"], r["file"], r["sha256"]) for r in recorded_rows
    }
    declared = {
        (e.slug, s.meta.id, s.meta.role, s.archive, s.file, s.meta.sha256)
        for e in cfg.elections
        for s in e.sources
    }
    assert recorded <= declared

    assert any(
        a.election == "bundestagswahl-1987"
        and a.check == "reference_official_total"
        and len(a.differences) == 7
        for a in cfg.accepted_checks
    )

    pubs = list_applicable_publishers(cfg.area, instance_dir=MALENTE_INSTANCE)
    pub_orders = [(p.id, p.order) for p in pubs]
    assert [order for _, order in pub_orders] == sorted(
        order for _, order in pub_orders if order is not None
    )
    expected_publishers = {
        ("wahlen_bundeswahlleiterin", 80),
        ("wahlen_statistik_nord", 90),
        ("wahlen_gerda", 95),
        ("wahlen_statistische_bibliothek", 96),
        ("wahlen_sh", 100),
        ("wahlen_kreis_ostholstein", 110),
        ("wahlen_kreis_ploen", 120),
        ("wahlen_gemeinde_malente", 130),
        ("wahlen_bundeswahlleiterin_laender", 135),
    }
    assert expected_publishers <= set(pub_orders)
