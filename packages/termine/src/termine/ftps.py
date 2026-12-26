"""Contract-scoped explicit FTPS uploader implementing :class:`termine.upload.FileUploader`.

Verifies the server certificate and hostname, encrypts both control and data
channels (``AUTH TLS`` + ``PBSZ 0`` + ``PROT P``), reuses one connection for
the entire run, writes atomically via sibling temporary file + rename, refuses
any path outside :func:`termine.upload.is_owned_feed_path` before opening a
connection, and never leaks the password in logs, representations or errors.
"""

from __future__ import annotations

import contextlib
import ftplib
import io
import secrets
import socket
import ssl
from typing import Any

from termine.config import FtpsSettings
from termine.upload import assert_owned_feed_path


class FtpsUploadError(RuntimeError):
    """Raised when an FTPS connection, TLS check, or file operation fails."""


def _scrub(text: str, password: str) -> str:
    if not password:
        return text
    return text.replace(password, "[redacted]")


class _EncryptedFtpTls(ftplib.FTP_TLS):
    """``ftplib.FTP_TLS`` enforcing encrypted data channels with TLS session reuse."""

    def ntransfercmd(
        self, cmd: str, rest: int | str | None = None
    ) -> tuple[socket.socket, int | None]:
        if not getattr(self, "_prot_p", False):
            msg = "Refusing unencrypted FTPS data channel (PROT P required)"
            raise FtpsUploadError(msg)
        conn, size = ftplib.FTP.ntransfercmd(self, cmd, rest)
        try:
            session = self.sock.session if isinstance(self.sock, ssl.SSLSocket) else None
            wrapped = self.context.wrap_socket(
                conn,
                server_hostname=self.host,
                session=session,
            )
        except Exception:
            conn.close()
            raise
        return wrapped, size


def _build_ssl_context(settings: FtpsSettings) -> ssl.SSLContext:
    ctx = ssl.create_default_context(
        cafile=str(settings.ca_file) if settings.ca_file is not None else None
    )
    ctx.check_hostname = True
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    return ctx


class FtpsUploader:
    """``FileUploader`` syncing contract-owned calendar files over explicit FTPS."""

    def __init__(
        self,
        settings: FtpsSettings,
        *,
        timeout_seconds: float = 30.0,
        ssl_context: ssl.SSLContext | None = None,
    ) -> None:
        self._settings = settings
        self._timeout_seconds = timeout_seconds
        self._ssl_context = ssl_context or _build_ssl_context(settings)
        self._ftp: _EncryptedFtpTls | None = None
        self._ensured_dirs: set[str] = set()

    def __repr__(self) -> str:
        return (
            f"FtpsUploader(host={self._settings.host!r}, port={self._settings.port}, "
            f"remote_dir={self._settings.remote_dir!r})"
        )

    def __enter__(self) -> FtpsUploader:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def _raise_scrubbed(self, action: str, exc: BaseException) -> FtpsUploadError:
        detail = _scrub(str(exc), self._settings.password)
        return FtpsUploadError(f"FTPS {action} failed: {type(exc).__name__}: {detail}")

    def _drop_connection(self) -> None:
        ftp = self._ftp
        self._ftp = None
        self._ensured_dirs.clear()
        if ftp is not None:
            try:
                ftp.close()
            except Exception:
                return

    def close(self) -> None:
        """Close the active FTPS connection cleanly if open."""
        ftp = self._ftp
        self._ftp = None
        self._ensured_dirs.clear()
        if ftp is None:
            return
        try:
            ftp.quit()
        except Exception:
            try:
                ftp.close()
            except Exception:
                return

    def _ensure_connected(self) -> _EncryptedFtpTls:
        if self._ftp is not None:
            return self._ftp
        ftp = _EncryptedFtpTls(context=self._ssl_context)
        try:
            ftp.connect(
                host=self._settings.host,
                port=self._settings.port,
                timeout=self._timeout_seconds,
            )
            ftp.auth()
            ftp.login(user=self._settings.user, passwd=self._settings.password)
            ftp.prot_p()
            ftp.set_pasv(True)
            ftp.voidcmd("TYPE I")
            if self._settings.remote_dir and self._settings.remote_dir not in (".", "./"):
                ftp.cwd(self._settings.remote_dir)
        except Exception as exc:
            with contextlib.suppress(Exception):
                ftp.close()
            raise self._raise_scrubbed("connect/login", exc) from None
        self._ftp = ftp
        return ftp

    def _ensure_parent_dirs(self, ftp: _EncryptedFtpTls, cleaned_rel_path: str) -> None:
        parts = cleaned_rel_path.split("/")[:-1]
        cur = ""
        for part in parts:
            cur = f"{cur}/{part}" if cur else part
            if cur in self._ensured_dirs:
                continue
            try:
                ftp.mkd(cur)
            except ftplib.error_perm as exc:
                # 550 / 521 indicates directory already exists; other codes fail.
                code = str(exc)[:3]
                if code not in ("550", "521"):
                    raise
            self._ensured_dirs.add(cur)

    def read(self, rel_path: str) -> bytes | None:
        """Read existing bytes for ``rel_path``, or ``None`` if absent on the server."""
        cleaned = assert_owned_feed_path(rel_path)
        ftp = self._ensure_connected()
        buf = io.BytesIO()
        try:
            ftp.retrbinary(f"RETR {cleaned}", buf.write)
        except ftplib.error_perm as exc:
            if str(exc).startswith("550"):
                return None
            self._drop_connection()
            raise self._raise_scrubbed(f"read {cleaned}", exc) from None
        except Exception as exc:
            self._drop_connection()
            raise self._raise_scrubbed(f"read {cleaned}", exc) from None
        return buf.getvalue()

    def put_atomic(self, rel_path: str, data: bytes) -> None:
        """Upload ``data`` whole to a sibling temporary file and atomically rename it."""
        cleaned = assert_owned_feed_path(rel_path)
        ftp = self._ensure_connected()
        parent, _, name = cleaned.rpartition("/")
        tmp_name = f".{name}.tmp-{secrets.token_hex(8)}"
        tmp_path = f"{parent}/{tmp_name}" if parent else tmp_name
        try:
            self._ensure_parent_dirs(ftp, cleaned)
            ftp.storbinary(f"STOR {tmp_path}", io.BytesIO(data))
            ftp.rename(tmp_path, cleaned)
        except Exception as exc:
            with contextlib.suppress(Exception):
                ftp.delete(tmp_path)
            self._drop_connection()
            raise self._raise_scrubbed(f"upload {cleaned}", exc) from None

    def delete(self, rel_path: str) -> None:
        """Delete a previously written owned file at ``rel_path``."""
        cleaned = assert_owned_feed_path(rel_path)
        ftp = self._ensure_connected()
        try:
            ftp.delete(cleaned)
        except ftplib.error_perm as exc:
            if str(exc).startswith("550"):
                return
            self._drop_connection()
            raise self._raise_scrubbed(f"delete {cleaned}", exc) from None
        except Exception as exc:
            self._drop_connection()
            raise self._raise_scrubbed(f"delete {cleaned}", exc) from None


def _is_ftps_uploader_protocol_check(obj: Any) -> bool:
    return hasattr(obj, "read") and hasattr(obj, "put_atomic") and hasattr(obj, "delete")
