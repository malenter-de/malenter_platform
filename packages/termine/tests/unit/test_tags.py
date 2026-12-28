"""Unit tests for ``tags.toml`` validation, linear-time matching, corrections and match reports."""

from __future__ import annotations

import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from malenter.instance import InstanceConfigError, load_instance
from termine.catalog import load_categories_file
from termine.corrections import CorrectionError, clear_event_correction, correct_event
from termine.identity import compute_public_id
from termine.load import load_reading
from termine.match import format_match_report, match_instance
from termine.tags import (
    evaluate_event_tags,
    load_optional_tags,
    load_tags_file,
    normalize_tag_label,
    tokenize_tag_text,
    validate_tags_against_categories,
)

pytestmark = pytest.mark.unit

T0 = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)
T1 = T0 + timedelta(hours=3)


def _write_instance(
    tmp_path: Path,
    *,
    tags_toml: str | None = None,
    categories_toml: str | None = None,
) -> Path:
    inst = tmp_path / "neubach"
    (inst / "calendar" / "sources").mkdir(parents=True)
    (inst / "instance.toml").write_text(
        """
state = "SH"

[area]
ars = "990550028028"
name = "Neubach"
level = "municipality"
""",
        encoding="utf-8",
    )
    if categories_toml is not None:
        (inst / "calendar" / "categories.toml").write_text(categories_toml, encoding="utf-8")
    if tags_toml is not None:
        (inst / "calendar" / "tags.toml").write_text(tags_toml, encoding="utf-8")
    return inst


_SAMPLE_CATEGORIES = """
[[category]]
slug = "rathaus"
name = { de = "Rathaus und Politik", en = "Town hall and politics" }

[[category]]
slug = "veranstaltungen"
name = { de = "Veranstaltungen", en = "Events" }

[[category]]
slug = "vereine"
name = { de = "Vereine", en = "Clubs" }
"""

_SAMPLE_TAGS = """
[[tag]]
slug = "musik"
name = { de = "Musik", en = "Music" }
source_categories = ["Live Musik"]
title_words = ["singen", "open stage"]
title_parts = ["musik", "konzert"]
not_title = ["ausschuss"]

[[tag]]
slug = "kino"
name = { de = "Kino", en = "Cinema" }
source_categories = ["Kino"]
title_parts = ["kino"]
not_title = ["kinosaal", "reinigung", "ausschuss"]

[[tag]]
slug = "fuehrungen-natur"
name = { de = "Führungen und Natur", en = "Guided tours and nature" }
source_categories = ["Themenführungen"]
title_parts = ["fuehrung", "wanderung"]

[[tag]]
slug = "politik"
name = { de = "Politik", en = "Politics" }
categories = ["rathaus"]
title_parts = ["ausschuss"]
"""


def test_tags_toml_validation_refuses_bad_entries(tmp_path: Path) -> None:
    """Strict validation refuses unknown keys, short title_parts, bad slugs and undeclared categories."""
    bad_cases: list[tuple[str, str]] = [
        ("unknown_top = 1\n", "unknown_top"),
        ('[[tag]]\nslug = "musik"\nname = { de = "Musik", en = "Music" }\nextra = 1\n', "extra"),
        ('[[tag]]\nslug = "Musik"\nname = { de = "Musik", en = "Music" }\n', "slug"),
        (
            '[[tag]]\nslug = "musik"\nname = { de = "Musik", en = "Music" }\n'
            '[[tag]]\nslug = "musik"\nname = { de = "Musik 2", en = "Music 2" }\n',
            "duplicates",
        ),
        ('[[tag]]\nslug = "musik"\nname = { de = "Musik" }\n', "name.en"),
        (
            '[[tag]]\nslug = "musik"\nname = { de = "Musik", en = "Music" }\ntitle_parts = ["abc"]\n',
            "at least 4 letters",
        ),
        # Three German letters with umlaut ("füh" -> "fueh" has 4 ASCII chars, still only 3 letters!).
        (
            '[[tag]]\nslug = "natur"\nname = { de = "Natur", en = "Nature" }\ntitle_parts = ["füh"]\n',
            "at least 4 letters",
        ),
        (
            '[[tag]]\nslug = "musik"\nname = { de = "Musik", en = "Music" }\ntitle_parts = ["live musik"]\n',
            "without whitespace",
        ),
        (
            '[[tag]]\nslug = "musik"\nname = { de = "Musik", en = "Music" }\ntitle_parts = ["ab-cd"]\n',
            "single word piece",
        ),
        (
            '[[tag]]\nslug = "musik"\nname = { de = "Musik", en = "Music" }\ntitle_parts = ["1234"]\n',
            "at least 4 letters",
        ),
        (
            '[[tag]]\nslug = "musik"\nname = { de = "Musik", en = "Music" }\ntitle_words = ["   "]\n',
            "non-empty string",
        ),
        (
            '[[tag]]\nslug = "musik"\nname = { de = "Musik", en = "Music" }\nnot_title = ["---"]\n',
            "no word tokens",
        ),
        (
            '[[tag]]\nslug = "musik"\nname = { de = "Musik", en = "Music" }\ncategories = ["Bad Cat"]\n',
            "lowercase slug",
        ),
    ]
    for idx, (content, expected_substr) in enumerate(bad_cases):
        p = tmp_path / f"bad_{idx}.toml"
        p.write_text(content, encoding="utf-8")
        with pytest.raises(InstanceConfigError) as exc_info:
            load_tags_file(p)
        msg = str(exc_info.value)
        assert str(p) in msg
        assert expected_substr in msg

    # Undeclared category against categories.toml is refused naming both file and entry.
    cat_path = tmp_path / "categories.toml"
    cat_path.write_text(_SAMPLE_CATEGORIES, encoding="utf-8")
    tags_path = tmp_path / "tags_undef_cat.toml"
    tags_path.write_text(
        '[[tag]]\nslug = "politik"\nname = { de = "Politik", en = "Politics" }\ncategories = ["unbekannt"]\n',
        encoding="utf-8",
    )
    cats = load_categories_file(cat_path)
    tags = load_tags_file(tags_path)
    with pytest.raises(InstanceConfigError, match="undeclared category 'unbekannt'"):
        validate_tags_against_categories(tags, cats)


def test_optional_tags_absent_returns_none(tmp_path: Path) -> None:
    """Without tags.toml, load_optional_tags returns None and evaluation yields no tags."""
    inst = _write_instance(tmp_path)
    assert load_optional_tags(inst) is None
    assert evaluate_event_tags(None, title="Adventskonzert", category="veranstaltungen") == ()


def test_rule_evaluation_umlauts_quotes_case_and_not_title(tmp_path: Path) -> None:
    """Rules ignore case, umlauts, combining marks and typographic quotes; not_title wins."""
    p = tmp_path / "tags.toml"
    p.write_text(_SAMPLE_TAGS, encoding="utf-8")
    catalog = load_tags_file(p)

    # Whole word, multi-word phrase, compound title_parts, umlaut & quote folding.
    assert evaluate_event_tags(
        catalog, title="Adventskonzert im Park", category="veranstaltungen"
    ) == ("musik",)
    assert evaluate_event_tags(
        catalog, title="„Open Stage“ am Hafen", category="veranstaltungen"
    ) == ("musik",)
    assert evaluate_event_tags(
        catalog, title="Nachtfuehrung am See", category="veranstaltungen"
    ) == ("fuehrungen-natur",)
    assert evaluate_event_tags(
        catalog, title="Nachtf\u0075\u0308hrung am See", category="veranstaltungen"
    ) == ("fuehrungen-natur",)
    assert evaluate_event_tags(
        catalog,
        title="Spaziergang",
        category="veranstaltungen",
        source_categories=("Themenfuehrungen",),
    ) == ("fuehrungen-natur",)
    # Multi-word phrase requires words in a row.
    assert (
        evaluate_event_tags(catalog, title="Open Air und Stage Show", category="veranstaltungen")
        == ()
    )
    # not_title suppresses even when a positive rule hits.
    assert (
        evaluate_event_tags(
            catalog,
            title="Kinosaal-Reinigung",
            category="veranstaltungen",
            source_categories=("Kino",),
        )
        == ()
    )
    assert evaluate_event_tags(catalog, title="Kirchenkino", category="veranstaltungen") == (
        "kino",
    )
    assert evaluate_event_tags(catalog, title="Musikausschuss", category="rathaus") == ("politik",)
    # Normalization parity check.
    assert normalize_tag_label("„Themenführungen“") == normalize_tag_label('"Themenfuehrungen"')
    assert tokenize_tag_text("Kult-Kino — „Spezial“") == ("kult", "kino", "spezial")


def test_hostile_long_title_runs_in_linear_time(tmp_path: Path) -> None:
    """A 500,000-character hostile title evaluates well under two seconds."""
    p = tmp_path / "tags.toml"
    p.write_text(_SAMPLE_TAGS, encoding="utf-8")
    catalog = load_tags_file(p)

    hostile_title = ("a" * 200 + "–" + "„open“ " + "musik-" * 20) * 1500 + " ausschuss"
    assert len(hostile_title) > 450_000

    start = time.monotonic()
    tags = evaluate_event_tags(
        catalog,
        title=hostile_title,
        category="veranstaltungen",
        source_categories=("Live Musik",),
    )
    elapsed = time.monotonic() - start

    assert tags == ("politik",)
    assert elapsed < 2.0, f"Hostile title took {elapsed:.3f}s (limit 2.0s)"


def test_match_joined_tags_corrections_updated_at_and_report(
    make_termine_db: Any,
    termine_helpers: Any,
    tmp_path: Path,
) -> None:
    """Match computes tags, unions joined sources, respects corrections, preserves updated_at and reports counts."""
    inst = _write_instance(tmp_path, categories_toml=_SAMPLE_CATEGORIES, tags_toml=_SAMPLE_TAGS)
    cfg = load_instance(inst)
    db = make_termine_db()

    src_club = termine_helpers.make_source("club", rank=1, default_category="vereine")
    src_tour = termine_helpers.make_source("tourism", rank=3, default_category="veranstaltungen")
    src_unrel = replace(
        termine_helpers.make_source("draft_src", rank=4, default_category="veranstaltungen"),
        release=None,
    )
    sources = {"club": src_club, "tourism": src_tour, "draft_src": src_unrel}

    dt1 = termine_helpers.berlin_dt(2027, 3, 10, 19, 0)
    dt2 = termine_helpers.berlin_dt(2027, 3, 12, 18, 0)
    load_reading(
        db,
        termine_helpers.make_reading(
            [
                termine_helpers.make_record(
                    "c-1", "Abend am See", dt1, location_text="Dorfhaus Neubach"
                ),
                termine_helpers.make_record(
                    "c-2", "Mitgliederversammlung", dt2, location_text="Dorfhaus Neubach"
                ),
            ],
            fetched_at=T0,
            address=src_club.address,
        ),
        source=src_club,
    )
    load_reading(
        db,
        termine_helpers.make_reading(
            [
                termine_helpers.make_record(
                    "t-1",
                    "Abend am See",
                    dt1,
                    location_text="Dorfhaus Neubach",
                    categories_text=("Live Musik", "Themenführungen"),
                ),
            ],
            fetched_at=T0,
            address=src_tour.address,
        ),
        source=src_tour,
    )

    pub_c1 = compute_public_id("club", "c-1")
    pub_c2 = compute_public_id("club", "c-2")

    # Dry run changes nothing and produces the exact same tag counts.
    snap_before = db.snapshot_tables()
    dry_rep = match_instance(
        db, instance=cfg, sources=sources, as_of=T0, updated_at=T1, dry_run=True
    )
    assert db.snapshot_tables() == snap_before
    assert dry_rep.shown_events == 2
    assert dry_rep.joined_events == 1
    assert dry_rep.events_with_tags == 1
    assert dry_rep.events_without_tags == 1
    assert dry_rep.tag_hits == (
        ("musik", 1),
        ("kino", 0),
        ("fuehrungen-natur", 1),
        ("politik", 0),
    )

    # Live match writes joined tags in tags.toml order.
    rep = match_instance(db, instance=cfg, sources=sources, as_of=T0, updated_at=T1)
    assert rep.events_with_tags == 1
    assert rep.events_without_tags == 1
    assert rep.tag_hits == dry_rep.tag_hits

    row_c1 = db.execute(
        "SELECT tags, updated_at FROM termine.event WHERE public_id = %s", (pub_c1,)
    ).fetchone()
    assert row_c1 is not None
    assert tuple(row_c1[0]) == ("musik", "fuehrungen-natur")
    # c-2 had no place/category/join change and no tag change; updated_at stays T0.
    row_c2 = db.execute(
        "SELECT tags, updated_at FROM termine.event WHERE public_id = %s", (pub_c2,)
    ).fetchone()
    assert row_c2 is not None
    assert tuple(row_c2[0]) == ()
    assert row_c2[1] == T0

    # Report holds counts and hits per tag, never event titles.
    rep_text = format_match_report(rep)
    assert (
        "tags: with_tags=1 without_tags=1 hits=musik=1, kino=0, fuehrungen-natur=1, politik=0"
        in rep_text
    )
    assert "Abend am See" not in rep_text
    assert "Mitgliederversammlung" not in rep_text

    # Changing tags.toml alone updates tags in match WITHOUT changing updated_at.
    t2 = T1 + timedelta(hours=2)
    (inst / "calendar" / "tags.toml").write_text(
        _SAMPLE_TAGS
        + '\n[[tag]]\nslug = "treffen"\nname = { de = "Treffen", en = "Meetings" }\ntitle_words = ["mitgliederversammlung"]\n',
        encoding="utf-8",
    )
    rep_tags_only = match_instance(db, instance=cfg, sources=sources, as_of=t2, updated_at=t2)
    assert rep_tags_only.tags_changed == 1
    assert rep_tags_only.events_updated == 0
    row_c2_after = db.execute(
        "SELECT tags, updated_at FROM termine.event WHERE public_id = %s", (pub_c2,)
    ).fetchone()
    assert row_c2_after is not None
    assert tuple(row_c2_after[0]) == ("treffen",)
    assert row_c2_after[1] == T0

    # Editorial correction on tags wins over rules AND joins, and keeps updated_at unchanged!
    t3 = t2 + timedelta(hours=1)
    updated_c1_before = db.execute(
        "SELECT updated_at FROM termine.event WHERE public_id = %s", (pub_c1,)
    ).fetchone()[0]
    corr = correct_event(db, pub_c1, tags=["kino"], corrected_at=t3)
    assert corr.tags == ("kino",)
    assert "tags" in corr.corrected
    assert corr.updated_at == updated_c1_before

    # Re-running match keeps the person's corrected tags instead of restoring joined tags.
    rep_after_corr = match_instance(db, instance=cfg, sources=sources, as_of=t3, updated_at=t3)
    assert rep_after_corr.tags_changed == 0
    row_c1_corr = db.execute(
        "SELECT tags, updated_at FROM termine.event WHERE public_id = %s", (pub_c1,)
    ).fetchone()
    assert tuple(row_c1_corr[0]) == ("kino",)
    assert row_c1_corr[1] == updated_c1_before

    # Clearing tags to empty [] via correction is valid and also wins over rules.
    corr_empty = correct_event(db, pub_c2, tags=[], corrected_at=t3)
    assert corr_empty.tags == ()
    assert corr_empty.updated_at == T0
    match_instance(db, instance=cfg, sources=sources, as_of=t3, updated_at=t3)
    assert (
        tuple(
            db.execute("SELECT tags FROM termine.event WHERE public_id = %s", (pub_c2,)).fetchone()[
                0
            ]
        )
        == ()
    )

    # Clearing the correction restores rule-based tags without bumping updated_at.
    clear_event_correction(db, pub_c2, ["tags"], updated_at=t3)
    match_instance(db, instance=cfg, sources=sources, as_of=t3, updated_at=t3)
    row_c2_restored = db.execute(
        "SELECT tags, updated_at FROM termine.event WHERE public_id = %s", (pub_c2,)
    ).fetchone()
    assert tuple(row_c2_restored[0]) == ("treffen",)
    assert row_c2_restored[1] == T0

    # Invalid tags correction (bare string or bad slug) raises CorrectionError.
    with pytest.raises(CorrectionError):
        correct_event(db, pub_c1, tags="musik")
    with pytest.raises(CorrectionError):
        correct_event(db, pub_c1, tags=["Bad Slug"])
