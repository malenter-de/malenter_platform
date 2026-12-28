"""Plain-text conversion, contact replacement and word-boundary truncation for event texts.

Splits cleaning into two explicit paths:
- Plain text (iCalendar ``DESCRIPTION``, destination.one ``text/plain`` without
  tags from the fixed HTML element list): keeps source line breaks and literal
  ``<`` characters, decodes only semicolon-terminated entities once.
- HTML (destination.one ``text/html``, RSS ``description``, Tribe, JSON-LD, or
  plain text containing a tag from the fixed HTML element list): parses HTML
  once with source line breaks treated as spaces, ``<br>`` as a single line
  break, block/list tags as paragraph/line breaks, and ``<script>``/``<style>``
  dropped with their contents.

Both paths unwrap angle-bracketed HTTP(S) URLs and mail addresses, strip any
remaining tags from the fixed HTML element list to a fixed point (no pass cap),
drop XML 1.0 forbidden characters, replace contacts visibly with
``[Kontakt: siehe Quelle]`` (emitting ``contact_removed``), and cut at a word
boundary to at most 5,000 characters with ``…`` (``text_truncated``).
"""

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

# Fixed list of HTML element names stripped by the reader and used to recognise
# HTML embedded inside plain-text fields (decisions.md: H1/M1/M2/L1).
HTML_TAG_NAMES: frozenset[str] = frozenset(
    {
        "a",
        "abbr",
        "address",
        "applet",
        "area",
        "article",
        "aside",
        "audio",
        "b",
        "base",
        "bdi",
        "bdo",
        "blockquote",
        "body",
        "br",
        "button",
        "canvas",
        "caption",
        "center",
        "cite",
        "code",
        "col",
        "colgroup",
        "data",
        "datalist",
        "dd",
        "del",
        "details",
        "dfn",
        "dialog",
        "div",
        "dl",
        "dt",
        "em",
        "embed",
        "fieldset",
        "figcaption",
        "figure",
        "font",
        "footer",
        "form",
        "frame",
        "frameset",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "head",
        "header",
        "hr",
        "html",
        "i",
        "iframe",
        "img",
        "input",
        "ins",
        "kbd",
        "label",
        "legend",
        "li",
        "link",
        "main",
        "map",
        "mark",
        "marquee",
        "math",
        "menu",
        "meta",
        "meter",
        "nav",
        "noscript",
        "object",
        "ol",
        "optgroup",
        "option",
        "output",
        "p",
        "param",
        "picture",
        "pre",
        "progress",
        "q",
        "rp",
        "rt",
        "ruby",
        "s",
        "samp",
        "script",
        "search",
        "section",
        "select",
        "small",
        "source",
        "span",
        "strike",
        "strong",
        "style",
        "sub",
        "summary",
        "sup",
        "svg",
        "table",
        "tbody",
        "td",
        "template",
        "textarea",
        "tfoot",
        "th",
        "thead",
        "time",
        "title",
        "tr",
        "track",
        "tt",
        "u",
        "ul",
        "var",
        "video",
        "wbr",
    }
)

_SKIP_CONTENT_TAGS: frozenset[str] = frozenset({"script", "style"})
_PARAGRAPH_TAGS: frozenset[str] = frozenset(
    {
        "p",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "blockquote",
        "pre",
        "ul",
        "ol",
        "dl",
        "table",
        "section",
        "article",
        "header",
        "footer",
        "hr",
    }
)
_LINE_BREAK_TAGS: frozenset[str] = frozenset({"li", "div", "tr", "dt", "dd", "thead", "tbody"})
_CELL_TAGS: frozenset[str] = frozenset({"td", "th"})

_TAG_ALT = "|".join(sorted(HTML_TAG_NAMES, key=len, reverse=True))
_HTML_TAG_DETECT_RE = re.compile(rf"(?i)</?(?:{_TAG_ALT})(?=[\s/>]|$)")
_KNOWN_HTML_TAG_RE = re.compile(rf"(?is)</?(?:{_TAG_ALT})(?:[\s/][^>]*)?(?:>|$)")
_SKIP_BLOCK_RE = re.compile(r"(?is)<(script|style)\b[^>]*>.*?</\1\s*>")
_UNCLOSED_SKIP_RE = re.compile(r"(?is)<(?:script|style)\b[^>]*>.*$")
_HTML_COMMENT_RE = re.compile(r"<!--[\s\S]*?(?:-->|$)")

# Semicolon-terminated HTML character references only (prevents ?id=7&section=4&copy=2 corruption).
_SEMICOLON_ENTITY_RE = re.compile(r"&(?:#\d+|#[xX][0-9A-Fa-f]+|[A-Za-z][A-Za-z0-9]{1,31});")
_BARE_AMP_RE = re.compile(r"&(?!(?:#\d+|#[xX][0-9A-Fa-f]+|[A-Za-z][A-Za-z0-9]{1,31});)")

_ANGLE_URL_RE = re.compile(r"<(https?://[^\s<>]+)>", re.IGNORECASE)
_ANGLE_MAIL_RE = re.compile(
    r"<((?:mailto:)?[^\s<>@]+(?:@|\(at\)|\[at\])[^\s<>@]+\.[^\s<>@]+)>",
    re.IGNORECASE,
)

# XML 1.0 forbidden characters: C0 except HT (0x09) and LF (0x0A) (CR handled separately),
# DEL (0x7F), and Unicode non-characters U+FFFE and U+FFFF.
_XML10_FORBIDDEN_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffe\uffff]")
_HSPACE_RE = re.compile(r"[ \t\u00a0\u1680\u2000-\u200a\u202f\u205f\u3000\ufeff]+")
_NEIGHBOURING_CONTACTS_RE = re.compile(
    r"\[Kontakt: siehe Quelle\]"
    r"(?:[\s,;/|:\u2013\u2014-]*(?:\b(?:oder|und|bzw\.?|sowie|or|and)\b[\s,;/|:\u2013\u2014-]*)?"
    r"\[Kontakt: siehe Quelle\])+",
    re.IGNORECASE,
)


def _decode_semicolon_entities_once(text: str) -> str:
    """Decode only semicolon-terminated HTML entities once."""
    if "&" not in text:
        return text
    return _SEMICOLON_ENTITY_RE.sub(lambda m: html.unescape(m.group(0)), text)


def _unwrap_angle_links_and_mails(text: str) -> str:
    """Unwrap ``<https://...>`` and ``<mail@host>`` so links stay and mails get replaced visibly."""
    if "<" not in text:
        return text
    text = _ANGLE_URL_RE.sub(r"\1", text)
    return _ANGLE_MAIL_RE.sub(r"\1", text)


def _href_is_contact(href: str, *, country: str) -> bool:
    low = href.strip().lower()
    if low.startswith(("mailto:", "tel:")):
        return True
    if "wa.me/" in low or "api.whatsapp.com/" in low:
        return True
    return bool(find_contact_spans(href, country=country))


class _HtmlToPlainParser(HTMLParser):
    """Parse HTML once into plain text: source newlines -> spaces, br/p/li -> breaks."""

    def __init__(self, *, country: str) -> None:
        super().__init__(convert_charrefs=True)
        self._country = country
        self._parts: list[str] = []
        self._skip_tag: str | None = None
        self._pending_breaks = 0
        self._anchor_contacts: list[tuple[bool, int]] = []
        self.removed_contact = False

    def _emit_text(self, chunk: str) -> None:
        if not chunk or self._skip_tag is not None:
            return
        # In HTML mode, source line breaks are ordinary whitespace, never line breaks.
        chunk = chunk.replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
        if not chunk.strip():
            if self._parts and self._pending_breaks == 0:
                self._parts.append(" ")
            return
        if self._pending_breaks > 0:
            if self._parts:
                self._parts.append("\n" * self._pending_breaks)
            self._pending_breaks = 0
        self._parts.append(chunk)

    def _flush_anchor_contact(self, had_contact: bool, start_idx: int) -> None:
        if not had_contact:
            return
        anchor_text = "".join(self._parts[start_idx:])
        if find_contact_spans(anchor_text, country=self._country):
            return
        self.removed_contact = True
        if anchor_text.strip():
            self._emit_text(f" {CONTACT_PLACEHOLDER}")
        else:
            self._emit_text(CONTACT_PLACEHOLDER)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        low = tag.lower()
        if self._skip_tag is not None:
            return
        if low in _SKIP_CONTENT_TAGS:
            self._skip_tag = low
            return
        if low == "a":
            href = next((v for k, v in attrs if k.lower() == "href" and v), None)
            is_contact = bool(href and _href_is_contact(href, country=self._country))
            self._anchor_contacts.append((is_contact, len(self._parts)))
            return
        if low == "br":
            if self._parts:
                self._pending_breaks = min(self._pending_breaks + 1, 2)
            return
        if low in _PARAGRAPH_TAGS:
            self._pending_breaks = max(self._pending_breaks, 2)
        elif low in _LINE_BREAK_TAGS:
            self._pending_breaks = max(self._pending_breaks, 1)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        low = tag.lower()
        if self._skip_tag is not None:
            return
        if low == "br":
            if self._parts:
                self._pending_breaks = min(self._pending_breaks + 1, 2)
            return
        if low in _PARAGRAPH_TAGS:
            self._pending_breaks = max(self._pending_breaks, 2)
        elif low in _LINE_BREAK_TAGS:
            self._pending_breaks = max(self._pending_breaks, 1)

    def handle_endtag(self, tag: str) -> None:
        low = tag.lower()
        if self._skip_tag is not None:
            if low == self._skip_tag:
                self._skip_tag = None
            return
        if low == "a" and self._anchor_contacts:
            had_contact, start_idx = self._anchor_contacts.pop()
            self._flush_anchor_contact(had_contact, start_idx)
            return
        if low in _PARAGRAPH_TAGS:
            self._pending_breaks = max(self._pending_breaks, 2)
        elif low in _LINE_BREAK_TAGS:
            self._pending_breaks = max(self._pending_breaks, 1)
        elif low in _CELL_TAGS:
            self._emit_text(" ")

    def handle_data(self, data: str) -> None:
        self._emit_text(data)

    def result(self) -> str:
        while self._anchor_contacts:
            had_contact, start_idx = self._anchor_contacts.pop()
            self._flush_anchor_contact(had_contact, start_idx)
        return "".join(self._parts)


def _parse_html_once(raw: str, *, country: str) -> tuple[str, bool]:
    """Parse HTML once, protecting bare non-entity ampersands and angle-bracketed links/mails."""
    prepared = _unwrap_angle_links_and_mails(raw)
    # Protect bare '&' not starting a semicolon-terminated entity so ?id=7&section=4&copy=2 stays intact.
    prepared = _BARE_AMP_RE.sub("&amp;", prepared)
    parser = _HtmlToPlainParser(country=country)
    parser.feed(prepared)
    parser.close()
    text = parser.result()
    return _unwrap_angle_links_and_mails(text), parser.removed_contact


def _strip_known_html_tags_to_fixpoint(text: str) -> str:
    """Strip tags from the fixed HTML element list until the text stops shortening."""
    while "<" in text:
        prev = text
        text = _SKIP_BLOCK_RE.sub("", text)
        text = _UNCLOSED_SKIP_RE.sub("", text)
        text = _HTML_COMMENT_RE.sub("", text)
        text = _KNOWN_HTML_TAG_RE.sub("", text)
        if len(text) >= len(prev):
            break
    return text


def _normalize_lines(text: str) -> str | None:
    """Strip XML 1.0 forbidden chars, trim lines, and collapse >1 blank line to one."""
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = _XML10_FORBIDDEN_RE.sub("", cleaned)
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
    is_html: bool = False,
) -> str | None:
    """Convert raw HTML or plain event description into clean plain text without contacts."""
    if raw is None:
        return None
    safe = sanitize_surrogates(raw, record_idx=record_idx, field="text", notes=notes)

    use_html = is_html or (_HTML_TAG_DETECT_RE.search(safe) is not None)
    html_removed_contact = False
    if use_html:
        plain, html_removed_contact = _parse_html_once(safe, country=country)
    else:
        plain = _decode_semicolon_entities_once(safe)
        plain = _unwrap_angle_links_and_mails(plain)

    plain = _strip_known_html_tags_to_fixpoint(plain)
    normalized = _normalize_lines(plain)
    if normalized is None:
        return None

    pre_truncated = False
    if len(normalized) > _PRE_SCAN_LIMIT:
        normalized = normalized[:_PRE_SCAN_LIMIT]
        pre_truncated = True

    replaced, contact_removed = _replace_contacts(normalized, country=country)
    if html_removed_contact or contact_removed:
        notes.append(Note(code="contact_removed", record=record_idx, field="text"))
        replaced = _NEIGHBOURING_CONTACTS_RE.sub(CONTACT_PLACEHOLDER, replaced)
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
