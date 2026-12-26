"""Add unstated basis, footnotes, release notes and per-dataset document sources.

Revision ID: 0038
Revises: 0037
Create Date: 2026-12-26

Upgrades both existing 0037 databases and fresh databases upgraded from base:

- Creates ``core.dataset_document_source`` so a shared document in
  ``core.document`` records each dataset's own ``core.source`` declaration
  regardless of which dataset loaded the file first, and backfills
  ``beteiligungen`` rows from ``beteiligungen.holding_fact``. Other datasets
  whose shared documents were previously loaded after holdings populate their
  mapping on the next load (until then, release falls back to
  ``core.document.source_id``).
- Widens ``basis`` on ``beteiligungen.holding_fact`` and
  ``published.beteiligungen_fact`` to allow ``'unstated'`` for unlabelled year
  columns in budget plans and supplements. Every pre-0038 holdings document —
  budget plans, supplements and annual accounts alike — must be loaded again
  before the next release so legacy inferred ``actual`` rows are replaced by
  ``unstated`` (refused by ``release()`` otherwise) and annual-accounts
  footnotes (such as JA 2024/2025) are populated.
- Appends ``footnote text`` to ``beteiligungen.holding_fact`` and
  ``footnote text``, ``note text`` to ``published.beteiligungen_fact``.
- Note on downgrade: ``downgrade()`` narrows both ``basis`` check constraints
  back to ``('actual', 'plan')``; if ``'unstated'`` rows are present, PostgreSQL
  rejects the constraint and rolls back without data loss.
"""

from __future__ import annotations

from alembic import op

revision = "0038"
down_revision = "0037"
branch_labels = None
depends_on = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    # core.dataset_document_source
    """
    CREATE TABLE core.dataset_document_source (
        document_id integer NOT NULL REFERENCES core.document (id),
        dataset_id text NOT NULL CONSTRAINT ck_dataset_document_source_dataset_id CHECK (
            dataset_id ~ '^[a-z0-9_]+$'
        ),
        source_id text NOT NULL REFERENCES core.source (id),
        PRIMARY KEY (document_id, dataset_id)
    )
    """,
    "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE core.dataset_document_source TO malenter_loader",
    "GRANT SELECT ON TABLE core.dataset_document_source TO malenter_release",
    """
    INSERT INTO core.dataset_document_source (document_id, dataset_id, source_id)
    SELECT DISTINCT document_id, 'beteiligungen', source_id
    FROM beteiligungen.holding_fact
    ON CONFLICT (document_id, dataset_id) DO NOTHING
    """,
    "COMMENT ON TABLE core.dataset_document_source IS 'Maps a shared archived document in `core.document` to the `core.source` declaration under which each dataset loaded it, so releasing a dataset always cites that dataset''s own source regardless of which dataset loaded the file first.'",
    "COMMENT ON COLUMN core.dataset_document_source.document_id IS 'Archived document in `core.document`.'",
    "COMMENT ON COLUMN core.dataset_document_source.dataset_id IS 'Dataset identifier that loaded the document (for example `haushalt` or `beteiligungen`).'",
    "COMMENT ON COLUMN core.dataset_document_source.source_id IS 'Source declaration in `core.source` that the dataset used when loading `document_id`.'",
    # beteiligungen.holding_fact: unstated basis + footnote
    "ALTER TABLE beteiligungen.holding_fact DROP CONSTRAINT IF EXISTS ck_holding_fact_basis",
    """
    ALTER TABLE beteiligungen.holding_fact
    ADD CONSTRAINT ck_holding_fact_basis CHECK (
        basis IN ('actual', 'plan', 'unstated')
    )
    """,
    "ALTER TABLE beteiligungen.holding_fact ADD COLUMN IF NOT EXISTS footnote text",
    "COMMENT ON COLUMN beteiligungen.holding_fact.basis IS 'Whether the source labels the figure as an actual result (`actual`), a plan/forecast (`plan`), or leaves the basis unstated (`unstated`).'",
    "COMMENT ON COLUMN beteiligungen.holding_fact.basis_inferred IS 'True when `basis` (`actual` or `plan`) was inferred from document context or column position rather than printed explicitly on the table or fixed by annual accounts; false when printed, fixed by annual accounts, or `basis` is `unstated`.'",
    "COMMENT ON COLUMN beteiligungen.holding_fact.footnote IS 'Verbatim footnote text(s) printed on the overview table for the figure''s cell, row or column (joined with `\"; \"` when multiple apply), or null when unmarked.'",
    # published.beteiligungen_fact: unstated basis + footnote + note
    "ALTER TABLE published.beteiligungen_fact DROP CONSTRAINT IF EXISTS ck_published_beteiligungen_fact_basis",
    """
    ALTER TABLE published.beteiligungen_fact
    ADD CONSTRAINT ck_published_beteiligungen_fact_basis CHECK (
        basis IN ('actual', 'plan', 'unstated')
    )
    """,
    "ALTER TABLE published.beteiligungen_fact ADD COLUMN IF NOT EXISTS footnote text",
    "ALTER TABLE published.beteiligungen_fact ADD COLUMN IF NOT EXISTS note text",
    "COMMENT ON COLUMN published.beteiligungen_fact.basis IS 'Actual (`actual`), planned (`plan`), or unstated (`unstated`) basis; never mixed across explicit actual and plan.'",
    "COMMENT ON COLUMN published.beteiligungen_fact.selected IS 'True for the single reading selected to be shown for `(organisation_key, holder_key, fiscal_year, metric, basis)` (a printed actual or printed plan always beats `unstated`, a printed basis label beats an inferred one, then the later document wins); false for earlier or superseded readings kept for transparency.'",
    "COMMENT ON COLUMN published.beteiligungen_fact.conflict_status IS 'Cross-document agreement for `(organisation_key, holder_key, fiscal_year, metric, basis)` (including superseded `unstated` readings attached to the winning explicit basis): `single` (one reading), `agrees` (multiple readings with identical value), or `differs` (multiple readings with differing values).'",
    "COMMENT ON COLUMN published.beteiligungen_fact.basis_inferred IS 'True when `basis` (`actual` or `plan`) was inferred from document context or column position rather than printed explicitly on the table or fixed by annual accounts; false when printed, fixed by annual accounts, or `basis` is `unstated`.'",
    "COMMENT ON COLUMN published.beteiligungen_fact.footnote IS 'Verbatim footnote text(s) printed on the overview table for the figure''s cell, row or column (joined with `\"; \"` when multiple apply), or null when unmarked.'",
    "COMMENT ON COLUMN published.beteiligungen_fact.note IS 'Release note in German when the document does not state whether the figure is a plan or an actual (`basis = unstated`) or when `fiscal_year` falls outside every validity period of `organisation_key`; null otherwise.'",
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "ALTER TABLE published.beteiligungen_fact DROP COLUMN IF EXISTS note",
    "ALTER TABLE published.beteiligungen_fact DROP COLUMN IF EXISTS footnote",
    "ALTER TABLE published.beteiligungen_fact DROP CONSTRAINT IF EXISTS ck_published_beteiligungen_fact_basis",
    """
    ALTER TABLE published.beteiligungen_fact
    ADD CONSTRAINT ck_published_beteiligungen_fact_basis CHECK (
        basis IN ('actual', 'plan')
    )
    """,
    "COMMENT ON COLUMN published.beteiligungen_fact.basis IS 'Actual (`actual`) or planned (`plan`) basis; never mixed.'",
    "COMMENT ON COLUMN published.beteiligungen_fact.selected IS 'True for the single reading selected to be shown for `(organisation_key, holder_key, fiscal_year, metric, basis)` (a printed basis label beats an inferred one, then the later document wins); false for earlier or superseded readings kept for transparency.'",
    "COMMENT ON COLUMN published.beteiligungen_fact.conflict_status IS 'Cross-document agreement for `(organisation_key, holder_key, fiscal_year, metric, basis)`: `single` (one reading), `agrees` (multiple readings with identical value), or `differs` (multiple readings with differing values).'",
    "COMMENT ON COLUMN published.beteiligungen_fact.basis_inferred IS 'True when `basis` was inferred from document context or the year lag of an unlabelled column rather than printed explicitly on the table or fixed by annual accounts.'",
    "ALTER TABLE beteiligungen.holding_fact DROP COLUMN IF EXISTS footnote",
    "ALTER TABLE beteiligungen.holding_fact DROP CONSTRAINT IF EXISTS ck_holding_fact_basis",
    """
    ALTER TABLE beteiligungen.holding_fact
    ADD CONSTRAINT ck_holding_fact_basis CHECK (
        basis IN ('actual', 'plan')
    )
    """,
    "COMMENT ON COLUMN beteiligungen.holding_fact.basis IS 'Whether the source labels the figure as an actual result (`actual`) or a plan/forecast (`plan`).'",
    "COMMENT ON COLUMN beteiligungen.holding_fact.basis_inferred IS 'True when `basis` was inferred from document context or the year lag of an unlabelled column rather than printed explicitly on the table or fixed by annual accounts.'",
    "DROP TABLE IF EXISTS core.dataset_document_source",
    "RESET ROLE",
)


def upgrade() -> None:
    """Apply revision 0038."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Revert revision 0038."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
