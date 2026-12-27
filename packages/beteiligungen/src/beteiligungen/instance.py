"""Read instance configuration, organisations and holdings source declarations.

Knows no municipality and no organisation; delegates core instance parsing to
:mod:`malenter.instance` and organisation configuration validation to
:mod:`malenter.organisations`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from malenter.instance import (
    InstanceConfig,
    field_error,
    load_instance,
    optional_non_empty_str,
    read_toml,
    require_non_empty_str,
    resolve_source_toml,
    validate_url,
)
from malenter.organisations import OrganisationsConfig, load_organisations_config

__all__ = [
    "HoldingsDocumentMeta",
    "HoldingsSourceConfig",
    "InstanceConfig",
    "OrganisationsConfig",
    "load_holdings_source",
    "load_instance",
    "load_instance_state",
    "load_organisations_config",
]


def load_instance_state(instance_dir: Path) -> str:
    """Read the federal state code (``state``) declared in ``<instance_dir>/instance.toml``."""
    toml_path = instance_dir / "instance.toml"
    raw = read_toml(toml_path)
    return require_non_empty_str(raw, "state", toml_path, "state")


ALLOWED_READERS: Mapping[str, str] = MappingProxyType(
    {
        "budget_pdf.holdings": "budget_pdf.holdings:read_holdings_overviews",
    }
)


@dataclass(frozen=True)
class HoldingsDocumentMeta:
    """Official URL and citation title declared for one archived holdings document."""

    filename: str
    official_url: str
    title: str
    kind: str | None = None
    year: int | None = None


@dataclass(frozen=True)
class HoldingsSourceConfig:
    """Validated holdings source entry read from ``instances/<name>/sources/<id>.toml``."""

    id: str
    title: str
    publisher: str
    address: str
    licence: str | None
    terms: str | None
    reader: str
    reader_target: str
    documents_by_filename: Mapping[str, HoldingsDocumentMeta]


def load_holdings_source(instance_dir: Path, source_name: str) -> HoldingsSourceConfig:
    """Load and validate a holdings source TOML for ``dataset = "beteiligungen"``."""
    toml_path = resolve_source_toml(instance_dir, source_name)
    raw = read_toml(toml_path)

    source_id = require_non_empty_str(raw, "id", toml_path, "id")
    dataset = require_non_empty_str(raw, "dataset", toml_path, "dataset")
    if dataset != "beteiligungen":
        raise field_error(
            toml_path,
            "dataset",
            f"expected 'beteiligungen' for holdings loader, got {dataset!r}",
        )
    title = require_non_empty_str(raw, "title", toml_path, "title")
    publisher = require_non_empty_str(raw, "publisher", toml_path, "publisher")
    address = validate_url(
        require_non_empty_str(raw, "address", toml_path, "address"), toml_path, "address"
    )
    licence = optional_non_empty_str(raw, "licence", toml_path, "licence")
    terms = optional_non_empty_str(raw, "terms", toml_path, "terms")

    load_raw = raw.get("load")
    if not isinstance(load_raw, Mapping):
        raise field_error(toml_path, "load", "section '[load]' is required")
    reader = optional_non_empty_str(load_raw, "reader", toml_path, "load.reader")
    if reader is None:
        reader = "budget_pdf.holdings"
    reader_target = ALLOWED_READERS.get(reader)
    if reader_target is None:
        allowed = ", ".join(sorted(ALLOWED_READERS))
        raise field_error(
            toml_path,
            "load.reader",
            f"unknown holdings reader {reader!r}; allowed: {allowed}",
        )

    docs_by_name: dict[str, HoldingsDocumentMeta] = {}
    raw_docs = load_raw.get("documents")
    if raw_docs is not None:
        if not isinstance(raw_docs, list):
            raise field_error(toml_path, "load.documents", "must be a list of document tables")
        for idx, item in enumerate(raw_docs):
            if not isinstance(item, Mapping):
                raise field_error(
                    toml_path, f"load.documents[{idx}]", "each document entry must be a table"
                )
            raw_path = require_non_empty_str(item, "path", toml_path, f"load.documents[{idx}].path")
            fname = Path(raw_path).name
            doc_url_raw = optional_non_empty_str(
                item, "official_url", toml_path, f"load.documents[{idx}].official_url"
            )
            doc_url = (
                validate_url(doc_url_raw, toml_path, f"load.documents[{idx}].official_url")
                if doc_url_raw is not None
                else address
            )
            doc_title = (
                optional_non_empty_str(item, "title", toml_path, f"load.documents[{idx}].title")
                or fname
            )
            doc_kind = optional_non_empty_str(
                item, "kind", toml_path, f"load.documents[{idx}].kind"
            )
            raw_yr = item.get("year")
            doc_year = raw_yr if isinstance(raw_yr, int) and not isinstance(raw_yr, bool) else None
            docs_by_name[fname] = HoldingsDocumentMeta(
                filename=fname,
                official_url=doc_url,
                title=doc_title,
                kind=doc_kind,
                year=doc_year,
            )

    return HoldingsSourceConfig(
        id=source_id,
        title=title,
        publisher=publisher,
        address=address,
        licence=licence,
        terms=terms,
        reader=reader,
        reader_target=reader_target,
        documents_by_filename=MappingProxyType(docs_by_name),
    )
