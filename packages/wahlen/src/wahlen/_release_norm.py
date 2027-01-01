"""Row normalisers for ``published.wahlen_*`` release CSV/Parquet exports."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from malenter.release import ReleaseError

_SHARE_QUANT = Decimal("0.000001")


def _opt_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value)
    return text if text != "" else None


def _opt_int(value: Any) -> int | None:
    return None if value is None else int(value)


def _opt_bool(value: Any) -> bool | None:
    return None if value is None else bool(value)


def _opt_date(value: Any) -> date | None:
    if value is None:
        return None
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def normalize_printed_share(value: Any) -> Decimal | None:
    """Normalise ``printed_share`` to ``numeric(9,6)`` within ``[0, 100]``."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise ReleaseError(f"printed_share must be numeric or null, got {value!r}")
    try:
        dec = value if isinstance(value, Decimal) else Decimal(str(value))
    except InvalidOperation as exc:
        raise ReleaseError(f"Invalid printed_share value: {value!r}") from exc
    if not dec.is_finite() or dec < 0 or dec > 100:
        raise ReleaseError(f"printed_share out of range [0, 100]: {value!r}")
    quantized = dec.quantize(_SHARE_QUANT)
    if quantized != dec:
        raise ReleaseError(f"printed_share {value!r} exceeds declared scale of numeric(9,6)")
    return quantized


def norm_election(r: Sequence[Any]) -> tuple[Any, ...]:
    return (
        str(r[0]).strip(),
        str(r[1]),
        str(r[2]),
        _opt_date(r[3]),
        int(r[4]),
        str(r[5]),
        str(r[6]),
        str(r[7]),
        str(r[8]),
        _opt_str(r[9]),
        str(r[10]),
        _opt_str(r[11]),
        _opt_str(r[12]),
        _opt_str(r[13]),
        _opt_str(r[14]),
        _opt_str(r[15]),
        _opt_str(r[16]),
    )


def norm_option(r: Sequence[Any]) -> tuple[Any, ...]:
    return (
        str(r[0]).strip(),
        str(r[1]),
        str(r[2]),
        int(r[3]),
        bool(r[4]),
        _opt_int(r[5]),
        _opt_str(r[6]),
        int(r[7]),
        str(r[8]),
        str(r[9]),
        _opt_str(r[10]),
        str(r[11]),
        _opt_str(r[12]),
        _opt_str(r[13]),
        _opt_str(r[14]),
        _opt_str(r[15]),
        _opt_str(r[16]),
    )


def norm_place(r: Sequence[Any]) -> tuple[Any, ...]:
    return (str(r[0]).strip(), str(r[1]), str(r[2]), str(r[3]), int(r[4]))


def norm_unit(r: Sequence[Any]) -> tuple[Any, ...]:
    return (
        str(r[0]).strip(),
        str(r[1]),
        str(r[2]),
        str(r[3]),
        int(r[4]),
        bool(r[5]),
        str(r[6]),
        _opt_str(r[7]),
        _opt_str(r[8]),
        _opt_str(r[9]),
        _opt_str(r[10]),
        _opt_bool(r[11]),
        _opt_str(r[12]),
        _opt_str(r[13]),
        _opt_str(r[14]),
        _opt_str(r[15]),
        str(r[16]),
    )


def norm_turnout(r: Sequence[Any]) -> tuple[Any, ...]:
    return (
        str(r[0]).strip(),
        str(r[1]),
        str(r[2]),
        str(r[3]),
        int(r[4]),
        *(_opt_int(v) for v in r[5:16]),
    )


def norm_vote(r: Sequence[Any]) -> tuple[Any, ...]:
    return (
        str(r[0]).strip(),
        str(r[1]),
        str(r[2]),
        str(r[3]),
        int(r[4]),
        int(r[5]),
        _opt_int(r[6]),
        normalize_printed_share(r[7]),
        _opt_str(r[8]),
    )


def norm_seat(r: Sequence[Any]) -> tuple[Any, ...]:
    return (
        str(r[0]).strip(),
        str(r[1]),
        str(r[2]),
        int(r[3]),
        int(r[4]),
        _opt_str(r[5]),
        *(_opt_int(v) for v in r[6:12]),
        _opt_str(r[12]),
    )


def norm_gap(r: Sequence[Any]) -> tuple[Any, ...]:
    return (
        str(r[0]).strip(),
        int(r[1]),
        str(r[2]),
        _opt_date(r[3]),
        _opt_date(r[4]),
        str(r[5]),
        str(r[6]),
        str(r[7]),
        _opt_str(r[8]),
    )


def norm_date(r: Sequence[Any]) -> tuple[Any, ...]:
    return (
        str(r[0]).strip(),
        int(r[1]),
        str(r[2]),
        str(r[3]),
        str(r[4]),
        str(r[5]),
        int(r[6]),
        str(r[7]),
        str(r[8]),
        _opt_date(r[9]),
        _opt_date(r[10]),
        _opt_str(r[11]),
        _opt_str(r[12]),
        str(r[13]),
        _opt_date(r[14]),
    )


def norm_council(r: Sequence[Any]) -> tuple[Any, ...]:
    return (
        str(r[0]).strip(),
        int(r[1]),
        str(r[2]),
        _opt_date(r[3]),
        str(r[4]),
        _opt_str(r[5]),
        str(r[6]),
        _opt_str(r[7]),
        _opt_str(r[8]),
        _opt_date(r[9]),
        _opt_str(r[10]),
        _opt_str(r[11]),
        str(r[12]),
    )


def norm_source(r: Sequence[Any]) -> tuple[Any, ...]:
    return (
        str(r[0]).strip(),
        str(r[1]),
        str(r[2]),
        str(r[3]),
        str(r[4]),
        str(r[5]),
        str(r[6]),
        str(r[7]),
        str(r[8]).strip(),
        _opt_date(r[9]),
        _opt_str(r[10]),
        str(r[11]),
        str(r[12]),
        str(r[13]),
        int(r[14]),
        _opt_str(r[15]),
        _opt_str(r[16]),
    )


def norm_check(r: Sequence[Any]) -> tuple[Any, ...]:
    return (
        str(r[0]).strip(),
        str(r[1]),
        str(r[2]),
        str(r[3]),
        _opt_bool(r[4]),
        str(r[5]),
        bool(r[6]),
        _opt_str(r[7]),
        _opt_str(r[8]),
    )


def norm_reference_turnout(r: Sequence[Any]) -> tuple[Any, ...]:
    return (
        str(r[0]),
        str(r[1]),
        str(r[2]),
        str(r[3]),
        str(r[4]),
        str(r[5]),
        int(r[6]),
        str(r[7]),
        int(r[8]),
        *(_opt_int(v) for v in r[9:15]),
        str(r[15]),
        str(r[16]).strip(),
        _opt_str(r[17]),
        _opt_str(r[18]),
    )


def norm_reference(r: Sequence[Any]) -> tuple[Any, ...]:
    return (
        str(r[0]),
        str(r[1]),
        str(r[2]),
        int(r[3]),
        str(r[4]),
        int(r[5]),
        _opt_str(r[6]),
        _opt_str(r[7]),
        str(r[8]),
        _opt_int(r[9]),
    )


def norm_direct_vote(r: Sequence[Any]) -> tuple[Any, ...]:
    return (
        str(r[0]).strip(),
        int(r[1]),
        str(r[2]),
        _opt_str(r[3]),
        int(r[4]),
        _opt_date(r[5]),
        str(r[6]),
        str(r[7]),
        _opt_str(r[8]),
        _opt_str(r[9]),
        str(r[10]),
        _opt_str(r[11]),
        _opt_str(r[12]),
        _opt_str(r[13]),
        _opt_str(r[14]),
        _opt_str(r[15]),
        _opt_date(r[16]),
    )


def norm_direct_vote_option(r: Sequence[Any]) -> tuple[Any, ...]:
    return (
        str(r[0]).strip(),
        int(r[1]),
        int(r[2]),
        str(r[3]),
        str(r[4]),
        str(r[5]),
        str(r[6]),
    )


def norm_direct_vote_result(r: Sequence[Any]) -> tuple[Any, ...]:
    return (
        str(r[0]).strip(),
        int(r[1]),
        int(r[2]),
        str(r[3]),
        str(r[4]),
        str(r[5]),
        _opt_int(r[6]),
        _opt_int(r[7]),
        _opt_int(r[8]),
        _opt_int(r[9]),
        str(r[10]),
        str(r[11]),
        str(r[12]),
        str(r[13]),
    )


def norm_direct_vote_count(r: Sequence[Any]) -> tuple[Any, ...]:
    return (str(r[0]).strip(), int(r[1]), int(r[2]), int(r[3]), _opt_int(r[4]))


def norm_direct_vote_rule(r: Sequence[Any]) -> tuple[Any, ...]:
    return (
        str(r[0]).strip(),
        int(r[1]),
        int(r[2]),
        str(r[3]),
        str(r[4]),
        str(r[5]),
        str(r[6]),
        str(r[7]),
        str(r[8]),
        str(r[9]),
        str(r[10]),
        _opt_date(r[11]),
        _opt_date(r[12]),
    )


def norm_council_earlier(r: Sequence[Any]) -> tuple[Any, ...]:
    return (
        str(r[0]).strip(),
        str(r[1]),
        _opt_date(r[2]),
        int(r[3]),
        _opt_int(r[4]),
        int(r[5]),
        str(r[6]),
        _opt_str(r[7]),
        int(r[8]),
        _opt_int(r[9]),
        _opt_int(r[10]),
        _opt_int(r[11]),
        str(r[12]),
    )


def norm_council_change(r: Sequence[Any]) -> tuple[Any, ...]:
    return (
        str(r[0]).strip(),
        int(r[1]),
        str(r[2]),
        _opt_date(r[3]),
        str(r[4]),
        _opt_str(r[5]),
        _opt_str(r[6]),
        _opt_str(r[7]),
    )


def norm_council_elsewhere(r: Sequence[Any]) -> tuple[Any, ...]:
    return (str(r[0]).strip(), str(r[1]), str(r[2]), str(r[3]), str(r[4]))


def norm_election_note(r: Sequence[Any]) -> tuple[Any, ...]:
    return (str(r[0]).strip(), str(r[1]), int(r[2]), str(r[3]), str(r[4]), _opt_str(r[5]))
