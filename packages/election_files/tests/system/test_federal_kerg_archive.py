"""Real-archive proof tests for ``election_files.total_federal_kerg_zip``.

Skipped when ``ELECTION_FILES_BUNDESWAHLLEITERIN_LAENDER_ARCHIVE`` is unset.
Reads all 14 Bundestag (1972–1998) and European (1984–2009) tables from
``btw_kerg.zip`` and ``ew_kerg.zip`` and checks election dates, turnout and
option sums.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from election_files import total_federal_kerg_zip

pytestmark = pytest.mark.system

_EXPECTED: tuple[tuple[str, str, str, date, int, int, dict[str, tuple[int, int]]], ...] = (
    (
        "2026-12-30/btw_kerg.zip",
        "btw1972_kerg.csv",
        "federal",
        date(1972, 11, 19),
        41446302,
        37761589,
        {"first_vote": (457810, 37303779), "second_vote": (301839, 37459750)},
    ),
    (
        "2026-12-30/btw_kerg.zip",
        "btw1976_kerg.csv",
        "federal",
        date(1976, 10, 3),
        42058015,
        38165753,
        {"first_vote": (470109, 37695644), "second_vote": (343253, 37822500)},
    ),
    (
        "2026-12-30/btw_kerg.zip",
        "btw1980_kerg.csv",
        "federal",
        date(1980, 10, 5),
        43231741,
        38292176,
        {"first_vote": (485645, 37806531), "second_vote": (353115, 37938981)},
    ),
    (
        "2026-12-30/btw_kerg.zip",
        "btw1983_kerg.csv",
        "federal",
        date(1983, 3, 6),
        44088935,
        39279529,
        {"first_vote": (434176, 38845353), "second_vote": (338841, 38940687)},
    ),
    (
        "2026-12-30/btw_kerg.zip",
        "btw1987_kerg.csv",
        "federal",
        date(1987, 1, 25),
        45327982,
        38225294,
        {"first_vote": (482481, 37742813), "second_vote": (357975, 37867319)},
    ),
    (
        "2026-12-30/btw_kerg.zip",
        "btw1990_kerg.csv",
        "federal",
        date(1990, 12, 2),
        60436560,
        46995915,
        {"first_vote": (720990, 46274925), "second_vote": (540143, 46455772)},
    ),
    (
        "2026-12-30/btw_kerg.zip",
        "btw1994_kerg.csv",
        "federal",
        date(1994, 10, 16),
        60452009,
        47737999,
        {"first_vote": (788643, 46949356), "second_vote": (632825, 47105174)},
    ),
    (
        "2026-12-30/btw_kerg.zip",
        "btw1998_kerg.csv",
        "federal",
        date(1998, 9, 27),
        60762751,
        49947087,
        {"first_vote": (780507, 49166580), "second_vote": (638575, 49308512)},
    ),
    (
        "2026-12-30/ew_kerg.zip",
        "ew1984_kerg.csv",
        "european",
        date(1984, 6, 17),
        44465989,
        25238754,
        {"single": (387383, 24851371)},
    ),
    (
        "2026-12-30/ew_kerg.zip",
        "ew1989_kerg.csv",
        "european",
        date(1989, 6, 18),
        45773179,
        28508598,
        {"single": (301908, 28206690)},
    ),
    (
        "2026-12-30/ew_kerg.zip",
        "ew1994_kerg.csv",
        "european",
        date(1994, 6, 12),
        60473927,
        36295529,
        {"single": (884115, 35411414)},
    ),
    (
        "2026-12-30/ew_kerg.zip",
        "ew1999_kerg.csv",
        "european",
        date(1999, 6, 13),
        60786904,
        27468932,
        {"single": (409659, 27059273)},
    ),
    (
        "2026-12-30/ew_kerg.zip",
        "ew2004_kerg.csv",
        "european",
        date(2004, 6, 13),
        61682394,
        26523104,
        {"single": (739426, 25783678)},
    ),
    (
        "2026-12-30/ew_kerg.zip",
        "ew2009_kerg.csv",
        "european",
        date(2009, 6, 7),
        62222873,
        26923614,
        {"single": (590170, 26333444)},
    ),
)


@pytest.mark.parametrize(
    ("zip_rel", "member", "kind", "el_date", "entitled", "voters", "contests_exp"),
    _EXPECTED,
    ids=[row[1] for row in _EXPECTED],
)
def test_total_federal_kerg_zip_reads_real_archive_row_999(
    bundeswahlleiterin_laender_archive: Path,
    zip_rel: str,
    member: str,
    kind: str,
    el_date: date,
    entitled: int,
    voters: int,
    contests_exp: dict[str, tuple[int, int]],
) -> None:
    """Every target Bundestag and European kerg CSV parses row 999 with exact counts."""
    zip_path = bundeswahlleiterin_laender_archive / zip_rel
    if not zip_path.is_file():
        pytest.skip(f"Archive not present: {zip_path}")

    totals = total_federal_kerg_zip(zip_path, member=member)
    assert totals.election.kind == kind
    assert totals.election.election_date == el_date
    assert totals.result_status == "final"
    assert {ct.contest_kind for ct in totals.totals} == set(contests_exp)
    for ct in totals.totals:
        all_b = ct.by_basis("all")
        exp_inv, exp_val = contests_exp[ct.contest_kind]
        assert (all_b.entitled, all_b.voters, all_b.invalid, all_b.valid) == (
            entitled,
            voters,
            exp_inv,
            exp_val,
        )
        assert sum(v.votes for v in all_b.votes if v.votes is not None) == exp_val
