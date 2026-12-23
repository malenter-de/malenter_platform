"""Find the documents a public website offers, and what changed since last time.

A source is described by a TOML file (an instance's ``sources/<id>.toml``),
never by code: which pages to read, which paged listings to follow, which file
addresses to try before any page links them, which words or filename patterns
mark a document as relevant, or — when a source cannot be watched automatically
— why and in which month a person checks it. This module knows no website and
no municipality.

Three ways in for watched sources, so that a document is found whichever way it
is published:

- **pages**: every matching file linked on them is a candidate. A page that
  cannot be fetched or yields zero matching links is an error, never "nothing
  new".
- **listings**: paged lists of entries (official notices); an entry whose title
  matches is opened, and every matching file linked on it is a candidate.
- **probes**: address patterns tried directly, for a file uploaded before a
  page links it or whose address follows a year rule.

Every known file — from the source's ``[files]`` table and from the last run's
state file — is asked for its size, date and ETag with a HEAD request; nothing
is downloaded here. The state of the last run, a JSON file, is compared with
this run: new, changed, vanished and unseeded documents (or a due manual check)
are the report, together with which entry of which file records them.

Run as ``python -m malenter.discover <source.toml> --state <state.json>``.
"""

from __future__ import annotations

import argparse
import calendar
import dataclasses
import json
import re
import sys
import time
import tomllib
import unicodedata
from collections.abc import Collection, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup

YEAR = re.compile(r"(?<!\d)(20\d{2})(?!\d)")
_HTTP_NOT_FOUND = frozenset({404, 410})
_HTTP_SERVER_ERROR = 500
_MIN_MONTH = 1
_MAX_MONTH = 12
_TWO_DIGIT_YEAR_CUTOFF = 100


class SourceConfigError(ValueError):
    """Raised when a source TOML file has missing, contradictory or malformed watch config."""


class DiscoveryError(RuntimeError):
    """Raised when watching a source fails (missing page, broken layout or server error)."""


@dataclass(frozen=True)
class Listing:
    """A paged list of entries, such as official notices."""

    url: str
    entry_prefix: str
    page_suffix: str = "/seite-{n}"
    pages: int = 3


@dataclass(frozen=True)
class Probe:
    """An address pattern tried for the years around today."""

    pattern: str
    years_back: int = 0
    years_ahead: int = 1
    content_types: tuple[str, ...] = ("pdf",)


@dataclass(frozen=True)
class ManualCheck:
    """Declaration that a source cannot be watched automatically."""

    reason: str
    month: int


@dataclass(frozen=True)
class IngestTarget:
    """Where a person records a newly found or changed file."""

    file: str
    entry: str
    catalogue: str | None = None


@dataclass(frozen=True)
class Source:
    """What one source's TOML file declares."""

    id: str
    base: str
    user_agent: str
    keywords: tuple[str, ...] = ()
    kinds: tuple[tuple[str, str], ...] = ()
    pages: tuple[str, ...] = ()
    listings: tuple[Listing, ...] = ()
    probes: tuple[Probe, ...] = ()
    delay_seconds: float = 1.0
    extensions: tuple[str, ...] = (".pdf",)
    file_pattern: str | None = None
    year_pattern: str | None = None
    broad_keywords: tuple[str, ...] = ()
    exclude: tuple[str, ...] = ()
    default_kind: str = "other"
    files: tuple[tuple[str, str], ...] = ()
    manual_check: ManualCheck | None = None
    ingest: IngestTarget | None = None


@dataclass
class Document:
    """One document as the source offers it."""

    url: str
    title: str
    found_on: str
    kind: str
    year: int | None
    bytes: int | None = None
    last_modified: str | None = None
    etag: str | None = None
    withdrawn: bool = False
    archive_path: str | None = None
    fetched_at: str | None = None
    order: int | None = None
    skip_reason: str | None = None


@dataclass
class Report:
    """What changed between the last state and this run."""

    new: list[Document] = field(default_factory=list)
    changed: list[tuple[Document, Document]] = field(default_factory=list)
    vanished: list[Document] = field(default_factory=list)
    unseeded: list[Document] = field(default_factory=list)
    manual_reminder: ManualCheck | None = None
    errors: list[str] = field(default_factory=list)

    def has_findings(self) -> bool:
        """Return whether any new, changed, vanished, unseeded or manual-check item was found."""
        return bool(
            self.new or self.changed or self.vanished or self.unseeded or self.manual_reminder
        )

    def empty(self) -> bool:
        """Return whether nothing changed, no manual check is due, and no error occurred."""
        return not (self.has_findings() or self.errors)


def _require_str(mapping: Mapping[str, Any], key: str, path: Path, field_name: str) -> str:
    value = mapping.get(key)
    if not isinstance(value, str) or not value.strip():
        msg = f"{path}: field {field_name!r} must be a non-empty string"
        raise SourceConfigError(msg)
    return value.strip()


def _optional_str(mapping: Mapping[str, Any], key: str, path: Path, field_name: str) -> str | None:
    if key not in mapping:
        return None
    return _require_str(mapping, key, path, field_name)


def _optional_str_tuple(
    mapping: Mapping[str, Any], key: str, path: Path, field_name: str
) -> tuple[str, ...]:
    if key not in mapping:
        return ()
    raw_list = mapping[key]
    if not isinstance(raw_list, list):
        msg = f"{path}: field {field_name!r} must be a list of strings"
        raise SourceConfigError(msg)
    items: list[str] = []
    for index, item in enumerate(raw_list):
        if not isinstance(item, str) or not item.strip():
            msg = f"{path}: field '{field_name}[{index}]' must be a non-empty string"
            raise SourceConfigError(msg)
        items.append(item.strip())
    return tuple(items)


def _parse_manual_check(raw: Mapping[str, Any], path: Path) -> ManualCheck | None:
    if "manual_check" not in raw:
        return None
    section = raw["manual_check"]
    if not isinstance(section, Mapping):
        msg = f"{path}: [manual_check] must be a table"
        raise SourceConfigError(msg)
    reason = _require_str(section, "reason", path, "manual_check.reason")
    month = section.get("month")
    if (
        isinstance(month, bool)
        or not isinstance(month, int)
        or not (_MIN_MONTH <= month <= _MAX_MONTH)
    ):
        msg = (
            f"{path}: field 'manual_check.month' must be an integer between 1 and 12, got {month!r}"
        )
        raise SourceConfigError(msg)
    return ManualCheck(reason=reason, month=month)


def _parse_probes(raw: Mapping[str, Any], path: Path) -> tuple[Probe, ...]:
    raw_probes = raw.get("probes", [])
    if not isinstance(raw_probes, list):
        msg = f"{path}: 'probes' must be an array of tables ([[probes]])"
        raise SourceConfigError(msg)
    probes: list[Probe] = []
    for index, item in enumerate(raw_probes):
        if not isinstance(item, Mapping):
            msg = f"{path}: probes[{index}] must be a table"
            raise SourceConfigError(msg)
        pattern = _require_str(item, "pattern", path, f"probes[{index}].pattern")
        years_back = item.get("years_back", 0)
        years_ahead = item.get("years_ahead", 1)
        if isinstance(years_back, bool) or not isinstance(years_back, int):
            msg = f"{path}: probes[{index}].years_back must be an integer"
            raise SourceConfigError(msg)
        if isinstance(years_ahead, bool) or not isinstance(years_ahead, int):
            msg = f"{path}: probes[{index}].years_ahead must be an integer"
            raise SourceConfigError(msg)
        if "content_types" in item:
            raw_cts = _optional_str_tuple(
                item, "content_types", path, f"probes[{index}].content_types"
            )
            content_types = tuple(ct.lower() for ct in raw_cts)
        else:
            content_types = ("pdf",)
        probes.append(
            Probe(
                pattern=pattern,
                years_back=years_back,
                years_ahead=years_ahead,
                content_types=content_types,
            )
        )
    return tuple(probes)


def _parse_listings(raw: Mapping[str, Any], path: Path) -> tuple[Listing, ...]:
    raw_listings = raw.get("listings", [])
    if not isinstance(raw_listings, list):
        msg = f"{path}: 'listings' must be an array of tables ([[listings]])"
        raise SourceConfigError(msg)
    listings: list[Listing] = []
    for index, item in enumerate(raw_listings):
        if not isinstance(item, Mapping):
            msg = f"{path}: listings[{index}] must be a table"
            raise SourceConfigError(msg)
        listings.append(Listing(**item))
    return tuple(listings)


def _parse_ingest(raw: Mapping[str, Any], path: Path, has_files: bool) -> IngestTarget | None:
    if "ingest" not in raw:
        return None
    section = raw["ingest"]
    if not isinstance(section, Mapping):
        msg = f"{path}: [ingest] must be a table"
        raise SourceConfigError(msg)
    default_file = str(path) if has_files else str(path.with_suffix(".state.json"))
    target_file = _optional_str(section, "file", path, "ingest.file") or default_file
    entry = _require_str(section, "entry", path, "ingest.entry")
    catalogue = _optional_str(section, "catalogue", path, "ingest.catalogue")
    return IngestTarget(file=target_file, entry=entry, catalogue=catalogue)


def _compile_optional_regex(pattern: str | None, path: Path, field_name: str) -> str | None:
    if pattern is None:
        return None
    try:
        re.compile(pattern)
    except re.error as exc:
        msg = f"{path}: field {field_name!r} is not a valid regular expression: {exc}"
        raise SourceConfigError(msg) from exc
    return pattern


def load_source(path: Path) -> Source:
    """Read and validate a source's TOML file.

    Every source must declare either at least one watch mechanism (``pages``,
    ``listings``, or ``probes``) or a ``[manual_check]`` table with ``reason``
    and ``month``. A source with neither, or with both, raises
    :class:`SourceConfigError`.

    Args:
        path: The file, ``instances/<instance>/sources/<id>.toml``.

    Returns:
        The validated :class:`Source`.

    Raises:
        SourceConfigError: When required fields or watch declarations are
            missing or invalid.
    """
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        msg = f"{path}: failed to read source TOML: {exc}"
        raise SourceConfigError(msg) from exc

    source_id = _require_str(raw, "id", path, "id")
    files_raw = raw.get("files")
    files: tuple[tuple[str, str], ...] = ()
    if files_raw is not None:
        if not isinstance(files_raw, Mapping):
            msg = f"{path}: [files] must be a table"
            raise SourceConfigError(msg)
        files = tuple((str(k), normalise_url(str(v))) for k, v in files_raw.items())

    pages = _optional_str_tuple(raw, "pages", path, "pages")
    listings = _parse_listings(raw, path)
    probes = _parse_probes(raw, path)
    manual_check = _parse_manual_check(raw, path)
    ingest = _parse_ingest(raw, path, has_files=bool(files))

    has_watch = bool(pages or listings or probes)
    if not has_watch and manual_check is None:
        msg = (
            f"{path}: source {source_id!r} must declare pages, listings, or probes to watch it, "
            "or [manual_check] with reason and month"
        )
        raise SourceConfigError(msg)
    if has_watch and manual_check is not None:
        msg = (
            f"{path}: source {source_id!r} cannot declare both watch rules "
            "(pages/listings/probes) and [manual_check]"
        )
        raise SourceConfigError(msg)

    base = _optional_str(raw, "base", path, "base") or _optional_str(
        raw, "address", path, "address"
    )
    if base is None:
        msg = f"{path}: field 'base' (or 'address') is missing"
        raise SourceConfigError(msg)

    if has_watch:
        user_agent = _require_str(raw, "user_agent", path, "user_agent")
    else:
        user_agent = _optional_str(raw, "user_agent", path, "user_agent") or ""

    match_raw = raw.get("match", {})
    if not isinstance(match_raw, Mapping):
        msg = f"{path}: [match] must be a table"
        raise SourceConfigError(msg)

    keywords = tuple(
        normalise(k) for k in _optional_str_tuple(match_raw, "keywords", path, "match.keywords")
    )
    broad_keywords = tuple(
        normalise(k)
        for k in _optional_str_tuple(match_raw, "broad_keywords", path, "match.broad_keywords")
    )
    exclude = tuple(
        normalise(k) for k in _optional_str_tuple(match_raw, "exclude", path, "match.exclude")
    )
    kinds_raw = match_raw.get("kinds", {})
    if not isinstance(kinds_raw, Mapping):
        msg = f"{path}: [match.kinds] must be a table"
        raise SourceConfigError(msg)
    kinds = tuple((normalise(str(k)), str(v)) for k, v in kinds_raw.items())

    raw_extensions = _optional_str_tuple(match_raw, "extensions", path, "match.extensions")
    if raw_extensions:
        for ext in raw_extensions:
            if not ext.startswith("."):
                msg = f"{path}: match.extensions entries must start with '.', got {ext!r}"
                raise SourceConfigError(msg)
        extensions = tuple(ext.lower() for ext in raw_extensions)
    else:
        extensions = (".pdf",)

    file_pattern = _compile_optional_regex(
        _optional_str(match_raw, "file_pattern", path, "match.file_pattern"),
        path,
        "match.file_pattern",
    )
    year_pattern = _compile_optional_regex(
        _optional_str(match_raw, "year_pattern", path, "match.year_pattern"),
        path,
        "match.year_pattern",
    )
    default_kind = _optional_str(match_raw, "default_kind", path, "match.default_kind") or "other"

    if (pages or listings) and not (keywords or broad_keywords or file_pattern):
        msg = (
            f"{path}: source {source_id!r} watches pages or listings and must declare "
            "match.keywords, match.broad_keywords, or match.file_pattern"
        )
        raise SourceConfigError(msg)

    delay_seconds = raw.get("delay_seconds", 1.0)
    if isinstance(delay_seconds, bool) or not isinstance(delay_seconds, (int, float)):
        msg = f"{path}: field 'delay_seconds' must be a number"
        raise SourceConfigError(msg)

    return Source(
        id=source_id,
        base=base,
        user_agent=user_agent,
        keywords=keywords,
        kinds=kinds,
        pages=pages,
        listings=listings,
        probes=probes,
        delay_seconds=float(delay_seconds),
        extensions=extensions,
        file_pattern=file_pattern,
        year_pattern=year_pattern,
        broad_keywords=broad_keywords,
        exclude=exclude,
        default_kind=default_kind,
        files=files,
        manual_check=manual_check,
        ingest=ingest,
    )


_PCT_HEX_RE = re.compile(r"%[0-9a-fA-F]{2}")


def normalise_url(url: str) -> str:
    """Canonicalise percent-encoding (UTF-8, uppercase hex) for URL identity comparison."""
    return _PCT_HEX_RE.sub(lambda m: m.group(0).upper(), str(httpx.URL(url)))


def normalise(text: str) -> str:
    """Fold text for matching: lower case, umlauts spelled out, separators as spaces."""
    text = text.lower().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue")
    text = text.replace("ß", "ss")
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return " ".join(re.split(r"[\s_\-./]+", text))


def _extract_year(name: str, title: str, source: Source) -> int | None:
    if source.year_pattern is not None:
        for candidate in (name, f"{name} {title}"):
            match = re.search(source.year_pattern, candidate)
            if match and match.lastindex:
                raw_year = int(match.group(1))
                return 2000 + raw_year if raw_year < _TWO_DIGIT_YEAR_CUTOFF else raw_year
    years = [int(y) for y in YEAR.findall(f"{name} {title}")]
    return max(years) if years else None


def _matches_keywords(text: str, source: Source, *, exclude_text: str | None = None) -> bool:
    """Check keyword relevance; ``exclude`` vetoes only ``broad_keywords`` when set."""
    excl_target = text if exclude_text is None else exclude_text
    if source.broad_keywords:
        core_hit = bool(source.keywords) and any(kw in text for kw in source.keywords)
        if core_hit:
            return True
        broad_hit = any(kw in text for kw in source.broad_keywords)
        if not broad_hit:
            return False
        return not (source.exclude and any(word in excl_target for word in source.exclude))
    if source.exclude and any(word in excl_target for word in source.exclude):
        return False
    if source.keywords:
        return any(kw in text for kw in source.keywords)
    return True


def describe(
    url: str,
    title: str,
    source: Source,
    *,
    exclude_text: str | None = None,
) -> tuple[str, int | None] | None:
    """Return a candidate's kind and year, or None if it is not relevant.

    Args:
        url: The document's address.
        title: Its link text, or the title of the entry that links it.
        source: The source whose keywords, broad keywords, exclude words, file
            pattern and kinds apply.
        exclude_text: Optional text to check ``source.exclude`` against instead
            of the combined filename and title (used so a listing notice's
            attachment name cannot veto a matched notice).

    Returns:
        The kind (the first of the source's kinds whose word occurs, or
        ``source.default_kind``) and the extracted year, or None when excluded
        or when neither ``file_pattern`` nor keywords match.
    """
    path = unquote(urlsplit(url).path)
    name = path.rsplit("/", 1)[-1]
    text = normalise(f"{name} {title}")
    if source.file_pattern is not None:
        target = path if "/" in source.file_pattern else name
        if re.search(source.file_pattern, target) is None:
            return None
    norm_excl = None if exclude_text is None else normalise(exclude_text)
    if not _matches_keywords(text, source, exclude_text=norm_excl):
        return None
    kind = next((value for word, value in source.kinds if word in text), source.default_kind)
    return kind, _extract_year(name, title, source)


def _listing_entry_matches(entry_url: str, title: str, source: Source) -> bool:
    name = unquote(urlsplit(entry_url).path.rsplit("/", 1)[-1])
    text = normalise(f"{name} {title}")
    return _matches_keywords(text, source)


def file_links(
    html: str, page_url: str, extensions: tuple[str, ...] = (".pdf",)
) -> list[tuple[str, str]]:
    """Return every link on a page whose path ends in one of ``extensions``."""
    soup = BeautifulSoup(html, "html.parser")
    links = []
    for anchor in soup.find_all("a", href=True):
        href = str(anchor["href"])
        try:
            if not urlsplit(href).path.lower().endswith(extensions):
                continue
            url = normalise_url(urljoin(page_url, href))
        except httpx.InvalidURL, ValueError:
            # An address nobody can open: one broken link hides no other document.
            continue
        links.append((url, " ".join(anchor.get_text().split())))
    return links


def pdf_links(html: str, page_url: str) -> list[tuple[str, str]]:
    """Return every PDF link on a page as (absolute address, link text)."""
    return file_links(html, page_url, (".pdf",))


def entry_links(html: str, page_url: str, prefix: str) -> list[tuple[str, str]]:
    """Return the entries of one listing page as (absolute address, title)."""
    soup = BeautifulSoup(html, "html.parser")
    entries: dict[str, str] = {}
    for anchor in soup.find_all("a", href=True):
        href = urlsplit(urljoin(page_url, str(anchor["href"])))
        if not href.path.startswith(prefix) or re.search(r"/seite-\d+$", href.path):
            continue
        address = href._replace(query="", fragment="").geturl()
        title = " ".join(anchor.get_text().split())
        if title and len(title) > len(entries.get(address, "")):
            entries[address] = title
    return list(entries.items())


class Client:
    """A polite HTTP client: one request at a time, a pause between them."""

    def __init__(self, source: Source, http: httpx.Client | None = None) -> None:
        self.source = source
        self.http = http or httpx.Client(
            headers={"User-Agent": source.user_agent},
            follow_redirects=True,
            timeout=60,
        )
        self._last = 0.0

    def _wait(self) -> None:
        pause = self.source.delay_seconds - (time.monotonic() - self._last)
        if pause > 0:
            time.sleep(pause)
        self._last = time.monotonic()

    def page(self, url: str) -> str | None:
        """Return a page's HTML, or None if the source does not serve it."""
        self._wait()
        try:
            response = self.http.get(url)
        except httpx.HTTPError as exc:
            msg = f"{self.source.id}: request failed for {url}: {exc}"
            raise DiscoveryError(msg) from exc
        return response.text if response.status_code == 200 else None

    def fetch_page(self, url: str) -> str:
        """Return a page's HTML, raising :class:`DiscoveryError` when not HTTP 200."""
        self._wait()
        try:
            response = self.http.get(url)
        except httpx.HTTPError as exc:
            msg = f"{self.source.id}: request failed for {url}: {exc}"
            raise DiscoveryError(msg) from exc
        if response.status_code != 200:
            msg = f"{self.source.id}: page returned HTTP {response.status_code}: {url}"
            raise DiscoveryError(msg)
        return response.text

    def head(self, url: str) -> httpx.Response:
        """Return the answer to a HEAD request."""
        self._wait()
        try:
            return self.http.head(url)
        except httpx.HTTPError as exc:
            msg = f"{self.source.id}: HEAD request failed for {url}: {exc}"
            raise DiscoveryError(msg) from exc


def candidates(
    source: Source,
    client: Client,
    full: bool,
    today: date,
    *,
    errors: list[str] | None = None,
) -> list[Document]:
    """Collect every relevant document the source offers, without its metadata.

    Args:
        source: The source to read.
        client: How to ask it.
        full: Read every page of every listing instead of the newest ones.
        today: The date the probes count their years from.
        errors: Optional list collecting per-entry/probe errors without hiding
            the other finds of the source.

    Returns:
        The documents, each address once.

    Raises:
        DiscoveryError: When a watched overview page or listing index is
            unavailable or yields zero matching links/entries.
    """
    found: dict[str, Document] = {}
    collected_errors = errors if errors is not None else []

    def add(url: str, title: str, found_on: str, *, exclude_text: str | None = None) -> bool:
        canon = normalise_url(url)
        described = describe(canon, title, source, exclude_text=exclude_text)
        if described is None:
            return False
        if canon not in found:
            kind, year = described
            found[canon] = Document(canon, title, found_on, kind, year)
        return True

    for path in source.pages:
        page_url = urljoin(source.base, path)
        html = client.fetch_page(page_url)
        page_matches = 0
        for url, text in file_links(html, page_url, source.extensions):
            if add(url, text, page_url):
                page_matches += 1
        if page_matches == 0:
            msg = f"{source.id}: page yielded no matching documents: {page_url}"
            raise DiscoveryError(msg)

    for listing in source.listings:
        first = urljoin(source.base, listing.url)
        html = client.fetch_page(first)
        if not entry_links(html, first, listing.entry_prefix):
            msg = f"{source.id}: listing page yielded no entries: {first}"
            raise DiscoveryError(msg)
        pages = [first]
        last = max((int(n) for n in re.findall(r"/seite-(\d+)", html)), default=1)
        count = last if full else min(listing.pages, last)
        pages += [first + listing.page_suffix.format(n=n) for n in range(2, count + 1)]
        for number, page_url in enumerate(pages):
            if number == 0:
                listing_html = html
            else:
                try:
                    listing_html = client.fetch_page(page_url)
                except DiscoveryError as exc:
                    collected_errors.append(str(exc))
                    continue
            for entry_url, title in entry_links(listing_html, page_url, listing.entry_prefix):
                if not _listing_entry_matches(entry_url, title, source):
                    continue
                try:
                    entry_html = client.fetch_page(entry_url)
                except DiscoveryError as exc:
                    collected_errors.append(str(exc))
                    continue
                for url, text in file_links(entry_html, entry_url, source.extensions):
                    add(url, f"{title} — {text}" if text else title, entry_url, exclude_text=title)

    for probe in source.probes:
        for year in range(today.year - probe.years_back, today.year + probe.years_ahead + 1):
            url = normalise_url(
                urljoin(source.base, probe.pattern.format(year=year, yy=f"{year % 100:02d}"))
            )
            if url in found:
                continue
            try:
                answer = client.head(url)
            except DiscoveryError as exc:
                collected_errors.append(str(exc))
                continue
            if answer.status_code >= _HTTP_SERVER_ERROR:
                collected_errors.append(
                    f"{source.id}: probe returned HTTP {answer.status_code}: {url}"
                )
                continue
            content_type = answer.headers.get("content-type", "").lower()
            if answer.status_code == 200 and (
                not probe.content_types or any(ct in content_type for ct in probe.content_types)
            ):
                add(url, "", "probe")
    return sorted(found.values(), key=lambda d: d.url)


def with_metadata(document: Document, client: Client) -> Document | None:
    """Return a copy of ``document`` with its size, date and ETag, or None if gone.

    Never mutates ``document`` in place so callers can compare old state entries
    against fresh metadata.

    Raises:
        DiscoveryError: When the server answers with a 403/5xx or unexpected status.
    """
    answer = client.head(document.url)
    if answer.status_code in _HTTP_NOT_FOUND:
        return None
    if answer.status_code != 200:
        msg = f"{client.source.id}: HEAD returned HTTP {answer.status_code}: {document.url}"
        raise DiscoveryError(msg)
    length = answer.headers.get("content-length")
    return dataclasses.replace(
        document,
        bytes=int(length) if length else None,
        last_modified=answer.headers.get("last-modified"),
        etag=answer.headers.get("etag"),
        withdrawn=False,
    )


def _split_state_by_url(
    state: Sequence[Document],
) -> tuple[dict[str, Document], dict[str, list[Document]]]:
    """Partition state entries by URL into the primary watched entry and preserved historical ones.

    A URL may carry more than one entry when a publisher replaced a document at the
    same address: one active entry tracks the current server file while earlier
    archived versions stay recorded with ``skip_reason`` (or ``withdrawn=True``).
    """
    grouped: dict[str, list[Document]] = {}
    for doc in state:
        grouped.setdefault(normalise_url(doc.url), []).append(doc)

    primary: dict[str, Document] = {}
    preserved: dict[str, list[Document]] = {}
    for key, docs in grouped.items():
        chosen_idx = 0
        for predicate in (
            lambda d: not d.withdrawn and d.skip_reason is None,
            lambda d: not d.withdrawn,
            lambda d: d.skip_reason is None,
        ):
            match = next((idx for idx, doc in enumerate(docs) if predicate(doc)), None)
            if match is not None:
                chosen_idx = match
                break
        primary[key] = docs[chosen_idx]
        extras = [
            doc for idx, doc in enumerate(docs) if idx != chosen_idx and _has_load_metadata(doc)
        ]
        if extras:
            preserved[key] = extras
    return primary, preserved


def compare(
    before: list[Document],
    now: list[Document],
    gone: list[Document],
    declared_urls: Collection[str] = (),
) -> Report:
    """Compare the last state with this run.

    Args:
        before: The documents of the last state.
        now: The documents found and asked for in this run (including settled
            withdrawn ``[files]`` entries and preserved superseded versions).
        gone: Documents that stopped answering in this run.
        declared_urls: URLs declared under ``[files]`` in the source TOML. A
            declared URL with no previous baseline in ``before`` is reported in
            ``report.unseeded`` rather than silently ignored.

    Returns:
        New, changed, vanished and unseeded documents.
    """
    old, _ = _split_state_by_url(before)
    current_primary, _ = _split_state_by_url(now)
    declared = {normalise_url(u) for u in declared_urls}
    report = Report(vanished=gone)
    for key, document in current_primary.items():
        if document.withdrawn:
            continue
        previous = old.get(key)
        if previous is None:
            if key in declared:
                report.unseeded.append(document)
            else:
                report.new.append(document)
        elif previous.withdrawn:
            report.new.append(document)
        elif not _metadata_unchanged(previous, document):
            report.changed.append((previous, document))
    return report


def _has_load_metadata(document: Document) -> bool:
    """Return whether ``document`` carries instance load or skip metadata."""
    return any(
        value is not None
        for value in (
            document.archive_path,
            document.fetched_at,
            document.order,
            document.skip_reason,
        )
    )


def _metadata_unchanged(previous: Document, current: Document) -> bool:
    """Return whether server-side identity headers are unchanged between two checks."""
    return (previous.bytes, previous.last_modified, previous.etag) == (
        current.bytes,
        current.last_modified,
        current.etag,
    )


def _carry_load_metadata(document: Document, previous: Document | None) -> Document:
    """Preserve instance load metadata from ``previous`` only while the file is unchanged.

    When a publisher replaces a document at the same address (size, modification
    date or ETag changed), load metadata is cleared on the updated entry so the
    old archived file is never silently loaded under the new server metadata.
    """
    if previous is None:
        return document
    if not document.withdrawn and not _metadata_unchanged(previous, document):
        return dataclasses.replace(
            document,
            archive_path=None,
            fetched_at=None,
            order=None,
            skip_reason=None,
        )
    return dataclasses.replace(
        document,
        archive_path=previous.archive_path,
        fetched_at=previous.fetched_at,
        order=previous.order,
        skip_reason=previous.skip_reason,
    )


def _superseded_entry(previous: Document | None, current: Document) -> Document | None:
    """Return a preserved historical entry when an archived document changed on the server."""
    if previous is None or current.withdrawn or previous.archive_path is None:
        return None
    if _metadata_unchanged(previous, current):
        return None
    reason = previous.skip_reason or "Superseded by newer version at the same address."
    return dataclasses.replace(
        previous,
        withdrawn=True,
        fetched_at=None,
        order=None,
        skip_reason=reason,
    )


def run(
    source: Source,
    state: list[Document],
    client: Client,
    full: bool,
    today: date,
    *,
    last_checked: date | None = None,
) -> tuple[list[Document], Report]:
    """Find the source's documents and compare them with the last state.

    For a source declaring ``[manual_check]``, makes no HTTP requests and emits
    a reminder in its scheduled month unless ``last_checked`` already falls in
    that year and month.

    Returns:
        The new state, which keeps documents no page links any more that still
        answer (and settled withdrawn or superseded archived entries), and the report.
    """
    if source.manual_check is not None:
        if today.month == source.manual_check.month and (
            last_checked is None
            or (last_checked.year, last_checked.month) != (today.year, today.month)
        ):
            return state, Report(manual_reminder=source.manual_check)
        return state, Report()

    errors: list[str] = []
    old_by_url, preserved_by_url = _split_state_by_url(state)
    now: list[Document] = []
    seen: set[str] = set()
    not_found: set[str] = set()
    gone: list[Document] = []

    def _record_live(answered: Document, previous: Document | None) -> None:
        now.append(_carry_load_metadata(answered, previous))
        superseded = _superseded_entry(previous, answered)
        if superseded is not None:
            now.append(superseded)

    for document in candidates(source, client, full, today, errors=errors):
        key = normalise_url(document.url)
        if key in seen or key in not_found:
            continue
        try:
            answered = with_metadata(document, client)
        except DiscoveryError as exc:
            seen.add(key)
            errors.append(str(exc))
            if key in old_by_url:
                now.append(dataclasses.replace(old_by_url[key]))
            continue
        if answered is not None:
            seen.add(key)
            _record_live(answered, old_by_url.get(key))
        else:
            not_found.add(key)

    for file_key, raw_url in source.files:
        url = normalise_url(raw_url)
        if url in seen:
            continue
        seen.add(url)
        described = describe(url, file_key, source)
        kind = described[0] if described else source.default_kind
        year = described[1] if described else _extract_year(file_key, "", source)
        declared_doc = Document(url, file_key, "files", kind, year)
        if url in not_found:
            answered = None
        else:
            try:
                answered = with_metadata(declared_doc, client)
            except DiscoveryError as exc:
                errors.append(str(exc))
                if url in old_by_url:
                    now.append(dataclasses.replace(old_by_url[url]))
                continue
        if answered is not None:
            _record_live(answered, old_by_url.get(url))
        else:
            prev = old_by_url.get(url)
            now.append(
                _carry_load_metadata(dataclasses.replace(declared_doc, withdrawn=True), prev)
            )
            if prev is None or not prev.withdrawn:
                gone.append(declared_doc)

    for key, document in old_by_url.items():
        if key in seen:
            continue
        seen.add(key)
        if document.withdrawn:
            if _has_load_metadata(document):
                now.append(dataclasses.replace(document))
            continue
        if key in not_found:
            answered = None
        else:
            try:
                answered = with_metadata(document, client)
            except DiscoveryError as exc:
                errors.append(str(exc))
                now.append(dataclasses.replace(document))
                continue
        if answered is not None:
            _record_live(answered, document)
        else:
            gone.append(document)
            if _has_load_metadata(document):
                now.append(dataclasses.replace(document, withdrawn=True))

    existing_keys = {(normalise_url(d.url), d.archive_path) for d in now}
    for extras in preserved_by_url.values():
        for extra in extras:
            pair = (normalise_url(extra.url), extra.archive_path)
            if pair not in existing_keys:
                existing_keys.add(pair)
                now.append(dataclasses.replace(extra))

    now.sort(key=lambda d: (d.url, d.skip_reason is not None, d.archive_path or ""))
    declared_urls = {normalise_url(url) for _, url in source.files}
    report = compare(state, now, gone, declared_urls=declared_urls)
    report.errors.extend(errors)
    return now, report


def read_state(path: Path) -> list[Document]:
    """Read the documents of a state file; a missing file is an empty state."""
    if not path.exists():
        return []
    return [Document(**item) for item in json.loads(path.read_text(encoding="utf-8"))["documents"]]


def read_checked_date(path: Path) -> date | None:
    """Return the date recorded in a state file's ``checked`` timestamp, or None."""
    if not path.exists():
        return None
    raw = json.loads(path.read_text(encoding="utf-8")).get("checked")
    if not isinstance(raw, str) or not raw:
        return None
    return datetime.fromisoformat(raw).date()


def write_state(path: Path, source: Source, documents: list[Document], when: datetime) -> None:
    """Write the state file: the source, the time of the run and every document."""
    serialised: list[dict[str, Any]] = []
    for doc in documents:
        entry = asdict(doc)
        if not doc.withdrawn:
            entry.pop("withdrawn", None)
        for optional_key in ("archive_path", "fetched_at", "order", "skip_reason"):
            if entry.get(optional_key) is None:
                entry.pop(optional_key, None)
        serialised.append(entry)
    payload = {
        "source": source.id,
        "checked": when.isoformat(timespec="seconds"),
        "documents": serialised,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _default_ingest_target(
    source: Source, source_path: Path | None, state_path: Path | None
) -> IngestTarget | None:
    if source.ingest is not None:
        return source.ingest
    if source.files:
        target_file = str(source_path) if source_path is not None else f"{source.id}.toml"
        return IngestTarget(file=target_file, entry="[files]")
    if state_path is not None:
        return IngestTarget(file=str(state_path), entry="documents[]")
    return None


def _code_span(value: str) -> str:
    """Wrap ``value`` in a Markdown inline code span without breaking on inner backticks."""
    if "`" not in value:
        return f"`{value}`"
    fence = "``"
    while fence in value:
        fence += "`"
    pad = " " if value.startswith("`") or value.endswith("`") else ""
    return f"{fence}{pad}{value}{pad}{fence}"


def markdown(
    report: Report,
    source: Source,
    *,
    source_path: Path | None = None,
    state_path: Path | None = None,
) -> str:
    """Render the report for a person, as the body of an issue.

    Names the source, every new, changed, vanished or unseeded document or file
    (or the due manual check), any partial errors, and which entry of which file
    takes it in.
    """
    file_keys_by_url: dict[str, list[str]] = {}
    for key, url in source.files:
        file_keys_by_url.setdefault(normalise_url(url), []).append(key)

    def line(d: Document) -> str:
        if not d.bytes:
            size = "size unknown"
        elif d.bytes < 1_048_576:
            size = f"{d.bytes / 1024:.0f} KB"
        else:
            size = f"{d.bytes / 1_048_576:.1f} MB"
        year = d.year or "year unknown"
        key_note = ""
        canon_url = normalise_url(d.url)
        if canon_url in file_keys_by_url:
            keys = ", ".join(f"`[files].{k}`" for k in file_keys_by_url[canon_url])
            key_note = f" — entry {keys}"
        label = d.title or d.url.rsplit("/", 1)[-1]
        return f"- **{d.kind}**, {year}: [{label}]({d.url}) ({size}, {d.last_modified}){key_note}"

    header = f"Source `{source.id}` (`{source_path}`)." if source_path else f"Source `{source.id}`."
    parts = [header]

    if report.manual_reminder is not None:
        month_name = calendar.month_name[report.manual_reminder.month]
        parts += [
            "",
            f"### Manual check due ({month_name})",
            "",
            f"Reason: {report.manual_reminder.reason}",
        ]
        if source.files:
            parts += ["", "Declared files to check:"]
            parts += [f"- `[files].{key}`: {url}" for key, url in source.files]
        else:
            parts += ["", f"Publisher address: {source.base}"]

    if report.new:
        parts += ["", "### New", *(line(d) for d in report.new)]
    if report.changed:
        parts += ["", "### Changed (same address, other size, date or ETag)"]
        parts += [line(after) for _, after in report.changed]
    if report.unseeded:
        parts += [
            "",
            "### Baseline missing (run --update to record size, date and ETag)",
            *(line(d) for d in report.unseeded),
        ]
    if report.vanished:
        parts += ["", "### No longer served", *(line(d) for d in report.vanished)]
    if report.errors:
        parts += ["", "### Errors", *(f"- {err}" for err in report.errors)]

    target = _default_ingest_target(source, source_path, state_path)
    if target is not None and report.has_findings():
        parts += [
            "",
            "### Where to record it",
            f"- File: {_code_span(target.file)}",
            f"- Entry: {_code_span(target.entry)}",
        ]
        if target.catalogue:
            parts.append(f"- Dataset catalogue: {_code_span(target.catalogue)}")

    return "\n".join(parts) + "\n"


def main(argv: list[str] | None = None) -> int:
    """Run the discovery for one source and write its report.

    Returns:
        0 when nothing changed, 3 when findings exist with no errors, 4 when
        findings exist alongside partial errors (report still written), 1 when
        configuration or discovery failed without findings.
    """
    parser = argparse.ArgumentParser(
        description="Find a source's documents and what changed since the last run."
    )
    parser.add_argument("source", type=Path, help="the source's TOML file")
    parser.add_argument("--state", type=Path, required=True, help="the last run's state file")
    parser.add_argument("--report", type=Path, help="write the report as Markdown here")
    parser.add_argument("--update", action="store_true", help="write the new state")
    parser.add_argument("--full", action="store_true", help="read every page of every listing")
    parser.add_argument(
        "--today",
        type=date.fromisoformat,
        help="override today's date (YYYY-MM-DD), for deterministic checks",
    )
    args = parser.parse_args(argv)
    today = args.today or date.today()
    checked_at = (
        datetime(today.year, today.month, today.day, tzinfo=UTC)
        if args.today is not None
        else datetime.now(UTC)
    )

    try:
        source = load_source(args.source)
        state = read_state(args.state)
        last_checked = read_checked_date(args.state)
        now, report = run(
            source,
            state,
            Client(source),
            args.full,
            today,
            last_checked=last_checked,
        )
    except (SourceConfigError, DiscoveryError, httpx.HTTPError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 1

    text = markdown(report, source, source_path=args.source, state_path=args.state)
    if args.report:
        args.report.write_text(text, encoding="utf-8")
    if report.errors:
        for err in report.errors:
            sys.stderr.write(f"error: {err}\n")
    if report.has_findings():
        sys.stdout.write(text)
    elif source.manual_check is not None:
        month_name = calendar.month_name[source.manual_check.month]
        sys.stdout.write(f"Source `{source.id}`: manual check due in {month_name}.\n")
    elif not report.errors:
        sys.stdout.write(f"Source `{source.id}`: nothing changed.\n")
    if args.update:
        write_state(args.state, source, now, checked_at)
    if report.errors:
        return 4 if report.has_findings() else 1
    return 3 if report.has_findings() else 0


if __name__ == "__main__":
    raise SystemExit(main())
