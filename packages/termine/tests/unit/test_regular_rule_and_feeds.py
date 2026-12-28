"""Unit tests for the regular-event rule and feeds.toml regular=false validation."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from malenter.instance import InstanceConfigError
from termine._release_fields import (
    REGULAR_MAX_MEDIAN_GAP_DAYS,
    REGULAR_MIN_DATES,
    OccurrenceDateRow,
    is_regular_event,
)
from termine.feeds import load_feeds_file, match_occurrence_feeds

pytestmark = pytest.mark.unit


def _write_feeds(tmp_path: Path) -> Any:
    p = tmp_path / "feeds.toml"
    p.write_text(
        """
[[feed]]
slug = "alles"
group = "all"
title = { de = "Alles in Neubach", en = "All in Neubach" }
description = { de = "Alle Termine.", en = "All dates." }

[[feed]]
slug = "ohne-regelmaessiges"
group = "all"
title = { de = "Alles ohne Regelmäßiges", en = "All but the regular dates" }
description = { de = "Alle Termine ohne wöchentliche Reihen.", en = "All dates excluding weekly series." }
regular = false

[[feed]]
slug = "veranstaltungen"
group = "topic"
title = { de = "Veranstaltungen", en = "Events" }
description = { de = "Veranstaltungen.", en = "Events." }
categories = ["veranstaltungen"]
""",
        encoding="utf-8",
    )
    return load_feeds_file(p)


class TestRegularEventRule:
    """Requirement 1 & 15: named constants, counting past dates, ignoring cancelled/withdrawn, same-day dedup."""

    def test_named_constants_and_invented_municipality_series(self) -> None:
        assert REGULAR_MIN_DATES == 8
        assert REGULAR_MAX_MEDIAN_GAP_DAYS == 8

        start = date(2027, 1, 7)  # Thursday
        # Weekly market (12 Thursdays) -> regular.
        market = [
            OccurrenceDateRow(1, start + timedelta(days=7 * i), "confirmed") for i in range(12)
        ]
        assert is_regular_event(market) is True

        # Tour on two weekdays (Wed + Sat for 6 weeks = 12 dates) -> regular.
        wed = date(2027, 1, 6)
        tour = []
        for w in range(6):
            tour.append(OccurrenceDateRow(2, wed + timedelta(days=7 * w), "confirmed"))
            tour.append(OccurrenceDateRow(2, wed + timedelta(days=7 * w + 3), "confirmed"))
        assert is_regular_event(tour) is True

        # Fortnightly course (12 dates, 14-day gaps) -> NOT regular.
        fortnightly = [
            OccurrenceDateRow(3, start + timedelta(days=14 * i), "confirmed") for i in range(12)
        ]
        assert is_regular_event(fortnightly) is False

        # Monthly club evening (12 dates ~30 days apart) -> NOT regular.
        monthly = [OccurrenceDateRow(4, date(2027, m, 15), "confirmed") for m in range(1, 13)]
        assert is_regular_event(monthly) is False

        # Single church service (1 date) and short series (7 weekly dates) -> NOT regular.
        assert is_regular_event([OccurrenceDateRow(5, start, "confirmed")]) is False
        assert (
            is_regular_event(
                [OccurrenceDateRow(5, start + timedelta(days=7 * i), "confirmed") for i in range(7)]
            )
            is False
        )

        # Running-out series (6 past dates + 3 future dates = 9 weekly dates) -> regular.
        past_start = date(2026, 11, 12)
        running_out = [
            OccurrenceDateRow(6, past_start + timedelta(days=7 * i), "confirmed") for i in range(9)
        ]
        assert is_regular_event(running_out) is True

    def test_cancelled_withdrawn_same_day_and_median_boundaries(self) -> None:
        base = date(2027, 1, 7)
        # 7 confirmed + 3 cancelled/withdrawn -> only 7 active days -> NOT regular.
        mixed = [
            OccurrenceDateRow(1, base + timedelta(days=7 * i), "confirmed") for i in range(7)
        ] + [
            OccurrenceDateRow(1, base + timedelta(days=7 * 7), "cancelled"),
            OccurrenceDateRow(1, base + timedelta(days=7 * 8), "withdrawn"),
            OccurrenceDateRow(1, base + timedelta(days=7 * 9), "cancelled"),
        ]
        assert is_regular_event(mixed) is False

        # Two dates on one day count as one day: 2 sessions/day on 4 days = 4 days < 8 -> NOT regular.
        double_days = [
            OccurrenceDateRow(2, base + timedelta(days=7 * i), "confirmed")
            for i in range(4)
            for _ in range(2)
        ]
        assert is_regular_event(double_days) is False

        # Two sessions per fortnight must NOT lower median gap below 14 -> NOT regular.
        double_fortnight = [
            OccurrenceDateRow(3, base + timedelta(days=14 * i), "confirmed")
            for i in range(8)
            for _ in range(2)
        ]
        assert is_regular_event(double_fortnight) is False

        # Even gap count median boundary: [7,7,7,7,9,9,9,9] -> median 8.0 -> regular;
        # [7,7,7,7,10,10,10,10] -> median 8.5 -> NOT regular.
        days_ok = [base]
        for g in (7, 7, 7, 7, 9, 9, 9, 9):
            days_ok.append(days_ok[-1] + timedelta(days=g))
        assert is_regular_event([OccurrenceDateRow(4, d, "confirmed") for d in days_ok]) is True

        days_far = [base]
        for g in (7, 7, 7, 7, 10, 10, 10, 10):
            days_far.append(days_far[-1] + timedelta(days=g))
        assert is_regular_event([OccurrenceDateRow(5, d, "confirmed") for d in days_far]) is False


class TestFeedsRegularConfig:
    """Requirement 12: feeds.toml optional regular = false strictly validated."""

    @pytest.mark.parametrize("bad_value", ['"false"', "0", "1", "[]"])
    def test_rejects_non_boolean_regular_key(self, tmp_path: Path, bad_value: str) -> None:
        p = tmp_path / "feeds.toml"
        p.write_text(
            f"""
[[feed]]
slug = "ohne-regelmaessiges"
group = "all"
title = {{ de = "Ohne", en = "Without" }}
description = {{ de = "Ohne.", en = "Without." }}
regular = {bad_value}
""",
            encoding="utf-8",
        )
        with pytest.raises(InstanceConfigError, match="regular"):
            load_feeds_file(p)

    def test_regular_false_excludes_regular_occurrences_only(self, tmp_path: Path) -> None:
        feeds_cat = _write_feeds(tmp_path)
        assert feeds_cat.by_slug()["alles"].regular is True
        assert feeds_cat.by_slug()["ohne-regelmaessiges"].regular is False
        assert match_occurrence_feeds(
            feeds_cat,
            category="veranstaltungen",
            village=None,
            source_id="club",
            source_feeds=("alles", "ohne-regelmaessiges", "veranstaltungen"),
            regular=False,
        ) == ("alles", "ohne-regelmaessiges", "veranstaltungen")
        assert match_occurrence_feeds(
            feeds_cat,
            category="veranstaltungen",
            village=None,
            source_id="club",
            source_feeds=("alles", "ohne-regelmaessiges", "veranstaltungen"),
            regular=True,
        ) == ("alles", "veranstaltungen")
