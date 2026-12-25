"""Find a release's documents in the archive, read them and run every check."""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from haushalt.instance import Amend, Assign, HoldBack, InstanceConfig, ZeroTable, load_corrections
from haushalt.proof.checker import Checker
from haushalt.proof.explanations import load_explanations
from haushalt.proof.outcome import Outcome
from haushalt.proof.prose import Statute, find_overviews, find_statutes
from haushalt.proof.release import (
    ACCOUNTS_KIND,
    SUPPLEMENT_KIND,
    Release,
    load_release,
)
from haushalt.proof.tables import find_tables
from haushalt.proof.text import pdf_pages

# A statute stands in the first pages, of its plan or of a file of its own.
_STATUTE_PAGES = 10
_WORKERS = 8


class ProofError(ValueError):
    """Raised when the proof cannot run at all."""


def archive_files(archive: Path) -> dict[str, Path]:
    """Return ``sha256 -> path`` of every PDF below ``archive``."""
    return {
        hashlib.sha256(path.read_bytes()).hexdigest(): path
        for path in sorted(archive.rglob("*.pdf"))
    }


def _expected(release: Release) -> Iterable[tuple[int, str]]:
    for document in release.documents:
        year = document.plan_year
        if document.kind == ACCOUNTS_KIND:
            yield from ((year, f"accounts {name}") for name in ("result", "financial"))
        elif document.kind == SUPPLEMENT_KIND:
            yield (year, "supplement result")
            yield from ((year, f"supplement leaf sums {name}") for name in ("result", "financial"))
        else:
            yield (year, "result plan")
            yield (year, "financial plan")
            yield (year, "statute")
            yield from (
                (year, f"{check} {name}")
                for check in ("leaf sums", "overview")
                for name in ("result", "financial")
            )


def run_proof(
    release_folder: Path, archive: Path, instance: InstanceConfig, where: Path
) -> Outcome:
    """Compare one release folder with the archived documents it was read from.

    Args:
        release_folder: Folder with ``documents.csv``, ``units.csv`` and ``amounts.csv``.
        archive: Folder holding the archived PDFs, searched by SHA-256.
        instance: The instance's configuration.
        where: The instance directory with ``corrections.toml`` and ``proof.toml``.

    Raises:
        ProofError: If a released document is not in the archive.
    """
    release = load_release(release_folder, profile=instance.profile)
    if (
        any(doc.kind == SUPPLEMENT_KIND for doc in release.documents)
        and not release.has_dropped_list
    ):
        raise ProofError(
            "release has a supplementary budget but no frozen api/ unit answers; "
            "run haushalt.freeze into <release>/api before haushalt.proof"
        )
    corrections = load_corrections(where, instance=instance)
    checker = Checker(
        release,
        [c for c in corrections if isinstance(c, Amend)],
        load_explanations(where / "proof.toml"),
        instance.root_levels,
        profile=instance.profile,
        assigns=[c for c in corrections if isinstance(c, Assign)],
        zero_tables=[c for c in corrections if isinstance(c, ZeroTable)],
        key_levels=instance.framework.key_levels,
    )
    files = archive_files(archive)
    absent = [doc.title for doc in release.documents if doc.sha256 not in files]
    if absent:
        raise ProofError(f"not in the archive (by SHA-256): {', '.join(absent)}")
    released = {doc.sha256 for doc in release.documents}
    others = [path for digest, path in files.items() if digest not in released]
    exceptions = instance.intake_exceptions
    with ThreadPoolExecutor(_WORKERS) as pool:
        texts = pool.map(
            lambda path: pdf_pages(path, intake_exceptions=exceptions),
            [files[doc.sha256] for doc in release.documents],
        )
        openings = pool.map(
            lambda path: pdf_pages(path, 1, _STATUTE_PAGES, intake_exceptions=exceptions),
            others,
        )
        documents = list(zip(release.documents, texts, strict=True))
        statutes: list[tuple[Statute, str]] = [
            (statute, path.name)
            for path, pages in zip(others, openings, strict=True)
            for statute in find_statutes(pages)
        ]

    years = {doc.plan_year for doc in release.documents if doc.kind != ACCOUNTS_KIND}
    # Whole plans first: statutes and overviews take their causes from them.
    for document, pages in documents:
        year = document.plan_year
        tables = find_tables(pages, instance.root_levels, profile=instance.profile)
        if document.kind == ACCOUNTS_KIND:
            checker.accounts(year, tables)
            continue
        if document.kind != SUPPLEMENT_KIND:
            held_back = [
                entry
                for entry in corrections
                if isinstance(entry, HoldBack) and entry.plan_year == year
            ]
            checker.units(year, pages, held_back)
        for table in tables:
            if document.kind == SUPPLEMENT_KIND:
                checker.supplement(year, table)
            elif table.unit_level:
                checker.budget_unit(year, table)
            else:
                checker.overall_plan(year, table)
        if document.kind != SUPPLEMENT_KIND:
            statutes += [
                (statute, document.title)
                for statute in find_statutes(pages[:_STATUTE_PAGES])
                if statute.year == year
            ]
            for overview in find_overviews(pages):
                checker.overview(year, overview)

    seen: set[tuple[int, tuple[tuple[str, int], ...], tuple[str, ...]]] = set()
    # The plan's own statute first; a copy with the same figures adds nothing.
    for statute, source in sorted(statutes, key=lambda item: item[1].endswith(".pdf")):
        key = (statute.year, tuple(sorted(statute.figures.items())), statute.unread)
        if statute.year in years and key not in seen:
            seen.add(key)
            checker.statute(statute, source)

    checker.explain()
    checker.require(_expected(release))
    return checker.outcome
