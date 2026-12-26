"""Failing-first regression tests for Review 5 Group A: M1, M3 (PC-Wahl HTML), L1, and L5."""

from __future__ import annotations

from pathlib import Path

import pytest

from election_files import (
    ElectionFileError,
    LocalReaderLimits,
    read_election_file,
    read_html_table,
    read_pcwahl_html,
    read_pcwahl_js,
)

pytestmark = pytest.mark.unit

NEUBURG_ARS = "010990001001"


def _pcwahl_js(
    *,
    pnamen: str = 'new Array("ALP","BVP")',
    panz: str = "2",
    banz: str = "1",
    extra: str = "",
) -> str:
    return (
        'titel = "Bürgermeisterwahl 2016";\n'
        'gemeinde = "Neuburg am See";\n'
        'zw = "Endergebnis";\n'
        "vorl = false;\n"
        f"banz = {banz};\n"
        f"panz = {panz};\n"
        'beznamen = new Array("Rathaus (1.1)");\n'
        f"pnamen = {pnamen};\n"
        "erg = new Array(60, 40, 100, 200, 100, 0);\n"
        f"{extra}\n"
    )


def _html_table(*, alp_votes: str = "60", bvp_votes: str = "40", alp_td: str | None = None) -> str:
    cell = alp_td or f"<td>{alp_votes}</td>"
    return (
        "<html><body><table>"
        "<tr><td>Gemeindewahl 2008</td></tr>"
        "<tr><td></td><td>Anzahl</td></tr>"
        "<tr><td>Wahlberechtigte</td><td>200</td></tr>"
        "<tr><td>Wähler/-innen</td><td>100</td></tr>"
        "<tr><td>Gültig</td><td>100</td></tr>"
        f"<tr><td>ALP</td>{cell}</tr>"
        f"<tr><td>BVP</td><td>{bvp_votes}</td></tr>"
        "<tr><td>Gesamt</td><td>100</td></tr>"
        "</table></body></html>"
    )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"pnamen": 'new Array("ALP","BVP")\n.reverse()'},
        {"panz": "2\n+1"},
        {"banz": "2\n-1"},
        {"extra": 'eval("erg[0]=99");'},
        {"extra": 'window["erg"][0]=99;'},
    ],
)
def test_m1_js_multiline_expression_and_dynamic_eval_or_window_refused(
    tmp_path: Path, kwargs: dict[str, str]
) -> None:
    """M1: JS expression continued across a newline, eval(), or window[...] is refused."""
    p = tmp_path / "m1.js"
    p.write_text(_pcwahl_js(**kwargs), encoding="utf-8")
    with pytest.raises(ElectionFileError, match=r"\[disallowed_js_expression\].*line"):
        read_pcwahl_js(p, key=NEUBURG_ARS)


@pytest.mark.parametrize(
    ("wrap_open", "wrap_close", "script_attrs"),
    [
        ("<template>", "</template>", ""),
        ("<noscript>", "</noscript>", ""),
        ("", "", ' type="text/template"'),
        ("", "", ' type="application/json"'),
    ],
)
def test_m3_pcwahl_html_refuses_non_executing_script_containers_and_types(
    tmp_path: Path, wrap_open: str, wrap_close: str, script_attrs: str
) -> None:
    """M3: PC-Wahl HTML refuses <template>, <noscript>, and non-JavaScript <script type>."""
    doc = (
        "<html><body>"
        f"{wrap_open}<script{script_attrs}>\n{_pcwahl_js()}</script>{wrap_close}"
        "</body></html>"
    )
    p = tmp_path / "no_run.html"
    p.write_text(doc, encoding="utf-8")
    with pytest.raises(ElectionFileError, match=r"\[unsupported_(?:html_element|script_type)\]"):
        read_pcwahl_html(p, key=NEUBURG_ARS)


def test_l1_html_span_superscript_and_two_4300_digit_counts_raise_election_file_error(
    tmp_path: Path,
) -> None:
    """L1: colspan='²', 5000-digit colspan, and summing two 4300-digit counts never raise bare ValueError."""
    # 1. Unicode superscript digit in colspan
    p_sup = tmp_path / "sup_span.htm"
    p_sup.write_text(_html_table(alp_td='<td colspan="²">60</td>'), encoding="utf-8")
    with pytest.raises(ElectionFileError, match=r"\[invalid_html_span\]"):
        read_html_table(p_sup, key=NEUBURG_ARS)

    # 2. 5000-digit colspan
    p_big_span = tmp_path / "big_span.htm"
    p_big_span.write_text(
        _html_table(alp_td=f'<td colspan="{"9" * 5000}">60</td>'), encoding="utf-8"
    )
    with pytest.raises(ElectionFileError, match=r"\[invalid_html_span\]"):
        read_html_table(p_big_span, key=NEUBURG_ARS)

    # 3. Two 4300-digit vote counts whose sum exceeds 4300 digits
    huge = "9" * 4300
    p_sum = tmp_path / "huge_sum.htm"
    p_sum.write_text(_html_table(alp_votes=huge, bvp_votes=huge), encoding="utf-8")
    with pytest.raises(ElectionFileError, match=r"\[invalid_integer\]"):
        read_html_table(p_sum, key=NEUBURG_ARS)


@pytest.mark.parametrize(
    ("filename", "content_fn"),
    [
        ("oversize.js", lambda: _pcwahl_js()),
        ("oversize.html", lambda: f"<html><body><script>{_pcwahl_js()}</script></body></html>"),
        ("oversize.htm", lambda: _html_table()),
        ("oversize.dat", lambda: _html_table()),
    ],
)
def test_l5_oversized_local_file_via_dispatch_raises_file_size_limit(
    tmp_path: Path, filename: str, content_fn: object
) -> None:
    """L5: read_election_file refuses oversized JS/HTML files with [file_size_limit]."""
    assert callable(content_fn)
    body = str(content_fn()).encode("utf-8")
    p = tmp_path / filename
    p.write_bytes(body)
    with pytest.raises(ElectionFileError, match=r"\[file_size_limit\]"):
        read_election_file(
            p,
            key=NEUBURG_ARS,
            limits=LocalReaderLimits(max_file_bytes=len(body) - 1),
        )
