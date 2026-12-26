"""Static CSS colour, hiding-property, and selector evaluation for HTML tables.

Pure stdlib string/CSS helpers with guaranteed linear-time rule scanning (no
backtracking regexes over unbounded ``<style>`` content). Recognises CSS Color 4
syntax (hex 3/4/6/8, ``rgb``/``rgba`` comma & space/slash & percent,
``hsl``/``hsla``, full CSS4 named colours, ``transparent``), common layout
hiding properties, and compound/attribute/``:nth-child`` selectors. Refuses
undecidable colours or unsupported hiding selectors with
``undecidable_text_visibility``.
"""

from __future__ import annotations

import colorsys
import re
from dataclasses import dataclass

from election_files.local_common import refusal

Rgb255 = tuple[int, int, int]
Rgba255 = tuple[int, int, int, float]

_PASSTHROUGH_KEYWORDS = frozenset({"none", "inherit", "initial", "unset", "revert", "auto"})
_BG_SKIP_WORDS = frozenset(
    {
        "no-repeat",
        "repeat",
        "repeat-x",
        "repeat-y",
        "space",
        "round",
        "fixed",
        "scroll",
        "local",
        "center",
        "top",
        "bottom",
        "left",
        "right",
        "cover",
        "contain",
        "border-box",
        "padding-box",
        "content-box",
        "text",
        "none",
        "auto",
        "inherit",
        "initial",
        "unset",
        "revert",
    }
)

# Full W3C CSS Color 4 named colour table plus Excel's windowtext.
_CSS_NAMED_RAW = (
    "aliceblue:f0f8ff antiquewhite:faebd7 aqua:00ffff aquamarine:7fffd4 azure:f0ffff "
    "beige:f5f5dc bisque:ffe4c4 black:000000 blanchedalmond:ffebcd blue:0000ff "
    "blueviolet:8a2be2 brown:a52a2a burlywood:deb887 cadetblue:5f9ea0 chartreuse:7fff00 "
    "chocolate:d2691e coral:ff7f50 cornflowerblue:6495ed cornsilk:fff8dc crimson:dc143c "
    "cyan:00ffff darkblue:00008b darkcyan:008b8b darkgoldenrod:b8860b darkgray:a9a9a9 "
    "darkgreen:006400 darkgrey:a9a9a9 darkkhaki:bdb76b darkmagenta:8b008b darkolivegreen:556b2f "
    "darkorange:ff8c00 darkorchid:9932cc darkred:8b0000 darksalmon:e9967a darkseagreen:8fbc8f "
    "darkslateblue:483d8b darkslategray:2f4f4f darkslategrey:2f4f4f darkturquoise:00ced1 "
    "darkviolet:9400d3 deeppink:ff1493 deepskyblue:00bfff dimgray:696969 dimgrey:696969 "
    "dodgerblue:1e90ff firebrick:b22222 floralwhite:fffaf0 forestgreen:228b22 fuchsia:ff00ff "
    "gainsboro:dcdcdc ghostwhite:f8f8ff gold:ffd700 goldenrod:daa520 gray:808080 green:008000 "
    "greenyellow:adff2f grey:808080 honeydew:f0fff0 hotpink:ff69b4 indianred:cd5c5c "
    "indigo:4b0082 ivory:fffff0 khaki:f0e68c lavender:e6e6fa lavenderblush:fff0f5 "
    "lawngreen:7cfc00 lemonchiffon:fffacd lightblue:add8e6 lightcoral:f08080 lightcyan:e0ffff "
    "lightgoldenrodyellow:fafad2 lightgray:d3d3d3 lightgreen:90ee90 lightgrey:d3d3d3 "
    "lightpink:ffb6c1 lightsalmon:ffa07a lightseagreen:20b2aa lightskyblue:87cefa "
    "lightslategray:778899 lightslategrey:778899 lightsteelblue:b0c4de lightyellow:ffffe0 "
    "lime:00ff00 limegreen:32cd32 linen:faf0e6 magenta:ff00ff maroon:800000 "
    "mediumaquamarine:66cdaa mediumblue:0000cd mediumorchid:ba55d3 mediumpurple:9370db "
    "mediumseagreen:3cb371 mediumslateblue:7b68ee mediumspringgreen:00fa9a "
    "mediumturquoise:48d1cc mediumvioletred:c71585 midnightblue:191970 mintcream:f5fffa "
    "mistyrose:ffe4e1 moccasin:ffe4b5 navajowhite:ffdead navy:000080 oldlace:fdf5e6 "
    "olive:808000 olivedrab:6b8e23 orange:ffa500 orangered:ff4500 orchid:da70d6 "
    "palegoldenrod:eee8aa palegreen:98fb98 paleturquoise:afeeee palevioletred:db7093 "
    "papayawhip:ffefd5 peachpuff:ffdab9 peru:cd853f pink:ffc0cb plum:dda0dd powderblue:b0e0e6 "
    "purple:800080 rebeccapurple:663399 red:ff0000 rosybrown:bc8f8f royalblue:4169e1 "
    "saddlebrown:8b4513 salmon:fa8072 sandybrown:f4a460 seagreen:2e8b57 seashell:fff5ee "
    "sienna:a0522d silver:c0c0c0 skyblue:87ceeb slateblue:6a5acd slategray:708090 "
    "slategrey:708090 snow:fffafa springgreen:00ff7f steelblue:4682b4 tan:d2b48c teal:008080 "
    "thistle:d8bfd8 tomato:ff6347 turquoise:40e0d0 violet:ee82ee wheat:f5deb3 white:ffffff "
    "whitesmoke:f5f5f5 windowtext:000000 yellow:ffff00 yellowgreen:9acd32"
)
_CSS_NAMED_HEX: dict[str, str] = {
    k: v for pair in _CSS_NAMED_RAW.split() for k, v in (pair.split(":"),)
}

_HEX_RE = re.compile(r"^#([0-9a-f]{3}|[0-9a-f]{4}|[0-9a-f]{6}|[0-9a-f]{8})$", re.IGNORECASE)
_FUNC_RE = re.compile(r"^(rgba?|hsla?)\(([^()]+)\)$", re.IGNORECASE)
_LENGTH_OR_PCT_RE = re.compile(
    r"^[+-]?\d*(?:\.\d+)?(?:px|pt|em|rem|%|cm|mm|in|vh|vw)?$", re.IGNORECASE
)
_STRUCTURAL_HIDE_RE = re.compile(
    r"(?:display\s*:\s*none\b|"
    r"visibility\s*:\s*(?:hidden|collapse)\b|"
    r"opacity\s*:\s*0(?:\.0+)?%?(?:\s*;|\s*$)|"
    r"font-size\s*:\s*0(?:\.0+)?(?:px|pt|em|rem|%)?(?:\s*;|\s*$)|"
    r"(?<![a-z-])font\s*:\s*0(?:\.0+)?(?:px|pt|em|rem|%)?(?:\s*/\s*0(?:\.0+)?(?:px|pt|em|rem|%)?)?(?:\s|;|$)|"
    r"text-indent\s*:\s*-\d{3,}|"
    r"(?<![a-z-])(?:left|top|margin-left|margin-top)\s*:\s*-\d{3,}|"
    r"clip-path\s*:\s*(?:inset\(\s*(?:50|100)%|circle\(\s*0|polygon\(\s*0)|"
    r"clip\s*:\s*rect\(\s*0(?:px)?[\s,]+0(?:px)?[\s,]+0(?:px)?[\s,]+0(?:px)?\s*\)|"
    r"transform\s*:\s*[^;]*\bscale(?:x|y|3d)?\(\s*0(?:\.0+)?(?:\s*,\s*0(?:\.0+)?)?\s*\))",
    re.IGNORECASE,
)
_ZERO_BOX_RE = re.compile(
    r"(?:^|;)\s*(?:max-)?(?:height|width)\s*:\s*0(?:\.0+)?(?:px|pt|em|rem|%)?(?:\s*;|\s*$)",
    re.IGNORECASE,
)
_OVERFLOW_HIDDEN_RE = re.compile(r"overflow(?:-[xy])?\s*:\s*(?:hidden|clip)\b", re.IGNORECASE)
_COLOR_DECL_RE = re.compile(r"(?<![a-z-])color\s*:\s*([^;]+)", re.IGNORECASE)
_BG_DECL_RE = re.compile(r"background(?:-color)?\s*:\s*([^;]+)", re.IGNORECASE)
_IMPORT_RE = re.compile(r"@import\b", re.IGNORECASE)
_ATTR_SEL_RE = re.compile(r"^\[([a-zA-Z0-9_-]+)(?:\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\]]+)))?\]")
_NTH_RE = re.compile(r"^(?:(odd)|(even)|([+-]?\d+)n(?:\s*([+-]\s*\d+))?|(\d+))$", re.IGNORECASE)


def _clamp255(val: float) -> int:
    return max(0, min(255, round(val)))


def _parse_alpha(raw: str) -> float | None:
    s = raw.strip()
    try:
        if s.endswith("%"):
            return max(0.0, min(1.0, float(s[:-1]) / 100.0))
        return max(0.0, min(1.0, float(s)))
    except ValueError:
        return None


def _parse_rgb_channel(raw: str) -> int | None:
    s = raw.strip()
    try:
        if s.endswith("%"):
            return _clamp255(float(s[:-1]) * 2.55)
        return _clamp255(float(s))
    except ValueError:
        return None


def _parse_func_color(name: str, args_str: str) -> Rgba255 | None:
    """Parse ``rgb(...)``, ``rgba(...)``, ``hsl(...)``, ``hsla(...)`` in comma or space/slash form."""
    alpha = 1.0
    body = args_str.strip()
    if "/" in body:
        left, _, right = body.partition("/")
        parsed_a = _parse_alpha(right)
        if parsed_a is None:
            return None
        alpha = parsed_a
        parts = [p for p in re.split(r"[\s,]+", left.strip()) if p]
    elif "," in body:
        parts = [p.strip() for p in body.split(",")]
        if len(parts) == 4:
            parsed_a = _parse_alpha(parts[3])
            if parsed_a is None:
                return None
            alpha = parsed_a
            parts = parts[:3]
    else:
        parts = body.split()
    if len(parts) != 3:
        return None
    if name in ("rgb", "rgba"):
        ch = [_parse_rgb_channel(p) for p in parts]
        if any(v is None for v in ch):
            return None
        return (ch[0] or 0, ch[1] or 0, ch[2] or 0, alpha)
    # hsl / hsla
    h_str = parts[0].strip().lower()
    try:
        if h_str.endswith("deg"):
            hue = float(h_str[:-3]) / 360.0
        elif h_str.endswith("turn"):
            hue = float(h_str[:-4])
        elif h_str.endswith("rad"):
            hue = float(h_str[:-3]) / 6.283185307179586
        else:
            hue = float(h_str) / 360.0
        sat = float(parts[1].rstrip("%")) / 100.0
        lit = float(parts[2].rstrip("%")) / 100.0
    except ValueError:
        return None
    r, g, b = colorsys.hls_to_rgb(hue % 1.0, max(0.0, min(1.0, lit)), max(0.0, min(1.0, sat)))
    return (_clamp255(r * 255.0), _clamp255(g * 255.0), _clamp255(b * 255.0), alpha)


def _parse_single_color_token(token: str) -> Rgba255 | None:
    low = token.strip().lower()
    if low == "transparent":
        return (0, 0, 0, 0.0)
    if low in _CSS_NAMED_HEX:
        h = _CSS_NAMED_HEX[low]
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 1.0)
    mh = _HEX_RE.fullmatch(low)
    if mh is not None:
        h = mh.group(1)
        if len(h) == 3:
            return (int(h[0] * 2, 16), int(h[1] * 2, 16), int(h[2] * 2, 16), 1.0)
        if len(h) == 4:
            return (
                int(h[0] * 2, 16),
                int(h[1] * 2, 16),
                int(h[2] * 2, 16),
                int(h[3] * 2, 16) / 255.0,
            )
        if len(h) == 6:
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 1.0)
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), int(h[6:8], 16) / 255.0)
    mf = _FUNC_RE.fullmatch(low)
    if mf is not None:
        return _parse_func_color(mf.group(1).lower(), mf.group(2))
    return None


def _split_css_tokens(value: str) -> list[str]:
    """Split a CSS property value on whitespace outside parentheses."""
    tokens, buf, depth = [], [], 0
    for ch in value:
        if ch in "()":
            depth = depth + 1 if ch == "(" else max(0, depth - 1)
            buf.append(ch)
        elif ch.isspace() and depth == 0:
            if buf:
                tokens.append("".join(buf))
                buf = []
        else:
            buf.append(ch)
    if buf:
        tokens.append("".join(buf))
    return tokens


def parse_css_color(
    raw: str | None,
    *,
    is_background: bool = False,
) -> tuple[Rgba255 | None, bool]:
    """Parse a CSS/HTML colour declaration into ``(rgba_or_none, decidable)``.

    Returns ``(None, True)`` for absent/inherited/passthrough keywords,
    ``(rgba, True)`` for a recognised colour (including ``transparent`` with
    alpha ``0.0``), and ``(None, False)`` for an unrecognised colour value.
    """
    if not raw:
        return None, True
    cleaned = raw.strip().split("!")[0].strip()
    if not cleaned:
        return None, True
    low = cleaned.lower()
    if low in _PASSTHROUGH_KEYWORDS or low == "currentcolor":
        return None, True
    direct = _parse_single_color_token(cleaned)
    if direct is not None:
        return direct, True
    if is_background:
        found: Rgba255 | None = None
        unknown_color_func = False
        for tok in _split_css_tokens(cleaned):
            tl = tok.lower()
            if tl in _BG_SKIP_WORDS or tl.startswith("url(") or _LENGTH_OR_PCT_RE.fullmatch(tl):
                continue
            parsed = _parse_single_color_token(tok)
            if parsed is not None:
                found = parsed
            elif "(" in tl or tl.isalpha():
                unknown_color_func = True
        if found is not None:
            return found, True
        return (None, False) if unknown_color_func else (None, True)
    return None, False


def blend_over_bg(fg: Rgba255, bg: Rgb255) -> Rgb255:
    """Alpha-composite ``fg`` over opaque ``bg``."""
    a = fg[3]
    return (
        _clamp255(fg[0] * a + bg[0] * (1.0 - a)),
        _clamp255(fg[1] * a + bg[1] * (1.0 - a)),
        _clamp255(fg[2] * a + bg[2] * (1.0 - a)),
    )


def parse_style_decl(
    css_body: str,
    *,
    filename: str,
    line: int,
) -> tuple[bool, Rgba255 | None, Rgba255 | None]:
    """Extract ``(structural_hide, ink_rgba, bg_rgba)`` from a CSS declaration body."""
    struct_hide = bool(_STRUCTURAL_HIDE_RE.search(css_body)) or bool(
        _ZERO_BOX_RE.search(css_body) and _OVERFLOW_HIDDEN_RE.search(css_body)
    )
    ink: Rgba255 | None = None
    for m in _COLOR_DECL_RE.finditer(css_body):
        raw_val = m.group(1)
        parsed, decidable = parse_css_color(raw_val, is_background=False)
        if not decidable:
            raise refusal(
                "undecidable_text_visibility",
                f"{filename}:line {line}",
                f"unsupported CSS colour value {raw_val.strip()!r}",
            )
        if parsed is not None:
            ink = parsed
            if parsed[3] <= 0.02:
                struct_hide = True
    bg: Rgba255 | None = None
    for m in _BG_DECL_RE.finditer(css_body):
        raw_val = m.group(1)
        parsed, decidable = parse_css_color(raw_val, is_background=True)
        if not decidable:
            raise refusal(
                "undecidable_text_visibility",
                f"{filename}:line {line}",
                f"unsupported CSS background value {raw_val.strip()!r}",
            )
        if parsed is not None and parsed[3] > 0.02:
            bg = parsed
    return struct_hide, ink, bg


@dataclass(frozen=True)
class SimpleSelector:
    """Parsed compound CSS selector (tag, #id, .classes, [attrs], :nth-child)."""

    tag: str | None
    elem_id: str | None
    classes: frozenset[str]
    attrs: tuple[tuple[str, str | None], ...]
    nth_child: tuple[int, int] | None  # (step, offset) for an+b


@dataclass(frozen=True)
class CssRule:
    """Static CSS rule affecting structural hiding or ink/background colour."""

    chain: tuple[tuple[SimpleSelector, bool], ...]  # (selector, direct_child_from_prev)
    structural_hide: bool
    ink_rgba: Rgba255 | None
    bg_rgba: Rgba255 | None


def _parse_nth_expr(expr: str) -> tuple[int, int] | None:
    m = _NTH_RE.fullmatch(expr.strip())
    if m is None:
        return None
    if m.group(1):
        return (2, 1)
    if m.group(2):
        return (2, 0)
    if m.group(5):
        return (0, int(m.group(5)))
    a = int(m.group(3))
    b = int(m.group(4).replace(" ", "")) if m.group(4) else 0
    return (a, b)


def _read_ident(s: str, start: int) -> int:
    j = start
    while j < len(s) and (s[j].isalnum() or s[j] in "-_"):
        j += 1
    return j


def _parse_simple_selector(raw: str) -> SimpleSelector | None:
    s = raw.strip()
    if not s:
        return None
    tag: str | None = None
    elem_id: str | None = None
    classes: list[str] = []
    attrs: list[tuple[str, str | None]] = []
    nth_child: tuple[int, int] | None = None

    i, n = 0, len(s)
    if s[0] == "*":
        i = 1
    elif s[0].isalpha():
        i = _read_ident(s, 0)
        tag = s[:i].lower()

    while i < n:
        ch = s[i]
        if ch in (".", "#"):
            j = _read_ident(s, i + 1)
            if j == i + 1:
                return None
            if ch == ".":
                classes.append(s[i + 1 : j])
            else:
                elem_id = s[i + 1 : j]
            i = j
        elif ch == "[":
            ma = _ATTR_SEL_RE.match(s[i:])
            if ma is None:
                return None
            val = (
                ma.group(2)
                if ma.group(2) is not None
                else (ma.group(3) if ma.group(3) is not None else ma.group(4))
            )
            attrs.append((ma.group(1).lower(), val.strip() if val is not None else None))
            i += ma.end()
        elif ch == ":":
            rest = s[i:].lower()
            if rest.startswith(":first-child"):
                nth_child = (0, 1)
                i += len(":first-child")
            elif rest.startswith(":nth-child("):
                close = s.find(")", i)
                parsed_nth = _parse_nth_expr(s[i + 11 : close]) if close >= 0 else None
                if parsed_nth is None:
                    return None
                nth_child = parsed_nth
                i = close + 1
            else:
                return None
        else:
            return None
    return SimpleSelector(tag, elem_id, frozenset(classes), tuple(attrs), nth_child)


def _parse_selector_chain(raw_sel: str) -> tuple[tuple[SimpleSelector, bool], ...] | None:
    """Parse a descendant/child selector chain or return ``None`` if unsupported."""
    s = raw_sel.strip()
    if not s or any(op in s for op in ("+", "~")):
        return None
    parts, buf, dp, db = [], [], 0, 0
    for ch in s:
        if ch in "()":
            dp = dp + 1 if ch == "(" else max(0, dp - 1)
            buf.append(ch)
        elif ch in "[]":
            db = db + 1 if ch == "[" else max(0, db - 1)
            buf.append(ch)
        elif dp == 0 and db == 0 and (ch == ">" or ch.isspace()):
            if buf:
                parts.append("".join(buf))
                buf = []
            if ch == ">":
                parts.append(">")
        else:
            buf.append(ch)
    if buf:
        parts.append("".join(buf))
    chain: list[tuple[SimpleSelector, bool]] = []
    direct = False
    for tok in parts:
        if tok == ">":
            if not chain or direct:
                return None
            direct = True
            continue
        parsed = _parse_simple_selector(tok)
        if parsed is None:
            return None
        chain.append((parsed, direct))
        direct = False
    return tuple(chain) if chain and not direct else None


def _strip_css_comments(css_text: str) -> str:
    """Remove ``/* ... */`` comments in guaranteed linear time."""
    out: list[str] = []
    pos = 0
    n = len(css_text)
    while pos < n:
        start = css_text.find("/*", pos)
        if start < 0:
            out.append(css_text[pos:])
            break
        out.append(css_text[pos:start])
        end = css_text.find("*/", start + 2)
        if end < 0:
            break
        pos = end + 2
    return "".join(out)


def _strip_media_print_blocks(css_text: str) -> str:
    """Remove ``@media print { ... }`` blocks in linear time."""
    out: list[str] = []
    i = 0
    n = len(css_text)
    pat = re.compile(r"@media\b[^{]*", re.IGNORECASE)
    while i < n:
        m = pat.search(css_text, i)
        if m is None:
            out.append(css_text[i:])
            break
        out.append(css_text[i : m.start()])
        header = m.group(0).lower()
        brace = m.end()
        if brace < n and css_text[brace] == "{" and "print" in header and "screen" not in header:
            depth = 1
            j = brace + 1
            while j < n and depth > 0:
                if css_text[j] == "{":
                    depth += 1
                elif css_text[j] == "}":
                    depth -= 1
                j += 1
            i = j
        else:
            out.append(m.group(0))
            i = brace
    return "".join(out)


def extract_css_rules(
    css_text: str,
    *,
    filename: str,
    line: int,
) -> tuple[list[CssRule], bool]:
    """Parse static screen-applicable CSS rules in O(N) time; return ``(rules, has_import)``."""
    cleaned = _strip_css_comments(css_text).replace("<!--", "").replace("-->", "")
    has_import = _IMPORT_RE.search(cleaned) is not None
    cleaned = _strip_media_print_blocks(cleaned)
    rules: list[CssRule] = []
    pos = 0
    n = len(cleaned)
    while pos < n:
        open_b = cleaned.find("{", pos)
        if open_b < 0:
            break
        close_b = cleaned.find("}", open_b + 1)
        if close_b < 0:
            break
        raw_sels = cleaned[pos:open_b].strip()
        body = cleaned[open_b + 1 : close_b]
        pos = close_b + 1
        if not raw_sels or "@" in raw_sels:
            continue
        struct_hide, ink, bg = parse_style_decl(body, filename=filename, line=line)
        if not struct_hide and ink is None and bg is None:
            continue
        for sel in raw_sels.split(","):
            sel_s = sel.strip()
            if not sel_s:
                continue
            chain = _parse_selector_chain(sel_s)
            if chain is None:
                raise refusal(
                    "undecidable_text_visibility",
                    f"{filename}:line {line}",
                    f"unsupported CSS selector {sel_s!r} affects text visibility",
                )
            rules.append(CssRule(chain, struct_hide, ink, bg))
    return rules, has_import


def matches_simple_selector(
    sel: SimpleSelector,
    *,
    tag: str,
    elem_id: str,
    classes: frozenset[str],
    attrs: dict[str, str | None],
    child_index: int,
) -> bool:
    """Return True when an element matches a parsed ``SimpleSelector``."""
    if sel.tag is not None and sel.tag != tag:
        return False
    if sel.elem_id is not None and sel.elem_id != elem_id:
        return False
    if sel.classes and not sel.classes.issubset(classes):
        return False
    for attr_name, expected in sel.attrs:
        if attr_name not in attrs:
            return False
        if expected is not None and (attrs.get(attr_name) or "") != expected:
            return False
    if sel.nth_child is not None:
        step, offset = sel.nth_child
        if step == 0:
            if child_index != offset:
                return False
        else:
            diff = child_index - offset
            if diff * step < 0 or diff % step != 0:
                return False
    return True
