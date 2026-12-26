"""Minimal pure-Python BIFF8 ``.xls`` generator for invented test fixtures.

Writes a valid OLE2 Compound Binary File (512-byte sectors) containing a single
``Workbook`` stream in Excel 97-2003 BIFF8 format with ``BOF``, ``CODEPAGE``,
``BOUNDSHEET``, ``EOF``, worksheet ``BOF``, ``LABEL`` (0x0204) / ``NUMBER``
(0x0203) records, and worksheet ``EOF``. Zero third-party writer dependencies;
readable directly by ``python-calamine``.

Run to regenerate ``invented_headerless.xls``:

    uv run python packages/election_files/tests/fixtures/make_xls_fixture.py
"""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Any

_SECTOR_SIZE = 512
_ENDOFCHAIN = 0xFFFFFFFE
_FREESECT = 0xFFFFFFFF
_FATSECT = 0xFFFFFFFD


def _biff_record(opcode: int, payload: bytes) -> bytes:
    return struct.pack("<HH", opcode, len(payload)) + payload


def _encode_biff8_short_str(text: str) -> bytes:
    encoded = text.encode("utf-16-le")
    return struct.pack("<BB", len(text), 0x01) + encoded


def _encode_biff8_str(text: str) -> bytes:
    encoded = text.encode("utf-16-le")
    return struct.pack("<HB", len(text), 0x01) + encoded


def build_biff8_workbook_stream(
    sheet_name: str,
    rows: list[list[Any]],
    *,
    formula_cells: set[tuple[int, int]] | None = None,
    merged_ranges: list[tuple[int, int, int, int]] | None = None,
    error_cells: dict[tuple[int, int], int] | None = None,
) -> bytes:
    """Build a minimal valid BIFF8 ``Workbook`` stream with one worksheet.

    ``formula_cells`` holds 0-based ``(row_idx, col_idx)`` pairs to emit as BIFF8
    ``FORMULA`` (``0x0006``) records carrying their cached float value.
    ``merged_ranges`` holds 0-based ``(row_first, row_last, col_first, col_last)``
    tuples to emit as a BIFF8 ``MERGEDCELLS`` (``0x00E5``) record.
    ``error_cells`` maps 0-based ``(row_idx, col_idx)`` to a BIFF error byte
    (e.g. ``0x17`` for ``#REF!``) emitted as BIFF8 ``BOOLERR`` (``0x0205``).
    """
    formulas = formula_cells or set()
    errors = error_cells or {}
    sheet_records = bytearray()
    # Worksheet BOF (BIFF8 = 0x0600, type = worksheet 0x0010)
    sheet_records += _biff_record(
        0x0809, struct.pack("<HHHHII", 0x0600, 0x0010, 0x0DBB, 0x07CC, 0, 0)
    )
    for r_idx, row in enumerate(rows):
        for c_idx, val in enumerate(row):
            if (r_idx, c_idx) in errors:
                # BIFF8 BOOLERR (0x0205): row, col, xf, bBoolErr, fError=1
                sheet_records += _biff_record(
                    0x0205, struct.pack("<HHHBB", r_idx, c_idx, 0, errors[(r_idx, c_idx)], 1)
                )
                continue
            if val is None or val == "":
                continue
            if (r_idx, c_idx) in formulas and isinstance(val, (int, float)):
                # BIFF8 FORMULA (0x0006): row, col, xf, cached float, grbit, chn, cce + PtgInt(1)
                formula_tokens = struct.pack("<BH", 0x1E, 1)
                sheet_records += _biff_record(
                    0x0006,
                    struct.pack("<HHHdHIH", r_idx, c_idx, 0, float(val), 0, 0, len(formula_tokens))
                    + formula_tokens,
                )
            elif isinstance(val, (int, float)) and not isinstance(val, bool):
                sheet_records += _biff_record(
                    0x0203, struct.pack("<HHHd", r_idx, c_idx, 0, float(val))
                )
            else:
                sheet_records += _biff_record(
                    0x0204, struct.pack("<HHH", r_idx, c_idx, 0) + _encode_biff8_str(str(val))
                )
    if merged_ranges:
        mc_payload = struct.pack("<H", len(merged_ranges)) + b"".join(
            struct.pack("<HHHH", r1, r2, c1, c2) for r1, r2, c1, c2 in merged_ranges
        )
        sheet_records += _biff_record(0x00E5, mc_payload)
    sheet_records += _biff_record(0x000A, b"")  # Worksheet EOF

    globals_prefix = bytearray()
    # Workbook globals BOF (BIFF8 = 0x0600, type = workbook globals 0x0005)
    globals_prefix += _biff_record(
        0x0809, struct.pack("<HHHHII", 0x0600, 0x0005, 0x0DBB, 0x07CC, 0, 0)
    )
    globals_prefix += _biff_record(0x0042, struct.pack("<H", 0x04B0))  # CODEPAGE = UTF-16
    sheet_name_bytes = _encode_biff8_short_str(sheet_name)
    boundsheet_len = 4 + 4 + 2 + len(sheet_name_bytes)
    eof_len = 4
    sheet_offset = len(globals_prefix) + boundsheet_len + eof_len

    globals_stream = bytearray(globals_prefix)
    globals_stream += _biff_record(
        0x0085, struct.pack("<IH", sheet_offset, 0x0000) + sheet_name_bytes
    )
    globals_stream += _biff_record(0x000A, b"")  # Globals EOF
    return bytes(globals_stream) + bytes(sheet_records)


def _dir_entry(
    name: str,
    obj_type: int,
    *,
    left: int = 0xFFFFFFFF,
    right: int = 0xFFFFFFFF,
    child: int = 0xFFFFFFFF,
    start_sector: int = _ENDOFCHAIN,
    stream_size: int = 0,
) -> bytes:
    raw_name = (name + "\x00").encode("utf-16-le")
    name_buf = raw_name.ljust(64, b"\x00")
    return struct.pack(
        "<64sHBBIII16sIQQIIQ",
        name_buf,
        len(raw_name),
        obj_type,
        1,  # black node
        left,
        right,
        child,
        b"\x00" * 16,
        0,
        0,
        0,
        start_sector,
        stream_size,
        0,
    )[:128]


def write_biff8_xls(
    path: Path,
    sheet_name: str,
    rows: list[list[Any]],
    *,
    formula_cells: set[tuple[int, int]] | None = None,
    merged_ranges: list[tuple[int, int, int, int]] | None = None,
    error_cells: dict[tuple[int, int], int] | None = None,
) -> Path:
    """Write a complete valid OLE2 BIFF8 ``.xls`` workbook to ``path``."""
    wb_stream = build_biff8_workbook_stream(
        sheet_name,
        rows,
        formula_cells=formula_cells,
        merged_ranges=merged_ranges,
        error_cells=error_cells,
    )
    # Pad stream to >= 4096 bytes so it lives in regular sectors (no mini-FAT needed).
    padded_len = max(4096, ((len(wb_stream) + _SECTOR_SIZE - 1) // _SECTOR_SIZE) * _SECTOR_SIZE)
    wb_padded = wb_stream.ljust(padded_len, b"\x00")
    wb_sectors = padded_len // _SECTOR_SIZE

    # Sector layout:
    #   sector 0: FAT
    #   sector 1: Directory
    #   sectors 2..(2 + wb_sectors - 1): Workbook stream
    fat_entries = [_FREESECT] * 128
    fat_entries[0] = _FATSECT
    fat_entries[1] = _ENDOFCHAIN
    for i in range(wb_sectors):
        sec = 2 + i
        fat_entries[sec] = sec + 1 if i + 1 < wb_sectors else _ENDOFCHAIN
    fat_sector = struct.pack("<128I", *fat_entries)

    root_entry = _dir_entry("Root Entry", 5, child=1, start_sector=_ENDOFCHAIN, stream_size=0)
    wb_entry = _dir_entry("Workbook", 2, start_sector=2, stream_size=len(wb_padded))
    empty_entry = b"\x00" * 128
    dir_sector = root_entry + wb_entry + empty_entry + empty_entry

    # 512-byte OLE2 Compound Binary File header (v3, 512-byte sectors)
    difat = [0] + [_FREESECT] * 108
    header = (
        b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"  # signature
        + b"\x00" * 16  # CLSID
        + struct.pack(
            "<HHHHHHIIIII",
            0x003E,  # minor version
            0x0003,  # major version 3
            0xFFFE,  # little-endian
            9,  # sector shift (512)
            6,  # mini-sector shift (64)
            0,  # reserved
            0,  # reserved
            0,  # num dir sectors (0 for v3)
            1,  # num FAT sectors
            1,  # first directory sector
            0,  # transaction signature
        )
        + struct.pack("<IIII", 4096, _ENDOFCHAIN, 0, _ENDOFCHAIN)  # mini cutoff, miniFAT, DIFAT
        + struct.pack("<I", 0)  # num DIFAT sectors
        + struct.pack("<109I", *difat)
    )
    assert len(header) == _SECTOR_SIZE
    path.write_bytes(header + fat_sector + dir_sector + wb_padded)
    return path


INVENTED_HEADERLESS_ROWS: list[list[Any]] = [
    # Independent city (kreisfreie Stadt) Seestadt: county 01, muni 000 -> municipal_council
    [
        "01000001",
        "Seestadt",
        "Seestadt, Stadt",
        "Rathaus 1",
        0,
        "",
        300,
        50,
        0,
        350,
        150,
        2,
        48,
        200,
        4,
        196,
        90,
        70,
        30,
        6,
    ],
    # Target municipality Neuburg am See: county 77, muni 042 -> district_council
    [
        "77042001",
        "Seelandkreis",
        "Neuburg am See",
        "Dorfsaal Nord",
        42,
        "Neuburg",
        260,
        40,
        0,
        300,
        140,
        1,
        39,
        180,
        3,
        177,
        80,
        60,
        32,
        5,
    ],
    [
        "77042002",
        "Seelandkreis",
        "Neuburg am See",
        "Schule Süd",
        42,
        "Neuburg",
        240,
        30,
        0,
        270,
        130,
        0,
        28,
        158,
        2,
        156,
        70,
        55,
        27,
        4,
    ],
    # Twin ending in another county: county 78, muni 042 (district key 78042001)
    [
        "78042001",
        "Nachbarkreis",
        "Altdorf-West",
        "Gemeindehaus",
        77,
        "Altdorf",
        190,
        20,
        0,
        210,
        100,
        0,
        18,
        118,
        1,
        117,
        50,
        45,
        20,
        2,
    ],
]


if __name__ == "__main__":
    out = Path(__file__).with_name("invented_headerless.xls")
    write_biff8_xls(out, "Daten", INVENTED_HEADERLESS_ROWS)
    print(f"Wrote {out} ({out.stat().st_size} bytes)")
