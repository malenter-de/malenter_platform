"""Regression tests for review_1 findings L1, L7 and M7 FTPS break/scrub coverage."""

from __future__ import annotations

from pathlib import Path

import pytest

from termine import ftps as ftps_mod
from termine.config import FtpsSettings
from termine.ftps import FtpsUploader, FtpsUploadError
from termine.probe import check_portal_ready
from termine.upload import LocalFolderUploader, sync_published_files

from .._ftps_test_server import LocalFtpsServer
from .._http_test_server import LocalHttpServer, MockResponse, RecordedRequest, create_test_certs

pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]


@pytest.mark.parametrize(
    "break_step",
    ["CONNECT", "AUTH", "LOGIN", "MKD", "STOR_MID", "STOR_AFTER", "RNFR", "RNTO"],
)
def test_l1_and_m7_ftps_breaks_recover_with_zero_temp_leftovers(
    tmp_path: Path,
    break_step: str,
) -> None:
    """L1 & M7: abrupt breaks at every FTPS step recover cleanly and leave zero .tmp* files."""
    certs = create_test_certs(tmp_path / "certs")
    remote_root = tmp_path / "remote"
    state_path = tmp_path / "upload-state.json"

    files_v1 = {
        "abo/alles.ics": b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nEND:VCALENDAR\r\n",
        "api/v1/dates.json": b'{"dates":[]}\n',
    }
    files_v2 = {
        "abo/alles.ics": b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//v2//EN\r\nEND:VCALENDAR\r\n",
        "api/v1/dates.json": b'{"dates":[1]}\n',
    }

    with LocalFtpsServer(remote_root, certs=certs) as srv:
        cfg = FtpsSettings(
            host="localhost",
            user=srv.user,
            password=srv.password,
            port=srv.port,
            ca_file=certs.ca_pem,
        )
        # Seed v1 cleanly for steps that operate on updates, or break directly on initial MKD.
        if break_step != "MKD":
            with FtpsUploader(cfg) as uploader:
                sync_published_files(files_v1, uploader, state_path=state_path)
            target_files = files_v2
        else:
            target_files = files_v1

        srv.set_break_once(break_step)
        with FtpsUploader(cfg) as uploader, pytest.raises(FtpsUploadError):
            sync_published_files(target_files, uploader, state_path=state_path)

        # Recovery run succeeds and MUST leave zero temporary files on the remote server.
        with FtpsUploader(cfg) as uploader:
            sync_published_files(target_files, uploader, state_path=state_path)

        for rel, expected in target_files.items():
            assert (remote_root / rel).read_bytes() == expected

        leftovers = [p for p in remote_root.rglob("*") if ".tmp" in p.name]
        assert leftovers == [], f"Leftover temp files after {break_step} recovery: {leftovers}"


def test_l1_probe_cleans_up_orphaned_probe_file_from_killed_run(tmp_path: Path) -> None:
    """L1: a probe file orphaned by an earlier killed run is cleaned up on the next check."""
    certs = create_test_certs(tmp_path / "certs")
    webroot = tmp_path / "webroot"
    uploader = LocalFolderUploader(webroot)

    # First check fails mid-probe (simulated killed run by crashing right after put_atomic).
    created_probes: list[str] = []
    orig_put = uploader.put_atomic

    def put_then_crash(rel_path: str, data: bytes) -> None:
        created_probes.append(rel_path)
        orig_put(rel_path, data)
        raise SystemExit("simulated SIGKILL during probe")

    def https_route(req: RecordedRequest) -> MockResponse:
        rel = req.path.lstrip("/")
        target = webroot / rel
        if target.is_file():
            return MockResponse(
                status=200,
                body=target.read_bytes(),
                headers={"Content-Type": "text/calendar; charset=utf-8"},
            )
        return MockResponse(status=404)

    with (
        LocalHttpServer(https_route, certs=certs) as https_srv,
        LocalHttpServer(
            lambda req: MockResponse(
                status=301, headers={"Location": f"{https_srv.base_url}{req.path}"}
            )
        ) as http_srv,
    ):
        uploader.put_atomic = put_then_crash  # type: ignore[method-assign]
        with pytest.raises(SystemExit):
            check_portal_ready(
                https_srv.base_url,
                probe_path="/abo/alles.ics",
                uploader=uploader,
                http_base_override=http_srv.base_url,
                verify=https_srv.client_ssl_context(),
            )
        assert len(created_probes) == 1
        assert (webroot / created_probes[0]).is_file()

        # Next normal probe run recovers and leaves ZERO probe files behind!
        uploader.put_atomic = orig_put  # type: ignore[method-assign]
        res = check_portal_ready(
            https_srv.base_url,
            probe_path="/abo/alles.ics",
            uploader=uploader,
            http_base_override=http_srv.base_url,
            verify=https_srv.client_ssl_context(),
        )
        assert res.ics_content_type == "text/calendar"
        remaining_probes = list((webroot / "abo").glob("*probe*.ics"))
        assert remaining_probes == [], f"Orphaned probe files remained: {remaining_probes}"


def test_m7_ftps_scrubs_echoed_password_from_server_error_reply(tmp_path: Path) -> None:
    """M7: kills password-scrub mutant by verifying server-echoed password is redacted."""
    certs = create_test_certs(tmp_path / "certs")
    wrong_secret = "ultra-secret-echo-pw-999"

    with LocalFtpsServer(
        tmp_path / "remote",
        certs=certs,
        password="different-real-password",
        echo_password_on_fail=True,
    ) as srv:
        cfg = FtpsSettings(
            host="localhost",
            user=srv.user,
            password=wrong_secret,
            port=srv.port,
            ca_file=certs.ca_pem,
        )
        with FtpsUploader(cfg) as uploader, pytest.raises(FtpsUploadError) as exc_info:
            uploader.read("abo/alles.ics")
        msg = str(exc_info.value)
        assert wrong_secret not in msg
        assert "[redacted]" in msg


def test_l7_unused_protocol_check_helper_removed() -> None:
    """L7: dead helper _is_ftps_uploader_protocol_check must not remain in termine.ftps."""
    assert not hasattr(ftps_mod, "_is_ftps_uploader_protocol_check")
