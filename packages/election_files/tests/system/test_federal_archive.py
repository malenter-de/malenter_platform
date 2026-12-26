"""Archive proof tests against the real Bundeswahlleiterin ZIP catalogue.

Skipped when ``ELECTION_FILES_FEDERAL_ARCHIVE`` is unset. When set, every file
listed in ``manifest.yaml`` must exist (never silently skipped), every
municipality total in ``docs/research/elections-2026-12.md`` must match
exactly, and across every municipality in every file the option votes must add
up to ``valid`` except for the documented source anomalies.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

from election_files import read_federal_zip, reading_from_json, reading_to_json

pytestmark = pytest.mark.system

REPO_ROOT = Path(__file__).resolve().parents[4]
RESEARCH_NOTE = REPO_ROOT / "docs" / "research" / "elections-2026-12.md"
INSTANCE_TOML = REPO_ROOT / "instances" / "malente" / "instance.toml"

# Exact documented source-file vote-sum exceptions across all municipalities in Germany:
# BTW80_Zweitstimmen_Gemeinden.csv lines 4462 (+1) and 4463 (-1) on AGS 05382028.
EXPECTED_VOTE_SUM_EXCEPTIONS: dict[str, int] = {
    "btw80_wbz.zip": 2,
}

_ROW_RE = re.compile(
    r"\{BWL\}/[^/]+/(?P<zip>[a-z0-9_]+\.zip)`\s*\|\s*read\s+"
    r"(?P<entitled>[\d,]+)\s*/\s*(?P<voters>[\d,]+)\s*/\s*(?P<valid>[\d,]+)"
)
_MANIFEST_FILE_RE = re.compile(r"^\s*-\s*dir:\s*'(?P<dir>[^']+)'")
_MANIFEST_ZIP_RE = re.compile(r"^\s*-\s*file:\s*'(?P<file>[^']+\.zip)'")


def _load_instance_ars() -> str:
    data = tomllib.loads(INSTANCE_TOML.read_text(encoding="utf-8"))
    ars = data["area"]["ars"]
    assert isinstance(ars, str) and len(ars) == 12
    return ars


def _parse_expected_research_totals() -> dict[str, tuple[int, int, int]]:
    expected: dict[str, tuple[int, int, int]] = {}
    for line in RESEARCH_NOTE.read_text(encoding="utf-8").splitlines():
        match = _ROW_RE.search(line)
        if not match:
            continue
        expected[match.group("zip")] = (
            int(match.group("entitled").replace(",", "")),
            int(match.group("voters").replace(",", "")),
            int(match.group("valid").replace(",", "")),
        )
    assert len(expected) == 16
    return expected


def _list_manifest_zips(archive_root: Path) -> list[Path]:
    manifest = archive_root / "manifest.yaml"
    assert manifest.is_file(), f"Missing manifest.yaml in {archive_root}"
    paths: list[Path] = []
    current_dir: str | None = None
    for line in manifest.read_text(encoding="utf-8").splitlines():
        dir_match = _MANIFEST_FILE_RE.match(line)
        if dir_match:
            current_dir = dir_match.group("dir")
            continue
        zip_match = _MANIFEST_ZIP_RE.match(line)
        if zip_match and current_dir is not None:
            paths.append(archive_root / current_dir / zip_match.group("file"))
    assert len(paths) == 17
    return paths


@pytest.mark.timeout(60)
def test_archive_all_manifest_files_present_and_match_research_table(
    federal_archive: Path,
) -> None:
    ars = _load_instance_ars()
    expected_totals = _parse_expected_research_totals()
    zip_paths = _list_manifest_zips(federal_archive)

    missing = [p for p in zip_paths if not p.is_file()]
    assert not missing, f"Missing archive file(s): {missing}"

    for zp in zip_paths:
        reading = read_federal_zip(zp, key=ars)
        assert reading_from_json(reading_to_json(reading)) == reading

        source_units = reading.units if reading.units else reading.printed_totals
        assert source_units, f"No rows read for {ars} in {zp.name}"
        target_contest = (
            "second_vote" if any(c.kind == "second_vote" for c in reading.contests) else "single"
        )
        entitled = voters = valid = 0
        for unit in source_units:
            for uc in unit.contests:
                if uc.contest_kind == target_contest:
                    entitled += uc.turnout.entitled or 0
                    voters += uc.turnout.voters or 0
                    valid += uc.turnout.valid or 0

        if zp.name in expected_totals:
            assert (entitled, voters, valid) == expected_totals[zp.name], zp.name

        if reading.election.year in {1980, 1983, 1987}:
            assert any(n.code == "adjusted_figures" for n in reading.notes), zp.name
        if reading.election.year == 1987:
            assert any(n.code == "duplicate_unit_number" for n in reading.notes), zp.name
        if reading.election.year == 2021:
            assert sum(1 for u in reading.units if u.kind == "postal") == 2
        if reading.election.year == 2025:
            assert any(n.code == "duplicate_unit_number_across_kinds" for n in reading.notes), (
                zp.name
            )
        if reading.election.year in {1983, 1990, 1994, 1998}:
            assert reading.printed_totals, f"Expected municipality first-vote totals in {zp.name}"
            assert all(u.contests[0].contest_kind == "first_vote" for u in reading.printed_totals)


@pytest.mark.timeout(120)
def test_archive_all_municipalities_options_add_up_to_valid_votes(
    federal_archive: Path,
    archive_rel: str | None,
) -> None:
    assert archive_rel is not None
    zp = federal_archive / archive_rel
    assert zp.is_file(), f"Missing archive file: {zp}"

    reading = read_federal_zip(zp, key=None)
    exceptions = 0
    for unit in (*reading.units, *reading.printed_totals):
        for uc in unit.contests:
            if uc.turnout.valid is None:
                continue
            if sum(v.votes or 0 for v in uc.votes) != uc.turnout.valid:
                exceptions += 1
    want = EXPECTED_VOTE_SUM_EXCEPTIONS.get(zp.name, 0)
    assert exceptions == want, (
        f"{zp.name}: expected {want} vote-sum exception(s), found {exceptions}"
    )

    # M2 archive proof: no two constituencies of one file share a name.
    wk_names: dict[str, str] = {}
    for unit in (*reading.units, *reading.printed_totals):
        for area in unit.areas:
            if area.level == "federal_constituency" and area.name is not None:
                wk_names[area.key] = area.name
    if wk_names:
        assert len(set(wk_names.values())) == len(wk_names), (
            f"{zp.name}: repeated constituency names detected"
        )
