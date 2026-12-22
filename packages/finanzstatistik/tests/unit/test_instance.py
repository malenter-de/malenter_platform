"""Unit tests for instance and finance-statistics source configuration."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from finanzstatistik.instance import (
    AreaConfig,
    InstanceConfigError,
    ars_to_ags,
    load_all_sources,
    load_instance,
    load_source,
)


@pytest.mark.unit
def test_ars_to_ags_drops_association_segment() -> None:
    """ARS positions 6-9 (Amt) are omitted in the 8-digit AGS."""
    assert ars_to_ags("999950028028") == "99995028"
    assert ars_to_ags("999910000000") == "99991000"
    with pytest.raises(ValueError, match=r"12 digits"):
        ars_to_ags("99995028")


@pytest.mark.unit
def test_load_instance_reads_area_and_rejects_malformed(
    musterstadt_dir: Path,
    tmp_path: Path,
) -> None:
    inst = load_instance(musterstadt_dir)
    assert inst.area == AreaConfig(ars="999950028028", name="Musterstadt", level="municipality")

    with pytest.raises(InstanceConfigError, match=r"instance\.toml"):
        load_instance(tmp_path)


@pytest.mark.unit
def test_load_source_reads_debt_and_wegweiser_sources_by_stem_or_id(
    musterstadt_dir: Path,
) -> None:
    debt_by_stem = load_source(musterstadt_dir, "core_budget_debt")
    debt_by_id = load_source(musterstadt_dir, "musterland_core_budget_debt")
    assert debt_by_stem == debt_by_id
    assert debt_by_stem.format == "debt_xlsx"
    assert debt_by_stem.licence == "DL-DE-BY-2.0"
    assert debt_by_stem.url_for_year(2024) == "https://stats.example.invalid/debt_2024.xlsx"
    with pytest.raises(InstanceConfigError, match=r"2020"):
        debt_by_stem.url_for_year(2020)

    ww = load_source(musterstadt_dir, "wegweiser_finances")
    assert ww.id == "wegweiser_finances"
    assert ww.format == "wegweiser_csv"
    assert ww.licence == "CC0-1.0"
    assert ww.area_name == "Musterstadt (im Landkreis Musterkreis)"
    assert ww.url_for_export() == (
        "https://wegweiser.example.invalid/finanzen+musterstadt+2022-2024+tabelle.csv"
    )
    assert ww.definitions_url == "https://wegweiser.example.invalid/finanzen.pdf"


@pytest.mark.unit
def test_load_source_refuses_invalid_format_missing_area_name_or_bad_urls(tmp_path: Path) -> None:
    sources = tmp_path / "sources"
    sources.mkdir()
    bad = sources / "bad.toml"

    bad.write_text(
        'id = "s"\nformat = "unknown"\ntitle = "T"\npublisher = "P"\n'
        'address = "https://example.invalid"\n[files]\n"2024" = "https://example.invalid/a.xlsx"\n',
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError, match=r"format"):
        load_source(tmp_path, "bad")

    # wegweiser_csv without area_name
    bad.write_text(
        'id = "s"\nformat = "wegweiser_csv"\ntitle = "T"\npublisher = "P"\n'
        'address = "https://example.invalid"\n'
        '[files]\nexport = "https://example.invalid/a.csv"\n',
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError, match=r"area_name"):
        load_source(tmp_path, "bad")

    # debt_xlsx with non-year key in [files]
    bad.write_text(
        'id = "s"\nformat = "debt_xlsx"\ntitle = "T"\npublisher = "P"\n'
        'address = "https://example.invalid"\n[files]\n"not-a-year" = "https://example.invalid/a.xlsx"\n',
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError, match=r"not-a-year"):
        load_source(tmp_path, "bad")


@pytest.mark.unit
def test_load_source_parses_and_validates_breaks_and_load_all_sources(tmp_path: Path) -> None:
    sources = tmp_path / "sources"
    sources.mkdir()
    # Non-finanzstatistik TOML without 'format' is skipped by load_all_sources.
    (sources / "other.toml").write_text('id = "other"\ntitle = "Other"\n', encoding="utf-8")
    # So is a source that names another dataset, whatever its format.
    foreign = sources / "foreign.toml"
    foreign.write_text(
        'id = "foreign"\ndataset = "bevoelkerung"\nformat = "timeline_csv"\n', encoding="utf-8"
    )
    # Source belonging to another dataset (even with its own 'format') is skipped by load_all_sources
    # and refused by load_source.
    (sources / "population_history.toml").write_text(
        'id = "pop_hist"\ndataset = "bevoelkerung"\nformat = "timeline_csv"\n'
        'title = "Pop"\npublisher = "P"\naddress = "https://example.invalid"\n'
        '[files]\nexport = "https://example.invalid/pop.csv"\n',
        encoding="utf-8",
    )

    good = sources / "debt.toml"
    good.write_text(
        'id = "s_debt"\ndataset = "finanzstatistik"\nformat = "debt_table"\ntitle = "T"\npublisher = "P"\n'
        'address = "https://example.invalid"\n[files]\n"2024" = "https://example.invalid/a.xlsx"\n'
        '[[breaks]]\nfiscal_year = 2024\nkind = "population_basis"\n'
        'indicators = ["debt_core_per_resident"]\n'
        'text_de = "Neue Basis."\ntext_en = "New basis."\n',
        encoding="utf-8",
    )
    loaded = load_all_sources(tmp_path)
    assert set(loaded) == {"s_debt"}
    assert len(loaded["s_debt"].breaks) == 1
    assert loaded["s_debt"].breaks[0].kind == "population_basis"
    with pytest.raises(InstanceConfigError, match=r"dataset.*bevoelkerung"):
        load_source(tmp_path, "population_history")

    # An unknown format without another dataset's name is an error, not skipped.
    foreign.write_text('id = "foreign"\nformat = "timeline_csv"\n', encoding="utf-8")
    with pytest.raises(InstanceConfigError, match=r"format"):
        load_all_sources(tmp_path)
    foreign.unlink()

    # Invalid break kind
    good.write_text(
        'id = "s_debt"\nformat = "debt_table"\ntitle = "T"\npublisher = "P"\n'
        'address = "https://example.invalid"\n[files]\n"2024" = "https://example.invalid/a.xlsx"\n'
        '[[breaks]]\nfiscal_year = 2024\nkind = "bogus"\n'
        'indicators = ["debt_core_per_resident"]\n'
        'text_de = "De."\ntext_en = "En."\n',
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError, match=r"kind"):
        load_source(tmp_path, "debt")

    # Unknown indicator code in break
    good.write_text(
        'id = "s_debt"\nformat = "debt_table"\ntitle = "T"\npublisher = "P"\n'
        'address = "https://example.invalid"\n[files]\n"2024" = "https://example.invalid/a.xlsx"\n'
        '[[breaks]]\nfiscal_year = 2024\nkind = "definition"\n'
        'indicators = ["unknown_indicator_xyz"]\n'
        'text_de = "De."\ntext_en = "En."\n',
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError, match=r"unknown_indicator_xyz"):
        load_source(tmp_path, "debt")

    # Duplicate (indicator, fiscal_year, kind) across entries
    good.write_text(
        'id = "s_debt"\nformat = "debt_table"\ntitle = "T"\npublisher = "P"\n'
        'address = "https://example.invalid"\n[files]\n"2024" = "https://example.invalid/a.xlsx"\n'
        '[[breaks]]\nfiscal_year = 2024\nkind = "definition"\n'
        'indicators = ["debt_core_total"]\ntext_de = "A."\ntext_en = "A."\n'
        '[[breaks]]\nfiscal_year = 2024\nkind = "definition"\n'
        'indicators = ["debt_core_total"]\ntext_de = "B."\ntext_en = "B."\n',
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError, match=r"duplicate break"):
        load_source(tmp_path, "debt")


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
def test_declared_instance_finance_statistics_sources_validate() -> None:
    """Every checked-in instance's finance-statistics sources and breaks validate cleanly."""
    instances_root = Path(__file__).resolve().parents[4] / "instances"
    debt_sources = sorted(instances_root.glob("*/sources/core_budget_debt.toml"))
    ww_sources = sorted(instances_root.glob("*/sources/wegweiser_finances.toml"))
    rt_sources = sorted(instances_root.glob("*/sources/real_tax_comparison.toml"))
    assert debt_sources, f"No sources/core_budget_debt.toml found under {instances_root}"
    assert ww_sources, f"No sources/wegweiser_finances.toml found under {instances_root}"
    assert rt_sources, f"No sources/real_tax_comparison.toml found under {instances_root}"

    for toml_path in debt_sources:
        inst_dir = toml_path.parents[1]
        inst = load_instance(inst_dir)
        src = load_source(inst_dir, "core_budget_debt")
        assert inst.area.ars
        assert src.format == "debt_table"
        assert src.licence == "DL-DE-BY-2.0"
        assert src.state_code == inst.area.ars[:2]
        assert set(range(2009, 2025)).issubset(src.year_urls)
        assert src.breaks
        debt_break_map = {(brk.fiscal_year, brk.kind): set(brk.indicators) for brk in src.breaks}
        expected_cash_office_indicators = {
            "debt_core_total",
            "debt_core_per_resident",
            "debt_cash_credits_total",
            "debt_public_sector_total",
        }
        assert expected_cash_office_indicators <= debt_break_map.get((2016, "definition"), set())
        assert expected_cash_office_indicators <= debt_break_map.get((2019, "definition"), set())
        finanz_datasets = [d for d in inst.datasets if d.id == "finanzstatistik"]
        assert len(finanz_datasets) == 1, (
            f"{inst_dir / 'instance.toml'} must declare [datasets.finanzstatistik]"
        )
        ds = finanz_datasets[0]
        assert ds.licence == "DL-DE-BY-2.0"
        assert ds.cadence == "yearly"
        assert ds.title
        assert ds.description

    for toml_path in ww_sources:
        inst_dir = toml_path.parents[1]
        inst = load_instance(inst_dir)
        src = load_source(inst_dir, "wegweiser_finances")
        assert inst.area.ars
        assert src.format == "wegweiser_csv"
        assert src.licence == "CC0-1.0"
        assert src.area_name
        assert src.url_for_export().startswith("https://")
        assert src.breaks
        assert all(brk.fiscal_year != 2019 for brk in src.breaks)

    for toml_path in rt_sources:
        inst_dir = toml_path.parents[1]
        inst = load_instance(inst_dir)
        src = load_source(inst_dir, "real_tax_comparison")
        assert inst.area.ars
        assert src.format == "realsteuer_table"
        assert src.licence == "DL-DE-BY-2.0"
        assert src.state_code == inst.area.ars[:2]
        assert set(range(2004, 2025)).issubset(src.year_urls)
        assert [(brk.fiscal_year, brk.kind) for brk in src.breaks] == [
            (2013, "population_basis"),
            (2024, "population_basis"),
        ]
        for brk in src.breaks:
            assert set(brk.indicators) == {
                "property_tax_b_per_resident",
                "tax_strength_per_resident",
            }
        all_sources = load_all_sources(inst_dir)
        assert {
            src.id,
            "sh_core_budget_debt",
            "wegweiser_finances",
            "malente_budget_bylaw_tax_rates",
        }.issubset(all_sources)

    bylaw_sources = sorted(instances_root.glob("*/sources/budget_bylaw_tax_rates.toml"))
    assert bylaw_sources, f"No sources/budget_bylaw_tax_rates.toml found under {instances_root}"
    for toml_path in bylaw_sources:
        inst_dir = toml_path.parents[1]
        src = load_source(inst_dir, "budget_bylaw_tax_rates")
        assert src.format == "bylaw_table"
        assert src.licence == "CC-PDM-1.0"
        assert set(range(2020, 2027)).issubset(src.year_urls)
        assert [(brk.fiscal_year, brk.kind) for brk in src.breaks] == [(2025, "definition")]
        assert set(src.breaks[0].indicators) == {
            "bylaw_property_tax_a_rate",
            "bylaw_property_tax_b_rate",
        }
        assert "Grundsteuerreform" in src.breaks[0].text_de
        assert "property tax reform" in src.breaks[0].text_en


@pytest.mark.unit
def test_declared_breaks_cover_derived_yoy_rate_series() -> None:
    """Every break on a base series must also list any YoY rate series derived from it (L1)."""
    derived_yoy_by_base: dict[str, tuple[str, ...]] = {
        "debt_core_total": ("debt_core_yoy_pct",),
        "debt_investment_credits_per_resident": ("debt_investment_credits_yoy_pct",),
        "debt_cash_credits_per_resident": ("debt_cash_credits_yoy_pct",),
    }
    instances_root = Path(__file__).resolve().parents[4] / "instances"
    instance_dirs = sorted(p.parent for p in instances_root.glob("*/instance.toml"))
    assert instance_dirs

    for inst_dir in instance_dirs:
        for src in load_all_sources(inst_dir).values():
            for brk in src.breaks:
                listed = set(brk.indicators)
                for base, yoy_codes in derived_yoy_by_base.items():
                    if base in listed:
                        missing = [c for c in yoy_codes if c not in listed]
                        assert not missing, (
                            f"{src.id} break ({brk.fiscal_year}, {brk.kind}) lists {base!r} "
                            f"but omits derived YoY series: {missing}"
                        )


@pytest.mark.unit
def test_tests_outside_archive_use_only_synthetic_regional_keys() -> None:
    """Non-archive test files must not embed real-state ARS or Gem./Gv. keys (M1)."""
    tests_root = Path(__file__).resolve().parents[1]
    archive_test = tests_root / "system" / "test_archive.py"
    real_ars_re = re.compile(r"['\"](?:0[1-9]|1[0-6])\d{10}['\"]")
    real_gem_gv_re = re.compile(r"['\"]0\d{7}['\"]")
    for py_file in sorted(tests_root.rglob("*.py")):
        if py_file == archive_test:
            continue
        text = py_file.read_text(encoding="utf-8")
        assert real_ars_re.search(text) is None, (
            f"{py_file.relative_to(tests_root)} embeds a real-state ARS literal"
        )
        match = real_gem_gv_re.search(text)
        assert match is None, (
            f"{py_file.relative_to(tests_root)} embeds a real Gem./Gv. key {match.group(0)}; "
            "use synthetic keys starting with '9' (e.g. '99502849')"
        )
