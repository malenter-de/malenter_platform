"""Shared validated JSON writer and omitted-coming notice for frozen ``wahlen`` answers.

Called by both :func:`wahlen.freeze.freeze_instance` (archive freeze) and
:func:`wahlen.db_read.freeze_from_db` (database freeze) so both paths share
exact output validation, pruning and stderr reporting.
"""

from __future__ import annotations

import sys
from pathlib import Path

from malenter.freeze import (
    load_contract_validator,
    resolve_default_spec,
    write_frozen_answers,
)
from wahlen.answers import (
    _ELECTION_KIND_ORDER,
    DEFAULT_SPEC_PATH,
    PRUNE_SUBDIR,
    PreparedWahlenData,
    build_frozen_answers,
)
from wahlen.answers_records import (
    format_omitted_coming_notice,
    release_date_from_meta,
    split_coming_elections,
)
from wahlen.votes import DirectVotesConfig


def freeze_prepared_data(
    data: PreparedWahlenData,
    out_dir: Path,
    *,
    spec_path: Path | None = None,
    votes: DirectVotesConfig | None = None,
) -> list[Path]:
    """Validate and write all frozen JSON answers for ``data`` into ``out_dir``."""
    effective_spec = resolve_default_spec(spec_path, DEFAULT_SPEC_PATH)
    validator = load_contract_validator(effective_spec)
    answers = build_frozen_answers(data, votes=votes)
    written = write_frozen_answers(
        answers,
        out_dir,
        validator=validator,
        prune_subdir=PRUNE_SUBDIR,
    )
    if data.coming is not None:
        as_of = release_date_from_meta(data.release)
        _, omitted = split_coming_elections(data.coming, as_of, kind_order=_ELECTION_KIND_ORDER)
        if omitted:
            print(format_omitted_coming_notice(omitted, as_of), file=sys.stderr)
    return written


__all__ = ["freeze_prepared_data"]
