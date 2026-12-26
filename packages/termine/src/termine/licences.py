"""Licence resolution and notice formatting for published calendar rows and feeds.

Rules:
- A row or source carrying an explicit SPDX licence (such as ``CC-BY-SA-4.0``
  or ``CC-BY-NC-ND-4.0``) keeps that licence on every row, in ``dates.json``,
  in iCalendar ``DESCRIPTION`` and in RSS ``<description>``.
- A row under a share-alike or non-commercial/no-derivatives licence never
  receives the dataset's licence (for example ``CC-BY-4.0``).
- Rows with no stated source or item licence (facts only) carry ``licence = None``
  and are covered by the dataset's own licence.
"""

from __future__ import annotations

from dataclasses import dataclass

# Licences that waive copyright and require no attribution notice in feeds.
_PUBLIC_DOMAIN_WAIVERS: frozenset[str] = frozenset({"CC0-1.0", "CC-PDM-1.0"})


@dataclass(frozen=True, slots=True)
class LicenceMeta:
    """Display metadata for a known SPDX licence identifier."""

    spdx: str
    title: str
    url: str | None


KNOWN_LICENCES: dict[str, LicenceMeta] = {
    "CC-BY-4.0": LicenceMeta(
        spdx="CC-BY-4.0",
        title="CC BY 4.0",
        url="https://creativecommons.org/licenses/by/4.0/",
    ),
    "CC-BY-SA-4.0": LicenceMeta(
        spdx="CC-BY-SA-4.0",
        title="CC BY-SA 4.0",
        url="https://creativecommons.org/licenses/by-sa/4.0/",
    ),
    "CC-BY-NC-ND-4.0": LicenceMeta(
        spdx="CC-BY-NC-ND-4.0",
        title="CC BY-NC-ND 4.0",
        url="https://creativecommons.org/licenses/by-nc-nd/4.0/",
    ),
    "CC-BY-NC-SA-4.0": LicenceMeta(
        spdx="CC-BY-NC-SA-4.0",
        title="CC BY-NC-SA 4.0",
        url="https://creativecommons.org/licenses/by-nc-sa/4.0/",
    ),
    "CC-BY-NC-4.0": LicenceMeta(
        spdx="CC-BY-NC-4.0",
        title="CC BY-NC 4.0",
        url="https://creativecommons.org/licenses/by-nc/4.0/",
    ),
    "CC-BY-ND-4.0": LicenceMeta(
        spdx="CC-BY-ND-4.0",
        title="CC BY-ND 4.0",
        url="https://creativecommons.org/licenses/by-nd/4.0/",
    ),
    "DL-DE-BY-2.0": LicenceMeta(
        spdx="DL-DE-BY-2.0",
        title="Datenlizenz Deutschland – Namensnennung – Version 2.0",
        url="https://www.govdata.de/dl-de/by-2-0",
    ),
    "CC0-1.0": LicenceMeta(
        spdx="CC0-1.0",
        title="CC0 1.0",
        url="https://creativecommons.org/publicdomain/zero/1.0/",
    ),
    "CC-PDM-1.0": LicenceMeta(
        spdx="CC-PDM-1.0",
        title="CC Public Domain Mark 1.0",
        url="https://creativecommons.org/publicdomain/mark/1.0/",
    ),
    "ODbL-1.0": LicenceMeta(
        spdx="ODbL-1.0",
        title="ODbL 1.0",
        url="https://opendatacommons.org/licenses/odbl/1-0/",
    ),
}


def resolve_event_licence(
    event_licence: str | None,
    source_licence: str | None,
) -> str | None:
    """Resolve the SPDX licence to store on a published row.

    Item-level licence takes precedence over source-level licence; ``None``
    means no per-event licence is carried (covered by the dataset licence).
    A row under ``CC-BY-SA-4.0`` or ``CC-BY-NC-ND-4.0`` always preserves its
    own SPDX identifier and never falls back to the dataset licence.
    """
    if event_licence is not None and event_licence.strip():
        cleaned = event_licence.strip()
        if cleaned.lower() not in {"none stated", "per-item"}:
            return cleaned
    if source_licence is not None and source_licence.strip():
        cleaned_src = source_licence.strip()
        if cleaned_src.lower() not in {"none stated", "per-item"}:
            return cleaned_src
    return None


def licence_requires_notice(spdx_id: str | None) -> bool:
    """Return True when ``spdx_id`` must be named in event descriptions and feeds."""
    if spdx_id is None or not spdx_id.strip():
        return False
    return spdx_id.strip() not in _PUBLIC_DOMAIN_WAIVERS


def format_licence_notice(spdx_id: str) -> str:
    """Format a concise bilingual licence notice line for iCalendar ``DESCRIPTION`` and RSS."""
    # Reader-facing German/English text per calendar contract (spec/termine.md).
    clean = spdx_id.strip()
    meta = KNOWN_LICENCES.get(clean)
    if meta is not None and meta.url is not None:
        return f"Lizenz / Licence: {meta.spdx} ({meta.url})"
    return f"Lizenz / Licence: {clean}"
