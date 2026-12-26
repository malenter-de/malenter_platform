"""Shared fixtures and in-memory release store for ``termine.round`` unit tests."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from malenter import sandbox
from malenter.freeze import ReleaseRow
from termine.answers import (
    PublishedDateRow,
    PublishedFeedRow,
    PublishedSourceRow,
    PublishedTermineRelease,
)
from termine.release import TermineReleaseResult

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
            WHERE e.joined_into IS NULL
            ORDER BY e.public_id, o.starts_on
            """
        ).fetchall()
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
                feeds=("alles", str(r[2])),
                source_id=str(r[8]),
                source_name=str(r[8]),
                source_url=f"https://{r[8]}.neubach.example/",
                further_sources=(),
                change=None,
                corrected=(),
                read_by_model=False,
                licence=None,
                council_meeting_source=None,
                council_meeting_number=None,
                sequence=rel_id - 1,
                updated_at=released_at,
            )
            for r in rows
        )
        feeds = (
            PublishedFeedRow(
                ars=instance.area.ars,
                position=0,
                slug="alles",
                title_de="Alles",
                title_en="All",
                description_de="Alle Termine.",
                description_en="All dates.",
                feed_group="all",
                ics_url=f"{self.portal_site}/abo/alles.ics",
                rss_url=f"{self.portal_site}/abo/alles.xml",
                ahead=len(dates),
            ),
            PublishedFeedRow(
                ars=instance.area.ars,
                position=1,
                slug="rathaus",
                title_de="Rathaus",
                title_en="Town hall",
                description_de="Rathaus.",
                description_en="Town hall.",
                feed_group="topic",
                ics_url=f"{self.portal_site}/abo/rathaus.ics",
                rss_url=f"{self.portal_site}/abo/rathaus.xml",
                ahead=sum(1 for d in dates if d.category == "rathaus"),
            ),
            PublishedFeedRow(
                ars=instance.area.ars,
                position=2,
                slug="kirche",
                title_de="Kirche",
                title_en="Church",
                description_de="Kirche.",
                description_en="Church.",
                feed_group="topic",
                ics_url=f"{self.portal_site}/abo/kirche.ics",
                rss_url=f"{self.portal_site}/abo/kirche.xml",
                ahead=sum(1 for d in dates if d.category == "kirche"),
            ),
        )
        sources = (
            PublishedSourceRow(
                ars=instance.area.ars,
                source_id="council",
                name="Gemeinde Neubach",
                homepage="https://council.neubach.example/",
                kind="calendar",
                licence=None,
                terms_de="Öffentlich.",
                terms_en="Public.",
                last_good_reading=released_at,
                stale=False,
                ahead=sum(1 for d in dates if d.source_id == "council"),
            ),
            PublishedSourceRow(
                ars=instance.area.ars,
                source_id="parish",
                name="Kirchengemeinde Neubach",
                homepage="https://parish.neubach.example/",
                kind="calendar",
                licence=None,
                terms_de="Öffentlich.",
                terms_en="Public.",
                last_good_reading=released_at,
                stale=False,
                ahead=sum(1 for d in dates if d.source_id == "parish"),
            ),
            PublishedSourceRow(
                ars=instance.area.ars,
                source_id="webpage",
                name="Webseite",
                homepage="https://web.neubach.example/",
                kind="page",
                licence=None,
                terms_de="Seite.",
                terms_en="Page.",
                last_good_reading=None,
                stale=True,
                ahead=0,
            ),
        )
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
        self.releases.append(
            PublishedTermineRelease(
                release=info,
                dates=dates,
                feeds=feeds,
                sources=sources,
                redirects=(),
                tombstones=(),
            )
        )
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
        )

    def load_latest(self, _conn: Any, _ars: str) -> PublishedTermineRelease | None:
        return self.releases[-1] if self.releases else None
