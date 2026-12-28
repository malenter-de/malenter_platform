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

import re
from collections.abc import Sequence
from dataclasses import dataclass

from event_feeds import EventRecord, Note
from termine.sources import CalendarSource

CONTACT_PLACEHOLDER = "[Kontakt: siehe Quelle]"

# Licences that waive copyright and require no attribution notice in feeds.
_PUBLIC_DOMAIN_WAIVERS: frozenset[str] = frozenset({"CC0-1.0", "CC-PDM-1.0"})

_SPDX_ALIASES: dict[str, str] = {
    "cc-by": "CC-BY-4.0",
    "cc-by-4.0": "CC-BY-4.0",
    "cc-by-sa": "CC-BY-SA-4.0",
    "cc-by-sa-4.0": "CC-BY-SA-4.0",
    "cc-by-nc-nd": "CC-BY-NC-ND-4.0",
    "cc-by-nc-nd-4.0": "CC-BY-NC-ND-4.0",
    "cc-by-nc-sa": "CC-BY-NC-SA-4.0",
    "cc-by-nc-sa-4.0": "CC-BY-NC-SA-4.0",
    "cc-by-nc": "CC-BY-NC-4.0",
    "cc-by-nc-4.0": "CC-BY-NC-4.0",
    "cc-by-nd": "CC-BY-ND-4.0",
    "cc-by-nd-4.0": "CC-BY-ND-4.0",
    "cc0": "CC0-1.0",
    "cc0-1.0": "CC0-1.0",
    "cc-pdm": "CC-PDM-1.0",
    "cc-pdm-1.0": "CC-PDM-1.0",
    "dl-de-by-2.0": "DL-DE-BY-2.0",
    "dl-de-by-2-0": "DL-DE-BY-2.0",
    "dl-de-zero-2.0": "DL-DE-ZERO-2.0",
    "dl-de-zero-2-0": "DL-DE-ZERO-2.0",
    "odbl": "ODbL-1.0",
    "odbl-1.0": "ODbL-1.0",
}

_CC_URL_RE = re.compile(
    r"^https?://(?:www\.)?creativecommons\.org/licenses/([a-z-]+)"
    r"(?:/(\d+\.\d+))?"
    r"(?:/([a-z]{2}))?"
    r"(?:/deed\.[a-z-]+)?"
    r"/?$",
    re.IGNORECASE,
)
_CC_PUBLICDOMAIN_URL_RE = re.compile(
    r"^https?://(?:www\.)?creativecommons\.org/publicdomain/(zero|mark)"
    r"(?:/(\d+\.\d+))?"
    r"(?:/deed\.[a-z-]+)?"
    r"/?$",
    re.IGNORECASE,
)
_DL_DE_URL_RE = re.compile(
    r"^https?://(?:www\.)?govdata\.de/dl-de/(by|zero)-2-0/?$",
    re.IGNORECASE,
)
_ODBL_URL_RE = re.compile(
    r"^https?://(?:www\.)?opendatacommons\.org/licenses/odbl/(?:1-0|1\.0)/?$",
    re.IGNORECASE,
)

# Derivatives-permitting CC kinds (anything with "nd" is explicitly forbidden).
_PERMISSIVE_CC_KINDS: frozenset[str] = frozenset({"by", "by-sa", "by-nc", "by-nc-sa"})
_PERMISSIVE_OTHER_TOKENS: frozenset[tuple[str, ...]] = frozenset(
    {
        ("cc0",),
        ("cc0", "1.0"),
        ("cc", "0"),
        ("cc", "0", "1.0"),
        ("cc", "pdm"),
        ("cc", "pdm", "1.0"),
        ("dl", "de", "by", "2.0"),
        ("dl", "de", "by", "2", "0"),
        ("dl", "de", "by", "1.0"),
        ("dl", "de", "by", "1", "0"),
        ("dl", "de", "zero", "2.0"),
        ("dl", "de", "zero", "2", "0"),
        ("odbl",),
        ("odbl", "1.0"),
        ("mit",),
        ("apache", "2.0"),
        ("bsd", "2", "clause"),
        ("bsd", "3", "clause"),
        ("public", "domain"),
    }
)
_CC_TRAILING_QUALIFIER_RE = re.compile(r"^(?:\d+\.\d+|[a-z]{2}|international|unported|ported)$")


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
    "DL-DE-ZERO-2.0": LicenceMeta(
        spdx="DL-DE-ZERO-2.0",
        title="Datenlizenz Deutschland – Zero – Version 2.0",
        url="https://www.govdata.de/dl-de/zero-2-0",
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


def normalize_licence_spdx(raw: str | None) -> str | None:
    """Normalize known human, URL and ``destination.one`` licence strings to SPDX IDs.

    Returns ``None`` for empty strings, ``"none stated"`` and ``"per-item"``.
    Unknown non-empty licence strings are preserved verbatim so restrictive
    terms are never silently dropped.
    """
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned or cleaned.lower() in {"none stated", "per-item"}:
        return None
    if cleaned in KNOWN_LICENCES:
        return cleaned

    m_cc = _CC_URL_RE.match(cleaned)
    if m_cc is not None:
        kind = m_cc.group(1).lower()
        ver = m_cc.group(2) or "4.0"
        juris = m_cc.group(3)
        candidate = f"cc-{kind}-{ver}"
        base = _SPDX_ALIASES.get(candidate, f"CC-{kind.upper()}-{ver}")
        return f"{base}-{juris.upper()}" if juris else base
    m_pd = _CC_PUBLICDOMAIN_URL_RE.match(cleaned)
    if m_pd is not None:
        return "CC0-1.0" if m_pd.group(1).lower() == "zero" else "CC-PDM-1.0"
    m_dl = _DL_DE_URL_RE.match(cleaned)
    if m_dl is not None:
        return "DL-DE-BY-2.0" if m_dl.group(1).lower() == "by" else "DL-DE-ZERO-2.0"
    if _ODBL_URL_RE.match(cleaned):
        return "ODbL-1.0"

    compact = re.sub(r"[\s/_]+", "-", cleaned.lower())
    compact = re.sub(r"-+", "-", compact).strip("-")
    if compact in _SPDX_ALIASES:
        return _SPDX_ALIASES[compact]
    return cleaned


def resolve_event_licence(
    event_licence: str | None,
    source_licence: str | None,
) -> str | None:
    """Resolve and normalize the SPDX licence to store on a published row.

    Item-level licence takes precedence over source-level licence; ``None``
    means no per-event licence is carried (covered by the dataset licence).
    A row under ``CC-BY-SA-4.0`` or ``CC-BY-NC-ND-4.0`` always preserves its
    own SPDX identifier and never falls back to the dataset licence.
    """
    resolved_event = normalize_licence_spdx(event_licence)
    if resolved_event is not None:
        return resolved_event
    return normalize_licence_spdx(source_licence)


def licence_requires_notice(spdx_id: str | None) -> bool:
    """Return True when ``spdx_id`` must be named in event descriptions and feeds."""
    if spdx_id is None or not spdx_id.strip():
        return False
    return spdx_id.strip() not in _PUBLIC_DOMAIN_WAIVERS


def _is_recognised_derivatives_allowed_licence(raw: str) -> bool:
    """Return True only when ``raw`` is a recognised licence that permits derivatives/excerpts."""
    cleaned = raw.strip()
    m_cc = _CC_URL_RE.match(cleaned)
    if m_cc is not None:
        juris = (m_cc.group(3) or "").lower()
        return m_cc.group(1).lower() in _PERMISSIVE_CC_KINDS and juris != "nd"
    if (
        _CC_PUBLICDOMAIN_URL_RE.match(cleaned)
        or _DL_DE_URL_RE.match(cleaned)
        or _ODBL_URL_RE.match(cleaned)
    ):
        return True

    tokens = tuple(t for t in re.split(r"[\s/_-]+", cleaned.lower()) if t)
    if not tokens or "nd" in tokens:
        return False
    if tokens in _PERMISSIVE_OTHER_TOKENS:
        return True

    # Recognise Creative Commons spellings: CC BY, CC BY-SA, CC BY-NC, CC BY-NC-SA
    # with any version (e.g. 2.0, 3.0, 4.0), country code (DE, AT, ...), or "International".
    if tokens[0] == "cc":
        rest = tokens[1:]
        kind_parts: list[str] = []
        idx = 0
        while idx < len(rest) and rest[idx] in {"by", "sa", "nc", "nd"}:
            kind_parts.append(rest[idx])
            idx += 1
        if not kind_parts or "nd" in kind_parts:
            return False
        kind = "-".join(kind_parts)
        if kind not in _PERMISSIVE_CC_KINDS:
            return False
        tail = rest[idx:]
        return all(_CC_TRAILING_QUALIFIER_RE.match(part) is not None for part in tail)

    return False


def is_no_derivatives_licence(spdx_id: str | None) -> bool:
    """Return True when ``spdx_id`` forbids modifications (``-ND``) or is stated but unrecognised.

    Fails closed (decisions.md H2):
    - No licence stated (``None``, ``""``, ``"none stated"``, ``"per-item"``) -> ``False``.
    - Recognised derivatives-permitting licence (CC BY/BY-SA/BY-NC/BY-NC-SA in any
      version/jurisdiction/URL, CC0, CC-PDM, DL-DE-BY/ZERO, ODbL, MIT, ...) -> ``False``.
    - Any ``-ND`` licence in any spelling or Creative Commons URL, OR any stated
      licence not recognised above -> ``True`` (whole and unchanged or not at all).
    """
    normalized = normalize_licence_spdx(spdx_id)
    if normalized is None:
        return False
    if spdx_id is not None and _is_recognised_derivatives_allowed_licence(spdx_id):
        return False
    return not _is_recognised_derivatives_allowed_licence(normalized)


def text_may_be_excerpted(licence: str | None) -> bool:
    """Return True when a published text may be shortened to a list excerpt (M3)."""
    return not is_no_derivatives_licence(licence)


def text_permitted_for_licence(
    text: str | None,
    *,
    licence: str | None,
    contact_removed: bool = False,
    truncated: bool = False,
) -> str | None:
    """Return ``text`` or ``None`` under the no-derivatives (``-ND``) rule.

    A text under a ``-ND`` licence is shown whole and unchanged or not at all:
    if a contact was removed or the text was truncated, it is left out.
    """
    if text is None or not text.strip():
        return None
    if not is_no_derivatives_licence(licence):
        return text
    if contact_removed or truncated or CONTACT_PLACEHOLDER in text:
        return None
    return text


def resolve_record_text(
    rec: EventRecord,
    *,
    record_idx: int,
    source: CalendarSource,
    notes: Sequence[Note],
) -> str | None:
    """Resolve the storable text for ``rec`` respecting ``source.texts`` and ``-ND`` licences."""
    if not source.texts or rec.text is None or not rec.text.strip():
        return None
    eff_licence = resolve_event_licence(rec.licence, source.licence)
    if not is_no_derivatives_licence(eff_licence):
        return rec.text
    contact_removed = CONTACT_PLACEHOLDER in rec.text or any(
        n.field == "text" and n.code == "contact_removed" and n.record == record_idx for n in notes
    )
    trunc_here = any(
        n.field == "text" and n.code == "text_truncated" and n.record == record_idx for n in notes
    )
    trunc_shifted = (
        rec.text.endswith("…")
        and len(rec.text) >= 1000
        and any(n.field == "text" and n.code == "text_truncated" for n in notes)
    )
    return text_permitted_for_licence(
        rec.text,
        licence=eff_licence,
        contact_removed=contact_removed,
        truncated=trunc_here or trunc_shifted,
    )


def format_bilingual_terms(source: CalendarSource) -> tuple[str, str]:
    """Return reader-facing German and English terms notes; refuse released sources lacking either."""
    info = source.terms_info
    de = (info.note_de or "").strip()
    en = (info.note_en or "").strip()
    if not de or not en:
        msg = (
            f"{source.toml_path}: released source {source.id!r} must declare both "
            "terms.note_de and terms.note_en (reader-facing German and English terms; "
            "internal terms.note is never published)"
        )
        raise ValueError(msg)
    return (de, en)


def format_licence_notice(spdx_id: str) -> str:
    """Format a concise bilingual licence notice line for iCalendar ``DESCRIPTION`` and RSS."""
    # Reader-facing German/English text per calendar contract (spec/termine.md).
    clean = spdx_id.strip()
    meta = KNOWN_LICENCES.get(clean)
    if meta is not None and meta.url is not None:
        return f"Lizenz / Licence: {meta.spdx} ({meta.url})"
    return f"Lizenz / Licence: {clean}"
