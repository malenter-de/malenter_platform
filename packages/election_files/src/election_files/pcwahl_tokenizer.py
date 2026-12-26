"""Strict literal-only tokenizer and assignment parser for PC-Wahl JavaScript data.

No JavaScript is ever executed. In every assignment to a variable needed by the
reader, only numbers, strings, ``true``/``false``, and ``new Array(...)`` of
those literals are accepted; any function call, operator, identifier reference,
or nested expression is refused immediately by variable name and 1-based line
number.
"""

from __future__ import annotations

from dataclasses import dataclass

from election_files.local_common import DEFAULT_LOCAL_LIMITS, LocalReaderLimits, refusal

ScalarValue = int | float | str | bool
ArrayValue = list[ScalarValue]
AssignedValue = ScalarValue | ArrayValue

NEEDED_PCWAHL_VARS: frozenset[str] = frozenset(
    {
        "vorl",
        "titel",
        "zwtitel",
        "gemeinde",
        "ez",
        "zw",
        "origzw",
        "zusatz",
        "about",
        "btitel",
        "bpl",
        "bpl2",
        "banz",
        "bsoll",
        "panz",
        "zwpanz",
        "beznamen",
        "pnamen",
        "zwpnamen",
        "erg",
        "zwerg",
        "erf",
        "mitsitz",
        "sitze",
        "granz",
        "gidx",
        "gdata",
        "gln",
        "befnamen",
        "befnr",
        "grmenidx",
        "wbges",
        "grwbet",
        "prozform",
    }
)

_SIMPLE_ESCAPES: dict[str, str] = {
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "\\": "\\",
    "'": "'",
    '"': '"',
    "/": "/",
}


@dataclass(frozen=True)
class JsToken:
    """One lexical token produced by :func:`tokenize_js`."""

    kind: str  # "ID", "STR", "NUM", "BOOL", "SYM"
    value: ScalarValue
    line: int
    raw: str


@dataclass(frozen=True)
class ParsedAssignment:
    """One parsed assignment to a needed PC-Wahl variable."""

    name: str
    value: AssignedValue
    line: int


def _decode_js_string(
    text: str,
    start: int,
    *,
    line: int,
    filename: str,
) -> tuple[str, int, int]:
    quote = text[start]
    i = start + 1
    n = len(text)
    buf: list[str] = []
    cur_line = line
    while i < n:
        ch = text[i]
        if ch == quote:
            return "".join(buf), i + 1, cur_line
        if ch == "\n":
            raise refusal(
                "unterminated_string",
                f"{filename}:line {cur_line}",
                "unterminated JavaScript string literal",
                snippet=text[start:i],
            )
        if ch == "\\" and i + 1 < n:
            nxt = text[i + 1]
            if nxt == "u" and i + 6 <= n:
                hex_part = text[i + 2 : i + 6]
                try:
                    code = int(hex_part, 16)
                except ValueError as exc:
                    raise refusal(
                        "invalid_string_escape",
                        f"{filename}:line {cur_line}",
                        "invalid \\uXXXX escape in string literal",
                        snippet=text[i : i + 6],
                    ) from exc
                if 0xD800 <= code <= 0xDBFF:
                    if i + 12 <= n and text[i + 6 : i + 8] == "\\u":
                        try:
                            low = int(text[i + 8 : i + 12], 16)
                        except ValueError:
                            low = 0
                        if 0xDC00 <= low <= 0xDFFF:
                            scalar = 0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00)
                            buf.append(chr(scalar))
                            i += 12
                            continue
                    raise refusal(
                        "invalid_string_escape",
                        f"{filename}:line {cur_line}",
                        "unpaired UTF-16 high surrogate escape in string literal",
                        snippet=text[i : i + 6],
                    )
                if 0xDC00 <= code <= 0xDFFF:
                    raise refusal(
                        "invalid_string_escape",
                        f"{filename}:line {cur_line}",
                        "unpaired UTF-16 low surrogate escape in string literal",
                        snippet=text[i : i + 6],
                    )
                buf.append(chr(code))
                i += 6
                continue
            if nxt == "x" and i + 4 <= n:
                hex_part = text[i + 2 : i + 4]
                try:
                    buf.append(chr(int(hex_part, 16)))
                except ValueError as exc:
                    raise refusal(
                        "invalid_string_escape",
                        f"{filename}:line {cur_line}",
                        "invalid \\xXX escape in string literal",
                        snippet=text[i : i + 4],
                    ) from exc
                i += 4
                continue
            buf.append(_SIMPLE_ESCAPES.get(nxt, nxt))
            if nxt == "\n":
                cur_line += 1
            i += 2
            continue
        buf.append(ch)
        i += 1
    raise refusal(
        "unterminated_string",
        f"{filename}:line {line}",
        "unterminated JavaScript string literal at end of input",
        snippet=text[start : start + 80],
    )


def tokenize_js(
    text: str,
    *,
    filename: str,
    line_offset: int = 0,
    limits: LocalReaderLimits = DEFAULT_LOCAL_LIMITS,
) -> list[JsToken]:
    """Tokenize PC-Wahl JavaScript text while enforcing token and nesting limits."""
    tokens: list[JsToken] = []
    i = 0
    n = len(text)
    line = 1 + line_offset
    nesting = 0

    def _emit(tok: JsToken) -> None:
        if len(tokens) >= limits.max_tokens:
            raise refusal(
                "token_limit",
                f"{filename}:line {tok.line}",
                f"JavaScript token count exceeds limit {limits.max_tokens}",
                snippet=tok.raw,
            )
        tokens.append(tok)

    while i < n:
        ch = text[i]
        if ch in " \t\f\v":
            i += 1
            continue
        if ch == "\r":
            line += 1
            i += 2 if i + 1 < n and text[i + 1] == "\n" else 1
            continue
        if ch in "\n\u2028\u2029":
            line += 1
            i += 1
            continue
        # Single-line comments and legacy HTML script comment wrappers (<!-- / -->).
        if text.startswith("//", i) or text.startswith("<!--", i) or text.startswith("-->", i):
            while i < n and text[i] not in "\n\r\u2028\u2029":
                i += 1
            continue
        if text.startswith("/*", i):
            end = text.find("*/", i + 2)
            if end < 0:
                raise refusal(
                    "unterminated_comment",
                    f"{filename}:line {line}",
                    "unterminated block comment",
                    snippet=text[i : i + 80],
                )
            line += text.count("\n", i, end + 2)
            i = end + 2
            continue
        if ch in ("'", '"'):
            val, next_i, next_line = _decode_js_string(text, i, line=line, filename=filename)
            _emit(JsToken("STR", val, line, text[i:next_i]))
            i = next_i
            line = next_line
            continue
        if "0" <= ch <= "9":
            j = i + 1
            has_dot = False
            while j < n and (("0" <= text[j] <= "9") or (text[j] == "." and not has_dot)):
                if text[j] == ".":
                    has_dot = True
                j += 1
            raw = text[i:j]
            if len(raw) > 1 and raw[0] == "0" and raw[1] != ".":
                raise refusal(
                    "invalid_number",
                    f"{filename}:line {line}",
                    "leading-zero numeric literal is ambiguous in JavaScript",
                    snippet=raw,
                )
            if not has_dot and len(raw) > 100:
                raise refusal(
                    "invalid_number",
                    f"{filename}:line {line}",
                    "integer literal exceeds maximum supported digit length",
                    snippet=raw,
                )
            try:
                num_val: int | float = float(raw) if has_dot else int(raw)
            except ValueError as exc:
                raise refusal(
                    "invalid_number",
                    f"{filename}:line {line}",
                    "numeric literal cannot be parsed",
                    snippet=raw,
                ) from exc
            _emit(JsToken("NUM", num_val, line, raw))
            i = j
            continue
        if ch.isalpha() or ch in "_$":
            j = i + 1
            while j < n and (text[j].isalnum() or text[j] in "_$"):
                j += 1
            word = text[i:j]
            if word == "true":
                _emit(JsToken("BOOL", True, line, word))
            elif word == "false":
                _emit(JsToken("BOOL", False, line, word))
            else:
                _emit(JsToken("ID", word, line, word))
            i = j
            continue
        if ch in "([{":
            nesting += 1
            if nesting > limits.max_nesting:
                raise refusal(
                    "nesting_limit",
                    f"{filename}:line {line}",
                    f"JavaScript nesting depth {nesting} exceeds limit {limits.max_nesting}",
                    snippet=text[i : i + 40],
                )
        elif ch in ")]}":
            nesting = max(0, nesting - 1)
        _emit(JsToken("SYM", ch, line, ch))
        i += 1
    return tokens


def _parse_scalar(
    tokens: list[JsToken],
    pos: int,
    *,
    var_name: str,
    filename: str,
) -> tuple[ScalarValue, int]:
    if pos >= len(tokens):
        line = tokens[-1].line if tokens else 1
        raise refusal(
            "disallowed_js_expression",
            f"{filename}:line {line}",
            f"unexpected end of input in assignment to {var_name!r}",
        )
    tok = tokens[pos]
    if tok.kind in ("NUM", "STR", "BOOL"):
        return tok.value, pos + 1
    if tok.kind == "SYM" and tok.value == "-" and pos + 1 < len(tokens):
        nxt = tokens[pos + 1]
        if (
            nxt.kind == "NUM"
            and not isinstance(nxt.value, bool)
            and isinstance(nxt.value, (int, float))
        ):
            return -nxt.value, pos + 2
    raise refusal(
        "disallowed_js_expression",
        f"{filename}:line {tok.line}",
        f"disallowed expression in assignment to {var_name!r}: expected number, string, or boolean literal",
        snippet=tok.raw,
    )


def _parse_needed_rhs(
    tokens: list[JsToken],
    pos: int,
    *,
    var_name: str,
    filename: str,
) -> tuple[AssignedValue, int]:
    if pos >= len(tokens):
        line = tokens[-1].line if tokens else 1
        raise refusal(
            "disallowed_js_expression",
            f"{filename}:line {line}",
            f"missing value in assignment to {var_name!r}",
        )
    tok = tokens[pos]
    if (
        tok.kind == "ID"
        and tok.value == "new"
        and pos + 2 < len(tokens)
        and tokens[pos + 1].kind == "ID"
        and tokens[pos + 1].value == "Array"
        and tokens[pos + 2].kind == "SYM"
        and tokens[pos + 2].value == "("
    ):
        idx = pos + 3
        items: list[ScalarValue] = []
        if idx < len(tokens) and tokens[idx].kind == "SYM" and tokens[idx].value == ")":
            return items, idx + 1
        while idx < len(tokens):
            val, idx = _parse_scalar(tokens, idx, var_name=var_name, filename=filename)
            items.append(val)
            if idx >= len(tokens):
                break
            sep = tokens[idx]
            if sep.kind == "SYM" and sep.value == ",":
                idx += 1
                continue
            if sep.kind == "SYM" and sep.value == ")":
                if (
                    len(items) == 1
                    and isinstance(items[0], (int, float))
                    and not isinstance(items[0], bool)
                ):
                    if items[0] == 0:
                        return [], idx + 1
                    raise refusal(
                        "ambiguous_array_constructor",
                        f"{filename}:line {tok.line}",
                        f"new Array({items[0]}) allocates empty slots in JavaScript for {var_name!r}",
                    )
                return items, idx + 1
            raise refusal(
                "disallowed_js_expression",
                f"{filename}:line {sep.line}",
                f"disallowed token inside new Array(...) for {var_name!r}",
                snippet=sep.raw,
            )
        raise refusal(
            "disallowed_js_expression",
            f"{filename}:line {tok.line}",
            f"unterminated new Array(...) in assignment to {var_name!r}",
        )
    return _parse_scalar(tokens, pos, var_name=var_name, filename=filename)


def _skip_non_needed_rhs(
    tokens: list[JsToken],
    pos: int,
    *,
    in_var_decl: bool,
    needed_vars: frozenset[str],
    filename: str,
) -> int:
    depth = 0
    n = len(tokens)
    while pos < n:
        tok = tokens[pos]
        if tok.kind == "ID" and tok.value in needed_vars:
            raise refusal(
                "disallowed_js_expression",
                f"{filename}:line {tok.line}",
                f"disallowed reference or mutation of needed variable {tok.value!r}",
                snippet=tok.raw,
            )
        if tok.kind == "SYM" and tok.value in ("(", "[", "{"):
            depth += 1
        elif tok.kind == "SYM" and tok.value in (")", "]", "}"):
            depth = max(0, depth - 1)
        elif depth == 0:
            if tok.kind == "SYM" and tok.value == ";":
                return pos + 1
            if in_var_decl and tok.kind == "SYM" and tok.value == ",":
                return pos + 1
            if (
                pos > 0
                and tok.line > tokens[pos - 1].line
                and tok.kind == "ID"
                and (
                    tok.value == "var"
                    or (
                        pos + 1 < n
                        and tokens[pos + 1].kind == "SYM"
                        and tokens[pos + 1].value == "="
                    )
                )
            ):
                return pos
        pos += 1
    return pos


def parse_pcwahl_assignments(
    tokens: list[JsToken],
    *,
    filename: str,
    needed_vars: frozenset[str] = NEEDED_PCWAHL_VARS,
) -> dict[str, ParsedAssignment]:
    """Extract literal/array assignments for ``needed_vars``, refusing disallowed expressions."""
    _globals = {"window", "self", "top", "parent", "globalThis", "this"}
    for idx, tok in enumerate(tokens):
        nxt = tokens[idx + 1] if idx + 1 < len(tokens) else None
        if tok.kind == "ID" and nxt is not None:
            if tok.value in {"eval", "Function"} and nxt.kind == "SYM" and nxt.value == "(":
                raise refusal(
                    "disallowed_js_expression",
                    f"{filename}:line {tok.line}",
                    f"disallowed dynamic script call {tok.value!r}",
                    snippet=tok.raw,
                )
            if tok.value in _globals and nxt.kind == "SYM" and nxt.value == "[":
                raise refusal(
                    "disallowed_js_expression",
                    f"{filename}:line {tok.line}",
                    f"disallowed bracket access on {tok.value!r}",
                    snippet=tok.raw,
                )
        if (
            tok.kind == "SYM"
            and tok.value == "="
            and nxt is not None
            and nxt.kind == "ID"
            and nxt.value in _globals
        ):
            after_g = tokens[idx + 2] if idx + 2 < len(tokens) else None
            if after_g is None or not (after_g.kind == "SYM" and after_g.value == "."):
                raise refusal(
                    "disallowed_js_expression",
                    f"{filename}:line {nxt.line}",
                    f"disallowed global object alias {nxt.value!r}",
                    snippet=nxt.raw,
                )
        if (
            tok.kind == "SYM"
            and tok.value == "]"
            and nxt is not None
            and nxt.kind == "SYM"
            and nxt.value == "="
        ):
            target_id = next(
                (
                    str(tokens[k].value)
                    for k in range(idx - 1, max(-1, idx - 6), -1)
                    if tokens[k].kind == "ID"
                ),
                "",
            )
            detail = (
                f"disallowed indexed bracket assignment to {target_id!r}"
                if target_id
                else "disallowed indexed bracket assignment in script"
            )
            raise refusal(
                "disallowed_js_expression",
                f"{filename}:line {tok.line}",
                detail,
                snippet="]=",
            )

    parsed: dict[str, ParsedAssignment] = {}
    i = 0
    n = len(tokens)
    in_var_decl = False

    while i < n:
        tok = tokens[i]
        if tok.kind == "SYM" and tok.value == ";":
            in_var_decl = False
            i += 1
            continue
        if tok.kind == "ID" and tok.value == "var":
            in_var_decl = True
            i += 1
            continue
        if (
            tok.kind == "ID"
            and i + 1 < n
            and tokens[i + 1].kind == "SYM"
            and tokens[i + 1].value == "="
        ):
            var_name = str(tok.value)
            var_line = tok.line
            if var_name in needed_vars:
                value, next_i = _parse_needed_rhs(
                    tokens, i + 2, var_name=var_name, filename=filename
                )
                prev_line = tokens[next_i - 1].line
                if next_i < n:
                    after = tokens[next_i]
                    if after.kind == "SYM" and after.value == ";":
                        in_var_decl = False
                        next_i += 1
                    elif in_var_decl and after.kind == "SYM" and after.value == ",":
                        next_i += 1
                    elif (
                        after.line > prev_line
                        and after.kind == "ID"
                        and after.value not in {"in", "instanceof"}
                    ):
                        in_var_decl = False
                    else:
                        raise refusal(
                            "disallowed_js_expression",
                            f"{filename}:line {after.line}",
                            f"disallowed trailing token in assignment to {var_name!r}",
                            snippet=after.raw,
                        )
                existing = parsed.get(var_name)
                if existing is not None and existing.value != value:
                    raise refusal(
                        "duplicate_js_assignment",
                        f"{filename}:line {var_line}",
                        f"conflicting re-assignment to {var_name!r} (previously at line {existing.line})",
                    )
                parsed[var_name] = ParsedAssignment(var_name, value, var_line)
                i = next_i
                continue
            i = _skip_non_needed_rhs(
                tokens, i + 2, in_var_decl=in_var_decl, needed_vars=needed_vars, filename=filename
            )
            if i > 0 and tokens[i - 1].kind == "SYM" and tokens[i - 1].value == ";":
                in_var_decl = False
            continue
        if tok.kind == "ID" and tok.value in needed_vars:
            raise refusal(
                "disallowed_js_expression",
                f"{filename}:line {tok.line}",
                f"disallowed mutation or expression on needed variable {tok.value!r}",
                snippet=tok.raw,
            )
        in_var_decl = False
        i = _skip_non_needed_rhs(
            tokens, i + 1, in_var_decl=False, needed_vars=needed_vars, filename=filename
        )

    return parsed
