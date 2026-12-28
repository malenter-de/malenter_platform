"""RSS 2.0 reader with hardened XML parsing and optional title date pattern."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from email.utils import parsedate_to_datetime
from xml.etree import ElementTree as ET
from xml.parsers import expat
from zoneinfo import ZoneInfo

from event_feeds.errors import OptionsError, UnsafeXmlError
from event_feeds.models import EventRecord, EventTime, LocalDateTime, Note, Quirks, State, Status
from event_feeds.normalize import (
    apply_title_quirks,
    clean_categories,
    clean_source_key,
    clean_text_field,
    clean_url,
    collapse_whitespace,
    compute_calendar_state,
    finalize_records,
    make_fallback_key,
    sanitize_surrogates,
)
from event_feeds.text_clean import clean_event_text
from event_feeds.times import anchor_wall_time, convert_datetime

_DMY_DATE_RE = re.compile(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})$")
_YMD_DATE_RE = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$")
_HM_TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$")


class _HtmlDocumentError(Exception):
    """Internal sentinel when an HTML or XHTML document is fed to the RSS reader."""


def parse_safe_xml(data: bytes) -> ET.Element | None:
    """Parse XML bytes forbidding external entities and entity expansion.

    Any HTML/XHTML DOCTYPE without an internal subset is returned as ``None``
    so the caller applies ``empty_page_text`` or ``not_a_calendar`` (F7).

    Raises:
        UnsafeXmlError: When internal DTD subsets, non-HTML DOCTYPEs, entity
            declarations, or external entity references appear.
    """
    builder = ET.TreeBuilder()
    parser = expat.ParserCreate(namespace_separator=" ")
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)

    def _forbid_entity(*_args: object) -> None:
        raise UnsafeXmlError("XML entity declarations are forbidden")

    def _forbid_external(*_args: object) -> int:
        raise UnsafeXmlError("XML external entity references are forbidden")

    def _check_doctype(
        doctype_name: str,
        system_id: str | None,
        public_id: str | None,
        has_internal_subset: bool,
    ) -> None:
        if doctype_name.lower() == "html" and not has_internal_subset:
            raise _HtmlDocumentError
        if system_id is not None or public_id is not None:
            raise UnsafeXmlError("XML external DTD declarations are forbidden")
        if not has_internal_subset:
            raise UnsafeXmlError("XML DOCTYPE declarations are forbidden")

    parser.StartDoctypeDeclHandler = _check_doctype
    parser.EntityDeclHandler = _forbid_entity
    parser.UnparsedEntityDeclHandler = _forbid_entity
    parser.NotationDeclHandler = _forbid_entity
    parser.ExternalEntityRefHandler = _forbid_external
    parser.StartElementHandler = builder.start
    parser.EndElementHandler = builder.end
    parser.CharacterDataHandler = builder.data

    try:
        parser.Parse(data, True)
    except UnsafeXmlError:
        raise
    except _HtmlDocumentError:
        return None
    except expat.ExpatError, RecursionError, LookupError:
        return None

    return builder.close()


_ATOM_LINK_TAG = "http://www.w3.org/2005/Atom link"


def _is_plain_tag(tag: str, name: str) -> bool:
    """Match an un-namespaced RSS 2.0 core tag so namespaced elements never shadow it (L5)."""
    return " " not in tag and "}" not in tag and tag.lower() == name


def _child_text(parent: ET.Element, name: str) -> str | None:
    for child in parent:
        if _is_plain_tag(child.tag, name):
            return child.text
    return None


def _children_texts(parent: ET.Element, name: str) -> list[str]:
    out: list[str] = []
    for child in parent:
        if _is_plain_tag(child.tag, name) and child.text:
            out.append(child.text)
    return out


def _parse_date_token(token: str) -> date | None:
    cleaned = token.strip()
    m_dmy = _DMY_DATE_RE.fullmatch(cleaned)
    if m_dmy:
        try:
            return date(int(m_dmy.group(3)), int(m_dmy.group(2)), int(m_dmy.group(1)))
        except ValueError:
            return None
    m_ymd = _YMD_DATE_RE.fullmatch(cleaned)
    if m_ymd:
        try:
            return date(int(m_ymd.group(1)), int(m_ymd.group(2)), int(m_ymd.group(3)))
        except ValueError:
            return None
    return None


def _parse_hm(token: str) -> tuple[int, int, int] | None:
    m = _HM_TIME_RE.fullmatch(token.strip())
    if m is None:
        return None
    hour, minute, second = int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)
    if not (0 <= hour <= 23 and 0 <= minute <= 59 and 0 <= second <= 59):
        return None
    return hour, minute, second


def _extract_from_title_pattern(
    title: str,
    pattern: re.Pattern[str],
    *,
    target_zone: ZoneInfo,
    ignore_end: bool,
    record_idx: int,
    notes: list[Note],
    country: str = "DE",
) -> tuple[EventTime | None, EventTime | None, str, str | None]:
    match = pattern.search(title)
    if match is None:
        notes.append(Note(code="date_pattern_no_match", record=record_idx, field="title"))
        return None, None, title, None

    groups = match.groupdict()
    start_date: date | None = None
    if groups.get("date"):
        start_date = _parse_date_token(groups["date"])
    elif groups.get("year") and groups.get("month") and groups.get("day"):
        try:
            start_date = date(int(groups["year"]), int(groups["month"]), int(groups["day"]))
        except ValueError:
            start_date = None

    if start_date is None:
        notes.append(Note(code="invalid_start", record=record_idx, field="start"))
        return None, None, title, None

    start_hm: tuple[int, int, int] | None = None
    if groups.get("start_time"):
        start_hm = _parse_hm(groups["start_time"])
        if start_hm is None:
            notes.append(Note(code="invalid_start", record=record_idx, field="start"))
            return None, None, title, None
    elif groups.get("start_hour") and groups.get("start_minute"):
        start_hm = _parse_hm(f"{groups['start_hour']}:{groups['start_minute']}")
        if start_hm is None:
            notes.append(Note(code="invalid_start", record=record_idx, field="start"))
            return None, None, title, None

    start: EventTime | None
    if start_hm is not None:
        naive_start = datetime(
            start_date.year,
            start_date.month,
            start_date.day,
            start_hm[0],
            start_hm[1],
            start_hm[2],
        )
        start = anchor_wall_time(
            naive_start, target_zone, record_idx=record_idx, field="start", notes=notes
        )
        if start is None:
            return None, None, title, None
    else:
        start = start_date

    end: EventTime | None = None
    if not ignore_end:
        end_date: date | None = start_date
        if groups.get("end_date"):
            parsed_end_date = _parse_date_token(groups["end_date"])
            if parsed_end_date is None:
                notes.append(Note(code="invalid_end", record=record_idx, field="end"))
                end_date = None
            else:
                end_date = parsed_end_date

        end_hm: tuple[int, int, int] | None = None
        has_end_time = False
        if groups.get("end_time"):
            has_end_time = True
            end_hm = _parse_hm(groups["end_time"])
            if end_hm is None:
                notes.append(Note(code="invalid_end", record=record_idx, field="end"))
        elif groups.get("end_hour") and groups.get("end_minute"):
            has_end_time = True
            end_hm = _parse_hm(f"{groups['end_hour']}:{groups['end_minute']}")
            if end_hm is None:
                notes.append(Note(code="invalid_end", record=record_idx, field="end"))

        if end_date is not None:
            if end_hm is not None:
                naive_end = datetime(
                    end_date.year,
                    end_date.month,
                    end_date.day,
                    end_hm[0],
                    end_hm[1],
                    end_hm[2],
                )
                end = anchor_wall_time(
                    naive_end, target_zone, record_idx=record_idx, field="end", notes=notes
                )
                if (
                    isinstance(start, LocalDateTime)
                    and isinstance(end, LocalDateTime)
                    and end.at < start.at
                ):
                    if not groups.get("end_date"):
                        next_day = start_date + timedelta(days=1)
                        rolled = anchor_wall_time(
                            datetime(
                                next_day.year,
                                next_day.month,
                                next_day.day,
                                end_hm[0],
                                end_hm[1],
                                end_hm[2],
                            ),
                            target_zone,
                            record_idx=record_idx,
                            field="end",
                            notes=notes,
                        )
                        if rolled is not None and (
                            timedelta(0)
                            <= rolled.at.astimezone(UTC) - start.at.astimezone(UTC)
                            <= timedelta(hours=12)
                        ):
                            end = rolled
                        else:
                            end = None
                            notes.append(Note(code="invalid_end", record=record_idx, field="end"))
                    else:
                        end = None
                        notes.append(Note(code="invalid_end", record=record_idx, field="end"))
            elif not has_end_time and groups.get("end_date"):
                if isinstance(start, date) and not isinstance(start, datetime) and end_date < start:
                    notes.append(Note(code="invalid_end", record=record_idx, field="end"))
                else:
                    end = end_date

    effective_title = collapse_whitespace(groups["title"]) if groups.get("title") else title
    effective_location = (
        clean_text_field(
            groups["location"],
            record_idx=record_idx,
            field="location_text",
            notes=notes,
            country=country,
        )
        if groups.get("location")
        else None
    )
    return start, end, effective_title or title, effective_location


def _parse_rss_item(
    item: ET.Element,
    *,
    idx: int,
    compiled_pattern: re.Pattern[str] | None,
    target_zone: ZoneInfo,
    quirks: Quirks,
    notes: list[Note],
    country: str = "DE",
) -> tuple[EventRecord | None, bool]:
    raw_title_val = _child_text(item, "title")
    start: EventTime | None = None
    end: EventTime | None = None
    location_text: str | None = None
    final_status: Status = "unstated"

    if compiled_pattern is not None:
        if raw_title_val is None:
            notes.append(Note(code="missing_title", record=idx, field="title"))
            return None, False
        safe_raw = sanitize_surrogates(raw_title_val, record_idx=idx, field="title", notes=notes)
        collapsed_raw = collapse_whitespace(safe_raw)
        if collapsed_raw is None:
            notes.append(Note(code="missing_title", record=idx, field="title"))
            return None, False

        pattern_input = collapsed_raw
        # A cancelled prefix goes first, or a leading group of the pattern takes it in.
        cf = pattern_input.casefold()
        for prefix in quirks.cancelled_prefixes:
            if prefix and cf.startswith(prefix.casefold()):
                stripped = collapse_whitespace(pattern_input[len(prefix) :])
                if stripped and compiled_pattern.search(stripped) is not None:
                    notes.append(Note(code="cancelled_prefix_stripped", record=idx, field="title"))
                    final_status = "cancelled"
                    pattern_input = stripped
                    break

        start, end, extracted_title, location_text = _extract_from_title_pattern(
            pattern_input,
            compiled_pattern,
            target_zone=target_zone,
            ignore_end=quirks.ignore_end,
            record_idx=idx,
            notes=notes,
            country=country,
        )
        if start is None:
            return None, False

        title, final_status, skipped = apply_title_quirks(
            extracted_title,
            status=final_status,
            quirks=quirks,
            record_idx=idx,
            notes=notes,
            country=country,
        )
        if skipped:
            return None, True
        if title is None:
            return None, False
    else:
        title, final_status, skipped = apply_title_quirks(
            raw_title_val,
            status="unstated",
            quirks=quirks,
            record_idx=idx,
            notes=notes,
            country=country,
        )
        if skipped:
            return None, True
        if title is None:
            return None, False

        raw_pub = collapse_whitespace(_child_text(item, "pubdate"))
        if raw_pub is None:
            notes.append(Note(code="missing_start", record=idx, field="start"))
            return None, False
        try:
            parsed_dt = parsedate_to_datetime(raw_pub)
        except TypeError, ValueError:
            notes.append(Note(code="invalid_start", record=idx, field="start"))
            return None, False
        named_zone: str | None = None
        if parsed_dt.tzinfo is None:
            tokens = raw_pub.split()
            if tokens:
                tail = tokens[-1]
                if tail in {"-0000", "+0000"}:
                    named_zone = "UTC"
                elif not _HM_TIME_RE.fullmatch(tail) and not tail.isdigit():
                    named_zone = tail
        start = convert_datetime(
            parsed_dt,
            named_zone=named_zone,
            target_zone=target_zone,
            utc_is_local=quirks.utc_is_local,
            record_idx=idx,
            field="start",
            notes=notes,
        )
        if start is None:
            return None, False

    raw_guid = _child_text(item, "guid")
    guid = clean_source_key(
        raw_guid, allow_uid_at_host=False, record_idx=idx, notes=notes, country=country
    )
    key = guid if guid is not None else make_fallback_key(title, start)
    url = clean_url(_child_text(item, "link"), record_idx=idx, notes=notes, country=country)
    categories = clean_categories(
        _children_texts(item, "category"), record_idx=idx, notes=notes, country=country
    )
    text = clean_event_text(
        _child_text(item, "description"),
        record_idx=idx,
        notes=notes,
        country=country,
        is_html=True,
    )

    return (
        EventRecord(
            key=key,
            event_key=key,
            title=title,
            start=start,
            end=end,
            location_text=location_text,
            url=url,
            categories_text=categories,
            rule=None,
            dates=(),
            exdates=(),
            recurrence_id=None,
            status=final_status,
            licence=None,
            text=text,
        ),
        False,
    )


def parse_rss(
    data: bytes,
    *,
    target_zone: ZoneInfo,
    quirks: Quirks,
    title_pattern: str | None = None,
    country: str = "DE",
) -> tuple[State, bool, tuple[EventRecord, ...], tuple[Note, ...]]:
    """Parse RSS 2.0 XML bytes into ``(state, complete, records, notes)``."""
    compiled_pattern: re.Pattern[str] | None = None
    if title_pattern is not None:
        try:
            compiled_pattern = re.compile(title_pattern)
        except re.error:
            raise OptionsError("rss_title_pattern is not a valid regular expression") from None

    root = parse_safe_xml(data)
    if root is None or not _is_plain_tag(root.tag, "rss"):
        return "not_a_calendar", True, (), ()

    channel = next((child for child in root if _is_plain_tag(child.tag, "channel")), None)
    if channel is None:
        return "not_a_calendar", True, (), ()

    items = [child for child in channel if _is_plain_tag(child.tag, "item")]
    indexed_records: list[tuple[int, EventRecord]] = []
    notes: list[Note] = []
    skipped_by_quirk = 0

    for idx, item in enumerate(items):
        try:
            record, skipped = _parse_rss_item(
                item,
                idx=idx,
                compiled_pattern=compiled_pattern,
                target_zone=target_zone,
                quirks=quirks,
                notes=notes,
                country=country,
            )
        except Exception:
            notes.append(Note(code="event_skipped_invalid", record=idx, field="event"))
            continue
        if skipped:
            skipped_by_quirk += 1
        elif record is not None:
            indexed_records.append((idx, record))

    final_records, final_notes = finalize_records(indexed_records, notes)
    state = compute_calendar_state(
        final_records,
        raw_event_count=len(items),
        skipped_by_quirk_count=skipped_by_quirk,
    )
    has_next_page = any(
        child.tag == _ATOM_LINK_TAG and (child.get("rel") or "").strip().lower() == "next"
        for child in channel
    )
    return state, not has_next_page, final_records, final_notes
