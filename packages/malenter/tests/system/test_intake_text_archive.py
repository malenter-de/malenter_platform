"""Archive system tests checking real ``.html``, ``.htm`` and ``.js`` files via ``check_file``.

Skipped when the corresponding environment variable
(``ELECTION_FILES_KREIS_OH_ARCHIVE`` or ``ELECTION_FILES_KREIS_PLOEN_ARCHIVE``)
is unset or does not point to an existing directory.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from malenter.intake import check_file

pytestmark = [pytest.mark.system, pytest.mark.timeout(120)]

_TEXT_SUFFIX_TO_KIND: dict[str, str] = {
    ".html": "html",
    ".htm": "html",
    ".js": "js",
}


def _assert_all_text_files_pass_intake(root: Path) -> None:
    files = sorted(
        path
        for path in root.rglob("*")
        if path.is_file() and path.suffix.lower() in _TEXT_SUFFIX_TO_KIND
    )
    assert files, f"No .html, .htm or .js files found below {root}"

    failures: list[str] = []
    for path in files:
        expected_kind = _TEXT_SUFFIX_TO_KIND[path.suffix.lower()]
        try:
            result = check_file(path)
        except Exception as exc:
            failures.append(f"{path.relative_to(root)}: {exc}")
            continue
        if result.kind != expected_kind:
            failures.append(
                f"{path.relative_to(root)}: expected kind {expected_kind!r}, got {result.kind!r}"
            )

    assert not failures, "Files failed intake:\n" + "\n".join(failures)


def test_archive_kreis_oh_html_htm_and_js_pass_intake(
    kreis_oh_archive: Path,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    _ = sandbox_worker_if_no_bwrap
    _assert_all_text_files_pass_intake(kreis_oh_archive)


def test_archive_kreis_ploen_html_htm_and_js_pass_intake(
    kreis_ploen_archive: Path,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    _ = sandbox_worker_if_no_bwrap
    _assert_all_text_files_pass_intake(kreis_ploen_archive)
