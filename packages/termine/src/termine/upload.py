"""Contract-scoped atomic upload interface and local-folder target for ``termine``.

Enforces the two-upload directory boundary of ``spec/termine.md``:
- The feeds' upload owns ONLY ``/abo/<slug>.ics``, ``/abo/<slug>.xml``,
  ``/termin/<uuid>.ics``, and ``/api/v1/{dates,feeds,sources}.json``.
- Everything else (``.htaccess``, HTML pages, ``/termin/<uuid>/index.html``,
  assets, foreign files) belongs to the page or server and is never listed,
  changed or deleted.
- Files are uploaded only when their content differs without ``DTSTAMP``
  (``.ics``) or ``written_at`` (``.json``), written whole under a temporary
  name, and atomically renamed into place.
- Only files previously written by this program (tracked in ``state_path`` or
  ``previously_managed``) are eligible for deletion when no longer produced.
"""

from __future__ import annotations

import json
import os
import re
import secrets
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from termine.ics import strip_dtstamp

_OWNED_ABO_RE = re.compile(r"^abo/[a-z0-9][a-z0-9-]*\.(?:ics|xml)$")
_OWNED_EVENT_ICS_RE = re.compile(
    r"^termin/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.ics$"
)
_OWNED_API_FILES: frozenset[str] = frozenset(
    {"api/v1/dates.json", "api/v1/feeds.json", "api/v1/sources.json"}
)


class UploadScopeError(ValueError):
    """Raised when an upload or delete targets a path outside the feeds contract."""


class FileUploader(Protocol):
    """Abstract upload target for published calendar files (local folder, FTP, SFTP)."""

    def read(self, rel_path: str) -> bytes | None:
        """Return existing bytes at ``rel_path`` (within owned paths), or ``None`` if absent."""

    def put_atomic(self, rel_path: str, data: bytes) -> None:
        """Write ``data`` whole under a temporary name in the target directory, then rename."""

    def delete(self, rel_path: str) -> None:
        """Delete a previously written file at ``rel_path`` (within owned paths)."""


@dataclass(frozen=True, slots=True)
class UploadReport:
    """Summary of one upload sync run."""

    uploaded: tuple[str, ...]
    skipped: tuple[str, ...]
    deleted: tuple[str, ...]
    managed: tuple[str, ...]


def normalize_rel_path(rel_path: str) -> str:
    """Strip a single leading slash without permitting traversal or backslashes."""
    cleaned = rel_path[1:] if rel_path.startswith("/") else rel_path
    if not cleaned or "\\" in cleaned or cleaned.startswith("/"):
        msg = f"Invalid relative upload path: {rel_path!r}"
        raise UploadScopeError(msg)
    parts = cleaned.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        msg = f"Unsafe relative upload path: {rel_path!r}"
        raise UploadScopeError(msg)
    return cleaned


def is_owned_feed_path(rel_path: str) -> bool:
    """Return True strictly for paths the contract assigns to the feeds' upload."""
    try:
        cleaned = normalize_rel_path(rel_path)
    except UploadScopeError:
        return False
    return (
        cleaned in _OWNED_API_FILES
        or _OWNED_ABO_RE.fullmatch(cleaned) is not None
        or _OWNED_EVENT_ICS_RE.fullmatch(cleaned) is not None
    )


def assert_owned_feed_path(rel_path: str) -> str:
    """Normalize ``rel_path`` and raise :class:`UploadScopeError` if outside contract scope."""
    cleaned = normalize_rel_path(rel_path)
    if not is_owned_feed_path(cleaned):
        msg = (
            f"Path {rel_path!r} lies outside the contract paths owned by the feeds upload "
            "(/abo/*.ics, /abo/*.xml, /termin/<uuid>.ics, /api/v1/{dates,feeds,sources}.json)"
        )
        raise UploadScopeError(msg)
    return cleaned


def _json_without_written_at(raw: bytes) -> dict[str, object] | None:
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except UnicodeDecodeError, json.JSONDecodeError:
        return None
    if not isinstance(parsed, dict):
        return None
    return {k: v for k, v in parsed.items() if k != "written_at"}


def files_equivalent(rel_path: str, existing: bytes | None, candidate: bytes) -> bool:
    """Return True when ``existing`` and ``candidate`` differ only in volatile timestamps.

    - ``.ics``: compares after stripping ``DTSTAMP`` lines.
    - ``.json``: compares parsed JSON objects excluding top-level ``written_at``.
    - ``.xml`` (and any other file): exact byte equality.
    """
    if existing is None:
        return False
    if rel_path.endswith(".ics"):
        try:
            return strip_dtstamp(existing) == strip_dtstamp(candidate)
        except UnicodeDecodeError:
            return False
    if rel_path.endswith(".json"):
        prev_obj = _json_without_written_at(existing)
        new_obj = _json_without_written_at(candidate)
        return prev_obj is not None and new_obj is not None and prev_obj == new_obj
    return existing == candidate


def _write_bytes_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.parent / f".{path.name}.tmp-{secrets.token_hex(8)}"
    fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
        tmp_path.replace(path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


class LocalFolderUploader:
    """``FileUploader`` writing atomically into a local directory (for tests and staging)."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()

    def _resolve_target(self, rel_path: str) -> Path:
        cleaned = assert_owned_feed_path(rel_path)
        # Check every path component BEFORE resolving so planted symlinks cannot escape or target page files.
        cur = self.root
        for part in cleaned.split("/"):
            cur = cur / part
            if cur.is_symlink():
                msg = f"Refusing to operate on symlink inside upload root: {cur}"
                raise UploadScopeError(msg)
        target = cur.resolve()
        if target == self.root or not target.is_relative_to(self.root):
            msg = f"Target path {rel_path!r} escapes upload root {self.root}"
            raise UploadScopeError(msg)
        return target

    def read(self, rel_path: str) -> bytes | None:
        """Read existing bytes for ``rel_path``, or ``None`` if absent."""
        target = self._resolve_target(rel_path)
        if not target.is_file():
            return None
        with target.open("rb") as handle:
            return handle.read()

    def put_atomic(self, rel_path: str, data: bytes) -> None:
        """Write ``data`` to a hidden temporary file beside ``rel_path``, then rename atomically."""
        target = self._resolve_target(rel_path)
        _write_bytes_atomic(target, data)

    def delete(self, rel_path: str) -> None:
        """Delete ``rel_path`` if it exists as a regular file inside owned scope."""
        target = self._resolve_target(rel_path)
        if target.is_file():
            target.unlink()


def load_upload_state(state_path: Path) -> frozenset[str]:
    """Read the set of relative paths previously written by this program."""
    if not state_path.is_file():
        return frozenset()
    raw = json.loads(state_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not isinstance(raw.get("managed"), list):
        msg = f"{state_path}: expected JSON object with 'managed' list"
        raise ValueError(msg)
    return frozenset(str(p) for p in raw["managed"])


def save_upload_state(state_path: Path, managed: Collection[str]) -> None:
    """Atomically write the set of relative paths currently managed by this program."""
    payload = json.dumps({"managed": sorted(managed)}, indent=2, ensure_ascii=False) + "\n"
    _write_bytes_atomic(state_path, payload.encode("utf-8"))


def sync_published_files(
    files: Mapping[str, bytes],
    uploader: FileUploader,
    *,
    state_path: Path | None = None,
    previously_managed: Collection[str] | None = None,
) -> UploadReport:
    """Sync ``files`` to ``uploader``: upload new/changed, delete only stale managed files.

    Validates EVERY key in ``files`` against contract scope BEFORE performing
    any read, write or delete. Never lists directories on the target and never
    deletes any file not present in the previously managed set.
    """
    normalized_files: dict[str, bytes] = {}
    for raw_key, data in files.items():
        clean_key = assert_owned_feed_path(raw_key)
        normalized_files[clean_key] = data

    prior_set: set[str] = set()
    if previously_managed is not None:
        prior_set.update(previously_managed)
    if state_path is not None:
        prior_set.update(load_upload_state(state_path))

    uploaded: list[str] = []
    skipped: list[str] = []
    deleted: list[str] = []

    if state_path is not None:
        # Before the first write: a run that breaks off must still know what it may have written.
        save_upload_state(state_path, prior_set | set(normalized_files))

    for rel_path in sorted(normalized_files):
        candidate = normalized_files[rel_path]
        existing = uploader.read(rel_path)
        if files_equivalent(rel_path, existing, candidate):
            skipped.append(rel_path)
        else:
            uploader.put_atomic(rel_path, candidate)
            uploaded.append(rel_path)

    for stale_path in sorted(prior_set - set(normalized_files)):
        clean_stale = assert_owned_feed_path(stale_path)
        if uploader.read(clean_stale) is not None:
            uploader.delete(clean_stale)
            deleted.append(clean_stale)

    managed = tuple(sorted(normalized_files))
    if state_path is not None:
        save_upload_state(state_path, managed)

    return UploadReport(
        uploaded=tuple(uploaded),
        skipped=tuple(skipped),
        deleted=tuple(deleted),
        managed=managed,
    )
