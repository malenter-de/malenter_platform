"""Unit tests exercising catalogue source-addition, pipeline and publisher validation guards."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from malenter.datasets import discover_datasets
from malenter.instance import InstanceConfigError
from wahlen.instance import load_elections_instance
from wahlen.load_source import load_publisher_source
from wahlen.pipeline_sources import collect_wahlen_pipeline_sources

pytestmark = pytest.mark.unit


def _sha(tag: str) -> str:
    return hashlib.sha256(tag.encode("utf-8")).hexdigest()


def _write_instance(inst: Path, *, ars: str = "910010001001", sources_toml: str = "") -> Path:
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
    return inst


def _build_catalogue(root: Path) -> Path:
    cat = root / "catalogue"
    (cat / "country" / "publishers").mkdir(parents=True)
    (cat / "country" / "publishers" / "wahlen_bund_g.toml").write_text(
        'id = "wahlen_bund_g"\ndataset = "wahlen"\ntitle = "Bund"\n'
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
    return cat


@pytest.mark.parametrize(
    ("field", "toml_value"),
    [
        ("archive", '"other_arch"'),
        ("channel", '"mirror"'),
        ("companion", '"other.xlsx"'),
        ("companion_sha256", f'"{_sha("other-comp")}"'),
        ("file", '"other.zip"'),
        ("format", '"state_workbook"'),
        ("licence", '"CC-BY-4.0"'),
        ("member", '"other.csv"'),
        ("official_url", '"https://example.invalid/other"'),
        ("publisher", '"Other Office"'),
        ("retrieved_on", "2026-12-26"),
        ("sha256", f'"{_sha("other-sha")}"'),
        ("state_prefix", '"01"'),
        ("title", '"Other Title"'),
    ],
)
def test_source_addition_refuses_every_shared_field(
    tmp_path: Path, field: str, toml_value: str
) -> None:
    """Every shared source field is refused in [[source_addition]], naming the shared field."""
    cat = _build_catalogue(tmp_path)
    inst = _write_instance(
        tmp_path / f"muni_{field}",
        sources_toml=f'[[source_addition]]\nid = "bund-btw-2025"\n{field} = {toml_value}\n',
    )
    with pytest.raises(
        InstanceConfigError,
        match=rf"sources\.toml.*cannot change shared field '{field}'",
    ):
        load_elections_instance(inst, catalogue_dir=cat)


def test_pipeline_refuses_conflicting_retrieved_on_for_shared_file(tmp_path: Path) -> None:
    """Two active declarations pointing to one archive file with different retrieved_on dates fail."""
    cat = _build_catalogue(tmp_path)
    inst = _write_instance(
        tmp_path / "muni_conflict_date",
        sources_toml=(
            '[[election]]\nslug = "gemeindewahl-2025"\nkind = "municipal_council"\n'
            "date = 2025-05-11\nround = 1\n"
            'title = { de = "Gemeindewahl 2025", en = "Municipal election 2025" }\n'
            '[[election.source]]\nid = "own-gw-2025"\narchive = "bund"\nformat = "federal_zip"\n'
            'file = "btw25.zip"\npublisher = "Bundesamt"\ntitle = "Shared file"\n'
            'official_url = "https://example.invalid/btw25.zip"\n'
            f'sha256 = "{_sha("btw25")}"\nretrieved_on = 2026-12-26\n'
            'licence = "DL-DE-BY-2.0"\nchannel = "official"\nrole = "primary"\n'
        ),
    )
    arch = tmp_path / "arch_bund"
    arch.mkdir()
    (arch / "btw25.zip").write_bytes(b"zip")
    entry = discover_datasets().require("wahlen")

    with pytest.raises(InstanceConfigError, match=r"conflicting retrieved_on"):
        collect_wahlen_pipeline_sources(inst, {"bund": arch}, entry, catalogue_dir=cat)


def test_pipeline_refuses_duplicate_archive_across_publishers(tmp_path: Path) -> None:
    """Two publishers claiming the same load.archive fail pipeline source collection."""
    cat = _build_catalogue(tmp_path)
    inst = _write_instance(tmp_path / "muni_dup_arch")
    (inst / "sources" / "wahlen_local_clash.toml").write_text(
        'id = "wahlen_local_clash"\ndataset = "wahlen"\ntitle = "Local"\n'
        'publisher = "Local Office"\naddress = "https://example.invalid/local"\n'
        'licence = "DL-DE-BY-2.0"\n[load]\narchive = "bund"\norder = 110\n',
        encoding="utf-8",
    )
    arch = tmp_path / "arch_bund"
    arch.mkdir()
    (arch / "btw25.zip").write_bytes(b"zip")
    entry = discover_datasets().require("wahlen")

    with pytest.raises(InstanceConfigError, match=r"load\.archive.*duplicate archive 'bund'"):
        collect_wahlen_pipeline_sources(inst, {"bund": arch}, entry, catalogue_dir=cat)


def test_load_publisher_source_refuses_duplicate_id_between_catalogue_and_instance(
    tmp_path: Path,
) -> None:
    """Loading a publisher id declared in both the catalogue and the instance fails loudly."""
    cat = _build_catalogue(tmp_path)
    inst = _write_instance(tmp_path / "muni_dup_pub")
    (inst / "sources" / "wahlen_bund_g.toml").write_text(
        'id = "wahlen_bund_g"\ndataset = "wahlen"\ntitle = "Local copy"\n'
        'publisher = "Bundesamt"\naddress = "https://example.invalid/bund"\n'
        'licence = "DL-DE-BY-2.0"\n[load]\narchive = "bund"\norder = 80\n',
        encoding="utf-8",
    )

    with pytest.raises(
        InstanceConfigError,
        match=r"duplicate publisher id 'wahlen_bund_g'.*catalogue",
    ):
        load_publisher_source(inst, "wahlen_bund_g", catalogue_dir=cat)
