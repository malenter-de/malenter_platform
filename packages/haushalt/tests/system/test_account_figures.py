"""Portal account figures through load, release and frozen answers in PostgreSQL.

One invented plan with one product is released twice: from the printed plan
alone, and with a portal's accounts loaded beside it. The second release must
differ from the first by the account lines only.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

import jsonschema
import psycopg
import pytest

from haushalt.freeze import freeze_release
from haushalt.instance import load_instance, load_source
from haushalt.load import LoadError, load_reading
from haushalt.release import (
    ReleaseResult,
    format_release_summary,
    incomplete_release_reasons,
    release,
)
from haushaltsrecht import get_state_profile
from malenter import db
from malenter.reading import Column, Item, Reading, Row, Table, Unit

pytestmark = [pytest.mark.system, pytest.mark.timeout(60)]

ARS = "999990000012"
YEAR = 2026
SUBSIDY, STAFF = 90_000, 80_000
PARTIAL_TOTALS = {10: 90_000, 18: 80_000, 19: 10_000, 23: 10_000, 26: 10_000}
MANIFEST_SCHEMA = (
    Path(__file__).resolve().parents[4] / "spec" / "release" / "haushalt" / "manifest.schema.json"
)
PORTAL = Unit("", None, None, "")


def _plan() -> Reading:
    columns = [Column(5, "result", YEAR - 2, 320.0), Column(6, "plan", YEAR, 386.0)]
    figures = {2: SUBSIDY, 11: STAFF, **PARTIAL_TOTALS}
    groups = {2: ["41"], 11: ["50"]}

    def table(unit: Unit, page: int) -> Table:
        rows = {
            number: Row(
                number,
                page,
                groups=groups.get(number, []),
                words=[f"Zeile {number}"],
                amounts={5: figures.get(number, 0), 6: figures.get(number, 0)},
                operator="=" if number in {*PARTIAL_TOTALS, 22} else None,
            )
            for number in range(1, 27)
        }
        return Table(
            statement="result",
            year=YEAR,
            unit=unit,
            parents=[],
            columns=columns,
            rows=rows,
            pages=[page],
        )

    return Reading(
        pages=9,
        tables=[
            table(Unit("Gesamtbudget", None, None, "Gesamt"), 5),
            table(Unit("Produktbudget", "330101", "2.1.1.10", "Grundschule"), 6),
        ],
    )


def _portal(staff: Sequence[tuple[str, int]], subsidy_cents: int = SUBSIDY * 100) -> Reading:
    """Return the overall table a portal reader hands over, in cents."""
    columns = [Column(1, "result", YEAR - 2), Column(3, "plan", YEAR)]
    accounts = {2: [("4141000", subsidy_cents)], 11: list(staff)}
    figures = {row: sum(cents for _account, cents in items) for row, items in accounts.items()}
    income, expenses = figures[2], figures[11]
    figures |= {10: income, 17: expenses, 18: income - expenses}
    figures |= {22: figures[18], 25: figures[18]}
    rows: dict[int, Row] = {}
    line = 0
    for number in range(1, 26):
        line += 1
        row = Row(
            number,
            words=[f"Zeile {number}"],
            amounts=dict.fromkeys((1, 3), figures.get(number, 0)),
            operator="=" if number in {10, 17, 18, 21, 22, 25} else None,
            source_line=line,
        )
        for account, cents in accounts.get(number, ()):
            line += 1
            row.items.append(
                Item(
                    account,
                    number,
                    words=[f"Konto {account}"],
                    amounts=dict.fromkeys((1, 3), cents),
                    source_line=line,
                    item_kind="account",
                    account=account,
                    product="21110",
                )
            )
        rows[number] = row
    table = Table(
        statement="result",
        year=YEAR,
        unit=PORTAL,
        parents=[],
        columns=columns,
        rows=rows,
        overall=True,
        cents=True,
        source_lines=[1],
    )
    return Reading(tables=[table], source_lines=line)


def _instance(root: Path) -> Path:
    sources = root / "sources"
    sources.mkdir(parents=True)
    (root / "instance.toml").write_text(
        'state = "SH"\nroot_levels = ["Gesamtbudget"]\n\n'
        f'[area]\nars = "{ARS}"\nname = "Musterstadt"\nlevel = "municipality"\n\n'
        '[project]\nname = "Musterstadt Open Budget"\n',
        encoding="utf-8",
    )
    for source, reader, name in (
        ("printed", "budget_pdf", "plan.pdf"),
        ("portal", "kslplus", "lines.json"),
    ):
        (sources / f"{source}.toml").write_text(
            f'id = "{source}"\ntitle = "{source}"\npublisher = "Musterstadt"\n'
            f'address = "https://example.invalid/{source}"\n\n[load]\nreader = "{reader}"\n',
            encoding="utf-8",
        )
        document = {
            "url": f"https://example.invalid/{source}/{name}",
            "title": f"{source} {YEAR}",
            "kind": "budget_plan",
            "year": YEAR,
            "bytes": 10,
        }
        (sources / f"{source}.state.json").write_text(
            json.dumps({"source": source, "checked": "2026-12-28", "documents": [document]}),
            encoding="utf-8",
        )
    return root


def _seed(conn: psycopg.Connection[object]) -> None:
    conn.execute(
        "INSERT INTO core.dataset (id, title, description, licence, cadence) "
        "VALUES ('haushalt', 'Budget', 'Plans', 'CC-BY-4.0', 'yearly') "
        "ON CONFLICT (id) DO NOTHING"
    )
    conn.commit()


def _load(conn: psycopg.Connection[object], root: Path, source: str, reading: Reading) -> None:
    reader, name, sha256 = {
        "printed": ("budget_pdf", "plan.pdf", "a" * 64),
        "portal": ("kslplus", "lines.json", "b" * 64),
    }[source]
    load_reading(
        conn,
        reading,
        instance=load_instance(root),
        source=load_source(root, source),
        plan_year=YEAR,
        filename=name,
        sha256=sha256,
        file_bytes=10,
        fetched_at="2026-12-28",
        parser=reader,
        parser_version="1.0.0",
    )


def _release(conn: psycopg.Connection[object], root: Path, out: Path, day: int) -> ReleaseResult:
    return release(
        conn,
        load_instance(root),
        out_dir=out,
        released_by="Test",
        released_at=datetime(2026, 12, day, tzinfo=UTC),
    )


def test_portal_accounts_add_lines_and_change_no_figure(database_url: str, tmp_path: Path) -> None:
    root = _instance(tmp_path / "instance")
    db.upgrade(database_url)
    with psycopg.connect(db.psycopg_url(database_url)) as conn:
        _seed(conn)
        _load(conn, root, "printed", _plan())
        printed = _release(conn, root, tmp_path / "out", 1)
        assert printed.released, format_release_summary(printed)
        assert printed.account_figures == ()

        _load(conn, root, "portal", _portal([("5012000", 60_000_00), ("5022000", 20_000_00)]))
        combined = _release(conn, root, tmp_path / "out", 2)

        query = """
            SELECT unit_slug, row_no, label, column_no, amount_eur, document_sha256, page
            FROM published.haushalt_amount
            WHERE release_id = %s AND item_no IS NULL ORDER BY 1, 2, 4
        """
        rows = [
            conn.execute(query, (result.release_id,)).fetchall() for result in (printed, combined)
        ]
        assert rows[0] == rows[1]
        assert rows[0]

        accounts = conn.execute(
            """
            SELECT position, row_no, account, product, amount_eur, document_sha256, page
            FROM published.haushalt_amount
            WHERE release_id = %s AND item_no IS NOT NULL AND kind = 'plan' ORDER BY position
            """,
            (combined.release_id,),
        ).fetchall()
        assert accounts == [
            (3, 2, "4141000", "21110", 90_000, "b" * 64, None),
            (13, 11, "5012000", "21110", 60_000, "b" * 64, None),
            (14, 11, "5022000", "21110", 20_000, "b" * 64, None),
        ]
        assert conn.execute(
            "SELECT kind, pages FROM published.haushalt_document WHERE release_id = %s ORDER BY 1",
            (combined.release_id,),
        ).fetchall() == [("budget_data", 0), ("budget_plan", 9)]
        assert "3 account lines attached" in format_release_summary(combined)
        manifest = json.loads(
            next((tmp_path / "out").rglob(f"{combined.label}/manifest.json")).read_text("utf-8")
        )
        jsonschema.validate(manifest, json.loads(MANIFEST_SCHEMA.read_text(encoding="utf-8")))
        assert manifest["account_figures"][0]["documents"] == ["b" * 64]

        api = tmp_path / "api"
        freeze_release(conn, api, release=combined.label or "", profile=get_state_profile("SH"))
    unit = json.loads(
        (api / f"v1/budget/{ARS}/plans/{YEAR}/units/produktbudget-330101.json").read_text("utf-8")
    )
    cited = {
        line["item"]: (line["page"], line["source_line"]) for line in unit["tables"][0]["lines"]
    }
    # A row names its PDF page, an account its place in the portal's file, never both.
    assert cited[None] == (6, None)
    assert cited["5022000"] == (None, 14)


def test_accounts_that_do_not_add_up_are_reported_and_left_out(
    database_url: str, tmp_path: Path
) -> None:
    root = _instance(tmp_path / "instance")
    db.upgrade(database_url)
    with psycopg.connect(db.psycopg_url(database_url)) as conn:
        _seed(conn)
        _load(conn, root, "printed", _plan())
        _load(conn, root, "portal", _portal([("5012000", 79_000_00)]))
        (figures,) = _release(conn, root, tmp_path / "out", 3).account_figures
    assert figures.lines == 1
    assert {(diff.fiscal_year, diff.released_eur) for diff in figures.differences} == {
        (YEAR - 2, STAFF),
        (YEAR, STAFF),
    }


def test_an_answer_of_another_plan_is_left_out_whole(database_url: str, tmp_path: Path) -> None:
    root = _instance(tmp_path / "instance")
    db.upgrade(database_url)
    other = _portal([("5012000", 70_000_00)], subsidy_cents=85_000_00)
    for row in other.tables[0].rows.values():  # the past year agrees by chance in one row
        if row.number in (2, 10, 18, 22, 25):
            row.amounts[1] += 5_000_00
    other.tables[0].rows[2].items[0].amounts[1] += 5_000_00
    with psycopg.connect(db.psycopg_url(database_url)) as conn:
        _seed(conn)
        _load(conn, root, "printed", _plan())
        _load(conn, root, "portal", other)
        (figures,) = _release(conn, root, tmp_path / "out", 5).account_figures
    assert (figures.lines, figures.documents, figures.differences) == (0, (), ())
    assert figures.left_out == ("portal 2026: not the released plan, 1 of 4 figures agree",)


def test_an_answer_that_fails_its_own_check_is_left_out_and_named(
    database_url: str, tmp_path: Path
) -> None:
    root = _instance(tmp_path / "instance")
    db.upgrade(database_url)
    broken = _portal([("5012000", STAFF * 100)])
    broken.tables[0].rows[11].amounts[3] += 1
    with psycopg.connect(db.psycopg_url(database_url)) as conn:
        _seed(conn)
        _load(conn, root, "printed", _plan())
        _load(conn, root, "portal", broken)
        result = _release(conn, root, tmp_path / "out", 4)
    assert result.released
    (figures,) = result.account_figures
    assert (figures.lines, figures.left_out) == (
        0,
        ("portal 2026: its own totals do not add up (failed)",),
    )
    assert any("left out" in reason for reason in incomplete_release_reasons(result))


def test_a_portal_plan_is_never_the_base_of_a_supplement(database_url: str, tmp_path: Path) -> None:
    root = _instance(tmp_path / "instance")
    db.upgrade(database_url)
    supplement = _portal([("5012000", 1_00)])
    table = supplement.tables[0]
    table.supplement = 1
    table.columns = [Column(3, "plan", YEAR, part="change")]
    with psycopg.connect(db.psycopg_url(database_url)) as conn:
        _load(conn, root, "portal", _portal([("5012000", 80_000_00)]))
        with pytest.raises(LoadError, match="not loaded yet"):
            _load(conn, root, "portal", supplement)
