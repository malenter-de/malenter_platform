"""Unit tests for ``haushalt.instance`` configuration and validation errors."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from haushalt.instance import (
    DocumentNotInStateError,
    InstanceConfigError,
    load_instance,
    load_source,
)

pytestmark = pytest.mark.unit


def _write_instance(root: Path, toml_text: str) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    path = root / "instance.toml"
    path.write_text(toml_text, encoding="utf-8")
    return path


def _write_source(root: Path, stem: str, toml_text: str, state_obj: object) -> tuple[Path, Path]:
    sources = root / "sources"
    sources.mkdir(parents=True, exist_ok=True)
    toml_path = sources / f"{stem}.toml"
    state_path = sources / f"{stem}.state.json"
    toml_path.write_text(toml_text, encoding="utf-8")
    state_path.write_text(json.dumps(state_obj), encoding="utf-8")
    return toml_path, state_path


def test_load_instance_reads_musterstadt_fixture(musterstadt_dir: Path) -> None:
    cfg = load_instance(musterstadt_dir)
    assert cfg.root == musterstadt_dir
    assert cfg.area.ars == "999990000000"
    assert cfg.area.name == "Musterstadt"
    assert cfg.area.level == "municipality"


def test_load_source_reads_musterstadt_fixture_and_finds_document(musterstadt_dir: Path) -> None:
    src = load_source(musterstadt_dir, "budget_documents")
    assert src.id == "musterstadt_budget_documents"
    assert src.title == "Budget documents of Musterstadt"
    assert src.publisher == "Stadt Musterstadt"
    assert src.address == "https://example.invalid/finanzen"
    assert src.licence == "CC-BY-4.0"
    assert src.terms == "Synthetic test fixture"

    doc = src.find_document("Haushaltsplan_2026.pdf")
    assert doc.url == "https://example.invalid/finanzen/Haushaltsplan_2026.pdf"
    assert doc.title == "Haushaltsplan 2026 der Stadt Musterstadt"
    assert doc.kind == "budget_plan"
    assert doc.year == 2026
    assert doc.bytes == 12345

    # Also resolves when passed the declared id instead of the filename stem.
    by_id = load_source(musterstadt_dir, "musterstadt_budget_documents")
    assert by_id.id == src.id


def test_load_source_supports_discover_style_toml_and_empty_document_title(tmp_path: Path) -> None:
    _write_source(
        tmp_path,
        "budget_documents",
        'id = "test_docs"\nbase = "https://example.invalid"\n',
        {
            "source": "test_docs",
            "checked": "2026-12-16T00:00:00+00:00",
            "documents": [
                {
                    "url": "https://example.invalid/files/Haushaltsplan%202026.pdf",
                    "title": "",
                    "kind": "budget_plan",
                    "year": 2026,
                    "bytes": 4200,
                }
            ],
        },
    )

    src = load_source(tmp_path, "budget_documents")
    assert src.id == "test_docs"
    assert src.title == "test_docs"
    assert src.publisher is None
    assert src.address == "https://example.invalid"
    assert src.licence is None
    assert src.terms is None

    doc = src.find_document("Haushaltsplan 2026.pdf")
    assert doc.title == ""
    assert doc.kind == "budget_plan"


@pytest.mark.parametrize(
    ("toml_text", "expected_field"),
    [
        ("", "area"),
        ("[area]\nname = 'Musterstadt'\nlevel = 'municipality'\n", "area.ars"),
        ("[area]\nars = '12345'\nname = 'Musterstadt'\nlevel = 'municipality'\n", "area.ars"),
        (
            "[area]\nars = '99999000000x'\nname = 'Musterstadt'\nlevel = 'municipality'\n",
            "area.ars",
        ),
        ("[area]\nars = '999990000000'\nlevel = 'municipality'\n", "area.name"),
        ("[area]\nars = '999990000000'\nname = '   '\nlevel = 'municipality'\n", "area.name"),
        ("[area]\nars = '999990000000'\nname = 'Musterstadt'\n", "area.level"),
        (
            "[area]\nars = '999990000000'\nname = 'Musterstadt'\nlevel = 'planet'\n",
            "area.level",
        ),
    ],
)
def test_load_instance_errors_name_file_and_field(
    tmp_path: Path, toml_text: str, expected_field: str
) -> None:
    path = _write_instance(tmp_path, toml_text)
    with pytest.raises(InstanceConfigError) as exc_info:
        load_instance(tmp_path)
    message = str(exc_info.value)
    assert str(path) in message
    assert expected_field in message


def test_load_instance_missing_file_names_path(tmp_path: Path) -> None:
    with pytest.raises(InstanceConfigError, match=r"instance\.toml"):
        load_instance(tmp_path)


@pytest.mark.parametrize(
    ("toml_text", "expected_field"),
    [
        ('base = "https://example.invalid"\n', "id"),
        ('id = "src"\n', "base"),
        ('id = "src"\nbase = "https://example.invalid"\ntitle = 123\n', "title"),
        ('id = "src"\nbase = "https://example.invalid"\npublisher = ""\n', "publisher"),
        ('id = "src"\nbase = "https://example.invalid"\nlicence = 99\n', "licence"),
    ],
)
def test_load_source_toml_errors_name_file_and_field(
    tmp_path: Path, toml_text: str, expected_field: str
) -> None:
    toml_path, _ = _write_source(
        tmp_path,
        "docs",
        toml_text,
        {"source": "src", "documents": []},
    )
    with pytest.raises(InstanceConfigError) as exc_info:
        load_source(tmp_path, "docs")
    message = str(exc_info.value)
    assert str(toml_path) in message
    assert expected_field in message


@pytest.mark.parametrize(
    ("state_obj", "expected_field"),
    [
        ({"documents": []}, "source"),
        ({"source": "other", "documents": []}, "source"),
        ({"source": "src"}, "documents"),
        ({"source": "src", "documents": "not-a-list"}, "documents"),
        (
            {
                "source": "src",
                "documents": [{"title": "T", "kind": "budget_plan", "year": 2026, "bytes": 1}],
            },
            "documents[0].url",
        ),
        (
            {
                "source": "src",
                "documents": [
                    {
                        "url": "https://example.invalid/a.pdf",
                        "kind": "budget_plan",
                        "year": 2026,
                        "bytes": 1,
                    }
                ],
            },
            "documents[0].title",
        ),
        (
            {
                "source": "src",
                "documents": [
                    {
                        "url": "https://example.invalid/a.pdf",
                        "title": "T",
                        "year": 2026,
                        "bytes": 1,
                    }
                ],
            },
            "documents[0].kind",
        ),
        (
            {
                "source": "src",
                "documents": [
                    {
                        "url": "https://example.invalid/a.pdf",
                        "title": "T",
                        "kind": "budget_plan",
                        "year": "2026",
                        "bytes": 1,
                    }
                ],
            },
            "documents[0].year",
        ),
        (
            {
                "source": "src",
                "documents": [
                    {
                        "url": "https://example.invalid/a.pdf",
                        "title": "T",
                        "kind": "budget_plan",
                        "year": 2026,
                        "bytes": -5,
                    }
                ],
            },
            "documents[0].bytes",
        ),
        (
            {
                "source": "src",
                "documents": [
                    {
                        "url": "https://example.invalid/a.pdf",
                        "title": "T",
                        "kind": "budget_plan",
                        "year": True,
                        "bytes": 10,
                    }
                ],
            },
            "documents[0].year",
        ),
    ],
)
def test_load_source_state_errors_name_file_and_field(
    tmp_path: Path, state_obj: object, expected_field: str
) -> None:
    _, state_path = _write_source(
        tmp_path,
        "docs",
        'id = "src"\nbase = "https://example.invalid"\n',
        state_obj,
    )
    with pytest.raises(InstanceConfigError) as exc_info:
        load_source(tmp_path, "docs")
    message = str(exc_info.value)
    assert str(state_path) in message
    assert expected_field in message


def test_find_document_rejects_unknown_and_ambiguous_files(tmp_path: Path) -> None:
    _write_source(
        tmp_path,
        "docs",
        'id = "src"\nbase = "https://example.invalid"\n',
        {
            "source": "src",
            "documents": [
                {
                    "url": "https://example.invalid/a/plan.pdf",
                    "title": "A",
                    "kind": "budget_plan",
                    "year": 2026,
                    "bytes": 100,
                },
                {
                    "url": "https://example.invalid/b/plan.pdf",
                    "title": "B",
                    "kind": "budget_plan",
                    "year": 2026,
                    "bytes": 200,
                },
            ],
        },
    )
    src = load_source(tmp_path, "docs")

    with pytest.raises(DocumentNotInStateError, match=r"missing\.pdf"):
        src.find_document("missing.pdf")

    with pytest.raises(DocumentNotInStateError, match="multiple entries"):
        src.find_document("plan.pdf")

    # File size disambiguates when two URLs share a filename with different sizes.
    assert src.find_document("plan.pdf", file_bytes=200).url == "https://example.invalid/b/plan.pdf"
