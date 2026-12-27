"""Add statutory budget schedules tables and release checks.

Revision ID: 0039
Revises: 0038
Create Date: 2026-12-26

Creates dedicated internal and published tables for statutory budget schedules
outside core budget statements (debt, reserves, maturities, cash-flow memos,
and future statutory schedules), without modifying core budget amounts or
totals:

- Internal ``haushalt`` schema: ``haushalt.schedule_table``,
  ``haushalt.schedule_row``, ``haushalt.schedule_amount``,
  ``haushalt.schedule_sum_check``, plus ``schedules_unreadable`` on
  ``haushalt.load``.
- Published schema: ``published.haushalt_schedule``,
  ``published.haushalt_schedule_row``, ``published.haushalt_schedule_amount``,
  ``published.haushalt_schedule_check``, plus ``schedules_unreadable`` on
  ``published.haushalt_document``.
"""

from __future__ import annotations

from alembic import op

revision = "0039"
down_revision = "0038"
branch_labels = None
depends_on = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    # haushalt.load: schedules_unreadable
    "ALTER TABLE haushalt.load ADD COLUMN IF NOT EXISTS schedules_unreadable jsonb",
    "COMMENT ON COLUMN haushalt.load.schedules_unreadable IS 'JSON array of `{page, page_end?, schedule, reason}` entries reported in `Reading.schedules_unreadable` (statutory schedule pages without readable table text or with undecodable coded fonts); null for loads written before migration 0039.'",
    # The view lists its columns, so a new one of the table has to be named here as well.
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
        tax_overview_unreadable,
        schedules_unreadable
    FROM haushalt.load
    ORDER BY document_id, plan_year, loaded_at DESC, id DESC
    """,
    # published.haushalt_document: schedules_unreadable
    "ALTER TABLE published.haushalt_document ADD COLUMN IF NOT EXISTS schedules_unreadable jsonb NOT NULL DEFAULT '[]'::jsonb",
    "COMMENT ON COLUMN published.haushalt_document.schedules_unreadable IS 'JSON array of `{page, page_end?, schedule, reason}` entries where a statutory schedule page had no readable table text or undecodable coded fonts.'",
    # haushalt.schedule_table
    """
    CREATE TABLE haushalt.schedule_table (
        id serial PRIMARY KEY,
        load_id integer NOT NULL REFERENCES haushalt.load(id) ON DELETE CASCADE,
        schedule text NOT NULL,
        legal_reference text NOT NULL,
        title text NOT NULL,
        pages integer[] NOT NULL DEFAULT '{}'::integer[],
        source_lines integer[] NOT NULL DEFAULT '{}'::integer[],
        unit_eur integer,
        is_empty_notice boolean NOT NULL DEFAULT false,
        empty_notice_text text,
        check_status text NOT NULL CHECK (check_status IN ('exact', 'rounding', 'failed', 'incomplete', 'unchecked', 'empty_notice')),
        check_notes text,
        footnotes jsonb,
        UNIQUE (load_id, schedule),
        CONSTRAINT ck_schedule_table_evidence CHECK ((cardinality(pages) > 0) <> (cardinality(source_lines) > 0))
    )
    """,
    "COMMENT ON TABLE haushalt.schedule_table IS 'One statutory budget schedule table (outside core result/financial statements and tax overviews, for example debt, reserves, maturities, or cash-flow memos) read from a budget plan, supplementary budget, or annual accounts document.'",
    "COMMENT ON COLUMN haushalt.schedule_table.id IS 'Key of the row, written by the database.'",
    "COMMENT ON COLUMN haushalt.schedule_table.load_id IS 'The load this schedule was read in.'",
    "COMMENT ON COLUMN haushalt.schedule_table.schedule IS 'Statutory schedule key declared on the state''s profile (for example `loans_nr2`, `total_debt_nr17`, `liabilities_maturity`).'",
    "COMMENT ON COLUMN haushalt.schedule_table.legal_reference IS 'Statutory legal reference declared on the state''s profile.'",
    "COMMENT ON COLUMN haushalt.schedule_table.title IS 'Printed heading or title of the schedule table.'",
    "COMMENT ON COLUMN haushalt.schedule_table.pages IS '1-based PDF page numbers spanned by the schedule table; empty array for line-based files.'",
    "COMMENT ON COLUMN haushalt.schedule_table.source_lines IS '1-based file line numbers spanned by the schedule table; empty array for PDF documents.'",
    "COMMENT ON COLUMN haushalt.schedule_table.unit_eur IS 'Default monetary scale of the table''s printed figures in euros (`1`, `1000`, `1000000`); null when non-monetary or mixed.'",
    "COMMENT ON COLUMN haushalt.schedule_table.is_empty_notice IS 'Whether the document prints a statutory empty notice (`Fehlanzeige`) instead of numeric rows.'",
    "COMMENT ON COLUMN haushalt.schedule_table.empty_notice_text IS 'Verbatim empty-notice text printed when `is_empty_notice` is true; null otherwise.'",
    "COMMENT ON COLUMN haushalt.schedule_table.check_status IS 'Outcome of recomputing every printed sum and roll-forward inside the schedule table (`unchecked` when no printed sum exists to prove; `empty_notice` only when a statutory empty notice is printed).'",
    "COMMENT ON COLUMN haushalt.schedule_table.check_notes IS 'Differences, problems, and reader notes recorded while checking the schedule table.'",
    "COMMENT ON COLUMN haushalt.schedule_table.footnotes IS 'JSON object mapping footnote markers to verbatim footnote text printed below the schedule table.'",
    # haushalt.schedule_row
    """
    CREATE TABLE haushalt.schedule_row (
        id serial PRIMARY KEY,
        schedule_table_id integer NOT NULL REFERENCES haushalt.schedule_table(id) ON DELETE CASCADE,
        position integer NOT NULL CHECK (position >= 1),
        row_key text NOT NULL,
        printed_label text,
        section text,
        is_total boolean NOT NULL DEFAULT false,
        page integer CHECK (page IS NULL OR page >= 1),
        source_line integer CHECK (source_line IS NULL OR source_line >= 1),
        UNIQUE (schedule_table_id, position),
        UNIQUE (schedule_table_id, row_key),
        CONSTRAINT ck_schedule_row_evidence CHECK ((page IS NOT NULL) <> (source_line IS NOT NULL))
    )
    """,
    "COMMENT ON TABLE haushalt.schedule_row IS 'One semantic row of a loaded statutory schedule table in printed order.'",
    "COMMENT ON COLUMN haushalt.schedule_row.id IS 'Key of the row, written by the database.'",
    "COMMENT ON COLUMN haushalt.schedule_row.schedule_table_id IS 'The schedule table the row belongs to.'",
    "COMMENT ON COLUMN haushalt.schedule_row.position IS '1-based printed order of the row within the schedule table.'",
    "COMMENT ON COLUMN haushalt.schedule_row.row_key IS 'Stable semantic key of the row declared on the state''s schedule form (or deterministic slug for dynamic rows such as individual leases).'",
    "COMMENT ON COLUMN haushalt.schedule_row.printed_label IS 'Row or column label as printed in the source document; null when a header cannot be assembled cleanly without fragments.'",
    "COMMENT ON COLUMN haushalt.schedule_row.section IS 'Optional statutory section heading under which the row stands.'",
    "COMMENT ON COLUMN haushalt.schedule_row.is_total IS 'Whether the row is a printed total or subtotal.'",
    "COMMENT ON COLUMN haushalt.schedule_row.page IS '1-based PDF page where the row stands (mutually exclusive with `source_line`).'",
    "COMMENT ON COLUMN haushalt.schedule_row.source_line IS '1-based file line where the row stands (mutually exclusive with `page`).'",
    # haushalt.schedule_amount
    """
    CREATE TABLE haushalt.schedule_amount (
        id serial PRIMARY KEY,
        schedule_row_id integer NOT NULL REFERENCES haushalt.schedule_row(id) ON DELETE CASCADE,
        column_meaning text NOT NULL CHECK (
            column_meaning IN (
                'opening_stock', 'closing_stock', 'stock_at_date', 'inflow', 'outflow',
                'addition', 'withdrawal', 'change', 'change_pct', 'plan', 'actual',
                'maturity_lt_1y', 'maturity_1_5y', 'maturity_gt_5y', 'maturity_year',
                'per_resident_printed', 'carryover_authorisation', 'memo_borrowing'
            )
        ),
        basis text CHECK (
            basis IS NULL OR basis IN (
                'actual', 'plan', 'unstated', 'supplement_previous', 'supplement_change', 'supplement_new'
            )
        ),
        basis_inferred boolean NOT NULL DEFAULT false,
        fiscal_year integer,
        as_of_date date,
        maturity_year integer,
        maturity_open_ended boolean NOT NULL DEFAULT false,
        amount numeric(18, 4) NOT NULL,
        unit text NOT NULL CHECK (unit IN ('EUR', 'EUR_per_resident', 'percent', 'FTE')),
        precision_eur integer,
        footnote_marks text[] NOT NULL DEFAULT '{}'::text[],
        page integer CHECK (page IS NULL OR page >= 1),
        source_line integer CHECK (source_line IS NULL OR source_line >= 1),
        UNIQUE NULLS NOT DISTINCT (
            schedule_row_id,
            column_meaning,
            basis,
            fiscal_year,
            as_of_date,
            maturity_year,
            maturity_open_ended
        ),
        CONSTRAINT ck_schedule_amount_evidence CHECK ((page IS NOT NULL) <> (source_line IS NOT NULL))
    )
    """,
    "COMMENT ON TABLE haushalt.schedule_amount IS 'One numeric cell of a loaded statutory schedule row, keyed by its column meaning, basis, year/date, and maturity metadata.'",
    "COMMENT ON COLUMN haushalt.schedule_amount.id IS 'Key of the row, written by the database.'",
    "COMMENT ON COLUMN haushalt.schedule_amount.schedule_row_id IS 'The schedule row the amount belongs to.'",
    "COMMENT ON COLUMN haushalt.schedule_amount.column_meaning IS 'Semantic meaning of the column declared on the state''s schedule form.'",
    "COMMENT ON COLUMN haushalt.schedule_amount.basis IS 'Whether the cell is an actual figure, a plan/forecast figure, an unstated figure (`unstated`, where a non-accounts document prints no plan/actual label), or a supplement column (`supplement_previous`, `supplement_change`, `supplement_new`); null where not applicable.'",
    "COMMENT ON COLUMN haushalt.schedule_amount.basis_inferred IS 'True when `basis` was inferred rather than printed on the table. False for annual accounts: the kind of the document says that their figures are actual.'",
    "COMMENT ON COLUMN haushalt.schedule_amount.fiscal_year IS 'Fiscal year the figure refers to; null when not tied to a single fiscal year.'",
    "COMMENT ON COLUMN haushalt.schedule_amount.as_of_date IS 'Balance date (`YYYY-MM-DD`) when the column states a stock at a specific date; null otherwise.'",
    "COMMENT ON COLUMN haushalt.schedule_amount.maturity_year IS 'Target maturity year for commitment-maturity schedules; null otherwise.'",
    "COMMENT ON COLUMN haushalt.schedule_amount.maturity_open_ended IS 'True when `maturity_year` denotes an open-ended bucket (`YYYYff`).'",
    "COMMENT ON COLUMN haushalt.schedule_amount.amount IS 'Exact numeric value scaled to `unit`.'",
    "COMMENT ON COLUMN haushalt.schedule_amount.unit IS 'Unit of `amount`: `EUR`, `EUR_per_resident`, `percent`, or `FTE`.'",
    "COMMENT ON COLUMN haushalt.schedule_amount.precision_eur IS 'Rounding step of `amount` in euros (`1`, `1000`, `10000`, etc.); null for non-monetary units.'",
    "COMMENT ON COLUMN haushalt.schedule_amount.footnote_marks IS 'Footnote markers attached to the row or column.'",
    "COMMENT ON COLUMN haushalt.schedule_amount.page IS '1-based PDF page where the amount stands (mutually exclusive with `source_line`).'",
    "COMMENT ON COLUMN haushalt.schedule_amount.source_line IS '1-based file line where the amount stands (mutually exclusive with `page`).'",
    # haushalt.schedule_sum_check
    """
    CREATE TABLE haushalt.schedule_sum_check (
        id serial PRIMARY KEY,
        schedule_table_id integer NOT NULL REFERENCES haushalt.schedule_table(id) ON DELETE CASCADE,
        check_kind text NOT NULL CHECK (
            check_kind IN (
                'rollforward', 'vertical_sum', 'horizontal_sum',
                'total_debt_i', 'total_debt_ii', 'yoy_change'
            )
        ),
        subject text NOT NULL,
        fiscal_year integer,
        printed_value numeric(18, 4) NOT NULL,
        computed_value numeric(18, 4) NOT NULL,
        tolerance numeric(18, 4) NOT NULL,
        status text NOT NULL CHECK (status IN ('exact', 'rounding', 'failed')),
        page integer CHECK (page IS NULL OR page >= 1),
        source_line integer CHECK (source_line IS NULL OR source_line >= 1),
        note text,
        UNIQUE (schedule_table_id, check_kind, subject),
        CONSTRAINT ck_schedule_sum_check_evidence CHECK ((page IS NOT NULL) <> (source_line IS NOT NULL))
    )
    """,
    "COMMENT ON TABLE haushalt.schedule_sum_check IS 'One recomputed arithmetic check (printed total, subtotal, roll-forward, or year-on-year change) performed while reading a statutory schedule table.'",
    "COMMENT ON COLUMN haushalt.schedule_sum_check.id IS 'Key of the row, written by the database.'",
    "COMMENT ON COLUMN haushalt.schedule_sum_check.schedule_table_id IS 'The schedule table the check belongs to.'",
    "COMMENT ON COLUMN haushalt.schedule_sum_check.check_kind IS 'Kind of printed-sum or roll-forward rule verified.'",
    "COMMENT ON COLUMN haushalt.schedule_sum_check.subject IS 'Deterministic key naming the checked row, column, or year.'",
    "COMMENT ON COLUMN haushalt.schedule_sum_check.fiscal_year IS 'Fiscal year checked, where applicable.'",
    "COMMENT ON COLUMN haushalt.schedule_sum_check.printed_value IS 'Value printed in the document, scaled to euros (or percent).'",
    "COMMENT ON COLUMN haushalt.schedule_sum_check.computed_value IS 'Value recomputed from the printed component terms.'",
    "COMMENT ON COLUMN haushalt.schedule_sum_check.tolerance IS 'Rounding tolerance allowed for the table''s printed precision.'",
    "COMMENT ON COLUMN haushalt.schedule_sum_check.status IS 'Outcome of comparing `printed_value` with `computed_value` within `tolerance`.'",
    "COMMENT ON COLUMN haushalt.schedule_sum_check.page IS '1-based PDF page where the checked figure stands (mutually exclusive with `source_line`).'",
    "COMMENT ON COLUMN haushalt.schedule_sum_check.source_line IS '1-based file line where the checked figure stands (mutually exclusive with `page`).'",
    "COMMENT ON COLUMN haushalt.schedule_sum_check.note IS 'Optional diagnostic note recorded by the reader.'",
    # published.haushalt_schedule
    """
    CREATE TABLE published.haushalt_schedule (
        release_id integer NOT NULL REFERENCES core.release(id) ON DELETE CASCADE,
        ars char(12) NOT NULL,
        position integer NOT NULL CHECK (position >= 1),
        schedule text NOT NULL,
        legal_reference text NOT NULL,
        title text NOT NULL,
        source_kind text NOT NULL CHECK (source_kind IN ('budget_plan', 'supplementary_budget', 'annual_accounts')),
        source_plan_year integer NOT NULL,
        source_supplement smallint,
        document_sha256 char(64) NOT NULL,
        pages integer[] NOT NULL DEFAULT '{}'::integer[],
        source_lines integer[] NOT NULL DEFAULT '{}'::integer[],
        unit_eur integer,
        is_empty_notice boolean NOT NULL DEFAULT false,
        empty_notice_text text,
        check_status text NOT NULL CHECK (check_status IN ('exact', 'rounding', 'failed', 'incomplete', 'unchecked', 'empty_notice')),
        check_notes text,
        footnotes jsonb,
        PRIMARY KEY (release_id, ars, position),
        UNIQUE NULLS NOT DISTINCT (
            release_id,
            ars,
            schedule,
            document_sha256,
            source_plan_year,
            source_supplement
        )
    )
    """,
    "COMMENT ON TABLE published.haushalt_schedule IS 'Released statutory budget schedule tables (debt, reserves, maturities, cash-flow memos, and future statutory schedules) across plans, supplements, and annual accounts. Stored separately from core budget statement amounts.'",
    "COMMENT ON COLUMN published.haushalt_schedule.release_id IS 'The release the row belongs to.'",
    "COMMENT ON COLUMN published.haushalt_schedule.ars IS 'The municipality''s regional key.'",
    "COMMENT ON COLUMN published.haushalt_schedule.position IS 'Deterministic 1-based order of the schedule table within the release.'",
    "COMMENT ON COLUMN published.haushalt_schedule.schedule IS 'Statutory schedule key declared on the state''s profile.'",
    "COMMENT ON COLUMN published.haushalt_schedule.legal_reference IS 'Statutory legal reference declared on the state''s profile.'",
    "COMMENT ON COLUMN published.haushalt_schedule.title IS 'Printed heading or title of the schedule table.'",
    "COMMENT ON COLUMN published.haushalt_schedule.source_kind IS 'Kind of source document (`budget_plan`, `supplementary_budget`, or `annual_accounts`).'",
    "COMMENT ON COLUMN published.haushalt_schedule.source_plan_year IS 'Budget year of the source plan/supplement, or closing year of annual accounts.'",
    "COMMENT ON COLUMN published.haushalt_schedule.source_supplement IS 'Supplement number when `source_kind` is `supplementary_budget`; null otherwise.'",
    "COMMENT ON COLUMN published.haushalt_schedule.document_sha256 IS 'SHA-256 of the source document, as in `published.haushalt_document`.'",
    "COMMENT ON COLUMN published.haushalt_schedule.pages IS '1-based PDF page numbers spanned by the schedule table; empty array for line-based files.'",
    "COMMENT ON COLUMN published.haushalt_schedule.source_lines IS '1-based file line numbers spanned by the schedule table; empty array for PDF documents.'",
    "COMMENT ON COLUMN published.haushalt_schedule.unit_eur IS 'Default monetary scale of the table''s printed figures in euros (`1`, `1000`, `1000000`); null when non-monetary or mixed.'",
    "COMMENT ON COLUMN published.haushalt_schedule.is_empty_notice IS 'Whether the document prints a statutory empty notice (`Fehlanzeige`) instead of numeric rows.'",
    "COMMENT ON COLUMN published.haushalt_schedule.empty_notice_text IS 'Verbatim empty-notice text printed when `is_empty_notice` is true; null otherwise.'",
    "COMMENT ON COLUMN published.haushalt_schedule.check_status IS 'Outcome of recomputing every printed sum and roll-forward inside the schedule table (`unchecked` when no printed sum exists to prove; `empty_notice` only when a statutory empty notice is printed).'",
    "COMMENT ON COLUMN published.haushalt_schedule.check_notes IS 'Differences, problems, and reader notes recorded for the schedule table.'",
    "COMMENT ON COLUMN published.haushalt_schedule.footnotes IS 'JSON object mapping footnote markers to verbatim footnote text printed below the schedule table.'",
    # published.haushalt_schedule_row
    """
    CREATE TABLE published.haushalt_schedule_row (
        release_id integer NOT NULL REFERENCES core.release(id) ON DELETE CASCADE,
        ars char(12) NOT NULL,
        position integer NOT NULL CHECK (position >= 1),
        schedule text NOT NULL,
        source_kind text NOT NULL CHECK (source_kind IN ('budget_plan', 'supplementary_budget', 'annual_accounts')),
        source_plan_year integer NOT NULL,
        source_supplement smallint,
        document_sha256 char(64) NOT NULL,
        row_order integer NOT NULL CHECK (row_order >= 1),
        row_key text NOT NULL,
        printed_label text,
        section text,
        is_total boolean NOT NULL DEFAULT false,
        page integer CHECK (page IS NULL OR page >= 1),
        source_line integer CHECK (source_line IS NULL OR source_line >= 1),
        PRIMARY KEY (release_id, ars, position),
        UNIQUE NULLS NOT DISTINCT (
            release_id,
            ars,
            schedule,
            document_sha256,
            source_plan_year,
            source_supplement,
            row_key
        ),
        CONSTRAINT ck_pub_schedule_row_evidence CHECK ((page IS NOT NULL) <> (source_line IS NOT NULL))
    )
    """,
    "COMMENT ON TABLE published.haushalt_schedule_row IS 'Released semantic rows of statutory budget schedule tables in printed order.'",
    "COMMENT ON COLUMN published.haushalt_schedule_row.release_id IS 'The release the row belongs to.'",
    "COMMENT ON COLUMN published.haushalt_schedule_row.ars IS 'The municipality''s regional key.'",
    "COMMENT ON COLUMN published.haushalt_schedule_row.position IS 'Deterministic 1-based order of the row within the release.'",
    "COMMENT ON COLUMN published.haushalt_schedule_row.schedule IS 'Statutory schedule key declared on the state''s profile.'",
    "COMMENT ON COLUMN published.haushalt_schedule_row.source_kind IS 'Kind of source document (`budget_plan`, `supplementary_budget`, or `annual_accounts`).'",
    "COMMENT ON COLUMN published.haushalt_schedule_row.source_plan_year IS 'Budget year of the source plan/supplement, or closing year of annual accounts.'",
    "COMMENT ON COLUMN published.haushalt_schedule_row.source_supplement IS 'Supplement number when `source_kind` is `supplementary_budget`; null otherwise.'",
    "COMMENT ON COLUMN published.haushalt_schedule_row.document_sha256 IS 'SHA-256 of the source document, as in `published.haushalt_document`.'",
    "COMMENT ON COLUMN published.haushalt_schedule_row.row_order IS '1-based printed order of the row within its schedule table.'",
    "COMMENT ON COLUMN published.haushalt_schedule_row.row_key IS 'Stable semantic row key declared on the state''s schedule form.'",
    "COMMENT ON COLUMN published.haushalt_schedule_row.printed_label IS 'Row or column label as printed in the source document; null when a header cannot be assembled cleanly without fragments.'",
    "COMMENT ON COLUMN published.haushalt_schedule_row.section IS 'Optional statutory section heading under which the row stands.'",
    "COMMENT ON COLUMN published.haushalt_schedule_row.is_total IS 'Whether the row is a printed total or subtotal.'",
    "COMMENT ON COLUMN published.haushalt_schedule_row.page IS '1-based PDF page where the row stands (mutually exclusive with `source_line`).'",
    "COMMENT ON COLUMN published.haushalt_schedule_row.source_line IS '1-based file line where the row stands (mutually exclusive with `page`).'",
    # published.haushalt_schedule_amount
    """
    CREATE TABLE published.haushalt_schedule_amount (
        release_id integer NOT NULL REFERENCES core.release(id) ON DELETE CASCADE,
        ars char(12) NOT NULL,
        position integer NOT NULL CHECK (position >= 1),
        schedule text NOT NULL,
        row_key text NOT NULL,
        printed_label text,
        section text,
        is_total boolean NOT NULL DEFAULT false,
        column_meaning text NOT NULL CHECK (
            column_meaning IN (
                'opening_stock', 'closing_stock', 'stock_at_date', 'inflow', 'outflow',
                'addition', 'withdrawal', 'change', 'change_pct', 'plan', 'actual',
                'maturity_lt_1y', 'maturity_1_5y', 'maturity_gt_5y', 'maturity_year',
                'per_resident_printed', 'carryover_authorisation', 'memo_borrowing'
            )
        ),
        basis text CHECK (
            basis IS NULL OR basis IN (
                'actual', 'plan', 'unstated', 'supplement_previous', 'supplement_change', 'supplement_new'
            )
        ),
        basis_inferred boolean NOT NULL DEFAULT false,
        fiscal_year integer,
        as_of_date date,
        maturity_year integer,
        maturity_open_ended boolean NOT NULL DEFAULT false,
        amount numeric(18, 4) NOT NULL,
        unit text NOT NULL CHECK (unit IN ('EUR', 'EUR_per_resident', 'percent', 'FTE')),
        precision_eur integer,
        source_kind text NOT NULL CHECK (source_kind IN ('budget_plan', 'supplementary_budget', 'annual_accounts')),
        source_plan_year integer NOT NULL,
        source_supplement smallint,
        document_sha256 char(64) NOT NULL,
        page integer CHECK (page IS NULL OR page >= 1),
        source_line integer CHECK (source_line IS NULL OR source_line >= 1),
        selected boolean NOT NULL DEFAULT false,
        footnote text,
        PRIMARY KEY (release_id, ars, position),
        CONSTRAINT ck_pub_schedule_amount_evidence CHECK ((page IS NOT NULL) <> (source_line IS NOT NULL))
    )
    """,
    "COMMENT ON TABLE published.haushalt_schedule_amount IS 'Released numeric amounts of statutory budget schedules across plans, supplements, and annual accounts. Audited annual accounts win (`selected = true`) over preliminary figures from budget plans for the same date/year, while all other observations stay readable with `selected = false`.'",
    "COMMENT ON COLUMN published.haushalt_schedule_amount.release_id IS 'The release the row belongs to.'",
    "COMMENT ON COLUMN published.haushalt_schedule_amount.ars IS 'The municipality''s regional key.'",
    "COMMENT ON COLUMN published.haushalt_schedule_amount.position IS 'Deterministic 1-based order of the observation within the release.'",
    "COMMENT ON COLUMN published.haushalt_schedule_amount.schedule IS 'Statutory schedule key declared on the state''s profile.'",
    "COMMENT ON COLUMN published.haushalt_schedule_amount.row_key IS 'Stable semantic row key declared on the state''s schedule form.'",
    "COMMENT ON COLUMN published.haushalt_schedule_amount.printed_label IS 'Row or column label as printed in the source document; null when a header cannot be assembled cleanly without fragments.'",
    "COMMENT ON COLUMN published.haushalt_schedule_amount.section IS 'Optional statutory section heading under which the row stands.'",
    "COMMENT ON COLUMN published.haushalt_schedule_amount.is_total IS 'Whether the row is a printed total or subtotal.'",
    "COMMENT ON COLUMN published.haushalt_schedule_amount.column_meaning IS 'Semantic meaning of the column declared on the state''s schedule form.'",
    "COMMENT ON COLUMN published.haushalt_schedule_amount.basis IS 'Whether the cell is an actual figure, a plan/forecast figure, an unstated figure (`unstated`), or a supplement column; null where not applicable.'",
    "COMMENT ON COLUMN published.haushalt_schedule_amount.basis_inferred IS 'True when `basis` was inferred rather than printed on the table. False for annual accounts: the kind of the document says that their figures are actual.'",
    "COMMENT ON COLUMN published.haushalt_schedule_amount.fiscal_year IS 'Fiscal year the figure refers to; null when not tied to a single fiscal year.'",
    "COMMENT ON COLUMN published.haushalt_schedule_amount.as_of_date IS 'Balance date (`YYYY-MM-DD`) when the column states a stock at a specific date; null otherwise.'",
    "COMMENT ON COLUMN published.haushalt_schedule_amount.maturity_year IS 'Target maturity year for commitment-maturity schedules; null otherwise.'",
    "COMMENT ON COLUMN published.haushalt_schedule_amount.maturity_open_ended IS 'True when `maturity_year` denotes an open-ended bucket (`YYYYff`).'",
    "COMMENT ON COLUMN published.haushalt_schedule_amount.amount IS 'Exact numeric value scaled to `unit`.'",
    "COMMENT ON COLUMN published.haushalt_schedule_amount.unit IS 'Unit of `amount`: `EUR`, `EUR_per_resident`, `percent`, or `FTE`.'",
    "COMMENT ON COLUMN published.haushalt_schedule_amount.precision_eur IS 'Rounding step of `amount` in euros (`1`, `1000`, `10000`, etc.); null for non-monetary units.'",
    "COMMENT ON COLUMN published.haushalt_schedule_amount.source_kind IS 'Kind of source document (`budget_plan`, `supplementary_budget`, or `annual_accounts`).'",
    "COMMENT ON COLUMN published.haushalt_schedule_amount.source_plan_year IS 'Budget year of the source plan/supplement, or closing year of annual accounts.'",
    "COMMENT ON COLUMN published.haushalt_schedule_amount.source_supplement IS 'Supplement number when `source_kind` is `supplementary_budget`; null otherwise.'",
    "COMMENT ON COLUMN published.haushalt_schedule_amount.document_sha256 IS 'SHA-256 of the source document, as in `published.haushalt_document`.'",
    "COMMENT ON COLUMN published.haushalt_schedule_amount.page IS '1-based PDF page where the amount stands (mutually exclusive with `source_line`).'",
    "COMMENT ON COLUMN published.haushalt_schedule_amount.source_line IS '1-based file line where the amount stands (mutually exclusive with `page`).'",
    "COMMENT ON COLUMN published.haushalt_schedule_amount.selected IS 'True for the single canonical winning figure per series point (audited accounts win over preliminary plan figures; newer supplement/plan wins over older); false for kept superseded observations.'",
    "COMMENT ON COLUMN published.haushalt_schedule_amount.footnote IS 'Resolved verbatim footnote text attached to this cell; null when none.'",
    # published.haushalt_schedule_check
    """
    CREATE TABLE published.haushalt_schedule_check (
        release_id integer NOT NULL REFERENCES core.release(id) ON DELETE CASCADE,
        ars char(12) NOT NULL,
        position integer NOT NULL CHECK (position >= 1),
        schedule text NOT NULL,
        check_kind text NOT NULL CHECK (
            check_kind IN (
                'printed_sum',
                'cross_document_stock',
                'financial_statement_borrowing',
                'financial_statement_redemption',
                'third_party_rollforward',
                'release_summary'
            )
        ),
        subject text NOT NULL,
        fiscal_year integer,
        as_of_date date,
        status text NOT NULL CHECK (status IN ('exact', 'rounding', 'plan_vs_actual', 'plan_revision', 'unstated_revision', 'diff', 'failed', 'break', 'ok', 'empty')),
        expected_amount numeric(18, 4),
        observed_amount numeric(18, 4),
        diff_amount numeric(18, 4),
        tolerance numeric(18, 4),
        unit text CHECK (unit IS NULL OR unit IN ('EUR', 'EUR_per_resident', 'percent', 'FTE')),
        source_kind text CHECK (
            source_kind IS NULL OR source_kind IN ('budget_plan', 'supplementary_budget', 'annual_accounts')
        ),
        source_plan_year integer,
        source_supplement smallint,
        document_sha256 char(64),
        page integer CHECK (page IS NULL OR page >= 1),
        source_line integer CHECK (source_line IS NULL OR source_line >= 1),
        other_schedule text,
        other_document_sha256 char(64),
        other_page integer CHECK (other_page IS NULL OR other_page >= 1),
        observed_basis text CHECK (
            observed_basis IS NULL OR observed_basis IN (
                'actual', 'plan', 'unstated', 'supplement_previous', 'supplement_change', 'supplement_new'
            )
        ),
        expected_basis text CHECK (
            expected_basis IS NULL OR expected_basis IN (
                'actual', 'plan', 'unstated', 'supplement_previous', 'supplement_change', 'supplement_new'
            )
        ),
        note text,
        note_en text,
        PRIMARY KEY (release_id, ars, position)
    )
    """,
    "COMMENT ON TABLE published.haushalt_schedule_check IS 'Release-time proof and verification checks for statutory budget schedules: recomputed printed sums and roll-forwards, cross-document same-date stock comparisons, borrowing and redemption comparisons against the released financial statement, third-party-money opening-vs-prior-closing roll-forward checks, and a release-level summary row confirming schedule checks ran.'",
    "COMMENT ON COLUMN published.haushalt_schedule_check.release_id IS 'The release the check belongs to.'",
    "COMMENT ON COLUMN published.haushalt_schedule_check.ars IS 'The municipality''s regional key.'",
    "COMMENT ON COLUMN published.haushalt_schedule_check.position IS 'Deterministic 1-based order of the check within the release.'",
    "COMMENT ON COLUMN published.haushalt_schedule_check.schedule IS 'Statutory schedule key checked, or `release` for the release-level summary check.'",
    "COMMENT ON COLUMN published.haushalt_schedule_check.check_kind IS 'Kind of proof check performed.'",
    "COMMENT ON COLUMN published.haushalt_schedule_check.subject IS 'Deterministic key naming the checked row, column, year, or pair of observations.'",
    "COMMENT ON COLUMN published.haushalt_schedule_check.fiscal_year IS 'Fiscal year checked, where applicable.'",
    "COMMENT ON COLUMN published.haushalt_schedule_check.as_of_date IS 'Balance date checked, where applicable.'",
    "COMMENT ON COLUMN published.haushalt_schedule_check.status IS 'Outcome of the check: `exact`, `rounding`, `plan_vs_actual`, `plan_revision`, `unstated_revision`, `diff`, `failed`, `break`, `ok`, or `empty`.'",
    "COMMENT ON COLUMN published.haushalt_schedule_check.expected_amount IS 'Reference amount (recomputed sum, winning audited stock, financial-statement figure, or prior year''s closing balance).'",
    "COMMENT ON COLUMN published.haushalt_schedule_check.observed_amount IS 'Observed printed amount being checked (printed total, preliminary plan figure, schedule figure, or current year''s opening balance).'",
    "COMMENT ON COLUMN published.haushalt_schedule_check.diff_amount IS 'Signed difference `observed_amount - expected_amount`.'",
    "COMMENT ON COLUMN published.haushalt_schedule_check.tolerance IS 'Allowed rounding tolerance for this comparison.'",
    "COMMENT ON COLUMN published.haushalt_schedule_check.unit IS 'Unit of the compared amounts (`EUR`, `EUR_per_resident`, `percent`, or `FTE`); null on summary rows.'",
    "COMMENT ON COLUMN published.haushalt_schedule_check.source_kind IS 'Source document kind of the observed figure; null on release-level summary rows.'",
    "COMMENT ON COLUMN published.haushalt_schedule_check.source_plan_year IS 'Plan or closing year of the observed figure''s document; null on summary rows.'",
    "COMMENT ON COLUMN published.haushalt_schedule_check.source_supplement IS 'Supplement number of the observed figure''s document, where applicable.'",
    "COMMENT ON COLUMN published.haushalt_schedule_check.document_sha256 IS 'SHA-256 of the observed figure''s source document.'",
    "COMMENT ON COLUMN published.haushalt_schedule_check.page IS '1-based PDF page of the observed figure.'",
    "COMMENT ON COLUMN published.haushalt_schedule_check.source_line IS '1-based file line of the observed figure.'",
    "COMMENT ON COLUMN published.haushalt_schedule_check.other_schedule IS 'Counterpart schedule key or `financial_statement` for cross-document / statement comparisons.'",
    "COMMENT ON COLUMN published.haushalt_schedule_check.other_document_sha256 IS 'SHA-256 of the counterpart document in cross-document or statement comparisons.'",
    "COMMENT ON COLUMN published.haushalt_schedule_check.other_page IS '1-based PDF page of the counterpart figure.'",
    "COMMENT ON COLUMN published.haushalt_schedule_check.observed_basis IS 'Basis of the observed figure (`actual`, `plan`, `unstated`, or supplement column); null where not applicable.'",
    "COMMENT ON COLUMN published.haushalt_schedule_check.expected_basis IS 'Basis of the expected/reference figure (`actual`, `plan`, `unstated`, or supplement column); null where not applicable.'",
    "COMMENT ON COLUMN published.haushalt_schedule_check.note IS 'German plain-language note explaining a discrepancy, failed sum, or opening-balance break.'",
    "COMMENT ON COLUMN published.haushalt_schedule_check.note_en IS 'English plain-language note explaining a discrepancy, failed sum, or opening-balance break.'",
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "DROP TABLE IF EXISTS published.haushalt_schedule_check",
    "DROP TABLE IF EXISTS published.haushalt_schedule_amount",
    "DROP TABLE IF EXISTS published.haushalt_schedule_row",
    "DROP TABLE IF EXISTS published.haushalt_schedule",
    "DROP TABLE IF EXISTS haushalt.schedule_sum_check",
    "DROP TABLE IF EXISTS haushalt.schedule_amount",
    "DROP TABLE IF EXISTS haushalt.schedule_row",
    "DROP TABLE IF EXISTS haushalt.schedule_table",
    "ALTER TABLE published.haushalt_document DROP COLUMN IF EXISTS schedules_unreadable",
    # A view cannot lose a column in place: drop it, build it anew and grant it again.
    "DROP VIEW IF EXISTS haushalt.current_load",
    "ALTER TABLE haushalt.load DROP COLUMN IF EXISTS schedules_unreadable",
    """
    CREATE VIEW haushalt.current_load AS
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
    "COMMENT ON VIEW haushalt.current_load IS 'The latest load per (document_id, plan_year) from haushalt.load, so two plan years of one two-year budget document stand side by side.'",
    "GRANT SELECT ON haushalt.current_load TO malenter_loader, malenter_release",
    "RESET ROLE",
)


def upgrade() -> None:
    """Apply revision 0039."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Revert revision 0039."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
