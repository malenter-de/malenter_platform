"""Archive proof test verifying every transcription's ``report.pdf_page_count`` against its PDF.

Skipped when ``ELECTION_FILES_STATISTISCHE_BIBLIOTHEK_ARCHIVE`` or
``ELECTION_FILES_STATISTIK_NORD_ARCHIVE`` is unset, or ``pdfinfo`` is unavailable.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from election_files import read_report_transcription

pytestmark = pytest.mark.system

_PAGES_RE = re.compile(r"^Pages:\s+(\d+)\s*$", re.MULTILINE)


def _pdf_page_count(pdf_path: Path) -> int:
    proc = subprocess.run(
        ["pdfinfo", str(pdf_path)],
        capture_output=True,
        text=True,
        check=True,
    )
    match = _PAGES_RE.search(proc.stdout)
    assert match is not None, f"pdfinfo returned no Pages line for {pdf_path}"
    return int(match.group(1))


@pytest.mark.timeout(120)
def test_report_transcription_pdf_page_counts_match_archive_pdfs(
    statistische_bibliothek_archive: Path,
    statistik_nord_archive: Path,
) -> None:
    """Every instance transcription's report.pdf_page_count and SHA-256 match its archived PDF."""
    if shutil.which("pdfinfo") is None:
        pytest.skip("pdfinfo is not available on PATH")

    pdfs_by_name: dict[str, list[Path]] = {}
    for archive in (statistische_bibliothek_archive, statistik_nord_archive):
        for pdf in archive.rglob("*.pdf"):
            pdfs_by_name.setdefault(pdf.name, []).append(pdf)

    tx_dir = (
        Path(__file__).resolve().parents[4]
        / "instances"
        / "malente"
        / "elections"
        / "transcriptions"
    )
    tx_files = sorted(tx_dir.glob("*.json"))
    assert len(tx_files) >= 24, f"Expected at least 24 transcriptions, found {len(tx_files)}"

    checked = 0
    for tx_path in tx_files:
        doc = json.loads(tx_path.read_text(encoding="utf-8"))
        report = doc["report"]
        filename = report["file"]
        expected_sha = report["sha256"]
        declared_pages = report["pdf_page_count"]

        candidates = pdfs_by_name.get(filename, ())
        matched_pdf = next(
            (p for p in candidates if hashlib.sha256(p.read_bytes()).hexdigest() == expected_sha),
            None,
        )
        assert matched_pdf is not None, (
            f"{tx_path.name}: no archived PDF named {filename!r} with SHA-256 {expected_sha}"
        )
        actual_pages = _pdf_page_count(matched_pdf)
        assert declared_pages == actual_pages, (
            f"{tx_path.name}: declared report.pdf_page_count={declared_pages} "
            f"!= actual PDF page count {actual_pages} ({matched_pdf.name})"
        )
        read_report_transcription(
            tx_path,
            expected_report_sha256=expected_sha,
            expected_report_filename=filename,
        )
        checked += 1

    assert checked == len(tx_files)
