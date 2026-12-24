"""Add published.haushalt_caveat_check and correction group columns on published.haushalt_correction.

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-24
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0025"
down_revision: str | Sequence[str] | None = "0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "ALTER TABLE published.haushalt_correction ADD COLUMN group_id text",
    "ALTER TABLE published.haushalt_correction ADD COLUMN group_title text",
    "ALTER TABLE published.haushalt_correction ADD COLUMN group_title_en text",
    "ALTER TABLE published.haushalt_correction ADD COLUMN group_reason text",
    "ALTER TABLE published.haushalt_correction ADD COLUMN group_reason_en text",
    (
        "COMMENT ON COLUMN published.haushalt_correction.group_id IS "
        "'Explicit correction-group identifier from `corrections.toml` grouping "
        "corrections that share one cause; null when ungrouped.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_correction.group_title IS "
        "'Short German title of the correction group when `group_id` is set; "
        "null when ungrouped.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_correction.group_title_en IS "
        "'Short English title of the correction group when `group_id` is set; "
        "null when absent or ungrouped.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_correction.group_reason IS "
        "'Plain-language German reason explaining the shared cause of the "
        "correction group; null when ungrouped.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_correction.group_reason_en IS "
        "'Plain-language English reason explaining the shared cause of the "
        "correction group; null when absent or ungrouped.'"
    ),
    """
    CREATE TABLE published.haushalt_caveat_check (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        sha256 char(64) NOT NULL,
        doc_kind text NOT NULL CONSTRAINT ck_pub_caveat_check_doc_kind CHECK (
            doc_kind IN ('budget_plan', 'supplementary_budget', 'annual_accounts')
        ),
        plan_year integer NOT NULL,
        status text NOT NULL CONSTRAINT ck_pub_caveat_check_status CHECK (
            status IN ('none', 'checked')
        ),
        total_corrections_count integer NOT NULL CONSTRAINT ck_pub_caveat_check_total_corr CHECK (
            total_corrections_count >= 0
        ),
        group_count integer NOT NULL CONSTRAINT ck_pub_caveat_check_group_count CHECK (
            group_count >= 0
        ),
        root_result_affected_count integer NOT NULL CONSTRAINT ck_pub_caveat_check_root_res_aff CHECK (
            root_result_affected_count >= 0
        ),
        root_result_short_changed_count integer NOT NULL CONSTRAINT ck_pub_caveat_check_root_res_short CHECK (
            root_result_short_changed_count >= 0
        ),
        root_financial_affected_count integer NOT NULL CONSTRAINT ck_pub_caveat_check_root_fin_aff CHECK (
            root_financial_affected_count >= 0
        ),
        root_financial_short_changed_count integer NOT NULL CONSTRAINT ck_pub_caveat_check_root_fin_short CHECK (
            root_financial_short_changed_count >= 0
        ),
        unused_row_corrections_count integer NOT NULL CONSTRAINT ck_pub_caveat_check_unused_rows CHECK (
            unused_row_corrections_count >= 0
        ),
        held_back_result_count integer NOT NULL CONSTRAINT ck_pub_caveat_check_hb_res CHECK (
            held_back_result_count >= 0
        ),
        held_back_financial_count integer NOT NULL CONSTRAINT ck_pub_caveat_check_hb_fin CHECK (
            held_back_financial_count >= 0
        ),
        confirmed_complete_columns jsonb NOT NULL DEFAULT '[]'::jsonb,
        PRIMARY KEY (release_id, ars, sha256)
    )
    """,
    (
        "COMMENT ON TABLE published.haushalt_caveat_check IS "
        "'Release-time caveat verification checks per released base document "
        "(budget plan or annual accounts): correction group counts, "
        "whole-budget total and short-form impact counts, unused-row "
        "correction counts, held-back table counts, and confirmed-complete "
        "columns.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_caveat_check.release_id IS "
        "'The release the row belongs to.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_caveat_check.ars IS "
        "'The municipality''s regional key.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_caveat_check.sha256 IS "
        "'SHA-256 of the released base document (budget plan or annual "
        "accounts) checked during release.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_caveat_check.doc_kind IS "
        "'Document kind checked: `budget_plan`, `supplementary_budget`, or `annual_accounts`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_caveat_check.plan_year IS "
        "'The plan year (for `budget_plan`) or closing fiscal year (for "
        "`annual_accounts`).'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_caveat_check.status IS "
        "'Overall caveat check status: `none` when no corrections or held-back "
        "tables apply, else `checked`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_caveat_check.total_corrections_count IS "
        "'Total number of applied `amend` and `refile` corrections on this document.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_caveat_check.group_count IS "
        "'Number of distinct correction groups formed for this document "
        "(explicit, auto-grouped, or singleton).'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_caveat_check.root_result_affected_count IS "
        "'Number of whole-budget result measures across the document''s "
        "columns whose printed and shown totals differ.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_caveat_check.root_result_short_changed_count IS "
        "'Number of whole-budget result measures across the document''s "
        "columns whose short-form rounded value changes.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_caveat_check.root_financial_affected_count IS "
        "'Number of whole-budget financial measures across the document''s "
        "columns whose printed and shown totals differ.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_caveat_check.root_financial_short_changed_count IS "
        "'Number of whole-budget financial measures across the document''s "
        "columns whose short-form rounded value changes.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_caveat_check.unused_row_corrections_count IS "
        "'Number of corrections targeting a model-form row that no summary or "
        "kind figure uses (answered with document and unit only).'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_caveat_check.held_back_result_count IS "
        "'Number of held-back result tables in this document.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_caveat_check.held_back_financial_count IS "
        "'Number of held-back financial tables in this document.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_caveat_check.confirmed_complete_columns IS "
        "'Columns (`fiscal_year`, `role`) where the whole-budget result total "
        "is confirmed complete by another plan or annual accounts despite "
        "held-back tables.'"
    ),
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "DROP TABLE IF EXISTS published.haushalt_caveat_check",
    "ALTER TABLE published.haushalt_correction DROP COLUMN IF EXISTS group_reason_en",
    "ALTER TABLE published.haushalt_correction DROP COLUMN IF EXISTS group_reason",
    "ALTER TABLE published.haushalt_correction DROP COLUMN IF EXISTS group_title_en",
    "ALTER TABLE published.haushalt_correction DROP COLUMN IF EXISTS group_title",
    "ALTER TABLE published.haushalt_correction DROP COLUMN IF EXISTS group_id",
    "RESET ROLE",
)


def upgrade() -> None:
    """Create published.haushalt_caveat_check and correction group columns under malenter_owner."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Drop published.haushalt_caveat_check and correction group columns."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
