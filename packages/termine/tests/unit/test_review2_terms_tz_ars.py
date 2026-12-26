"""Regression tests for review_2.md findings L1, L2, L3 and L6."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from termine._release_compute import format_bilingual_terms
from termine.licences import format_licence_notice, resolve_event_licence
from termine.sources import CalendarSource, SourceRelease, SourceTerms, load_all_calendar_sources

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[4]


def test_released_source_without_bilingual_terms_is_refused() -> None:
    """L1: a released source missing terms.note_de/note_en is refused, and checked-in sources carry both."""
    src_only_internal_note = CalendarSource(
        id="club",
        name="Kulturverein Neubach",
        homepage="https://club.neubach.example/",
        format="ical",
        address="https://club.neubach.example/cal.ics",
        lane="direct",
        every="6h",
        rank=1,
        feeds=("alles", "vereine"),
        default_category="vereine",
        terms_info=SourceTerms(
            licence="none stated",
            read_on=date(2026, 12, 25),
            note="Refuses some datacentre IPs (HTTP 403).",
            note_de=None,
            note_en=None,
        ),
        toml_path=Path("/virtual/club.toml"),
        release=SourceRelease(by="Tester", on=date(2026, 12, 25)),
    )
    with pytest.raises(ValueError, match="note_de"):
        format_bilingual_terms(src_only_internal_note)

    # Every checked-in instance calendar source must declare reader-facing note_de and note_en.
    checked_sources = 0
    for inst_dir in sorted(p for p in (REPO_ROOT / "instances").iterdir() if p.is_dir()):
        if not (inst_dir / "calendar" / "sources").is_dir():
            continue
        for src in load_all_calendar_sources(inst_dir).values():
            checked_sources += 1
            assert src.terms_info.note_de, f"{src.toml_path}: missing terms.note_de"
            assert src.terms_info.note_en, f"{src.toml_path}: missing terms.note_en"
            assert "403" not in src.terms_info.note_de
            assert "robots.txt" not in src.terms_info.note_de
    assert checked_sources >= 1


@pytest.mark.parametrize(
    ("raw_licence", "expected_spdx", "expected_url_fragment"),
    [
        ("CC-BY-SA", "CC-BY-SA-4.0", "creativecommons.org/licenses/by-sa/4.0/"),
        ("CC BY-SA", "CC-BY-SA-4.0", "creativecommons.org/licenses/by-sa/4.0/"),
        ("CC BY-SA 4.0", "CC-BY-SA-4.0", "creativecommons.org/licenses/by-sa/4.0/"),
        (
            "https://creativecommons.org/licenses/by-sa/4.0/",
            "CC-BY-SA-4.0",
            "creativecommons.org/licenses/by-sa/4.0/",
        ),
        ("CC-BY-NC-ND", "CC-BY-NC-ND-4.0", "creativecommons.org/licenses/by-nc-nd/4.0/"),
        ("CC BY-NC-ND", "CC-BY-NC-ND-4.0", "creativecommons.org/licenses/by-nc-nd/4.0/"),
        ("CC BY-NC-ND 4.0", "CC-BY-NC-ND-4.0", "creativecommons.org/licenses/by-nc-nd/4.0/"),
        ("CC BY 4.0", "CC-BY-4.0", "creativecommons.org/licenses/by/4.0/"),
        ("CC-BY", "CC-BY-4.0", "creativecommons.org/licenses/by/4.0/"),
        ("CC0", "CC0-1.0", "creativecommons.org/publicdomain/zero/1.0/"),
        ("dl-de/by-2.0", "DL-DE-BY-2.0", "govdata.de/dl-de/by-2-0"),
        ("dl-de/by-2-0", "DL-DE-BY-2.0", "govdata.de/dl-de/by-2-0"),
        ("ODbL", "ODbL-1.0", "opendatacommons.org/licenses/odbl/1-0/"),
    ],
)
def test_non_spdx_source_licence_spellings_normalize_to_spdx_with_link(
    raw_licence: str,
    expected_spdx: str,
    expected_url_fragment: str,
) -> None:
    """L6: destination.one and human licence spellings normalize to canonical SPDX IDs with links."""
    resolved = resolve_event_licence(raw_licence, None)
    assert resolved == expected_spdx
    notice = format_licence_notice(resolved)
    assert expected_spdx in notice
    assert expected_url_fragment in notice
