"""PostgreSQL system test verifying ``published.source`` is written for budget releases (M1).

Runs under ``just test-db`` via the shared ``database_url`` fixture from
``packages/malenter/tests/conftest.py``, which the budget's ``conftest.py`` loads (skips cleanly when
``MALENTER_TEST_DATABASE_URL`` is unset).
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import psycopg
import pytest

from haushalt.instance import load_instance as load_budget_instance
from haushalt.release import release as release_budget
from malenter import db
from malenter.freeze import load_published_release_sources
from malenter.register import register_datasets
from malenter.release import SourceRow

pytestmark = pytest.mark.system


def _create_budget_instance(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "instance.toml").write_text(
        (
            'state = "SH"\nroot_levels = ["Gesamtbudget"]\n\n'
            "[area]\n"
            'ars = "999990000000"\n'
            'name = "Musterstadt"\n'
            'level = "municipality"\n\n'
            "[framework]\n"
            'key_levels = ["Produktgruppe", "Produkt"]\n\n'
            "[project]\n"
            'name = "Musterstadt Open Data"\n\n'
            "[datasets.haushalt]\n"
            'title = "Haushalt Musterstadt"\n'
            'description = "Haushaltspläne Musterstadt"\n'
            'licence = "CC-BY-4.0"\n'
            'cadence = "yearly"\n'
        ),
        encoding="utf-8",
    )
    return root


@pytest.mark.timeout(30)
def test_budget_release_copies_core_source_with_null_licence_into_published_source(
    database_url: str,
    tmp_path: Path,
) -> None:
    """Budget release writes ``published.source`` including a ``NULL`` licence, readable by ``malenter_api``."""
    db.upgrade(database_url, "head")
    inst_dir = _create_budget_instance(tmp_path / "instance")
    instance = load_budget_instance(inst_dir)

    # 1. Register haushalt as database owner.
    with psycopg.connect(database_url) as conn:
        register_datasets(conn, inst_dir)
        conn.commit()

    # 2. Seed one area, one source with NULL licence (as real municipal budget sources have),
    # one document and a minimal passing 1-unit budget load as malenter_loader.
    sha = "a" * 64
    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_loader")
        conn.commit()
        area_row = conn.execute(
            """
            INSERT INTO core.area (level, key_scheme, key, ars, name)
            VALUES ('municipality', 'ars', '999990000000', '999990000000', 'Musterstadt')
            RETURNING id
            """
        ).fetchone()
        assert area_row is not None
        area_id = int(area_row[0])

        conn.execute(
            """
            INSERT INTO core.source (id, title, publisher, address, licence)
            VALUES (
                'musterstadt_budget_documents',
                'Haushaltspläne der Gemeinde Musterstadt',
                'Gemeinde Musterstadt',
                'https://example.invalid/finanzen',
                NULL
            )
            """
        )
        doc_row = conn.execute(
            """
            INSERT INTO core.document (
                source_id, kind, title, official_url, filename, sha256, bytes, pages, fetched_at
            )
            VALUES (
                'musterstadt_budget_documents',
                'budget_plan',
                'Haushaltsplan 2026',
                'https://example.invalid/finanzen/2026.pdf',
                'Haushaltsplan_2026.pdf',
                %s,
                2000,
                12,
                '2026-12-16T12:00:00Z'
            )
            RETURNING id
            """,
            (sha,),
        ).fetchone()
        assert doc_row is not None
        document_id = int(doc_row[0])

        load_row = conn.execute(
            """
            INSERT INTO haushalt.load (
                document_id, area_id, plan_year, parser, parser_version, schedules_unreadable
            )
            VALUES (%s, %s, 2026, 'budget_pdf', '0.2.0', '[]'::jsonb)
            RETURNING id
            """,
            (document_id, area_id),
        ).fetchone()
        assert load_row is not None
        load_id = int(load_row[0])

        unit_row = conn.execute(
            """
            INSERT INTO haushalt.unit (load_id, slug, level, key, code, name, parent_id)
            VALUES (%s, 'gesamtbudget', 'Gesamtbudget', NULL, NULL, 'Gesamt', NULL)
            RETURNING id
            """,
            (load_id,),
        ).fetchone()
        assert unit_row is not None
        unit_id = int(unit_row[0])

        table_row = conn.execute(
            """
            INSERT INTO haushalt.plan_table (
                load_id, unit_id, statement, part, detailed, pages, check_status, check_notes
            )
            VALUES (%s, %s, 'result', 1, FALSE, ARRAY[1], 'exact', NULL)
            RETURNING id
            """,
            (load_id, unit_id),
        ).fetchone()
        assert table_row is not None
        table_id = int(table_row[0])

        for pos, row_no, label, amount in (
            (1, 10, "Summe Ertraege", 500),
            (2, 18, "Summe Aufwendungen", 400),
            (3, 26, "Jahresergebnis", 100),
        ):
            line_row = conn.execute(
                """
                INSERT INTO haushalt.line (
                    table_id, position, row_no, item_no, breakdown, is_total,
                    account_groups, label, page
                )
                VALUES (%s, %s, %s, NULL, NULL, TRUE, ARRAY[]::text[], %s, 1)
                RETURNING id
                """,
                (table_id, pos, row_no, label),
            ).fetchone()
            assert line_row is not None
            conn.execute(
                """
                INSERT INTO haushalt.amount (line_id, column_no, kind, fiscal_year, amount_eur)
                VALUES (%s, 6, 'plan', 2026, %s)
                """,
                (int(line_row[0]), amount),
            )
        conn.commit()

    # 3. Release as malenter_release and verify published.source carries the NULL-licence source.
    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_release")
        conn.commit()
        res = release_budget(
            conn,
            instance,
            released_by="releaser",
            note="Budget source check",
            released_at=datetime(2026, 12, 17, 13, 0, tzinfo=UTC),
            corrections=(),
        )

    assert res.released is True
    assert res.release_id is not None

    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_api")
        conn.commit()
        raw_sources = conn.execute(
            """
            SELECT source_id, title, publisher, address, licence
            FROM published.source
            WHERE release_id = %s
            ORDER BY source_id ASC
            """,
            (res.release_id,),
        ).fetchall()
        assert raw_sources == [
            (
                "musterstadt_budget_documents",
                "Haushaltspläne der Gemeinde Musterstadt",
                "Gemeinde Musterstadt",
                "https://example.invalid/finanzen",
                None,
            )
        ]

        with conn.cursor() as cur:
            loaded_sources = load_published_release_sources(cur, res.release_id)
        assert loaded_sources == (
            SourceRow(
                source_id="musterstadt_budget_documents",
                title="Haushaltspläne der Gemeinde Musterstadt",
                publisher="Gemeinde Musterstadt",
                address="https://example.invalid/finanzen",
                licence=None,
            ),
        )
