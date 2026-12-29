"""Unit tests for calendar source declarations, refusal handling and package boundaries."""

from __future__ import annotations

import ast
import hashlib
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from event_feeds import read_bytes, reading_to_json
from malenter.instance import InstanceConfigError
from termine.load import load_reading_json
from termine.sources import (
    find_unexpected_public_originals,
    load_all_calendar_sources,
    load_calendar_source,
    load_calendar_source_file,
)

pytestmark = pytest.mark.unit


def _valid_source_toml(
    *,
    source_id: str = "neubach_rat",
    fmt: str = "ical",
    extra_top: str = "",
    extra_terms: str = "",
    extra_quirks: str = "",
    extra_original: str = "",
    rss_block: str = "",
    public: bool = False,
    checked_line: str = "checked_by_hand_on = 2026-12-25",
) -> str:
    return (
        f'id = "{source_id}"\n'
        'name = "Gemeinde Neubach – Sitzungskalender"\n'
        'homepage = "https://neubach.example/"\n'
        f'format = "{fmt}"\n'
        'address = "https://neubach.example/public/ics/SiKalAbo.ics"\n'
        'lane = "direct"\n'
        'every = "3h"\n'
        "rank = 2\n"
        'feeds = ["alles", "rathaus"]\n'
        'default_category = "rathaus"\n'
        f"{extra_top}\n"
        "[terms]\n"
        'licence = "none stated"\n'
        "read_on = 2026-12-25\n"
        'note = "Public test calendar."\n'
        f"{extra_terms}\n"
        "[release]\n"
        'by = "Tester"\n'
        "on = 2026-12-25\n\n"
        f"{rss_block}\n"
        "[quirks]\n"
        "utc_is_local = false\n"
        "ignore_end = true\n"
        "midnight_is_untimed = true\n"
        'empty_page_text = ""\n'
        'refusal_texts = ["Zu viele Zugriffe aus Ihrem Netzwerk"]\n'
        "skip_titles = []\n"
        'cancelled_prefixes = ["ENTFÄLLT - "]\n'
        f"{extra_quirks}\n"
        "[original]\n"
        f"public = {'true' if public else 'false'}\n"
        f"{checked_line}\n"
        'known_fields = ["UID", "DTSTART", "SUMMARY"]\n'
        "allowed_contacts = []\n"
        f"{extra_original}\n"
    )


def test_valid_source_declaration_loads_and_satisfies_source_metadata(tmp_path: Path) -> None:
    """A valid calendar source TOML parses all fields, quirks, original flags and core.source view."""
    src_path = tmp_path / "neubach_rat.toml"
    src_path.write_text(_valid_source_toml(public=True), encoding="utf-8")

    src = load_calendar_source_file(src_path)
    assert src.id == "neubach_rat"
    assert src.format == "ical"
    assert src.lane == "direct"
    assert src.every == "3h"
    assert src.rank == 2
    assert src.feeds == ("alles", "rathaus")
    assert src.default_category == "rathaus"
    assert src.terms_info.read_on == date(2026, 12, 25)
    assert src.quirks.ignore_end is True
    assert src.quirks.midnight_is_untimed is True
    assert src.quirks.refusal_texts == ("Zu viele Zugriffe aus Ihrem Netzwerk",)
    assert src.original.public is True
    assert src.licence is None  # "none stated" maps to NULL in core.source
    assert src.title == src.name
    assert src.publisher == src.name
    assert "2026-12-25" in (src.terms or "")


def test_per_item_licence_maps_to_none_for_core_source(tmp_path: Path) -> None:
    """Per-item licences carry no single source-level SPDX identifier in core.source.licence."""
    src_path = tmp_path / "neubach_tourismus.toml"
    text = _valid_source_toml(source_id="neubach_tourismus").replace(
        'licence = "none stated"', 'licence = "per-item"'
    )
    src_path.write_text(text, encoding="utf-8")

    src = load_calendar_source_file(src_path)
    assert src.terms_info.licence == "per-item"
    assert src.licence is None


@pytest.mark.parametrize(
    ("case_name", "kwargs", "expected_fragment"),
    [
        ("unknown_top_field", {"extra_top": 'mystery = "yes"'}, "mystery"),
        ("unknown_format", {"fmt": "webcal_magic"}, "format"),
        ("unknown_terms_field", {"extra_terms": 'extra_key = "x"'}, "terms.extra_key"),
        ("unknown_quirks_field", {"extra_quirks": "magic_flag = true"}, "quirks.magic_flag"),
        ("unknown_original_field", {"extra_original": "leak = true"}, "original.leak"),
        (
            "rss_section_on_non_rss",
            {"fmt": "ical", "rss_block": '[rss]\ntitle_pattern = ".*"'},
            "rss",
        ),
        (
            "public_without_hand_check",
            {"public": True, "checked_line": ""},
            "original.checked_by_hand_on",
        ),
        (
            "invalid_rank_bool",
            {"extra_top": ""},
            "",
        ),
        (
            "prose_terms_licence",
            {"extra_top": ""},
            "terms.licence",
        ),
        (
            "empty_feeds_list",
            {"extra_top": ""},
            "feeds",
        ),
        (
            "id_differs_from_filename",
            {"source_id": "different_id"},
            "id",
        ),
    ],
)
def test_invalid_source_declaration_fails_naming_file(
    tmp_path: Path,
    case_name: str,
    kwargs: dict[str, object],
    expected_fragment: str,
) -> None:
    """Every unknown field, unknown format or invalid value raises InstanceConfigError naming the file."""
    src_path = tmp_path / f"{case_name}.toml"
    merged_kwargs = {"source_id": case_name, **kwargs}
    text = _valid_source_toml(**merged_kwargs)  # type: ignore[arg-type]
    if case_name == "invalid_rank_bool":
        text = text.replace("rank = 2", "rank = true")
        expected_fragment = "rank"
    elif case_name == "prose_terms_licence":
        text = text.replace('licence = "none stated"', 'licence = "free for everyone"')
    elif case_name == "empty_feeds_list":
        text = text.replace('feeds = ["alles", "rathaus"]', "feeds = []")
    src_path.write_text(text, encoding="utf-8")

    with pytest.raises(InstanceConfigError) as exc_info:
        load_calendar_source_file(src_path)

    msg = str(exc_info.value)
    assert str(src_path) in msg
    assert expected_fragment in msg


def test_load_all_calendar_sources_resolves_by_id_and_rejects_mismatched_filename(
    tmp_path: Path,
) -> None:
    """Valid <id>.toml resolves by id; a file whose id differs from its stem fails naming the file."""
    sources_dir = tmp_path / "calendar" / "sources"
    sources_dir.mkdir(parents=True)
    (sources_dir / "rat.toml").write_text(_valid_source_toml(source_id="rat"), encoding="utf-8")

    single = load_calendar_source(tmp_path, "rat")
    assert single.id == "rat"
    assert set(load_all_calendar_sources(tmp_path)) == {"rat"}

    mismatch = sources_dir / "other_name.toml"
    mismatch.write_text(_valid_source_toml(source_id="other_rat"), encoding="utf-8")
    with pytest.raises(InstanceConfigError, match=r"other_name\.toml"):
        load_all_calendar_sources(tmp_path)


def test_council_refusal_text_turns_http_200_html_into_held_refusal(
    tmp_path: Path,
    make_termine_db: Any,
    termine_helpers: Any,
) -> None:
    """HTTP 200 HTML containing the council refusal text becomes state='refused' and holds load."""
    src_path = tmp_path / "neubach_rat.toml"
    src_path.write_text(_valid_source_toml(public=True), encoding="utf-8")
    source = load_calendar_source_file(src_path)

    db = make_termine_db()
    t1 = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
    good = termine_helpers.make_reading(
        [
            termine_helpers.make_record(
                "ALLRIS-Sitzung-101",
                "Hauptausschuss",
                termine_helpers.berlin_dt(2027, 1, 21, 18, 0),
            )
        ],
        fetched_at=t1,
    )
    first_report = load_reading_json(db, reading_to_json(good), source=source)  # type: ignore[arg-type]
    assert first_report.held is False
    before = db.snapshot_tables()

    html_200 = (
        "<!DOCTYPE html><html><body><p>Zu viele Zugriffe aus Ihrem Netzwerk. "
        "Bitte versuchen Sie es später erneut.</p></body></html>"
    ).encode()
    t2 = datetime(2026, 12, 25, 15, 0, tzinfo=UTC)
    refused_reading = read_bytes(
        html_200,
        fetch={
            "fetched_at": t2,
            "address": source.address,
            "sha256": hashlib.sha256(html_200).hexdigest(),
            "state": "ok",
        },
        fmt=source.format,
        options=source.to_read_options(),
    )
    assert refused_reading.state == "refused"

    second_report = load_reading_json(
        db,  # type: ignore[arg-type]
        reading_to_json(refused_reading),
        source=source,
        http_status=200,
    )
    assert second_report.held is True
    assert second_report.state == "refused"
    assert any(f.code == "reading_refused" for f in second_report.findings)
    assert db.snapshot_tables() == before


def test_third_public_original_source_is_detected(tmp_path: Path) -> None:
    """find_unexpected_public_originals passes for allowed sources and flags any third one."""
    sources_dir = tmp_path / "calendar" / "sources"
    sources_dir.mkdir(parents=True)
    allowed = frozenset({"rat_a", "rat_b"})
    for sid in ("rat_a", "rat_b"):
        (sources_dir / f"{sid}.toml").write_text(
            _valid_source_toml(source_id=sid, public=True),
            encoding="utf-8",
        )
    (sources_dir / "club_c.toml").write_text(
        _valid_source_toml(source_id="club_c", public=False),
        encoding="utf-8",
    )
    assert (
        find_unexpected_public_originals(load_all_calendar_sources(tmp_path), allowed_ids=allowed)
        == ()
    )

    (sources_dir / "club_c.toml").write_text(
        _valid_source_toml(source_id="club_c", public=True),
        encoding="utf-8",
    )
    assert find_unexpected_public_originals(
        load_all_calendar_sources(tmp_path), allowed_ids=allowed
    ) == ("club_c",)


def test_termine_package_never_calls_or_imports_raw_reader_functions() -> None:
    """Requirement 13: packages/termine/src never imports or calls read_file or read_bytes."""
    src_root = Path(__file__).resolve().parents[2] / "src" / "termine"
    forbidden = {"read_file", "read_bytes"}
    offenders: list[str] = []

    for py_file in sorted(src_root.rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    if alias.name in forbidden:
                        offenders.append(f"{py_file.name}:{node.lineno} imports {alias.name}")
            elif isinstance(node, ast.Name) and node.id in forbidden:
                offenders.append(f"{py_file.name}:{node.lineno} references {node.id}")
            elif isinstance(node, ast.Attribute) and node.attr in forbidden:
                offenders.append(f"{py_file.name}:{node.lineno} accesses .{node.attr}")

    assert offenders == [], f"Raw reader functions forbidden in packages/termine/src: {offenders}"
