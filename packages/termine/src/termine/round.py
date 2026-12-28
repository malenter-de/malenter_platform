"""One-round orchestration for ``termine``: fetch, read, load, match, release, publish, upload.

Keeps concurrent rounds apart with a non-blocking exclusive file lock, assigns
every failed step its own exit code and halts immediately on failure, skips
releasing and uploading when nothing changed, supports ``--dry-run`` (writing
verified files to a local folder) and ``--first-upload`` (skipping the portal
readiness probe once), and prints a concise report containing no event title,
person name, address or password.
"""

from __future__ import annotations

import hashlib
import ssl
import tempfile
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg

from event_feeds import Reading
from malenter.config import ConfigError
from malenter.instance import load_instance
from malenter.load import LoadError
from malenter.sandbox import DEFAULT_LIMITS, SandboxLimits
from termine._collected import (
    BadReadingFinding,
    collect_readings,
    prepare_external_readings,
)
from termine._round_helpers import (
    EXIT_LOCK,
    STEP_EXIT_CODES,
    RoundLockError,
    RoundReport,
    RoundState,
    RoundStepError,
    SourceRoundReport,
    acquire_db_round_lock,
    acquire_round_lock,
    build_source_reports,
    compute_release_config_sha256,
    detect_changes_for_release,
    ensure_idle_connection,
    format_round_report,
    load_mutated_db,
    load_round_state,
    match_mutated_db,
    max_event_updated_at,
    sanitize_error_detail,
    save_round_state,
    try_load_latest_release,
)
from termine.answers import PublishedTermineRelease, load_previously_published_paths
from termine.catalog import (
    load_optional_categories,
    load_optional_places,
    validate_source_categories,
)
from termine.config import FetchSettings, FtpsSettings, load_fetch_settings
from termine.feeds import load_feeds, load_termine_portal_site, validate_feeds_against_instance
from termine.fetch import fetch_sources, left_out_reason
from termine.ftps import FtpsUploader
from termine.load import LoadReport, discover_reading_files, load_reading
from termine.match import match_instance
from termine.probe import PortalCheckError, check_portal_ready
from termine.publish import PublishedBundle, build_published_files
from termine.read import read_fetched_folder, record_to_keep
from termine.release import TermineReleaseResult
from termine.release import release as release_calendar
from termine.sources import CalendarSource, load_all_calendar_sources
from termine.status import get_sources_status
from termine.upload import FileUploader, LocalFolderUploader, sync_published_files

__all__ = [
    "EXIT_LOCK",
    "STEP_EXIT_CODES",
    "RoundLockError",
    "RoundReport",
    "RoundState",
    "RoundStepError",
    "SourceRoundReport",
    "acquire_round_lock",
    "format_round_report",
    "run_round",
]


def _choose_probe_path(bundle: PublishedBundle) -> str:
    ics_feeds = sorted(p for p in bundle.files if p.startswith("abo/") and p.endswith(".ics"))
    if "abo/alles.ics" in ics_feeds:
        return "/abo/alles.ics"
    if ics_feeds:
        return f"/{ics_feeds[0]}"
    return "/abo/alles.ics"


def run_round(
    conn: psycopg.Connection[Any],
    *,
    instance_dir: Path,
    state_dir: Path,
    originals_dir: Path,
    readings_dir: Path | None = None,
    dry_run: bool = False,
    dry_run_out: Path | None = None,
    first_upload: bool = False,
    released_by: str = "termine-round",
    zone: str = "Europe/Berlin",
    country: str = "DE",
    as_of: datetime | None = None,
    spec_path: Path | None = None,
    ftps_settings_loader: Callable[[], FtpsSettings] | None = None,
    fetch_settings_override: FetchSettings | None = None,
    fetch_verify: bool | ssl.SSLContext = True,
    probe_verify: bool | ssl.SSLContext = True,
    probe_http_base_override: str | None = None,
    probe_portal_site_override: str | None = None,
    sandbox_limits: SandboxLimits = DEFAULT_LIMITS,
    sleep_fn: Callable[[float], None] = time.sleep,
    uploader_factory: Callable[[FtpsSettings], FileUploader] | None = None,
    release_fn: Callable[..., TermineReleaseResult] | None = None,
    latest_release_loader: Callable[[psycopg.Connection[Any], str], PublishedTermineRelease | None]
    | None = None,
    publish_builder: Callable[..., PublishedBundle] | None = None,
) -> RoundReport:
    """Run one locked calendar round across all seven steps in strict order."""
    if dry_run_out is not None and not dry_run:
        msg = "dry_run_out (--out) requires dry_run (--dry-run)"
        raise ValueError(msg)

    preloaded_ftps: FtpsSettings | None = None
    if not dry_run:
        if ftps_settings_loader is None:
            msg = "FTPS settings loader is required for live upload"
            raise ConfigError(msg)
        preloaded_ftps = ftps_settings_loader()

    now = (as_of if as_of is not None else datetime.now(UTC)).astimezone(UTC)
    instance = load_instance(instance_dir)
    sources = load_all_calendar_sources(instance_dir)
    fetch_settings = (
        fetch_settings_override
        if fetch_settings_override is not None
        else load_fetch_settings(instance_dir)
    )
    places = load_optional_places(instance.root)
    categories = load_optional_categories(instance.root)
    validate_source_categories(sources, categories)
    feeds_catalog = load_feeds(instance.root)
    validate_feeds_against_instance(
        feeds_catalog,
        instance=instance,
        categories=categories,
        sources=sources,
    )
    portal_site, _portal_domain = load_termine_portal_site(instance.root)

    if dry_run and dry_run_out is None:
        dry_run_out = state_dir / "dry-run"

    lock_path = state_dir / "round.lock"
    fetch_state_path = state_dir / "fetch-state.json"
    upload_state_path = state_dir / "upload-state.json"
    round_state_path = state_dir / "round-state.json"

    with acquire_round_lock(lock_path), acquire_db_round_lock(conn, instance.area.ars):
        run_tag = now.strftime("%Y%m%dT%H%M%SZ")
        fetch_out_dir = originals_dir / run_tag

        # Step 1: fetch
        try:
            round_state = load_round_state(round_state_path)

            def _record_pending(source_id: str, rec_path: Path) -> None:
                nonlocal round_state
                earlier = round_state.pending_fetch_records.get(source_id)
                resolved = str(
                    record_to_keep(rec_path.resolve(), Path(earlier) if earlier else None)
                )
                if earlier != resolved:
                    updated_pending = dict(round_state.pending_fetch_records)
                    updated_pending[source_id] = resolved
                    round_state = replace(round_state, pending_fetch_records=updated_pending)
                    save_round_state(round_state_path, round_state)

            def _record_pending_collected(source_id: str, reading_path: Path) -> None:
                nonlocal round_state
                resolved = str(reading_path.resolve())
                if round_state.pending_collected_readings.get(source_id) != resolved:
                    updated_col = dict(round_state.pending_collected_readings)
                    updated_col[source_id] = resolved
                    round_state = replace(round_state, pending_collected_readings=updated_col)
                    save_round_state(round_state_path, round_state)

            fetch_res = fetch_sources(
                sources,
                settings=fetch_settings,
                out_dir=fetch_out_dir,
                state_path=fetch_state_path,
                as_of=now,
                verify=fetch_verify,
                sleep_fn=sleep_fn,
                on_record_written=_record_pending,
            )
            collect_res = collect_readings(
                sources,
                settings=fetch_settings,
                out_dir=state_dir / "collected",
                state_path=fetch_state_path,
                as_of=now,
                verify=fetch_verify,
                sleep_fn=sleep_fn,
                on_file_written=_record_pending_collected,
            )
        except Exception as exc:
            raise RoundStepError("fetch", sanitize_error_detail(exc)) from None

        # Step 2: read (sandboxed via malenter.intake + malenter.sandbox)
        dropped_pending: list[str] = []
        bad_readings: tuple[BadReadingFinding, ...] = ()
        not_newer_sources: frozenset[str] = frozenset()
        with tempfile.TemporaryDirectory(prefix="termine-read-") as tmp_read_dir:
            read_out_dir = Path(tmp_read_dir)
            try:
                active_pending: dict[str, str] = {}
                for sid, rec_path_str in sorted(round_state.pending_fetch_records.items()):
                    src_decl = sources.get(sid)
                    if src_decl is None or left_out_reason(src_decl) is not None:
                        dropped_pending.append(sid)
                    elif rec_path_str:
                        active_pending[sid] = rec_path_str
                active_collected: dict[str, str] = {}
                for sid, col_path_str in sorted(round_state.pending_collected_readings.items()):
                    src_decl = sources.get(sid)
                    if (
                        src_decl is None
                        or fetch_settings.readings_address is None
                        or left_out_reason(src_decl, collected_only=True) is not None
                    ):
                        dropped_pending.append(sid)
                    elif col_path_str:
                        active_collected[sid] = col_path_str
                if dropped_pending:
                    round_state = replace(
                        round_state,
                        pending_fetch_records=active_pending,
                        pending_collected_readings=active_collected,
                    )
                    save_round_state(round_state_path, round_state)

                extra_records = tuple(Path(p) for p in active_pending.values())
                read_res = read_fetched_folder(
                    fetch_out_dir,
                    read_out_dir,
                    instance=instance,
                    sources=sources,
                    zone=zone,
                    country=country,
                    limits=sandbox_limits,
                    extra_record_paths=extra_records,
                )
            except Exception as exc:
                raise RoundStepError("read", sanitize_error_detail(exc)) from None

            http_status_by_source: dict[str, int | None] = {
                o.source_id: o.http_status for o in read_res.outcomes
            }

            # Step 3: load (fetched readings + validated collected / --readings with per-source isolation)
            try:
                ext_to_load, bad_readings, not_newer_sources = prepare_external_readings(
                    conn,
                    sources=sources,
                    collect_res=collect_res,
                    pending_collected=active_collected,
                    readings_dir=readings_dir,
                    max_bytes=fetch_settings.max_bytes,
                    now=now,
                    ensure_idle=ensure_idle_connection,
                )
                bad_findings_list: list[BadReadingFinding] = list(bad_readings)
                to_load: list[tuple[CalendarSource, Reading, int | None, bool]] = []
                for src, _path, reading in discover_reading_files(read_out_dir, sources):
                    to_load.append((src, reading, http_status_by_source.get(src.id), False))
                for src, reading, http_st in ext_to_load:
                    to_load.append((src, reading, http_st, True))
                to_load.sort(key=lambda item: (item[0].id, item[1].fetched_at.astimezone(UTC)))

                had_release_pending = round_state.release_pending
                if to_load and not had_release_pending:
                    round_state = replace(round_state, release_pending=True)
                    save_round_state(round_state_path, round_state)

                load_reports: list[LoadReport] = []
                runtime_bad_ids: set[str] = set()
                for src, reading, http_st, is_external in to_load:
                    if is_external and src.id in runtime_bad_ids:
                        continue
                    if is_external:
                        try:
                            load_reports.append(
                                load_reading(
                                    conn,
                                    reading,
                                    source=src,
                                    http_status=http_st,
                                    zone=zone,
                                )
                            )
                        except (
                            OverflowError,
                            UnicodeEncodeError,
                            ValueError,
                            TypeError,
                            psycopg.DataError,
                            LoadError,
                        ):
                            ensure_idle_connection(conn)
                            runtime_bad_ids.add(src.id)
                            bad_findings_list.append(
                                BadReadingFinding(source_id=src.id, kind="damaged")
                            )
                    else:
                        load_reports.append(
                            load_reading(
                                conn,
                                reading,
                                source=src,
                                http_status=http_st,
                                zone=zone,
                            )
                        )
                bad_readings = tuple(bad_findings_list)
                final_release_pending = had_release_pending or load_mutated_db(load_reports)
                if (
                    round_state.pending_fetch_records
                    or round_state.pending_collected_readings
                    or round_state.release_pending != final_release_pending
                ):
                    round_state = replace(
                        round_state,
                        pending_fetch_records={},
                        pending_collected_readings={},
                        release_pending=final_release_pending,
                    )
                    save_round_state(round_state_path, round_state)
            except Exception as exc:
                ensure_idle_connection(conn)
                raise RoundStepError("load", sanitize_error_detail(exc)) from None

        # Step 4: match
        try:
            match_rep = match_instance(
                conn,
                instance=instance,
                sources=sources,
                places=places,
                categories=categories,
                as_of=now,
                updated_at=now,
                zone=zone,
            )
            statuses = get_sources_status(conn, sources, as_of=now, zone=zone)
            ensure_idle_connection(conn)
            if match_mutated_db(match_rep) and not round_state.release_pending:
                round_state = replace(round_state, release_pending=True)
                save_round_state(round_state_path, round_state)
        except Exception as exc:
            ensure_idle_connection(conn)
            raise RoundStepError("match", sanitize_error_detail(exc)) from None

        load_latest = latest_release_loader or (lambda c, ars: try_load_latest_release(c, ars=ars))

        # Step 5: release (including round-state read, prior release lookup and change detection)
        release_created: TermineReleaseResult | None = None
        try:
            round_state = load_round_state(round_state_path)
            latest_before = load_latest(conn, instance.area.ars)
            ensure_idle_connection(conn)
            config_sha = compute_release_config_sha256(portal_site, feeds_catalog, sources)
            has_changes = detect_changes_for_release(
                conn,
                instance=instance,
                sources=sources,
                load_reports=load_reports,
                match_report=match_rep,
                statuses=statuses,
                latest_release=latest_before,
                release_pending=round_state.release_pending,
                last_released_config_sha256=round_state.last_released_config_sha256,
                last_released_max_event_updated_at=round_state.last_released_max_event_updated_at,
            )
            ensure_idle_connection(conn)
            if has_changes:
                # Read before the release: a correction made while it runs belongs to the next one.
                releasing_max_updated_at = max_event_updated_at(conn)
                ensure_idle_connection(conn)
                do_release = release_fn or release_calendar
                release_created = do_release(
                    conn,
                    instance,
                    released_by=released_by,
                    released_at=now,
                    as_of=now,
                    zone=zone,
                )
                round_state = replace(
                    round_state,
                    release_pending=False,
                    last_released_config_sha256=config_sha,
                    last_released_max_event_updated_at=releasing_max_updated_at,
                )
                save_round_state(round_state_path, round_state)
        except Exception as exc:
            ensure_idle_connection(conn)
            raise RoundStepError("release", sanitize_error_detail(exc)) from None

        source_reports = build_source_reports(
            sources,
            fetch_res,
            read_res,
            load_reports,
            statuses,
            collect_res=collect_res,
            bad_readings=bad_readings,
            not_newer_sources=not_newer_sources,
        )

        # Step 6: publish (load latest release, build, OpenAPI-validate, independent .ics verify)
        try:
            latest_after = load_latest(conn, instance.area.ars)
            ensure_idle_connection(conn)
            latest_id = (
                release_created.release_id
                if release_created is not None
                else (latest_after.release.release_id if latest_after is not None else None)
            )
            resolved_dry_dir: str | None = None
            if dry_run:
                assert dry_run_out is not None
                resolved_dry_dir = str(dry_run_out.resolve())
                pending_upload = (
                    has_changes
                    or not dry_run_out.is_dir()
                    or (
                        latest_id is not None
                        and round_state.last_dry_run_by_dir.get(resolved_dry_dir) != latest_id
                    )
                )
            else:
                pending_upload = has_changes or (
                    latest_id is not None and round_state.last_uploaded_release_id != latest_id
                )

            if not pending_upload or latest_after is None:
                return RoundReport(
                    as_of=now,
                    dry_run=dry_run,
                    first_upload_skipped_check=False,
                    sources=source_reports,
                    release_created=release_created,
                    upload_report=None,
                    release_skipped=not has_changes,
                    upload_skipped=True,
                    dropped_pending_sources=tuple(dropped_pending),
                    bad_readings=bad_readings,
                )

            do_build = publish_builder or build_published_files
            bundle = do_build(
                latest_after,
                dtstamp=now,
                as_of=now,
                zone=zone,
                spec_path=spec_path,
            )
            effective_prior: set[str] | None = None
            if not dry_run and not upload_state_path.is_file() and latest_release_loader is None:
                effective_prior = set(
                    load_previously_published_paths(
                        conn,
                        ars=latest_after.release.ars,
                        current_release_id=latest_after.release.release_id,
                    )
                )
                ensure_idle_connection(conn)
        except Exception as exc:
            ensure_idle_connection(conn)
            raise RoundStepError("publish", sanitize_error_detail(exc)) from None

        # Step 7: upload (dry-run local folder OR portal check + explicit FTPS)
        first_upload_skipped = False
        if dry_run:
            assert dry_run_out is not None and resolved_dry_dir is not None
            try:
                dir_hash = hashlib.sha256(resolved_dry_dir.encode("utf-8")).hexdigest()[:12]
                dry_state_path = state_dir / f"dry-run-upload-state-{dir_hash}.json"
                if not dry_run_out.is_dir():
                    dry_state_path.unlink(missing_ok=True)
                upload_rep = sync_published_files(
                    bundle.files,
                    LocalFolderUploader(dry_run_out),
                    state_path=dry_state_path,
                )
                updated_dry = dict(round_state.last_dry_run_by_dir)
                if latest_id is not None:
                    updated_dry[resolved_dry_dir] = latest_id
                save_round_state(
                    round_state_path,
                    replace(round_state, last_dry_run_by_dir=updated_dry),
                )
            except Exception as exc:
                raise RoundStepError("upload", sanitize_error_detail(exc)) from None
        else:
            ftps_settings = preloaded_ftps
            try:
                has_prior_upload = round_state.last_uploaded_release_id is not None
                if first_upload and has_prior_upload:
                    msg = (
                        "--first-upload is only allowed before the first live upload; "
                        "run without --first-upload so the portal readiness check runs"
                    )
                    raise PortalCheckError(msg)
                assert ftps_settings is not None
                make_uploader = uploader_factory or (lambda cfg: FtpsUploader(cfg))
                active_uploader = make_uploader(ftps_settings)
                try:
                    portal_verified = round_state.portal_verified
                    if not portal_verified:
                        if first_upload:
                            first_upload_skipped = True
                        else:
                            probe_target = probe_portal_site_override or portal_site
                            check_portal_ready(
                                probe_target,
                                probe_path=_choose_probe_path(bundle),
                                uploader=active_uploader,
                                http_base_override=probe_http_base_override,
                                verify=probe_verify,
                            )
                            portal_verified = True
                    upload_rep = sync_published_files(
                        bundle.files,
                        active_uploader,
                        state_path=upload_state_path,
                        previously_managed=effective_prior,
                    )
                finally:
                    close_fn = getattr(active_uploader, "close", None)
                    if callable(close_fn):
                        close_fn()
                save_round_state(
                    round_state_path,
                    replace(
                        round_state,
                        last_uploaded_release_id=latest_id,
                        portal_verified=portal_verified,
                    ),
                )
            except Exception as exc:
                secrets_tuple = (ftps_settings.password,) if ftps_settings is not None else ()
                raise RoundStepError(
                    "upload",
                    sanitize_error_detail(exc, secrets_to_scrub=secrets_tuple),
                ) from None

        return RoundReport(
            as_of=now,
            dry_run=dry_run,
            first_upload_skipped_check=first_upload_skipped,
            sources=source_reports,
            release_created=release_created,
            upload_report=upload_rep,
            release_skipped=not has_changes,
            upload_skipped=False,
            dropped_pending_sources=tuple(dropped_pending),
            bad_readings=bad_readings,
        )
