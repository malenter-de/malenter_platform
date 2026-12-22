"""Unit tests for instance and source configuration and ARS-to-AGS derivation."""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest

from bevoelkerung.instance import (
    AreaConfig,
    InstanceConfigError,
    ars_to_ags,
    load_instance,
    load_source,
)


@pytest.mark.unit
def test_ars_to_ags_drops_association_segment() -> None:
    """ARS positions 6-9 (municipal association / Amt) are omitted in the 8-digit AGS."""
    assert ars_to_ags("990550028028") == "99055028"
    assert ars_to_ags("990515175001") == "99051001"
    assert ars_to_ags("990010000000") == "99001000"


@pytest.mark.unit
@pytest.mark.parametrize(
    "bad_ars", ["", "99055028", "9905500280289", "99055002802a", "99055 028028"]
)
def test_ars_to_ags_rejects_non_12_digit_keys(bad_ars: str) -> None:
    with pytest.raises(ValueError, match=r"12 digits"):
        ars_to_ags(bad_ars)


@pytest.mark.unit
def test_load_instance_reads_valid_area(musterstadt_dir: Path) -> None:
    inst = load_instance(musterstadt_dir)
    assert inst.root == musterstadt_dir
    assert inst.area == AreaConfig(ars="990550028028", name="Musterstadt", level="municipality")


@pytest.mark.unit
def test_load_instance_rejects_missing_or_invalid_fields(tmp_path: Path) -> None:
    with pytest.raises(InstanceConfigError, match=r"instance\.toml"):
        load_instance(tmp_path)

    (tmp_path / "instance.toml").write_text(
        '[area]\nars = "123"\nname = "Muster"\nlevel = "municipality"\n',
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError, match=r"area\.ars"):
        load_instance(tmp_path)

    (tmp_path / "instance.toml").write_text(
        '[area]\nars = "990550028028"\nname = "Muster"\nlevel = "village"\n',
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError, match=r"area\.level"):
        load_instance(tmp_path)


@pytest.mark.unit
def test_load_source_resolves_by_stem_or_declared_id(musterstadt_dir: Path) -> None:
    by_stem = load_source(musterstadt_dir, "population")
    by_id = load_source(musterstadt_dir, "musterland_population")
    assert by_stem == by_id
    assert by_stem.id == "musterland_population"
    assert by_stem.publisher == "Statistisches Landesamt Musterland"
    assert by_stem.address == "https://opendata.example.invalid"
    assert by_stem.licence == "DL-DE-BY-2.0"
    assert by_stem.url_for(date(2025, 12, 31)) == "https://stats.example.invalid/pop_2025.xlsx"

    with pytest.raises(InstanceConfigError, match=r"2024-12-31"):
        by_stem.url_for(date(2024, 12, 31))


@pytest.mark.unit
def test_load_source_rejects_missing_or_malformed_files_table(tmp_path: Path) -> None:
    sources = tmp_path / "sources"
    sources.mkdir()
    bad_toml = sources / "population.toml"
    bad_toml.write_text(
        'id = "s"\ntitle = "T"\npublisher = "P"\naddress = "https://example.invalid"\n',
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError, match=r"files"):
        load_source(tmp_path, "population")

    bad_toml.write_text(
        'id = "s"\ntitle = "T"\npublisher = "P"\naddress = "https://example.invalid"\n'
        '[files]\n"not-a-date" = "https://example.invalid/a.xlsx"\n',
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError, match=r"not-a-date"):
        load_source(tmp_path, "population")

    bad_toml.write_text(
        'id = "s"\ntitle = "T"\npublisher = "P"\naddress = "https://example.invalid"\n'
        '[files]\n"2025-12-31" = "ftp://example.invalid/a.xlsx"\n',
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError, match=r"2025-12-31"):
        load_source(tmp_path, "population")


@pytest.mark.unit
def test_package_source_code_names_no_municipality_or_real_ars() -> None:
    """Package source code must stay municipality-neutral and carry no real-state ARS."""
    src_root = Path(__file__).resolve().parents[2] / "src"
    municipality = re.compile(r"\bmalente\b", re.IGNORECASE)
    real_ars = re.compile(r"['\"](?:0[1-9]|1[0-6])\d{10}['\"]")
    for py_file in sorted(src_root.rglob("*.py")):
        text = py_file.read_text(encoding="utf-8")
        assert municipality.search(text) is None, f"{py_file.name} must not name a municipality"
        assert real_ars.search(text) is None, f"{py_file.name} must not hardcode a real-state ARS"


@pytest.mark.unit
def test_load_source_supports_timeline_csv_and_rejects_invalid_format(
    tmp_path: Path,
    musterstadt_dir: Path,
) -> None:
    src = load_source(musterstadt_dir, "population_history")
    assert src.id == "musterland_population_timeline"
    assert src.format == "timeline_csv"
    assert src.url_for_export() == "https://region.example.invalid/detail_timelineexport/999/"
    assert load_source(musterstadt_dir, "musterland_population_timeline") == src

    sources = tmp_path / "sources"
    sources.mkdir()
    toml_path = sources / "history.toml"
    toml_path.write_text(
        'id = "h"\nformat = "csv_unknown"\ntitle = "T"\npublisher = "P"\n'
        'address = "https://example.invalid"\n[files]\nexport = "https://example.invalid/x"\n',
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError, match=r"format"):
        load_source(tmp_path, "history")

    toml_path.write_text(
        'id = "h"\nformat = "timeline_csv"\ntitle = "T"\npublisher = "P"\n'
        'address = "https://example.invalid"\n[files]\n"2025-12-31" = "https://example.invalid/x"\n',
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError, match=r"files\.export"):
        load_source(tmp_path, "history")

    toml_path.write_text(
        'id = "h"\nformat = "timeline_csv"\ntitle = "T"\npublisher = "P"\n'
        'address = "https://example.invalid"\n'
        '[files]\nexport = "https://example.invalid/x"\nextra = "https://example.invalid/y"\n',
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError, match=r"files\.extra"):
        load_source(tmp_path, "history")

    toml_path.write_text(
        'id = "h"\ndataset = "finanzstatistik"\nformat = "timeline_csv"\ntitle = "T"\n'
        'publisher = "P"\naddress = "https://example.invalid"\n'
        '[files]\nexport = "https://example.invalid/x"\n',
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError, match=r"dataset.*finanzstatistik"):
        load_source(tmp_path, "history")


@pytest.mark.unit
def test_declared_instance_population_sources_validate() -> None:
    """Every checked-in instance's population source declarations load cleanly."""
    instances_root = Path(__file__).resolve().parents[4] / "instances"
    population_sources = sorted(instances_root.glob("*/sources/population.toml"))
    assert population_sources, f"No sources/population.toml found under {instances_root}"
    history_count = 0
    for toml_path in population_sources:
        inst_dir = toml_path.parents[1]
        inst = load_instance(inst_dir)
        src = load_source(inst_dir, "population")
        assert inst.area.ars
        assert src.format == "workbook"
        assert src.files
        history_path = inst_dir / "sources" / "population_history.toml"
        if history_path.is_file():
            history_count += 1
            hist = load_source(inst_dir, "population_history")
            assert hist.format == "timeline_csv"
            if hist.workbook_source is not None:
                assert load_source(inst_dir, hist.workbook_source).format == "workbook"
            assert hist.url_for_export().startswith("https://")
            assert hist.licence
        bevoelkerung_datasets = [d for d in inst.datasets if d.id == "bevoelkerung"]
        assert len(bevoelkerung_datasets) == 1, (
            f"{inst_dir / 'instance.toml'} must declare [datasets.bevoelkerung]"
        )
        ds = bevoelkerung_datasets[0]
        assert ds.licence
        assert ds.cadence == "yearly"
        assert ds.title
        assert ds.description
    assert history_count >= 1, (
        f"Expected at least one checked-in instance with sources/population_history.toml under {instances_root}"
    )


@pytest.mark.unit
def test_load_instance_reads_optional_project_name_and_datasets(tmp_path: Path) -> None:
    (tmp_path / "instance.toml").write_text(
        (
            '[area]\nars = "990550028028"\nname = "Musterstadt"\nlevel = "municipality"\n\n'
            '[project]\nname = "Musterstadt Open Data"\n\n'
            "[datasets.bevoelkerung]\n"
            'title = "Bevölkerung der Gemeinde Musterstadt"\n'
            'description = "Amtliche Einwohnerzahlen"\n'
            'licence = "DL-DE-BY-2.0"\n'
            'cadence = "yearly"\n'
        ),
        encoding="utf-8",
    )
    inst = load_instance(tmp_path)
    assert inst.project_name == "Musterstadt Open Data"
    assert len(inst.datasets) == 1
    assert inst.datasets[0].id == "bevoelkerung"
    assert inst.datasets[0].licence == "DL-DE-BY-2.0"
