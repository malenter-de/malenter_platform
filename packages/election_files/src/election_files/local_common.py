"""Shared limits, refusal formatting, number/share parsing and metadata helpers
for local election result readers (PC-Wahl JS/HTML, spreadsheet HTML, PDF).
"""

from __future__ import annotations

import hashlib
import html
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

from election_files.reading import (
    ContestKind,
    ElectionFileError,
    ElectionKind,
    OptionKind,
    ReadingNote,
    ResultStatus,
)
from election_files.state_keys import parse_german_date

MAX_REFUSAL_SNIPPET_CHARS = 80

_PLAIN_INT_RE = re.compile(r"^-?\d+$")
_GROUPED_INT_RE = re.compile(r"^-?\d{1,3}(?:\.\d{3})+$")
_SHARE_NUM_RE = re.compile(r"^\d+(?:[.,]\d+)?$")
_META_CHARSET_RE = re.compile(rb"charset\s*=\s*['\"]?([A-Za-z0-9._-]+)", re.IGNORECASE)
_FOUR_DIGIT_YEAR_RE = re.compile(r"\b(19\d{2}|20\d{2})\b")
_NUMERIC_DATE_RE = re.compile(r"\b(\d{1,2})\.(\d{1,2})\.(19\d{2}|20\d{2})\b")
_SHORT_ELECTION_YEAR_RE = re.compile(r"\b(?:LW|KW|GW|EW|BTW|BW)\s*(\d{2})\b", re.IGNORECASE)
_STAND_DATE_RE = re.compile(r"Stand\s*:\s*(\d{1,2})\.(\d{1,2})\.(\d{4})", re.IGNORECASE)
_ABOUT_STATUS_RE = re.compile(r"Status\s*:\s*([^\n<;]+)", re.IGNORECASE)
_MUNICIPALITY_PART_RE = re.compile(
    r"\bGW\s+WK\s+(?:[IVXLCDM]+|\d+)\b"
    r"|\b(?:[IVXLCDM]+|\d{1,3})\s+bis\s+(?:[IVXLCDM]+|\d{1,3})\b"
    r"|\b(Wahlbezirk|Stimmbezirk|Wahlkreis|Bezirk|WK|WBZ|Ortsteil)"
    r"\s+(?:[IVXLCDM]+|\d{1,3})\s*(?:,|und|u\.|&|/|-|–|—)\s*(?:\1\s+)?(?:[IVXLCDM]+|\d{1,3})\b"
    r"|\b(?:Wahlbezirke|Stimmbezirke|Wahlkreise|Bezirke|Ortsteile)\s+(?:[IVXLCDM]+|\d{1,3})\b"
    r"|(?<![.\d])\d{1,3}\s*(?:-|–|—|/)\s*\d{1,3}(?![.\d])",
    re.IGNORECASE,
)
_JOINED_NUMBER_RE = re.compile(
    r"^\d{1,3}\s*(?:-|–|—|/|bis|,|\bund\b|u\.|&)\s*\d{1,3}$",
    re.IGNORECASE,
)
_BALLOT_BOX_NAME_RE = re.compile(
    r"\b(?:Wahlbezirk|Stimmbezirk|Urnenwahlbezirk|Wahlkreis|Bezirk|WK|WBZ)"
    r"\s*(?:Nr\.?\s*)?(?:[IVXLCDM]+|\d+)\b"
    r"|(?:haus|huus|hus|halle|schule|school|gymnasium|kita|kindergarten|kinderhaus|"
    r"rathaus|verwaltung|gasthof|gaststätte|gaststaette|krug|hotel|restaurant|caf[eé]|"
    r"heim|pflege|klinik|senioren|zentrum|centrum|stätte|staette|treff|verein|"
    r"raum|saal|zimmer|gebäude|gebaeude|standort|mensa|diele|pastorat|"
    r"bücherei|buecherei|bibliothek|bahnhof|feuerwehr|sport|schießstand|schiessstand|"
    r"jugend|herberge|werkstatt|werkstätten|werkstaetten|residenz|firma|center|"
    r"service|verband|stadtwerke|fahrschule|tourismus|schloß|schloss)\b"
    r"|\bkirche(?:n(?:gemeinde|raum|zentrum))?\b"
    r"|\b(?:str\.|straße|strasse|weg|platz|höhe|fam\.|dr\.)\b"
    r"|[\"„“]|,\s+[A-ZÄÖÜ]|\s\d{1,3}\s*$",
    re.IGNORECASE,
)
_TRAILING_ROMAN_DISTRICT_RE = re.compile(r"\s(?:I|II|III|IV|V|VI)\s*$")
_REPEAT_CHUNK_RE = re.compile(r"'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\"|\d{12,}|\S{35,}")
_PURE_PRELIM_RE = re.compile(
    r"^(?:vorl(?:ä|ae)ufig(?:es)?(?:\s+(?:end)?ergebnis)?|zwischenergebnis)[.!:]?$",
    re.IGNORECASE,
)
_PURE_FINAL_RE = re.compile(
    r"^(?:endergebnis|endg(?:ü|ue)ltig(?:es)?(?:\s+(?:end)?ergebnis)?)[.!:]?$",
    re.IGNORECASE,
)
_PURE_CORRECTED_RE = re.compile(
    r"^(?:berichtigt(?:es)?(?:\s+(?:end)?ergebnis)?|korrigiert(?:es)?(?:\s+(?:end)?ergebnis)?)[.!:]?$",
    re.IGNORECASE,
)
_RESIDUAL_GROUP_NAMES: frozenset[str] = frozenset(
    {"sonstige", "sonst.", "übrige", "uebrige", "wgr/eb"}
)
_PERSON_PREFIX_RE = re.compile(r"^(?:Dr\.|Prof\.|Frau|Herr)\s+\S", re.IGNORECASE)
_SURNAME_COMMA_RE = re.compile(r"^[A-ZÄÖÜ][A-Za-zÄÖÜäöüß\- ]+,\s*[A-ZÄÖÜ][A-Za-zÄÖÜäöüß.\- ]+$")
_PARTY_WORDS_RE = re.compile(
    r"\b(?:partei|union|bündnis|buendnis|wähler|waehler|liste|fraktion|initiative|verband|e\.v\.)\b",
    re.IGNORECASE,
)
_AREA_PREFIX_RE = re.compile(r"^(?:gemeinde|stadt|flecken)\s+", re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
TOTAL_ROW_LABELS: frozenset[str] = frozenset(
    {
        "alle bezirke",
        "endsumme",
        "ergebnis",
        "gesamt",
        "gesamtergebnis",
        "gesamtstimmen",
        "insgesamt",
        "stimmen gesamt",
        "summe",
        "zusammen",
    }
)
_TURNOUT_OR_TOTAL_WORD_RE = re.compile(
    r"^\s*wähler(?:/-?innen|innen(?:\s+und\s+wähler)?|\s+und\s+wählerinnen)?\s*:?\s*$|"
    r"\b(?:wahlberechtigt\w*|wählende|stimmabgabe|abgegebene|"
    r"ungültig\w*|gültig\w*|briefwähl\w*|wahlschein\w*|sperrvermerk\w*|"
    r"wahlbeteiligung|beteiligung|davon|darunter|"
    r"gesamt\w*|insgesamt|summe|endsumme|zusammen|ergebnis)\b",
    re.IGNORECASE,
)


def is_total_row_label(label: str) -> bool:
    """Return True when ``label`` matches the shared HTML/PDF total-row label list."""
    low = label.rstrip(":").strip().lower()
    return bool(
        low
        and (
            low in TOTAL_ROW_LABELS
            or low.endswith(" gesamt")
            or low.startswith(("gesamt ", "insgesamt "))
        )
    )


def has_turnout_or_total_word(label: str) -> bool:
    """Return True when ``label`` holds a turnout or total word (shared HTML/PDF list)."""
    return _TURNOUT_OR_TOTAL_WORD_RE.search(label) is not None


@dataclass(frozen=True)
class LocalReaderLimits:
    """Explicit pre-parse and structural bounds enforced on untrusted local files."""

    max_file_bytes: int = 16 * 1024 * 1024
    max_line_chars: int = 65_536
    max_tokens: int = 250_000
    max_rows: int = 10_000
    max_columns: int = 200
    max_nesting: int = 64
    max_css_rules: int = 500
    max_styled_elements: int = 5_000
    max_pdf_stream_bytes: int = 32 * 1024 * 1024

    def __post_init__(self) -> None:
        for field, val in self.__dict__.items():
            if isinstance(val, bool) or not isinstance(val, int) or val < 1:
                raise ElectionFileError(f"[invalid_limit] LocalReaderLimits.{field}: int >= 1")


DEFAULT_LOCAL_LIMITS = LocalReaderLimits()


def truncate_snippet(text: str, *, max_chars: int = MAX_REFUSAL_SNIPPET_CHARS) -> str:
    """Collapse control characters and truncate file content strictly to ``max_chars``."""
    cleaned = " ".join(text.replace("\r", " ").replace("\n", " ").replace("\t", " ").split())
    if len(cleaned) <= max_chars:
        return cleaned
    return cleaned[:max_chars] if max_chars <= 3 else cleaned[: max_chars - 3] + "..."


def _cap_detail(detail: str, *, max_quote_chars: int) -> tuple[str, int]:
    """Cap all file-derived excerpts (quoted text, long numbers, long runs) to ``max_quote_chars``."""
    matches = list(_REPEAT_CHUNK_RE.finditer(detail))
    if not matches:
        return (truncate_snippet(detail, max_chars=200), 0) if len(detail) > 220 else (detail, 0)
    per_slot = max(8, min(40, max_quote_chars // len(matches)))
    remaining, used = max_quote_chars, 0

    def _cap_chunk(match: re.Match[str]) -> str:
        nonlocal remaining, used
        token = match.group(0)
        q = token[0] if len(token) >= 2 and token[0] in ("'", '"') and token[-1] == token[0] else ""
        inner = token[1:-1] if q else token
        slot_cap = min(per_slot, remaining)
        if len(inner) <= slot_cap:
            remaining -= len(inner)
            used += len(inner)
            return token
        short = "..." if slot_cap <= 3 else truncate_snippet(inner, max_chars=slot_cap)
        remaining = max(0, remaining - len(short))
        used += len(short)
        return f"{q}{short}{q}" if q else short

    capped = _REPEAT_CHUNK_RE.sub(_cap_chunk, detail)
    return (truncate_snippet(capped, max_chars=200), used) if len(capped) > 220 else (capped, used)


def refusal(rule: str, place: str, detail: str, *, snippet: str | None = None) -> ElectionFileError:
    """Build an ``ElectionFileError`` naming rule and place, capping content snippets at 80 chars."""
    quote_budget = 40 if snippet is not None else MAX_REFUSAL_SNIPPET_CHARS
    capped_detail, used_chars = _cap_detail(detail, max_quote_chars=quote_budget)
    msg = f"[{rule}] {place}: {capped_detail}"
    if snippet is not None:
        snip_cap = max(8, MAX_REFUSAL_SNIPPET_CHARS - used_chars)
        msg += f" (near {truncate_snippet(snippet, max_chars=snip_cap)!r})"
    return ElectionFileError(msg)


def read_bounded_bytes(path: Path, *, limits: LocalReaderLimits) -> tuple[bytes, str]:
    """Check file size against ``limits.max_file_bytes``, read bytes and compute SHA-256."""
    if not path.is_file():
        raise refusal("file_not_found", path.name, "election file not found")
    size = path.stat().st_size
    if size > limits.max_file_bytes:
        raise refusal(
            "file_size_limit", path.name, f"file size {size} exceeds limit {limits.max_file_bytes}"
        )
    with path.open("rb") as handle:
        raw = handle.read(limits.max_file_bytes + 1)
    if len(raw) > limits.max_file_bytes:
        raise refusal("file_size_limit", path.name, f"size exceeds limit {limits.max_file_bytes}")
    return raw, hashlib.sha256(raw).hexdigest()


def detect_declared_charset(raw: bytes) -> str | None:
    """Return a charset declared in the leading HTML ``<meta>`` header, if any."""
    match = _META_CHARSET_RE.search(raw[:4096])
    if match is None:
        return None
    charset = match.group(1).decode("ascii", errors="ignore").strip().lower()
    if charset in {"iso-8859-1", "latin-1", "latin1", "windows-1252", "cp1252"}:
        return "cp1252"
    if charset in {"utf-8", "utf8"}:
        return "utf-8-sig"
    return None


def decode_text_checked(
    raw: bytes,
    *,
    filename: str,
    limits: LocalReaderLimits,
    declared_charset: str | None = None,
) -> str:
    """Decode text safely, refuse NUL bytes, and enforce ``limits.max_line_chars`` before parsing."""
    if b"\x00" in raw:
        raise refusal("binary_content", filename, "text input contains NUL byte")
    encodings: list[str] = []
    if declared_charset is not None:
        encodings.append(declared_charset)
    for enc in ("utf-8-sig", "cp1252"):
        if enc not in encodings:
            encodings.append(enc)
    text: str | None = None
    for enc in encodings:
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise refusal("unreadable_encoding", filename, "could not decode as UTF-8 or cp1252")
    for lineno, line in enumerate(text.splitlines(), start=1):
        if len(line) > limits.max_line_chars:
            raise refusal(
                "line_length_limit",
                f"{filename}:line {lineno}",
                f"line length {len(line)} exceeds limit {limits.max_line_chars}",
                snippet=line,
            )
    return text


def parse_supplied_area_key(
    key: str | None,
    *,
    filename: str,
    allow_higher_level: bool = False,
) -> str:
    """Validate a caller-supplied official regional key (8/11/12 digits, or 2/5 when allowed)."""
    if not key or not key.strip():
        raise refusal("missing_area_key", filename, "file carries no regional key; supply key")
    cleaned = key.strip()
    allowed = {2, 5, 8, 11, 12} if allow_higher_level else {8, 11, 12}
    if not cleaned.isascii() or not cleaned.isdigit() or len(cleaned) not in allowed:
        expected = "2, 5, 8, 11, or 12 digits" if allow_higher_level else "8, 11, or 12 digits"
        raise refusal(
            "invalid_area_key", filename, f"supplied area key must be {expected}", snippet=cleaned
        )
    return cleaned


def is_municipality_key(key: str) -> bool:
    """Return True when ``key`` is an 8-, 11-, or 12-digit municipality key."""
    return key.isascii() and key.isdigit() and len(key) in {8, 11, 12}


def parse_german_int(text: str, *, place: str) -> int:
    """Parse an integer count with optional German thousands dots (refuses decimals and %)."""
    cleaned = text.strip().replace("\u00a0", "")
    if _PLAIN_INT_RE.fullmatch(cleaned):
        raw_digits = cleaned
    elif _GROUPED_INT_RE.fullmatch(cleaned):
        raw_digits = cleaned.replace(".", "")
    else:
        raise refusal("invalid_integer", place, "expected integer vote/turnout count", snippet=text)
    if len(raw_digits.lstrip("-")) > 100:
        raise refusal("invalid_integer", place, "integer exceeds digit limit", snippet=text)
    return int(raw_digits)


def check_option_vote_counts(
    option_votes: Sequence[tuple[str, int]],
    *,
    voters: int | None,
    source_ref: str,
    notes: list[ReadingNote],
    check_negative: bool = True,
    contest: ContestKind | None = None,
) -> None:
    """Emit ``negative_vote_count`` notes and flag option vote sums exceeding voters."""
    if check_negative:
        for label, count in option_votes:
            if count < 0:
                notes.append(
                    ReadingNote(
                        code="negative_vote_count",
                        message=f"Source printed negative vote count {count} for option {label!r}",
                        source_ref=source_ref,
                        amount=count,
                        contest=contest,
                    )
                )
    if voters is not None and option_votes:
        vote_sum = sum(count for _, count in option_votes)
        if vote_sum > voters:
            notes.append(
                ReadingNote(
                    code="source_remark",
                    message=(
                        f"Vote sum exceeds voters: option votes sum to {vote_sum}, "
                        f"exceeding voters ({voters})"
                    ),
                    source_ref=source_ref,
                )
            )


def parse_german_share(text: str, *, place: str) -> tuple[Decimal, int]:
    """Parse a printed German percentage share and return ``(value, decimal_places)``."""
    cleaned = text.strip().replace("\u00a0", "")
    if cleaned.endswith("%"):
        cleaned = cleaned[:-1].strip()
    if not _SHARE_NUM_RE.fullmatch(cleaned):
        raise refusal("invalid_share", place, "expected percentage share", snippet=text)
    norm = cleaned.replace(",", ".")
    try:
        value = Decimal(norm)
    except InvalidOperation as exc:
        raise refusal("invalid_share", place, "malformed percentage share", snippet=text) from exc
    decimals = len(norm.partition(".")[2]) if "." in norm else 0
    return value, decimals


def check_share(
    printed_text: str,
    *,
    numerator: int,
    denominator: int,
    decimal_places: int,
    label: str,
    source_ref: str,
) -> ReadingNote | None:
    """Recompute a printed percentage share using commercial half-up rounding and compare."""
    printed_val, _ = parse_german_share(printed_text, place=source_ref)
    if denominator <= 0:
        if printed_val == Decimal(0) and numerator == 0:
            return None
        return ReadingNote(
            code="source_remark",
            message=(
                f"Share mismatch ({label}): printed share {printed_text.strip()!r} cannot be "
                f"recomputed with denominator {denominator} (numerator {numerator})"
            ),
            source_ref=source_ref,
        )
    quant = Decimal(10) ** (-decimal_places)
    expected = (Decimal(numerator) * Decimal(100) / Decimal(denominator)).quantize(
        quant, rounding=ROUND_HALF_UP
    )
    if printed_val != expected:
        return ReadingNote(
            code="source_remark",
            message=(
                f"Share mismatch ({label}): printed share {printed_text.strip()!r} differs from "
                f"recomputed {expected}% ({numerator}/{denominator} rounded to {decimal_places} dp)"
            ),
            source_ref=source_ref,
        )
    return None


def pure_status_from_text(text: str | None) -> ResultStatus:
    """Map a text to a ``ResultStatus`` only when the text *is* a pure state statement."""
    cleaned = " ".join(html.unescape(text).split()).strip() if text else ""
    if not cleaned:
        return "unstated"
    if _PURE_PRELIM_RE.fullmatch(cleaned):
        return "preliminary"
    if _PURE_CORRECTED_RE.fullmatch(cleaned):
        return "corrected"
    return "final" if _PURE_FINAL_RE.fullmatch(cleaned) else "unstated"


def infer_result_status(
    heading: str | None,
    *,
    alt_heading: str | None = None,
    preliminary_flag: bool | None = None,
    about_text: str | None = None,
    source_ref: str,
) -> tuple[ResultStatus, list[ReadingNote]]:
    """Determine ``ResultStatus`` from heading(s) and flags; note any disagreement."""
    primary_status = pure_status_from_text(heading)
    alt_status = pure_status_from_text(alt_heading)
    heading_status = primary_status if primary_status != "unstated" else alt_status
    notes: list[ReadingNote] = []
    conflict = False

    def _add_conflict(detail: str) -> None:
        nonlocal conflict
        conflict = True
        notes.append(
            ReadingNote(
                code="source_remark",
                message=f"Result status conflict: {detail}; leaving result_status unstated",
                source_ref=source_ref,
            )
        )

    if primary_status != "unstated" and alt_status != "unstated" and primary_status != alt_status:
        _add_conflict(
            f"heading {heading!r} ({primary_status}) disagrees with alternate heading {alt_heading!r} ({alt_status})"
        )

    if preliminary_flag is not None:
        flag_status: ResultStatus = "preliminary" if preliminary_flag else "final"
        if heading_status == "unstated":
            _add_conflict(
                f"page flag vorl={str(preliminary_flag).lower()} ({flag_status}) has no agreeing heading ({heading!r})"
            )
        elif (preliminary_flag and heading_status != "preliminary") or (
            not preliminary_flag and heading_status not in ("final", "corrected")
        ):
            _add_conflict(
                f"page flag vorl={str(preliminary_flag).lower()} ({flag_status}) disagrees with heading {heading!r} ({heading_status})"
            )

    if about_text:
        about_match = _ABOUT_STATUS_RE.search(html.unescape(about_text))
        if about_match is not None:
            about_status = pure_status_from_text(about_match.group(1))
            if about_status != "unstated":
                expected_ref = (
                    heading_status
                    if heading_status != "unstated"
                    else ("preliminary" if preliminary_flag else "final")
                    if preliminary_flag is not None
                    else about_status
                )
                if about_status != expected_ref:
                    _add_conflict(
                        f"about status {about_match.group(1).strip()!r} ({about_status}) disagrees with heading {heading!r} ({heading_status})"
                    )
                elif heading_status == "unstated" and not conflict:
                    heading_status = about_status

    return ("unstated" if conflict else heading_status), notes


def infer_result_status_from_texts(
    texts: Sequence[tuple[str, str]],
    *,
    default_ref: str,
) -> tuple[ResultStatus, list[ReadingNote]]:
    """Infer ``ResultStatus`` across multiple text fragments; note any contradiction."""
    distinct: list[tuple[ResultStatus, str, str]] = []
    seen_statuses: set[ResultStatus] = set()
    for ref, raw in texts:
        cleaned = " ".join(html.unescape(raw).split())
        if not cleaned:
            continue
        status = pure_status_from_text(cleaned)
        if status != "unstated" and status not in seen_statuses:
            seen_statuses.add(status)
            distinct.append((status, cleaned, ref))
    if not distinct:
        return "unstated", []
    if len(distinct) == 1:
        return distinct[0][0], []
    parts = ", ".join(
        f"{truncate_snippet(txt, max_chars=40)!r} ({st}, {ref})" for st, txt, ref in distinct
    )
    return "unstated", [
        ReadingNote(
            code="source_remark",
            message=(
                f"Result status conflict: contradicting statements found ({parts}); "
                "leaving result_status unstated"
            ),
            source_ref=distinct[0][2] or default_ref,
        )
    ]


def infer_election_kind_and_year(
    title: str,
    *,
    about_text: str | None = None,
    filename: str = "",
) -> tuple[ElectionKind | None, date | None, int | None]:
    """Infer election kind, date and 4-digit year strictly from printed title/about text."""
    clean_title = " ".join(html.unescape(title).split())
    low = clean_title.lower()
    kind: ElectionKind | None = None
    if "bm-wahl" in low or re.search(
        r"(?:b(?:ü|ue)rgermeister(?:in)?-?wahl|wahl\s+(?:des|der)\s+b(?:ü|ue)rgermeister)", low
    ):
        kind = "mayor"
    elif "landratswahl" in low or re.search(
        r"(?:landr(?:ä|ae)tinwahl|wahl\s+(?:des|der)\s+landr(?:a|ä|ae)t)", low
    ):
        kind = "district_administrator"
    elif re.search(r"\b(?:landtagswahl|lw\s*\d{2,4})\b", low):
        kind = "state"
    elif re.search(r"\b(?:kreistagswahl|kreiswahl|kw\s*\d{2,4})\b", low):
        kind = "district_council"
    elif re.search(
        r"\b(?:gemeindewahl|gemeindevertretungswahl|gemeindevertretung|stadtvertretung|gw\s*\d{2,4})\b",
        low,
    ):
        kind = "municipal_council"
    elif re.search(r"\b(?:bundestagswahl|btw\s*\d{2,4})\b", low):
        kind = "federal"
    elif re.search(r"\b(?:europawahl|ew\s*\d{2,4})\b", low):
        kind = "european"

    try:
        el_date = parse_german_date(clean_title, filename=filename or "title", sheet_name="")
    except ElectionFileError as exc:
        raise refusal("invalid_date", filename or "title", str(exc)) from exc
    if el_date is None and (dm := _NUMERIC_DATE_RE.search(clean_title)) is not None:
        try:
            el_date = date(int(dm.group(3)), int(dm.group(2)), int(dm.group(1)))
        except ValueError as exc:
            msg = f"invalid election date {dm.group(0)!r}: {exc}"
            raise refusal("invalid_date", filename or "title", msg) from exc
    year: int | None = el_date.year if el_date is not None else None
    if year is None and (m4 := _FOUR_DIGIT_YEAR_RE.search(clean_title)) is not None:
        year = int(m4.group(1))
    if year is None and about_text and (m2 := _SHORT_ELECTION_YEAR_RE.search(clean_title)):
        stand = _STAND_DATE_RE.search(html.unescape(about_text))
        if stand is not None and stand.group(3).endswith(m2.group(1)):
            year = int(stand.group(3))
    return kind, el_date, year


def classify_local_option_kind(name: str, *, election_kind: ElectionKind | None) -> OptionKind:
    """Classify an option as ``candidate``, ``group``, or ``list``."""
    cleaned = " ".join(name.split())
    if election_kind in {"mayor", "district_administrator"}:
        return "candidate"
    if cleaned.lower() in _RESIDUAL_GROUP_NAMES:
        return "group"
    is_person = _PERSON_PREFIX_RE.match(cleaned) or _SURNAME_COMMA_RE.fullmatch(cleaned)
    return "candidate" if is_person and not _PARTY_WORDS_RE.search(cleaned) else "list"


def normalize_area_label(name: str) -> str:
    """Normalize a municipality or group label for caller ``area_name`` matching."""
    cleaned = " ".join(html.unescape(name).split()).strip()
    cleaned = _AREA_PREFIX_RE.sub("", cleaned)
    return cleaned.casefold()


def is_municipality_part_name(name: str) -> bool:
    """Return True when a unit's printed name joins multiple wards/districts of a municipality."""
    return _MUNICIPALITY_PART_RE.search(name) is not None


def is_joined_district_number(number: str) -> bool:
    """Return True when a printed district number cell holds a range or list (e.g. ``3-5``)."""
    return _JOINED_NUMBER_RE.fullmatch(number.strip()) is not None


def is_ballot_box_name(name: str) -> bool:
    """Return True when a unit's printed name identifies a single polling district or venue."""
    cleaned = " ".join(name.split())
    if not cleaned or is_municipality_part_name(cleaned):
        return False
    return bool(_BALLOT_BOX_NAME_RE.search(cleaned) or _TRAILING_ROMAN_DISTRICT_RE.search(cleaned))


def strip_html_tags(text: str) -> str:
    """Remove HTML tags and decode entities into single-spaced plain text."""
    plain = _HTML_TAG_RE.sub(" ", text)
    return " ".join(html.unescape(plain).split())
