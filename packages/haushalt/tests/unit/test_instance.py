"""Unit tests for ``haushalt.instance`` configuration and validation errors."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from haushalt.instance import (
    Amend,
    Assign,
    CorrectionGroup,
    CorrectionsError,
    DatasetConfig,
    DocumentNotInStateError,
    HoldBack,
    InstanceConfigError,
    PortalConfig,
    Refile,
    SourceConfig,
    StateDocument,
    load_corrections,
    load_instance,
    load_source,
    validate_corrections,
)
from haushaltsrecht import SCHLESWIG_HOLSTEIN

pytestmark = pytest.mark.unit


def _write_instance(root: Path, toml_text: str, *, with_state: bool = True) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    path = root / "instance.toml"
    body = f'state = "SH"\n{toml_text}' if with_state and "state =" not in toml_text else toml_text
    path.write_text(body, encoding="utf-8")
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


def test_load_source_supports_base_fallback_and_empty_document_title(tmp_path: Path) -> None:
    _write_source(
        tmp_path,
        "budget_documents",
        (
            'id = "test_docs"\n'
            'title = "Budget documents of Teststadt"\n'
            'publisher = "Stadt Teststadt"\n'
            'base = "https://example.invalid"\n'
        ),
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
    assert src.title == "Budget documents of Teststadt"
    assert src.publisher == "Stadt Teststadt"
    assert src.address == "https://example.invalid"
    assert src.licence is None
    assert src.terms is None

    doc = src.find_document("Haushaltsplan 2026.pdf")
    assert doc.title == ""
    assert doc.kind == "budget_plan"


@pytest.mark.parametrize(
    ("toml_text", "expected_field"),
    [
        ('id = "test_docs"\nbase = "https://example.invalid"\n', "title"),
        (
            'id = "test_docs"\ntitle = "Docs"\nbase = "https://example.invalid"\n',
            "publisher",
        ),
    ],
)
def test_load_source_requires_title_and_publisher(
    tmp_path: Path, toml_text: str, expected_field: str
) -> None:
    toml_path, _ = _write_source(
        tmp_path,
        "budget_documents",
        toml_text,
        {"source": "test_docs", "documents": []},
    )
    with pytest.raises(InstanceConfigError) as exc_info:
        load_source(tmp_path, "budget_documents")
    message = str(exc_info.value)
    assert str(toml_path) in message
    assert f"field '{expected_field}'" in message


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
    assert f"field '{expected_field}'" in message


def test_load_instance_missing_file_names_path(tmp_path: Path) -> None:
    with pytest.raises(InstanceConfigError, match=r"instance\.toml"):
        load_instance(tmp_path)


@pytest.mark.parametrize(
    ("toml_text", "expected_field"),
    [
        ('title = "T"\npublisher = "P"\nbase = "https://example.invalid"\n', "id"),
        ('id = "src"\ntitle = "T"\npublisher = "P"\n', "base"),
        ('id = "src"\nbase = "https://example.invalid"\ntitle = 123\npublisher = "P"\n', "title"),
        (
            'id = "src"\nbase = "https://example.invalid"\ntitle = "T"\npublisher = ""\n',
            "publisher",
        ),
        (
            'id = "src"\nbase = "https://example.invalid"\ntitle = "T"\npublisher = "P"\nlicence = 99\n',
            "licence",
        ),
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
    assert f"field '{expected_field}'" in message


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
        'id = "src"\ntitle = "Docs"\npublisher = "Town"\nbase = "https://example.invalid"\n',
        state_obj,
    )
    with pytest.raises(InstanceConfigError) as exc_info:
        load_source(tmp_path, "docs")
    message = str(exc_info.value)
    assert str(state_path) in message
    assert f"field '{expected_field}'" in message


def test_find_document_rejects_unknown_and_ambiguous_files(tmp_path: Path) -> None:
    _write_source(
        tmp_path,
        "docs",
        'id = "src"\ntitle = "Docs"\npublisher = "Town"\nbase = "https://example.invalid"\n',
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


def test_load_instance_requires_root_levels_and_accepts_top_or_framework(tmp_path: Path) -> None:
    # Omitting root_levels altogether is an error naming file and field.
    path = _write_instance(
        tmp_path,
        '[area]\nars = "999990000000"\nname = "Musterstadt"\nlevel = "municipality"\n',
    )
    with pytest.raises(InstanceConfigError) as exc_info:
        load_instance(tmp_path)
    assert str(path) in str(exc_info.value)
    assert "field 'root_levels'" in str(exc_info.value)

    # Empty root_levels list is also rejected.
    _write_instance(
        tmp_path,
        "root_levels = []\n"
        '[area]\nars = "999990000000"\nname = "Musterstadt"\nlevel = "municipality"\n',
    )
    with pytest.raises(InstanceConfigError, match=r"field 'root_levels'"):
        load_instance(tmp_path)

    _write_instance(
        tmp_path,
        (
            'root_levels = ["Kernhaushalt"]\n'
            '[area]\nars = "999990000000"\nname = "Musterstadt"\nlevel = "municipality"\n'
            '[framework]\nkey_levels = ["Produktgruppe", "Produkt"]\n'
            '[project]\nname = "Open Budget Demo"\n'
        ),
    )
    cfg2 = load_instance(tmp_path)
    assert cfg2.framework.key_levels == ("Produktgruppe", "Produkt")
    assert cfg2.root_levels == ("Kernhaushalt",)
    assert cfg2.project_name == "Open Budget Demo"

    # Also accepts root_levels inside [framework] when omitted at top level.
    _write_instance(
        tmp_path,
        (
            '[area]\nars = "999990000000"\nname = "Musterstadt"\nlevel = "municipality"\n'
            '[framework]\nkey_levels = ["Produkt"]\nroot_levels = ["Gesamtplan"]\n'
            '[framework.areas_en]\n"1" = "Central administration"\n"2" = "Schools and culture"\n'
        ),
    )
    cfg3 = load_instance(tmp_path)
    assert cfg3.root_levels == ("Gesamtplan",)
    assert cfg3.framework.key_levels == ("Produkt",)
    assert cfg3.framework.areas_en == (
        ("1", "Central administration"),
        ("2", "Schools and culture"),
    )


@pytest.mark.parametrize(
    ("top_toml", "tail_toml", "expected_field"),
    [
        ('framework = "bad"\n', "", "framework"),
        (
            'state = "SH"\nroot_levels = ["Gesamtbudget"]\n',
            '[framework]\nkey_levels = "Produkt"\n',
            "framework.key_levels",
        ),
        (
            'state = "SH"\nroot_levels = ["Gesamtbudget"]\n',
            '[framework]\nkey_levels = [""]\n',
            "framework.key_levels[0]",
        ),
        (
            'state = "SH"\nroot_levels = ["Gesamtbudget"]\n',
            "[framework]\nkey_levels = [123]\n",
            "framework.key_levels[0]",
        ),
        (
            'state = "SH"\nroot_levels = ["Gesamtbudget"]\n',
            '[framework]\nareas_en = "bad"\n',
            "framework.areas_en",
        ),
        (
            'state = "SH"\nroot_levels = ["Gesamtbudget"]\n',
            '[framework.areas_en]\n"1" = ""\n',
            "framework.areas_en.1",
        ),
        (
            'state = "SH"\nroot_levels = ["Gesamtbudget"]\n',
            '[framework.areas_en]\n"1" = 42\n',
            "framework.areas_en.1",
        ),
        ('root_levels = "Gesamtbudget"\n', "", "root_levels"),
        ('root_levels = ["  "]\n', "", "root_levels[0]"),
        ('root_levels = ["A"]\n', '[framework]\nroot_levels = ["B"]\n', "root_levels"),
        ('state = "SH"\nroot_levels = ["Gesamtbudget"]\nproject = "bad"\n', "", "project"),
        (
            'state = "SH"\nroot_levels = ["Gesamtbudget"]\n',
            '[project]\nname = ""\n',
            "project.name",
        ),
    ],
)
def test_load_instance_optional_section_errors(
    tmp_path: Path, top_toml: str, tail_toml: str, expected_field: str
) -> None:
    area = '[area]\nars = "999990000000"\nname = "Musterstadt"\nlevel = "municipality"\n'
    path = _write_instance(tmp_path, top_toml + area + tail_toml)
    with pytest.raises(InstanceConfigError) as exc_info:
        load_instance(tmp_path)
    message = str(exc_info.value)
    assert str(path) in message
    assert f"field '{expected_field}'" in message


def test_load_corrections_absent_and_valid(tmp_path: Path) -> None:
    assert load_corrections(tmp_path, profile=SCHLESWIG_HOLSTEIN) == ()

    corrections_path = tmp_path / "corrections.toml"
    corrections_path.write_text(
        (
            "[[hold_back]]\n"
            "plan_year = 2026\n"
            'level = "Produktgruppe"\n'
            'key = "551"\n'
            'statement = "result"\n'
            'reason = "Wrong unit attributed in source PDF"\n\n'
            "[[hold_back]]\n"
            "plan_year = 2025\n"
            'level = "Produktbudget"\n'
            'key = "120101"\n'
            'reason = "Duplicate print on page 99"\n'
        ),
        encoding="utf-8",
    )
    entries = load_corrections(tmp_path, profile=SCHLESWIG_HOLSTEIN)
    assert entries == (
        HoldBack(
            plan_year=2026,
            level="Produktgruppe",
            key="551",
            statement="result",
            reason="Wrong unit attributed in source PDF",
        ),
        HoldBack(
            plan_year=2025,
            level="Produktbudget",
            key="120101",
            statement=None,
            reason="Duplicate print on page 99",
        ),
    )


@pytest.mark.parametrize(
    ("toml_text", "expected_fragment"),
    [
        ("not valid toml === [", "failed to parse TOML"),
        ("unknown_key = 1\n", "unknown_key"),
        ('hold_back = "not-a-list"\n', "hold_back"),
        (
            '[[hold_back]]\nplan_year = 2026\nlevel = "A"\nkey = "1"\nreason = "r"\nextra = 1\n',
            "hold_back[0].extra",
        ),
        (
            '[[hold_back]]\nlevel = "A"\nkey = "1"\nreason = "r"\n',
            "hold_back[0].plan_year",
        ),
        (
            '[[hold_back]]\nplan_year = true\nlevel = "A"\nkey = "1"\nreason = "r"\n',
            "hold_back[0].plan_year",
        ),
        (
            '[[hold_back]]\nplan_year = 0\nlevel = "A"\nkey = "1"\nreason = "r"\n',
            "hold_back[0].plan_year",
        ),
        (
            '[[hold_back]]\nplan_year = 2026\nkey = "1"\nreason = "r"\n',
            "hold_back[0].level",
        ),
        (
            '[[hold_back]]\nplan_year = 2026\nlevel = ""\nkey = "1"\nreason = "r"\n',
            "hold_back[0].level",
        ),
        (
            '[[hold_back]]\nplan_year = 2026\nlevel = "A"\nkey = "  "\nreason = "r"\n',
            "hold_back[0].key",
        ),
        (
            '[[hold_back]]\nplan_year = 2026\nlevel = "A"\nkey = "1"\n',
            "hold_back[0].reason",
        ),
        (
            '[[hold_back]]\nplan_year = 2026\nlevel = "A"\nkey = "1"\nreason = ""\n',
            "hold_back[0].reason",
        ),
        (
            '[[hold_back]]\nplan_year = 2026\nlevel = "A"\nkey = "1"\n'
            'statement = "other"\nreason = "r"\n',
            "hold_back[0].statement",
        ),
    ],
)
def test_load_corrections_rejects_invalid_entries(
    tmp_path: Path, toml_text: str, expected_fragment: str
) -> None:
    path = tmp_path / "corrections.toml"
    path.write_text(toml_text, encoding="utf-8")
    with pytest.raises(CorrectionsError) as exc_info:
        load_corrections(tmp_path, profile=SCHLESWIG_HOLSTEIN)
    message = str(exc_info.value)
    assert str(path) in message
    if expected_fragment == "failed to parse TOML":
        assert expected_fragment in message
    else:
        assert f"field '{expected_fragment}'" in message


def test_load_corrections_allows_omitting_key_for_keyless_unit(tmp_path: Path) -> None:
    path = tmp_path / "corrections.toml"
    path.write_text(
        (
            "[[hold_back]]\n"
            "plan_year = 2026\n"
            'level = "Gesamtbudget"\n'
            'statement = "result"\n'
            'reason = "Misread total page"\n'
        ),
        encoding="utf-8",
    )
    entries = load_corrections(tmp_path, profile=SCHLESWIG_HOLSTEIN)
    assert entries == (
        HoldBack(
            plan_year=2026,
            level="Gesamtbudget",
            key=None,
            statement="result",
            reason="Misread total page",
        ),
    )


def test_load_corrections_accepts_slug_alone_or_alongside_level_and_key(tmp_path: Path) -> None:
    path = tmp_path / "corrections.toml"
    path.write_text(
        (
            "[[hold_back]]\n"
            "plan_year = 2026\n"
            'slug = "1203-produktgruppe-551"\n'
            'reason = "Only 1203 is misprinted"\n\n'
            "[[hold_back]]\n"
            "plan_year = 2026\n"
            'level = "Produktgruppe"\n'
            'key = "551"\n'
            'slug = "1204-produktgruppe-551"\n'
            'statement = "result"\n'
            'reason = "Only 1204 result is misprinted"\n'
        ),
        encoding="utf-8",
    )
    entries = load_corrections(tmp_path, profile=SCHLESWIG_HOLSTEIN)
    assert entries == (
        HoldBack(
            plan_year=2026,
            slug="1203-produktgruppe-551",
            reason="Only 1203 is misprinted",
        ),
        HoldBack(
            plan_year=2026,
            level="Produktgruppe",
            key="551",
            slug="1204-produktgruppe-551",
            statement="result",
            reason="Only 1204 result is misprinted",
        ),
    )

    path.write_text(
        '[[hold_back]]\nplan_year = 2026\nslug = "  "\nreason = "blank slug"\n',
        encoding="utf-8",
    )
    with pytest.raises(CorrectionsError) as exc_info:
        load_corrections(tmp_path, profile=SCHLESWIG_HOLSTEIN)
    assert "field 'hold_back[0].slug'" in str(exc_info.value)


def test_load_corrections_parses_refile_alongside_hold_back(tmp_path: Path) -> None:
    path = tmp_path / "corrections.toml"
    path.write_text(
        (
            "[[hold_back]]\n"
            "plan_year = 2025\n"
            'level = "Budgetgruppe"\n'
            'key = "3103"\n'
            'reason = "Whole budget totals printed"\n\n'
            "[[refile]]\n"
            "plan_year = 2022\n"
            "page = 105\n"
            'statement = "result"\n'
            'level = "Produktgruppe"\n'
            'key = "122"\n'
            'slug = "1-12-produktgruppe-122"\n'
            'reason = "PDF prints heading 1.1.1 on the result plan of 1.2.2"\n'
            'note = "Seite 105 druckt die Ueberschrift 1.1.1; die Zahlen gehoeren zu 1.2.2."\n\n'
            "[[refile]]\n"
            "plan_year = 2022\n"
            "page = 230\n"
            'statement = "result"\n'
            'level = "Produktgruppe"\n'
            'key = "546"\n'
            'reason = "PDF prints heading 5.3.7 on the result plan of 5.4.6"\n'
            'note = "Seite 230 druckt die Ueberschrift 5.3.7; die Zahlen gehoeren zu 5.4.6."\n\n'
            "[[amend]]\n"
            "plan_year = 2020\n"
            'statement = "result"\n'
            'level = "Produktgruppe"\n'
            'key = "546"\n'
            "page = 235\n"
            "row = 24\n"
            "column = 6\n"
            "printed = -300\n"
            "corrected = 0\n"
            'note = "Zeile 24 druckt versehentlich -300 EUR; die Summe ergibt sich mit 0 EUR."\n\n'
            "[[amend]]\n"
            "plan_year = 2020\n"
            'statement = "financial"\n'
            'level = "Gesamthaushalt"\n'
            "page = 95\n"
            "row = 45\n"
            "column = 6\n"
            "corrected = -1759218\n"
            'note = "Der Anfangsbestand 2020 fehlt im Druck und entspricht dem Endbestand 2019."\n\n'
            "[[amend]]\n"
            "plan_year = 2020\n"
            'statement = "result"\n'
            'level = "Produktgruppe"\n'
            'key = "612"\n'
            'slug = "8-61-produktgruppe-612"\n'
            "page = 300\n"
            "row = 7\n"
            'item = "4562000"\n'
            "column = 6\n"
            "printed = 0\n"
            "corrected = 1000\n"
            'note = "Konto 4562000 traegt 1.000 EUR."\n'
        ),
        encoding="utf-8",
    )
    entries = load_corrections(tmp_path, profile=SCHLESWIG_HOLSTEIN)
    assert entries == (
        HoldBack(
            plan_year=2025,
            level="Budgetgruppe",
            key="3103",
            reason="Whole budget totals printed",
        ),
        Refile(
            plan_year=2022,
            page=105,
            statement="result",
            level="Produktgruppe",
            key="122",
            slug="1-12-produktgruppe-122",
            reason="PDF prints heading 1.1.1 on the result plan of 1.2.2",
            note="Seite 105 druckt die Ueberschrift 1.1.1; die Zahlen gehoeren zu 1.2.2.",
        ),
        Refile(
            plan_year=2022,
            page=230,
            statement="result",
            level="Produktgruppe",
            key="546",
            slug=None,
            reason="PDF prints heading 5.3.7 on the result plan of 5.4.6",
            note="Seite 230 druckt die Ueberschrift 5.3.7; die Zahlen gehoeren zu 5.4.6.",
        ),
        Amend(
            plan_year=2020,
            statement="result",
            level="Produktgruppe",
            key="546",
            page=235,
            row=24,
            column=6,
            printed=-300,
            corrected=0,
            note="Zeile 24 druckt versehentlich -300 EUR; die Summe ergibt sich mit 0 EUR.",
        ),
        Amend(
            plan_year=2020,
            statement="financial",
            level="Gesamthaushalt",
            key=None,
            page=95,
            row=45,
            column=6,
            printed=None,
            corrected=-1759218,
            note="Der Anfangsbestand 2020 fehlt im Druck und entspricht dem Endbestand 2019.",
        ),
        Amend(
            plan_year=2020,
            statement="result",
            level="Produktgruppe",
            key="612",
            slug="8-61-produktgruppe-612",
            page=300,
            row=7,
            item="4562000",
            column=6,
            printed=0,
            corrected=1000,
            note="Konto 4562000 traegt 1.000 EUR.",
        ),
    )


@pytest.mark.parametrize(
    ("toml_text", "expected_fragment"),
    [
        ('refile = "not-a-list"\n', "refile"),
        (
            '[[refile]]\nplan_year = 2022\npage = 105\nstatement = "result"\n'
            'level = "Produktgruppe"\nkey = "122"\nreason = "r"\nnote = "n"\nextra = 1\n',
            "refile[0].extra",
        ),
        (
            '[[refile]]\npage = 105\nstatement = "result"\n'
            'level = "Produktgruppe"\nkey = "122"\nreason = "r"\nnote = "n"\n',
            "refile[0].plan_year",
        ),
        (
            '[[refile]]\nplan_year = 2022\nstatement = "result"\n'
            'level = "Produktgruppe"\nkey = "122"\nreason = "r"\nnote = "n"\n',
            "refile[0].page",
        ),
        (
            '[[refile]]\nplan_year = 2022\npage = 0\nstatement = "result"\n'
            'level = "Produktgruppe"\nkey = "122"\nreason = "r"\nnote = "n"\n',
            "refile[0].page",
        ),
        (
            '[[refile]]\nplan_year = 2022\npage = true\nstatement = "result"\n'
            'level = "Produktgruppe"\nkey = "122"\nreason = "r"\nnote = "n"\n',
            "refile[0].page",
        ),
        (
            "[[refile]]\nplan_year = 2022\npage = 105\n"
            'level = "Produktgruppe"\nkey = "122"\nreason = "r"\nnote = "n"\n',
            "refile[0].statement",
        ),
        (
            '[[refile]]\nplan_year = 2022\npage = 105\nstatement = "other"\n'
            'level = "Produktgruppe"\nkey = "122"\nreason = "r"\nnote = "n"\n',
            "refile[0].statement",
        ),
        (
            '[[refile]]\nplan_year = 2022\npage = 105\nstatement = "result"\n'
            'key = "122"\nreason = "r"\nnote = "n"\n',
            "refile[0].level",
        ),
        (
            '[[refile]]\nplan_year = 2022\npage = 105\nstatement = "result"\n'
            'level = "Produktgruppe"\nreason = "r"\nnote = "n"\n',
            "refile[0].key",
        ),
        (
            '[[refile]]\nplan_year = 2022\npage = 105\nstatement = "result"\n'
            'level = "Produktgruppe"\nkey = " "\nreason = "r"\nnote = "n"\n',
            "refile[0].key",
        ),
        (
            '[[refile]]\nplan_year = 2022\npage = 105\nstatement = "result"\n'
            'level = "Produktgruppe"\nkey = "122"\nnote = "n"\n',
            "refile[0].reason",
        ),
        (
            '[[refile]]\nplan_year = 2022\npage = 105\nstatement = "result"\n'
            'level = "Produktgruppe"\nkey = "122"\nslug = " "\nreason = "r"\nnote = "n"\n',
            "refile[0].slug",
        ),
        (
            '[[refile]]\nplan_year = 2022\npage = 105\nstatement = "result"\n'
            'level = "Produktgruppe"\nkey = "122"\nreason = "r"\n',
            "refile[0].note",
        ),
        (
            '[[refile]]\nplan_year = 2022\npage = 105\nstatement = "result"\n'
            'level = "Produktgruppe"\nkey = "122"\nreason = "r"\nnote = "   "\n',
            "refile[0].note",
        ),
    ],
)
def test_load_corrections_rejects_invalid_refile_entries(
    tmp_path: Path, toml_text: str, expected_fragment: str
) -> None:
    path = tmp_path / "corrections.toml"
    path.write_text(toml_text, encoding="utf-8")
    with pytest.raises(CorrectionsError) as exc_info:
        load_corrections(tmp_path, profile=SCHLESWIG_HOLSTEIN)
    message = str(exc_info.value)
    assert str(path) in message
    assert f"field '{expected_fragment}'" in message


@pytest.mark.parametrize(
    ("toml_text", "expected_fragment"),
    [
        ('amend = "not-a-list"\n', "amend"),
        (
            '[[amend]]\nplan_year = 2020\nstatement = "result"\nlevel = "Produktgruppe"\n'
            'key = "546"\npage = 235\nrow = 24\ncolumn = 6\nprinted = -300\ncorrected = 0\n'
            'note = "n"\nextra = 1\n',
            "amend[0].extra",
        ),
        (
            '[[amend]]\nstatement = "result"\nlevel = "Produktgruppe"\n'
            'key = "546"\npage = 235\nrow = 24\ncolumn = 6\ncorrected = 0\nnote = "n"\n',
            "amend[0].plan_year",
        ),
        (
            '[[amend]]\nplan_year = true\nstatement = "result"\nlevel = "Produktgruppe"\n'
            'key = "546"\npage = 235\nrow = 24\ncolumn = 6\ncorrected = 0\nnote = "n"\n',
            "amend[0].plan_year",
        ),
        (
            '[[amend]]\nplan_year = 2020\nlevel = "Produktgruppe"\n'
            'key = "546"\npage = 235\nrow = 24\ncolumn = 6\ncorrected = 0\nnote = "n"\n',
            "amend[0].statement",
        ),
        (
            '[[amend]]\nplan_year = 2020\nstatement = "other"\nlevel = "Produktgruppe"\n'
            'key = "546"\npage = 235\nrow = 24\ncolumn = 6\ncorrected = 0\nnote = "n"\n',
            "amend[0].statement",
        ),
        (
            '[[amend]]\nplan_year = 2020\nstatement = "result"\n'
            'key = "546"\npage = 235\nrow = 24\ncolumn = 6\ncorrected = 0\nnote = "n"\n',
            "amend[0].level",
        ),
        (
            '[[amend]]\nplan_year = 2020\nstatement = "result"\nlevel = "Produktgruppe"\n'
            'key = " "\npage = 235\nrow = 24\ncolumn = 6\ncorrected = 0\nnote = "n"\n',
            "amend[0].key",
        ),
        (
            '[[amend]]\nplan_year = 2020\nstatement = "result"\nlevel = "Produktgruppe"\n'
            'slug = " "\npage = 235\nrow = 24\ncolumn = 6\ncorrected = 0\nnote = "n"\n',
            "amend[0].slug",
        ),
        (
            '[[amend]]\nplan_year = 2020\nstatement = "result"\nlevel = "Produktgruppe"\n'
            'key = "546"\nrow = 24\ncolumn = 6\ncorrected = 0\nnote = "n"\n',
            "amend[0].page",
        ),
        (
            '[[amend]]\nplan_year = 2020\nstatement = "result"\nlevel = "Produktgruppe"\n'
            'key = "546"\npage = 0\nrow = 24\ncolumn = 6\ncorrected = 0\nnote = "n"\n',
            "amend[0].page",
        ),
        (
            '[[amend]]\nplan_year = 2020\nstatement = "result"\nlevel = "Produktgruppe"\n'
            'key = "546"\npage = 235\ncolumn = 6\ncorrected = 0\nnote = "n"\n',
            "amend[0].row",
        ),
        (
            '[[amend]]\nplan_year = 2020\nstatement = "result"\nlevel = "Produktgruppe"\n'
            'key = "546"\npage = 235\nrow = 24\nitem = " "\ncolumn = 6\ncorrected = 0\nnote = "n"\n',
            "amend[0].item",
        ),
        (
            '[[amend]]\nplan_year = 2020\nstatement = "result"\nlevel = "Produktgruppe"\n'
            'key = "546"\npage = 235\nrow = 24\ncorrected = 0\nnote = "n"\n',
            "amend[0].column",
        ),
        (
            '[[amend]]\nplan_year = 2020\nstatement = "result"\nlevel = "Produktgruppe"\n'
            'key = "546"\npage = 235\nrow = 24\ncolumn = 6\nprinted = true\ncorrected = 0\nnote = "n"\n',
            "amend[0].printed",
        ),
        (
            '[[amend]]\nplan_year = 2020\nstatement = "result"\nlevel = "Produktgruppe"\n'
            'key = "546"\npage = 235\nrow = 24\ncolumn = 6\nprinted = -300\nnote = "n"\n',
            "amend[0].corrected",
        ),
        (
            '[[amend]]\nplan_year = 2020\nstatement = "result"\nlevel = "Produktgruppe"\n'
            'key = "546"\npage = 235\nrow = 24\ncolumn = 6\nprinted = -300\ncorrected = -300\nnote = "n"\n',
            "amend[0].corrected",
        ),
        (
            '[[amend]]\nplan_year = 2020\nstatement = "result"\nlevel = "Produktgruppe"\n'
            'key = "546"\npage = 235\nrow = 24\ncolumn = 6\nprinted = -300\ncorrected = 0\n',
            "amend[0].note",
        ),
        (
            '[[amend]]\nplan_year = 2020\nstatement = "result"\nlevel = "Produktgruppe"\n'
            'key = "546"\npage = 235\nrow = 24\ncolumn = 6\nprinted = -300\ncorrected = 0\nnote = " "\n',
            "amend[0].note",
        ),
    ],
)
def test_load_corrections_rejects_invalid_amend_entries(
    tmp_path: Path, toml_text: str, expected_fragment: str
) -> None:
    path = tmp_path / "corrections.toml"
    path.write_text(toml_text, encoding="utf-8")
    with pytest.raises(CorrectionsError) as exc_info:
        load_corrections(tmp_path, profile=SCHLESWIG_HOLSTEIN)
    message = str(exc_info.value)
    assert str(path) in message
    assert f"field '{expected_fragment}'" in message


def test_load_corrections_rejects_duplicate_amend_for_same_cell(tmp_path: Path) -> None:
    path = tmp_path / "corrections.toml"
    path.write_text(
        (
            "[[amend]]\n"
            "plan_year = 2020\n"
            'statement = "result"\n'
            'level = "Produktgruppe"\n'
            'key = "546"\n'
            "page = 235\n"
            "row = 24\n"
            "column = 6\n"
            "printed = -300\n"
            "corrected = 0\n"
            'note = "Erster Eintrag."\n\n'
            "[[amend]]\n"
            "plan_year = 2020\n"
            'statement = "result"\n'
            'level = "Produktgruppe"\n'
            'key = "546"\n'
            "page = 235\n"
            "row = 24\n"
            "column = 6\n"
            "printed = -300\n"
            "corrected = 100\n"
            'note = "Zweiter Eintrag."\n'
        ),
        encoding="utf-8",
    )
    with pytest.raises(CorrectionsError) as exc_info:
        load_corrections(tmp_path, profile=SCHLESWIG_HOLSTEIN)
    message = str(exc_info.value)
    assert "duplicate amend" in message
    assert "row=24" in message
    assert "column=6" in message


def test_load_corrections_reads_valid_assign_entries(tmp_path: Path) -> None:
    path = tmp_path / "corrections.toml"
    path.write_text(
        (
            "[[assign]]\n"
            "plan_year = 2026\n"
            'slug = "produktbudget-810101"\n'
            'code = "1.2.6"\n'
            'reason = "Product group 1.2.6 Brandschutz per Vorbericht p. 26"\n\n'
            "[[assign]]\n"
            "plan_year = 2025\n"
            'level = "Budgetgruppe"\n'
            'key = "8101"\n'
            'code = "1.2.6.00"\n'
            'reason = "Same unit as 2023 1.2.6"\n\n'
            "[[assign]]\n"
            "plan_year = 2024\n"
            'level = "Sonderbudget"\n'
            'code = "1.2"\n'
            'reason = "Keyless special budget"\n\n'
            "[[assign]]\n"
            "plan_year = 2023\n"
            'level = "Budgetgruppe"\n'
            'key = "100"\n'
            'slug = "1-budgetgruppe-100"\n'
            'code = "1"\n'
            'reason = "Area-level assignment"\n'
        ),
        encoding="utf-8",
    )
    entries = load_corrections(tmp_path, profile=SCHLESWIG_HOLSTEIN)
    assert entries == (
        Assign(
            plan_year=2026,
            slug="produktbudget-810101",
            code="1.2.6",
            reason="Product group 1.2.6 Brandschutz per Vorbericht p. 26",
        ),
        Assign(
            plan_year=2025,
            level="Budgetgruppe",
            key="8101",
            code="1.2.6.00",
            reason="Same unit as 2023 1.2.6",
        ),
        Assign(
            plan_year=2024,
            level="Sonderbudget",
            code="1.2",
            reason="Keyless special budget",
        ),
        Assign(
            plan_year=2023,
            level="Budgetgruppe",
            key="100",
            slug="1-budgetgruppe-100",
            code="1",
            reason="Area-level assignment",
        ),
    )
    assert "slug='produktbudget-810101'" in entries[0].describe()
    assert "code='1.2.6'" in entries[0].describe()
    assert "level='Budgetgruppe'" in entries[1].describe()
    assert "key='8101'" in entries[1].describe()


@pytest.mark.parametrize(
    ("toml_text", "expected_fragment"),
    [
        ('assign = "not-a-list"\n', "assign"),
        ("assign = [123]\n", "assign[0]"),
        (
            '[[assign]]\nplan_year = 2026\nslug = "u"\ncode = "1.2.6"\nreason = "r"\nextra = 1\n',
            "assign[0].extra",
        ),
        (
            '[[assign]]\nslug = "u"\ncode = "1.2.6"\nreason = "r"\n',
            "assign[0].plan_year",
        ),
        (
            '[[assign]]\nplan_year = true\nslug = "u"\ncode = "1.2.6"\nreason = "r"\n',
            "assign[0].plan_year",
        ),
        (
            '[[assign]]\nplan_year = 0\nslug = "u"\ncode = "1.2.6"\nreason = "r"\n',
            "assign[0].plan_year",
        ),
        (
            '[[assign]]\nplan_year = 2026\ncode = "1.2.6"\nreason = "r"\n',
            "assign[0].level",
        ),
        (
            '[[assign]]\nplan_year = 2026\nslug = " "\ncode = "1.2.6"\nreason = "r"\n',
            "assign[0].slug",
        ),
        (
            '[[assign]]\nplan_year = 2026\nlevel = " "\ncode = "1.2.6"\nreason = "r"\n',
            "assign[0].level",
        ),
        (
            '[[assign]]\nplan_year = 2026\nlevel = "Budgetgruppe"\nkey = " "\ncode = "1.2.6"\nreason = "r"\n',
            "assign[0].key",
        ),
        (
            '[[assign]]\nplan_year = 2026\nslug = "u"\nreason = "r"\n',
            "assign[0].code",
        ),
        (
            '[[assign]]\nplan_year = 2026\nslug = "u"\ncode = " "\nreason = "r"\n',
            "assign[0].code",
        ),
        (
            '[[assign]]\nplan_year = 2026\nslug = "u"\ncode = "126"\nreason = "r"\n',
            "assign[0].code",
        ),
        (
            '[[assign]]\nplan_year = 2026\nslug = "u"\ncode = "0.2.6"\nreason = "r"\n',
            "assign[0].code",
        ),
        (
            '[[assign]]\nplan_year = 2026\nslug = "u"\ncode = "1..6"\nreason = "r"\n',
            "assign[0].code",
        ),
        (
            '[[assign]]\nplan_year = 2026\nslug = "u"\ncode = "1.2.6."\nreason = "r"\n',
            "assign[0].code",
        ),
        (
            '[[assign]]\nplan_year = 2026\nslug = "u"\ncode = ".1.2"\nreason = "r"\n',
            "assign[0].code",
        ),
        (
            '[[assign]]\nplan_year = 2026\nslug = "u"\ncode = "1.2.a"\nreason = "r"\n',
            "assign[0].code",
        ),
        (
            '[[assign]]\nplan_year = 2026\nslug = "u"\ncode = "1.2.6.00.1"\nreason = "r"\n',
            "assign[0].code",
        ),
        (
            '[[assign]]\nplan_year = 2026\nslug = "u"\ncode = "9.9.9"\nreason = "r"\n',
            "assign[0].code",
        ),
        (
            '[[assign]]\nplan_year = 2026\nslug = "u"\ncode = "7.1.1"\nreason = "r"\n',
            "assign[0].code",
        ),
        (
            '[[assign]]\nplan_year = 2026\nslug = "u"\ncode = "1.2.6"\n',
            "assign[0].reason",
        ),
        (
            '[[assign]]\nplan_year = 2026\nslug = "u"\ncode = "1.2.6"\nreason = "  "\n',
            "assign[0].reason",
        ),
    ],
)
def test_load_corrections_rejects_invalid_assign_entries(
    tmp_path: Path, toml_text: str, expected_fragment: str
) -> None:
    path = tmp_path / "corrections.toml"
    path.write_text(toml_text, encoding="utf-8")
    with pytest.raises(CorrectionsError) as exc_info:
        load_corrections(tmp_path, profile=SCHLESWIG_HOLSTEIN)
    message = str(exc_info.value)
    assert str(path) in message
    assert f"field '{expected_fragment}'" in message


def test_load_corrections_rejects_duplicate_assign_for_same_unit(tmp_path: Path) -> None:
    path = tmp_path / "corrections.toml"
    path.write_text(
        (
            "[[assign]]\n"
            "plan_year = 2026\n"
            'slug = "unit-a"\n'
            'code = "1.2.6"\n'
            'reason = "First"\n\n'
            "[[assign]]\n"
            "plan_year = 2026\n"
            'slug = "unit-a"\n'
            'code = "1.2.8"\n'
            'reason = "Second"\n'
        ),
        encoding="utf-8",
    )
    with pytest.raises(CorrectionsError) as exc_info:
        load_corrections(tmp_path, profile=SCHLESWIG_HOLSTEIN)
    message = str(exc_info.value)
    assert "duplicate assign" in message
    assert "slug='unit-a'" in message


def test_load_instance_reads_datasets_table_and_defaults_empty(tmp_path: Path) -> None:
    area = (
        'state = "SH"\nroot_levels = ["Gesamtbudget"]\n'
        '[area]\nars = "999990000000"\nname = "Musterstadt"\nlevel = "municipality"\n'
    )
    _write_instance(tmp_path, area)
    assert load_instance(tmp_path).datasets == ()

    _write_instance(
        tmp_path,
        area
        + (
            "\n[datasets.haushalt]\n"
            'title = "Haushalt Musterstadt"\n'
            'description = "Municipal budget plans of Musterstadt"\n'
            'licence = "CC-BY-4.0"\n'
            'cadence = "yearly"\n'
        ),
    )
    cfg = load_instance(tmp_path)
    assert cfg.datasets == (
        DatasetConfig(
            id="haushalt",
            title="Haushalt Musterstadt",
            description="Municipal budget plans of Musterstadt",
            licence="CC-BY-4.0",
            cadence="yearly",
        ),
    )


@pytest.mark.parametrize(
    ("top_toml", "tail_toml", "expected_field"),
    [
        ('datasets = "bad"\n', "", "datasets"),
        ("", '[datasets]\nhaushalt = "bad"\n', "datasets.haushalt"),
        (
            "",
            '[datasets.haushalt]\ndescription = "D"\nlicence = "CC-BY-4.0"\ncadence = "yearly"\n',
            "datasets.haushalt.title",
        ),
        (
            "",
            '[datasets.haushalt]\ntitle = "T"\ndescription = " "\nlicence = "CC-BY-4.0"\ncadence = "yearly"\n',
            "datasets.haushalt.description",
        ),
        (
            "",
            '[datasets.haushalt]\ntitle = "T"\ndescription = "D"\ncadence = "yearly"\n',
            "datasets.haushalt.licence",
        ),
        (
            "",
            '[datasets.haushalt]\ntitle = "T"\ndescription = "D"\nlicence = "Creative Commons 4.0"\ncadence = "yearly"\n',
            "datasets.haushalt.licence",
        ),
        (
            "",
            '[datasets.haushalt]\ntitle = "T"\ndescription = "D"\nlicence = "CC-BY-4.0"\ncadence = "weekly"\n',
            "datasets.haushalt.cadence",
        ),
        (
            "",
            '[datasets.haushalt]\ntitle = "T"\ndescription = "D"\nlicence = "CC-BY-4.0"\ncadence = "yearly"\nlicense = "MIT"\n',
            "datasets.haushalt.license",
        ),
    ],
)
def test_load_instance_rejects_invalid_datasets_entries(
    tmp_path: Path, top_toml: str, tail_toml: str, expected_field: str
) -> None:
    area = (
        'state = "SH"\nroot_levels = ["Gesamtbudget"]\n'
        '[area]\nars = "999990000000"\nname = "Musterstadt"\nlevel = "municipality"\n\n'
    )
    path = _write_instance(tmp_path, top_toml + area + tail_toml)
    with pytest.raises(InstanceConfigError) as exc_info:
        load_instance(tmp_path)
    message = str(exc_info.value)
    assert str(path) in message
    assert f"field '{expected_field}'" in message


def test_load_instance_reads_portal_languages_and_defaults_empty(tmp_path: Path) -> None:
    area = (
        'state = "SH"\nroot_levels = ["Gesamtbudget"]\n'
        '[area]\nars = "999990000000"\nname = "Musterstadt"\nlevel = "municipality"\n'
    )
    framework_de_en = (
        '\n[framework.level_names.de]\nProduktbudget = "Produkt"\n'
        '[framework.level_names.en]\nProduktbudget = "Product"\n'
        '[framework.department_heading.de]\nactual = "Welcher {year}?"\nplanned = "Welcher {year}?"\n'
        '[framework.department_heading.en]\nactual = "Which {year}?"\nplanned = "Which {year}?"\n'
    )
    _write_instance(tmp_path, area)
    assert load_instance(tmp_path).portal == PortalConfig(languages=())

    _write_instance(tmp_path, area + framework_de_en + '\n[portal]\nlanguages = ["de", "en"]\n')
    assert load_instance(tmp_path).portal == PortalConfig(languages=("de", "en"))

    full_portal = (
        area
        + framework_de_en
        + "\n[portal]\n"
        + 'languages = ["de", "en"]\n'
        + 'site = "https://budget.example.invalid"\n'
        + 'project_name = "OpenBudget"\n'
        + 'source_code = "https://code.example.invalid/org/repo"\n'
        + '[portal.project]\nde = "https://example.invalid/"\nen = "https://example.invalid/en/"\n'
        + '[portal.imprint]\nde = "https://example.invalid/impressum/"\nen = "https://example.invalid/en/legal/"\n'
        + '[portal.privacy]\nde = "https://example.invalid/datenschutz/"\nen = "https://example.invalid/en/privacy/"\n'
        + '[portal.accessibility]\nde = "https://example.invalid/barrierefreiheit/"\nen = "https://example.invalid/en/accessibility/"\n'
        + '[portal.feedback]\nde = "https://example.invalid/#budget"\nen = "https://example.invalid/en/#budget"\n'
    )
    _write_instance(tmp_path, full_portal)
    loaded_portal = load_instance(tmp_path).portal
    assert loaded_portal.site == "https://budget.example.invalid"
    assert loaded_portal.project_name == "OpenBudget"
    assert loaded_portal.source_code == "https://code.example.invalid/org/repo"
    assert dict(loaded_portal.imprint) == {
        "de": "https://example.invalid/impressum/",
        "en": "https://example.invalid/en/legal/",
    }


@pytest.mark.parametrize(
    ("top_toml", "tail_toml", "expected_field"),
    [
        ('portal = "de"\n', "", "portal"),
        ("", '[portal]\nunknown = ["de"]\n', "portal.unknown"),
        ("", '[portal]\nlanguages = "de"\n', "portal.languages"),
        ("", "[portal]\nlanguages = []\n", "portal.languages"),
        ("", '[portal]\nlanguages = [""]\n', "portal.languages[0]"),
        ("", '[portal]\nlanguages = ["DE"]\n', "portal.languages[0]"),
        ("", '[portal]\nlanguages = ["english"]\n', "portal.languages[0]"),
        ("", '[portal]\nlanguages = ["de", "de"]\n', "portal.languages[1]"),
        ("", '[portal]\nsite = "not-a-url"\n', "portal.site"),
        ("", '[portal]\nproject_name = "   "\n', "portal.project_name"),
        ("", '[portal]\nsource_code = "ftp://example.invalid/repo"\n', "portal.source_code"),
        ("", '[portal]\nimprint = "https://example.invalid"\n', "portal.imprint"),
        ("", '[portal.imprint]\nde = "not-a-url"\n', "portal.imprint.de"),
        ("", '[portal.privacy]\nDE = "https://example.invalid/p"\n', "portal.privacy.DE"),
    ],
)
def test_load_instance_rejects_invalid_portal_section(
    tmp_path: Path, top_toml: str, tail_toml: str, expected_field: str
) -> None:
    area = (
        'state = "SH"\nroot_levels = ["Gesamtbudget"]\n'
        '[area]\nars = "999990000000"\nname = "Musterstadt"\nlevel = "municipality"\n\n'
    )
    path = _write_instance(tmp_path, top_toml + area + tail_toml)
    with pytest.raises(InstanceConfigError) as exc_info:
        load_instance(tmp_path)
    message = str(exc_info.value)
    assert str(path) in message
    assert f"field '{expected_field}'" in message


def test_load_corrections_accepts_optional_note_en_on_every_entry_kind(tmp_path: Path) -> None:
    (tmp_path / "corrections.toml").write_text(
        (
            "[[hold_back]]\n"
            "plan_year = 2025\n"
            'level = "Budgetgruppe"\n'
            'key = "3103"\n'
            'reason = "whole budget printed"\n'
            'note_en = "Prints the whole budget totals under this unit."\n\n'
            "[[refile]]\n"
            "plan_year = 2022\n"
            "page = 105\n"
            'statement = "result"\n'
            'level = "Produktgruppe"\n'
            'key = "122"\n'
            'reason = "wrong heading"\n'
            'note = "Falsche Überschrift."\n'
            'note_en = "Wrong heading on page 105."\n\n'
            "[[amend]]\n"
            "plan_year = 2020\n"
            'statement = "result"\n'
            'level = "Produktgruppe"\n'
            'key = "546"\n'
            "page = 235\n"
            "row = 24\n"
            "column = 6\n"
            "printed = -300\n"
            "corrected = 0\n"
            'note = "Druckfehler -300 EUR."\n'
            'note_en = "Printing error of -€300."\n\n'
            "[[assign]]\n"
            "plan_year = 2026\n"
            'slug = "produktbudget-810101"\n'
            'code = "1.2.6.00"\n'
            'reason = "Vorbericht p. 26"\n'
            'note_en = "Assigned fire-protection code 1.2.6.00."\n'
        ),
        encoding="utf-8",
    )
    entries = load_corrections(tmp_path, profile=SCHLESWIG_HOLSTEIN)
    assert entries == (
        HoldBack(
            plan_year=2025,
            level="Budgetgruppe",
            key="3103",
            reason="whole budget printed",
            note_en="Prints the whole budget totals under this unit.",
        ),
        Refile(
            plan_year=2022,
            page=105,
            statement="result",
            level="Produktgruppe",
            key="122",
            reason="wrong heading",
            note="Falsche Überschrift.",
            note_en="Wrong heading on page 105.",
        ),
        Amend(
            plan_year=2020,
            statement="result",
            level="Produktgruppe",
            key="546",
            page=235,
            row=24,
            column=6,
            printed=-300,
            corrected=0,
            note="Druckfehler -300 EUR.",
            note_en="Printing error of -€300.",
        ),
        Assign(
            plan_year=2026,
            slug="produktbudget-810101",
            code="1.2.6.00",
            reason="Vorbericht p. 26",
            note_en="Assigned fire-protection code 1.2.6.00.",
        ),
    )


@pytest.mark.parametrize(
    ("toml_text", "expected_field"),
    [
        (
            '[[hold_back]]\nplan_year = 2025\nlevel = "Budgetgruppe"\nkey = "3103"\n'
            'reason = "bad"\nnote_en = "   "\n',
            "hold_back[0].note_en",
        ),
        (
            '[[refile]]\nplan_year = 2022\npage = 105\nstatement = "result"\n'
            'level = "Produktgruppe"\nkey = "122"\nreason = "r"\nnote = "n"\nnote_en = 42\n',
            "refile[0].note_en",
        ),
        (
            '[[amend]]\nplan_year = 2020\nstatement = "result"\nlevel = "Produktgruppe"\n'
            'key = "546"\npage = 235\nrow = 24\ncolumn = 6\nprinted = -300\ncorrected = 0\n'
            'note = "n"\nnote_en = ""\n',
            "amend[0].note_en",
        ),
        (
            '[[assign]]\nplan_year = 2026\nslug = "u"\ncode = "1.2.6"\nreason = "r"\n'
            "note_en = false\n",
            "assign[0].note_en",
        ),
    ],
)
def test_load_corrections_rejects_blank_or_non_string_note_en(
    tmp_path: Path, toml_text: str, expected_field: str
) -> None:
    path = tmp_path / "corrections.toml"
    path.write_text(toml_text, encoding="utf-8")
    with pytest.raises(CorrectionsError) as exc_info:
        load_corrections(tmp_path, profile=SCHLESWIG_HOLSTEIN)
    message = str(exc_info.value)
    assert str(path) in message
    assert f"field '{expected_field}'" in message


@pytest.mark.parametrize(
    ("toml_text", "expected_field", "expected_entry_fragment"),
    [
        (
            '[[hold_back]]\nplan_year = 2025\nlevel = "Budgetgruppe"\nkey = "3103"\n'
            'reason = "whole budget"\n',
            "hold_back[0].note_en",
            "key='3103'",
        ),
        (
            '[[refile]]\nplan_year = 2022\npage = 105\nstatement = "result"\n'
            'level = "Produktgruppe"\nkey = "122"\nreason = "r"\nnote = "n"\n',
            "refile[0].note_en",
            "page=105",
        ),
        (
            '[[amend]]\nplan_year = 2020\nstatement = "result"\nlevel = "Produktgruppe"\n'
            'key = "546"\npage = 235\nrow = 24\ncolumn = 6\nprinted = -300\ncorrected = 0\n'
            'note = "n"\n',
            "amend[0].note_en",
            "row=24",
        ),
        (
            '[[assign]]\nplan_year = 2026\nslug = "produktbudget-810101"\n'
            'code = "1.2.6.00"\nreason = "r"\n',
            "assign[0].note_en",
            "slug='produktbudget-810101'",
        ),
        (
            "[[supplement_unit]]\nplan_year = 2026\nsupplement = 1\n"
            'supplement_key = "12600"\nplan_slug = "produktbudget-810101"\nreason = "r"\n',
            "supplement_unit[0].note_en",
            "supplement_key='12600'",
        ),
    ],
)
@pytest.mark.parametrize("english_lang", ["en", "en-gb"])
def test_load_corrections_requires_note_en_when_instance_declares_english(
    tmp_path: Path,
    english_lang: str,
    toml_text: str,
    expected_field: str,
    expected_entry_fragment: str,
) -> None:
    framework_de = (
        '[framework.level_names.de]\nProduktbudget = "Produkt"\n'
        '[framework.department_heading.de]\nactual = "Welcher {year}?"\nplanned = "Welcher {year}?"\n'
    )
    framework_de_en = (
        framework_de
        + '[framework.level_names.en]\nProduktbudget = "Product"\n'
        + '[framework.department_heading.en]\nactual = "Which {year}?"\nplanned = "Which {year}?"\n'
    )
    _write_instance(
        tmp_path,
        'state = "SH"\nroot_levels = ["Gesamtbudget"]\n'
        '[area]\nars = "999990000000"\nname = "Musterstadt"\nlevel = "municipality"\n\n'
        + framework_de_en
        + f'\n[portal]\nlanguages = ["de", "{english_lang}"]\n',
    )
    corr_path = tmp_path / "corrections.toml"
    corr_path.write_text(toml_text, encoding="utf-8")

    with pytest.raises(CorrectionsError) as exc_info:
        load_corrections(tmp_path, profile=SCHLESWIG_HOLSTEIN)
    message = str(exc_info.value)
    assert str(corr_path) in message
    assert f"field '{expected_field}'" in message
    assert expected_entry_fragment in message

    # When the instance declares only German, the same file validates without note_en.
    _write_instance(
        tmp_path,
        'state = "SH"\nroot_levels = ["Gesamtbudget"]\n'
        '[area]\nars = "999990000000"\nname = "Musterstadt"\nlevel = "municipality"\n\n'
        + framework_de
        + '\n[portal]\nlanguages = ["de"]\n',
    )
    entries = load_corrections(tmp_path, profile=SCHLESWIG_HOLSTEIN)
    assert len(entries) == 1
    assert entries[0].note_en is None

    # validate_corrections rejects the parsed entries against an English-enabled instance.
    de_instance = load_instance(tmp_path)
    _write_instance(
        tmp_path,
        'state = "SH"\nroot_levels = ["Gesamtbudget"]\n'
        '[area]\nars = "999990000000"\nname = "Musterstadt"\nlevel = "municipality"\n\n'
        + framework_de_en
        + f'\n[portal]\nlanguages = ["de", "{english_lang}"]\n',
    )
    validate_corrections(entries, de_instance)
    with pytest.raises(CorrectionsError, match=expected_entry_fragment):
        validate_corrections(entries, load_instance(tmp_path))


def test_checked_in_instances_validate_corrections_against_portal_languages() -> None:
    repo_root = Path(__file__).resolve().parents[4]
    instances_root = repo_root / "instances"
    found = [d for d in sorted(instances_root.iterdir()) if (d / "instance.toml").is_file()]
    assert found, "Expected at least one checked-in instance under instances/"
    for inst_dir in found:
        cfg = load_instance(inst_dir)
        corrections = load_corrections(inst_dir, instance=cfg)
        if "en" in cfg.portal.languages:
            assert corrections, f"{inst_dir}: expected corrections entries"
            for entry in corrections:
                if isinstance(entry, CorrectionGroup):
                    assert entry.title_en is not None and entry.title_en.strip()
                    assert entry.reason_en is not None and entry.reason_en.strip()
                else:
                    assert entry.note_en is not None and entry.note_en.strip()


def test_parse_supplement_unit_entries_and_source_date(tmp_path: Path) -> None:
    from datetime import date

    from haushalt.instance import SupplementUnit, load_source

    _write_instance(
        tmp_path,
        'state = "SH"\nroot_levels = ["Gesamtbudget"]\n'
        '[area]\nars = "999990000000"\nname = "Musterstadt"\nlevel = "municipality"\n',
    )
    (tmp_path / "corrections.toml").write_text(
        (
            "[[supplement_unit]]\n"
            "plan_year = 2026\n"
            "supplement = 1\n"
            'supplement_key = "12600"\n'
            'plan_slug = "produktbudget-810101"\n'
            "partial = true\n"
            'reason = "Combined fire brigade budget"\n'
        ),
        encoding="utf-8",
    )
    entries = load_corrections(tmp_path, profile=SCHLESWIG_HOLSTEIN)
    assert entries == (
        SupplementUnit(
            plan_year=2026,
            supplement=1,
            supplement_key="12600",
            plan_slug="produktbudget-810101",
            partial=True,
            reason="Combined fire brigade budget",
        ),
    )

    # Verify HTTP Last-Modified parses into StateDocument.source_date.
    sources_dir = tmp_path / "sources"
    sources_dir.mkdir()
    (sources_dir / "docs.toml").write_text(
        (
            'id = "test_docs"\n'
            'title = "Docs"\n'
            'publisher = "Stadt Musterstadt"\n'
            'base = "https://example.invalid"\n'
        ),
        encoding="utf-8",
    )
    (sources_dir / "docs.state.json").write_text(
        (
            '{"source": "test_docs", "documents": ['
            '{"url": "https://example.invalid/supp.pdf", "title": "", '
            '"kind": "supplementary_budget", "year": 2026, "bytes": 100, '
            '"last_modified": "Wed, 02 Dec 2026 10:15:14 GMT"}]}'
        ),
        encoding="utf-8",
    )
    src = load_source(tmp_path, "docs")
    assert src.documents[0].source_date == date(2026, 12, 2)


def test_l7_unparseable_last_modified_in_state_json_returns_none(tmp_path: Path) -> None:
    """L7: an unparseable HTTP last_modified string in state.json yields source_date=None instead of failing."""
    sources_dir = tmp_path / "sources"
    sources_dir.mkdir()
    (sources_dir / "docs.toml").write_text(
        (
            'id = "test_docs"\n'
            'title = "Docs"\n'
            'publisher = "Stadt Musterstadt"\n'
            'base = "https://example.invalid"\n'
        ),
        encoding="utf-8",
    )
    (sources_dir / "docs.state.json").write_text(
        (
            '{"source": "test_docs", "documents": ['
            '{"url": "https://example.invalid/plan.pdf", "title": "Plan 2026", '
            '"kind": "budget_plan", "year": 2026, "bytes": 100, '
            '"last_modified": "not-a-valid-http-date"}]}'
        ),
        encoding="utf-8",
    )
    src = load_source(tmp_path, "docs")
    assert src.documents[0].source_date is None


def test_supplement_unit_unamended_rows_parsing_and_validation(tmp_path: Path) -> None:
    """M2: [[supplement_unit]] validates optional unamended_rows table (requires partial + statement)."""
    from haushalt.instance import SupplementUnit

    (tmp_path / "corrections.toml").write_text(
        (
            "[[supplement_unit]]\n"
            "plan_year = 2026\n"
            "supplement = 1\n"
            'supplement_key = "12600"\n'
            'plan_slug = "produktbudget-810101"\n'
            'statement = "result"\n'
            "partial = true\n"
            'unamended_rows = { "11" = 700, "13" = 10800 }\n'
            'reason = "Combined fire brigade budget"\n'
        ),
        encoding="utf-8",
    )
    entries = load_corrections(tmp_path, profile=SCHLESWIG_HOLSTEIN)
    assert entries == (
        SupplementUnit(
            plan_year=2026,
            supplement=1,
            supplement_key="12600",
            plan_slug="produktbudget-810101",
            statement="result",
            partial=True,
            unamended_rows=((11, 700), (13, 10800)),
            reason="Combined fire brigade budget",
        ),
    )

    for bad_toml, expected in (
        # unamended_rows requires partial = true
        (
            "[[supplement_unit]]\nplan_year = 2026\nsupplement = 1\n"
            'supplement_key = "12600"\nplan_slug = "u"\nstatement = "result"\n'
            'unamended_rows = { "11" = 700 }\nreason = "r"\n',
            "supplement_unit[0].unamended_rows",
        ),
        # unamended_rows requires statement
        (
            "[[supplement_unit]]\nplan_year = 2026\nsupplement = 1\n"
            'supplement_key = "12600"\nplan_slug = "u"\npartial = true\n'
            'unamended_rows = { "11" = 700 }\nreason = "r"\n',
            "supplement_unit[0].statement",
        ),
        # non-positive row key
        (
            "[[supplement_unit]]\nplan_year = 2026\nsupplement = 1\n"
            'supplement_key = "12600"\nplan_slug = "u"\nstatement = "result"\npartial = true\n'
            'unamended_rows = { "abc" = 700 }\nreason = "r"\n',
            "supplement_unit[0].unamended_rows.abc",
        ),
        # bool value rejected
        (
            "[[supplement_unit]]\nplan_year = 2026\nsupplement = 1\n"
            'supplement_key = "12600"\nplan_slug = "u"\nstatement = "result"\npartial = true\n'
            'unamended_rows = { "11" = true }\nreason = "r"\n',
            "supplement_unit[0].unamended_rows.11",
        ),
    ):
        (tmp_path / "corrections.toml").write_text(bad_toml, encoding="utf-8")
        with pytest.raises(CorrectionsError) as exc_info:
            load_corrections(tmp_path, profile=SCHLESWIG_HOLSTEIN)
        assert f"field '{expected}'" in str(exc_info.value)


def test_load_instance_parses_level_names_department_heading_and_unit_relations(
    tmp_path: Path,
) -> None:
    """``load_instance`` parses and validates level names, department headings and unit relations."""
    (tmp_path / "instance.toml").write_text(
        """
state = "SH"
root_levels = ["Gesamtbudget"]

[area]
ars = "999990000000"
name = "Musterstadt"
level = "municipality"

[framework]
key_levels = ["Produktgruppe", "Produkt"]

[framework.level_names.de]
Produktbudget = "Produkt"
Sachbereich = "Sachbereich"

[framework.level_names.en]
Produktbudget = "Product"
Sachbereich = "Department"

[framework.department_heading.de]
actual = "Welcher Sachbereich verantwortete {year} wie viel?"
planned = "Welcher Sachbereich verantwortet {year} wie viel?"

[framework.department_heading.en]
actual = "Which department was responsible for how much in {year}?"
planned = "Which department is responsible for how much in {year}?"

[[units.moved]]
plan_year = 2026
slug = "produktbudget-120201"
year = 2026
key = "440104"

[[units.buildings]]
from_plan_year = 2026
building_slug = "produktbudget-430102"
task_slug = "produktbudget-440101"
""",
        encoding="utf-8",
    )
    cfg = load_instance(tmp_path)
    assert dict(dict(cfg.framework.level_names)["de"]) == {
        "Produktbudget": "Produkt",
        "Sachbereich": "Sachbereich",
    }
    assert dict(dict(cfg.framework.department_heading)["en"])["planned"] == (
        "Which department is responsible for how much in {year}?"
    )
    assert len(cfg.units.moved) == 1
    assert cfg.units.moved[0].slug == "produktbudget-120201"
    assert cfg.units.moved[0].year == 2026
    assert cfg.units.moved[0].key == "440104"
    assert len(cfg.units.buildings) == 1
    assert cfg.units.buildings[0].building_slug == "produktbudget-430102"
    assert cfg.units.buildings[0].task_slug == "produktbudget-440101"


def test_load_instance_rejects_malformed_level_names_and_unit_relations(tmp_path: Path) -> None:
    """Malformed level names, headings, moved units or building relations fail with field names."""
    base = (
        'state = "SH"\nroot_levels = ["Gesamtbudget"]\n'
        '[area]\nars = "999990000000"\nname = "Musterstadt"\nlevel = "municipality"\n'
    )
    cases = (
        (
            '[framework.department_heading.de]\nactual = "No year placeholder"\nplanned = "x {year}"\n',
            "framework.department_heading.de.actual",
        ),
        (
            '[framework.level_names.DE]\nProdukt = "Produkt"\n',
            "framework.level_names.DE",
        ),
        (
            '[[units.moved]]\nplan_year = 2026\nslug = "BAD SLUG"\nyear = 2026\nkey = "440104"\n',
            "units.moved[0].slug",
        ),
        (
            '[[units.moved]]\nplan_year = 2026\nslug = "u-1"\nyear = 1800\nkey = "440104"\n',
            "units.moved[0].year",
        ),
        (
            '[[units.moved]]\nplan_year = 2026\nslug = "u-1"\nyear = 2026\nkey = "1"\n'
            '[[units.moved]]\nplan_year = 2026\nslug = "u-1"\nyear = 2026\nkey = "2"\n',
            "units.moved[1]",
        ),
        (
            '[[units.buildings]]\nfrom_plan_year = 2026\nbuilding_slug = "u-1"\ntask_slug = "u-1"\n',
            "units.buildings[0]",
        ),
        (
            '[[units.buildings]]\nfrom_plan_year = 2026\nbuilding_slug = "u-1"\ntask_slug = "u-2"\n'
            '[[units.buildings]]\nfrom_plan_year = 2026\nbuilding_slug = "u-1"\ntask_slug = "u-3"\n',
            "units.buildings[1]",
        ),
        (
            '[[units.buildings]]\nplan_year = 2026\nbuilding_slug = "u-1"\ntask_slug = "u-2"\n',
            "units.buildings[0].plan_year",
        ),
    )
    for extra, expected_field in cases:
        (tmp_path / "instance.toml").write_text(base + extra, encoding="utf-8")
        with pytest.raises(InstanceConfigError) as exc_info:
            load_instance(tmp_path)
        assert f"field '{expected_field}'" in str(exc_info.value)


def test_real_instances_parse_level_names_headings_and_unit_relations(
    instance_with_corrections: Path,
) -> None:
    """The checked-in instance.toml declares level names, department headings, moved_note and buildings."""
    cfg = load_instance(instance_with_corrections)
    level_names = dict(cfg.framework.level_names)
    dept_headings = dict(cfg.framework.department_heading)
    assert {"de", "en"} <= set(level_names)
    assert {"de", "en"} <= set(dept_headings)
    assert cfg.framework.moved_note is not None
    assert cfg.units.moved == ()
    assert len(cfg.units.buildings) >= 1
    assert all(b.building_slug != b.task_slug for b in cfg.units.buildings)
    assert all(b.from_plan_year >= 1900 for b in cfg.units.buildings)


def test_load_instance_parses_moved_note_template_and_rejects_invalid(tmp_path: Path) -> None:
    """Director Req 1: [framework] moved_note is parsed strictly as a template with {year} and {key}."""
    base = (
        'state = "SH"\nroot_levels = ["Gesamtbudget"]\n'
        '[area]\nars = "999990000000"\nname = "Musterstadt"\nlevel = "municipality"\n\n'
    )
    (tmp_path / "instance.toml").write_text(
        base + '[framework]\nmoved_note = "ab {year}: {key}"\n',
        encoding="utf-8",
    )
    cfg = load_instance(tmp_path)
    assert getattr(cfg.framework, "moved_note", None) == "ab {year}: {key}"

    for bad_template in (
        "",
        "ab {year}",
        "ab {key}",
        "ab {year}: {key} {extra}",
        "ab {year}: {year} {key}",
        "{year}{key}",
        "ab {year: {key}",
    ):
        (tmp_path / "instance.toml").write_text(
            base + f'[framework]\nmoved_note = "{bad_template}"\n',
            encoding="utf-8",
        )
        with pytest.raises(InstanceConfigError, match=r"framework\.moved_note"):
            load_instance(tmp_path)


def test_load_instance_parses_building_from_plan_year_and_to_plan_year(tmp_path: Path) -> None:
    """Director Req 3: [[units.buildings]] uses from_plan_year and optional to_plan_year."""
    base = (
        'state = "SH"\nroot_levels = ["Gesamtbudget"]\n'
        '[area]\nars = "999990000000"\nname = "Musterstadt"\nlevel = "municipality"\n\n'
    )
    (tmp_path / "instance.toml").write_text(
        base
        + '[[units.buildings]]\nfrom_plan_year = 2026\nbuilding_slug = "produktbudget-430102"\n'
        + 'task_slug = "produktbudget-440101"\n\n'
        + "[[units.buildings]]\nfrom_plan_year = 2026\nto_plan_year = 2027\n"
        + 'building_slug = "produktbudget-430120"\ntask_slug = "produktbudget-440104"\n',
        encoding="utf-8",
    )
    cfg = load_instance(tmp_path)
    assert len(cfg.units.buildings) == 2
    assert getattr(cfg.units.buildings[0], "from_plan_year", None) == 2026
    assert getattr(cfg.units.buildings[0], "to_plan_year", "missing") is None
    assert getattr(cfg.units.buildings[1], "to_plan_year", None) == 2027

    # to_plan_year < from_plan_year must be rejected.
    (tmp_path / "instance.toml").write_text(
        base
        + "[[units.buildings]]\nfrom_plan_year = 2026\nto_plan_year = 2025\n"
        + 'building_slug = "produktbudget-430102"\ntask_slug = "produktbudget-440101"\n',
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError, match="to_plan_year"):
        load_instance(tmp_path)

    # Overlapping explicit to_plan_year with a later from_plan_year for the same building is rejected.
    (tmp_path / "instance.toml").write_text(
        base
        + "[[units.buildings]]\nfrom_plan_year = 2026\nto_plan_year = 2028\n"
        + 'building_slug = "produktbudget-430102"\ntask_slug = "produktbudget-440101"\n'
        + "[[units.buildings]]\nfrom_plan_year = 2028\n"
        + 'building_slug = "produktbudget-430102"\ntask_slug = "produktbudget-440104"\n',
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError, match=r"units\.buildings"):
        load_instance(tmp_path)


def test_load_instance_requires_level_names_and_department_heading_for_portal_languages(
    tmp_path: Path,
) -> None:
    """Review 2 L3: every language listed in [portal] languages needs level_names and department_heading."""
    base = (
        'state = "SH"\nroot_levels = ["Gesamtbudget"]\n'
        '[area]\nars = "999990000000"\nname = "Musterstadt"\nlevel = "municipality"\n\n'
        '[framework.level_names.de]\nProduktbudget = "Produkt"\n\n'
        "[framework.department_heading.de]\n"
        'actual = "Welcher Sachbereich verantwortete {year} wie viel?"\n'
        'planned = "Welcher Sachbereich verantwortet {year} wie viel?"\n\n'
        '[portal]\nlanguages = ["de", "en"]\n'
    )
    (tmp_path / "instance.toml").write_text(base, encoding="utf-8")
    with pytest.raises(InstanceConfigError, match=r"framework\.level_names\.en"):
        load_instance(tmp_path)

    with_en_names = base + '\n[framework.level_names.en]\nProduktbudget = "Product"\n'
    (tmp_path / "instance.toml").write_text(with_en_names, encoding="utf-8")
    with pytest.raises(InstanceConfigError, match=r"framework\.department_heading\.en"):
        load_instance(tmp_path)


def test_load_corrections_parses_and_validates_correction_groups(tmp_path: Path) -> None:
    """Explicit ``[[correction_group]]`` entries attach DE/EN title and reason to amends/refiles."""
    (tmp_path / "corrections.toml").write_text(
        """
[[correction_group]]
id = "plan-2024-overall-50000"
plan_year = 2024
title = "Ein Druckfehler im Gesamtplan (50.000 €)"
title_en = "One misprint in the overall plan (€50,000)"
reason = "Einnahmen und Ausgaben sind je 50.000 € zu hoch."
reason_en = "Income and expenses are €50,000 too high each."

[[amend]]
plan_year = 2024
statement = "result"
level = "Gesamthaushalt"
page = 85
row = 10
column = 6
printed = 27211900
corrected = 27161900
note = "Erträge um 50.000 € zu hoch."
note_en = "Income €50,000 too high."
group = "plan-2024-overall-50000"
""",
        encoding="utf-8",
    )
    entries = load_corrections(tmp_path, profile=SCHLESWIG_HOLSTEIN)
    groups = [e for e in entries if isinstance(e, CorrectionGroup)]
    amends = [e for e in entries if isinstance(e, Amend)]
    assert len(groups) == 1
    assert groups[0].id == "plan-2024-overall-50000"
    assert groups[0].title_en == "One misprint in the overall plan (€50,000)"
    assert len(amends) == 1
    assert amends[0].group == "plan-2024-overall-50000"
    assert amends[0].group_title == groups[0].title
    assert amends[0].group_reason_en == groups[0].reason_en

    # Unknown group id is rejected.
    (tmp_path / "corrections.toml").write_text(
        """
[[amend]]
plan_year = 2024
statement = "result"
level = "Gesamthaushalt"
page = 85
row = 10
column = 6
printed = 27211900
corrected = 27161900
note = "Erträge um 50.000 € zu hoch."
group = "missing-group"
""",
        encoding="utf-8",
    )
    with pytest.raises(CorrectionsError, match="unknown correction_group"):
        load_corrections(tmp_path, profile=SCHLESWIG_HOLSTEIN)

    # Plan year mismatch between group and amend is rejected.
    (tmp_path / "corrections.toml").write_text(
        """
[[correction_group]]
id = "other-year"
plan_year = 2023
title = "Titel"
reason = "Grund"

[[amend]]
plan_year = 2024
statement = "result"
level = "Gesamthaushalt"
page = 85
row = 10
column = 6
printed = 27211900
corrected = 27161900
note = "Erträge um 50.000 € zu hoch."
group = "other-year"
""",
        encoding="utf-8",
    )
    with pytest.raises(CorrectionsError, match="plan_year 2023, not 2024"):
        load_corrections(tmp_path, profile=SCHLESWIG_HOLSTEIN)

    # Unreferenced group is rejected.
    (tmp_path / "corrections.toml").write_text(
        """
[[correction_group]]
id = "unused-group"
plan_year = 2024
title = "Titel"
reason = "Grund"
""",
        encoding="utf-8",
    )
    with pytest.raises(CorrectionsError, match="unreferenced group"):
        load_corrections(tmp_path, profile=SCHLESWIG_HOLSTEIN)

    # Missing title_en / reason_en is rejected when English portal is declared.
    import tomllib

    from haushalt.instance import parse_corrections

    missing_en_toml = """
[[correction_group]]
id = "g1"
plan_year = 2024
title = "Titel"
reason = "Grund"

[[amend]]
plan_year = 2024
statement = "result"
level = "Gesamthaushalt"
page = 85
row = 10
column = 6
printed = 27211900
corrected = 27161900
note = "Hinweis"
note_en = "Note"
group = "g1"
"""
    with pytest.raises(CorrectionsError, match=r"correction_group\[0\]\.title_en"):
        parse_corrections(
            tomllib.loads(missing_en_toml),
            tmp_path / "corrections.toml",
            portal_languages=("de", "en"),
            profile=SCHLESWIG_HOLSTEIN,
        )


def test_review1_h1_malente_financial_sign_group_matches_members_and_column() -> None:
    """Review 1 H1: plan-2020-financial-sign holds only Gesamthaushalt sign-inversion commitment amends."""
    repo_root = Path(__file__).resolve().parents[4]
    inst_dir = repo_root / "instances" / "malente"
    inst = load_instance(inst_dir)
    entries = load_corrections(inst_dir, instance=inst)
    groups = [e for e in entries if isinstance(e, CorrectionGroup)]
    amends = [e for e in entries if isinstance(e, Amend)]

    grp = next(g for g in groups if g.id == "plan-2020-financial-sign")
    members = [a for a in amends if a.group == "plan-2020-financial-sign"]
    assert members, "plan-2020-financial-sign must have member amends"

    # All members must be Gesamthaushalt column-7 sign-inversion amends (corrected == -printed).
    assert all(a.level == "Gesamthaushalt" for a in members), (
        f"Unrelated unit grouped into plan-2020-financial-sign: "
        f"{[(a.level, a.key, a.row, a.printed, a.corrected) for a in members if a.level != 'Gesamthaushalt']}"
    )
    assert all(a.column == 7 for a in members)
    assert all(a.printed is not None and a.corrected == -a.printed for a in members)

    # Produktgruppe 612 row 44 (19,785,000 -> 0) is a separate fault and must stand outside this group.
    pg612_r44 = next(
        a
        for a in amends
        if a.plan_year == 2020
        and a.statement == "financial"
        and a.level == "Produktgruppe"
        and a.key == "612"
        and a.row == 44
    )
    assert pg612_r44.group != "plan-2020-financial-sign"

    # Group metadata must not falsely attribute column-7 commitment authorisations to 2021.
    for field_name, text in (
        ("title", grp.title),
        ("title_en", grp.title_en or ""),
        ("reason", grp.reason),
        ("reason_en", grp.reason_en or ""),
    ):
        assert "2021" not in text, (
            f"plan-2020-financial-sign.{field_name} falsely names 2021 for commitment column 7: {text!r}"
        )


def test_load_instance_requires_known_state_and_attaches_profile(tmp_path: Path) -> None:
    from haushaltsrecht import SCHLESWIG_HOLSTEIN

    base_area = (
        'root_levels = ["Gesamtbudget"]\n'
        '[area]\nars = "999990000000"\nname = "Musterstadt"\nlevel = "municipality"\n'
    )
    # Missing state field fails naming instance.toml and field 'state'.
    path = _write_instance(tmp_path, base_area, with_state=False)
    with pytest.raises(InstanceConfigError) as missing_exc:
        load_instance(tmp_path)
    assert str(path) in str(missing_exc.value)
    assert "field 'state'" in str(missing_exc.value)

    # Unknown state fails with a sentence naming the state and supported states.
    _write_instance(tmp_path, 'state = "BW"\n' + base_area, with_state=False)
    with pytest.raises(InstanceConfigError) as unknown_exc:
        load_instance(tmp_path)
    msg = str(unknown_exc.value)
    assert str(path) in msg
    assert "'BW'" in msg
    assert "SH" in msg
    assert msg.endswith(".")

    # Case-insensitive valid state normalises to canonical code and attaches profile.
    _write_instance(tmp_path, 'state = "sh"\n' + base_area, with_state=False)
    cfg = load_instance(tmp_path)
    assert cfg.state == "SH"
    assert cfg.profile is SCHLESWIG_HOLSTEIN


def test_find_document_prefers_the_archived_path_over_shared_names(tmp_path: Path) -> None:
    """Answers of one data interface share their file names and have no URL of their own."""
    documents = tuple(
        StateDocument(
            url="https://example.invalid/?year=2026",
            title=title,
            kind="budget_plan",
            year=2026,
            bytes=10,
            archive_path=f"2026-12-28/2026/{folder}/lines.json",
        )
        for folder, title in (("plan_1", "draft"), ("plan_4", "adopted"))
    )
    source = SourceConfig(
        id="portal",
        title="Portal",
        publisher="Musterstadt",
        address="https://example.invalid/",
        licence=None,
        terms=None,
        documents=documents,
        toml_path=tmp_path / "portal.toml",
        state_path=tmp_path / "portal.state.json",
        reader="kslplus",
    )
    path = tmp_path / "2026-12-28" / "2026" / "plan_4" / "lines.json"
    assert source.find_document("lines.json", file_bytes=10, path=path).title == "adopted"
    with pytest.raises(DocumentNotInStateError):
        source.find_document("lines.json", path=tmp_path / "lines.json")
