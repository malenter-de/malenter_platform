"""Verification helpers (row sums, column sums, shares) for PDF election tables."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from election_files.local_common import (
    LocalReaderLimits,
    check_share,
    is_ballot_box_name,
    is_municipality_part_name,
    parse_german_share,
    pure_status_from_text,
    refusal,
)
from election_files.reading import ReadingNote

if TYPE_CHECKING:
    from election_files.pdf_columns import PdfColumn


@dataclass
class ParsedPdfRow:
    """One parsed numeric data or total row from a PDF election table."""

    is_total: bool
    source_ref: str
    number: str
    name: str
    ints: dict[int, int]
    inline_shares: dict[int, str]
    paired_shares: dict[int, str]
    paired_share_ref: str | None = None


def join_stacked_status_lines(lines: list[tuple[str, str, float]]) -> list[tuple[str, str]]:
    """Join consecutive lines directly below each other (<= 22 pt) when they form a pure status."""
    out: list[tuple[str, str]] = []
    i = 0
    while i < len(lines):
        ref1, txt1, y1 = lines[i]
        if i + 1 < len(lines):
            _ref2, txt2, y2 = lines[i + 1]
            combined = f"{txt1} {txt2}".strip()
            if 0.0 < y1 - y2 <= 22.0 and pure_status_from_text(combined) != "unstated":
                out.append((ref1, combined))
                i += 2
                continue
        out.append((ref1, txt1))
        i += 1
    return out


def promote_unnumbered_sum_row(
    data_rows: list[ParsedPdfRow],
    columns: tuple[PdfColumn, ...],
) -> ParsedPdfRow | None:
    """Promote an unnumbered last row whose counts equal the column sums of rows above."""
    if len(data_rows) < 2:
        return None
    last = data_rows[-1]
    if last.number or is_municipality_part_name(last.name) or is_ballot_box_name(last.name):
        return None
    above = data_rows[:-1]
    count_cols = [
        c
        for c in columns
        if c.role not in ("number", "name", "turnout_share") and c.index in last.ints
    ]
    if len(count_cols) < 2:
        return None
    if all(
        last.ints[c.index] == sum(r.ints.get(c.index, 0) for r in above) for c in count_cols
    ) and any(last.ints[c.index] > 0 for c in count_cols):
        data_rows.pop()
        return ParsedPdfRow(
            is_total=True,
            source_ref=last.source_ref,
            number="",
            name=last.name,
            ints=last.ints,
            inline_shares=last.inline_shares,
            paired_shares=last.paired_shares,
            paired_share_ref=last.paired_share_ref,
        )
    return None


def check_pdf_row_identities(
    row: ParsedPdfRow,
    role_to_col: dict[str, int],
    option_cols: list[PdfColumn],
    *,
    filename: str,
) -> None:
    """Verify per-row turnout and option-vote sum identities."""
    voters_idx = role_to_col.get("voters")
    invalid_idx = role_to_col.get("invalid")
    valid_idx = role_to_col.get("valid")
    voters = row.ints.get(voters_idx) if voters_idx is not None else None
    invalid = row.ints.get(invalid_idx) if invalid_idx is not None else None
    valid = row.ints.get(valid_idx) if valid_idx is not None else None

    if (
        voters is not None
        and invalid is not None
        and valid is not None
        and invalid + valid != voters
    ):
        raise refusal(
            "column_sum_mismatch",
            row.source_ref,
            f"invalid ({invalid}) + valid ({valid}) != voters ({voters}) in {filename}",
        )
    if valid is not None and option_cols:
        opt_sum = sum(row.ints.get(c.index, 0) for c in option_cols)
        if opt_sum != valid:
            raise refusal(
                "column_sum_mismatch",
                row.source_ref,
                f"sum of option votes ({opt_sum}) != valid votes ({valid})",
            )


def verify_pdf_column_sums(
    data_rows: list[ParsedPdfRow],
    total_row: ParsedPdfRow,
    columns: tuple[PdfColumn, ...],
) -> None:
    """Verify every populated numeric column sums across ``data_rows`` to ``total_row``."""
    for col in columns:
        if col.role in ("number", "name", "turnout_share"):
            continue
        has_data = any(col.index in r.ints for r in data_rows)
        if col.index not in total_row.ints:
            if has_data:
                raise refusal(
                    "missing_total_cell",
                    total_row.source_ref,
                    f"printed total row is missing value for column {col.heading!r}",
                )
            continue
        expected = total_row.ints[col.index]
        actual = sum(r.ints.get(col.index, 0) for r in data_rows)
        if actual != expected:
            raise refusal(
                "column_sum_mismatch",
                total_row.source_ref,
                f"column {col.heading!r} sums to {actual}, printed total is {expected}",
            )


def verify_pdf_row_shares(
    rows: list[ParsedPdfRow],
    columns: tuple[PdfColumn, ...],
    role_to_col: dict[str, int],
    notes: list[ReadingNote],
) -> None:
    """Recompute and compare every printed share; note any mismatch or uncomputable share."""
    max_dp = 0
    for row in rows:
        for raw_sh in (*row.inline_shares.values(), *row.paired_shares.values()):
            _, dp = parse_german_share(raw_sh, place=row.paired_share_ref or row.source_ref)
            if dp > max_dp:
                max_dp = dp

    ent_idx = role_to_col.get("entitled")
    vot_idx = role_to_col.get("voters")
    val_idx = role_to_col.get("valid")

    for row in rows:
        entitled = row.ints.get(ent_idx) if ent_idx is not None else None
        voters = row.ints.get(vot_idx) if vot_idx is not None else None
        valid = row.ints.get(val_idx) if val_idx is not None else None
        row_label = row.name or row.number or "Gesamt"

        for c_idx, raw_sh in row.inline_shares.items():
            col = columns[c_idx]
            if col.role == "turnout_share" and entitled and entitled > 0 and voters is not None:
                mismatch = check_share(
                    raw_sh,
                    numerator=voters,
                    denominator=entitled,
                    decimal_places=max_dp,
                    label=f"{row_label} ({col.heading})",
                    source_ref=row.source_ref,
                )
                if mismatch is not None:
                    notes.append(mismatch)
            else:
                notes.append(
                    ReadingNote(
                        code="source_remark",
                        message=(
                            f"Unchecked printed share ({row_label} / {col.heading}): "
                            f"{raw_sh!r} (entitled={entitled}, voters={voters})"
                        ),
                        source_ref=row.source_ref,
                    )
                )

        share_ref = row.paired_share_ref or row.source_ref
        for c_idx, raw_sh in row.paired_shares.items():
            col = columns[c_idx]
            col_label = col.option_name or col.heading
            num = row.ints.get(c_idx)
            if num is None:
                notes.append(
                    ReadingNote(
                        code="source_remark",
                        message=(
                            f"Unchecked printed share ({row_label} / {col_label}): "
                            f"{raw_sh!r} (count cell is empty)"
                        ),
                        source_ref=share_ref,
                    )
                )
                continue
            den: int | None = None
            if col.role in (
                "entitled",
                "entitled_without_card",
                "entitled_with_card",
                "entitled_added",
                "voters",
            ):
                den = entitled
            elif col.role in (
                "voters_without_card_plus_postal",
                "voters_without_card",
                "voters_ballot_box_with_card",
                "voters_postal",
                "invalid",
                "valid",
            ):
                den = voters
            elif col.role == "option":
                den = valid
            if den is not None and den > 0:
                mismatch = check_share(
                    raw_sh,
                    numerator=num,
                    denominator=den,
                    decimal_places=max_dp,
                    label=f"{row_label} ({col_label})",
                    source_ref=share_ref,
                )
                if mismatch is not None:
                    notes.append(mismatch)
            else:
                notes.append(
                    ReadingNote(
                        code="source_remark",
                        message=(
                            f"Unchecked printed share ({row_label} / {col_label}): "
                            f"{raw_sh!r} (denominator unavailable)"
                        ),
                        source_ref=share_ref,
                    )
                )


# ---------------------------------------------------------------------------
# PDF colour conversion, spatial cover/contrast check, and line grouping
# ---------------------------------------------------------------------------

PdfRgb = tuple[float, float, float]
PdfFillBox = tuple[int, float, float, float, float, PdfRgb | None]


def pdf_device_color_to_rgb(color: object, cs_name: str) -> PdfRgb:
    """Convert a DeviceGray/DeviceRGB/DeviceCMYK pdfminer colour value into ``(r, g, b)``."""
    if color is None:
        return (0.0, 0.0, 0.0)
    vals = (
        [float(color)]
        if isinstance(color, (int, float))
        else [float(v) for v in color]
        if isinstance(color, (tuple, list)) and all(isinstance(v, (int, float)) for v in color)
        else []
    )
    clamped = [max(0.0, min(1.0, v)) for v in vals]
    if not clamped:
        return (0.0, 0.0, 0.0)
    if cs_name == "DeviceGray" or len(clamped) == 1:
        g = clamped[0]
        return (g, g, g)
    if cs_name == "DeviceRGB" or len(clamped) == 3:
        return (clamped[0], clamped[1], clamped[2])
    if cs_name == "DeviceCMYK" and len(clamped) == 4:
        c, m, y, k = clamped
        return ((1.0 - c) * (1.0 - k), (1.0 - m) * (1.0 - k), (1.0 - y) * (1.0 - k))
    return (0.0, 0.0, 0.0)


def check_pdf_visible_chars(
    raw_chars: list[tuple[int, object, str]],
    filled_shapes: list[PdfFillBox],
    unsupported_gs: str | None,
    *,
    filename: str,
    page: int,
) -> list[object]:
    """Check cover/contrast using 20-pt spatial Y-bucketing; refuse covered or same-colour text."""
    y_buckets: dict[int, list[PdfFillBox]] = {}
    tall_fills: list[PdfFillBox] = []
    for box in filled_shapes:
        _ord, _x0, _x1, ry0, ry1, _rgb = box
        if ry1 - ry0 > 200.0:
            tall_fills.append(box)
        else:
            b0, b1 = int(ry0 // 20.0), int(ry1 // 20.0)
            for b in range(b0, b1 + 1):
                y_buckets.setdefault(b, []).append(box)

    visible: list[object] = []
    char_bgs: list[tuple[object, str, PdfRgb]] = []
    for order, ch, ncs in raw_chars:
        size = float(getattr(ch, "size", 0.0))
        width = float(getattr(ch, "width", 0.0))
        height = float(getattr(ch, "height", 0.0))
        if size <= 0.1 or width <= 0.0 or height <= 0.0:
            continue
        x0, x1 = float(getattr(ch, "x0", 0.0)), float(getattr(ch, "x1", 0.0))
        y0, y1 = float(getattr(ch, "y0", 0.0)), float(getattr(ch, "y1", 0.0))
        cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        bg_rgb: PdfRgb = (1.0, 1.0, 1.0)
        bg_order = -1
        for group in (tall_fills, y_buckets.get(int(cy // 20.0), ())):
            for r_ord, rx0, rx1, ry0, ry1, r_rgb in group:
                if not (rx0 <= cx <= rx1 and ry0 <= cy <= ry1):
                    continue
                if r_ord > order:
                    raise refusal(
                        "covered_text",
                        f"{filename}:page {page}:y={y0:.1f}",
                        "PDF text is overlapped by a later painted fill, stroke or image",
                    )
                if r_ord > bg_order and r_rgb is not None:
                    bg_order = r_ord
                    bg_rgb = r_rgb
        visible.append(ch)
        char_bgs.append((ch, ncs, bg_rgb))

    if unsupported_gs is not None:
        raise refusal("unsupported_graphics_state", f"{filename}:page {page}", unsupported_gs)

    for ch, ncs, bg_rgb in char_bgs:
        y0 = float(getattr(ch, "y0", 0.0))
        raw_fill = getattr(getattr(ch, "graphicstate", None), "ncolor", None)
        ink_rgb = pdf_device_color_to_rgb(raw_fill, ncs)
        if min(ink_rgb) >= 0.95 or max(abs(ink_rgb[i] - bg_rgb[i]) for i in range(3)) < 0.08:
            raise refusal(
                "unsupported_text_color",
                f"{filename}:page {page}:y={y0:.1f}",
                "PDF text colour is white or matches background fill",
            )
    return visible


_PDF_MAGIC = b"%PDF-"


@dataclass(frozen=True)
class PdfWord:
    """One contiguous word on a PDF page with exact bounding coordinates."""

    text: str
    x0: float
    x1: float
    y0: float
    y1: float


@dataclass(frozen=True)
class PdfLine:
    """One visual horizontal line of words on a PDF page."""

    page: int
    y0: float
    y1: float
    words: tuple[PdfWord, ...]

    @property
    def text(self) -> str:
        """Join all word texts on this line with single spaces."""
        return " ".join(w.text for w in self.words)


@dataclass(frozen=True)
class PdfShadedBand:
    """A wide filled horizontal rectangle (such as a zebra-shaded table row)."""

    x0: float
    x1: float
    y0: float
    y1: float


@dataclass(frozen=True)
class PdfPageGeometry:
    """Extracted visible geometry of a single PDF page."""

    page: int
    width: float
    height: float
    lines: tuple[PdfLine, ...]
    vlines: tuple[float, ...]
    shaded_bands: tuple[PdfShadedBand, ...]


@dataclass(frozen=True)
class ExtractedPdf:
    """SHA-256 digest and page geometry for a PDF file."""

    sha256: str
    pages: tuple[PdfPageGeometry, ...]


def is_pdf_bytes(raw: bytes) -> bool:
    """Return True when ``raw`` starts with the PDF magic header."""
    return raw.startswith(_PDF_MAGIC)


def cluster_coords(values: list[float], *, tol: float = 1.5) -> tuple[float, ...]:
    """Cluster nearby 1D coordinates within ``tol`` points into sorted means."""
    if not values:
        return ()
    ordered = sorted(values)
    clusters: list[list[float]] = [[ordered[0]]]
    for val in ordered[1:]:
        if val - clusters[-1][-1] <= tol:
            clusters[-1].append(val)
        else:
            clusters.append([val])
    return tuple(sum(c) / len(c) for c in clusters)


def group_chars_into_lines(
    chars: Sequence[Any],
    *,
    page: int,
    filename: str,
    limits: LocalReaderLimits,
    total_rows: int,
) -> tuple[list[PdfLine], int]:
    """Cluster visible chars by baseline and split words using font-scaled spacing."""
    row_buckets: list[tuple[float, list[Any]]] = []
    for ch in sorted(
        chars, key=lambda c: (-round(float(getattr(c, "y0", 0.0)), 1), float(getattr(c, "x0", 0.0)))
    ):
        cy0 = float(getattr(ch, "y0", 0.0))
        for ref_y, bucket in row_buckets:
            if abs(ref_y - cy0) <= 2.5:
                bucket.append(ch)
                break
        else:
            if total_rows + len(row_buckets) >= limits.max_rows:
                raise refusal(
                    "row_limit",
                    f"{filename}:page {page}",
                    f"PDF visual row count exceeds limit {limits.max_rows}",
                )
            row_buckets.append((cy0, [ch]))

    lines: list[PdfLine] = []
    for _ref_y, bucket in row_buckets:
        bucket.sort(key=lambda c: float(getattr(c, "x0", 0.0)))
        groups: list[list[Any]] = []
        for ch in bucket:
            if not groups:
                groups.append([ch])
                continue
            prev = groups[-1][-1]
            gap = float(getattr(ch, "x0", 0.0)) - float(getattr(prev, "x1", 0.0))
            thresh = max(
                1.2, min(float(getattr(prev, "size", 0.0)), float(getattr(ch, "size", 0.0))) * 0.24
            )
            if gap > thresh:
                groups.append([ch])
            else:
                groups[-1].append(ch)
        words = tuple(
            PdfWord(
                text="".join(str(c.get_text()) for c in grp),
                x0=min(float(getattr(c, "x0", 0.0)) for c in grp),
                x1=max(float(getattr(c, "x1", 0.0)) for c in grp),
                y0=min(float(getattr(c, "y0", 0.0)) for c in grp),
                y1=max(float(getattr(c, "y1", 0.0)) for c in grp),
            )
            for grp in groups
        )
        line_text = " ".join(w.text for w in words)
        if len(line_text) > limits.max_line_chars:
            raise refusal(
                "line_length_limit",
                f"{filename}:page {page}:y={words[0].y0:.1f}",
                f"PDF line length {len(line_text)} exceeds limit {limits.max_line_chars}",
            )
        lines.append(
            PdfLine(
                page=page, y0=min(w.y0 for w in words), y1=max(w.y1 for w in words), words=words
            )
        )
    return lines, total_rows + len(lines)
