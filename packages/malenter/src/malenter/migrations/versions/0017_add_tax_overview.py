"""Add preliminary-report tax overview tables in haushalt and published schemas.

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-23
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0017"
down_revision: str | Sequence[str] | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    """
    CREATE TABLE haushalt.tax_overview_table (
        id serial PRIMARY KEY,
        load_id integer NOT NULL REFERENCES haushalt.load (id) ON DELETE CASCADE,
        page integer NOT NULL CONSTRAINT ck_haushalt_tax_overview_table_page CHECK (page >= 1),
        unit_eur integer NOT NULL CONSTRAINT ck_haushalt_tax_overview_table_unit CHECK (
            unit_eur >= 1
        ),
        check_status text NOT NULL CONSTRAINT ck_haushalt_tax_overview_table_status CHECK (
            check_status IN ('exact', 'rounding', 'failed', 'incomplete')
        ),
        check_notes text,
        footnotes text,
        UNIQUE (load_id, page)
    )
    """,
    (
        "COMMENT ON TABLE haushalt.tax_overview_table IS "
        "'One preliminary-report overview table of taxes, key general grants and levies "
        "(section 6 (1) no. 1 GemHVO) read from a budget plan or supplementary budget.'"
    ),
    (
        "COMMENT ON COLUMN haushalt.tax_overview_table.id IS "
        "'Key of the row, written by the database.'"
    ),
    ("COMMENT ON COLUMN haushalt.tax_overview_table.load_id IS 'The load it was read in.'"),
    (
        "COMMENT ON COLUMN haushalt.tax_overview_table.page IS "
        "'The page of the document the table stands on, counted from 1.'"
    ),
    (
        "COMMENT ON COLUMN haushalt.tax_overview_table.unit_eur IS "
        "'Monetary unit of the table''s printed figures in euros (1000 for TEUR).'"
    ),
    (
        "COMMENT ON COLUMN haushalt.tax_overview_table.check_status IS "
        "'What recomputing the table''s printed totals found.'"
    ),
    (
        "COMMENT ON COLUMN haushalt.tax_overview_table.check_notes IS "
        "'Differences, problems and notes found while reading the table.'"
    ),
    (
        "COMMENT ON COLUMN haushalt.tax_overview_table.footnotes IS "
        "'JSON object mapping footnote markers (for example `1)`) to verbatim footnote text "
        "printed below the table.'"
    ),
    """
    CREATE TABLE haushalt.tax_overview_amount (
        table_id integer NOT NULL REFERENCES haushalt.tax_overview_table (id) ON DELETE CASCADE,
        position smallint NOT NULL CONSTRAINT ck_haushalt_tax_overview_amount_pos CHECK (
            position >= 1
        ),
        line_code text NOT NULL,
        section text NOT NULL CONSTRAINT ck_haushalt_tax_overview_amount_section CHECK (
            section IN ('revenue', 'levy', 'balance')
        ),
        is_total boolean NOT NULL,
        label text NOT NULL,
        column_pos smallint NOT NULL CONSTRAINT ck_haushalt_tax_overview_amount_col CHECK (
            column_pos >= 1
        ),
        fiscal_year integer NOT NULL,
        printed_kind text CONSTRAINT ck_haushalt_tax_overview_amount_kind CHECK (
            printed_kind IS NULL OR printed_kind IN ('result', 'plan')
        ),
        raw_kind text,
        footnote_marks text[] NOT NULL DEFAULT '{}',
        amount_eur bigint NOT NULL,
        PRIMARY KEY (table_id, line_code, column_pos)
    )
    """,
    (
        "COMMENT ON TABLE haushalt.tax_overview_amount IS "
        "'One cell of a loaded preliminary-report tax overview table (section 6 (1) no. 1 "
        "GemHVO): one canonical line and one fiscal-year column.'"
    ),
    (
        "COMMENT ON COLUMN haushalt.tax_overview_amount.table_id IS "
        "'The loaded tax-overview table the amount belongs to.'"
    ),
    (
        "COMMENT ON COLUMN haushalt.tax_overview_amount.position IS "
        "'Order of the line in the printed table, starting at 1.'"
    ),
    (
        "COMMENT ON COLUMN haushalt.tax_overview_amount.line_code IS "
        "'Canonical identifier of the line (for example `grundsteuer_b`, `gewerbesteuer`, `kreisumlage`).'"
    ),
    (
        "COMMENT ON COLUMN haushalt.tax_overview_amount.section IS "
        "'Block of the table: `revenue` (taxes and grants), `levy` (levies paid out), or `balance` (net difference).'"
    ),
    (
        "COMMENT ON COLUMN haushalt.tax_overview_amount.is_total IS "
        "'Whether the line is a printed subtotal or balance row.'"
    ),
    (
        "COMMENT ON COLUMN haushalt.tax_overview_amount.label IS "
        "'The line''s printed label, wrapped lines joined.'"
    ),
    (
        "COMMENT ON COLUMN haushalt.tax_overview_amount.column_pos IS "
        "'1-based position of the fiscal-year column from left to right.'"
    ),
    (
        "COMMENT ON COLUMN haushalt.tax_overview_amount.fiscal_year IS "
        "'The fiscal year the column stands for.'"
    ),
    (
        "COMMENT ON COLUMN haushalt.tax_overview_amount.printed_kind IS "
        "'Mapped column kind from the printed head (`result` or `plan`), or null when unlabeled or misprinted.'"
    ),
    (
        "COMMENT ON COLUMN haushalt.tax_overview_amount.raw_kind IS "
        "'Exact column head word printed above the year (for example `Ergebnis`, `Plan`), or null when unlabeled.'"
    ),
    (
        "COMMENT ON COLUMN haushalt.tax_overview_amount.footnote_marks IS "
        "'Footnote markers attached to the column''s year header (for example `{1)}`).'"
    ),
    (
        "COMMENT ON COLUMN haushalt.tax_overview_amount.amount_eur IS "
        "'The printed amount scaled into whole euros (printed TEUR times `unit_eur`).'"
    ),
    """
    CREATE TABLE published.haushalt_tax_overview (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        position integer NOT NULL CONSTRAINT ck_pub_tax_overview_pos CHECK (position >= 1),
        line_code text NOT NULL,
        section text NOT NULL CONSTRAINT ck_pub_tax_overview_section CHECK (
            section IN ('revenue', 'levy', 'balance')
        ),
        is_total boolean NOT NULL,
        label text NOT NULL,
        fiscal_year integer NOT NULL,
        kind text NOT NULL CONSTRAINT ck_pub_tax_overview_kind CHECK (
            kind IN ('result', 'plan')
        ),
        amount_eur bigint NOT NULL,
        precision_eur integer NOT NULL CONSTRAINT ck_pub_tax_overview_precision CHECK (
            precision_eur >= 1
        ),
        source_kind text NOT NULL CONSTRAINT ck_pub_tax_overview_source_kind CHECK (
            source_kind IN ('budget_plan', 'supplementary_budget', 'annual_accounts', 'calculated')
        ),
        source_plan_year integer NOT NULL,
        source_supplement smallint CONSTRAINT ck_pub_tax_overview_supplement CHECK (
            source_supplement IS NULL OR source_supplement >= 1
        ),
        document_sha256 char(64),
        page integer CONSTRAINT ck_pub_tax_overview_page CHECK (page IS NULL OR page >= 1),
        selected boolean NOT NULL,
        footnote text,
        calculated_sources text,
        CONSTRAINT ck_pub_tax_overview_source_doc CHECK (
            (
                source_kind = 'calculated'
                AND document_sha256 IS NULL
                AND page IS NULL
                AND calculated_sources IS NOT NULL
            )
            OR (
                source_kind <> 'calculated'
                AND document_sha256 IS NOT NULL
                AND page IS NOT NULL
                AND calculated_sources IS NULL
            )
        ),
        PRIMARY KEY (release_id, ars, position)
    )
    """,
    (
        "COMMENT ON TABLE published.haushalt_tax_overview IS "
        "'Released preliminary-report overview of taxes, key general grants and levies "
        "(section 6 (1) no. 1 GemHVO). Holds the canonical selected figure per line "
        "and fiscal year (`selected = true`: newest verified result, else newest plan, "
        "with released annual accounts winning where a printed result differs beyond "
        "rounding and recomputed totals marked `calculated` with their contributing sources) "
        "alongside all other kept observations (`selected = false`).'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_tax_overview.release_id IS "
        "'The release the row belongs to.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_tax_overview.ars IS "
        "'The municipality''s regional key.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_tax_overview.position IS "
        "'Deterministic 1-based order of the observation within the release.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_tax_overview.line_code IS "
        "'Canonical identifier of the line (for example `grundsteuer_b`, `gewerbesteuer`, `kreisumlage`).'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_tax_overview.section IS "
        "'Block of the overview: `revenue`, `levy`, or `balance`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_tax_overview.is_total IS "
        "'Whether the line is a printed subtotal or balance row.'"
    ),
    ("COMMENT ON COLUMN published.haushalt_tax_overview.label IS 'The line''s German label.'"),
    (
        "COMMENT ON COLUMN published.haushalt_tax_overview.fiscal_year IS "
        "'The fiscal year the figure refers to.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_tax_overview.kind IS "
        "'Whether the figure is an actual result or a planned figure.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_tax_overview.amount_eur IS "
        "'The figure in whole euros (a multiple of 1,000 when `precision_eur` is 1000).'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_tax_overview.precision_eur IS "
        "'Rounding precision of `amount_eur` in euros (1000 for TEUR tables; 1 when overridden from exact annual accounts or recomputed).'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_tax_overview.source_kind IS "
        "'Kind of source (`budget_plan`, `supplementary_budget`, `annual_accounts`, or `calculated` for totals recomputed after an annual-accounts override).'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_tax_overview.source_plan_year IS "
        "'Budget year of the source plan/supplement, or closing year of annual accounts / recomputed total.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_tax_overview.source_supplement IS "
        "'Supplement number when `source_kind` is `supplementary_budget`; null otherwise.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_tax_overview.document_sha256 IS "
        "'SHA-256 of the source document, as in `published.haushalt_document`; null when `source_kind` is `calculated`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_tax_overview.page IS "
        "'The page of the source document where the figure stands, counted from 1; null when `source_kind` is `calculated`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_tax_overview.selected IS "
        "'True for the single canonical chosen figure per `(line_code, fiscal_year)`; "
        "false for kept historical or superseded observations.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_tax_overview.footnote IS "
        "'Resolved verbatim footnote text attached to this column (for example cameral-budget note); null when none.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_tax_overview.calculated_sources IS "
        "'JSON array of contributing source references (`source_kind`, `source_plan_year`, `supplement`, `document_sha256`, `page`) when `source_kind` is `calculated`; null for printed figures.'"
    ),
    """
    CREATE TABLE published.haushalt_tax_overview_correction (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        position integer NOT NULL CONSTRAINT ck_pub_tax_overview_corr_pos CHECK (position >= 1),
        kind text NOT NULL CONSTRAINT ck_pub_tax_overview_corr_kind CHECK (
            kind IN ('column_head', 'accounts_override', 'accounts_diff')
        ),
        fiscal_year integer NOT NULL,
        source_plan_year integer NOT NULL,
        source_supplement smallint CONSTRAINT ck_pub_tax_overview_corr_supp CHECK (
            source_supplement IS NULL OR source_supplement >= 1
        ),
        document_sha256 char(64) NOT NULL,
        page integer NOT NULL CONSTRAINT ck_pub_tax_overview_corr_page CHECK (page >= 1),
        printed_head text,
        resolved_kind text NOT NULL CONSTRAINT ck_pub_tax_overview_corr_resolved CHECK (
            resolved_kind IN ('result', 'plan')
        ),
        line_code text,
        printed_eur bigint,
        accounts_eur bigint,
        note text NOT NULL,
        note_en text,
        PRIMARY KEY (release_id, ars, position)
    )
    """,
    (
        "COMMENT ON TABLE published.haushalt_tax_overview_correction IS "
        "'Applied column-head corrections (`[[tax_overview_column]]`) and "
        "annual-accounts overrides recorded for the preliminary-report tax overview "
        "during a release, so read-API answers can surface every misprint visibly "
        "without reading anything outside `published`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_tax_overview_correction.release_id IS "
        "'The release the row belongs to.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_tax_overview_correction.ars IS "
        "'The municipality''s regional key.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_tax_overview_correction.position IS "
        "'Deterministic 1-based order of the entry within the release.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_tax_overview_correction.kind IS "
        "'`column_head` for a reviewed `[[tax_overview_column]]` entry; `accounts_override` when annual accounts overrode a differing printed result; `accounts_diff` for a reviewed cell discrepancy on a superseded plan where a newer plan took precedence.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_tax_overview_correction.fiscal_year IS "
        "'Fiscal year of the affected column.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_tax_overview_correction.source_plan_year IS "
        "'Budget year of the source plan or supplementary budget.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_tax_overview_correction.source_supplement IS "
        "'Supplement number when from a supplementary budget; null otherwise.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_tax_overview_correction.document_sha256 IS "
        "'SHA-256 of the source document, as in `published.haushalt_document`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_tax_overview_correction.page IS "
        "'Page of the source document where the table stands, counted from 1.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_tax_overview_correction.printed_head IS "
        "'Exact column head printed in the document, or null when unlabeled.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_tax_overview_correction.resolved_kind IS "
        "'Resolved column kind (`result` or `plan`).'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_tax_overview_correction.line_code IS "
        "'Affected canonical line code for an `accounts_override` or `accounts_diff`; null for a whole-column correction.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_tax_overview_correction.printed_eur IS "
        "'Printed amount in whole euros for an `accounts_override` or `accounts_diff`; null for a whole-column correction.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_tax_overview_correction.accounts_eur IS "
        "'Annual-accounts amount in whole euros for an `accounts_override` or `accounts_diff`; null for a whole-column correction.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_tax_overview_correction.note IS "
        "'Plain-language German note for readers.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_tax_overview_correction.note_en IS "
        "'Plain-language English note for readers; null when none was provided.'"
    ),
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "DROP TABLE IF EXISTS published.haushalt_tax_overview_correction",
    "DROP TABLE IF EXISTS published.haushalt_tax_overview",
    "DROP TABLE IF EXISTS haushalt.tax_overview_amount",
    "DROP TABLE IF EXISTS haushalt.tax_overview_table",
    "RESET ROLE",
)


def upgrade() -> None:
    """Create tax-overview tables in haushalt and published under malenter_owner."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Drop tax-overview tables from published and haushalt."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
