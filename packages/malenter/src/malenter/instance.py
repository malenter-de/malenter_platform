"""Shared instance and source configuration readers and field validators.

Reads an instance's ``instance.toml`` (its ``[area]``, optional ``[project]``
and optional ``[datasets.<id>]`` sections) and locates source declaration files
under ``<instance>/sources/``. Every missing or malformed field raises
:class:`InstanceConfigError` naming both the file and the field. Knows no
municipality.
"""

from __future__ import annotations

import itertools
import json
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from malenter.intake import IntakeException
from malenter.register import DatasetConfig, parse_datasets

AREA_LEVELS = frozenset({"municipality"})
ARS_PATTERN = re.compile(r"^\d{12}$")
INSTANCE_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
LOCALITY_SLUG_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]*$")
ISO_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SHA256_HEX_PATTERN = re.compile(r"^[0-9a-f]{64}$")
URL_PREFIXES = ("https://", "http://")


class InstanceConfigError(ValueError):
    """Raised when an instance, source or state configuration file is missing or invalid."""


@dataclass(frozen=True)
class FormerAreaKey:
    """One validated ``[[area.former_keys]]`` entry in ``instance.toml``."""

    ars: str
    valid_to: date
    evidence: str
    evidence_en: str
    valid_from: date | None = None


@dataclass(frozen=True)
class AreaConfig:
    """Validated ``[area]`` section of an instance's ``instance.toml``."""

    ars: str
    name: str
    level: str
    former_keys: tuple[FormerAreaKey, ...] = ()


@dataclass(frozen=True)
class LocalityConfig:
    """One validated ``[[area.localities]]`` entry in ``instance.toml``."""

    slug: str
    name: str


@dataclass(frozen=True)
class InstanceConfig:
    """Validated configuration of one platform instance."""

    root: Path
    area: AreaConfig
    project_name: str | None = None
    datasets: tuple[DatasetConfig, ...] = ()
    intake_exceptions: tuple[IntakeException, ...] = ()
    localities: tuple[LocalityConfig, ...] = ()


@dataclass(frozen=True)
class SourceHeader:
    """Common validated metadata fields shared by every ``sources/<id>.toml`` file."""

    id: str
    title: str
    publisher: str
    address: str
    licence: str | None
    terms: str | None
    format: str | None = None


def ars_to_ags(ars: str) -> str:
    """Derive the 8-digit AGS (Amtlicher Gemeindeschlüssel) from a 12-digit ARS.

    In Germany's official 12-digit regional key (Amtlicher Regionalschlüssel,
    ARS), digits 1-2 identify the federal state, digit 3 the administrative
    region, digits 4-5 the district, digits 6-9 the municipal association
    (Gemeindeverband / Amt), and digits 10-12 the municipality. The 8-digit AGS
    drops the 4-digit association segment: ``ars[:5] + ars[9:]``.

    Args:
        ars: 12-digit ASCII regional key from ``core.area.ars``.

    Returns:
        The corresponding 8-digit AGS string.

    Raises:
        ValueError: If ``ars`` is not exactly 12 ASCII digits.
    """
    if not isinstance(ars, str) or not ars.isascii() or not ARS_PATTERN.fullmatch(ars):
        msg = f"ARS must be 12 digits, got {ars!r}"
        raise ValueError(msg)
    return ars[:5] + ars[9:]


def field_error(path: Path, field: str, reason: str) -> InstanceConfigError:
    """Construct an :class:`InstanceConfigError` naming both file path and field."""
    return InstanceConfigError(f"{path}: field {field!r} {reason}")


def reject_unknown_keys(
    mapping: Mapping[str, Any],
    allowed: frozenset[str],
    path: Path,
    prefix: str = "",
) -> None:
    """Raise :class:`InstanceConfigError` if ``mapping`` contains any key outside ``allowed``."""
    unknown = sorted(set(mapping) - allowed)
    if unknown:
        field_name = f"{prefix}.{unknown[0]}" if prefix else unknown[0]
        allowed_desc = ", ".join(sorted(allowed))
        raise field_error(path, field_name, f"is unknown (allowed: {allowed_desc})")


def require_non_empty_str(mapping: Mapping[str, Any], key: str, path: Path, field: str) -> str:
    """Read a required non-empty trimmed string from ``mapping``."""
    if key not in mapping:
        raise field_error(path, field, "is missing")
    value = mapping[key]
    if not isinstance(value, str) or not value.strip():
        raise field_error(path, field, "must be a non-empty string")
    return value.strip()


def optional_non_empty_str(
    mapping: Mapping[str, Any], key: str, path: Path, field: str
) -> str | None:
    """Read an optional non-empty trimmed string from ``mapping`` (``None`` when absent)."""
    if key not in mapping:
        return None
    value = mapping[key]
    if not isinstance(value, str) or not value.strip():
        raise field_error(path, field, "must be a non-empty string")
    return value.strip()


def validate_url(raw_url: Any, path: Path, field: str) -> str:
    """Validate that ``raw_url`` is a non-empty ``http://`` or ``https://`` URL string."""
    if not isinstance(raw_url, str) or not raw_url.strip():
        raise field_error(path, field, "must be a non-empty URL string")
    url = raw_url.strip()
    if not url.startswith(URL_PREFIXES):
        raise field_error(path, field, f"must start with http:// or https://, got {url!r}")
    return url


def is_valid_uri(value: str) -> bool:
    """Return whether ``value`` satisfies the contract's ``format: uri`` rule."""
    if not value or any(ch.isspace() for ch in value):
        return False
    parts = urlsplit(value)
    return bool(parts.scheme) and bool(parts.netloc or parts.path)


def read_toml(path: Path) -> dict[str, Any]:
    """Read and parse a TOML file, raising :class:`InstanceConfigError` on any error."""
    if not path.is_file():
        msg = f"Configuration file not found: {path}"
        raise InstanceConfigError(msg)
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        msg = f"{path}: failed to parse TOML: {exc}"
        raise InstanceConfigError(msg) from exc
    if not isinstance(data, dict):
        msg = f"{path}: expected a TOML table at top level"
        raise InstanceConfigError(msg)
    return data


def read_json(path: Path) -> dict[str, Any]:
    """Read and parse a source's state file, raising :class:`InstanceConfigError` on any error."""
    if not path.is_file():
        msg = f"State file not found: {path}"
        raise InstanceConfigError(msg)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        msg = f"{path}: failed to parse JSON: {exc}"
        raise InstanceConfigError(msg) from exc
    if not isinstance(data, dict):
        msg = f"{path}: expected a JSON object at top level"
        raise InstanceConfigError(msg)
    return data


def _parse_area_date(raw: Any, path: Path, field: str) -> date:
    if isinstance(raw, (bool, datetime)):
        raise field_error(path, field, f"must be a calendar date (YYYY-MM-DD), got {raw!r}")
    if isinstance(raw, date):
        return raw
    if isinstance(raw, str):
        text = raw.strip()
        if ISO_DATE_PATTERN.fullmatch(text):
            try:
                return date.fromisoformat(text)
            except ValueError as exc:
                raise field_error(
                    path, field, f"must be a valid calendar date, got {raw!r}"
                ) from exc
        raise field_error(path, field, f"must be an ISO date YYYY-MM-DD, got {raw!r}")
    raise field_error(path, field, f"must be a date (YYYY-MM-DD), got {type(raw).__name__}")


def parse_former_keys(
    area_raw: Mapping[str, Any],
    current_ars: str,
    path: Path,
) -> tuple[FormerAreaKey, ...]:
    """Validate optional ``[[area.former_keys]]`` entries of a parsed ``[area]`` table."""
    if "former_keys" not in area_raw:
        return ()
    entries_raw = area_raw["former_keys"]
    if not isinstance(entries_raw, list):
        raise field_error(path, "area.former_keys", "must be a list of tables")

    allowed = frozenset({"ars", "valid_from", "valid_to", "evidence", "evidence_en"})
    indexed: list[tuple[int, FormerAreaKey]] = []
    for idx, entry in enumerate(entries_raw):
        prefix = f"area.former_keys[{idx}]"
        if not isinstance(entry, Mapping):
            raise field_error(path, prefix, "must be a table")
        reject_unknown_keys(entry, allowed, path, prefix)
        ars = require_non_empty_str(entry, "ars", path, f"{prefix}.ars")
        if not ars.isascii() or not ARS_PATTERN.fullmatch(ars):
            raise field_error(path, f"{prefix}.ars", f"must be 12 digits, got {ars!r}")
        if ars == current_ars:
            raise field_error(
                path,
                f"{prefix}.ars",
                f"must not repeat the current area.ars ({current_ars!r})",
            )
        if "valid_to" not in entry:
            raise field_error(path, f"{prefix}.valid_to", "is missing")
        valid_to = _parse_area_date(entry["valid_to"], path, f"{prefix}.valid_to")
        valid_from = (
            _parse_area_date(entry["valid_from"], path, f"{prefix}.valid_from")
            if "valid_from" in entry
            else None
        )
        if valid_from is not None and valid_from > valid_to:
            raise field_error(
                path,
                f"{prefix}.valid_from",
                f"({valid_from.isoformat()}) must not be after valid_to ({valid_to.isoformat()})",
            )
        evidence = require_non_empty_str(entry, "evidence", path, f"{prefix}.evidence")
        evidence_en = require_non_empty_str(entry, "evidence_en", path, f"{prefix}.evidence_en")
        indexed.append(
            (
                idx,
                FormerAreaKey(
                    ars=ars,
                    valid_to=valid_to,
                    evidence=evidence,
                    evidence_en=evidence_en,
                    valid_from=valid_from,
                ),
            )
        )

    open_starts = [(idx, fk) for idx, fk in indexed if fk.valid_from is None]
    if len(open_starts) > 1:
        second_idx = open_starts[1][0]
        raise field_error(
            path,
            f"area.former_keys[{second_idx}].valid_from",
            "overlaps an earlier open-start period (at most one former key may omit valid_from)",
        )

    indexed.sort(
        key=lambda pair: (
            pair[1].valid_from is not None,
            pair[1].valid_from or date.min,
            pair[1].valid_to,
            pair[0],
        )
    )
    for (prev_idx, prev), (curr_idx, curr) in itertools.pairwise(indexed):
        assert curr.valid_from is not None
        if curr.valid_from <= prev.valid_to:
            raise field_error(
                path,
                f"area.former_keys[{curr_idx}]",
                (
                    f"period starting {curr.valid_from.isoformat()} overlaps "
                    f"area.former_keys[{prev_idx}] ending {prev.valid_to.isoformat()}"
                ),
            )
        expected_next = prev.valid_to + timedelta(days=1)
        if curr.valid_from > expected_next:
            raise field_error(
                path,
                f"area.former_keys[{curr_idx}]",
                (
                    f"leaves a gap after area.former_keys[{prev_idx}] ending "
                    f"{prev.valid_to.isoformat()} (expected valid_from "
                    f"{expected_next.isoformat()}, got {curr.valid_from.isoformat()})"
                ),
            )

    return tuple(fk for _, fk in indexed)


def ars_on_date(area: AreaConfig, on_date: date) -> str:
    """Return the municipality's 12-digit ARS valid on ``on_date``.

    An instance without ``[[area.former_keys]]`` always returns ``area.ars``.
    With former keys declared, ``area.ars`` applies from the day after the
    latest ``valid_to`` onward; earlier dates resolve to the matching former
    period. Dates preceding the earliest declared ``valid_from`` are refused.
    """
    if not area.former_keys:
        return area.ars
    latest_former_end = max(fk.valid_to for fk in area.former_keys)
    if on_date > latest_former_end:
        return area.ars
    matches = [
        fk
        for fk in area.former_keys
        if (fk.valid_from is None or fk.valid_from <= on_date) and on_date <= fk.valid_to
    ]
    if len(matches) == 1:
        return matches[0].ars
    if len(matches) > 1:
        keys = ", ".join(repr(fk.ars) for fk in matches)
        msg = (
            f"Overlapping former regional keys ({keys}) for {area.name!r} ({area.ars}) "
            f"on {on_date.isoformat()}; fix [[area.former_keys]] in instance.toml"
        )
        raise ValueError(msg)
    bounded_starts = [fk.valid_from for fk in area.former_keys if fk.valid_from is not None]
    earliest = min(bounded_starts).isoformat() if bounded_starts else "unknown"
    msg = (
        f"No declared regional key covers {on_date.isoformat()} for {area.name!r} ({area.ars}; "
        f"earliest declared valid_from is {earliest}); add the earlier period under "
        "[[area.former_keys]] in instance.toml"
    )
    raise ValueError(msg)


def parse_area(raw: Mapping[str, Any], path: Path) -> AreaConfig:
    """Validate the required ``[area]`` section of a parsed ``instance.toml``."""
    area_raw = raw.get("area")
    if not isinstance(area_raw, Mapping):
        raise field_error(path, "area", "is missing or not a table")

    ars = require_non_empty_str(area_raw, "ars", path, "area.ars")
    if not ars.isascii() or not ARS_PATTERN.fullmatch(ars):
        raise field_error(path, "area.ars", f"must be 12 digits, got {ars!r}")

    name = require_non_empty_str(area_raw, "name", path, "area.name")
    level = require_non_empty_str(area_raw, "level", path, "area.level")
    if level not in AREA_LEVELS:
        allowed = ", ".join(sorted(AREA_LEVELS))
        raise field_error(path, "area.level", f"must be one of ({allowed}), got {level!r}")

    former_keys = parse_former_keys(area_raw, ars, path)
    return AreaConfig(ars=ars, name=name, level=level, former_keys=former_keys)


def parse_localities(raw: Mapping[str, Any], path: Path) -> tuple[LocalityConfig, ...]:
    """Validate optional ``[[area.localities]]`` entries of a parsed ``instance.toml``."""
    area_raw = raw.get("area")
    if not isinstance(area_raw, Mapping) or "localities" not in area_raw:
        return ()
    entries_raw = area_raw["localities"]
    if not isinstance(entries_raw, list):
        raise field_error(path, "area.localities", "must be a list of tables")
    parsed: list[LocalityConfig] = []
    seen_slugs: set[str] = set()
    allowed = frozenset({"slug", "name"})
    for idx, entry in enumerate(entries_raw):
        prefix = f"area.localities[{idx}]"
        if not isinstance(entry, Mapping):
            raise field_error(path, prefix, "must be a table")
        reject_unknown_keys(entry, allowed, path, prefix)
        slug = require_non_empty_str(entry, "slug", path, f"{prefix}.slug")
        if LOCALITY_SLUG_PATTERN.fullmatch(slug) is None:
            raise field_error(
                path,
                f"{prefix}.slug",
                f"must be a lowercase slug (^[a-z0-9][a-z0-9-]*$), got {slug!r}",
            )
        if slug in seen_slugs:
            raise field_error(path, f"{prefix}.slug", f"duplicates an earlier locality {slug!r}")
        seen_slugs.add(slug)
        name = require_non_empty_str(entry, "name", path, f"{prefix}.name")
        parsed.append(LocalityConfig(slug=slug, name=name))
    return tuple(parsed)


def parse_project_name(raw: Mapping[str, Any], path: Path) -> str | None:
    """Validate the optional ``[project].name`` setting of a parsed ``instance.toml``."""
    if "project" not in raw:
        return None
    project_raw = raw["project"]
    if not isinstance(project_raw, Mapping):
        raise field_error(path, "project", "must be a table")
    return optional_non_empty_str(project_raw, "name", path, "project.name")


def parse_intake_exceptions(raw: Mapping[str, Any], path: Path) -> tuple[IntakeException, ...]:
    """Validate optional ``[[intake.exceptions]]`` entries in a parsed ``instance.toml``.

    Each exception names a single file by its 64-character lower-case SHA-256
    hex digest and a non-empty reason; no boolean bypass switch is permitted.
    """
    if "intake" not in raw:
        return ()
    intake_raw = raw["intake"]
    if not isinstance(intake_raw, Mapping):
        raise field_error(path, "intake", "must be a table")
    unknown_top = sorted(k for k in intake_raw if k != "exceptions")
    if unknown_top:
        raise field_error(
            path,
            f"intake.{unknown_top[0]}",
            "is not supported (only [[intake.exceptions]] entries by sha256 and reason are allowed)",
        )
    if "exceptions" not in intake_raw:
        return ()
    entries_raw = intake_raw["exceptions"]
    if not isinstance(entries_raw, list):
        raise field_error(path, "intake.exceptions", "must be a list of tables")

    parsed: list[IntakeException] = []
    seen_hashes: set[str] = set()
    allowed_fields = frozenset({"sha256", "reason"})
    for index, entry in enumerate(entries_raw):
        prefix = f"intake.exceptions[{index}]"
        if not isinstance(entry, Mapping):
            raise field_error(path, prefix, "must be a table")
        unknown = sorted(k for k in entry if k not in allowed_fields)
        if unknown:
            raise field_error(path, f"{prefix}.{unknown[0]}", "is not a supported field")
        digest = require_non_empty_str(entry, "sha256", path, f"{prefix}.sha256")
        if not SHA256_HEX_PATTERN.fullmatch(digest):
            raise field_error(
                path,
                f"{prefix}.sha256",
                f"must be 64 lower-case hex characters, got {digest!r}",
            )
        if digest in seen_hashes:
            raise field_error(path, f"{prefix}.sha256", f"duplicates an earlier entry ({digest})")
        reason = require_non_empty_str(entry, "reason", path, f"{prefix}.reason")
        seen_hashes.add(digest)
        parsed.append(IntakeException(sha256=digest, reason=reason))
    return tuple(parsed)


def load_instance(instance_dir: Path) -> InstanceConfig:
    """Read and validate ``<instance_dir>/instance.toml``.

    Args:
        instance_dir: Path to the instance directory (for example ``instances/<name>``).

    Returns:
        The validated :class:`InstanceConfig`.

    Raises:
        InstanceConfigError: If ``instance.toml`` is missing or malformed.
    """
    path = instance_dir / "instance.toml"
    raw = read_toml(path)
    area = parse_area(raw, path)
    localities = parse_localities(raw, path)
    project_name = parse_project_name(raw, path)
    datasets = parse_datasets(raw, path, error_type=InstanceConfigError)
    intake_exceptions = parse_intake_exceptions(raw, path)
    return InstanceConfig(
        root=instance_dir,
        area=area,
        project_name=project_name,
        datasets=datasets,
        intake_exceptions=intake_exceptions,
        localities=localities,
    )


def resolve_source_toml(instance_dir: Path, source_id: str) -> Path:
    """Locate a source TOML under ``<instance_dir>/sources/`` by stem or declared ``id``."""
    sources_dir = instance_dir / "sources"
    direct = sources_dir / f"{source_id}.toml"
    if direct.is_file():
        return direct
    if sources_dir.is_dir():
        for candidate in sorted(sources_dir.glob("*.toml")):
            try:
                parsed = tomllib.loads(candidate.read_text(encoding="utf-8"))
            except OSError, tomllib.TOMLDecodeError:
                continue
            if isinstance(parsed, dict) and parsed.get("id") == source_id:
                return candidate
    return direct


def open_source_toml(instance_dir: Path, source_id: str) -> tuple[Path, dict[str, Any]]:
    """Validate ``source_id``, resolve its source TOML path and parse it."""
    if not source_id or not source_id.strip():
        msg = f"{instance_dir / 'sources'}: field 'source' must be a non-empty string"
        raise InstanceConfigError(msg)
    toml_path = resolve_source_toml(instance_dir, source_id.strip())
    return toml_path, read_toml(toml_path)


def parse_source_header(
    raw: Mapping[str, Any],
    toml_path: Path,
    *,
    dataset_id: str | None = None,
    allowed_formats: frozenset[str] | None = None,
    default_format: str | None = None,
    address_missing_field: str = "address",
) -> SourceHeader:
    """Validate the common metadata fields of a parsed ``sources/<id>.toml`` table."""
    if dataset_id is not None:
        declared_dataset = optional_non_empty_str(raw, "dataset", toml_path, "dataset")
        if declared_dataset is not None and declared_dataset != dataset_id:
            raise field_error(
                toml_path,
                "dataset",
                f"belongs to dataset {declared_dataset!r}, not {dataset_id!r}",
            )

    declared_id = require_non_empty_str(raw, "id", toml_path, "id")

    resolved_format: str | None = None
    if allowed_formats is not None:
        if default_format is not None:
            raw_format = (
                optional_non_empty_str(raw, "format", toml_path, "format") or default_format
            )
        else:
            raw_format = require_non_empty_str(raw, "format", toml_path, "format")
        if raw_format not in allowed_formats:
            allowed = ", ".join(sorted(allowed_formats))
            raise field_error(
                toml_path, "format", f"must be one of ({allowed}), got {raw_format!r}"
            )
        resolved_format = raw_format

    address = optional_non_empty_str(raw, "address", toml_path, "address")
    base = optional_non_empty_str(raw, "base", toml_path, "base")
    resolved_address = address or base
    if resolved_address is None:
        raise field_error(
            toml_path, address_missing_field, "is missing (provide 'address' or 'base')"
        )

    title = require_non_empty_str(raw, "title", toml_path, "title")
    publisher = require_non_empty_str(raw, "publisher", toml_path, "publisher")
    licence = optional_non_empty_str(raw, "licence", toml_path, "licence")
    terms = optional_non_empty_str(raw, "terms", toml_path, "terms")
    return SourceHeader(
        id=declared_id,
        title=title,
        publisher=publisher,
        address=resolved_address,
        licence=licence,
        terms=terms,
        format=resolved_format,
    )


def resolve_instance_dir(
    instances_root: Path,
    *,
    instance_env: str | None = None,
) -> Path:
    """Resolve the active instance folder under ``instances_root``.

    Shares one rule with ``scripts/resolve-instance.sh``:
    - When ``instance_env`` is non-empty, it must name a single folder under
      ``instances_root`` (``<name>`` or ``instances/<name>``) holding an
      ``instance.toml``; absolute paths, ``..``, nested paths and symlink
      escapes are refused.
    - When ``instance_env`` is unset or empty, return the sole folder under
      ``instances_root`` holding an ``instance.toml``; with none or several,
      raise :class:`InstanceConfigError` naming ``INSTANCE``.
    """
    if not instances_root.is_dir():
        msg = f"Instances directory not found: {instances_root}"
        raise InstanceConfigError(msg)
    root_real = instances_root.resolve()

    if instance_env is not None and instance_env != "":
        if "\n" in instance_env or "\r" in instance_env:
            msg = "Invalid INSTANCE: must be a single folder name under instances/"
            raise InstanceConfigError(msg)
        if instance_env.startswith("/") or ".." in instance_env:
            msg = (
                f"Invalid INSTANCE {instance_env!r}: absolute paths and '..' are refused; "
                "set INSTANCE to a folder name under instances/"
            )
            raise InstanceConfigError(msg)
        name = (
            instance_env[len("instances/") :]
            if instance_env.startswith("instances/")
            else instance_env
        )
        if INSTANCE_NAME_PATTERN.fullmatch(name) is None:
            msg = (
                f"Invalid INSTANCE {instance_env!r}: must name a single folder under "
                f"{instances_root}"
            )
            raise InstanceConfigError(msg)
        candidate = instances_root / name
        if not candidate.is_dir():
            msg = f"Instance folder not found: {candidate} (check INSTANCE)"
            raise InstanceConfigError(msg)
        candidate_real = candidate.resolve()
        try:
            candidate_real.relative_to(root_real)
        except ValueError as exc:
            msg = f"Invalid INSTANCE {instance_env!r}: resolves outside {instances_root}"
            raise InstanceConfigError(msg) from exc
        if candidate_real == root_real:
            msg = f"Invalid INSTANCE {instance_env!r}: resolves outside {instances_root}"
            raise InstanceConfigError(msg)
        if not (candidate / "instance.toml").is_file():
            msg = f"Instance folder {candidate} has no instance.toml (check INSTANCE)"
            raise InstanceConfigError(msg)
        return candidate

    matches: list[Path] = []
    for candidate in sorted(instances_root.iterdir()):
        if not candidate.is_dir() or not (candidate / "instance.toml").is_file():
            continue
        candidate_real = candidate.resolve()
        try:
            candidate_real.relative_to(root_real)
        except ValueError:
            continue
        if candidate_real != root_real:
            matches.append(candidate)

    if len(matches) == 1:
        return matches[0]
    if not matches:
        msg = (
            f"No instance with instance.toml found under {instances_root}; "
            "set INSTANCE=<name> or pass --instance"
        )
        raise InstanceConfigError(msg)
    found_names = ", ".join(m.name for m in matches)
    msg = (
        f"Multiple instances found under {instances_root} ({found_names}); "
        "set INSTANCE=<name> or pass --instance"
    )
    raise InstanceConfigError(msg)
