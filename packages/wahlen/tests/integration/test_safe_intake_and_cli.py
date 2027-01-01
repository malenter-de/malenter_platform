"""Integration tests for ``python -m wahlen read`` and safe-intake parity across all formats."""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from openpyxl import Workbook

from election_files import read_election_file, reading_from_json
from malenter.intake import IntakeError
from malenter.sandbox import bwrap_available
from wahlen.cli import main as wahlen_main
from wahlen.freeze import freeze_instance
from wahlen.reader import read_election_file_sandboxed

# Multiple sandboxed worker starts per test.
pytestmark = [pytest.mark.integration, pytest.mark.timeout(60)]

TARGET_ARS = "990770042042"
TWIN_ARS = "990787877042"
MISSING_ARS = "990770999888"


def _require_bwrap() -> None:
    ok, reason = bwrap_available()
    if not ok:
        pytest.skip(f"bwrap user namespaces unavailable in this environment: {reason}")


def _write_xlsx(path: Path, sheets: list[tuple[str, list[list[object]]]]) -> Path:
    wb = Workbook()
    for idx, (title, rows) in enumerate(sheets):
        ws = wb.active if idx == 0 else wb.create_sheet(title=title)
        assert ws is not None
        ws.title = title
        for row in rows:
            ws.append(row)
    wb.save(path)
    return path


def _make_federal_zip(tmp_path: Path, helpers: Any) -> Path:
    csv_text = (
        "Bundestagswahl 2025\n"
        "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;"
        "Wahlbezirk;Bezirksart;"
        "Wahlberechtigte (A);Wahlberechtigte ohne Sperrvermerk (A1);"
        "Wahlberechtigte mit Sperrvermerk (A2);Wahlberechtigte nach § 25 Abs. 2 BWO (A3);"
        "Wählende (B);Wählende mit Wahlschein (B1);"
        "Ungültige - Erststimmen;Gültige - Erststimmen;ALP - Erststimmen;BVP - Erststimmen;"
        "Ungültige - Zweitstimmen;Gültige - Zweitstimmen;ALP - Zweitstimmen;BVP - Zweitstimmen\n"
        "901;99;0;77;0042;042;000001;0;300;250;50;0;180;0;2;178;100;78;1;179;99;80\n"
        "901;99;0;77;0042;042;000901;5;0;0;0;0;45;45;0;45;25;20;0;45;24;21\n"
    )
    zip_path = tmp_path / "btw25_invented.zip"
    helpers.write_federal_zip(
        zip_path,
        csv_member="btw25_wbz_ergebnisse.csv",
        csv_text=csv_text,
    )
    return zip_path


def _make_coded_csv_and_companion(tmp_path: Path) -> tuple[Path, Path]:
    comp = _write_xlsx(
        tmp_path / "gw_comp.xlsx",
        [
            (
                "Seelandkreis",
                [
                    [
                        "Gemeinde",
                        "Regionalschlüssel",
                        "Feld",
                        "Wahlvorschlag Kurzbezeichnung",
                        "Wahlvorschlag Langbezeichnung",
                        "Name Einzelbewerberin bzw. -bewerber",
                    ],
                    ["Neuburg am See", TARGET_ARS, "D1", "ALP", "Allgemeine Liste Partei", ""],
                    ["", "", "D17", "FWN", "Freie Wähler Neuburg", ""],
                    ["", "", "D18", "", "Einzelbewerber", "Brandt, Lena"],
                ],
            ),
            (
                "Nachbarkreis",
                [
                    [
                        "Gemeinde",
                        "Regionalschlüssel",
                        "Feld",
                        "Wahlvorschlag Kurzbezeichnung",
                        "Wahlvorschlag Langbezeichnung",
                        "Name Einzelbewerberin bzw. -bewerber",
                    ],
                    ["Altdorf-West", TWIN_ARS, "D1", "ALP", "Allgemeine Liste Partei", ""],
                    ["", "", "D17", "UWA", "Unabhängige Altdorf", ""],
                ],
            ),
        ],
    )
    csv_path = tmp_path / "ergebnis-download-gemeindewahl.csv"
    csv_path.write_text(
        "Gemeinde;Wahlkreisnummer;Erfassungsgebietsnummer;Erfassungsgebietsart;"
        "Ausgezaehlt abweichend Gebiet;Ausgezaehlt abweichend AGS;Ausbleibend;"
        "Wahlberechtigte gesamt (A);Wahlberechtigte ohne Wahlschein (A1);"
        "Wahlberechtigte mit Wahlschein (A2);Wahlberechtigte nicht im WVZ (A3);"
        "Waehlende gesamt (B);Waehlende ohne Wahlschein;Waehlende mit Wahlschein;"
        "Urnenwaehlende mit Wahlschein in Urnenwahllokal;"
        "Briefwaehlende mit Wahlschein in Urnenwahllokal;"
        "Stimmen ungueltige (C);Stimmen gueltige (D);D1;D2;D17;D18;D99;\n"
        f"{TARGET_ARS};{TARGET_ARS}01;77042001;STIMMBEZIRK;;;N;400;350;50;0;200;155;45;0;45;5;540;300;;240;0;;\n"
        f"{TWIN_ARS};{TWIN_ARS}01;78042001;STIMMBEZIRK;;;N;220;200;20;0;120;105;15;0;15;2;118;70;;48;;;\n",
        encoding="utf-8-sig",
    )
    return csv_path, comp


def _make_state_xlsx(tmp_path: Path) -> Path:
    return _write_xlsx(
        tmp_path / "state_2017.xlsx",
        [
            (
                "Daten",
                [
                    ["Endgültige Ergebnisse der Landtagswahl in Schleswig-Holstein 2017"],
                    [
                        "Statistische Kennziffer",
                        "Gemeindename",
                        "Wahlberechtigte ohne Sperrvermerk",
                        "Wahlberechtigte mit Sperrvermerk",
                        "Wahlberechtigte insgesamt",
                        "Briefwähler",
                        "Wähler insgesamt",
                        "Ungültige Stimmen",
                        "Gültige Stimmen",
                        "ALP",
                        "BVP",
                    ],
                    ["", "", "A1", "A2", "A", "B2b", "B", "C", "D", "D1", "D2"],
                    ["77042001", "Neuburg", 260, 40, 300, 30, 150, 2, 148, 90, 58],
                ],
            )
        ],
    )


def test_wahlen_read_cli_handles_zip_xlsx_and_coded_csv_with_exact_parity(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    helpers: Any,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """``python -m wahlen read`` matches direct ``election_files`` across ZIP, XLSX and coded CSV."""
    _ = sandbox_worker_if_no_bwrap

    # 1. Federal ZIP
    zip_path = _make_federal_zip(tmp_path, helpers)
    rc = wahlen_main(["read", str(zip_path), "--key", TARGET_ARS])
    assert rc == 0
    zip_reading = reading_from_json(capsys.readouterr().out)
    assert zip_reading == read_election_file(zip_path, key=TARGET_ARS)

    # 2. Coded CSV with companion (two separate single-file sandboxes)
    csv_path, comp_path = _make_coded_csv_and_companion(tmp_path)
    rc_csv = wahlen_main(
        ["read", str(csv_path), "--key", TARGET_ARS, "--companion", str(comp_path)]
    )
    assert rc_csv == 0
    csv_reading = reading_from_json(capsys.readouterr().out)
    assert csv_reading == read_election_file(csv_path, key=TARGET_ARS, companion=comp_path)

    # 3. Headed state XLSX
    xlsx_path = _make_state_xlsx(tmp_path)
    rc_xlsx = wahlen_main(["read", str(xlsx_path)])
    assert rc_xlsx == 0
    xlsx_reading = reading_from_json(capsys.readouterr().out)
    assert xlsx_reading == read_election_file(xlsx_path)

    # 4. Missing key prints JSON with key_not_found note and exits 1.
    rc_missing = wahlen_main(["read", str(zip_path), "--key", MISSING_ARS])
    assert rc_missing == 1
    captured = capsys.readouterr()
    missing_reading = reading_from_json(captured.out)
    assert any(n.code == "key_not_found" for n in missing_reading.notes)
    assert MISSING_ARS in captured.err

    # 5. Bad key, damaged zip, and unreadable file exit 1 cleanly.
    assert wahlen_main(["read", str(zip_path), "--key", "bad"]) == 1
    assert "wahlen error:" in capsys.readouterr().err

    broken = tmp_path / "damaged.zip"
    broken.write_bytes(b"PK\x03\x04truncated")
    assert wahlen_main(["read", str(broken)]) == 1
    err_broken = capsys.readouterr().err
    assert "wahlen error:" in err_broken and "damaged.zip" in err_broken

    if os.geteuid() != 0:
        locked = tmp_path / "unreadable.zip"
        locked.write_bytes(b"placeholder")
        locked.chmod(0o000)
        try:
            assert wahlen_main(["read", str(locked)]) == 1
            assert capsys.readouterr().err
        finally:
            locked.chmod(0o600)


def test_wahlen_read_honours_instance_sha256_intake_exception(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """Req. 2: reviewed [[intake.exceptions]] in instance.toml allow an exact SHA-256 with reason."""
    _ = sandbox_worker_if_no_bwrap
    # Build a valid election ZIP whose Hinweise.pdf contains a forbidden /JavaScript token.
    zip_path = tmp_path / "excepted_btw.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "ew24_wbz_ergebnisse.csv",
            (
                "Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;Wahlbezirk;Bezirksart;"
                "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP\n"
                "99;0;77;0042;042;000001;0;100;80;2;78;78\n"
            ).encode("utf-8-sig"),
        )
        zf.writestr(
            "Hinweise.pdf",
            b"%PDF-1.7\n"
            b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
            b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
            b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >> endobj\n"
            b"4 0 obj << /S /JavaScript >> endobj\n"
            b"xref\n0 5\n0000000000 65535 f \n0000000009 00000 n \n"
            b"0000000058 00000 n \n0000000115 00000 n \n0000000188 00000 n \n"
            b"trailer << /Size 5 /Root 1 0 R >>\nstartxref\n225\n%%EOF\n",
        )
    digest = hashlib.sha256(zip_path.read_bytes()).hexdigest()

    # Refused without exception.
    assert wahlen_main(["read", str(zip_path), "--key", TARGET_ARS]) == 1
    assert "JavaScript" in capsys.readouterr().err

    # Accepted when the exact SHA-256 is reviewed in instance.toml, printing its reason to stderr.
    inst = tmp_path / "inst"
    inst.mkdir()
    (inst / "instance.toml").write_text(
        f'[area]\nars = "{TARGET_ARS}"\nname = "Neuburg"\nlevel = "municipality"\n\n'
        "[[intake.exceptions]]\n"
        f'sha256 = "{digest}"\n'
        'reason = "Reviewed federal remarks PDF"\n',
        encoding="utf-8",
    )
    rc = wahlen_main(["read", str(zip_path), "--key", TARGET_ARS, "--instance", str(inst)])
    assert rc == 0
    captured = capsys.readouterr()
    assert "Reviewed federal remarks PDF" in captured.err
    assert reading_from_json(captured.out) == read_election_file(zip_path, key=TARGET_ARS)


def test_real_bwrap_election_file_parity_and_cli_subprocess(
    tmp_path: Path,
    helpers: Any,
) -> None:
    """Real bwrap parity: ZIP, XLSX, and coded CSV + companion match direct reads inside bwrap."""
    _require_bwrap()
    zip_path = _make_federal_zip(tmp_path, helpers)
    csv_path, comp_path = _make_coded_csv_and_companion(tmp_path)
    xlsx_path = _make_state_xlsx(tmp_path)

    assert read_election_file_sandboxed(zip_path, key=TARGET_ARS) == read_election_file(
        zip_path, key=TARGET_ARS
    )
    assert read_election_file_sandboxed(
        csv_path, key=TARGET_ARS, companion=comp_path
    ) == read_election_file(csv_path, key=TARGET_ARS, companion=comp_path)
    assert read_election_file_sandboxed(xlsx_path) == read_election_file(xlsx_path)

    proc = subprocess.run(
        [sys.executable, "-m", "wahlen", "read", str(zip_path), "--key", TARGET_ARS],
        check=False,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    assert reading_from_json(proc.stdout) == read_election_file(zip_path, key=TARGET_ARS)


def test_l5_freeze_honours_instance_sha256_intake_exception(
    tmp_path: Path,
    empty_catalogue: Path,
    capsys: pytest.CaptureFixture[str],
    build_invented_municipality: Callable[[Path], tuple[Path, Path]],
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """L5: ``freeze_instance`` forwards [[intake.exceptions]] from instance.toml."""
    _ = sandbox_worker_if_no_bwrap
    inst, archive = build_invented_municipality(tmp_path)
    zip_path = archive / "btw13.zip"
    old_sha = hashlib.sha256(zip_path.read_bytes()).hexdigest()

    js_pdf = (
        b"%PDF-1.7\n"
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >> endobj\n"
        b"4 0 obj << /S /JavaScript >> endobj\n"
        b"xref\n0 5\n0000000000 65535 f \n0000000009 00000 n \n"
        b"0000000058 00000 n \n0000000115 00000 n \n0000000188 00000 n \n"
        b"trailer << /Size 5 /Root 1 0 R >>\nstartxref\n225\n%%EOF\n"
    )
    with zipfile.ZipFile(zip_path, "a", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("Hinweise.pdf", js_pdf)
    new_sha = hashlib.sha256(zip_path.read_bytes()).hexdigest()

    sources_toml = inst / "elections" / "sources.toml"
    sources_toml.write_text(
        sources_toml.read_text(encoding="utf-8").replace(old_sha, new_sha),
        encoding="utf-8",
    )

    out_fail = tmp_path / "out_fail"
    with pytest.raises(IntakeError, match="JavaScript"):
        freeze_instance(inst, archive, out_fail, catalogue_dir=empty_catalogue)

    instance_toml = inst / "instance.toml"
    instance_toml.write_text(
        instance_toml.read_text(encoding="utf-8")
        + "\n[[intake.exceptions]]\n"
        + f'sha256 = "{new_sha}"\n'
        + 'reason = "Reviewed federal remarks PDF in freeze"\n',
        encoding="utf-8",
    )
    out_ok = tmp_path / "out_ok"
    written = freeze_instance(inst, archive, out_ok, catalogue_dir=empty_catalogue)
    assert len(written) == 12
    assert "Reviewed federal remarks PDF in freeze" in capsys.readouterr().err


def test_l5_coded_csv_honours_instance_sha256_intake_exception_for_companion(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """L5: reviewed [[intake.exceptions]] also applies to a coded CSV's companion workbook."""
    _ = sandbox_worker_if_no_bwrap
    csv_path, comp_path = _make_coded_csv_and_companion(tmp_path)
    # Inject a macro member into the companion .xlsx so intake refuses it unless excepted.
    with zipfile.ZipFile(comp_path, "a", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("xl/vbaProject.bin", b"VBA-placeholder")
    comp_sha = hashlib.sha256(comp_path.read_bytes()).hexdigest()

    rc_refused = wahlen_main(
        ["read", str(csv_path), "--key", TARGET_ARS, "--companion", str(comp_path)]
    )
    assert rc_refused == 1
    assert "macro" in capsys.readouterr().err

    inst = tmp_path / "inst"
    inst.mkdir()
    (inst / "instance.toml").write_text(
        f'[area]\nars = "{TARGET_ARS}"\nname = "Neuburg"\nlevel = "municipality"\n\n'
        "[[intake.exceptions]]\n"
        f'sha256 = "{comp_sha}"\n'
        'reason = "Reviewed companion workbook macro"\n',
        encoding="utf-8",
    )
    rc_ok = wahlen_main(
        [
            "read",
            str(csv_path),
            "--key",
            TARGET_ARS,
            "--companion",
            str(comp_path),
            "--instance",
            str(inst),
        ]
    )
    assert rc_ok == 0
    captured = capsys.readouterr()
    assert "Reviewed companion workbook macro" in captured.err
    assert reading_from_json(captured.out) == read_election_file(
        csv_path, key=TARGET_ARS, companion=comp_path
    )
