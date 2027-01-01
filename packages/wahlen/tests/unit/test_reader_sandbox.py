"""Unit tests for sandboxed election-file reading, error preservation and intake refusals."""

from __future__ import annotations

import threading
import time
import zipfile
from pathlib import Path
from typing import Any

import pytest

from election_files import (
    ElectionFileError,
    UnknownColumnError,
    ZipLimitError,
)
from malenter import sandbox
from malenter.intake import MAX_FILE_BYTES, MAX_XLSX_META_XML_BYTES, IntakeError
from malenter.sandbox import SandboxUnavailableError
from wahlen import cli as wahlen_cli
from wahlen import freeze as wahlen_freeze
from wahlen.reader import read_election_file_sandboxed

# Several worker starts per test; give generous room on busy hosts.
pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]


def _minimal_xlsx_bytes(extra_entries: dict[str, bytes] | None = None) -> bytes:
    import io

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            b'<?xml version="1.0" encoding="UTF-8"?>'
            b'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            b'<Default Extension="xml" ContentType="application/xml"/>'
            b'<Override PartName="/xl/workbook.xml" '
            b'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            b"</Types>",
        )
        zf.writestr(
            "xl/workbook.xml",
            b'<?xml version="1.0" encoding="UTF-8"?>'
            b'<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"/>',
        )
        for name, data in (extra_entries or {}).items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_wahlen_read_cli_default_max_member_bytes_defers_to_dispatcher() -> None:
    """``python -m wahlen read`` defaults --max-member-bytes to None so spreadsheets get 128 MiB."""
    args = wahlen_cli._build_parser().parse_args(["read", "table.xlsx"])
    assert args.max_member_bytes is None
    assert args.companion is None
    assert args.key is None
    assert args.instance is None


def test_req5_no_fallback_when_bwrap_missing_or_cannot_start(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    helpers: Any,
) -> None:
    """Req. 5: missing or failing bwrap refuses with installation instructions, never falls back."""
    zip_path = tmp_path / "sample.zip"
    helpers.write_federal_zip(
        zip_path,
        csv_member="btw25_wbz_ergebnisse.csv",
        csv_text="Land;Kreis\n03;59\n",
    )

    monkeypatch.setattr(sandbox.shutil, "which", lambda *_a, **_kw: None)
    with pytest.raises(SandboxUnavailableError, match=r"sample\.zip.*bubblewrap"):
        read_election_file_sandboxed(zip_path)

    monkeypatch.setattr(sandbox.shutil, "which", lambda *_a, **_kw: "/usr/bin/bwrap")
    monkeypatch.setattr(
        sandbox,
        "_run_bounded",
        lambda *_a, **_kw: (
            1,
            b"",
            b"bwrap: Creating new namespace failed: Operation not permitted\n",
        ),
    )
    with pytest.raises(SandboxUnavailableError, match=r"sample\.zip.*bubblewrap"):
        read_election_file_sandboxed(zip_path, source_format="federal_zip")


def test_req5_reader_refusals_keep_type_and_sentence_through_sandbox(
    tmp_path: Path,
    helpers: Any,
    sandbox_worker_without_bwrap: None,
) -> None:
    """Req. 5: ElectionFileError, UnknownColumnError and ZipLimitError survive the sandbox intact."""
    _ = sandbox_worker_without_bwrap

    # 1. UnknownColumnError keeps both its exact subclass and its exact sentence (no double wrap).
    unknown_zip = tmp_path / "unknown_col.zip"
    helpers.write_federal_zip(
        unknown_zip,
        csv_member="ew24_wbz_ergebnisse.csv",
        csv_text=(
            "Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;Wahlbezirk;Bezirksart;"
            "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;MysterySpalte\n"
            "99;0;77;0042;042;000001;0;100;80;2;78;78\n"
        ),
    )
    # Trigger UnknownColumnError in structural header (blank heading in CSV).
    bad_hdr_zip = tmp_path / "bad_hdr.zip"
    helpers.write_federal_zip(
        bad_hdr_zip,
        csv_member="ew24_wbz_ergebnisse.csv",
        csv_text=(
            "Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;Wahlbezirk;Bezirksart;"
            "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;\n"
            "99;0;77;0042;042;000001;0;100;80;2;78;78\n"
        ),
    )
    with pytest.raises(ElectionFileError) as exc_base:
        read_election_file_sandboxed(bad_hdr_zip)
    assert type(exc_base.value) is ElectionFileError
    assert "ew24_wbz_ergebnisse.csv" in str(exc_base.value)

    # Trigger UnknownColumnError directly via a CSV with an unrecognised heading.
    comp = tmp_path / "comp.xlsx"
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Feldbezeichnungen"
    ws.append(["Bundestagswahl 2025 in Testland"])
    ws.append(["Wahlkreis", "D1", "F1"])
    ws.append(["1", "ALP", "ALP"])
    wb.save(comp)

    bad_csv = tmp_path / "unknown_col.csv"
    bad_csv.write_text(
        "Wahlbezirk;Wahlbezirksart;Fremdspalte;Wahlberechtigte gesamt (A);"
        "Waehlende gesamt (B);Stimmen gueltige (D);D1\n"
        "77042001;STIMMBEZIRK;x;100;80;80;80\n",
        encoding="utf-8",
    )
    with pytest.raises(UnknownColumnError) as exc_unk:
        read_election_file_sandboxed(bad_csv, companion=comp, state_prefix="990")
    assert type(exc_unk.value) is UnknownColumnError
    assert str(exc_unk.value) == "Unknown column heading 'Fremdspalte' in unknown_col.csv"
    assert exc_unk.value.heading == "Fremdspalte"
    assert exc_unk.value.member == "unknown_col.csv"

    # 2. ZipLimitError keeps its exact subclass and sentence through the sandbox.
    with pytest.raises(ZipLimitError) as exc_zip:
        read_election_file_sandboxed(unknown_zip, max_member_bytes=16)
    assert type(exc_zip.value) is ZipLimitError
    assert "exceeding limit 16" in str(exc_zip.value)


def test_req7_zip_bomb_oversized_spreadsheet_member_and_oversized_csv_refused_before_parser(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    sandbox_worker_without_bwrap: None,
) -> None:
    """Req. 7: ZIP bomb, oversized spreadsheet member, and >500 MiB CSV fail IntakeError before parsing."""
    _ = sandbox_worker_without_bwrap

    # 1. Invented ZIP bomb (2 MiB of zeros compresses to ~2 KiB -> >200x compression ratio).
    bomb_zip = tmp_path / "bomb.zip"
    with zipfile.ZipFile(bomb_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("btw25_wbz_ergebnisse.csv", b"\x00" * (2 * 1024 * 1024))
    with pytest.raises(IntakeError, match=r"bomb\.zip.*200x"):
        read_election_file_sandboxed(bomb_zip)

    # 2a. Invented spreadsheet (.xlsx) with an oversized compressed worksheet member (>200x ratio).
    bomb_xlsx = tmp_path / "oversized_sheet.xlsx"
    bomb_xlsx.write_bytes(
        _minimal_xlsx_bytes({"xl/worksheets/sheet1.xml": b" " * (2 * 1024 * 1024)})
    )
    with pytest.raises(IntakeError, match=r"oversized_sheet\.xlsx.*200x"):
        read_election_file_sandboxed(bomb_xlsx)

    # 2b. Invented spreadsheet (.xlsx) with an oversized metadata XML member (>4 MiB, uncompressed).
    big_meta_xlsx = tmp_path / "oversized_meta.xlsx"
    big_rels = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + (b"<!--" + b"a" * 60 + b"-->") * ((MAX_XLSX_META_XML_BYTES // 64) + 200)
        + b"</Relationships>"
    )
    with zipfile.ZipFile(big_meta_xlsx, "w", compression=zipfile.ZIP_STORED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            b'<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>',
        )
        zf.writestr("xl/workbook.xml", b'<?xml version="1.0"?><workbook/>')
        zf.writestr("xl/_rels/workbook.xml.rels", big_rels)
    with pytest.raises(IntakeError, match=r"oversized_meta\.xlsx.*exceeds size limit"):
        read_election_file_sandboxed(big_meta_xlsx)

    # 3. Invented CSV beyond the 500 MiB size limit (sparse file -> 0 disk blocks, refused in parent).
    huge_csv = tmp_path / "huge.csv"
    with huge_csv.open("wb") as fh:
        fh.truncate(MAX_FILE_BYTES + 1)
    # Refused strictly in parent preflight even when bwrap is absent / never started!
    monkeypatch.setattr(sandbox.shutil, "which", lambda *_a, **_kw: None)
    with pytest.raises(IntakeError, match=r"huge\.csv.*500 MB"):
        read_election_file_sandboxed(huge_csv)

    # Also verify CLI returns exit code 1 with the IntakeError on stderr.
    rc = wahlen_cli.main(["read", str(huge_csv)])
    assert rc == 1


def test_req6_freeze_reads_at_most_four_files_concurrently(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    helpers: Any,
) -> None:
    """Req. 6: parallel archive reading never exceeds four concurrent readers and keeps order."""
    from datetime import date

    from wahlen.instance import ElectionDecl, ElectionsInstanceConfig, ElectionSourceDecl
    from wahlen.model import BilingualText
    from wahlen.parties import build_party_registry
    from wahlen.places import PlacesConfig

    assert wahlen_freeze.MAX_CONCURRENT_READS == 4

    lock = threading.Lock()
    active = 0
    peak = 0

    def _fake_read(
        decl: ElectionDecl,
        source_decl: ElectionSourceDecl,
        *,
        archive_dir: Path,
        ars: str,
        area_name: str | None = None,
        instance_root: Path | None = None,
        intake_exceptions: Any = (),
        party_registry: Any = None,
    ) -> Any:
        nonlocal active, peak
        del (
            source_decl,
            archive_dir,
            ars,
            area_name,
            instance_root,
            intake_exceptions,
            party_registry,
        )
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(0.03)
        with lock:
            active -= 1
        return helpers.make_election(decl.slug, election_date=decl.election_date)

    import wahlen.verified_sources as wahlen_verified_sources

    monkeypatch.setattr(wahlen_verified_sources, "_read_verified_source", _fake_read)

    decls = tuple(
        ElectionDecl(
            slug=f"bundestagswahl-{2010 + i}",
            kind="federal",
            election_date=date(2010 + i, 9, 1),
            round=1,
            title=BilingualText(de=f"Wahl {i}", en=f"Election {i}"),
            sources=(
                ElectionSourceDecl(
                    meta=helpers.make_source(f"src-{i}"),
                    format="federal_zip",
                    file=f"btw{i}.zip",
                ),
            ),
        )
        for i in range(9)
    )
    cfg = ElectionsInstanceConfig(
        root=tmp_path,
        area=helpers.invented_area,
        licence="CC-BY-4.0",
        elections=decls,
        places=PlacesConfig(places=(), unresolved=()),
        parties=build_party_registry(()),
        gaps=(),
        accepted_checks=(),
    )

    loaded = wahlen_freeze.load_election_inputs_from_archive(cfg, tmp_path)
    assert [e.slug for e in loaded] == [d.slug for d in decls]
    assert 2 <= peak <= 4


def test_m1_unkeyed_federal_zip_raises_sandbox_limits_while_keyed_keeps_default(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """M1: unkeyed federal ZIPs need whole-archive sandbox limits; keyed reads keep DEFAULT_LIMITS."""
    import wahlen.reader as reader_mod
    from malenter.sandbox import DEFAULT_LIMITS, SandboxLimits

    zip_path = tmp_path / "btw25_wbz.zip"
    zip_path.write_bytes(b"PK\x05\x06" + b"\x00" * 18)

    seen_limits: list[SandboxLimits] = []

    def _capture(*_args: Any, **kwargs: Any) -> Any:
        seen_limits.append(kwargs["limits"])
        return object()

    monkeypatch.setattr(reader_mod, "run_reader_in_sandbox", _capture)

    read_election_file_sandboxed(zip_path)
    read_election_file_sandboxed(zip_path, source_format="federal_zip", key="990770042042")
    custom = SandboxLimits(memory_bytes=512 * 1024 * 1024, max_output_bytes=4 * 1024 * 1024)
    read_election_file_sandboxed(zip_path, source_format="federal_zip", key=None, limits=custom)

    unkeyed_limits, keyed_limits, explicit_limits = seen_limits
    assert unkeyed_limits.memory_bytes >= 6 * 1024 * 1024 * 1024
    assert unkeyed_limits.max_output_bytes >= 768 * 1024 * 1024
    assert keyed_limits == DEFAULT_LIMITS
    assert explicit_limits == custom


def test_m1_worker_memory_error_during_encoding_emits_clean_envelope(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """M1: MemoryError while encoding worker output emits a clean JSON error, not a traceback."""
    import io
    import json

    from malenter import _sandbox_worker

    sample = tmp_path / "sample.txt"
    sample.write_text("ok", encoding="utf-8")

    request = {
        "mode": "reader",
        "target": "pathlib:Path",
        "input_path": str(sample),
        "skip_intake": True,
        "limits": {},
    }
    monkeypatch.setattr(_sandbox_worker, "_apply_limits", lambda _limits: None)
    monkeypatch.setattr(_sandbox_worker, "_forbid_new_processes", lambda _limits: None)
    monkeypatch.setattr(_sandbox_worker, "_resolve_target", lambda _target: lambda _p: {"ok": 1})

    def _oom(_obj: Any) -> str:
        raise MemoryError

    monkeypatch.setattr(_sandbox_worker, "dumps_typed", _oom)
    monkeypatch.setattr(_sandbox_worker.sys, "stdin", io.StringIO(json.dumps(request)))
    err_buf = io.StringIO()
    out_buf = io.StringIO()
    monkeypatch.setattr(_sandbox_worker.sys, "stderr", err_buf)
    monkeypatch.setattr(_sandbox_worker.sys, "stdout", out_buf)

    rc = _sandbox_worker.main()
    assert rc == _sandbox_worker.READER_ERROR_EXIT_CODE
    assert out_buf.getvalue() == ""
    assert "Traceback" not in err_buf.getvalue()
    envelope = json.loads(err_buf.getvalue())
    assert envelope["error_class"] == "builtins:MemoryError"
    assert "memory limit" in envelope["message"].lower()
