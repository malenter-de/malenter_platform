"""Shared minimal OpenXML ``.xlsx`` builder and invented test keys."""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

TARGET_ARS = "990770042042"
TARGET_AGS = "99077042"
TWIN_ARS = "990787877042"
CITY_KEY = "99001000"


def _col_letters(idx: int) -> str:
    n = idx + 1
    out = ""
    while n > 0:
        n, rem = divmod(n - 1, 26)
        out = chr(ord("A") + rem) + out
    return out


def write_minimal_xlsx(
    path: Path,
    sheets: list[tuple[str, list[list[Any]], list[str] | None, dict[tuple[int, int], str] | None]],
) -> Path:
    """Create a valid OpenXML ``.xlsx`` file without external writer deps."""
    content_types_sheets = []
    wb_sheets = []
    wb_rels = []
    members: dict[str, str] = {}

    for s_idx, (sname, rows, merges, formulas) in enumerate(sheets, start=1):
        content_types_sheets.append(
            f'<Override PartName="/xl/worksheets/sheet{s_idx}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        )
        wb_sheets.append(f'<sheet name="{escape(sname)}" sheetId="{s_idx}" r:id="rId{s_idx}"/>')
        wb_rels.append(
            f'<Relationship Id="rId{s_idx}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            f'Target="worksheets/sheet{s_idx}.xml"/>'
        )
        row_xml: list[str] = []
        formula_map = formulas or {}
        for r_idx, row in enumerate(rows, start=1):
            cells: list[str] = []
            for c_idx, val in enumerate(row):
                ref = f"{_col_letters(c_idx)}{r_idx}"
                if (r_idx, c_idx) in formula_map:
                    f_text = escape(formula_map[(r_idx, c_idx)])
                    v_tag = f"<v>{val}</v>" if val is not None else ""
                    cells.append(f'<c r="{ref}"><f>{f_text}</f>{v_tag}</c>')
                elif val is None or val == "":
                    continue
                elif isinstance(val, (int, float)) and not isinstance(val, bool):
                    cells.append(f'<c r="{ref}"><v>{val}</v></c>')
                else:
                    cells.append(
                        f'<c r="{ref}" t="inlineStr"><is><t>{escape(str(val))}</t></is></c>'
                    )
            if cells:
                row_xml.append(f'<row r="{r_idx}">{"".join(cells)}</row>')
        merge_xml = ""
        if merges:
            m_tags = "".join(f'<mergeCell ref="{m}"/>' for m in merges)
            merge_xml = f'<mergeCells count="{len(merges)}">{m_tags}</mergeCells>'
        members[f"xl/worksheets/sheet{s_idx}.xml"] = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            f"<sheetData>{''.join(row_xml)}</sheetData>{merge_xml}</worksheet>"
        )

    members["[Content_Types].xml"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        f"{''.join(content_types_sheets)}</Types>"
    )
    members["_rels/.rels"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/></Relationships>'
    )
    members["xl/workbook.xml"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f"<sheets>{''.join(wb_sheets)}</sheets></workbook>"
    )
    members["xl/_rels/workbook.xml.rels"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f"{''.join(wb_rels)}</Relationships>"
    )

    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, xml_text in members.items():
            zf.writestr(name, xml_text.encode("utf-8"))
    return path
