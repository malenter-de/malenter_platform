"""Shared fixtures for ``malenter`` unit and system tests."""

from __future__ import annotations

import os
import secrets
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import psycopg
import pytest
from psycopg import sql
from sqlalchemy.engine import make_url

from malenter.config import DATABASE_URL_ENV
from malenter.db import psycopg_url

SPEC_TABLES_DIR = Path(__file__).resolve().parents[3] / "spec" / "tables"
TEST_DATABASE_URL_ENV = "MALENTER_TEST_DATABASE_URL"

_READ = frozenset({"SELECT"})
_READ_INSERT = frozenset({"SELECT", "INSERT"})
_READ_INSERT_UPDATE = frozenset({"SELECT", "INSERT", "UPDATE"})
_READ_WRITE = frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"})
_NONE: frozenset[str] = frozenset()
_SEQ_USE = frozenset({"USAGE", "SELECT"})
_SCHEMA_USE = frozenset({"USAGE"})


@dataclass(frozen=True)
class RolePrivilegeContract:
    """Explicit table-by-table, sequence-by-sequence, schema and default privilege contract."""

    roles: tuple[str, ...]
    relations: dict[str, dict[str, frozenset[str]]]
    sequences: dict[str, dict[str, frozenset[str]]]
    schemas: dict[str, dict[str, frozenset[str]]]
    default_tables: dict[tuple[str, str], dict[str, frozenset[str]]]
    default_sequences: dict[tuple[str, str], dict[str, frozenset[str]]]


ROLE_PRIVILEGE_CONTRACT = RolePrivilegeContract(
    roles=("malenter_loader", "malenter_release", "malenter_api"),
    relations={
        "beteiligungen.holding_fact": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "beteiligungen.sum_check": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "bevoelkerung.population": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "core.area": {
            "malenter_loader": _READ_INSERT,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "core.area_level": {
            "malenter_loader": _READ,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "core.area_relation": {
            "malenter_loader": _READ_INSERT,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "core.dataset": {
            "malenter_loader": _READ,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "core.dataset_document_source": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "core.document": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "core.organisation": {
            "malenter_loader": _READ_INSERT_UPDATE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "core.organisation_relation": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "core.release": {
            "malenter_loader": _READ,
            "malenter_release": _READ_WRITE,
            "malenter_api": _NONE,
        },
        "core.source": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "finanzstatistik.indicator": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "haushalt.amount": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "haushalt.current_load": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "haushalt.line": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "haushalt.load": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "haushalt.plan_table": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "haushalt.schedule_amount": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "haushalt.schedule_row": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "haushalt.schedule_sum_check": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "haushalt.schedule_table": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "haushalt.tax_overview_amount": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "haushalt.tax_overview_table": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "haushalt.unit": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "published.beteiligungen_check": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.beteiligungen_fact": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.bevoelkerung_population": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.finanzstatistik_break": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.finanzstatistik_history_check": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.finanzstatistik_indicator": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.haushalt_amount": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.haushalt_dropped_item": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.haushalt_supplement_overall": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.haushalt_document": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.haushalt_unit": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.release": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.source": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.haushalt_held_back": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.haushalt_accounts_check": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.haushalt_correction": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.haushalt_tax_overview": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.haushalt_tax_overview_correction": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.haushalt_income_check": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.haushalt_topic_release": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.haushalt_topic": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.haushalt_question_slot": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.haushalt_flow_check": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.haushalt_investment_check": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.haushalt_result_check": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.haushalt_supplement_check": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.haushalt_caveat_check": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.haushalt_lens_unit_check": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.haushalt_cash_check": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.haushalt_accounts_column_check": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.haushalt_schedule": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.haushalt_schedule_amount": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.haushalt_schedule_check": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.haushalt_schedule_row": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.organisation": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.organisation_relation": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.termine_date": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.termine_feed": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.termine_feed_tombstone": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.termine_redirect": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.termine_source": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.termine_tag": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.termine_text": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.wahlen_check": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.wahlen_council": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.wahlen_council_change": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.wahlen_council_earlier": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.wahlen_council_elsewhere": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.wahlen_date": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.wahlen_direct_vote": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.wahlen_direct_vote_count": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.wahlen_direct_vote_option": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.wahlen_direct_vote_result": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.wahlen_direct_vote_rule": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.wahlen_election": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.wahlen_election_note": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.wahlen_gap": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.wahlen_option": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.wahlen_place": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.wahlen_reference": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.wahlen_reference_turnout": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.wahlen_seat": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.wahlen_source": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.wahlen_turnout": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.wahlen_unit": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "published.wahlen_vote": {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        "termine.event": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "termine.event_record": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "termine.occurrence": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "termine.organiser": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "termine.place": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "termine.run": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "termine.source_record": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "wahlen.check": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "wahlen.contest": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "wahlen.election": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "wahlen.load": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "wahlen.note": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "wahlen.option": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "wahlen.party": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "wahlen.place": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "wahlen.place_unit": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "wahlen.reference_load": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "wahlen.reference_note": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "wahlen.reference_turnout": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "wahlen.reference_vote": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "wahlen.seat": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "wahlen.turnout": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "wahlen.unit": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        "wahlen.vote": {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
    },
    sequences={
        "beteiligungen.holding_fact_id_seq": {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        "beteiligungen.sum_check_id_seq": {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        "bevoelkerung.population_id_seq": {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        "core.area_id_seq": {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        "core.document_id_seq": {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        "core.organisation_id_seq": {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        "core.organisation_relation_id_seq": {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        "core.release_id_seq": {
            "malenter_loader": _NONE,
            "malenter_release": _SEQ_USE,
            "malenter_api": _NONE,
        },
        "finanzstatistik.indicator_id_seq": {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        "haushalt.load_id_seq": {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        "haushalt.unit_id_seq": {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        "haushalt.plan_table_id_seq": {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        "haushalt.line_id_seq": {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        "haushalt.tax_overview_table_id_seq": {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        "haushalt.schedule_table_id_seq": {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        "haushalt.schedule_row_id_seq": {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        "haushalt.schedule_amount_id_seq": {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        "haushalt.schedule_sum_check_id_seq": {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        "termine.event_id_seq": {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        "termine.occurrence_id_seq": {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        "termine.organiser_id_seq": {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        "termine.place_id_seq": {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        "termine.run_id_seq": {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        "termine.source_record_id_seq": {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        "wahlen.check_id_seq": {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        "wahlen.contest_id_seq": {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        "wahlen.election_id_seq": {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        "wahlen.load_id_seq": {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        "wahlen.note_id_seq": {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        "wahlen.option_id_seq": {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        "wahlen.party_id_seq": {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        "wahlen.place_id_seq": {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        "wahlen.reference_load_id_seq": {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        "wahlen.unit_id_seq": {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
    },
    schemas={
        "beteiligungen": {
            "malenter_loader": _SCHEMA_USE,
            "malenter_release": _SCHEMA_USE,
            "malenter_api": _NONE,
        },
        "bevoelkerung": {
            "malenter_loader": _SCHEMA_USE,
            "malenter_release": _SCHEMA_USE,
            "malenter_api": _NONE,
        },
        "core": {
            "malenter_loader": _SCHEMA_USE,
            "malenter_release": _SCHEMA_USE,
            "malenter_api": _NONE,
        },
        "finanzstatistik": {
            "malenter_loader": _SCHEMA_USE,
            "malenter_release": _SCHEMA_USE,
            "malenter_api": _NONE,
        },
        "haushalt": {
            "malenter_loader": _SCHEMA_USE,
            "malenter_release": _SCHEMA_USE,
            "malenter_api": _NONE,
        },
        "intake": {
            "malenter_loader": _SCHEMA_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        "published": {
            "malenter_loader": _NONE,
            "malenter_release": _SCHEMA_USE,
            "malenter_api": _SCHEMA_USE,
        },
        "public": {
            "malenter_loader": _SCHEMA_USE,
            "malenter_release": _SCHEMA_USE,
            "malenter_api": _NONE,
        },
        "termine": {
            "malenter_loader": _SCHEMA_USE,
            "malenter_release": _SCHEMA_USE,
            "malenter_api": _NONE,
        },
        "wahlen": {
            "malenter_loader": _SCHEMA_USE,
            "malenter_release": _SCHEMA_USE,
            "malenter_api": _NONE,
        },
    },
    default_tables={
        ("malenter_owner", "beteiligungen"): {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        ("malenter_owner", "bevoelkerung"): {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        ("malenter_owner", "core"): {
            "malenter_loader": _READ,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        ("malenter_owner", "finanzstatistik"): {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        ("malenter_owner", "haushalt"): {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        ("malenter_owner", "intake"): {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        ("malenter_owner", "published"): {
            "malenter_loader": _NONE,
            "malenter_release": _READ_WRITE,
            "malenter_api": _READ,
        },
        ("malenter_owner", "termine"): {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
        ("malenter_owner", "wahlen"): {
            "malenter_loader": _READ_WRITE,
            "malenter_release": _READ,
            "malenter_api": _NONE,
        },
    },
    default_sequences={
        ("malenter_owner", "beteiligungen"): {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        ("malenter_owner", "bevoelkerung"): {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        ("malenter_owner", "finanzstatistik"): {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        ("malenter_owner", "haushalt"): {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        ("malenter_owner", "intake"): {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        ("malenter_owner", "published"): {
            "malenter_loader": _NONE,
            "malenter_release": _SEQ_USE,
            "malenter_api": _NONE,
        },
        ("malenter_owner", "termine"): {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
        ("malenter_owner", "wahlen"): {
            "malenter_loader": _SEQ_USE,
            "malenter_release": _NONE,
            "malenter_api": _NONE,
        },
    },
)


@pytest.fixture
def role_privilege_contract() -> RolePrivilegeContract:
    """Return the pinned table-by-table privilege contract for the three platform roles."""
    return ROLE_PRIVILEGE_CONTRACT


@pytest.fixture
def spec_tables_dir() -> Path:
    """Return the path to ``spec/tables`` at the repository root."""
    assert SPEC_TABLES_DIR.is_dir(), f"Expected spec directory at {SPEC_TABLES_DIR}"
    return SPEC_TABLES_DIR


def _throwaway_database() -> Iterator[str]:
    """Create a throwaway PostgreSQL database for one test and drop it afterwards."""
    admin_url = os.environ.get(TEST_DATABASE_URL_ENV, "").strip()
    if not admin_url:
        if os.environ.get("GITHUB_JOB") == "full":
            # scripts/ci-setup.sh starts a server there; a skip would hide that it did not.
            pytest.fail(
                f"{TEST_DATABASE_URL_ENV} is not set in the job that runs the database tests"
            )
        pytest.skip(f"{TEST_DATABASE_URL_ENV} is not set")

    parsed = make_url(psycopg_url(admin_url))
    db_name = f"malenter_test_{secrets.token_hex(8)}"
    admin_conninfo = parsed.render_as_string(hide_password=False)
    test_conninfo = parsed.set(database=db_name).render_as_string(hide_password=False)

    with psycopg.connect(admin_conninfo, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(db_name)))

    try:
        yield test_conninfo
    finally:
        with psycopg.connect(admin_conninfo, autocommit=True) as conn:
            conn.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(db_name))
            )


@pytest.fixture
def database_url() -> Iterator[str]:
    """Create a throwaway PostgreSQL database for one test and drop it afterwards.

    Reads ``MALENTER_TEST_DATABASE_URL`` (superuser connection URL). Skips the
    test when the variable is unset or blank.
    """
    yield from _throwaway_database()


@pytest.fixture
def second_database_url() -> Iterator[str]:
    """Create a second throwaway PostgreSQL database on the same test cluster."""
    yield from _throwaway_database()


@pytest.fixture
def cli_database_env(database_url: str) -> dict[str, str]:
    """Return a subprocess environment with ``MALENTER_DATABASE_URL`` set."""
    env = dict(os.environ)
    env[DATABASE_URL_ENV] = database_url
    return env


def install_worker_without_bwrap(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run the real ``malenter._sandbox_worker`` subprocess without ``bwrap`` namespaces.

    Preserves parent preflight, worker ``RLIMIT_*`` enforcement, in-worker
    intake checks, JSON error-envelope re-raising (``IntakeError`` and domain
    ``error_types``), and strict typed JSON codec validation in environments
    where nested user namespaces are unavailable.
    """
    from malenter import sandbox

    monkeypatch.setattr(sandbox, "_find_bwrap", lambda: "bwrap")
    monkeypatch.setattr(
        sandbox,
        "build_bwrap_command",
        lambda path, inner_command, **_kw: (list(inner_command), str(path.resolve())),
    )


@pytest.fixture
def sandbox_worker_if_no_bwrap(monkeypatch: pytest.MonkeyPatch) -> None:
    """Use real ``bwrap`` when namespaces work; otherwise run the real worker directly."""
    from malenter.sandbox import bwrap_available

    if not bwrap_available()[0]:
        install_worker_without_bwrap(monkeypatch)


@pytest.fixture
def sandbox_worker_without_bwrap(monkeypatch: pytest.MonkeyPatch) -> None:
    """Always run the real worker subprocess without ``bwrap`` (for fast unit tests)."""
    install_worker_without_bwrap(monkeypatch)
