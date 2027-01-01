"""Refuse an instance source that restates a catalogue file as if it were a new one.

One archive file has one checksum and one address, whoever declares it, and an
election must not be checked against the very file it was read from. A second
election on the same file (a report with several elections) stays allowed.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from pathlib import Path

from malenter.instance import field_error
from wahlen._sources_parse import ElectionDecl, ElectionSourceDecl


def refuse_restated_files(
    cat_elections: Mapping[str, ElectionDecl],
    slug: str,
    sources: Collection[ElectionSourceDecl],
    *,
    excluded_source_ids: Collection[str],
    path: Path,
    prefix: str,
) -> None:
    """Compare new ``sources`` of election ``slug`` with every catalogue entry on the same file.

    Raises:
        InstanceConfigError: If a shared file gets another checksum or address, or
            if the same election would read the same file (and member) twice.
    """
    for cat_slug, cat_decl in cat_elections.items():
        for shared in cat_decl.sources:
            for new in sources:
                if (new.archive, new.file) != (shared.archive, shared.file):
                    continue
                for field, old_value, new_value in (
                    ("sha256", shared.meta.sha256, new.meta.sha256),
                    ("official_url", shared.meta.official_url, new.meta.official_url),
                ):
                    if old_value != new_value:
                        raise field_error(
                            path,
                            f"{prefix}.{field}",
                            f"election {slug!r}: source {new.meta.id!r} restates catalogue file "
                            f"{new.file!r} (catalogue source {shared.meta.id!r}) with a different "
                            f"{field}; shared file facts cannot be overridden",
                        )
                if (
                    cat_slug == slug
                    and new.member == shared.member
                    and shared.meta.id not in excluded_source_ids
                ):
                    raise field_error(
                        path,
                        f"{prefix}.file",
                        f"election {slug!r}: source {new.meta.id!r} reads catalogue file "
                        f"{new.file!r} a second time (catalogue source {shared.meta.id!r}); "
                        "use [[source_addition]] to amend it",
                    )


__all__ = ["refuse_restated_files"]
