"""Pre-read structural intake check for downloaded files.

Every downloaded file passes :func:`preflight_file` in the parent (size limit,
leading bytes, SHA-256 and reviewed ``[[intake.exceptions]]`` lookup — no
unpacking or parsing) and then :func:`check_file_contents` **inside** the
``bwrap`` sandbox worker before any reader or ``pdftotext`` opens it. Calling
:func:`check_file` directly starts the sandbox as well.

What this module is **not**: it is **not a virus scanner**. It does not match
malware signatures or scan arbitrary binary payloads; it enforces narrow
structural rules on expected file formats before handing a file to a sandboxed
reader.

For PDFs, :func:`_check_pdf` walks the document with ``pdfminer.six`` (the same
library used by the PDF readers) inside the sandbox worker, plus a raw-byte
second look for clear-text ``/JavaScript``, ``/JS`` and ``/Launch`` tokens.

Exceptions are never a switch or flag: an accepted exception must be declared
in the instance's configuration by lower-case SHA-256 hex digest together with
a non-empty reason (:class:`IntakeException`).

Each supported file kind is a single entry in :data:`FILE_KINDS`, so future
readers (for example iCalendar or JSON files) register their own entry without
changing callers.
"""

from __future__ import annotations

import hashlib
import io
import lzma
import re
import struct
import xml.etree.ElementTree as ET
import zipfile
import zlib
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO

from malenter._intake_text import (
    HTML_TAG_SCAN_CHARS as HTML_TAG_SCAN_CHARS,
)
from malenter._intake_text import (
    MAX_HTML_BYTES as MAX_HTML_BYTES,
)
from malenter._intake_text import (
    MAX_ICAL_BYTES as MAX_ICAL_BYTES,
)
from malenter._intake_text import (
    MAX_JS_BYTES as MAX_JS_BYTES,
)
from malenter._intake_text import (
    MAX_JSON_BYTES as MAX_JSON_BYTES,
)
from malenter._intake_text import (
    MAX_RSS_BYTES as MAX_RSS_BYTES,
)
from malenter._intake_text import (
    MAX_TEXT_LINE_CHARS as MAX_TEXT_LINE_CHARS,
)
from malenter._intake_text import (
    OLE2_MAGIC as _OLE2_MAGIC,
)
from malenter._intake_text import (
    ZIP_MAGICS as _ZIP_MAGICS,
)
from malenter._intake_text import (
    TextCheckError,
    check_csv_bytes,
    check_html,
    check_ical,
    check_ical_magic,
    check_js,
    check_json,
    check_json_magic,
    check_rss,
    check_rss_magic,
    check_text_magic,
)

MAX_FILE_BYTES: int = 500 * 1024 * 1024  # 500 MiB
MAX_UNPACKED_BYTES: int = 1024 * 1024 * 1024  # 1 GiB
MAX_COMPRESSION_RATIO: int = 200
MAX_ZIP_MEMBERS: int = 1000
MAX_PDF_NESTING_DEPTH: int = 256
MAX_XLSX_META_XML_BYTES: int = 4 * 1024 * 1024  # 4 MiB cap on [Content_Types].xml / .rels

_HASH_CHUNK_BYTES = 1 << 20
_DECOMPRESS_CHUNK_BYTES = 1 << 16
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class IntakeError(ValueError):
    """Raised when a downloaded file fails the structural intake check."""


class IntakeKindMismatchError(IntakeError):
    """Raised when a file's ending does not match the caller's expected file kind(s)."""


@dataclass(frozen=True)
class IntakeException:
    """One reviewed SHA-256 exception from an instance's ``instance.toml``."""

    sha256: str
    reason: str

    def __post_init__(self) -> None:
        if not isinstance(self.sha256, str) or not _SHA256_RE.fullmatch(self.sha256):
            msg = f"Intake exception sha256 must be 64 lower-case hex chars, got {self.sha256!r}"
            raise IntakeError(msg)
        if not isinstance(self.reason, str) or not self.reason.strip():
            msg = f"Intake exception for {self.sha256} must have a non-empty reason"
            raise IntakeError(msg)


@dataclass(frozen=True)
class IntakeResult:
    """Outcome of a passed preflight or full :func:`check_file` call."""

    path: Path
    kind: str
    sha256: str
    size_bytes: int
    excepted_reason: str | None = None


@dataclass(frozen=True)
class FileKindCheck:
    """One registered file-kind entry in :data:`FILE_KINDS`."""

    kind: str
    suffixes: tuple[str, ...]
    allow_suffixless: bool
    magic_checker: Callable[[bytes, str], None]
    checker: Callable[[Path, int, str], None]
    max_file_bytes: int = MAX_FILE_BYTES


def _refuse(display_name: str, reason: str) -> IntakeError:
    return IntakeError(f"{display_name}: {reason}")


def _sha256_path(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(_HASH_CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _normalize_exceptions(
    exceptions: Sequence[IntakeException] | Mapping[str, str],
) -> dict[str, str]:
    result: dict[str, str] = {}
    if isinstance(exceptions, Mapping):
        for sha256, reason in exceptions.items():
            entry = IntakeException(sha256=sha256, reason=reason)
            result[entry.sha256] = entry.reason
        return result
    for item in exceptions:
        if not isinstance(item, IntakeException):
            msg = f"Expected IntakeException, got {type(item).__name__}"
            raise IntakeError(msg)
        result[item.sha256] = item.reason
    return result


# ---------------------------------------------------------------------------
# Parent-only leading-byte checks (zero unpacking, zero parsing)
# ---------------------------------------------------------------------------


def _magic_pdf(head: bytes, display_name: str) -> None:
    if not head.startswith(b"%PDF-"):
        raise _refuse(display_name, "content does not match .pdf ending (missing %PDF- header)")


def _magic_xlsx(head: bytes, display_name: str) -> None:
    if not head.startswith(_ZIP_MAGICS):
        raise _refuse(
            display_name, "content does not match .xlsx ending (missing ZIP/OOXML signature)"
        )


def _magic_xls(head: bytes, display_name: str) -> None:
    if not head.startswith(_OLE2_MAGIC):
        raise _refuse(display_name, "content does not match .xls ending (missing OLE2 signature)")


def _magic_zip(head: bytes, display_name: str) -> None:
    if not head.startswith(_ZIP_MAGICS):
        raise _refuse(display_name, "content does not match .zip ending (missing ZIP signature)")


def _magic_csv(head: bytes, display_name: str) -> None:
    try:
        check_text_magic(head, display_name, kind_label="CSV")
    except TextCheckError as exc:
        raise IntakeError(str(exc)) from None


def _magic_html(head: bytes, display_name: str) -> None:
    try:
        check_text_magic(head, display_name, kind_label="HTML")
    except TextCheckError as exc:
        raise IntakeError(str(exc)) from None


def _magic_js(head: bytes, display_name: str) -> None:
    try:
        check_text_magic(head, display_name, kind_label="JS")
    except TextCheckError as exc:
        raise IntakeError(str(exc)) from None


def _magic_ical(head: bytes, display_name: str) -> None:
    try:
        check_ical_magic(head, display_name)
    except TextCheckError as exc:
        raise IntakeError(str(exc)) from None


def _magic_rss(head: bytes, display_name: str) -> None:
    try:
        check_rss_magic(head, display_name)
    except TextCheckError as exc:
        raise IntakeError(str(exc)) from None


def _magic_json(head: bytes, display_name: str) -> None:
    try:
        check_json_magic(head, display_name)
    except TextCheckError as exc:
        raise IntakeError(str(exc)) from None


# ---------------------------------------------------------------------------
# PDF structural inspection (pdfminer.six inside sandbox worker + raw scan)
# ---------------------------------------------------------------------------

_PDF_FORBIDDEN_NAMES: dict[str, str] = {
    "JavaScript": "PDF contains JavaScript (/JavaScript)",
    "JS": "PDF contains JavaScript (/JS)",
    "Launch": "PDF contains a launch action (/Launch)",
    "SubmitForm": "PDF contains a form submission action (/SubmitForm)",
    "ImportData": "PDF contains a form data import action (/ImportData)",
    "GoToE": "PDF contains an embedded jump action (/GoToE)",
    "XFA": "PDF contains an XFA form (/XFA)",
    "RichMedia": "PDF contains rich media (/RichMedia)",
    "RichMediaContent": "PDF contains rich media (/RichMediaContent)",
    "RichMediaSettings": "PDF contains rich media (/RichMediaSettings)",
    "RichMediaActivation": "PDF contains rich media (/RichMediaActivation)",
}

# Sub-dictionaries inside /Resources whose keys are arbitrary resource names
# (so a font or XObject resource legitimately named /AA is not an /AA trigger).
_PDF_RESOURCE_MAP_KEYS: frozenset[str] = frozenset(
    {"Font", "XObject", "ColorSpace", "ExtGState", "Pattern", "Shading", "Properties"}
)

# Trigger keys defined for PDF Additional Actions (/AA) dictionaries (ISO 32000-1 §12.6.3).
_PDF_AA_TRIGGER_KEYS: frozenset[str] = frozenset(
    {
        "O",
        "C",
        "E",
        "X",
        "D",
        "U",
        "Fo",
        "Bl",
        "PO",
        "PC",
        "PV",
        "PI",
        "K",
        "F",
        "V",
        "WC",
        "WS",
        "DS",
        "WP",
        "DP",
    }
)

# File specification name keys (ISO 32000-1 Table 44); every key present on a
# filespec with /EF must carry a .joboptions filename.
_PDF_FILESPEC_NAME_KEYS: tuple[str, ...] = ("UF", "F", "DOS", "Mac", "Unix")

# Second look on raw PDF bytes for long action names (/JavaScript, /Launch)
# whose chance collision rate in compressed streams is negligible. Short /JS
# (3 bytes) is checked by the pdfminer object walk instead so random bytes in
# compressed image or font streams never cause false refusals.
_PDF_RAW_FORBIDDEN_TOKEN_RE = re.compile(rb"/(?:JavaScript|Launch)(?=[\s/\[\]<>()%{}\x00]|$)")


def _decode_pdf_bytes_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, bytes):
        if value.startswith(b"\xfe\xff"):
            return value[2:].decode("utf-16-be", errors="replace")
        if value.startswith(b"\xff\xfe"):
            return value[2:].decode("utf-16-le", errors="replace")
        try:
            return value.decode("utf-8")
        except UnicodeDecodeError:
            return value.decode("latin-1", errors="replace")
    return ""


def _scan_pdf_raw_forbidden_tokens_stream(handle: BinaryIO, display_name: str) -> None:
    overlap = b""
    for chunk in iter(lambda: handle.read(_HASH_CHUNK_BYTES), b""):
        window = overlap + chunk
        match = _PDF_RAW_FORBIDDEN_TOKEN_RE.search(window)
        if match is not None:
            tok = match.group(0).decode("ascii", errors="replace")
            raise _refuse(display_name, f"PDF contains forbidden token {tok} in raw bytes")
        overlap = window[-32:]


def _xref_live_objids(xref: Any) -> Iterator[int]:
    """Yield every live (type 1 or 2) object id in ``xref``.

    Works around an upstream ``pdfminer.six`` bug in
    ``PDFXRefStream.get_objids()`` where multiple ``/Index`` ranges restart the
    entry offset at 0 instead of accumulating prior ranges' counts, which both
    yielded type-0 free slots (causing spurious ``PDFObjectNotFound``) and could
    skip live objects in later ranges.
    """
    from pdfminer.pdfdocument import PDFXRefStream
    from pdfminer.utils import nunpack

    if isinstance(xref, PDFXRefStream) and xref.entlen is not None and xref.data is not None:
        fl1 = xref.fl1
        if fl1 is None:
            return
        idx = 0
        for start, nobjs in xref.ranges:
            for i in range(nobjs):
                offset = xref.entlen * (idx + i)
                ent = xref.data[offset : offset + xref.entlen]
                if len(ent) == xref.entlen and nunpack(ent[:fl1], 1) in (1, 2):
                    yield start + i
            idx += nobjs
        return
    yield from xref.get_objids()


def _is_allowed_pdf_destination(
    val: Any, *, resolve1: Callable[[Any], Any], obj_ref_cls: type, literal_cls: type
) -> bool:
    target = resolve1(val)
    if isinstance(target, bytes):
        return bool(target)
    if isinstance(target, literal_cls):
        return True
    if not isinstance(target, list) or not target:
        return False
    first = target[0]
    if isinstance(first, (obj_ref_cls, int, dict, literal_cls)):
        return True
    return isinstance(first, bytes) and bool(first)


def _is_allowed_pdf_open_action(
    val: Any,
    *,
    resolve1: Callable[[Any], Any],
    obj_ref_cls: type,
    literal_cls: type,
    depth: int = 0,
    seen: set[int] | None = None,
) -> bool:
    if depth > 8:
        return False
    seen = seen if seen is not None else set()
    if isinstance(val, obj_ref_cls):
        if val.objid in seen:
            return False
        seen = seen | {val.objid}
    target = resolve1(val)
    if _is_allowed_pdf_destination(
        target, resolve1=resolve1, obj_ref_cls=obj_ref_cls, literal_cls=literal_cls
    ):
        return True
    if not isinstance(target, dict):
        return False
    action_type = resolve1(target.get("S"))
    if not (isinstance(action_type, literal_cls) and action_type.name == "GoTo"):
        return False
    dest = target.get("D")
    if dest is None or not _is_allowed_pdf_destination(
        dest, resolve1=resolve1, obj_ref_cls=obj_ref_cls, literal_cls=literal_cls
    ):
        return False
    nxt = target.get("Next")
    if nxt is None:
        return True
    resolved_next = resolve1(nxt)
    if isinstance(resolved_next, list):
        return all(
            _is_allowed_pdf_open_action(
                item,
                resolve1=resolve1,
                obj_ref_cls=obj_ref_cls,
                literal_cls=literal_cls,
                depth=depth + 1,
                seen=seen,
            )
            for item in resolved_next
        )
    return _is_allowed_pdf_open_action(
        resolved_next,
        resolve1=resolve1,
        obj_ref_cls=obj_ref_cls,
        literal_cls=literal_cls,
        depth=depth + 1,
        seen=seen,
    )


def _collect_pdf_resource_maps(
    roots: list[tuple[int | None, Any]],
    *,
    resolve1: Callable[[Any], Any],
    obj_ref_cls: type,
    stream_cls: type,
) -> tuple[set[int], set[int]]:
    """Collect ``(dict_ids, objids)`` of sub-dictionaries under any ``/Resources`` entry."""
    resource_map_dict_ids: set[int] = set()
    resource_map_objids: set[int] = set()
    seen: set[int] = set()
    for _oid, root_obj in roots:
        stack: list[tuple[Any, int]] = [(root_obj, 0)]
        while stack:
            val, depth = stack.pop()
            if depth > MAX_PDF_NESTING_DEPTH:
                continue
            if isinstance(val, stream_cls):
                val = val.attrs
            if isinstance(val, dict):
                cid = id(val)
                if cid in seen:
                    continue
                seen.add(cid)
                res_raw = val.get("Resources")
                if res_raw is not None:
                    res = resolve1(res_raw)
                    if isinstance(res, dict):
                        for rkey in _PDF_RESOURCE_MAP_KEYS:
                            if rkey not in res:
                                continue
                            rmap_raw = res[rkey]
                            if isinstance(rmap_raw, obj_ref_cls):
                                resource_map_objids.add(rmap_raw.objid)
                            rmap = resolve1(rmap_raw)
                            if isinstance(rmap, dict):
                                resource_map_dict_ids.add(id(rmap))
                for subval in val.values():
                    stack.append((subval, depth + 1))
            elif isinstance(val, (list, tuple)):
                cid = id(val)
                if cid in seen:
                    continue
                seen.add(cid)
                for item in val:
                    stack.append((item, depth + 1))
    return resource_map_dict_ids, resource_map_objids


def _is_allowed_pdf_aa_resource_entry(
    parent: dict[Any, Any],
    parent_oid: int | None,
    subval: Any,
    *,
    resource_map_dict_ids: set[int],
    resource_map_objids: set[int],
    resolve1: Callable[[Any], Any],
    literal_cls: type,
) -> bool:
    """Return True only when ``/AA`` is a harmless PDF resource name inside ``/Resources``."""
    is_resource_map = id(parent) in resource_map_dict_ids or (
        parent_oid is not None and parent_oid in resource_map_objids
    )
    if not is_resource_map:
        return False
    # Never allow /AA on a Catalog, Page, Annot, or Form Field even if aliased into /Resources.
    if any(k in parent for k in ("Type", "Subtype", "FT", "OpenAction")):
        return False
    resolved = resolve1(subval)
    if isinstance(resolved, dict):
        res_type = resolved.get("Type")
        if "S" in resolved and not (
            isinstance(res_type, literal_cls)
            and res_type.name in {"Font", "ExtGState", "Pattern", "Shading", "Group"}
        ):
            return False
        for trigger_key, trigger_val in resolved.items():
            if trigger_key in _PDF_AA_TRIGGER_KEYS:
                target = resolve1(trigger_val)
                if isinstance(target, dict) and "S" in target:
                    return False
    return True


def _check_pdf_stream(fh: BinaryIO, display_name: str) -> None:
    # Imported lazily here so only the sandbox worker ever imports pdfminer.
    from pdfminer.pdfdocument import PDFDocument
    from pdfminer.pdfparser import PDFParser
    from pdfminer.pdftypes import PDFObjRef, PDFStream, resolve1
    from pdfminer.psparser import PSLiteral

    fh.seek(0)
    _magic_pdf(fh.read(16), display_name)
    fh.seek(0)
    _scan_pdf_raw_forbidden_tokens_stream(fh, display_name)
    fh.seek(0)

    try:
        parser = PDFParser(fh)
        doc = PDFDocument(parser, fallback=False)

        live_ids: set[int] = set()
        for xref in doc.xrefs:
            live_ids.update(_xref_live_objids(xref))

        resolved_objects: dict[int, Any] = {}
        for oid in sorted(live_ids):
            try:
                resolved_objects[oid] = doc.getobj(oid)
            except Exception as exc:
                raise _refuse(
                    display_name, f"PDF object {oid} could not be resolved: {exc}"
                ) from exc
            if parser.curstack:
                raise _refuse(
                    display_name,
                    f"PDF object {oid} has unbalanced or unclosed syntax delimiters",
                )

        roots: list[tuple[int | None, Any]] = [
            (None, doc.catalog),
            *((None, xref.get_trailer()) for xref in doc.xrefs),
            *((oid, obj) for oid, obj in resolved_objects.items()),
        ]
        resource_map_dict_ids, resource_map_objids = _collect_pdf_resource_maps(
            roots,
            resolve1=resolve1,
            obj_ref_cls=PDFObjRef,
            stream_cls=PDFStream,
        )

        approved_ef_objids: set[int] = set()
        embedded_file_objids: set[int | None] = set()
        seen_containers: set[int] = set()

        for root_oid, root_obj in roots:
            stack: list[tuple[int | None, Any, int]] = [(root_oid, root_obj, 0)]
            while stack:
                cur_oid, val, depth = stack.pop()
                if depth > MAX_PDF_NESTING_DEPTH:
                    raise _refuse(
                        display_name,
                        f"PDF exceeds maximum container nesting depth ({MAX_PDF_NESTING_DEPTH})",
                    )
                if isinstance(val, PDFStream):
                    val = val.attrs
                if isinstance(val, dict):
                    cid = id(val)
                    if cid in seen_containers:
                        continue
                    seen_containers.add(cid)

                    for key, subval in val.items():
                        reason = _PDF_FORBIDDEN_NAMES.get(key)
                        if reason is not None:
                            raise _refuse(display_name, reason)

                        if key == "AA" and not _is_allowed_pdf_aa_resource_entry(
                            val,
                            cur_oid,
                            subval,
                            resource_map_dict_ids=resource_map_dict_ids,
                            resource_map_objids=resource_map_objids,
                            resolve1=resolve1,
                            literal_cls=PSLiteral,
                        ):
                            raise _refuse(
                                display_name,
                                "PDF contains automatic additional actions (/AA)",
                            )

                        if key == "OpenAction":
                            try:
                                allowed = _is_allowed_pdf_open_action(
                                    subval,
                                    resolve1=resolve1,
                                    obj_ref_cls=PDFObjRef,
                                    literal_cls=PSLiteral,
                                )
                            except Exception as exc:
                                raise _refuse(
                                    display_name,
                                    f"PDF /OpenAction could not be resolved: {exc}",
                                ) from exc
                            if not allowed:
                                raise _refuse(
                                    display_name,
                                    "PDF contains an automatic /OpenAction other than jumping to a page",
                                )

                        if key == "EF":
                            spec_names: list[str] = []
                            for name_key in _PDF_FILESPEC_NAME_KEYS:
                                if name_key not in val:
                                    continue
                                try:
                                    raw_name = resolve1(val[name_key])
                                except Exception as exc:
                                    raise _refuse(
                                        display_name,
                                        f"PDF filespec /{name_key} could not be resolved: {exc}",
                                    ) from exc
                                decoded = _decode_pdf_bytes_text(raw_name).strip()
                                if not decoded:
                                    raise _refuse(
                                        display_name,
                                        f"PDF contains an embedded file with an empty or "
                                        f"non-string /{name_key} name",
                                    )
                                spec_names.append(decoded)
                            if not spec_names:
                                raise _refuse(
                                    display_name,
                                    "PDF contains an embedded file other than .joboptions",
                                )
                            for fname in spec_names:
                                if not fname.lower().endswith(".joboptions"):
                                    raise _refuse(
                                        display_name,
                                        f"PDF contains an embedded file other than .joboptions ({fname})",
                                    )
                            try:
                                ef_dict = resolve1(subval)
                            except Exception as exc:
                                raise _refuse(
                                    display_name,
                                    f"PDF /EF dictionary could not be resolved: {exc}",
                                ) from exc
                            if not isinstance(ef_dict, dict):
                                raise _refuse(
                                    display_name, "PDF /EF entry is not a valid dictionary"
                                )
                            for ef_ref in ef_dict.values():
                                if isinstance(ef_ref, PDFObjRef):
                                    approved_ef_objids.add(ef_ref.objid)

                        stack.append((None, subval, depth + 1))

                    type_val = val.get("Type")
                    subtype_val = val.get("Subtype")
                    if (isinstance(type_val, PSLiteral) and type_val.name == "EmbeddedFile") or (
                        isinstance(subtype_val, PSLiteral) and subtype_val.name == "EmbeddedFile"
                    ):
                        embedded_file_objids.add(cur_oid)

                elif isinstance(val, (list, tuple)):
                    cid = id(val)
                    if cid in seen_containers:
                        continue
                    seen_containers.add(cid)
                    for item in val:
                        stack.append((None, item, depth + 1))

                elif isinstance(val, PSLiteral):
                    reason = _PDF_FORBIDDEN_NAMES.get(val.name)
                    if reason is not None:
                        raise _refuse(display_name, reason)

        for ef_oid in embedded_file_objids:
            if ef_oid is None or ef_oid not in approved_ef_objids:
                raise _refuse(
                    display_name,
                    "PDF contains an embedded file not bound to an allowed .joboptions filespec",
                )
    except IntakeError:
        raise
    except Exception as exc:
        raise _refuse(display_name, f"PDF could not be parsed: {exc}") from exc


def _check_pdf(path: Path, _file_size: int, display_name: str) -> None:
    with path.open("rb") as fh:
        _check_pdf_stream(fh, display_name)


# ---------------------------------------------------------------------------
# ZIP & XLSX structural inspection (streaming, bounded memory)
# ---------------------------------------------------------------------------

_XML_DTD_RE = re.compile(rb"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_XML_DTD_UTF16LE_RE = re.compile(
    rb"<\x00!\x00(?:\s\x00)*(?:D\x00O\x00C\x00T\x00Y\x00P\x00E\x00|E\x00N\x00T\x00I\x00T\x00Y\x00)",
    re.IGNORECASE,
)
_XML_DTD_UTF16BE_RE = re.compile(
    rb"\x00<\x00!(?:\x00\s)*(?:\x00D\x00O\x00C\x00T\x00Y\x00P\x00E|\x00E\x00N\x00T\x00I\x00T\x00Y)",
    re.IGNORECASE,
)

_XLSX_MACRO_CONTENT_RE = re.compile(
    rb"(?:vbaProject|macroEnabled|xlMacrosheet|xlIntlMacrosheet)", re.IGNORECASE
)
_XLSX_ACTIVEX_CONTENT_RE = re.compile(rb"(?:activeX|vnd\.ms-office\.activeX)", re.IGNORECASE)
_XLSX_EMBEDDED_CONTENT_RE = re.compile(
    rb"(?:oleObject|relationships/package|vnd\.openxmlformats-officedocument\.oleObject)",
    re.IGNORECASE,
)


def _check_zip_bomb(zf: zipfile.ZipFile, *, display_name: str, file_size: int) -> None:
    """Enforce member count plus declared and actual streamed decompression limits on a ZIP."""
    infos = zf.infolist()
    if len(infos) > MAX_ZIP_MEMBERS:
        raise _refuse(
            display_name,
            f"archive contains {len(infos)} members, exceeding limit {MAX_ZIP_MEMBERS}",
        )
    max_unpacked = min(MAX_UNPACKED_BYTES, max(file_size, 1) * MAX_COMPRESSION_RATIO)
    declared_total = 0
    for info in infos:
        declared_total += info.file_size
        if declared_total > MAX_UNPACKED_BYTES:
            raise _refuse(
                display_name,
                f"archive unpacks to more than 1 GB (declared {declared_total} bytes)",
            )
        if declared_total > max_unpacked:
            raise _refuse(
                display_name,
                f"archive unpacks to more than {MAX_COMPRESSION_RATIO}x its size "
                f"(declared {declared_total} bytes from {file_size} bytes)",
            )

    actual_total = 0
    for info in zf.infolist():
        if info.is_dir():
            continue
        try:
            with zf.open(info, "r") as stream:
                while True:
                    remaining = max_unpacked - actual_total + 1
                    chunk = stream.read(min(_DECOMPRESS_CHUNK_BYTES, remaining))
                    if not chunk:
                        break
                    actual_total += len(chunk)
                    if actual_total > MAX_UNPACKED_BYTES:
                        raise _refuse(display_name, "archive unpacks to more than 1 GB")
                    if actual_total > max_unpacked:
                        raise _refuse(
                            display_name,
                            f"archive unpacks to more than {MAX_COMPRESSION_RATIO}x its size "
                            f"({actual_total} bytes from {file_size} bytes)",
                        )
        except (
            zipfile.BadZipFile,
            zlib.error,
            lzma.LZMAError,
            EOFError,
            OSError,
            RuntimeError,
        ) as exc:
            raise _refuse(
                display_name, f"archive member {info.filename!r} is corrupt or encrypted: {exc}"
            ) from exc


def _check_zip(path: Path, file_size: int, display_name: str) -> None:
    with path.open("rb") as handle:
        _magic_zip(handle.read(4), display_name)
    try:
        with zipfile.ZipFile(path, "r") as zf:
            _check_zip_bomb(zf, display_name=display_name, file_size=file_size)
            seen_names: set[str] = set()
            for info in zf.infolist():
                name = info.filename
                low = name.lower()
                if low in seen_names:
                    raise _refuse(display_name, f"archive contains duplicate member {name!r}")
                seen_names.add(low)
                if info.is_dir() or "__MACOSX" in name.split("/"):
                    continue
                if low.endswith(".pdf"):
                    _check_pdf_stream(io.BytesIO(zf.read(info)), f"{display_name}:{name}")
                elif low.endswith(".csv"):
                    _check_csv_bytes(zf.read(info), f"{display_name}:{name}")
    except zipfile.BadZipFile as exc:
        raise _refuse(display_name, f"content is not a valid ZIP archive: {exc}") from exc


def _has_xml_dtd(raw: bytes) -> bool:
    return (
        _XML_DTD_RE.search(raw) is not None
        or _XML_DTD_UTF16LE_RE.search(raw) is not None
        or _XML_DTD_UTF16BE_RE.search(raw) is not None
    )


def _check_xlsx_meta_xml_streaming(
    zf: zipfile.ZipFile, info: zipfile.ZipInfo, *, display_name: str
) -> None:
    """Stream-parse an XLSX metadata XML part without building a full element tree."""
    name = info.filename
    try:
        with zf.open(info, "r") as stream:
            for _event, elem in ET.iterparse(stream, events=("start",)):
                for attr_val in elem.attrib.values():
                    attr_bytes = attr_val.encode("utf-8", errors="ignore")
                    if _XLSX_MACRO_CONTENT_RE.search(attr_bytes):
                        raise _refuse(display_name, f"workbook declares macro content in {name}")
                    if _XLSX_ACTIVEX_CONTENT_RE.search(attr_bytes):
                        raise _refuse(display_name, f"workbook declares ActiveX content in {name}")
                    if _XLSX_EMBEDDED_CONTENT_RE.search(attr_bytes):
                        raise _refuse(display_name, f"workbook declares embedded objects in {name}")
                elem.clear()
    except ET.ParseError as exc:
        raise _refuse(display_name, f"workbook contains malformed XML in {name}: {exc}") from exc


def _check_xlsx(path: Path, file_size: int, display_name: str) -> None:
    with path.open("rb") as handle:
        _magic_xlsx(handle.read(4), display_name)
    try:
        with zipfile.ZipFile(path, "r") as zf:
            _check_zip_bomb(zf, display_name=display_name, file_size=file_size)

            infos = zf.infolist()
            lower_names: set[str] = set()
            for info in infos:
                name = info.filename
                low = name.lower()
                if low in lower_names:
                    raise _refuse(
                        display_name, f"workbook contains duplicate archive member {name!r}"
                    )
                lower_names.add(low)
                if (
                    low.endswith("vbaproject.bin")
                    or low.endswith("vbadata.xml")
                    or low.startswith("xl/macrosheets/")
                    or low.startswith("xl/dialogsheets/")
                ):
                    raise _refuse(display_name, f"workbook contains macros ({name})")
                if low.startswith("xl/activex/") or "/activex/" in low:
                    raise _refuse(display_name, f"workbook contains ActiveX controls ({name})")
                if low.startswith("xl/embeddings/") or "/embeddings/" in low:
                    raise _refuse(display_name, f"workbook contains embedded objects ({name})")

            if "[content_types].xml" not in lower_names or not any(
                n.startswith("xl/") and n.endswith("workbook.xml") for n in lower_names
            ):
                raise _refuse(
                    display_name,
                    "content does not match .xlsx ending (missing [Content_Types].xml or xl/workbook.xml)",
                )

            for info in infos:
                if info.is_dir():
                    continue
                name = info.filename
                low = name.lower()
                is_meta_xml = low == "[content_types].xml" or low.endswith(".rels")
                overlap = b""
                member_bytes = 0
                with zf.open(info, "r") as stream:
                    for chunk in iter(lambda: stream.read(_DECOMPRESS_CHUNK_BYTES), b""):
                        member_bytes += len(chunk)
                        window = overlap + chunk
                        if _has_xml_dtd(window):
                            raise _refuse(
                                display_name,
                                f"workbook contains an XML document type declaration (DTD) in {name}",
                            )
                        if not is_meta_xml and (b"<Relationships" in window or b"<Types" in window):
                            is_meta_xml = True
                        if is_meta_xml:
                            if member_bytes > MAX_XLSX_META_XML_BYTES:
                                raise _refuse(
                                    display_name,
                                    f"workbook metadata XML {name} exceeds size limit "
                                    f"({MAX_XLSX_META_XML_BYTES} bytes)",
                                )
                            if _XLSX_MACRO_CONTENT_RE.search(window):
                                raise _refuse(
                                    display_name, f"workbook declares macro content in {name}"
                                )
                            if _XLSX_ACTIVEX_CONTENT_RE.search(window):
                                raise _refuse(
                                    display_name, f"workbook declares ActiveX content in {name}"
                                )
                            if _XLSX_EMBEDDED_CONTENT_RE.search(window):
                                raise _refuse(
                                    display_name, f"workbook declares embedded objects in {name}"
                                )
                        overlap = window[-64:]

                if is_meta_xml:
                    _check_xlsx_meta_xml_streaming(zf, info, display_name=display_name)
    except zipfile.BadZipFile as exc:
        raise _refuse(display_name, f"content is not a valid .xlsx OOXML archive: {exc}") from exc


# ---------------------------------------------------------------------------
# Legacy XLS (OLE2 Compound File Binary Format) structural inspection
# ---------------------------------------------------------------------------

_OLE2_FREESECT = 0xFFFFFFFF
_OLE2_ENDOFCHAIN = 0xFFFFFFFE
_OLE2_FATSECT = 0xFFFFFFFD
_OLE2_DIFSECT = 0xFFFFFFFC


def _read_ole2_directory_and_workbooks(
    data: bytes, *, display_name: str
) -> tuple[list[str], list[bytes]]:
    """Read OLE2 directory names and any Workbook/Book stream payloads (pure stdlib)."""
    if len(data) < 512 or not data.startswith(_OLE2_MAGIC):
        raise _refuse(display_name, "content does not match .xls ending (missing OLE2 signature)")
    sector_shift = struct.unpack_from("<H", data, 30)[0]
    if sector_shift not in (9, 12):
        raise _refuse(display_name, f"invalid OLE2 sector shift {sector_shift}")
    sector_size = 1 << sector_shift
    mini_sector_shift = struct.unpack_from("<H", data, 32)[0]
    mini_sector_size = 1 << mini_sector_shift if 4 <= mini_sector_shift <= 9 else 64
    first_dir_sect = struct.unpack_from("<I", data, 48)[0]
    mini_cutoff = struct.unpack_from("<I", data, 56)[0]
    first_minifat_sect = struct.unpack_from("<I", data, 60)[0]
    first_difat_sect = struct.unpack_from("<I", data, 68)[0]
    num_difat_sects = struct.unpack_from("<I", data, 72)[0]

    def _sector_bytes(sec_id: int) -> bytes:
        offset = (sec_id + 1) * sector_size
        if offset < 0 or offset + sector_size > len(data):
            raise _refuse(display_name, f"corrupt OLE2 sector index {sec_id}")
        return data[offset : offset + sector_size]

    fat_sect_ids: list[int] = [
        sec_id
        for sec_id in struct.unpack_from("<109I", data, 76)
        if sec_id not in (_OLE2_FREESECT, _OLE2_ENDOFCHAIN, _OLE2_FATSECT, _OLE2_DIFSECT)
    ]
    difat_cur = first_difat_sect
    difat_seen: set[int] = set()
    entries_per_sector = sector_size // 4
    while (
        difat_cur not in (_OLE2_FREESECT, _OLE2_ENDOFCHAIN)
        and len(difat_seen) < num_difat_sects
        and difat_cur not in difat_seen
    ):
        difat_seen.add(difat_cur)
        sec = _sector_bytes(difat_cur)
        vals = struct.unpack(f"<{entries_per_sector}I", sec)
        for sec_id in vals[:-1]:
            if sec_id not in (_OLE2_FREESECT, _OLE2_ENDOFCHAIN, _OLE2_FATSECT, _OLE2_DIFSECT):
                fat_sect_ids.append(sec_id)
        difat_cur = vals[-1]

    fat: list[int] = []
    for fat_sec in fat_sect_ids:
        sec = _sector_bytes(fat_sec)
        fat.extend(struct.unpack(f"<{entries_per_sector}I", sec))

    def _read_fat_chain(start_sect: int, size: int) -> bytes:
        out = bytearray()
        cur = start_sect
        seen: set[int] = set()
        while (
            cur not in (_OLE2_FREESECT, _OLE2_ENDOFCHAIN, _OLE2_FATSECT, _OLE2_DIFSECT)
            and cur not in seen
            and len(out) < size
        ):
            seen.add(cur)
            out.extend(_sector_bytes(cur))
            if cur >= len(fat):
                break
            cur = fat[cur]
        return bytes(out[:size])

    names: list[str] = []
    root_start = _OLE2_ENDOFCHAIN
    root_size = 0
    wb_entries: list[tuple[int, int]] = []
    dir_cur = first_dir_sect
    dir_seen: set[int] = set()
    while dir_cur not in (_OLE2_FREESECT, _OLE2_ENDOFCHAIN) and dir_cur not in dir_seen:
        dir_seen.add(dir_cur)
        sec = _sector_bytes(dir_cur)
        for off in range(0, sector_size, 128):
            obj_type = sec[off + 66]
            if obj_type == 0:
                continue
            name_len = struct.unpack_from("<H", sec, off + 64)[0]
            if 2 <= name_len <= 64:
                raw_name = sec[off : off + name_len - 2]
                entry_name = raw_name.decode("utf-16-le", errors="replace")
                names.append(entry_name)
                start_sect = struct.unpack_from("<I", sec, off + 116)[0]
                stream_size = struct.unpack_from("<I", sec, off + 120)[0]
                if obj_type == 5:
                    root_start = start_sect
                    root_size = stream_size
                elif obj_type == 2 and entry_name.lower() in ("workbook", "book"):
                    wb_entries.append((start_sect, stream_size))
        if dir_cur >= len(fat):
            break
        dir_cur = fat[dir_cur]

    minifat: list[int] | None = None
    mini_stream: bytes | None = None
    workbooks: list[bytes] = []
    for start_sect, stream_size in wb_entries:
        if stream_size == 0 or start_sect in (_OLE2_FREESECT, _OLE2_ENDOFCHAIN):
            continue
        if stream_size >= mini_cutoff or first_minifat_sect in (_OLE2_FREESECT, _OLE2_ENDOFCHAIN):
            workbooks.append(_read_fat_chain(start_sect, min(stream_size, len(data))))
        else:
            if minifat is None:
                raw_minifat = _read_fat_chain(first_minifat_sect, len(data))
                minifat = list(struct.unpack(f"<{len(raw_minifat) // 4}I", raw_minifat))
                mini_stream = _read_fat_chain(root_start, min(root_size, len(data)))
            assert mini_stream is not None
            buf = bytearray()
            cur = start_sect
            seen: set[int] = set()
            while (
                cur not in (_OLE2_FREESECT, _OLE2_ENDOFCHAIN)
                and cur not in seen
                and len(buf) < stream_size
            ):
                seen.add(cur)
                moff = cur * mini_sector_size
                if moff + mini_sector_size > len(mini_stream):
                    break
                buf.extend(mini_stream[moff : moff + mini_sector_size])
                if cur >= len(minifat):
                    break
                cur = minifat[cur]
            workbooks.append(bytes(buf[:stream_size]))
    return names, workbooks


def _check_biff_for_xlm_macros(stream: bytes, *, display_name: str) -> None:
    """Inspect BIFF5/BIFF8 Workbook records for Excel 4.0 macro sheets or VB modules."""
    pos = 0
    total = len(stream)
    while pos + 4 <= total:
        rec_id, rec_len = struct.unpack_from("<HH", stream, pos)
        payload_start = pos + 4
        payload_end = payload_start + rec_len
        if payload_end > total:
            break
        if rec_id == 0x0085 and rec_len >= 6:
            sheet_type = stream[payload_start + 5]
            if sheet_type in (0x01, 0x06):
                raise _refuse(display_name, "workbook contains Excel 4.0 macro sheet or VB module")
        elif rec_id == 0x0809 and rec_len >= 4:
            substream_type = struct.unpack_from("<H", stream, payload_start + 2)[0]
            if substream_type in (0x0040, 0x0006):
                raise _refuse(display_name, "workbook contains Excel 4.0 macro sheet or VB module")
        pos = payload_end


def _check_xls(path: Path, _file_size: int, display_name: str) -> None:
    data = path.read_bytes()
    names, workbooks = _read_ole2_directory_and_workbooks(data, display_name=display_name)
    lower_names = {name.lower() for name in names}
    if "workbook" not in lower_names and "book" not in lower_names:
        raise _refuse(
            display_name, "content does not match .xls ending (missing Workbook/Book OLE2 stream)"
        )
    for name in names:
        low = name.lower()
        if low in ("_vba_project_cur", "vba", "_vba_project", "macros"):
            raise _refuse(display_name, f"workbook contains macros ({name})")
        if low == "ctls":
            raise _refuse(display_name, f"workbook contains ActiveX controls ({name})")
        if low.startswith("mbd") or low in ("objectpool", "\x01ole10native", "package"):
            raise _refuse(display_name, f"workbook contains embedded objects ({name})")
    for wb_stream in workbooks:
        _check_biff_for_xlm_macros(wb_stream, display_name=display_name)


# ---------------------------------------------------------------------------
# Text structural inspection (CSV, HTML, JS — shared logic in _intake_text)
# ---------------------------------------------------------------------------


def _check_csv_bytes(raw: bytes, display_name: str) -> None:
    try:
        check_csv_bytes(raw, display_name)
    except TextCheckError as exc:
        raise IntakeError(str(exc)) from None


def _check_csv(path: Path, _file_size: int, display_name: str) -> None:
    _check_csv_bytes(path.read_bytes(), display_name)


def _check_html(path: Path, file_size: int, display_name: str) -> None:
    try:
        check_html(path, file_size, display_name)
    except TextCheckError as exc:
        raise IntakeError(str(exc)) from None


def _check_js(path: Path, file_size: int, display_name: str) -> None:
    try:
        check_js(path, file_size, display_name)
    except TextCheckError as exc:
        raise IntakeError(str(exc)) from None


def _check_ical(path: Path, file_size: int, display_name: str) -> None:
    try:
        check_ical(path, file_size, display_name)
    except TextCheckError as exc:
        raise IntakeError(str(exc)) from None


def _check_rss(path: Path, file_size: int, display_name: str) -> None:
    try:
        check_rss(path, file_size, display_name)
    except TextCheckError as exc:
        raise IntakeError(str(exc)) from None


def _check_json(path: Path, file_size: int, display_name: str) -> None:
    try:
        check_json(path, file_size, display_name)
    except TextCheckError as exc:
        raise IntakeError(str(exc)) from None


# ---------------------------------------------------------------------------
# File-kind registry, parent preflight, worker check and sandboxed entry point
# ---------------------------------------------------------------------------

FILE_KINDS: Mapping[str, FileKindCheck] = {
    "pdf": FileKindCheck(
        kind="pdf",
        suffixes=(".pdf",),
        allow_suffixless=False,
        magic_checker=_magic_pdf,
        checker=_check_pdf,
    ),
    "xlsx": FileKindCheck(
        kind="xlsx",
        suffixes=(".xlsx",),
        allow_suffixless=False,
        magic_checker=_magic_xlsx,
        checker=_check_xlsx,
    ),
    "xls": FileKindCheck(
        kind="xls",
        suffixes=(".xls",),
        allow_suffixless=False,
        magic_checker=_magic_xls,
        checker=_check_xls,
    ),
    "csv": FileKindCheck(
        kind="csv",
        suffixes=(".csv",),
        allow_suffixless=True,
        magic_checker=_magic_csv,
        checker=_check_csv,
    ),
    "zip": FileKindCheck(
        kind="zip",
        suffixes=(".zip",),
        allow_suffixless=False,
        magic_checker=_magic_zip,
        checker=_check_zip,
    ),
    "html": FileKindCheck(
        kind="html",
        suffixes=(".html", ".htm"),
        allow_suffixless=False,
        magic_checker=_magic_html,
        checker=_check_html,
        max_file_bytes=MAX_HTML_BYTES,
    ),
    "js": FileKindCheck(
        kind="js",
        suffixes=(".js",),
        allow_suffixless=False,
        magic_checker=_magic_js,
        checker=_check_js,
        max_file_bytes=MAX_JS_BYTES,
    ),
    "ical": FileKindCheck(
        kind="ical",
        suffixes=(".ics", ".ical"),
        allow_suffixless=False,
        magic_checker=_magic_ical,
        checker=_check_ical,
        max_file_bytes=MAX_ICAL_BYTES,
    ),
    "rss": FileKindCheck(
        kind="rss",
        suffixes=(".rss", ".xml"),
        allow_suffixless=False,
        magic_checker=_magic_rss,
        checker=_check_rss,
        max_file_bytes=MAX_RSS_BYTES,
    ),
    "json": FileKindCheck(
        kind="json",
        suffixes=(".json",),
        allow_suffixless=False,
        magic_checker=_magic_json,
        checker=_check_json,
        max_file_bytes=MAX_JSON_BYTES,
    ),
}

_SUFFIX_TO_KIND: dict[str, str] = {
    suffix: entry.kind for entry in FILE_KINDS.values() for suffix in entry.suffixes
}


def _refuse_kind_mismatch(display_name: str, reason: str) -> IntakeKindMismatchError:
    return IntakeKindMismatchError(f"{display_name}: {reason}")


def _resolve_kind(path: Path, expected_kind: str | Sequence[str] | None) -> FileKindCheck:
    suffix = path.suffix.lower()
    if expected_kind is not None:
        if isinstance(expected_kind, str):
            kinds: tuple[str, ...] = (expected_kind,)
        else:
            kinds = tuple(expected_kind)
            if not kinds:
                raise _refuse(path.name, "expected file kind list must not be empty")
        entries: list[FileKindCheck] = []
        for raw_kind in kinds:
            key = raw_kind.lower()
            if key not in FILE_KINDS:
                allowed = ", ".join(sorted(FILE_KINDS))
                raise _refuse(
                    path.name, f"unsupported file kind {raw_kind!r} (expected one of {allowed})"
                )
            entries.append(FILE_KINDS[key])
        for entry in entries:
            if (suffix and suffix in entry.suffixes) or (not suffix and entry.allow_suffixless):
                return entry
        expected_suffixes = ", ".join(dict.fromkeys(s for e in entries for s in e.suffixes))
        if len(entries) == 1:
            kind_desc = repr(entries[0].kind)
            label = f"expected kind {kind_desc} ({expected_suffixes})"
        else:
            kinds_desc = ", ".join(repr(e.kind) for e in entries)
            label = f"expected kind in ({kinds_desc}) ({expected_suffixes})"
        if not suffix:
            raise _refuse_kind_mismatch(
                path.name, f"file has no ending; expected {expected_suffixes} for {label}"
            )
        raise _refuse_kind_mismatch(path.name, f"file ending {suffix!r} does not match {label}")

    if not suffix or suffix not in _SUFFIX_TO_KIND:
        supported = ", ".join(sorted(_SUFFIX_TO_KIND))
        raise _refuse(
            path.name,
            f"unsupported file ending {suffix!r} (supported endings: {supported})",
        )
    return FILE_KINDS[_SUFFIX_TO_KIND[suffix]]


def preflight_file(
    path: Path,
    *,
    kind: str | Sequence[str] | None = None,
    exceptions: Sequence[IntakeException] | Mapping[str, str] = (),
) -> IntakeResult:
    """Run parent-side preflight checks only: existence, size, leading bytes, SHA-256 and exceptions.

    Unpacks and parses nothing. All structural inspection runs inside the
    ``bwrap`` sandbox worker via :func:`check_file_contents`.
    """
    if not path.is_file():
        raise _refuse(path.name, "file not found")

    exception_map = _normalize_exceptions(exceptions)
    file_size = path.stat().st_size

    if file_size > MAX_FILE_BYTES:
        if exception_map:
            digest = _sha256_path(path)
            if digest in exception_map:
                entry = _resolve_kind(path, kind)
                return IntakeResult(
                    path=path,
                    kind=entry.kind,
                    sha256=digest,
                    size_bytes=file_size,
                    excepted_reason=exception_map[digest],
                )
        raise _refuse(
            path.name,
            f"file size ({file_size} bytes) exceeds maximum allowed {MAX_FILE_BYTES} bytes (500 MB)",
        )

    entry = _resolve_kind(path, kind)

    if file_size > entry.max_file_bytes:
        if exception_map:
            digest = _sha256_path(path)
            if digest in exception_map:
                return IntakeResult(
                    path=path,
                    kind=entry.kind,
                    sha256=digest,
                    size_bytes=file_size,
                    excepted_reason=exception_map[digest],
                )
        limit_mib = entry.max_file_bytes // (1024 * 1024)
        raise _refuse(
            path.name,
            f"file size ({file_size} bytes) exceeds maximum allowed {entry.max_file_bytes} bytes "
            f"({limit_mib} MiB) for {entry.kind}",
        )

    digest = _sha256_path(path)

    if digest in exception_map:
        return IntakeResult(
            path=path,
            kind=entry.kind,
            sha256=digest,
            size_bytes=file_size,
            excepted_reason=exception_map[digest],
        )

    with path.open("rb") as handle:
        head = handle.read(16)
    entry.magic_checker(head, path.name)

    return IntakeResult(
        path=path,
        kind=entry.kind,
        sha256=digest,
        size_bytes=file_size,
    )


def check_file_contents(
    path: Path,
    *,
    kind: str,
    display_name: str | None = None,
) -> None:
    """Run deep structural inspection on ``path`` inside the ``bwrap`` sandbox worker."""
    label = display_name or path.name
    entry = FILE_KINDS.get(kind.lower())
    if entry is None:
        allowed = ", ".join(sorted(FILE_KINDS))
        raise _refuse(label, f"unsupported file kind {kind!r} (expected one of {allowed})")
    file_size = path.stat().st_size
    if file_size > entry.max_file_bytes:
        limit_mib = entry.max_file_bytes // (1024 * 1024)
        raise _refuse(
            label,
            f"file size ({file_size} bytes) exceeds maximum allowed {entry.max_file_bytes} bytes "
            f"({limit_mib} MiB) for {entry.kind}",
        )
    entry.checker(path, file_size, label)


def check_file(
    path: Path,
    *,
    kind: str | None = None,
    exceptions: Sequence[IntakeException] | Mapping[str, str] = (),
) -> IntakeResult:
    """Validate a downloaded file's structure inside the ``bwrap`` sandbox.

    This check is **not a virus scanner**. It verifies file size, leading bytes
    and SHA-256 exceptions in the parent, then inspects the file's full
    structure inside ``bwrap`` (PDF JavaScript/launch/form submission/XFA/rich
    media/disallowed embedded files/non-GoTo automatic actions via
    ``pdfminer.six``; workbook duplicate members/macros/ActiveX/embedded
    objects/XML DTDs; archive bombs exceeding 200x or 1 GB; text encoding,
    control-byte, line-length and HTML/JS structural rules; files above their
    kind's size limit).

    Args:
        path: Path to the downloaded file on disk.
        kind: Optional expected file kind (one of :data:`FILE_KINDS`, e.g.
            ``"pdf"``, ``"xlsx"``, ``"xls"``, ``"csv"``, ``"zip"``, ``"html"``,
            ``"js"``). When omitted, inferred strictly from ``path.suffix``.
        exceptions: Reviewed instance exceptions keyed by lower-case SHA-256
            with a non-empty reason (:class:`IntakeException` sequence or
            ``{sha256: reason}`` mapping). Never a boolean bypass switch.

    Returns:
        :class:`IntakeResult` carrying the resolved kind, SHA-256 hex digest,
        byte size and, when matched by a declared exception, its reason.

    Raises:
        IntakeError: If ``path`` is missing, exceeds the size limit, fails any
            structural check, or has an invalid exception entry.
        SandboxUnavailableError: If ``bwrap`` is missing or cannot start.
        SandboxError: If the check times out or exhausts sandbox limits.
    """
    from malenter.sandbox import check_file_in_sandbox

    return check_file_in_sandbox(path, kind=kind, exceptions=exceptions)
