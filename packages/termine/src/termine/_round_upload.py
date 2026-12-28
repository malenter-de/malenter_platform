"""Dry-run and live FTPS upload step helpers for :mod:`termine.round`."""

from __future__ import annotations

import hashlib
import ssl
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from termine._round_helpers import (
    RoundState,
    RoundStepError,
    load_round_state,
    sanitize_error_detail,
    save_round_state,
)
from termine.config import FtpsSettings
from termine.ftps import FtpsUploader
from termine.probe import PortalCheckError, check_portal_ready
from termine.publish import PublishedBundle
from termine.upload import FileUploader, LocalFolderUploader, UploadReport, sync_published_files


def choose_probe_path(bundle: PublishedBundle) -> str:
    """Select the `.ics` path probed on the portal before the first verified live upload."""
    ics_feeds = sorted(p for p in bundle.files if p.startswith("abo/") and p.endswith(".ics"))
    if "abo/alles.ics" in ics_feeds:
        return "/abo/alles.ics"
    if ics_feeds:
        return f"/{ics_feeds[0]}"
    return "/abo/alles.ics"


def execute_upload_step(
    *,
    bundle: PublishedBundle,
    dry_run: bool,
    dry_run_out: Path | None,
    resolved_dry_dir: str | None,
    state_dir: Path,
    round_state_path: Path,
    upload_state_path: Path,
    round_state: RoundState,
    latest_id: int | None,
    first_upload: bool,
    preloaded_ftps: FtpsSettings | None,
    portal_site: str,
    probe_portal_site_override: str | None,
    probe_http_base_override: str | None,
    probe_verify: bool | ssl.SSLContext,
    uploader_factory: Callable[[FtpsSettings], FileUploader] | None,
    effective_prior: set[str] | None,
) -> tuple[UploadReport, bool]:
    """Execute Step 7 (dry-run local folder OR portal check + explicit FTPS upload).

    Returns ``(upload_report, first_upload_skipped)``.
    """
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
            current_state = load_round_state(round_state_path)
            updated_dry = dict(current_state.last_dry_run_by_dir)
            if latest_id is not None:
                updated_dry[resolved_dry_dir] = latest_id
            save_round_state(
                round_state_path,
                replace(round_state, last_dry_run_by_dir=updated_dry),
            )
        except Exception as exc:
            raise RoundStepError("upload", sanitize_error_detail(exc)) from None
        return (upload_rep, False)

    first_upload_skipped = False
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
                        probe_path=choose_probe_path(bundle),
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
    return (upload_rep, first_upload_skipped)
