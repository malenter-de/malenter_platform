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
from haushaltsrecht import SCHLESWIG_HOLSTEIN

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
        profile=SCHLESWIG_HOLSTEIN,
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


def test_review_1_m4_topics_answer_deterministic_across_hash_seeds() -> None:
    """Review 1 M4: frozen topics.json must be byte-identical across different PYTHONHASHSEED values."""
    import json
    import subprocess
    import sys

    runner = """
import json, sys
from haushalt.instance import TopicConfig
from haushalt.topics import build_topics_answer_from_loaders
from haushaltsrecht import SCHLESWIG_HOLSTEIN

tree = {
    "lens": "task",
    "plan_year": 2026,
    "nodes": [
        {
            "id": "root",
            "parent": None,
            "kind": "root",
            "label": "Gesamthaushalt",
            "code": None,
            "unit": None,
            "figures": [{"fiscal_year": 2026, "role": "plan", "income": 0, "expenses": 900000, "result": -900000}],
        },
        {
            "id": "area-2",
            "parent": "root",
            "kind": "area",
            "label": "Schule und Kultur",
            "code": "2",
            "unit": None,
            "figures": [{"fiscal_year": 2026, "role": "plan", "income": 0, "expenses": 900000, "result": -900000}],
        },
        {
            "id": "group-2-1-1",
            "parent": "area-2",
            "kind": "group",
            "label": "Grundschulen",
            "code": "2.1.1",
            "unit": None,
            "figures": [{
                "fiscal_year": 2026, "role": "plan", "income": 0, "expenses": 300000, "result": -300000,
                "replaced": {"income": 0, "expenses": 280000, "result": -280000, "supplement": 1, "page": 371, "supplement_page": 39, "supplement_document_sha256": "b" * 64},
            }],
        },
        {
            "id": "group-2-1-7",
            "parent": "area-2",
            "kind": "group",
            "label": "Gymnasien",
            "code": "2.1.7",
            "unit": None,
            "figures": [{
                "fiscal_year": 2026, "role": "plan", "income": 0, "expenses": 250000, "result": -250000,
                "replaced": {"income": 0, "expenses": 240000, "result": -240000, "supplement": 1, "page": 372, "supplement_page": 40, "supplement_document_sha256": "b" * 64},
            }],
        },
        {
            "id": "group-2-1-8",
            "parent": "area-2",
            "kind": "group",
            "label": "Gemeinschaftsschulen",
            "code": "2.1.8",
            "unit": None,
            "figures": [{
                "fiscal_year": 2026, "role": "plan", "income": 0, "expenses": 350000, "result": -350000,
                "replaced": {"income": 0, "expenses": 607200, "result": -607200, "supplement": 1, "page": None, "supplement_page": None, "derived": True, "supplement_document_sha256": "b" * 64},
            }],
        },
    ],
}
budget = {
    "release": {"label": "r1", "released_at": "2026-01-01T00:00:00Z", "licence": "CC-BY-4.0"},
    "area": {"ars": "999990000001", "name": "Musterdorf"},
    "plans": [{"plan_year": 2026, "supplements": [{"number": 1, "sha256": "b" * 64}], "document": {"title": "P"}}],
    "years": [{"fiscal_year": 2026, "status": "plan", "best": {"plan_year": 2026, "role": "plan"}, "planned": {"plan_year": 2026, "role": "plan"}}],
}
topic = TopicConfig(
    id="schulen", name_de="Schulen", name_en="Schools",
    codes=("2.1.1", "2.1.7", "2.1.8"),
)
ans = build_topics_answer_from_loaders(
    release=budget["release"], area=budget["area"], topics=(topic,),
    budget=budget, task_trees_by_plan_year={2026: tree},
    accounts_by_year={}, tax_overview=None, load_unit=lambda py, slug: None,
    profile=SCHLESWIG_HOLSTEIN,
)
sys.stdout.write(json.dumps(ans, ensure_ascii=False))
"""
    outputs: list[str] = []
    for seed in ("0", "1", "2", "3", "4"):
        proc = subprocess.run(
            [sys.executable, "-c", runner],
            capture_output=True,
            text=True,
            check=True,
            env={"PYTHONHASHSEED": seed},
        )
        outputs.append(proc.stdout)
    assert len(set(outputs)) == 1, (
        "M4: topics.json output must not vary with PYTHONHASHSEED; "
        f"got {len(set(outputs))} distinct outputs across seeds 0..4"
    )
    parsed = json.loads(outputs[0])
    supp = parsed["topics"][0]["years"][0]["parts_supplement"]
    assert supp["supplement_pages"] == [39, 40]


def test_review_1_l4_unit_loader_errors_propagate(
    sample_release: PublishedRelease,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review 1 L4: non-NotFound errors while loading a unit must propagate, not be swallowed."""
    import haushalt.answers as answers_mod
    from haushalt.topics import build_topics_answer, validate_topics_against_release

    topic_row = PublishedTopicRow(
        ars=sample_release.release.ars,
        topic_id="steuern",
        position=0,
        name_de="Steuern",
        name_en="Taxes",
        description_de="",
        description_en="",
        measure="income",
        featured=True,
        link_development=False,
        synonyms_de=(),
        synonyms_en=(),
        codes=("1", "2", "3", "4", "5", "6"),
        unit_names=(),
        items=("Steuer",),
        items_group_rest=False,
    )
    rel = dc_replace(sample_release, topics=(topic_row,), topics_released=True)

    def _boom(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise ValueError("corrupt unit detail")

    monkeypatch.setattr(answers_mod, "get_unit", _boom)

    with pytest.raises(ValueError, match="corrupt unit detail"):
        build_topics_answer(rel, rel.release.ars, require_released=True)

    topic_cfg = TopicConfig(
        id="steuern",
        name_de="Steuern",
        name_en="Taxes",
        measure="income",
        codes=("1", "2", "3", "4", "5", "6"),
        items=("Steuer",),
    )
    with pytest.raises(ValueError, match="corrupt unit detail"):
        validate_topics_against_release((topic_cfg,), rel)


def test_review_1_l8_five_moved_rules_covered_directly() -> None:
    """Review 1 L8: pin moved-zero exclusion, non-zero core, held_back reason, restated_from, and calculated remainder."""
    # 1. Moved 0 EUR unit excluded while non-zero moved unit stays.
    tree_moved = {
        "lens": "task",
        "plan_year": 2026,
        "nodes": [
            {
                "id": "root",
                "parent": None,
                "kind": "root",
                "label": "Gesamt",
                "code": None,
                "unit": None,
                "figures": [
                    {
                        "fiscal_year": 2026,
                        "role": "plan",
                        "income": 0,
                        "expenses": 50_000,
                        "result": -50_000,
                    }
                ],
            },
            {
                "id": "u-moved-zero",
                "parent": "root",
                "kind": "unit",
                "label": "Strandbad alt",
                "code": "4.2.4",
                "unit": {
                    "slug": "u-moved-zero",
                    "code": "4.2.4",
                    "name": "Strandbad alt",
                    "moved_to": {"year": 2026, "key": "440104"},
                },
                # Non-zero income with 0 expenses: the general 0 EUR placeholder filter keeps
                # units carrying own income, so ONLY _is_moved_zero_unit excludes this node (L5).
                "figures": [
                    {
                        "fiscal_year": 2026,
                        "role": "plan",
                        "income": 2_000,
                        "expenses": 0,
                        "result": 2_000,
                    }
                ],
            },
            {
                "id": "u-moved-nonzero",
                "parent": "root",
                "kind": "unit",
                "label": "Strandbad Rest",
                "code": "4.2.4",
                "unit": {
                    "slug": "u-moved-nonzero",
                    "code": "4.2.4",
                    "name": "Strandbad Rest",
                    "moved_to": {"year": 2026, "key": "440104"},
                },
                "figures": [
                    {
                        "fiscal_year": 2026,
                        "role": "plan",
                        "income": 0,
                        "expenses": 50_000,
                        "result": -50_000,
                    }
                ],
            },
        ],
    }
    b_moved = {
        "release": {"label": "r", "released_at": "2026-01-01T00:00:00Z", "licence": "CC-BY-4.0"},
        "area": {"ars": "999990000001", "name": "Musterdorf"},
        "plans": [{"plan_year": 2026, "document": {"title": "P"}}],
        "years": [
            {
                "fiscal_year": 2026,
                "status": "plan",
                "best": {"plan_year": 2026, "role": "plan"},
                "planned": {"plan_year": 2026, "role": "plan"},
            }
        ],
    }
    t_moved = TopicConfig(id="bad", name_de="Bad", name_en="Bath", unit_names=("Strandbad",))
    ans_moved = build_topics_answer_from_loaders(
        release=b_moved["release"],
        area=b_moved["area"],
        topics=(t_moved,),
        budget=b_moved,
        task_trees_by_plan_year={2026: tree_moved},
        accounts_by_year={},
        tax_overview=None,
        load_unit=lambda py, slug: None,
        profile=SCHLESWIG_HOLSTEIN,
    )
    parts_moved = ans_moved["topics"][0]["years"][0]["parts"]
    assert [p["id"] for p in parts_moved] == ["u-moved-nonzero"]

    # 2. Core series excludes 0 EUR placeholder unit that becomes active later (prevents fake jump).
    def _mk_core_tree(py: int, old_amt: int, new_amt: int, keep_amt: int) -> dict[str, Any]:
        return {
            "lens": "task",
            "plan_year": py,
            "nodes": [
                {
                    "id": "root",
                    "parent": None,
                    "kind": "root",
                    "label": "Gesamt",
                    "code": None,
                    "unit": None,
                    "figures": [
                        {
                            "fiscal_year": py,
                            "role": "plan",
                            "income": 0,
                            "expenses": old_amt + new_amt + keep_amt,
                            "result": -(old_amt + new_amt + keep_amt),
                        }
                    ],
                },
                {
                    "id": "u-old",
                    "parent": "root",
                    "kind": "unit",
                    "label": "Bad Alt",
                    "code": "4.2.4",
                    "unit": {"slug": "u-old", "code": "4.2.4", "name": "Bad Alt"},
                    "figures": [
                        {
                            "fiscal_year": py,
                            "role": "plan",
                            "income": 0,
                            "expenses": old_amt,
                            "result": -old_amt,
                        }
                    ],
                },
                {
                    "id": "u-new",
                    "parent": "root",
                    "kind": "unit",
                    "label": "Bad Neu",
                    "code": "4.2.4",
                    "unit": {"slug": "u-new", "code": "4.2.4", "name": "Bad Neu"},
                    "figures": [
                        {
                            "fiscal_year": py,
                            "role": "plan",
                            "income": 0,
                            "expenses": new_amt,
                            "result": -new_amt,
                        }
                    ],
                },
                {
                    "id": "u-keep",
                    "parent": "root",
                    "kind": "unit",
                    "label": "Bad Dauer",
                    "code": "4.2.4",
                    "unit": {"slug": "u-keep", "code": "4.2.4", "name": "Bad Dauer"},
                    "figures": [
                        {
                            "fiscal_year": py,
                            "role": "plan",
                            "income": 0,
                            "expenses": keep_amt,
                            "result": -keep_amt,
                        }
                    ],
                },
            ],
        }

    b_core = {
        "release": {"label": "r", "released_at": "2026-01-01T00:00:00Z", "licence": "CC-BY-4.0"},
        "area": {"ars": "999990000001", "name": "Musterdorf"},
        "plans": [{"plan_year": py, "document": {"title": f"P{py}"}} for py in (2025, 2026)],
        "years": [
            {
                "fiscal_year": 2025,
                "status": "plan",
                "best": {"plan_year": 2025, "role": "plan"},
                "planned": {"plan_year": 2025, "role": "plan"},
            },
            {
                "fiscal_year": 2026,
                "status": "plan",
                "best": {"plan_year": 2026, "role": "plan"},
                "planned": {"plan_year": 2026, "role": "plan"},
            },
        ],
    }
    t_core = TopicConfig(id="bad", name_de="Bad", name_en="Bath", unit_names=("Bad",))
    ans_core = build_topics_answer_from_loaders(
        release=b_core["release"],
        area=b_core["area"],
        topics=(t_core,),
        budget=b_core,
        task_trees_by_plan_year={
            2025: _mk_core_tree(2025, 100_000, 0, 50_000),
            2026: _mk_core_tree(2026, 0, 110_000, 55_000),
        },
        accounts_by_year={},
        tax_overview=None,
        load_unit=lambda py, slug: None,
        profile=SCHLESWIG_HOLSTEIN,
    )
    core_tp = ans_core["topics"][0]
    assert core_tp["core_series"] is not None
    assert [p["label"] for p in core_tp["core_series"]["parts"]] == ["Bad Dauer"]
    y2026_core = next(y for y in core_tp["years"] if y["fiscal_year"] == 2026)
    assert y2026_core["core_planned_eur"] == 55_000

    # 3 & 4. Missing interior year with held_back reason AND restated_from_plan_year fallback.
    t_hr = TopicConfig(
        id="fw", name_de="Feuerwehr", name_en="Fire", codes=("1.2.6",), unit_names=("Feuerwehr",)
    )
    tree_2023 = {
        "lens": "task",
        "plan_year": 2023,
        "nodes": [
            {
                "id": "root",
                "parent": None,
                "kind": "root",
                "label": "G",
                "code": None,
                "unit": None,
                "figures": [
                    {
                        "fiscal_year": 2023,
                        "role": "plan",
                        "income": 0,
                        "expenses": 100_000,
                        "result": -100_000,
                    }
                ],
            },
            {
                "id": "g-126",
                "parent": "root",
                "kind": "group",
                "label": "Brandschutz",
                "code": "1.2.6",
                "unit": None,
                "figures": [
                    {
                        "fiscal_year": 2023,
                        "role": "plan",
                        "income": 0,
                        "expenses": 100_000,
                        "result": -100_000,
                    }
                ],
            },
        ],
    }
    tree_2024_empty = {
        "lens": "task",
        "plan_year": 2024,
        "nodes": [
            {
                "id": "root",
                "parent": None,
                "kind": "root",
                "label": "G",
                "code": None,
                "unit": None,
                "figures": [
                    {"fiscal_year": 2024, "role": "plan", "income": 0, "expenses": 0, "result": 0}
                ],
            }
        ],
    }
    tree_2025_empty = {
        "lens": "task",
        "plan_year": 2025,
        "nodes": [
            {
                "id": "root",
                "parent": None,
                "kind": "root",
                "label": "G",
                "code": None,
                "unit": None,
                "figures": [
                    {"fiscal_year": 2025, "role": "plan", "income": 0, "expenses": 0, "result": 0}
                ],
            }
        ],
    }
    tree_2026_with_prev = {
        "lens": "task",
        "plan_year": 2026,
        "nodes": [
            {
                "id": "root",
                "parent": None,
                "kind": "root",
                "label": "G",
                "code": None,
                "unit": None,
                "figures": [
                    {
                        "fiscal_year": 2025,
                        "role": "previous_plan",
                        "income": 0,
                        "expenses": 115_000,
                        "result": -115_000,
                    },
                    {
                        "fiscal_year": 2026,
                        "role": "plan",
                        "income": 0,
                        "expenses": 120_000,
                        "result": -120_000,
                    },
                ],
            },
            {
                "id": "g-126",
                "parent": "root",
                "kind": "group",
                "label": "Brandschutz",
                "code": "1.2.6",
                "unit": None,
                "figures": [
                    {
                        "fiscal_year": 2025,
                        "role": "previous_plan",
                        "income": 0,
                        "expenses": 115_000,
                        "result": -115_000,
                    },
                    {
                        "fiscal_year": 2026,
                        "role": "plan",
                        "income": 0,
                        "expenses": 120_000,
                        "result": -120_000,
                    },
                ],
            },
        ],
    }
    b_hr = {
        "release": {"label": "r", "released_at": "2026-01-01T00:00:00Z", "licence": "CC-BY-4.0"},
        "area": {"ars": "999990000001", "name": "Musterdorf"},
        "plans": [
            {"plan_year": 2023, "document": {"title": "P23", "held_back_tables": []}},
            {
                "plan_year": 2024,
                "document": {
                    "title": "P24",
                    "held_back_tables": [
                        {"statement": "result", "unit": {"name": "Feuerwehr Malente"}}
                    ],
                },
            },
            {"plan_year": 2025, "document": {"title": "P25", "held_back_tables": []}},
            {"plan_year": 2026, "document": {"title": "P26", "held_back_tables": []}},
        ],
        "years": [
            {
                "fiscal_year": 2023,
                "status": "plan",
                "best": {"plan_year": 2023, "role": "plan"},
                "planned": {"plan_year": 2023, "role": "plan"},
            },
            {
                "fiscal_year": 2024,
                "status": "plan",
                "best": {"plan_year": 2024, "role": "plan"},
                "planned": {"plan_year": 2024, "role": "plan"},
            },
            {
                "fiscal_year": 2025,
                "status": "plan",
                "best": {"plan_year": 2025, "role": "plan"},
                "planned": {"plan_year": 2025, "role": "plan"},
            },
            {
                "fiscal_year": 2026,
                "status": "plan",
                "best": {"plan_year": 2026, "role": "plan"},
                "planned": {"plan_year": 2026, "role": "plan"},
            },
        ],
    }
    ans_hr = build_topics_answer_from_loaders(
        release=b_hr["release"],
        area=b_hr["area"],
        topics=(t_hr,),
        budget=b_hr,
        task_trees_by_plan_year={
            2023: tree_2023,
            2024: tree_2024_empty,
            2025: tree_2025_empty,
            2026: tree_2026_with_prev,
        },
        accounts_by_year={},
        tax_overview=None,
        load_unit=lambda py, slug: None,
        profile=SCHLESWIG_HOLSTEIN,
    )
    yrs_hr = {y["fiscal_year"]: y for y in ans_hr["topics"][0]["years"]}
    assert yrs_hr[2024]["is_missing"] is True
    assert yrs_hr[2024]["missing_reason_kind"] == "held_back"
    assert yrs_hr[2025]["is_missing"] is False
    assert yrs_hr[2025]["planned_eur"] == 115_000
    assert yrs_hr[2025]["restated_from_plan_year"] == 2026

    # 5. Partial tax-overview row marks calculated remainder on both breakdown and entry.
    t_rem = TopicConfig(
        id="steuern",
        name_de="Steuern",
        name_en="Taxes",
        measure="income",
        codes=("6.1.1",),
        items=("411",),
        items_group_rest=True,
    )
    tree_rem = {
        "lens": "task",
        "plan_year": 2026,
        "nodes": [
            {
                "id": "root",
                "parent": None,
                "kind": "root",
                "label": "G",
                "code": None,
                "unit": None,
                "figures": [
                    {
                        "fiscal_year": 2026,
                        "role": "plan",
                        "income": 6_573_700,
                        "expenses": 0,
                        "result": 6_573_700,
                    }
                ],
            },
            {
                "id": "u-611",
                "parent": "root",
                "kind": "unit",
                "label": "Steuern",
                "code": "6.1.1",
                "unit": {"slug": "u-611", "code": "6.1.1", "name": "Steuern"},
                "figures": [
                    {
                        "fiscal_year": 2026,
                        "role": "plan",
                        "income": 6_573_700,
                        "expenses": 0,
                        "result": 6_573_700,
                    }
                ],
            },
        ],
    }
    detail_rem = {
        "unit": {"slug": "u-611", "code": "6.1.1", "name": "Steuern"},
        "tables": [
            {
                "statement": "result",
                "detailed": True,
                "columns": [{"fiscal_year": 2026, "role": "plan"}],
                "lines": [
                    {
                        "row": 2,
                        "item": None,
                        "label": "Zuwendungen",
                        "block": "ordinary_income",
                        "slug_en": "transfers",
                        "total": False,
                        "amounts": [6_573_700],
                        "replaced": [
                            {
                                "amount_eur": 6_285_200,
                                "supplement": 1,
                                "document_sha256": "a" * 64,
                                "page": 10,
                                "supplement_document_sha256": "b" * 64,
                                "supplement_page": 20,
                            }
                        ],
                    },
                    {
                        "row": 2,
                        "item": "4111000",
                        "label": "Schlüsselzuweisung",
                        "block": "ordinary_income",
                        "slug_en": "transfers",
                        "breakdown": True,
                        "total": False,
                        "amounts": [None],
                        "replaced": [
                            {
                                "amount_eur": 5_905_500,
                                "supplement": 1,
                                "document_sha256": "a" * 64,
                                "page": 10,
                                "supplement_document_sha256": "b" * 64,
                                "supplement_page": 20,
                            }
                        ],
                    },
                    {
                        "row": 2,
                        "item": "4121000",
                        "label": "Sonstige Zuweisungen",
                        "block": "ordinary_income",
                        "slug_en": "transfers",
                        "breakdown": True,
                        "total": False,
                        "amounts": [None],
                        "replaced": [
                            {
                                "amount_eur": 379_700,
                                "supplement": 1,
                                "document_sha256": "a" * 64,
                                "page": 10,
                                "supplement_document_sha256": "b" * 64,
                                "supplement_page": 20,
                            }
                        ],
                    },
                ],
            }
        ],
    }

    def obs(amt: int) -> dict[str, Any]:
        return {
            "fiscal_year": 2026,
            "amount_eur": amt,
            "kind": "plan",
            "precision_eur": 1000,
            "source_kind": "supplementary_budget",
            "source_plan_year": 2026,
            "supplement": 1,
            "document_sha256": "b" * 64,
            "page": 12,
            "footnote": None,
            "others": [],
        }

    tov_rem = {
        "years": [2026],
        "lines": [
            {
                "code": "sz",
                "section": "revenue",
                "total": False,
                "label_de": "Schlüsselzuweisung",
                "label_en": "Key grants",
                "budget_row": 2,
                "account": "4111000",
                "values": [obs(6_059_000)],
            },
            {
                "code": "sonst",
                "section": "revenue",
                "total": False,
                "label_de": "Sonstige",
                "label_en": "Other",
                "budget_row": 2,
                "account": None,
                "values": [obs(800_000)],
            },
        ],
    }
    b_rem = {
        "release": {"label": "r", "released_at": "2026-01-01T00:00:00Z", "licence": "CC-BY-4.0"},
        "area": {"ars": "999990000001", "name": "Musterdorf"},
        "plans": [
            {
                "plan_year": 2026,
                "supplements": [{"number": 1, "sha256": "b" * 64}],
                "document": {"title": "P26"},
            }
        ],
        "years": [
            {
                "fiscal_year": 2026,
                "status": "plan",
                "best": {"plan_year": 2026, "role": "plan"},
                "planned": {"plan_year": 2026, "role": "plan"},
            }
        ],
    }
    ans_rem = build_topics_answer_from_loaders(
        release=b_rem["release"],
        area=b_rem["area"],
        topics=(t_rem,),
        budget=b_rem,
        task_trees_by_plan_year={2026: tree_rem},
        accounts_by_year={},
        tax_overview=tov_rem,
        load_unit=lambda py, slug: detail_rem if slug == "u-611" else None,
        profile=SCHLESWIG_HOLSTEIN,
    )
    acc_rem = ans_rem["topics"][0]["years"][0]["accounts"]
    assert acc_rem["has_calculated_remainder"] is True
    rem_entry = next((e for e in acc_rem["entries"] if e["is_other_group"]), None)
    assert rem_entry is not None
    assert rem_entry["amount_eur"] == 514_700


def test_extract_node_interest_paid_supplement_and_whole_budget_interest() -> None:
    """Direct coverage of backend interest-supplement extraction and whole_budget_interest (L1)."""
    from haushalt.topics import _extract_node_interest_paid_supplement

    node: dict[str, Any] = {
        "id": "root",
        "parent": None,
        "kind": "root",
        "label": "Gesamthaushalt",
        "code": None,
        "unit": None,
        "figures": [{"fiscal_year": 2026, "role": "plan", "income": 500_000, "expenses": 600_000}],
        "kinds": [
            {
                "row": 20,
                "label": "Finanzerträge",
                "block": "financial",
                "sign": 1,
                "amounts": [12_000],
                "replaced": [None],
            },
            {
                "row": 21,
                "label": "Zinsen und sonstige Finanzaufwendungen",
                "block": "financial",
                "sign": -1,
                "amounts": [95_000],
                "replaced": [
                    {
                        "amount_eur": 80_000,
                        "supplement": 1,
                        "page": 5,
                        "supplement_page": 7,
                        "derived": False,
                    }
                ],
            },
        ],
    }
    info = _extract_node_interest_paid_supplement(node, 2026, "plan")
    assert info is not None
    assert info.in_force == 95_000
    assert info.original == 80_000
    assert info.changed is True
    assert info.supplement_number == 1
    assert info.supplement_page == 7
    assert info.original_page == 5
    assert info.derived is False

    budget = {
        "release": {"label": "r1", "released_at": "2026-01-01T00:00:00Z", "licence": "CC-BY-4.0"},
        "area": {"ars": "999990000001", "name": "Musterdorf"},
        "plans": [{"plan_year": 2026, "supplements": [], "document": {"title": "P26"}}],
        "years": [
            {
                "fiscal_year": 2026,
                "status": "plan",
                "best": {"plan_year": 2026, "role": "plan"},
                "planned": {"plan_year": 2026, "role": "plan"},
            }
        ],
    }
    ans = build_topics_answer_from_loaders(
        release=budget["release"],
        area=budget["area"],
        topics=(),
        budget=budget,
        task_trees_by_plan_year={2026: {"lens": "task", "plan_year": 2026, "nodes": [node]}},
        accounts_by_year={},
        tax_overview=None,
        load_unit=lambda py, slug: None,
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert ans["whole_budget_interest"] == [
        {
            "fiscal_year": 2026,
            "figure_kind": "planned",
            "paid_eur": 95_000,
            "received_eur": 12_000,
            "net_eur": -83_000,
        }
    ]


def test_review_2_l5_nonzero_core_cut_item_and_four_extra_rules() -> None:
    """Review 2 L5: pin non-zero core filter on a cut-to-0 item plus four extra backend rules."""
    # 1. Core series non-zero rule: an item present in part_map with 0 EUR in one year is excluded.
    tree_25 = {
        "lens": "task",
        "plan_year": 2025,
        "nodes": [
            {
                "id": "root",
                "parent": None,
                "kind": "root",
                "label": "G",
                "code": None,
                "unit": None,
                "figures": [
                    {
                        "fiscal_year": 2025,
                        "role": "plan",
                        "income": 200_000,
                        "expenses": 0,
                        "result": 200_000,
                    }
                ],
            },
            {
                "id": "u-611",
                "parent": "root",
                "kind": "unit",
                "label": "Steuern",
                "code": "6.1.1",
                "unit": {"slug": "u-611", "code": "6.1.1", "name": "Steuern"},
                "figures": [
                    {
                        "fiscal_year": 2025,
                        "role": "plan",
                        "income": 200_000,
                        "expenses": 0,
                        "result": 200_000,
                    }
                ],
            },
        ],
    }
    tree_26 = {
        "lens": "task",
        "plan_year": 2026,
        "nodes": [
            {
                "id": "root",
                "parent": None,
                "kind": "root",
                "label": "G",
                "code": None,
                "unit": None,
                "figures": [
                    {
                        "fiscal_year": 2026,
                        "role": "plan",
                        "income": 250_000,
                        "expenses": 0,
                        "result": 250_000,
                    }
                ],
            },
            {
                "id": "u-611",
                "parent": "root",
                "kind": "unit",
                "label": "Steuern",
                "code": "6.1.1",
                "unit": {"slug": "u-611", "code": "6.1.1", "name": "Steuern"},
                "figures": [
                    {
                        "fiscal_year": 2026,
                        "role": "plan",
                        "income": 250_000,
                        "expenses": 0,
                        "result": 250_000,
                    }
                ],
            },
        ],
    }
    det_25 = {
        "unit": {"slug": "u-611", "code": "6.1.1", "name": "Steuern"},
        "tables": [
            {
                "statement": "result",
                "part": 2,
                "detailed": True,
                "columns": [{"fiscal_year": 2025, "role": "plan"}],
                "lines": [
                    {
                        "row": 1,
                        "item": None,
                        "label": "Steuern",
                        "block": "ordinary_income",
                        "slug_en": "taxes",
                        "amounts": [200_000],
                    },
                    {
                        "row": 1,
                        "item": "4012000",
                        "label": "Grundsteuer B",
                        "block": "ordinary_income",
                        "slug_en": "taxes",
                        "amounts": [100_000],
                    },
                    {
                        "row": 1,
                        "item": "4013000",
                        "label": "Gewerbesteuer",
                        "block": "ordinary_income",
                        "slug_en": "taxes",
                        "amounts": [100_000],
                    },
                ],
            }
        ],
    }
    det_26 = {
        "unit": {"slug": "u-611", "code": "6.1.1", "name": "Steuern"},
        "tables": [
            {
                "statement": "result",
                "part": 2,
                "detailed": True,
                "columns": [{"fiscal_year": 2026, "role": "plan"}],
                "lines": [
                    {
                        "row": 1,
                        "item": None,
                        "label": "Steuern",
                        "block": "ordinary_income",
                        "slug_en": "taxes",
                        "amounts": [250_000],
                    },
                    {
                        "row": 1,
                        "item": "4012000",
                        "label": "Grundsteuer B",
                        "block": "ordinary_income",
                        "slug_en": "taxes",
                        "amounts": [0],
                        "replaced": [
                            {
                                "amount_eur": 100_000,
                                "supplement": 1,
                                "page": 10,
                                "supplement_page": 12,
                            }
                        ],
                    },
                    {
                        "row": 1,
                        "item": "4013000",
                        "label": "Gewerbesteuer",
                        "block": "ordinary_income",
                        "slug_en": "taxes",
                        "amounts": [150_000],
                    },
                    {
                        "row": 1,
                        "item": "4014000",
                        "label": "Zweitwohnungssteuer",
                        "block": "ordinary_income",
                        "slug_en": "taxes",
                        "amounts": [100_000],
                    },
                ],
            }
        ],
    }
    budget_2y = {
        "release": {"label": "r", "released_at": "2026-01-01T00:00:00Z", "licence": "CC-BY-4.0"},
        "area": {"ars": "999990000001", "name": "Musterdorf"},
        "plans": [{"plan_year": py, "document": {"title": f"P{py}"}} for py in (2025, 2026)],
        "years": [
            {
                "fiscal_year": py,
                "status": "plan",
                "best": {"plan_year": py, "role": "plan"},
                "planned": {"plan_year": py, "role": "plan"},
            }
            for py in (2025, 2026)
        ],
    }
    tp_cut = TopicConfig(
        id="steuern",
        name_de="Steuern",
        name_en="Taxes",
        measure="income",
        codes=("6.1.1",),
        items=("4012000", "4013000", "4014000"),
    )
    ans_cut = build_topics_answer_from_loaders(
        release=budget_2y["release"],
        area=budget_2y["area"],
        topics=(tp_cut,),
        budget=budget_2y,
        task_trees_by_plan_year={2025: tree_25, 2026: tree_26},
        accounts_by_year={},
        tax_overview=None,
        load_unit=lambda py, slug: det_25 if py == 2025 else det_26,
        profile=SCHLESWIG_HOLSTEIN,
    )
    cs = ans_cut["topics"][0]["core_series"]
    assert cs is not None
    # 4012000 was cut to 0 in 2026 -> must be excluded from core_series (only 4013000 survives).
    assert [p["label"] for p in cs["parts"]] == ["Gewerbesteuer"]

    # 2. Extra L5 rules: non-zero condition for items validation rejects all-zero item.
    det_zero = {
        "unit": {"slug": "u-611", "code": "6.1.1", "name": "Steuern"},
        "tables": [
            {
                "statement": "result",
                "part": 2,
                "detailed": True,
                "columns": [{"fiscal_year": 2026, "role": "plan"}],
                "lines": [
                    {
                        "row": 1,
                        "item": "4019999",
                        "label": "Nullsteuer",
                        "block": "ordinary_income",
                        "slug_en": "taxes",
                        "amounts": [0],
                    }
                ],
            }
        ],
    }
    tp_zero = TopicConfig(
        id="z", name_de="Z", name_en="Z", measure="income", codes=("6.1.1",), items=("4019999",)
    )
    with pytest.raises(TopicsValidationError, match=r"4019999"):
        validate_topics_against_loaders(
            (tp_zero,),
            task_trees_by_plan_year={2026: tree_26},
            load_unit=lambda py, slug: det_zero,
        )

    # 3. Extra L5 rule: items_unreported missing reason on an interior year when all matched items have None amount.
    tree_27 = {
        "lens": "task",
        "plan_year": 2027,
        "nodes": [
            {
                "id": "root",
                "parent": None,
                "kind": "root",
                "label": "G",
                "code": None,
                "unit": None,
                "figures": [
                    {
                        "fiscal_year": 2027,
                        "role": "plan",
                        "income": 200_000,
                        "expenses": 0,
                        "result": 200_000,
                    }
                ],
            },
            {
                "id": "u-611",
                "parent": "root",
                "kind": "unit",
                "label": "Steuern",
                "code": "6.1.1",
                "unit": {"slug": "u-611", "code": "6.1.1", "name": "Steuern"},
                "figures": [
                    {
                        "fiscal_year": 2027,
                        "role": "plan",
                        "income": 200_000,
                        "expenses": 0,
                        "result": 200_000,
                    }
                ],
            },
        ],
    }
    det_27 = {
        "unit": {"slug": "u-611", "code": "6.1.1", "name": "Steuern"},
        "tables": [
            {
                "statement": "result",
                "part": 2,
                "detailed": True,
                "columns": [{"fiscal_year": 2027, "role": "plan"}],
                "lines": [
                    {
                        "row": 1,
                        "item": None,
                        "label": "Steuern",
                        "block": "ordinary_income",
                        "slug_en": "taxes",
                        "amounts": [200_000],
                    },
                    {
                        "row": 1,
                        "item": "4012000",
                        "label": "Grundsteuer B",
                        "block": "ordinary_income",
                        "slug_en": "taxes",
                        "amounts": [100_000],
                    },
                ],
            }
        ],
    }
    det_unrep = {
        "unit": {"slug": "u-611", "code": "6.1.1", "name": "Steuern"},
        "tables": [
            {
                "statement": "result",
                "part": 2,
                "detailed": True,
                "columns": [{"fiscal_year": 2026, "role": "plan"}],
                "lines": [
                    {
                        "row": 1,
                        "item": None,
                        "label": "Steuern",
                        "block": "ordinary_income",
                        "slug_en": "taxes",
                        "amounts": [None],
                    },
                    {
                        "row": 1,
                        "item": "4012000",
                        "label": "Grundsteuer B",
                        "block": "ordinary_income",
                        "slug_en": "taxes",
                        "amounts": [None],
                    },
                ],
            }
        ],
    }
    budget_3y = {
        "release": {"label": "r", "released_at": "2026-01-01T00:00:00Z", "licence": "CC-BY-4.0"},
        "area": {"ars": "999990000001", "name": "Musterdorf"},
        "plans": [{"plan_year": py, "document": {"title": f"P{py}"}} for py in (2025, 2026, 2027)],
        "years": [
            {
                "fiscal_year": py,
                "status": "plan",
                "best": {"plan_year": py, "role": "plan"},
                "planned": {"plan_year": py, "role": "plan"},
            }
            for py in (2025, 2026, 2027)
        ],
    }
    ans_unrep = build_topics_answer_from_loaders(
        release=budget_3y["release"],
        area=budget_3y["area"],
        topics=(
            TopicConfig(
                id="s",
                name_de="S",
                name_en="S",
                measure="income",
                codes=("6.1.1",),
                items=("4012000",),
            ),
        ),
        budget=budget_3y,
        task_trees_by_plan_year={2025: tree_25, 2026: tree_26, 2027: tree_27},
        accounts_by_year={},
        tax_overview=None,
        load_unit=lambda py, slug: det_25 if py == 2025 else (det_unrep if py == 2026 else det_27),
        profile=SCHLESWIG_HOLSTEIN,
    )
    y26_u = next(y for y in ans_unrep["topics"][0]["years"] if y["fiscal_year"] == 2026)
    assert y26_u["missing_reason_kind"] == "items_unreported"


def test_review_2_m1_account_lines_supplement_shared_and_all_four_rules() -> None:
    """Review 2 M1: single Python account-lines supplement helper covers all 4 rules for topics and income."""
    from haushalt.income import build_account_lines_supplement_notice

    def _obs(amt: int) -> dict[str, Any]:
        return {
            "fiscal_year": 2026,
            "amount_eur": amt,
            "kind": "plan",
            "precision_eur": 1000,
            "source_kind": "supplementary_budget",
            "source_plan_year": 2026,
            "supplement": 1,
            "document_sha256": "b" * 64,
            "page": 12,
            "footnote": None,
            "others": [],
        }

    detail = {
        "unit": {"slug": "u-611", "code": "6.1.1", "name": "Steuern"},
        "tables": [
            {
                "statement": "result",
                "part": 2,
                "detailed": True,
                "columns": [{"fiscal_year": 2026, "role": "plan"}],
                "lines": [
                    {
                        "row": 1,
                        "item": None,
                        "label": "Steuern und ähnliche Abgaben",
                        "block": "ordinary_income",
                        "slug_en": "taxes",
                        "page": 580,
                        "amounts": [1_123_000],
                        "replaced": [
                            {
                                "amount_eur": 1_023_100,
                                "supplement": 1,
                                "page": 580,
                                "supplement_page": 20,
                                "supplement_document_sha256": "b" * 64,
                            }
                        ],
                    },
                    # Rule 1: difference within rounding (623,100 -> 623,000, precision 1,000) is NO change.
                    {
                        "row": 1,
                        "item": "4051000",
                        "label": "Einkommensteueranteil",
                        "block": "ordinary_income",
                        "slug_en": "taxes",
                        "page": 580,
                        "amounts": [None],
                        "replaced": [
                            {
                                "amount_eur": 623_100,
                                "supplement": 1,
                                "page": 580,
                                "supplement_page": 20,
                                "supplement_document_sha256": "b" * 64,
                            }
                        ],
                    },
                    # Real change above rounding (400,000 -> 500,000).
                    {
                        "row": 1,
                        "item": "4013000",
                        "label": "Gewerbesteuer",
                        "block": "ordinary_income",
                        "slug_en": "taxes",
                        "page": 580,
                        "amounts": [None],
                        "replaced": [
                            {
                                "amount_eur": 400_000,
                                "supplement": 1,
                                "page": 580,
                                "supplement_page": 20,
                                "supplement_document_sha256": "b" * 64,
                            }
                        ],
                    },
                    # Rule 2: dropped 0 EUR account (orig=0, in_force=None) is NO change.
                    {
                        "row": 1,
                        "item": "4142000",
                        "label": "Nullposten",
                        "block": "ordinary_income",
                        "slug_en": "taxes",
                        "page": 580,
                        "amounts": [None],
                        "replaced": [
                            {
                                "amount_eur": 0,
                                "supplement": 1,
                                "page": 580,
                                "supplement_page": 20,
                                "supplement_document_sha256": "b" * 64,
                            }
                        ],
                    },
                ],
            }
        ],
    }
    tov = {
        "years": [2026],
        "lines": [
            {
                "code": "ekst",
                "section": "revenue",
                "total": False,
                "label_de": "Einkommensteueranteil",
                "label_en": "Income tax share",
                "budget_row": 1,
                "account": "4051000",
                "values": [_obs(623_000)],
            },
            {
                "code": "gewst",
                "section": "revenue",
                "total": False,
                "label_de": "Gewerbesteuer",
                "label_en": "Trade tax",
                "budget_row": 1,
                "account": "4013000",
                "values": [_obs(500_000)],
            },
        ],
    }
    tree = {
        "lens": "task",
        "plan_year": 2026,
        "nodes": [
            {
                "id": "root",
                "parent": None,
                "kind": "root",
                "label": "G",
                "code": None,
                "unit": None,
                "figures": [
                    {
                        "fiscal_year": 2026,
                        "role": "plan",
                        "income": 1_123_000,
                        "expenses": 0,
                        "result": 1_123_000,
                    }
                ],
            },
            {
                "id": "u-611",
                "parent": "root",
                "kind": "unit",
                "label": "Steuern",
                "code": "6.1.1",
                "unit": {"slug": "u-611", "code": "6.1.1", "name": "Steuern"},
                "figures": [
                    {
                        "fiscal_year": 2026,
                        "role": "plan",
                        "income": 1_123_000,
                        "expenses": 0,
                        "result": 1_123_000,
                    }
                ],
            },
        ],
    }
    budget = {
        "release": {"label": "r", "released_at": "2026-01-01T00:00:00Z", "licence": "CC-BY-4.0"},
        "area": {"ars": "999990000001", "name": "Musterdorf"},
        "plans": [
            {
                "plan_year": 2026,
                "supplements": [{"number": 1, "sha256": "b" * 64}],
                "document": {"title": "P26"},
            }
        ],
        "years": [
            {
                "fiscal_year": 2026,
                "status": "plan",
                "best": {"plan_year": 2026, "role": "plan"},
                "planned": {"plan_year": 2026, "role": "plan"},
            }
        ],
    }
    tp = TopicConfig(
        id="steuern",
        name_de="Steuern",
        name_en="Taxes",
        measure="income",
        codes=("6.1.1",),
        items=("4051000", "4013000", "4142000"),
    )
    ans = build_topics_answer_from_loaders(
        release=budget["release"],
        area=budget["area"],
        topics=(tp,),
        budget=budget,
        task_trees_by_plan_year={2026: tree},
        accounts_by_year={},
        tax_overview=tov,
        load_unit=lambda py, slug: detail if slug == "u-611" else None,
        profile=SCHLESWIG_HOLSTEIN,
    )
    supp = ans["topics"][0]["years"][0]["parts_supplement"]
    assert supp is not None
    # Rule 4: overview-filled row counts as filled, not dropped.
    assert supp["has_tax_overview_filled_rows"] is True
    assert supp["dropped_rows"] == []
    items_changed = [c["item"] for c in supp["changes"]]
    # Rule 1: 4051000 within rounding must NOT appear.
    assert "4051000" not in items_changed
    # Rule 2: dropped 0 EUR 4142000 must NOT appear.
    assert "4142000" not in items_changed
    # Rule 3: exact printed row total (item=None) AND real change 4013000 MUST stay.
    assert None in items_changed
    assert "4013000" in items_changed
    # Shared helper called directly produces the exact same changes for income views.
    direct = build_account_lines_supplement_notice(
        details_by_slug={"u-611": detail},
        unit_slugs=("u-611",),
        fiscal_year=2026,
        role="plan",
        plan_year=2026,
        tax_overview=tov,
        block_slug_filter=(("ordinary_income", "taxes"),),
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert direct is not None
    assert direct["changes"] == supp["changes"]


def test_review_3_m1_mixed_dropped_and_kept_rows_original_totals() -> None:
    """Review 3 M1 + L5: mixed row-fallback and kept-accounts rows carry separate original totals."""
    detail = {
        "document": {"title": "Haushaltsplan 2026", "pages": 100},
        "unit": {"slug": "u-611", "code": "6.1.1", "name": "Steuern und Zuweisungen"},
        "tables": [
            {
                "statement": "result",
                "detailed": True,
                "pages": [50],
                "columns": [{"fiscal_year": 2026, "role": "plan"}],
                "lines": [
                    {
                        "row": 1,
                        "item": None,
                        "block": "ordinary_income",
                        "slug_en": "taxes",
                        "plain_de": "Steuern",
                        "plain_en": "Taxes",
                        "label": "Steuern",
                        "amounts": [4_500_000],
                        "replaced": [
                            {
                                "amount_eur": 4_400_000,
                                "supplement": 1,
                                "page": 50,
                                "supplement_page": 12,
                                "derived": False,
                            }
                        ],
                    },
                    {
                        "row": 1,
                        "item": "4012000",
                        "block": "ordinary_income",
                        "breakdown": True,
                        "label": "Grundsteuer B",
                        "page": 50,
                        "amounts": [None],
                        "replaced": [
                            {
                                "amount_eur": 2_400_000,
                                "supplement": 1,
                                "page": 50,
                                "supplement_page": 12,
                                "derived": False,
                            }
                        ],
                    },
                    {
                        "row": 1,
                        "item": "4013000",
                        "block": "ordinary_income",
                        "breakdown": True,
                        "label": "Gewerbesteuer",
                        "page": 50,
                        "amounts": [None],
                        "replaced": [
                            {
                                "amount_eur": 2_000_000,
                                "supplement": 1,
                                "page": 50,
                                "supplement_page": 12,
                                "derived": False,
                            }
                        ],
                    },
                    {
                        "row": 2,
                        "item": None,
                        "block": "ordinary_income",
                        "slug_en": "grants",
                        "plain_de": "Zuweisungen",
                        "plain_en": "Grants",
                        "label": "Zuweisungen",
                        "amounts": [6_200_000],
                        "replaced": [
                            {
                                "amount_eur": 6_000_000,
                                "supplement": 1,
                                "page": 51,
                                "supplement_page": 13,
                                "derived": False,
                            }
                        ],
                    },
                    {
                        "row": 2,
                        "item": "4111000",
                        "block": "ordinary_income",
                        "breakdown": True,
                        "label": "Schlüsselzuweisungen",
                        "page": 51,
                        "amounts": [6_200_000],
                        "replaced": [
                            {
                                "amount_eur": 6_000_000,
                                "supplement": 1,
                                "page": 51,
                                "supplement_page": 13,
                                "derived": False,
                            }
                        ],
                    },
                ],
            }
        ],
    }
    tree = {
        "lens": "task",
        "plan_year": 2026,
        "nodes": [
            {
                "id": "root",
                "parent": None,
                "kind": "root",
                "label": "G",
                "code": None,
                "unit": None,
                "figures": [
                    {
                        "fiscal_year": 2026,
                        "role": "plan",
                        "income": 10_700_000,
                        "expenses": 0,
                        "result": 10_700_000,
                    }
                ],
            },
            {
                "id": "u-611",
                "parent": "root",
                "kind": "unit",
                "label": "Steuern",
                "code": "6.1.1",
                "unit": {"slug": "u-611", "code": "6.1.1", "name": "Steuern"},
                "figures": [
                    {
                        "fiscal_year": 2026,
                        "role": "plan",
                        "income": 10_700_000,
                        "expenses": 0,
                        "result": 10_700_000,
                    }
                ],
            },
        ],
    }
    budget = {
        "release": {"label": "r1", "released_at": "2026-01-01T00:00:00Z", "licence": "CC-BY-4.0"},
        "area": {"ars": "999990000001", "name": "Musterdorf"},
        "plans": [
            {
                "plan_year": 2026,
                "supplements": [{"number": 1, "sha256": "b" * 64}],
                "document": {"title": "P26"},
            }
        ],
        "years": [
            {
                "fiscal_year": 2026,
                "status": "plan",
                "best": {"plan_year": 2026, "role": "plan"},
                "planned": {"plan_year": 2026, "role": "plan"},
            }
        ],
    }
    tp = TopicConfig(
        id="steuern",
        name_de="Steuern",
        name_en="Taxes",
        measure="income",
        codes=("6.1.1",),
        items=("401", "4111000"),
    )
    ans = build_topics_answer_from_loaders(
        release=budget["release"],
        area=budget["area"],
        topics=(tp,),
        budget=budget,
        task_trees_by_plan_year={2026: tree},
        accounts_by_year={},
        tax_overview=None,
        load_unit=lambda py, slug: detail if slug == "u-611" else None,
        profile=SCHLESWIG_HOLSTEIN,
    )
    acc = ans["topics"][0]["years"][0]["accounts"]
    assert acc is not None
    assert acc["mode"] == "items"
    assert acc["total_eur"] == 10_700_000
    # Whole-topic original total combines row-fallback original (4.4M) + kept-item original (6.0M).
    assert acc["original_total_eur"] == 10_400_000
    # Dropped-items table total carries ONLY the original total of the dropped rows (4.4M).
    assert acc["dropped_original_total_eur"] == 4_400_000
    assert len(acc["dropped_original_items"]) == 2


def test_review_3_l1_dead_items_without_accounts_and_question_topic_without_topics_fail() -> None:
    """Review 3 L1: dead items on account-less units and question->topic with empty topics must abort."""
    tree = {
        "lens": "task",
        "plan_year": 2026,
        "nodes": [
            {
                "id": "root",
                "parent": None,
                "kind": "root",
                "label": "G",
                "code": None,
                "unit": None,
                "figures": [
                    {
                        "fiscal_year": 2026,
                        "role": "plan",
                        "income": 0,
                        "expenses": 50_000,
                        "result": -50_000,
                    }
                ],
            },
            {
                "id": "u-111",
                "parent": "root",
                "kind": "unit",
                "label": "Gremien",
                "code": "1.1.1.00",
                "unit": {"slug": "u-111", "code": "1.1.1.00", "name": "Gremien"},
                "figures": [
                    {
                        "fiscal_year": 2026,
                        "role": "plan",
                        "income": 0,
                        "expenses": 50_000,
                        "result": -50_000,
                    }
                ],
            },
        ],
    }
    header_only_detail = {
        "document": {"title": "P26", "pages": 10},
        "unit": {"slug": "u-111", "code": "1.1.1.00", "name": "Gremien"},
        "tables": [
            {
                "statement": "result",
                "detailed": False,
                "pages": [5],
                "columns": [{"fiscal_year": 2026, "role": "plan"}],
                "lines": [
                    {
                        "row": 11,
                        "item": None,
                        "block": "ordinary_expenses",
                        "label": "Personal",
                        "amounts": [50_000],
                    }
                ],
            }
        ],
    }
    dead_item_topic = TopicConfig(
        id="gremien-dead",
        name_de="Gremien",
        name_en="Council",
        measure="expenses",
        codes=("1.1.1.00",),
        items=("9999999",),
    )
    with pytest.raises(TopicsValidationError, match="9999999"):
        validate_topics_against_loaders(
            (dead_item_topic,),
            task_trees_by_plan_year={2026: tree},
            load_unit=lambda py, slug: header_only_detail if slug == "u-111" else None,
        )

    from haushalt.instance import QuestionSlotConfig

    dangling_question = (QuestionSlotConfig(slot="fire", topic_id="feuerwehr", codes=()),)
    with pytest.raises(TopicsValidationError, match="feuerwehr"):
        validate_topics_against_loaders(
            (),
            task_trees_by_plan_year={2026: tree},
            load_unit=lambda py, slug: header_only_detail if slug == "u-111" else None,
            question_slots=dangling_question,
        )


def test_review_3_l5_items_course_dropped_supplement_number_and_sum_core_zero() -> None:
    """Review 3 L5: pin items_course.years[].dropped_supplement_number and _sum_core 0-EUR guard."""
    # Part A: items_course records dropped_supplement_number=2 on the dropped year and None on in-force year.
    detail_25 = {
        "document": {"title": "P25", "pages": 50},
        "unit": {"slug": "u-611", "code": "6.1.1", "name": "Steuern"},
        "tables": [
            {
                "statement": "result",
                "detailed": True,
                "pages": [10],
                "columns": [{"fiscal_year": 2025, "role": "plan"}],
                "lines": [
                    {
                        "row": 1,
                        "item": None,
                        "block": "ordinary_income",
                        "slug_en": "taxes",
                        "label": "Steuern",
                        "amounts": [2_000_000],
                    },
                    {
                        "row": 1,
                        "item": "4012000",
                        "block": "ordinary_income",
                        "breakdown": True,
                        "label": "Grundsteuer B",
                        "page": 10,
                        "amounts": [2_000_000],
                    },
                ],
            }
        ],
    }
    detail_26 = {
        "document": {"title": "P26", "pages": 50},
        "unit": {"slug": "u-611", "code": "6.1.1", "name": "Steuern"},
        "tables": [
            {
                "statement": "result",
                "detailed": True,
                "pages": [10],
                "columns": [{"fiscal_year": 2026, "role": "plan"}],
                "lines": [
                    {
                        "row": 1,
                        "item": None,
                        "block": "ordinary_income",
                        "slug_en": "taxes",
                        "label": "Steuern",
                        "amounts": [2_500_000],
                        "replaced": [
                            {
                                "amount_eur": 2_200_000,
                                "supplement": 2,
                                "page": 10,
                                "supplement_page": 8,
                                "derived": False,
                            }
                        ],
                    },
                    {
                        "row": 1,
                        "item": "4012000",
                        "block": "ordinary_income",
                        "breakdown": True,
                        "label": "Grundsteuer B",
                        "page": 10,
                        "amounts": [None],
                        "replaced": [
                            {
                                "amount_eur": 2_200_000,
                                "supplement": 2,
                                "page": 10,
                                "supplement_page": 8,
                                "derived": False,
                            }
                        ],
                    },
                ],
            }
        ],
    }

    def _tax_tree(py: int, inc: int) -> dict[str, Any]:
        return {
            "lens": "task",
            "plan_year": py,
            "nodes": [
                {
                    "id": "root",
                    "parent": None,
                    "kind": "root",
                    "label": "G",
                    "code": None,
                    "unit": None,
                    "figures": [
                        {
                            "fiscal_year": py,
                            "role": "plan",
                            "income": inc,
                            "expenses": 0,
                            "result": inc,
                        }
                    ],
                },
                {
                    "id": "u-611",
                    "parent": "root",
                    "kind": "unit",
                    "label": "Steuern",
                    "code": "6.1.1",
                    "unit": {"slug": "u-611", "code": "6.1.1", "name": "Steuern"},
                    "figures": [
                        {
                            "fiscal_year": py,
                            "role": "plan",
                            "income": inc,
                            "expenses": 0,
                            "result": inc,
                        }
                    ],
                },
            ],
        }

    budget_a = {
        "release": {"label": "r1", "released_at": "2026-01-01T00:00:00Z", "licence": "CC-BY-4.0"},
        "area": {"ars": "999990000001", "name": "Musterdorf"},
        "plans": [
            {"plan_year": 2025, "supplements": [], "document": {"title": "P25"}},
            {
                "plan_year": 2026,
                "supplements": [{"number": 2, "sha256": "b" * 64}],
                "document": {"title": "P26"},
            },
        ],
        "years": [
            {
                "fiscal_year": 2025,
                "status": "plan",
                "best": {"plan_year": 2025, "role": "plan"},
                "planned": {"plan_year": 2025, "role": "plan"},
            },
            {
                "fiscal_year": 2026,
                "status": "plan",
                "best": {"plan_year": 2026, "role": "plan"},
                "planned": {"plan_year": 2026, "role": "plan"},
            },
        ],
    }
    tp_a = TopicConfig(
        id="steuern",
        name_de="Steuern",
        name_en="Taxes",
        measure="income",
        codes=("6.1.1",),
        items=("4012000",),
    )
    ans_a = build_topics_answer_from_loaders(
        release=budget_a["release"],
        area=budget_a["area"],
        topics=(tp_a,),
        budget=budget_a,
        task_trees_by_plan_year={
            2025: _tax_tree(2025, 2_000_000),
            2026: _tax_tree(2026, 2_500_000),
        },
        accounts_by_year={},
        tax_overview=None,
        load_unit=lambda py, slug: detail_25 if py == 2025 else detail_26,
        profile=SCHLESWIG_HOLSTEIN,
    )
    ic_years = {y["fiscal_year"]: y for y in ans_a["topics"][0]["items_course"]["years"]}
    assert ic_years[2025]["basis"] == "plan"
    assert ic_years[2025]["dropped_supplement_number"] is None
    assert ic_years[2026]["basis"] == "original"
    assert ic_years[2026]["dropped_supplement_number"] == 2

    # Part B: _sum_core rejects a secondary basis (planned) where a core part has amount == 0
    # even when the primary basis (actual) has that core part non-zero in every year.
    tree_plan_24 = {
        "lens": "task",
        "plan_year": 2024,
        "nodes": [
            {
                "id": "root",
                "parent": None,
                "kind": "root",
                "label": "G",
                "code": None,
                "unit": None,
                "figures": [
                    {
                        "fiscal_year": 2024,
                        "role": "plan",
                        "income": 0,
                        "expenses": 0,
                        "result": 0,
                    }
                ],
            },
            {
                "id": "u-a",
                "parent": "root",
                "kind": "unit",
                "label": "Schule A",
                "code": "2.1.1",
                "unit": {"slug": "u-a", "code": "2.1.1", "name": "Schule A"},
                "figures": [
                    {
                        "fiscal_year": 2024,
                        "role": "plan",
                        "income": 0,
                        "expenses": 0,
                        "result": 0,
                    }
                ],
            },
        ],
    }
    tree_plan_26 = {
        "lens": "task",
        "plan_year": 2026,
        "nodes": [
            {
                "id": "root",
                "parent": None,
                "kind": "root",
                "label": "G",
                "code": None,
                "unit": None,
                "figures": [
                    {
                        "fiscal_year": 2024,
                        "role": "actual",
                        "income": 0,
                        "expenses": 100_000,
                        "result": -100_000,
                    },
                    {
                        "fiscal_year": 2025,
                        "role": "previous_plan",
                        "income": 0,
                        "expenses": 150_000,
                        "result": -150_000,
                    },
                ],
            },
            {
                "id": "u-a",
                "parent": "root",
                "kind": "unit",
                "label": "Schule A",
                "code": "2.1.1",
                "unit": {"slug": "u-a", "code": "2.1.1", "name": "Schule A"},
                "figures": [
                    {
                        "fiscal_year": 2024,
                        "role": "actual",
                        "income": 0,
                        "expenses": 100_000,
                        "result": -100_000,
                    },
                    {
                        "fiscal_year": 2025,
                        "role": "previous_plan",
                        "income": 0,
                        "expenses": 100_000,
                        "result": -100_000,
                    },
                ],
            },
            {
                "id": "u-b",
                "parent": "root",
                "kind": "unit",
                "label": "Schule B",
                "code": "2.1.2",
                "unit": {"slug": "u-b", "code": "2.1.2", "name": "Schule B"},
                "figures": [
                    {
                        "fiscal_year": 2025,
                        "role": "previous_plan",
                        "income": 0,
                        "expenses": 50_000,
                        "result": -50_000,
                    },
                ],
            },
        ],
    }
    budget_b = {
        "release": {"label": "r1", "released_at": "2026-01-01T00:00:00Z", "licence": "CC-BY-4.0"},
        "area": {"ars": "999990000001", "name": "Musterdorf"},
        "plans": [
            {"plan_year": 2024, "supplements": [], "document": {"title": "P24"}},
            {"plan_year": 2026, "supplements": [], "document": {"title": "P26"}},
        ],
        "years": [
            {
                "fiscal_year": 2024,
                "status": "actual",
                "best": {"plan_year": 2026, "role": "actual"},
                "planned": {"plan_year": 2024, "role": "plan"},
            },
            {
                "fiscal_year": 2025,
                "status": "plan",
                "best": {"plan_year": 2026, "role": "previous_plan"},
                "planned": {"plan_year": 2026, "role": "previous_plan"},
            },
        ],
    }
    tp_b = TopicConfig(
        id="schulen",
        name_de="Schulen",
        name_en="Schools",
        measure="expenses",
        codes=("2.1.1", "2.1.2"),
    )
    ans_b = build_topics_answer_from_loaders(
        release=budget_b["release"],
        area=budget_b["area"],
        topics=(tp_b,),
        budget=budget_b,
        task_trees_by_plan_year={2024: tree_plan_24, 2026: tree_plan_26},
        accounts_by_year={},
        tax_overview=None,
        load_unit=lambda py, slug: None,
        profile=SCHLESWIG_HOLSTEIN,
    )
    topic_b = ans_b["topics"][0]
    assert topic_b["core_series"] is not None
    assert topic_b["core_series"]["part_count"] == 1
    yr_24 = next(y for y in topic_b["years"] if y["fiscal_year"] == 2024)
    assert yr_24["core_actual_eur"] == 100_000
    assert yr_24["core_planned_eur"] is None


def test_review_topics_final_l1_sum_core_reaches_none_and_zero_guards() -> None:
    """Review topics_final L1: exercise both halves of `_sum_core`'s `val is None or val == 0` guard."""

    # Half 1 (core2.py case): two core parts (a, b) in 2024 actual and 2025 previous_plan, plus c in 2025
    # to trigger has_composition_change. In 2024 plan, part a has 0 expenses (dropped -> val is None) while
    # part b has 70,000 EUR (so planned_part_amounts is non-empty and _sum_core reaches `val is None`).
    def _unit(uid: str, code: str, figs: list[tuple[int, str, int, int]]) -> dict[str, Any]:
        return {
            "id": uid,
            "parent": "root",
            "kind": "unit",
            "label": uid,
            "code": code,
            "unit": {"slug": uid, "code": code, "name": uid},
            "figures": [
                {
                    "fiscal_year": y,
                    "role": r,
                    "income": inc,
                    "expenses": exp,
                    "result": inc - exp,
                }
                for y, r, inc, exp in figs
            ],
        }

    def _tree(py: int, units: list[dict[str, Any]]) -> dict[str, Any]:
        cols = sorted({(f["fiscal_year"], f["role"]) for u in units for f in u["figures"]})
        return {
            "lens": "task",
            "plan_year": py,
            "nodes": [
                {
                    "id": "root",
                    "parent": None,
                    "kind": "root",
                    "label": "G",
                    "code": None,
                    "unit": None,
                    "figures": [
                        {"fiscal_year": y, "role": r, "income": 0, "expenses": 1, "result": -1}
                        for y, r in cols
                    ],
                },
                *units,
            ],
        }

    t24 = _tree(
        2024,
        [
            _unit("a", "2.1.1", [(2024, "plan", 5_000, 0)]),
            _unit("b", "2.1.2", [(2024, "plan", 0, 70_000)]),
        ],
    )
    t26 = _tree(
        2026,
        [
            _unit(
                "a", "2.1.1", [(2024, "actual", 0, 100_000), (2025, "previous_plan", 0, 100_000)]
            ),
            _unit("b", "2.1.2", [(2024, "actual", 0, 80_000), (2025, "previous_plan", 0, 80_000)]),
            _unit("c", "2.1.3", [(2025, "previous_plan", 0, 50_000)]),
        ],
    )
    budget = {
        "release": {"label": "r1", "released_at": "2026-01-01T00:00:00Z", "licence": "CC-BY-4.0"},
        "area": {"ars": "999990000001", "name": "Musterdorf"},
        "plans": [
            {"plan_year": 2024, "supplements": [], "document": {"title": "P24"}},
            {"plan_year": 2026, "supplements": [], "document": {"title": "P26"}},
        ],
        "years": [
            {
                "fiscal_year": 2024,
                "status": "actual",
                "best": {"plan_year": 2026, "role": "actual"},
                "planned": {"plan_year": 2024, "role": "plan"},
            },
            {
                "fiscal_year": 2025,
                "status": "plan",
                "best": {"plan_year": 2026, "role": "previous_plan"},
                "planned": {"plan_year": 2026, "role": "previous_plan"},
            },
        ],
    }
    ans_none = build_topics_answer_from_loaders(
        release=budget["release"],
        area=budget["area"],
        topics=(TopicConfig(id="s", name_de="S", name_en="S", measure="expenses", codes=("2.1",)),),
        budget=budget,
        task_trees_by_plan_year={2024: t24, 2026: t26},
        accounts_by_year={},
        tax_overview=None,
        load_unit=lambda py, slug: None,
        profile=SCHLESWIG_HOLSTEIN,
    )["topics"][0]
    assert ans_none["core_series"] is not None
    assert ans_none["core_series"]["part_count"] == 2
    y24_none = next(y for y in ans_none["years"] if y["fiscal_year"] == 2024)
    assert y24_none["planned_eur"] == 70_000
    assert y24_none["core_actual_eur"] == 180_000
    assert y24_none["core_planned_eur"] is None

    # Half 2 (val == 0): items topic with two core accounts (4012000, 4013000) non-zero in 2024 actual
    # and 2025 plan (plus 4014000 in 2025 for composition change); in 2024 plan a supplement cut 4012000
    # from 50,000 to 0 while 4013000 stays 70,000 -> planned_part_amounts has {"item:4012000": 0, "item:4013000": 70000}.
    def _tax_unit_tree(py: int, cols: list[tuple[int, str, int]]) -> dict[str, Any]:
        return {
            "lens": "task",
            "plan_year": py,
            "nodes": [
                {
                    "id": "root",
                    "parent": None,
                    "kind": "root",
                    "label": "G",
                    "code": None,
                    "unit": None,
                    "figures": [
                        {"fiscal_year": y, "role": r, "income": inc, "expenses": 0, "result": inc}
                        for y, r, inc in cols
                    ],
                },
                {
                    "id": "u-tax",
                    "parent": "root",
                    "kind": "unit",
                    "label": "Steuern",
                    "code": "6.1.1",
                    "unit": {"slug": "u-tax", "code": "6.1.1", "name": "Steuern"},
                    "figures": [
                        {"fiscal_year": y, "role": r, "income": inc, "expenses": 0, "result": inc}
                        for y, r, inc in cols
                    ],
                },
            ],
        }

    detail_24 = {
        "unit": {"slug": "u-tax", "code": "6.1.1", "name": "Steuern"},
        "tables": [
            {
                "statement": "result",
                "part": 2,
                "columns": [{"fiscal_year": 2024, "role": "plan"}],
                "lines": [
                    {
                        "row": 1,
                        "item": None,
                        "breakdown": None,
                        "label": "Steuern",
                        "block": "ordinary_income",
                        "amounts": [70_000],
                    },
                    {
                        "row": 1,
                        "item": "4012000",
                        "breakdown": True,
                        "label": "Grundsteuer B",
                        "block": "ordinary_income",
                        "amounts": [0],
                        "replaced": [{"amount_eur": 50_000, "supplement": 1}],
                    },
                    {
                        "row": 1,
                        "item": "4013000",
                        "breakdown": True,
                        "label": "Gewerbesteuer",
                        "block": "ordinary_income",
                        "amounts": [70_000],
                    },
                ],
            }
        ],
    }
    detail_26 = {
        "unit": {"slug": "u-tax", "code": "6.1.1", "name": "Steuern"},
        "tables": [
            {
                "statement": "result",
                "part": 2,
                "columns": [
                    {"fiscal_year": 2024, "role": "actual"},
                    {"fiscal_year": 2025, "role": "previous_plan"},
                ],
                "lines": [
                    {
                        "row": 1,
                        "item": None,
                        "breakdown": None,
                        "label": "Steuern",
                        "block": "ordinary_income",
                        "amounts": [180_000, 230_000],
                    },
                    {
                        "row": 1,
                        "item": "4012000",
                        "breakdown": True,
                        "label": "Grundsteuer B",
                        "block": "ordinary_income",
                        "amounts": [100_000, 100_000],
                    },
                    {
                        "row": 1,
                        "item": "4013000",
                        "breakdown": True,
                        "label": "Gewerbesteuer",
                        "block": "ordinary_income",
                        "amounts": [80_000, 80_000],
                    },
                    {
                        "row": 1,
                        "item": "4014000",
                        "breakdown": True,
                        "label": "Hundesteuer",
                        "block": "ordinary_income",
                        "amounts": [0, 50_000],
                    },
                ],
            }
        ],
    }
    ans_zero = build_topics_answer_from_loaders(
        release=budget["release"],
        area=budget["area"],
        topics=(
            TopicConfig(
                id="steuern",
                name_de="Steuern",
                name_en="Taxes",
                measure="income",
                codes=("6.1.1",),
                items=("4012000", "4013000", "4014000"),
            ),
        ),
        budget=budget,
        task_trees_by_plan_year={
            2024: _tax_unit_tree(2024, [(2024, "plan", 70_000)]),
            2026: _tax_unit_tree(
                2026, [(2024, "actual", 180_000), (2025, "previous_plan", 230_000)]
            ),
        },
        accounts_by_year={},
        tax_overview=None,
        load_unit=lambda py, slug: detail_24 if py == 2024 else detail_26,
        profile=SCHLESWIG_HOLSTEIN,
    )["topics"][0]
    assert ans_zero["core_series"] is not None
    assert ans_zero["core_series"]["part_count"] == 2
    y24_zero = next(y for y in ans_zero["years"] if y["fiscal_year"] == 2024)
    assert y24_zero["planned_eur"] == 70_000
    assert y24_zero["core_actual_eur"] == 180_000
    assert y24_zero["core_planned_eur"] is None


def test_review_topics_final_l3_without_plan_tree_summary_says_not_checked() -> None:
    """Review topics_final L3: without a readable plan tree, summary says 'not checked', never 'validated'."""
    from haushalt.release import ReleaseResult, format_release_summary

    checked = validate_topics_against_loaders(
        (TopicConfig(id="ghost", name_de="G", name_en="G", codes=("9.9.9",)),),
        task_trees_by_plan_year={},
        load_unit=lambda py, slug: None,
    )
    assert checked is False

    res = ReleaseResult(
        released=True,
        release_id=1,
        label="2026-12-24.1",
        released_at=None,
        released_by="test",
        licence="CC-BY-4.0",
        note=None,
        out_dir=None,
        plans=(),
        topics_count=3,
        topics_validated=False,
    )
    summary = format_release_summary(res)
    assert "not checked" in summary
    assert "validated" not in summary


def test_review_topics_final_l4_dead_question_code_names_instance_toml() -> None:
    """Review topics_final L4: a dead `[questions]` code names `instance.toml`, not `topics.toml`."""
    from haushalt.instance import QuestionSlotConfig

    tree = {
        "lens": "task",
        "plan_year": 2026,
        "nodes": [
            {
                "id": "root",
                "parent": None,
                "kind": "root",
                "label": "G",
                "code": None,
                "unit": None,
                "figures": [],
            },
            {
                "id": "u1",
                "parent": "root",
                "kind": "unit",
                "label": "Verwaltung",
                "code": "1.1.1",
                "unit": {"slug": "u1", "code": "1.1.1", "name": "Verwaltung"},
                "figures": [],
            },
        ],
    }
    with pytest.raises(TopicsValidationError) as exc_info:
        validate_topics_against_loaders(
            (),
            task_trees_by_plan_year={2026: tree},
            load_unit=lambda py, slug: None,
            question_slots=(QuestionSlotConfig(slot="council", codes=("9.9.9",)),),
        )
    msg = str(exc_info.value)
    assert "instance.toml" in msg
    assert "[questions].council" in msg
    assert "Dead entries in topics.toml" not in msg
