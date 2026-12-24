"""Add published.haushalt_topic_release and published.haushalt_topic tables.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-24
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0020"
down_revision: str | Sequence[str] | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    """
    CREATE TABLE published.haushalt_topic_release (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        topic_count integer NOT NULL CONSTRAINT ck_pub_topic_release_count CHECK (
            topic_count >= 0
        ),
        PRIMARY KEY (release_id, ars)
    )
    """,
    (
        "COMMENT ON TABLE published.haushalt_topic_release IS "
        "'Per-release record that curated topics from the instance''s topics.toml "
        "were validated against the released plans and stored in published.haushalt_topic "
        "(including topic_count = 0 when an instance defines no topics), so freeze can "
        "distinguish an empty topic catalogue from an older release predating topics.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_topic_release.release_id IS "
        "'The release the row belongs to.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_topic_release.ars IS "
        "'The municipality''s regional key.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_topic_release.topic_count IS "
        "'Number of validated curated topics stored in published.haushalt_topic for this release and area.'"
    ),
    """
    CREATE TABLE published.haushalt_topic (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        topic_id text NOT NULL CONSTRAINT ck_pub_topic_id CHECK (
            topic_id ~ '^[a-z0-9]+(-[a-z0-9]+)*$'
        ),
        position integer NOT NULL CONSTRAINT ck_pub_topic_position CHECK (
            position >= 0
        ),
        name_de text NOT NULL CONSTRAINT ck_pub_topic_name_de CHECK (
            length(btrim(name_de)) > 0
        ),
        name_en text NOT NULL CONSTRAINT ck_pub_topic_name_en CHECK (
            length(btrim(name_en)) > 0
        ),
        description_de text NOT NULL DEFAULT '',
        description_en text NOT NULL DEFAULT '',
        measure text NOT NULL CONSTRAINT ck_pub_topic_measure CHECK (
            measure IN ('expenses', 'income', 'interest')
        ),
        featured boolean NOT NULL DEFAULT true,
        link_development boolean NOT NULL DEFAULT false,
        synonyms_de text[] NOT NULL DEFAULT '{}',
        synonyms_en text[] NOT NULL DEFAULT '{}',
        codes text[] NOT NULL DEFAULT '{}',
        unit_names text[] NOT NULL DEFAULT '{}',
        items text[] NOT NULL DEFAULT '{}',
        items_group_rest boolean NOT NULL DEFAULT false,
        PRIMARY KEY (release_id, ars, topic_id)
    )
    """,
    (
        "COMMENT ON TABLE published.haushalt_topic IS "
        "'Validated curated everyday topics copied from the instance''s topics.toml "
        "during release, so the read API and freeze compute topic answers solely from "
        "the published schema without reading instance files.'"
    ),
    ("COMMENT ON COLUMN published.haushalt_topic.release_id IS 'The release the row belongs to.'"),
    ("COMMENT ON COLUMN published.haushalt_topic.ars IS 'The municipality''s regional key.'"),
    (
        "COMMENT ON COLUMN published.haushalt_topic.topic_id IS "
        "'Stable lowercase kebab-case identifier of the curated topic.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_topic.position IS "
        "'Zero-based display order of the topic as declared in topics.toml.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_topic.name_de IS "
        "'German display name of the curated topic.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_topic.name_en IS "
        "'English display name of the curated topic.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_topic.description_de IS "
        "'Optional German one-line description shown on topic pages and search results.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_topic.description_en IS "
        "'Optional English one-line description shown on topic pages and search results.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_topic.measure IS "
        "'Primary financial measure aggregated by the topic: expenses, income, or interest.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_topic.featured IS "
        "'Whether the topic is eligible for the start-page quick links row.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_topic.link_development IS "
        "'Whether the topic page cross-links to the long-term financial development view.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_topic.synonyms_de IS "
        "'German search synonyms for the curated topic.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_topic.synonyms_en IS "
        "'English search synonyms for the curated topic.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_topic.codes IS "
        "'Product-framework code patterns selecting nodes in the task lens.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_topic.unit_names IS "
        "'Case-insensitive word/phrase patterns matching leaf unit names in the task lens.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_topic.items IS "
        "'Account number prefixes or label patterns selecting printed account lines within matched units.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_topic.items_group_rest IS "
        "'When true alongside items, unmatched account lines of the same measure are grouped into an other bucket.'"
    ),
    """
    CREATE TABLE published.haushalt_question_slot (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        slot text NOT NULL CONSTRAINT ck_pub_question_slot CHECK (
            slot IN ('childcare', 'schools', 'administration', 'council', 'fire', 'roads', 'sport', 'culture')
        ),
        topic_id text,
        codes text[] NOT NULL DEFAULT '{}',
        CONSTRAINT ck_pub_question_slot_target CHECK (
            (topic_id IS NOT NULL AND cardinality(codes) = 0)
            OR (topic_id IS NULL AND cardinality(codes) > 0)
        ),
        PRIMARY KEY (release_id, ars, slot)
    )
    """,
    (
        "COMMENT ON TABLE published.haushalt_question_slot IS "
        "'Validated [questions] slot targets copied from the instance''s instance.toml "
        "during release, so the read API and freeze aggregate code-targeted question "
        "slots using the same topic rules without client-side tree summing.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_question_slot.release_id IS 'The release the row belongs to.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_question_slot.ars IS 'The municipality''s regional key.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_question_slot.slot IS "
        "'Question slot name from [questions] in instance.toml.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_question_slot.topic_id IS "
        "'Referenced curated topic id when the slot points at a topic, else NULL.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_question_slot.codes IS "
        "'Product-framework code patterns when the slot aggregates codes directly without a topic page.'"
    ),
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "DROP TABLE IF EXISTS published.haushalt_question_slot",
    "DROP TABLE IF EXISTS published.haushalt_topic",
    "DROP TABLE IF EXISTS published.haushalt_topic_release",
    "RESET ROLE",
)


def upgrade() -> None:
    """Create published.haushalt_topic_release and published.haushalt_topic under malenter_owner."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Drop published.haushalt_topic and published.haushalt_topic_release."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
