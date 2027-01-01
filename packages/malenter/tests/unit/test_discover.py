"""The discovery of a source's documents, against websites served from memory."""

from __future__ import annotations

import dataclasses
import json
import re
import subprocess
import sys
import tomllib
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest

from malenter.discover import (
    Client,
    DiscoveryError,
    Document,
    IngestTarget,
    Listing,
    ManualCheck,
    Probe,
    Report,
    Source,
    SourceConfigError,
    compare,
    describe,
    entry_links,
    file_links,
    load_source,
    main,
    markdown,
    pdf_links,
    read_state,
    run,
    write_state,
)

REPO_ROOT = Path(__file__).resolve().parents[4]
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

# Hand-written HTML extracts mirroring a statistical office's overview page.
STATS_OVERVIEW_UNCHANGED = """
<html><body>
  <a href="/fileadmin/Dokumente/L_II_7_j23_SH.xlsx">Realsteuervergleich 2023 (XLSX)</a>
  <a href="/fileadmin/Dokumente/L_II_7_j23_SH.pdf">Realsteuervergleich 2023 (PDF)</a>
  <a href="/fileadmin/Dokumente/L_II_7_j24_SH.xlsx">Realsteuervergleich 2024 (XLSX)</a>
  <a href="/fileadmin/Dokumente/L_II_7_j24_SH.pdf">Realsteuervergleich 2024 (PDF)</a>
</body></html>
"""

STATS_OVERVIEW_NEW_YEAR = """
<html><body>
  <a href="/fileadmin/Dokumente/L_II_7_j23_SH.xlsx">Realsteuervergleich 2023 (XLSX)</a>
  <a href="/fileadmin/Dokumente/L_II_7_j24_SH.xlsx">Realsteuervergleich 2024 (XLSX)</a>
  <a href="/fileadmin/Dokumente/L_II_7_j25_SH.xlsx">Realsteuervergleich 2025 (XLSX)</a>
</body></html>
"""

STATS_OVERVIEW_NO_MATCH = """
<html><body>
  <h1>Wartungsarbeiten</h1>
  <a href="/impressum">Impressum</a>
  <a href="/fileadmin/Dokumente/other_report.pdf">Anderer Bericht</a>
</body></html>
"""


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


def client(
    source: Source = SOURCE,
    handler=serve,
) -> Client:
    """A client that reaches an in-memory mock website and nothing else."""
    return Client(source, httpx.Client(transport=httpx.MockTransport(handler)))


def _stats_source() -> Source:
    return Source(
        id="demo_real_tax",
        base=BASE,
        user_agent="test",
        pages=("/finanzen/realsteuer",),
        extensions=(".xlsx",),
        file_pattern=r"(?i)L_II_7_j_?\d{2}_SH.*\.xlsx$",
        year_pattern=r"(?i)L_II_7_j_?(\d{2})_SH",
        default_kind="real_tax_workbook",
        files=(
            ("2023", f"{BASE}/fileadmin/Dokumente/L_II_7_j23_SH.xlsx"),
            ("2024", f"{BASE}/fileadmin/Dokumente/L_II_7_j24_SH.xlsx"),
        ),
        ingest=IngestTarget(
            file="instances/demo/sources/real_tax.toml",
            entry='[files] ("YYYY" = "<url>") and real_tax.state.json',
            catalogue="DEMO/REAL_TAX",
        ),
        delay_seconds=0,
    )


def _stats_handler(
    overview_html: str | None,
    file_headers: dict[str, dict[str, str]],
    *,
    overview_status: int = 200,
):
    def handle(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/finanzen/realsteuer" and request.method == "GET":
            if overview_html is None:
                return httpx.Response(overview_status)
            return httpx.Response(overview_status, text=overview_html)
        if path in file_headers:
            return httpx.Response(200, headers=file_headers[path])
        return httpx.Response(404)

    return handle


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
    assert file_links(STATS_OVERVIEW_UNCHANGED, f"{BASE}/finanzen/realsteuer", (".xlsx",)) == [
        (f"{BASE}/fileadmin/Dokumente/L_II_7_j23_SH.xlsx", "Realsteuervergleich 2023 (XLSX)"),
        (f"{BASE}/fileadmin/Dokumente/L_II_7_j24_SH.xlsx", "Realsteuervergleich 2024 (XLSX)"),
    ]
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


@pytest.mark.unit
def test_files_source_extracts_nothing_new_and_new_year(tmp_path: Path) -> None:
    """Hand-written HTML extracts: nothing new stays quiet, a new year is reported."""
    src = _stats_source()
    headers = {
        "/fileadmin/Dokumente/L_II_7_j23_SH.xlsx": {
            "content-length": "50000",
            "last-modified": "Fri, 16 May 2025 10:00:00 GMT",
            "etag": '"v23"',
        },
        "/fileadmin/Dokumente/L_II_7_j24_SH.xlsx": {
            "content-length": "52000",
            "last-modified": "Mon, 10 Aug 2026 10:00:00 GMT",
            "etag": '"v24"',
        },
        "/fileadmin/Dokumente/L_II_7_j25_SH.xlsx": {
            "content-length": "54000",
            "last-modified": "Tue, 18 May 2027 10:00:00 GMT",
            "etag": '"v25"',
        },
    }

    # Unseeded state against unchanged page: declared [files] have no baseline yet -> reported
    # as unseeded (not silently ignored) and nothing is reported as new.
    docs, report = run(
        src,
        [],
        client(src, _stats_handler(STATS_OVERVIEW_UNCHANGED, headers)),
        full=False,
        today=date(2026, 12, 22),
    )
    assert report.new == []
    assert len(report.unseeded) == 2
    assert len(docs) == 2

    state_file = tmp_path / "real_tax.state.json"
    write_state(state_file, src, docs, datetime(2026, 12, 22, tzinfo=UTC))

    # Second run against unchanged page -> still nothing new.
    _, report_same = run(
        src,
        read_state(state_file),
        client(src, _stats_handler(STATS_OVERVIEW_UNCHANGED, headers)),
        full=False,
        today=date(2026, 12, 22),
    )
    assert report_same.empty()

    # New year 2025 appears on the overview page -> reported as New with year 2025.
    _, report_new = run(
        src,
        read_state(state_file),
        client(src, _stats_handler(STATS_OVERVIEW_NEW_YEAR, headers)),
        full=False,
        today=date(2027, 5, 20),
    )
    assert not report_new.empty()
    assert len(report_new.new) == 1
    assert report_new.new[0].url == f"{BASE}/fileadmin/Dokumente/L_II_7_j25_SH.xlsx"
    assert report_new.new[0].year == 2025
    assert report_new.new[0].kind == "real_tax_workbook"

    body = markdown(report_new, src, source_path=Path("instances/demo/sources/real_tax.toml"))
    assert "demo_real_tax" in body
    assert "L_II_7_j25_SH.xlsx" in body
    assert "instances/demo/sources/real_tax.toml" in body
    assert '[files] ("YYYY" = "<url>")' in body
    assert "DEMO/REAL_TAX" in body


@pytest.mark.unit
@pytest.mark.parametrize(
    ("overview_html", "status", "expected_fragment"),
    [
        (None, 404, "HTTP 404"),
        (None, 503, "HTTP 503"),
        (STATS_OVERVIEW_NO_MATCH, 200, "yielded no matching documents"),
    ],
)
def test_page_gone_or_without_match_is_an_error(
    overview_html: str | None,
    status: int,
    expected_fragment: str,
) -> None:
    """A vanished overview page or a page matching nothing raises DiscoveryError, not 'nothing new'."""
    src = _stats_source()
    with pytest.raises(DiscoveryError, match=expected_fragment):
        run(
            src,
            [],
            client(src, _stats_handler(overview_html, {}, overview_status=status)),
            full=False,
            today=date(2026, 12, 22),
        )


@pytest.mark.unit
@pytest.mark.parametrize(
    ("field_changed", "updated_headers"),
    [
        (
            "bytes",
            {
                "content-length": "52999",
                "last-modified": "Mon, 10 Aug 2026 10:00:00 GMT",
                "etag": '"v24"',
            },
        ),
        (
            "last_modified",
            {
                "content-length": "52000",
                "last-modified": "Tue, 11 Aug 2026 10:00:00 GMT",
                "etag": '"v24"',
            },
        ),
        (
            "etag",
            {
                "content-length": "52000",
                "last-modified": "Mon, 10 Aug 2026 10:00:00 GMT",
                "etag": '"v24-revised"',
            },
        ),
    ],
)
def test_known_files_entry_content_change_is_reported(
    field_changed: str,
    updated_headers: dict[str, str],
) -> None:
    """A known [files] entry whose size, date or ETag changed is reported like a new one."""
    src = _stats_source()
    initial_headers = {
        "/fileadmin/Dokumente/L_II_7_j23_SH.xlsx": {
            "content-length": "50000",
            "last-modified": "Fri, 16 May 2025 10:00:00 GMT",
            "etag": '"v23"',
        },
        "/fileadmin/Dokumente/L_II_7_j24_SH.xlsx": {
            "content-length": "52000",
            "last-modified": "Mon, 10 Aug 2026 10:00:00 GMT",
            "etag": '"v24"',
        },
    }
    state, initial_report = run(
        src,
        [],
        client(src, _stats_handler(STATS_OVERVIEW_UNCHANGED, initial_headers)),
        full=False,
        today=date(2026, 12, 22),
    )
    assert initial_report.new == []
    assert len(initial_report.unseeded) == 2

    mutated = dict(initial_headers)
    mutated["/fileadmin/Dokumente/L_II_7_j24_SH.xlsx"] = updated_headers
    _, changed_report = run(
        src,
        state,
        client(src, _stats_handler(STATS_OVERVIEW_UNCHANGED, mutated)),
        full=False,
        today=date(2026, 12, 22),
    )
    assert len(changed_report.changed) == 1, f"expected change for {field_changed}"
    _, after = changed_report.changed[0]
    assert after.url == f"{BASE}/fileadmin/Dokumente/L_II_7_j24_SH.xlsx"

    body = markdown(changed_report, src, source_path=Path("instances/demo/sources/real_tax.toml"))
    assert "### Changed" in body
    assert "`[files].2024`" in body
    assert "### Where to record it" in body


@pytest.mark.unit
def test_rule_based_probe_notices_next_year_csv_and_ignores_html() -> None:
    """A probe source detects a new year's CSV export and ignores non-CSV 200 answers."""
    src = Source(
        id="demo_wegweiser",
        base=BASE,
        user_agent="test",
        probes=(
            Probe(
                pattern="/data-api/rest/export/finanzen+demo+2006-{year}+tabelle.csv",
                years_back=2,
                years_ahead=0,
                content_types=("csv", "text/plain"),
            ),
        ),
        default_kind="wegweiser_export",
        files=(
            ("export", f"{BASE}/data-api/rest/export/finanzen+demo+2006-2024+tabelle.csv"),
            ("definitions", f"{BASE}/data-api/rest/indicator/export/finanzen.pdf"),
        ),
        ingest=IngestTarget(
            file="instances/demo/sources/wegweiser.toml",
            entry="[files].export",
        ),
        delay_seconds=0,
    )

    served: dict[str, tuple[str, str]] = {
        "/data-api/rest/export/finanzen+demo+2006-2024+tabelle.csv": ("text/csv", "4601"),
        "/data-api/rest/indicator/export/finanzen.pdf": ("application/pdf", "129085"),
        # 2026 returns an HTML error page with status 200 -> must not count as CSV.
        "/data-api/rest/export/finanzen+demo+2006-2026+tabelle.csv": ("text/html", "900"),
    }

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path in served:
            ct, length = served[request.url.path]
            return httpx.Response(
                200,
                headers={"content-type": ct, "content-length": length, "etag": '"e1"'},
            )
        return httpx.Response(404)

    state, report_initial = run(src, [], client(src, handle), full=False, today=date(2026, 12, 22))
    assert report_initial.new == []
    assert len(report_initial.unseeded) == 2

    # Once baseline state is recorded, unchanged files + HTML 200 probe report nothing.
    _, report_none = run(src, state, client(src, handle), full=False, today=date(2026, 12, 22))
    assert report_none.empty()

    # Now 2025 export goes live as text/csv -> reported as New.
    served["/data-api/rest/export/finanzen+demo+2006-2025+tabelle.csv"] = ("text/csv", "4900")
    _, report_new = run(src, state, client(src, handle), full=False, today=date(2026, 12, 22))
    assert [d.url for d in report_new.new] == [
        f"{BASE}/data-api/rest/export/finanzen+demo+2006-2025+tabelle.csv"
    ]
    assert report_new.new[0].year == 2025
    body = markdown(report_new, src, source_path=Path("instances/demo/sources/wegweiser.toml"))
    assert "[files].export" in body
    assert "instances/demo/sources/wegweiser.toml" in body


@pytest.mark.unit
def test_manual_check_source_reminds_only_in_its_month(tmp_path: Path) -> None:
    """An unwatchable source makes no HTTP calls and reminds only in its configured month."""
    toml = tmp_path / "manual.toml"
    toml.write_text(
        'id = "demo_manual"\n'
        'address = "https://example.org/portal"\n'
        "[files]\n"
        'export = "https://example.org/export/1"\n'
        "[manual_check]\n"
        'reason = "Dynamic export at one fixed URL without an overview page."\n'
        "month = 7\n"
        "[ingest]\n"
        'file = "instances/demo/sources/manual.toml"\n'
        'entry = "[files].export"\n',
        encoding="utf-8",
    )
    src = load_source(toml)
    assert src.manual_check == ManualCheck(
        reason="Dynamic export at one fixed URL without an overview page.",
        month=7,
    )

    def fail_if_called(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"manual_check source must not issue HTTP request: {request.url}")

    _, off_month = run(src, [], client(src, fail_if_called), full=False, today=date(2026, 12, 22))
    assert off_month.empty()

    _, due_month = run(src, [], client(src, fail_if_called), full=False, today=date(2027, 7, 5))
    assert not due_month.empty()
    assert due_month.manual_reminder == src.manual_check

    body = markdown(due_month, src, source_path=toml)
    assert "demo_manual" in body
    assert "July" in body
    assert "Dynamic export at one fixed URL" in body
    assert "https://example.org/export/1" in body
    assert "instances/demo/sources/manual.toml" in body
    assert "[files].export" in body

    # CLI exit codes: 0 off-month, 3 in check month.
    state = tmp_path / "manual.state.json"
    report = tmp_path / "report.md"
    assert main([str(toml), "--state", str(state), "--today", "2026-12-22"]) == 0
    assert (
        main(
            [
                str(toml),
                "--state",
                str(state),
                "--report",
                str(report),
                "--today",
                "2027-07-05",
            ]
        )
        == 3
    )
    assert "Manual check due (July)" in report.read_text(encoding="utf-8")


@pytest.mark.unit
@pytest.mark.parametrize(
    ("extra_toml", "expected_error"),
    [
        ("", "must declare pages, listings, or probes"),
        (
            'pages = ["/p"]\nuser_agent = "t"\n[match]\nkeywords = ["a"]\n'
            '[manual_check]\nreason = "x"\nmonth = 7\n',
            "cannot declare both",
        ),
        ('[manual_check]\nreason = "x"\nmonth = 13\n', "between 1 and 12"),
        ('[manual_check]\nreason = ""\nmonth = 7\n', "non-empty string"),
        ('[manual_check]\nreason = "x"\nmonth = true\n', "between 1 and 12"),
    ],
)
def test_source_without_watch_or_invalid_manual_check_is_error(
    tmp_path: Path,
    extra_toml: str,
    expected_error: str,
) -> None:
    """A source with neither watch rules nor [manual_check], or invalid fields, fails loudly."""
    toml = tmp_path / "bad.toml"
    toml.write_text(
        'id = "bad_source"\n'
        'address = "https://example.org"\n' + extra_toml + "[files]\n"
        '"2024" = "https://example.org/2024.xlsx"\n',
        encoding="utf-8",
    )
    with pytest.raises(SourceConfigError, match=expected_error):
        load_source(toml)
    assert main([str(toml), "--state", str(tmp_path / "bad.state.json")]) == 1


@pytest.mark.unit
def test_malente_supplement_titles_2025_and_2026_matched_without_haushalt() -> None:
    """Supplements lacking 'Haushalt' in title/filename are found; non-budget statutes are skipped."""
    budget_toml = REPO_ROOT / "instances" / "malente" / "sources" / "budget_documents.toml"
    src = load_source(budget_toml)

    # 2025 and 2026 supplement titles and filenames — both with and without "Haushalt".
    assert describe(
        f"{BASE}/Amtl._Bekanntmachungen/2025/Juli/1._Nachtragssatzung_2025.pdf",
        "1. Nachtragshaushaltssatzung der Gemeinde Malente für das Haushaltsjahr 2025",
        src,
    ) == ("supplementary_budget", 2025)
    assert describe(
        f"{BASE}/Amtl._Bekanntmachungen/2025/Juli/1._Nachtragssatzung_2025.pdf",
        "1. Nachtragssatzung 2025",
        src,
    ) == ("supplementary_budget", 2025)
    assert describe(
        f"{BASE}/Amtl._Bekanntmachungen/2025/Juli/1._Nachtragssatzung_2025.pdf",
        "",
        src,
    ) == ("supplementary_budget", 2025)
    assert describe(
        f"{BASE}/Amtl._Bekanntmachungen/2026/Dezember/1._Nachtragshaushaltssatzung_und_1._Nachtragshaushaltsplan_2026_Seite_1-236.pdf",
        "",
        src,
    ) == ("supplementary_budget", 2026)
    assert describe(
        f"{BASE}/Amtl._Bekanntmachungen/2026/Dezember/1._Nachtrag_2026.pdf",
        "1. Nachtrag 2026",
        src,
    ) == ("supplementary_budget", 2026)
    assert describe(
        f"{BASE}/Amtl._Bekanntmachungen/2026/Dezember/1._Nachtragsplan_2026.pdf",
        "1. Nachtragsplan 2026",
        src,
    ) == ("supplementary_budget", 2026)

    # Non-budget statute amendments must still be ignored via `exclude`.
    assert (
        describe(
            f"{BASE}/Amtl._Bekanntmachungen/2026/Juni/2._Nachtragssatzung_Hauptsatzung.pdf",
            "2. Nachtragssatzung zur Hauptsatzung",
            src,
        )
        is None
    )
    assert (
        describe(
            f"{BASE}/Amtl._Bekanntmachungen/2026/Oktober/III._Nachtragssatzung.pdf",
            "III. Nachtragssatzung über die Erhebung von Benutzungsgebühren für Wohnraum",
            src,
        )
        is None
    )
    assert (
        describe(
            f"{BASE}/Amtl._Bekanntmachungen/2026/Hundesteuer_Nachtrag.pdf",
            "1. Nachtragssatzung zur Hundesteuersatzung 2026",
            src,
        )
        is None
    )

    # End-to-end listing run: a 2026 supplement notice without "Haushalt" is opened and found.
    mock_src = Source(
        id=src.id,
        base=BASE,
        user_agent="test",
        keywords=src.keywords,
        broad_keywords=src.broad_keywords,
        exclude=src.exclude,
        kinds=src.kinds,
        pages=("/finanzen",),
        listings=(Listing(url="/notices", entry_prefix="/notices/", pages=1),),
        delay_seconds=0,
    )
    pages_html = {
        "/finanzen": '<a href="/files/Haushaltsplan_2026.pdf">Haushaltsplan 2026</a>',
        "/notices": (
            '<a href="/notices/1-nachtragssatzung-2025">1. Nachtragssatzung 2025</a>'
            '<a href="/notices/1-nachtrag-2026">1. Nachtrag 2026</a>'
            '<a href="/notices/hauptsatzung">2. Nachtragssatzung zur Hauptsatzung</a>'
            '<a href="/notices/gebuehren">III. Nachtragssatzung über Benutzungsgebühren</a>'
        ),
        "/notices/1-nachtragssatzung-2025": '<a href="/files/1._Nachtragssatzung_2025.pdf">PDF</a>',
        "/notices/1-nachtrag-2026": '<a href="/files/Anlage_1.pdf">Anlage 1</a>',
    }

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path in pages_html and request.method == "GET":
            return httpx.Response(200, text=pages_html[request.url.path])
        if request.url.path.startswith("/files/"):
            return httpx.Response(
                200,
                headers={
                    "content-type": "application/pdf",
                    "content-length": "1234",
                    "last-modified": "Wed, 02 Dec 2026 10:15:14 GMT",
                },
            )
        return httpx.Response(404)

    docs, report = run(mock_src, [], client(mock_src, handle), full=False, today=date(2026, 12, 22))
    found_urls = {d.url.removeprefix(BASE): (d.kind, d.year) for d in docs}
    assert found_urls == {
        "/files/Haushaltsplan_2026.pdf": ("budget_plan", 2026),
        "/files/1._Nachtragssatzung_2025.pdf": ("supplementary_budget", 2025),
        "/files/Anlage_1.pdf": ("supplementary_budget", 2026),
    }
    assert len(report.new) == 3


@pytest.mark.unit
def test_every_instance_source_is_covered_by_weekly_watch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every instances/*/sources/*.toml is valid for discovery and watch-sources.sh covers all."""
    source_files = sorted(
        [
            *(REPO_ROOT / "instances").glob("*/sources/*.toml"),
            *(REPO_ROOT / "packages").glob("*/src/*/data/catalogue/country/publishers/*.toml"),
            *(REPO_ROOT / "packages").glob("*/src/*/data/catalogue/states/*/publishers/*.toml"),
        ]
    )
    assert source_files, "expected at least one source TOML under instances/*/sources/"

    for toml_path in source_files:
        src = load_source(toml_path)
        assert (src.pages or src.listings or src.probes) or src.manual_check is not None, (
            f"{toml_path} is neither watched nor declared as [manual_check]"
        )
        assert src.ingest is not None, f"{toml_path} must declare [ingest] file and entry"
        # For watched [files] sources with a file_pattern, verify recent matching-extension URLs
        # in [files] actually match the source's own pattern.
        if src.file_pattern is not None and src.files:
            matching_ext_urls = [
                (key, url) for key, url in src.files if url.lower().endswith(src.extensions)
            ]
            assert matching_ext_urls, (
                f"{toml_path}: expected [files] entries ending in {src.extensions}"
            )
            for key, url in matching_ext_urls:
                assert describe(url, key, src) is not None, (
                    f"{toml_path}: declared [files].{key} ({url}) does not match its own [match] rules"
                )

    watch_script = REPO_ROOT / "scripts" / "watch-sources.sh"
    script_text = watch_script.read_text(encoding="utf-8")
    assert "grep -q '^\\[files\\]'" not in script_text, (
        "watch-sources.sh must not skip sources with a [files] table"
    )

    # Running watch-sources.sh against a synthetic instance with an uncovered [files] source fails.
    uncovered_dir = tmp_path / "uncovered_instances" / "demo" / "sources"
    uncovered_dir.mkdir(parents=True)
    (uncovered_dir / "unwatched.toml").write_text(
        'id = "unwatched_demo"\n'
        'address = "https://example.org"\n'
        "[files]\n"
        '"2024" = "https://example.org/2024.xlsx"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("WATCH_SOURCES_ROOT", str(tmp_path / "uncovered_instances"))
    monkeypatch.setenv("WATCH_PYTHON", sys.executable)
    monkeypatch.delenv("WATCH_TODAY", raising=False)
    res_uncovered = subprocess.run(
        ["bash", str(watch_script), "check"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_uncovered.returncode != 0, (
        f"watch-sources.sh must fail on an uncovered source:\n{res_uncovered.stdout}\n{res_uncovered.stderr}"
    )
    assert "unwatched.toml" in res_uncovered.stderr

    # Running watch-sources.sh on a synthetic [manual_check] source passes cleanly in off-month
    # and reports the reminder in its scheduled month.
    manual_dir = tmp_path / "manual_instances" / "demo" / "sources"
    manual_dir.mkdir(parents=True)
    (manual_dir / "manual.toml").write_text(
        'id = "manual_demo"\n'
        'address = "https://example.org"\n'
        "[files]\n"
        'export = "https://example.org/export"\n'
        "[manual_check]\n"
        'reason = "No overview page."\n'
        "month = 7\n"
        "[ingest]\n"
        'file = "instances/demo/sources/manual.toml"\n'
        'entry = "[files].export"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("WATCH_SOURCES_ROOT", str(tmp_path / "manual_instances"))
    monkeypatch.setenv("WATCH_TODAY", "2026-12-22")
    res_off = subprocess.run(
        ["bash", str(watch_script), "check"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_off.returncode == 0, res_off.stderr
    assert "manual check due in July" in res_off.stdout

    monkeypatch.setenv("WATCH_TODAY", "2026-07-06")
    res_due = subprocess.run(
        ["bash", str(watch_script), "check"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_due.returncode == 0, res_due.stderr
    assert "Manual check due (July)" in res_due.stdout
    assert "instances/demo/sources/manual.toml" in res_due.stdout
    assert "[files].export" in res_due.stdout


@pytest.mark.unit
@pytest.mark.parametrize(
    "name", ["population", "core_budget_debt", "real_tax_comparison", "budget_bylaw_tax_rates"]
)
def test_unseeded_statistics_source_reports_missing_baseline(name: str) -> None:
    """H1: a checked-in [files] source without a recorded baseline reports it rather than staying quiet."""
    toml_path = REPO_ROOT / "instances" / "malente" / "sources" / f"{name}.toml"
    src = dataclasses.replace(load_source(toml_path), delay_seconds=0)
    urls = [u for _, u in src.files]
    pages_map = {
        str(httpx.URL(src.base + p)): "".join(f'<a href="{u}">f</a>' for u in urls)
        for p in src.pages
    }
    file_headers = {
        str(httpx.URL(u)): {"content-length": "1000", "etag": '"1000"', "content-type": "text/csv"}
        for u in urls
    }
    file_headers[str(httpx.URL(urls[-1]))] = {
        "content-length": "2222",
        "etag": '"2222"',
        "content-type": "text/csv",
    }

    def handle(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if request.method == "GET":
            return httpx.Response(200, text=pages_map[u]) if u in pages_map else httpx.Response(404)
        if u in file_headers:
            return httpx.Response(200, headers=file_headers[u])
        return httpx.Response(404)

    _, report = run(
        src,
        read_state(toml_path.with_suffix(".state.json")),
        client(src, handle),
        full=False,
        today=date(2027, 1, 11),
    )
    assert not report.empty(), f"{name}: unseeded [files] source must report missing baseline"


@pytest.mark.unit
def test_state_document_no_longer_linked_change_is_reported() -> None:
    """H2: a known state document no page links any more is reported when replaced at the publisher."""
    src = Source(
        id="demo_budget",
        base=BASE,
        user_agent="test",
        keywords=("haushalt",),
        pages=("/p",),
        delay_seconds=0,
    )
    old = Document(
        f"{BASE}/nachtrag_haushalt_2025.pdf",
        "",
        "",
        "supplementary_budget",
        2025,
        100,
        None,
        '"100"',
    )
    cur = Document(f"{BASE}/haushalt_2026.pdf", "x", "", "budget_plan", 2026, 5, None, '"5"')

    def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path == "/p":
            return httpx.Response(200, text='<a href="/haushalt_2026.pdf">x</a>')
        if request.url.path == "/nachtrag_haushalt_2025.pdf":
            return httpx.Response(200, headers={"content-length": "999", "etag": '"999"'})
        if request.url.path == "/haushalt_2026.pdf":
            return httpx.Response(200, headers={"content-length": "5", "etag": '"5"'})
        return httpx.Response(404)

    _, report = run(src, [old, cur], client(src, handle), full=False, today=date(2027, 1, 11))
    assert [(b.bytes, a.url, a.bytes) for b, a in report.changed] == [
        (100, f"{BASE}/nachtrag_haushalt_2025.pdf", 999)
    ]


@pytest.mark.unit
def test_unlinked_declared_files_are_head_checked_for_change_and_404(tmp_path: Path) -> None:
    """M1: a declared [files] entry that no page links is checked by HEAD for change and 404."""
    src = Source(
        id="demo_unlinked",
        base=BASE,
        user_agent="test",
        pages=("/overview",),
        file_pattern=r"\.xlsx$",
        extensions=(".xlsx",),
        files=(
            ("2020", f"{BASE}/archive/legacy_2020.pdf"),
            ("2024", f"{BASE}/files/current_2024.xlsx"),
        ),
        delay_seconds=0,
    )
    headers: dict[str, dict[str, str]] = {
        "/archive/legacy_2020.pdf": {"content-length": "500", "etag": '"p1"'},
        "/files/current_2024.xlsx": {"content-length": "900", "etag": '"x1"'},
    }

    def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path == "/overview":
            # Only 2024 is linked; 2020 PDF is declared only in [files].
            return httpx.Response(200, text='<a href="/files/current_2024.xlsx">2024</a>')
        if request.url.path in headers:
            return httpx.Response(200, headers=headers[request.url.path])
        return httpx.Response(404)

    now, _ = run(src, [], client(src, handle), full=False, today=date(2027, 1, 11))
    state_file = tmp_path / "state.json"
    write_state(state_file, src, now, datetime(2027, 1, 11, tzinfo=UTC))

    # Change on the unlinked [files] PDF is reported.
    headers["/archive/legacy_2020.pdf"] = {"content-length": "777", "etag": '"p2"'}
    _, report_changed = run(
        src, read_state(state_file), client(src, handle), full=False, today=date(2027, 1, 11)
    )
    assert [a.url for _, a in report_changed.changed] == [f"{BASE}/archive/legacy_2020.pdf"]

    # 404 on the unlinked [files] PDF is reported as vanished.
    del headers["/archive/legacy_2020.pdf"]
    _, report_gone = run(
        src, read_state(state_file), client(src, handle), full=False, today=date(2027, 1, 11)
    )
    assert [d.url for d in report_gone.vanished] == [f"{BASE}/archive/legacy_2020.pdf"]


@pytest.mark.unit
def test_withdrawn_files_entry_settles_after_update(tmp_path: Path) -> None:
    """M2: after a person records state with --update, a withdrawn [files] entry stops reopening."""
    src = Source(
        id="demo_withdrawn",
        base=BASE,
        user_agent="test",
        pages=("/p",),
        file_pattern=r"\.pdf$",
        files=(
            ("2023", f"{BASE}/a23.pdf"),
            ("2024", f"{BASE}/a24.pdf"),
        ),
        delay_seconds=0,
    )

    def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path == "/p":
            return httpx.Response(200, text='<a href="/a24.pdf">x</a>')
        if request.url.path == "/a24.pdf":
            return httpx.Response(200, headers={"content-length": "5", "etag": '"5"'})
        return httpx.Response(404)

    now, r1 = run(src, [], client(src, handle), full=False, today=date(2027, 1, 11))
    assert [d.url for d in r1.vanished] == [f"{BASE}/a23.pdf"]

    state_file = tmp_path / "withdrawn.state.json"
    write_state(state_file, src, now, datetime(2027, 1, 11, tzinfo=UTC))
    _, r2 = run(
        src, read_state(state_file), client(src, handle), full=False, today=date(2027, 1, 18)
    )
    assert r2.empty()


@pytest.mark.unit
@pytest.mark.parametrize(
    "title",
    [
        "Jahresabschluss 2025 der Abwasserbeseitigung",
        "Gebührenhaushalt 2027",
        "Haushaltsplan 2027 mit Beiträgen der Ortsteile",
    ],
)
def test_exclude_does_not_drop_budget_documents_found_before(title: str) -> None:
    """M3: exclude words only narrow the broad 'nachtrag' match and never veto core keywords."""
    budget_toml = REPO_ROOT / "instances" / "malente" / "sources" / "budget_documents.toml"
    src = load_source(budget_toml)
    assert describe(f"{BASE}/x.pdf", title, src) is not None

    # Every committed document in budget_documents.state.json retains its kind and year.
    state_docs = read_state(budget_toml.with_suffix(".state.json"))
    assert state_docs
    for doc in state_docs:
        assert describe(doc.url, doc.title, src) == (doc.kind, doc.year)


@pytest.mark.unit
def test_one_dead_notice_does_not_hide_other_finds_and_still_errors() -> None:
    """M4: a single dead notice or 403 file still reports other finds and records the error."""
    src = Source(
        id="demo_partial",
        base=BASE,
        user_agent="test",
        keywords=("haushalt",),
        pages=("/p",),
        listings=(Listing("/n", "/n/", pages=1),),
        delay_seconds=0,
    )

    def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            if request.url.path == "/p":
                return httpx.Response(200, text='<a href="/haushalt_2027.pdf">x</a>')
            if request.url.path == "/n":
                return httpx.Response(200, text='<a href="/n/haushalt-alt">Haushalt alt</a>')
            return httpx.Response(404)
        if request.url.path == "/haushalt_2027.pdf":
            return httpx.Response(200, headers={"content-length": "5", "etag": '"5"'})
        if request.url.path == "/haushalt_2024.pdf":
            return httpx.Response(403)
        return httpx.Response(404)

    old_403 = Document(
        f"{BASE}/haushalt_2024.pdf", "old", "/p", "budget_plan", 2024, 10, None, '"10"'
    )
    _, report = run(src, [old_403], client(src, handle), full=False, today=date(2027, 1, 11))
    assert [d.url for d in report.new] == [f"{BASE}/haushalt_2027.pdf"]
    assert len(report.errors) == 2


@pytest.mark.unit
def test_watch_sources_script_passes_every_real_instance_toml_to_discover(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """L2: running watch-sources.sh over real instances/ invokes discover on every source TOML."""
    watch_script = REPO_ROOT / "scripts" / "watch-sources.sh"
    recorded = tmp_path / "seen.txt"
    stub = tmp_path / "stub_python.sh"
    stub.write_text(
        "#!/usr/bin/env bash\n"
        '[ "$2" = malenter.discover ] || exit 0\n'
        f'printf "%s\\n" "$3" >> "{recorded}"\n',
        encoding="utf-8",
    )
    stub.chmod(0o755)

    monkeypatch.delenv("WATCH_SOURCES_ROOT", raising=False)
    monkeypatch.setenv("WATCH_PYTHON", str(stub))
    res = subprocess.run(
        ["bash", str(watch_script), "check"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, res.stderr
    seen = sorted(
        line.strip() for line in recorded.read_text(encoding="utf-8").splitlines() if line.strip()
    )
    expected = sorted(
        p.relative_to(REPO_ROOT).as_posix()
        for p in [
            *(REPO_ROOT / "instances").glob("*/sources/*.toml"),
            *(REPO_ROOT / "packages").glob("*/src/*/data/catalogue/country/publishers/*.toml"),
            *(REPO_ROOT / "packages").glob("*/src/*/data/catalogue/states/*/publishers/*.toml"),
        ]
    )
    assert seen == expected


@pytest.mark.unit
def test_watch_sources_script_reports_election_records_that_are_due(tmp_path: Path) -> None:
    """The weekly check asks each instance with hand-kept election records once, and says what is due."""
    for name in ("demo", "none", "votes_only"):
        (tmp_path / "inst" / name / "sources").mkdir(parents=True)
        (tmp_path / "inst" / name / "sources" / "a.toml").write_text("", encoding="utf-8")
    elections = tmp_path / "inst" / "demo" / "elections"
    elections.mkdir()
    for name in ("coming.toml", "council.toml"):
        (elections / name).write_text("", encoding="utf-8")
    votes_only_elections = tmp_path / "inst" / "votes_only" / "elections"
    votes_only_elections.mkdir()
    (votes_only_elections / "votes.toml").write_text("", encoding="utf-8")
    calls = tmp_path / "calls.log"
    stub = tmp_path / "python.sh"
    stub.write_text(
        "#!/usr/bin/env bash\n"
        '[ "$2" = wahlen ] || exit 0\n'
        f'echo "$*" >> "{calls}"\n'
        'echo "coming.toml: coming[0]: past"\n'
        "exit 1\n",
        encoding="utf-8",
    )
    bodies = tmp_path / "bodies.md"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(
        "#!/usr/bin/env bash\n"
        '[ "$1 $2" = "issue create" ] || exit 0\n'
        f'{{ echo "TITLE $4"; cat "${{@: -1}}"; }} >> "{bodies}"\n',
        encoding="utf-8",
    )
    for script in (stub, gh):
        script.chmod(0o755)

    def watch(mode: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(REPO_ROOT / "scripts" / "watch-sources.sh"), mode],
            cwd=REPO_ROOT,
            env={
                "PATH": f"{bin_dir}:/usr/bin:/bin",
                "WATCH_SOURCES_ROOT": str(tmp_path / "inst"),
                "WATCH_PYTHON": str(stub),
                "WATCH_TODAY": "2027-05-01",
            },
            capture_output=True,
            text=True,
            check=False,
        )

    checked = watch("check")
    assert checked.returncode == 0, checked.stderr
    assert "coming[0]: past" in checked.stdout
    assert calls.read_text(encoding="utf-8").splitlines() == [
        f"-m wahlen records --instance {tmp_path}/inst/demo --today 2027-05-01",
        f"-m wahlen records --instance {tmp_path}/inst/votes_only --today 2027-05-01",
    ]
    assert not bodies.exists()

    issued = watch("issue")
    assert issued.returncode == 0, issued.stderr
    body = bodies.read_text(encoding="utf-8")
    assert "TITLE Records due: demo/elections" in body
    assert "TITLE Records due: votes_only/elections" in body
    assert "- coming.toml: coming[0]: past" in body
    assert "docs/development/elections-records.md" in body


@pytest.mark.unit
def test_budget_issue_markdown_has_no_broken_nested_backticks() -> None:
    """L6: the rendered issue for budget_documents has no nested backticks on the Entry line."""
    budget_toml = REPO_ROOT / "instances" / "malente" / "sources" / "budget_documents.toml"
    src = load_source(budget_toml)
    rep = Report(
        new=[
            Document(
                f"{BASE}/Haushaltsplan_2027.pdf",
                "Haushaltsplan 2027",
                "/finanzen",
                "budget_plan",
                2027,
                1024,
                "Mon, 11 Jan 2027 10:00:00 GMT",
                None,
            )
        ]
    )
    body = markdown(rep, src, source_path=budget_toml.relative_to(REPO_ROOT))
    entry_lines = [line for line in body.splitlines() if line.startswith("- Entry:")]
    assert len(entry_lines) == 1
    assert entry_lines[0].count("`") == 2, f"broken nested backticks in: {entry_lines[0]}"


@pytest.mark.unit
def test_manual_check_settles_for_the_year_after_update(tmp_path: Path) -> None:
    """L7: recording a completed manual check with --update silences later weeks in that month."""
    toml = tmp_path / "manual.toml"
    toml.write_text(
        'id = "demo_manual"\n'
        'address = "https://example.org/portal"\n'
        "[files]\n"
        'export = "https://example.org/export/1"\n'
        "[manual_check]\n"
        'reason = "Dynamic export at one fixed URL."\n'
        "month = 7\n"
        "[ingest]\n"
        'file = "instances/demo/sources/manual.toml"\n'
        'entry = "[files].export"\n',
        encoding="utf-8",
    )
    state = tmp_path / "manual.state.json"

    # First Monday of July: due (exit 3), and --update records completion.
    assert main([str(toml), "--state", str(state), "--update", "--today", "2027-07-05"]) == 3
    assert state.is_file()

    # Second Monday of the same July: already done -> exit 0.
    assert main([str(toml), "--state", str(state), "--today", "2027-07-12"]) == 0

    # Next year's July: due again -> exit 3.
    assert main([str(toml), "--state", str(state), "--today", "2028-07-03"]) == 3


@pytest.mark.unit
def test_linked_but_404_state_doc_and_files_entry_are_vanished(tmp_path: Path) -> None:
    """M1: a known state document or [files] entry that is still linked but answers 404 is vanished."""
    old = [
        Document(f"{BASE}/haushalt_2025.pdf", "a", "/p", "budget_plan", 2025, 100),
        Document(f"{BASE}/haushalt_2026.pdf", "b", "/p", "budget_plan", 2026, 5),
    ]

    def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(
                200,
                text='<a href="/haushalt_2025.pdf">a</a><a href="/haushalt_2026.pdf">b</a>',
            )
        if request.url.path == "/haushalt_2026.pdf":
            return httpx.Response(200, headers={"content-length": "5"})
        return httpx.Response(404)

    # Case 1: state document still linked on page, answering 404.
    src_state = Source(
        id="demo_linked_404_state",
        base=BASE,
        user_agent="test",
        keywords=("haushalt",),
        pages=("/p",),
        delay_seconds=0,
    )
    now_state, rep_state = run(
        src_state, old, client(src_state, handle), full=False, today=date(2027, 1, 11)
    )
    assert [d.url for d in rep_state.vanished] == [f"{BASE}/haushalt_2025.pdf"]
    assert [d.url for d in now_state] == [f"{BASE}/haushalt_2026.pdf"]

    # Case 2: [files] entry still linked on page, answering 404; settles after --update.
    src_files = Source(
        id="demo_linked_404_files",
        base=BASE,
        user_agent="test",
        file_pattern=r"haushalt",
        pages=("/p",),
        files=(
            ("2025", f"{BASE}/haushalt_2025.pdf"),
            ("2026", f"{BASE}/haushalt_2026.pdf"),
        ),
        delay_seconds=0,
    )
    now_files, rep_files = run(
        src_files, old, client(src_files, handle), full=False, today=date(2027, 1, 11)
    )
    assert [d.url for d in rep_files.vanished] == [f"{BASE}/haushalt_2025.pdf"]
    state_file = tmp_path / "linked404.state.json"
    write_state(state_file, src_files, now_files, datetime(2027, 1, 11, tzinfo=UTC))
    _, rep_after_update = run(
        src_files,
        read_state(state_file),
        client(src_files, handle),
        full=False,
        today=date(2027, 1, 18),
    )
    assert rep_after_update.empty()


@pytest.mark.unit
def test_unencoded_umlaut_link_matches_percent_encoded_files_entry() -> None:
    """L2: a page link with plain 'Ö' or lowercase '%c3%96' matches the canonical [files] URL."""
    debt_toml = REPO_ROOT / "instances" / "malente" / "sources" / "core_budget_debt.toml"
    src = dataclasses.replace(load_source(debt_toml), delay_seconds=0)
    url_2023 = dict(src.files)["2023"]
    url_2022 = dict(src.files)["2022"]
    raw_umlaut = url_2023.replace("%C3%96", "Ö")
    lower_pct = url_2022.replace("%C3%96", "%c3%96")
    head_counts: dict[str, int] = {}

    def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(
                200,
                text=f'<a href="{raw_umlaut}">2023</a><a href="{lower_pct}">2022</a>',
            )
        key = str(request.url)
        head_counts[key] = head_counts.get(key, 0) + 1
        return httpx.Response(200, headers={"content-length": "5", "etag": '"5"'})

    state_docs = [Document(u, k, "files", "debt_table", None, 5, None, '"5"') for k, u in src.files]
    _, rep = run(src, state_docs, client(src, handle), full=False, today=date(2027, 1, 11))
    assert rep.new == []
    assert rep.empty()
    assert all(count == 1 for count in head_counts.values()), head_counts


@pytest.mark.unit
def test_main_exits_4_on_partial_error_and_watch_sources_issue_handles_3_and_4(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """L3: main() exits 4 when findings and errors coexist, and watch-sources.sh opens/updates issues."""
    # Part 1: discover.main() exits 4 and writes the report containing both findings and errors.
    toml = tmp_path / "partial.toml"
    toml.write_text(
        'id = "demo_partial_cli"\n'
        f'base = "{BASE}"\n'
        'user_agent = "test"\n'
        "delay_seconds = 0\n"
        'pages = ["/p"]\n'
        "[[listings]]\n"
        'url = "/n"\n'
        'entry_prefix = "/n/"\n'
        "pages = 1\n"
        "[match]\n"
        'keywords = ["haushalt"]\n',
        encoding="utf-8",
    )
    state_file = tmp_path / "partial.state.json"
    report_file = tmp_path / "partial.md"

    def handle_partial(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            if request.url.path == "/p":
                return httpx.Response(200, text='<a href="/haushalt_2027.pdf">Plan 2027</a>')
            if request.url.path == "/n":
                return httpx.Response(200, text='<a href="/n/haushalt-alt">Haushalt alt</a>')
            return httpx.Response(404)
        if request.url.path == "/haushalt_2027.pdf":
            return httpx.Response(200, headers={"content-length": "5", "etag": '"5"'})
        return httpx.Response(404)

    real_client = httpx.Client

    def fake_httpx_client(*args: object, **kwargs: object) -> httpx.Client:
        kwargs["transport"] = httpx.MockTransport(handle_partial)
        return real_client(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr("malenter.discover.httpx.Client", fake_httpx_client)
    rc = main(
        [
            str(toml),
            "--state",
            str(state_file),
            "--report",
            str(report_file),
            "--today",
            "2027-01-11",
        ]
    )
    assert rc == 4
    report_text = report_file.read_text(encoding="utf-8")
    assert "### New" in report_text
    assert "### Errors" in report_text

    # Part 2: watch-sources.sh issue mode with stubbed gh and WATCH_PYTHON exiting 3 and 4.
    watch_script = REPO_ROOT / "scripts" / "watch-sources.sh"
    src_dir = tmp_path / "inst" / "demo" / "sources"
    src_dir.mkdir(parents=True)
    (src_dir / "alpha.toml").write_text('id = "alpha"\n', encoding="utf-8")
    (src_dir / "beta.toml").write_text('id = "beta"\n', encoding="utf-8")

    gh_log = tmp_path / "gh_calls.log"
    gh_bodies = tmp_path / "gh_bodies"
    gh_bodies.mkdir()
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()

    # Fake gh supports label create, issue list, issue create, issue view, issue edit, issue comment.
    existing_issue_flag = tmp_path / "existing_issue.txt"
    fake_gh = fake_bin / "gh"
    fake_gh.write_text(
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        f'printf "%s\\n" "$*" >> "{gh_log}"\n'
        'if [ "$1" = "label" ]; then exit 0; fi\n'
        'if [ "$1" = "issue" ] && [ "$2" = "list" ]; then\n'
        f'  if [ -f "{existing_issue_flag}" ]; then\n'
        '    case "$*" in\n'
        '      *"Source changed: demo/alpha"*) echo "42" ;;\n'
        "    esac\n"
        "  fi\n"
        "  exit 0\n"
        "fi\n"
        'if [ "$1" = "issue" ] && [ "$2" = "view" ]; then\n'
        '  echo "stale body"\n'
        "  exit 0\n"
        "fi\n"
        'if [ "$1" = "issue" ] && { [ "$2" = "create" ] || [ "$2" = "edit" ]; }; then\n'
        '  body_file=""\n'
        '  prev=""\n'
        '  for arg in "$@"; do\n'
        '    if [ "$prev" = "--body-file" ]; then body_file="$arg"; fi\n'
        '    prev="$arg"\n'
        "  done\n"
        '  if [ -n "$body_file" ]; then\n'
        f'    cp "$body_file" "{gh_bodies}/$(wc -l < "{gh_log}").md"\n'
        "  fi\n"
        "  exit 0\n"
        "fi\n"
        "exit 0\n",
        encoding="utf-8",
    )
    fake_gh.chmod(0o755)

    fake_py = tmp_path / "fake_python.sh"
    fake_py.write_text(
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        'toml="$3"\n'
        'report=""\n'
        'prev=""\n'
        'for arg in "$@"; do\n'
        '  if [ "$prev" = "--report" ]; then report="$arg"; fi\n'
        '  prev="$arg"\n'
        "done\n"
        'case "$toml" in\n'
        '  *alpha.toml) printf "## alpha\\n\\n### New\\n- doc-a\\n" > "$report"; exit 3 ;;\n'
        '  *beta.toml)  printf "## beta\\n\\n### New\\n- doc-b\\n\\n### Check errors\\n- 404\\n" > "$report"; exit 4 ;;\n'
        "esac\n"
        "exit 0\n",
        encoding="utf-8",
    )
    fake_py.chmod(0o755)

    monkeypatch.setenv("WATCH_SOURCES_ROOT", str(tmp_path / "inst"))
    monkeypatch.setenv("WATCH_PYTHON", str(fake_py))
    monkeypatch.delenv("WATCH_TODAY", raising=False)

    # First run: alpha exits 3 (creates issue), beta exits 4 (creates issue AND script exits 1).
    res1 = subprocess.run(
        [
            "bash",
            "-c",
            'PATH="$1:$PATH" exec bash "$2" issue',
            "_",
            str(fake_bin),
            str(watch_script),
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res1.returncode == 1, f"exit 4 must make script exit 1:\n{res1.stdout}\n{res1.stderr}"
    calls1 = gh_log.read_text(encoding="utf-8")
    assert "issue create --title Source changed: demo/alpha" in calls1
    assert "issue create --title Source changed: demo/beta" in calls1
    bodies = "\n".join(p.read_text(encoding="utf-8") for p in sorted(gh_bodies.glob("*.md")))
    assert "doc-a" in bodies
    assert "doc-b" in bodies
    assert "### Check errors" in bodies

    # Second run: alpha already has open issue #42 with stale body -> edit + comment; remove beta -> exit 0.
    (src_dir / "beta.toml").unlink()
    existing_issue_flag.write_text("1", encoding="utf-8")
    gh_log.write_text("", encoding="utf-8")
    res2 = subprocess.run(
        [
            "bash",
            "-c",
            'PATH="$1:$PATH" exec bash "$2" issue',
            "_",
            str(fake_bin),
            str(watch_script),
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res2.returncode == 0, res2.stderr
    calls2 = gh_log.read_text(encoding="utf-8")
    assert "issue edit 42" in calls2
    assert "issue comment 42" in calls2


@pytest.mark.unit
def test_listing_notice_exclude_applies_to_notice_title_not_attachment_name() -> None:
    """L5: a clean supplement notice linking an attachment named 'Anlage Beiträge' is not dropped."""
    budget_toml = REPO_ROOT / "instances" / "malente" / "sources" / "budget_documents.toml"
    src = dataclasses.replace(
        load_source(budget_toml),
        base=BASE,
        pages=(),
        listings=(Listing("/bekanntmachungen", "/bekanntmachungen/", pages=1),),
        probes=(),
        delay_seconds=0,
    )

    def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            if request.url.path == "/bekanntmachungen":
                return httpx.Response(
                    200,
                    text=(
                        '<a href="/bekanntmachungen/1-nachtragssatzung-2027">1. Nachtragssatzung 2027</a>'
                        '<a href="/bekanntmachungen/nachtrag-hundesteuer-2027">'
                        "1. Nachtragssatzung zur Hundesteuersatzung 2027</a>"
                    ),
                )
            if request.url.path == "/bekanntmachungen/1-nachtragssatzung-2027":
                return httpx.Response(
                    200,
                    text=(
                        '<a href="/files/Anlage_Beitragsuebersicht.pdf">Anlage Beitragsübersicht</a>'
                        '<a href="/files/Anlage_Gebuehren.pdf">Anlage Gebühren</a>'
                    ),
                )
            return httpx.Response(404)
        if request.url.path in (
            "/files/Anlage_Beitragsuebersicht.pdf",
            "/files/Anlage_Gebuehren.pdf",
        ):
            return httpx.Response(200, headers={"content-length": "42", "etag": '"42"'})
        return httpx.Response(404)

    _, rep = run(src, [], client(src, handle), full=False, today=date(2027, 1, 11))
    assert [(d.url, d.kind, d.year) for d in rep.new] == [
        (f"{BASE}/files/Anlage_Beitragsuebersicht.pdf", "supplementary_budget", 2027),
        (f"{BASE}/files/Anlage_Gebuehren.pdf", "supplementary_budget", 2027),
    ]


@pytest.mark.unit
def test_ingest_entry_with_inner_backticks_uses_longer_code_fence() -> None:
    """L6: _code_span wraps an ingest entry containing backticks in a longer CommonMark fence."""
    src = Source(
        id="demo_fence",
        base=BASE,
        user_agent="test",
        pages=("/p",),
        ingest=IngestTarget(
            file="instances/demo/sources/demo.toml",
            entry="run `discover --update` here",
        ),
        delay_seconds=0,
    )
    rep = Report(new=[Document(f"{BASE}/a.pdf", "A", "/p", "budget_plan", 2027, 10)])
    body = markdown(rep, src)
    assert "- Entry: ``run `discover --update` here``" in body


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("1. Nachtrag zur Satzung über Straßenausbaubeiträge", None),
        ("2. Nachtrag zur Marktsatzung", None),
        ("1. Nachtrag zur Feuerwehrsatzung", None),
        ("1. Nachtragssatzung 2026 mit Beitragssätzen", ("supplementary_budget", 2026)),
    ],
)
def test_malente_amendments_of_statutes_are_no_supplementary_budget(
    title: str, expected: tuple[str, int] | None
) -> None:
    """The words that leave out a statute's amendment leave no supplement out."""
    source = load_source(REPO_ROOT / "instances" / "malente" / "sources" / "budget_documents.toml")
    assert describe(f"{BASE}/nachtrag.pdf", title, source) == expected


def test_one_broken_link_hides_no_other_document() -> None:
    """A link with an impossible port is left out; the document beside it is found."""
    html = '<a href="https://a.example:443x/f.pdf">Flyer</a><a href="/plan_2027.pdf">Plan</a>'
    assert file_links(html, f"{BASE}/finanzen") == [(f"{BASE}/plan_2027.pdf", "Plan")]


@pytest.mark.unit
def test_state_preserves_load_metadata_across_discovery_runs(tmp_path: Path) -> None:
    """archive_path, fetched_at, order and skip_reason survive read_state -> run -> write_state."""
    state_file = tmp_path / "budget.state.json"
    initial, _ = run(SOURCE, [], client(), full=False, today=date(2026, 12, 16))
    assert len(initial) >= 2
    initial[0].archive_path = "Finanzen/plan.pdf"
    initial[0].fetched_at = "2026-12-16"
    initial[0].order = 1
    initial[1].archive_path = "Aktuelles/notice.pdf"
    initial[1].skip_reason = "Notice only, carries no budget tables."

    write_state(state_file, SOURCE, initial, datetime(2026, 12, 16, tzinfo=UTC))
    loaded = read_state(state_file)
    assert loaded[0].archive_path == "Finanzen/plan.pdf"
    assert loaded[0].fetched_at == "2026-12-16"
    assert loaded[0].order == 1
    assert loaded[0].skip_reason is None
    assert loaded[1].archive_path == "Aktuelles/notice.pdf"
    assert loaded[1].skip_reason == "Notice only, carries no budget tables."
    assert loaded[1].fetched_at is None

    refreshed, report = run(SOURCE, loaded, client(), full=False, today=date(2026, 12, 17))
    assert report.empty()
    write_state(state_file, SOURCE, refreshed, datetime(2026, 12, 17, tzinfo=UTC))

    raw = json.loads(state_file.read_text(encoding="utf-8"))
    by_url = {entry["url"]: entry for entry in raw["documents"]}
    first = by_url[initial[0].url]
    second = by_url[initial[1].url]
    assert first["archive_path"] == "Finanzen/plan.pdf"
    assert first["fetched_at"] == "2026-12-16"
    assert first["order"] == 1
    assert "skip_reason" not in first
    assert second["archive_path"] == "Aktuelles/notice.pdf"
    assert second["skip_reason"] == "Notice only, carries no budget tables."
    assert "fetched_at" not in second
    assert "order" not in second


@pytest.mark.unit
def test_withdrawn_archived_document_keeps_load_metadata_and_settles(tmp_path: Path) -> None:
    """M1: a withdrawn page-discovered document keeps its load metadata and settles after update."""
    state_file = tmp_path / "budget.state.json"
    docs, _ = run(SOURCE, [], client(), full=False, today=date(2026, 12, 16))
    gone_doc = dataclasses.replace(
        docs[0],
        url=f"{BASE}/old/plan_2019_removed.pdf",
        archive_path="2026-12-16/Finanzen/plan_2019.pdf",
        fetched_at="2026-12-16",
        order=1,
    )
    write_state(state_file, SOURCE, [*docs, gone_doc], datetime(2026, 12, 16, tzinfo=UTC))

    # First run after publisher removes the file: reported in vanished, but retained with load metadata.
    after_first, report_first = run(
        SOURCE, read_state(state_file), client(), full=False, today=date(2026, 12, 17)
    )
    assert [d.url for d in report_first.vanished] == [gone_doc.url]
    write_state(state_file, SOURCE, after_first, datetime(2026, 12, 17, tzinfo=UTC))

    saved_docs = {d.url: d for d in read_state(state_file)}
    assert gone_doc.url in saved_docs
    retained = saved_docs[gone_doc.url]
    assert retained.withdrawn is True
    assert retained.archive_path == "2026-12-16/Finanzen/plan_2019.pdf"
    assert retained.fetched_at == "2026-12-16"
    assert retained.order == 1

    # Second run after --update: withdrawn archived document stays settled and keeps its metadata.
    after_second, report_second = run(
        SOURCE, read_state(state_file), client(), full=False, today=date(2026, 12, 18)
    )
    assert report_second.empty()
    assert gone_doc.url in {d.url for d in after_second}


@pytest.mark.unit
def test_r2_m1_superseded_entry_for_same_url_survives_discover_update(tmp_path: Path) -> None:
    """M1: a superseded version sharing a URL with the active entry survives discover --update."""
    state_file = tmp_path / "budget.state.json"
    docs, _ = run(SOURCE, [], client(), full=False, today=date(2026, 12, 16))
    active = dataclasses.replace(
        docs[0],
        archive_path="2027-01-10/Plans/plan_2025.pdf",
        fetched_at="2027-01-10",
        order=1,
    )
    superseded = dataclasses.replace(
        docs[0],
        bytes=1,
        last_modified="Mon, 01 Dec 2026 08:00:00 GMT",
        withdrawn=True,
        archive_path="2026-12-16/Plans/plan_2025.pdf",
        skip_reason="Superseded by 2027-01-10 version at the same address.",
    )
    write_state(
        state_file,
        SOURCE,
        [active, superseded, *docs[1:]],
        datetime(2027, 1, 10, tzinfo=UTC),
    )

    after, report = run(
        SOURCE, read_state(state_file), client(), full=False, today=date(2027, 1, 11)
    )
    assert report.empty()
    same_url = [d for d in after if d.url == docs[0].url]
    assert sorted(d.archive_path or "" for d in same_url) == [
        "2026-12-16/Plans/plan_2025.pdf",
        "2027-01-10/Plans/plan_2025.pdf",
    ]
    loaded = [d for d in same_url if d.skip_reason is None]
    assert len(loaded) == 1
    assert loaded[0].archive_path == "2027-01-10/Plans/plan_2025.pdf"
    assert loaded[0].fetched_at == "2027-01-10"
    assert loaded[0].order == 1


@pytest.mark.unit
def test_r2_m1_changed_document_does_not_carry_old_archive_path_onto_new_metadata() -> None:
    """M1: when a document changes on the server, --update must not attach the old archive_path."""
    docs, _ = run(SOURCE, [], client(), full=False, today=date(2026, 12, 16))
    previous = dataclasses.replace(
        docs[0],
        bytes=1,
        last_modified="Mon, 01 Dec 2026 08:00:00 GMT",
        archive_path="2026-12-16/Plans/plan_2025.pdf",
        fetched_at="2026-12-16",
        order=1,
    )

    after, report = run(
        SOURCE, [previous, *docs[1:]], client(), full=False, today=date(2027, 1, 10)
    )
    assert len(report.changed) == 1
    same_url = [d for d in after if d.url == previous.url]
    live = [d for d in same_url if d.skip_reason is None]
    assert len(live) == 1
    assert live[0].bytes == docs[0].bytes
    assert live[0].archive_path is None
    assert live[0].fetched_at is None
    assert live[0].order is None
    archived_old = [d for d in same_url if d.archive_path == "2026-12-16/Plans/plan_2025.pdf"]
    assert len(archived_old) == 1
    assert archived_old[0].bytes == 1
    assert archived_old[0].skip_reason is not None


@pytest.mark.unit
def test_no_source_is_told_who_asks() -> None:
    """A user agent says that a program reads; it names no site, address or project."""
    sources = {
        path: tomllib.loads(path.read_text(encoding="utf-8"))
        for path in sorted((REPO_ROOT / "instances").glob("*/sources/*.toml"))
    }
    agents = {path.name: raw["user_agent"] for path, raw in sources.items() if "user_agent" in raw}

    assert agents
    named = re.compile(r"://|@|[a-z0-9-]+\.[a-z]{2,}", re.IGNORECASE)
    assert not {name: agent for name, agent in agents.items() if named.search(agent)}
