"""Shared fixtures and in-memory release store for ``termine.round`` unit tests."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from malenter import sandbox
from malenter.freeze import ReleaseRow
from termine._release_fields import is_regular_event, resolve_event_tags, split_shown_and_joined
from termine._round_helpers import load_event_tag_rows, load_occurrence_date_rows
from termine.answers import (
    PublishedDateRow,
    PublishedFeedRow,
    PublishedSourceRow,
    PublishedTagRow,
    PublishedTermineRelease,
)
from termine.feeds import load_feeds, load_termine_portal_site, match_occurrence_feeds
from termine.licences import format_bilingual_terms
from termine.release import TermineReleaseResult
from termine.sources import load_all_calendar_sources
from termine.status import get_sources_status
from termine.tags import load_optional_tags

SECRET_TITLE = "Geheimer Vereinsabend 2027"
SECRET_PERSON = "Dr. Erika Mustermann"
SECRET_STREET = "Bahnhofstraße 99"
SECRET_EMAIL = "kontakt@neubach.example"
SECRET_PW = "super-secret-round-pw-777"


def enable_worker_without_bwrap_if_needed(monkeypatch: pytest.MonkeyPatch) -> None:
    ok_bwrap, _ = sandbox.bwrap_available()
    if not ok_bwrap:
        monkeypatch.setattr(sandbox, "_find_bwrap", lambda: "fake-bwrap")
        monkeypatch.setattr(
            sandbox,
            "build_bwrap_command",
            lambda input_path, inner_command, **_kw: (list(inner_command), str(input_path)),
        )


def write_round_instance(tmp_path: Path, *, parish_url: str, portal_site: str) -> Path:
    inst = tmp_path / "neubach"
    src_dir = inst / "calendar" / "sources"
    src_dir.mkdir(parents=True)
    (inst / "instance.toml").write_text(
        f"""
state = "SH"

[area]
ars = "990550028028"
name = "Neubach"
level = "municipality"

[[area.localities]]
slug = "altbach"
name = "Altbach"

[portals.termine]
site = "{portal_site}"

[datasets.termine]
title = "Termine Neubach"
description = "Öffentliche Termine in Neubach."
licence = "CC-BY-4.0"
cadence = "daily"
""",
        encoding="utf-8",
    )
    (inst / "calendar" / "fetch.toml").write_text(
        'user_agent = "Mozilla/5.0 (compatible; source-watcher/1.0)"\ndelay_seconds = 0.0\n',
        encoding="utf-8",
    )
    (inst / "calendar" / "feeds.toml").write_text(
        """
[[feed]]
slug = "alles"
group = "all"
title = { de = "Alles in Neubach", en = "All in Neubach" }
description = { de = "Alle Termine.", en = "All dates." }

[[feed]]
slug = "rathaus"
group = "topic"
title = { de = "Rathaus", en = "Town hall" }
description = { de = "Rathaus.", en = "Town hall." }
categories = ["rathaus"]

[[feed]]
slug = "kirche"
group = "topic"
title = { de = "Kirche", en = "Church" }
description = { de = "Kirche.", en = "Church." }
categories = ["kirche"]
""",
        encoding="utf-8",
    )
    (inst / "calendar" / "categories.toml").write_text(
        """
[[category]]
slug = "rathaus"
name = { de = "Rathaus", en = "Town hall" }

[[category]]
slug = "kirche"
name = { de = "Kirche", en = "Church" }
""",
        encoding="utf-8",
    )
    (inst / "calendar" / "places.toml").write_text(
        f"""
[[place]]
slug = "gemeindehaus"
name = "Gemeindehaus"
address = "{SECRET_STREET}, 99999 Neubach"
area = "altbach"
""",
        encoding="utf-8",
    )
    (src_dir / "parish.toml").write_text(
        f"""
id = "parish"
name = "Kirchengemeinde Neubach"
homepage = "https://parish.neubach.example/"
format = "ical"
address = "{parish_url}"
lane = "direct"
every = "6h"
rank = 1
feeds = ["alles", "kirche"]
default_category = "kirche"

[terms]
licence = "none stated"
read_on = 2026-12-25
note = "Public."
note_de = "Öffentlich."
note_en = "Public."

[release]
by = "Tester"
on = 2026-12-25
""",
        encoding="utf-8",
    )
    (src_dir / "council.toml").write_text(
        """
id = "council"
name = "Gemeinde Neubach"
homepage = "https://council.neubach.example/"
format = "ical"
address = "https://council.neubach.example/cal.ics"
lane = "direct"
every = "3h"
rank = 2
feeds = ["alles", "rathaus"]
default_category = "rathaus"

[terms]
licence = "none stated"
read_on = 2026-12-25
note = "Public."
note_de = "Öffentlich."
note_en = "Public."

[release]
by = "Tester"
on = 2026-12-25

[original]
public = true
checked_by_hand_on = 2026-12-25
""",
        encoding="utf-8",
    )
    (src_dir / "draft.toml").write_text(
        """
id = "draft"
name = "Entwurf"
homepage = "https://draft.neubach.example/"
format = "ical"
address = "https://draft.neubach.example/cal.ics"
lane = "direct"
every = "6h"
rank = 2
feeds = ["alles", "kirche"]
default_category = "kirche"

[terms]
licence = "none stated"
read_on = 2026-12-25
note = "Pending."
""",
        encoding="utf-8",
    )
    (src_dir / "webpage.toml").write_text(
        """
id = "webpage"
name = "Webseite"
homepage = "https://web.neubach.example/"
format = "page"
address = "https://web.neubach.example/events"
lane = "proposal"
every = "1d"
rank = 3
feeds = ["alles", "kirche"]
default_category = "kirche"

[terms]
licence = "none stated"
read_on = 2026-12-25
note = "Page."
note_de = "Seite."
note_en = "Page."

[release]
by = "Tester"
on = 2026-12-25
""",
        encoding="utf-8",
    )
    return inst


def make_ics_body(title: str, uid: str = "evt-1", day: str = "20270501") -> bytes:
    return (
        f"BEGIN:VCALENDAR\r\n"
        f"VERSION:2.0\r\n"
        f"BEGIN:VEVENT\r\n"
        f"UID:{uid}\r\n"
        f"DTSTART;TZID=Europe/Berlin:{day}T180000\r\n"
        f"SUMMARY:{title}\r\n"
        f"LOCATION:Gemeindehaus\r\n"
        f"ORGANIZER;CN={SECRET_PERSON}:mailto:{SECRET_EMAIL}\r\n"
        f"END:VEVENT\r\n"
        f"END:VCALENDAR\r\n"
    ).encode()


class FakeReleaseStore:
    """In-memory release/published store for unit tests of ``run_round``."""

    def __init__(self, portal_site: str) -> None:
        self.portal_site = portal_site
        self.releases: list[PublishedTermineRelease] = []

    def do_release(
        self,
        conn: Any,
        instance: Any,
        *,
        released_by: str,
        released_at: datetime,
        as_of: datetime,
        zone: str,
    ) -> TermineReleaseResult:
        rel_id = len(self.releases) + 1
        label = f"2026-12-26-{rel_id:02d}"
        rows = conn.execute(
            """
            SELECT e.public_id, e.title, e.category, o.starts_on, o.starts_at, o.original_starts_on,
                   o.original_start_time, o.status, sr.source_id
            FROM termine.event e
            JOIN termine.occurrence o ON o.event_id = e.id
            JOIN termine.event_record er ON er.event_id = e.id AND er.leads = true
            JOIN termine.source_record sr ON sr.id = er.record_id
            ORDER BY e.public_id, o.starts_on
            """
        ).fetchall()
        all_sources = load_all_calendar_sources(instance.root)
        released_sources = {sid: s for sid, s in all_sources.items() if s.release is not None}
        shown, _joined, children = split_shown_and_joined(
            load_event_tag_rows(conn), released_sources
        )
        shown_by_pub = {ev.public_id: ev for ev in shown}
        occs_by_event = load_occurrence_date_rows(conn)
        regular_by_pub = {
            ev.public_id: is_regular_event(occs_by_event.get(ev.id, ())) for ev in shown
        }
        feeds_catalog = load_feeds(instance.root)
        tags_catalog = load_optional_tags(instance.root)
        portal_site, _ = load_termine_portal_site(instance.root)
        base_site = portal_site.rstrip("/")
        statuses = {
            st.source_id: st for st in get_sources_status(conn, all_sources, as_of=as_of, zone=zone)
        }
        dates = tuple(
            PublishedDateRow(
                ars=instance.area.ars,
                event_public_id=str(r[0]),
                slot_key=(
                    f"{r[5].isoformat()}T{r[6].isoformat()}"
                    if r[6] is not None
                    else r[5].isoformat()
                ),
                original_starts_on=r[5],
                original_start_time=r[6],
                title=str(r[1]),
                summary=None,
                starts_on=r[3],
                starts_at=r[4],
                ends_at=None,
                ends_on=None,
                series=False,
                status=str(r[7]),
                place_name="Gemeindehaus",
                place_address=f"{SECRET_STREET}, 99999 Neubach",
                place_village="altbach",
                place_outside=False,
                place_lat=None,
                place_lon=None,
                category=str(r[2]),
                organiser=None,
                feeds=match_occurrence_feeds(
                    feeds_catalog,
                    category=str(r[2]),
                    village="altbach",
                    source_id=str(r[8]),
                    source_feeds=released_sources[str(r[8])].feeds,
                    regular=regular_by_pub[str(r[0])],
                ),
                source_id=str(r[8]),
                source_name=released_sources[str(r[8])].name,
                source_url=released_sources[str(r[8])].homepage,
                further_sources=(),
                change=None,
                corrected=(),
                read_by_model=False,
                licence=released_sources[str(r[8])].licence,
                council_meeting_source=None,
                council_meeting_number=None,
                sequence=rel_id - 1,
                updated_at=released_at,
                tags=resolve_event_tags(
                    shown_by_pub[str(r[0])],
                    joined_children=children.get(shown_by_pub[str(r[0])].id, ()),
                    tags_catalog=tags_catalog,
                ),
                regular=regular_by_pub[str(r[0])],
            )
            for r in rows
            if str(r[0]) in shown_by_pub and str(r[7]) != "withdrawn"
        )
        feeds = tuple(
            PublishedFeedRow(
                ars=instance.area.ars,
                position=feed.position,
                slug=feed.slug,
                title_de=feed.title_de,
                title_en=feed.title_en,
                description_de=feed.description_de,
                description_en=feed.description_en,
                feed_group=feed.group,
                ics_url=f"{base_site}/abo/{feed.slug}.ics",
                rss_url=f"{base_site}/abo/{feed.slug}.xml",
                ahead=sum(1 for d in dates if feed.slug in d.feeds),
            )
            for feed in feeds_catalog.feeds
        )
        sources_rows: list[PublishedSourceRow] = []
        for sid in sorted(released_sources):
            src = released_sources[sid]
            terms_de, terms_en = format_bilingual_terms(src)
            st = statuses.get(sid)
            sources_rows.append(
                PublishedSourceRow(
                    ars=instance.area.ars,
                    source_id=src.id,
                    name=src.name,
                    homepage=src.homepage,
                    kind="page" if src.format == "page" else "calendar",
                    licence=src.licence,
                    terms_de=terms_de,
                    terms_en=terms_en,
                    last_good_reading=st.last_good_at if st is not None else None,
                    stale=st.stale if st is not None else True,
                    ahead=sum(1 for d in dates if d.source_id == src.id),
                )
            )
        sources = tuple(sources_rows)
        info = ReleaseRow(
            release_id=rel_id,
            dataset_id="termine",
            label=label,
            released_at=released_at,
            licence="CC-BY-4.0",
            ars=instance.area.ars,
            area_name=instance.area.name,
            note=None,
        )
        tags_rows = (
            tuple(
                PublishedTagRow(
                    ars=instance.area.ars,
                    position=tag.position,
                    slug=tag.slug,
                    name_de=tag.name_de,
                    name_en=tag.name_en,
                )
                for tag in tags_catalog.tags
            )
            if tags_catalog is not None
            else ()
        )
        self.releases.append(
            PublishedTermineRelease(
                release=info,
                dates=dates,
                feeds=feeds,
                sources=sources,
                redirects=(),
                tombstones=(),
                tags=tags_rows,
            )
        )
        regular_events = len({d.event_public_id for d in dates if d.regular})
        regular_dates = sum(1 for d in dates if d.regular)
        return TermineReleaseResult(
            release_id=rel_id,
            label=label,
            released_at=released_at,
            released_by=released_by,
            licence="CC-BY-4.0",
            ars=instance.area.ars,
            area_name=instance.area.name,
            dates=len(dates),
            feeds=len(feeds),
            sources=len(sources),
            redirects=0,
            tombstones=0,
            note=None,
            out_dir=None,
            tags=len(tags_rows),
            regular_events=regular_events,
            regular_dates=regular_dates,
        )

    def load_latest(self, _conn: Any, _ars: str) -> PublishedTermineRelease | None:
        return self.releases[-1] if self.releases else None
