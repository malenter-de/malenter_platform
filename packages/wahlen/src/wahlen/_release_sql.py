"""SQL statements for reading ``wahlen.*`` and writing ``published.wahlen_*``."""

from __future__ import annotations

from typing import LiteralString, cast

from wahlen._release_spec import (
    CHECK_COLUMNS,
    COUNCIL_CHANGE_COLUMNS,
    COUNCIL_COLUMNS,
    COUNCIL_EARLIER_COLUMNS,
    COUNCIL_ELSEWHERE_COLUMNS,
    DATE_COLUMNS,
    DIRECT_VOTE_COLUMNS,
    DIRECT_VOTE_COUNT_COLUMNS,
    DIRECT_VOTE_OPTION_COLUMNS,
    DIRECT_VOTE_RESULT_COLUMNS,
    DIRECT_VOTE_RULE_COLUMNS,
    ELECTION_COLUMNS,
    ELECTION_NOTE_COLUMNS,
    GAP_COLUMNS,
    OPTION_COLUMNS,
    PLACE_COLUMNS,
    REFERENCE_COLUMNS,
    REFERENCE_TURNOUT_COLUMNS,
    SEAT_COLUMNS,
    SOURCE_COLUMNS,
    TURNOUT_COLUMNS,
    UNIT_COLUMNS,
    VOTE_COLUMNS,
)

EMPTY_SELECT_SQL: LiteralString = "SELECT 1 WHERE false"

SELECT_LOADED_ELECTIONS_SQL: LiteralString = """
    SELECT a.ars, e.slug, e.kind, e.election_date, e.round, e.title, e.title_en,
           e.coverage, l.result_status, prev.slug, l.source_key, e.note_de, e.note_en
    FROM wahlen.election e
    JOIN core.area a ON a.id = e.area_id
    JOIN wahlen.load l ON l.election_id = e.id AND l.role = 'primary' AND l.is_current
    LEFT JOIN wahlen.election prev ON prev.id = e.runs_after_id
    WHERE a.ars = %s AND e.slug = ANY(%s)
    ORDER BY e.election_date ASC, e.round ASC, e.slug ASC
"""
SELECT_LOADED_OPTIONS_SQL: LiteralString = """
    SELECT a.ars, e.slug, c.kind, c.position, c.leads, c.votes_per_voter, c.question,
           o.position, o.kind, o.printed_name, o.printed_short, o.source_column,
           pt.key, pt.name, pt.short_name, pt.kind, pred.key
    FROM wahlen.option o
    JOIN wahlen.contest c ON c.id = o.contest_id
    JOIN wahlen.load l ON l.id = c.load_id AND l.role = 'primary' AND l.is_current
    JOIN wahlen.election e ON e.id = l.election_id
    JOIN core.area a ON a.id = e.area_id
    LEFT JOIN wahlen.party pt ON pt.id = o.party_id
    LEFT JOIN wahlen.party pred ON pred.id = pt.successor_of_id
    WHERE a.ars = %s AND e.slug = ANY(%s)
    ORDER BY e.slug ASC, c.kind ASC, c.position ASC, o.position ASC
"""
SELECT_LOADED_PLACES_SQL: LiteralString = """
    SELECT m.ars, p.slug, pa.key, p.name, p.position
    FROM wahlen.place p
    JOIN core.area m ON m.id = p.municipality_id
    JOIN core.area pa ON pa.id = p.area_id
    WHERE m.ars = %s AND p.slug = ANY(%s)
    ORDER BY p.position ASC, p.slug ASC
"""
SELECT_LOADED_UNITS_SQL: LiteralString = """
    SELECT u.id, a.ars, e.slug, ua.key, u.position, u.is_printed_total, u.kind, u.postal_mode,
           u.number, u.printed_name, pl.slug, pu.comparable, pu.break_reason_de,
           pu.break_reason_en, pu.evidence, pu.evidence_en, u.source_ref
    FROM wahlen.unit u
    JOIN wahlen.load l ON l.id = u.load_id AND l.role = 'primary' AND l.is_current
    JOIN wahlen.election e ON e.id = l.election_id
    JOIN core.area a ON a.id = e.area_id
    JOIN core.area ua ON ua.id = u.area_id
    LEFT JOIN wahlen.place_unit pu ON pu.unit_id = u.id
    LEFT JOIN wahlen.place pl ON pl.id = pu.place_id
    WHERE a.ars = %s AND e.slug = ANY(%s)
    ORDER BY e.slug ASC, u.position ASC
"""
SELECT_LOADED_TURNOUT_SQL: LiteralString = """
    SELECT t.unit_id, a.ars, e.slug, c.kind, c.position,
           t.entitled, t.entitled_without_card, t.entitled_with_card, t.entitled_added,
           t.voters, t.voters_without_card, t.voters_with_card,
           t.voters_ballot_box_with_card, t.voters_postal, t.invalid, t.valid
    FROM wahlen.turnout t
    JOIN wahlen.unit u ON u.id = t.unit_id
    JOIN wahlen.contest c ON c.id = t.contest_id
    JOIN wahlen.load l ON l.id = u.load_id AND l.role = 'primary' AND l.is_current
    JOIN wahlen.election e ON e.id = l.election_id
    JOIN core.area a ON a.id = e.area_id
    WHERE a.ars = %s AND e.slug = ANY(%s)
    ORDER BY e.slug ASC, u.position ASC, c.kind ASC, c.position ASC
"""
SELECT_LOADED_VOTES_SQL: LiteralString = """
    SELECT v.unit_id, a.ars, e.slug, c.kind, c.position, o.position,
           v.votes, v.printed_share, n.message
    FROM wahlen.vote v
    JOIN wahlen.unit u ON u.id = v.unit_id
    JOIN wahlen.option o ON o.id = v.option_id
    JOIN wahlen.contest c ON c.id = o.contest_id
    JOIN wahlen.load l ON l.id = u.load_id AND l.role = 'primary' AND l.is_current
    JOIN wahlen.election e ON e.id = l.election_id
    JOIN core.area a ON a.id = e.area_id
    LEFT JOIN wahlen.note n ON n.id = v.negative_note_id
    WHERE a.ars = %s AND e.slug = ANY(%s)
    ORDER BY e.slug ASC, u.position ASC, c.kind ASC, c.position ASC, o.position ASC
"""
SELECT_LOADED_SEATS_SQL: LiteralString = """
    SELECT s.unit_id, a.ars, e.slug, c.kind, c.position, o.position,
           c.regular_seats, c.awarded_seats, s.seats, s.direct_seats, s.women, s.men
    FROM wahlen.seat s
    JOIN wahlen.option o ON o.id = s.option_id
    JOIN wahlen.contest c ON c.id = o.contest_id
    JOIN wahlen.load l ON l.id = s.load_id AND l.role = 'primary' AND l.is_current
    JOIN wahlen.election e ON e.id = l.election_id
    JOIN core.area a ON a.id = e.area_id
    WHERE a.ars = %s AND e.slug = ANY(%s)
    ORDER BY e.slug ASC, c.kind ASC, c.position ASC, o.position ASC
"""
SELECT_LOADED_SOURCES_SQL: LiteralString = """
    SELECT a.ars, e.slug, l.source_key, s.id, l.role, s.publisher, l.source_title, l.official_url,
           d.sha256, l.fetched_at, l.licence, l.channel, l.result_status, l.reader, l.version,
           s.title, s.address, s.licence, s.terms
    FROM wahlen.load l
    JOIN wahlen.election e ON e.id = l.election_id
    JOIN core.area a ON a.id = e.area_id
    JOIN core.document d ON d.id = l.document_id
    JOIN core.source s ON s.id = l.source_id
    WHERE a.ars = %s
      AND l.is_current
      AND e.slug = ANY(%s)
      AND l.source_key = ANY(%s)
      AND EXISTS (
          SELECT 1 FROM wahlen.load lp
          WHERE lp.election_id = e.id AND lp.role = 'primary' AND lp.is_current
      )
    ORDER BY e.slug ASC, CASE l.role WHEN 'primary' THEN 0 WHEN 'second_source' THEN 1 ELSE 2 END, l.source_key ASC
"""
SELECT_LOADED_CHECKS_SQL: LiteralString = """
    SELECT a.ars, e.slug, l.source_key, ch.name, ch.passed, ch.status,
           ch.accepted, ch.accepted_reason, ch.note
    FROM wahlen.check ch
    JOIN wahlen.load l ON l.id = ch.load_id
    JOIN wahlen.election e ON e.id = l.election_id
    JOIN core.area a ON a.id = e.area_id
    WHERE a.ars = %s
      AND l.is_current
      AND e.slug = ANY(%s)
      AND l.source_key = ANY(%s)
      AND EXISTS (
          SELECT 1 FROM wahlen.load lp
          WHERE lp.election_id = e.id AND lp.role = 'primary' AND lp.is_current
      )
    ORDER BY e.slug ASC, l.source_key ASC, ch.name ASC
"""


def _insert_sql(table: LiteralString, columns: tuple[str, ...]) -> LiteralString:
    cols = ", ".join(("release_id", *columns))
    placeholders = ", ".join(["%s"] * (len(columns) + 1))
    return cast("LiteralString", f"INSERT INTO published.{table} ({cols}) VALUES ({placeholders})")


def _select_pub_sql(table: LiteralString, columns: tuple[str, ...]) -> LiteralString:
    cols = ", ".join(columns)
    return cast("LiteralString", f"SELECT {cols} FROM published.{table} WHERE release_id = %s")


INSERT_ELECTION_SQL = _insert_sql("wahlen_election", ELECTION_COLUMNS)
INSERT_OPTION_SQL = _insert_sql("wahlen_option", OPTION_COLUMNS)
INSERT_PLACE_SQL = _insert_sql("wahlen_place", PLACE_COLUMNS)
INSERT_UNIT_SQL = _insert_sql("wahlen_unit", UNIT_COLUMNS)
INSERT_TURNOUT_SQL = _insert_sql("wahlen_turnout", TURNOUT_COLUMNS)
INSERT_VOTE_SQL = _insert_sql("wahlen_vote", VOTE_COLUMNS)
INSERT_SEAT_SQL = _insert_sql("wahlen_seat", SEAT_COLUMNS)
INSERT_GAP_SQL = _insert_sql("wahlen_gap", GAP_COLUMNS)
INSERT_DATE_SQL = _insert_sql("wahlen_date", DATE_COLUMNS)
INSERT_COUNCIL_SQL = _insert_sql("wahlen_council", COUNCIL_COLUMNS)
INSERT_SOURCE_SQL = _insert_sql("wahlen_source", SOURCE_COLUMNS)
INSERT_CHECK_SQL = _insert_sql("wahlen_check", CHECK_COLUMNS)
INSERT_REFERENCE_TURNOUT_SQL = _insert_sql("wahlen_reference_turnout", REFERENCE_TURNOUT_COLUMNS)
INSERT_REFERENCE_SQL = _insert_sql("wahlen_reference", REFERENCE_COLUMNS)
INSERT_DIRECT_VOTE_SQL = _insert_sql("wahlen_direct_vote", DIRECT_VOTE_COLUMNS)
INSERT_DIRECT_VOTE_OPTION_SQL = _insert_sql("wahlen_direct_vote_option", DIRECT_VOTE_OPTION_COLUMNS)
INSERT_DIRECT_VOTE_RESULT_SQL = _insert_sql("wahlen_direct_vote_result", DIRECT_VOTE_RESULT_COLUMNS)
INSERT_DIRECT_VOTE_COUNT_SQL = _insert_sql("wahlen_direct_vote_count", DIRECT_VOTE_COUNT_COLUMNS)
INSERT_DIRECT_VOTE_RULE_SQL = _insert_sql("wahlen_direct_vote_rule", DIRECT_VOTE_RULE_COLUMNS)
INSERT_COUNCIL_EARLIER_SQL = _insert_sql("wahlen_council_earlier", COUNCIL_EARLIER_COLUMNS)
INSERT_COUNCIL_CHANGE_SQL = _insert_sql("wahlen_council_change", COUNCIL_CHANGE_COLUMNS)
INSERT_COUNCIL_ELSEWHERE_SQL = _insert_sql("wahlen_council_elsewhere", COUNCIL_ELSEWHERE_COLUMNS)
INSERT_ELECTION_NOTE_SQL = _insert_sql("wahlen_election_note", ELECTION_NOTE_COLUMNS)

SELECT_PUB_ELECTION_SQL = _select_pub_sql("wahlen_election", ELECTION_COLUMNS)
SELECT_PUB_OPTION_SQL = _select_pub_sql("wahlen_option", OPTION_COLUMNS)
SELECT_PUB_PLACE_SQL = _select_pub_sql("wahlen_place", PLACE_COLUMNS)
SELECT_PUB_UNIT_SQL = _select_pub_sql("wahlen_unit", UNIT_COLUMNS)
SELECT_PUB_TURNOUT_SQL = _select_pub_sql("wahlen_turnout", TURNOUT_COLUMNS)
SELECT_PUB_VOTE_SQL = _select_pub_sql("wahlen_vote", VOTE_COLUMNS)
SELECT_PUB_SEAT_SQL = _select_pub_sql("wahlen_seat", SEAT_COLUMNS)
SELECT_PUB_GAP_SQL = _select_pub_sql("wahlen_gap", GAP_COLUMNS)
SELECT_PUB_DATE_SQL = _select_pub_sql("wahlen_date", DATE_COLUMNS)
SELECT_PUB_COUNCIL_SQL = _select_pub_sql("wahlen_council", COUNCIL_COLUMNS)
SELECT_PUB_SOURCE_SQL = _select_pub_sql("wahlen_source", SOURCE_COLUMNS)
SELECT_PUB_CHECK_SQL = _select_pub_sql("wahlen_check", CHECK_COLUMNS)
SELECT_PUB_REFERENCE_TURNOUT_SQL = _select_pub_sql(
    "wahlen_reference_turnout", REFERENCE_TURNOUT_COLUMNS
)
SELECT_PUB_REFERENCE_SQL = _select_pub_sql("wahlen_reference", REFERENCE_COLUMNS)
SELECT_PUB_DIRECT_VOTE_SQL = _select_pub_sql("wahlen_direct_vote", DIRECT_VOTE_COLUMNS)
SELECT_PUB_DIRECT_VOTE_OPTION_SQL = _select_pub_sql(
    "wahlen_direct_vote_option", DIRECT_VOTE_OPTION_COLUMNS
)
SELECT_PUB_DIRECT_VOTE_RESULT_SQL = _select_pub_sql(
    "wahlen_direct_vote_result", DIRECT_VOTE_RESULT_COLUMNS
)
SELECT_PUB_DIRECT_VOTE_COUNT_SQL = _select_pub_sql(
    "wahlen_direct_vote_count", DIRECT_VOTE_COUNT_COLUMNS
)
SELECT_PUB_DIRECT_VOTE_RULE_SQL = _select_pub_sql(
    "wahlen_direct_vote_rule", DIRECT_VOTE_RULE_COLUMNS
)
SELECT_PUB_COUNCIL_EARLIER_SQL = _select_pub_sql("wahlen_council_earlier", COUNCIL_EARLIER_COLUMNS)
SELECT_PUB_COUNCIL_CHANGE_SQL = _select_pub_sql("wahlen_council_change", COUNCIL_CHANGE_COLUMNS)
SELECT_PUB_COUNCIL_ELSEWHERE_SQL = _select_pub_sql(
    "wahlen_council_elsewhere", COUNCIL_ELSEWHERE_COLUMNS
)
SELECT_PUB_ELECTION_NOTE_SQL = _select_pub_sql("wahlen_election_note", ELECTION_NOTE_COLUMNS)
