"""Add load diagnostics, zeroed-table corrections, cash and accounts column checks.

Revision ID: 0029
Revises: 0028
Create Date: 2026-12-25
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0029"
down_revision: str | Sequence[str] | None = "0028"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    # 1. Load diagnostics on haushalt.load and haushalt.current_load
    (
        "ALTER TABLE haushalt.load "
        "ADD COLUMN skipped_pages jsonb, "
        "ADD COLUMN outlined_pages integer[], "
        "ADD COLUMN tax_overview_unreadable jsonb"
    ),
    (
        "COMMENT ON COLUMN haushalt.load.skipped_pages IS "
        "'JSON array of `{page, reason}` entries reported in `Reading.skipped`: "
        "pages not read as a table, left out on purpose (memo pages, project lists "
        "of Teilfinanzplan B) or because their unit or columns could not be read; "
        "null for loads written before migration 0029.'"
    ),
    (
        "COMMENT ON COLUMN haushalt.load.outlined_pages IS "
        "'Page numbers (1-based) reported in `Reading.outlined` whose text is "
        "drawn as vector outlines without a decoded statement; null for loads "
        "written before migration 0029.'"
    ),
    (
        "COMMENT ON COLUMN haushalt.load.tax_overview_unreadable IS "
        "'JSON array of `{page, reason}` entries reported in "
        "`Reading.tax_overview_unreadable` (tax-overview headings without "
        "readable table text); null for loads written before migration 0029.'"
    ),
    """
    CREATE OR REPLACE VIEW haushalt.current_load AS
    SELECT DISTINCT ON (document_id)
        id,
        document_id,
        area_id,
        plan_year,
        loaded_at,
        parser,
        parser_version,
        supplement,
        amends_load_id,
        skipped_pages,
        outlined_pages,
        tax_overview_unreadable
    FROM haushalt.load
    ORDER BY document_id, loaded_at DESC, id DESC
    """,
    "COMMENT ON VIEW haushalt.current_load IS 'The latest load per document_id from haushalt.load.'",
    # 2. Unreadable/skipped/outlined pages on published.haushalt_document
    (
        "ALTER TABLE published.haushalt_document "
        "ADD COLUMN tax_overview_unreadable jsonb NOT NULL DEFAULT '[]'::jsonb, "
        "ADD COLUMN skipped_pages jsonb NOT NULL DEFAULT '[]'::jsonb, "
        "ADD COLUMN outlined_pages integer[] NOT NULL DEFAULT '{}'::integer[]"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_document.tax_overview_unreadable IS "
        "'JSON array of `{page, reason}` entries where a preliminary-report "
        "tax overview heading had no readable table text.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_document.skipped_pages IS "
        "'JSON array of `{page, reason}` entries for pages not read as a "
        "table: left out on purpose (memo pages, project lists of Teilfinanzplan B) "
        "or because their unit or columns could not be read.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_document.outlined_pages IS "
        "'Page numbers (1-based) whose text is drawn as vector outlines "
        "without a decoded statement.'"
    ),
    # 3. Proven zero_table corrections on published.haushalt_correction
    "ALTER TABLE published.haushalt_correction DROP CONSTRAINT ck_haushalt_correction_kind",
    (
        "ALTER TABLE published.haushalt_correction "
        "ADD CONSTRAINT ck_haushalt_correction_kind CHECK ("
        "kind IN ('amend', 'refile', 'zero_table'))"
    ),
    (
        "ALTER TABLE published.haushalt_correction "
        "ADD COLUMN printed_pages integer[], "
        "ADD COLUMN evidence_pages integer[], "
        "ADD COLUMN printed_source text, "
        "ADD COLUMN printed_totals jsonb"
    ),
    (
        "COMMENT ON TABLE published.haushalt_correction IS "
        "'Applied amends, refiles, and proven zero-replaced tables of a "
        "released document, one row per amended cell, refiled table, or "
        "zero-replaced table, copied when the release is written so that "
        "read-API answers can name every correction without reading anything "
        "but `published`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_correction.kind IS "
        "'Kind of correction applied: `amend` (one printed amount corrected), "
        "`refile` (one table filed under another unit), or `zero_table` (one "
        "table whose printed figures belong to another unit and whose own "
        "proven figures are zero in every cell).'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_correction.printed_pages IS "
        "'For a `zero_table` correction, all 1-based PDF pages spanned by the "
        "replaced table; null for `amend` and `refile`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_correction.evidence_pages IS "
        "'For a `zero_table` correction, 1-based PDF pages of statutory "
        "overviews or corroborating tables proving zero; null for `amend` and "
        "`refile`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_correction.printed_source IS "
        "'For a `zero_table` correction, which unit''s figures the table "
        "printed (for example `overall`); null for `amend` and `refile`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_correction.printed_totals IS "
        "'For a `zero_table` correction, per-column printed headline totals "
        "of the table before replacing it with zero, so printed figures stay "
        "reachable as one entry per table; null for `amend` and `refile`.'"
    ),
    # 4. published.haushalt_cash_check
    """
    CREATE TABLE published.haushalt_cash_check (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        sha256 char(64) NOT NULL,
        doc_kind text NOT NULL CONSTRAINT ck_pub_cash_check_doc_kind CHECK (
            doc_kind IN ('budget_plan', 'annual_accounts')
        ),
        plan_year integer NOT NULL,
        status text NOT NULL CONSTRAINT ck_pub_cash_check_status CHECK (
            status IN ('ok', 'not_comparable', 'partial_original_basis', 'absent')
        ),
        rolls_forward boolean NOT NULL,
        opening_unpopulated boolean NOT NULL,
        columns jsonb NOT NULL DEFAULT '[]'::jsonb,
        breaks jsonb NOT NULL DEFAULT '[]'::jsonb,
        PRIMARY KEY (release_id, ars, sha256)
    )
    """,
    (
        "COMMENT ON TABLE published.haushalt_cash_check IS "
        "'Release-time cash roll-forward and post-supplement basis check per "
        "released base document (budget plan or annual accounts): determines "
        "by rule whether the overall financial statement''s cash rows roll "
        "forward (closing of one year equals opening of the next), whether "
        "opening cash is unpopulated, and which post-supplement planning "
        "years remain on the original plan''s basis.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_cash_check.release_id IS "
        "'The release the row belongs to.'"
    ),
    ("COMMENT ON COLUMN published.haushalt_cash_check.ars IS 'The municipality''s regional key.'"),
    (
        "COMMENT ON COLUMN published.haushalt_cash_check.sha256 IS "
        "'SHA-256 of the released base document checked during release.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_cash_check.doc_kind IS "
        "'Document kind checked: `budget_plan` or `annual_accounts`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_cash_check.plan_year IS "
        "'The plan year (for `budget_plan`) or closing fiscal year (for `annual_accounts`).'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_cash_check.status IS "
        "'Overall cash roll-forward check verdict: `ok` when cash rows roll "
        "forward across all active columns, `partial_original_basis` when "
        "base cash rows roll forward and post-supplement years stay on the "
        "original plan''s basis, `not_comparable` when opening cash is "
        "unpopulated or roll-forward breaks, or `absent` when the document "
        "carries no overall financial cash rows.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_cash_check.rolls_forward IS "
        "'Whether the document''s own cash rows roll forward (closing balance "
        "of each year equals opening balance of the next within rounding, "
        "excluding explicit post-supplement basis transitions).'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_cash_check.opening_unpopulated IS "
        "'True when opening cash is zero in every fiscal-year column while "
        "closing cash or cash change is non-zero, making closing cash "
        "balances non-comparable across years.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_cash_check.columns IS "
        "'Ordered JSON array of per-column cash checks (`column`, "
        "`fiscal_year`, `role`, `opening_eur`, `closing_eur`, `comparable`, "
        "`basis`, `rolls_forward_from_prev`).'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_cash_check.breaks IS "
        "'JSON array of documented roll-forward breaks (`from_year`, "
        "`to_year`, `prev_closing_eur`, `next_opening_eur`, `diff_eur`, "
        "`kind`).'"
    ),
    # 5. published.haushalt_accounts_column_check
    """
    CREATE TABLE published.haushalt_accounts_column_check (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        fiscal_year integer NOT NULL,
        column_no integer NOT NULL,
        column_fiscal_year integer,
        role text NOT NULL CONSTRAINT ck_pub_acc_col_check_role CHECK (
            role IN ('actual', 'updated_plan', 'carryover')
        ),
        cell_count integer NOT NULL CONSTRAINT ck_pub_acc_col_check_cells CHECK (
            cell_count >= 0
        ),
        nonzero_count integer NOT NULL CONSTRAINT ck_pub_acc_col_check_nz CHECK (
            nonzero_count >= 0
        ),
        filled boolean NOT NULL,
        reason text,
        PRIMARY KEY (release_id, ars, fiscal_year, column_no, role)
    )
    """,
    (
        "COMMENT ON TABLE published.haushalt_accounts_column_check IS "
        "'Release-time column population check per released annual accounts "
        "document and column: detects by rule any result column whose cells "
        "are all zero beside a non-zero closing-year result (an unfilled "
        "column, not a real figure of zeros).'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_accounts_column_check.release_id IS "
        "'The release the row belongs to.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_accounts_column_check.ars IS "
        "'The municipality''s regional key.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_accounts_column_check.fiscal_year IS "
        "'Closing fiscal year of the annual accounts document.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_accounts_column_check.column_no IS "
        "'Printed column number in the annual accounts statements.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_accounts_column_check.column_fiscal_year IS "
        "'Fiscal year the column covers; null if undated.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_accounts_column_check.role IS "
        "'Column role in annual accounts: `actual`, `updated_plan`, or `carryover`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_accounts_column_check.cell_count IS "
        "'Total number of released amount cells in this column across the document''s statements.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_accounts_column_check.nonzero_count IS "
        "'Number of non-zero amount cells in this column.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_accounts_column_check.filled IS "
        "'False when a result column carries only zeros beside a non-zero "
        "closing-year result column (indicating an unfilled column); true "
        "otherwise.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_accounts_column_check.reason IS "
        "'Plain-language explanation when `filled` is false; null when filled.'"
    ),
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "DROP TABLE IF EXISTS published.haushalt_accounts_column_check",
    "DROP TABLE IF EXISTS published.haushalt_cash_check",
    (
        "ALTER TABLE published.haushalt_correction "
        "DROP COLUMN IF EXISTS printed_totals, "
        "DROP COLUMN IF EXISTS printed_source, "
        "DROP COLUMN IF EXISTS evidence_pages, "
        "DROP COLUMN IF EXISTS printed_pages"
    ),
    "ALTER TABLE published.haushalt_correction DROP CONSTRAINT IF EXISTS ck_haushalt_correction_kind",
    (
        "ALTER TABLE published.haushalt_correction "
        "ADD CONSTRAINT ck_haushalt_correction_kind CHECK (kind IN ('amend', 'refile'))"
    ),
    (
        "ALTER TABLE published.haushalt_document "
        "DROP COLUMN IF EXISTS outlined_pages, "
        "DROP COLUMN IF EXISTS skipped_pages, "
        "DROP COLUMN IF EXISTS tax_overview_unreadable"
    ),
    "DROP VIEW IF EXISTS haushalt.current_load",
    """
    CREATE VIEW haushalt.current_load AS
    SELECT DISTINCT ON (document_id)
        id,
        document_id,
        area_id,
        plan_year,
        loaded_at,
        parser,
        parser_version,
        supplement,
        amends_load_id
    FROM haushalt.load
    ORDER BY document_id, loaded_at DESC, id DESC
    """,
    "COMMENT ON VIEW haushalt.current_load IS 'The latest load per document_id from haushalt.load.'",
    (
        "ALTER TABLE haushalt.load "
        "DROP COLUMN IF EXISTS tax_overview_unreadable, "
        "DROP COLUMN IF EXISTS outlined_pages, "
        "DROP COLUMN IF EXISTS skipped_pages"
    ),
    "RESET ROLE",
)


def upgrade() -> None:
    """Apply migration 0029 under malenter_owner."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Revert migration 0029 under malenter_owner."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
