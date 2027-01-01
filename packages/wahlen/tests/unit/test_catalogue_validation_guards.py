"""Unit tests exercising catalogue source-addition, pipeline and publisher validation guards."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from malenter.datasets import discover_datasets
from malenter.instance import InstanceConfigError
from malenter.load import LoadError
from wahlen.catalogue import load_catalogue
from wahlen.instance import load_elections_instance
from wahlen.load_source import load_publisher_source, resolve_election_file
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


def _source(
    table: str,
    sid: str,
    *,
    file: str = "btw25.zip",
    sha: str = "btw25",
    url: str = "https://example.invalid/btw25.zip",
    role: str = "primary",
    fmt: str = "federal_zip",
    archive: str = "bund",
) -> str:
    return (
        f'[[{table}.source]]\nid = "{sid}"\narchive = "{archive}"\nformat = "{fmt}"\n'
        f'file = "{file}"\npublisher = "Bundesamt"\ntitle = "File"\nofficial_url = "{url}"\n'
        f'sha256 = "{_sha(sha)}"\nretrieved_on = 2026-12-25\n'
        f'licence = "DL-DE-BY-2.0"\nchannel = "official"\nrole = "{role}"\n'
    )


_OWN_ELECTION = (
    '[[election]]\nslug = "gemeindewahl-2025"\nkind = "municipal_council"\n'
    "date = 2025-05-11\nround = 1\n"
    'title = { de = "Gemeindewahl 2025", en = "Municipal election 2025" }\n'
)
_ADDITION = '[[addition]]\nslug = "bundestagswahl-2025"\n'
_REASON = 'reason = { de = "Nicht gebraucht.", en = "Not needed." }\n'


@pytest.mark.parametrize(
    ("sources_toml", "match"),
    [
        pytest.param(
            _OWN_ELECTION + _source("election", "own-gw", sha="other"),
            r"sources\.toml.*election\.source\.sha256.*gemeindewahl-2025.*btw25\.zip.*bund-btw-2025",
            id="own election gives a shared file another checksum",
        ),
        pytest.param(
            _OWN_ELECTION + _source("election", "own-gw", url="https://example.invalid/copy.zip"),
            r"sources\.toml.*election\.source\.official_url.*gemeindewahl-2025.*btw25\.zip",
            id="own election gives a shared file another address",
        ),
        pytest.param(
            _ADDITION
            + _source(
                "addition", "copy", url="https://example.invalid/copy.zip", role="second_source"
            ),
            r"sources\.toml.*source\.official_url.*bundestagswahl-2025.*btw25\.zip",
            id="addition gives a shared file another address",
        ),
        pytest.param(
            _ADDITION + _source("addition", "copy", role="second_source"),
            r"sources\.toml.*source\.file.*bundestagswahl-2025.*btw25\.zip.*a second time",
            id="election compared with the file it was read from",
        ),
        pytest.param(
            _OWN_ELECTION + _source("election", "bund-btw-2025", file="own.zip", sha="own"),
            r"sources\.toml.*election\.source\.id.*bund-btw-2025.*already declared",
            id="own election reuses a shared source id",
        ),
        pytest.param(
            '[[without]]\nslug = "bundestagswahl-2025"\n'
            + _REASON
            + _ADDITION
            + 'note = { de = "Hinweis.", en = "Note." }\n',
            r"sources\.toml.*bundestagswahl-2025.*both excluded.*\[\[addition\]\]",
            id="election left out and amended",
        ),
        pytest.param(
            '[[without]]\nid = "bund-btw-2025"\n'
            + _REASON
            + '[[source_addition]]\nid = "bund-btw-2025"\nrole = "second_source"\n',
            r"sources\.toml.*bund-btw-2025.*excluded under.*\[\[source_addition\]\]",
            id="file left out and amended",
        ),
        pytest.param(
            '[[without]]\nid = "bund-btw-2025"\n' + _REASON,
            r"sources\.toml.*bundestagswahl-2025.*exactly 1 primary source, got 0",
            id="only primary file left out",
        ),
        pytest.param(
            '[[source_addition]]\nid = "bund-js-2025"\nrole = "reference"\n',
            r"sources\.toml.*role.*bund-js-2025",
            id="reference role on a format without area totals",
        ),
    ],
)
def test_instance_refuses_contradictions_to_shared_declarations(
    tmp_path: Path, sources_toml: str, match: str
) -> None:
    """Each contradiction to a shared declaration stops, naming the file, the field and the entry."""
    cat = _build_catalogue(tmp_path)
    federal = cat / "country" / "elections_federal.toml"
    federal.write_text(
        federal.read_text(encoding="utf-8")
        + _source(
            "election",
            "bund-js-2025",
            file="r.js",
            sha="js",
            url="https://example.invalid/r.js",
            role="second_source",
            fmt="pcwahl_js",
        ),
        encoding="utf-8",
    )
    inst = _write_instance(tmp_path / "muni", sources_toml=sources_toml)
    with pytest.raises(InstanceConfigError, match=match):
        load_elections_instance(inst, catalogue_dir=cat)


def test_second_election_on_a_shared_file_with_equal_facts_is_allowed(tmp_path: Path) -> None:
    """One report may carry several elections: another election may name the same file."""
    cat = _build_catalogue(tmp_path)
    inst = _write_instance(
        tmp_path / "muni", sources_toml=_OWN_ELECTION + _source("election", "own-gw")
    )
    cfg = load_elections_instance(inst, catalogue_dir=cat)
    assert {e.slug for e in cfg.elections} == {"bundestagswahl-2025", "gemeindewahl-2025"}


def test_shared_file_left_out_can_be_declared_by_the_instance(tmp_path: Path) -> None:
    """An instance that leaves a shared source out may read the same file under its own id."""
    cat = _build_catalogue(tmp_path)
    inst = _write_instance(
        tmp_path / "muni",
        sources_toml='[[without]]\nid = "bund-btw-2025"\n'
        + _REASON
        + _ADDITION
        + _source("addition", "own-btw"),
    )
    cfg = load_elections_instance(inst, catalogue_dir=cat)
    assert [s.meta.id for s in cfg.elections[0].sources] == ["own-btw"]


@pytest.mark.parametrize(
    ("kind", "source_id", "match"),
    [
        ("state", "st91-btw", r"elections_state\.toml.*election\.kind.*bundestagswahl-2025"),
        (
            "federal",
            "bund-btw-2025",
            r"elections_state\.toml.*election\.source\.id.*duplicate source id 'bund-btw-2025'",
        ),
    ],
)
def test_state_catalogue_refuses_contradictions_to_the_country(
    tmp_path: Path, kind: str, source_id: str, match: str
) -> None:
    """A state entry may neither change a country election's kind nor reuse a country source id."""
    cat = _build_catalogue(tmp_path)
    state = cat / "states" / "91"
    state.mkdir(parents=True)
    (state / "elections_state.toml").write_text(
        f'[[election]]\nslug = "bundestagswahl-2025"\nkind = "{kind}"\n'
        "date = 2025-02-23\nround = 1\n"
        'title = { de = "Bundestagswahl 2025", en = "Federal election 2025" }\n'
        + _source("election", source_id, file="st.zip", sha="st", role="second_source"),
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError, match=match):
        load_catalogue(cat)


def test_loader_messages_name_the_catalogue_file_of_a_shared_declaration(tmp_path: Path) -> None:
    """An ambiguous file and an unneeded companion point to the file that holds the declaration."""
    cat = _build_catalogue(tmp_path)
    inst = _write_instance(
        tmp_path / "muni", sources_toml=_OWN_ELECTION + _source("election", "own-gw")
    )
    cfg = load_elections_instance(inst, catalogue_dir=cat)
    pub = load_publisher_source(inst, "wahlen_bund_g", catalogue_dir=cat)
    archive_file = tmp_path / "btw25.zip"
    archive_file.write_bytes(b"zip")

    with pytest.raises(
        LoadError,
        match=(
            r"bund-btw-2025 in catalogue/country/elections_federal\.toml, "
            r"own-gw in elections/sources\.toml"
        ),
    ):
        resolve_election_file(cfg, pub, archive_file)
    with pytest.raises(LoadError, match=r"companion workbook in catalogue/country/elections_fed"):
        resolve_election_file(
            cfg, pub, archive_file, companion=archive_file, source_id="bund-btw-2025"
        )
