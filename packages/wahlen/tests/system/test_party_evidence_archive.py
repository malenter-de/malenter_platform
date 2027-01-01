"""System test verifying ``*_kerg.csv`` citations in ``national_parties.toml`` against the archive."""

from __future__ import annotations

import re
import tomllib
import zipfile
from pathlib import Path

import pytest

from election_files.federal_kerg import read_federal_kerg_zip

pytestmark = pytest.mark.system

_DATA_PATH = (
    Path(__file__).resolve().parents[2] / "src" / "wahlen" / "data" / "national_parties.toml"
)
_MEMBER_RE = re.compile(r"(btw|ew)(\d{4})_kerg\.csv")
_RANGE_RE = re.compile(r"(btw|ew)(\d{4})_kerg\.csv[–-](btw|ew)(\d{4})_kerg\.csv")
_CLAUSE_RE = re.compile(
    r"'([^']+)'(?:\s*/\s*'([^']+)')?\s+in\s+(?:Bundeswahlleiterin\s+)?"
    r"(?:(?:btw|ew)_kerg\.zip:)?([^;)]*_kerg\.csv)"
)


def _expand_kerg_files(spec: str, available: dict[str, set[str]]) -> list[str]:
    files: list[str] = []
    covered: list[tuple[int, int]] = []
    for m in _RANGE_RE.finditer(spec):
        covered.append(m.span())
        prefix, y1, prefix2, y2 = m.group(1), int(m.group(2)), m.group(3), int(m.group(4))
        assert prefix == prefix2
        for member in sorted(available):
            mm = _MEMBER_RE.fullmatch(member)
            if mm and mm.group(1) == prefix and y1 <= int(mm.group(2)) <= y2:
                files.append(member)
    for m in _MEMBER_RE.finditer(spec):
        if any(s <= m.start() and m.end() <= e for s, e in covered):
            continue
        files.append(m.group(0))
    return list(dict.fromkeys(files))


def test_national_party_evidence_names_kerg_files_that_print_each_label(
    bundeswahlleiterin_laender_archive: Path,
) -> None:
    """Every ``*_kerg.csv`` file cited in ``national_parties.toml`` must print the claimed label."""
    available: dict[str, set[str]] = {}
    for zip_rel in ("2026-12-30/btw_kerg.zip", "2026-12-30/ew_kerg.zip"):
        zp = bundeswahlleiterin_laender_archive / zip_rel
        with zipfile.ZipFile(zp) as zf:
            members = [m for m in sorted(zf.namelist()) if _MEMBER_RE.fullmatch(m)]
        for member in members:
            mm = _MEMBER_RE.fullmatch(member)
            assert mm is not None
            year = int(mm.group(2))
            if (mm.group(1) == "btw" and 1972 <= year <= 1998) or (
                mm.group(1) == "ew" and 1984 <= year <= 2009
            ):
                reading = read_federal_kerg_zip(zp, member=member)
                available[member] = {
                    opt.printed_short or opt.printed_name
                    for c in reading.contests
                    for opt in c.options
                }

    raw = tomllib.loads(_DATA_PATH.read_text(encoding="utf-8"))
    failures: list[str] = []
    for entry in raw.get("parties", []):
        evidence = entry.get("evidence", "")
        if "_kerg.csv" not in evidence:
            continue
        key = entry["key"]
        aliases = set(entry.get("aliases", []))
        matched_any = False
        for m in _CLAUSE_RE.finditer(evidence):
            matched_any = True
            labels = [lbl for lbl in (m.group(1), m.group(2)) if lbl is not None]
            for member in _expand_kerg_files(m.group(3), available):
                if member not in available:
                    failures.append(f"{key}: cited member {member} not in tested archive range")
                    continue
                if not any(lbl in available[member] for lbl in labels):
                    failures.append(
                        f"{key}: evidence cites {labels!r} in {member}, "
                        f"but {member} does not print it"
                    )
        if not matched_any:
            for member in _expand_kerg_files(evidence, available):
                if member in available and not (aliases & available[member]):
                    failures.append(
                        f"{key}: evidence cites {member}, but none of {sorted(aliases)} is printed"
                    )

    assert not failures, "\n".join(failures)
