"""Safe spreadsheet reading (``.xls`` and ``.xlsx``) backed by ``python-calamine``.

Trims trailing empty columns beyond the filled range, detects Excel formulas and
merged cell ranges in ``.xlsx`` worksheets without executing anything, and
parses numeric cells strictly so any non-integer float or formula raises
``ElectionFileError`` with file and cell location.
"""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from election_files.reading import ElectionFileError, ReadingNote, ZipLimitError
from election_files.xls_formulas import inspect_xls_metadata
from election_files.zip_io import ZIP_CORRUPT_ERRORS, read_zip_member

DEFAULT_MAX_SPREADSHEET_MEMBER_BYTES = 128 * 1024 * 1024  # 128 MiB default for wide XLSX sheets
DEFAULT_MAX_ZIP_MEMBERS = 1000
_VERIFY_CHUNK_BYTES = 64 * 1024

_OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_BIFF_LEGACY_MAGICS = (b"\x09\x00", b"\x09\x02", b"\x09\x04", b"\x09\x08")
_ZIP_MAGICS = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")

_CELL_REF_RE = re.compile(r"^([A-Z]+)(\d+)$")
_PLAIN_INT_RE = re.compile(r"^-?\d+$")
_GROUPED_INT_RE = re.compile(r"^-?\d{1,3}(?:\.\d{3})+$")
_SPREADSHEET_NS = (
    "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "http://purl.oclc.org/ooxml/spreadsheetml/main",
)
_REL_NS = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "http://purl.oclc.org/ooxml/officeDocument/relationships",
)
_PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"


@dataclass(frozen=True)
class MergeRange:
    """One merged cell range inside a worksheet (1-based rows, 0-based columns)."""

    min_row: int
    min_col: int
    max_row: int
    max_col: int
    ref: str


@dataclass(frozen=True)
class FormulaCell:
    """One formula cell located inside an ``.xlsx`` worksheet."""

    row_no: int
    col_idx: int
    ref: str
    formula: str


@dataclass(frozen=True)
class SheetData:
    """Normalized content and structural metadata of one spreadsheet worksheet."""

    name: str
    rows: tuple[tuple[Any, ...], ...]
    merges: tuple[MergeRange, ...] = ()
    formulas_by_row: dict[int, tuple[FormulaCell, ...]] | None = None
    errors_by_row: dict[int, tuple[tuple[str, str], ...]] | None = None
    drawing_texts: tuple[str, ...] = ()


def col_letters_to_index(letters: str) -> int:
    """Convert Excel column letters (e.g. ``'A'``, ``'AA'``) to a 0-based index."""
    result = 0
    for ch in letters:
        result = result * 26 + (ord(ch) - ord("A") + 1)
    return result - 1


def parse_cell_ref(ref: str) -> tuple[int, int]:
    """Return ``(row_1based, col_0based)`` for an Excel cell reference like ``'C5'``."""
    match = _CELL_REF_RE.fullmatch(ref.strip().upper())
    if not match:
        raise ElectionFileError(f"Invalid Excel cell reference {ref!r}")
    return int(match.group(2)), col_letters_to_index(match.group(1))


def _trim_row(raw_row: list[Any]) -> tuple[Any, ...]:
    end = len(raw_row)
    while end > 0 and (raw_row[end - 1] is None or raw_row[end - 1] == ""):
        end -= 1
    return tuple(raw_row[:end])


def verify_spreadsheet_magic(path: Path) -> str:
    """Validate that ``path`` has an ``.xls`` or ``.xlsx`` suffix matching its magic bytes."""
    suffix = path.suffix.lower()
    if suffix not in {".xls", ".xlsx"}:
        raise ElectionFileError(
            f"Unsupported spreadsheet extension {path.suffix!r} for {path.name}"
        )
    if not path.is_file():
        raise ElectionFileError(f"Election file not found: {path}")
    try:
        with path.open("rb") as handle:
            head = handle.read(8)
    except OSError as exc:
        raise ElectionFileError(f"Cannot read {path.name}: {exc}") from exc
    if not head:
        raise ElectionFileError(f"Empty spreadsheet file {path.name}")
    if suffix == ".xlsx" and not head.startswith(_ZIP_MAGICS):
        raise ElectionFileError(
            f"File {path.name} has .xlsx extension but is not a valid XLSX/ZIP archive"
        )
    if suffix == ".xls" and not (
        head.startswith(_OLE2_MAGIC) or head.startswith(_BIFF_LEGACY_MAGICS)
    ):
        raise ElectionFileError(
            f"File {path.name} has .xls extension but is not a valid XLS/OLE2 workbook"
        )
    return suffix


def _normalize_xlsx_target(base_dir: str, target: str) -> str:
    cleaned = target.lstrip("/")
    if target.startswith("/"):
        return cleaned
    parts = [p for p in f"{base_dir}/{cleaned}".split("/") if p and p != "."]
    resolved: list[str] = []
    for part in parts:
        if part == "..":
            if resolved:
                resolved.pop()
        else:
            resolved.append(part)
    return "/".join(resolved)


def _stream_sheet_xml(
    zf: zipfile.ZipFile,
    member: str,
    *,
    filename: str,
    max_bytes: int,
) -> tuple[
    tuple[MergeRange, ...],
    dict[int, tuple[FormulaCell, ...]],
    dict[int, tuple[tuple[str, str], ...]],
]:
    """Stream-parse one worksheet XML for ``<mergeCell>``, ``<f>`` and ``t='e'`` error cells."""
    info = zf.getinfo(member)
    if info.file_size > max_bytes:
        raise ZipLimitError(
            f"ZIP member {member!r} declares {info.file_size} bytes, exceeding limit {max_bytes}"
        )
    merges: list[MergeRange] = []
    formulas_by_row: dict[int, list[FormulaCell]] = {}
    errors_by_row: dict[int, list[tuple[str, str]]] = {}
    tags_merge = {f"{{{ns}}}mergeCell" for ns in _SPREADSHEET_NS}
    tags_c = {f"{{{ns}}}c" for ns in _SPREADSHEET_NS}
    tags_row = {f"{{{ns}}}row" for ns in _SPREADSHEET_NS}

    class _BoundedStream:
        def __init__(self, raw_stream: Any) -> None:
            self._stream = raw_stream
            self._seen = 0

        def read(self, size: int = -1) -> bytes:
            chunk = self._stream.read(size)
            self._seen += len(chunk)
            if self._seen > max_bytes:
                raise ZipLimitError(
                    f"ZIP member {member!r} decompressed past limit of {max_bytes} bytes"
                )
            return chunk

    try:
        with zf.open(info, "r") as raw_stream:
            bounded = _BoundedStream(raw_stream)
            for _event, elem in ET.iterparse(bounded, events=("end",)):
                if elem.tag in tags_merge:
                    ref = elem.attrib.get("ref", "")
                    if ":" in ref:
                        start_ref, end_ref = ref.split(":", 1)
                        r1, c1 = parse_cell_ref(start_ref)
                        r2, c2 = parse_cell_ref(end_ref)
                        merges.append(MergeRange(r1, c1, r2, c2, ref))
                    elif ref:
                        r1, c1 = parse_cell_ref(ref)
                        merges.append(MergeRange(r1, c1, r1, c1, ref))
                    elem.clear()
                elif elem.tag in tags_c:
                    ns_pfx = elem.tag.rsplit("}", 1)[0] + "}"
                    ref = elem.attrib.get("r", "").strip()
                    if elem.attrib.get("t") == "e":
                        v_el = elem.find(f"{ns_pfx}v")
                        err_text = (v_el.text or "").strip() if v_el is not None else ""
                        err_text = err_text or "#ERROR"
                        if not ref:
                            raise ElectionFileError(
                                f"Excel error value {err_text!r} in cell without reference "
                                f"attribute in {filename} ({member})"
                            )
                        row_no, _col_idx = parse_cell_ref(ref)
                        errors_by_row.setdefault(row_no, []).append((ref, err_text))
                    f_el = elem.find(f"{ns_pfx}f")
                    if f_el is not None:
                        formula_text = (f_el.text or "").strip()
                        if not ref:
                            raise ElectionFileError(
                                f"Formula {formula_text!r} in cell without reference attribute "
                                f"in {filename} ({member})"
                            )
                        row_no, col_idx = parse_cell_ref(ref)
                        formulas_by_row.setdefault(row_no, []).append(
                            FormulaCell(
                                row_no=row_no,
                                col_idx=col_idx,
                                ref=ref,
                                formula=formula_text,
                            )
                        )
                    elem.clear()
                elif elem.tag in tags_row:
                    elem.clear()
    except ElectionFileError:
        raise
    except (ET.ParseError, LookupError, ValueError, *ZIP_CORRUPT_ERRORS) as exc:
        raise ElectionFileError(f"Damaged worksheet XML {member!r} in {filename}: {exc}") from exc
    return (
        tuple(merges),
        {r: tuple(items) for r, items in formulas_by_row.items()},
        {r: tuple(items) for r, items in errors_by_row.items()},
    )


def _verify_xlsx_member_limits(
    zf: zipfile.ZipFile,
    *,
    filename: str,
    max_member_bytes: int,
    max_members: int,
) -> None:
    """Verify member count and declared + streamed decompressed size of every XLSX member."""
    infos = zf.infolist()
    if len(infos) > max_members:
        raise ZipLimitError(
            f"XLSX archive {filename} has {len(infos)} members, exceeding limit {max_members}"
        )
    for info in infos:
        if info.file_size > max_member_bytes:
            raise ZipLimitError(
                f"XLSX member {info.filename!r} in {filename} declares {info.file_size} bytes, "
                f"exceeding limit {max_member_bytes}"
            )
        streamed = 0
        try:
            with zf.open(info, "r") as handle:
                while True:
                    chunk = handle.read(_VERIFY_CHUNK_BYTES)
                    if not chunk:
                        break
                    streamed += len(chunk)
                    if streamed > max_member_bytes:
                        raise ZipLimitError(
                            f"XLSX member {info.filename!r} in {filename} exceeds "
                            f"{max_member_bytes} bytes while streaming"
                        )
        except ZipLimitError:
            raise
        except ZIP_CORRUPT_ERRORS as exc:
            raise ElectionFileError(
                f"Damaged XLSX member {info.filename!r} in {filename}: {exc}"
            ) from exc


_SheetXmlMeta = tuple[
    tuple[MergeRange, ...],
    dict[int, tuple[FormulaCell, ...]],
    dict[int, tuple[tuple[str, str], ...]],
    tuple[str, ...],
]


def _inspect_xlsx_xml(
    path: Path,
    *,
    max_member_bytes: int = DEFAULT_MAX_SPREADSHEET_MEMBER_BYTES,
    max_members: int = DEFAULT_MAX_ZIP_MEMBERS,
) -> dict[str, _SheetXmlMeta]:
    """Read merged cell ranges, formulas, error cells and drawing texts from an ``.xlsx``."""
    result: dict[str, _SheetXmlMeta] = {}
    try:
        zf_ctx = zipfile.ZipFile(path, "r")
    except ZIP_CORRUPT_ERRORS as exc:
        raise ElectionFileError(f"Damaged XLSX archive {path.name}: {exc}") from exc

    with zf_ctx as zf:
        _verify_xlsx_member_limits(
            zf, filename=path.name, max_member_bytes=max_member_bytes, max_members=max_members
        )
        names = set(zf.namelist())
        if "xl/workbook.xml" not in names or "xl/_rels/workbook.xml.rels" not in names:
            raise ElectionFileError(f"Missing workbook XML metadata in {path.name}")
        try:
            wb_xml = ET.fromstring(
                read_zip_member(zf, "xl/workbook.xml", max_bytes=max_member_bytes)
            )
        except (ET.ParseError, LookupError, ValueError) as exc:
            raise ElectionFileError(f"Damaged XML in {path.name} (xl/workbook.xml): {exc}") from exc
        try:
            rels_xml = ET.fromstring(
                read_zip_member(zf, "xl/_rels/workbook.xml.rels", max_bytes=max_member_bytes)
            )
        except (ET.ParseError, LookupError, ValueError) as exc:
            raise ElectionFileError(
                f"Damaged XML in {path.name} (xl/_rels/workbook.xml.rels): {exc}"
            ) from exc

        rel_targets: dict[str, str] = {}
        for rel in rels_xml.findall(f"{{{_PKG_REL_NS}}}Relationship"):
            rid = rel.attrib.get("Id")
            target = rel.attrib.get("Target")
            if rid and target:
                rel_targets[rid] = _normalize_xlsx_target("xl", target)

        sheet_els = [el for ns in _SPREADSHEET_NS for el in wb_xml.findall(f".//{{{ns}}}sheet")]
        for sheet_el in sheet_els:
            sheet_name = sheet_el.attrib.get("name", "")
            rid = next(
                (sheet_el.attrib[k] for ns in _REL_NS if (k := f"{{{ns}}}id") in sheet_el.attrib),
                None,
            )
            if not sheet_name or not rid or rid not in rel_targets:
                raise ElectionFileError(
                    f"Unresolvable worksheet relationship for {sheet_name or '<unnamed>'!r} "
                    f"in {path.name}"
                )
            member = rel_targets[rid]
            if member not in names:
                raise ElectionFileError(
                    f"Worksheet XML member {member!r} for {sheet_name!r} not found in {path.name}"
                )
            merges, formulas_by_row, errors_by_row = _stream_sheet_xml(
                zf, member, filename=path.name, max_bytes=max_member_bytes
            )
            drawing_texts = _extract_sheet_drawing_texts(
                zf, names, member, max_member_bytes=max_member_bytes
            )
            result[sheet_name] = (merges, formulas_by_row, errors_by_row, drawing_texts)
    return result


def _extract_sheet_drawing_texts(
    zf: zipfile.ZipFile,
    names: set[str],
    sheet_member: str,
    *,
    max_member_bytes: int,
) -> tuple[str, ...]:
    parent = sheet_member.rsplit("/", 1)[0] if "/" in sheet_member else ""
    base = sheet_member.rsplit("/", 1)[-1]
    rels_member = f"{parent}/_rels/{base}.rels" if parent else f"_rels/{base}.rels"
    if rels_member not in names:
        return ()
    try:
        rels_xml = ET.fromstring(read_zip_member(zf, rels_member, max_bytes=max_member_bytes))
    except ET.ParseError, LookupError, ValueError:
        return ()
    texts: list[str] = []
    for rel in rels_xml.findall(f"{{{_PKG_REL_NS}}}Relationship"):
        rel_type = rel.attrib.get("Type", "")
        target = rel.attrib.get("Target", "")
        if "drawing" not in rel_type or not target:
            continue
        drawing_member = _normalize_xlsx_target(parent, target)
        if drawing_member not in names:
            continue
        try:
            d_xml = ET.fromstring(read_zip_member(zf, drawing_member, max_bytes=max_member_bytes))
        except ET.ParseError, LookupError, ValueError:
            continue
        # DrawingML text runs live in <a:t> elements (avoiding anchor coordinates).
        parts = [
            el.text.strip()
            for el in d_xml.iter()
            if el.tag.endswith("}t") and el.text and el.text.strip()
        ]
        if parts:
            texts.append(" ".join(parts))
    return tuple(texts)


def read_workbook_sheets(
    path: Path,
    *,
    max_member_bytes: int = DEFAULT_MAX_SPREADSHEET_MEMBER_BYTES,
    max_members: int = DEFAULT_MAX_ZIP_MEMBERS,
) -> tuple[SheetData, ...]:
    """Read all sheets of an ``.xls`` or ``.xlsx`` workbook with ``python-calamine``."""
    from python_calamine import CalamineError, CalamineWorkbook, PasswordError, XmlError, ZipError

    suffix = verify_spreadsheet_magic(path)
    xml_meta = (
        _inspect_xlsx_xml(path, max_member_bytes=max_member_bytes, max_members=max_members)
        if suffix == ".xlsx"
        else {}
    )
    xls_formulas, xls_merges, xls_errors = (
        inspect_xls_metadata(path) if suffix == ".xls" else ({}, {}, {})
    )
    try:
        wb = CalamineWorkbook.from_path(str(path))
        sheets: list[SheetData] = []
        for sname in wb.sheet_names:
            raw_rows = wb.get_sheet_by_name(sname).to_python(skip_empty_area=False)
            trimmed = tuple(_trim_row(r) for r in raw_rows)
            if suffix == ".xlsx":
                if sname not in xml_meta:
                    raise ElectionFileError(
                        f"Could not inspect worksheet XML metadata for {sname!r} in {path.name}"
                    )
                merges, formulas_by_row, errors_by_row, drawing_texts = xml_meta[sname]
            else:
                merges = tuple(
                    MergeRange(min_row=r1, min_col=c1, max_row=r2, max_col=c2, ref=ref)
                    for r1, c1, r2, c2, ref in xls_merges.get(sname, ())
                )
                drawing_texts = ()
                raw_xls_f = xls_formulas.get(sname, {})
                formulas_by_row = {
                    rno: tuple(
                        FormulaCell(row_no=r, col_idx=c, ref=ref, formula=lbl)
                        for r, c, ref, lbl in items
                    )
                    for rno, items in raw_xls_f.items()
                }
                errors_by_row = {
                    rno: tuple(items) for rno, items in xls_errors.get(sname, {}).items()
                }
            sheets.append(
                SheetData(sname, trimmed, merges, formulas_by_row, errors_by_row, drawing_texts)
            )
    except ElectionFileError:
        raise
    except (CalamineError, PasswordError, XmlError, ZipError, OSError, ValueError) as exc:
        raise ElectionFileError(f"Damaged spreadsheet {path.name}: {exc}") from exc
    except BaseException as exc:  # pyo3_runtime.PanicException inherits from BaseException
        if type(exc).__name__ == "PanicException":
            raise ElectionFileError(f"Damaged spreadsheet {path.name}: {exc}") from exc
        raise
    if not sheets:
        raise ElectionFileError(f"Spreadsheet {path.name} contains no worksheets")
    return tuple(sheets)


def extra_sheet_notes(sheets: tuple[SheetData, ...]) -> list[ReadingNote]:
    """Return ``extra_sheet_ignored`` notes for any non-empty worksheet beyond the first."""
    notes: list[ReadingNote] = []
    if len(sheets) <= 1:
        return notes
    primary_name = sheets[0].name
    for extra in sheets[1:]:
        non_empty_rows = sum(
            1 for r in extra.rows if any(v not in (None, "") and str(v).strip() for v in r)
        )
        if non_empty_rows > 0:
            notes.append(
                ReadingNote(
                    code="extra_sheet_ignored",
                    message=(
                        f"Additional non-empty worksheet {extra.name!r} "
                        f"({non_empty_rows} non-empty rows) was not read; "
                        f"only {primary_name!r} was read"
                    ),
                    source_ref=extra.name,
                )
            )
    return notes


def assert_row_has_no_formulas(
    sheet: SheetData,
    row_no: int,
    *,
    filename: str,
) -> None:
    """Raise ``ElectionFileError`` if ``row_no`` (1-based) contains any formula or error cell."""
    if sheet.errors_by_row and (errs := sheet.errors_by_row.get(row_no)):
        ref, err_val = errs[0]
        raise ElectionFileError(f"Excel error value {err_val!r} in {filename} ({sheet.name}:{ref})")
    if not sheet.formulas_by_row:
        return
    formulas = sheet.formulas_by_row.get(row_no)
    if formulas:
        first = formulas[0]
        raise ElectionFileError(
            f"Formula {first.formula!r} instead of value in {filename} ({sheet.name}:{first.ref})"
        )


def cell_at(row: tuple[Any, ...], idx: int) -> Any:
    """Return ``row[idx]`` or ``None`` when ``idx`` lies past the trimmed row width."""
    if idx < 0 or idx >= len(row):
        return None
    return row[idx]


def parse_excel_int(
    value: Any,
    *,
    filename: str,
    sheet: str,
    row_no: int,
    col_name: str,
) -> int | None:
    """Parse one integer cell strictly; reject formulas and non-integer floats."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise ElectionFileError(
            f"Boolean value {value!r} in integer column {col_name!r} "
            f"of {filename} ({sheet}:row {row_no})"
        )
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            raise ElectionFileError(
                f"Non-integer float {value!r} in integer column {col_name!r} "
                f"of {filename} ({sheet}:row {row_no})"
            )
        return int(value)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.startswith("="):
            raise ElectionFileError(
                f"Formula {text!r} instead of value in column {col_name!r} "
                f"of {filename} ({sheet}:row {row_no})"
            )
        if _PLAIN_INT_RE.fullmatch(text):
            return int(text)
        if _GROUPED_INT_RE.fullmatch(text):
            return int(text.replace(".", ""))
        raise ElectionFileError(
            f"Non-integer text {text!r} in integer column {col_name!r} "
            f"of {filename} ({sheet}:row {row_no})"
        )
    raise ElectionFileError(
        f"Unexpected cell type {type(value).__name__} in column {col_name!r} "
        f"of {filename} ({sheet}:row {row_no})"
    )


def cell_to_clean_str(
    value: Any,
    *,
    filename: str,
    sheet: str,
    row_no: int,
    col_name: str,
) -> str:
    """Convert a text or whole-number cell to a trimmed string, rejecting non-integer floats."""
    if value is None:
        return ""
    if isinstance(value, bool):
        raise ElectionFileError(
            f"Unexpected boolean {value!r} in column {col_name!r} "
            f"of {filename} ({sheet}:row {row_no})"
        )
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            raise ElectionFileError(
                f"Non-integer float {value!r} in column {col_name!r} "
                f"of {filename} ({sheet}:row {row_no})"
            )
        return str(int(value))
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("="):
            raise ElectionFileError(
                f"Formula {text!r} instead of value in column {col_name!r} "
                f"of {filename} ({sheet}:row {row_no})"
            )
        return text
    return str(value).strip()
