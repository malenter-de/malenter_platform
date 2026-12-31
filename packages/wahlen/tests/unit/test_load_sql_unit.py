"""Unit tests verifying ``wahlen`` loader/reader SQL against ``spec/tables/wahlen.*.yaml``."""

from __future__ import annotations

import ast
import re
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import yaml

from malenter.load import LoadError
from wahlen._db_read_load import _format_printed_share
from wahlen._load_checks import run_checked
from wahlen._load_db import _place_comparability, _seat_totals_by_contest, write_checks_to_db
from wahlen._load_meta import _order_parties_for_fk
from wahlen.checks import AcceptedCheck, CheckResult
from wahlen.model import BilingualText
from wahlen.parties import PartyIdentity, build_party_registry

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[4]
SPEC_TABLES_DIR = REPO_ROOT / "spec" / "tables"
WAHLEN_SRC_DIR = REPO_ROOT / "packages" / "wahlen" / "src" / "wahlen"

_INSERT_RE = re.compile(
    r"INSERT\s+INTO\s+(wahlen\.[a-z_]+)\s*\(([^)]+)\)",
    re.IGNORECASE | re.DOTALL,
)
_SELECT_FROM_RE = re.compile(
    r"FROM\s+(wahlen\.[a-z_]+)",
    re.IGNORECASE,
)


def _load_wahlen_specs() -> dict[str, dict[str, dict[str, Any]]]:
    specs: dict[str, dict[str, dict[str, Any]]] = {}
    for path in sorted(SPEC_TABLES_DIR.glob("wahlen.*.yaml")):
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        cols: dict[str, dict[str, Any]] = {}
        for col in raw["columns"]:
            cols[col["name"]] = col
        specs[raw["table"]] = cols
    return specs


_PRE_HEAD_DB_TEST_FUNCS = frozenset(
    {
        "test_migration_0033_wahlen_upgrade_downgrade_empty_and_filled",
        "test_migration_0034_wahlen_unit_holds_a_part_of_the_municipality",
    }
)


def _iter_sql_strings(path: Path) -> list[tuple[int, str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: list[tuple[int, str]] = []
    for top in tree.body:
        if isinstance(top, ast.FunctionDef) and top.name in _PRE_HEAD_DB_TEST_FUNCS:
            continue
        for node in ast.walk(top):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and "wahlen." in node.value
            ):
                found.append((node.lineno, node.value))
    return found


def test_every_wahlen_sql_insert_and_table_ref_matches_spec_tables() -> None:
    """Every INSERT/FROM targeting ``wahlen.*`` matches declared tables and NOT NULL columns."""
    specs = _load_wahlen_specs()
    assert len(specs) == 17

    target_files = [
        WAHLEN_SRC_DIR / "load.py",
        WAHLEN_SRC_DIR / "_load_meta.py",
        WAHLEN_SRC_DIR / "_load_db.py",
        WAHLEN_SRC_DIR / "_load_ref_db.py",
        WAHLEN_SRC_DIR / "_db_read_load.py",
        WAHLEN_SRC_DIR / "_db_read_ref.py",
        WAHLEN_SRC_DIR / "db_read.py",
        REPO_ROOT / "packages" / "malenter" / "tests" / "system" / "test_database.py",
    ]
    checked_inserts = 0
    errors: list[str] = []

    for path in target_files:
        for lineno, text in _iter_sql_strings(path):
            for match in _SELECT_FROM_RE.finditer(text):
                tname = match.group(1).lower()
                if tname not in specs:
                    errors.append(f"{path.name}:{lineno}: unknown table {tname}")

            for match in _INSERT_RE.finditer(text):
                tname = match.group(1).lower()
                if tname not in specs:
                    errors.append(f"{path.name}:{lineno}: INSERT unknown table {tname}")
                    continue
                checked_inserts += 1
                given = [c.strip().lower() for c in match.group(2).split(",")]
                col_specs = specs[tname]
                for col in given:
                    if col not in col_specs:
                        errors.append(f"{path.name}:{lineno}: INSERT unknown column {tname}.{col}")
                required = sorted(
                    cname
                    for cname, meta in col_specs.items()
                    if not meta.get("nullable", False)
                    and meta["type"] != "serial"
                    and "default " not in meta.get("description", "").lower()
                )
                missing = [c for c in required if c not in given]
                if missing:
                    errors.append(
                        f"{path.name}:{lineno}: INSERT into {tname} missing NOT NULL column(s): "
                        f"{', '.join(missing)}"
                    )

    assert checked_inserts >= 25
    assert not errors, "\n".join(errors)


def test_order_parties_for_fk_emits_predecessors_before_successors() -> None:
    """Party FK ordering writes predecessor keys before any successor referencing them."""
    p_old = PartyIdentity("pds", "PDS", "PDS", "party", ("PDS",))
    p_new = PartyIdentity(
        "die-linke", "DIE LINKE", "DIE LINKE", "party", ("DIE LINKE",), successor_of="pds"
    )
    reg = build_party_registry([p_new, p_old])
    ordered = _order_parties_for_fk(reg, ["die-linke"])
    assert [p.key for p in ordered] == ["pds", "die-linke"]
    assert p_old.evidence_text() == "Single printed name."


def test_loader_helpers_and_error_sentences(invented_municipality: Any) -> None:
    """Verify seat totals, place comparability, printed shares, check rows and error sentences."""
    bundle = invented_municipality

    # Seat totals extracted from municipal council fixture.
    totals = _seat_totals_by_contest(bundle.council)
    assert totals == {("single", 1): (19, 21)}

    # Place break detected between round 1 and round 2 for Süddorf.
    sueddorf = bundle.cfg.places.place_by_slug()["sueddorf"]
    comp, br_de, br_en = _place_comparability(
        sueddorf,
        1,
        bundle.mayor_round2,
        (1, "buergermeisterwahl-2024", date(2024, 9, 8)),
    )
    assert comp is False and br_de and br_en

    # Printed share formatting preserves exact decimal string and None.
    assert _format_printed_share(None) is None
    assert _format_printed_share(Decimal("34.50")) == "34.50"

    # Check failure produces one sentence naming file, unit and figures.
    bad_unit = replace(
        bundle.referendum_primary.units[2],
        contests=(
            replace(
                bundle.referendum_primary.units[2].contests[0],
                turnout=replace(bundle.referendum_primary.units[2].contests[0].turnout, valid=777),
            ),
        ),
    )
    bad_ref = replace(
        bundle.referendum_primary,
        units=(*bundle.referendum_primary.units[:2], bad_unit),
    )
    with pytest.raises(LoadError) as exc_info:
        run_checked(bad_ref, filename="ref24.xlsx", cfg=bundle.cfg)
    msg = str(exc_info.value)
    assert "ref24.xlsx" in msg and "003" in msg and "777" in msg

    # write_checks_to_db emits exact status, accepted and accepted_reason values.
    recorded: list[tuple[Any, ...]] = []

    class _FakeCur:
        def execute(self, _sql: str, params: tuple[Any, ...]) -> None:
            recorded.append(params)

    write_checks_to_db(
        _FakeCur(),  # type: ignore[arg-type]
        load_id=42,
        checks=(
            CheckResult("votes_equal_valid", True, None),
            CheckResult("second_source", None, "joint postal", status="not_compared"),
            CheckResult("ballots_equal_voters", False, "unit 003 (accepted: Official print)"),
        ),
        accepted_checks=(
            AcceptedCheck(
                "buergerentscheid-2024",
                "ballots_equal_voters",
                BilingualText("Official print", "Official print"),
            ),
        ),
        election_slug="buergerentscheid-2024",
    )
    assert recorded == [
        (42, "votes_equal_valid", True, "passed", False, None, None),
        (42, "second_source", None, "not_compared", False, None, "joint postal"),
        (
            42,
            "ballots_equal_voters",
            False,
            "failed",
            True,
            "Official print | Official print",
            "unit 003 (accepted: Official print)",
        ),
    ]
