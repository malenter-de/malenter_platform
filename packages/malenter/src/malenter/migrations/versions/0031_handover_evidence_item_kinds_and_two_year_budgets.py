"""Add line evidence, typed item kinds, form-free checks and two-year budget keys.

Revision ID: 0031
Revises: 0030
Create Date: 2026-12-26
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0031"
down_revision: str | Sequence[str] | None = "0030"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    # 1. Two-year budgets: guard against reviving pre-0031 superseded wrong-year loads
    #    before switching haushalt.current_load to latest load per (document_id, plan_year).
    """
    DO $$
    DECLARE
        bad_count integer;
        sample_file text;
        sample_sha text;
        sample_years text;
    BEGIN
        WITH multi_year AS (
            SELECT
                l.document_id,
                d.filename,
                d.sha256,
                string_agg(DISTINCT l.plan_year::text, ', ' ORDER BY l.plan_year::text) AS years
            FROM haushalt.load l
            JOIN core.document d ON d.id = l.document_id
            GROUP BY l.document_id, d.filename, d.sha256
            HAVING count(DISTINCT l.plan_year) > 1
        )
        SELECT count(*), min(filename), min(sha256), min(years)
        INTO bad_count, sample_file, sample_sha, sample_years
        FROM multi_year;
        IF bad_count > 0 THEN
            RAISE EXCEPTION
                'Migration 0031 cannot switch haushalt.current_load to (document_id, plan_year): % existing document(s) carry loads under multiple plan years (sample filename=%, sha256=%, plan_years=%). Prior to 0031 each load held the whole document, so older plan-year loads were superseded and must be cleaned up before upgrading',
                bad_count, sample_file, sample_sha, sample_years;
        END IF;
    END $$
    """,
    """
    CREATE OR REPLACE VIEW haushalt.current_load AS
    SELECT DISTINCT ON (document_id, plan_year)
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
    ORDER BY document_id, plan_year, loaded_at DESC, id DESC
    """,
    (
        "COMMENT ON VIEW haushalt.current_load IS "
        "'The latest load per (document_id, plan_year) from haushalt.load, so two plan years "
        "of one two-year budget document stand side by side.'"
    ),
    (
        "COMMENT ON TABLE haushalt.load IS "
        "'One reading of one budget document into the database. Rows are never overwritten: "
        "reading a document again is a new load, and the current one is the latest per "
        "`(document_id, plan_year)` (view `haushalt.current_load`), so a two-year budget "
        "document carries two plan years side by side without the second displacing the first.'"
    ),
    # 2. haushalt.plan_table: source_lines, form_free, and form-free check statuses.
    (
        "ALTER TABLE haushalt.plan_table "
        "ADD COLUMN source_lines integer[] NOT NULL DEFAULT '{}'::integer[], "
        "ADD COLUMN form_free boolean NOT NULL DEFAULT false"
    ),
    "ALTER TABLE haushalt.plan_table DROP CONSTRAINT ck_plan_table_check_status",
    (
        "ALTER TABLE haushalt.plan_table "
        "ADD CONSTRAINT ck_plan_table_check_status CHECK ("
        "check_status IN ('exact', 'rounding', 'sums_only', 'unchecked', 'failed', 'incomplete'))"
    ),
    (
        "COMMENT ON COLUMN haushalt.plan_table.pages IS "
        "'The PDF pages it stands on, counted from 1; empty for line-based files.'"
    ),
    (
        "COMMENT ON COLUMN haushalt.plan_table.source_lines IS "
        "'The 1-based file line numbers it stands on for line-based files (CSV, spreadsheets); "
        "empty for PDF documents.'"
    ),
    (
        "COMMENT ON COLUMN haushalt.plan_table.form_free IS "
        "'Whether the table was read without a state model form (flat product × account × amount "
        "list); false for statutory model-form tables.'"
    ),
    (
        "COMMENT ON COLUMN haushalt.plan_table.check_status IS "
        "'What recomputing the table''s totals found (`spec/readings/budget_reading.md`).'"
    ),
    # 3. haushalt.line: nullable row_no, page|source_line evidence, item_kind/account/product.
    "ALTER TABLE haushalt.line ALTER COLUMN row_no DROP NOT NULL",
    "ALTER TABLE haushalt.line ALTER COLUMN page DROP NOT NULL",
    (
        "ALTER TABLE haushalt.line "
        "ADD COLUMN source_line integer, "
        "ADD COLUMN item_kind text, "
        "ADD COLUMN account text, "
        "ADD COLUMN product text"
    ),
    """
    UPDATE haushalt.line
    SET item_kind = CASE
            WHEN item_no ~ '^[0-9]{1,2}[a-f]$' THEN 'subrow'
            WHEN item_no ~ '^[0-9]{7}$' THEN 'account'
            WHEN item_no ~ '^[0-9]{5}$' THEN 'product'
            ELSE NULL
        END,
        account = CASE
            WHEN item_no ~ '^[0-9]{7}$' THEN item_no
            ELSE NULL
        END,
        product = CASE
            WHEN item_no ~ '^[0-9]{5}$' THEN item_no
            ELSE NULL
        END
    WHERE item_no IS NOT NULL
    """,
    """
    DO $$
    DECLARE
        bad_count integer;
        sample_val text;
    BEGIN
        SELECT count(*), min(item_no) INTO bad_count, sample_val
        FROM haushalt.line
        WHERE item_no IS NOT NULL AND item_kind IS NULL;
        IF bad_count > 0 THEN
            RAISE EXCEPTION
                'Migration 0031 cannot decide item_kind for % row(s) in haushalt.line (sample item_no=%): expected a 7-digit account, 5-digit product, or model-form sub-row code',
                bad_count, sample_val;
        END IF;
    END $$
    """,
    (
        "ALTER TABLE haushalt.line "
        "ADD CONSTRAINT ck_line_evidence_xor CHECK ("
        "(page IS NOT NULL) <> (source_line IS NOT NULL) "
        "AND (page IS NULL OR page >= 1) "
        "AND (source_line IS NULL OR source_line >= 1))"
    ),
    (
        "ALTER TABLE haushalt.line "
        "ADD CONSTRAINT ck_line_item_kind CHECK ("
        "item_kind IS NULL OR item_kind IN ('account', 'product', 'subrow'))"
    ),
    (
        "ALTER TABLE haushalt.line "
        "ADD CONSTRAINT ck_line_item_fields CHECK ("
        "(item_kind IS NULL AND item_no IS NULL AND account IS NULL AND product IS NULL) "
        "OR (item_kind = 'account' AND item_no IS NOT NULL AND account IS NOT NULL) "
        "OR (item_kind = 'product' AND item_no IS NOT NULL AND product IS NOT NULL AND account IS NULL) "
        "OR (item_kind = 'subrow' AND item_no IS NOT NULL AND account IS NULL AND product IS NULL))"
    ),
    (
        "COMMENT ON COLUMN haushalt.line.row_no IS "
        "'The row''s number in the model form; for an item, the row it stands below; null for "
        "form-free tables without a state model form.'"
    ),
    (
        "COMMENT ON COLUMN haushalt.line.item_no IS "
        "'Deprecated: use `item_kind`, `account` and `product` instead. The item''s number (an "
        "account such as `4012000`, a product such as `11184`, or a sub-row such as `35a`); null "
        "for a model-form row itself.'"
    ),
    (
        "COMMENT ON COLUMN haushalt.line.item_kind IS "
        "'What `item_no` identifies: `account` (single account), `product` (budget product), or "
        "`subrow` (alphabetic sub-row of the model form such as `35a`); null for a model-form row itself.'"
    ),
    (
        "COMMENT ON COLUMN haushalt.line.account IS "
        "'Account number when `item_kind = ''account''`; null otherwise.'"
    ),
    (
        "COMMENT ON COLUMN haushalt.line.product IS "
        "'Product number when `item_kind = ''product''` or when a form-free row carries a product "
        "alongside an account; null otherwise.'"
    ),
    (
        "COMMENT ON COLUMN haushalt.line.breakdown IS "
        "'For an item: true when the row is the sum of its items, false when the item merely "
        "follows a total row. Null for a row or form-free item.'"
    ),
    (
        "COMMENT ON COLUMN haushalt.line.page IS "
        "'The 1-based PDF page it stands on; null for line-based files. Exactly one of `page` or "
        "`source_line` is set.'"
    ),
    (
        "COMMENT ON COLUMN haushalt.line.source_line IS "
        "'The 1-based line number in a line-based source file (CSV, spreadsheet); null for PDF "
        "documents. Exactly one of `page` or `source_line` is set.'"
    ),
    # 4. published.haushalt_amount: nullable row_no, evidence, item_kind/account/product, form-free statuses.
    "ALTER TABLE published.haushalt_amount ALTER COLUMN row_no DROP NOT NULL",
    (
        "ALTER TABLE published.haushalt_amount "
        "ADD COLUMN item_kind text, "
        "ADD COLUMN account text, "
        "ADD COLUMN product text, "
        "ADD COLUMN source_line integer, "
        "ADD COLUMN replaced_source_line integer"
    ),
    """
    UPDATE published.haushalt_amount
    SET item_kind = CASE
            WHEN item_no ~ '^[0-9]{1,2}[a-f]$' THEN 'subrow'
            WHEN item_no ~ '^[0-9]{7}$' THEN 'account'
            WHEN item_no ~ '^[0-9]{5}$' THEN 'product'
            ELSE NULL
        END,
        account = CASE
            WHEN item_no ~ '^[0-9]{7}$' THEN item_no
            ELSE NULL
        END,
        product = CASE
            WHEN item_no ~ '^[0-9]{5}$' THEN item_no
            ELSE NULL
        END
    WHERE item_no IS NOT NULL
    """,
    """
    DO $$
    DECLARE
        bad_count integer;
        sample_val text;
    BEGIN
        SELECT count(*), min(item_no) INTO bad_count, sample_val
        FROM published.haushalt_amount
        WHERE item_no IS NOT NULL AND item_kind IS NULL;
        IF bad_count > 0 THEN
            RAISE EXCEPTION
                'Migration 0031 cannot decide item_kind for % row(s) in published.haushalt_amount (sample item_no=%): expected a 7-digit account, 5-digit product, or model-form sub-row code',
                bad_count, sample_val;
        END IF;
    END $$
    """,
    "ALTER TABLE published.haushalt_amount DROP CONSTRAINT ck_haushalt_amount_check_status",
    (
        "ALTER TABLE published.haushalt_amount "
        "ADD CONSTRAINT ck_haushalt_amount_check_status CHECK ("
        "check_status IN ('exact', 'rounding', 'sums_only', 'unchecked'))"
    ),
    "ALTER TABLE published.haushalt_amount DROP CONSTRAINT ck_haushalt_amount_page_present",
    (
        "ALTER TABLE published.haushalt_amount "
        "ADD CONSTRAINT ck_haushalt_amount_page_present CHECK ("
        "NOT (page IS NOT NULL AND source_line IS NOT NULL) "
        "AND (page IS NULL OR page >= 1) "
        "AND (source_line IS NULL OR source_line >= 1) "
        "AND (replaced_source_line IS NULL OR replaced_source_line >= 1) "
        "AND NOT (replaced_page IS NOT NULL AND replaced_source_line IS NOT NULL) "
        "AND (page IS NOT NULL OR source_line IS NOT NULL "
        "OR supplement_derived IN ('upper_sum', 'overall_attribution')))"
    ),
    (
        "ALTER TABLE published.haushalt_amount "
        "ADD CONSTRAINT ck_haushalt_amount_item_kind CHECK ("
        "item_kind IS NULL OR item_kind IN ('account', 'product', 'subrow'))"
    ),
    (
        "ALTER TABLE published.haushalt_amount "
        "ADD CONSTRAINT ck_haushalt_amount_item_fields CHECK ("
        "(item_kind IS NULL AND item_no IS NULL AND account IS NULL AND product IS NULL) "
        "OR (item_kind = 'account' AND item_no IS NOT NULL AND account IS NOT NULL) "
        "OR (item_kind = 'product' AND item_no IS NOT NULL AND product IS NOT NULL AND account IS NULL) "
        "OR (item_kind = 'subrow' AND item_no IS NOT NULL AND account IS NULL AND product IS NULL))"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_amount.row_no IS "
        "'The row''s number in the model form; for an item, the row it stands below; null for "
        "form-free tables without a state model form.'"
    ),
    (
        "COMMENT ON TABLE published.haushalt_amount IS "
        "'The released amounts of the budget, one row per amount with everything needed to read "
        "it alone. Written by the release and nothing else; holds only tables whose check is "
        "`exact`, `rounding`, `sums_only` or `unchecked`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_amount.page IS "
        "'The 1-based PDF page of the document the amount stands on; null for line-based files "
        "(where `source_line` is set) or for upper-unit sums computed from descendant leaves in "
        "force (`supplement_derived = ''upper_sum''`) or overall financing rows attributed to the "
        "unique financing leaf (`supplement_derived = ''overall_attribution''`).'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_amount.item_no IS "
        "'Deprecated: use `item_kind`, `account` and `product` instead. The item''s number; null "
        "for a model-form row itself.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_amount.item_kind IS "
        "'What `item_no` identifies: `account` (single account), `product` (budget product), or "
        "`subrow` (alphabetic sub-row of the model form such as `35a`); null for a model-form row itself.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_amount.account IS "
        "'Account number when `item_kind = ''account''`; null otherwise.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_amount.product IS "
        "'Product number when `item_kind = ''product''` or when a form-free row carries a product "
        "alongside an account; null otherwise.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_amount.source_line IS "
        "'The 1-based line number in a line-based source file (CSV, spreadsheet); null for PDF "
        "documents (where `page` is set) or derived upper-unit sums.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_amount.replaced_source_line IS "
        "'1-based line number in a line-based plan document as first decided where the replaced "
        "amount stood; null for PDF documents or unchanged amounts.'"
    ),
    # 5. published.haushalt_dropped_item: evidence, item_kind/account/product, form-free statuses.
    "ALTER TABLE published.haushalt_dropped_item ALTER COLUMN page DROP NOT NULL",
    (
        "ALTER TABLE published.haushalt_dropped_item "
        "ADD COLUMN item_kind text, "
        "ADD COLUMN account text, "
        "ADD COLUMN product text, "
        "ADD COLUMN source_line integer, "
        "ADD COLUMN supplement_source_line integer"
    ),
    """
    UPDATE published.haushalt_dropped_item
    SET item_kind = CASE
            WHEN item_no ~ '^[0-9]{1,2}[a-f]$' THEN 'subrow'
            WHEN item_no ~ '^[0-9]{7}$' THEN 'account'
            WHEN item_no ~ '^[0-9]{5}$' THEN 'product'
            ELSE NULL
        END,
        account = CASE
            WHEN item_no ~ '^[0-9]{7}$' THEN item_no
            ELSE NULL
        END,
        product = CASE
            WHEN item_no ~ '^[0-9]{5}$' THEN item_no
            ELSE NULL
        END
    """,
    """
    DO $$
    DECLARE
        bad_count integer;
        sample_val text;
    BEGIN
        SELECT count(*), min(item_no) INTO bad_count, sample_val
        FROM published.haushalt_dropped_item
        WHERE item_kind IS NULL;
        IF bad_count > 0 THEN
            RAISE EXCEPTION
                'Migration 0031 cannot decide item_kind for % row(s) in published.haushalt_dropped_item (sample item_no=%): expected a 7-digit account, 5-digit product, or model-form sub-row code',
                bad_count, sample_val;
        END IF;
    END $$
    """,
    "ALTER TABLE published.haushalt_dropped_item ALTER COLUMN item_kind SET NOT NULL",
    "ALTER TABLE published.haushalt_dropped_item DROP CONSTRAINT ck_haushalt_dropped_item_check_status",
    (
        "ALTER TABLE published.haushalt_dropped_item "
        "ADD CONSTRAINT ck_haushalt_dropped_item_check_status CHECK ("
        "check_status IN ('exact', 'rounding', 'sums_only', 'unchecked'))"
    ),
    (
        "ALTER TABLE published.haushalt_dropped_item "
        "ADD CONSTRAINT ck_haushalt_dropped_item_evidence CHECK ("
        "(page IS NOT NULL) <> (source_line IS NOT NULL) "
        "AND (page IS NULL OR page >= 1) "
        "AND (source_line IS NULL OR source_line >= 1) "
        "AND (supplement_source_line IS NULL OR supplement_source_line >= 1) "
        "AND NOT (supplement_page IS NOT NULL AND supplement_source_line IS NOT NULL))"
    ),
    (
        "ALTER TABLE published.haushalt_dropped_item "
        "ADD CONSTRAINT ck_haushalt_dropped_item_item_kind CHECK ("
        "item_kind IN ('account', 'product', 'subrow'))"
    ),
    (
        "ALTER TABLE published.haushalt_dropped_item "
        "ADD CONSTRAINT ck_haushalt_dropped_item_item_fields CHECK ("
        "(item_kind = 'account' AND account IS NOT NULL) "
        "OR (item_kind = 'product' AND product IS NOT NULL AND account IS NULL) "
        "OR (item_kind = 'subrow' AND account IS NULL AND product IS NULL))"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_dropped_item.item_no IS "
        "'Deprecated: use `item_kind`, `account` and `product` instead. The item''s number as "
        "printed in the plan.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_dropped_item.page IS "
        "'The 1-based PDF page of the plan document as first decided where the item stood; null "
        "for line-based files (where `source_line` is set).'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_dropped_item.supplement_page IS "
        "'Page in the supplementary budget where the parent row was reprinted; null for computed "
        "upper-unit sums or line-based files.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_dropped_item.item_kind IS "
        "'What `item_no` identifies: `account`, `product`, or `subrow`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_dropped_item.account IS "
        "'Account number when `item_kind = ''account''`; null otherwise.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_dropped_item.product IS "
        "'Product number when `item_kind = ''product''`; null otherwise.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_dropped_item.source_line IS "
        "'1-based line number in a line-based plan document as first decided where the item stood; "
        "null for PDF documents.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_dropped_item.supplement_source_line IS "
        "'1-based line number in a line-based supplementary budget where the parent row was "
        "reprinted; null for PDF documents or computed upper-unit sums.'"
    ),
    # 6. Two-year budgets: include plan_year in document, check, held_back and correction primary keys.
    "ALTER TABLE published.haushalt_document ADD COLUMN source_lines integer",
    "ALTER TABLE published.haushalt_document DROP CONSTRAINT haushalt_document_pkey",
    "ALTER TABLE published.haushalt_document ADD PRIMARY KEY (release_id, plan_year, sha256)",
    (
        "COMMENT ON COLUMN published.haushalt_document.pages IS "
        "'Its number of pages (`0` for line-based files without pages).'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_document.source_lines IS "
        "'Number of lines in a line-based source file (CSV, spreadsheet); null for PDF documents.'"
    ),
    "ALTER TABLE published.haushalt_cash_check DROP CONSTRAINT haushalt_cash_check_pkey",
    "ALTER TABLE published.haushalt_cash_check ADD PRIMARY KEY (release_id, ars, plan_year, sha256)",
    "ALTER TABLE published.haushalt_caveat_check DROP CONSTRAINT haushalt_caveat_check_pkey",
    "ALTER TABLE published.haushalt_caveat_check ADD PRIMARY KEY (release_id, ars, plan_year, sha256)",
    # published.haushalt_held_back: add plan_year backfilled from published.haushalt_document.
    "ALTER TABLE published.haushalt_held_back ADD COLUMN plan_year integer",
    """
    UPDATE published.haushalt_held_back hb
    SET plan_year = d.plan_year
    FROM published.haushalt_document d
    WHERE d.release_id = hb.release_id
      AND d.sha256 = hb.sha256
    """,
    """
    DO $$
    DECLARE
        missing_count integer;
    BEGIN
        SELECT count(*) INTO missing_count
        FROM published.haushalt_held_back
        WHERE plan_year IS NULL;
        IF missing_count > 0 THEN
            RAISE EXCEPTION
                'Migration 0031 cannot backfill plan_year for % row(s) in published.haushalt_held_back without a matching published.haushalt_document row',
                missing_count;
        END IF;
    END $$
    """,
    "ALTER TABLE published.haushalt_held_back ALTER COLUMN plan_year SET NOT NULL",
    "ALTER TABLE published.haushalt_held_back DROP CONSTRAINT haushalt_held_back_pkey",
    (
        "ALTER TABLE published.haushalt_held_back "
        "ADD PRIMARY KEY (release_id, plan_year, sha256, unit_slug, statement, part)"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_held_back.plan_year IS "
        "'The plan year (or closing fiscal year) of the document load the held-back table belongs to.'"
    ),
    # published.haushalt_correction: add plan_year backfilled from published.haushalt_document.
    "ALTER TABLE published.haushalt_correction ADD COLUMN plan_year integer",
    """
    UPDATE published.haushalt_correction c
    SET plan_year = d.plan_year
    FROM published.haushalt_document d
    WHERE d.release_id = c.release_id
      AND d.sha256 = c.sha256
    """,
    """
    DO $$
    DECLARE
        missing_count integer;
    BEGIN
        SELECT count(*) INTO missing_count
        FROM published.haushalt_correction
        WHERE plan_year IS NULL;
        IF missing_count > 0 THEN
            RAISE EXCEPTION
                'Migration 0031 cannot backfill plan_year for % row(s) in published.haushalt_correction without a matching published.haushalt_document row',
                missing_count;
        END IF;
    END $$
    """,
    "ALTER TABLE published.haushalt_correction ALTER COLUMN plan_year SET NOT NULL",
    "ALTER TABLE published.haushalt_correction DROP CONSTRAINT haushalt_correction_pkey",
    "ALTER TABLE published.haushalt_correction ADD PRIMARY KEY (release_id, plan_year, sha256, position)",
    (
        "COMMENT ON COLUMN published.haushalt_correction.plan_year IS "
        "'The plan year (or closing fiscal year) of the document load the correction belongs to.'"
    ),
    # 7. core.document.source_lines (LOW-5): persist the full file line count of line-based documents.
    "ALTER TABLE core.document ADD COLUMN source_lines integer",
    (
        "ALTER TABLE core.document "
        "ADD CONSTRAINT ck_document_source_lines CHECK (source_lines IS NULL OR source_lines >= 1)"
    ),
    (
        "COMMENT ON COLUMN core.document.source_lines IS "
        "'Number of lines in a line-based source file; null for PDFs.'"
    ),
    # 8. Remaining published evidence tables (LOW-3): published.haushalt_supplement_overall,
    #    published.haushalt_correction, and published.haushalt_tax_overview.
    "ALTER TABLE published.haushalt_supplement_overall ALTER COLUMN page DROP NOT NULL",
    "ALTER TABLE published.haushalt_supplement_overall ADD COLUMN source_line integer",
    (
        "ALTER TABLE published.haushalt_supplement_overall "
        "ADD CONSTRAINT ck_haushalt_supplement_overall_evidence CHECK ("
        "(page IS NULL) <> (source_line IS NULL) "
        "AND (page IS NULL OR page >= 1) "
        "AND (source_line IS NULL OR source_line >= 1))"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_supplement_overall.page IS "
        "'The page of the supplementary budget document where this overall-plan row stands; "
        "null for line-based files.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_supplement_overall.source_line IS "
        "'The 1-based line number in a line-based supplementary budget file where this "
        "overall-plan row stands; null for PDFs.'"
    ),
    "ALTER TABLE published.haushalt_correction ALTER COLUMN page DROP NOT NULL",
    "ALTER TABLE published.haushalt_correction ADD COLUMN source_line integer",
    (
        "ALTER TABLE published.haushalt_correction "
        "ADD CONSTRAINT ck_haushalt_correction_evidence CHECK ("
        "(page IS NULL) <> (source_line IS NULL) "
        "AND (page IS NULL OR page >= 1) "
        "AND (source_line IS NULL OR source_line >= 1))"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_correction.page IS "
        "'PDF page the corrected figure or misprinted heading stands on, counted from 1; "
        "null for line-based files.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_correction.source_line IS "
        "'1-based line number in a line-based file where the corrected figure stands; "
        "null for PDFs.'"
    ),
    "ALTER TABLE published.haushalt_tax_overview ADD COLUMN source_line integer",
    (
        "ALTER TABLE published.haushalt_tax_overview "
        "ADD CONSTRAINT ck_haushalt_tax_overview_evidence CHECK ("
        "source_line IS NULL OR (page IS NULL AND source_line >= 1))"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_tax_overview.source_line IS "
        "'1-based line number in a line-based source file where the figure stands; "
        "null for PDFs or calculated rows.'"
    ),
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "ALTER TABLE published.haushalt_tax_overview DROP CONSTRAINT IF EXISTS ck_haushalt_tax_overview_evidence",
    "ALTER TABLE published.haushalt_tax_overview DROP COLUMN IF EXISTS source_line",
    "ALTER TABLE published.haushalt_correction DROP CONSTRAINT IF EXISTS ck_haushalt_correction_evidence",
    "ALTER TABLE published.haushalt_correction DROP COLUMN IF EXISTS source_line",
    "ALTER TABLE published.haushalt_correction ALTER COLUMN page SET NOT NULL",
    "ALTER TABLE published.haushalt_supplement_overall DROP CONSTRAINT IF EXISTS ck_haushalt_supplement_overall_evidence",
    "ALTER TABLE published.haushalt_supplement_overall DROP COLUMN IF EXISTS source_line",
    "ALTER TABLE published.haushalt_supplement_overall ALTER COLUMN page SET NOT NULL",
    "ALTER TABLE core.document DROP CONSTRAINT IF EXISTS ck_document_source_lines",
    "ALTER TABLE core.document DROP COLUMN IF EXISTS source_lines",
    "ALTER TABLE published.haushalt_correction DROP CONSTRAINT haushalt_correction_pkey",
    "ALTER TABLE published.haushalt_correction ADD PRIMARY KEY (release_id, sha256, position)",
    "ALTER TABLE published.haushalt_correction DROP COLUMN IF EXISTS plan_year",
    "ALTER TABLE published.haushalt_held_back DROP CONSTRAINT haushalt_held_back_pkey",
    (
        "ALTER TABLE published.haushalt_held_back "
        "ADD PRIMARY KEY (release_id, sha256, unit_slug, statement, part)"
    ),
    "ALTER TABLE published.haushalt_held_back DROP COLUMN IF EXISTS plan_year",
    "ALTER TABLE published.haushalt_caveat_check DROP CONSTRAINT haushalt_caveat_check_pkey",
    "ALTER TABLE published.haushalt_caveat_check ADD PRIMARY KEY (release_id, ars, sha256)",
    "ALTER TABLE published.haushalt_cash_check DROP CONSTRAINT haushalt_cash_check_pkey",
    "ALTER TABLE published.haushalt_cash_check ADD PRIMARY KEY (release_id, ars, sha256)",
    "ALTER TABLE published.haushalt_document DROP CONSTRAINT haushalt_document_pkey",
    "ALTER TABLE published.haushalt_document ADD PRIMARY KEY (release_id, sha256)",
    "ALTER TABLE published.haushalt_document DROP COLUMN IF EXISTS source_lines",
    "ALTER TABLE published.haushalt_dropped_item DROP CONSTRAINT IF EXISTS ck_haushalt_dropped_item_item_fields",
    "ALTER TABLE published.haushalt_dropped_item DROP CONSTRAINT IF EXISTS ck_haushalt_dropped_item_item_kind",
    "ALTER TABLE published.haushalt_dropped_item DROP CONSTRAINT IF EXISTS ck_haushalt_dropped_item_evidence",
    "ALTER TABLE published.haushalt_dropped_item DROP CONSTRAINT IF EXISTS ck_haushalt_dropped_item_check_status",
    (
        "ALTER TABLE published.haushalt_dropped_item "
        "ADD CONSTRAINT ck_haushalt_dropped_item_check_status CHECK ("
        "check_status IN ('exact', 'rounding'))"
    ),
    (
        "ALTER TABLE published.haushalt_dropped_item "
        "DROP COLUMN IF EXISTS supplement_source_line, "
        "DROP COLUMN IF EXISTS source_line, "
        "DROP COLUMN IF EXISTS product, "
        "DROP COLUMN IF EXISTS account, "
        "DROP COLUMN IF EXISTS item_kind"
    ),
    "ALTER TABLE published.haushalt_dropped_item ALTER COLUMN page SET NOT NULL",
    "ALTER TABLE published.haushalt_amount DROP CONSTRAINT IF EXISTS ck_haushalt_amount_item_fields",
    "ALTER TABLE published.haushalt_amount DROP CONSTRAINT IF EXISTS ck_haushalt_amount_item_kind",
    "ALTER TABLE published.haushalt_amount DROP CONSTRAINT IF EXISTS ck_haushalt_amount_page_present",
    (
        "ALTER TABLE published.haushalt_amount "
        "ADD CONSTRAINT ck_haushalt_amount_page_present CHECK ("
        "page IS NOT NULL OR supplement_derived IN ('upper_sum', 'overall_attribution'))"
    ),
    "ALTER TABLE published.haushalt_amount DROP CONSTRAINT IF EXISTS ck_haushalt_amount_check_status",
    (
        "ALTER TABLE published.haushalt_amount "
        "ADD CONSTRAINT ck_haushalt_amount_check_status CHECK ("
        "check_status IN ('exact', 'rounding'))"
    ),
    (
        "ALTER TABLE published.haushalt_amount "
        "DROP COLUMN IF EXISTS replaced_source_line, "
        "DROP COLUMN IF EXISTS source_line, "
        "DROP COLUMN IF EXISTS product, "
        "DROP COLUMN IF EXISTS account, "
        "DROP COLUMN IF EXISTS item_kind"
    ),
    "ALTER TABLE published.haushalt_amount ALTER COLUMN row_no SET NOT NULL",
    "ALTER TABLE haushalt.line DROP CONSTRAINT IF EXISTS ck_line_item_fields",
    "ALTER TABLE haushalt.line DROP CONSTRAINT IF EXISTS ck_line_item_kind",
    "ALTER TABLE haushalt.line DROP CONSTRAINT IF EXISTS ck_line_evidence_xor",
    (
        "ALTER TABLE haushalt.line "
        "DROP COLUMN IF EXISTS product, "
        "DROP COLUMN IF EXISTS account, "
        "DROP COLUMN IF EXISTS item_kind, "
        "DROP COLUMN IF EXISTS source_line"
    ),
    "ALTER TABLE haushalt.line ALTER COLUMN page SET NOT NULL",
    "ALTER TABLE haushalt.line ALTER COLUMN row_no SET NOT NULL",
    "ALTER TABLE haushalt.plan_table DROP CONSTRAINT IF EXISTS ck_plan_table_check_status",
    (
        "ALTER TABLE haushalt.plan_table "
        "ADD CONSTRAINT ck_plan_table_check_status CHECK ("
        "check_status IN ('exact', 'rounding', 'failed', 'incomplete'))"
    ),
    (
        "ALTER TABLE haushalt.plan_table "
        "DROP COLUMN IF EXISTS form_free, "
        "DROP COLUMN IF EXISTS source_lines"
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
    "RESET ROLE",
)


def upgrade() -> None:
    """Apply migration 0031 under malenter_owner."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Revert migration 0031 under malenter_owner."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
