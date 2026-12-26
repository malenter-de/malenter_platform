"""Unit tests for HTML and JavaScript intake checks in ``malenter.intake``."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from malenter import sandbox
from malenter.intake import (
    FILE_KINDS,
    HTML_TAG_SCAN_CHARS,
    MAX_FILE_BYTES,
    MAX_HTML_BYTES,
    MAX_JS_BYTES,
    MAX_TEXT_LINE_CHARS,
    IntakeError,
    IntakeException,
    check_file,
    preflight_file,
)
from malenter.sandbox import SandboxUnavailableError, run_reader_in_sandbox

# Several worker starts per test; five seconds are too short on a busy machine.
pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]


@pytest.fixture(autouse=True)
def _use_real_sandbox_worker(sandbox_worker_without_bwrap: None) -> None:
    """Run every unit test through the real sandbox worker subprocess (no bwrap required)."""
    _ = sandbox_worker_without_bwrap


def _write_small_text_reader(directory: Path) -> Path:
    mod_path = directory / "tiny_text_reader.py"
    mod_path.write_text(
        "from __future__ import annotations\n"
        "from pathlib import Path\n"
        "\n"
        "def read_html_summary(path: Path) -> dict[str, object]:\n"
        "    text = path.read_text(encoding='utf-8')\n"
        "    return {'name': path.name, 'has_table': '<table' in text.lower(), 'length': len(text)}\n"
        "\n"
        "def read_js_summary(path: Path) -> dict[str, object]:\n"
        "    text = path.read_text(encoding='utf-8')\n"
        "    return {'name': path.name, 'first_line': text.splitlines()[0], 'length': len(text)}\n",
        encoding="utf-8",
    )
    return directory


# ---------------------------------------------------------------------------
# Registration, suffixes, limits and parent/worker split
# ---------------------------------------------------------------------------


def test_html_and_js_registered_with_expected_suffixes_and_limits() -> None:
    html_entry = FILE_KINDS["html"]
    js_entry = FILE_KINDS["js"]

    assert html_entry.suffixes == (".html", ".htm")
    assert html_entry.allow_suffixless is False
    assert html_entry.max_file_bytes == MAX_HTML_BYTES
    assert MAX_HTML_BYTES <= MAX_FILE_BYTES

    assert js_entry.suffixes == (".js",)
    assert js_entry.allow_suffixless is False
    assert js_entry.max_file_bytes == MAX_JS_BYTES
    assert MAX_JS_BYTES <= MAX_FILE_BYTES
    assert MAX_TEXT_LINE_CHARS > 0


def test_suffixless_and_mismatched_suffixes_refused_for_html_and_js(tmp_path: Path) -> None:
    no_ext_html = tmp_path / "result_page"
    no_ext_html.write_text("<html><body>ok</body></html>", encoding="utf-8")
    with pytest.raises(IntakeError, match=r"result_page.*no ending"):
        check_file(no_ext_html, kind="html")

    no_ext_js = tmp_path / "result_data"
    no_ext_js.write_text("var rows = [1, 2, 3];\n", encoding="utf-8")
    with pytest.raises(IntakeError, match=r"result_data.*no ending"):
        check_file(no_ext_js, kind="js")

    html_file = tmp_path / "page.html"
    html_file.write_text("<html><body>ok</body></html>", encoding="utf-8")
    with pytest.raises(IntakeError, match=r"page\.html.*does not match expected kind 'js'"):
        check_file(html_file, kind="js")

    js_file = tmp_path / "data.js"
    js_file.write_text("var x = 1;\n", encoding="utf-8")
    with pytest.raises(IntakeError, match=r"data\.js.*does not match expected kind 'html'"):
        check_file(js_file, kind="html")

    # Both .html and .htm (case-insensitive) infer kind="html"; .js infers kind="js".
    for name in ("page.htm", "PAGE.HTM", "PAGE.HTML"):
        p = tmp_path / name
        p.write_text("<table><tr><td>1</td></tr></table>", encoding="utf-8")
        assert check_file(p).kind == "html"
    upper_js = tmp_path / "DATA.JS"
    upper_js.write_text("var n = 42;\n", encoding="utf-8")
    assert check_file(upper_js).kind == "js"


def test_parent_preflight_parses_nothing_and_structural_checks_run_in_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plain_as_html = tmp_path / "plain.html"
    plain_as_html.write_text("just plain text without tags\n", encoding="utf-8")
    html_as_js = tmp_path / "error_page.js"
    html_as_js.write_text("<!DOCTYPE html><html><body>404</body></html>", encoding="utf-8")

    # Parent preflight accepts both because leading bytes are non-binary and size is in range.
    assert preflight_file(plain_as_html).kind == "html"
    assert preflight_file(html_as_js).kind == "js"

    # Without bwrap, calling check_file tries to start bwrap rather than parsing in parent.
    monkeypatch.setattr(sandbox, "_find_bwrap", lambda: None)
    with pytest.raises(SandboxUnavailableError, match=r"plain\.html.*bubblewrap"):
        check_file(plain_as_html)
    with pytest.raises(SandboxUnavailableError, match=r"error_page\.js.*bubblewrap"):
        check_file(html_as_js)


# ---------------------------------------------------------------------------
# Shared text rules: encodings, NUL/control bytes, binary leading bytes
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("suffix", "sample"),
    [
        (".html", "<!DOCTYPE html><html><body>Mühlenstraße 42 €</body></html>\n"),
        (".htm", "<table><tr><td>Übersicht</td><td>10 €</td></tr></table>\n"),
        (".js", 'var ort = "Mühlenstraße"; var betrag = "10 €";\n'),
    ],
)
@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "utf-16-be", "cp1252"])
def test_accepts_utf8_utf16_bom_and_cp1252_for_html_and_js(
    tmp_path: Path, suffix: str, sample: str, encoding: str
) -> None:
    raw = sample.encode(encoding)
    if encoding == "utf-16-be":
        raw = b"\xfe\xff" + raw
    path = tmp_path / f"valid_{encoding.replace('-', '_')}{suffix}"
    path.write_bytes(raw)
    res = check_file(path)
    assert res.kind == ("js" if suffix == ".js" else "html")
    assert res.sha256 == hashlib.sha256(raw).hexdigest()


@pytest.mark.parametrize("suffix", [".html", ".htm", ".js"])
@pytest.mark.parametrize(
    ("label", "payload", "pattern"),
    [
        ("empty", b"", "empty"),
        ("pdf", b"%PDF-1.7\n1 0 obj <<>> endobj\n", "PDF"),
        ("zip", b"PK\x03\x04\x14\x00\x00\x00", "ZIP archive"),
        ("ole2", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 16, "OLE2"),
        ("gzip", b"\x1f\x8b\x08\x00\x00\x00\x00\x00", "gzip"),
        ("elf", b"\x7fELF\x02\x01\x01\x00", "ELF"),
        ("pe", b"MZ\x90\x00\x03\x00\x00\x00", "PE/DOS"),
    ],
)
def test_refuses_empty_and_binary_magic_under_html_and_js_endings(
    tmp_path: Path, suffix: str, label: str, payload: bytes, pattern: str
) -> None:
    path = tmp_path / f"disguised_{label}{suffix}"
    path.write_bytes(payload)
    # Parent preflight itself refuses these before any sandbox starts.
    with pytest.raises(
        IntakeError, match=rf"disguised_{label}{suffix.replace('.', r'\.')}.*{pattern}"
    ):
        preflight_file(path)
    with pytest.raises(
        IntakeError, match=rf"disguised_{label}{suffix.replace('.', r'\.')}.*{pattern}"
    ):
        check_file(path)


@pytest.mark.parametrize("suffix", [".html", ".htm", ".js"])
def test_refuses_nul_control_bytes_utf16_without_bom_and_invalid_encoding(
    tmp_path: Path, suffix: str
) -> None:
    base = "<html><body>x</body></html>" if suffix != ".js" else "var x = 1;"

    nul_utf8 = tmp_path / f"nul_utf8{suffix}"
    nul_utf8.write_bytes(base.encode("utf-8") + b"\x00")
    with pytest.raises(IntakeError, match="NUL byte"):
        check_file(nul_utf8)

    nul_utf16 = tmp_path / f"nul_utf16{suffix}"
    nul_utf16.write_bytes((base + "\x00").encode("utf-16"))
    with pytest.raises(IntakeError, match="NUL character"):
        check_file(nul_utf16)

    ctrl_utf8 = tmp_path / f"ctrl_utf8{suffix}"
    ctrl_utf8.write_bytes(base.encode("utf-8") + b"\x01")
    with pytest.raises(IntakeError, match="0x01"):
        check_file(ctrl_utf8)

    ctrl_utf16 = tmp_path / f"ctrl_utf16{suffix}"
    ctrl_utf16.write_bytes((base + "\x0b").encode("utf-16"))
    with pytest.raises(IntakeError, match="0x0b"):
        check_file(ctrl_utf16)

    # UTF-16 without a BOM contains raw NUL bytes and is refused.
    utf16_no_bom = tmp_path / f"utf16_no_bom{suffix}"
    utf16_no_bom.write_bytes(base.encode("utf-16-le"))
    with pytest.raises(IntakeError, match="NUL byte"):
        check_file(utf16_no_bom)

    # Undefined cp1252 byte 0x81 is invalid in both UTF-8 and Windows-1252.
    bad_enc = tmp_path / f"bad_enc{suffix}"
    bad_enc.write_bytes(base.encode("utf-8") + b"\x81")
    with pytest.raises(IntakeError, match="unreadable text encoding"):
        check_file(bad_enc)


# ---------------------------------------------------------------------------
# HTML structural rules
# ---------------------------------------------------------------------------


def test_html_accepts_page_table_xhtml_and_active_html_elements(tmp_path: Path) -> None:
    cases = {
        "page_with_scripts_forms_frames_events.html": (
            '<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.01 Transitional//EN">\r\n'
            '<HTML lang="de"><HEAD><SCRIPT src="data.js"></SCRIPT></HEAD>'
            '<BODY onload="init()"><FORM action="x"><INPUT onclick="go()"></FORM>'
            '<IFRAME src="sub.htm"></IFRAME><TABLE><TR><TD>42</TD></TR></TABLE></BODY></HTML>'
        ),
        "frameset_page.htm": (
            '<html><frameset cols="20%,*"><frame src="nav.htm"></frameset></html>'
        ),
        "table_fragment.html": "<div><table><tr><td>A</td><td>10</td></tr></table></div>",
        "office_html.htm": (
            '<html xmlns:o="urn:schemas-microsoft-com:office:office"\r\n'
            'xmlns="http://www.w3.org/TR/REC-html40"><body><table><tr><td>1</td></tr></table></body></html>'
        ),
        "xhtml_with_doctype.html": (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Strict//EN" '
            '"http://www.w3.org/TR/xhtml1/DTD/xhtml1-strict.dtd">\n'
            '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>T</title></head>'
            "<body><p>ok</p></body></html>"
        ),
        "xhtml_with_ns_only.html": (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<html xmlns="http://www.w3.org/1999/xhtml"><body><table><tr><td>1</td></tr></table></body></html>'
        ),
    }
    for name, content in cases.items():
        path = tmp_path / name
        path.write_text(content, encoding="utf-8")
        assert check_file(path).kind == "html", name


@pytest.mark.parametrize(
    ("name", "content", "pattern"),
    [
        ("plain.html", "Ergebnis 2099\nZeile 1: 123 Stimmen\n", "no HTML page or table tag"),
        ("csv_as_html.htm", "col1;col2\n1;2\n", "no HTML page or table tag"),
        ("js_as_html.html", "var rows = [1, 2, 3];\n", "no HTML page or table tag"),
        ("whitespace_only.html", "   \r\n\t  ", "no HTML page or table tag"),
        (
            "xml_plain.html",
            '<?xml version="1.0" encoding="UTF-8"?><root><item>1</item></root>',
            "not XHTML",
        ),
        (
            "xml_with_table_tag.html",
            '<?xml version="1.0" encoding="UTF-8"?><report><table><row>1</row></table></report>',
            "not XHTML",
        ),
        (
            "xml_svg.html",
            '<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg"><title>x</title></svg>',
            "not XHTML",
        ),
        (
            "xml_non_xhtml_ns.html",
            '<?xml version="1.0"?><html xmlns="http://example.com/custom"><body/></html>',
            "not XHTML",
        ),
        (
            "svg_no_prolog.html",
            '<svg xmlns="http://www.w3.org/2000/svg"><title>Chart</title></svg>',
            "not XHTML",
        ),
        (
            "custom_ns_no_prolog.html",
            '<doc xmlns="http://example.com/ns"><table><tr><td>1</td></tr></table></doc>',
            "not XHTML",
        ),
        (
            "non_html_doctype.html",
            '<!DOCTYPE note SYSTEM "note.dtd"><note><body>Hi</body></note>',
            "non-HTML document type",
        ),
        (
            "entity_inline.html",
            '<!DOCTYPE html [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><html><body>&xxe;</body></html>',
            "<!ENTITY",
        ),
        (
            "entity_lowercase.htm",
            '<!doctype html [<! entity secret "boom">]><html><body>x</body></html>',
            "<!ENTITY",
        ),
    ],
)
def test_html_refuses_plain_text_non_xhtml_xml_and_entity(
    tmp_path: Path, name: str, content: str, pattern: str
) -> None:
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    with pytest.raises(IntakeError, match=pattern):
        check_file(path)


def test_html_refuses_entity_after_64k_and_in_utf16(tmp_path: Path) -> None:
    padding = ("<!-- " + "x" * 90 + " -->\n") * 800  # ~80 KiB
    late_entity = tmp_path / "late_entity.html"
    late_entity.write_text(
        f"<!DOCTYPE html><html><body>{padding}<!ENTITY late 'x'></body></html>",
        encoding="utf-8",
    )
    with pytest.raises(IntakeError, match="<!ENTITY"):
        check_file(late_entity)

    utf16_entity = tmp_path / "utf16_entity.html"
    utf16_entity.write_bytes(
        '<!DOCTYPE html [<!ENTITY x "1">]><html><body/></html>'.encode("utf-16")
    )
    with pytest.raises(IntakeError, match="<!ENTITY"):
        check_file(utf16_entity)


# ---------------------------------------------------------------------------
# JS structural rules
# ---------------------------------------------------------------------------


def test_js_accepts_literal_data_and_arbitrary_js_without_judging_program(tmp_path: Path) -> None:
    data_js = tmp_path / "results.js"
    data_js.write_text(
        "/* header comment */\n"
        "vorl = false;\n"
        'var label = "<font size=0.5>Ergebnis</font>";\n'
        'function render() { return "<table></table>"; }\n',
        encoding="utf-8",
    )
    assert check_file(data_js).kind == "js"


@pytest.mark.parametrize(
    ("name", "raw", "pattern"),
    [
        ("whitespace.js", b"   \r\n\t  ", "empty"),
        ("utf8_bom_only.js", b"\xef\xbb\xbf", "empty"),
        ("utf16_bom_only.js", b"\xff\xfe", "empty"),
        ("doctype_page.js", b"<!DOCTYPE html><html><body>404</body></html>", "HTML/XML"),
        ("html_page.js", b"  \n<HTML><BODY>Not Found</BODY></HTML>", "HTML/XML"),
        ("table_page.js", b"<table><tr><td>1</td></tr></table>", "HTML/XML"),
        ("xml_page.js", b'<?xml version="1.0"?><error>missing</error>', "HTML/XML"),
        ("comment_page.js", b"<!-- saved page --><html><body>x</body></html>", "HTML/XML"),
    ],
)
def test_js_refuses_empty_and_leading_tag(
    tmp_path: Path, name: str, raw: bytes, pattern: str
) -> None:
    path = tmp_path / name
    path.write_bytes(raw)
    with pytest.raises(IntakeError, match=pattern):
        check_file(path)


# ---------------------------------------------------------------------------
# Exact boundary tests: limit met exactly passes, limit + 1 refused
# ---------------------------------------------------------------------------


def _pad_to_exact_bytes(prefix: bytes, suffix: bytes, total: int, *, line_len: int = 100) -> bytes:
    body_len = total - len(prefix) - len(suffix)
    assert body_len >= 0
    chunk = b"a" * (line_len - 1) + b"\n"
    full_chunks, rem = divmod(body_len, len(chunk))
    return prefix + (chunk * full_chunks) + (b"a" * rem) + suffix


def test_exact_size_limits_for_html_and_js(tmp_path: Path) -> None:
    html_exact = tmp_path / "exact.html"
    html_exact.write_bytes(
        _pad_to_exact_bytes(b"<!DOCTYPE html><html><body>\n", b"\n</body></html>", MAX_HTML_BYTES)
    )
    assert html_exact.stat().st_size == MAX_HTML_BYTES
    assert check_file(html_exact).kind == "html"

    html_over = tmp_path / "over.html"
    html_over.write_bytes(
        _pad_to_exact_bytes(
            b"<!DOCTYPE html><html><body>\n", b"\n</body></html>", MAX_HTML_BYTES + 1
        )
    )
    assert html_over.stat().st_size == MAX_HTML_BYTES + 1
    with pytest.raises(IntakeError, match=r"over\.html.*exceeds maximum allowed.*for html"):
        check_file(html_over)

    js_exact = tmp_path / "exact.js"
    js_exact.write_bytes(_pad_to_exact_bytes(b"var s = `\n", b"\n`;", MAX_JS_BYTES))
    assert js_exact.stat().st_size == MAX_JS_BYTES
    assert check_file(js_exact).kind == "js"

    js_over = tmp_path / "over.js"
    js_over.write_bytes(_pad_to_exact_bytes(b"var s = `\n", b"\n`;", MAX_JS_BYTES + 1))
    assert js_over.stat().st_size == MAX_JS_BYTES + 1
    with pytest.raises(IntakeError, match=r"over\.js.*exceeds maximum allowed.*for js"):
        check_file(js_over)

    # A reviewed SHA-256 exception allows an oversized HTML file.
    digest = hashlib.sha256(html_over.read_bytes()).hexdigest()
    exc = IntakeException(sha256=digest, reason="Reviewed large official election table")
    res = check_file(html_over, exceptions=(exc,))
    assert res.excepted_reason == "Reviewed large official election table"


def test_exact_line_length_limit_for_html_and_js(tmp_path: Path) -> None:
    html_exact = tmp_path / "line_exact.html"
    html_exact.write_text(
        "<!DOCTYPE html><html><body>\n" + ("a" * MAX_TEXT_LINE_CHARS) + "\n</body></html>",
        encoding="utf-8",
    )
    assert check_file(html_exact).kind == "html"

    html_over = tmp_path / "line_over.html"
    html_over.write_text(
        "<!DOCTYPE html><html><body>\n" + ("a" * (MAX_TEXT_LINE_CHARS + 1)) + "\n</body></html>",
        encoding="utf-8",
    )
    with pytest.raises(IntakeError, match=r"line_over\.html.*line 2.*exceeding maximum allowed"):
        check_file(html_over)

    # Single-line minified JS at exact limit passes; +1 char fails.
    js_prefix = "var x='"
    js_suffix = "';"
    fill = MAX_TEXT_LINE_CHARS - len(js_prefix) - len(js_suffix)

    js_exact = tmp_path / "line_exact.js"
    js_exact.write_text(js_prefix + ("b" * fill) + js_suffix, encoding="utf-8")
    assert check_file(js_exact).kind == "js"

    js_over = tmp_path / "line_over.js"
    js_over.write_text(js_prefix + ("b" * (fill + 1)) + js_suffix, encoding="utf-8")
    with pytest.raises(IntakeError, match=r"line_over\.js.*line 1.*exceeding maximum allowed"):
        check_file(js_over)


def test_exact_64k_tag_window_for_html(tmp_path: Path) -> None:
    tag = "<table>"
    # Build padded lines (each 64 chars) so we never trip the line-length limit.
    pad_exact = _pad_to_exact_bytes(b"", b"", HTML_TAG_SCAN_CHARS - len(tag), line_len=64).decode(
        "ascii"
    )
    assert len(pad_exact) + len(tag) == HTML_TAG_SCAN_CHARS

    inside = tmp_path / "tag_at_64k.html"
    inside.write_text(pad_exact + tag + "<tr><td>1</td></tr></table>", encoding="utf-8")
    assert check_file(inside).kind == "html"

    outside = tmp_path / "tag_past_64k.html"
    outside.write_text(" " + pad_exact + tag + "<tr><td>1</td></tr></table>", encoding="utf-8")
    with pytest.raises(IntakeError, match="no HTML page or table tag within first 64 KiB"):
        check_file(outside)


# ---------------------------------------------------------------------------
# Sandboxed reader invocation (worker subprocess) for html and js
# ---------------------------------------------------------------------------


def test_run_reader_in_sandbox_for_html_htm_and_js(tmp_path: Path) -> None:
    reader_dir = tmp_path / "reader_pkg"
    reader_dir.mkdir()
    _write_small_text_reader(reader_dir)

    html_file = tmp_path / "sample.html"
    html_file.write_text(
        "<!DOCTYPE html><html><body><table><tr><td>12</td></tr></table></body></html>",
        encoding="utf-8",
    )
    html_out = run_reader_in_sandbox(
        html_file,
        "tiny_text_reader:read_html_summary",
        dict[str, object],
        extra_ro_binds=(reader_dir,),
    )
    assert html_out["name"] == "sample.html"
    assert html_out["has_table"] is True

    htm_file = tmp_path / "sample.htm"
    htm_file.write_text("<table><tr><td>34</td></tr></table>", encoding="utf-8")
    htm_out = run_reader_in_sandbox(
        htm_file,
        "tiny_text_reader:read_html_summary",
        dict[str, object],
        extra_ro_binds=(reader_dir,),
    )
    assert htm_out["name"] == "sample.htm"
    assert htm_out["has_table"] is True

    js_file = tmp_path / "sample.js"
    js_file.write_text("var votes = [10, 20, 30];\n", encoding="utf-8")
    js_out = run_reader_in_sandbox(
        js_file,
        "tiny_text_reader:read_js_summary",
        dict[str, object],
        extra_ro_binds=(reader_dir,),
    )
    assert js_out["name"] == "sample.js"
    assert js_out["first_line"] == "var votes = [10, 20, 30];"

    # A refused file raises IntakeError before the reader runs.
    bad_html = tmp_path / "bad.html"
    bad_html.write_text("plain text, not html\n", encoding="utf-8")
    with pytest.raises(IntakeError, match=r"bad\.html.*no HTML page or table tag"):
        run_reader_in_sandbox(
            bad_html,
            "tiny_text_reader:read_html_summary",
            dict[str, object],
            extra_ro_binds=(reader_dir,),
        )

    bad_js = tmp_path / "bad.js"
    bad_js.write_text("<!DOCTYPE html><html><body>error</body></html>", encoding="utf-8")
    with pytest.raises(IntakeError, match=r"bad\.js.*HTML/XML"):
        run_reader_in_sandbox(
            bad_js,
            "tiny_text_reader:read_js_summary",
            dict[str, object],
            extra_ro_binds=(reader_dir,),
        )
