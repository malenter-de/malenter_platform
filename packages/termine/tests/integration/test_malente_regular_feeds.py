"""Integration tests for Malente's ohne-regelmaessiges feed and source feed declarations."""

from __future__ import annotations

from pathlib import Path

import pytest

from malenter.instance import load_instance
from termine.catalog import load_optional_categories, validate_source_categories
from termine.feeds import load_feeds, validate_feeds_against_instance
from termine.sources import load_all_calendar_sources

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[4]
MALENTE_INSTANCE = REPO_ROOT / "instances" / "malente"


def test_malente_ohne_regelmaessiges_feed_and_source_declarations() -> None:
    """Requirement 13: ohne-regelmaessiges stands directly after alles with matching exclude_feeds and sources."""
    instance = load_instance(MALENTE_INSTANCE)
    sources = load_all_calendar_sources(MALENTE_INSTANCE)
    categories = load_optional_categories(MALENTE_INSTANCE)
    validate_source_categories(sources, categories)
    feeds = load_feeds(MALENTE_INSTANCE)
    validate_feeds_against_instance(
        feeds, instance=instance, categories=categories, sources=sources
    )

    assert feeds.feeds[0].slug == "alles"
    ohne = feeds.feeds[1]
    assert ohne.slug == "ohne-regelmaessiges"
    assert ohne.group == "all"
    assert ohne.title_de == "Alles ohne Regelmäßiges"
    assert ohne.title_en == "All but the regular dates"
    assert ohne.exclude_feeds == feeds.feeds[0].exclude_feeds
    assert ohne.regular is False

    for src in sources.values():
        if "alles" in src.feeds:
            assert "ohne-regelmaessiges" in src.feeds, src.id
        else:
            assert "ohne-regelmaessiges" not in src.feeds, src.id
