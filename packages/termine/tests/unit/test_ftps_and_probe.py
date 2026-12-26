"""Unit tests for explicit FTPS upload (Req 5) and first-upload portal checks (Req 6)."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from termine.config import FtpsSettings, load_ftps_settings
from termine.ftps import FtpsUploader, FtpsUploadError
from termine.ics import IcsEventSpec, render_ics_calendar
from termine.probe import PortalCheckError, check_portal_ready
from termine.upload import UploadScopeError, files_equivalent, sync_published_files

from .._ftps_test_server import LocalFtpsServer
from .._http_test_server import LocalHttpServer, MockResponse, RecordedRequest, create_test_certs

pytestmark = [pytest.mark.unit, pytest.mark.timeout(30)]

BERLIN = ZoneInfo("Europe/Berlin")
UUID_A = "10000000-0000-5000-8000-000000000001"
UUID_B = "20000000-0000-5000-8000-000000000002"


def _sample_ics(uid_uuid: str, title: str, dtstamp: datetime) -> bytes:
    spec = IcsEventSpec(
        uid=f"{uid_uuid}@kalender.neubach.example",
        starts_on=date(2027, 4, 1),
        starts_at=datetime(2027, 4, 1, 18, 0, tzinfo=BERLIN),
        ends_at=None,
        ends_on=None,
        status="CONFIRMED",
        sequence=0,
        last_modified=datetime(2026, 12, 26, 10, 0, tzinfo=UTC),
        summary=title,
        location=None,
        geo=None,
        categories=("vereine",),
        url=f"https://kalender.neubach.example/termin/{uid_uuid}/",
        description="Quelle: Verein (https://verein.neubach.example/)",
    )
    return render_ics_calendar(
        cal_name="Alles",
        domain="kalender.neubach.example",
        events=[spec],
        dtstamp=dtstamp,
    )


def _bundle(
    dtstamp: datetime, *, include_b: bool = True, title_a: str = "Treffen"
) -> dict[str, bytes]:
    files = {
        "abo/alles.ics": _sample_ics(UUID_A, title_a, dtstamp),
        "abo/alles.xml": b"<rss version='2.0'><channel/></rss>\n",
        f"termin/{UUID_A}.ics": _sample_ics(UUID_A, title_a, dtstamp),
        "api/v1/dates.json": json.dumps({"written_at": dtstamp.isoformat(), "dates": []}).encode(),
        "api/v1/feeds.json": json.dumps({"written_at": dtstamp.isoformat(), "feeds": []}).encode(),
        "api/v1/sources.json": json.dumps(
            {"written_at": dtstamp.isoformat(), "sources": []}
        ).encode(),
    }
    if include_b:
        files[f"termin/{UUID_B}.ics"] = _sample_ics(UUID_B, "Zweiter Termin", dtstamp)
    return files


def test_ftps_full_sync_one_connection_encrypted_data_and_owned_path_guard(tmp_path: Path) -> None:
    """Req 5: one TLS+PROT-P connection serves a run; unowned paths fail before opening a socket."""
    certs = create_test_certs(tmp_path / "certs")
    remote_root = tmp_path / "remote"
    state_path = tmp_path / "upload-state.json"
    t1 = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)
    t2 = datetime(2026, 12, 26, 14, 0, tzinfo=UTC)

    with LocalFtpsServer(remote_root, certs=certs) as srv:
        settings = FtpsSettings(
            host="localhost",
            user=srv.user,
            password=srv.password,
            port=srv.port,
            ca_file=certs.ca_pem,
        )
        # Unowned path MUST be refused BEFORE any TCP connection is opened.
        with FtpsUploader(settings) as uploader:
            for bad in (".htaccess", "index.html", "../outside.ics", f"termin/{UUID_A}/index.html"):
                with pytest.raises(UploadScopeError):
                    uploader.read(bad)
                with pytest.raises(UploadScopeError):
                    uploader.put_atomic(bad, b"nope")
                with pytest.raises(UploadScopeError):
                    uploader.delete(bad)
        assert srv.connection_count == 0

        # Run 1: uploads all 7 files over ONE connection with encrypted data channels.
        files1 = _bundle(t1, include_b=True)
        with FtpsUploader(settings) as uploader:
            rep1 = sync_published_files(files1, uploader, state_path=state_path)
        assert srv.connection_count == 1
        assert srv.encrypted_data_transfers >= len(files1)
        assert set(rep1.uploaded) == set(files1)
        assert rep1.deleted == ()
        for rel, body in files1.items():
            assert (remote_root / rel).read_bytes() == body

        # Run 2 (only DTSTAMP / written_at changed): uploads nothing, still 1 new connection.
        files2 = _bundle(t2, include_b=True)
        with FtpsUploader(settings) as uploader:
            rep2 = sync_published_files(files2, uploader, state_path=state_path)
        assert srv.connection_count == 2
        assert rep2.uploaded == ()
        assert set(rep2.skipped) == set(files2)
        assert rep2.deleted == ()

        # Run 3 (UUID_B removed): deletes only UUID_B.ics; foreign files untouched.
        (remote_root / ".htaccess").write_bytes(b"RewriteEngine On\n")
        files3 = _bundle(t2, include_b=False)
        with FtpsUploader(settings) as uploader:
            rep3 = sync_published_files(files3, uploader, state_path=state_path)
        assert rep3.deleted == (f"termin/{UUID_B}.ics",)
        assert not (remote_root / f"termin/{UUID_B}.ics").exists()
        assert (remote_root / ".htaccess").read_bytes() == b"RewriteEngine On\n"


def test_ftps_refuses_wrong_certificate_wrong_hostname_and_hides_password(tmp_path: Path) -> None:
    """Req 5: wrong CA cert and wrong hostname fail; password never leaks in repr or errors."""
    secret_pw = "super-secret-ftps-token-98765"
    server_certs = create_test_certs(tmp_path / "srv_certs", prefix="srv")
    other_ca = create_test_certs(tmp_path / "other_ca", prefix="other")
    wrong_name_certs = create_test_certs(
        tmp_path / "wrong_name",
        common_name="other.example",
        san_dns=("other.example",),
        san_ips=(),
        prefix="wrong",
    )

    # Settings read from env by name; repr/str never contain password.
    env = {
        "TERMINE_FTPS_HOST": "localhost",
        "TERMINE_FTPS_USER": "u",
        "TERMINE_FTPS_PASSWORD": secret_pw,
        "TERMINE_FTPS_PORT": "2121",
    }
    loaded = load_ftps_settings(env)
    assert secret_pw not in repr(loaded)
    assert secret_pw not in str(loaded)

    # 1. Wrong CA certificate -> refused, password scrubbed.
    with LocalFtpsServer(tmp_path / "r1", certs=server_certs, password=secret_pw) as srv:
        bad_ca_settings = FtpsSettings(
            host="localhost",
            user=srv.user,
            password=secret_pw,
            port=srv.port,
            ca_file=other_ca.ca_pem,
        )
        with FtpsUploader(bad_ca_settings) as uploader, pytest.raises(FtpsUploadError) as exc_info:
            uploader.read("abo/alles.ics")
        assert secret_pw not in str(exc_info.value)

    # 2. Wrong hostname on server cert -> refused, password scrubbed.
    with LocalFtpsServer(tmp_path / "r2", certs=wrong_name_certs, password=secret_pw) as srv:
        wrong_host_settings = FtpsSettings(
            host="localhost",
            user=srv.user,
            password=secret_pw,
            port=srv.port,
            ca_file=wrong_name_certs.ca_pem,
        )
        with (
            FtpsUploader(wrong_host_settings) as uploader,
            pytest.raises(FtpsUploadError) as exc_info,
        ):
            uploader.read("abo/alles.ics")
        assert secret_pw not in str(exc_info.value)

    # 3. Wrong password -> refused, password scrubbed from error text.
    with LocalFtpsServer(tmp_path / "r3", certs=server_certs, password="expected-pw") as srv:
        wrong_pw_settings = FtpsSettings(
            host="localhost",
            user=srv.user,
            password=secret_pw,
            port=srv.port,
            ca_file=server_certs.ca_pem,
        )
        with (
            FtpsUploader(wrong_pw_settings) as uploader,
            pytest.raises(FtpsUploadError) as exc_info,
        ):
            uploader.read("abo/alles.ics")
        assert secret_pw not in str(exc_info.value)


@pytest.mark.parametrize("break_step", ["RETR", "STOR_MID", "STOR_AFTER", "RNTO", "DELE"])
def test_ftps_connection_break_after_each_step_recovers_cleanly_on_second_run(
    tmp_path: Path, break_step: str
) -> None:
    """Req 5: breaking after RETR/STOR/RNTO/DELE keeps last good files and heals on second run."""
    certs = create_test_certs(tmp_path / "certs")
    remote_root = tmp_path / "remote"
    state_path = tmp_path / "upload-state.json"
    t1 = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)
    t2 = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)

    with LocalFtpsServer(remote_root, certs=certs) as srv:
        settings = FtpsSettings(
            host="localhost",
            user=srv.user,
            password=srv.password,
            port=srv.port,
            ca_file=certs.ca_pem,
        )
        # Seed initial good state (with UUID_A and UUID_B).
        initial = _bundle(t1, include_b=True, title_a="Alt")
        with FtpsUploader(settings) as uploader:
            sync_published_files(initial, uploader, state_path=state_path)

        # Next bundle updates UUID_A and removes UUID_B; inject connection break at break_step.
        updated = _bundle(t2, include_b=False, title_a="Neu")
        srv.set_break_once(break_step)
        with FtpsUploader(settings) as uploader, pytest.raises(FtpsUploadError):
            sync_published_files(updated, uploader, state_path=state_path)

        # After a break mid-STOR or before RNTO, the live file MUST NOT hold partial/corrupt bytes.
        for rel in ("abo/alles.ics", f"termin/{UUID_A}.ics"):
            live_bytes = (remote_root / rel).read_bytes()
            assert live_bytes in (initial[rel], updated[rel])

        # Second run completes cleanly and leaves equivalent updated files + UUID_B deleted.
        with FtpsUploader(settings) as uploader:
            rep_recover = sync_published_files(updated, uploader, state_path=state_path)
        assert set(rep_recover.managed) == set(updated)
        for rel, expected_bytes in updated.items():
            actual_bytes = (remote_root / rel).read_bytes()
            assert files_equivalent(rel, actual_bytes, expected_bytes)
        for changed_rel in ("abo/alles.ics", f"termin/{UUID_A}.ics"):
            assert (remote_root / changed_rel).read_bytes() == updated[changed_rel]
        assert not (remote_root / f"termin/{UUID_B}.ics").exists()


def test_first_upload_portal_check_verifies_301_and_text_calendar(tmp_path: Path) -> None:
    """Req 6: refused unless http:// answers 301 to exact https:// path and .ics is text/calendar."""
    certs = create_test_certs(tmp_path / "certs")
    mode = {
        "http_status": 301,
        "wrong_loc": False,
        "ics_ct": "text/calendar; charset=utf-8",
        "ics_404": False,
    }

    def https_route(req: RecordedRequest) -> MockResponse:
        if mode["ics_404"]:
            return MockResponse(
                status=404, body=b"not found", headers={"Content-Type": "text/html"}
            )
        return MockResponse(
            status=200,
            body=b"BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n",
            headers={"Content-Type": str(mode["ics_ct"])},
        )

    with LocalHttpServer(https_route, certs=certs) as https_srv:

        def http_route(req: RecordedRequest) -> MockResponse:
            loc = (
                f"{https_srv.base_url}/other/path.ics"
                if mode["wrong_loc"]
                else f"{https_srv.base_url}{req.path}"
            )
            return MockResponse(status=int(mode["http_status"]), headers={"Location": loc})

        with LocalHttpServer(http_route) as http_srv:
            # 1. Valid 301 + text/calendar -> passes.
            res = check_portal_ready(
                https_srv.base_url,
                probe_path="/abo/alles.ics",
                http_base_override=http_srv.base_url,
                verify=https_srv.client_ssl_context(),
            )
            assert res.skipped is False
            assert res.http_status == 301
            assert res.ics_content_type == "text/calendar"

            # 2. HTTP 302 instead of 301 -> refused.
            mode["http_status"] = 302
            with pytest.raises(PortalCheckError, match="302"):
                check_portal_ready(
                    https_srv.base_url,
                    probe_path="/abo/alles.ics",
                    http_base_override=http_srv.base_url,
                    verify=https_srv.client_ssl_context(),
                )
            mode["http_status"] = 301

            # 3. 301 redirecting to a different path -> refused.
            mode["wrong_loc"] = True
            with pytest.raises(PortalCheckError, match="same path"):
                check_portal_ready(
                    https_srv.base_url,
                    probe_path="/abo/alles.ics",
                    http_base_override=http_srv.base_url,
                    verify=https_srv.client_ssl_context(),
                )
            mode["wrong_loc"] = False

            # 4. .ics served as text/plain instead of text/calendar -> refused.
            mode["ics_ct"] = "text/plain; charset=utf-8"
            with pytest.raises(PortalCheckError, match="text/calendar"):
                check_portal_ready(
                    https_srv.base_url,
                    probe_path="/abo/alles.ics",
                    http_base_override=http_srv.base_url,
                    verify=https_srv.client_ssl_context(),
                )

            # 5. Fresh webspace (404 on /abo/alles.ics) with uploader -> uploads & deletes temp probe.
            mode["ics_ct"] = "text/calendar"
            webroot = tmp_path / "webroot"
            webroot.mkdir()

            def disk_https_route(req: RecordedRequest) -> MockResponse:
                target = webroot / req.path.lstrip("/")
                if target.is_file():
                    return MockResponse(
                        status=200,
                        body=target.read_bytes(),
                        headers={"Content-Type": "text/calendar; charset=utf-8"},
                    )
                return MockResponse(status=404, headers={"Content-Type": "text/html"})

            from termine.upload import LocalFolderUploader

            with (
                LocalHttpServer(disk_https_route, certs=certs) as disk_https,
                LocalHttpServer(
                    lambda req: MockResponse(
                        status=301, headers={"Location": f"{disk_https.base_url}{req.path}"}
                    )
                ) as disk_http,
            ):
                res_boot = check_portal_ready(
                    disk_https.base_url,
                    probe_path="/abo/alles.ics",
                    uploader=LocalFolderUploader(webroot),
                    http_base_override=disk_http.base_url,
                    verify=disk_https.client_ssl_context(),
                )
                assert res_boot.ics_content_type == "text/calendar"
                # Temporary probe file was cleaned up!
                assert not list((webroot / "abo").glob("probe-*.ics"))
