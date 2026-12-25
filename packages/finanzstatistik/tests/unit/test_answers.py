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
    assert [{k: v for k, v in s.items() if k != "files"} for s in musterstadt["sources"]] == [
        SAMPLE_DEBT_SOURCE.to_dict(),
        SAMPLE_WEGWEISER_SOURCE.to_dict(),
    ]
    assert musterstadt["sources"][0]["files"] == [
        {
            "official_url": "https://stats.example.invalid/debt_2024.xlsx",
            "sha256": "a" * 64,
            "years": [2024],
        },
        {
            "official_url": "https://stats.example.invalid/debt_2022.xlsx",
            "sha256": "c" * 64,
            "years": [2022],
        },
        {
            "official_url": "https://stats.example.invalid/debt_2021.xlsx",
            "sha256": "d" * 64,
            "years": [2021],
        },
    ]
    assert [ind["code"] for ind in musterstadt["indicators"]] == [
        "debt_core_total",
        "debt_non_public_total",
        "grundsteuer_b_per_resident",
    ]

    debt_total_meta = require_indicator("debt_core_total")
    debt_ind = musterstadt["indicators"][0]
    assert debt_ind["code"] == "debt_core_total"
    assert debt_ind["label_de"] == debt_total_meta.label_de
    assert debt_ind["label_en"] == debt_total_meta.label_en
    assert debt_ind["unit"] == "EUR"
    assert debt_ind["source_key"] == SAMPLE_DEBT_SOURCE.key
    assert debt_ind["source_wording"] == debt_total_meta.source_wording
    assert debt_ind["subject"] == "debt_total"
    assert debt_ind["side"] == "neutral"
    assert debt_ind["is_primary"] is True
    assert [
        (v["fiscal_year"], v["value"], v["value_exact"], v["value_cents"])
        for v in debt_ind["values"]
    ] == [
        (2022, 14500000.0, "14500000.00", 1450000000),
        (2024, 16400000.0, "16400000.00", 1640000000),
    ]
    # 2023 has no value for grundsteuer_b_per_resident and is omitted; -0.00 becomes +0.0 / "0.00".
    grundsteuer_values = musterstadt["indicators"][2]["values"]
    assert [
        (v["fiscal_year"], v["value"], v["value_exact"], v["value_cents"])
        for v in grundsteuer_values
    ] == [
        (2022, 0.0, "0.00", 0),
        (2024, 225.0, "225.00", 22500),
    ]
    assert math.copysign(1.0, grundsteuer_values[0]["value"]) == 1.0

    # Altdorf only cites the debt source, so its sources list contains only that source.
    altdorf = get_finance_stats(sample, "999950001001")
    validator.validate("getFinanceStats", "/v1/finance-stats/999950001001", altdorf)
    assert [{k: v for k, v in s.items() if k != "files"} for s in altdorf["sources"]] == [
        SAMPLE_DEBT_SOURCE.to_dict()
    ]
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
        "published.finanzstatistik_history_check",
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
            elif relations == {"published.finanzstatistik_history_check"}:
                self._all = [
                    (
                        "999950028028  ",
                        "ok",
                        2,
                        None,
                        "debt_core_total",
                        0,
                        [],
                        None,
                        1,
                        [],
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
    assert [
        (v["fiscal_year"], v["value"], v["value_exact"], v.get("page"))
        for v in payload["indicators"][0]["values"]
    ] == [
        (2023, 15000000.0, "15000000.00", 3),
        (2024, 16400000.0, "16400000.00", None),
    ]
    assert "page" not in payload["indicators"][0]["values"][1]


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
            elif (
                "FROM published.finanzstatistik_break" in q
                or "FROM published.finanzstatistik_history_check" in q
            ):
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
    assert [(v["fiscal_year"], v["value"], v.get("page")) for v in by_code["debt_core_total"]] == [
        (2024, 16400000.0, None)
    ]
    assert "page" not in by_code["debt_core_total"][0]
    assert [
        (v["fiscal_year"], v["value"], v["value_exact"], v.get("page"))
        for v in by_code["bylaw_property_tax_a_rate"]
    ] == [(2025, 515.0, "515.00", 3)]
    assert "value_cents" not in by_code["bylaw_property_tax_a_rate"][0]


def test_history_selections_exact_values_transitions_breaks_and_checks() -> None:
    """Req 1, 2, 3, 6: primary selection from declarations, exact amounts, transitions, breaks, extrema, checks."""
    from finanzstatistik.history import HistoryCheckRow

    validator = load_contract_validator(OPENAPI_SPEC)
    realsteuer_src = SourceInfo(
        key="stat_realsteuer",
        title="Realsteuervergleich",
        publisher="Statistisches Landesamt Musterland",
        address="https://stats.example.invalid/realsteuer",
        licence="DL-DE-BY-2.0",
    )
    bylaw_src = SourceInfo(
        key="bylaw_rates",
        title="Haushaltssatzungen Musterstadt",
        publisher="Gemeinde Musterstadt",
        address="https://musterstadt.example.invalid/satzung",
        licence="CC-PDM-1.0",
    )

    def _row(
        fy: int,
        code: str,
        val: str,
        unit: str,
        src: SourceInfo,
        url: str,
        sha: str,
        page: int | None = None,
    ) -> IndicatorRow:
        return IndicatorRow(
            ars="999950028028",
            area_name="Musterstadt",
            fiscal_year=fy,
            indicator=code,
            value=Decimal(val),
            unit=unit,
            source_key=src.key,
            source_title=src.title,
            publisher=src.publisher,
            licence=src.licence,
            official_url=url,
            sha256=sha,
            page=page,
        )

    rows = (
        # Debt: Wegweiser per-resident (primary_rank=1) vs stat office (primary_rank=2), plus total & non-public-only 2021
        _row(
            2020,
            "wegweiser_debt_core_per_resident",
            "1100.25",
            "EUR_per_resident",
            SAMPLE_WEGWEISER_SOURCE,
            "https://wegweiser.example.invalid/export.csv",
            "1" * 64,
        ),
        _row(
            2022,
            "wegweiser_debt_core_per_resident",
            "1245.60",
            "EUR_per_resident",
            SAMPLE_WEGWEISER_SOURCE,
            "https://wegweiser.example.invalid/export.csv",
            "1" * 64,
        ),
        _row(
            2024,
            "wegweiser_debt_core_per_resident",
            "1285.75",
            "EUR_per_resident",
            SAMPLE_WEGWEISER_SOURCE,
            "https://wegweiser.example.invalid/export.csv",
            "1" * 64,
        ),
        _row(
            2022,
            "debt_core_per_resident",
            "1252.53",
            "EUR_per_resident",
            SAMPLE_DEBT_SOURCE,
            "https://stats.example.invalid/d22.xlsx",
            "2" * 64,
        ),
        _row(
            2024,
            "debt_core_per_resident",
            "1289.22",
            "EUR_per_resident",
            SAMPLE_DEBT_SOURCE,
            "https://stats.example.invalid/d24.xlsx",
            "3" * 64,
        ),
        _row(
            2022,
            "debt_core_total",
            "12400000.00",
            "EUR",
            SAMPLE_DEBT_SOURCE,
            "https://stats.example.invalid/d22.xlsx",
            "2" * 64,
        ),
        _row(
            2024,
            "debt_core_total",
            "13150000.00",
            "EUR",
            SAMPLE_DEBT_SOURCE,
            "https://stats.example.invalid/d24.xlsx",
            "3" * 64,
        ),
        _row(
            2021,
            "debt_non_public_total",
            "11800000.00",
            "EUR",
            SAMPLE_DEBT_SOURCE,
            "https://stats.example.invalid/d21.xlsx",
            "4" * 64,
        ),
        _row(
            2022,
            "debt_non_public_total",
            "12050000.00",
            "EUR",
            SAMPLE_DEBT_SOURCE,
            "https://stats.example.invalid/d22.xlsx",
            "2" * 64,
        ),
        # Taxes: shared pre-split 2010..2011, then split income/turnover 2012..2024
        _row(
            2010,
            "shared_taxes_share",
            "4000000.00",
            "EUR",
            realsteuer_src,
            "https://stats.example.invalid/r10.csv",
            "5" * 64,
        ),
        _row(
            2011,
            "shared_taxes_share",
            "4200000.00",
            "EUR",
            realsteuer_src,
            "https://stats.example.invalid/r11.csv",
            "5" * 64,
        ),
        _row(
            2012,
            "income_tax_share",
            "3800000.00",
            "EUR",
            realsteuer_src,
            "https://stats.example.invalid/r12.xlsx",
            "6" * 64,
        ),
        _row(
            2012,
            "turnover_tax_share",
            "500000.00",
            "EUR",
            realsteuer_src,
            "https://stats.example.invalid/r12.xlsx",
            "6" * 64,
        ),
        _row(
            2024,
            "property_tax_b_revenue",
            "2400000.00",
            "EUR",
            realsteuer_src,
            "https://stats.example.invalid/r24.xlsx",
            "7" * 64,
        ),
        _row(
            2024,
            "trade_tax_revenue",
            "3100000.00",
            "EUR",
            realsteuer_src,
            "https://stats.example.invalid/r24.xlsx",
            "7" * 64,
        ),
        _row(
            2024,
            "income_tax_share",
            "6500000.00",
            "EUR",
            realsteuer_src,
            "https://stats.example.invalid/r24.xlsx",
            "7" * 64,
        ),
        _row(
            2024,
            "turnover_tax_share",
            "750000.00",
            "EUR",
            realsteuer_src,
            "https://stats.example.invalid/r24.xlsx",
            "7" * 64,
        ),
        # Tax rates: statistics 2020..2024 + bylaw 2023..2026 (overlap 2023..2024 exact, continuation 2025..2026)
        _row(
            2020,
            "property_tax_b_rate",
            "385.00",
            "percent",
            realsteuer_src,
            "https://stats.example.invalid/r20.xlsx",
            "8" * 64,
        ),
        _row(
            2023,
            "property_tax_b_rate",
            "420.00",
            "percent",
            realsteuer_src,
            "https://stats.example.invalid/r23.xlsx",
            "9" * 64,
        ),
        _row(
            2024,
            "property_tax_b_rate",
            "420.00",
            "percent",
            realsteuer_src,
            "https://stats.example.invalid/r24.xlsx",
            "7" * 64,
        ),
        _row(
            2023,
            "bylaw_property_tax_b_rate",
            "420.00",
            "percent",
            bylaw_src,
            "https://musterstadt.example.invalid/s23.pdf",
            "a" * 64,
            page=2,
        ),
        _row(
            2024,
            "bylaw_property_tax_b_rate",
            "420.00",
            "percent",
            bylaw_src,
            "https://musterstadt.example.invalid/s24.pdf",
            "b" * 64,
            page=2,
        ),
        _row(
            2025,
            "bylaw_property_tax_b_rate",
            "510.00",
            "percent",
            bylaw_src,
            "https://musterstadt.example.invalid/s25.pdf",
            "c" * 64,
            page=3,
        ),
        _row(
            2026,
            "bylaw_property_tax_b_rate",
            "510.00",
            "percent",
            bylaw_src,
            "https://musterstadt.example.invalid/s26.pdf",
            "d" * 64,
            page=3,
        ),
        _row(
            2024,
            "trade_tax_rate",
            "385.00",
            "percent",
            realsteuer_src,
            "https://stats.example.invalid/r24.xlsx",
            "7" * 64,
        ),
        _row(
            2025,
            "bylaw_trade_tax_rate",
            "385.00",
            "percent",
            bylaw_src,
            "https://musterstadt.example.invalid/s25.pdf",
            "c" * 64,
            page=3,
        ),
        _row(
            2026,
            "bylaw_trade_tax_rate",
            "385.00",
            "percent",
            bylaw_src,
            "https://musterstadt.example.invalid/s26.pdf",
            "d" * 64,
            page=3,
        ),
    )
    breaks = (
        SeriesBreakRow(
            ars="999950028028",
            indicator="wegweiser_debt_core_per_resident",
            source_key=SAMPLE_WEGWEISER_SOURCE.key,
            fiscal_year=2022,
            kind="population_basis",
            text_de="Ab 2022 gilt der Zensus 2022.",
            text_en="From 2022 onward figures use the 2022 census.",
        ),
        SeriesBreakRow(
            ars="999950028028",
            indicator="bylaw_property_tax_b_rate",
            source_key=bylaw_src.key,
            fiscal_year=2025,
            kind="definition",
            text_de="Ab 2025 Grundsteuerreform.",
            text_en="Property tax reform from 2025.",
        ),
    )

    rel = PublishedFinanceStatsRelease(
        release=_sample_release().release,
        sources=(SAMPLE_DEBT_SOURCE, SAMPLE_WEGWEISER_SOURCE, realsteuer_src, bylaw_src),
        rows=rows,
        breaks=breaks,
    )
    payload = get_finance_stats(rel, "999950028028")
    validator.validate("getFinanceStats", "/v1/finance-stats/999950028028", payload)

    by_code = {ind["code"]: ind for ind in payload["indicators"]}
    # Primary debt per resident comes from indicator declaration (primary_rank=1).
    assert by_code["wegweiser_debt_core_per_resident"]["is_primary"] is True
    assert by_code["debt_core_per_resident"]["is_primary"] is False
    # Exact summary: first, newest, highest, lowest, interior gaps, comparable spans, unbroken tail.
    weg_sum = by_code["wegweiser_debt_core_per_resident"]["summary"]
    assert weg_sum["first"]["fiscal_year"] == 2020
    assert weg_sum["newest"]["value_exact"] == "1285.75"
    assert weg_sum["newest"]["value_cents"] == 128575
    assert weg_sum["highest"]["fiscal_year"] == 2024
    assert weg_sum["lowest"]["fiscal_year"] == 2020
    assert weg_sum["gap_years"] == [2021, 2023]
    assert len(weg_sum["comparable_spans"]) == 2
    assert weg_sum["overall_change"]["comparable"] is False
    assert weg_sum["overall_change"]["diff_exact"] is None
    assert weg_sum["unbroken_tail"]["break_year"] == 2022
    assert weg_sum["unbroken_tail"]["diff_exact"] == "40.15"
    assert weg_sum["unbroken_tail"]["diff_cents"] == 4015

    # Area history: debt, taxes, tax_rates, source transitions.
    hist = payload["history"]
    assert hist["debt"]["per_resident_code"] == "wegweiser_debt_core_per_resident"
    assert hist["debt"]["per_resident_alt_code"] == "debt_core_per_resident"
    assert hist["debt"]["non_public_only_years"] == [2021]
    assert hist["debt"]["shared_year_diff"]["fiscal_year"] == 2024
    assert hist["debt"]["shared_year_diff"]["abs_diff_exact"] == "3.47"
    assert hist["debt"]["shared_year_diff"]["abs_diff_cents"] == 347
    assert hist["debt"]["highlight"]["total_value_cents"] == 1315000000

    assert hist["taxes"]["shared_taxes_pre_split"] == {
        "code": "shared_taxes_share",
        "first_year": 2010,
        "last_year": 2011,
        "split_year": 2012,
        "years": [2010, 2011],
    }
    assert [i["subject"] for i in hist["taxes"]["newest_year_ranking"]["items"]] == [
        "income_tax",
        "trade_tax",
        "property_tax_b",
        "turnover_tax",
    ]

    rates = hist["tax_rates"]
    assert rates["source_transition"] == {
        "subject": "tax_rates",
        "from_source_key": "stat_realsteuer",
        "to_source_key": "bylaw_rates",
        "from_last_year": 2024,
        "to_first_year": 2025,
        "overlap_years": [2023, 2024],
        "verified_exact": True,
    }
    assert rates["lead_break"]["fiscal_year"] == 2025
    assert rates["latest"]["primary_property_tax_subject"] == "property_tax_b_rate"
    prop_b = next(s for s in rates["series"] if s["subject"] == "property_tax_b_rate")
    assert prop_b["summary"]["unbroken_tail"]["break_year"] == 2025
    assert prop_b["summary"]["unbroken_tail"]["last_step_change"] is None

    # Stored check enforcement: missing or stale aborts when require_stored_checks=True.
    with pytest.raises(ProblemError) as missing_exc:
        get_finance_stats(rel, "999950028028", require_stored_checks=True)
    assert missing_exc.value.code == "missing_history_checks"
    assert "release and freeze" in missing_exc.value.detail.lower()

    stale_rel = PublishedFinanceStatsRelease(
        release=rel.release,
        sources=rel.sources,
        rows=rel.rows,
        breaks=rel.breaks,
        history_checks=(
            HistoryCheckRow(
                ars="999950028028",
                status="ok",
                indicator_count=999,
                primary_debt_per_resident_code="wegweiser_debt_core_per_resident",
                primary_debt_total_code="debt_core_total",
                tax_rate_series_count=2,
                tax_rate_overlap_years=(2023, 2024),
                tax_rate_transition_year=2025,
                break_count=2,
                non_public_only_years=(2021,),
            ),
        ),
    )
    with pytest.raises(ProblemError) as stale_exc:
        get_finance_stats(stale_rel, "999950028028", require_stored_checks=True)
    assert stale_exc.value.code == "stale_history_checks"
    assert "release and freeze" in stale_exc.value.detail.lower()


def test_review1_l6_wegweiser_tax_rates_fallback_and_primary_property_tax_subject() -> None:
    """Review 1 L-6: Wegweiser-only tax rates skip orphan bylaw A; primary_property_tax_subject checks all series."""
    wegweiser_src = SourceInfo(
        key="wegweiser",
        title="Wegweiser Kommune",
        publisher="Bertelsmann Stiftung",
        address="https://wegweiser.example.invalid/daten",
        licence="CC-BY-SA-4.0",
    )
    bylaw_src = SourceInfo(
        key="bylaw_rates",
        title="Haushaltssatzungen Musterstadt",
        publisher="Gemeinde Musterstadt",
        address="https://musterstadt.example.invalid/satzung",
        licence="CC-BY-4.0",
    )

    def _row(
        fy: int,
        code: str,
        val: str,
        src: SourceInfo,
        page: int | None = None,
    ) -> IndicatorRow:
        return IndicatorRow(
            ars="999950028028",
            area_name="Musterstadt",
            fiscal_year=fy,
            indicator=code,
            value=Decimal(val),
            unit="percent",
            source_key=src.key,
            source_title=src.title,
            publisher=src.publisher,
            licence=src.licence,
            official_url=f"{src.address}/{fy}",
            sha256="a" * 64,
            page=page,
        )

    # Case (a): Wegweiser-only stats (Grundsteuer B + Gewerbesteuer) plus an orphan
    # bylaw_property_tax_a_rate line must NOT pull property_tax_a_rate into the fallback.
    base_release = _sample_release().release
    rel_weg = PublishedFinanceStatsRelease(
        release=base_release,
        sources=(wegweiser_src, bylaw_src),
        rows=(
            _row(2023, "hebesatz_grundsteuer_b", "400.00", wegweiser_src),
            _row(2024, "hebesatz_grundsteuer_b", "400.00", wegweiser_src),
            _row(2023, "hebesatz_gewerbesteuer", "385.00", wegweiser_src),
            _row(2024, "hebesatz_gewerbesteuer", "385.00", wegweiser_src),
            _row(2025, "bylaw_property_tax_a_rate", "515.00", bylaw_src, page=2),
            _row(2026, "bylaw_property_tax_a_rate", "515.00", bylaw_src, page=2),
        ),
        breaks=(),
    )
    ans_weg = get_finance_stats(rel_weg, "999950028028")
    rates_weg = ans_weg["history"]["tax_rates"]
    assert rates_weg is not None
    assert [s["subject"] for s in rates_weg["series"]] == [
        "property_tax_b_rate",
        "trade_tax_rate",
    ]
    assert rates_weg["last_year"] == 2024

    # Case (b): When property_tax_b_rate is present in the combined series but stops one year
    # before property_tax_a_rate, primary_property_tax_subject still selects property_tax_b_rate.
    realsteuer_src = SourceInfo(
        key="stat_realsteuer",
        title="Realsteuervergleich",
        publisher="Statistisches Landesamt Musterland",
        address="https://stats.example.invalid/realsteuer",
        licence="DL-DE-BY-2.0",
    )
    rel_asym = PublishedFinanceStatsRelease(
        release=base_release,
        sources=(realsteuer_src, bylaw_src),
        rows=(
            _row(2023, "property_tax_b_rate", "400.00", realsteuer_src),
            _row(2024, "property_tax_b_rate", "400.00", realsteuer_src),
            _row(2023, "property_tax_a_rate", "350.00", realsteuer_src),
            _row(2024, "property_tax_a_rate", "350.00", realsteuer_src),
            _row(2025, "bylaw_property_tax_a_rate", "515.00", bylaw_src, page=2),
        ),
        breaks=(),
    )
    ans_asym = get_finance_stats(rel_asym, "999950028028")
    rates_asym = ans_asym["history"]["tax_rates"]
    assert rates_asym is not None
    assert rates_asym["last_year"] == 2025
    assert rates_asym["latest"]["primary_property_tax_subject"] == "property_tax_b_rate"


def test_review1_m2_debt_per_resident_source_roles_declared_in_api() -> None:
    """Review 1 M-2: history.debt names per_resident_total_source_code and per_resident_other_source_code."""
    validator = load_contract_validator(OPENAPI_SPEC)
    base_release = _sample_release().release

    def _row(code: str, val: str, unit: str, src: SourceInfo) -> IndicatorRow:
        return IndicatorRow(
            ars="999950028028",
            area_name="Musterstadt",
            fiscal_year=2024,
            indicator=code,
            value=Decimal(val),
            unit=unit,
            source_key=src.key,
            source_title=src.title,
            publisher=src.publisher,
            licence=src.licence,
            official_url=f"{src.address}/2024",
            sha256="a" * 64,
        )

    # 1. Dual-source: Wegweiser primary + statistical office per-resident matching total.
    rel_dual = PublishedFinanceStatsRelease(
        release=base_release,
        sources=(SAMPLE_DEBT_SOURCE, SAMPLE_WEGWEISER_SOURCE),
        rows=(
            _row("debt_core_total", "13150000.00", "EUR", SAMPLE_DEBT_SOURCE),
            _row("debt_core_per_resident", "1240.50", "EUR_per_resident", SAMPLE_DEBT_SOURCE),
            _row(
                "wegweiser_debt_core_per_resident",
                "1243.97",
                "EUR_per_resident",
                SAMPLE_WEGWEISER_SOURCE,
            ),
        ),
        breaks=(),
    )
    ans_dual = get_finance_stats(rel_dual, "999950028028")
    validator.validate("getFinanceStats", "/v1/finance-stats/999950028028", ans_dual)
    assert ans_dual["history"]["debt"]["per_resident_total_source_code"] == "debt_core_per_resident"
    assert (
        ans_dual["history"]["debt"]["per_resident_other_source_code"]
        == "wegweiser_debt_core_per_resident"
    )

    # 2. Stat-only: single per-resident series shares the total source.
    rel_stat = PublishedFinanceStatsRelease(
        release=base_release,
        sources=(SAMPLE_DEBT_SOURCE,),
        rows=(
            _row("debt_core_total", "13150000.00", "EUR", SAMPLE_DEBT_SOURCE),
            _row("debt_core_per_resident", "1240.50", "EUR_per_resident", SAMPLE_DEBT_SOURCE),
        ),
        breaks=(),
    )
    ans_stat = get_finance_stats(rel_stat, "999950028028")
    validator.validate("getFinanceStats", "/v1/finance-stats/999950028028", ans_stat)
    assert ans_stat["history"]["debt"]["per_resident_total_source_code"] == "debt_core_per_resident"
    assert ans_stat["history"]["debt"]["per_resident_other_source_code"] is None

    # 3. Wegweiser-only: no total source, so per-resident goes into other_source_code.
    rel_weg = PublishedFinanceStatsRelease(
        release=base_release,
        sources=(SAMPLE_WEGWEISER_SOURCE,),
        rows=(
            _row(
                "wegweiser_debt_core_per_resident",
                "1243.97",
                "EUR_per_resident",
                SAMPLE_WEGWEISER_SOURCE,
            ),
        ),
        breaks=(),
    )
    ans_weg = get_finance_stats(rel_weg, "999950028028")
    validator.validate("getFinanceStats", "/v1/finance-stats/999950028028", ans_weg)
    assert ans_weg["history"]["debt"]["per_resident_total_source_code"] is None
    assert (
        ans_weg["history"]["debt"]["per_resident_other_source_code"]
        == "wegweiser_debt_core_per_resident"
    )


@pytest.mark.parametrize(
    ("bylaw_years", "shared"), [((2025,), []), ((2023, 2025), [2023])], ids=["none", "one"]
)
def test_transition_is_verified_only_where_both_sources_share_a_year(
    bylaw_years: tuple[int, ...], shared: list[int]
) -> None:
    """Two sources that never report the same year have not been compared."""
    from finanzstatistik.history import (
        PreparedSeriesInfo,
        SeriesPointInput,
        build_area_history,
        build_series_points_and_summary,
    )
    from finanzstatistik.indicators import require_indicator

    def series(code: str, source_key: str, years: tuple[int, ...]) -> PreparedSeriesInfo:
        meta = require_indicator(code)
        points = tuple(
            SeriesPointInput(year, Decimal(385), source_key, meta.source_role) for year in years
        )
        _, summary = build_series_points_and_summary(points, (), meta.unit)
        return PreparedSeriesInfo(
            code=code,
            source_key=source_key,
            unit=meta.unit,
            subject=meta.subject,
            side=meta.side,
            primary_rank=meta.primary_rank,
            source_role=meta.source_role,
            is_change=meta.is_change,
            key_indicator_order=meta.key_indicator_order,
            label_de=meta.label_de,
            label_en=meta.label_en,
            points=points,
            breaks=(),
            summary=summary,
        )

    history, _, _ = build_area_history(
        "999950028028",
        [
            series("property_tax_b_rate", "statistics", (2022, 2023)),
            series("bylaw_property_tax_b_rate", "bylaws", bylaw_years),
        ],
    )
    transition = history["tax_rates"]["source_transition"]
    assert transition["overlap_years"] == shared
    assert transition["verified_exact"] is bool(shared)
