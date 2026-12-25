"""Add published.finanzstatistik_history_check and published.haushalt_lens_unit_check.

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-25
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0026"
down_revision: str | Sequence[str] | None = "0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    """
    CREATE TABLE published.finanzstatistik_history_check (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        status text NOT NULL CONSTRAINT ck_pub_finanz_hist_check_status CHECK (
            status IN ('ok', 'empty')
        ),
        indicator_count integer NOT NULL CONSTRAINT ck_pub_finanz_hist_check_ind_cnt CHECK (
            indicator_count >= 0
        ),
        primary_debt_per_resident_code text,
        primary_debt_total_code text,
        tax_rate_series_count integer NOT NULL CONSTRAINT ck_pub_finanz_hist_check_rate_cnt CHECK (
            tax_rate_series_count >= 0
        ),
        tax_rate_overlap_years jsonb NOT NULL DEFAULT '[]'::jsonb,
        tax_rate_transition_year integer,
        break_count integer NOT NULL CONSTRAINT ck_pub_finanz_hist_check_break_cnt CHECK (
            break_count >= 0
        ),
        non_public_only_years jsonb NOT NULL DEFAULT '[]'::jsonb,
        PRIMARY KEY (release_id, ars)
    )
    """,
    (
        "COMMENT ON TABLE published.finanzstatistik_history_check IS "
        "'Release-time history and cross-source verification summary per "
        "released area of `finanzstatistik`: selected primary debt series, "
        "verified statistics-to-bylaw tax-rate overlap years and transition "
        "year, documented break count, and non-public-only debt years. Stored "
        "at release so read-API answers carry the release''s verified result "
        "directly.'"
    ),
    (
        "COMMENT ON COLUMN published.finanzstatistik_history_check.release_id IS "
        "'The release the row belongs to.'"
    ),
    (
        "COMMENT ON COLUMN published.finanzstatistik_history_check.ars IS "
        "'The regional key of the area.'"
    ),
    (
        "COMMENT ON COLUMN published.finanzstatistik_history_check.status IS "
        "'Overall history check status: `ok` when all indicator declarations "
        "and cross-source overlap checks passed, or `empty` when no indicators "
        "were released.'"
    ),
    (
        "COMMENT ON COLUMN published.finanzstatistik_history_check.indicator_count IS "
        "'Number of released `(indicator, source_key)` series for this area.'"
    ),
    (
        "COMMENT ON COLUMN published.finanzstatistik_history_check.primary_debt_per_resident_code IS "
        "'Indicator code selected from indicator declarations as the primary "
        "per-resident core-budget debt series; null when none is released.'"
    ),
    (
        "COMMENT ON COLUMN published.finanzstatistik_history_check.primary_debt_total_code IS "
        "'Indicator code selected from indicator declarations as the primary "
        "total-EUR core-budget debt series; null when none is released.'"
    ),
    (
        "COMMENT ON COLUMN published.finanzstatistik_history_check.tax_rate_series_count IS "
        "'Number of combined tax-rate series constructed from statistics and "
        "municipal bylaws.'"
    ),
    (
        "COMMENT ON COLUMN published.finanzstatistik_history_check.tax_rate_overlap_years IS "
        "'Sorted JSON array of fiscal years where statistics and municipal "
        "bylaws overlap and agreed identically.'"
    ),
    (
        "COMMENT ON COLUMN published.finanzstatistik_history_check.tax_rate_transition_year IS "
        "'First fiscal year where municipal bylaws continue beyond external "
        "tax-rate statistics; null when no transition occurs.'"
    ),
    (
        "COMMENT ON COLUMN published.finanzstatistik_history_check.break_count IS "
        "'Number of documented series breaks falling inside the released spans "
        "for this area.'"
    ),
    (
        "COMMENT ON COLUMN published.finanzstatistik_history_check.non_public_only_years IS "
        "'Sorted JSON array of fiscal years where only non-public-sector debt "
        "was published and total core-budget debt was absent.'"
    ),
    """
    CREATE TABLE published.haushalt_lens_unit_check (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        plan_year integer NOT NULL,
        view text NOT NULL DEFAULT 'in_force' CONSTRAINT ck_pub_lens_unit_check_view CHECK (
            view IN ('in_force', 'original')
        ),
        status text NOT NULL CONSTRAINT ck_pub_lens_unit_check_status CHECK (
            status IN ('ok')
        ),
        shared_unit_count integer NOT NULL CONSTRAINT ck_pub_lens_unit_check_shared CHECK (
            shared_unit_count >= 0
        ),
        financial_unit_count integer NOT NULL CONSTRAINT ck_pub_lens_unit_check_fin CHECK (
            financial_unit_count >= 0
        ),
        PRIMARY KEY (release_id, ars, plan_year, view)
    )
    """,
    (
        "COMMENT ON TABLE published.haushalt_lens_unit_check IS "
        "'Release-time cross-lens unit agreement check per released budget "
        "plan year and view (`in_force` for every plan, plus `original` for "
        "every supplemented plan): verifies that every unit node appearing in "
        "both the `task` and `department` lenses carries identical result and "
        "financial figures and kinds. Release refuses any disagreement before "
        "commit.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_lens_unit_check.release_id IS "
        "'The release the row belongs to.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_lens_unit_check.ars IS "
        "'The municipality''s regional key.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_lens_unit_check.plan_year IS "
        "'Budget plan year checked across both lenses.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_lens_unit_check.view IS "
        "'Plan view checked across both lenses: `in_force` for the released "
        "plan (including supplements) or `original` for the plan as first "
        "decided before supplements.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_lens_unit_check.status IS "
        "'Result of comparing every unit node shared by `task` and "
        "`department`: always `ok` in a committed release.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_lens_unit_check.shared_unit_count IS "
        "'Number of unit nodes present in both `task` and `department` lenses "
        "verified identical in result and financial figures and kinds.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_lens_unit_check.financial_unit_count IS "
        "'Number of those shared unit nodes carrying non-empty financial "
        "figures in both lenses.'"
    ),
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "DROP TABLE IF EXISTS published.haushalt_lens_unit_check",
    "DROP TABLE IF EXISTS published.finanzstatistik_history_check",
    "RESET ROLE",
)


def upgrade() -> None:
    """Create published.finanzstatistik_history_check and published.haushalt_lens_unit_check."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Drop published.haushalt_lens_unit_check and published.finanzstatistik_history_check."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
