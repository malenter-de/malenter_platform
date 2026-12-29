"""Loader and parser for published official reference-area overall totals.

Loads ``data/official_national_totals.toml`` and any per-area
``data/official_totals_<area_key>.toml`` files shipped as package data.
Knows no municipality, state, year, or party in code.
"""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any, cast

from election_files import ContestKind, ElectionKind
from election_files.reading import CONTEST_KINDS, ELECTION_KINDS
from malenter.instance import field_error, optional_non_empty_str, require_non_empty_str

_DATA_DIR = Path(__file__).resolve().parent / "data"
_OFFICIAL_TOTALS_PATH = _DATA_DIR / "official_national_totals.toml"


@dataclass(frozen=True)
class OfficialExpectedTotal:
    """Published official final overall result for cross-checking a reference total."""

    area_key: str
    election_kind: ElectionKind
    year: int
    contest_kind: ContestKind
    official_url: str | None
    entitled: int
    voters: int
    invalid: int
    valid: int
    votes_by_party: Mapping[str, int]
    report: str | None = None
    page: int | None = None
    sha256: str | None = None
    independent_votes: int | None = None

    def source_label(self) -> str:
        """Return a concise citation naming the official URL or printed report."""
        if self.official_url:
            return self.official_url
        parts: list[str] = []
        if self.report:
            parts.append(self.report)
        if self.page is not None:
            parts.append(f"p. {self.page}")
        if self.sha256:
            parts.append(f"sha256={self.sha256[:12]}")
        return ", ".join(parts) if parts else "official report"


def parse_official_totals_entries(
    raw: Mapping[str, Any],
    path: Path,
    *,
    expected_area_key: str | None = None,
) -> dict[tuple[str, ElectionKind, int, ContestKind], OfficialExpectedTotal]:
    """Parse an ``official_*totals*.toml`` mapping keyed by ``(area_key, kind, year, contest)``."""
    items = raw.get("official_total", [])
    if not isinstance(items, list):
        raise field_error(path, "official_total", "must be a list of tables")
    result: dict[tuple[str, ElectionKind, int, ContestKind], OfficialExpectedTotal] = {}
    for idx, item in enumerate(items):
        p = f"official_total[{idx}]"
        if not isinstance(item, Mapping):
            raise field_error(path, p, "must be a table")
        area_key = require_non_empty_str(item, "area_key", path, f"{p}.area_key")
        if expected_area_key is not None and area_key != expected_area_key:
            raise field_error(
                path,
                f"{p}.area_key",
                f"must match filename area key {expected_area_key!r}, got {area_key!r}",
            )
        kind_raw = require_non_empty_str(item, "election_kind", path, f"{p}.election_kind")
        if kind_raw not in ELECTION_KINDS:
            raise field_error(path, f"{p}.election_kind", f"unknown election kind {kind_raw!r}")
        year_raw = item.get("year")
        if isinstance(year_raw, bool) or not isinstance(year_raw, int):
            raise field_error(path, f"{p}.year", "must be an integer")
        ckind_raw = require_non_empty_str(item, "contest_kind", path, f"{p}.contest_kind")
        if ckind_raw not in CONTEST_KINDS:
            raise field_error(path, f"{p}.contest_kind", f"unknown contest kind {ckind_raw!r}")
        official_url = optional_non_empty_str(item, "official_url", path, f"{p}.official_url")
        report = optional_non_empty_str(item, "report", path, f"{p}.report")
        page_raw = item.get("page")
        page: int | None = None
        if page_raw is not None:
            if isinstance(page_raw, bool) or not isinstance(page_raw, int) or page_raw <= 0:
                raise field_error(path, f"{p}.page", "must be a positive integer")
            page = page_raw
        sha256 = optional_non_empty_str(item, "sha256", path, f"{p}.sha256")
        if sha256 is not None and (
            len(sha256) != 64 or any(ch not in "0123456789abcdef" for ch in sha256)
        ):
            raise field_error(path, f"{p}.sha256", "must be 64 lowercase hex characters")
        if official_url is None and (report is None or page is None or sha256 is None):
            raise field_error(
                path,
                p,
                "must declare either 'official_url' or all of 'report', 'page', and 'sha256'",
            )
        indep_raw = item.get("independent_votes")
        indep: int | None = None
        if indep_raw is not None:
            if isinstance(indep_raw, bool) or not isinstance(indep_raw, int) or indep_raw < 0:
                raise field_error(path, f"{p}.independent_votes", "must be a non-negative integer")
            indep = indep_raw
        counts: dict[str, int] = {}
        for fname in ("entitled", "voters", "invalid", "valid"):
            val = item.get(fname)
            if isinstance(val, bool) or not isinstance(val, int) or val < 0:
                raise field_error(path, f"{p}.{fname}", "must be a non-negative integer")
            counts[fname] = val
        votes_raw = item.get("votes")
        if not isinstance(votes_raw, Mapping):
            raise field_error(path, f"{p}.votes", "must be a table")
        votes_by_party: dict[str, int] = {}
        for pkey, v in votes_raw.items():
            if not isinstance(pkey, str) or not pkey.strip():
                raise field_error(path, f"{p}.votes", "party keys must be non-empty strings")
            if isinstance(v, bool) or not isinstance(v, int) or v < 0:
                raise field_error(path, f"{p}.votes.{pkey}", "must be a non-negative integer")
            votes_by_party[pkey] = v
        kind = cast("ElectionKind", kind_raw)
        ckind = cast("ContestKind", ckind_raw)
        entry_key = (area_key, kind, year_raw, ckind)
        if entry_key in result:
            raise field_error(path, p, f"duplicate official_total entry for {entry_key}")
        result[entry_key] = OfficialExpectedTotal(
            area_key=area_key,
            election_kind=kind,
            year=year_raw,
            contest_kind=ckind,
            official_url=official_url,
            entitled=counts["entitled"],
            voters=counts["voters"],
            invalid=counts["invalid"],
            valid=counts["valid"],
            votes_by_party=votes_by_party,
            report=report,
            page=page,
            sha256=sha256,
            independent_votes=indep,
        )
    return result


def parse_official_totals(
    raw: Mapping[str, Any], path: Path
) -> dict[tuple[str, ElectionKind, int], OfficialExpectedTotal]:
    """Parse an ``official_national_totals.toml`` mapping (one contest per election)."""
    entries = parse_official_totals_entries(raw, path)
    return {(ak, ek, yr): val for (ak, ek, yr, _ck), val in entries.items()}


@cache
def load_official_national_totals() -> Mapping[
    tuple[str, ElectionKind, int], OfficialExpectedTotal
]:
    """Load published official national overall results shipped as package data."""
    if not _OFFICIAL_TOTALS_PATH.is_file():
        return {}
    raw = tomllib.loads(_OFFICIAL_TOTALS_PATH.read_text(encoding="utf-8"))
    return parse_official_totals(raw, _OFFICIAL_TOTALS_PATH)


@cache
def load_official_totals() -> Mapping[
    tuple[str, ElectionKind, int, ContestKind], OfficialExpectedTotal
]:
    """Load all published official overall results (national plus per-area TOML files)."""
    merged: dict[tuple[str, ElectionKind, int, ContestKind], OfficialExpectedTotal] = {}
    if _OFFICIAL_TOTALS_PATH.is_file():
        raw = tomllib.loads(_OFFICIAL_TOTALS_PATH.read_text(encoding="utf-8"))
        merged.update(parse_official_totals_entries(raw, _OFFICIAL_TOTALS_PATH))
    for area_file in sorted(_DATA_DIR.glob("official_totals_*.toml")):
        area_key = area_file.stem.removeprefix("official_totals_")
        raw = tomllib.loads(area_file.read_text(encoding="utf-8"))
        parsed = parse_official_totals_entries(raw, area_file, expected_area_key=area_key)
        for k, v in parsed.items():
            if k in merged:
                raise field_error(area_file, "official_total", f"duplicate entry for {k}")
            merged[k] = v
    return merged


__all__ = [
    "OfficialExpectedTotal",
    "load_official_national_totals",
    "load_official_totals",
    "parse_official_totals",
    "parse_official_totals_entries",
]
