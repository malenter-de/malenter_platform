"""Unit tests for curated topics config, validation, aggregation and freeze enforcement."""

from __future__ import annotations

from dataclasses import replace as dc_replace
from pathlib import Path
from typing import Any

import pytest

from haushalt.answers import (
    PublishedRelease,
    PublishedTopicRow,
    get_topics,
)
from haushalt.freeze import freeze_release, load_contract_validator
from haushalt.instance import (
    TopicConfig,
    TopicsConfigError,
    load_topics_config,
    parse_topics_toml,
)
from haushalt.topics import (
    TopicsValidationError,
    build_topics_answer_from_loaders,
    validate_topics_against_loaders,
)

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[4]
MALENTE_TOPICS = REPO_ROOT / "instances" / "malente" / "topics.toml"


def _sample_tree(plan_year: int = 2026) -> dict[str, Any]:
    """Build a compact synthetic task lens tree with parent/child overlap, moved-zero and building_for."""
    figures_root = [
        {
            "fiscal_year": plan_year,
            "role": "plan",
            "expenses": 1_000_000,
            "income": 900_000,
            "result": -100_000,
        },
        {
            "fiscal_year": plan_year - 1,
            "role": "previous_plan",
            "expenses": 950_000,
            "income": 850_000,
            "result": -100_000,
        },
    ]
    return {
        "release": {
            "label": "2026-01-01.1",
            "released_at": "2026-01-01T00:00:00Z",
            "licence": "CC-BY-4.0",
        },
        "area": {"ars": "999990000001", "name": "Musterdorf"},
        "plan_year": plan_year,
        "lens": "task",
        "nodes": [
            {
                "id": "root",
                "parent": None,
                "kind": "root",
                "code": None,
                "label": "Gesamt",
                "page": 1,
                "figures": figures_root,
                "kinds": [
                    {
                        "row": 15,
                        "label": "Zinsen und sonstige Finanzaufwendungen",
                        "block": "financial",
                        "sign": -1,
                        "amounts": [120_000, 110_000],
                        "replaced": [
                            {
                                "amount_eur": 100_000,
                                "supplement": 1,
                                "document_sha256": "a" * 64,
                                "page": 1,
                                "supplement_document_sha256": "b" * 64,
                                "supplement_page": 12,
                            },
                            None,
                        ],
                    },
                    {
                        "row": 14,
                        "label": "Zinsen und sonstige Finanzerträge",
                        "block": "financial",
                        "sign": 1,
                        "amounts": [20_000, 15_000],
                    },
                ],
            },
            {
                "id": "area:4",
                "parent": "root",
                "kind": "area",
                "code": "4",
                "label": "Gesundheit und Sport",
                "page": None,
                "figures": [
                    {
                        "fiscal_year": plan_year,
                        "role": "plan",
                        "expenses": 400_000,
                        "income": 50_000,
                        "result": -350_000,
                    },
                    {
                        "fiscal_year": plan_year - 1,
                        "role": "previous_plan",
                        "expenses": 380_000,
                        "income": 40_000,
                        "result": -340_000,
                    },
                ],
            },
            {
                "id": "unit:42401",
                "parent": "area:4",
                "kind": "unit",
                "code": "4.2.4",
                "label": "Strandbad am Dieksee",
                "page": 50,
                "unit": {
                    "slug": "produktbudget-42401",
                    "code": "4.2.4",
                    "name": "Strandbad am Dieksee",
                },
                "figures": [
                    {
                        "fiscal_year": plan_year,
                        "role": "plan",
                        "expenses": 300_000,
                        "income": 50_000,
                        "result": -250_000,
                    },
                    {
                        "fiscal_year": plan_year - 1,
                        "role": "previous_plan",
                        "expenses": 290_000,
                        "income": 40_000,
                        "result": -250_000,
                    },
                ],
            },
            {
                "id": "unit:42402",
                "parent": "area:4",
                "kind": "unit",
                "code": "4.2.4",
                "label": "Alter Standort (ab 2026: 42401)",
                "page": 51,
                "unit": {
                    "slug": "produktbudget-42402",
                    "code": "4.2.4",
                    "name": "Alter Standort (ab 2026: 42401)",
                    "moved_to": {"year": 2026, "key": "42401", "slug": "produktbudget-42401"},
                },
                "figures": [
                    {
                        "fiscal_year": plan_year,
                        "role": "plan",
                        "expenses": 0,
                        "income": 0,
                        "result": 0,
                    },
                    {
                        "fiscal_year": plan_year - 1,
                        "role": "previous_plan",
                        "expenses": 10_000,
                        "income": 0,
                        "result": -10_000,
                    },
                ],
            },
            {
                "id": "area:1",
                "parent": "root",
                "kind": "area",
                "code": "1",
                "label": "Innere Verwaltung",
                "page": None,
                "figures": [
                    {
                        "fiscal_year": plan_year,
                        "role": "plan",
                        "expenses": 200_000,
                        "income": 10_000,
                        "result": -190_000,
                    },
                    {
                        "fiscal_year": plan_year - 1,
                        "role": "previous_plan",
                        "expenses": 190_000,
                        "income": 10_000,
                        "result": -180_000,
                    },
                ],
            },
            {
                "id": "unit:11160",
                "parent": "area:1",
                "kind": "unit",
                "code": "1.1.1",
                "label": "Strandbad am Dieksee",
                "page": 22,
                "unit": {
                    "slug": "produktbudget-11160",
                    "code": "1.1.1",
                    "name": "Strandbad am Dieksee",
                    "building_for": "produktbudget-42401",
                },
                "figures": [
                    {
                        "fiscal_year": plan_year,
                        "role": "plan",
                        "expenses": 80_000,
                        "income": 0,
                        "result": -80_000,
                    },
                    {
                        "fiscal_year": plan_year - 1,
                        "role": "previous_plan",
                        "expenses": 70_000,
                        "income": 0,
                        "result": -70_000,
                    },
                ],
            },
            {
                "id": "area:6",
                "parent": "root",
                "kind": "area",
                "code": "6",
                "label": "Zentrale Finanzleistungen",
                "page": None,
                "figures": [
                    {
                        "fiscal_year": plan_year,
                        "role": "plan",
                        "expenses": 200_000,
                        "income": 800_000,
                        "result": 600_000,
                    },
                    {
                        "fiscal_year": plan_year - 1,
                        "role": "previous_plan",
                        "expenses": 200_000,
                        "income": 780_000,
                        "result": 580_000,
                    },
                ],
            },
            {
                "id": "unit:61100",
                "parent": "area:6",
                "kind": "unit",
                "code": "6.1.1",
                "label": "Steuern und allgemeine Zuweisungen",
                "page": 80,
                "unit": {
                    "slug": "produktbudget-61100",
                    "code": "6.1.1",
                    "name": "Steuern und allgemeine Zuweisungen",
                },
                "figures": [
                    {
                        "fiscal_year": plan_year,
                        "role": "plan",
                        "expenses": 200_000,
                        "income": 800_000,
                        "result": 600_000,
                    },
                    {
                        "fiscal_year": plan_year - 1,
                        "role": "previous_plan",
                        "expenses": 200_000,
                        "income": 780_000,
                        "result": 580_000,
                    },
                ],
                "kinds": [
                    {
                        "row": 15,
                        "label": "Zinsen und sonstige Finanzaufwendungen",
                        "block": "financial",
                        "sign": -1,
                        "amounts": [120_000, 110_000],
                        "replaced": [
                            {
                                "amount_eur": 100_000,
                                "supplement": 1,
                                "document_sha256": "a" * 64,
                                "page": 80,
                                "supplement_document_sha256": "b" * 64,
                                "supplement_page": 45,
                            },
                            None,
                        ],
                    },
                    {
                        "row": 14,
                        "label": "Zinsen und sonstige Finanzerträge",
                        "block": "financial",
                        "sign": 1,
                        "amounts": [20_000, 15_000],
                    },
                ],
            },
        ],
    }


def _sample_tax_unit_detail(plan_year: int = 2026) -> dict[str, Any]:
    return {
        "unit": {
            "slug": "produktbudget-61100",
            "code": "6.1.1",
            "name": "Steuern und allgemeine Zuweisungen",
        },
        "tables": [
            {
                "statement": "result",
                "columns": [
                    {"fiscal_year": plan_year, "role": "plan", "label": f"Ansatz {plan_year}"},
                    {
                        "fiscal_year": plan_year - 1,
                        "role": "previous_plan",
                        "label": f"Ansatz {plan_year - 1}",
                    },
                ],
                "lines": [
                    {
                        "row": 1,
                        "item": None,
                        "label": "Steuern und ähnliche Abgaben",
                        "block": "ordinary_income",
                        "total": False,
                        "amounts": [500_000, 480_000],
                    },
                    {
                        "row": 1,
                        "item": "4012000",
                        "label": "Grundsteuer B",
                        "block": "ordinary_income",
                        "amounts": [300_000, 290_000],
                        "replaced": [
                            {
                                "amount_eur": 280_000,
                                "supplement": 1,
                                "document_sha256": "a" * 64,
                                "page": 80,
                                "supplement_document_sha256": "b" * 64,
                                "supplement_page": 45,
                            },
                            None,
                        ],
                    },
                    {
                        "row": 1,
                        "item": "4013000",
                        "label": "Gewerbesteuer",
                        "block": "ordinary_income",
                        "amounts": [150_000, 140_000],
                    },
                    {
                        "row": 1,
                        "item": "4031000",
                        "label": "Hundesteuer",
                        "block": "ordinary_income",
                        "amounts": [50_000, 50_000],
                    },
                ],
            }
        ],
    }


def _sample_budget(plan_year: int = 2026) -> dict[str, Any]:
    return {
        "release": {
            "label": "2026-01-01.1",
            "released_at": "2026-01-01T00:00:00Z",
            "licence": "CC-BY-4.0",
        },
        "area": {"ars": "999990000001", "name": "Musterdorf"},
        "plans": [
            {
                "plan_year": plan_year,
                "supplements": [{"number": 1}],
                "document": {"title": f"1. Nachtrag {plan_year}"},
            }
        ],
        "years": [
            {
                "fiscal_year": plan_year - 1,
                "status": "plan",
                "best": {
                    "role": "previous_plan",
                    "plan_year": plan_year,
                    "source_kind": "budget_plan",
                    "expenses": 950_000,
                    "income": 850_000,
                    "result": -100_000,
                },
                "planned": {
                    "role": "previous_plan",
                    "plan_year": plan_year,
                    "source_kind": "budget_plan",
                    "expenses": 950_000,
                    "income": 850_000,
                    "result": -100_000,
                },
            },
            {
                "fiscal_year": plan_year,
                "status": "plan",
                "best": {
                    "role": "plan",
                    "plan_year": plan_year,
                    "source_kind": "budget_plan",
                    "expenses": 1_000_000,
                    "income": 900_000,
                    "result": -100_000,
                },
                "planned": {
                    "role": "plan",
                    "plan_year": plan_year,
                    "source_kind": "budget_plan",
                    "expenses": 1_000_000,
                    "income": 900_000,
                    "result": -100_000,
                },
            },
        ],
    }


def test_load_topics_config_parses_checked_in_malente_file() -> None:
    """The checked-in ``instances/malente/topics.toml`` parses cleanly with all required fields."""
    topics = load_topics_config(MALENTE_TOPICS.parent)
    assert len(topics) >= 9
    ids = [t.id for t in topics]
    assert len(ids) == len(set(ids))
    assert "steuern" in ids
    assert "zinsen" in ids


def test_parse_topics_toml_rejects_duplicate_ids_and_invalid_measure() -> None:
    """Duplicate topic IDs or unsupported measures raise ``TopicsConfigError``."""
    dup_toml = """
[[topics]]
id = "a"
name_de = "A"
name_en = "A"
codes = ["4.2"]

[[topics]]
id = "a"
name_de = "B"
name_en = "B"
codes = ["4.2"]
"""
    with pytest.raises(TopicsConfigError, match="duplicate"):
        parse_topics_toml(dup_toml)

    bad_measure = """
[[topics]]
id = "a"
name_de = "A"
name_en = "A"
measure = "bogus"
codes = ["4.2"]
"""
    with pytest.raises(TopicsConfigError, match="measure"):
        parse_topics_toml(bad_measure)


def test_validate_topics_aborts_on_dead_code_unit_name_and_item() -> None:
    """Requirement 4: dead ``codes``, ``unit_names``, and ``items`` raise ``TopicsValidationError``."""
    tree = _sample_tree(2026)
    detail = _sample_tax_unit_detail(2026)

    bad_topics = (
        TopicConfig(
            id="dead-selectors",
            name_de="Tot",
            name_en="Dead",
            description_de="Tot",
            description_en="Dead",
            measure="expenses",
            codes=("9.9.9",),
            unit_names=("Geistereinheit",),
        ),
        TopicConfig(
            id="dead-item",
            name_de="Totes Konto",
            name_en="Dead item",
            description_de="Totes Konto",
            description_en="Dead item",
            measure="income",
            codes=("6.1.1",),
            items=("9999999",),
        ),
    )

    with pytest.raises(TopicsValidationError) as exc_info:
        validate_topics_against_loaders(
            bad_topics,
            task_trees_by_plan_year={2026: tree},
            load_unit=lambda _py, slug: detail if slug == "produktbudget-61100" else None,
        )
    text = str(exc_info.value)
    assert 'code "9.9.9"' in text
    assert 'unit_name "Geistereinheit"' in text
    assert 'item "9999999"' in text


def test_build_topics_answer_deduplicates_ancestors_computes_own_share_items_and_interest(
    haushalt_openapi_spec: Path,
) -> None:
    """Requirement 1 & 2: ancestor dominance, own share, building_for qualifier, items, interest, OpenAPI."""
    tree = _sample_tree(2026)
    detail = _sample_tax_unit_detail(2026)
    budget = _sample_budget(2026)

    topics = (
        TopicConfig(
            id="baden",
            name_de="Baden und Sport",
            name_en="Swimming and sport",
            description_de="Test",
            description_en="Test",
            measure="expenses",
            synonyms_de=("Strandbad",),
            synonyms_en=("Beach",),
            # Deliberately include both parent "4" and child "4.2.4" to verify ancestor dominance
            # does NOT double count 4.2.4 under area 4, plus building_for unit via unit_names.
            codes=("4", "4.2.4"),
            unit_names=("Strandbad am Dieksee",),
        ),
        TopicConfig(
            id="strandbad-only",
            name_de="Strandbad",
            name_en="Beach",
            description_de="Zwei gleichnamige Teile",
            description_en="Two equal-name parts",
            measure="expenses",
            codes=("4.2.4",),
            unit_names=("Strandbad am Dieksee",),
        ),
        TopicConfig(
            id="steuern",
            name_de="Steuern",
            name_en="Taxes",
            description_de="Steuereinnahmen",
            description_en="Tax revenues",
            measure="income",
            synonyms_de=("Grundsteuer",),
            synonyms_en=("Property tax",),
            codes=("6.1.1",),
            items=("4012000", "4013000"),
            items_group_rest=True,
        ),
        TopicConfig(
            id="zinsen",
            name_de="Zinsen",
            name_en="Interest",
            description_de="Zinsaufwand und Zinserträge",
            description_en="Interest paid and received",
            measure="interest",
        ),
    )

    # Validation succeeds on all valid selectors
    validate_topics_against_loaders(
        topics,
        task_trees_by_plan_year={2026: tree},
        load_unit=lambda _py, slug: detail if slug == "produktbudget-61100" else None,
    )

    answer = build_topics_answer_from_loaders(
        release=budget["release"],
        area=budget["area"],
        topics=topics,
        budget=budget,
        task_trees_by_plan_year={2026: tree},
        accounts_by_year={},
        tax_overview=None,
        load_unit=lambda _py, slug: detail if slug == "produktbudget-61100" else None,
    )

    # Validates cleanly against OpenAPI contract
    load_contract_validator(haushalt_openapi_spec).validate(
        "getTopics", "/v1/budget/999990000001/topics", answer
    )

    by_id = {t["id"]: t for t in answer["topics"]}

    # 1) Ancestor dominance: area 4 (400k) + building unit 11160 (80k) = 480k (NOT +300k for 42401!)
    baden_2026 = next(y for y in by_id["baden"]["years"] if y["fiscal_year"] == 2026)
    assert baden_2026["amount_eur"] == 480_000
    assert baden_2026["own_income_eur"] == 50_000
    assert baden_2026["subsidy_eur"] == 430_000

    # 2) Equal-name parts get structured language-neutral qualifiers (building vs area), moved-zero omitted
    sb_2026 = next(y for y in by_id["strandbad-only"]["years"] if y["fiscal_year"] == 2026)
    assert sb_2026["amount_eur"] == 380_000  # 300k + 80k, moved-zero 42402 excluded
    assert len(sb_2026["parts"]) == 2
    qualifiers = {
        (p["label"], p["qualifier_kind"], p["qualifier"]) for p in sb_2026["course_parts"]
    }
    assert ("Strandbad am Dieksee", "building", None) in qualifiers
    assert ("Strandbad am Dieksee", "area", "Gesundheit und Sport") in qualifiers

    # 3) Items mode with items_group_rest + supplement original amount
    steuern_2026 = next(y for y in by_id["steuern"]["years"] if y["fiscal_year"] == 2026)
    assert steuern_2026["amount_eur"] == 500_000  # 300k + 150k + 50k rest
    assert steuern_2026["original_amount_eur"] == 480_000  # 280k + 150k + 50k
    assert steuern_2026["accounts"]["mode"] == "items"
    assert any(e["is_other_group"] for e in steuern_2026["accounts"]["entries"])
    assert by_id["steuern"]["items_course"] is not None
    assert len(by_id["steuern"]["items_course"]["series"]) >= 3

    # 4) Interest mode: paid, received, net, and supplement original paid
    zinsen_2026 = next(y for y in by_id["zinsen"]["years"] if y["fiscal_year"] == 2026)
    assert zinsen_2026["amount_eur"] == 120_000
    assert zinsen_2026["interest_paid_eur"] == 120_000
    assert zinsen_2026["interest_income_eur"] == 20_000
    assert zinsen_2026["net_interest_eur"] == -100_000
    assert zinsen_2026["original_amount_eur"] == 100_000


def test_old_release_without_topics_fails_freeze_with_refreeze_sentence(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """An old release without ``published.haushalt_topic_release`` fails freeze with the re-release hint."""
    old_release = dc_replace(sample_release, topics=(), topics_released=False)

    with pytest.raises(ValueError, match=r"release.*freeze`? again"):
        get_topics(old_release, old_release.release.ars, require_released=True)

    with pytest.raises(ValueError, match=r"release.*freeze`? again"):
        freeze_release(old_release, tmp_path / "api", spec_path=haushalt_openapi_spec)


def test_sample_release_with_published_topic_freezes_and_validates(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """A release with a ``PublishedTopicRow`` freezes ``topics.json`` cleanly against OpenAPI."""
    topic_row = PublishedTopicRow(
        ars=sample_release.release.ars,
        topic_id="zinsen",
        position=0,
        name_de="Zinsen",
        name_en="Interest",
        description_de="Zinsaufwand",
        description_en="Interest paid",
        measure="interest",
        featured=True,
        link_development=False,
        synonyms_de=("Zinsen",),
        synonyms_en=("Interest",),
        codes=(),
        unit_names=(),
        items=(),
        items_group_rest=False,
    )
    rel = dc_replace(sample_release, topics=(topic_row,), topics_released=True)
    written = freeze_release(rel, tmp_path / "api", spec_path=haushalt_openapi_spec)
    topics_path = tmp_path / "api" / f"v1/budget/{rel.release.ars}/topics.json"
    assert topics_path in written
