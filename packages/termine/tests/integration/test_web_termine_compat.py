"""Integration tests: instance feeds, dataset release files, freeze, and web/termine compatibility."""

from __future__ import annotations

import json
import subprocess
import tempfile
import uuid
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from malenter.freeze import ReleaseRow
from malenter.instance import load_instance
from malenter.release import declared_release_data_files, write_dataset_release_files
from termine import answers as ans
from termine._match_views import JoinedEventRef, OccurrencePlace
from termine._release_compute import (
    ComputedReleaseRows,
    RawEventRow,
    RawOccurrenceRow,
    RawPlaceInfo,
    compute_published_rows,
)
from termine.catalog import load_optional_categories, validate_source_categories
from termine.feeds import (
    load_feeds,
    load_feeds_file,
    load_termine_portal_site,
    validate_feeds_against_instance,
)
from termine.freeze import freeze_release
from termine.publish import publish_release
from termine.release import _EXPORTS, render_license_text
from termine.sources import CalendarSource, SourceRelease, SourceTerms, load_all_calendar_sources
from termine.upload import LocalFolderUploader

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[4]
WEB_TERMINE_DIR = REPO_ROOT / "web" / "termine"
BERLIN = ZoneInfo("Europe/Berlin")
T0 = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)
ARS = "990550028028"
PORTAL_SITE = "https://kalender.neubach.example"

_NEUBACH_INSTANCE_TOML = """\
state = "SH"
[area]
ars = "990550028028"
name = "Neubach"
level = "municipality"
[[area.localities]]
slug = "altbach"
name = "Altbach"
[[area.localities]]
slug = "nordsee"
name = "Nordsee"
[portal]
languages = ["de", "en"]
site = "https://haushalt.neubach.example"
project_name = "Neubach Offen"
source_code = "https://code.neubach.example/platform"
[portal.project]
de = "https://neubach.example/"
en = "https://neubach.example/en/"
[portal.imprint]
de = "https://neubach.example/impressum/"
en = "https://neubach.example/en/legal-notice/"
[portal.privacy]
de = "https://neubach.example/datenschutz/"
en = "https://neubach.example/en/privacy/"
[portal.accessibility]
de = "https://neubach.example/barrierefreiheit/"
en = "https://neubach.example/en/accessibility/"
[portal.feedback]
de = "https://neubach.example/#haushalt"
en = "https://neubach.example/en/#budget"
[portals.termine]
site = "https://kalender.neubach.example"
[portals.termine.feedback]
de = "https://neubach.example/#kalender"
en = "https://neubach.example/en/#calendar"
"""

_NEUBACH_FEEDS_TOML = """\
[[feed]]
slug = "alles"
group = "all"
title = { de = "Alles in Neubach", en = "All in Neubach" }
description = { de = "Alle Termine in Neubach.", en = "All dates in Neubach." }
[[feed]]
slug = "rathaus"
group = "topic"
title = { de = "Rathaus und Ausschüsse", en = "Council and committees" }
description = { de = "Öffentliche Sitzungen.", en = "Public meetings." }
categories = ["rathaus"]
[[feed]]
slug = "veranstaltungen"
group = "topic"
title = { de = "Veranstaltungen", en = "Events" }
description = { de = "Veranstaltungen im Ort.", en = "Local events." }
categories = ["veranstaltungen"]
[[feed]]
slug = "vereine"
group = "topic"
title = { de = "Vereine", en = "Clubs" }
description = { de = "Termine der Vereine.", en = "Club dates." }
categories = ["vereine"]
[[feed]]
slug = "altbach"
group = "village"
title = { de = "Altbach", en = "Altbach" }
description = { de = "Termine in Altbach.", en = "Dates in Altbach." }
areas = ["altbach"]
"""


def _write_neubach_instance(root: Path) -> Path:
    inst = root / "neubach"
    (inst / "calendar").mkdir(parents=True)
    instance_toml = inst / "instance.toml"
    instance_toml.write_text(_NEUBACH_INSTANCE_TOML, encoding="utf-8")
    (inst / "calendar" / "feeds.toml").write_text(_NEUBACH_FEEDS_TOML, encoding="utf-8")
    return instance_toml


def _mk_source(
    sid: str, name: str, cat: str, *, rank: int = 1, licence: str = "none stated"
) -> CalendarSource:
    return CalendarSource(
        id=sid,
        name=name,
        homepage=f"https://{sid}.neubach.example/",
        format="ical",
        address=f"https://{sid}.neubach.example/cal.ics",
        lane="direct",
        every="6h",
        rank=rank,
        feeds=("alles", cat),
        default_category=cat,
        terms_info=SourceTerms(
            licence=licence,
            read_on=date(2026, 12, 25),
            note=f"Calendar of {name}.",
            note_de=f"Öffentlicher Kalender von {name}.",
            note_en=f"Public calendar of {name}.",
        ),
        toml_path=Path(f"/virtual/{sid}.toml"),
        release=SourceRelease(by="Tester", on=date(2026, 12, 25)),
    )


def _to_published(computed: ComputedReleaseRows) -> ans.PublishedTermineRelease:
    dates = tuple(
        ans.PublishedDateRow(
            *r[:4],
            time.fromisoformat(r[4]) if r[4] is not None else None,
            *r[5:21],
            tuple(r[21]),
            *r[22:25],
            tuple(r[25]),
            r[26],
            tuple(r[27]),
            *r[28:35],
            tuple(r[35]) if len(r) > 35 and r[35] is not None else (),
            r[36] if len(r) > 36 else None,
        )
        for r in computed.dates
    )
    tombstones = tuple(
        ans.PublishedTombstoneRow(
            *r[:5],
            time.fromisoformat(r[5]) if r[5] is not None else None,
            *r[6:],
        )
        for r in computed.tombstones
    )
    return ans.PublishedTermineRelease(
        release=ReleaseRow(
            release_id=1,
            dataset_id="termine",
            label="2026-12-26.1",
            released_at=T0,
            licence="CC-BY-4.0",
            ars=ARS,
            area_name="Neubach",
        ),
        dates=dates,
        feeds=tuple(ans.PublishedFeedRow(*r) for r in computed.feeds),
        sources=tuple(ans.PublishedSourceRow(*r) for r in computed.sources),
        redirects=tuple(ans.PublishedRedirectRow(*r) for r in computed.redirects),
        tombstones=tombstones,
        texts=tuple(ans.PublishedTextRow(*r) for r in computed.texts),
        tags=tuple(ans.PublishedTagRow(*r) for r in computed.tags),
    )


def _build_neubach_release(
    inst_dir: Path,
) -> tuple[ComputedReleaseRows, ans.PublishedTermineRelease, dict[str, CalendarSource]]:
    feeds_cat = load_feeds_file(inst_dir / "calendar" / "feeds.toml")
    rat = _mk_source("neubach_rat", "Gemeinde Neubach – Ratsinfo", "rathaus")
    verein = _mk_source("neubach_verein", "Kulturverein Neubach", "vereine", licence="CC-BY-SA-4.0")
    tour = _mk_source(
        "neubach_tour", "Tourismus Neubach", "veranstaltungen", rank=3, licence="CC-BY-NC-ND-4.0"
    )
    released = {"neubach_rat": rat, "neubach_verein": verein, "neubach_tour": tour}

    pub_rat = uuid.UUID("a1111111-1111-5000-8000-000000000001")
    pub_series = uuid.UUID("a2222222-2222-5000-8000-000000000002")
    pub_joined = uuid.UUID("a3333333-3333-5000-8000-000000000003")
    pub_day = uuid.UUID("a4444444-4444-5000-8000-000000000004")

    events = [
        RawEventRow(
            1,
            pub_rat,
            "Gemeindevertretung Neubach",
            "Öffentliche Sitzung.",
            "rathaus",
            "Gemeinde Neubach",
            "feed",
            False,
            "GV/2027/01",
            (),
            None,
            T0,
            None,
            "neubach_rat",
            "https://rat.neubach.example/sitzung/1",
        ),
        RawEventRow(
            2,
            pub_series,
            "Wöchentliches Musikcafé",
            "Eintritt frei.",
            "vereine",
            "Kulturverein Neubach",
            "feed",
            False,
            None,
            (),
            None,
            T0,
            None,
            "neubach_verein",
            "https://verein.neubach.example/musik",
        ),
        RawEventRow(
            3,
            pub_joined,
            "Wöchentliches Musikcafé (Tourismus)",
            None,
            "veranstaltungen",
            None,
            "feed",
            False,
            None,
            (),
            None,
            T0,
            2,
            "neubach_tour",
            "https://tourismus.neubach.example/musik",
        ),
        RawEventRow(
            4,
            pub_day,
            "Sommermarkt am See",
            None,
            "veranstaltungen",
            None,
            "feed",
            False,
            None,
            (),
            None,
            T0,
            None,
            "neubach_tour",
            "https://tourismus.neubach.example/markt",
        ),
    ]
    dt = lambda y, m, d, h: datetime(y, m, d, h, 0, tzinfo=BERLIN)  # noqa: E731
    occs = {
        1: [
            RawOccurrenceRow(
                11,
                1,
                date(2027, 1, 12),
                time(19, 0),
                date(2027, 1, 12),
                dt(2027, 1, 12, 19),
                dt(2027, 1, 12, 21),
                None,
                "confirmed",
                None,
                None,
            )
        ],
        2: [
            RawOccurrenceRow(
                21,
                2,
                date(2027, 1, 5),
                time(15, 0),
                date(2027, 1, 5),
                dt(2027, 1, 5, 16),
                dt(2027, 1, 5, 18),
                None,
                "confirmed",
                T0 - timedelta(days=1),
                {"starts_at": "2027-01-05T15:00:00+01:00"},
            ),
            RawOccurrenceRow(
                22,
                2,
                date(2027, 1, 12),
                time(15, 0),
                date(2027, 1, 12),
                dt(2027, 1, 12, 15),
                dt(2027, 1, 12, 17),
                None,
                "cancelled",
                None,
                None,
            ),
            RawOccurrenceRow(
                23,
                2,
                date(2027, 1, 19),
                time(15, 0),
                date(2027, 1, 19),
                dt(2027, 1, 19, 15),
                None,
                None,
                "withdrawn",
                None,
                None,
            ),
        ],
        3: [
            RawOccurrenceRow(
                31,
                3,
                date(2027, 1, 5),
                time(16, 0),
                date(2027, 1, 5),
                dt(2027, 1, 5, 16),
                None,
                None,
                "confirmed",
                None,
                None,
            )
        ],
        4: [
            RawOccurrenceRow(
                41,
                4,
                date(2027, 1, 20),
                None,
                date(2027, 1, 20),
                None,
                None,
                date(2027, 1, 21),
                "confirmed",
                None,
                None,
            )
        ],
    }
    places = {
        1: RawPlaceInfo(
            1,
            "Rathaus Neubach",
            "Marktplatz 1",
            "altbach",
            False,
            Decimal("54.170000"),
            Decimal("10.550000"),
        ),
    }
    occ_places = {
        11: OccurrencePlace(11, 1, 1, "Rathaus Neubach", False),
        21: OccurrencePlace(21, 2, 1, "Rathaus Neubach", False),
        22: OccurrencePlace(22, 2, None, "Ausweichraum Pavillon", True),
        23: OccurrencePlace(23, 2, 1, "Rathaus Neubach", False),
        31: OccurrencePlace(31, 3, 1, "Rathaus Neubach", False),
        41: OccurrencePlace(41, 4, 1, "Rathaus Neubach", False),
    }
    computed = compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=T0,
        zone="Europe/Berlin",
        released_sources=released,
        feeds_catalog=feeds_cat,
        events=events,
        occurrences_by_event=occs,
        places_by_id=places,
        occurrence_places=occ_places,
        joined_by_leader_pub={
            pub_rat: (),
            pub_series: (
                JoinedEventRef(
                    3, pub_joined, "neubach_tour", "https://tourismus.neubach.example/musik"
                ),
            ),
            pub_day: (),
        },
        last_good_by_source={
            "neubach_rat": T0 - timedelta(hours=2),
            "neubach_verein": T0 - timedelta(hours=3),
            "neubach_tour": T0 - timedelta(days=5),
        },
        prior_dates={},
        prior_tombstones={},
        prior_max_sequence={},
        prior_feeds_history={},
    )
    return (computed, _to_published(computed), released)


def test_every_checked_in_instance_feeds_toml_validates() -> None:
    """Req 2: every checked-in instance with calendar/feeds.toml validates cleanly."""
    checked = 0
    for inst_dir in sorted(p for p in (REPO_ROOT / "instances").iterdir() if p.is_dir()):
        if not (inst_dir / "calendar" / "feeds.toml").is_file():
            continue
        instance = load_instance(inst_dir)
        sources = load_all_calendar_sources(inst_dir)
        categories = load_optional_categories(inst_dir)
        validate_source_categories(sources, categories)
        feeds = load_feeds(inst_dir)
        validate_feeds_against_instance(
            feeds, instance=instance, categories=categories, sources=sources
        )
        site, domain = load_termine_portal_site(inst_dir)
        assert site.startswith("https://")
        assert domain
        assert len(feeds.feeds) >= 1
        checked += 1
    assert checked >= 1


def test_dataset_release_files_and_malenter_freeze_match_specs(tmp_path: Path) -> None:
    """Req 1b & 3: CSV/Parquet/datapackage/LICENSE/manifest and malenter.freeze OpenAPI check."""
    inst_toml = _write_neubach_instance(tmp_path)
    computed, pub, released = _build_neubach_release(inst_toml.parent)

    lic_text = render_license_text(
        label=pub.release.label,
        licence=pub.release.licence,
        area_name=pub.release.area_name,
        ars=pub.release.ars,
        sources=tuple(released.values()),
        project_name="Neubach Offen",
        files=declared_release_data_files(_EXPORTS),
    )
    rel_dir = write_dataset_release_files(
        tmp_path / "releases",
        dataset_id="termine",
        exports=_EXPORTS,
        label=pub.release.label,
        released_at=pub.release.released_at,
        licence=pub.release.licence,
        ars=pub.release.ars,
        area_name=pub.release.area_name,
        note="integration test",
        rows_by_table={
            "dates": computed.dates,
            "feeds": computed.feeds,
            "sources": computed.sources,
            "redirects": computed.redirects,
            "feed_tombstones": computed.tombstones,
            "texts": computed.texts,
            "tags": computed.tags,
        },
        license_text=lic_text,
        manifest_extra={"portal_site": PORTAL_SITE},
    )
    for stem in ("dates", "feeds", "sources", "redirects", "feed_tombstones", "texts", "tags"):
        assert (rel_dir / f"{stem}.csv").is_file()
        assert (rel_dir / f"{stem}.parquet").is_file()
    for meta in ("datapackage.json", "LICENSE.txt", "manifest.json"):
        assert (rel_dir / meta).is_file()

    freeze_dir = tmp_path / "frozen"
    written = freeze_release(
        pub, out_dir=freeze_dir, spec_path=REPO_ROOT / "spec" / "api" / "termine.openapi.yaml"
    )
    assert {p.relative_to(freeze_dir).as_posix() for p in written} == {
        "api/v1/dates.json",
        "api/v1/feeds.json",
        "api/v1/sources.json",
    }
    dates_doc = json.loads((freeze_dir / "api/v1/dates.json").read_text(encoding="utf-8"))
    assert dates_doc["redirects"] == [
        {
            "from": "a3333333-3333-5000-8000-000000000003",
            "to": "a2222222-2222-5000-8000-000000000002",
        }
    ]


@pytest.mark.timeout(60)
def test_web_termine_reads_and_builds_unchanged_and_coexists_with_upload(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Req 8 & 13: web/termine loads our JSON, builds unchanged via astro build, coexists with upload."""
    inst_toml = _write_neubach_instance(tmp_path)
    _computed, pub, _released = _build_neubach_release(inst_toml.parent)

    stage = tmp_path / "stage"
    _bundle, _rep = publish_release(pub, LocalFolderUploader(stage), dtstamp=T0, as_of=T0)
    api_dir = stage / "api" / "v1"

    node_script = (
        'import { loadCalendarData } from "./src/lib/api/frozen.ts";\n'
        "const data = await loadCalendarData({ noCache: true });\n"
        "console.log(JSON.stringify({\n"
        "  dates: data.dates.dates.length,\n"
        "  redirects: data.dates.redirects?.length ?? 0,\n"
        "  feeds: data.feeds.feeds.length,\n"
        "  sources: data.sources.sources.length,\n"
        "}));\n"
    )
    monkeypatch.setenv("TERMINE_API_DIR", str(api_dir))
    monkeypatch.setenv("TERMINE_INSTANCE_FILE", str(inst_toml))
    monkeypatch.setenv("TERMINE_NOW", "2026-12-26T10:00:00+01:00")
    monkeypatch.setenv("ASTRO_TELEMETRY_DISABLED", "1")
    reader_res = subprocess.run(
        ["node", "--input-type=module", "-e", node_script],
        cwd=WEB_TERMINE_DIR,
        capture_output=True,
        text=True,
        check=False,
    )
    assert reader_res.returncode == 0, f"loadCalendarData failed:\n{reader_res.stderr}"
    assert json.loads(reader_res.stdout.strip()) == {
        "dates": 5,
        "redirects": 1,
        "feeds": 5,
        "sources": 3,
    }

    astro_tmp = WEB_TERMINE_DIR / ".astro"
    astro_tmp.mkdir(parents=True, exist_ok=True)
    astro_bin = WEB_TERMINE_DIR / "node_modules" / ".bin" / "astro"
    assert astro_bin.is_file(), "web/termine dependencies must be installed"

    with tempfile.TemporaryDirectory(dir=astro_tmp, prefix="test-termine-compat-") as build_root:
        dist_dir = Path(build_root) / "dist"
        build_res = subprocess.run(
            [str(astro_bin), "build", "--outDir", str(dist_dir)],
            cwd=WEB_TERMINE_DIR,
            capture_output=True,
            text=True,
            check=False,
        )
        assert build_res.returncode == 0, (
            f"astro build failed:\n{build_res.stdout}\n{build_res.stderr}"
        )
        assert (dist_dir / "index.html").is_file()
        assert (dist_dir / "en" / "index.html").is_file()
        assert (
            dist_dir / "termin" / "a2222222-2222-5000-8000-000000000002" / "index.html"
        ).is_file()
        home_html_before = (dist_dir / "index.html").read_text(encoding="utf-8")
        assert "Wöchentliches Musikcafé" in home_html_before
        assert "Gemeindevertretung Neubach" in home_html_before

        (dist_dir / ".htaccess").write_text("# page rewrite rules\n", encoding="utf-8")
        state_path = tmp_path / "upload-state.json"
        uploader = LocalFolderUploader(dist_dir)
        _b1, rep1 = publish_release(pub, uploader, dtstamp=T0, as_of=T0, state_path=state_path)
        assert "api/v1/dates.json" in rep1.uploaded
        assert "abo/alles.ics" in rep1.uploaded
        assert "abo/alles.xml" in rep1.uploaded
        assert "termin/a3333333-3333-5000-8000-000000000003.ics" in rep1.uploaded
        assert (dist_dir / "index.html").read_text(encoding="utf-8") == home_html_before
        assert (dist_dir / ".htaccess").read_text(encoding="utf-8") == "# page rewrite rules\n"

        _b2, rep2 = publish_release(
            pub, uploader, dtstamp=T0 + timedelta(hours=3), as_of=T0, state_path=state_path
        )
        assert rep2.uploaded == ()
        assert rep2.deleted == ()
        assert len(rep2.skipped) == len(rep1.uploaded)
