"""Unit tests for ``feeds.toml`` loading, validation, rule matching and Malente feeds."""

from __future__ import annotations

from pathlib import Path

import pytest

from malenter.instance import InstanceConfigError, load_instance
from termine.catalog import load_optional_categories
from termine.feeds import (
    load_feeds,
    load_feeds_file,
    load_termine_portal_site,
    match_occurrence_feeds,
    validate_feeds_against_instance,
)
from termine.sources import load_all_calendar_sources

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[4]


def _write_minimal_feeds(path: Path, content: str) -> Path:
    path.write_text(content, encoding="utf-8")
    return path


def test_load_feeds_and_rule_matching(tmp_path: Path) -> None:
    """Category, area, source and exclude_feeds rules evaluate in topological order."""
    feeds_path = _write_minimal_feeds(
        tmp_path / "feeds.toml",
        """
[[feed]]
slug = "alles"
group = "all"
title = { de = "Alles in Neubach", en = "All in Neubach" }
description = { de = "Alle Termine außer Kreistag.", en = "All dates except county council." }
exclude_feeds = ["kreistag"]

[[feed]]
slug = "rathaus"
group = "topic"
title = { de = "Rathaus", en = "Town hall" }
description = { de = "Sitzungen.", en = "Meetings." }
categories = ["rathaus"]

[[feed]]
slug = "kreistag"
group = "topic"
title = { de = "Kreistag", en = "County council" }
description = { de = "Kreistag.", en = "County council." }
categories = ["kreistag"]

[[feed]]
slug = "altbach"
group = "village"
title = { de = "Altbach", en = "Altbach" }
description = { de = "Termine in Altbach.", en = "Dates in Altbach." }
areas = ["altbach"]

[[feed]]
slug = "partner"
group = "topic"
title = { de = "Partner", en = "Partner" }
description = { de = "Nur Quelle partner_cal.", en = "Only source partner_cal." }
sources = ["partner_cal"]
""",
    )
    catalog = load_feeds_file(feeds_path)
    assert [f.slug for f in catalog.feeds] == [
        "alles",
        "rathaus",
        "kreistag",
        "altbach",
        "partner",
    ]
    assert catalog.eval_order.index("kreistag") < catalog.eval_order.index("alles")

    assert match_occurrence_feeds(
        catalog, category="rathaus", village="altbach", source_id="muni"
    ) == ("alles", "rathaus", "altbach")

    # Kreistag is excluded from 'alles', even when held in Altbach.
    assert match_occurrence_feeds(
        catalog, category="kreistag", village="altbach", source_id="county"
    ) == ("kreistag", "altbach")

    # Unknown/null village never enters a village feed.
    assert match_occurrence_feeds(
        catalog, category="vereine", village=None, source_id="partner_cal"
    ) == ("alles", "partner")


@pytest.mark.parametrize(
    ("case_name", "toml_text", "expected_fragment"),
    [
        (
            "unknown_top_key",
            'extra = 1\n[[feed]]\nslug = "a"\ngroup = "all"\ntitle = { de = "A", en = "A" }\ndescription = { de = "A", en = "A" }\n',
            "extra",
        ),
        (
            "unknown_feed_key",
            '[[feed]]\nslug = "a"\ngroup = "all"\ntitle = { de = "A", en = "A" }\ndescription = { de = "A", en = "A" }\nbogus = 1\n',
            "bogus",
        ),
        (
            "duplicate_slug",
            '[[feed]]\nslug = "a"\ngroup = "all"\ntitle = { de = "A", en = "A" }\ndescription = { de = "A", en = "A" }\n'
            '[[feed]]\nslug = "a"\ngroup = "topic"\ntitle = { de = "B", en = "B" }\ndescription = { de = "B", en = "B" }\n',
            "duplicates",
        ),
        (
            "invalid_group",
            '[[feed]]\nslug = "a"\ngroup = "bogus"\ntitle = { de = "A", en = "A" }\ndescription = { de = "A", en = "A" }\n',
            "group",
        ),
        (
            "missing_en_title",
            '[[feed]]\nslug = "a"\ngroup = "all"\ntitle = { de = "A" }\ndescription = { de = "A", en = "A" }\n',
            "title.en",
        ),
        (
            "self_exclude",
            '[[feed]]\nslug = "a"\ngroup = "all"\ntitle = { de = "A", en = "A" }\ndescription = { de = "A", en = "A" }\nexclude_feeds = ["a"]\n',
            "cannot exclude itself",
        ),
        (
            "unknown_exclude",
            '[[feed]]\nslug = "a"\ngroup = "all"\ntitle = { de = "A", en = "A" }\ndescription = { de = "A", en = "A" }\nexclude_feeds = ["ghost"]\n',
            "undeclared feed 'ghost'",
        ),
        (
            "cycle_exclude",
            '[[feed]]\nslug = "a"\ngroup = "all"\ntitle = { de = "A", en = "A" }\ndescription = { de = "A", en = "A" }\nexclude_feeds = ["b"]\n'
            '[[feed]]\nslug = "b"\ngroup = "all"\ntitle = { de = "B", en = "B" }\ndescription = { de = "B", en = "B" }\nexclude_feeds = ["a"]\n',
            "cycle",
        ),
    ],
)
def test_invalid_feeds_toml_rejected_naming_file_and_field(
    tmp_path: Path,
    case_name: str,
    toml_text: str,
    expected_fragment: str,
) -> None:
    """Every malformed feeds.toml raises InstanceConfigError naming the file and fault."""
    path = _write_minimal_feeds(tmp_path / f"{case_name}.toml", toml_text)
    with pytest.raises(InstanceConfigError) as exc_info:
        load_feeds_file(path)
    msg = str(exc_info.value)
    assert str(path) in msg
    assert expected_fragment in msg


def test_cross_validation_rejects_unknown_area_category_or_source(tmp_path: Path) -> None:
    """Cross-validation rejects undeclared areas, categories and source references."""
    inst_dir = tmp_path / "neubach"
    (inst_dir / "calendar" / "sources").mkdir(parents=True)
    (inst_dir / "instance.toml").write_text(
        '[area]\nars = "990550028028"\nname = "Neubach"\nlevel = "municipality"\n\n'
        '[[area.localities]]\nslug = "altbach"\nname = "Altbach"\n\n'
        '[portals.termine]\nsite = "https://kalender.neubach.example"\n',
        encoding="utf-8",
    )
    (inst_dir / "calendar" / "categories.toml").write_text(
        '[[category]]\nslug = "vereine"\nname = { de = "Vereine", en = "Clubs" }\n',
        encoding="utf-8",
    )
    (inst_dir / "calendar" / "feeds.toml").write_text(
        '[[feed]]\nslug = "ghost-village"\ngroup = "village"\n'
        'title = { de = "Geisterdorf", en = "Ghost village" }\n'
        'description = { de = "Test.", en = "Test." }\n'
        'areas = ["nicht-da"]\n',
        encoding="utf-8",
    )
    inst = load_instance(inst_dir)
    cats = load_optional_categories(inst_dir)
    feeds = load_feeds(inst_dir)
    with pytest.raises(InstanceConfigError, match="undeclared locality 'nicht-da'"):
        validate_feeds_against_instance(feeds, instance=inst, categories=cats)

    site, domain = load_termine_portal_site(inst_dir)
    assert site == "https://kalender.neubach.example"
    assert domain == "kalender.neubach.example"


def test_malente_feeds_toml_is_valid_and_covers_all_planned_calendars() -> None:
    """instances/malente/calendar/feeds.toml validates against instance, categories and sources."""
    malente_dir = REPO_ROOT / "instances" / "malente"
    instance = load_instance(malente_dir)
    categories = load_optional_categories(malente_dir)
    sources = load_all_calendar_sources(malente_dir)
    feeds = load_feeds(malente_dir)

    validate_feeds_against_instance(
        feeds,
        instance=instance,
        categories=categories,
        sources=sources,
    )

    slugs = [f.slug for f in feeds.feeds]
    # All seven calendars of docs/ideas/calendar.md plus every declared locality.
    for required in (
        "alles",
        "rathaus",
        "kreistag",
        "veranstaltungen",
        "kirche",
        "vereine",
        "parteien",
    ):
        assert required in slugs
    for locality in instance.localities:
        assert locality.slug in slugs
        feed = feeds.by_slug()[locality.slug]
        assert feed.group == "village"
        assert feed.areas == (locality.slug,)

    alles = feeds.by_slug()["alles"]
    assert alles.group == "all"
    assert alles.exclude_feeds == ("kreistag",)
