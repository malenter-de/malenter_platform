"""Shared text-file intake validation for CSV, HTML, JavaScript, iCalendar, RSS and JSON files.

All structural checks here run inside the ``bwrap`` sandbox worker via
:func:`malenter.intake.check_file_contents`; only :func:`check_text_magic`
and the per-kind leading-byte magic helpers run in the parent during
:func:`malenter.intake.preflight_file` on the first 16 bytes of the file.
"""

from __future__ import annotations

import re
from pathlib import Path

# Official saved result pages and data scripts are well below 5 MiB; capping
# them here keeps decoding and regex scanning bounded well below the 500 MiB
# general file limit (MAX_FILE_BYTES).
MAX_HTML_BYTES: int = 5 * 1024 * 1024  # 5 MiB
MAX_JS_BYTES: int = 5 * 1024 * 1024  # 5 MiB
MAX_ICAL_BYTES: int = 10 * 1024 * 1024  # 10 MiB
MAX_RSS_BYTES: int = 5 * 1024 * 1024  # 5 MiB
MAX_JSON_BYTES: int = 10 * 1024 * 1024  # 10 MiB

# Minified official data scripts can put tens of KiB on one line; 128 KiB gives
# comfortable headroom for them while ensuring no reader pattern meets an
# unbounded line.
MAX_TEXT_LINE_CHARS: int = 128 * 1024  # 128 KiB (characters per line)

# Window at the start of an HTML document that must contain a page or table tag.
HTML_TAG_SCAN_CHARS: int = 64 * 1024  # 64 KiB

OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
ZIP_MAGICS = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")

BINARY_MAGICS: tuple[tuple[bytes, str], ...] = (
    (b"%PDF-", "PDF"),
    (b"PK\x03\x04", "ZIP archive"),
    (b"PK\x05\x06", "ZIP archive"),
    (b"PK\x07\x08", "ZIP archive"),
    (OLE2_MAGIC, "OLE2 compound document"),
    (b"\x7fELF", "ELF binary"),
    (b"MZ", "PE/DOS executable"),
    (b"\xca\xfe\xba\xbe", "Mach-O/Java class binary"),
    (b"\xfe\xed\xfa\xce", "Mach-O binary"),
    (b"\xfe\xed\xfa\xcf", "Mach-O binary"),
    (b"\xce\xfa\xed\xfe", "Mach-O binary"),
    (b"\xcf\xfa\xed\xfe", "Mach-O binary"),
    (b"\x89PNG\r\n\x1a\n", "PNG image"),
    (b"\xff\xd8\xff", "JPEG image"),
    (b"GIF87a", "GIF image"),
    (b"GIF89a", "GIF image"),
    (b"\x1f\x8b", "gzip archive"),
    (b"BZh", "bzip2 archive"),
    (b"\xfd7zXZ\x00", "xz archive"),
    (b"Rar!", "RAR archive"),
    (b"7z\xbc\xaf'\x1c", "7z archive"),
)

_FORBIDDEN_CONTROL_BYTES_RE = re.compile(rb"[\x01-\x08\x0b\x0e-\x1f]")
_FORBIDDEN_CONTROL_STR_RE = re.compile(r"[\x01-\x08\x0b\x0e-\x1f]")
_LINE_BREAK_RE = re.compile(r"\r\n|\n|\r")

_HTML_ENTITY_DECL_RE = re.compile(r"<!\s*ENTITY\b", re.IGNORECASE)
_XML_PROLOG_RE = re.compile(r"<\?xml(?=[\s?])", re.IGNORECASE)
_DOCTYPE_RE = re.compile(r"<!doctype\s+([^\s>\[/]+)", re.IGNORECASE)
_HTML_ROOT_TAG_RE = re.compile(r"<(?:[a-z_][\w.-]*:)?html(?=[\s/>])", re.IGNORECASE)
_XHTML_NAMESPACE_RE = re.compile(
    r"""xmlns(?::[a-z_][\w.-]*)?\s*=\s*(?:"http://www\.w3\.org/1999/xhtml"|'http://www\.w3\.org/1999/xhtml')""",
    re.IGNORECASE,
)
_HTML_PAGE_OR_TABLE_TAG_RE = re.compile(
    r"<!doctype\s+html(?:\s[^>]*)?>|<(?:html|head|body|frameset|table)(?:[\s/][^>]*)?>",
    re.IGNORECASE,
)
_OPEN_TAG_RE = re.compile(r"<([a-z_][\w.:-]*)([^>]*)>", re.IGNORECASE)
_DEFAULT_XMLNS_RE = re.compile(r"""\bxmlns\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.IGNORECASE)
_ALLOWED_HTML_DEFAULT_XMLNS = frozenset(
    {
        "http://www.w3.org/1999/xhtml",
        "http://www.w3.org/tr/rec-html40",
    }
)

_JS_LEADING_TAG_RE = re.compile(
    r"^(?:<!doctype\b|<\?xml\b|<!--|<[a-z][a-z0-9:_-]*(?=[\s/>]))",
    re.IGNORECASE,
)

_ICAL_HEADER = "BEGIN:VCALENDAR"
_RSS_ROOT_TAG_RE = re.compile(r"<rss(?=[\s/>])", re.IGNORECASE)
_RSS_DTD_OR_ENTITY_STR_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_RSS_DTD_OR_ENTITY_RAW_PATTERNS: tuple[re.Pattern[bytes], ...] = (
    re.compile(rb"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE),
    re.compile(
        rb"<\x00!\x00(?:\s\x00)*(?:D\x00O\x00C\x00T\x00Y\x00P\x00E\x00|E\x00N\x00T\x00I\x00T\x00Y\x00)",
        re.IGNORECASE,
    ),
    re.compile(
        rb"\x00<\x00!(?:\x00\s)*(?:\x00D\x00O\x00C\x00T\x00Y\x00P\x00E|\x00E\x00N\x00T\x00I\x00T\x00Y)",
        re.IGNORECASE,
    ),
    re.compile(
        rb"<\x00\x00\x00!\x00\x00\x00(?:\s\x00\x00\x00)*"
        rb"(?:D\x00\x00\x00O\x00\x00\x00C\x00\x00\x00T\x00\x00\x00Y\x00\x00\x00P\x00\x00\x00E\x00\x00\x00"
        rb"|E\x00\x00\x00N\x00\x00\x00T\x00\x00\x00I\x00\x00\x00T\x00\x00\x00Y\x00\x00\x00)",
        re.IGNORECASE,
    ),
    re.compile(
        rb"\x00\x00\x00<\x00\x00\x00!(?:\x00\x00\x00\s)*"
        rb"(?:\x00\x00\x00D\x00\x00\x00O\x00\x00\x00C\x00\x00\x00T\x00\x00\x00Y\x00\x00\x00P\x00\x00\x00E"
        rb"|\x00\x00\x00E\x00\x00\x00N\x00\x00\x00T\x00\x00\x00I\x00\x00\x00T\x00\x00\x00Y)",
        re.IGNORECASE,
    ),
)


class TextCheckError(ValueError):
    """Internal refusal raised by text checks and wrapped into ``IntakeError``."""


def _refuse(display_name: str, reason: str) -> TextCheckError:
    return TextCheckError(f"{display_name}: {reason}")


def check_text_magic(head: bytes, display_name: str, *, kind_label: str) -> None:
    """Refuse an empty file or known binary leading bytes for a text file kind."""
    if not head:
        raise _refuse(display_name, f"content does not match {kind_label} (file is empty)")
    for magic, label in BINARY_MAGICS:
        if head.startswith(magic):
            raise _refuse(display_name, f"content does not match {kind_label} (looks like {label})")


def decode_and_check_text(raw: bytes, display_name: str, *, kind_label: str) -> str:
    """Validate text bytes (magic, NUL, control bytes, encoding) and return decoded text.

    Accepts UTF-8 with or without a BOM, UTF-16 (LE/BE) with a BOM, and
    Windows-1252. Shared by the CSV, HTML and JavaScript structural checks.
    """
    check_text_magic(raw[:16], display_name, kind_label=kind_label)

    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            text = raw.decode("utf-16")
        except UnicodeDecodeError as exc:
            raise _refuse(
                display_name, f"content does not match {kind_label} (invalid UTF-16 text: {exc})"
            ) from exc
        if "\x00" in text:
            raise _refuse(
                display_name, f"content does not match {kind_label} (contains NUL character)"
            )
        ctrl_match = _FORBIDDEN_CONTROL_STR_RE.search(text)
        if ctrl_match is not None:
            raise _refuse(
                display_name,
                f"content does not match {kind_label} "
                f"(contains binary control byte 0x{ord(ctrl_match.group(0)):02x})",
            )
        return text

    if b"\x00" in raw:
        raise _refuse(display_name, f"content does not match {kind_label} (contains NUL byte)")
    byte_match = _FORBIDDEN_CONTROL_BYTES_RE.search(raw)
    if byte_match is not None:
        raise _refuse(
            display_name,
            f"content does not match {kind_label} "
            f"(contains binary control byte 0x{byte_match.group(0)[0]:02x})",
        )
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            return raw.decode("cp1252")
        except UnicodeDecodeError as exc:
            raise _refuse(
                display_name,
                f"content does not match {kind_label} (unreadable text encoding: {exc})",
            ) from exc


def check_line_length(
    text: str,
    display_name: str,
    *,
    kind_label: str,
    max_line_chars: int = MAX_TEXT_LINE_CHARS,
) -> None:
    """Refuse any single line longer than ``max_line_chars`` characters."""
    pos = 0
    line_no = 1
    for match in _LINE_BREAK_RE.finditer(text):
        line_len = match.start() - pos
        if line_len > max_line_chars:
            raise _refuse(
                display_name,
                f"{kind_label} line {line_no} has {line_len} characters, "
                f"exceeding maximum allowed {max_line_chars} characters",
            )
        pos = match.end()
        line_no += 1
    tail_len = len(text) - pos
    if tail_len > max_line_chars:
        raise _refuse(
            display_name,
            f"{kind_label} line {line_no} has {tail_len} characters, "
            f"exceeding maximum allowed {max_line_chars} characters",
        )


def _skip_leading_trivia(text: str) -> str:
    """Skip leading whitespace, XML/HTML comments and processing instructions."""
    pos = 0
    length = len(text)
    while pos < length:
        while pos < length and text[pos].isspace():
            pos += 1
        if text.startswith("<!--", pos):
            end = text.find("-->", pos + 4)
            if end == -1:
                break
            pos = end + 3
            continue
        if text.startswith("<?", pos):
            end = text.find("?>", pos + 2)
            if end == -1:
                break
            pos = end + 2
            continue
        break
    return text[pos:]


def _skip_leading_doctype(text: str) -> str:
    """Skip one leading ``<!DOCTYPE ...>`` declaration if present, then trivia."""
    if not text[:9].lower().startswith("<!doctype"):
        return text
    bracket_depth = 0
    pos = 9
    length = len(text)
    while pos < length:
        ch = text[pos]
        if ch == "[":
            bracket_depth += 1
        elif ch == "]" and bracket_depth > 0:
            bracket_depth -= 1
        elif ch == ">" and bracket_depth == 0:
            return _skip_leading_trivia(text[pos + 1 :])
        pos += 1
    return text


def _check_root_default_xmlns(attrs: str, display_name: str) -> None:
    xmlns_match = _DEFAULT_XMLNS_RE.search(attrs)
    if xmlns_match is None:
        return
    ns = (xmlns_match.group(1) or xmlns_match.group(2) or "").strip().lower()
    if ns not in _ALLOWED_HTML_DEFAULT_XMLNS:
        raise _refuse(display_name, "content does not match HTML (XML document is not XHTML)")


def check_csv_bytes(raw: bytes, display_name: str) -> None:
    """Validate CSV bytes (shared text check plus HTML/XML guard)."""
    text = decode_and_check_text(raw, display_name, kind_label="CSV")
    lead = text.lstrip()[:64].lower()
    if lead.startswith(("<!doctype html", "<html", "<?xml")):
        raise _refuse(display_name, "content does not match CSV (looks like HTML/XML)")


def check_html_bytes(
    raw: bytes,
    display_name: str,
    *,
    max_bytes: int = MAX_HTML_BYTES,
    max_line_chars: int = MAX_TEXT_LINE_CHARS,
) -> None:
    """Validate HTML bytes inside the sandbox worker.

    Requires valid text (UTF-8 with/without BOM, UTF-16 with BOM, Windows-1252;
    no NUL or control bytes), bounded size and line length, no ``<!ENTITY``
    declaration, and an HTML page or table tag within the first 64 KiB.
    Plain text and non-XHTML XML documents are refused. Scripts, event
    attributes, frames and forms are allowed because official saved pages carry
    them and no reader executes scripts or loads external resources.
    """
    if len(raw) > max_bytes:
        limit_mib = max_bytes // (1024 * 1024)
        raise _refuse(
            display_name,
            f"file size ({len(raw)} bytes) exceeds maximum allowed {max_bytes} bytes "
            f"({limit_mib} MiB) for html",
        )

    text = decode_and_check_text(raw, display_name, kind_label="HTML")
    check_line_length(text, display_name, kind_label="HTML", max_line_chars=max_line_chars)

    if _HTML_ENTITY_DECL_RE.search(text) is not None:
        raise _refuse(display_name, "HTML contains an XML entity declaration (<!ENTITY)")

    head = text[:HTML_TAG_SCAN_CHARS]
    stripped = head.lstrip()
    if not stripped:
        raise _refuse(
            display_name,
            "content does not match HTML (no HTML page or table tag within first 64 KiB)",
        )

    if _XML_PROLOG_RE.match(stripped) is not None:
        after_prolog = _skip_leading_trivia(stripped)
        doctype_match = _DOCTYPE_RE.match(after_prolog)
        if doctype_match is not None and doctype_match.group(1).lower() != "html":
            raise _refuse(display_name, "content does not match HTML (XML document is not XHTML)")
        has_xhtml_marker = (
            doctype_match is not None and doctype_match.group(1).lower() == "html"
        ) or _XHTML_NAMESPACE_RE.search(head) is not None
        if not (has_xhtml_marker and _HTML_ROOT_TAG_RE.search(head) is not None):
            raise _refuse(display_name, "content does not match HTML (XML document is not XHTML)")
        after_doctype = _skip_leading_doctype(after_prolog)
        root_match = _OPEN_TAG_RE.match(after_doctype)
        if root_match is None or root_match.group(1).split(":")[-1].lower() != "html":
            raise _refuse(display_name, "content does not match HTML (XML document is not XHTML)")
        _check_root_default_xmlns(root_match.group(2), display_name)
        return

    after_trivia = _skip_leading_trivia(stripped)
    doctype_match = _DOCTYPE_RE.match(after_trivia)
    if doctype_match is not None and doctype_match.group(1).lower() != "html":
        raise _refuse(
            display_name,
            f"content does not match HTML (non-HTML document type {doctype_match.group(1)!r})",
        )
    after_doctype = _skip_leading_doctype(after_trivia)
    root_match = _OPEN_TAG_RE.match(after_doctype)
    if root_match is not None:
        _check_root_default_xmlns(root_match.group(2), display_name)

    if _HTML_PAGE_OR_TABLE_TAG_RE.search(head) is None:
        raise _refuse(
            display_name,
            "content does not match HTML (no HTML page or table tag within first 64 KiB)",
        )


def check_js_bytes(
    raw: bytes,
    display_name: str,
    *,
    max_bytes: int = MAX_JS_BYTES,
    max_line_chars: int = MAX_TEXT_LINE_CHARS,
) -> None:
    """Validate JavaScript data-file bytes inside the sandbox worker.

    Requires valid text (shared with CSV and HTML), bounded size and line
    length, non-empty content, and no leading HTML/XML tag. Does not attempt to
    parse or judge JavaScript code: the reader accepts literal data only and
    refuses everything else itself.
    """
    if len(raw) > max_bytes:
        limit_mib = max_bytes // (1024 * 1024)
        raise _refuse(
            display_name,
            f"file size ({len(raw)} bytes) exceeds maximum allowed {max_bytes} bytes "
            f"({limit_mib} MiB) for js",
        )

    text = decode_and_check_text(raw, display_name, kind_label="JS")
    check_line_length(text, display_name, kind_label="JS", max_line_chars=max_line_chars)

    stripped = text.lstrip()
    if not stripped:
        raise _refuse(display_name, "content does not match JS (file is empty)")
    if _JS_LEADING_TAG_RE.match(stripped) is not None:
        raise _refuse(display_name, "content does not match JS (looks like HTML/XML)")


def check_html(path: Path, _file_size: int, display_name: str) -> None:
    """Read and validate an HTML file from disk inside the sandbox worker."""
    check_html_bytes(path.read_bytes(), display_name)


def check_js(path: Path, _file_size: int, display_name: str) -> None:
    """Read and validate a JavaScript file from disk inside the sandbox worker."""
    check_js_bytes(path.read_bytes(), display_name)


def _decode_head_lead(head: bytes) -> str:
    """Decode leading bytes (handling UTF-8 and UTF-16 BOMs) and strip leading whitespace."""
    if head.startswith(b"\xef\xbb\xbf"):
        raw = head[3:]
        text = raw.decode("latin-1")
    elif head.startswith(b"\xff\xfe"):
        raw = head[2:]
        raw = raw[: len(raw) - (len(raw) % 2)]
        text = raw.decode("utf-16-le", errors="ignore")
    elif head.startswith(b"\xfe\xff"):
        raw = head[2:]
        raw = raw[: len(raw) - (len(raw) % 2)]
        text = raw.decode("utf-16-be", errors="ignore")
    else:
        text = head.decode("latin-1")
    return text.lstrip()


def _has_rss_dtd_or_entity_bytes(raw: bytes) -> bool:
    return any(pattern.search(raw) is not None for pattern in _RSS_DTD_OR_ENTITY_RAW_PATTERNS)


def check_ical_magic(head: bytes, display_name: str) -> None:
    """Parent-side leading-byte check for iCalendar files."""
    check_text_magic(head, display_name, kind_label="iCalendar")
    lead = _decode_head_lead(head).upper()
    if lead and not (_ICAL_HEADER.startswith(lead) or lead.startswith(_ICAL_HEADER)):
        raise _refuse(
            display_name,
            "content does not match iCalendar (expected BEGIN:VCALENDAR header)",
        )


def check_rss_magic(head: bytes, display_name: str) -> None:
    """Parent-side leading-byte check for RSS files."""
    check_text_magic(head, display_name, kind_label="RSS")
    if _has_rss_dtd_or_entity_bytes(head):
        raise _refuse(
            display_name,
            "RSS contains a forbidden XML declaration (<!DOCTYPE or <!ENTITY)",
        )
    lead = _decode_head_lead(head)
    if _RSS_DTD_OR_ENTITY_STR_RE.search(lead) is not None:
        raise _refuse(
            display_name,
            "RSS contains a forbidden XML declaration (<!DOCTYPE or <!ENTITY)",
        )
    if lead and not lead.startswith("<"):
        raise _refuse(
            display_name,
            "content does not match RSS (expected leading XML '<')",
        )


def check_json_magic(head: bytes, display_name: str) -> None:
    """Parent-side leading-byte check for JSON files."""
    check_text_magic(head, display_name, kind_label="JSON")
    lead = _decode_head_lead(head)
    if lead and lead[0] not in ("{", "["):
        raise _refuse(
            display_name,
            "content does not match JSON (expected leading '{' or '[')",
        )


def check_ical_bytes(
    raw: bytes,
    display_name: str,
    *,
    max_bytes: int = MAX_ICAL_BYTES,
    max_line_chars: int = MAX_TEXT_LINE_CHARS,
) -> None:
    """Validate iCalendar bytes inside the sandbox worker."""
    if len(raw) > max_bytes:
        limit_mib = max_bytes // (1024 * 1024)
        raise _refuse(
            display_name,
            f"file size ({len(raw)} bytes) exceeds maximum allowed {max_bytes} bytes "
            f"({limit_mib} MiB) for ical",
        )
    text = decode_and_check_text(raw, display_name, kind_label="iCalendar")
    check_line_length(text, display_name, kind_label="iCalendar", max_line_chars=max_line_chars)
    stripped = text.lstrip()
    if not stripped.upper().startswith(_ICAL_HEADER):
        raise _refuse(
            display_name,
            "content does not match iCalendar (missing BEGIN:VCALENDAR header)",
        )


def check_rss_bytes(
    raw: bytes,
    display_name: str,
    *,
    max_bytes: int = MAX_RSS_BYTES,
) -> None:
    """Validate RSS bytes inside the sandbox worker.

    Refuses any ``<!DOCTYPE`` or ``<!ENTITY`` declaration in any spelling or
    encoding (ASCII/UTF-8, Windows-1252, UTF-16 LE/BE, UTF-32 LE/BE) before
    requiring an ``<rss`` root element.
    """
    if len(raw) > max_bytes:
        limit_mib = max_bytes // (1024 * 1024)
        raise _refuse(
            display_name,
            f"file size ({len(raw)} bytes) exceeds maximum allowed {max_bytes} bytes "
            f"({limit_mib} MiB) for rss",
        )
    check_text_magic(raw[:16], display_name, kind_label="RSS")
    if _has_rss_dtd_or_entity_bytes(raw):
        raise _refuse(
            display_name,
            "RSS contains a forbidden XML declaration (<!DOCTYPE or <!ENTITY)",
        )
    text = decode_and_check_text(raw, display_name, kind_label="RSS")
    if _RSS_DTD_OR_ENTITY_STR_RE.search(text) is not None:
        raise _refuse(
            display_name,
            "RSS contains a forbidden XML declaration (<!DOCTYPE or <!ENTITY)",
        )
    stripped = text.lstrip()
    if not stripped.startswith("<"):
        raise _refuse(display_name, "content does not match RSS (missing XML markup)")
    after_trivia = _skip_leading_trivia(stripped)
    if _RSS_ROOT_TAG_RE.match(after_trivia) is None:
        raise _refuse(display_name, "content does not match RSS (root element is not <rss>)")


def check_json_bytes(
    raw: bytes,
    display_name: str,
    *,
    max_bytes: int = MAX_JSON_BYTES,
) -> None:
    """Validate JSON bytes inside the sandbox worker."""
    if len(raw) > max_bytes:
        limit_mib = max_bytes // (1024 * 1024)
        raise _refuse(
            display_name,
            f"file size ({len(raw)} bytes) exceeds maximum allowed {max_bytes} bytes "
            f"({limit_mib} MiB) for json",
        )
    text = decode_and_check_text(raw, display_name, kind_label="JSON")
    stripped = text.strip()
    if not stripped:
        raise _refuse(display_name, "content does not match JSON (file is empty)")
    if (stripped[0] == "{" and stripped[-1] == "}") or (stripped[0] == "[" and stripped[-1] == "]"):
        return
    raise _refuse(
        display_name,
        "content does not match JSON (expected a JSON object or array)",
    )


def check_ical(path: Path, _file_size: int, display_name: str) -> None:
    """Read and validate an iCalendar file from disk inside the sandbox worker."""
    check_ical_bytes(path.read_bytes(), display_name)


def check_rss(path: Path, _file_size: int, display_name: str) -> None:
    """Read and validate an RSS file from disk inside the sandbox worker."""
    check_rss_bytes(path.read_bytes(), display_name)


def check_json(path: Path, _file_size: int, display_name: str) -> None:
    """Read and validate a JSON file from disk inside the sandbox worker."""
    check_json_bytes(path.read_bytes(), display_name)
