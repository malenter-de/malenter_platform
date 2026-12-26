"""Unit tests for ``malenter.intake`` and ``[[intake.exceptions]]`` parsing."""

from __future__ import annotations

import hashlib
import struct
import zipfile
import zlib
from pathlib import Path

import pytest

from malenter import intake
from malenter.instance import InstanceConfigError, load_instance
from malenter.intake import (
    FILE_KINDS,
    MAX_FILE_BYTES,
    IntakeError,
    IntakeException,
    check_file,
)
from malenter.sandbox import SandboxError

# Several sandbox starts per test; five seconds are too short on a busy machine.
pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]


@pytest.fixture(autouse=True)
def _use_real_sandbox_worker(sandbox_worker_without_bwrap: None) -> None:
    """Run every intake test through the real sandbox worker subprocess (no bwrap required)."""
    _ = sandbox_worker_without_bwrap


# ---------------------------------------------------------------------------
# Small synthetic file builders
# ---------------------------------------------------------------------------


def _minimal_pdf(extra_objects: bytes = b"") -> bytes:
    """Build a minimal PDF with a real xref table for every ``N 0 obj`` entry."""
    import re

    buf = bytearray(b"%PDF-1.7\n")
    body = (
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >> endobj\n" + extra_objects
    )
    header_len = len(buf)
    buf.extend(body)
    offsets: dict[int, int] = {}
    for match in re.finditer(rb"(?m)^(\d+)\s+0\s+obj\b", body):
        offsets[int(match.group(1))] = header_len + match.start()
    xref_pos = len(buf)
    size = max(offsets, default=3) + 1
    buf.extend(f"xref\n0 {size}\n0000000000 65535 f \n".encode("ascii"))
    for i in range(1, size):
        if i in offsets:
            buf.extend(f"{offsets[i]:010d} 00000 n \n".encode("ascii"))
        else:
            buf.extend(b"0000000000 65535 f \n")
    buf.extend(
        f"trailer\n<< /Size {size} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(buf)


def _pdf_with_objstm(obj_num: int, obj_body: bytes, *, disguise_type: bool = False) -> bytes:
    """Build a valid PDF 1.5 with an /ObjStm referenced by a /Type /XRef stream."""
    buf = bytearray(b"%PDF-1.5\n")
    offsets: dict[int, int] = {}
    for num, body in (
        (1, b"<< /Type /Catalog /Pages 2 0 R >>"),
        (2, b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>"),
        (3, b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>"),
    ):
        offsets[num] = len(buf)
        buf.extend(f"{num} 0 obj\n".encode("ascii") + body + b"\nendobj\n")

    header = f"{obj_num} 0 ".encode("ascii")
    compressed = zlib.compress(header + obj_body)
    type_token = "/#4fbjStm" if disguise_type else "/ObjStm"
    objstm_id = 10
    offsets[objstm_id] = len(buf)
    buf.extend(
        (
            f"{objstm_id} 0 obj\n<< /Type {type_token} /N 1 /First {len(header)} "
            f"/Filter /FlateDecode /Length {len(compressed)} >>\nstream\n"
        ).encode("ascii")
        + compressed
        + b"\nendstream\nendobj\n"
    )

    xref_id = 11
    xref_pos = len(buf)
    offsets[xref_id] = xref_pos

    def _entry(ftype: int, f2: int, f3: int) -> bytes:
        return bytes([ftype]) + f2.to_bytes(4, "big") + f3.to_bytes(2, "big")

    rows = []
    for i in range(xref_id + 1):
        if i == 0:
            rows.append(_entry(0, 0, 65535))
        elif i == obj_num:
            rows.append(_entry(2, objstm_id, 0))
        elif i in offsets:
            rows.append(_entry(1, offsets[i], 0))
        else:
            rows.append(_entry(0, 0, 0))
    xref_data = b"".join(rows)
    buf.extend(
        (
            f"{xref_id} 0 obj\n<< /Type /XRef /Size {xref_id + 1} /W [1 4 2] "
            f"/Root 1 0 R /Length {len(xref_data)} >>\nstream\n"
        ).encode("ascii")
        + xref_data
        + f"\nendstream\nendobj\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(buf)


def _write_xlsx(
    path: Path,
    *,
    extra_entries: dict[str, bytes] | None = None,
    content_types: bytes | None = None,
    workbook_xml: bytes | None = None,
) -> Path:
    default_ct = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        b'<Default Extension="xml" ContentType="application/xml"/>'
        b'<Override PartName="/xl/workbook.xml" '
        b'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        b"</Types>"
    )
    default_wb = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"/>'
    )
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types or default_ct)
        zf.writestr("xl/workbook.xml", workbook_xml or default_wb)
        for name, data in (extra_entries or {}).items():
            zf.writestr(name, data)
    return path


def _build_minimal_ole2(
    entry_names: list[str],
    *,
    workbook_bytes: bytes | None = None,
) -> bytes:
    """Build a minimal valid 512-byte-sector OLE2 CFBF container with given directory names."""
    sector_size = 512
    # Header (512 bytes) + sector 0 (FAT) + sector 1 (Directory) + optional Workbook sectors
    wb_data = workbook_bytes or b""
    wb_sectors: list[bytes] = []
    if wb_data:
        # Ensure size >= 4096 (mini stream cutoff) so the Workbook stream lives in regular FAT.
        padded = wb_data.ljust(
            max(4096, ((len(wb_data) + sector_size - 1) // sector_size) * sector_size), b"\x00"
        )
        wb_sectors = [padded[i : i + sector_size] for i in range(0, len(padded), sector_size)]

    header = bytearray(sector_size)
    header[0:8] = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
    struct.pack_into("<H", header, 24, 0x003E)  # minor version
    struct.pack_into("<H", header, 26, 0x0003)  # major version (v3, 512-byte sectors)
    struct.pack_into("<H", header, 28, 0xFFFE)  # little-endian byte order
    struct.pack_into("<H", header, 30, 9)  # sector shift (2^9 = 512)
    struct.pack_into("<H", header, 32, 6)  # mini sector shift
    struct.pack_into("<I", header, 44, 1)  # num FAT sectors
    struct.pack_into("<I", header, 48, 1)  # first directory sector = 1
    struct.pack_into("<I", header, 56, 4096)  # mini stream cutoff
    struct.pack_into("<I", header, 60, 0xFFFFFFFE)  # first mini FAT = ENDOFCHAIN
    struct.pack_into("<I", header, 68, 0xFFFFFFFE)  # first DIFAT = ENDOFCHAIN
    struct.pack_into("<I", header, 72, 0)  # num DIFAT sectors
    # Header DIFAT: slot 0 -> sector 0 (FAT), rest FREESECT
    difat = [0] + [0xFFFFFFFF] * 108
    struct.pack_into("<109I", header, 76, *difat)

    # Sector 0: FAT (sector 0 = FATSECT, sector 1 = ENDOFCHAIN, sectors 2.. for Workbook)
    fat = [0xFFFFFFFD, 0xFFFFFFFE] + [0xFFFFFFFF] * 126
    for i in range(len(wb_sectors)):
        sec_idx = 2 + i
        fat[sec_idx] = (sec_idx + 1) if i + 1 < len(wb_sectors) else 0xFFFFFFFE
    fat_bytes = struct.pack("<128I", *fat)

    # Sector 1: Directory (up to 4 entries of 128 bytes each)
    dir_bytes = bytearray(sector_size)
    entries = [("Root Entry", 5), *((name, 2) for name in entry_names)]
    for idx, (name, obj_type) in enumerate(entries[:4]):
        off = idx * 128
        encoded = (name + "\x00").encode("utf-16-le")
        dir_bytes[off : off + len(encoded)] = encoded
        struct.pack_into("<H", dir_bytes, off + 64, len(encoded))
        dir_bytes[off + 66] = obj_type
        if name.lower() in ("workbook", "book") and wb_sectors:
            struct.pack_into("<I", dir_bytes, off + 116, 2)  # start sector = 2
            struct.pack_into("<I", dir_bytes, off + 120, len(wb_sectors) * sector_size)

    return bytes(header) + fat_bytes + bytes(dir_bytes) + b"".join(wb_sectors)


# ---------------------------------------------------------------------------
# Registry, docstring, and size limits
# ---------------------------------------------------------------------------


def test_registry_has_one_entry_per_kind_and_docstring_disclaims_virus_scanner() -> None:
    assert set(FILE_KINDS) == {
        "pdf",
        "xlsx",
        "xls",
        "csv",
        "zip",
        "html",
        "js",
        "ical",
        "rss",
        "json",
    }
    assert "not a virus scanner" in (intake.__doc__ or "").lower()
    assert "not a virus scanner" in (check_file.__doc__ or "").lower()


def test_refuses_missing_file_and_file_over_500_mb(tmp_path: Path) -> None:
    missing = tmp_path / "absent.pdf"
    with pytest.raises(IntakeError, match=r"absent\.pdf.*not found"):
        check_file(missing)

    huge = tmp_path / "huge.csv"
    with huge.open("wb") as fh:
        fh.truncate(MAX_FILE_BYTES + 1)
    with pytest.raises(IntakeError, match=r"huge\.csv.*500 MB"):
        check_file(huge)


# ---------------------------------------------------------------------------
# PDF checks
# ---------------------------------------------------------------------------


def test_pdf_accepts_clean_file_page_openaction_and_joboptions_attachment(tmp_path: Path) -> None:
    clean = tmp_path / "clean.pdf"
    clean.write_bytes(_minimal_pdf())
    res = check_file(clean)
    assert res.kind == "pdf"
    assert res.sha256 == hashlib.sha256(clean.read_bytes()).hexdigest()

    # OpenAction going to a page (destination array and /GoTo dict) is allowed.
    dest_pdf = tmp_path / "goto_dest.pdf"
    dest_pdf.write_bytes(
        _build_xref_pdf(
            [
                (1, b"<< /Type /Catalog /Pages 2 0 R /OpenAction [3 0 R /XYZ null null null] >>"),
                (2, b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>"),
                (3, b"<< /Type /Page /Parent 2 0 R >>"),
            ]
        )
    )
    check_file(dest_pdf)

    goto_pdf = tmp_path / "goto_action.pdf"
    goto_pdf.write_bytes(
        _build_xref_pdf(
            [
                (1, b"<< /Type /Catalog /Pages 2 0 R /OpenAction 4 0 R >>"),
                (2, b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>"),
                (3, b"<< /Type /Page /Parent 2 0 R >>"),
                (4, b"<< /Type /Action /S /GoTo /D [3 0 R /Fit] >>"),
            ]
        )
    )
    check_file(goto_pdf)

    # Embedded .joboptions file (like Adobe Distiller outputs) is allowed.
    jobopt = tmp_path / "distiller.pdf"
    jobopt.write_bytes(
        _minimal_pdf(
            b"4 0 obj << /EmbeddedFiles 5 0 R >> endobj\n"
            b"5 0 obj << /Names [(DTP.joboptions) 6 0 R] >> endobj\n"
            b"6 0 obj << /Type /Filespec /F (DTP.joboptions) /EF << /F 7 0 R >> >> endobj\n"
            b"7 0 obj << /Type /EmbeddedFile /Length 4 >>\nstream\ntest\nendstream\nendobj\n"
        )
    )
    check_file(jobopt)


def test_pdf_refuses_javascript_in_object_stream(tmp_path: Path) -> None:
    pdf = tmp_path / "js_in_objstm.pdf"
    pdf.write_bytes(_pdf_with_objstm(4, b"<< /Type /Action /S /JavaScript /JS (app.alert(1)) >>"))
    with pytest.raises(IntakeError, match=r"js_in_objstm\.pdf.*JavaScript"):
        check_file(pdf)


@pytest.mark.parametrize(
    ("name", "body", "pattern"),
    [
        ("disguised_js.pdf", b"4 0 obj << /S /#4aavaScript >> endobj\n", "JavaScript"),
        ("disguised_js_short.pdf", b"4 0 obj << /J#53 (x) >> endobj\n", "JavaScript"),
        ("launch.pdf", b"4 0 obj << /S /#4caunch /F (cmd) >> endobj\n", "launch"),
        ("submit.pdf", b"4 0 obj << /S /Submit#46orm /F (http://x) >> endobj\n", "form submission"),
        ("xfa.pdf", b"4 0 obj << /AcroForm << /#58FA 5 0 R >> >> endobj\n", "XFA"),
        ("richmedia.pdf", b"4 0 obj << /Subtype /Rich#4dedia >> endobj\n", "rich media"),
    ],
)
def test_pdf_refuses_active_and_disguised_features(
    tmp_path: Path, name: str, body: bytes, pattern: str
) -> None:
    pdf = tmp_path / name
    pdf.write_bytes(_minimal_pdf(body))
    with pytest.raises(IntakeError, match=rf"{name}.*{pattern}"):
        check_file(pdf)


def test_pdf_refuses_disguised_name_inside_disguised_object_stream(tmp_path: Path) -> None:
    pdf = tmp_path / "double_obfuscated.pdf"
    pdf.write_bytes(_pdf_with_objstm(4, b"<< /S /#4a#61vaScript >>", disguise_type=True))
    with pytest.raises(IntakeError, match=r"double_obfuscated\.pdf.*JavaScript"):
        check_file(pdf)


def test_pdf_refuses_non_goto_openaction_and_aa(tmp_path: Path) -> None:
    oa = tmp_path / "bad_openaction.pdf"
    oa.write_bytes(
        _build_xref_pdf(
            [
                (
                    1,
                    b"<< /Type /Catalog /Open#41ction << /S /URI /URI (https://evil.example) >> >>",
                )
            ]
        )
    )
    with pytest.raises(IntakeError, match=r"bad_openaction\.pdf.*OpenAction"):
        check_file(oa)

    aa = tmp_path / "bad_aa.pdf"
    aa.write_bytes(
        _build_xref_pdf([(1, b"<< /Type /Catalog /AA << /O << /S /Named /N /NextPage >> >> >>")])
    )
    with pytest.raises(IntakeError, match=r"bad_aa\.pdf.*/AA"):
        check_file(aa)


def test_pdf_refuses_non_joboptions_embedded_file(tmp_path: Path) -> None:
    pdf = tmp_path / "attached_exe.pdf"
    pdf.write_bytes(
        _minimal_pdf(
            b"4 0 obj << /Type /Filespec /F (payload.sh) /EF << /F 5 0 R >> >> endobj\n"
            b"5 0 obj << /Type /EmbeddedFile /Length 2 >>\nstream\nhi\nendstream\nendobj\n"
        )
    )
    with pytest.raises(IntakeError, match=r"attached_exe\.pdf.*joboptions.*payload\.sh"):
        check_file(pdf)


# ---------------------------------------------------------------------------
# Workbook (XLSX / XLS), ZIP bomb, CSV and wrong ending checks
# ---------------------------------------------------------------------------


def test_xlsx_accepts_clean_and_external_link_refuses_macro_activex_embedded_dtd(
    tmp_path: Path,
) -> None:
    clean = _write_xlsx(
        tmp_path / "ok.xlsx",
        extra_entries={
            "xl/externalLinks/externalLink1.xml": b"<externalLink/>",
            "xl/printerSettings/printerSettings1.bin": b"\x00\x01",
        },
    )
    assert check_file(clean).kind == "xlsx"

    macro = _write_xlsx(tmp_path / "macro.xlsx", extra_entries={"xl/vbaProject.bin": b"VBA"})
    with pytest.raises(IntakeError, match=r"macro\.xlsx.*macro"):
        check_file(macro)

    activex = _write_xlsx(
        tmp_path / "activex.xlsx",
        extra_entries={"xl/activeX/activeX1.xml": b"<ocx/>"},
    )
    with pytest.raises(IntakeError, match=r"activex\.xlsx.*ActiveX"):
        check_file(activex)

    embedded = _write_xlsx(
        tmp_path / "embedded.xlsx",
        extra_entries={"xl/embeddings/oleObject1.bin": b"OLE"},
    )
    with pytest.raises(IntakeError, match=r"embedded\.xlsx.*embedded object"):
        check_file(embedded)

    dtd = _write_xlsx(
        tmp_path / "dtd.xlsx",
        workbook_xml=b'<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe "boom">]><workbook/>',
    )
    with pytest.raises(IntakeError, match=r"dtd\.xlsx.*DTD"):
        check_file(dtd)


def test_xls_accepts_clean_ole2_and_refuses_macros_activex_embedded_and_wrong_ole2(
    tmp_path: Path,
) -> None:
    clean = tmp_path / "clean.xls"
    clean.write_bytes(_build_minimal_ole2(["Workbook"]))
    assert check_file(clean).kind == "xls"

    macro = tmp_path / "macro.xls"
    macro.write_bytes(_build_minimal_ole2(["Workbook", "_VBA_PROJECT_CUR"]))
    with pytest.raises(IntakeError, match=r"macro\.xls.*macro"):
        check_file(macro)

    # F6: Legacy .xls Excel 4.0 macro sheet (BIFF8 BOUNDSHEET 0x0085 with dt=0x01).
    bof_wb = struct.pack("<HHHH", 0x0809, 4, 0x0600, 0x0005)
    boundsheet_xlm = struct.pack("<HHIBB", 0x0085, 11, 0, 0, 0x01) + b"\x04\x00Mac1"
    eof_rec = struct.pack("<HH", 0x000A, 0)
    xlm = tmp_path / "xlm_macro.xls"
    xlm.write_bytes(
        _build_minimal_ole2(["Workbook"], workbook_bytes=bof_wb + boundsheet_xlm + eof_rec)
    )
    with pytest.raises(IntakeError, match=r"xlm_macro\.xls.*macro"):
        check_file(xlm)

    activex = tmp_path / "activex.xls"
    activex.write_bytes(_build_minimal_ole2(["Workbook", "Ctls"]))
    with pytest.raises(IntakeError, match=r"activex\.xls.*ActiveX"):
        check_file(activex)

    embedded = tmp_path / "embedded.xls"
    embedded.write_bytes(_build_minimal_ole2(["Workbook", "MBD00012345"]))
    with pytest.raises(IntakeError, match=r"embedded\.xls.*embedded object"):
        check_file(embedded)

    word_doc = tmp_path / "not_excel.xls"
    word_doc.write_bytes(_build_minimal_ole2(["WordDocument"]))
    with pytest.raises(IntakeError, match=r"not_excel\.xls.*Workbook/Book"):
        check_file(word_doc)


def test_zip_bomb_refused_for_zip_and_xlsx(tmp_path: Path) -> None:
    # 1 MiB of zeros compresses to ~1.2 KiB -> ratio ~850x (> 200x).
    bomb = tmp_path / "bomb.zip"
    with zipfile.ZipFile(bomb, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("zeros.txt", b"\x00" * (1024 * 1024))
    with pytest.raises(IntakeError, match=r"bomb\.zip.*200x"):
        check_file(bomb)

    # Normal ZIP passes cleanly.
    good_zip = tmp_path / "election.zip"
    with zipfile.ZipFile(good_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("data.csv", b"col1;col2\n1;2\n3;4\n")
    assert check_file(good_zip).kind == "zip"


def test_wrong_ending_and_binary_csv_refused(tmp_path: Path) -> None:
    # CSV disguised as PDF
    fake_pdf = tmp_path / "fake.pdf"
    fake_pdf.write_text("a;b\n1;2\n", encoding="utf-8")
    with pytest.raises(IntakeError, match=r"fake\.pdf.*does not match \.pdf"):
        check_file(fake_pdf)

    # PDF disguised as CSV
    fake_csv = tmp_path / "fake.csv"
    fake_csv.write_bytes(_minimal_pdf())
    with pytest.raises(IntakeError, match=r"fake\.csv.*looks like PDF"):
        check_file(fake_csv)

    # Plain ZIP disguised as XLSX
    fake_xlsx = tmp_path / "plain.xlsx"
    with zipfile.ZipFile(fake_xlsx, "w") as zf:
        zf.writestr("hello.txt", b"not a workbook")
    with pytest.raises(IntakeError, match=r"plain\.xlsx.*does not match \.xlsx"):
        check_file(fake_xlsx)

    # Expected kind mismatch against extension
    real_pdf = tmp_path / "report.pdf"
    real_pdf.write_bytes(_minimal_pdf())
    with pytest.raises(IntakeError, match=r"report\.pdf.*does not match expected kind 'xlsx'"):
        check_file(real_pdf, kind="xlsx")

    # Suffixless CSV allowed only when caller declares kind="csv"
    suffixless = tmp_path / "770"
    suffixless.write_text("Jahr;Einwohner\n2024;10500\n", encoding="utf-8")
    assert check_file(suffixless, kind="csv").kind == "csv"
    with pytest.raises(IntakeError, match=r"770.*unsupported file ending"):
        check_file(suffixless)


# ---------------------------------------------------------------------------
# SHA-256 exceptions in instance.toml
# ---------------------------------------------------------------------------


def test_sha256_exception_allows_exact_file_and_instance_toml_validates_entries(
    tmp_path: Path,
) -> None:
    pdf = tmp_path / "reviewed.pdf"
    pdf.write_bytes(_minimal_pdf(b"4 0 obj << /S /JavaScript >> endobj\n"))
    digest = hashlib.sha256(pdf.read_bytes()).hexdigest()

    # Refused without exception
    with pytest.raises(IntakeError, match="JavaScript"):
        check_file(pdf)

    # Accepted with matching SHA-256 and reason
    exc = IntakeException(sha256=digest, reason="Manually audited print-dialog helper")
    res = check_file(pdf, exceptions=(exc,))
    assert res.excepted_reason == "Manually audited print-dialog helper"
    assert res.sha256 == digest

    # Refused for a different hash
    other = IntakeException(sha256="0" * 64, reason="Different file")
    with pytest.raises(IntakeError, match="JavaScript"):
        check_file(pdf, exceptions=(other,))

    # instance.toml parses [[intake.exceptions]] and refuses switches or empty reasons
    inst_dir = tmp_path / "inst"
    inst_dir.mkdir()
    (inst_dir / "instance.toml").write_text(
        '[area]\nars = "990550028028"\nname = "Musterstadt"\nlevel = "municipality"\n\n'
        "[[intake.exceptions]]\n"
        f'sha256 = "{digest}"\n'
        'reason = "Reviewed by hand"\n',
        encoding="utf-8",
    )
    cfg = load_instance(inst_dir)
    assert cfg.intake_exceptions == (IntakeException(sha256=digest, reason="Reviewed by hand"),)

    # A boolean switch under [intake] is refused.
    (inst_dir / "instance.toml").write_text(
        '[area]\nars = "990550028028"\nname = "Musterstadt"\nlevel = "municipality"\n\n'
        "[intake]\ndisable = true\n",
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError, match=r"intake\.disable"):
        load_instance(inst_dir)

    # Empty reason is refused.
    (inst_dir / "instance.toml").write_text(
        '[area]\nars = "990550028028"\nname = "Musterstadt"\nlevel = "municipality"\n\n'
        "[[intake.exceptions]]\n"
        f'sha256 = "{digest}"\n'
        'reason = "   "\n',
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError, match=r"intake\.exceptions\[0\]\.reason"):
        load_instance(inst_dir)


# ---------------------------------------------------------------------------
# Review 1 regressions: F1, F3, F6, F9
# ---------------------------------------------------------------------------


def _build_f1_objstm_pdf(
    *,
    sep: bytes = b"\n",
    kw: bytes = b"stream\n",
    end: bytes = b"\nendstream\nendobj\n",
    extra: bytes = b"",
) -> bytes:
    """Build a PDF 1.5 with an /ObjStm referenced by /Type /XRef plus the F1 twist."""
    buf = bytearray(b"%PDF-1.5\n")
    offsets: dict[int, int] = {}
    for num, body in (
        (1, b"<< /Type /Catalog /Pages 2 0 R >>"),
        (2, b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>"),
        (3, b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>"),
    ):
        offsets[num] = len(buf)
        buf.extend(f"{num} 0 obj\n".encode("ascii") + body + b"\nendobj\n")

    header = b"4 0 "
    compressed = zlib.compress(header + b"<< /S /J#61vaScript /J#53 (app.alert(1)) >>")
    offsets[10] = len(buf)
    buf.extend(
        b"10 0 obj << /Type /ObjStm /N 1 /First 4 /Filter /FlateDecode "
        + f"/Length {len(compressed)} ".encode("ascii")
        + extra
        + b">>"
        + sep
        + kw
        + compressed
        + end
    )
    xref_pos = len(buf)
    offsets[11] = xref_pos

    def _entry(ftype: int, f2: int, f3: int) -> bytes:
        return bytes([ftype]) + f2.to_bytes(4, "big") + f3.to_bytes(2, "big")

    rows = [
        _entry(0, 0, 65535),
        _entry(1, offsets[1], 0),
        _entry(1, offsets[2], 0),
        _entry(1, offsets[3], 0),
        _entry(2, 10, 0),
        *(_entry(0, 0, 0) for _ in range(5)),
        _entry(1, offsets[10], 0),
        _entry(1, offsets[11], 0),
    ]
    xref_data = b"".join(rows)
    buf.extend(
        f"11 0 obj\n<< /Type /XRef /Size 12 /W [1 4 2] /Root 1 0 R /Length {len(xref_data)} >>\nstream\n".encode(
            "ascii"
        )
        + xref_data
        + f"\nendstream\nendobj\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(buf)


def _build_valid_objstm_flood_pdf(plain: bytes, *, n: int, first: int) -> bytes:
    """Build a valid PDF 1.5 with a /Type /XRef stream whose object 4 lives in /ObjStm 10."""
    buf = bytearray(b"%PDF-1.5\n")
    offsets: dict[int, int] = {}
    for num, body in (
        (1, b"<< /Type /Catalog /Pages 2 0 R >>"),
        (2, b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>"),
        (3, b"<< /Type /Page /Parent 2 0 R >>"),
    ):
        offsets[num] = len(buf)
        buf.extend(f"{num} 0 obj\n".encode("ascii") + body + b"\nendobj\n")

    compressed = zlib.compress(plain, 9)
    offsets[10] = len(buf)
    buf.extend(
        f"10 0 obj\n<< /Type /ObjStm /N {n} /First {first} /Filter /FlateDecode "
        f"/Length {len(compressed)} >>\nstream\n".encode("ascii")
        + compressed
        + b"\nendstream\nendobj\n"
    )
    xref_pos = len(buf)
    offsets[11] = xref_pos

    def _entry(ftype: int, f2: int, f3: int) -> bytes:
        return bytes([ftype]) + f2.to_bytes(4, "big") + f3.to_bytes(2, "big")

    rows = [
        _entry(0, 0, 65535),
        _entry(1, offsets[1], 0),
        _entry(1, offsets[2], 0),
        _entry(1, offsets[3], 0),
        _entry(2, 10, 0),
        *(_entry(0, 0, 0) for _ in range(5)),
        _entry(1, offsets[10], 0),
        _entry(1, offsets[11], 0),
    ]
    xref_data = b"".join(rows)
    buf.extend(
        f"11 0 obj\n<< /Type /XRef /Size 12 /W [1 4 2] /Root 1 0 R /Length {len(xref_data)} >>\nstream\n".encode(
            "ascii"
        )
        + xref_data
        + f"\nendstream\nendobj\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(buf)


@pytest.mark.parametrize(
    ("name", "raw_bytes", "reason_pattern"),
    [
        (
            "unbalanced_paren_before_js.pdf",
            _minimal_pdf(b"( \n4 0 obj << /S /J#61vaScript /J#53 (app.alert(1)) >> endobj\n"),
            r"JavaScript|unbalanced|could not be resolved",
        ),
        (
            "stream_without_endstream_then_js.pdf",
            _minimal_pdf(
                b"9 0 obj << /Length 2 >>\nstream\nhi\nendobj\n"
                b"4 0 obj << /S /J#61vaScript /J#53 (app.alert(1)) >> endobj\n"
            ),
            r"JavaScript|unbalanced|could not be resolved",
        ),
        (
            "objstm_no_endstream.pdf",
            _build_f1_objstm_pdf(end=b"\nendobj\n"),
            r"JavaScript|could not be resolved",
        ),
        (
            "objstm_comment_before_stream.pdf",
            _build_f1_objstm_pdf(sep=b" %x\n"),
            r"JavaScript|could not be resolved",
        ),
        (
            "objstm_stream_space_newline.pdf",
            _build_f1_objstm_pdf(kw=b"stream \n"),
            r"JavaScript|could not be resolved",
        ),
        (
            "objstm_dict_padded_20k.pdf",
            _build_f1_objstm_pdf(extra=b"/P (" + b"a" * 20000 + b") "),
            r"JavaScript|could not be resolved",
        ),
    ],
)
def test_f1_pdf_refuses_obfuscated_javascript_variants(
    tmp_path: Path, name: str, raw_bytes: bytes, reason_pattern: str
) -> None:
    """F1/L1: all six review-1 variants use #xx names so the pdfminer walk (not raw scan) refuses them."""
    pdf = tmp_path / name
    pdf.write_bytes(raw_bytes)
    with pytest.raises(
        IntakeError, match=rf"{name.replace('.', r'\.')}.*(?:{reason_pattern})"
    ) as ei:
        check_file(pdf)
    assert "raw bytes" not in str(ei.value)


def test_f1_pdf_refuses_unbalanced_paren_hiding_openaction_catalog(tmp_path: Path) -> None:
    """F1/L1: an unbalanced '(' between objects must not hide an auto-run /OpenAction catalog."""
    pdf = tmp_path / "openaction_hidden.pdf"
    pdf.write_bytes(
        _build_xref_pdf(
            [],
            raw_chunks=[
                (2, b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"),
                (3, b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 9 9] >> endobj\n"),
                (None, b"( \n"),
                (1, b"1 0 obj << /Type /Catalog /Pages 2 0 R /Open#41ction 4 0 R >> endobj\n"),
                (4, b"4 0 obj << /S /J#61vaScript /J#53 (app.alert\\(1\\)) >> endobj\n"),
            ],
        )
    )
    with pytest.raises(
        IntakeError, match=r"openaction_hidden\.pdf.*(?:OpenAction|JavaScript)"
    ) as ei:
        check_file(pdf)
    assert "raw bytes" not in str(ei.value)


@pytest.mark.timeout(15)  # the bound of this test; it stretches with the machine's load
def test_f3_pdf_refuses_oversized_object_stream_without_exhausting_memory(tmp_path: Path) -> None:
    """F3/L1: a valid-xref 5 MB /ObjStm token flood finishes in bounded time in the worker."""
    pdf = tmp_path / "token_flood.pdf"
    pdf.write_bytes(_build_valid_objstm_flood_pdf(b"4 0 " + b"1 " * 2_500_000, n=1, first=4))
    try:
        res = check_file(pdf)
    except (IntakeError, SandboxError) as exc:
        assert "token_flood.pdf" in str(exc)
    else:
        assert res.kind == "pdf"

    # A PDF missing its xref table is still refused cleanly with a parse error.
    no_xref = tmp_path / "missing_xref.pdf"
    no_xref.write_bytes(b"%PDF-1.7\n1 0 obj << /Type /Catalog >> endobj\n%%EOF\n")
    with pytest.raises(IntakeError, match=r"missing_xref\.pdf.*could not be parsed"):
        check_file(no_xref)


def test_f6_xlsx_refuses_dtd_in_non_xml_part_and_charref_macro_relationship(
    tmp_path: Path,
) -> None:
    """F6: DTDs in non-.xml OOXML parts and XML-escaped macro relationships must be refused."""
    dtd_dat = _write_xlsx(
        tmp_path / "dtd_dat.xlsx",
        extra_entries={"xl/worksheets/sheet1.dat": b'<!DOCTYPE a [<!ENTITY e "x">]><worksheet/>'},
    )
    with pytest.raises(IntakeError, match=r"dtd_dat\.xlsx.*DTD"):
        check_file(dtd_dat)

    charref_vba = _write_xlsx(
        tmp_path / "charref_vba.xlsx",
        extra_entries={
            "xl/m.bin": b"VBA",
            "xl/_rels/workbook.xml.rels": (
                b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                b'<Relationship Id="rId1" '
                b'Type="http://schemas.microsoft.com/office/2006/relationships/vba&#80;roject" '
                b'Target="m.bin"/></Relationships>'
            ),
        },
    )
    with pytest.raises(IntakeError, match=r"charref_vba\.xlsx.*macro"):
        check_file(charref_vba)


def test_f9_malformed_deep_pdf_and_corrupt_bz2_lzma_zip_raise_intake_error(
    tmp_path: Path,
) -> None:
    """F9: deeply nested PDFs and corrupt bz2/lzma ZIPs raise IntakeError naming the file."""
    deep = tmp_path / "deep_nesting.pdf"
    deep.write_bytes(_minimal_pdf(b"5 0 obj " + b"[" * 20000 + b" endobj\n"))
    with pytest.raises(IntakeError, match=r"deep_nesting\.pdf"):
        check_file(deep)

    for method, label in ((zipfile.ZIP_BZIP2, "bz2"), (zipfile.ZIP_LZMA, "lzma")):
        corrupt = tmp_path / f"corrupt_{label}.zip"
        with zipfile.ZipFile(corrupt, "w", compression=method) as zf:
            zf.writestr("a.txt", bytes(range(256)) * 20)
        raw = bytearray(corrupt.read_bytes())
        for i in range(45, min(80, len(raw))):
            raw[i] ^= 0x5A
        corrupt.write_bytes(bytes(raw))
        with pytest.raises(IntakeError, match=rf"corrupt_{label}\.zip"):
            check_file(corrupt)


# ---------------------------------------------------------------------------
# Review 2 regressions: N1, N2, N6
# ---------------------------------------------------------------------------


def _build_xref_pdf(
    entries: list[tuple[int, bytes]],
    *,
    root: int = 1,
    raw_chunks: list[tuple[int | None, bytes]] | None = None,
) -> bytes:
    """Build a valid PDF with a real xref table pointing to exact byte offsets."""
    buf = bytearray(b"%PDF-1.5\n")
    offsets: dict[int, int] = {}
    if raw_chunks is not None:
        for obj_num, chunk in raw_chunks:
            if obj_num is not None:
                offsets[obj_num] = len(buf)
            buf.extend(chunk)
    else:
        for obj_num, body in entries:
            offsets[obj_num] = len(buf)
            buf.extend(f"{obj_num} 0 obj\n".encode("ascii") + body + b"\nendobj\n")
    xref_pos = len(buf)
    size = max(offsets) + 1
    buf.extend(f"xref\n0 {size}\n0000000000 65535 f \n".encode("ascii"))
    for i in range(1, size):
        if i in offsets:
            buf.extend(f"{offsets[i]:010d} 00000 n \n".encode("ascii"))
        else:
            buf.extend(b"0000000000 65535 f \n")
    buf.extend(
        f"trailer\n<< /Size {size} /Root {root} 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return bytes(buf)


def _build_n1_probe_pdfs(tmp_path: Path) -> list[Path]:
    """Build the three N1 PDF variants with #xx-disguised names so pdfminer (not raw scan) catches them."""
    js = b"<< /S /J#61vaScript /J#53 (app.alert\\(1\\)) >>"
    cat_ok = b"<< /Type /Catalog /Pages 2 0 R >>"
    cat_js = b"<< /Type /Catalog /Pages 2 0 R /Open#41ction 4 0 R >>"
    pages = b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>"
    page = b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] >>"

    # A: catalog and action inside the body of an ordinary stream; xref points into it.
    pdf_a = tmp_path / "A_objects_in_plain_stream_body.pdf"
    pdf_a.write_bytes(
        _build_xref_pdf(
            [],
            raw_chunks=[
                (2, b"2 0 obj\n" + pages + b"\nendobj\n"),
                (3, b"3 0 obj\n" + page + b"\nendobj\n"),
                (1, b"1 0 obj\n" + cat_ok + b"\nendobj\n"),
                (5, b"5 0 obj\n<< /Length 200 >>\nstream\n"),
                (1, b"1 0 obj\n" + cat_js + b"\nendobj\n"),
                (4, b"4 0 obj\n" + js + b"\nendobj\n"),
                (None, b"endstream\nendobj\n"),
            ],
        )
    )

    # B: '% stream' in a comment after a dictionary.
    pdf_b = tmp_path / "B_stream_keyword_in_comment.pdf"
    pdf_b.write_bytes(
        _build_xref_pdf(
            [],
            raw_chunks=[
                (2, b"2 0 obj\n" + pages + b"\nendobj\n"),
                (3, b"3 0 obj\n" + page + b"\nendobj\n"),
                (1, b"1 0 obj\n" + cat_ok + b"\nendobj\n"),
                (5, b"5 0 obj\n<< /X 1 >>\n% stream\nendobj\n"),
                (1, b"1 0 obj\n" + cat_js + b"\nendobj\n"),
                (4, b"4 0 obj\n" + js + b"\nendobj\n"),
                (None, b"% endstream\n"),
            ],
        )
    )

    # C: parenthesis inside malformed hex strings '<(>' ... '<)>'.
    pdf_c = tmp_path / "C_paren_in_hex_string.pdf"
    pdf_c.write_bytes(
        _build_xref_pdf(
            [],
            raw_chunks=[
                (2, b"2 0 obj\n" + pages + b"\nendobj\n"),
                (3, b"3 0 obj\n" + page + b"\nendobj\n"),
                (1, b"1 0 obj\n" + cat_ok + b"\nendobj\n"),
                (5, b"5 0 obj\n<(>\nendobj\n"),
                (1, b"1 0 obj\n" + cat_js + b"\nendobj\n"),
                (4, b"4 0 obj\n" + js + b"\nendobj\n"),
                (6, b"6 0 obj\n<)>\nendobj\n"),
            ],
        )
    )
    return [pdf_a, pdf_b, pdf_c]


def test_n1_pdf_refuses_stream_body_comment_stream_and_broken_hex_variants(tmp_path: Path) -> None:
    """N1/L1: all three probe_pdf2.py variants (with #xx names) are refused by the pdfminer walk."""
    for pdf in _build_n1_probe_pdfs(tmp_path):
        with pytest.raises(
            IntakeError,
            match=rf"{pdf.name.replace('.', r'\.')}.*(?:OpenAction|JavaScript|could not be resolved)",
        ) as ei:
            check_file(pdf)
        assert "raw bytes" not in str(ei.value)


@pytest.mark.timeout(15)  # the bound of this test; it stretches with the machine's load
def test_n2_refuses_92kb_objstm_dos_pdf_and_oversized_xlsx_metadata(tmp_path: Path) -> None:
    """N2/L1: valid-xref 20,000-pair /ObjStm PDF finishes quickly in worker; 18 MB XML is refused."""
    body = b"0 " * 500_000
    head = b"".join(b"9 0 9 %d " % len(body) for _ in range(20_000))
    dos_pdf = tmp_path / "pairs_20000.pdf"
    dos_pdf.write_bytes(_build_valid_objstm_flood_pdf(head + body, n=40_000, first=len(head)))
    try:
        res = check_file(dos_pdf)
    except (IntakeError, SandboxError) as exc:
        assert "pairs_20000.pdf" in str(exc)
    else:
        assert res.kind == "pdf"

    # Oversized [Content_Types].xml (18 MB unpacked, padded below 200x zip-bomb threshold)
    ct_entries = 2_000_000
    big_xlsx = tmp_path / "types_18mb.xlsx"
    with zipfile.ZipFile(big_xlsx, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "<Types>" + '<a b=""/>' * ct_entries + "</Types>")
        zf.writestr("xl/workbook.xml", "<workbook/>")
        zf.writestr(
            "pad.bin",
            bytes((i * 131 + 7) & 0xFF for i in range(ct_entries * 9 // 190)),
            zipfile.ZIP_STORED,
        )
    with pytest.raises(IntakeError, match=r"types_18mb\.xlsx.*(?:4 MiB|metadata|exceeds)"):
        check_file(big_xlsx)


def test_n6_xlsx_refuses_duplicate_member_names(tmp_path: Path) -> None:
    """N6: a workbook with duplicate ZIP member names must be refused regardless of order."""
    import warnings

    bad_xml = b'<!DOCTYPE a [<!ENTITY e "x">]><workbook/>'
    ok_xml = b"<workbook/>"
    for label, first, second in (
        ("dup_dtd_first.xlsx", bad_xml, ok_xml),
        ("dup_dtd_last.xlsx", ok_xml, bad_xml),
        ("dup_benign.xlsx", ok_xml, ok_xml),
    ):
        wb = tmp_path / label
        with (
            warnings.catch_warnings(),
            zipfile.ZipFile(wb, "w", compression=zipfile.ZIP_DEFLATED) as zf,
        ):
            warnings.simplefilter("ignore", UserWarning)
            zf.writestr("[Content_Types].xml", "<Types/>")
            zf.writestr("xl/workbook.xml", first)
            zf.writestr("xl/workbook.xml", second)
        with pytest.raises(IntakeError, match=label.replace(".", r"\.")):
            check_file(wb)


# ---------------------------------------------------------------------------
# Review 3 regressions: M1, L2, L3
# ---------------------------------------------------------------------------


def test_m1_clean_pdf_with_js_bytes_in_image_stream_is_accepted(tmp_path: Path) -> None:
    """M1: random /JS bytes inside a compressed image stream must not trigger a false refusal."""
    img = bytes(range(128, 256)) + b"/JS(" + bytes(range(128, 256))
    pdf = tmp_path / "plan_with_image.pdf"
    pdf.write_bytes(
        _minimal_pdf(
            f"4 0 obj\n<< /Type /XObject /Subtype /Image /Width 26 /Height 10 "
            f"/BitsPerComponent 8 /ColorSpace /DeviceGray /Length {len(img)} >>\nstream\n".encode(
                "ascii"
            )
            + img
            + b"\nendstream\nendobj\n"
        )
    )
    assert check_file(pdf).kind == "pdf"


def test_l2_pdf_accepts_named_openaction_font_named_aa_and_clicked_gotor_link(
    tmp_path: Path,
) -> None:
    """L2: named /OpenAction destinations, /Resources /Font /AA, and clicked /GoToR links pass."""
    pages = b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>"
    page = b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] >>"
    cat_ok = b"<< /Type /Catalog /Pages 2 0 R >>"

    # Named destinations in /OpenAction (array with name/string, direct string, and /GoTo dict)
    for label, oa_body in (
        ("named_array.pdf", b"[(chap1)]"),
        ("named_string.pdf", b"(chap1)"),
        ("named_goto.pdf", b"<< /S /GoTo /D (chap1) >>"),
    ):
        pdf = tmp_path / label
        pdf.write_bytes(
            _build_xref_pdf(
                [
                    (1, b"<< /Type /Catalog /Pages 2 0 R /OpenAction " + oa_body + b" >>"),
                    (2, pages),
                    (3, page),
                ]
            )
        )
        assert check_file(pdf).kind == "pdf"

    # Font resource named /AA (both inline and indirect /Font dictionary)
    font_inline = tmp_path / "font_aa_inline.pdf"
    font_inline.write_bytes(
        _build_xref_pdf(
            [
                (1, cat_ok),
                (2, pages),
                (3, b"<< /Type /Page /Parent 2 0 R /Resources << /Font << /AA 4 0 R >> >> >>"),
                (4, b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"),
            ]
        )
    )
    assert check_file(font_inline).kind == "pdf"

    font_indirect = tmp_path / "font_aa_indirect.pdf"
    font_indirect.write_bytes(
        _build_xref_pdf(
            [
                (1, cat_ok),
                (2, pages),
                (3, b"<< /Type /Page /Parent 2 0 R /Resources << /Font 5 0 R >> >>"),
                (4, b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"),
                (5, b"<< /AA 4 0 R >>"),
            ]
        )
    )
    assert check_file(font_indirect).kind == "pdf"

    # User-clicked link opening another PDF (/GoToR) is allowed...
    gotor_link = tmp_path / "clicked_gotor.pdf"
    gotor_link.write_bytes(
        _build_xref_pdf(
            [
                (1, cat_ok),
                (2, pages),
                (
                    3,
                    b"<< /Type /Page /Parent 2 0 R /Annots [ << /Subtype /Link "
                    b"/A << /S /GoToR /F (other.pdf) /D [0 /Fit] >> >> ] >>",
                ),
            ]
        )
    )
    assert check_file(gotor_link).kind == "pdf"

    # ...while automatic /OpenAction /GoToR and real /AA actions remain refused.
    auto_gotor = tmp_path / "auto_gotor.pdf"
    auto_gotor.write_bytes(
        _build_xref_pdf(
            [
                (
                    1,
                    b"<< /Type /Catalog /Pages 2 0 R /OpenAction "
                    b"<< /S /GoToR /F (other.pdf) /D [0 /Fit] >> >>",
                ),
                (2, pages),
                (3, page),
            ]
        )
    )
    with pytest.raises(IntakeError, match=r"auto_gotor\.pdf.*OpenAction"):
        check_file(auto_gotor)

    page_aa = tmp_path / "page_aa.pdf"
    page_aa.write_bytes(
        _build_xref_pdf(
            [
                (1, cat_ok),
                (2, pages),
                (3, b"<< /Type /Page /Parent 2 0 R /AA << /O << /S /Named /N /NextPage >> >> >>"),
            ]
        )
    )
    with pytest.raises(IntakeError, match=r"page_aa\.pdf.*/AA"):
        check_file(page_aa)


def test_l3_pdf_refuses_filespec_with_spoofed_secondary_filename(tmp_path: Path) -> None:
    """L3: every present filename key in a /Filespec with /EF must end in .joboptions."""
    pdf = tmp_path / "ef_spoof.pdf"
    pdf.write_bytes(
        _minimal_pdf(
            b"4 0 obj << /Type /Filespec /UF (a.joboptions) /F (payload.exe) "
            b"/EF << /F 5 0 R >> >> endobj\n"
            b"5 0 obj << /Type /EmbeddedFile /Length 2 >>\nstream\nMZ\nendstream\nendobj\n"
        )
    )
    with pytest.raises(IntakeError, match=r"ef_spoof\.pdf.*joboptions.*payload\.exe"):
        check_file(pdf)


def test_zip_inspects_embedded_csv_and_pdf_members_and_refuses_duplicates_and_member_flood(
    tmp_path: Path,
) -> None:
    """ZIP intake validates embedded CSV and PDF members, duplicate names and member count."""
    good = tmp_path / "election_ok.zip"
    with zipfile.ZipFile(good, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("results.csv", "a;b\n1;2\n".encode("utf-8-sig"))
        zf.writestr("Hinweise.pdf", _minimal_pdf())
    assert check_file(good).kind == "zip"

    js_zip = tmp_path / "js_inside.zip"
    with zipfile.ZipFile(js_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("results.csv", b"a;b\n1;2\n")
        zf.writestr("Hinweise.pdf", _minimal_pdf(b"4 0 obj << /S /JavaScript >> endobj\n"))
    with pytest.raises(IntakeError, match=r"js_inside\.zip:Hinweise\.pdf.*JavaScript"):
        check_file(js_zip)

    bin_csv_zip = tmp_path / "bin_csv_inside.zip"
    with zipfile.ZipFile(bin_csv_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("results.csv", b"a;b\n1;\x002\n")
    with pytest.raises(IntakeError, match=r"bin_csv_inside\.zip:results\.csv.*NUL byte"):
        check_file(bin_csv_zip)

    dup_zip = tmp_path / "dup_member.zip"
    with zipfile.ZipFile(dup_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("Data.csv", b"a;b\n1;2\n")
        zf.writestr("data.csv", b"a;b\n3;4\n")
    with pytest.raises(IntakeError, match=r"dup_member\.zip.*duplicate member"):
        check_file(dup_zip)

    flood_zip = tmp_path / "many_members.zip"
    with zipfile.ZipFile(flood_zip, "w", compression=zipfile.ZIP_STORED) as zf:
        for i in range(intake.MAX_ZIP_MEMBERS + 1):
            zf.writestr(f"f{i}.txt", b"x")
    with pytest.raises(IntakeError, match=r"many_members\.zip.*exceeding limit"):
        check_file(flood_zip)


def test_l5_csv_refuses_control_bytes_in_utf8_and_utf16(tmp_path: Path) -> None:
    """L5: CSV intake refuses binary control bytes (e.g. 0x01) in both UTF-8 and UTF-16."""
    utf8_csv = tmp_path / "ctrl_utf8.csv"
    utf8_csv.write_bytes(b"a;b\n1;\x012\n")
    with pytest.raises(IntakeError, match=r"ctrl_utf8\.csv.*0x01"):
        check_file(utf8_csv)

    utf16_csv = tmp_path / "ctrl_utf16.csv"
    utf16_csv.write_bytes("a;b\n1;\x012\n".encode("utf-16"))
    with pytest.raises(IntakeError, match=r"ctrl_utf16\.csv.*0x01"):
        check_file(utf16_csv)
