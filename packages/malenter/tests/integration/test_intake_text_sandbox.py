"""Integration tests running small HTML and JS readers inside real ``bwrap``.

Skipped automatically with the diagnostic reason when the current environment
forbids creating user namespaces via ``bwrap``, matching ``test_sandbox_isolation.py``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from malenter.intake import IntakeError
from malenter.sandbox import bwrap_available, run_reader_in_sandbox

# Several sandbox starts per test; five seconds are too short on a busy machine.
pytestmark = [pytest.mark.integration, pytest.mark.timeout(60)]


def _require_bwrap() -> None:
    ok, reason = bwrap_available()
    if not ok:
        pytest.skip(f"bwrap user namespaces unavailable in this environment: {reason}")


def _write_text_readers(directory: Path) -> Path:
    mod_path = directory / "text_sandbox_reader.py"
    mod_path.write_text(
        "from __future__ import annotations\n"
        "from pathlib import Path\n"
        "\n"
        "def read_html(path: Path) -> dict[str, object]:\n"
        "    text = path.read_text(encoding='utf-8')\n"
        "    return {'name': path.name, 'has_table': '<table' in text.lower(), 'bytes': len(text)}\n"
        "\n"
        "def read_js(path: Path) -> dict[str, object]:\n"
        "    text = path.read_text(encoding='utf-8')\n"
        "    return {'name': path.name, 'first_line': text.splitlines()[0], 'bytes': len(text)}\n",
        encoding="utf-8",
    )
    return directory


def test_bwrap_runs_small_reader_for_html_and_htm(tmp_path: Path) -> None:
    _require_bwrap()
    reader_dir = tmp_path / "reader_pkg"
    reader_dir.mkdir()
    _write_text_readers(reader_dir)

    html_file = tmp_path / "result.html"
    html_file.write_text(
        "<!DOCTYPE html><html><body><table><tr><td>100</td></tr></table></body></html>",
        encoding="utf-8",
    )
    res_html = run_reader_in_sandbox(
        html_file,
        "text_sandbox_reader:read_html",
        dict[str, object],
        extra_ro_binds=(reader_dir,),
    )
    assert res_html["name"] == "result.html"
    assert res_html["has_table"] is True

    htm_file = tmp_path / "result.htm"
    htm_file.write_text("<table><tr><td>200</td></tr></table>", encoding="utf-8")
    res_htm = run_reader_in_sandbox(
        htm_file,
        "text_sandbox_reader:read_html",
        dict[str, object],
        extra_ro_binds=(reader_dir,),
    )
    assert res_htm["name"] == "result.htm"
    assert res_htm["has_table"] is True

    bad_html = tmp_path / "not_html.html"
    bad_html.write_text("plain text without tags\n", encoding="utf-8")
    with pytest.raises(IntakeError, match=r"not_html\.html.*no HTML page or table tag"):
        run_reader_in_sandbox(
            bad_html,
            "text_sandbox_reader:read_html",
            dict[str, object],
            extra_ro_binds=(reader_dir,),
        )


def test_bwrap_runs_small_reader_for_js(tmp_path: Path) -> None:
    _require_bwrap()
    reader_dir = tmp_path / "reader_pkg"
    reader_dir.mkdir()
    _write_text_readers(reader_dir)

    js_file = tmp_path / "data.js"
    js_file.write_text("var totals = [10, 20, 30];\n", encoding="utf-8")
    res_js = run_reader_in_sandbox(
        js_file,
        "text_sandbox_reader:read_js",
        dict[str, object],
        extra_ro_binds=(reader_dir,),
    )
    assert res_js["name"] == "data.js"
    assert res_js["first_line"] == "var totals = [10, 20, 30];"

    bad_js = tmp_path / "error.js"
    bad_js.write_text("<!DOCTYPE html><html><body>404</body></html>", encoding="utf-8")
    with pytest.raises(IntakeError, match=r"error\.js.*HTML/XML"):
        run_reader_in_sandbox(
            bad_js,
            "text_sandbox_reader:read_js",
            dict[str, object],
            extra_ro_binds=(reader_dir,),
        )
