"""Inspect legacy Excel ``.xls`` (OLE2 BIFF5/BIFF8) workbooks for formulas and merges.

``python-calamine`` returns only cached values for legacy ``.xls`` worksheets.
This module extracts the ``Workbook`` (BIFF8) or ``Book`` (BIFF5) stream from
the OLE2 Compound Binary File container and scans each worksheet substream for
BIFF ``FORMULA`` records (opcodes ``0x0006``, ``0x0406``, ``0x0021``) and BIFF8
``MERGEDCELLS`` records (opcode ``0x00E5``) so data rows containing formulas and
shifted merged headings are refused with exact ``sheet:cell`` references.
"""

from __future__ import annotations

import struct
from pathlib import Path

from election_files.reading import ElectionFileError

_OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_MAXREGSECT = 0xFFFFFFFA
_ENDOFCHAIN = 0xFFFFFFFE
_FREESECT = 0xFFFFFFFF

_FORMULA_OPCODES: frozenset[int] = frozenset({0x0006, 0x0406, 0x0021})
_BOOLERR_OPCODE = 0x0205
_MERGEDCELLS_OPCODE = 0x00E5
_BOF_OPCODES: frozenset[int] = frozenset({0x0809, 0x0409, 0x0209, 0x0009})
_BIFF_ERROR_CODES: dict[int, str] = {
    0x00: "#NULL!",
    0x07: "#DIV/0!",
    0x0F: "#VALUE!",
    0x17: "#REF!",
    0x1D: "#NAME?",
    0x24: "#NUM!",
    0x2A: "#N/A",
}


def _col_to_letters(col_idx: int) -> str:
    n = col_idx + 1
    out = ""
    while n > 0:
        n, rem = divmod(n - 1, 26)
        out = chr(ord("A") + rem) + out
    return out


def _read_sector(data: bytes, sector_id: int, sector_size: int) -> bytes:
    start = (sector_id + 1) * sector_size
    end = start + sector_size
    if sector_id < 0 or end > len(data):
        return data[start:] if 0 <= start < len(data) else b""
    return data[start:end]


def _follow_chain(
    data: bytes,
    fat: list[int],
    start_sector: int,
    sector_size: int,
    *,
    max_bytes: int | None = None,
) -> bytes:
    chunks: list[bytes] = []
    seen: set[int] = set()
    sec = start_sector
    total = 0
    while 0 <= sec <= _MAXREGSECT and sec < len(fat):
        if sec in seen:
            break
        seen.add(sec)
        chunk = _read_sector(data, sec, sector_size)
        chunks.append(chunk)
        total += len(chunk)
        if max_bytes is not None and total >= max_bytes:
            break
        nxt = fat[sec]
        if nxt in (_ENDOFCHAIN, _FREESECT):
            break
        sec = nxt
    joined = b"".join(chunks)
    return joined[:max_bytes] if max_bytes is not None else joined


def _extract_workbook_stream(data: bytes, *, filename: str) -> bytes | None:
    """Extract the ``Workbook`` or ``Book`` stream from an OLE2 ``.xls`` file."""
    if len(data) < 512 or not data.startswith(_OLE2_MAGIC):
        raise ElectionFileError(f"Damaged spreadsheet {filename}: invalid OLE2 header")

    sector_shift, mini_shift = struct.unpack_from("<HH", data, 30)
    if sector_shift not in (9, 12) or mini_shift > sector_shift:
        raise ElectionFileError(f"Damaged spreadsheet {filename}: invalid OLE2 sector shift")
    sector_size = 1 << sector_shift
    mini_sector_size = 1 << mini_shift

    (
        _num_dir_sectors,
        _num_fat_sectors,
        first_dir_sector,
        _tx_sig,
        mini_cutoff,
        first_mini_fat_sector,
        _num_mini_fat_sectors,
        first_difat_sector,
        _num_difat_sectors,
    ) = struct.unpack_from("<IIIIIIIII", data, 40)

    # Collect FAT sector IDs from the 109 inline DIFAT entries + any overflow DIFAT chain.
    fat_sector_ids: list[int] = [
        sid for sid in struct.unpack_from("<109I", data, 76) if sid <= _MAXREGSECT
    ]
    difat_sec = first_difat_sector
    seen_difat: set[int] = set()
    entries_per_sector = sector_size // 4
    while 0 <= difat_sec <= _MAXREGSECT and difat_sec not in seen_difat:
        seen_difat.add(difat_sec)
        raw = _read_sector(data, difat_sec, sector_size)
        if len(raw) < sector_size:
            break
        vals = struct.unpack_from(f"<{entries_per_sector}I", raw, 0)
        fat_sector_ids.extend(sid for sid in vals[:-1] if sid <= _MAXREGSECT)
        difat_sec = vals[-1]

    fat: list[int] = []
    for fsid in fat_sector_ids:
        raw = _read_sector(data, fsid, sector_size)
        if len(raw) < sector_size:
            break
        fat.extend(struct.unpack_from(f"<{entries_per_sector}I", raw, 0))
    if not fat:
        raise ElectionFileError(f"Damaged spreadsheet {filename}: empty OLE2 FAT")

    dir_bytes = _follow_chain(data, fat, first_dir_sector, sector_size)
    root_start = _ENDOFCHAIN
    root_size = 0
    target_entry: tuple[int, int] | None = None

    for offset in range(0, len(dir_bytes) - 127, 128):
        entry = dir_bytes[offset : offset + 128]
        name_len = struct.unpack_from("<H", entry, 64)[0]
        obj_type = entry[66]
        if obj_type == 0 or name_len < 2 or name_len > 64:
            continue
        raw_name = entry[: name_len - 2]
        name = raw_name.decode("utf-16-le", errors="ignore").lower()
        start_sec = struct.unpack_from("<I", entry, 116)[0]
        stream_size = struct.unpack_from("<I", entry, 120)[0]
        if obj_type == 5:
            root_start, root_size = start_sec, stream_size
        elif obj_type == 2 and name in {"workbook", "book"}:
            target_entry = (start_sec, stream_size)

    if target_entry is None:
        return None
    wb_start, wb_size = target_entry
    if wb_size == 0:
        return b""

    if wb_size < mini_cutoff and root_start <= _MAXREGSECT:
        mini_stream = _follow_chain(data, fat, root_start, sector_size, max_bytes=root_size)
        mini_fat_bytes = _follow_chain(data, fat, first_mini_fat_sector, sector_size)
        mini_fat = list(struct.unpack_from(f"<{len(mini_fat_bytes) // 4}I", mini_fat_bytes, 0))
        chunks: list[bytes] = []
        seen_mini: set[int] = set()
        msec = wb_start
        while 0 <= msec <= _MAXREGSECT and msec < len(mini_fat):
            if msec in seen_mini:
                break
            seen_mini.add(msec)
            pos = msec * mini_sector_size
            chunks.append(mini_stream[pos : pos + mini_sector_size])
            if sum(len(c) for c in chunks) >= wb_size:
                break
            msec = mini_fat[msec]
        return b"".join(chunks)[:wb_size]

    return _follow_chain(data, fat, wb_start, sector_size, max_bytes=wb_size)


def _decode_boundsheet_name(payload: bytes, *, biff_version: int) -> str:
    if len(payload) < 8:
        return ""
    cch = payload[6]
    if biff_version >= 0x0600:
        flags = payload[7]
        if flags & 0x01:
            return payload[8 : 8 + cch * 2].decode("utf-16-le", errors="replace")
        return payload[8 : 8 + cch].decode("latin-1", errors="replace")
    return payload[7 : 7 + cch].decode("latin-1", errors="replace")


def inspect_xls_metadata(
    path: Path,
) -> tuple[
    dict[str, dict[int, list[tuple[int, int, str, str]]]],
    dict[str, list[tuple[int, int, int, int, str]]],
    dict[str, dict[int, list[tuple[str, str]]]],
]:
    """Return ``(formulas_by_sheet, merges_by_sheet, errors_by_sheet)`` for ``.xls``.

    - ``formulas_by_sheet``: ``{sheet: {row_1based: [(row_1based, col_0based, ref, label)]}}``
    - ``merges_by_sheet``: ``{sheet: [(min_row_1b, min_col_0b, max_row_1b, max_col_0b, ref)]}``
    - ``errors_by_sheet``: ``{sheet: {row_1based: [(ref, error_text)]}}``
    """
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise ElectionFileError(f"Cannot read spreadsheet {path.name}: {exc}") from exc

    stream = _extract_workbook_stream(data, filename=path.name)
    if not stream:
        return {}, {}, {}

    biff_version = 0x0600
    boundsheets: list[tuple[int, str]] = []
    pos = 0
    stream_len = len(stream)
    while pos + 4 <= stream_len:
        opcode, rec_len = struct.unpack_from("<HH", stream, pos)
        payload = stream[pos + 4 : pos + 4 + rec_len]
        pos += 4 + rec_len
        if opcode in _BOF_OPCODES and len(payload) >= 4:
            biff_version, _dt = struct.unpack_from("<HH", payload, 0)
        elif opcode == 0x0085 and len(payload) >= 8:
            sheet_offset = struct.unpack_from("<I", payload, 0)[0]
            sheet_type = payload[5]
            if sheet_type == 0x00:  # worksheet
                boundsheets.append(
                    (sheet_offset, _decode_boundsheet_name(payload, biff_version=biff_version))
                )
        elif opcode == 0x000A:  # globals EOF
            break

    formulas_result: dict[str, dict[int, list[tuple[int, int, str, str]]]] = {}
    merges_result: dict[str, list[tuple[int, int, int, int, str]]] = {}
    errors_result: dict[str, dict[int, list[tuple[str, str]]]] = {}
    for sheet_offset, sheet_name in boundsheets:
        by_row: dict[int, list[tuple[int, int, str, str]]] = {}
        err_by_row: dict[int, list[tuple[str, str]]] = {}
        sheet_merges: list[tuple[int, int, int, int, str]] = []
        cur = sheet_offset
        depth = 0
        while cur + 4 <= stream_len:
            opcode, rec_len = struct.unpack_from("<HH", stream, cur)
            payload = stream[cur + 4 : cur + 4 + rec_len]
            cur += 4 + rec_len
            if opcode in _BOF_OPCODES:
                depth += 1
            elif opcode == 0x000A:
                depth -= 1
                if depth <= 0:
                    break
            elif depth == 1 and opcode in _FORMULA_OPCODES and len(payload) >= 4:
                r0, c0 = struct.unpack_from("<HH", payload, 0)
                row_no = r0 + 1
                ref = f"{_col_to_letters(c0)}{row_no}"
                by_row.setdefault(row_no, []).append((row_no, c0, ref, "<BIFF formula>"))
            elif depth == 1 and opcode == _BOOLERR_OPCODE and len(payload) >= 8:
                r0, c0, _xf, b_val, f_err = struct.unpack_from("<HHHBB", payload, 0)
                if f_err == 1:
                    row_no = r0 + 1
                    ref = f"{_col_to_letters(c0)}{row_no}"
                    err_str = _BIFF_ERROR_CODES.get(b_val, f"#ERR(0x{b_val:02X})")
                    err_by_row.setdefault(row_no, []).append((ref, err_str))
            elif depth == 1 and opcode == _MERGEDCELLS_OPCODE and len(payload) >= 2:
                count = struct.unpack_from("<H", payload, 0)[0]
                max_count = (len(payload) - 2) // 8
                for i in range(min(count, max_count)):
                    r1, r2, c1, c2 = struct.unpack_from("<HHHH", payload, 2 + i * 8)
                    if r2 >= r1 and c2 >= c1:
                        start_ref = f"{_col_to_letters(c1)}{r1 + 1}"
                        end_ref = f"{_col_to_letters(c2)}{r2 + 1}"
                        ref = start_ref if start_ref == end_ref else f"{start_ref}:{end_ref}"
                        sheet_merges.append((r1 + 1, c1, r2 + 1, c2, ref))
        if by_row:
            formulas_result[sheet_name] = by_row
        if sheet_merges:
            merges_result[sheet_name] = sheet_merges
        if err_by_row:
            errors_result[sheet_name] = err_by_row
    return formulas_result, merges_result, errors_result


def inspect_xls_formulas(
    path: Path,
) -> dict[str, dict[int, list[tuple[int, int, str, str]]]]:
    """Return ``{sheet_name: {row_1based: [(row_1based, col_0based, ref, label)]}}`` for ``.xls``."""
    formulas, _merges, _errors = inspect_xls_metadata(path)
    return formulas
