"""Integration tests over Neubach feed fixtures and Malente's real source declarations."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg
import pytest

from event_feeds import read_bytes, reading_to_json
from malenter.instance import load_instance
from malenter.register import load_instance_datasets
from termine import cli
from termine.catalog import (
    build_place_lookup,
    load_optional_categories,
    load_optional_places,
    resolve_place_text,
    validate_source_categories,
)
from termine.load import load_readings_folder
from termine.match import match_instance
from termine.sources import find_unexpected_public_originals, load_all_calendar_sources
from termine.status import get_sources_status
from termine.tags import evaluate_event_tags, load_optional_tags, validate_tags_against_categories

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[4]
MALENTE_INSTANCE = REPO_ROOT / "instances" / "malente"
EVENT_FEEDS_FIXTURES = REPO_ROOT / "packages" / "event_feeds" / "tests" / "integration" / "fixtures"

EXPECTED_MALENTE_SOURCES: frozenset[str] = frozenset(
    {
        "gemeinde_rat",
        "kreis_oh_rat",
        "tourismus_hs",
        "kirche",
        "cdu_malente",
        "landfrauen",
        "blutspende",
        "dorfverein_timmdorf",
        "motor_club_malente",
        "gemeinde_veranstaltungen",
    }
)
RELEASED_SOURCES: set[str] = {
    "cdu_malente",
    "dorfverein_timmdorf",
    "gemeinde_rat",
    "kirche",
    "kreis_oh_rat",
    "landfrauen",
    "motor_club_malente",
    "tourismus_hs",
}
EXPECTED_PUBLIC_ORIGINAL_SOURCES: frozenset[str] = frozenset({"gemeinde_rat", "kreis_oh_rat"})
EXPECTED_TEXT_SOURCES: frozenset[str] = frozenset(
    {
        "kirche",
        "dorfverein_timmdorf",
        "landfrauen",
        "motor_club_malente",
        "cdu_malente",
        "tourismus_hs",
    }
)
COUNCIL_REFUSAL_TEXT = "Zu viele Zugriffe aus Ihrem Netzwerk"


class TestMalenteCalendarDeclarations:
    """Requirements 2 & 12: Malente dataset entry and all 10 calendar source declarations."""

    def test_malente_instance_registers_termine_dataset(self) -> None:
        datasets = {ds.id: ds for ds in load_instance_datasets(MALENTE_INSTANCE)}
        assert "termine" in datasets
        assert datasets["termine"].licence == "CC-BY-4.0"
        assert datasets["termine"].cadence == "daily"

    def test_all_ten_subscribable_sources_validate_and_match_research_quirks(self) -> None:
        sources = load_all_calendar_sources(MALENTE_INSTANCE)
        assert set(sources) == EXPECTED_MALENTE_SOURCES

        # Strictly the two council sources allow public archiving of originals (Req 12).
        unexpected = find_unexpected_public_originals(
            sources, allowed_ids=EXPECTED_PUBLIC_ORIGINAL_SOURCES
        )
        assert unexpected == (), (
            f"Only the two council sources may set original.public = true; unexpected {unexpected}"
        )
        public_originals = {src.id for src in sources.values() if src.original.public}
        assert public_originals == EXPECTED_PUBLIC_ORIGINAL_SOURCES

        # Both council sources carry the rate-limit refusal text and default-end quirk.
        for council_id in ("gemeinde_rat", "kreis_oh_rat"):
            src = sources[council_id]
            assert src.format == "ical"
            assert src.quirks.ignore_end is True
            assert src.quirks.midnight_is_untimed is True
            assert COUNCIL_REFUSAL_TEXT in src.quirks.refusal_texts
            assert "ENTFÄLLT - " in src.quirks.cancelled_prefixes

            # An HTTP 200 HTML page containing the refusal text is classified as refused.
            page = f"<html><body>{COUNCIL_REFUSAL_TEXT}</body></html>".encode()
            reading = read_bytes(
                page,
                fetch={
                    "fetched_at": datetime(2026, 12, 25, 12, 0, tzinfo=UTC),
                    "address": src.address,
                    "sha256": hashlib.sha256(page).hexdigest(),
                    "state": "ok",
                },
                fmt=src.format,
                options=src.to_read_options(),
            )
            assert reading.state == "refused"

        assert "Testgremium" in sources["kreis_oh_rat"].quirks.skip_titles
        assert sources["tourismus_hs"].format == "destination_one"
        assert sources["tourismus_hs"].licence is None
        assert sources["cdu_malente"].quirks.utc_is_local is False
        assert sources["landfrauen"].quirks.utc_is_local is True
        if sources["blutspende"].rss_title_pattern is None:
            assert sources["blutspende"].lane != "direct"
        assert sources["gemeinde_veranstaltungen"].format != "rss"
        assert "Strecke gesperrt" in sources["motor_club_malente"].quirks.skip_titles

        # Who has released a source is a person's decision: a new `[release]` shows here too.
        released = {sid for sid, src in sources.items() if src.release is not None}
        assert released == RELEASED_SOURCES

        text_sources = {sid for sid, src in sources.items() if src.texts}
        assert text_sources == EXPECTED_TEXT_SOURCES
        for council_id in ("gemeinde_rat", "kreis_oh_rat"):
            assert sources[council_id].texts is False

        for sid, src in sources.items():
            if sid in EXPECTED_PUBLIC_ORIGINAL_SOURCES:
                assert src.original.checked_by_hand_on is not None

    def test_each_direct_malente_source_options_work_with_event_feeds_sample(self) -> None:
        """Every direct Malente declaration builds valid event_feeds options for its format."""
        sources = load_all_calendar_sources(MALENTE_INSTANCE)
        sample_by_format: dict[str, bytes] = {
            "ical": (EVENT_FEEDS_FIXTURES / "council.ics").read_bytes(),
            "destination_one": (EVENT_FEEDS_FIXTURES / "tourism.json").read_bytes(),
            "rss": (EVENT_FEEDS_FIXTURES / "association.rss").read_bytes(),
        }
        fetched_at = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)

        direct_sources = [src for src in sources.values() if src.lane == "direct"]
        assert direct_sources
        for src in direct_sources:
            assert src.format in sample_by_format, (
                f"Unexpected direct format {src.format!r} on {src.id}"
            )
            raw = sample_by_format[src.format]
            reading = read_bytes(
                raw,
                fetch={
                    "fetched_at": fetched_at,
                    "address": src.address,
                    "sha256": hashlib.sha256(raw).hexdigest(),
                    "state": "ok",
                },
                fmt=src.format,
                options=src.to_read_options(),
            )
            assert reading.state == "ok", (
                f"{src.id} ({src.format}) failed sample read: {reading.state}"
            )

    def test_malente_places_and_categories_catalogs_validate_strictly(self) -> None:
        """Items 13 & 14: Malente's places.toml and categories.toml validate and match sources."""
        sources = load_all_calendar_sources(MALENTE_INSTANCE)
        places = load_optional_places(MALENTE_INSTANCE)
        categories = load_optional_categories(MALENTE_INSTANCE)
        assert places is not None
        assert categories is not None

        validate_source_categories(sources, categories)
        assert categories.slugs == {
            "rathaus",
            "kreistag",
            "veranstaltungen",
            "kirche",
            "vereine",
            "parteien",
        }

        by_slug = places.by_slug()
        assert len(by_slug) == 25
        # Bosau is outside (documented in calendar-2026-12.md), as are the two towns on the
        # coast whose own postcodes the parish prints; Timmdorf addresses carry area.
        for slug in ("st-petri-bosau", "nicolaiblick", "gemeindehaus-scharbeutz"):
            assert by_slug[slug].outside is True
        for slug in (
            "feuerwehrhaus-timmdorf",
            "landgasthof-kasch",
            "badestelle-bolzplatz-timmdorf",
            "traenke-timmdorf",
        ):
            assert by_slug[slug].area == "timmdorf"

        # Plain spelling joins resolve to the same place; towns alone stay out.
        lookup = build_place_lookup(places.places)
        ti_a = resolve_place_text("Tourist Info Malente", lookup)
        ti_b = resolve_place_text("Tourist Information Malente", lookup)
        assert ti_a is not None and ti_a == ti_b
        mm_kirche = resolve_place_text("Maria-Magdalenen-Kirche, Bahnhofstraße 64, Malente", lookup)
        mm_tour = resolve_place_text(
            "Maria-Magdalenen-Kirche, Bahnhofstr. 64, 23714 Malente", lookup
        )
        assert mm_kirche is not None and mm_kirche == mm_tour

        for town_alone in (
            "Eutin",
            "Plön",
            "Malente",
            "Hutzfeld",
            "Tröndel",
            "Kasseedorf",
            "Grebin",
            "Lütjenburg",
        ):
            assert resolve_place_text(town_alone, lookup) is None

    def test_malente_tags_catalog_order_and_traps(self) -> None:
        """Malente's tags.toml validates strictly, preserves tag order and passes all trap titles."""
        categories = load_optional_categories(MALENTE_INSTANCE)
        tags = load_optional_tags(MALENTE_INSTANCE)
        assert categories is not None
        assert tags is not None
        validate_tags_against_categories(tags, categories)

        assert [tag.slug for tag in tags.tags] == [
            "musik",
            "kultur",
            "kino",
            "fuehrungen-natur",
            "kinder",
            "sport-gesundheit",
            "essen-maerkte",
            "feste",
            "gottesdienste",
            "politik",
        ]
        assert [tag.name_de for tag in tags.tags] == [
            "Musik",
            "Kultur und Bühne",
            "Kino",
            "Führungen und Natur",
            "Kinder und Familie",
            "Sport und Gesundheit",
            "Essen und Märkte",
            "Feste",
            "Gottesdienste",
            "Politik",
        ]
        assert all(tag.name_en for tag in tags.tags)

        # Invented trap titles from Requirement 3.
        assert (
            evaluate_event_tags(
                tags,
                title="Kinosaal-Reinigung",
                category="veranstaltungen",
                source_categories=("Kino",),
            )
            == ()
        )
        assert evaluate_event_tags(tags, title="Kirchenkino", category="kirche") == ("kino",)
        assert (
            evaluate_event_tags(tags, title="Festlegung der Gebühren", category="veranstaltungen")
            == ()
        )
        assert (
            evaluate_event_tags(tags, title="Befestigung am Ufer", category="veranstaltungen") == ()
        )
        assert evaluate_event_tags(tags, title="Sportausschuss", category="rathaus") == ("politik",)
        assert evaluate_event_tags(
            tags,
            title="Sportausschuss",
            category="veranstaltungen",
            source_categories=("Sport & Wettbewerbe",),
        ) == ("politik",)
        assert evaluate_event_tags(
            tags,
            title="Jugendausschuss",
            category="veranstaltungen",
            source_categories=("Kinderveranstaltungen",),
        ) == ("politik",)
        assert evaluate_event_tags(
            tags,
            title="Musikausschuss",
            category="veranstaltungen",
            source_categories=("Live Musik",),
        ) == ("politik",)

        # Generic non-content labels must give no tag on a neutral title.
        for empty_label in ("Vereine & Verbände", "Aktionstag", "ostseecard", "Kurse & Workshops"):
            assert (
                evaluate_event_tags(
                    tags,
                    title="Treffen im Gemeindehaus",
                    category="veranstaltungen",
                    source_categories=(empty_label,),
                )
                == ()
            )

        # Review 1 M1: German -führung compounds that are not guided tours, plus
        # Transport / Chorizo / trade-fair Messe / Kino im Kinosaal traps.
        assert evaluate_event_tags(
            tags,
            title="Filmvorführung im Dorfhaus",
            category="vereine",
        ) == ("kino",)
        assert evaluate_event_tags(
            tags,
            title="Theateraufführung der Laienspielgruppe",
            category="vereine",
        ) == ("kultur",)
        for non_tour_title in (
            "Einführung in die Buchhaltung",
            "Vorführung der Rettungshunde",
            "Rückführung der Leihbücher",
            "Transport von Spenden",
            "Chorizo grillen",
            "Messe Bauen und Wohnen",
            "Vorgelesen im Dorfhaus",
            "Schornsteinfeger zu Gast",
            "Apfelschorle selbst gemacht",
            "Choreografie für Einsteiger",
            "Wahl der Wehrführung",
            "Haushaltsführung für Vereine",
            "Zuwanderung im Kreis",
        ):
            assert evaluate_event_tags(tags, title=non_tour_title, category="vereine") == (), (
                f"Unexpected tag for {non_tour_title!r}"
            )
        assert evaluate_event_tags(
            tags,
            title="Nachtführung durch den Kurpark",
            category="vereine",
        ) == ("fuehrungen-natur",)
        assert evaluate_event_tags(
            tags,
            title="Heilige Messe am Sonntag",
            category="kirche",
        ) == ("gottesdienste",)
        assert evaluate_event_tags(
            tags,
            title="Kino im Kinosaal",
            category="veranstaltungen",
            source_categories=("Kino",),
        ) == ("kino",)

        # A source's own label holds whatever the compound looks like; without a label
        # the known compounds are enough.
        for title, label, tag in (
            ("Rathausführung", "Themenführungen", "fuehrungen-natur"),
            ("Hausführung im alten Gutshaus", "historische Führungen", "fuehrungen-natur"),
            ("Gewächshausführung", "naturkundliche Führungen", "fuehrungen-natur"),
            ("Weinführung durch den Keller", "Themenführungen", "fuehrungen-natur"),
            ("Einführung in die Pilzkunde", "naturkundliche Führungen", "fuehrungen-natur"),
            ("Abend der Bürgervereinigung", "Kino", "kino"),
            ("Hofführung", None, "fuehrungen-natur"),
            ("Führungen durch das Moor", None, "fuehrungen-natur"),
            ("Laternenwanderung am See", None, "fuehrungen-natur"),
            ("Gospelchor singt", None, "musik"),
            ("Offene Chorprobe", None, "musik"),
            ("Orgel und Trompete", None, "musik"),
        ):
            assert tag in evaluate_event_tags(
                tags,
                title=title,
                category="veranstaltungen",
                source_categories=(label,) if label else (),
            ), title

    def test_f10_generic_malente_place_names_require_full_spelling(self) -> None:
        """F10: bare generic names stay unmatched; disambiguated names and full addresses resolve."""
        places = load_optional_places(MALENTE_INSTANCE)
        assert places is not None
        lookup = build_place_lookup(places.places)

        for generic in ("Gemeindehaus", "Tränke", "Badestelle / Bolzplatz"):
            assert resolve_place_text(generic, lookup) is None, (
                f"Bare generic name {generic!r} must not match a venue"
            )

        expected = {
            "Gemeindehaus Scharbeutz": "gemeindehaus-scharbeutz",
            "Gemeindehaus, Strandallee 111, Scharbeutz, 23683": "gemeindehaus-scharbeutz",
            "Tränke Timmdorf": "traenke-timmdorf",
            "Tränke, Dorfstraße 3, Timmdorf-Malente": "traenke-timmdorf",
            "Badestelle / Bolzplatz Timmdorf": "badestelle-bolzplatz-timmdorf",
            "Badestelle / Bolzplatz, Am Behlersee, Timmdorf": "badestelle-bolzplatz-timmdorf",
        }
        for spelling, slug in expected.items():
            resolved = resolve_place_text(spelling, lookup)
            assert resolved is not None and resolved.slug == slug, (spelling, resolved)

    def test_f7_malente_locality_names_match_elections_places(self) -> None:
        """F7: every [[area.localities]] entry in instance.toml matches elections/places.toml."""
        import tomllib

        inst = load_instance(MALENTE_INSTANCE)
        elections_raw = tomllib.loads(
            (MALENTE_INSTANCE / "elections" / "places.toml").read_text(encoding="utf-8")
        )
        elections_by_slug = {
            str(entry["slug"]): str(entry["name"]) for entry in elections_raw.get("place", [])
        }
        assert inst.localities
        for loc in inst.localities:
            assert loc.slug in elections_by_slug, f"Unknown locality slug {loc.slug!r}"
            assert loc.name == elections_by_slug[loc.slug], (
                f"Locality {loc.slug!r}: instance.toml has {loc.name!r}, "
                f"elections/places.toml has {elections_by_slug[loc.slug]!r}"
            )

    @pytest.mark.parametrize("command", ["match", "load"])
    def test_malente_match_and_default_load_succeed_on_fresh_database(
        self,
        command: str,
        tmp_path: Path,
        make_termine_db: Any,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """F1: real Malente files match and load cleanly on a database seeded only by repo code."""
        db = make_termine_db()
        inst = load_instance(MALENTE_INSTANCE)
        sources = load_all_calendar_sources(MALENTE_INSTANCE)
        t0 = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)

        # Direct dry-run and live match_instance must succeed without pre-seeded villages.
        dry_rep = match_instance(db, instance=inst, sources=sources, as_of=t0, dry_run=True)
        assert dry_rep.places_loaded == 25
        assert db.execute("SELECT count(*) FROM termine.place").fetchone() == (0,)

        class _Ctx:
            def __enter__(self) -> Any:
                return db

            def __exit__(self, *_: object) -> None:
                return None

        monkeypatch.setattr(cli.config, "database_url", lambda: "postgresql://u:p@127.0.0.1/t")
        monkeypatch.setattr(psycopg, "connect", lambda *_a, **_k: _Ctx())

        argv = [command, "--instance", str(MALENTE_INSTANCE)]
        if command == "load":
            argv += ["--readings", str(tmp_path)]
        rc = cli.main(argv)
        err = capsys.readouterr().err
        assert rc == 0, err
        assert db.execute("SELECT count(*) FROM termine.place").fetchone() == (25,)


class TestNeubachEndToEndFolderLoad:
    """End-to-end integration of event_feeds JSON readings into termine via folder load."""

    def test_neubach_multi_format_readings_load_idempotently_with_zero_leaks(
        self,
        tmp_path: Path,
        make_termine_db: Any,
        termine_helpers: Any,
    ) -> None:
        inst = tmp_path / "neubach"
        (inst / "calendar" / "sources").mkdir(parents=True)
        (inst / "instance.toml").write_text(
            '[area]\nars = "990550028028"\nname = "Neubach"\nlevel = "municipality"\n',
            encoding="utf-8",
        )

        sources = {
            "council": termine_helpers.make_source(
                "council", fmt="ical", default_category="rathaus"
            ),
            "tourism": termine_helpers.make_source(
                "tourism", fmt="destination_one", default_category="veranstaltungen"
            ),
            "parish": termine_helpers.make_source("parish", fmt="ical", default_category="kirche"),
            "village": termine_helpers.make_source(
                "village", fmt="ical", default_category="vereine"
            ),
        }

        fetched_at = datetime(2026, 12, 25, 12, 20, 17, tzinfo=UTC)
        readings_dir = tmp_path / "readings"
        readings_dir.mkdir()

        fixture_map = (
            (
                "council",
                "council.ics",
                "ical",
                {
                    "zone": "Europe/Berlin",
                    "quirks": {"ignore_end": True, "cancelled_prefixes": ["ENTFÄLLT - "]},
                },
            ),
            ("tourism", "tourism.json", "destination_one", {"zone": "Europe/Berlin"}),
            ("parish", "parish.ics", "ical", {"zone": "Europe/Berlin"}),
            ("village", "village.ics", "ical", {"zone": "Europe/Berlin"}),
        )
        for src_id, fname, fmt, opts in fixture_map:
            raw = (EVENT_FEEDS_FIXTURES / fname).read_bytes()
            reading = read_bytes(
                raw,
                fetch={
                    "fetched_at": fetched_at,
                    "address": f"https://neubach.example/{fname}",
                    "sha256": hashlib.sha256(raw).hexdigest(),
                    "state": "ok",
                },
                fmt=fmt,
                options=opts,
            )
            (readings_dir / f"{src_id}.json").write_text(reading_to_json(reading), encoding="utf-8")

        db = make_termine_db()
        first = load_readings_folder(db, readings_dir, sources=sources)
        assert len(first) == 4
        assert all(not r.held for r in first)

        # Parish zero-duration end and village >30d spanning end are reported and dropped.
        by_src = {r.source_id: r for r in first}
        assert any(f.code == "end_equals_start" for f in by_src["parish"].findings)
        assert any(f.code == "end_too_far" for f in by_src["village"].findings)

        # Council series with EXDATE + RECURRENCE-ID unfolded cleanly.
        council_meetings = db.execute(
            "SELECT council_meeting FROM termine.event WHERE council_meeting IS NOT NULL ORDER BY 1"
        ).fetchall()
        assert [r[0] for r in council_meetings] == ["401", "402", "403"]

        # Exact same folder loaded a second time changes nothing except termine.run.
        snap = db.snapshot_tables()
        second = load_readings_folder(db, readings_dir, sources=sources)
        assert all(r.events_created == 0 and r.events_updated == 0 for r in second)
        assert db.snapshot_tables() == snap

        # Rebuilding into a fresh database yields identical public_id for every event.
        db_rebuilt = make_termine_db()
        load_readings_folder(db_rebuilt, readings_dir, sources=sources)
        assert (
            db.execute("SELECT title, public_id FROM termine.event ORDER BY public_id").fetchall()
            == db_rebuilt.execute(
                "SELECT title, public_id FROM termine.event ORDER BY public_id"
            ).fetchall()
        )

        # No contact or description from any raw fixture leaked into any text column.
        for tbl, col, value in db.all_text_values():
            for forbidden in (
                "amt@neubach.example",
                "rat@neubach.example",
                "tourismus@neubach.example",
                "orga@neubach.example",
                "Werbebeschreibung",
            ):
                assert forbidden not in value, f"{forbidden!r} leaked into {tbl}.{col}"

        statuses = get_sources_status(db, sources, as_of=fetched_at)
        assert all(not st.stale and st.ahead > 0 for st in statuses)
