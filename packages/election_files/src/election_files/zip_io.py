"""In-memory ZIP archive reading, encoding detection and CSV preamble helpers.

All archive members are read directly into memory by name up to a caller-supplied
byte limit without ever extracting to the filesystem.
"""

from __future__ import annotations

import csv
import hashlib
import io
import lzma
import struct
import zipfile
import zlib
from collections.abc import Iterator
from compression import zstd
from pathlib import Path

from pdfminer.high_level import extract_text

from election_files.reading import ElectionFileError, ZipLimitError

DEFAULT_MAX_MEMBER_BYTES = 64 * 1024 * 1024  # 64 MiB per archive member
_HASH_CHUNK_BYTES = 1 << 20
_READ_CHUNK_BYTES = 1 << 16

ZIP_CORRUPT_ERRORS: tuple[type[BaseException], ...] = (
    zipfile.BadZipFile,
    zipfile.LargeZipFile,
    zlib.error,
    lzma.LZMAError,
    zstd.ZstdError,
    EOFError,
    RuntimeError,
    NotImplementedError,
    OSError,
    ValueError,
    struct.error,
)


def sha256_file(path: Path) -> str:
    """Return the lowercase hex SHA-256 digest of ``path`` by streaming read-only."""
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(_HASH_CHUNK_BYTES), b""):
                digest.update(chunk)
    except OSError as exc:
        raise ElectionFileError(f"Cannot read {path}: {exc}") from exc
    return digest.hexdigest()


def read_zip_member(
    archive: zipfile.ZipFile,
    member_name: str,
    *,
    max_bytes: int = DEFAULT_MAX_MEMBER_BYTES,
) -> bytes:
    """Read one ZIP member strictly in memory, enforcing ``max_bytes``.

    Checks both the ZIP directory's declared uncompressed size and the actual
    decompressed stream length so a deceptive header cannot bypass the limit.
    """
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes <= 0:
        raise ElectionFileError(f"max_member_bytes must be a positive integer, got {max_bytes!r}")
    try:
        info = archive.getinfo(member_name)
    except KeyError as exc:
        raise ElectionFileError(f"ZIP member not found: {member_name!r}") from exc
    if info.file_size > max_bytes:
        raise ZipLimitError(
            f"ZIP member {member_name!r} declares {info.file_size} bytes, exceeding limit {max_bytes}"
        )
    buf = bytearray()
    try:
        with archive.open(info, "r") as stream:
            while True:
                remaining = max_bytes - len(buf) + 1
                chunk = stream.read(min(_READ_CHUNK_BYTES, remaining))
                if not chunk:
                    break
                buf.extend(chunk)
                if len(buf) > max_bytes:
                    raise ZipLimitError(
                        f"ZIP member {member_name!r} decompressed past limit of {max_bytes} bytes"
                    )
    except ZipLimitError:
        raise
    except ZIP_CORRUPT_ERRORS as exc:
        raise ElectionFileError(f"Cannot read ZIP member {member_name!r}: {exc}") from exc
    return bytes(buf)


def decode_text_bytes(raw: bytes, *, member_name: str) -> str:
    """Decode CSV/text bytes supporting UTF-8 with BOM, UTF-16, UTF-8 and cp1252."""
    if raw.startswith(b"\xef\xbb\xbf"):
        try:
            return raw.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ElectionFileError(f"Invalid UTF-8 BOM text in {member_name!r}: {exc}") from exc
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return raw.decode("utf-16")
        except UnicodeDecodeError as exc:
            raise ElectionFileError(f"Invalid UTF-16 text in {member_name!r}: {exc}") from exc
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    try:
        return raw.decode("cp1252")
    except UnicodeDecodeError as exc:
        raise ElectionFileError(
            f"Could not decode {member_name!r} as UTF-8, UTF-16 or cp1252: {exc}"
        ) from exc


def detect_delimiter(lines: list[str]) -> str:
    """Detect whether a federal CSV uses tab or semicolon as delimiter."""
    for line in lines[:12]:
        if line.count("\t") >= 3:
            return "\t"
        if line.count(";") >= 3:
            return ";"
    return ";"


def split_preamble_and_header(
    lines: list[str],
    delimiter: str,
    *,
    member_name: str,
) -> tuple[list[str], int, list[str]]:
    """Separate top-of-file metadata preamble lines from the CSV column header.

    Returns ``(preamble_lines, header_line_number_1based, header_cells)``.
    """
    preamble: list[str] = []
    limit = min(len(lines), 20)
    for idx in range(limit):
        line = lines[idx]
        if not line.strip():
            continue
        try:
            row = next(csv.reader([line], delimiter=delimiter))
        except csv.Error as exc:
            raise ElectionFileError(
                f"Malformed CSV line {idx + 1} in {member_name!r}: {exc}"
            ) from exc
        non_empty = [cell.strip() for cell in row if cell.strip()]
        if len(non_empty) >= 4:
            return preamble, idx + 1, row
        if non_empty and not (len(non_empty) == 1 and non_empty[0] == "#"):
            preamble.append(" ".join(non_empty))
    raise ElectionFileError(f"Could not locate column header row in {member_name!r}")


def open_csv_with_line_numbers(
    text: str,
    delimiter: str,
    *,
    member_name: str,
) -> tuple[list[str], int, list[str], Iterator[tuple[int, list[str]]]]:
    """Stream CSV rows preserving quoted line breaks and 1-based physical starting line numbers.

    Returns ``(preamble_lines, header_line_number_1based, header_cells, row_iterator)``
    where ``row_iterator`` yields ``(start_line_1based, cells)`` one row at a time.
    """
    stream = io.StringIO(text, newline="")
    reader = csv.reader(stream, delimiter=delimiter)
    preamble: list[str] = []
    header_line: int | None = None
    header_cells: list[str] | None = None
    seen_records = 0

    try:
        while seen_records < 20:
            start_line = reader.line_num + 1
            try:
                row = next(reader)
            except StopIteration:
                break
            seen_records += 1
            if not row or not any(cell.strip() for cell in row):
                continue
            non_empty = [cell.strip() for cell in row if cell.strip()]
            if len(non_empty) >= 4:
                header_line = start_line
                header_cells = row
                break
            if non_empty and not (len(non_empty) == 1 and non_empty[0] == "#"):
                preamble.append(" ".join(non_empty))

        if header_line is None or header_cells is None:
            raise ElectionFileError(f"Could not locate column header row in {member_name!r}")
    except csv.Error as exc:
        raise ElectionFileError(
            f"Malformed CSV near line {reader.line_num + 1} in {member_name!r}: {exc}"
        ) from exc

    def _iter_rows() -> Iterator[tuple[int, list[str]]]:
        try:
            while True:
                start_line = reader.line_num + 1
                try:
                    row = next(reader)
                except StopIteration:
                    break
                yield start_line, row
        except csv.Error as exc:
            raise ElectionFileError(
                f"Malformed CSV near line {reader.line_num + 1} in {member_name!r}: {exc}"
            ) from exc

    return preamble, header_line, header_cells, _iter_rows()


def parse_csv_with_line_numbers(
    text: str,
    delimiter: str,
    *,
    member_name: str,
) -> tuple[list[str], int, list[str], list[tuple[int, list[str]]]]:
    """Parse CSV text preserving quoted line breaks and 1-based physical starting line numbers.

    Returns ``(preamble_lines, header_line_number_1based, header_cells, data_rows)``
    where each entry in ``data_rows`` is ``(start_line_1based, cells)``.
    """
    preamble, header_line, header_cells, row_iter = open_csv_with_line_numbers(
        text, delimiter, member_name=member_name
    )
    return preamble, header_line, header_cells, list(row_iter)


def extract_remark_text(raw: bytes, *, member_name: str) -> str:
    """Extract plain text from a data-description member (PDF or plain text) in memory."""
    if member_name.lower().endswith(".pdf"):
        try:
            return extract_text(io.BytesIO(raw))
        except Exception as exc:
            raise ElectionFileError(
                f"Failed to read PDF remarks from {member_name!r}: {exc}"
            ) from exc
    return decode_text_bytes(raw, member_name=member_name)
