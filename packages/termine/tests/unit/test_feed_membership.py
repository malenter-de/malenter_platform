"""A date that enters, leaves or comes back to a feed without a change of its own content."""

from __future__ import annotations

import uuid
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from termine._release_compute import RawEventRow, compute_published_rows
from termine.answers import PublishedTermineRelease
from termine.feeds import load_feeds_file
from termine.publish import build_published_files

from .test_regular_events import ARS, PORTAL_SITE, T0, _extract_prior, _occ, _source, _to_published

pytestmark = pytest.mark.unit

PUB = uuid.UUID("77777777-7777-5777-8777-777777777777")
FEED = """
[[feed]]
slug = "{slug}"
group = "all"
title = {{ de = "{slug}", en = "{slug}" }}
description = {{ de = "Termine.", en = "Dates." }}
"""


def _releases(
    tmp_path: Path, steps: list[tuple[tuple[str, ...], tuple[str, ...]]]
) -> list[PublishedTermineRelease]:
    """One release per step: the feeds the catalogue declares, the feeds the source names."""
    event = RawEventRow(
        1, PUB, "Lesung", None, "veranstaltungen", None, "feed", False, None, (), None, T0, None,
        "club", "https://club.neubach.example/lesung",
    )  # fmt: skip
    history: list[PublishedTermineRelease] = []
    for number, (declared, named) in enumerate(steps, start=1):
        catalogue = tmp_path / f"feeds_{number}.toml"
        catalogue.write_text("".join(FEED.format(slug=slug) for slug in declared), encoding="utf-8")
        as_of = _day(number)
        prior: dict[str, Any] = {
            "prior_dates": {},
            "prior_max_sequence": {},
            "prior_feeds_history": {},
        }
        if history:
            dates, max_seq, feeds, release_feeds, all_feeds = _extract_prior(history)
            prior = {
                "prior_dates": dates,
                "prior_max_sequence": max_seq,
                "prior_feeds_history": feeds,
                "prior_release_feeds": release_feeds,
                "prior_all_feeds": all_feeds,
            }
        computed = compute_published_rows(
            ars=ARS,
            portal_site=PORTAL_SITE,
            as_of=as_of,
            zone="Europe/Berlin",
            released_sources={
                "club": _source("club", "Kulturverein", "veranstaltungen", feeds=named)
            },
            feeds_catalog=load_feeds_file(catalogue),
            events=[event],
            occurrences_by_event={1: [_occ(10, 1, date(2027, 3, 4), 19, 0)]},
            places_by_id={},
            occurrence_places={},
            joined_by_leader_pub={PUB: ()},
            last_good_by_source={"club": as_of},
            prior_tombstones={},
            **prior,
        )
        history.append(_to_published(computed, released_at=as_of, release_id=number))
    return history


def _day(number: int) -> datetime:
    return T0 + timedelta(days=40 * (number - 1))


def _rss_items(release: PublishedTermineRelease, slug: str, number: int) -> int:
    files = build_published_files(release, dtstamp=_day(number), as_of=_day(number)).files
    return len(ET.fromstring(files[f"abo/{slug}.xml"]).findall("./channel/item"))


def test_a_feed_that_is_new_itself_makes_its_dates_no_news(tmp_path: Path) -> None:
    first, second = _releases(
        tmp_path, [(("alles",), ("alles",)), (("alles", "neu"), ("alles", "neu"))]
    )
    assert second.dates[0].feeds == ("alles", "neu")
    assert second.dates[0].updated_at == first.dates[0].updated_at
    assert second.dates[0].sequence == 0
    assert _rss_items(second, "alles", 2) == 0
    assert _rss_items(second, "neu", 2) == 0


def test_a_date_that_enters_a_feed_already_there_is_news_in_it(tmp_path: Path) -> None:
    both = ("alles", "kultur")
    first, second = _releases(tmp_path, [(both, ("alles",)), (both, both)])
    assert second.dates[0].feeds == both
    assert second.dates[0].updated_at is not None
    assert first.dates[0].updated_at is not None
    assert second.dates[0].updated_at > first.dates[0].updated_at
    assert second.dates[0].sequence == 0
    assert _rss_items(second, "kultur", 2) == 1


def test_a_date_that_comes_back_to_a_feed_raises_its_sequence(tmp_path: Path) -> None:
    both = ("alles", "kultur")
    releases = _releases(tmp_path, [(both, both), (both, ("alles",)), (both, both)])
    assert [r.dates[0].feeds for r in releases] == [both, ("alles",), both]
    assert [r.dates[0].sequence for r in releases] == [0, 0, 1]
