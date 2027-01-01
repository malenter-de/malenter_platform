"""Stdlib-only catalogue + instance ``sources.toml`` resolver for ``recount.py``.

Imports nothing from ``wahlen`` or ``malenter`` so ``recount.py`` remains a
fully independent check of frozen election answers against archived originals.
"""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any

_ROLE_ORDER = {"primary": 0, "second_source": 1, "reference": 2}
_DEFAULT_CATALOGUE = Path(__file__).resolve().parents[2] / "src" / "wahlen" / "data" / "catalogue"


def _as_date(raw: Any) -> date:
    return raw if isinstance(raw, date) else date.fromisoformat(str(raw))


def _state_on_date(area: Mapping[str, Any], on_date: date) -> str:
    former = area.get("former_keys", ())
    if not former:
        return str(area["ars"])[:2]
    latest_end = max(_as_date(fk["valid_to"]) for fk in former)
    if on_date > latest_end:
        return str(area["ars"])[:2]
    for fk in former:
        v_from = _as_date(fk["valid_from"]) if "valid_from" in fk else None
        v_to = _as_date(fk["valid_to"])
        if (v_from is None or v_from <= on_date) and on_date <= v_to:
            return str(fk["ars"])[:2]
    return str(area["ars"])[:2]


def _load_section(section_dir: Path) -> list[dict[str, Any]]:
    if not section_dir.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for path in sorted(section_dir.glob("elections*.toml")):
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        out.extend(data.get("election", []))
    return out


def load_declared_elections(
    instance: Path,
    area: Mapping[str, Any],
    *,
    catalogue_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Return merged active elections for ``instance`` in canonical order."""
    cat_root = _DEFAULT_CATALOGUE if catalogue_dir is None else catalogue_dir
    by_slug: dict[str, dict[str, Any]] = {}
    for entry in _load_section(cat_root / "country"):
        e = dict(entry)
        e["source"] = [dict(s) for s in entry.get("source", [])]
        by_slug[e["slug"]] = e

    candidate_states = {str(area["ars"])[:2]}
    for fk in area.get("former_keys", ()):
        candidate_states.add(str(fk["ars"])[:2])
    for st in sorted(candidate_states):
        for entry in _load_section(cat_root / "states" / st):
            if _state_on_date(area, _as_date(entry["date"])) != st:
                continue
            slug = entry["slug"]
            srcs = [dict(s) for s in entry.get("source", [])]
            if slug in by_slug:
                by_slug[slug]["source"].extend(srcs)
            else:
                e = dict(entry)
                e["source"] = srcs
                by_slug[slug] = e

    sources_path = instance / "elections" / "sources.toml"
    inst_raw = tomllib.loads(sources_path.read_text("utf-8")) if sources_path.is_file() else {}
    excl_slugs = {w["slug"] for w in inst_raw.get("without", []) if "slug" in w}
    excl_ids = {w["id"] for w in inst_raw.get("without", []) if "id" in w}
    adds_by_slug = {a["slug"]: a for a in inst_raw.get("addition", [])}
    src_adds = {sa["id"]: sa for sa in inst_raw.get("source_addition", [])}

    merged: list[dict[str, Any]] = []
    for slug, e in by_slug.items():
        if slug in excl_slugs:
            continue
        add = adds_by_slug.get(slug)
        active_srcs: list[dict[str, Any]] = []
        for s in e["source"]:
            if s["id"] in excl_ids:
                continue
            sa = src_adds.get(s["id"])
            if sa is not None:
                for k in ("transcription", "note", "role", "area_name", "area_key", "encoding"):
                    if k in sa:
                        s[k] = sa[k]
            if s.get("format") == "report_transcription" and "transcription" not in s:
                continue
            active_srcs.append(s)
        if add is not None:
            for k in ("title", "note", "votes_per_voter", "votes_per_voter_source"):
                if k in add:
                    e[k] = add[k]
            active_srcs.extend(dict(s) for s in add.get("source", []))
        if not any(s.get("role") == "primary" for s in active_srcs):
            continue
        active_srcs.sort(key=lambda s: (_ROLE_ORDER.get(s.get("role", ""), 9), s["id"]))
        e["source"] = active_srcs
        merged.append(e)

    for own in inst_raw.get("election", []):
        e = dict(own)
        e["source"] = sorted(
            (dict(s) for s in own.get("source", [])),
            key=lambda s: (_ROLE_ORDER.get(s.get("role", ""), 9), s["id"]),
        )
        merged.append(e)

    merged.sort(key=lambda e: (_as_date(e["date"]), int(e.get("round", 1)), e["slug"]))
    return merged
