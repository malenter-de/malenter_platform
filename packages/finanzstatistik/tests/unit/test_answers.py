"""Unit tests for ``finanzstatistik.answers`` against ``spec/api/finanzstatistik.openapi.yaml``."""

from __future__ import annotations

import math
import re
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg
import pytest

from finanzstatistik.answers import (
    IndicatorRow,
    PublishedFinanceStatsRelease,
    SeriesBreakRow,
    get_finance_stats,
    list_finance_stats_areas,
    load_release,
)
from finanzstatistik.freeze import load_contract_validator
from finanzstatistik.indicators import require_indicator
from finanzstatistik.release import SourceInfo
from malenter.freeze import ProblemError, ReleaseRow

pytestmark = pytest.mark.unit

OPENAPI_SPEC = Path(__file__).resolve().parents[4] / "spec" / "api" / "finanzstatistik.openapi.yaml"

SAMPLE_DEBT_SOURCE = SourceInfo(
    key="musterland_core_budget_debt",
    title="Schulden der kommunalen Kernhaushalte im Musterland (Gemeindetabelle)",
    publisher="Statistisches Landesamt Musterland",
    address="https://opendata.example.invalid",
    licence="DL-DE-BY-2.0",
)

SAMPLE_WEGWEISER_SOURCE = SourceInfo(
    key="wegweiser_finances",
    title="Wegweiser Kommune – Finanzen",
    publisher="Bertelsmann Stiftung",
    address="https://www.wegweiser-kommune.de",
    licence="CC0-1.0",
)


def _sample_release() -> PublishedFinanceStatsRelease:
    return PublishedFinanceStatsRelease(
        release=ReleaseRow(
            release_id=1,
            dataset_id="finanzstatistik",
            label="2026-12-18.1",
            released_at=datetime(2026, 12, 18, 14, 30, tzinfo=UTC),
            licence="DL-DE-BY-2.0",
            ars="999950028028",
            area_name="Musterstadt",
            note="Initial release",
        ),
        sources=(SAMPLE_DEBT_SOURCE, SAMPLE_WEGWEISER_SOURCE),
        rows=(
            # Deliberately unsorted in input to prove deterministic sorting.
            IndicatorRow(
                ars="999950028028",
                area_name="Musterstadt",
                fiscal_year=2024,
                indicator="grundsteuer_b_per_resident",
                value=Decimal("225.00"),
                unit="EUR_per_resident",
                source_key=SAMPLE_WEGWEISER_SOURCE.key,
                source_title=SAMPLE_WEGWEISER_SOURCE.title,
                publisher=SAMPLE_WEGWEISER_SOURCE.publisher,
                licence=SAMPLE_WEGWEISER_SOURCE.licence,
                official_url="https://wegweiser.example.invalid/export.csv",
                sha256="b" * 64,
            ),
            IndicatorRow(
                ars="999950001001",
                area_name="Altdorf",
                fiscal_year=2024,
                indicator="debt_core_total",
                value=Decimal("500000.00"),
                unit="EUR",
                source_key=SAMPLE_DEBT_SOURCE.key,
                source_title=SAMPLE_DEBT_SOURCE.title,
                publisher=SAMPLE_DEBT_SOURCE.publisher,
                licence=SAMPLE_DEBT_SOURCE.licence,
                official_url="https://stats.example.invalid/debt_2024.xlsx",
                sha256="a" * 64,
            ),
            IndicatorRow(
                ars="999950028028",
                area_name="Musterstadt",
                fiscal_year=2024,
                indicator="debt_core_total",
                value=Decimal("16400000.00"),
                unit="EUR",
                source_key=SAMPLE_DEBT_SOURCE.key,
                source_title=SAMPLE_DEBT_SOURCE.title,
                publisher=SAMPLE_DEBT_SOURCE.publisher,
                licence=SAMPLE_DEBT_SOURCE.licence,
                official_url="https://stats.example.invalid/debt_2024.xlsx",
                sha256="a" * 64,
            ),
            IndicatorRow(
                ars="999950028028",
                area_name="Musterstadt",
                fiscal_year=2022,
                indicator="debt_core_total",
                value=Decimal("14500000.00"),
                unit="EUR",
                source_key=SAMPLE_DEBT_SOURCE.key,
                source_title=SAMPLE_DEBT_SOURCE.title,
                publisher=SAMPLE_DEBT_SOURCE.publisher,
                licence=SAMPLE_DEBT_SOURCE.licence,
                official_url="https://stats.example.invalid/debt_2022.xlsx",
                sha256="c" * 64,
            ),
            IndicatorRow(
                ars="999950028028",
                area_name="Musterstadt",
                fiscal_year=2021,
                indicator="debt_non_public_total",
                value=Decimal("12000000.00"),
                unit="EUR",
                source_key=SAMPLE_DEBT_SOURCE.key,
                source_title=SAMPLE_DEBT_SOURCE.title,
                publisher=SAMPLE_DEBT_SOURCE.publisher,
                licence=SAMPLE_DEBT_SOURCE.licence,
                official_url="https://stats.example.invalid/debt_2021.xlsx",
                sha256="d" * 64,
            ),
            IndicatorRow(
                ars="999950028028",
                area_name="Musterstadt",
                fiscal_year=2022,
                indicator="grundsteuer_b_per_resident",
                value=Decimal("-0.00"),
                unit="EUR_per_resident",
                source_key=SAMPLE_WEGWEISER_SOURCE.key,
                source_title=SAMPLE_WEGWEISER_SOURCE.title,
                publisher=SAMPLE_WEGWEISER_SOURCE.publisher,
                licence=SAMPLE_WEGWEISER_SOURCE.licence,
                official_url="https://wegweiser.example.invalid/export.csv",
                sha256="b" * 64,
            ),
        ),
    )


def test_list_finance_stats_areas_sorts_by_ars_reports_years_and_validates() -> None:
    validator = load_contract_validator(OPENAPI_SPEC)
    sample = _sample_release()
    payload = list_finance_stats_areas(sample)
    validator.validate("listFinanceStatsAreas", "/v1/finance-stats", payload)

    assert payload == {
        "release": {
            "label": "2026-12-18.1",
            "released_at": "2026-12-18T14:30:00Z",
            "licence": "DL-DE-BY-2.0",
        },
        "sources": [SAMPLE_DEBT_SOURCE.to_dict(), SAMPLE_WEGWEISER_SOURCE.to_dict()],
        "areas": [
            {
                "ars": "999950001001",
                "name": "Altdorf",
                "first_year": 2024,
                "last_year": 2024,
                "years": [2024],
            },
            {
                "ars": "999950028028",
                "name": "Musterstadt",
                "first_year": 2021,
                "last_year": 2024,
                "years": [2021, 2022, 2024],
            },
        ],
    }


def test_get_finance_stats_orders_indicators_and_years_omits_missing_and_rejects_unknown() -> None:
    validator = load_contract_validator(OPENAPI_SPEC)
    sample = _sample_release()

    musterstadt = get_finance_stats(sample, "999950028028")
    validator.validate("getFinanceStats", "/v1/finance-stats/999950028028", musterstadt)
    assert musterstadt["area"] == {"ars": "999950028028", "name": "Musterstadt"}
    assert musterstadt["sources"] == [
        SAMPLE_DEBT_SOURCE.to_dict(),
        SAMPLE_WEGWEISER_SOURCE.to_dict(),
    ]
    assert [ind["code"] for ind in musterstadt["indicators"]] == [
        "debt_core_total",
        "debt_non_public_total",
        "grundsteuer_b_per_resident",
    ]

    debt_total_meta = require_indicator("debt_core_total")
    assert musterstadt["indicators"][0] == {
        "code": "debt_core_total",
        "label_de": debt_total_meta.label_de,
        "label_en": debt_total_meta.label_en,
        "unit": "EUR",
        "source_key": SAMPLE_DEBT_SOURCE.key,
        "source_wording": debt_total_meta.source_wording,
        "values": [
            {"fiscal_year": 2022, "value": 14500000.0},
            {"fiscal_year": 2024, "value": 16400000.0},
        ],
    }
    # 2023 has no value for grundsteuer_b_per_resident and is omitted; -0.00 becomes +0.0.
    grundsteuer_values = musterstadt["indicators"][2]["values"]
    assert grundsteuer_values == [
        {"fiscal_year": 2022, "value": 0.0},
        {"fiscal_year": 2024, "value": 225.0},
    ]
    assert math.copysign(1.0, grundsteuer_values[0]["value"]) == 1.0

    # Altdorf only cites the debt source, so its sources list contains only that source.
    altdorf = get_finance_stats(sample, "999950001001")
    validator.validate("getFinanceStats", "/v1/finance-stats/999950001001", altdorf)
    assert altdorf["sources"] == [SAMPLE_DEBT_SOURCE.to_dict()]
    assert [ind["code"] for ind in altdorf["indicators"]] == ["debt_core_total"]

    with pytest.raises(ProblemError) as err_info:
        get_finance_stats(sample, "999999999999")
    assert err_info.value.code == "unknown_area"
    assert err_info.value.status == 404
    assert err_info.value.allowed == ("999950001001", "999950028028")


def test_answers_use_latest_official_name_when_area_rows_carry_two_names() -> None:
    validator = load_contract_validator(OPENAPI_SPEC)
    renamed = PublishedFinanceStatsRelease(
        release=_sample_release().release,
        sources=(SAMPLE_DEBT_SOURCE,),
        rows=(
            IndicatorRow(
                ars="999950028028",
                area_name="Neustadt",
                fiscal_year=2024,
                indicator="debt_core_total",
                value=Decimal("100.00"),
                unit="EUR",
                source_key=SAMPLE_DEBT_SOURCE.key,
                source_title=SAMPLE_DEBT_SOURCE.title,
                publisher=SAMPLE_DEBT_SOURCE.publisher,
                licence=SAMPLE_DEBT_SOURCE.licence,
                official_url="https://stats.example.invalid/debt_2024.xlsx",
                sha256="a" * 64,
            ),
            IndicatorRow(
                ars="999950028028",
                area_name="Altstadt",
                fiscal_year=2022,
                indicator="debt_core_total",
                value=Decimal("90.00"),
                unit="EUR",
                source_key=SAMPLE_DEBT_SOURCE.key,
                source_title=SAMPLE_DEBT_SOURCE.title,
                publisher=SAMPLE_DEBT_SOURCE.publisher,
                licence=SAMPLE_DEBT_SOURCE.licence,
                official_url="https://stats.example.invalid/debt_2022.xlsx",
                sha256="c" * 64,
            ),
        ),
    )

    area_list = list_finance_stats_areas(renamed)
    validator.validate("listFinanceStatsAreas", "/v1/finance-stats", area_list)
    assert area_list["areas"][0]["name"] == "Neustadt"

    stats = get_finance_stats(renamed, "999950028028")
    validator.validate("getFinanceStats", "/v1/finance-stats/999950028028", stats)
    assert stats["area"] == {"ars": "999950028028", "name": "Neustadt"}


_RELATION_REF_RE = re.compile(
    r"\b(?:FROM|JOIN|INTO|UPDATE|TABLE)\s+([a-z_][a-z0-9_]*(?:\.[a-z_][a-z0-9_]*)?)",
    re.IGNORECASE,
)
_QUALIFIED_IDENT_RE = re.compile(r"\b([a-z_][a-z0-9_]*)\.([a-z_][a-z0-9_]*)\b", re.IGNORECASE)
_ALIAS_RE = re.compile(
    r"\b(?:FROM|JOIN)\s+[a-z_][a-z0-9_]*(?:\.[a-z_][a-z0-9_]*)?\s+(?:AS\s+)?([a-z_][a-z0-9_]*)\b",
    re.IGNORECASE,
)
_STRING_LITERAL_RE = re.compile(r"'(?:''|[^'])*'")
_SQL_KEYWORDS = frozenset(
    {
        "WHERE",
        "ORDER",
        "GROUP",
        "LIMIT",
        "JOIN",
        "INNER",
        "LEFT",
        "RIGHT",
        "FULL",
        "CROSS",
        "ON",
        "USING",
        "UNION",
        "HAVING",
        "SET",
    }
)
_ALLOWED_RELATIONS = frozenset(
    {
        "published.release",
        "published.source",
        "published.finanzstatistik_indicator",
        "published.finanzstatistik_break",
    }
)


def test_answers_read_sources_and_rows_from_published_alone_under_malenter_api() -> None:
    """``list_finance_stats_areas(conn)`` and ``get_finance_stats(conn, ars)`` read ``published.*`` only."""
    validator = load_contract_validator(OPENAPI_SPEC)
    cet = timezone(timedelta(hours=1))
    rel_ts = datetime(2026, 12, 18, 15, 30, tzinfo=cet)

    class _FakeApiRoleCur:
        """Fake cursor enforcing ``malenter_api`` privileges (SELECT on ``published.*`` only)."""

        def __init__(self, source_rows: list[tuple[Any, ...]]) -> None:
            self._source_rows = source_rows
            self._one: Any = None
            self._all: list[Any] = []

        def __enter__(self) -> _FakeApiRoleCur:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, _params: Any = None) -> _FakeApiRoleCur:
            q = " ".join(query.split())
            q_no_strings = _STRING_LITERAL_RE.sub("''", q)
            if not q_no_strings.upper().startswith("SELECT "):
                msg = f"permission denied for non-SELECT statement under malenter_api: {q}"
                raise psycopg.errors.InsufficientPrivilege(msg)

            relations = {rel.lower() for rel in _RELATION_REF_RE.findall(q_no_strings)}
            if not relations or not relations.issubset(_ALLOWED_RELATIONS):
                msg = (
                    f"permission denied for relation outside published schema: {sorted(relations)}"
                )
                raise psycopg.errors.InsufficientPrivilege(msg)

            aliases = {
                alias.lower()
                for alias in _ALIAS_RE.findall(q_no_strings)
                if alias.upper() not in _SQL_KEYWORDS
            }
            for qualifier, _name in _QUALIFIED_IDENT_RE.findall(q_no_strings):
                if qualifier.lower() not in (aliases | {"published"}):
                    msg = f"permission denied for schema/qualifier {qualifier!r} under malenter_api"
                    raise psycopg.errors.InsufficientPrivilege(msg)

            if relations == {"published.release"}:
                self._one = (
                    1,
                    "finanzstatistik",
                    "2026-12-18.1",
                    rel_ts,
                    "DL-DE-BY-2.0",
                    "999950028028  ",
                    "Musterstadt",
                    None,
                )
            elif relations == {"published.source"}:
                self._all = list(self._source_rows)
            elif relations == {"published.finanzstatistik_indicator"}:
                self._all = [
                    (
                        "999950028028  ",
                        "Musterstadt",
                        2024,
                        "debt_core_total",
                        Decimal("16400000.00"),
                        "EUR",
                        SAMPLE_DEBT_SOURCE.key,
                        SAMPLE_DEBT_SOURCE.title,
                        SAMPLE_DEBT_SOURCE.publisher,
                        SAMPLE_DEBT_SOURCE.licence,
                        "https://stats.example.invalid/debt_2024.xlsx",
                        f"{'a' * 64}  ",
                    ),
                    (
                        "999950028028  ",
                        "Musterstadt",
                        2024,
                        "grundsteuer_b_per_resident",
                        Decimal("225.00"),
                        "EUR_per_resident",
                        SAMPLE_WEGWEISER_SOURCE.key,
                        SAMPLE_WEGWEISER_SOURCE.title,
                        SAMPLE_WEGWEISER_SOURCE.publisher,
                        SAMPLE_WEGWEISER_SOURCE.licence,
                        "https://wegweiser.example.invalid/export.csv",
                        f"{'b' * 64}  ",
                    ),
                ]
            elif relations == {"published.finanzstatistik_break"}:
                self._all = [
                    (
                        "999950028028  ",
                        "debt_core_total",
                        SAMPLE_DEBT_SOURCE.key,
                        2024,
                        "definition",
                        "Neuer Schuldenbegriff ab 2024.",
                        "Expanded debt definition from 2024.",
                    )
                ]
            else:
                msg = f"unexpected multi-table query under fake malenter_api cursor: {q}"
                raise psycopg.errors.InsufficientPrivilege(msg)
            return self

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> list[Any]:
            return self._all

    class _FakeConn:
        def __init__(self, source_rows: list[tuple[Any, ...]]) -> None:
            self.cur = _FakeApiRoleCur(source_rows)

        def cursor(self) -> _FakeApiRoleCur:
            return self.cur

    valid_sources = [
        (
            SAMPLE_DEBT_SOURCE.key,
            SAMPLE_DEBT_SOURCE.title,
            SAMPLE_DEBT_SOURCE.publisher,
            SAMPLE_DEBT_SOURCE.address,
            SAMPLE_DEBT_SOURCE.licence,
        ),
        (
            SAMPLE_WEGWEISER_SOURCE.key,
            SAMPLE_WEGWEISER_SOURCE.title,
            SAMPLE_WEGWEISER_SOURCE.publisher,
            SAMPLE_WEGWEISER_SOURCE.address,
            SAMPLE_WEGWEISER_SOURCE.licence,
        ),
    ]

    conn: Any = _FakeConn(valid_sources)
    loaded = load_release(conn)
    assert loaded.release.ars == "999950028028"
    assert loaded.sources == (SAMPLE_DEBT_SOURCE, SAMPLE_WEGWEISER_SOURCE)
    assert loaded.rows[0].ars == "999950028028"
    assert loaded.rows[0].sha256 == "a" * 64

    areas = list_finance_stats_areas(conn)
    validator.validate("listFinanceStatsAreas", "/v1/finance-stats", areas)
    assert areas["sources"] == [SAMPLE_DEBT_SOURCE.to_dict(), SAMPLE_WEGWEISER_SOURCE.to_dict()]

    stats = get_finance_stats(conn, "999950028028")
    validator.validate("getFinanceStats", "/v1/finance-stats/999950028028", stats)
    assert [i["code"] for i in stats["indicators"]] == [
        "debt_core_total",
        "grundsteuer_b_per_resident",
    ]
    assert stats["indicators"][0]["breaks"] == [
        {
            "fiscal_year": 2024,
            "kind": "definition",
            "text_de": "Neuer Schuldenbegriff ab 2024.",
            "text_en": "Expanded debt definition from 2024.",
        }
    ]
    assert "breaks" not in stats["indicators"][1]

    # Empty, unlicensed, or incomplete published.source rows fail clearly.
    for bad_sources in (
        [],
        [
            (
                SAMPLE_DEBT_SOURCE.key,
                SAMPLE_DEBT_SOURCE.title,
                SAMPLE_DEBT_SOURCE.publisher,
                SAMPLE_DEBT_SOURCE.address,
                None,
            )
        ],
        [valid_sources[0]],  # missing wegweiser_finances referenced by row 2
    ):
        with pytest.raises(ValueError, match=r"published\.source"):
            load_release(_FakeConn(bad_sources))  # type: ignore[arg-type]


def test_get_finance_stats_sorts_breaks_and_validates_against_openapi() -> None:
    validator = load_contract_validator(OPENAPI_SPEC)
    base = _sample_release()
    with_breaks = PublishedFinanceStatsRelease(
        release=base.release,
        sources=base.sources,
        rows=base.rows,
        breaks=(
            SeriesBreakRow(
                ars="999950028028",
                indicator="debt_core_total",
                source_key=SAMPLE_DEBT_SOURCE.key,
                fiscal_year=2024,
                kind="source",
                text_de="Neue Quelle ab 2024.",
                text_en="New source from 2024.",
            ),
            SeriesBreakRow(
                ars="999950028028",
                indicator="debt_core_total",
                source_key=SAMPLE_DEBT_SOURCE.key,
                fiscal_year=2024,
                kind="definition",
                text_de="Neue Abgrenzung ab 2024.",
                text_en="New definition from 2024.",
            ),
        ),
    )
    payload = get_finance_stats(with_breaks, "999950028028")
    validator.validate("getFinanceStats", "/v1/finance-stats/999950028028", payload)
    by_code = {item["code"]: item for item in payload["indicators"]}
    assert [b["kind"] for b in by_code["debt_core_total"]["breaks"]] == ["definition", "source"]
    assert "breaks" not in by_code["debt_non_public_total"]


def test_get_finance_stats_filters_breaks_per_area_in_multi_area_release() -> None:
    """Two areas in one release each see only their own breaks (L3)."""
    validator = load_contract_validator(OPENAPI_SPEC)
    base = _sample_release()
    multi_area = PublishedFinanceStatsRelease(
        release=base.release,
        sources=base.sources,
        rows=base.rows,
        breaks=(
            SeriesBreakRow(
                ars="999950028028",
                indicator="debt_core_total",
                source_key=SAMPLE_DEBT_SOURCE.key,
                fiscal_year=2023,
                kind="definition",
                text_de="Bruch nur für Musterstadt.",
                text_en="Break only for Musterstadt.",
            ),
            SeriesBreakRow(
                ars="999950001001",
                indicator="debt_core_total",
                source_key=SAMPLE_DEBT_SOURCE.key,
                fiscal_year=2024,
                kind="source",
                text_de="Bruch nur für Altdorf.",
                text_en="Break only for Altdorf.",
            ),
        ),
    )

    musterstadt = get_finance_stats(multi_area, "999950028028")
    validator.validate("getFinanceStats", "/v1/finance-stats/999950028028", musterstadt)
    m_by_code = {item["code"]: item for item in musterstadt["indicators"]}
    assert m_by_code["debt_core_total"]["breaks"] == [
        {
            "fiscal_year": 2023,
            "kind": "definition",
            "text_de": "Bruch nur für Musterstadt.",
            "text_en": "Break only for Musterstadt.",
        }
    ]

    altdorf = get_finance_stats(multi_area, "999950001001")
    validator.validate("getFinanceStats", "/v1/finance-stats/999950001001", altdorf)
    a_by_code = {item["code"]: item for item in altdorf["indicators"]}
    assert a_by_code["debt_core_total"]["breaks"] == [
        {
            "fiscal_year": 2024,
            "kind": "source",
            "text_de": "Bruch nur für Altdorf.",
            "text_en": "Break only for Altdorf.",
        }
    ]


def test_get_finance_stats_emits_optional_page_when_present_and_omits_when_null() -> None:
    """``FiscalYearValue.page`` is emitted when set and omitted when null, matching OpenAPI."""
    validator = load_contract_validator(OPENAPI_SPEC)
    base = _sample_release()
    paged = PublishedFinanceStatsRelease(
        release=base.release,
        sources=(SAMPLE_DEBT_SOURCE,),
        rows=(
            IndicatorRow(
                ars="999950028028",
                area_name="Musterstadt",
                fiscal_year=2023,
                indicator="debt_core_total",
                value=Decimal("15000000.00"),
                unit="EUR",
                source_key=SAMPLE_DEBT_SOURCE.key,
                source_title=SAMPLE_DEBT_SOURCE.title,
                publisher=SAMPLE_DEBT_SOURCE.publisher,
                licence=SAMPLE_DEBT_SOURCE.licence,
                official_url="https://stats.example.invalid/debt_2023.pdf",
                sha256="a" * 64,
                page=3,
            ),
            IndicatorRow(
                ars="999950028028",
                area_name="Musterstadt",
                fiscal_year=2024,
                indicator="debt_core_total",
                value=Decimal("16400000.00"),
                unit="EUR",
                source_key=SAMPLE_DEBT_SOURCE.key,
                source_title=SAMPLE_DEBT_SOURCE.title,
                publisher=SAMPLE_DEBT_SOURCE.publisher,
                licence=SAMPLE_DEBT_SOURCE.licence,
                official_url="https://stats.example.invalid/debt_2024.xlsx",
                sha256="b" * 64,
                page=None,
            ),
        ),
    )
    payload = get_finance_stats(paged, "999950028028")
    validator.validate("getFinanceStats", "/v1/finance-stats/999950028028", payload)
    assert payload["indicators"][0]["values"] == [
        {"fiscal_year": 2023, "value": 15000000.0, "page": 3},
        {"fiscal_year": 2024, "value": 16400000.0},
    ]


def test_load_release_preserves_non_null_page_into_answers() -> None:
    """L1: load_release reads non-null page from published.finanzstatistik_indicator into answers."""
    validator = load_contract_validator(OPENAPI_SPEC)
    bylaw_src = SourceInfo(
        key="musterstadt_budget_bylaw_tax_rates",
        title="Haushaltssatzungen der Gemeinde Musterstadt",
        publisher="Gemeinde Musterstadt",
        address="https://musterstadt.example.invalid/finanzen",
        licence="CC-PDM-1.0",
    )

    class _PagedApiCur:
        def __init__(self) -> None:
            self._one: Any = None
            self._all: list[Any] = []

        def __enter__(self) -> _PagedApiCur:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, _params: Any = None) -> _PagedApiCur:
            q = " ".join(query.split())
            if "FROM published.release" in q:
                self._one = (
                    1,
                    "finanzstatistik",
                    "2026-12-22.1",
                    datetime(2026, 12, 22, 12, 0, tzinfo=UTC),
                    "DL-DE-BY-2.0",
                    "999950028028  ",
                    "Musterstadt",
                    None,
                )
            elif "FROM published.source" in q:
                self._all = [
                    (
                        SAMPLE_DEBT_SOURCE.key,
                        SAMPLE_DEBT_SOURCE.title,
                        SAMPLE_DEBT_SOURCE.publisher,
                        SAMPLE_DEBT_SOURCE.address,
                        SAMPLE_DEBT_SOURCE.licence,
                    ),
                    (
                        bylaw_src.key,
                        bylaw_src.title,
                        bylaw_src.publisher,
                        bylaw_src.address,
                        bylaw_src.licence,
                    ),
                ]
            elif "FROM published.finanzstatistik_indicator" in q:
                self._all = [
                    (
                        "999950028028  ",
                        "Musterstadt",
                        2024,
                        "debt_core_total",
                        Decimal("16400000.00"),
                        "EUR",
                        SAMPLE_DEBT_SOURCE.key,
                        SAMPLE_DEBT_SOURCE.title,
                        SAMPLE_DEBT_SOURCE.publisher,
                        SAMPLE_DEBT_SOURCE.licence,
                        "https://stats.example.invalid/debt_2024.xlsx",
                        f"{'a' * 64}  ",
                        None,
                    ),
                    (
                        "999950028028  ",
                        "Musterstadt",
                        2025,
                        "bylaw_property_tax_a_rate",
                        Decimal("515.00"),
                        "percent",
                        bylaw_src.key,
                        bylaw_src.title,
                        bylaw_src.publisher,
                        bylaw_src.licence,
                        "https://musterstadt.example.invalid/satzung_2025.pdf",
                        f"{'b' * 64}  ",
                        3,
                    ),
                ]
            elif "FROM published.finanzstatistik_break" in q:
                self._all = []
            return self

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> list[Any]:
            return self._all

    class _PagedApiConn:
        def cursor(self) -> _PagedApiCur:
            return _PagedApiCur()

    loaded = load_release(_PagedApiConn())  # type: ignore[arg-type]
    pages_by_code = {r.indicator: r.page for r in loaded.rows}
    assert pages_by_code == {"debt_core_total": None, "bylaw_property_tax_a_rate": 3}

    payload = get_finance_stats(loaded, "999950028028")
    validator.validate("getFinanceStats", "/v1/finance-stats/999950028028", payload)
    by_code = {ind["code"]: ind["values"] for ind in payload["indicators"]}
    assert by_code["debt_core_total"] == [{"fiscal_year": 2024, "value": 16400000.0}]
    assert by_code["bylaw_property_tax_a_rate"] == [
        {"fiscal_year": 2025, "value": 515.0, "page": 3}
    ]
