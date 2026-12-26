"""Ephemeral local IPv4 HTTP/HTTPS servers and TLS certificates for ``termine`` tests."""

from __future__ import annotations

import ipaddress
import ssl
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID


@dataclass(frozen=True)
class CertBundle:
    """Paths to an ephemeral CA and server certificate/key pair."""

    ca_pem: Path
    server_pem: Path
    server_key_pem: Path


def create_test_certs(
    directory: Path,
    *,
    common_name: str = "localhost",
    san_dns: tuple[str, ...] = ("localhost",),
    san_ips: tuple[str, ...] = ("127.0.0.1",),
    prefix: str = "test",
) -> CertBundle:
    """Generate a self-signed CA and a server certificate signed by that CA."""
    directory.mkdir(parents=True, exist_ok=True)
    now = datetime.now(UTC)

    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"{prefix}-ca")])
    ca_ski = x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key())
    ca_cert = (
        x509.CertificateBuilder()
        .subject_name(ca_name)
        .issuer_name(ca_name)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(hours=1))
        .not_valid_after(now + timedelta(days=2))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(ca_ski, critical=False)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .sign(ca_key, hashes.SHA256())
    )

    srv_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    srv_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])
    san_entries: list[x509.GeneralName] = [x509.DNSName(name) for name in san_dns]
    san_entries.extend(x509.IPAddress(ipaddress.ip_address(ip)) for ip in san_ips)
    srv_cert = (
        x509.CertificateBuilder()
        .subject_name(srv_name)
        .issuer_name(ca_name)
        .public_key(srv_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(hours=1))
        .not_valid_after(now + timedelta(days=2))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(srv_key.public_key()), critical=False
        )
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_subject_key_identifier(ca_ski),
            critical=False,
        )
        .add_extension(x509.SubjectAlternativeName(san_entries), critical=False)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=True,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]),
            critical=False,
        )
        .sign(ca_key, hashes.SHA256())
    )

    ca_pem = directory / f"{prefix}-ca.pem"
    server_pem = directory / f"{prefix}-server.pem"
    server_key_pem = directory / f"{prefix}-server.key"

    ca_pem.write_bytes(ca_cert.public_bytes(serialization.Encoding.PEM))
    server_pem.write_bytes(srv_cert.public_bytes(serialization.Encoding.PEM))
    server_key_pem.write_bytes(
        srv_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    return CertBundle(ca_pem=ca_pem, server_pem=server_pem, server_key_pem=server_key_pem)


@dataclass(frozen=True)
class RecordedRequest:
    """One HTTP request observed by the local test server."""

    method: str
    path: str
    headers: dict[str, str]
    client_ip: str


@dataclass(frozen=True)
class MockResponse:
    """Programmable HTTP response returned by a route handler."""

    status: int = 200
    body: bytes = b""
    headers: dict[str, str] | None = None
    delay_seconds: float = 0.0
    trickle_chunk_delay: float = 0.0


class LocalHttpServer:
    """Thread-backed local HTTP or HTTPS server bound strictly to ``127.0.0.1:0``."""

    def __init__(
        self,
        handler: Callable[[RecordedRequest], MockResponse],
        *,
        certs: CertBundle | None = None,
    ) -> None:
        self._route_handler = handler
        self._certs = certs
        self.requests: list[RecordedRequest] = []
        self._lock = threading.Lock()
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        assert self._server is not None
        return int(self._server.server_address[1])

    @property
    def base_url(self) -> str:
        scheme = "https" if self._certs is not None else "http"
        return f"{scheme}://127.0.0.1:{self.port}"

    def client_ssl_context(self) -> ssl.SSLContext:
        assert self._certs is not None
        return ssl.create_default_context(cafile=str(self._certs.ca_pem))

    def __enter__(self) -> LocalHttpServer:
        parent = self

        class _Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, _format: str, *_args: Any) -> None:
                return None

            def _handle(self, method: str) -> None:
                rec = RecordedRequest(
                    method=method,
                    path=self.path,
                    headers={k.lower(): v for k, v in self.headers.items()},
                    client_ip=str(self.client_address[0]),
                )
                with parent._lock:
                    parent.requests.append(rec)
                resp = parent._route_handler(rec)
                if resp.delay_seconds > 0:
                    time.sleep(resp.delay_seconds)
                body = resp.body if method != "HEAD" else b""
                self.send_response(resp.status)
                extra_headers = dict(resp.headers or {})
                has_cl = any(k.lower() == "content-length" for k in extra_headers)
                if not has_cl:
                    self.send_header("Content-Length", str(len(resp.body)))
                self.send_header("Connection", "close")
                for k, v in extra_headers.items():
                    self.send_header(k, v)
                self.end_headers()
                if body:
                    try:
                        if resp.trickle_chunk_delay > 0:
                            for idx in range(len(body)):
                                self.wfile.write(body[idx : idx + 1])
                                self.wfile.flush()
                                time.sleep(resp.trickle_chunk_delay)
                        else:
                            self.wfile.write(body)
                            self.wfile.flush()
                    except BrokenPipeError, ConnectionResetError, OSError:
                        return

            def do_GET(self) -> None:
                self._handle("GET")

            def do_HEAD(self) -> None:
                self._handle("HEAD")

        server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        if self._certs is not None:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.minimum_version = ssl.TLSVersion.TLSv1_2
            ctx.load_cert_chain(
                certfile=str(self._certs.server_pem),
                keyfile=str(self._certs.server_key_pem),
            )
            server.socket = ctx.wrap_socket(server.socket, server_side=True)
        self._server = server
        self._thread = threading.Thread(target=server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5.0)
