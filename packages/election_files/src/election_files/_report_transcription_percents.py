"""Printed-percentage verification for printed-report transcriptions.

Shared by vote rows and higher-area reference tables via
:mod:`election_files._report_transcription_checks`. Knows no municipality,
state, year, or party.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from fractions import Fraction
from typing import Any

from election_files.reading import ElectionFileError, ReadingNote

_PERCENT_RE = re.compile(r"^[0-9]+(?:[.,][0-9]+)?$")


def _round_percent_half_up(numerator: int, denominator: int, decimals: int) -> Decimal:
    """Compute ``numerator * 100 / denominator`` rounded once, half-up, to ``decimals``."""
    frac = Fraction(numerator * 100, denominator)
    scale = 10**decimals
    scaled = frac * scale
    whole, rem = divmod(scaled.numerator, scaled.denominator)
    if 2 * rem >= scaled.denominator:
        whole += 1
    quant = Decimal(1) if decimals == 0 else Decimal(f"1e-{decimals}")
    return (Decimal(whole) / Decimal(scale)).quantize(quant, rounding=ROUND_HALF_UP)


def verify_printed_percents(
    printed_percents: Any,
    *,
    prints_percents: bool,
    percents_reason: str | None = None,
    prints_turnout_percent: bool = True,
    turnout_percent_reason: str | None = None,
    is_postal_row: bool = False,
    counts: Mapping[str, int | None],
    role_by_col: Mapping[str, str],
    col_by_role: Mapping[str, str] | None = None,
    missing: Mapping[str, str] | None = None,
    entitled: int | None,
    voters: int | None,
    valid: int | None,
    source_ref: str,
    notes: list[ReadingNote] | None,
    ctx: str,
) -> None:
    """Verify every printed percentage, required turnout %, and >= 0.1 % option shares."""
    if not prints_percents:
        if turnout_percent_reason is not None:
            raise ElectionFileError(
                f"{ctx}: turnout_percent_reason cannot be set when prints_percents is false"
            )
        if printed_percents not in (None, {}):
            raise ElectionFileError(
                f"{ctx}.printed_percents: must be empty when prints_percents is false"
            )
        if not percents_reason:
            raise ElectionFileError(
                f"{ctx}: prints_percents=false requires a non-empty percents_reason"
            )
        if notes is not None:
            notes.append(
                ReadingNote(
                    code="no_printed_percents",
                    message=(
                        f"Table prints no percentages ({percents_reason}); figures without a "
                        "column sum (such as entitled voters) are unchecked by row percentages."
                    ),
                    source_ref=source_ref,
                )
            )
        return

    if percents_reason is not None:
        raise ElectionFileError(f"{ctx}: percents_reason requires prints_percents=false")
    if printed_percents is None:
        raise ElectionFileError(
            f"{ctx}.printed_percents: required unless prints_percents is explicitly false"
        )
    if not isinstance(printed_percents, Mapping):
        raise ElectionFileError(f"{ctx}.printed_percents: expected a JSON object")
    pct_map = printed_percents
    if not pct_map:
        raise ElectionFileError(
            f"{ctx}.printed_percents: must not be empty unless prints_percents is explicitly false"
        )
    for col, raw_pct in pct_map.items():
        if col not in role_by_col:
            raise ElectionFileError(f"{ctx}.printed_percents: column {col!r} is not in headings")
        if not isinstance(raw_pct, str) or not _PERCENT_RE.fullmatch(raw_pct.strip()):
            raise ElectionFileError(
                f"{ctx}.printed_percents[{col!r}]: invalid printed percentage {raw_pct!r}"
            )
        norm = raw_pct.strip().replace(",", ".")
        decimals = len(norm.split(".", 1)[1]) if "." in norm else 0
        try:
            expected_dec = Decimal(norm)
        except InvalidOperation as exc:
            raise ElectionFileError(
                f"{ctx}.printed_percents[{col!r}]: cannot parse {raw_pct!r}"
            ) from exc

        num = counts.get(col)
        if num is None:
            raise ElectionFileError(
                f"{ctx}.printed_percents[{col!r}]: percentage {raw_pct!r} printed for null count"
            )
        role = role_by_col[col]
        if role in ("entitled_without_card", "entitled_with_card", "entitled_added", "voters"):
            den = entitled
            den_role = "entitled"
        elif role in (
            "voters_without_card",
            "voters_with_card",
            "voters_ballot_box_with_card",
            "voters_postal",
            "invalid",
            "valid",
        ):
            den = voters
            den_role = "voters"
        elif role == "option":
            den = valid
            den_role = "valid"
        else:
            raise ElectionFileError(
                f"{ctx}.printed_percents[{col!r}]: cannot verify percentage for role {role!r}"
            )
        if den is None:
            den_col = col_by_role.get(den_role) if col_by_role is not None else None
            if den_col is not None and missing is not None and den_col in missing:
                if notes is not None:
                    notes.append(
                        ReadingNote(
                            code="source_remark",
                            message=(
                                f"Printed percentage {col!r} ({raw_pct}%) unchecked because "
                                f"denominator {den_col!r} is missing."
                            ),
                            source_ref=source_ref,
                        )
                    )
                continue
        if den is None or den <= 0:
            raise ElectionFileError(
                f"{ctx}.printed_percents[{col!r}]: missing or zero denominator for {raw_pct!r}"
            )
        computed = _round_percent_half_up(num, den, decimals)
        if computed != expected_dec:
            raise ElectionFileError(
                f"{ctx}.printed_percents[{col!r}]: printed {raw_pct!r} != computed {computed} "
                f"({num}/{den} at {decimals} decimal(s))"
            )

    voters_col = next((col for col, role in role_by_col.items() if role == "voters"), None)
    if not prints_turnout_percent:
        if voters_col is not None and voters_col in pct_map:
            raise ElectionFileError(
                f"{ctx}.printed_percents: turnout percentage {voters_col!r} present while "
                "prints_turnout_percent is false"
            )
        if not turnout_percent_reason:
            raise ElectionFileError(
                f"{ctx}: prints_turnout_percent=false requires a non-empty turnout_percent_reason"
            )
    else:
        if turnout_percent_reason is not None:
            raise ElectionFileError(
                f"{ctx}: turnout_percent_reason requires prints_turnout_percent=false"
            )
        if (
            not is_postal_row
            and voters_col is not None
            and entitled is not None
            and entitled > 0
            and voters is not None
            and voters_col not in pct_map
        ):
            raise ElectionFileError(
                f"{ctx}.printed_percents: missing printed turnout percentage for {voters_col!r} "
                f"({voters}/{entitled})"
            )

    if valid is not None and valid > 0:
        for col, role in role_by_col.items():
            if role != "option":
                continue
            val = counts.get(col)
            if val is not None and 2000 * val >= valid and col not in pct_map:
                raise ElectionFileError(
                    f"{ctx}.printed_percents: missing printed percentage for option {col!r} "
                    f"({val}/{valid})"
                )
