"""Contact detection and linear-time stripping via ``phonenumbers``."""

from __future__ import annotations

import re
from bisect import bisect_left
from urllib.parse import parse_qsl, unquote, urlsplit

import phonenumbers
from phonenumbers import Leniency, NumberParseException, PhoneNumberMatcher

_AT_SEP = r"(?:@|\s*[(\[{]\s*(?:at|ät)\s*[)\]}]\s*)"
_SPELLED_DOT = r"\s*[(\[{]\s*(?:dot|punkt|\.)\s*[)\]}]\s*"
_DOT_SEP = rf"(?:\.|{_SPELLED_DOT})"
# Before the "@" only a spelled-out dot parts the address: a plain one is one of its characters.
_MAIL_RE = re.compile(
    rf"(?i)(?<![\w.%+-])[^\W_][\w.%+-]*(?:{_SPELLED_DOT}[^\W_][\w.%+-]*){{0,6}}{_AT_SEP}"
    rf"[^\W_][\w-]*(?:{_DOT_SEP}[^\W_][\w-]*)+"
)
_WA_ME_RE = re.compile(
    r"(?i)(?:https?://)?(?:www\.)?wa\.me/\+?(?P<num>\d{7,17})(?:\?[^\s<>\"\)\]]*)?"
)
_LOCAL_PHONE_RE = re.compile(
    r"(?i)\b(?:telefon|telefax|fax|tel\.?)\s*:?\s*"
    r"(?P<num>\d{2,8}(?:(?:[ \t]*[-/\u2013][ \t]*|[ \t]+)\d{1,6}){0,3})(?!\d)"
)
_HTTP_URL_RE = re.compile(r"(?i)(?:https?://|(?<![\w.@/-])www\.)[^\s<>\"']+")
# Amount and sign stand on one line: in "04523 1234\n€ 12" the sign belongs to the 12.
_PRICE_SPAN_RE = re.compile(
    r"(?i)(?<!\d)(?P<amount>\d{1,3}(?:[.,]\d{3})+|\d{1,4})(?:[.,](?:\d{1,2}|-))?[^\S\n]*"
    r"(?:€|eur\b|euro\b|cent\b|ct\.?)(?P<next>\s*\d)?"
)
# "€ 12-04523 1234": hidden, the amount no longer hides that a number starts behind it.
_SIGN_FIRST_PRICE_RE = re.compile(
    r"(?i)(?:€|\beur|\beuro)\s?\d{1,4}(?:[.,]\d{1,2})?(?=\s?[-/.,\u2013]\s?\(?0\d)"
)
_DATE_SPAN_RE = re.compile(
    r"(?<!\d)(?:"
    r"(?:(?:0?[1-9]|[12]\d|3[01])\.\s*/\s*){0,6}(?:0?[1-9]|[12]\d|3[01])\.\s*(?:0?[1-9]|1[0-2])\."
    r"(?:\s*(?:(?:19|20)\d{2}|\d{2}))?"
    r"|(?:0?[1-9]|[12]\d|3[01])\.(?:0?[1-9]|1[0-2])(?=\s*[-\u2013]\s*(?:0?[1-9]|[12]\d|3[01])\.)"
    r"|(?:19|20)\d{2}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])"
    r"|(?:0?[1-9]|[12]\d|3[01])([/-])(?:0?[1-9]|1[0-2])\1(?:19|20)\d{2}"
    r")(?!\d)"
)
_TIME_SPAN_RE = re.compile(
    r"(?<!\d)(?:[01]?\d|2[0-3]):[0-5]\d(?::[0-5]\d)?(?!\d)"
    r"|(?<![\d.])(?:[01]\d|2[0-3])\.[0-5]\d(?![\d.])"
)
_PAPER_NUM_RE = re.compile(r"(?<!\d)\d{2,4}[/-](?:19|20)\d{2}(?:/\d{1,3})?(?!\d)")
# A trunk or country prefix that opens a number, wherever it stands. The matcher of
# ``phonenumbers`` reads "5 030 23125123" as one candidate, finds it invalid and drops it.
_PHONE_START_RE = re.compile(r"(?<![\d+(])(?<!\d[.,/-])(?=\+\d|\((?:0|\+\d)|0)")
_PHONE_GROUPS_RE = re.compile(r"[(+]{0,2}\d{1,15}(?:[ \t./()\u2013-]{1,4}\d{1,15}){0,8}")
_GROUP_END_RE = re.compile(r"(?<=\d)(?!\d)")
_MAX_RUN_LOOKBACK = 40
_MIN_PHONE_DIGITS = 7
_MAX_PHONE_DIGITS = 17
_CHAT_HOSTS: frozenset[str] = frozenset({"wa.me", "www.wa.me"})
_TEL_BEFORE_RE = re.compile(r"(?i)\b(?:telefon|telefax|fax|tel\.?)\s*:?\s*$")
_INTRO_PREFIX_RE = re.compile(
    r"(?i)(?:^|(?<=[\s(,;/|-]))(?:(?:auskunft|kontakt|anmeldung)\s+)?"
    r"(?:(?:per\s+)?e-?mail|mailto|mail|tel\.-?nr\.?|telefonnummer|telefon|telefax|"
    r"mobil|handy|rufnummer|ruf|fon|fax|phone|tel\.?)\s*:?\s*$"
)
_PHONE_KEY_RE = re.compile(r"^[+\d\s()./\u2013\u2014-]+$")
_OPAQUE_ID_RE = re.compile(r"^[0-9a-fA-F-]+$")
_BRACKET_RE = re.compile(r"\([^()]{0,40}\)|\[[^\[\]]{0,40}\]")
_DOUBLE_SEP_RE = re.compile(r"([,;/|])\s*(?:[,;/|]\s*)+")
_SPACE_PUNCT_RE = re.compile(r"\s+([,;:)])")
_OPEN_SPACE_RE = re.compile(r"([(\[])\s+")
_EDGE_SEP_RE = re.compile(r"^[\s,;/|:\u2013-]+|[\s,;/|:\u2013-]+$")
_WS_RE = re.compile(r"\s+")
_CONNECTORS: frozenset[str] = frozenset({"anmeldung", "kontakt", "oder", "und", "per"})
_PHONE_PARAMS: frozenset[str] = frozenset(
    {"tel", "phone", "telefon", "telefonnummer", "mobil", "handy", "fax", "fon", "ruf"}
)


def _is_year(digits: str) -> bool:
    return len(digits) == 4 and digits.isdigit() and 1900 <= int(digits) <= 2099


_URL_CLOSING_PAIRS: dict[str, str] = {")": "(", "]": "[", "}": "{"}


def _http_url_spans(text: str) -> list[tuple[int, int]]:
    """Return ``(start, end)`` spans of web addresses in ``text`` without trailing punctuation."""
    spans: list[tuple[int, int]] = []
    for match in _HTTP_URL_RE.finditer(text):
        start, end = match.start(), match.end()
        while end > start:
            ch = text[end - 1]
            opener = _URL_CLOSING_PAIRS.get(ch)
            if ch in ".,;:!?" or (
                opener is not None and text[start:end].count(ch) > text[start:end].count(opener)
            ):
                end -= 1
            else:
                break
        if end > start:
            spans.append((start, end))
    return spans


def _is_tail_of_phone(masked: str, price: re.Match[str], starts: list[int], country: str) -> bool:
    """Tell whether the amount before a currency sign is the last group of a phone number.

    In "04523 1234 € 5" it is, in "04523 1234 - 12 €" it is not. Where both can be meant,
    the number wins: a lost price does less harm than a published phone number.
    """
    amount_end = price.end("amount")
    if price["next"] is not None:
        # "Tel. 1234 € 5": a local number has no prefix to know it by, only the word before it.
        window = masked[max(0, price.start() - _MAX_RUN_LOOKBACK) : amount_end]
        if any(local.end() == len(window) for local in _LOCAL_PHONE_RE.finditer(window)):
            return True
    first = bisect_left(starts, price.start() - _MAX_RUN_LOOKBACK)
    for start in starts[first : bisect_left(starts, price.start())]:
        run = _PHONE_GROUPS_RE.match(masked, start)
        if run is None or run.end() < amount_end:
            continue
        if price["next"] is None and _is_valid_phone(masked[start : price.start()], country):
            continue
        if _is_valid_phone(masked[start:amount_end], country):
            return True
    return False


def _mask_non_phones(text: str, url_spans: list[tuple[int, int]], country: str) -> str:
    """Replace dates, times, prices, paper numbers and web addresses with ``;``."""
    chars = list(text)
    for pattern in (_DATE_SPAN_RE, _TIME_SPAN_RE, _SIGN_FIRST_PRICE_RE):
        for match in pattern.finditer(text):
            chars[match.start() : match.end()] = [";"] * (match.end() - match.start())
    for start, end in url_spans:
        chars[start:end] = [";"] * (end - start)
    for match in _PAPER_NUM_RE.finditer(text):
        win = text[max(0, match.start() - 16) : match.start()]
        if _TEL_BEFORE_RE.search(win) is None:
            chars[match.start() : match.end()] = [";"] * (match.end() - match.start())
    masked = "".join(chars)
    starts = [match.start() for match in _PHONE_START_RE.finditer(masked)]
    for match in _PRICE_SPAN_RE.finditer(text):
        if _is_tail_of_phone(masked, match, starts, country):
            continue
        end = match.end() if match["next"] is None else match.start("next")
        chars[match.start() : end] = [";"] * (end - match.start())
    return "".join(chars)


def _is_valid_phone(text: str, country: str) -> bool:
    try:
        return phonenumbers.is_valid_number(phonenumbers.parse(text, country))
    except NumberParseException:
        return False


def _prefixed_phone_spans(masked: str, country: str) -> list[tuple[int, int]]:
    """Find numbers by their prefix: from each one the longest run of groups that is valid."""
    spans: list[tuple[int, int]] = []
    for start in _PHONE_START_RE.finditer(masked):
        run = _PHONE_GROUPS_RE.match(masked, start.start())
        if run is None:
            continue
        ends = [m.start() for m in _GROUP_END_RE.finditer(run.group())]
        for end in reversed(ends):
            candidate = run.group()[:end]
            digits = sum(ch.isdigit() for ch in candidate)
            if digits < _MIN_PHONE_DIGITS:
                break
            if digits <= _MAX_PHONE_DIGITS and _is_valid_phone(candidate, country):
                spans.append((run.start(), run.start() + end))
                break
    return spans


def _find_contact_spans(text: str, country: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = [(m.start(), m.end()) for m in _MAIL_RE.finditer(text)]
    for match in _WA_ME_RE.finditer(text):
        if _is_valid_phone(f"+{match.group('num')}", country):
            spans.append((match.start(), match.end()))
    url_spans = _http_url_spans(text)
    for start, end in url_spans:
        if url_has_contact(text[start:end], country=country):
            spans.append((start, end))
    masked = _mask_non_phones(text, url_spans, country)
    for match in PhoneNumberMatcher(masked, country, Leniency.VALID, max_tries=65535):
        spans.append((match.start, match.end))
    spans.extend(_prefixed_phone_spans(masked, country))
    for match in _LOCAL_PHONE_RE.finditer(masked):
        num = match.group("num")
        digits = sum(ch.isdigit() for ch in num)
        if 3 <= digits <= 12 and not _is_year(num):
            spans.append((match.start(), match.end()))
    if not spans:
        return []
    expanded: list[tuple[int, int]] = []
    for start, end in spans:
        win = max(0, start - 50)
        intro = _INTRO_PREFIX_RE.search(text[win:start])
        expanded.append((win + intro.start() if intro else start, end))
    expanded.sort()
    merged: list[tuple[int, int]] = [expanded[0]]
    for start, end in expanded[1:]:
        if start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _drop_empty_bracket(match: re.Match[str]) -> str:
    tokens = [tok.casefold() for tok in re.findall(r"[^\W\d_]+|\d+", match.group(0)[1:-1])]
    return " " if not tokens or all(tok in _CONNECTORS for tok in tokens) else match.group(0)


def strip_contacts(text: str, *, country: str = "DE") -> tuple[str | None, bool]:
    """Remove mail addresses and phone numbers from ``text`` in linear time."""
    spans = _find_contact_spans(text, country)
    if not spans:
        return _WS_RE.sub(" ", text).strip() or None, False
    chunks: list[str] = []
    cursor = 0
    for start, end in spans:
        chunks.extend((text[cursor:start], " "))
        cursor = end
    chunks.append(text[cursor:])
    cleaned = _BRACKET_RE.sub(_drop_empty_bracket, "".join(chunks))
    cleaned = _SPACE_PUNCT_RE.sub(r"\1", cleaned)
    cleaned = _OPEN_SPACE_RE.sub(r"\1", cleaned)
    cleaned = _DOUBLE_SEP_RE.sub(r"\1 ", cleaned)
    cleaned = _BRACKET_RE.sub(_drop_empty_bracket, cleaned)
    cleaned = _EDGE_SEP_RE.sub("", _WS_RE.sub(" ", cleaned).strip()).strip()
    cleaned = _SPACE_PUNCT_RE.sub(r"\1", cleaned)
    return cleaned or None, True


def find_contact_spans(text: str, *, country: str = "DE") -> list[tuple[int, int]]:
    """Return merged ``(start, end)`` spans of mail addresses and phone numbers in ``text``."""
    return _find_contact_spans(text, country)


def has_contact(text: str, *, country: str = "DE") -> bool:
    """Return True if ``text`` contains a mail address or phone number."""
    return bool(_find_contact_spans(text, country))


def key_has_contact(cleaned: str, *, allow_uid_at_host: bool, country: str = "DE") -> bool:
    """Return True if a source key is itself a contact (never searching inside keys)."""
    if cleaned.lower().startswith(("mailto:", "tel:")):
        return True
    if not allow_uid_at_host and _MAIL_RE.fullmatch(cleaned) is not None:
        return True
    if (
        _PHONE_KEY_RE.fullmatch(cleaned) is not None
        and ("+" in cleaned or any(ch not in "0123456789-" for ch in cleaned))
        and _DATE_SPAN_RE.fullmatch(cleaned) is None
    ):
        return _is_valid_phone(cleaned, country)
    return False


def url_has_contact(url: str, *, country: str = "DE") -> bool:
    """Return True if a URL holds a mail address or phone number."""
    if url[:4].lower() == "www.":
        url = f"https://{url}"
    for candidate in (url, unquote(url)):
        if _MAIL_RE.search(candidate) is not None:
            return True
        if any(
            3 <= sum(ch.isdigit() for ch in m.group("num")) <= 12 and not _is_year(m.group("num"))
            for m in _LOCAL_PHONE_RE.finditer(candidate)
        ):
            return True
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    for match in PhoneNumberMatcher(unquote(parts.path), country, Leniency.VALID, max_tries=65535):
        if match.raw_string.startswith("+"):
            return True
    if (parts.hostname or "").lower() in _CHAT_HOSTS:
        number = parts.path.strip("/").lstrip("+")
        if number.isdigit() and _is_valid_phone(f"+{number}", country):
            return True
    for name, val in parse_qsl(parts.query, keep_blank_values=False):
        if name.strip().lower() in _PHONE_PARAMS and sum(ch.isdigit() for ch in val) >= 6:
            return True
        if _OPAQUE_ID_RE.fullmatch(val) is None and _find_contact_spans(val, country):
            return True
    return False
