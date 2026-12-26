"""Minimal local explicit-FTPS test server with TLS verification and fault injection."""

from __future__ import annotations

import contextlib
import socket
import ssl
import threading
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ._http_test_server import CertBundle


class LocalFtpsServer:
    """Explicit FTPS (AUTH TLS + PROT P) test server bound to ``127.0.0.1:0``.

    Supports counting control connections, verifying that every data channel
    completes a TLS handshake under ``PROT P``, and injecting abrupt socket
    breaks at named steps (``RETR``, ``STOR_MID``, ``STOR_AFTER``, ``RNTO``,
    ``DELE``) to test crash recovery and second-run idempotency.
    """

    def __init__(
        self,
        root: Path,
        *,
        certs: CertBundle,
        user: str = "feeduser",
        password: str = "test-secret-pw",
        break_once_at: str | None = None,
        echo_password_on_fail: bool = False,
        retr_error_reply: str | None = None,
    ) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.certs = certs
        self.user = user
        self.password = password
        self._break_once_at = break_once_at
        self._echo_password_on_fail = echo_password_on_fail
        self._retr_error_reply = retr_error_reply

        self._lock = threading.Lock()
        self.connection_count = 0
        self.encrypted_data_transfers = 0
        self.commands_seen: list[str] = []

        self._stop = threading.Event()
        self._listen_sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self._ssl_ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        self._ssl_ctx.load_cert_chain(
            certfile=str(certs.server_pem),
            keyfile=str(certs.server_key_pem),
        )

    @property
    def port(self) -> int:
        assert self._listen_sock is not None
        return int(self._listen_sock.getsockname()[1])

    def set_break_once(self, step: str | None) -> None:
        with self._lock:
            self._break_once_at = step

    def _consume_break(self, step: str) -> bool:
        with self._lock:
            if self._break_once_at == step:
                self._break_once_at = None
                return True
            return False

    def __enter__(self) -> LocalFtpsServer:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", 0))
        sock.listen(16)
        sock.settimeout(0.2)
        self._listen_sock = sock
        self._thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self._stop.set()
        if self._listen_sock is not None:
            with contextlib.suppress(OSError):
                self._listen_sock.close()
        if self._thread is not None:
            self._thread.join(timeout=5.0)

    def _accept_loop(self) -> None:
        assert self._listen_sock is not None
        while not self._stop.is_set():
            try:
                client, _addr = self._listen_sock.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            with self._lock:
                self.connection_count += 1
            t = threading.Thread(target=self._serve_client, args=(client,), daemon=True)
            t.start()

    def _resolve_path(self, cwd: Path, arg: str) -> Path:
        raw = arg.strip()
        if raw.startswith("/"):
            candidate = (self.root / raw.lstrip("/")).resolve()
        else:
            candidate = (cwd / raw).resolve()
        if candidate != self.root and not candidate.is_relative_to(self.root):
            msg = "path escapes root"
            raise PermissionError(msg)
        return candidate

    def _serve_client(self, raw_sock: socket.socket) -> None:
        sock: socket.socket = raw_sock
        sock.settimeout(5.0)
        pasv_sock: socket.socket | None = None
        cwd = self.root
        authed_tls = False
        logged_in = False
        pending_user = ""
        prot_p = False
        rename_from: Path | None = None

        def send(line: str) -> None:
            sock.sendall((line + "\r\n").encode("utf-8"))

        def recv_line() -> str | None:
            buf = bytearray()
            while True:
                ch = sock.recv(1)
                if not ch:
                    return None
                buf.extend(ch)
                if buf.endswith(b"\n"):
                    return buf.decode("utf-8", errors="replace").strip("\r\n")

        def open_data() -> socket.socket:
            nonlocal pasv_sock
            assert pasv_sock is not None
            pasv_sock.settimeout(5.0)
            data_conn, _ = pasv_sock.accept()
            pasv_sock.close()
            pasv_sock = None
            data_conn.settimeout(5.0)
            if prot_p:
                wrapped = self._ssl_ctx.wrap_socket(data_conn, server_side=True)
                with self._lock:
                    self.encrypted_data_transfers += 1
                return wrapped
            return data_conn

        try:
            if self._consume_break("CONNECT"):
                return
            send("220 Local FTPS Test Server Ready")
            while not self._stop.is_set():
                line = recv_line()
                if line is None:
                    break
                cmd, _, arg = line.partition(" ")
                verb = cmd.upper()
                with self._lock:
                    self.commands_seen.append(verb)

                if verb == "AUTH":
                    if self._consume_break("AUTH"):
                        break
                    if arg.upper() in ("TLS", "SSL"):
                        send("234 Proceed with TLS")
                        sock = self._ssl_ctx.wrap_socket(sock, server_side=True)
                        authed_tls = True
                    else:
                        send("504 Unsupported AUTH")
                elif verb == "USER":
                    if not authed_tls:
                        send("530 TLS required")
                    else:
                        pending_user = arg
                        send("331 Password required")
                elif verb == "PASS":
                    if self._consume_break("LOGIN"):
                        break
                    if pending_user == self.user and arg == self.password:
                        logged_in = True
                        send("230 Logged in")
                    elif self._echo_password_on_fail:
                        send(f"530 Login incorrect for {arg}")
                    else:
                        send("530 Login incorrect")
                elif verb == "PBSZ":
                    send("200 PBSZ=0")
                elif verb == "PROT":
                    if arg.upper() == "P":
                        prot_p = True
                        send("200 Protection level set to Private")
                    else:
                        send("536 Only PROT P supported")
                elif verb == "QUIT":
                    send("221 Goodbye")
                    break
                elif not logged_in:
                    send("530 Not logged in")
                elif verb == "TYPE":
                    send("200 Type set")
                elif verb == "PWD":
                    rel = "/" + cwd.relative_to(self.root).as_posix()
                    if rel == "/.":
                        rel = "/"
                    send(f'257 "{rel}"')
                elif verb == "CWD":
                    try:
                        target = self._resolve_path(cwd, arg)
                        if target.is_dir():
                            cwd = target
                            send("250 Directory changed")
                        else:
                            send("550 Not a directory")
                    except PermissionError:
                        send("550 Permission denied")
                elif verb == "MKD":
                    if self._consume_break("MKD"):
                        break
                    try:
                        target = self._resolve_path(cwd, arg)
                        if target.exists():
                            send("550 Directory already exists")
                        else:
                            target.mkdir(parents=False, exist_ok=False)
                            send(f'257 "{arg}" created')
                    except OSError, PermissionError:
                        send("550 Could not create directory")
                elif verb == "PASV":
                    if pasv_sock is not None:
                        pasv_sock.close()
                    ps = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                    ps.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    ps.bind(("127.0.0.1", 0))
                    ps.listen(1)
                    pasv_sock = ps
                    p = ps.getsockname()[1]
                    send(f"227 Entering Passive Mode (127,0,0,1,{p >> 8},{p & 255}).")
                elif verb == "RETR":
                    if not prot_p or pasv_sock is None:
                        send("522 PROT P and PASV required")
                        continue
                    if self._retr_error_reply is not None:
                        send(self._retr_error_reply)
                        continue
                    try:
                        target = self._resolve_path(cwd, arg)
                    except PermissionError:
                        send("550 Permission denied")
                        continue
                    if not target.is_file():
                        send("550 File not found")
                        continue
                    if self._consume_break("RETR"):
                        break
                    send("150 Opening encrypted data connection")
                    data_conn = open_data()
                    try:
                        data_conn.sendall(target.read_bytes())
                        if isinstance(data_conn, ssl.SSLSocket):
                            with contextlib.suppress(OSError):
                                data_conn.unwrap()
                    finally:
                        data_conn.close()
                    send("226 Transfer complete")
                elif verb == "STOR":
                    if not prot_p or pasv_sock is None:
                        send("522 PROT P and PASV required")
                        continue
                    try:
                        target = self._resolve_path(cwd, arg)
                    except PermissionError:
                        send("550 Permission denied")
                        continue
                    send("150 Ready to receive")
                    data_conn = open_data()
                    buf = bytearray()
                    broken_mid = False
                    try:
                        while True:
                            chunk = data_conn.recv(4096)
                            if not chunk:
                                break
                            buf.extend(chunk)
                            if self._consume_break("STOR_MID"):
                                broken_mid = True
                                break
                        if not broken_mid and isinstance(data_conn, ssl.SSLSocket):
                            with contextlib.suppress(OSError):
                                data_conn.unwrap()
                    finally:
                        data_conn.close()
                    if broken_mid:
                        target.write_bytes(bytes(buf[: max(1, len(buf) // 2)]))
                        break
                    target.write_bytes(bytes(buf))
                    if self._consume_break("STOR_AFTER"):
                        break
                    send("226 Transfer complete")
                elif verb == "RNFR":
                    if self._consume_break("RNFR"):
                        break
                    try:
                        target = self._resolve_path(cwd, arg)
                        if target.exists():
                            rename_from = target
                            send("350 Ready for RNTO")
                        else:
                            send("550 Source not found")
                    except PermissionError:
                        send("550 Permission denied")
                elif verb == "RNTO":
                    if rename_from is None:
                        send("503 Bad sequence")
                        continue
                    if self._consume_break("RNTO"):
                        break
                    try:
                        target = self._resolve_path(cwd, arg)
                        rename_from.replace(target)
                        rename_from = None
                        send("250 Rename successful")
                    except OSError, PermissionError:
                        send("550 Rename failed")
                elif verb == "DELE":
                    if self._consume_break("DELE"):
                        break
                    try:
                        target = self._resolve_path(cwd, arg)
                        if target.is_file():
                            target.unlink()
                            send("250 File deleted")
                        else:
                            send("550 File not found")
                    except OSError, PermissionError:
                        send("550 Delete failed")
                else:
                    send("502 Command not implemented")
        except OSError, ssl.SSLError:
            pass
        finally:
            if pasv_sock is not None:
                with contextlib.suppress(OSError):
                    pasv_sock.close()
            with contextlib.suppress(OSError):
                sock.close()
