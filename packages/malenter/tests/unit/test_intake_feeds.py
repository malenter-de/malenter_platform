"""Unit tests for iCalendar, RSS and JSON intake checks in ``malenter.intake``."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from malenter import sandbox
from malenter.intake import (
    FILE_KINDS,
    MAX_FILE_BYTES,
    MAX_ICAL_BYTES,
    MAX_JSON_BYTES,
    MAX_RSS_BYTES,
    MAX_TEXT_LINE_CHARS,
    IntakeError,
    IntakeException,
    check_file,
    preflight_file,
)
from malenter.sandbox import SandboxUnavailableError, run_reader_in_sandbox

pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]


@pytest.fixture(autouse=True)
def _use_real_sandbox_worker(sandbox_worker_without_bwrap: None) -> None:
    """Run every intake test through the real sandbox worker subprocess (no bwrap required)."""
    _ = sandbox_worker_without_bwrap


def _write_feed_summary_reader(directory: Path) -> Path:
    mod_path = directory / "tiny_feed_reader.py"
    mod_path.write_text(
        "from __future__ import annotations\n"
        "from pathlib import Path\n"
        "\n"
        "def read_summary(path: Path) -> dict[str, object]:\n"
        "    return {'name': path.name, 'bytes': len(path.read_bytes())}\n",
        encoding="utf-8",
    )
    return directory


def test_ical_rss_json_registered_with_expected_suffixes_and_limits() -> None:
    assert FILE_KINDS["ical"].suffixes == (".ics", ".ical")
    assert FILE_KINDS["ical"].allow_suffixless is False
    assert FILE_KINDS["ical"].max_file_bytes == MAX_ICAL_BYTES <= MAX_FILE_BYTES

    assert FILE_KINDS["rss"].suffixes == (".rss", ".xml")
    assert FILE_KINDS["rss"].allow_suffixless is False
    assert FILE_KINDS["rss"].max_file_bytes == MAX_RSS_BYTES <= MAX_FILE_BYTES

    assert FILE_KINDS["json"].suffixes == (".json",)
    assert FILE_KINDS["json"].allow_suffixless is False
    assert FILE_KINDS["json"].max_file_bytes == MAX_JSON_BYTES <= MAX_FILE_BYTES


def test_suffix_resolution_and_mismatch_refusals(tmp_path: Path) -> None:
    for fname, body, expected_kind in (
        ("cal.ics", "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nEND:VCALENDAR\r\n", "ical"),
        ("cal.ICAL", "BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n", "ical"),
        ("feed.rss", '<?xml version="1.0"?><rss version="2.0"><channel/></rss>', "rss"),
        ("feed.XML", '<rss version="2.0"><channel/></rss>', "rss"),
        ("events.json", '{"events": []}', "json"),
        ("list.JSON", "[]", "json"),
    ):
        p = tmp_path / fname
        p.write_text(body, encoding="utf-8")
        assert check_file(p).kind == expected_kind

    no_ext = tmp_path / "calendar_raw"
    no_ext.write_text("BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n", encoding="utf-8")
    with pytest.raises(IntakeError, match="no ending"):
        check_file(no_ext, kind="ical")

    wrong = tmp_path / "feed.json"
    wrong.write_text('{"events": []}', encoding="utf-8")
    with pytest.raises(IntakeError, match="does not match expected kind 'rss'"):
        check_file(wrong, kind="rss")


@pytest.mark.parametrize(
    ("suffix", "sample", "expected_kind"),
    [
        (".ics", "BEGIN:VCALENDAR\r\nSUMMARY:Mühlenstraße 10 €\r\nEND:VCALENDAR\r\n", "ical"),
        (
            ".rss",
            '<rss version="2.0"><channel><title>Mühlenstraße €</title></channel></rss>',
            "rss",
        ),
        (".json", '{"title": "Mühlenstraße 10 €"}', "json"),
    ],
)
@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "utf-16-be", "cp1252"])
def test_accepts_shared_text_encodings_for_ical_rss_and_json(
    tmp_path: Path, suffix: str, sample: str, expected_kind: str, encoding: str
) -> None:
    raw = sample.encode(encoding)
    if encoding == "utf-16-be":
        raw = b"\xfe\xff" + raw
    path = tmp_path / f"ok_{encoding.replace('-', '_')}{suffix}"
    path.write_bytes(raw)
    res = check_file(path)
    assert res.kind == expected_kind
    assert res.sha256 == hashlib.sha256(raw).hexdigest()


@pytest.mark.parametrize("suffix", [".ics", ".rss", ".json"])
@pytest.mark.parametrize(
    ("label", "payload", "pattern"),
    [
        ("empty", b"", "empty"),
        ("pdf", b"%PDF-1.7\n", "PDF"),
        ("zip", b"PK\x03\x04\x14\x00", "ZIP archive"),
        ("gzip", b"\x1f\x8b\x08\x00\x00\x00", "gzip"),
        ("elf", b"\x7fELF\x02\x01", "ELF"),
    ],
)
def test_preflight_refuses_empty_and_binary_magic(
    tmp_path: Path, suffix: str, label: str, payload: bytes, pattern: str
) -> None:
    path = tmp_path / f"bad_{label}{suffix}"
    path.write_bytes(payload)
    with pytest.raises(IntakeError, match=pattern):
        preflight_file(path)


def test_preflight_refuses_mismatched_leading_bytes(tmp_path: Path) -> None:
    html_as_ics = tmp_path / "wrong.ics"
    html_as_ics.write_text("<!DOCTYPE html><html><body>oops</body></html>", encoding="utf-8")
    with pytest.raises(IntakeError, match="BEGIN:VCALENDAR"):
        preflight_file(html_as_ics)

    text_as_rss = tmp_path / "wrong.rss"
    text_as_rss.write_text("BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n", encoding="utf-8")
    with pytest.raises(IntakeError, match="leading XML"):
        preflight_file(text_as_rss)

    html_as_json = tmp_path / "wrong.json"
    html_as_json.write_text("<html><body>error</body></html>", encoding="utf-8")
    with pytest.raises(IntakeError, match="leading '\\{' or '\\['"):
        preflight_file(html_as_json)


def test_worker_structural_checks_run_inside_sandbox_not_parent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Leading whitespace > 16 bytes passes preflight, then worker enforces structure.
    padded_bad_ics = tmp_path / "padded.ics"
    padded_bad_ics.write_text(" " * 32 + "NOT A CALENDAR\n", encoding="utf-8")
    assert preflight_file(padded_bad_ics).kind == "ical"

    monkeypatch.setattr(sandbox, "_find_bwrap", lambda: None)
    with pytest.raises(SandboxUnavailableError, match="bubblewrap"):
        check_file(padded_bad_ics)


@pytest.mark.parametrize(
    ("name", "raw"),
    [
        ("doctype_upper.rss", b'<?xml version="1.0"?><!DOCTYPE rss><rss version="2.0"/>'),
        ("doctype_lower.rss", b'<!doctype rss SYSTEM "x.dtd"><rss version="2.0"/>'),
        ("doctype_mixed_space.rss", b'<?xml version="1.0"?>\n<!  DoCtYpE rss><rss/>'),
        ("entity_upper.rss", b'<rss><!ENTITY xxe SYSTEM "file:///etc/passwd"></rss>'),
        ("entity_lower_space.rss", b'<rss><!\n\t entity boom "1"></rss>'),
        (
            "doctype_utf8_sig.rss",
            b'\xef\xbb\xbf<?xml version="1.0"?><!DOCTYPE rss><rss version="2.0"/>',
        ),
        (
            "doctype_cp1252.rss",
            '<?xml version="1.0" encoding="windows-1252"?><!DOCTYPE rss><rss><channel><title>€</title></channel></rss>'.encode(
                "cp1252"
            ),
        ),
        (
            "doctype_utf16_bom.rss",
            '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE rss><rss version="2.0"/>'.encode(
                "utf-16"
            ),
        ),
        (
            "entity_utf16_be_bom.rss",
            b"\xfe\xff" + '<rss><!ENTITY x "1"></rss>'.encode("utf-16-be"),
        ),
        (
            "doctype_utf16_le_no_bom.rss",
            '<!DOCTYPE rss><rss version="2.0"/>'.encode("utf-16-le"),
        ),
        (
            "entity_utf16_be_no_bom.rss",
            '<rss><!ENTITY x "1"></rss>'.encode("utf-16-be"),
        ),
        (
            "doctype_utf32_le.rss",
            '<!DOCTYPE rss><rss version="2.0"/>'.encode("utf-32-le"),
        ),
        (
            "entity_utf32_be.rss",
            '<rss><!ENTITY x "1"></rss>'.encode("utf-32-be"),
        ),
        (
            "late_entity.rss",
            b'<rss version="2.0"><channel>'
            + (b"<item><title>x</title></item>\n" * 3000)
            + b'<!ENTITY late "1"></channel></rss>',
        ),
    ],
)
def test_rss_refuses_doctype_and_entity_in_every_spelling_and_encoding(
    tmp_path: Path, name: str, raw: bytes
) -> None:
    path = tmp_path / name
    path.write_bytes(raw)
    with pytest.raises(IntakeError) as exc_info:
        check_file(path)
    if "no_bom" not in name and "utf32" not in name:
        assert "<!DOCTYPE or <!ENTITY" in str(exc_info.value)


def test_rss_refuses_non_rss_xml_and_json_refuses_unclosed_or_nul(tmp_path: Path) -> None:
    atom = tmp_path / "atom.xml"
    atom.write_text(
        '<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"/>', encoding="utf-8"
    )
    with pytest.raises(IntakeError, match="root element is not <rss>"):
        check_file(atom)

    truncated_json = tmp_path / "broken.json"
    truncated_json.write_text('{"events": [1, 2', encoding="utf-8")
    with pytest.raises(IntakeError, match="JSON object or array"):
        check_file(truncated_json)

    nul_json = tmp_path / "nul.json"
    nul_json.write_bytes(b'{"a": "\x00"}')
    with pytest.raises(IntakeError, match="NUL byte"):
        check_file(nul_json)


def test_exact_size_and_line_limits(tmp_path: Path) -> None:
    # iCal line length limit (exact passes, +1 fails).
    ical_ok = tmp_path / "line_ok.ics"
    ical_ok.write_text(
        "BEGIN:VCALENDAR\r\n" + ("X" * MAX_TEXT_LINE_CHARS) + "\r\nEND:VCALENDAR\r\n",
        encoding="utf-8",
    )
    assert check_file(ical_ok).kind == "ical"

    ical_long = tmp_path / "line_over.ics"
    ical_long.write_text(
        "BEGIN:VCALENDAR\r\n" + ("X" * (MAX_TEXT_LINE_CHARS + 1)) + "\r\nEND:VCALENDAR\r\n",
        encoding="utf-8",
    )
    with pytest.raises(IntakeError, match="exceeding maximum allowed"):
        check_file(ical_long)

    # Single-line minified JSON larger than MAX_TEXT_LINE_CHARS is allowed up to MAX_JSON_BYTES.
    minified_json = tmp_path / "minified.json"
    minified_json.write_text(
        '{"x":"' + ("a" * (MAX_TEXT_LINE_CHARS + 1000)) + '"}', encoding="utf-8"
    )
    assert check_file(minified_json).kind == "json"

    # Exact size limits for rss (+1 fails; reviewed SHA-256 exception overrides).
    prefix = b'<rss version="2.0"><channel><!-- '
    suffix = b" --></channel></rss>"
    rss_exact = tmp_path / "exact.rss"
    rss_exact.write_bytes(prefix + b"a" * (MAX_RSS_BYTES - len(prefix) - len(suffix)) + suffix)
    assert rss_exact.stat().st_size == MAX_RSS_BYTES
    assert check_file(rss_exact).kind == "rss"

    rss_over = tmp_path / "over.rss"
    rss_over.write_bytes(prefix + b"a" * (MAX_RSS_BYTES - len(prefix) - len(suffix) + 1) + suffix)
    with pytest.raises(IntakeError, match=r"over\.rss.*exceeds maximum allowed.*for rss"):
        check_file(rss_over)

    digest = hashlib.sha256(rss_over.read_bytes()).hexdigest()
    exc = IntakeException(sha256=digest, reason="Reviewed large feed")
    assert check_file(rss_over, exceptions=(exc,)).excepted_reason == "Reviewed large feed"


def test_run_reader_in_sandbox_for_ical_rss_and_json(tmp_path: Path) -> None:
    reader_dir = tmp_path / "reader_pkg"
    reader_dir.mkdir()
    _write_feed_summary_reader(reader_dir)

    for fname, content in (
        ("a.ics", "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nEND:VCALENDAR\r\n"),
        ("b.rss", '<rss version="2.0"><channel/></rss>'),
        ("c.json", '{"events": []}'),
    ):
        p = tmp_path / fname
        p.write_text(content, encoding="utf-8")
        out = run_reader_in_sandbox(
            p,
            "tiny_feed_reader:read_summary",
            dict[str, object],
            extra_ro_binds=(reader_dir,),
        )
        assert out == {"name": fname, "bytes": len(content.encode("utf-8"))}

    bad_rss = tmp_path / "xxe.rss"
    bad_rss.write_text('<!DOCTYPE rss [<!ENTITY a "b">]><rss/>', encoding="utf-8")
    with pytest.raises(IntakeError, match=r"<!DOCTYPE or <!ENTITY"):
        run_reader_in_sandbox(
            bad_rss,
            "tiny_feed_reader:read_summary",
            dict[str, object],
            extra_ro_binds=(reader_dir,),
        )
