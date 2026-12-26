"""HTML extraction, variable accessors, group mapping and area selection for PC-Wahl."""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser

from election_files.html_checks import (
    PCWAHL_HTML_ELEMENTS,
    check_allowed_html_element,
    style_err,
    validate_declarations,
    validate_ink_color,
)
from election_files.local_common import (
    LocalReaderLimits,
    check_share,
    is_ballot_box_name,
    is_municipality_part_name,
    normalize_area_label,
    refusal,
)
from election_files.pcwahl_tokenizer import ParsedAssignment
from election_files.reading import ReadingNote, UnitKind

_LEADING_SHARE_RE = re.compile(r"^\s*(\d+(?:[.,]\d+)?)\s*%?")

_PAREN_CODE_RE = re.compile(r"\(([^()]+)\)\s*$")
_DOT_CODE_RE = re.compile(r"^(?:\d+\.)+(B?\d+)$")
_LEADING_GROUP_NUM_RE = re.compile(r"^(\d+)\s+(.*)$")
_WARD_TOKEN_RE = re.compile(r"^(?:gw\s+)?wk\b", re.IGNORECASE)
_BEZNAMEN_SNIFF_RE = re.compile(r"\bbeznamen\s*=\s*new\s+Array\b")
_ERG_SNIFF_RE = re.compile(r"\berg\s*=\s*new\s+Array\b")
_HTML_SNIFF_RE = re.compile(r"<!doctype\s+html|<html\b|<script\b", re.IGNORECASE)
_VOID_TAGS = frozenset({"br", "hr", "img", "input", "link", "meta"})
_JS_SCRIPT_TYPES = frozenset(
    {
        "",
        "text/javascript",
        "application/javascript",
        "application/x-javascript",
        "text/ecmascript",
        "application/ecmascript",
    }
)


def is_pcwahl_js(text: str) -> bool:
    """Return True when plain text holds PC-Wahl JS data arrays (not wrapped in HTML)."""
    if _HTML_SNIFF_RE.search(text[:2048]):
        return False
    return _BEZNAMEN_SNIFF_RE.search(text) is not None and _ERG_SNIFF_RE.search(text) is not None


def is_pcwahl_html(text: str) -> bool:
    """Return True when HTML embeds PC-Wahl JS data arrays inside inline ``<script>`` blocks."""
    if not _HTML_SNIFF_RE.search(text[:4096]):
        return False
    return _BEZNAMEN_SNIFF_RE.search(text) is not None and _ERG_SNIFF_RE.search(text) is not None


class PcWahlHtmlExtractor(HTMLParser):
    """Stdlib HTML parser extracting inline ``<script>`` bodies and ``<option>`` labels."""

    def __init__(self, *, filename: str, limits: LocalReaderLimits) -> None:
        super().__init__(convert_charrefs=False)
        self._filename, self._limits = filename, limits
        self._stack: list[str] = []
        self._events = 0
        self._in_script = self._in_option = self._in_title = False
        self._script_start_line = self._title_line = self._vis_line = 1
        self._option_val: int | None = None
        self._script_buf: list[str] = []
        self._option_buf: list[str] = []
        self._title_buf: list[str] = []
        self._vis_buf: list[str] = []
        self.scripts: list[tuple[int, str]] = []
        self.select_options: dict[int, str] = {}
        self.outside_texts: list[tuple[int, str]] = []
        self.title_text: tuple[int, str] | None = None

    def _count_event(self) -> None:
        self._events += 1
        if self._events > self._limits.max_tokens:
            loc = f"{self._filename}:line {self.getpos()[0]}"
            msg = f"HTML token/event count exceeds limit {self._limits.max_tokens}"
            raise refusal("token_limit", loc, msg)

    def _flush_vis(self) -> None:
        if not self._vis_buf:
            return
        text = " ".join(html.unescape("".join(self._vis_buf)).split())
        if text:
            self.outside_texts.append((self._vis_line, text))
        self._vis_buf = []

    def _flush_option(self) -> None:
        if self._in_option and self._option_val is not None:
            label = " ".join(html.unescape("".join(self._option_buf)).split())
            if label:
                self.select_options[self._option_val] = label
        self._in_option, self._option_val, self._option_buf = False, None, []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._count_event()
        tl, line = tag.lower(), self.getpos()[0]
        check_allowed_html_element(tl, PCWAHL_HTML_ELEMENTS, filename=self._filename, line=line)
        attrs_map = {k.lower(): v for k, v in attrs}
        if "hidden" in attrs_map:
            raise style_err(self._filename, line, "HTML attribute 'hidden' is not supported")
        if (attrs_map.get("aria-hidden") or "").strip().lower() == "true":
            raise style_err(
                self._filename, line, "HTML attribute 'aria-hidden=\"true\"' is not supported"
            )
        if tl == "body" and "text" in attrs_map:
            raise style_err(
                self._filename, line, "HTML attribute 'text' on <body> is not supported"
            )
        for dim_attr in ("width", "height"):
            dim_val = attrs_map.get(dim_attr)
            if dim_val is not None and re.fullmatch(
                r"\s*0+(?:\.0+)?(?:px|%|pt|em|rem)?\s*", dim_val
            ):
                raise style_err(
                    self._filename,
                    line,
                    f"HTML attribute '{dim_attr}={dim_val!r}' is not supported",
                )
        if tl == "font" and attrs_map.get("color"):
            validate_ink_color(attrs_map["color"] or "", filename=self._filename, line=line)
        if inline_style := (attrs_map.get("style") or "").strip():
            validate_declarations(inline_style, filename=self._filename, start_line=line)
        if tl in ("table", "tr", "td", "select", "form", "script", "title"):
            self._flush_vis()
        if tl == "option":
            self._flush_option()
        if tl not in _VOID_TAGS and tl != "option":
            self._stack.append(tl)
            if len(self._stack) > self._limits.max_nesting:
                raise refusal(
                    "nesting_limit",
                    f"{self._filename}:line {line}",
                    f"HTML nesting depth {len(self._stack)} exceeds limit {self._limits.max_nesting}",
                )
        if tl in _VOID_TAGS:
            return
        if tl == "title":
            self._in_title, self._title_line, self._title_buf = True, line, []
        elif tl == "script":
            raw_type = attrs_map.get("type") or ""
            if raw_type.split(";", 1)[0].strip().lower() not in _JS_SCRIPT_TYPES:
                raise refusal(
                    "unsupported_script_type",
                    f"{self._filename}:line {line}",
                    f"unsupported <script type={raw_type!r}>",
                )
            if not attrs_map.get("src"):
                self._in_script, self._script_start_line, self._script_buf = True, line, []
        elif tl == "option":
            cleaned = (attrs_map.get("value") or "").strip()
            if cleaned and re.fullmatch(r"-?[0-9]+", cleaned):
                if len(cleaned.lstrip("-")) > 18:
                    raise refusal(
                        "invalid_integer",
                        f"{self._filename}:line {line}",
                        "option value too large",
                        snippet=cleaned,
                    )
                self._in_option, self._option_val, self._option_buf = True, int(cleaned), []

    def handle_endtag(self, tag: str) -> None:
        self._count_event()
        tl = tag.lower()
        if tl in _VOID_TAGS:
            return
        if tl == "title" and self._in_title:
            cleaned_title = " ".join(html.unescape("".join(self._title_buf)).split())
            if cleaned_title and self.title_text is None:
                self.title_text = (self._title_line, cleaned_title)
            self._in_title, self._title_buf = False, []
        elif tl == "script" and self._in_script:
            self.scripts.append((self._script_start_line, "".join(self._script_buf)))
            self._in_script, self._script_buf = False, []
        elif tl in ("option", "select"):
            self._flush_option()
        if tl in ("td", "tr", "table", "body"):
            self._flush_vis()
        if tl != "option":
            for idx in range(len(self._stack) - 1, -1, -1):
                if self._stack[idx] == tl:
                    del self._stack[idx:]
                    break

    def _append_text(self, text: str) -> None:
        if self._in_option:
            self._option_buf.append(text)
        elif self._in_title:
            self._title_buf.append(text)
        elif not self._in_script:
            if not self._vis_buf:
                self._vis_line = self.getpos()[0]
            self._vis_buf.append(text)

    def handle_data(self, data: str) -> None:
        if self._in_script:
            self._script_buf.append(data)
        elif self._in_option or self._in_title or data.strip():
            self._append_text(data)

    def handle_entityref(self, name: str) -> None:
        self._append_text(f"&{name};")

    def handle_charref(self, name: str) -> None:
        self._append_text(f"&#{name};")

    def close(self) -> None:
        super().close()
        self._flush_option()
        self._flush_vis()


def _req_entry(assigns: dict[str, ParsedAssignment], name: str, filename: str) -> ParsedAssignment:
    entry = assigns.get(name)
    if entry is None:
        raise refusal("missing_required_variable", filename, f"missing required variable {name!r}")
    return entry


def req_int_var(
    assigns: dict[str, ParsedAssignment], name: str, *, filename: str, min_value: int = 0
) -> int:
    """Require an integer assignment ``>= min_value`` for ``name``."""
    entry = _req_entry(assigns, name, filename)
    val = entry.value
    if isinstance(val, bool) or not isinstance(val, int) or val < min_value:
        raise refusal(
            "invalid_variable_type",
            f"{filename}:line {entry.line}",
            f"{name!r} must be int >= {min_value}",
        )
    return val


def opt_str_var(assigns: dict[str, ParsedAssignment], name: str, *, filename: str) -> str | None:
    """Return an optional string assignment for ``name``; refuse wrong variable types."""
    if (entry := assigns.get(name)) is None:
        return None
    if not isinstance(entry.value, str):
        raise refusal(
            "invalid_variable_type", f"{filename}:line {entry.line}", f"{name!r} must be string"
        )
    return entry.value


def opt_bool_var(assigns: dict[str, ParsedAssignment], name: str, *, filename: str) -> bool | None:
    """Return an optional boolean assignment for ``name``."""
    if (entry := assigns.get(name)) is None:
        return None
    if not isinstance(entry.value, bool):
        raise refusal(
            "invalid_variable_type", f"{filename}:line {entry.line}", f"{name!r} must be boolean"
        )
    return entry.value


def req_str_array(
    assigns: dict[str, ParsedAssignment], name: str, *, filename: str
) -> tuple[list[str], int]:
    """Require an array of strings (HTML-unescaped) for ``name``."""
    entry = _req_entry(assigns, name, filename)
    if not isinstance(entry.value, list) or not all(isinstance(x, str) for x in entry.value):
        raise refusal(
            "invalid_variable_type", f"{filename}:line {entry.line}", f"{name!r} must be str Array"
        )
    return [html.unescape(str(x)) for x in entry.value], entry.line


def req_int_array(
    assigns: dict[str, ParsedAssignment], name: str, *, filename: str
) -> tuple[list[int], int]:
    """Require an array of integers (rejecting booleans) for ``name``."""
    entry = _req_entry(assigns, name, filename)
    if not isinstance(entry.value, list) or not all(
        isinstance(x, int) and not isinstance(x, bool) for x in entry.value
    ):
        raise refusal(
            "invalid_variable_type", f"{filename}:line {entry.line}", f"{name!r} must be int Array"
        )
    return [int(x) for x in entry.value], entry.line


def extract_unit_code_parts(printed_name: str) -> tuple[str, str | None]:
    """Extract ``(district_number, constituency_key)`` from trailing ``(a.b.c.d)`` if present."""
    match = _PAREN_CODE_RE.search(printed_name)
    dot_match = _DOT_CODE_RE.fullmatch(match.group(1).strip()) if match else None
    if dot_match is None:
        return "", None
    parts = dot_match.group(0).split(".")
    return dot_match.group(1), (parts[0] if len(parts) == 4 else None)


def build_groups(
    assigns: dict[str, ParsedAssignment],
    select_options: dict[int, str],
    *,
    banz: int,
    filename: str,
) -> list[tuple[int, str, list[int]]]:
    """Return ``(group_id, group_name, [0-based unit indices])`` from ``gidx``/``gdata``."""
    has_gidx, has_gdata = "gidx" in assigns, "gdata" in assigns
    if has_gidx != has_gdata:
        raise refusal(
            "incomplete_group_table",
            filename,
            "PC-Wahl file must declare both gidx and gdata together",
        )
    if not has_gidx:
        return []
    gidx, gidx_line = req_int_array(assigns, "gidx", filename=filename)
    gdata, gdata_line = req_int_array(assigns, "gdata", filename=filename)
    if len(gidx) < 2:
        return []

    name_by_gid: dict[int, str] = {}
    if "befnamen" in assigns and "befnr" in assigns:
        befnamen, _ = req_str_array(assigns, "befnamen", filename=filename)
        befnr, _ = req_int_array(assigns, "befnr", filename=filename)
        for gid, label in zip(befnr, befnamen, strict=False):
            if 0 < gid < 9000:
                name_by_gid[gid] = " ".join(label.split())
    for gid, label in select_options.items():
        if 0 < gid < 9000 and gid not in name_by_gid:
            name_by_gid[gid] = label

    groups: list[tuple[int, str, list[int]]] = []
    for gid in range(1, len(gidx)):
        start, end = gidx[gid - 1], gidx[gid]
        if start < 0 or end < start or end > len(gdata):
            raise refusal(
                "invalid_group_index",
                f"{filename}:line {gidx_line}",
                f"gidx slice [{start}:{end}] out of range for gdata (len {len(gdata)})",
            )
        members: list[int] = []
        for raw_u in gdata[start:end]:
            if raw_u < 1 or raw_u > banz:
                raise refusal(
                    "invalid_group_member",
                    f"{filename}:line {gdata_line}",
                    f"gdata member {raw_u} out of range 1..{banz}",
                )
            members.append(raw_u - 1)
        groups.append((gid, name_by_gid.get(gid, ""), members))
    return groups


def _unit_name_matches_area(unit_name: str, area_name: str) -> bool:
    norm_target, norm_unit = normalize_area_label(area_name), normalize_area_label(unit_name)
    if norm_unit == norm_target:
        return True
    if not norm_unit.startswith(norm_target + " "):
        return False
    rest = norm_unit[len(norm_target) + 1 :].strip()
    return not rest or rest.startswith(("gw wk", "wk ", "bw ", "bw", "(")) or rest[0].isdigit()


def _resolve_group_selection(
    beznamen: list[str], groups: list[tuple[int, str, list[int]]], area_name: str
) -> list[int]:
    target = normalize_area_label(area_name)
    group_matches = [m for _g, gname, m in groups if normalize_area_label(gname) == target]
    if group_matches:
        return list(dict.fromkeys(idx for members in group_matches for idx in members))
    return [idx for idx, name in enumerate(beznamen) if _unit_name_matches_area(name, area_name)]


def select_units_for_area(
    beznamen: list[str],
    groups: list[tuple[int, str, list[int]]],
    *,
    area_name: str,
    filename: str = "",
) -> list[int]:
    """Select 0-based unit indices belonging to ``area_name``; refuse ambiguous non-leading matches."""
    selected = _resolve_group_selection(beznamen, groups, area_name)
    selected_set = set(selected)
    word_pat = re.compile(rf"(?<!\w){re.escape(normalize_area_label(area_name))}(?!\w)")
    for idx, name in enumerate(beznamen):
        if idx not in selected_set and word_pat.search(normalize_area_label(name)):
            place = f"{filename}:beznamen[{idx + 1}]" if filename else f"beznamen[{idx + 1}]"
            raise refusal(
                "ambiguous_area_unit",
                place,
                f"unit {name!r} mentions area {area_name!r} outside the leading position",
            )
    return selected


def _name_matches_group_tokens(unit_name: str, group_tokens: list[str]) -> bool:
    norm_u = normalize_area_label(unit_name)
    for tok in group_tokens:
        if norm_u == tok:
            return True
        if tok.endswith(".") and len(tok[:-1].strip()) >= 4 and norm_u.startswith(tok[:-1].strip()):
            return True
    return False


def find_whole_municipality_indices(
    beznamen: list[str],
    groups: list[tuple[int, str, list[int]]],
) -> set[int]:
    """Identify 0-based unit indices representing whole municipalities on a county page."""
    whole_munis: set[int] = set()
    for _gid, gname, members in groups:
        cleaned = " ".join(gname.split())
        if not cleaned:
            continue
        m_num = _LEADING_GROUP_NUM_RE.match(cleaned)
        has_leading_num = m_num is not None
        body = m_num.group(2).strip() if m_num is not None else cleaned
        raw_tokens = [t.strip() for t in body.split(",") if t.strip()]
        muni_tokens = [
            normalize_area_label(t)
            for t in raw_tokens
            if not _WARD_TOKEN_RE.match(t) and not is_municipality_part_name(t)
        ]

        direct_matches: set[int] = set()
        has_muni_part = False
        bare_candidates: list[int] = []
        for u_idx in members:
            name = beznamen[u_idx].strip()
            if is_municipality_part_name(name):
                has_muni_part = True
                continue
            if extract_unit_code_parts(name)[0]:
                continue
            # Direct match against the group's municipality names takes precedence
            # over building-word suffixes (e.g. "Neuhaus", "Altenkrug", "Bergheim").
            if _name_matches_group_tokens(name, muni_tokens):
                direct_matches.add(u_idx)
                continue
            if is_ballot_box_name(name):
                continue
            bare_candidates.append(u_idx)

        whole_munis.update(direct_matches)
        if has_leading_num and (direct_matches or has_muni_part):
            whole_munis.update(bare_candidates)
    return whole_munis


def classify_pcwahl_unit_kind(
    printed_name: str,
    *,
    entitled: int,
    number: str,
    is_whole_municipality: bool,
    source_ref: str,
) -> tuple[UnitKind, str, ReadingNote | None]:
    """Classify one PC-Wahl unit into its contract ``UnitKind`` without guessing."""
    if entitled == 0:
        return "postal", number, None
    if is_municipality_part_name(printed_name):
        return "municipality_part", "", None
    if number:
        return "ballot_box", number, None
    if is_whole_municipality:
        return "total", "", None
    if is_ballot_box_name(printed_name):
        return "ballot_box", "", None
    note = ReadingNote(
        code="source_remark",
        message=(
            f"Unclassified unit name {printed_name!r}: neither district number, polling venue, "
            "joined-district wording nor municipality match; emitted as 'municipality_part'."
        ),
        source_ref=source_ref,
    )
    return "municipality_part", "", note


def resolve_reporting_slots(
    assigns: dict[str, ParsedAssignment],
    *,
    banz: int,
    filename: str,
    notes: list[ReadingNote],
) -> tuple[dict[int, int], int]:
    """Decode the ``erf`` reporting mask into a mapping from unit index to ``erg`` slot."""
    erf = opt_str_var(assigns, "erf", filename=filename) or ""
    if not erf:
        return {idx: idx for idx in range(banz)}, banz
    if len(erf) != banz or any(ch not in ("0", "1") for ch in erf):
        raise refusal(
            "invalid_reporting_mask",
            f"{filename}:line {assigns['erf'].line}",
            f"erf must be a {banz}-character 0/1 mask",
        )
    slot_by_unit: dict[int, int] = {}
    slot = 0
    for idx, flag in enumerate(erf):
        if flag == "1":
            slot_by_unit[idx] = slot
            slot += 1
    if slot < banz:
        notes.append(
            ReadingNote(
                code="source_remark",
                message=f"Unreported districts: {banz - slot} of {banz} units are marked unreported in erf",
                source_ref=f"{filename}:line {assigns['erf'].line}",
            )
        )
    return slot_by_unit, slot


def check_printed_turnout_shares(
    assigns: dict[str, ParsedAssignment],
    *,
    erg: list[int],
    panz: int,
    reported_count: int,
    slot_by_unit: dict[int, int],
    groups: list[tuple[int, str, list[int]]],
    filename: str,
    notes: list[ReadingNote],
) -> None:
    """Recompute printed overall (``wbges``) and group (``grwbet``) turnout shares; note any unchecked."""
    stride = panz + 2
    prozform = req_int_var(assigns, "prozform", filename=filename) if "prozform" in assigns else 0
    share_dp = 2 if prozform == 1 else 1

    def _note(msg: str, ref: str) -> None:
        notes.append(ReadingNote(code="source_remark", message=msg, source_ref=ref))

    wbges = (opt_str_var(assigns, "wbges", filename=filename) or "").strip()
    if wbges:
        wbges_ref = f"{filename}:line {assigns['wbges'].line}"
        m_share = _LEADING_SHARE_RE.match(wbges)
        if m_share is not None and reported_count > 0:
            tot_vot = sum(erg[slot * stride + panz] for slot in range(reported_count))
            tot_ent = sum(erg[slot * stride + panz + 1] for slot in range(reported_count))
            note = check_share(
                m_share.group(1),
                numerator=tot_vot,
                denominator=tot_ent,
                decimal_places=share_dp,
                label="wbges turnout",
                source_ref=wbges_ref,
            )
            if note is not None:
                notes.append(note)
        else:
            _note(f"Unchecked printed turnout share (wbges): {wbges!r}", wbges_ref)

    if "grwbet" not in assigns:
        return
    grwbet, grwbet_line = req_str_array(assigns, "grwbet", filename=filename)
    grwbet_ref = f"{filename}:line {grwbet_line}"
    if not groups:
        non_empty = [x.strip() for x in grwbet if x.strip()]
        if non_empty:
            joined = ", ".join(repr(x) for x in non_empty)
            _note(f"Unchecked group turnout shares (grwbet): {joined} (no groups)", grwbet_ref)
        return
    checked_indices: set[int] = set()
    for gid, gname, members in groups:
        if gid - 1 >= len(grwbet):
            break
        checked_indices.add(gid - 1)
        raw_gr = grwbet[gid - 1].strip()
        if not raw_gr:
            continue
        m_share = _LEADING_SHARE_RE.match(raw_gr)
        if m_share is None:
            _note(f"Unchecked group turnout share ({gname or gid}): {raw_gr!r}", grwbet_ref)
            continue
        gv = sum(erg[slot_by_unit[u] * stride + panz] for u in members if u in slot_by_unit)
        ge = sum(erg[slot_by_unit[u] * stride + panz + 1] for u in members if u in slot_by_unit)
        note = check_share(
            m_share.group(1),
            numerator=gv,
            denominator=ge,
            decimal_places=share_dp,
            label=f"group {gname or gid} turnout",
            source_ref=grwbet_ref,
        )
        if note is not None:
            notes.append(note)
    extras = [
        grwbet[i].strip()
        for i in range(len(grwbet))
        if i not in checked_indices and grwbet[i].strip()
    ]
    if extras:
        joined = ", ".join(repr(x) for x in extras)
        _note(f"Unchecked group turnout shares (grwbet): {joined} (no matching group)", grwbet_ref)
