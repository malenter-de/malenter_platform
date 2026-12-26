"""Unit tests for decisions-2 M1, M2, L5 and L9 (HTML strict allowlist & caps).

Every construct outside what the eight archived real files use must be refused
with ``[unsupported_style]`` naming the construct/property and line number,
never silently skipped or guessed. Rule and styled-element caps are tested at
the exact limit and one above.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from election_files import ElectionFileError, LocalReaderLimits, read_html_table

pytestmark = pytest.mark.unit

NEUBURG_ARS = "010990001001"


def _html_doc(
    *, style_block: str = "", col_tag: str = "", extra_row: str = "", td_extra: str = ""
) -> str:
    """Build a minimal valid Neuburg election HTML table with an injected construct."""
    style = f"<style>\n{style_block}\n</style>\n" if style_block else ""
    cell = td_extra or "<td>100</td>"
    return (
        "<html><head>\n"
        f"{style}"
        "</head><body>\n"
        "<table>\n"
        f"{col_tag}"
        "<tr><td>Gemeindewahl 2008</td></tr>\n"
        "<tr><td></td><td>Anzahl</td><td>in %</td></tr>\n"
        "<tr><td>Wahlberechtigte</td><td>200</td><td></td></tr>\n"
        "<tr><td>Wähler/-innen</td><td>100</td><td>50,0%</td></tr>\n"
        "<tr><td>Gültig</td><td>100</td><td>100,0%</td></tr>\n"
        f"<tr><td>ALP</td>{cell}<td>100,0%</td></tr>\n"
        f"{extra_row}"
        "<tr><td>Gesamt</td><td>100</td><td>100,0%</td></tr>\n"
        "</table>\n"
        "</body></html>\n"
    )


@pytest.mark.parametrize(
    ("at_rule_name", "style_block"),
    [
        ("@media", "@media screen { .x { color: black; } }"),
        ("@media", "@media print { .x { color: black; } }"),
        ("@media", "@media all { .x { display: none; } }"),
        ("@supports", "@supports (display: block) { .x { display: none; } }"),
        ("@layer", "@layer base { .x { display: none; } }"),
        ("@charset", '@charset "utf-8";\n.x { color: black; }'),
        ("@import", '@import url("other.css");\n.x { color: black; }'),
        ("@namespace", '@namespace svg url("http://www.w3.org/2000/svg");'),
    ],
)
def test_m1_refuses_every_unsupported_css_at_rule(
    tmp_path: Path, at_rule_name: str, style_block: str
) -> None:
    """M1: every CSS at-rule other than @page is refused with [unsupported_style], name and line."""
    p = tmp_path / "at_rule.htm"
    p.write_text(_html_doc(style_block=style_block), encoding="utf-8")
    with pytest.raises(ElectionFileError) as exc_info:
        read_html_table(p, key=NEUBURG_ARS)
    msg = str(exc_info.value)
    assert "[unsupported_style]" in msg
    assert at_rule_name in msg.lower()
    assert "line " in msg


@pytest.mark.parametrize(
    "selector",
    [
        ".a.b",
        "#secret",
        'tr[data-x="1"]',
        "tr:nth-child(5)",
        "table .x",
        "tr > td",
    ],
)
def test_m1_refuses_complex_css_selectors(tmp_path: Path, selector: str) -> None:
    """M1: CSS selectors beyond simple tag or single class are refused with [unsupported_style]."""
    p = tmp_path / "complex_sel.htm"
    p.write_text(_html_doc(style_block=f"{selector} {{ color: black; }}"), encoding="utf-8")
    with pytest.raises(ElectionFileError) as exc_info:
        read_html_table(p, key=NEUBURG_ARS)
    msg = str(exc_info.value)
    assert "[unsupported_style]" in msg
    assert "line " in msg


@pytest.mark.parametrize(
    ("prop_token", "kwargs"),
    [
        ("display", {"style_block": ".x { display: none; }"}),
        ("display", {"td_extra": "<td style='display:none'>100</td>"}),
        (
            "display",
            {"extra_row": "<tr style='display:none'><td>BVP</td><td>50</td><td>50,0%</td></tr>\n"},
        ),
        (
            "display",
            {
                "extra_row": "<tr height=0 style='display:none'><td>BVP</td><td>50</td><td>50,0%</td></tr>\n"
            },
        ),
        ("display", {"extra_row": "<tr height=0 style='display:/**/none'><td></td></tr>\n"}),
        (
            "display",
            {
                "extra_row": "<tr style='display:table-row'><td>BVP</td><td>0</td><td>0,0%</td></tr>\n"
            },
        ),
        ("visibility", {"td_extra": "<td style='visibility:hidden'>100</td>"}),
        (
            "visibility",
            {
                "extra_row": "<tr style='visibility:collapse'><td>BVP</td><td>0</td><td>0,0%</td></tr>\n"
            },
        ),
        ("visibility", {"col_tag": "<col style='visibility:collapse'>\n"}),
        ("opacity", {"td_extra": "<td style='opacity:0'>100</td>"}),
        (
            "clip",
            {
                "extra_row": "<tr style='clip:rect(0,0,0,0)'><td>BVP</td><td>0</td><td>0,0%</td></tr>\n"
            },
        ),
        (
            "clip-path",
            {
                "extra_row": "<tr style='clip-path:inset(100%)'><td>BVP</td><td>0</td><td>0,0%</td></tr>\n"
            },
        ),
        (
            "font-size",
            {"extra_row": "<tr style='font-size:0'><td>BVP</td><td>0</td><td>0,0%</td></tr>\n"},
        ),
        (
            "font",
            {"extra_row": "<tr style='font:0/0 a'><td>BVP</td><td>0</td><td>0,0%</td></tr>\n"},
        ),
        (
            "position",
            {
                "extra_row": "<tr style='position:absolute'><td>BVP</td><td>0</td><td>0,0%</td></tr>\n"
            },
        ),
        (
            "overflow",
            {"extra_row": "<tr style='overflow:hidden'><td>BVP</td><td>0</td><td>0,0%</td></tr>\n"},
        ),
        (
            "text-indent",
            {
                "extra_row": "<tr style='text-indent:-9999px'><td>BVP</td><td>0</td><td>0,0%</td></tr>\n"
            },
        ),
        (
            "transform",
            {
                "extra_row": "<tr style='transform:scale(0)'><td>BVP</td><td>0</td><td>0,0%</td></tr>\n"
            },
        ),
        (
            "margin-left",
            {
                "extra_row": "<tr style='margin-left:-9999px'><td>BVP</td><td>0</td><td>0,0%</td></tr>\n"
            },
        ),
        (
            "height",
            {"extra_row": "<tr style='height:0'><td>BVP</td><td>0</td><td>0,0%</td></tr>\n"},
        ),
        ("width", {"col_tag": "<col style='width:0'>\n"}),
    ],
)
def test_m2_l5_refuses_hiding_and_moving_css_properties(
    tmp_path: Path, prop_token: str, kwargs: dict[str, str]
) -> None:
    """M2/L5: hiding or moving CSS properties are refused with [unsupported_style], property and line."""
    p = tmp_path / "hide_prop.htm"
    p.write_text(_html_doc(**kwargs), encoding="utf-8")
    with pytest.raises(ElectionFileError) as exc_info:
        read_html_table(p, key=NEUBURG_ARS)
    msg = str(exc_info.value)
    assert "[unsupported_style]" in msg
    assert prop_token in msg.lower()
    assert "line " in msg


@pytest.mark.parametrize(
    "kwargs",
    [
        {"style_block": ".w { color: white; }"},
        {"td_extra": "<td style='color:white'>100</td>"},
        {"td_extra": "<td style='color:#fff'>100</td>"},
        {"td_extra": "<td style='color:#ffffff'>100</td>"},
        {"td_extra": "<td style='color:#ffffffff'>100</td>"},
        {"td_extra": "<td style='color:rgba(255,255,255,1)'>100</td>"},
        {"td_extra": "<td style='color:transparent'>100</td>"},
        {"td_extra": "<td style='color:hsl(0,0%,100%)'>100</td>"},
        {"td_extra": "<td style='color:rgb(255 255 255)'>100</td>"},
        {"td_extra": "<td style='color:snow'>100</td>"},
        {"td_extra": "<td style='color:oklch(0.99 0 0)'>100</td>"},
        {"td_extra": "<td><font color='white'>100</font></td>"},
        {"td_extra": "<td><font color='#FFFFFF'>100</font></td>"},
    ],
)
def test_m2_l5_refuses_white_transparent_and_unknown_ink_colors(
    tmp_path: Path, kwargs: dict[str, str]
) -> None:
    """M2/L5: white, transparent, alpha, or unknown ink colors are refused with [unsupported_style]."""
    p = tmp_path / "ink_color.htm"
    p.write_text(_html_doc(**kwargs), encoding="utf-8")
    with pytest.raises(ElectionFileError) as exc_info:
        read_html_table(p, key=NEUBURG_ARS)
    msg = str(exc_info.value)
    assert "[unsupported_style]" in msg
    assert "color" in msg.lower()
    assert "line " in msg


@pytest.mark.parametrize(
    ("token", "extra_row"),
    [
        ("details", "<details><summary>Mehr</summary><tr><td>BVP</td><td>0</td></tr></details>\n"),
        ("dialog", "<dialog><tr><td>BVP</td><td>0</td></tr></dialog>\n"),
        ("template", "<template><tr><td>BVP</td><td>0</td></tr></template>\n"),
        ("hidden", "<tr hidden><td>BVP</td><td>0</td><td>0,0%</td></tr>\n"),
        ("aria-hidden", "<tr aria-hidden='true'><td>BVP</td><td>0</td><td>0,0%</td></tr>\n"),
    ],
)
def test_l5_refuses_hiding_html_elements_and_attributes(
    tmp_path: Path, token: str, extra_row: str
) -> None:
    """L5: <details>, <dialog>, <template>, hidden, and aria-hidden='true' are refused."""
    p = tmp_path / "hide_elem.htm"
    p.write_text(_html_doc(extra_row=extra_row), encoding="utf-8")
    with pytest.raises(ElectionFileError) as exc_info:
        read_html_table(p, key=NEUBURG_ARS)
    msg = str(exc_info.value)
    assert "[unsupported_style]" in msg
    assert token in msg.lower()
    assert "line " in msg


def test_l9_enforces_max_css_rules_at_limit_and_one_above(tmp_path: Path) -> None:
    """L9: max_css_rules accepts exactly N rules and refuses N + 1 with [css_rule_limit]."""
    rules_3 = "\n".join(f".c{i} {{ color: black; }}" for i in range(3))
    rules_4 = "\n".join(f".c{i} {{ color: black; }}" for i in range(4))
    p_ok = tmp_path / "rules_3.htm"
    p_over = tmp_path / "rules_4.htm"
    p_ok.write_text(_html_doc(style_block=rules_3), encoding="utf-8")
    p_over.write_text(_html_doc(style_block=rules_4), encoding="utf-8")

    limits = LocalReaderLimits(max_css_rules=3)
    reading = read_html_table(p_ok, key=NEUBURG_ARS, limits=limits)
    assert reading.printed_totals[0].contests[0].turnout.entitled == 200

    with pytest.raises(ElectionFileError, match=r"\[css_rule_limit\].*line"):
        read_html_table(p_over, key=NEUBURG_ARS, limits=limits)


def test_l9_enforces_max_styled_elements_at_limit_and_one_above(tmp_path: Path) -> None:
    """L9: max_styled_elements accepts exactly N styled elements and refuses N + 1."""
    doc_2 = _html_doc(
        col_tag="<col style='width:40pt'>\n",
        td_extra="<td class='xl24'>100</td>",
    )
    doc_3 = _html_doc(
        col_tag="<col style='width:40pt'>\n<col style='width:50pt'>\n",
        td_extra="<td class='xl24'>100</td>",
    )
    p_ok = tmp_path / "styled_2.htm"
    p_over = tmp_path / "styled_3.htm"
    p_ok.write_text(doc_2, encoding="utf-8")
    p_over.write_text(doc_3, encoding="utf-8")

    limits = LocalReaderLimits(max_styled_elements=2)
    reading = read_html_table(p_ok, key=NEUBURG_ARS, limits=limits)
    assert reading.printed_totals[0].contests[0].turnout.entitled == 200

    with pytest.raises(ElectionFileError, match=r"\[styled_element_limit\].*line"):
        read_html_table(p_over, key=NEUBURG_ARS, limits=limits)


def test_real_file_html_constructs_remain_accepted(tmp_path: Path) -> None:
    """Real-file constructs from GW2008/malente.htm stay accepted under the strict allowlist."""
    style = (
        "<!--\n"
        'table { mso-displayed-decimal-separator:"\\,"; mso-displayed-thousand-separator:"\\."; }\n'
        "@page { margin: .39in .59in .39in .59in; mso-header-margin: .51in; }\n"
        ".xl24 { color: windowtext; background: #EAEAEA; font-size: 12.0pt; font-weight: 700; }\n"
        "-->"
    )
    doc = _html_doc(
        style_block=style,
        col_tag="<col style='mso-width-source:userset;mso-width-alt:3527;width:93pt'>\n",
        td_extra="<td class='xl24' style='color:red;border-top:.5pt solid windowtext'>100</td>",
        extra_row="<tr height=0 style='display:none'><td width=24 style='width:18pt'></td><td></td></tr>\n",
    )
    p = tmp_path / "excel_real_constructs.htm"
    p.write_text(doc, encoding="utf-8")
    reading = read_html_table(p, key=NEUBURG_ARS)
    assert reading.printed_totals[0].contests[0].turnout.entitled == 200
    assert reading.printed_totals[0].contests[0].votes[0].votes == 100
