"""Read municipal real-tax assessment rates from budget bylaws (``Haushaltssatzung``).

Provides two readers behind one shared data model:

- :func:`read_bylaw_pdf` scans the opening pages of a standalone budget bylaw
  PDF or a full budget plan PDF containing the bylaw, locates the non-draft
  ``Haushaltssatzung`` heading and its ``Hebesätze`` section strictly by text
  and visual row alignment, and extracts the three assessment rates (property
  tax A, property tax B and trade tax) together with the 1-based PDF page.
  Scanned, CID-garbled, supplementary, or ambiguous PDFs are refused.
- :func:`read_bylaw_transcription` parses an instance's UTF-8 CSV transcription
  for scanned bylaw pages without a readable text layer, requiring every row to
  name the scanned document's filename, SHA-256, byte size and page **plus** a
  second printed document/page as corroborating evidence.

Knows no municipality.
"""

from __future__ import annotations

import csv
import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

from pdfminer.high_level import extract_pages
from pdfminer.layout import LAParams, LTTextContainer, LTTextLine

from finanzstatistik.indicators import require_indicator

_DEFAULT_MAX_SCAN_PAGES = 10
_ROW_Y_TOLERANCE_PT = 3.5
_MIN_FISCAL_YEAR = 1900
_MAX_FISCAL_YEAR = 2200
_MAX_RATE_PCT = Decimal("9999.99")
_QUANT_2 = Decimal("0.01")

_ARS_RE = re.compile(r"^\d{12}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_YEAR_RE = re.compile(r"\b(19\d{2}|20\d{2}|21\d{2})\b")
_HAUSHALTSJAHR_RE = re.compile(r"haushaltsjahr\s*(19\d{2}|20\d{2}|21\d{2})\b", re.IGNORECASE)
_PCT_TOKEN_RE = re.compile(r"^(\d+(?:[.,]\d+)?)\s*(?:%|v\.?\s*H\.?)$", re.IGNORECASE)
_TRAILING_PCT_RE = re.compile(r"^(.*?)\s+(\d+(?:[.,]\d+)?)\s*(?:%|v\.?\s*H\.?)$", re.IGNORECASE)
_SECTION_HEADING_RE = re.compile(r"^§\s*\d+\b")
_CID_RE = re.compile(r"\(cid:\d+\)")
_PLACEHOLDER_DATE_RE = re.compile(
    r"(?:[xX_]{2}\s*\.\s*[xX_]{2}\s*\.\s*(?:[xX_]{2,4}|\d{2,4}))"
    r"|\bvom\s*(?:\.\s?|…\s?|_\s?){3,}",
)

_TRANSCRIPTION_REQUIRED_COLUMNS: tuple[str, ...] = (
    "year",
    "ars",
    "area_name",
    "document_filename",
    "document_sha256",
    "document_bytes",
    "page",
    "property_tax_a_rate",
    "property_tax_b_rate",
    "trade_tax_rate",
    "evidence_document",
    "evidence_sha256",
    "evidence_page",
)


class BylawTaxRatesError(ValueError):
    """Raised when a budget bylaw PDF or transcription CSV cannot be parsed or verified."""


@dataclass(frozen=True)
class BylawTaxRates:
    """Real-tax assessment rates (``Hebesätze``) enacted by one municipal budget bylaw."""

    fiscal_year: int
    area_name: str
    page: int
    property_tax_a_rate_pct: Decimal
    property_tax_b_rate_pct: Decimal
    trade_tax_rate_pct: Decimal

    def to_indicator_values(self) -> tuple[tuple[str, Decimal], ...]:
        """Return validated ``(indicator_code, value)`` pairs for all three tax rates."""
        pairs: tuple[tuple[str, Decimal], ...] = (
            ("bylaw_property_tax_a_rate", self.property_tax_a_rate_pct),
            ("bylaw_property_tax_b_rate", self.property_tax_b_rate_pct),
            ("bylaw_trade_tax_rate", self.trade_tax_rate_pct),
        )
        for code, _ in pairs:
            require_indicator(code)
        return pairs


@dataclass(frozen=True)
class TranscribedBylawTaxRates:
    """One dual-evidenced transcribed year for a scanned budget bylaw page."""

    fiscal_year: int
    ars: str
    document_filename: str
    document_sha256: str
    document_bytes: int
    page: int
    evidence_document: str
    evidence_sha256: str
    evidence_page: int
    rates: BylawTaxRates


@dataclass(frozen=True)
class _TextFragment:
    x0: float
    y0: float
    text: str


def _norm_ws(text: str) -> str:
    return " ".join(text.split())


def _compact_alpha(text: str) -> str:
    """Lower-case text with whitespace removed so kerning splits (e.g. ``Gew erbesteuer``) match."""
    return "".join(text.lower().split())


def _parse_rate_decimal(raw: str, *, context: str) -> Decimal:
    cleaned = raw.strip().replace(",", ".")
    try:
        value = Decimal(cleaned)
    except InvalidOperation as exc:
        msg = f"{context}: invalid tax rate {raw!r}"
        raise BylawTaxRatesError(msg) from exc
    if not value.is_finite() or value <= 0 or value > _MAX_RATE_PCT:
        msg = f"{context}: tax rate {raw!r} must be between 0 and {_MAX_RATE_PCT}"
        raise BylawTaxRatesError(msg)
    return value.quantize(_QUANT_2, rounding=ROUND_HALF_UP)


def _group_visual_rows(fragments: Sequence[_TextFragment]) -> list[list[_TextFragment]]:
    """Cluster text fragments sharing a horizontal baseline within tolerance."""
    ordered = sorted(fragments, key=lambda frag: (-frag.y0, frag.x0))
    rows: list[list[_TextFragment]] = []
    row_ys: list[float] = []
    for frag in ordered:
        placed = False
        for idx, ref_y in enumerate(row_ys):
            if abs(frag.y0 - ref_y) <= _ROW_Y_TOLERANCE_PT:
                rows[idx].append(frag)
                placed = True
                break
        if not placed:
            rows.append([frag])
            row_ys.append(frag.y0)
    for row in rows:
        row.sort(key=lambda frag: frag.x0)
    return rows


def _extract_heading_year_and_area(
    rows: Sequence[Sequence[_TextFragment]],
) -> tuple[int, str] | None:
    """Identify an enacted, non-draft, non-supplementary ``Haushaltssatzung`` heading."""
    top_lines: list[str] = []
    for row in rows[:12]:
        line = _norm_ws(" ".join(frag.text for frag in row))
        if _SECTION_HEADING_RE.match(line):
            break
        top_lines.append(line)
    combined = " ".join(top_lines)
    compact = _compact_alpha(combined)

    if "nachtrag" in compact or "entwurf" in compact:
        return None
    if _PLACEHOLDER_DATE_RE.search(combined) is not None:
        return None
    if "haushaltssatzung" not in compact:
        return None

    year_match = _HAUSHALTSJAHR_RE.search(combined)
    if year_match is None:
        return None
    fiscal_year = int(year_match.group(1))
    if not (_MIN_FISCAL_YEAR <= fiscal_year <= _MAX_FISCAL_YEAR):
        return None

    # Extract the municipality phrase between "Haushaltssatzung" and "für das Haushaltsjahr".
    area_match = re.search(
        r"haushaltssatzung\s+(.*?)\s+f[uü]r\s+das\s+haushaltsjahr",
        combined,
        flags=re.IGNORECASE,
    )
    if area_match is None:
        return None
    area_name = _norm_ws(area_match.group(1))
    if not area_name:
        return None
    return fiscal_year, area_name


def _classify_tax_row_label(label_text: str) -> str | None:
    """Classify a ``Hebesätze`` section label strictly by its printed wording."""
    compact = _compact_alpha(label_text)
    if not compact:
        return None
    # Skip statutory preamble references such as "§ 25 Grundsteuergesetz und § 16 Gewerbesteuergesetz".
    if "grundsteuergesetz" in compact or "gewerbesteuergesetz" in compact:
        return None
    if "grundsteuergesetzt" in compact or "gewerbesteuergestz" in compact:
        return None

    has_a = (
        "land-undforstwirtschaft" in compact
        or "forstwirtschaftliche" in compact
        or re.search(r"grundsteuer\w*a\)", compact) is not None
        or re.search(r"\(grundsteuer\w*a\b", compact) is not None
    )
    has_b = (
        "grundstücke" in compact
        or "grundstuecke" in compact
        or re.search(r"grundsteuer\w*b\)", compact) is not None
        or re.search(r"\(grundsteuer\w*b\b", compact) is not None
    )
    has_c = (
        re.search(r"grundsteuer\w*c\)", compact) is not None
        or re.search(r"\(grundsteuer\w*c\b", compact) is not None
    )
    has_trade = "gewerbesteuer" in compact

    matches = [
        name
        for name, flag in (
            ("property_tax_a", has_a),
            ("property_tax_b", has_b),
            ("property_tax_c", has_c),
            ("trade_tax", has_trade),
        )
        if flag
    ]
    if len(matches) != 1:
        return None
    if matches[0] == "property_tax_c":
        return None
    return matches[0]


def _split_row_label_and_rate(
    row: Sequence[_TextFragment],
    *,
    context: str,
) -> tuple[str, Decimal | None]:
    """Return ``(label_text, parsed_rate_or_None)`` for one visual row."""
    if not row:
        return "", None

    rate_fragments: list[tuple[int, Decimal]] = []
    for idx, frag in enumerate(row):
        match = _PCT_TOKEN_RE.fullmatch(_norm_ws(frag.text))
        if match is not None:
            rate_fragments.append((idx, _parse_rate_decimal(match.group(1), context=context)))

    if len(rate_fragments) > 1:
        msg = f"{context}: multiple percentage tokens on one tax-rate row: {[f.text for f in row]}"
        raise BylawTaxRatesError(msg)

    if len(rate_fragments) == 1:
        rate_idx, rate_val = rate_fragments[0]
        label_parts = [_norm_ws(frag.text) for idx, frag in enumerate(row) if idx != rate_idx]
        return _norm_ws(" ".join(label_parts)), rate_val

    # Fallback: label and rate merged into one single PDF text line.
    joined = _norm_ws(" ".join(frag.text for frag in row))
    trailing = _TRAILING_PCT_RE.fullmatch(joined)
    if trailing is not None:
        return _norm_ws(trailing.group(1)), _parse_rate_decimal(trailing.group(2), context=context)

    return joined, None


def _parse_bylaw_page(
    rows: Sequence[Sequence[_TextFragment]],
    *,
    path: Path,
    page_no: int,
) -> BylawTaxRates | None:
    """Parse one PDF page if it carries a budget bylaw heading and tax-rate section."""
    heading = _extract_heading_year_and_area(rows)
    if heading is None:
        return None
    fiscal_year, area_name = heading

    hebesatz_start: int | None = None
    for idx, row in enumerate(rows):
        compact_row = _compact_alpha(" ".join(frag.text for frag in row))
        if ("hebesätze" in compact_row or "hebesaetze" in compact_row) and (
            "realsteuern" in compact_row or "festgesetzt" in compact_row
        ):
            hebesatz_start = idx
            break
    if hebesatz_start is None:
        return None

    context = f"{path.name} (page {page_no}, fiscal year {fiscal_year})"
    found: dict[str, Decimal] = {}

    for row in rows[hebesatz_start + 1 :]:
        joined_row = _norm_ws(" ".join(frag.text for frag in row))
        compact_row = _compact_alpha(joined_row)
        if _SECTION_HEADING_RE.match(joined_row):
            break
        if "ausgefertigt" in compact_row or "bekanntmachung" in compact_row:
            break

        label_text, rate_val = _split_row_label_and_rate(row, context=context)
        tax_kind = _classify_tax_row_label(label_text)
        if tax_kind is None:
            continue
        if rate_val is None:
            msg = f"{context}: matched {tax_kind!r} row ({label_text!r}) without a percentage rate"
            raise BylawTaxRatesError(msg)
        if tax_kind in found and found[tax_kind] != rate_val:
            msg = f"{context}: conflicting values for {tax_kind!r}: {found[tax_kind]} vs {rate_val}"
            raise BylawTaxRatesError(msg)
        found[tax_kind] = rate_val

    missing = [
        kind for kind in ("property_tax_a", "property_tax_b", "trade_tax") if kind not in found
    ]
    if missing:
        msg = f"{context}: incomplete Hebesätze section, missing {', '.join(missing)}"
        raise BylawTaxRatesError(msg)

    return BylawTaxRates(
        fiscal_year=fiscal_year,
        area_name=area_name,
        page=page_no,
        property_tax_a_rate_pct=found["property_tax_a"],
        property_tax_b_rate_pct=found["property_tax_b"],
        trade_tax_rate_pct=found["trade_tax"],
    )


def read_bylaw_pdf(path: Path, *, max_pages: int = _DEFAULT_MAX_SCAN_PAGES) -> BylawTaxRates:
    """Read real-tax assessment rates from a budget bylaw PDF (standalone or inside a plan).

    Scans the first ``max_pages`` pages, locates the ``Haushaltssatzung`` page
    containing the ``Hebesätze`` section, and returns its fiscal year, area
    heading, 1-based PDF page and all three percentage rates.

    Raises:
        BylawTaxRatesError: If the file cannot be read, is scanned or
            CID-garbled without readable bylaw text, lacks any of the three
            rates, or contains multiple conflicting bylaw pages.
    """
    if not path.is_file():
        msg = f"Budget bylaw PDF not found: {path}"
        raise BylawTaxRatesError(msg)
    if max_pages < 1:
        msg = f"max_pages must be >= 1, got {max_pages}"
        raise BylawTaxRatesError(msg)

    matches: list[BylawTaxRates] = []
    cid_pages: list[int] = []

    try:
        page_iter = extract_pages(
            str(path),
            page_numbers=list(range(max_pages)),
            laparams=LAParams(),
        )
        for page_no, layout in enumerate(page_iter, start=1):
            fragments: list[_TextFragment] = []
            for element in layout:
                if isinstance(element, LTTextContainer):
                    for line in element:
                        if isinstance(line, LTTextLine):
                            text = _norm_ws(line.get_text())
                            if text:
                                fragments.append(_TextFragment(x0=line.x0, y0=line.y0, text=text))
            if not fragments:
                continue
            page_text = " ".join(frag.text for frag in fragments)
            if len(_CID_RE.findall(page_text)) >= 10:
                cid_pages.append(page_no)
            rows = _group_visual_rows(fragments)
            parsed = _parse_bylaw_page(rows, path=path, page_no=page_no)
            if parsed is not None:
                matches.append(parsed)
    except BylawTaxRatesError:
        raise
    except Exception as exc:
        msg = f"{path.name}: failed to read PDF: {exc}"
        raise BylawTaxRatesError(msg) from exc

    if not matches:
        cid_hint = (
            f" (CID-encoded/unreadable text on page(s) {cid_pages}; "
            "use a verified transcription CSV with second-place evidence or a text-layer bylaw PDF)"
            if cid_pages
            else " (scanned or non-bylaw PDF without readable Haushaltssatzung Hebesätze text)"
        )
        msg = f"{path.name}: no readable budget bylaw tax-rate page found in first {max_pages} pages{cid_hint}"
        raise BylawTaxRatesError(msg)

    if len(matches) > 1:
        pages_found = [m.page for m in matches]
        msg = (
            f"{path.name}: found multiple budget bylaw tax-rate pages ({pages_found}); "
            "refusing ambiguous document"
        )
        raise BylawTaxRatesError(msg)

    return matches[0]


def _parse_positive_int(raw: str, *, field: str, context: str) -> int:
    text = raw.strip()
    if not text.isascii() or not text.isdigit():
        msg = f"{context}: field {field!r} must be a positive integer, got {raw!r}"
        raise BylawTaxRatesError(msg)
    val = int(text)
    if val < 1:
        msg = f"{context}: field {field!r} must be >= 1, got {val}"
        raise BylawTaxRatesError(msg)
    return val


def read_bylaw_transcription(path: Path) -> tuple[TranscribedBylawTaxRates, ...]:
    """Read a dual-evidenced CSV transcription of scanned budget bylaw tax-rate pages.

    Every row must record both the scanned bylaw document (filename, SHA-256,
    byte size and 1-based page) and a second printed place as corroborating
    evidence (``evidence_document``, ``evidence_sha256``, ``evidence_page``),
    pointing to a distinct document or a distinct page.

    Raises:
        BylawTaxRatesError: If the CSV is missing, empty, lacks required
            columns, contains duplicate years, has invalid hashes/pages/rates,
            or omits valid second-place evidence.
    """
    if not path.is_file():
        msg = f"Bylaw transcription CSV not found: {path}"
        raise BylawTaxRatesError(msg)

    try:
        raw_text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        msg = f"{path.name}: failed to read transcription CSV: {exc}"
        raise BylawTaxRatesError(msg) from exc

    reader = csv.DictReader(raw_text.splitlines())
    if reader.fieldnames is None:
        msg = f"{path.name}: transcription CSV is empty"
        raise BylawTaxRatesError(msg)

    actual_cols = tuple(name.strip() for name in reader.fieldnames if name is not None)
    if actual_cols != _TRANSCRIPTION_REQUIRED_COLUMNS:
        msg = (
            f"{path.name}: unexpected columns {actual_cols}, "
            f"expected {_TRANSCRIPTION_REQUIRED_COLUMNS}"
        )
        raise BylawTaxRatesError(msg)

    rows: list[TranscribedBylawTaxRates] = []
    seen_years: set[int] = set()

    for line_no, raw_row in enumerate(reader, start=2):
        if raw_row is None or all(
            (val is None or not val.strip()) for val in raw_row.values() if isinstance(val, str)
        ):
            continue
        if None in raw_row:
            msg = f"{path.name}:{line_no}: unexpected extra columns in row"
            raise BylawTaxRatesError(msg)

        ctx = f"{path.name}:{line_no}"
        year_raw = (raw_row.get("year") or "").strip()
        if not year_raw.isascii() or not re.fullmatch(r"\d{4}", year_raw):
            msg = f"{ctx}: field 'year' must be a 4-digit year, got {year_raw!r}"
            raise BylawTaxRatesError(msg)
        fiscal_year = int(year_raw)
        if not (_MIN_FISCAL_YEAR <= fiscal_year <= _MAX_FISCAL_YEAR):
            msg = f"{ctx}: fiscal year {fiscal_year} out of range"
            raise BylawTaxRatesError(msg)
        if fiscal_year in seen_years:
            msg = f"{ctx}: duplicate fiscal year {fiscal_year}"
            raise BylawTaxRatesError(msg)
        seen_years.add(fiscal_year)

        ars = (raw_row.get("ars") or "").strip()
        if not ars.isascii() or not _ARS_RE.fullmatch(ars):
            msg = f"{ctx}: field 'ars' must be 12 ASCII digits, got {ars!r}"
            raise BylawTaxRatesError(msg)

        area_name = _norm_ws(raw_row.get("area_name") or "")
        if not area_name:
            msg = f"{ctx}: field 'area_name' must be non-empty"
            raise BylawTaxRatesError(msg)

        doc_filename = (raw_row.get("document_filename") or "").strip()
        if not doc_filename:
            msg = f"{ctx}: field 'document_filename' must be non-empty"
            raise BylawTaxRatesError(msg)

        doc_sha = (raw_row.get("document_sha256") or "").strip().lower()
        if not _SHA256_RE.fullmatch(doc_sha):
            msg = f"{ctx}: field 'document_sha256' must be 64 lower-case hex chars, got {doc_sha!r}"
            raise BylawTaxRatesError(msg)

        doc_bytes = _parse_positive_int(
            raw_row.get("document_bytes") or "", field="document_bytes", context=ctx
        )
        page = _parse_positive_int(raw_row.get("page") or "", field="page", context=ctx)

        ga_rate = _parse_rate_decimal(
            raw_row.get("property_tax_a_rate") or "", context=f"{ctx} property_tax_a_rate"
        )
        gb_rate = _parse_rate_decimal(
            raw_row.get("property_tax_b_rate") or "", context=f"{ctx} property_tax_b_rate"
        )
        gw_rate = _parse_rate_decimal(
            raw_row.get("trade_tax_rate") or "", context=f"{ctx} trade_tax_rate"
        )

        ev_doc = (raw_row.get("evidence_document") or "").strip()
        if not ev_doc:
            msg = f"{ctx}: field 'evidence_document' (second printed place) must be non-empty"
            raise BylawTaxRatesError(msg)

        ev_sha = (raw_row.get("evidence_sha256") or "").strip().lower()
        if not _SHA256_RE.fullmatch(ev_sha):
            msg = f"{ctx}: field 'evidence_sha256' must be 64 lower-case hex chars, got {ev_sha!r}"
            raise BylawTaxRatesError(msg)

        ev_page = _parse_positive_int(
            raw_row.get("evidence_page") or "", field="evidence_page", context=ctx
        )

        if (ev_sha, ev_page) == (doc_sha, page):
            msg = (
                f"{ctx}: second-place evidence ({ev_doc!r}, page {ev_page}) must point to a "
                "different document or page than the primary scanned bylaw"
            )
            raise BylawTaxRatesError(msg)

        rates = BylawTaxRates(
            fiscal_year=fiscal_year,
            area_name=area_name,
            page=page,
            property_tax_a_rate_pct=ga_rate,
            property_tax_b_rate_pct=gb_rate,
            trade_tax_rate_pct=gw_rate,
        )
        rows.append(
            TranscribedBylawTaxRates(
                fiscal_year=fiscal_year,
                ars=ars,
                document_filename=doc_filename,
                document_sha256=doc_sha,
                document_bytes=doc_bytes,
                page=page,
                evidence_document=ev_doc,
                evidence_sha256=ev_sha,
                evidence_page=ev_page,
                rates=rates,
            )
        )

    if not rows:
        msg = f"{path.name}: transcription CSV contains no data rows"
        raise BylawTaxRatesError(msg)

    rows.sort(key=lambda item: item.fiscal_year)
    return tuple(rows)
