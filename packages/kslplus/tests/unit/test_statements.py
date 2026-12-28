"""Reading one invented answer: columns, accounts, memo rows and refusals."""

from __future__ import annotations

from pathlib import Path

import pytest

from _answer import RESULT_ACCOUNTS, answer, leaf, write
from kslplus.statements import KslplusError, read_statement
from malenter.reading import Reading

pytestmark = pytest.mark.unit


def _read(path: Path, content: dict[str, object], **declared: object) -> Reading:
    return read_statement(
        write(path / "answer.json", content),
        **({"kind": "budget_plan", "year": 2026} | declared),  # type: ignore[arg-type]
    )


def test_plan_becomes_one_overall_table_in_cents(tmp_path: Path) -> None:
    reading = _read(tmp_path, answer())
    (table,) = reading.tables
    assert (table.statement, table.year, table.overall, table.cents) == ("result", 2026, True, True)
    assert [(column.kind, column.year) for column in table.columns] == [
        ("result", 2024),
        ("plan", 2025),
        ("plan", 2026),
        ("plan", 2027),
        ("plan", 2028),
        ("plan", 2029),
    ]
    assert table.rows[1].groups == ["40"]
    # The label of a total ends in the rows it adds, not in accounts.
    assert table.rows[1].amounts[1] == 100_010


def test_accounts_stand_below_their_row_with_product_and_position(tmp_path: Path) -> None:
    (table,) = _read(tmp_path, answer()).tables
    items = table.rows[13].items
    assert [(item.product, item.account, item.amounts[3]) for item in items] == [
        ("21110", "5211000", 30_000),
        ("21110", "5241000", 7_000),
    ]
    positions = [entry.source_line for row in table.rows.values() for entry in (row, *row.items)]
    assert positions == sorted(set(positions))


def test_binary_noise_is_rounded_to_the_cent(tmp_path: Path) -> None:
    (table,) = _read(tmp_path, answer()).tables
    assert table.rows[11].amounts[1] == 30


def test_an_amount_between_two_cents_is_refused(tmp_path: Path) -> None:
    accounts = {**RESULT_ACCOUNTS, ("7", 21110, 4511000): (1.005, 0, 0, 0, 0, 0)}
    with pytest.raises(KslplusError, match="no amount in cents"):
        _read(tmp_path, answer(accounts=accounts))


def test_memo_rows_that_repeat_accounts_are_skipped(tmp_path: Path) -> None:
    reading = _read(tmp_path, answer())
    assert {26, 28}.isdisjoint(reading.tables[0].rows)
    assert ["26" in reason or "28" in reason for _line, reason in reading.skipped] == [True, True]


def test_an_account_below_two_rows_is_refused(tmp_path: Path) -> None:
    accounts = {
        **RESULT_ACCOUNTS,
        ("16", 21110, 5211000): (1, 1, 1, 1, 1, 1),
        ("16", 21110, 5411000): (1, 1, 1, 1, 1, 1),
    }
    with pytest.raises(KslplusError, match="below two rows"):
        _read(tmp_path, answer(accounts=accounts))


def test_supplement_holds_changes_of_the_plan_year_and_later(tmp_path: Path) -> None:
    (table,) = _read(tmp_path, answer(), kind="supplementary_budget", supplement=1).tables
    assert table.supplement == 1
    assert [(column.part, column.year) for column in table.columns] == [
        ("change", 2026),
        ("change", 2027),
        ("change", 2028),
        ("change", 2029),
    ]


@pytest.mark.parametrize(
    ("declared", "message"),
    [
        ({"year": 2025}, "covers"),
        ({"kind": "annual_accounts"}, "cannot read kind"),
        ({"kind": "supplementary_budget"}, "does not fit supplement number"),
        ({"supplement": 1}, "does not fit supplement number"),
    ],
)
def test_an_answer_that_is_not_what_was_declared_is_refused(
    tmp_path: Path, declared: dict[str, object], message: str
) -> None:
    with pytest.raises(KslplusError, match=message):
        _read(tmp_path, answer(), **declared)


def test_answers_without_rows_or_with_unknown_rows_are_refused(tmp_path: Path) -> None:
    with pytest.raises(KslplusError, match="no list of form rows"):
        _read(tmp_path, {"jahre": []})
    content = answer()
    content["zeilen"][0]["zeile"] = "one"
    with pytest.raises(KslplusError, match="unknown row code"):
        _read(tmp_path, content)


def test_an_amount_without_product_and_account_is_refused(tmp_path: Path) -> None:
    content = answer()
    content["zeilen"][2]["details"] = {"unterEbenen": [leaf(21110, 0, (5, 0, 0, 0, 0, 0), "lost")]}
    with pytest.raises(KslplusError, match="names no product and account"):
        _read(tmp_path, content)


def test_accounts_of_two_statements_are_refused(tmp_path: Path) -> None:
    accounts = {**RESULT_ACCOUNTS, ("7", 21110, 6511000): (1, 1, 1, 1, 1, 1)}
    with pytest.raises(KslplusError, match="no single statement"):
        _read(tmp_path, answer(accounts=accounts))
