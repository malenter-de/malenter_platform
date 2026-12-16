"""The discovery of a source's documents, against a website served from memory."""

from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest

from malenter.discover import (
    Client,
    Document,
    Listing,
    Probe,
    Source,
    compare,
    describe,
    entry_links,
    pdf_links,
    read_state,
    run,
    write_state,
)

BASE = "https://example.org"

SOURCE = Source(
    id="test_budget",
    base=BASE,
    user_agent="test",
    keywords=("haushalt", "jahresabschluss"),
    kinds=(
        ("nachtragshaushalt", "supplementary_budget"),
        ("jahresabschluss", "annual_accounts"),
        ("haushaltsplan", "budget_plan"),
    ),
    pages=("/finanzen",),
    listings=(Listing(url="/notices", entry_prefix="/notices/", pages=2),),
    probes=(Probe(pattern="/files/Haushaltsplan_{year}.pdf", years_back=0, years_ahead=1),),
    delay_seconds=0,
)

PAGES = {
    "/finanzen": """
        <a href="/files/Haushaltsplan_2025.pdf">Haushaltsplan 2025</a>
        <a href="/files/Jahresabschluss_2024.pdf">Jahresabschluss</a>
        <a href="/files/Hundesteuer.pdf">Hundesteuer</a>
        <a href="/kontakt">Kontakt</a>""",
    "/notices": """
        <a href="/notices/1-nachtragshaushalt-2026">1. Nachtragshaushaltssatzung 2026</a>
        <a href="/notices/sitzung">Sitzung der Gemeindevertretung</a>
        <a href="/notices/seite-2">2</a>""",
    "/notices/seite-2": '<a href="/notices/jahresabschluss-kur">Jahresabschluss Kurbetrieb</a>',
    "/notices/1-nachtragshaushalt-2026": '<a href="/files/nt_2026.pdf">Teil 1</a>',
    "/notices/jahresabschluss-kur": '<a href="/files/kur.pdf"></a>',
    "/notices/sitzung": '<a href="/files/tagesordnung.pdf">Tagesordnung</a>',
}

FILES = {
    "/files/Haushaltsplan_2025.pdf": 100,
    "/files/Jahresabschluss_2024.pdf": 200,
    "/files/Hundesteuer.pdf": 10,
    "/files/nt_2026.pdf": 300,
    "/files/kur.pdf": 50,
    "/files/tagesordnung.pdf": 5,
    "/files/Haushaltsplan_2027.pdf": 400,
}


def serve(request: httpx.Request) -> httpx.Response:
    """Answer like the website above."""
    path = request.url.path
    if path in PAGES and request.method == "GET":
        return httpx.Response(200, text=PAGES[path])
    if path in FILES:
        headers = {
            "content-type": "application/pdf",
            "content-length": str(FILES[path]),
            "last-modified": "Wed, 02 Dec 2026 10:15:14 GMT",
        }
        return httpx.Response(200, headers=headers)
    return httpx.Response(404)


def client() -> Client:
    """A client that reaches the website above and nothing else."""
    return Client(SOURCE, httpx.Client(transport=httpx.MockTransport(serve)))


@pytest.mark.unit
def test_describe_reads_kind_and_year_from_name_and_title() -> None:
    """The most specific kind wins, and the latest year counts."""
    url = f"{BASE}/x/1._Nachtragshaushaltssatzung_und_1._Nachtragshaushaltsplan_2026.pdf"
    assert describe(url, "", SOURCE) == ("supplementary_budget", 2026)
    assert describe(f"{BASE}/x/a.pdf", "Haushaltsplan 2024", SOURCE) == ("budget_plan", 2024)
    assert describe(f"{BASE}/x/Hundesteuer.pdf", "Hundesteuer", SOURCE) is None


@pytest.mark.unit
def test_links_are_absolute_and_listing_pages_are_not_entries() -> None:
    """Relative links resolve against their page; paging links are skipped."""
    assert pdf_links(PAGES["/finanzen"], f"{BASE}/finanzen")[0] == (
        f"{BASE}/files/Haushaltsplan_2025.pdf",
        "Haushaltsplan 2025",
    )
    entries = dict(entry_links(PAGES["/notices"], f"{BASE}/notices", "/notices/"))
    assert f"{BASE}/notices/seite-2" not in entries
    assert entries[f"{BASE}/notices/sitzung"] == "Sitzung der Gemeindevertretung"


@pytest.mark.unit
def test_run_finds_pages_listings_and_probes() -> None:
    """Every way in contributes, and only relevant documents count."""
    documents, report = run(SOURCE, [], client(), full=False, today=date(2026, 12, 16))
    found = {d.url.removeprefix(BASE): d.kind for d in documents}
    assert found == {
        "/files/Haushaltsplan_2025.pdf": "budget_plan",
        "/files/Jahresabschluss_2024.pdf": "annual_accounts",
        "/files/nt_2026.pdf": "supplementary_budget",
        "/files/kur.pdf": "annual_accounts",
        "/files/Haushaltsplan_2027.pdf": "budget_plan",
    }
    assert len(report.new) == 5
    assert all(d.bytes for d in documents)


@pytest.mark.unit
def test_compare_tells_new_changed_and_vanished_apart() -> None:
    """A changed size is a change; a document that no longer answers has vanished."""
    old = Document(f"{BASE}/a.pdf", "a", "p", "budget_plan", 2025, 100, "d1", None)
    same = Document(f"{BASE}/b.pdf", "b", "p", "budget_plan", 2025, 10, "d1", None)
    new = Document(f"{BASE}/c.pdf", "c", "p", "budget_plan", 2026, 10, "d2", None)
    grown = Document(f"{BASE}/a.pdf", "a", "p", "budget_plan", 2025, 120, "d2", None)
    gone = Document(f"{BASE}/z.pdf", "z", "p", "budget_plan", 2020, 5, "d0", None)
    report = compare([old, same, gone], [grown, same, new], [gone])
    assert report.new == [new]
    assert report.changed == [(old, grown)]
    assert report.vanished == [gone]


@pytest.mark.unit
def test_a_second_run_on_its_own_state_reports_nothing(tmp_path: Path) -> None:
    """The state file round-trips, and an unchanged website is no news."""
    state = tmp_path / "state.json"
    documents, _ = run(SOURCE, [], client(), full=False, today=date(2026, 12, 16))
    write_state(state, SOURCE, documents, datetime(2026, 12, 16, tzinfo=UTC))
    _, report = run(SOURCE, read_state(state), client(), full=False, today=date(2026, 12, 16))
    assert report.empty()
