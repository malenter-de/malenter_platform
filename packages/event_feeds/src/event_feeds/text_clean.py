"""Plain-text conversion, contact replacement and word-boundary truncation for event texts."""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser

from event_feeds.contacts import find_contact_spans
from event_feeds.models import Note
from event_feeds.normalize import sanitize_surrogates

MAX_EVENT_TEXT_LENGTH = 5000
_PRE_SCAN_LIMIT = 50_000
CONTACT_PLACEHOLDER = "[Kontakt: siehe Quelle]"

_SKIP_CONTENT_TAGS: frozenset[str] = frozenset({"script", "style"})
_PARAGRAPH_TAGS: frozenset[str] = frozenset({"p"})
_LINE_BREAK_TAGS: frozenset[str] = frozenset(
    {
        "li",
        "div",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "blockquote",
        "pre",
        "tr",
        "ul",
        "ol",
        "dl",
        "dt",
        "dd",
        "section",
        "article",
        "header",
        "footer",
        "hr",
        "table",
        "thead",
        "tbody",
    }
)
_CELL_TAGS: frozenset[str] = frozenset({"td", "th"})

_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_HSPACE_RE = re.compile(r"[ \t\u00a0\u1680\u2000-\u200a\u202f\u205f\u3000\ufeff]+")
_UNCLOSED_TAG_RE = re.compile(r"<[!/\?A-Za-z][^>]*$")
_BROKEN_SCRIPT_RE = re.compile(r"(?is)<(?:script|style)\b[^>]*>.*$")
_NEIGHBOURING_CONTACTS_RE = re.compile(
    r"\[Kontakt: siehe Quelle\]"
    r"(?:[\s,;/|:\u2013\u2014-]*(?:\b(?:oder|und|bzw\.?|sowie|or|and)\b[\s,;/|:\u2013\u2014-]*)?"
    r"\[Kontakt: siehe Quelle\])+",
    re.IGNORECASE,
)


class _PlainTextHTMLParser(HTMLParser):
    """Strip HTML tags and script/style content without decoding entities a second time."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self._parts: list[str] = []
        self._skip_tag: str | None = None
        self._pending_breaks = 0
        self.saw_markup = False

    def _emit_text(self, chunk: str) -> None:
        if not chunk or self._skip_tag is not None:
            return
        if not chunk.strip():
            if self._parts and self._pending_breaks == 0:
                self._parts.append(chunk)
            return
        if self._pending_breaks > 0:
            if self._parts:
                self._parts.append("\n" * self._pending_breaks)
            self._pending_breaks = 0
        self._parts.append(chunk)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.saw_markup = True
        low = tag.lower()
        if self._skip_tag is not None:
            return
        if low in _SKIP_CONTENT_TAGS:
            self._skip_tag = low
            return
        if low == "br":
            if self._parts:
                self._parts.append("\n")
                self._pending_breaks = 0
            return
        if low in _PARAGRAPH_TAGS:
            self._pending_breaks = max(self._pending_breaks, 2)
        elif low in _LINE_BREAK_TAGS:
            self._pending_breaks = max(self._pending_breaks, 1)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.saw_markup = True
        low = tag.lower()
        if self._skip_tag is not None:
            return
        if low == "br":
            if self._parts:
                self._parts.append("\n")
                self._pending_breaks = 0
        elif low in _PARAGRAPH_TAGS:
            self._pending_breaks = max(self._pending_breaks, 2)
        elif low in _LINE_BREAK_TAGS:
            self._pending_breaks = max(self._pending_breaks, 1)

    def handle_endtag(self, tag: str) -> None:
        self.saw_markup = True
        low = tag.lower()
        if self._skip_tag is not None:
            if low == self._skip_tag:
                self._skip_tag = None
            return
        if low in _PARAGRAPH_TAGS:
            self._pending_breaks = max(self._pending_breaks, 2)
        elif low in _LINE_BREAK_TAGS:
            self._pending_breaks = max(self._pending_breaks, 1)
        elif low in _CELL_TAGS:
            self._emit_text(" ")

    def handle_data(self, data: str) -> None:
        self._emit_text(data)

    def handle_entityref(self, name: str) -> None:
        # Entities were already decoded once before parsing; preserve remaining refs literally.
        self._emit_text(f"&{name};")

    def handle_charref(self, name: str) -> None:
        self._emit_text(f"&#{name};")

    def handle_comment(self, data: str) -> None:
        self.saw_markup = True

    def handle_decl(self, decl: str) -> None:
        self.saw_markup = True

    def handle_pi(self, data: str) -> None:
        self.saw_markup = True

    def unknown_decl(self, data: str) -> None:
        self.saw_markup = True

    def result(self) -> str:
        return "".join(self._parts)


def _strip_html_to_plain(decoded_once: str) -> str:
    """Strip markup to plain text across bounded passes so nested/broken tags cannot survive."""
    text = decoded_once
    for _ in range(8):
        if "<" not in text:
            break
        parser = _PlainTextHTMLParser()
        parser.feed(text)
        parser.close()
        next_text = parser.result()
        next_text = _BROKEN_SCRIPT_RE.sub("", next_text)
        next_text = _UNCLOSED_TAG_RE.sub("", next_text)
        if next_text == text or not parser.saw_markup:
            text = next_text
            break
        text = next_text
    return text


def _normalize_lines(text: str) -> str | None:
    """Trim every line, drop leading/trailing blanks, and collapse >1 blank line to one."""
    cleaned = _CONTROL_RE.sub("", text).replace("\r\n", "\n").replace("\r", "\n")
    out_lines: list[str] = []
    blank_run = 0
    for raw_line in cleaned.split("\n"):
        line = _HSPACE_RE.sub(" ", raw_line).strip()
        if not line:
            if out_lines and blank_run == 0:
                out_lines.append("")
                blank_run = 1
        else:
            out_lines.append(line)
            blank_run = 0
    while out_lines and not out_lines[-1]:
        out_lines.pop()
    return "\n".join(out_lines) if out_lines else None


def _replace_contacts(text: str, *, country: str) -> tuple[str, bool]:
    spans = find_contact_spans(text, country=country)
    if not spans:
        return text, False
    chunks: list[str] = []
    cursor = 0
    for start, end in spans:
        chunks.append(text[cursor:start])
        chunks.append(CONTACT_PLACEHOLDER)
        cursor = end
    chunks.append(text[cursor:])
    replaced = _NEIGHBOURING_CONTACTS_RE.sub(CONTACT_PLACEHOLDER, "".join(chunks))
    return replaced, True


def _truncate_at_word(text: str, *, max_length: int = MAX_EVENT_TEXT_LENGTH) -> tuple[str, bool]:
    if len(text) <= max_length:
        return text, False
    budget = max_length - 1  # reserve 1 character for "…"
    cut_end = budget
    # Avoid cutting inside the "[Kontakt: siehe Quelle]" placeholder.
    search_end = min(len(text), cut_end + len(CONTACT_PLACEHOLDER))
    placeholder_idx = text.rfind(CONTACT_PLACEHOLDER, 0, search_end)
    if placeholder_idx != -1 and placeholder_idx < cut_end < placeholder_idx + len(
        CONTACT_PLACEHOLDER
    ):
        cut_end = placeholder_idx
    if cut_end < len(text) and not text[cut_end].isspace():
        # Step back to the last whitespace boundary inside text[:cut_end].
        ws_pos = -1
        for sep in (" ", "\n"):
            pos = text.rfind(sep, 0, cut_end)
            if pos > ws_pos:
                ws_pos = pos
        if ws_pos > 0:
            cut_end = ws_pos
    prefix = text[:cut_end].rstrip()
    if not prefix:
        prefix = text[:budget].rstrip()
    return f"{prefix}…", True


def clean_event_text(
    raw: str | None,
    *,
    record_idx: int,
    notes: list[Note],
    country: str = "DE",
) -> str | None:
    """Convert raw HTML or plain event description into clean plain text without contacts."""
    if raw is None:
        return None
    safe = sanitize_surrogates(raw, record_idx=record_idx, field="text", notes=notes)
    decoded = html.unescape(safe)
    plain = _strip_html_to_plain(decoded)
    normalized = _normalize_lines(plain)
    if normalized is None:
        return None

    pre_truncated = False
    if len(normalized) > _PRE_SCAN_LIMIT:
        normalized = normalized[:_PRE_SCAN_LIMIT]
        pre_truncated = True

    replaced, contact_removed = _replace_contacts(normalized, country=country)
    if contact_removed:
        notes.append(Note(code="contact_removed", record=record_idx, field="text"))
        renormalized = _normalize_lines(replaced)
        if renormalized is None:
            return None
        replaced = renormalized

    final_text, truncated = _truncate_at_word(replaced, max_length=MAX_EVENT_TEXT_LENGTH)
    if truncated or pre_truncated:
        if not truncated:
            final_text, _ = _truncate_at_word(f"{final_text} ", max_length=MAX_EVENT_TEXT_LENGTH)
        notes.append(Note(code="text_truncated", record=record_idx, field="text"))
    return final_text or None
