"""Pre-read structural intake check for downloaded files (standard library only).

Every downloaded file passes :func:`check_file` before any format parser opens
it. The check refuses files whose content disagrees with their extension, PDFs
with active content or disallowed embedded files, workbooks with macros,
ActiveX, embedded objects or XML document type declarations, archive bombs
(unpacked size exceeding 200x the file size or 1 GB), and files above 500 MB.

What this module is **not**: it is **not a virus scanner**. It does not match
malware signatures or scan arbitrary binary payloads; it enforces narrow
structural rules on expected file formats before handing a file to a sandboxed
reader.

Exceptions are never a switch or flag: an accepted exception must be declared
in the instance's configuration by lower-case SHA-256 hex digest together with
a non-empty reason (:class:`IntakeException`).

Each supported file kind is a single entry in :data:`FILE_KINDS`, so future
readers (for example HTML or iCalendar files) register their own entry without
changing callers.
"""

from __future__ import annotations

import hashlib
import lzma
import re
import struct
import xml.etree.ElementTree as ET
import zipfile
import zlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

MAX_FILE_BYTES: int = 500 * 1024 * 1024  # 500 MiB
MAX_UNPACKED_BYTES: int = 1024 * 1024 * 1024  # 1 GiB
MAX_COMPRESSION_RATIO: int = 200
MAX_PDF_OBJSTM_BYTES: int = 16 * 1024 * 1024  # 16 MiB total unpacked /ObjStm
MAX_PDF_TOKENS: int = 2_000_000
MAX_PDF_NESTING_DEPTH: int = 128

_HASH_CHUNK_BYTES = 1 << 20
_DECOMPRESS_CHUNK_BYTES = 1 << 16
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

_OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_ZIP_MAGICS = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")
_BINARY_MAGICS: tuple[tuple[bytes, str], ...] = (
    (b"%PDF-", "PDF"),
    (b"PK\x03\x04", "ZIP archive"),
    (b"PK\x05\x06", "ZIP archive"),
    (_OLE2_MAGIC, "OLE2 compound document"),
    (b"\x7fELF", "ELF binary"),
    (b"MZ", "PE/DOS executable"),
    (b"\x89PNG\r\n\x1a\n", "PNG image"),
    (b"\xff\xd8\xff", "JPEG image"),
    (b"GIF87a", "GIF image"),
    (b"GIF89a", "GIF image"),
    (b"\x1f\x8b", "gzip archive"),
    (b"BZh", "bzip2 archive"),
    (b"\xfd7zXZ\x00", "xz archive"),
    (b"Rar!", "RAR archive"),
    (b"7z\xbc\xaf'\x1c", "7z archive"),
)


class IntakeError(ValueError):
    """Raised when a downloaded file fails the structural intake check."""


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
    """Outcome of a passed :func:`check_file` call."""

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
    checker: Callable[[Path, int], None]


def _refuse(path: Path, reason: str) -> IntakeError:
    return IntakeError(f"{path.name}: {reason}")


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
        for digest, reason in exceptions.items():
            entry = IntakeException(sha256=digest, reason=reason)
            result[entry.sha256] = entry.reason.strip()
        return result
    for entry in exceptions:
        if not isinstance(entry, IntakeException):
            msg = f"Expected IntakeException, got {type(entry).__name__}"
            raise IntakeError(msg)
        if entry.sha256 in result:
            msg = f"Duplicate intake exception for sha256 {entry.sha256}"
            raise IntakeError(msg)
        result[entry.sha256] = entry.reason.strip()
    return result


# ---------------------------------------------------------------------------
# PDF structural inspection (pure stdlib)
# ---------------------------------------------------------------------------

_PDF_WS = frozenset(b" \t\r\n\f\x00")
_PDF_DELIMS = frozenset(b"()<>[]{}/%")
_PDF_STOP = _PDF_WS | _PDF_DELIMS
_HEX_BYTES = frozenset(b"0123456789abcdefABCDEF")

_PDF_FORBIDDEN_NAMES: dict[str, str] = {
    "/JavaScript": "PDF contains JavaScript (/JavaScript)",
    "/JS": "PDF contains JavaScript (/JS)",
    "/Launch": "PDF contains a launch action (/Launch)",
    "/SubmitForm": "PDF contains a form submission action (/SubmitForm)",
    "/XFA": "PDF contains an XFA form (/XFA)",
    "/RichMedia": "PDF contains rich media (/RichMedia)",
    "/RichMediaContent": "PDF contains rich media (/RichMediaContent)",
    "/RichMediaSettings": "PDF contains rich media (/RichMediaSettings)",
    "/RichMediaActivation": "PDF contains rich media (/RichMediaActivation)",
    "/RichMediaDeactivation": "PDF contains rich media (/RichMediaDeactivation)",
}

_PDF_PAGE_DEST_OPERATORS = frozenset(
    {"/XYZ", "/Fit", "/FitH", "/FitV", "/FitR", "/FitB", "/FitBH", "/FitBV"}
)
_PDF_FILENAME_KEYS = frozenset({"/UF", "/F", "/DOS", "/Mac", "/Unix"})


@dataclass(frozen=True, slots=True)
class _PdfTok:
    kind: str  # "NAME", "STR", "HEX", "DICT_START", "DICT_END", "ARR_START", "ARR_END", "WORD"
    value: object


def _decode_pdf_name(raw: bytes) -> str:
    """Decode PDF ``#xx`` hex escapes inside a Name token (without leading ``/``)."""
    out = bytearray()
    idx = 0
    length = len(raw)
    while idx < length:
        byte = raw[idx]
        if (
            byte == 0x23  # '#'
            and idx + 2 < length
            and raw[idx + 1] in _HEX_BYTES
            and raw[idx + 2] in _HEX_BYTES
        ):
            out.append(int(raw[idx + 1 : idx + 3], 16))
            idx += 3
        else:
            out.append(byte)
            idx += 1
    return "/" + out.decode("latin-1")


def _decode_pdf_literal_string(raw: bytes) -> bytes:
    """Decode escape sequences inside a PDF literal string (outer parens stripped)."""
    out = bytearray()
    idx = 0
    length = len(raw)
    escapes = {
        ord("n"): 0x0A,
        ord("r"): 0x0D,
        ord("t"): 0x09,
        ord("b"): 0x08,
        ord("f"): 0x0C,
        ord("("): ord("("),
        ord(")"): ord(")"),
        ord("\\"): ord("\\"),
    }
    while idx < length:
        byte = raw[idx]
        if byte != 0x5C:  # '\\'
            out.append(byte)
            idx += 1
            continue
        idx += 1
        if idx >= length:
            break
        nxt = raw[idx]
        if nxt == 0x0D:
            idx += 2 if idx + 1 < length and raw[idx + 1] == 0x0A else 1
        elif nxt == 0x0A:
            idx += 1
        elif nxt in escapes:
            out.append(escapes[nxt])
            idx += 1
        elif 0x30 <= nxt <= 0x37:
            oct_digits = bytes([nxt])
            idx += 1
            for _ in range(2):
                if idx < length and 0x30 <= raw[idx] <= 0x37:
                    oct_digits += bytes([raw[idx]])
                    idx += 1
                else:
                    break
            out.append(int(oct_digits, 8) & 0xFF)
        else:
            out.append(nxt)
            idx += 1
    return bytes(out)


def _decode_pdf_hex_string(raw: bytes) -> bytes:
    cleaned = bytes(b for b in raw if b in _HEX_BYTES)
    if len(cleaned) % 2 == 1:
        cleaned += b"0"
    return bytes.fromhex(cleaned.decode("ascii"))


def _decode_pdf_text_bytes(raw: bytes) -> str:
    if raw.startswith(b"\xfe\xff"):
        try:
            return raw[2:].decode("utf-16-be")
        except UnicodeDecodeError:
            return raw[2:].decode("utf-16-be", errors="replace")
    if raw.startswith(b"\xff\xfe"):
        try:
            return raw[2:].decode("utf-16-le")
        except UnicodeDecodeError:
            return raw[2:].decode("utf-16-le", errors="replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


_PDF_TOKEN_RE = re.compile(
    rb"%[^\r\n]*"
    rb"|/[#0-9A-Za-z!$&'*+,\-.:;=?@^_`|~]+"
    rb"|/[^\s()<>[\]{}/%]+"
    rb"|<<|>>|\[|\]|\(|\)|<[0-9A-Fa-f\s]*>"
    rb"|[^\s()<>[\]{}/%]+"
)


def _tokenize_pdf_bytes(
    data: bytes,
    *,
    path: Path,
    max_tokens: int = MAX_PDF_TOKENS,
) -> list[_PdfTok]:
    """Tokenize non-stream PDF object bytes into names, strings, dicts, arrays and words.

    Fails closed on unterminated literal strings or excessive token counts.
    """
    tokens: list[_PdfTok] = []
    pos = 0
    length = len(data)
    find_match = _PDF_TOKEN_RE.search
    while pos < length:
        match = find_match(data, pos)
        if match is None:
            break
        raw = match.group(0)
        b0 = raw[0]
        if b0 == 0x25:  # '%' comment
            pos = match.end()
            continue
        if len(tokens) >= max_tokens:
            raise _refuse(path, f"PDF exceeds structural token limit ({max_tokens})")
        if b0 == 0x2F:  # '/' name
            name_bytes = raw[1:]
            decoded = (
                _decode_pdf_name(name_bytes)
                if 0x23 in name_bytes
                else "/" + name_bytes.decode("latin-1")
            )
            tokens.append(_PdfTok("NAME", decoded))
            pos = match.end()
            continue
        if b0 == 0x28:  # '(' literal string (scan balanced parens + escapes)
            depth = 1
            start = match.end()
            idx = start
            while idx < length and depth > 0:
                ch = data[idx]
                if ch == 0x5C:  # '\\'
                    idx += 2
                    continue
                if ch == 0x28:
                    depth += 1
                elif ch == 0x29:
                    depth -= 1
                    if depth == 0:
                        break
                idx += 1
            if depth != 0:
                raise _refuse(path, "PDF contains an unterminated literal string")
            tokens.append(_PdfTok("STR", _decode_pdf_literal_string(data[start:idx])))
            pos = idx + 1
            continue
        if raw == b"<<":
            tokens.append(_PdfTok("DICT_START", "<<"))
            pos = match.end()
            continue
        if raw == b">>":
            tokens.append(_PdfTok("DICT_END", ">>"))
            pos = match.end()
            continue
        if raw == b"[":
            tokens.append(_PdfTok("ARR_START", "["))
            pos = match.end()
            continue
        if raw == b"]":
            tokens.append(_PdfTok("ARR_END", "]"))
            pos = match.end()
            continue
        if b0 == 0x3C:  # '<hex>'
            tokens.append(_PdfTok("HEX", _decode_pdf_hex_string(raw[1:-1])))
            pos = match.end()
            continue
        if b0 == 0x29:  # stray ')'
            pos = match.end()
            continue
        tokens.append(_PdfTok("WORD", raw.decode("latin-1")))
        pos = match.end()
    return tokens


def _parse_pdf_value(
    tokens: Sequence[_PdfTok],
    pos: int,
    *,
    path: Path,
) -> tuple[object, int]:
    """Iteratively parse one PDF value (dict, array, ref, primitive) starting at ``pos``."""
    n_toks = len(tokens)
    if pos >= n_toks:
        return None, pos

    # Stack entries: ["DICT", dict_obj, pending_key_or_none] | ["ARR", list_obj]
    stack: list[list[object]] = []

    def _attach(val: object) -> tuple[bool, object]:
        if not stack:
            return True, val
        top = stack[-1]
        if top[0] == "ARR":
            arr = top[1]
            assert isinstance(arr, list)
            arr.append(val)
            return False, None
        mapping = top[1]
        assert isinstance(mapping, dict)
        key = top[2]
        assert isinstance(key, str)
        mapping[key] = val
        top[2] = None
        return False, None

    while pos < n_toks:
        if stack:
            top = stack[-1]
            if top[0] == "DICT" and top[2] is None:
                tok = tokens[pos]
                if tok.kind == "DICT_END":
                    completed = top[1]
                    stack.pop()
                    pos += 1
                    done, result = _attach(completed)
                    if done:
                        return result, pos
                    continue
                if tok.kind == "NAME":
                    top[2] = str(tok.value)
                    pos += 1
                    continue
                pos += 1
                continue
            if top[0] == "ARR" and tokens[pos].kind == "ARR_END":
                completed = top[1]
                stack.pop()
                pos += 1
                done, result = _attach(completed)
                if done:
                    return result, pos
                continue

        tok = tokens[pos]
        if tok.kind == "DICT_START":
            if len(stack) >= MAX_PDF_NESTING_DEPTH:
                raise _refuse(
                    path, f"PDF container nesting depth exceeds limit ({MAX_PDF_NESTING_DEPTH})"
                )
            stack.append(["DICT", {}, None])
            pos += 1
            continue
        if tok.kind == "ARR_START":
            if len(stack) >= MAX_PDF_NESTING_DEPTH:
                raise _refuse(
                    path, f"PDF container nesting depth exceeds limit ({MAX_PDF_NESTING_DEPTH})"
                )
            stack.append(["ARR", []])
            pos += 1
            continue
        if stack and stack[-1][0] == "DICT" and tok.kind == "DICT_END":
            completed = stack.pop()[1]
            pos += 1
            done, result = _attach(completed)
            if done:
                return result, pos
            continue
        if (
            tok.kind == "WORD"
            and pos + 2 < n_toks
            and tokens[pos + 1].kind == "WORD"
            and tokens[pos + 2].kind == "WORD"
            and tokens[pos + 2].value == "R"
            and str(tok.value).isdigit()
            and str(tokens[pos + 1].value).isdigit()
        ):
            val: object = ("REF", int(str(tok.value)), int(str(tokens[pos + 1].value)))
            pos += 3
        else:
            val = tok
            pos += 1
        done, result = _attach(val)
        if done:
            return result, pos

    while len(stack) > 1:
        completed = stack.pop()[1]
        _attach(completed)
    return (stack[0][1] if stack else None), pos


def _strip_trailing_pdf_ws_and_comments(prefix: bytes) -> bytes:
    """Trim trailing PDF whitespace and ``%...`` comment lines before ``stream``."""
    end = len(prefix)
    while end > 0:
        while end > 0 and prefix[end - 1] in _PDF_WS:
            end -= 1
        if end == 0:
            break
        line_start = max(prefix.rfind(b"\n", 0, end), prefix.rfind(b"\r", 0, end)) + 1
        line = prefix[line_start:end]
        pct = line.find(b"%")
        if pct != -1 and b"(" not in line[:pct]:
            end = line_start + pct
            continue
        break
    return prefix[:end]


def _extract_dict_before_stream(
    prefix: bytes,
    *,
    path: Path,
) -> tuple[dict[str, object], bool]:
    """Parse the stream dictionary immediately preceding a ``stream`` keyword.

    Returns ``(parsed_dict, True)`` when ``>>`` precedes ``stream`` (failing
    closed if the dictionary cannot be parsed) and ``({}, False)`` when
    ``stream`` is not preceded by a dictionary delimiter.
    """
    trimmed = _strip_trailing_pdf_ws_and_comments(prefix)
    if not trimmed.endswith(b">>"):
        return {}, False
    # Narrow to the current indirect object header when present, falling back to
    # the full non-stream segment so padded dictionaries of any size are read.
    obj_pos = trimmed.rfind(b"obj")
    windows = [trimmed[obj_pos + 3 :]] if obj_pos != -1 else []
    if not windows or len(windows[0]) < len(trimmed):
        windows.append(trimmed)
    for window in windows:
        try:
            tokens = _tokenize_pdf_bytes(window, path=path)
        except IntakeError:
            continue
        if not tokens or tokens[-1].kind != "DICT_END":
            continue
        depth = 0
        start_idx: int | None = None
        for idx in range(len(tokens) - 1, -1, -1):
            if tokens[idx].kind == "DICT_END":
                depth += 1
            elif tokens[idx].kind == "DICT_START":
                depth -= 1
                if depth == 0:
                    start_idx = idx
                    break
        if start_idx is not None:
            parsed, _ = _parse_pdf_value(tokens, start_idx, path=path)
            if isinstance(parsed, dict):
                return parsed, True
    raise _refuse(path, "PDF contains a stream whose dictionary could not be parsed")


def _extract_obj_num_before_stream(prefix: bytes) -> int | None:
    window = prefix[-16384:] if len(prefix) > 16384 else prefix
    matches = list(re.finditer(rb"(?:^|[\s\r\n])(\d+)\s+\d+\s+obj\b", window))
    if not matches:
        return None
    return int(matches[-1].group(1))


def _unfilter_png_predictor(raw: bytes, *, columns: int) -> bytes:
    """Undo PNG row predictors (10-15) for 8-bit 1-component streams."""
    stride = columns
    row_len = stride + 1
    if stride <= 0 or len(raw) % row_len != 0:
        return raw
    out = bytearray()
    prev = bytes(stride)
    for offset in range(0, len(raw), row_len):
        filt = raw[offset]
        row = bytearray(raw[offset + 1 : offset + row_len])
        if filt == 0:
            pass
        elif filt == 1:  # Sub
            for i in range(1, stride):
                row[i] = (row[i] + row[i - 1]) & 0xFF
        elif filt == 2:  # Up
            for i in range(stride):
                row[i] = (row[i] + prev[i]) & 0xFF
        elif filt == 3:  # Average
            for i in range(stride):
                left = row[i - 1] if i > 0 else 0
                row[i] = (row[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif filt == 4:  # Paeth
            for i in range(stride):
                a = row[i - 1] if i > 0 else 0
                b = prev[i]
                c = prev[i - 1] if i > 0 else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
                row[i] = (row[i] + pr) & 0xFF
        else:
            return raw
        out.extend(row)
        prev = bytes(row)
    return bytes(out)


def _decompress_bounded(raw: bytes, *, max_bytes: int, path: Path) -> bytes:
    """Flate-decompress ``raw`` enforcing ``max_bytes`` against stream bombs."""
    decompressor = zlib.decompressobj()
    out = bytearray()
    offset = 0
    total_len = len(raw)
    try:
        while offset < total_len:
            chunk = raw[offset : offset + _DECOMPRESS_CHUNK_BYTES]
            offset += len(chunk)
            remaining = max_bytes - len(out) + 1
            piece = decompressor.decompress(chunk, remaining)
            out.extend(piece)
            if len(out) > max_bytes:
                raise _refuse(
                    path,
                    f"PDF object stream expands past decompression limit ({max_bytes} bytes)",
                )
        tail = decompressor.flush(max(1, max_bytes - len(out) + 1))
        out.extend(tail)
        if len(out) > max_bytes:
            raise _refuse(
                path,
                f"PDF object stream expands past decompression limit ({max_bytes} bytes)",
            )
    except zlib.error as exc:
        raise _refuse(path, f"PDF contains unreadable FlateDecode object stream: {exc}") from exc
    return bytes(out)


def _decode_ascii85(raw: bytes) -> bytes:
    import base64

    cleaned = raw.strip()
    if cleaned.endswith(b"~>"):
        cleaned = cleaned[:-2]
    return base64.a85decode(cleaned, adobe=False, ignorechars=b" \t\r\n\f")


def _decode_runlength(raw: bytes, *, max_bytes: int, path: Path) -> bytes:
    out = bytearray()
    idx = 0
    length = len(raw)
    while idx < length:
        marker = raw[idx]
        idx += 1
        if marker == 128:
            break
        if marker < 128:
            count = marker + 1
            out.extend(raw[idx : idx + count])
            idx += count
        else:
            if idx >= length:
                break
            count = 257 - marker
            out.extend(bytes([raw[idx]]) * count)
            idx += 1
        if len(out) > max_bytes:
            raise _refuse(
                path,
                f"PDF object stream expands past decompression limit ({max_bytes} bytes)",
            )
    return bytes(out)


def _decode_objstm_bytes(
    raw: bytes,
    stream_dict: dict[str, object],
    *,
    budget: int,
    path: Path,
) -> bytes:
    raw_filter = stream_dict.get("/Filter")
    filters: list[str] = []
    if isinstance(raw_filter, _PdfTok) and raw_filter.kind == "NAME":
        filters = [str(raw_filter.value)]
    elif isinstance(raw_filter, list):
        for item in raw_filter:
            if isinstance(item, _PdfTok) and item.kind == "NAME":
                filters.append(str(item.value))
            else:
                raise _refuse(path, "PDF object stream has non-name /Filter entry")
    elif raw_filter is not None:
        raise _refuse(path, "PDF object stream has unsupported /Filter entry")

    data = raw
    for flt in filters:
        if flt in ("/FlateDecode", "/Fl"):
            data = _decompress_bounded(data, max_bytes=budget, path=path)
            parms = stream_dict.get("/DecodeParms")
            if isinstance(parms, dict):
                pred_tok = parms.get("/Predictor")
                cols_tok = parms.get("/Columns")
                pred = (
                    int(str(pred_tok.value))
                    if isinstance(pred_tok, _PdfTok) and str(pred_tok.value).isdigit()
                    else 1
                )
                cols = (
                    int(str(cols_tok.value))
                    if isinstance(cols_tok, _PdfTok) and str(cols_tok.value).isdigit()
                    else 1
                )
                if 10 <= pred <= 15:
                    data = _unfilter_png_predictor(data, columns=cols)
        elif flt in ("/ASCIIHexDecode", "/AHx"):
            cleaned = bytes(b for b in data.split(b">", 1)[0] if b in _HEX_BYTES)
            if len(cleaned) % 2 == 1:
                cleaned += b"0"
            try:
                data = bytes.fromhex(cleaned.decode("ascii"))
            except ValueError as exc:
                raise _refuse(
                    path, f"PDF contains unreadable ASCIIHex object stream: {exc}"
                ) from exc
        elif flt in ("/ASCII85Decode", "/A85"):
            try:
                data = _decode_ascii85(data)
            except ValueError as exc:
                raise _refuse(
                    path, f"PDF contains unreadable ASCII85 object stream: {exc}"
                ) from exc
        elif flt in ("/RunLengthDecode", "/RL"):
            data = _decode_runlength(data, max_bytes=budget, path=path)
        else:
            raise _refuse(path, f"PDF object stream uses unsupported filter {flt}")
    return data


def _extract_pdf_syntax_and_objstms(
    data: bytes,
    *,
    file_size: int,
    path: Path,
) -> tuple[bytes, list[tuple[bytes, int]], set[int]]:
    """Split a PDF into non-stream syntax, decoded ``/ObjStm`` buffers, and ``/EmbeddedFile`` ids.

    Skips binary non-ObjStm streams (images, fonts, page content) while
    de-obfuscating every ``/ObjStm`` stream dictionary (including ``#xx`` name
    escapes) so objects hidden inside object streams are always inspected.
    """
    non_stream = bytearray()
    objstms: list[tuple[bytes, int]] = []
    embedded_file_obj_nums: set[int] = set()
    max_total_decompressed = min(
        MAX_PDF_OBJSTM_BYTES,
        MAX_UNPACKED_BYTES,
        max(file_size, 1) * MAX_COMPRESSION_RATIO,
    )
    decompressed_so_far = 0

    stream_re = re.compile(rb"(?<=[\s>\]])stream[ \t]*(?:\r\n|\n|\r)")
    pos = 0
    length = len(data)
    while pos < length:
        match = stream_re.search(data, pos)
        if match is None:
            non_stream.extend(data[pos:])
            break
        stream_kw_start = match.start()
        body_start = match.end()
        prefix = data[pos:stream_kw_start]
        stream_dict, found_dict = _extract_dict_before_stream(prefix, path=path)
        if not found_dict:
            # False match of "stream" inside a literal string or text; keep scanning.
            non_stream.extend(data[pos:body_start])
            pos = body_start
            continue

        non_stream.extend(prefix)
        non_stream.extend(b" ")

        # Fail closed when a stream has no matching endstream so trailing objects cannot be hidden.
        end_idx = data.find(b"endstream", body_start)
        if end_idx == -1:
            raise _refuse(path, "PDF contains a stream without a matching endstream")
        raw_body = data[body_start:end_idx]
        if raw_body.endswith(b"\r\n"):
            raw_body = raw_body[:-2]
        elif raw_body.endswith((b"\n", b"\r")):
            raw_body = raw_body[:-1]

        obj_type = stream_dict.get("/Type")
        type_name = (
            str(obj_type.value)
            if isinstance(obj_type, _PdfTok) and obj_type.kind == "NAME"
            else None
        )
        is_objstm = type_name == "/ObjStm" or ("/First" in stream_dict and "/N" in stream_dict)
        if type_name == "/EmbeddedFile":
            obj_num = _extract_obj_num_before_stream(prefix)
            if obj_num is not None:
                embedded_file_obj_nums.add(obj_num)
            else:
                embedded_file_obj_nums.add(-1)

        if is_objstm:
            remaining_budget = max_total_decompressed - decompressed_so_far
            if remaining_budget <= 0:
                raise _refuse(
                    path,
                    f"PDF object streams expand past decompression limit ({max_total_decompressed} bytes)",
                )
            decoded = _decode_objstm_bytes(
                raw_body, stream_dict, budget=remaining_budget, path=path
            )
            decompressed_so_far += len(decoded)
            first_tok = stream_dict.get("/First")
            first_offset = (
                int(str(first_tok.value))
                if isinstance(first_tok, _PdfTok) and str(first_tok.value).isdigit()
                else 0
            )
            objstms.append((decoded, first_offset))

        pos = end_idx + len(b"endstream")

    return bytes(non_stream), objstms, embedded_file_obj_nums


def _parse_top_level_objects(tokens: Sequence[_PdfTok], *, path: Path) -> dict[int, object]:
    """Index ``N G obj <value> endobj`` indirect objects by object number."""
    objects: dict[int, object] = {}
    idx = 0
    length = len(tokens)
    while idx < length:
        if (
            idx + 2 < length
            and tokens[idx].kind == "WORD"
            and tokens[idx + 1].kind == "WORD"
            and tokens[idx + 2].kind == "WORD"
            and tokens[idx + 2].value == "obj"
            and str(tokens[idx].value).isdigit()
            and str(tokens[idx + 1].value).isdigit()
        ):
            obj_num = int(str(tokens[idx].value))
            val, next_pos = _parse_pdf_value(tokens, idx + 3, path=path)
            objects[obj_num] = val
            idx = next_pos
            continue
        idx += 1
    return objects


def _parse_objstm_objects(
    decoded: bytes,
    first_offset: int,
    *,
    path: Path,
    token_budget: int,
) -> tuple[dict[int, object], list[_PdfTok]]:
    """Parse indirect objects packed inside a decompressed ``/ObjStm`` buffer."""
    all_tokens = _tokenize_pdf_bytes(decoded, path=path, max_tokens=token_budget)
    objects: dict[int, object] = {}
    if 0 < first_offset <= len(decoded):
        header_words = decoded[:first_offset].decode("latin-1").split()
        pairs: list[tuple[int, int]] = []
        for i in range(0, len(header_words) - 1, 2):
            if header_words[i].isdigit() and header_words[i + 1].isdigit():
                pairs.append((int(header_words[i]), int(header_words[i + 1])))
        body = decoded[first_offset:]
        for idx, (obj_num, rel_off) in enumerate(pairs):
            end_off = pairs[idx + 1][1] if idx + 1 < len(pairs) else len(body)
            if 0 <= rel_off <= end_off <= len(body):
                obj_toks = _tokenize_pdf_bytes(
                    body[rel_off:end_off], path=path, max_tokens=token_budget
                )
                if obj_toks:
                    val, _ = _parse_pdf_value(obj_toks, 0, path=path)
                    objects[obj_num] = val
    return objects, all_tokens


def _resolve_pdf_obj(
    value: object,
    objects: Mapping[int, object],
    seen: frozenset[int] = frozenset(),
) -> object:
    if isinstance(value, tuple) and len(value) == 3 and value[0] == "REF":
        obj_num = int(value[1])
        if obj_num in seen:
            return None
        target = objects.get(obj_num)
        if target is None:
            return None
        return _resolve_pdf_obj(target, objects, seen | {obj_num})
    return value


def _is_goto_action(
    value: object,
    objects: Mapping[int, object],
    seen: frozenset[int] = frozenset(),
) -> bool:
    """Return whether ``value`` is strictly a ``/GoTo`` page-navigation action."""
    if isinstance(value, tuple) and len(value) == 3 and value[0] == "REF":
        obj_num = int(value[1])
        if obj_num in seen:
            return False
        target = objects.get(obj_num)
        if target is None:
            return False
        return _is_goto_action(target, objects, seen | {obj_num})
    if not isinstance(value, dict):
        return False
    action_type = value.get("/S")
    if not (
        isinstance(action_type, _PdfTok)
        and action_type.kind == "NAME"
        and action_type.value == "/GoTo"
    ):
        return False
    if "/Next" in value:
        nxt = value["/Next"]
        if isinstance(nxt, list):
            if not all(_is_goto_action(item, objects, seen) for item in nxt):
                return False
        elif not _is_goto_action(nxt, objects, seen):
            return False
    return True


def _is_page_destination(value: object, objects: Mapping[int, object]) -> bool:
    """Return whether ``value`` is a direct destination array or ``/GoTo`` action."""
    resolved = _resolve_pdf_obj(value, objects)
    if isinstance(resolved, list):
        if len(resolved) < 2:
            return False
        op = resolved[1]
        return (
            isinstance(op, _PdfTok)
            and op.kind == "NAME"
            and str(op.value) in _PDF_PAGE_DEST_OPERATORS
        )
    return _is_goto_action(value, objects)


def _walk_pdf_dicts(value: object) -> list[dict[str, object]]:
    found: list[dict[str, object]] = []
    worklist: list[object] = [value]
    while worklist:
        cur = worklist.pop()
        if isinstance(cur, dict):
            found.append(cur)
            worklist.extend(cur.values())
        elif isinstance(cur, list):
            worklist.extend(cur)
    return found


def _extract_filespec_names(fs_dict: dict[str, object], objects: Mapping[int, object]) -> list[str]:
    names: list[str] = []
    for key in _PDF_FILENAME_KEYS:
        if key not in fs_dict:
            continue
        raw_val = _resolve_pdf_obj(fs_dict[key], objects)
        if (
            isinstance(raw_val, _PdfTok)
            and raw_val.kind in ("STR", "HEX")
            and isinstance(raw_val.value, bytes)
        ):
            names.append(_decode_pdf_text_bytes(raw_val.value))
        else:
            names.append("")
    return names


def _is_allowed_joboptions_name(name: str) -> bool:
    if not name or "\x00" in name:
        return False
    return name.strip().lower().endswith(".joboptions")


def _collect_name_tree_refs(
    node: object,
    objects: Mapping[int, object],
    seen: set[int],
) -> list[object]:
    resolved = _resolve_pdf_obj(node, objects)
    if not isinstance(resolved, dict):
        return []
    targets: list[object] = []
    names_arr = _resolve_pdf_obj(resolved.get("/Names"), objects)
    if isinstance(names_arr, list):
        for i in range(1, len(names_arr), 2):
            targets.append(names_arr[i])
    kids = _resolve_pdf_obj(resolved.get("/Kids"), objects)
    if isinstance(kids, list):
        for kid in kids:
            if isinstance(kid, tuple) and len(kid) == 3 and kid[0] == "REF":
                obj_num = int(kid[1])
                if obj_num in seen:
                    continue
                seen.add(obj_num)
            targets.extend(_collect_name_tree_refs(kid, objects, seen))
    return targets


def _check_pdf(path: Path, file_size: int) -> None:
    data = path.read_bytes()
    if not data.startswith(b"%PDF-"):
        raise _refuse(path, "content does not match .pdf ending (missing %PDF- header)")

    non_stream, objstms, embedded_file_obj_nums = _extract_pdf_syntax_and_objstms(
        data, file_size=file_size, path=path
    )
    top_tokens = _tokenize_pdf_bytes(non_stream, path=path, max_tokens=MAX_PDF_TOKENS)
    objects = _parse_top_level_objects(top_tokens, path=path)
    remaining_tokens = MAX_PDF_TOKENS - len(top_tokens)

    all_token_lists: list[list[_PdfTok]] = [top_tokens]
    for decoded, first_offset in objstms:
        if remaining_tokens <= 0:
            raise _refuse(path, f"PDF exceeds structural token limit ({MAX_PDF_TOKENS})")
        stm_objects, stm_tokens = _parse_objstm_objects(
            decoded, first_offset, path=path, token_budget=remaining_tokens
        )
        remaining_tokens -= len(stm_tokens)
        objects.update(stm_objects)
        all_token_lists.append(stm_tokens)

    # 1. Scan every decoded PDF name token (top-level + inside object streams) for forbidden names.
    seen_special_names: set[str] = set()
    for token_list in all_token_lists:
        for tok in token_list:
            if tok.kind != "NAME":
                continue
            name = str(tok.value)
            reason = _PDF_FORBIDDEN_NAMES.get(name)
            if reason is not None:
                raise _refuse(path, reason)
            if name in ("/OpenAction", "/AA", "/EF", "/EmbeddedFiles", "/EmbeddedFile"):
                seen_special_names.add(name)

    # Also collect any unindexed dictionaries (such as trailer dicts) for structural checks.
    all_dicts: list[dict[str, object]] = []
    for obj in objects.values():
        all_dicts.extend(_walk_pdf_dicts(obj))
    # Parse trailer dictionaries in top_tokens too.
    idx = 0
    while idx < len(top_tokens):
        if top_tokens[idx].kind == "WORD" and top_tokens[idx].value == "trailer":
            val, idx = _parse_pdf_value(top_tokens, idx + 1, path=path)
            all_dicts.extend(_walk_pdf_dicts(val))
        else:
            idx += 1

    # Fail closed if a /Root catalog reference cannot be resolved.
    for d in all_dicts:
        if "/Root" in d:
            root_ref = d["/Root"]
            if (
                isinstance(root_ref, tuple)
                and len(root_ref) == 3
                and root_ref[0] == "REF"
                and _resolve_pdf_obj(root_ref, objects) is None
            ):
                raise _refuse(path, "PDF catalog (/Root) reference could not be resolved")

    approved_ef_obj_nums: set[int] = set()
    approved_filespec_objs: set[int] = set()

    # Check every dictionary in the PDF for /OpenAction, /AA, /EF, /Filespec, /EmbeddedFiles.
    for obj_num, obj in objects.items():
        if isinstance(obj, dict):
            type_tok = obj.get("/Type")
            is_embedded_file_dict = (
                isinstance(type_tok, _PdfTok)
                and type_tok.kind == "NAME"
                and type_tok.value == "/EmbeddedFile"
            )
            if is_embedded_file_dict:
                embedded_file_obj_nums.add(obj_num)

    for d in all_dicts:
        if "/OpenAction" in d and not _is_page_destination(d["/OpenAction"], objects):
            raise _refuse(
                path,
                "PDF contains an automatic action (/OpenAction) other than going to a page",
            )
        if "/AA" in d:
            aa_obj = _resolve_pdf_obj(d["/AA"], objects)
            if not isinstance(aa_obj, dict):
                raise _refuse(
                    path,
                    "PDF contains an automatic action (/AA) other than going to a page",
                )
            for trigger_key, action_val in aa_obj.items():
                if not _is_goto_action(action_val, objects):
                    raise _refuse(
                        path,
                        f"PDF contains an automatic action (/AA {trigger_key}) other than going to a page",
                    )

        if "/EF" in d:
            names = _extract_filespec_names(d, objects)
            if not names or not all(_is_allowed_joboptions_name(n) for n in names):
                shown = ", ".join(repr(n) for n in names) if names else "<unnamed>"
                raise _refuse(
                    path,
                    f"PDF contains an embedded file other than .joboptions ({shown})",
                )
            ef_dict = _resolve_pdf_obj(d["/EF"], objects)
            if not isinstance(ef_dict, dict) or not ef_dict:
                raise _refuse(path, "PDF contains an unreadable /EF embedded file reference")
            for target in ef_dict.values():
                if isinstance(target, tuple) and len(target) == 3 and target[0] == "REF":
                    approved_ef_obj_nums.add(int(target[1]))
                else:
                    raise _refuse(path, "PDF contains an inline /EF embedded file stream")

    for obj_num, obj in objects.items():
        if isinstance(obj, dict) and "/EF" in obj:
            approved_filespec_objs.add(obj_num)

    # Check /EmbeddedFiles name trees: every entry must point to an approved .joboptions filespec.
    for d in all_dicts:
        if "/EmbeddedFiles" not in d:
            continue
        targets = _collect_name_tree_refs(d["/EmbeddedFiles"], objects, set())
        if not targets:
            raise _refuse(
                path, "PDF contains an /EmbeddedFiles table with no verified .joboptions entry"
            )
        for target in targets:
            if isinstance(target, tuple) and len(target) == 3 and target[0] == "REF":
                if int(target[1]) not in approved_filespec_objs:
                    raise _refuse(path, "PDF contains an embedded file other than .joboptions")
            elif isinstance(target, dict) and "/EF" in target:
                names = _extract_filespec_names(target, objects)
                if not names or not all(_is_allowed_joboptions_name(n) for n in names):
                    raise _refuse(path, "PDF contains an embedded file other than .joboptions")
            else:
                raise _refuse(path, "PDF contains an embedded file other than .joboptions")

    # Every /EmbeddedFile stream object in the PDF must be referenced by an approved .joboptions /EF.
    unapproved = embedded_file_obj_nums - approved_ef_obj_nums
    if unapproved:
        raise _refuse(
            path, "PDF contains an embedded file stream not bound to a .joboptions filespec"
        )

    # Fail closed if a sensitive PDF key appeared in raw tokens outside any parsed dictionary.
    parsed_keys = {key for d in all_dicts for key in d}
    for key in ("/OpenAction", "/AA", "/EF", "/EmbeddedFiles"):
        if key in seen_special_names and key not in parsed_keys:
            raise _refuse(path, f"PDF contains {key} outside a verifiable object dictionary")
    if "/EmbeddedFile" in seen_special_names and not approved_ef_obj_nums:
        raise _refuse(path, "PDF contains /EmbeddedFile not bound to a .joboptions filespec")


# ---------------------------------------------------------------------------
# ZIP & XLSX structural inspection (pure stdlib)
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


def _check_zip_bomb(zf: zipfile.ZipFile, *, path: Path, file_size: int) -> None:
    """Enforce both declared and actual streamed decompression limits on a ZIP archive."""
    max_unpacked = min(MAX_UNPACKED_BYTES, max(file_size, 1) * MAX_COMPRESSION_RATIO)
    declared_total = 0
    for info in zf.infolist():
        declared_total += info.file_size
        if declared_total > MAX_UNPACKED_BYTES:
            raise _refuse(
                path,
                f"archive unpacks to more than 1 GB (declared {declared_total} bytes)",
            )
        if declared_total > max_unpacked:
            raise _refuse(
                path,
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
                        raise _refuse(path, "archive unpacks to more than 1 GB")
                    if actual_total > max_unpacked:
                        raise _refuse(
                            path,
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
                path, f"archive member {info.filename!r} is corrupt or encrypted: {exc}"
            ) from exc


def _check_zip(path: Path, file_size: int) -> None:
    with path.open("rb") as handle:
        head = handle.read(4)
    if not head.startswith(_ZIP_MAGICS):
        raise _refuse(path, "content does not match .zip ending (missing ZIP signature)")
    try:
        with zipfile.ZipFile(path, "r") as zf:
            _check_zip_bomb(zf, path=path, file_size=file_size)
    except zipfile.BadZipFile as exc:
        raise _refuse(path, f"content is not a valid ZIP archive: {exc}") from exc


def _has_xml_dtd(raw: bytes) -> bool:
    return (
        _XML_DTD_RE.search(raw) is not None
        or _XML_DTD_UTF16LE_RE.search(raw) is not None
        or _XML_DTD_UTF16BE_RE.search(raw) is not None
    )


def _check_xlsx(path: Path, file_size: int) -> None:
    with path.open("rb") as handle:
        head = handle.read(4)
    if not head.startswith(_ZIP_MAGICS):
        raise _refuse(path, "content does not match .xlsx ending (missing ZIP/OOXML signature)")
    try:
        with zipfile.ZipFile(path, "r") as zf:
            _check_zip_bomb(zf, path=path, file_size=file_size)
            names = zf.namelist()
            lower_names = {name.lower() for name in names}
            if "[content_types].xml" not in lower_names or not any(
                n.startswith("xl/") and n.endswith("workbook.xml") for n in lower_names
            ):
                raise _refuse(
                    path,
                    "content does not match .xlsx ending (missing [Content_Types].xml or xl/workbook.xml)",
                )

            for name in names:
                low = name.lower()
                if (
                    low.endswith("vbaproject.bin")
                    or low.endswith("vbadata.xml")
                    or low.startswith("xl/macrosheets/")
                    or low.startswith("xl/dialogsheets/")
                ):
                    raise _refuse(path, f"workbook contains macros ({name})")
                if low.startswith("xl/activex/") or "/activex/" in low:
                    raise _refuse(path, f"workbook contains ActiveX controls ({name})")
                if low.startswith("xl/embeddings/") or "/embeddings/" in low:
                    raise _refuse(path, f"workbook contains embedded objects ({name})")

            for info in zf.infolist():
                if info.is_dir():
                    continue
                name = info.filename
                low = name.lower()
                raw = zf.read(name)
                if _has_xml_dtd(raw):
                    raise _refuse(
                        path,
                        f"workbook contains an XML document type declaration (DTD) in {name}",
                    )
                is_meta_xml = (
                    low == "[content_types].xml"
                    or low.endswith(".rels")
                    or b"<Relationships" in raw
                    or b"<Types" in raw
                )
                if is_meta_xml:
                    if _XLSX_MACRO_CONTENT_RE.search(raw):
                        raise _refuse(path, f"workbook declares macro content in {name}")
                    if _XLSX_ACTIVEX_CONTENT_RE.search(raw):
                        raise _refuse(path, f"workbook declares ActiveX content in {name}")
                    if _XLSX_EMBEDDED_CONTENT_RE.search(raw):
                        raise _refuse(path, f"workbook declares embedded objects in {name}")
                    try:
                        root_el = ET.fromstring(raw)
                    except ET.ParseError as exc:
                        raise _refuse(
                            path, f"workbook contains malformed XML in {name}: {exc}"
                        ) from exc
                    for elem in root_el.iter():
                        for attr_val in elem.attrib.values():
                            attr_bytes = attr_val.encode("utf-8", errors="ignore")
                            if _XLSX_MACRO_CONTENT_RE.search(attr_bytes):
                                raise _refuse(path, f"workbook declares macro content in {name}")
                            if _XLSX_ACTIVEX_CONTENT_RE.search(attr_bytes):
                                raise _refuse(path, f"workbook declares ActiveX content in {name}")
                            if _XLSX_EMBEDDED_CONTENT_RE.search(attr_bytes):
                                raise _refuse(path, f"workbook declares embedded objects in {name}")
    except zipfile.BadZipFile as exc:
        raise _refuse(path, f"content is not a valid .xlsx OOXML archive: {exc}") from exc


# ---------------------------------------------------------------------------
# Legacy XLS (OLE2 Compound File Binary Format) structural inspection
# ---------------------------------------------------------------------------

_OLE2_FREESECT = 0xFFFFFFFF
_OLE2_ENDOFCHAIN = 0xFFFFFFFE
_OLE2_FATSECT = 0xFFFFFFFD
_OLE2_DIFSECT = 0xFFFFFFFC


def _read_ole2_directory_and_workbooks(data: bytes, *, path: Path) -> tuple[list[str], list[bytes]]:
    """Read OLE2 directory names and any Workbook/Book stream payloads (pure stdlib)."""
    if len(data) < 512 or not data.startswith(_OLE2_MAGIC):
        raise _refuse(path, "content does not match .xls ending (missing OLE2 signature)")
    sector_shift = struct.unpack_from("<H", data, 30)[0]
    if sector_shift not in (9, 12):
        raise _refuse(path, f"invalid OLE2 sector shift {sector_shift}")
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
            raise _refuse(path, f"corrupt OLE2 sector index {sec_id}")
        return data[offset : offset + sector_size]

    # Collect FAT sector IDs from header DIFAT (109 entries) + optional DIFAT chain.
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

    # Build FAT table.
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

    # Walk directory stream sectors and read 128-byte directory entries.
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

    # Extract Workbook/Book stream bytes (from regular FAT or MiniFAT when below cutoff).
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


def _check_biff_for_xlm_macros(stream: bytes, *, path: Path) -> None:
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
            # BoundSheet8: byte 5 is sheet type (0x01 = Excel 4.0 macro sheet, 0x06 = VB module).
            sheet_type = stream[payload_start + 5]
            if sheet_type in (0x01, 0x06):
                raise _refuse(path, "workbook contains Excel 4.0 macro sheet or VB module")
        elif rec_id == 0x0809 and rec_len >= 4:
            # BOF substream header: dt 0x0040 = Excel 4.0 macro sheet, 0x0006 = VB module.
            substream_type = struct.unpack_from("<H", stream, payload_start + 2)[0]
            if substream_type in (0x0040, 0x0006):
                raise _refuse(path, "workbook contains Excel 4.0 macro sheet or VB module")
        pos = payload_end


def _check_xls(path: Path, _file_size: int) -> None:
    data = path.read_bytes()
    names, workbooks = _read_ole2_directory_and_workbooks(data, path=path)
    lower_names = {name.lower() for name in names}
    if "workbook" not in lower_names and "book" not in lower_names:
        raise _refuse(
            path, "content does not match .xls ending (missing Workbook/Book OLE2 stream)"
        )
    for name in names:
        low = name.lower()
        if low in ("_vba_project_cur", "vba", "_vba_project", "macros"):
            raise _refuse(path, f"workbook contains macros ({name})")
        if low == "ctls":
            raise _refuse(path, f"workbook contains ActiveX controls ({name})")
        if low.startswith("mbd") or low in ("objectpool", "\x01ole10native", "package"):
            raise _refuse(path, f"workbook contains embedded objects ({name})")
    for wb_stream in workbooks:
        _check_biff_for_xlm_macros(wb_stream, path=path)


# ---------------------------------------------------------------------------
# CSV structural inspection (pure stdlib)
# ---------------------------------------------------------------------------

_CSV_FORBIDDEN_CONTROL = frozenset(range(0x00, 0x09)) | {0x0B} | frozenset(range(0x0E, 0x20))


def _check_csv(path: Path, _file_size: int) -> None:
    raw = path.read_bytes()
    if not raw:
        raise _refuse(path, "content does not match CSV (file is empty)")
    for magic, label in _BINARY_MAGICS:
        if raw.startswith(magic):
            raise _refuse(path, f"content does not match CSV (looks like {label})")

    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            text = raw.decode("utf-16")
        except UnicodeDecodeError as exc:
            raise _refuse(path, f"content does not match CSV (invalid UTF-16 text: {exc})") from exc
        if "\x00" in text:
            raise _refuse(path, "content does not match CSV (contains NUL character)")
        for ch in text:
            if ord(ch) in _CSV_FORBIDDEN_CONTROL:
                raise _refuse(
                    path,
                    f"content does not match CSV (contains binary control byte 0x{ord(ch):02x})",
                )
    else:
        if b"\x00" in raw:
            raise _refuse(path, "content does not match CSV (contains NUL byte)")
        for byte in raw:
            if byte in _CSV_FORBIDDEN_CONTROL:
                raise _refuse(
                    path, f"content does not match CSV (contains binary control byte 0x{byte:02x})"
                )
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            try:
                text = raw.decode("cp1252")
            except UnicodeDecodeError as exc:
                raise _refuse(
                    path, f"content does not match CSV (unreadable text encoding: {exc})"
                ) from exc

    lead = text.lstrip()[:64].lower()
    if lead.startswith(("<!doctype html", "<html", "<?xml")):
        raise _refuse(path, "content does not match CSV (looks like HTML/XML)")


# ---------------------------------------------------------------------------
# File-kind registry and public entry point
# ---------------------------------------------------------------------------

FILE_KINDS: Mapping[str, FileKindCheck] = {
    "pdf": FileKindCheck(
        kind="pdf",
        suffixes=(".pdf",),
        allow_suffixless=False,
        checker=_check_pdf,
    ),
    "xlsx": FileKindCheck(
        kind="xlsx",
        suffixes=(".xlsx",),
        allow_suffixless=False,
        checker=_check_xlsx,
    ),
    "xls": FileKindCheck(
        kind="xls",
        suffixes=(".xls",),
        allow_suffixless=False,
        checker=_check_xls,
    ),
    "csv": FileKindCheck(
        kind="csv",
        suffixes=(".csv",),
        allow_suffixless=True,
        checker=_check_csv,
    ),
    "zip": FileKindCheck(
        kind="zip",
        suffixes=(".zip",),
        allow_suffixless=False,
        checker=_check_zip,
    ),
}

_SUFFIX_TO_KIND: dict[str, str] = {
    suffix: entry.kind for entry in FILE_KINDS.values() for suffix in entry.suffixes
}


def _resolve_kind(path: Path, expected_kind: str | None) -> FileKindCheck:
    suffix = path.suffix.lower()
    if expected_kind is not None:
        key = expected_kind.lower()
        if key not in FILE_KINDS:
            allowed = ", ".join(sorted(FILE_KINDS))
            raise _refuse(
                path, f"unsupported file kind {expected_kind!r} (expected one of {allowed})"
            )
        entry = FILE_KINDS[key]
        if suffix and suffix not in entry.suffixes:
            expected_suffixes = ", ".join(entry.suffixes)
            raise _refuse(
                path,
                f"file ending {suffix!r} does not match expected kind {entry.kind!r} ({expected_suffixes})",
            )
        if not suffix and not entry.allow_suffixless:
            expected_suffixes = ", ".join(entry.suffixes)
            raise _refuse(
                path,
                f"file has no ending; expected {expected_suffixes} for kind {entry.kind!r}",
            )
        return entry

    if not suffix or suffix not in _SUFFIX_TO_KIND:
        supported = ", ".join(sorted(_SUFFIX_TO_KIND))
        raise _refuse(
            path,
            f"unsupported file ending {suffix!r} (supported endings: {supported})",
        )
    return FILE_KINDS[_SUFFIX_TO_KIND[suffix]]


def check_file(
    path: Path,
    *,
    kind: str | None = None,
    exceptions: Sequence[IntakeException] | Mapping[str, str] = (),
) -> IntakeResult:
    """Validate a downloaded file's structure before any format parser opens it.

    This check is **not a virus scanner**. It verifies file size, magic/format
    match against the file ending, and the absence of active or dangerous
    document features (PDF JavaScript/launch/form submission/XFA/rich
    media/disallowed embedded files/non-GoTo automatic actions; workbook
    macros/ActiveX/embedded objects/XML DTDs; archive bombs exceeding 200x or
    1 GB; files above 500 MB).

    Args:
        path: Path to the downloaded file on disk.
        kind: Optional expected file kind (one of :data:`FILE_KINDS`, e.g.
            ``"pdf"``, ``"xlsx"``, ``"xls"``, ``"csv"``, ``"zip"``). When
            omitted, inferred strictly from ``path.suffix``.
        exceptions: Reviewed instance exceptions keyed by lower-case SHA-256
            with a non-empty reason (:class:`IntakeException` sequence or
            ``{sha256: reason}`` mapping). Never a boolean bypass switch.

    Returns:
        :class:`IntakeResult` carrying the resolved kind, SHA-256 hex digest,
        byte size and, when matched by a declared exception, its reason.

    Raises:
        IntakeError: If ``path`` is missing, exceeds the size limit, fails any
            structural check, or has an invalid exception entry.
    """
    if not path.is_file():
        raise _refuse(path, "file not found")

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
            path,
            f"file size ({file_size} bytes) exceeds maximum allowed {MAX_FILE_BYTES} bytes (500 MB)",
        )

    digest = _sha256_path(path)
    entry = _resolve_kind(path, kind)

    if digest in exception_map:
        return IntakeResult(
            path=path,
            kind=entry.kind,
            sha256=digest,
            size_bytes=file_size,
            excepted_reason=exception_map[digest],
        )

    entry.checker(path, file_size)
    return IntakeResult(
        path=path,
        kind=entry.kind,
        sha256=digest,
        size_bytes=file_size,
    )
