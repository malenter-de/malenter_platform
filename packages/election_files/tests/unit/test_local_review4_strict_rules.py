"""Failing-first tests for Review 4 / decisions-2.md items M5, L1, L2, L3, L4, L6, L7.

- M5: Only a text that *is* a state sets ``result_status``; prose mentioning a
  state word stays a note. Split heading elements (``<h1>Vorläufiges<br>Endergebnis</h1>``,
  ``<h1>Vorläufiges <b>Endergebnis</b></h1>``) and stacked PDF heading lines are
  joined first.
- L1: A second HTML turnout row of the same kind with another value ends the reading.
- L2: One central formatter caps total file content repeated across all figures
  and excerpts in a refusal message to <= 80 characters (including three 50-digit numbers).
- L3: A total row's ``printed_name`` stays the printed label (never replaced by
  caller's ``area_name``), and caller's ``area_name`` is recorded in a note.
- L4: Every non-title/non-state/non-area line above the HTML table becomes a
  note (no word list drops lines mentioning ``Amt``, ``Stadt``, ``Kreis``, or ``Wahlleiter``).
- L6: Leading-zero integer literals (``060``), single non-zero numeric
  ``new Array(9)``, and non-zero extra trailing entries in ``erg``/``zwerg`` are refused.
- L7: A PC-Wahl unit mentioning ``area_name`` outside the leading position ends
  the reading with ``ambiguous_area_unit``.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from election_files import (
    ElectionFileError,
    read_election_file,
    read_html_table,
    read_pcwahl_js,
    read_pdf_table,
)

from .._pdf_builder import PdfPageSpec, build_pdf_bytes

pytestmark = pytest.mark.unit

NEUBURG_ARS = "990770042042"


def _simple_html(
    *,
    above: str = "",
    preamble_rows: str = "",
    turnout_extra: str = "",
    include_area_row: bool = True,
) -> str:
    area_row = "<tr><td>Neuburg am See</td></tr>" if include_area_row else ""
    return (
        f"<html><body>{above}<table>"
        "<tr><td>Gemeindewahl 2008</td></tr>"
        f"{area_row}"
        f"{preamble_rows}"
        "<tr><td></td><td>Anzahl</td></tr>"
        "<tr><td>Wahlberechtigte</td><td>200</td></tr>"
        f"{turnout_extra}"
        "<tr><td>Wähler/-innen</td><td>100</td></tr>"
        "<tr><td>Gültig</td><td>100</td></tr>"
        "<tr><td>ALP</td><td>60</td></tr>"
        "<tr><td>BVP</td><td>40</td></tr>"
        "<tr><td>Gesamt</td><td>100</td></tr>"
        "</table></body></html>"
    )


def _simple_pdf(
    *,
    preamble: list[tuple[float, str]] | None = None,
    footer: list[str] | None = None,
    invalid: str = "0",
    valid: str = "100",
    voters: str = "100",
    alp: str = "60",
    bvp: str = "40",
) -> bytes:
    xs = [20.0, 60.0, 180.0, 260.0, 340.0, 420.0, 480.0, 540.0, 600.0]
    page = PdfPageSpec(width=842.0, height=595.0)
    for y, text in preamble or [(560.0, "Gemeindewahl 2018")]:
        page.add_text(25.0, y, text, size=10.0)
    for x in xs:
        page.add_line(x, 380.0, x, 520.0)
    for x, t in [
        (25.0, "Nr"),
        (65.0, "Bereich"),
        (185.0, "Wahlb."),
        (265.0, "Wähler"),
        (345.0, "Ungült."),
        (425.0, "Gültige"),
        (485.0, "ALP"),
        (545.0, "BVP"),
    ]:
        page.add_text(x, 505.0, t, size=9.0)
    for x, t in [
        (185.0, "A"),
        (265.0, "B"),
        (345.0, "C"),
        (425.0, "D"),
        (485.0, "D1"),
        (545.0, "D2"),
    ]:
        page.add_text(x, 490.0, t, size=9.0)
    for x, t in [
        (28.0, "1"),
        (65.0, "Rathaus"),
        (190.0, "200"),
        (270.0, voters),
        (350.0, invalid),
        (430.0, valid),
        (490.0, alp),
        (550.0, bvp),
    ]:
        page.add_text(x, 470.0, t, size=9.0)
    for x, t in [
        (65.0, "Gesamt"),
        (190.0, "200"),
        (270.0, voters),
        (350.0, invalid),
        (430.0, valid),
        (490.0, alp),
        (550.0, bvp),
    ]:
        page.add_text(x, 450.0, t, size=9.0)
    fy = 350.0
    for line in footer or []:
        page.add_text(25.0, fy, line, size=9.0)
        fy -= 14.0
    return build_pdf_bytes([page])


# ---------------------------------------------------------------------------
# M5: Pure state matching & joined split headings (HTML and PDF)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sentence",
    [
        "Es liegt noch kein Endergebnis vor.",
        "Das endgültige Ergebnis wird am 12.06. festgestellt.",
        "Hinweis: Stimmzettel mit Korrekturen sind ungültig.",
    ],
)
def test_m5_prose_sentence_mentioning_status_word_stays_unstated_and_note(
    tmp_path: Path, sentence: str
) -> None:
    """Prose mentioning 'Endergebnis', 'endgültig', or 'Korrekturen' must leave status unstated."""
    p_html = tmp_path / "prose.htm"
    p_html.write_text(_simple_html(above=f"<p>{sentence}</p>"), encoding="utf-8")
    r_html = read_html_table(p_html, key=NEUBURG_ARS)
    assert r_html.result_status == "unstated"
    assert any(n.code == "source_remark" and sentence in n.message for n in r_html.notes)

    p_pdf = tmp_path / "prose.pdf"
    p_pdf.write_bytes(_simple_pdf(footer=[sentence]))
    r_pdf = read_pdf_table(p_pdf, key=NEUBURG_ARS)
    assert r_pdf.result_status == "unstated"
    assert any(n.code == "source_remark" and sentence in n.message for n in r_pdf.notes)


def test_m5_split_heading_element_and_stacked_pdf_heading_lines_are_joined(tmp_path: Path) -> None:
    """<h1>Vorläufiges<br>Endergebnis</h1>, <b> split, and 2 stacked PDF lines -> preliminary."""
    for name, heading in [
        ("br", "<h1>Vorläufiges<br>Endergebnis</h1>"),
        ("bold", "<h1>Vorläufiges <b>Endergebnis</b></h1>"),
    ]:
        p = tmp_path / f"split_{name}.htm"
        p.write_text(_simple_html(above=heading), encoding="utf-8")
        r = read_html_table(p, key=NEUBURG_ARS)
        assert r.result_status == "preliminary", f"{name} got {r.result_status!r}"

    p_pdf = tmp_path / "stacked_heading.pdf"
    p_pdf.write_bytes(
        _simple_pdf(
            preamble=[
                (575.0, "Gemeindewahl 2018"),
                (555.0, "Vorläufiges"),
                (540.0, "Endergebnis"),
            ]
        )
    )
    r_pdf = read_pdf_table(p_pdf, key=NEUBURG_ARS)
    assert r_pdf.result_status == "preliminary"


# ---------------------------------------------------------------------------
# L1: Repeated HTML turnout row with a different value ends the reading
# ---------------------------------------------------------------------------


def test_l1_duplicate_html_turnout_row_with_different_value_refused(tmp_path: Path) -> None:
    """Two visible Wahlberechtigte rows (200 and 999) end the reading."""
    p = tmp_path / "dup_turnout.htm"
    p.write_text(
        _simple_html(turnout_extra="<tr><td>Wahlberechtigte</td><td>999</td></tr>"),
        encoding="utf-8",
    )
    with pytest.raises(ElectionFileError, match=r"\[duplicate_turnout_row\].*line"):
        read_html_table(p, key=NEUBURG_ARS)


# ---------------------------------------------------------------------------
# L2: Three 50-digit numbers in a refusal repeat <= 80 chars total from file
# ---------------------------------------------------------------------------


def test_l2_refusal_with_three_50_digit_figures_caps_total_repeated_content_to_80(
    tmp_path: Path,
) -> None:
    """Three 50-digit file counts in a sum mismatch repeat <= 80 file digits in total."""
    n1 = "1" * 50
    n2 = "2" * 50
    n3 = "4" * 50
    html_doc = (
        "<html><body><table>"
        "<tr><td>Gemeindewahl 2008</td></tr>"
        "<tr><td></td><td>Anzahl</td></tr>"
        f"<tr><td>Wahlberechtigte</td><td>{n3}</td></tr>"
        f"<tr><td>Wähler/-innen</td><td>{n3}</td></tr>"
        f"<tr><td>Ungültig</td><td>{n1}</td></tr>"
        f"<tr><td>Gültig</td><td>{n2}</td></tr>"
        f"<tr><td>ALP</td><td>{n2}</td></tr>"
        f"<tr><td>Gesamt</td><td>{n2}</td></tr>"
        "</table></body></html>"
    )
    p = tmp_path / "three_50_digits.htm"
    p.write_text(html_doc, encoding="utf-8")
    with pytest.raises(ElectionFileError, match="column_sum_mismatch") as exc_info:
        read_html_table(p, key=NEUBURG_ARS)
    msg = str(exc_info.value)
    digit_chars = sum(len(m.group(0)) for m in re.finditer(r"[124]{5,}", msg))
    assert digit_chars <= 80, f"Refusal repeated {digit_chars} file digits (>80): {msg!r}"


# ---------------------------------------------------------------------------
# L3: Printed total keeps its printed label; caller area_name is noted
# ---------------------------------------------------------------------------


def test_l3_total_printed_name_stays_printed_and_caller_area_name_is_noted(
    tmp_path: Path,
) -> None:
    """Caller area_name never overwrites printed total label 'Gesamt'; caller name is noted."""
    p_pdf = tmp_path / "l3_pdf.pdf"
    p_pdf.write_bytes(_simple_pdf())
    r_pdf = read_pdf_table(p_pdf, key=NEUBURG_ARS, area_name="Altdorf")
    assert r_pdf.printed_totals[0].printed_name == "Gesamt"
    assert any(
        n.code == "source_remark" and "Altdorf" in n.message and "supplied" in n.message.lower()
        for n in r_pdf.notes
    )

    p_html = tmp_path / "l3_html.htm"
    p_html.write_text(_simple_html(include_area_row=False), encoding="utf-8")
    r_html = read_html_table(p_html, key=NEUBURG_ARS, area_name="Altdorf")
    assert r_html.printed_totals[0].printed_name == "Gesamt"
    assert any(
        n.code == "source_remark" and "Altdorf" in n.message and "supplied" in n.message.lower()
        for n in r_html.notes
    )


# ---------------------------------------------------------------------------
# L4: No hint-word drop list above HTML table
# ---------------------------------------------------------------------------


def test_l4_html_preamble_line_with_amt_or_kreis_kept_as_note(tmp_path: Path) -> None:
    """Line above HTML table containing 'Amt' (no hint-word drop list) becomes a source_remark."""
    remark = "Ohne die Stimmen aus dem Amt Seeland"
    p = tmp_path / "amt_remark.htm"
    p.write_text(_simple_html(preamble_rows=f"<tr><td>{remark}</td></tr>"), encoding="utf-8")
    r = read_html_table(p, key=NEUBURG_ARS)
    assert any(n.code == "source_remark" and remark in n.message for n in r.notes), (
        f"Expected remark {remark!r} in notes, got: {[n.message for n in r.notes]}"
    )


# ---------------------------------------------------------------------------
# L6: Octal-like leading zero, single-number new Array(9), non-zero sentinel
# ---------------------------------------------------------------------------


def test_l6_pcwahl_refuses_leading_zero_single_number_array_and_nonzero_sentinel(
    tmp_path: Path,
) -> None:
    """Leading-zero 060, new Array(9), and non-zero extra erg entry 777 are all refused."""
    base = (
        'titel = "Bürgermeisterwahl 2016";\n'
        'gemeinde = "Neuburg am See";\n'
        'zw = "Endergebnis";\n'
        "banz = 1; panz = 2;\n"
        'beznamen = new Array("Rathaus (1.1)");\n'
        'pnamen = new Array("ALP", "BVP");\n'
        "erg = new Array(60, 40, 100, 200);\n"
    )
    # 1. Leading-zero integer literal 060
    p_oct = tmp_path / "octal.js"
    p_oct.write_text(base.replace("60, 40", "060, 40"), encoding="utf-8")
    with pytest.raises(ElectionFileError, match="invalid_number"):
        read_pcwahl_js(p_oct, key=NEUBURG_ARS)

    # 2. Single non-zero numeric argument new Array(9)
    p_arr = tmp_path / "single_num_array.js"
    p_arr.write_text(base + "mitsitz = true;\nsitze = new Array(9);\n", encoding="utf-8")
    with pytest.raises(ElectionFileError, match="ambiguous_array_constructor"):
        read_pcwahl_js(p_arr, key=NEUBURG_ARS)

    # 3. Non-zero trailing sentinel 777 in erg
    p_sent = tmp_path / "bad_sentinel.js"
    p_sent.write_text(
        base.replace("new Array(60, 40, 100, 200)", "new Array(60, 40, 100, 200, 777)"),
        encoding="utf-8",
    )
    with pytest.raises(ElectionFileError, match="invalid_trailing_sentinel"):
        read_pcwahl_js(p_sent, key=NEUBURG_ARS)


# ---------------------------------------------------------------------------
# L7: PC-Wahl unit mentioning area_name outside leading position ends reading
# ---------------------------------------------------------------------------


def test_l7_pcwahl_unit_mentioning_area_name_elsewhere_ends_reading(tmp_path: Path) -> None:
    """With area_name='Neuburg', a unit 'Altdorf, Neuburg GW WK 5 bis 8' ends the reading."""
    js_doc = (
        'titel = "Kreiswahl 2013";\n'
        'gemeinde = "Seelandkreis";\n'
        'zw = "Endergebnis";\n'
        "banz = 2; panz = 2;\n"
        'beznamen = new Array("Neuburg GW WK 1 bis 4", "Altdorf, Neuburg GW WK 5 bis 8");\n'
        'pnamen = new Array("ALP", "BVP");\n'
        'befnamen = new Array("01 Neuburg", "02 Altdorf");\n'
        "befnr = new Array(1, 2);\n"
        "gidx = new Array(0, 1, 2);\n"
        "gdata = new Array(1, 2);\n"
        "erg = new Array(60, 40, 100, 200, 50, 50, 100, 200);\n"
    )
    p = tmp_path / "ambig_area.js"
    p.write_text(js_doc, encoding="utf-8")
    with pytest.raises(ElectionFileError, match="ambiguous_area_unit"):
        read_election_file(p, key=NEUBURG_ARS, area_name="Neuburg")
