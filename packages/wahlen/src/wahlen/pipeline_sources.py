"""Pipeline source provider for ``wahlen`` deriving load specs from catalogue + instance.

Invoked generically by :mod:`malenter.pipeline` via ``[source].sources_provider``
in ``packages/wahlen/src/wahlen/dataset.toml``. Neither the shared catalogue
publishers nor an instance's local publisher files repeat ``[[load.documents]]``:
every loaded file, companion workbook, ``[[without]]`` exclusion and dormant
catalogue file follows directly from the merged election declarations.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from malenter.datasets import DatasetEntry
from malenter.instance import InstanceConfigError, field_error, load_instance
from malenter.pipeline import LoadDocument, SkippedDocument, SourceLoadSpec
from wahlen.catalogue import PublisherFileDecl, list_applicable_publishers
from wahlen.instance import load_elections_instance


def _resolve_rel(base: Path, raw_rel: str, toml_path: Path, field: str) -> Path:
    rel = Path(raw_rel)
    if rel.is_absolute() or ".." in rel.parts:
        raise field_error(
            toml_path, field, f"must be a relative path inside its archive, got {raw_rel!r}"
        )
    return base / rel


def _instance_uses_wahlen(instance_dir: Path) -> bool:
    inst_toml = instance_dir / "instance.toml"
    if not inst_toml.is_file():
        return False
    inst = load_instance(instance_dir)
    if any(ds.id == "wahlen" for ds in inst.datasets):
        return True
    return (instance_dir / "elections").is_dir()


def _format_exclusion_reason(slug: str, source_id: str, de: str, en: str) -> str:
    if de == en:
        return f"Excluded by [[without]] ({slug} / {source_id}): {en}"
    return f"Excluded by [[without]] ({slug} / {source_id}): {en} ({de})"


def _append_reason(slot: dict[str, list[str]], path: str, reason: str) -> None:
    reasons = slot.setdefault(path, [])
    if reason not in reasons:
        reasons.append(reason)


def _format_inactive_reason(
    kind_label: str,
    reasons: list[str],
    *,
    archive_key: str,
    archive_configured: bool,
) -> str:
    joined = "; ".join(reasons)
    if not archive_configured:
        return (
            f"{kind_label} — archive {archive_key!r} is not configured in "
            f"instance.toml [archives] ({joined})"
        )
    return f"{kind_label} ({joined})"


def collect_wahlen_pipeline_sources(
    instance_dir: Path,
    archives: Mapping[str, Path],
    dataset_entry: DatasetEntry,
    *,
    catalogue_dir: Path | None = None,
) -> tuple[SourceLoadSpec, ...]:
    """Build ordered :class:`SourceLoadSpec` items for every election publisher."""
    if not _instance_uses_wahlen(instance_dir):
        return ()

    cfg = load_elections_instance(instance_dir, catalogue_dir=catalogue_dir)
    publishers = list_applicable_publishers(
        cfg.area,
        instance_dir=instance_dir,
        catalogue_dir=catalogue_dir,
        forbid_instance_load_documents=True,
    )
    pub_by_archive: dict[str, PublisherFileDecl] = {}
    for pub in publishers:
        if pub.archive is None:
            continue
        if pub.archive in pub_by_archive:
            raise field_error(
                pub.toml_path,
                "load.archive",
                f"duplicate archive {pub.archive!r} "
                f"(already owned by {pub_by_archive[pub.archive].toml_path})",
            )
        pub_by_archive[pub.archive] = pub

    # Derive unique loaded files and companion workbooks per archive in canonical order.
    loaded_by_archive: dict[str, dict[str, str]] = {}
    companions_by_archive: dict[str, dict[str, str]] = {}
    for decl in cfg.elections:
        for src in decl.sources:
            if src.archive is None:
                raise InstanceConfigError(
                    f"{instance_dir / 'elections' / 'sources.toml'}: source {src.meta.id!r} "
                    f"(election {decl.slug!r}) declares no 'archive' for pipeline loading"
                )
            file_map = loaded_by_archive.setdefault(src.archive, {})
            fetched = src.meta.retrieved_on.isoformat()
            if src.file in file_map and file_map[src.file] != fetched:
                raise InstanceConfigError(
                    f"Archive {src.archive!r} file {src.file!r} declares conflicting "
                    f"retrieved_on dates ({file_map[src.file]} vs {fetched})"
                )
            file_map.setdefault(src.file, fetched)
            if src.companion is not None:
                comp_map = companions_by_archive.setdefault(src.archive, {})
                comp_map.setdefault(
                    src.companion,
                    f"Companion field-name workbook read automatically alongside {src.file}.",
                )

    # Collect excluded ([[without]]) and dormant catalogue files (+ companions) per archive.
    # Aggregate all elections sharing one file (e.g. multi-election printed reports).
    excluded_by_archive: dict[str, dict[str, list[str]]] = {}
    dormant_by_archive: dict[str, dict[str, list[str]]] = {}
    for excl in cfg.excluded_sources:
        if excl.archive is None:
            continue
        reason = _format_exclusion_reason(excl.slug, excl.source_id, excl.reason.de, excl.reason.en)
        slot = excluded_by_archive.setdefault(excl.archive, {})
        _append_reason(slot, excl.file, reason)
        if excl.companion is not None:
            _append_reason(
                slot, excl.companion, f"Companion of excluded file {excl.file}: {reason}"
            )
    for dorm in cfg.dormant_sources:
        if dorm.archive is None:
            continue
        slot = dormant_by_archive.setdefault(dorm.archive, {})
        _append_reason(slot, dorm.file, dorm.reason)
        if dorm.companion is not None:
            _append_reason(
                slot, dorm.companion, f"Companion of dormant file {dorm.file}: {dorm.reason}"
            )

    # Include every archive with active loads plus every publisher archive that carries
    # excluded or dormant catalogue files, even if the instance omitted that archive.
    inactive_archives = set(excluded_by_archive) | set(dormant_by_archive)
    archive_keys = set(loaded_by_archive) | {ak for ak in inactive_archives if ak in pub_by_archive}

    specs: list[SourceLoadSpec] = []
    for archive_key in sorted(archive_keys):
        file_dates = loaded_by_archive.get(archive_key, {})
        pub = pub_by_archive.get(archive_key)
        if pub is None:
            raise InstanceConfigError(
                f"{instance_dir}: no publisher source TOML declares load.archive = {archive_key!r}"
            )
        if pub.order is None:
            raise field_error(pub.toml_path, "load.order", "is required for pipeline loading")
        archive_dir = archives.get(archive_key)
        if file_dates and archive_dir is None:
            raise InstanceConfigError(
                f"{pub.toml_path}: load.archive {archive_key!r} is not declared in "
                f"{instance_dir / 'instance.toml'} [archives] or --archive"
            )
        stem = pub.toml_path.stem

        documents: list[LoadDocument] = []
        if archive_dir is not None:
            for idx, (rel_path, fetched_at) in enumerate(file_dates.items(), start=1):
                resolved = _resolve_rel(archive_dir, rel_path, pub.toml_path, "file")
                documents.append(
                    LoadDocument(
                        source_stem=stem,
                        source_id=pub.id,
                        dataset=dataset_entry.id,
                        archive_key=archive_key,
                        archive_path=rel_path,
                        resolved_path=resolved,
                        fetched_at=fetched_at,
                        order=idx,
                    )
                )

        # Track (rel_path -> (reason, require_on_disk)):
        # - active companions and explicit [[load.skipped]] require the file on disk when active;
        # - excluded/dormant catalogue entries account for the file if present on disk without
        #   demanding that an omitted, untranscribed or unconfigured archive file be downloaded.
        skipped_map: dict[str, tuple[str, bool]] = {}
        for comp_path, comp_reason in companions_by_archive.get(archive_key, {}).items():
            skipped_map[comp_path] = (comp_reason, True)
        if archive_dir is not None:
            for skip_path, skip_reason in pub.skipped:
                if skip_path in file_dates:
                    raise field_error(
                        pub.toml_path,
                        "load.skipped",
                        f"path {skip_path!r} is also loaded as an election source",
                    )
                skipped_map.setdefault(skip_path, (skip_reason, bool(file_dates)))

        for rel_path, reasons in excluded_by_archive.get(archive_key, {}).items():
            reason = (
                "; ".join(reasons)
                if archive_dir is not None
                else _format_inactive_reason(
                    "Excluded catalogue file",
                    reasons,
                    archive_key=archive_key,
                    archive_configured=False,
                )
            )
            skipped_map.setdefault(rel_path, (reason, False))

        for rel_path, reasons in dormant_by_archive.get(archive_key, {}).items():
            reason = _format_inactive_reason(
                "Dormant catalogue file",
                reasons,
                archive_key=archive_key,
                archive_configured=archive_dir is not None,
            )
            if rel_path in skipped_map:
                existing_reason, req_disk = skipped_map[rel_path]
                skipped_map[rel_path] = (f"{existing_reason}; {reason}", req_disk)
            else:
                skipped_map[rel_path] = (reason, False)

        skipped_docs: list[SkippedDocument] = []
        for rel_path, (reason, require_on_disk) in sorted(skipped_map.items()):
            if archive_dir is None or rel_path in file_dates:
                resolved_or_none = None
            else:
                resolved = _resolve_rel(archive_dir, rel_path, pub.toml_path, "load.skipped")
                resolved_or_none = resolved if (require_on_disk or resolved.exists()) else None
            skipped_docs.append(
                SkippedDocument(
                    source_stem=stem,
                    archive_key=archive_key,
                    archive_path=rel_path,
                    resolved_path=resolved_or_none,
                    skip_reason=reason,
                )
            )

        specs.append(
            SourceLoadSpec(
                stem=stem,
                source_id=pub.id,
                dataset=dataset_entry.id,
                archive_key=archive_key,
                order=pub.order,
                toml_path=pub.toml_path,
                state_path=None,
                documents=tuple(documents),
                skipped=tuple(skipped_docs),
            )
        )

    specs.sort(key=lambda spec: spec.order)
    return tuple(specs)


__all__ = ["collect_wahlen_pipeline_sources"]
