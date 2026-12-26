"""Verification helpers (row sums, column sums, shares) for PDF election tables."""

from __future__ import annotations

from dataclasses import dataclass

from election_files.local_common import (
    check_share,
    is_ballot_box_name,
    is_municipality_part_name,
    parse_german_share,
    pure_status_from_text,
    refusal,
)
from election_files.pdf_columns import PdfColumn
from election_files.reading import ReadingNote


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
