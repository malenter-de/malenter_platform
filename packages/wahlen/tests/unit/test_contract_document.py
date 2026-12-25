"""The contract file itself: a stray keyword is a sentence that lost its quotation marks."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import yaml

CONTRACT = Path(__file__).resolve().parents[4] / "spec" / "api" / "wahlen.openapi.yaml"

_SCHEMA_KEYWORDS = frozenset(
    {
        "$ref",
        "additionalProperties",
        "allOf",
        "anyOf",
        "const",
        "description",
        "enum",
        "examples",
        "format",
        "items",
        "maxItems",
        "maximum",
        "minItems",
        "minLength",
        "minimum",
        "oneOf",
        "pattern",
        "properties",
        "required",
        "title",
        "type",
        "uniqueItems",
    }
)


def _unknown_keywords(schema: Any, where: str) -> Iterator[str]:
    if not isinstance(schema, dict):
        return
    for keyword in schema:
        if keyword not in _SCHEMA_KEYWORDS:
            yield f"{where}: {keyword!r}"
    for name, child in schema.get("properties", {}).items():
        yield from _unknown_keywords(child, f"{where}.{name}")
    for keyword in ("items", "additionalProperties"):
        yield from _unknown_keywords(schema.get(keyword), f"{where}.{keyword}")
    for keyword in ("allOf", "anyOf", "oneOf"):
        for index, child in enumerate(schema.get(keyword, [])):
            yield from _unknown_keywords(child, f"{where}.{keyword}[{index}]")


def test_contract_schemas_hold_known_keywords_only() -> None:
    schemas = yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))["components"]["schemas"]
    found = [line for name, schema in schemas.items() for line in _unknown_keywords(schema, name)]
    assert schemas
    assert found == []
