"""Unit tests for ``bevoelkerung.answers`` against ``spec/api/bevoelkerung.openapi.yaml``."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import psycopg
import pytest

from bevoelkerung import answers as answers_mod
from bevoelkerung.answers import (
    PopulationRow,
    PublishedPopulationRelease,
    get_population,
    list_population_areas,
    load_release,
)
from bevoelkerung.freeze import load_contract_validator
from bevoelkerung.release import SourceInfo
from malenter.freeze import ProblemError, ReleaseRow

pytestmark = pytest.mark.unit

OPENAPI_SPEC = Path(__file__).resolve().parents[4] / "spec" / "api" / "bevoelkerung.openapi.yaml"

SAMPLE_SOURCE = SourceInfo(
    id="musterland_population",
    title="Bevölkerung der Gemeinden im Musterland",
    publisher="Statistisches Landesamt Musterland",
    address="https://opendata.example.invalid",
    licence="DL-DE-BY-2.0",
)

SAMPLE_HISTORY_SOURCE = SourceInfo(
    id="musterland_population_timeline",
    title="Bevölkerungsstand nach Altersgruppen in Musterstadt am 31.12.",
    publisher="Statistisches Landesamt Musterland",
    address="https://opendata.example.invalid",
    licence="DL-DE-BY-2.0",
)


def _sample_release() -> PublishedPopulationRelease:
    return PublishedPopulationRelease(
        release=ReleaseRow(
            release_id=1,
            dataset_id="bevoelkerung",
            label="2026-12-17.1",
            released_at=datetime(2026, 12, 17, 14, 30, tzinfo=UTC),
            licence="DL-DE-BY-2.0",
            ars="990550028028",
            area_name="Musterstadt",
            note="Initial release",
        ),
        source=SAMPLE_SOURCE,
        rows=(
            # Deliberately unsorted in input to prove answers sort deterministically.
            PopulationRow(
                ars="990550028028",
                area_name="Musterstadt",
                reference_date=date(2025, 12, 31),
                residents=1050,
                male=500,
                female=550,
                basis="Zensus 2022",
                official_url="https://stats.example.invalid/pop_2025.xlsx",
                sha256="c" * 64,
            ),
            PopulationRow(
                ars="990550001001",
                area_name="Altdorf",
                reference_date=date(2022, 12, 31),
                residents=500,
                male=None,
                female=None,
                basis=None,
                official_url="https://stats.example.invalid/pop_2022.xlsx",
                sha256="b" * 64,
            ),
            PopulationRow(
                ars="990550028028",
                area_name="Musterstadt",
                reference_date=date(2021, 12, 31),
                residents=1000,
                male=490,
                female=510,
                basis="Zensus 2011",
                official_url="https://stats.example.invalid/pop_2021.xlsx",
                sha256="a" * 64,
            ),
        ),
    )


def test_list_population_areas_sorts_by_ars_and_validates_against_contract() -> None:
    validator = load_contract_validator(OPENAPI_SPEC)
    sample = _sample_release()
    payload = list_population_areas(sample)
    validator.validate("listPopulationAreas", "/v1/population", payload)

    assert payload == {
        "release": {
            "label": "2026-12-17.1",
            "released_at": "2026-12-17T14:30:00Z",
            "licence": "DL-DE-BY-2.0",
        },
        "source": SAMPLE_SOURCE.to_dict(),
        "sources": [SAMPLE_SOURCE.to_entry_dict()],
        "areas": [
            {
                "ars": "990550001001",
                "name": "Altdorf",
                "first_date": "2022-12-31",
                "last_date": "2022-12-31",
            },
            {
                "ars": "990550028028",
                "name": "Musterstadt",
                "first_date": "2021-12-31",
                "last_date": "2025-12-31",
            },
        ],
    }


def test_get_population_orders_oldest_first_preserves_nulls_and_rejects_unknown_area() -> None:
    validator = load_contract_validator(OPENAPI_SPEC)
    sample = _sample_release()

    musterstadt = get_population(sample, "990550028028")
    validator.validate("getPopulation", "/v1/population/990550028028", musterstadt)
    assert musterstadt["area"] == {"ars": "990550028028", "name": "Musterstadt"}
    assert [f["reference_date"] for f in musterstadt["figures"]] == ["2021-12-31", "2025-12-31"]
    assert musterstadt["figures"][0]["basis"] == "Zensus 2011"
    assert musterstadt["figures"][1]["basis"] == "Zensus 2022"

    altdorf = get_population(sample, "990550001001")
    validator.validate("getPopulation", "/v1/population/990550001001", altdorf)
    assert altdorf["figures"] == [
        {
            "reference_date": "2022-12-31",
            "residents": 500,
            "male": None,
            "female": None,
            "basis": None,
            "official_url": "https://stats.example.invalid/pop_2022.xlsx",
            "sha256": "b" * 64,
        }
    ]

    with pytest.raises(ProblemError) as err_info:
        get_population(sample, "999999999999")
    assert err_info.value.code == "unknown_area"
    assert err_info.value.status == 404
    assert err_info.value.allowed == ("990550001001", "990550028028")


def test_answers_use_latest_official_name_when_area_rows_carry_two_names() -> None:
    """When one area's rows carry two names across reference dates, answers pick the latest (Review 4 L3)."""
    validator = load_contract_validator(OPENAPI_SPEC)
    renamed_release = PublishedPopulationRelease(
        release=_sample_release().release,
        source=SAMPLE_SOURCE,
        rows=(
            # Deliberately put the newer name first to prove chronological ordering picks it.
            PopulationRow(
                ars="990550028028",
                area_name="Neustadt",
                reference_date=date(2025, 12, 31),
                residents=1050,
                male=500,
                female=550,
                basis="Zensus 2022",
                official_url="https://stats.example.invalid/pop_2025.xlsx",
                sha256="c" * 64,
            ),
            PopulationRow(
                ars="990550028028",
                area_name="Altstadt",
                reference_date=date(2021, 12, 31),
                residents=1000,
                male=490,
                female=510,
                basis="Zensus 2011",
                official_url="https://stats.example.invalid/pop_2021.xlsx",
                sha256="a" * 64,
            ),
        ),
    )

    area_list = list_population_areas(renamed_release)
    validator.validate("listPopulationAreas", "/v1/population", area_list)
    assert area_list["areas"] == [
        {
            "ars": "990550028028",
            "name": "Neustadt",
            "first_date": "2021-12-31",
            "last_date": "2025-12-31",
        }
    ]

    population = get_population(renamed_release, "990550028028")
    validator.validate("getPopulation", "/v1/population/990550028028", population)
    assert population["area"] == {"ars": "990550028028", "name": "Neustadt"}
    assert [f["reference_date"] for f in population["figures"]] == ["2021-12-31", "2025-12-31"]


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
    {"published.release", "published.source", "published.bevoelkerung_population"}
)


def test_answers_read_source_and_rows_from_published_alone_under_malenter_api() -> None:
    """``list_population_areas(conn)`` and ``get_population(conn, ars)`` work from ``published`` alone (Req 8)."""
    assert not hasattr(answers_mod, "MissingSourceMetadataError")
    assert not hasattr(answers_mod, "load_source_from_manifest")

    validator = load_contract_validator(OPENAPI_SPEC)
    cet = timezone(timedelta(hours=2))
    rel_ts = datetime(2026, 12, 17, 16, 30, tzinfo=cet)

    class _FakeApiRoleCur:
        """Fake cursor that enforces ``malenter_api`` privileges (SELECT on ``published.*`` only)."""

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
                    "bevoelkerung",
                    "2026-12-17.1",
                    rel_ts,
                    "DL-DE-BY-2.0",
                    "990550028028  ",
                    "Musterstadt",
                    None,
                )
            elif relations == {"published.source"}:
                self._all = list(self._source_rows)
            elif relations == {"published.bevoelkerung_population"}:
                self._all = [
                    (
                        "990550028028  ",
                        "Musterstadt",
                        date(2025, 12, 31),
                        1050,
                        500,
                        550,
                        "Zensus 2022",
                        "https://stats.example.invalid/pop_2025.xlsx",
                        f"{'c' * 64}  ",
                        "musterland_population",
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
            "musterland_population",
            SAMPLE_SOURCE.title,
            SAMPLE_SOURCE.publisher,
            SAMPLE_SOURCE.address,
            SAMPLE_SOURCE.licence,
        )
    ]

    # Self-check: the fake cursor refuses joins or schema-qualified access outside published.*.
    probe_cur = _FakeApiRoleCur(valid_sources)
    for forbidden_sql in (
        "SELECT * FROM published.release JOIN core.source ON true",
        "SELECT * FROM core.source",
        "SELECT core.source.title FROM published.release",
        "DELETE FROM published.release",
    ):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            probe_cur.execute(forbidden_sql)

    conn: Any = _FakeConn(valid_sources)
    loaded = load_release(conn)
    assert loaded.release.ars == "990550028028"
    assert loaded.source == SAMPLE_SOURCE
    assert loaded.rows[0].ars == "990550028028"
    assert loaded.rows[0].sha256 == "c" * 64

    areas = list_population_areas(conn)
    validator.validate("listPopulationAreas", "/v1/population", areas)
    assert areas["source"] == SAMPLE_SOURCE.to_dict()

    pop = get_population(conn, "990550028028")
    validator.validate("getPopulation", "/v1/population/990550028028", pop)
    assert pop["source"] == SAMPLE_SOURCE.to_dict()

    # Missing or unlicensed published.source rows fail clearly.
    for bad_sources in (
        [],
        [
            (
                "musterland_population",
                SAMPLE_SOURCE.title,
                SAMPLE_SOURCE.publisher,
                SAMPLE_SOURCE.address,
                None,
            )
        ],
    ):
        with pytest.raises(ValueError, match=r"published\.source"):
            load_release(_FakeConn(bad_sources))  # type: ignore[arg-type]


def test_multi_source_answers_expose_sources_and_per_figure_source_id_and_validate() -> None:
    """Two-source release exposes ``sources`` and ``figures[].source_id`` while keeping ``source``."""
    validator = load_contract_validator(OPENAPI_SPEC)
    multi = PublishedPopulationRelease(
        release=_sample_release().release,
        source=SAMPLE_SOURCE,
        sources=(SAMPLE_SOURCE, SAMPLE_HISTORY_SOURCE),
        rows=(
            PopulationRow(
                ars="990550028028",
                area_name="Musterstadt",
                reference_date=date(2010, 12, 31),
                residents=980,
                male=None,
                female=None,
                basis="Volkszählung 1987",
                official_url="https://region.example.invalid/detail_timelineexport/999/",
                sha256="d" * 64,
                source_id="musterland_population_timeline",
            ),
            PopulationRow(
                ars="990550028028",
                area_name="Musterstadt",
                reference_date=date(2017, 12, 31),
                residents=995,
                male=None,
                female=None,
                basis="Zensus 2011",
                official_url="https://region.example.invalid/detail_timelineexport/999/",
                sha256="d" * 64,
                source_id="musterland_population_timeline",
            ),
            PopulationRow(
                ars="990550028028",
                area_name="Musterstadt",
                reference_date=date(2025, 12, 31),
                residents=1050,
                male=500,
                female=550,
                basis="Zensus 2022",
                official_url="https://stats.example.invalid/pop_2025.xlsx",
                sha256="c" * 64,
                source_id="musterland_population",
            ),
        ),
    )

    area_list = list_population_areas(multi)
    validator.validate("listPopulationAreas", "/v1/population", area_list)
    assert area_list["source"] == SAMPLE_SOURCE.to_dict()
    assert area_list["sources"] == [
        SAMPLE_SOURCE.to_entry_dict(),
        SAMPLE_HISTORY_SOURCE.to_entry_dict(),
    ]

    pop = get_population(multi, "990550028028")
    validator.validate("getPopulation", "/v1/population/990550028028", pop)
    assert pop["source"] == SAMPLE_SOURCE.to_dict()
    assert pop["sources"] == [
        SAMPLE_SOURCE.to_entry_dict(),
        SAMPLE_HISTORY_SOURCE.to_entry_dict(),
    ]
    assert [
        (f["reference_date"], f["source_id"], f["basis"], f["male"], f["female"], f["official_url"])
        for f in pop["figures"]
    ] == [
        (
            "2010-12-31",
            "musterland_population_timeline",
            "Volkszählung 1987",
            None,
            None,
            "https://region.example.invalid/detail_timelineexport/999/",
        ),
        (
            "2017-12-31",
            "musterland_population_timeline",
            "Zensus 2011",
            None,
            None,
            "https://region.example.invalid/detail_timelineexport/999/",
        ),
        (
            "2025-12-31",
            "musterland_population",
            "Zensus 2022",
            500,
            550,
            "https://stats.example.invalid/pop_2025.xlsx",
        ),
    ]


def test_two_area_release_lists_all_sources_on_list_and_area_sources_on_get() -> None:
    """L3: ``listPopulationAreas.sources`` names all release sources; ``getPopulation.sources`` names the area's own."""
    validator = load_contract_validator(OPENAPI_SPEC)
    two_area = PublishedPopulationRelease(
        release=_sample_release().release,
        source=SAMPLE_SOURCE,
        sources=(SAMPLE_SOURCE, SAMPLE_HISTORY_SOURCE),
        rows=(
            PopulationRow(
                ars="990550001001",
                area_name="Altdorf",
                reference_date=date(2010, 12, 31),
                residents=480,
                male=None,
                female=None,
                basis="Volkszählung 1987",
                official_url="https://region.example.invalid/detail_timelineexport/999/",
                sha256="d" * 64,
                source_id="musterland_population_timeline",
            ),
            PopulationRow(
                ars="990550028028",
                area_name="Musterstadt",
                reference_date=date(2025, 12, 31),
                residents=1050,
                male=500,
                female=550,
                basis="Zensus 2022",
                official_url="https://stats.example.invalid/pop_2025.xlsx",
                sha256="c" * 64,
                source_id="musterland_population",
            ),
        ),
    )

    area_list = list_population_areas(two_area)
    validator.validate("listPopulationAreas", "/v1/population", area_list)
    assert [s["id"] for s in area_list["sources"]] == [
        "musterland_population",
        "musterland_population_timeline",
    ]

    altdorf = get_population(two_area, "990550001001")
    validator.validate("getPopulation", "/v1/population/990550001001", altdorf)
    assert [s["id"] for s in altdorf["sources"]] == ["musterland_population_timeline"]

    musterstadt = get_population(two_area, "990550028028")
    validator.validate("getPopulation", "/v1/population/990550028028", musterstadt)
    assert [s["id"] for s in musterstadt["sources"]] == ["musterland_population"]


def test_get_population_emits_censuses_and_census_years() -> None:
    """getPopulation exposes ordered census segments and sorted census_years."""
    validator = load_contract_validator(OPENAPI_SPEC)
    multi = PublishedPopulationRelease(
        release=_sample_release().release,
        source=SAMPLE_SOURCE,
        sources=(SAMPLE_SOURCE, SAMPLE_HISTORY_SOURCE),
        rows=(
            PopulationRow(
                ars="990550028028",
                area_name="Musterstadt",
                reference_date=date(2005, 12, 31),
                residents=970,
                male=None,
                female=None,
                basis="Volkszählung 1987",
                official_url="https://region.example.invalid/timeline",
                sha256="1" * 64,
                source_id="musterland_population_timeline",
            ),
            PopulationRow(
                ars="990550028028",
                area_name="Musterstadt",
                reference_date=date(2011, 12, 31),
                residents=985,
                male=None,
                female=None,
                basis="Zensus 2011",
                official_url="https://region.example.invalid/timeline",
                sha256="1" * 64,
                source_id="musterland_population_timeline",
            ),
            PopulationRow(
                ars="990550028028",
                area_name="Musterstadt",
                reference_date=date(2021, 12, 31),
                residents=1000,
                male=490,
                female=510,
                basis="Zensus 2011",
                official_url="https://stats.example.invalid/pop_2021.xlsx",
                sha256="a" * 64,
                source_id="musterland_population",
            ),
            PopulationRow(
                ars="990550028028",
                area_name="Musterstadt",
                reference_date=date(2022, 12, 31),
                residents=1020,
                male=500,
                female=520,
                basis="Zensus 2022",
                official_url="https://stats.example.invalid/pop_2022.xlsx",
                sha256="b" * 64,
                source_id="musterland_population",
            ),
            PopulationRow(
                ars="990550028028",
                area_name="Musterstadt",
                reference_date=date(2025, 12, 31),
                residents=1050,
                male=500,
                female=550,
                basis="Zensus 2022",
                official_url="https://stats.example.invalid/pop_2025.xlsx",
                sha256="c" * 64,
                source_id="musterland_population",
            ),
        ),
    )

    pop = get_population(multi, "990550028028")
    validator.validate("getPopulation", "/v1/population/990550028028", pop)
    assert pop["census_years"] == [1987, 2011, 2022]
    assert pop["censuses"] == [
        {
            "basis": "Volkszählung 1987",
            "census_year": 1987,
            "transition_year": None,
            "first_date": "2005-12-31",
            "last_date": "2005-12-31",
            "first_year": 2005,
            "last_year": 2005,
            "label_de": "Volkszählung 1987",
            "label_en": "1987 census",
        },
        {
            "basis": "Zensus 2011",
            "census_year": 2011,
            "transition_year": 2011,
            "first_date": "2011-12-31",
            "last_date": "2021-12-31",
            "first_year": 2011,
            "last_year": 2021,
            "label_de": "Zensus 2011",
            "label_en": "2011 census",
        },
        {
            "basis": "Zensus 2022",
            "census_year": 2022,
            "transition_year": 2022,
            "first_date": "2022-12-31",
            "last_date": "2025-12-31",
            "first_year": 2022,
            "last_year": 2025,
            "label_de": "Zensus 2022",
            "label_en": "2022 census",
        },
    ]

    # Null basis produces empty censuses and census_years.
    altdorf = get_population(_sample_release(), "990550001001")
    validator.validate("getPopulation", "/v1/population/990550001001", altdorf)
    assert altdorf["censuses"] == []
    assert altdorf["census_years"] == []
