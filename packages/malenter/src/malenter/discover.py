"""Find the documents a public website offers, and what changed since last time.

A source is described by a TOML file (an instance's `sources/<id>.toml`), never
by code: which pages to read, which paged listings to follow, which file
addresses to try before any page links them, and which words mark a document
as relevant. This module knows no website and no municipality.

Three ways in, so that a document is found whichever way it is published:

- **pages**: every PDF linked on them is a candidate.
- **listings**: paged lists of entries (official notices); an entry whose
  title matches is opened, and every PDF on it is a candidate.
- **probes**: address patterns tried directly, for a file uploaded before a
  page links it.

A candidate counts when its link text or address contains one of the source's
keywords. Each document is then asked for its size, date and ETag with a HEAD
request; nothing is downloaded here. The state of the last run, a JSON file,
is compared with this one: new, changed and vanished documents are the report.

Run as `python -m malenter.discover <source.toml> --state <state.json>`.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import tomllib
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup

YEAR = re.compile(r"(?<!\d)(20\d{2})(?!\d)")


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


@dataclass(frozen=True)
class Source:
    """What one source's TOML file declares."""

    id: str
    base: str
    user_agent: str
    keywords: tuple[str, ...]
    kinds: tuple[tuple[str, str], ...]
    pages: tuple[str, ...] = ()
    listings: tuple[Listing, ...] = ()
    probes: tuple[Probe, ...] = ()
    delay_seconds: float = 1.0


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

    def empty(self) -> bool:
        """Return whether nothing changed."""
        return not (self.new or self.changed or self.vanished)


def load_source(path: Path) -> Source:
    """Read a source's TOML file.

    Args:
        path: The file, `instances/<instance>/sources/<id>.toml`.

    Returns:
        The source it declares.
    """
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    return Source(
        id=raw["id"],
        base=raw["base"],
        user_agent=raw["user_agent"],
        keywords=tuple(normalise(k) for k in raw["match"]["keywords"]),
        kinds=tuple((normalise(k), v) for k, v in raw["match"]["kinds"].items()),
        pages=tuple(raw.get("pages", [])),
        listings=tuple(Listing(**item) for item in raw.get("listings", [])),
        probes=tuple(Probe(**item) for item in raw.get("probes", [])),
        delay_seconds=raw.get("delay_seconds", 1.0),
    )


def normalise(text: str) -> str:
    """Fold text for matching: lower case, umlauts spelled out, separators as spaces."""
    text = text.lower().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue")
    text = text.replace("ß", "ss")
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return " ".join(re.split(r"[\s_\-./]+", text))


def describe(url: str, title: str, source: Source) -> tuple[str, int | None] | None:
    """Return a candidate's kind and year, or None if it is not relevant.

    Args:
        url: The document's address.
        title: Its link text, or the title of the entry that links it.
        source: The source whose keywords and kinds apply.

    Returns:
        The kind (the first of the source's kinds whose word occurs) and the
        latest year named in the file name or the title, or None when no
        keyword occurs.
    """
    name = unquote(urlsplit(url).path.rsplit("/", 1)[-1])
    text = normalise(f"{name} {title}")
    if not any(keyword in text for keyword in source.keywords):
        return None
    kind = next((value for word, value in source.kinds if word in text), "other")
    years = [int(y) for y in YEAR.findall(f"{name} {title}")]
    return kind, max(years) if years else None


def pdf_links(html: str, page_url: str) -> list[tuple[str, str]]:
    """Return every PDF link on a page as (absolute address, link text)."""
    soup = BeautifulSoup(html, "html.parser")
    links = []
    for anchor in soup.find_all("a", href=True):
        href = str(anchor["href"])
        if urlsplit(href).path.lower().endswith(".pdf"):
            links.append((urljoin(page_url, href), " ".join(anchor.get_text().split())))
    return links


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
        response = self.http.get(url)
        return response.text if response.status_code == 200 else None

    def head(self, url: str) -> httpx.Response:
        """Return the answer to a HEAD request."""
        self._wait()
        return self.http.head(url)


def candidates(source: Source, client: Client, full: bool, today: date) -> list[Document]:
    """Collect every relevant document the source offers, without its metadata.

    Args:
        source: The source to read.
        client: How to ask it.
        full: Read every page of every listing instead of the newest ones.
        today: The date the probes count their years from.

    Returns:
        The documents, each address once.
    """
    found: dict[str, Document] = {}

    def add(url: str, title: str, found_on: str) -> None:
        described = describe(url, title, source)
        if described and url not in found:
            kind, year = described
            found[url] = Document(url, title, found_on, kind, year)

    for path in source.pages:
        page_url = urljoin(source.base, path)
        html = client.page(page_url)
        for url, text in pdf_links(html or "", page_url):
            add(url, text, page_url)

    for listing in source.listings:
        first = urljoin(source.base, listing.url)
        pages = [first]
        html = client.page(first) or ""
        last = max((int(n) for n in re.findall(r"/seite-(\d+)", html)), default=1)
        count = last if full else min(listing.pages, last)
        pages += [first + listing.page_suffix.format(n=n) for n in range(2, count + 1)]
        for number, page_url in enumerate(pages):
            listing_html = html if number == 0 else client.page(page_url) or ""
            for entry_url, title in entry_links(listing_html, page_url, listing.entry_prefix):
                if describe(entry_url, title, source) is None:
                    continue
                entry_html = client.page(entry_url) or ""
                for url, text in pdf_links(entry_html, entry_url):
                    add(url, f"{title} — {text}" if text else title, entry_url)

    for probe in source.probes:
        for year in range(today.year - probe.years_back, today.year + probe.years_ahead + 1):
            url = urljoin(source.base, probe.pattern.format(year=year))
            if url in found:
                continue
            answer = client.head(url)
            if answer.status_code == 200 and "pdf" in answer.headers.get("content-type", ""):
                add(url, "", "probe")
    return sorted(found.values(), key=lambda d: d.url)


def with_metadata(document: Document, client: Client) -> Document | None:
    """Return the document with its size, date and ETag, or None if it is gone."""
    answer = client.head(document.url)
    if answer.status_code != 200:
        return None
    length = answer.headers.get("content-length")
    document.bytes = int(length) if length else None
    document.last_modified = answer.headers.get("last-modified")
    document.etag = answer.headers.get("etag")
    return document


def compare(before: list[Document], now: list[Document], gone: list[Document]) -> Report:
    """Compare the last state with this run.

    Args:
        before: The documents of the last state.
        now: The documents found and asked for in this run.
        gone: Documents of the last state that no longer answer.

    Returns:
        New, changed and vanished documents.
    """
    old = {d.url: d for d in before}
    report = Report(vanished=gone)
    for document in now:
        previous = old.get(document.url)
        if previous is None:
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

    Returns:
        The new state, which keeps documents no page links any more but that
        still answer, and the report.
    """
    now = []
    for document in candidates(source, client, full, today):
        if (answered := with_metadata(document, client)) is not None:
            now.append(answered)
    seen = {d.url for d in now}
    gone = []
    for document in state:
        if document.url in seen:
            continue
        if (answered := with_metadata(document, client)) is not None:
            now.append(answered)
        else:
            gone.append(document)
    now.sort(key=lambda d: d.url)
    return now, compare(state, now, gone)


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


def markdown(report: Report, source: Source) -> str:
    """Render the report for a person, as the body of an issue."""

    def line(d: Document) -> str:
        if not d.bytes:
            size = "size unknown"
        elif d.bytes < 1_048_576:
            size = f"{d.bytes / 1024:.0f} KB"
        else:
            size = f"{d.bytes / 1_048_576:.1f} MB"
        year = d.year or "year unknown"
        return f"- **{d.kind}**, {year}: [{d.title or d.url.rsplit('/', 1)[-1]}]({d.url}) ({size}, {d.last_modified})"

    parts = [f"Source `{source.id}`."]
    if report.new:
        parts += ["", "### New", *(line(d) for d in report.new)]
    if report.changed:
        parts += ["", "### Changed (same address, other size, date or ETag)"]
        parts += [line(after) for _, after in report.changed]
    if report.vanished:
        parts += ["", "### No longer served", *(line(d) for d in report.vanished)]
    return "\n".join(parts) + "\n"


def main(argv: list[str] | None = None) -> int:
    """Run the discovery for one source and write its report.

    Returns:
        0 when nothing changed, 3 when something did, so a scheduled job can
        tell the two apart without parsing the report.
    """
    parser = argparse.ArgumentParser(
        description="Find a source's documents and what changed since the last run."
    )
    parser.add_argument("source", type=Path, help="the source's TOML file")
    parser.add_argument("--state", type=Path, required=True, help="the last run's state file")
    parser.add_argument("--report", type=Path, help="write the report as Markdown here")
    parser.add_argument("--update", action="store_true", help="write the new state")
    parser.add_argument("--full", action="store_true", help="read every page of every listing")
    args = parser.parse_args(argv)

    source = load_source(args.source)
    state = read_state(args.state)
    now, report = run(source, state, Client(source), args.full, date.today())
    text = markdown(report, source)
    if args.report:
        args.report.write_text(text, encoding="utf-8")
    sys.stdout.write(text if not report.empty() else f"Source `{source.id}`: nothing changed.\n")
    if args.update:
        write_state(args.state, source, now, datetime.now(UTC))
    return 0 if report.empty() else 3


if __name__ == "__main__":
    raise SystemExit(main())
