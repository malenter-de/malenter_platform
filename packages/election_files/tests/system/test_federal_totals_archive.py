"""Archive proof test for ``election_files.total_federal_zip``.

Holds whole-country totals across all eleven archived federal and European
elections (2002–2025) against the independently summed expected figures in
``national_totals_expected.json`` across ``all``, ``ballot_box`` and ``postal``,
and verifies ``invalid == voters - valid`` on every basis.
Skipped when ``ELECTION_FILES_FEDERAL_ARCHIVE`` is unset.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest

from election_files import (
    area_totals_from_json,
    area_totals_to_json,
    total_federal_zip,
)

pytestmark = pytest.mark.system

EXPECTED_PATH = Path(__file__).resolve().parent / "national_totals_expected.json"

_ARCHIVE_REL: dict[str, tuple[str, str]] = {
    "federal-2002": ("bundestag-2002/btw02_wbz.zip", "second_vote"),
    "federal-2005": ("bundestag-2005/btw05_wbz.zip", "second_vote"),
    "federal-2009": ("bundestag-2009/btw09_wbz.zip", "second_vote"),
    "federal-2013": ("bundestag-2013/btw13_wbz.zip", "second_vote"),
    "federal-2017": ("bundestag-2017/btw17_wbz.zip", "second_vote"),
    "federal-2021": ("bundestag-2021/btw21_wbz.zip", "second_vote"),
    "federal-2025": ("bundestag-2025/btw25_wbz.zip", "second_vote"),
    "european-2009": ("europa-2009/ew09_wbz.zip", "single"),
    "european-2014": ("europa-2014/ew14_wbz.zip", "single"),
    "european-2019": ("europa-2019/ew19_wbz.zip", "single"),
    "european-2024": ("europa-2024/ew24_wbz.zip", "single"),
}

_META_KEYS = frozenset({"rows", "entitled", "voters", "valid_votes"})


def _sum_kinds(by_art: dict[str, dict[str, int]], kinds: tuple[str, ...]) -> dict[str, int]:
    merged: dict[str, int] = {}
    for kind_key in kinds:
        block = by_art.get(kind_key)
        if not block:
            continue
        for k, v in block.items():
            merged[k] = merged.get(k, 0) + v
    return merged


@pytest.mark.timeout(180)
def test_total_federal_zip_matches_expected_national_totals_all_eleven_elections(
    federal_archive: Path,
) -> None:
    expected_all: dict[str, Any] = json.loads(EXPECTED_PATH.read_text(encoding="utf-8"))
    assert set(expected_all) == set(_ARCHIVE_REL)

    for key, (rel_path, lead_contest) in _ARCHIVE_REL.items():
        zip_path = federal_archive / rel_path
        assert zip_path.is_file(), f"Missing archive file: {zip_path}"

        t0 = time.monotonic()
        totals = total_federal_zip(zip_path)
        elapsed = time.monotonic() - t0
        assert elapsed < 30.0, f"{key}: total_federal_zip took {elapsed:.2f}s (>= 30s limit)"
        assert area_totals_from_json(area_totals_to_json(totals)) == totals

        contest_def = next(c for c in totals.contests if c.kind == lead_contest)
        contest_tot = next(c for c in totals.totals if c.contest_kind == lead_contest)
        by_basis = {b.basis: b for b in contest_tot.bases}
        pos_to_name = {o.position: (o.printed_short or o.printed_name) for o in contest_def.options}

        by_art = expected_all[key]["by_bezirksart"]
        expected_bases = {
            "all": by_art["all"],
            "ballot_box": _sum_kinds(by_art, ("kind0", "kind6", "kind8")),
            "postal": by_art.get("kind5", {}),
        }

        for basis_name, exp in expected_bases.items():
            got = by_basis[basis_name]
            assert got.districts == exp["rows"], f"{key} {basis_name} districts"
            assert got.entitled == exp["entitled"], f"{key} {basis_name} entitled"
            assert got.voters == exp["voters"], f"{key} {basis_name} voters"
            assert got.valid == exp["valid_votes"], f"{key} {basis_name} valid"
            assert got.invalid is not None, f"{key} {basis_name} invalid missing"
            assert got.invalid == exp["voters"] - exp["valid_votes"], f"{key} {basis_name} invalid"

            got_opts = {pos_to_name[v.option_position]: v.votes for v in got.votes}
            exp_opts = {k: v for k, v in exp.items() if k not in _META_KEYS}
            assert got_opts == exp_opts, f"{key} {basis_name} option votes mismatch"


_HISTORICAL_FEDERAL_EXPECTED: dict[str, tuple[str, int, int, int, int, bool]] = {
    # (rel_path, second_vote all entitled, voters, invalid, valid, has_mixed_first_vote_postal)
    "federal-1980": ("bundestag-1980/btw80_wbz.zip", 43231741, 38292176, 353115, 37938981, False),
    "federal-1983": ("bundestag-1983/btw83_wbz.zip", 44088935, 39279529, 338841, 38940687, False),
    "federal-1987": ("bundestag-1987/btw87_wbz.zip", 45327982, 38225294, 357975, 37867319, False),
    "federal-1990": ("bundestag-1990/btw90_wbz.zip", 60436560, 46995915, 540143, 46455772, True),
    "federal-1994": ("bundestag-1994/btw94_wbz.zip", 60452009, 47737999, 632825, 47105174, True),
    "federal-1998": ("bundestag-1998/btw98_wbz.zip", 60762751, 49947087, 638575, 49308512, True),
}


@pytest.mark.timeout(180)
def test_total_federal_zip_historical_elections_1980_to_1998(
    federal_archive: Path,
) -> None:
    """Whole-country totals for the six archived 1980-1998 Bundestag ZIPs."""
    for key, (
        rel_path,
        exp_ent,
        exp_vot,
        exp_inv,
        exp_val,
        mixed_first,
    ) in _HISTORICAL_FEDERAL_EXPECTED.items():
        zip_path = federal_archive / rel_path
        assert zip_path.is_file(), f"Missing archive file: {zip_path}"

        t0 = time.monotonic()
        totals = total_federal_zip(zip_path)
        assert time.monotonic() - t0 < 30.0, f"{key}: too slow"
        assert area_totals_from_json(area_totals_to_json(totals)) == totals

        sec = next(c for c in totals.totals if c.contest_kind == "second_vote")
        by_basis = {b.basis: b for b in sec.bases}
        all_b = by_basis["all"]
        assert (all_b.entitled, all_b.voters, all_b.invalid, all_b.valid) == (
            exp_ent,
            exp_vot,
            exp_inv,
            exp_val,
        ), key
        assert by_basis["ballot_box"].districts > 0, key
        assert by_basis["postal"].districts > 0, key

        note_codes = {n.code for n in totals.notes}
        if key == "federal-1980":
            assert "votes_sum_mismatch" in note_codes
        if mixed_first:
            assert "municipality_level_mixed_postal" in note_codes, key
            first = next(c for c in totals.totals if c.contest_kind == "first_vote")
            f_by_basis = {b.basis: b for b in first.bases}
            assert f_by_basis["all"].districts > 0, key
            assert f_by_basis["ballot_box"].districts == 0, key
            assert f_by_basis["postal"].districts == 0, key
