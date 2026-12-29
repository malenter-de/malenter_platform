"""Top-level pure readers ``read_bytes`` and ``read_file``."""

from __future__ import annotations

import hashlib
import logging
import warnings
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, time
from pathlib import Path
from typing import cast
from zoneinfo import ZoneInfo

from event_feeds.destination_one import parse_destination_one
from event_feeds.errors import (
    EventFeedsError,
    HashMismatchError,
    OptionsError,
    SizeLimitError,
    UnsupportedFormatError,
)
from event_feeds.ical import parse_ical
from event_feeds.jsonld import parse_jsonld
from event_feeds.models import (
    DEFAULT_MAX_BYTES,
    VALID_FETCH_STATES,
    VALID_FORMATS,
    EventRecord,
    FetchMeta,
    FetchState,
    LocalDateTime,
    Quirks,
    Reading,
    ReadOptions,
    State,
    reading_from_json,
    reading_to_json,
)
from event_feeds.normalize import decode_for_scan, has_empty_marker, has_refusal_marker
from event_feeds.rss import parse_rss
from event_feeds.tribe import parse_tribe

_ALLOWED_FETCH_KEYS = frozenset({"fetched_at", "address", "sha256", "state", "fetch_state"})
_ALLOWED_OPTION_KEYS = frozenset(
    {"zone", "country", "quirks", "rss_title_pattern", "rss", "max_bytes"}
)
_LIBRARY_LOGGER_PREFIXES: tuple[str, ...] = ("icalendar", "bs4")
_ALLOWED_QUIRK_KEYS = frozenset(
    {
        "utc_is_local",
        "ignore_end",
        "midnight_is_untimed",
        "empty_page_text",
        "refusal_texts",
        "skip_titles",
        "cancelled_prefixes",
    }
)


def _normalize_str_tuple(raw: object, name: str) -> tuple[str, ...]:
    if raw is None:
        return ()
    if isinstance(raw, (list, tuple)) and all(isinstance(x, str) for x in raw):
        return tuple(raw)
    raise OptionsError(f"{name} must be a sequence of strings")


def _coerce_quirks(raw: Mapping[str, object] | Quirks | None) -> Quirks:
    if raw is None:
        return Quirks()
    if isinstance(raw, Quirks):
        return raw
    if not isinstance(raw, Mapping):
        raise OptionsError("quirks must be a mapping or Quirks instance")
    unknown = set(raw.keys()) - _ALLOWED_QUIRK_KEYS
    if unknown:
        raise OptionsError("quirks contains unknown option keys")
    return Quirks(
        utc_is_local=cast(bool, raw.get("utc_is_local", False)),
        ignore_end=cast(bool, raw.get("ignore_end", False)),
        midnight_is_untimed=cast(bool, raw.get("midnight_is_untimed", False)),
        empty_page_text=cast(str, raw.get("empty_page_text", "")),
        refusal_texts=_normalize_str_tuple(raw.get("refusal_texts"), "quirks.refusal_texts"),
        skip_titles=_normalize_str_tuple(raw.get("skip_titles"), "quirks.skip_titles"),
        cancelled_prefixes=_normalize_str_tuple(
            raw.get("cancelled_prefixes"), "quirks.cancelled_prefixes"
        ),
    )


def _coerce_fetch(raw: Mapping[str, object] | FetchMeta) -> FetchMeta:
    if isinstance(raw, FetchMeta):
        return raw
    if not isinstance(raw, Mapping):
        raise OptionsError("fetch must be a mapping or FetchMeta instance")
    unknown = set(raw.keys()) - _ALLOWED_FETCH_KEYS
    if unknown:
        raise OptionsError("fetch contains unknown keys")
    raw_fetched_at = raw.get("fetched_at")
    if isinstance(raw_fetched_at, datetime):
        fetched_at = raw_fetched_at
    elif isinstance(raw_fetched_at, str):
        candidate = (
            raw_fetched_at[:-1] + "+00:00"
            if raw_fetched_at.endswith(("Z", "z"))
            else raw_fetched_at
        )
        try:
            fetched_at = datetime.fromisoformat(candidate)
        except ValueError:
            raise OptionsError("fetch.fetched_at is not a valid ISO 8601 datetime") from None
    else:
        raise OptionsError("fetch.fetched_at is required")

    address = raw.get("address")
    if not isinstance(address, str):
        raise OptionsError("fetch.address must be a string")

    sha256 = raw.get("sha256")
    if sha256 is not None and not isinstance(sha256, str):
        raise OptionsError("fetch.sha256 must be a string or null")

    raw_state = raw.get("fetch_state", raw.get("state", "ok"))
    if not isinstance(raw_state, str) or raw_state not in VALID_FETCH_STATES:
        raise OptionsError("fetch.state must be ok, refused, or unreachable")

    return FetchMeta(
        fetched_at=fetched_at,
        address=address,
        sha256=sha256,
        fetch_state=cast(FetchState, raw_state),
    )


def _coerce_options(raw: Mapping[str, object] | ReadOptions | None) -> ReadOptions:
    if raw is None:
        return ReadOptions()
    if isinstance(raw, ReadOptions):
        return raw
    if not isinstance(raw, Mapping):
        raise OptionsError("options must be a mapping or ReadOptions instance")
    unknown = set(raw.keys()) - _ALLOWED_OPTION_KEYS
    if unknown:
        raise OptionsError("options contains unknown keys")

    zone = raw.get("zone", "Europe/Berlin")
    if not isinstance(zone, str):
        raise OptionsError("options.zone must be a string")

    raw_country = raw.get("country", "DE")
    if not isinstance(raw_country, str):
        raise OptionsError("options.country must be a string")
    country = raw_country.strip().upper()

    raw_quirks = raw.get("quirks")
    if raw_quirks is not None and not isinstance(raw_quirks, (Mapping, Quirks)):
        raise OptionsError("options.quirks must be a mapping or Quirks instance")
    quirks = _coerce_quirks(raw_quirks)

    rss_pattern = raw.get("rss_title_pattern")
    rss_section = raw.get("rss")
    if rss_section is not None:
        if not isinstance(rss_section, Mapping):
            raise OptionsError("options.rss must be a mapping")
        if set(rss_section.keys()) - {"title_pattern"}:
            raise OptionsError("options.rss contains unknown keys")
        if rss_pattern is None and "title_pattern" in rss_section:
            rss_pattern = rss_section["title_pattern"]
    if rss_pattern is not None and not isinstance(rss_pattern, str):
        raise OptionsError("options.rss_title_pattern must be a string or null")

    max_bytes = raw.get("max_bytes", DEFAULT_MAX_BYTES)
    if not isinstance(max_bytes, int) or isinstance(max_bytes, bool):
        raise OptionsError("options.max_bytes must be an integer")

    return ReadOptions(
        zone=zone,
        country=country,
        quirks=quirks,
        rss_title_pattern=rss_pattern,
        max_bytes=max_bytes,
    )


@contextmanager
def _silence_library_output() -> Generator[None]:
    """Suppress warnings and library logging while reading untrusted inputs."""
    logger_names = list(_LIBRARY_LOGGER_PREFIXES)
    for name, obj in list(logging.Logger.manager.loggerDict.items()):
        if isinstance(obj, logging.Logger) and any(
            name.startswith(f"{prefix}.") for prefix in _LIBRARY_LOGGER_PREFIXES
        ):
            logger_names.append(name)

    saved: list[tuple[logging.Logger, list[logging.Handler], bool, bool]] = []
    null_handler = logging.NullHandler()
    for name in logger_names:
        logger = logging.getLogger(name)
        saved.append((logger, list(logger.handlers), logger.propagate, logger.disabled))
        logger.handlers = [null_handler]
        logger.propagate = False
        logger.disabled = True

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            yield
    finally:
        for logger, handlers, propagate, disabled in saved:
            logger.handlers = handlers
            logger.propagate = propagate
            logger.disabled = disabled


def _validate_format(fmt: str) -> None:
    if not isinstance(fmt, str):
        raise UnsupportedFormatError("format must be a string")
    if fmt == "page":
        raise UnsupportedFormatError("format 'page' is not read by event_feeds")
    if fmt not in VALID_FORMATS:
        raise UnsupportedFormatError("unsupported calendar format")


def _midnight_as_untimed(record: EventRecord) -> EventRecord:
    """Give a single event that starts at 0:00 a date alone, with no end time.

    A series keeps its times: its rule, exceptions and overrides are matched by them.
    """
    start = record.start
    if (
        not isinstance(start, LocalDateTime)
        or start.at.time() != time(0, 0)
        or record.rule is not None
        or record.dates
        or record.exdates
        or record.recurrence_id is not None
    ):
        return record
    end = None if isinstance(record.end, LocalDateTime) else record.end
    return replace(record, start=start.at.date(), end=end)


def read_bytes(
    data: bytes | None,
    *,
    fetch: FetchMeta | Mapping[str, object],
    fmt: str,
    options: ReadOptions | Mapping[str, object] | None = None,
) -> Reading:
    """Read calendar bytes into a lossless ``Reading``.

    A ``refused`` or ``unreachable`` fetch returns that state immediately
    without inspecting ``data``. A ``sha256`` mismatch raises
    ``HashMismatchError``. An input exceeding ``options.max_bytes`` raises
    ``SizeLimitError`` before parsing.
    """
    fetch_meta = _coerce_fetch(fetch)
    read_options = _coerce_options(options)
    _validate_format(fmt)

    if fetch_meta.fetch_state in ("refused", "unreachable"):
        normalized_sha = (
            fetch_meta.sha256.lower()
            if fetch_meta.sha256 is not None and fetch_meta.sha256.strip()
            else None
        )
        return Reading(
            fetched_at=fetch_meta.fetched_at,
            address=fetch_meta.address,
            sha256=normalized_sha,
            state=fetch_meta.fetch_state,
            complete=True,
            records=(),
            notes=(),
        )

    if data is None or not isinstance(data, bytes):
        raise OptionsError("bytes data is required when fetch state is ok")

    if len(data) > read_options.max_bytes:
        raise SizeLimitError("input exceeds maximum byte limit")

    actual_sha256 = hashlib.sha256(data).hexdigest()
    expected_sha256 = fetch_meta.sha256.lower() if fetch_meta.sha256 is not None else None
    if expected_sha256 is None or actual_sha256 != expected_sha256:
        raise HashMismatchError("input bytes do not match declared sha256")

    quirks = read_options.quirks
    scan_text = decode_for_scan(data)

    # Refusal markers take precedence over everything in every format, jsonld included.
    if has_refusal_marker(scan_text, quirks):
        return Reading(
            fetched_at=fetch_meta.fetched_at,
            address=fetch_meta.address,
            sha256=actual_sha256,
            state="refused",
            complete=True,
            records=(),
            notes=(),
        )

    target_zone = ZoneInfo(read_options.zone)
    country = read_options.country

    try:
        with _silence_library_output():
            if fmt == "ical":
                raw_state, complete, records, notes = parse_ical(
                    data, target_zone=target_zone, quirks=quirks, country=country
                )
            elif fmt == "rss":
                raw_state, complete, records, notes = parse_rss(
                    data,
                    target_zone=target_zone,
                    quirks=quirks,
                    title_pattern=read_options.rss_title_pattern,
                    country=country,
                )
            elif fmt == "tribe":
                raw_state, complete, records, notes = parse_tribe(
                    data, target_zone=target_zone, quirks=quirks, country=country
                )
            elif fmt == "destination_one":
                raw_state, complete, records, notes = parse_destination_one(
                    data, target_zone=target_zone, quirks=quirks, country=country
                )
            else:
                raw_state, complete, records, notes = parse_jsonld(
                    data, target_zone=target_zone, quirks=quirks, country=country
                )
    except EventFeedsError:
        raise
    except Exception:
        raise EventFeedsError("unexpected error while reading calendar file") from None

    final_state: State = raw_state
    if final_state == "not_a_calendar" and has_empty_marker(scan_text, quirks):
        final_state = "empty"
    if quirks.midnight_is_untimed:
        records = tuple(_midnight_as_untimed(record) for record in records)

    return Reading(
        fetched_at=fetch_meta.fetched_at,
        address=fetch_meta.address,
        sha256=actual_sha256,
        state=final_state,
        complete=complete,
        records=records,
        notes=notes,
    )


def read_file(
    path: str | Path | None,
    fetch: Mapping[str, object] | FetchMeta,
    fmt: str,
    options: Mapping[str, object] | ReadOptions | None = None,
) -> str:
    """Read one local file using plain-value arguments and return validated JSON.

    Uses no network, no environment variables, writes nothing, and validates
    the produced JSON against ``Reading`` types before returning.
    """
    fetch_meta = _coerce_fetch(fetch)
    read_options = _coerce_options(options)
    _validate_format(fmt)

    if fetch_meta.fetch_state in ("refused", "unreachable"):
        reading = read_bytes(None, fetch=fetch_meta, fmt=fmt, options=read_options)
        payload = reading_to_json(reading)
        reading_from_json(payload)
        return payload

    if path is None:
        raise OptionsError("file path is required when fetch state is ok")
    file_path = Path(path)

    stat_size = file_path.stat().st_size
    if stat_size > read_options.max_bytes:
        raise SizeLimitError("input exceeds maximum byte limit")

    with file_path.open("rb") as fh:
        data = fh.read(read_options.max_bytes + 1)
    if len(data) > read_options.max_bytes:
        raise SizeLimitError("input exceeds maximum byte limit")

    reading = read_bytes(data, fetch=fetch_meta, fmt=fmt, options=read_options)
    payload = reading_to_json(reading)
    reading_from_json(payload)
    return payload
