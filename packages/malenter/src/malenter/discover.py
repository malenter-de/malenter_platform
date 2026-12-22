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
this run: new, changed and vanished documents (or a due manual check) are the
report, together with which entry of which file records them.

Run as ``python -m malenter.discover <source.toml> --state <state.json>``.
"""

from __future__ import annotations

import argparse
import calendar
import json
import re
import sys
import time
import tomllib
import unicodedata
from collections.abc import Collection, Mapping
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


@dataclass
class Report:
    """What changed between the last state and this run."""

    new: list[Document] = field(default_factory=list)
    changed: list[tuple[Document, Document]] = field(default_factory=list)
    vanished: list[Document] = field(default_factory=list)
    manual_reminder: ManualCheck | None = None

    def empty(self) -> bool:
        """Return whether nothing changed and no manual check is due."""
        return not (self.new or self.changed or self.vanished or self.manual_reminder)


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
        files = tuple((str(k), str(v)) for k, v in files_raw.items())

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

    if (pages or listings) and not (keywords or file_pattern):
        msg = (
            f"{path}: source {source_id!r} watches pages or listings and must declare "
            "match.keywords or match.file_pattern"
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
        exclude=exclude,
        default_kind=default_kind,
        files=files,
        manual_check=manual_check,
        ingest=ingest,
    )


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


def describe(url: str, title: str, source: Source) -> tuple[str, int | None] | None:
    """Return a candidate's kind and year, or None if it is not relevant.

    Args:
        url: The document's address.
        title: Its link text, or the title of the entry that links it.
        source: The source whose keywords, exclude words, file pattern and kinds apply.

    Returns:
        The kind (the first of the source's kinds whose word occurs, or
        ``source.default_kind``) and the extracted year, or None when excluded
        or when neither ``file_pattern`` nor ``keywords`` matches.
    """
    path = unquote(urlsplit(url).path)
    name = path.rsplit("/", 1)[-1]
    text = normalise(f"{name} {title}")
    if source.exclude and any(word in text for word in source.exclude):
        return None
    if source.file_pattern is not None:
        target = path if "/" in source.file_pattern else name
        if re.search(source.file_pattern, target) is None:
            return None
    if source.keywords and not any(keyword in text for keyword in source.keywords):
        return None
    kind = next((value for word, value in source.kinds if word in text), source.default_kind)
    return kind, _extract_year(name, title, source)


def _listing_entry_matches(entry_url: str, title: str, source: Source) -> bool:
    name = unquote(urlsplit(entry_url).path.rsplit("/", 1)[-1])
    text = normalise(f"{name} {title}")
    if source.exclude and any(word in text for word in source.exclude):
        return False
    if source.keywords:
        return any(keyword in text for keyword in source.keywords)
    return True


def file_links(
    html: str, page_url: str, extensions: tuple[str, ...] = (".pdf",)
) -> list[tuple[str, str]]:
    """Return every link on a page whose path ends in one of ``extensions``."""
    soup = BeautifulSoup(html, "html.parser")
    links = []
    for anchor in soup.find_all("a", href=True):
        href = str(anchor["href"])
        if urlsplit(href).path.lower().endswith(extensions):
            links.append((urljoin(page_url, href), " ".join(anchor.get_text().split())))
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


def candidates(source: Source, client: Client, full: bool, today: date) -> list[Document]:
    """Collect every relevant document the source offers, without its metadata.

    Args:
        source: The source to read.
        client: How to ask it.
        full: Read every page of every listing instead of the newest ones.
        today: The date the probes count their years from.

    Returns:
        The documents, each address once.

    Raises:
        DiscoveryError: When a watched page is unavailable, yields zero
            matching links, or a server error occurs.
    """
    found: dict[str, Document] = {}

    def add(url: str, title: str, found_on: str) -> bool:
        described = describe(url, title, source)
        if described is None:
            return False
        if url not in found:
            kind, year = described
            found[url] = Document(url, title, found_on, kind, year)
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
            listing_html = html if number == 0 else client.fetch_page(page_url)
            for entry_url, title in entry_links(listing_html, page_url, listing.entry_prefix):
                if not _listing_entry_matches(entry_url, title, source):
                    continue
                entry_html = client.fetch_page(entry_url)
                for url, text in file_links(entry_html, entry_url, source.extensions):
                    add(url, f"{title} — {text}" if text else title, entry_url)

    for probe in source.probes:
        for year in range(today.year - probe.years_back, today.year + probe.years_ahead + 1):
            url = urljoin(source.base, probe.pattern.format(year=year, yy=f"{year % 100:02d}"))
            if url in found:
                continue
            answer = client.head(url)
            if answer.status_code >= _HTTP_SERVER_ERROR:
                msg = f"{source.id}: probe returned HTTP {answer.status_code}: {url}"
                raise DiscoveryError(msg)
            content_type = answer.headers.get("content-type", "").lower()
            if answer.status_code == 200 and (
                not probe.content_types or any(ct in content_type for ct in probe.content_types)
            ):
                add(url, "", "probe")
    return sorted(found.values(), key=lambda d: d.url)


def with_metadata(document: Document, client: Client) -> Document | None:
    """Return the document with its size, date and ETag, or None if it is gone.

    Raises:
        DiscoveryError: When the server answers with a 5xx or unexpected status.
    """
    answer = client.head(document.url)
    if answer.status_code in _HTTP_NOT_FOUND:
        return None
    if answer.status_code != 200:
        msg = f"{client.source.id}: HEAD returned HTTP {answer.status_code}: {document.url}"
        raise DiscoveryError(msg)
    length = answer.headers.get("content-length")
    document.bytes = int(length) if length else None
    document.last_modified = answer.headers.get("last-modified")
    document.etag = answer.headers.get("etag")
    return document


def compare(
    before: list[Document],
    now: list[Document],
    gone: list[Document],
    declared_urls: Collection[str] = (),
) -> Report:
    """Compare the last state with this run.

    Args:
        before: The documents of the last state.
        now: The documents found and asked for in this run.
        gone: Documents of the last state or ``[files]`` that no longer answer.
        declared_urls: URLs already declared under ``[files]`` in the source TOML
            (not reported as new when absent from an unseeded state file).

    Returns:
        New, changed and vanished documents.
    """
    old = {d.url: d for d in before}
    declared = set(declared_urls)
    report = Report(vanished=gone)
    for document in now:
        previous = old.get(document.url)
        if previous is None:
            if document.url not in declared:
                report.new.append(document)
        elif (previous.bytes, previous.last_modified, previous.etag) != (
            document.bytes,
            document.last_modified,
            document.etag,
        ):
            report.changed.append((previous, document))
    return report


def run(
    source: Source, state: list[Document], client: Client, full: bool, today: date
) -> tuple[list[Document], Report]:
    """Find the source's documents and compare them with the last state.

    For a source declaring ``[manual_check]``, makes no HTTP requests and
    emits a reminder in its scheduled month.

    Returns:
        The new state, which keeps documents no page links any more but that
        still answer, and the report.
    """
    if source.manual_check is not None:
        if today.month == source.manual_check.month:
            return state, Report(manual_reminder=source.manual_check)
        return state, Report()

    now: list[Document] = []
    for document in candidates(source, client, full, today):
        if (answered := with_metadata(document, client)) is not None:
            now.append(answered)
    seen = {d.url for d in now}
    gone: list[Document] = []

    for file_key, url in source.files:
        if url in seen:
            continue
        described = describe(url, file_key, source)
        kind = described[0] if described else source.default_kind
        year = described[1] if described else _extract_year(file_key, "", source)
        declared_doc = Document(url, file_key, "files", kind, year)
        seen.add(url)
        if (answered := with_metadata(declared_doc, client)) is not None:
            now.append(answered)
        else:
            gone.append(declared_doc)

    for document in state:
        if document.url in seen:
            continue
        seen.add(document.url)
        if (answered := with_metadata(document, client)) is not None:
            now.append(answered)
        else:
            gone.append(document)

    now.sort(key=lambda d: d.url)
    declared_urls = {url for _, url in source.files}
    return now, compare(state, now, gone, declared_urls=declared_urls)


def read_state(path: Path) -> list[Document]:
    """Read the documents of a state file; a missing file is an empty state."""
    if not path.exists():
        return []
    return [Document(**item) for item in json.loads(path.read_text(encoding="utf-8"))["documents"]]


def write_state(path: Path, source: Source, documents: list[Document], when: datetime) -> None:
    """Write the state file: the source, the time of the run and every document."""
    payload = {
        "source": source.id,
        "checked": when.isoformat(timespec="seconds"),
        "documents": [asdict(d) for d in documents],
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


def markdown(
    report: Report,
    source: Source,
    *,
    source_path: Path | None = None,
    state_path: Path | None = None,
) -> str:
    """Render the report for a person, as the body of an issue.

    Names the source, every new, changed or vanished document or file (or the
    due manual check), and which entry of which file takes it in.
    """
    file_keys_by_url: dict[str, list[str]] = {}
    for key, url in source.files:
        file_keys_by_url.setdefault(url, []).append(key)

    def line(d: Document) -> str:
        if not d.bytes:
            size = "size unknown"
        elif d.bytes < 1_048_576:
            size = f"{d.bytes / 1024:.0f} KB"
        else:
            size = f"{d.bytes / 1_048_576:.1f} MB"
        year = d.year or "year unknown"
        key_note = ""
        if d.url in file_keys_by_url:
            keys = ", ".join(f"`[files].{k}`" for k in file_keys_by_url[d.url])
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
    if report.vanished:
        parts += ["", "### No longer served", *(line(d) for d in report.vanished)]

    target = _default_ingest_target(source, source_path, state_path)
    if target is not None and not report.empty():
        parts += [
            "",
            "### Where to record it",
            f"- File: `{target.file}`",
            f"- Entry: `{target.entry}`",
        ]
        if target.catalogue:
            parts.append(f"- Dataset catalogue: `{target.catalogue}`")

    return "\n".join(parts) + "\n"


def main(argv: list[str] | None = None) -> int:
    """Run the discovery for one source and write its report.

    Returns:
        0 when nothing changed, 3 when something did (or a manual check is
        due), 1 when configuration or discovery failed.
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

    try:
        source = load_source(args.source)
        state = read_state(args.state)
        now, report = run(source, state, Client(source), args.full, today)
    except (SourceConfigError, DiscoveryError, httpx.HTTPError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 1

    text = markdown(report, source, source_path=args.source, state_path=args.state)
    if args.report:
        args.report.write_text(text, encoding="utf-8")
    if not report.empty():
        sys.stdout.write(text)
    elif source.manual_check is not None:
        month_name = calendar.month_name[source.manual_check.month]
        sys.stdout.write(f"Source `{source.id}`: manual check due in {month_name}.\n")
    else:
        sys.stdout.write(f"Source `{source.id}`: nothing changed.\n")
    if args.update and source.manual_check is None:
        write_state(args.state, source, now, datetime.now(UTC))
    return 0 if report.empty() else 3


if __name__ == "__main__":
    raise SystemExit(main())
