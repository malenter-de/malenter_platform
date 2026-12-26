"""Regression tests for Review 2 findings M7, L1, L2, and L4.

Written failing-first against the class of each defect:
- M7: negative option vote counts emit ``negative_vote_count`` across PC-Wahl,
  HTML, and PDF; vote sums exceeding voters emit a note without refusing.
- L1: refusal messages cap echoed untrusted file text at 80 characters even
  when the payload contains spaces, apostrophes, and double quotes.
- L2: oversized 5,000-digit integers in HTML cells and PC-Wahl ``<option>``
  values raise ``ElectionFileError`` naming rule and line (never bare
  ``ValueError``).
- L4: non-numeric ``wbges`` and orphan ``grwbet`` (without groups) emit notes,
  and wrong-type optional string variables (such as ``erf = new Array("0")``)
  are refused with ``invalid_variable_type``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from election_files import (
    ElectionFileError,
    read_election_file,
    read_html_table,
    read_pcwahl_html,
    read_pcwahl_js,
    read_pdf_table,
)

from .._pdf_builder import PdfPageSpec, build_pdf_bytes

pytestmark = pytest.mark.unit

NEUBURG_ARS = "990770042042"


def _build_pdf_table(
    *,
    include_valid_col: bool = True,
    voters: int = 100,
    valid: int = 100,
    alp: int = 60,
    bvp: int = 40,
    raw_alp_text: str | None = None,
) -> bytes:
    """Build a minimal gridded 1-page PDF table for M7/L1/L2 tests."""
    page = PdfPageSpec(width=842.0, height=595.0)
    page.add_text(25.0, 560.0, "Gemeindewahl 2018", size=10.0)
    if include_valid_col:
        xs = [20.0, 60.0, 180.0, 250.0, 320.0, 390.0, 460.0, 530.0]
        hdrs = [
            (25.0, "Nr"),
            (65.0, "Bereich"),
            (185.0, "Wahlb."),
            (255.0, "Wähler"),
            (325.0, "Gültige"),
            (395.0, "ALP"),
            (465.0, "BVP"),
        ]
        codes = [(185.0, "A"), (255.0, "B"), (325.0, "D"), (395.0, "D1"), (465.0, "D2")]
        row_cells = [
            (28.0, "1"),
            (65.0, "Rathaus"),
            (195.0, "200"),
            (265.0, str(voters)),
            (335.0, str(valid)),
            (405.0, raw_alp_text if raw_alp_text is not None else str(alp)),
            (475.0, str(bvp)),
        ]
    else:
        xs = [20.0, 60.0, 180.0, 250.0, 320.0, 390.0, 460.0]
        hdrs = [
            (25.0, "Nr"),
            (65.0, "Bereich"),
            (185.0, "Wahlb."),
            (255.0, "Wähler"),
            (325.0, "ALP"),
            (395.0, "BVP"),
        ]
        codes = [(185.0, "A"), (255.0, "B"), (325.0, "D1"), (395.0, "D2")]
        row_cells = [
            (28.0, "1"),
            (65.0, "Rathaus"),
            (195.0, "200"),
            (265.0, str(voters)),
            (335.0, raw_alp_text if raw_alp_text is not None else str(alp)),
            (405.0, str(bvp)),
        ]
    for x in xs:
        page.add_line(x, 380.0, x, 520.0)
    for x, t in hdrs:
        page.add_text(x, 505.0, t, size=9.0)
    for x, t in codes:
        page.add_text(x, 490.0, t, size=9.0)
    for x, t in row_cells:
        page.add_text(x, 470.0, t, size=9.0)
    return build_pdf_bytes([page])


# ---------------------------------------------------------------------------
# M7: Negative vote counts & vote sum > voters
# ---------------------------------------------------------------------------


def test_m7_negative_vote_count_emits_contract_note_across_all_local_readers(
    tmp_path: Path,
) -> None:
    """Negative option votes are preserved and emit negative_vote_count in PC-Wahl, HTML, PDF."""
    # 1. PC-Wahl JS (first and second vote)
    js_doc = (
        'titel = "Landtagswahl 2017";\n'
        'gemeinde = "Neuburg am See";\n'
        'zw = "Endergebnis";\n'
        "vorl = false;\n"
        "banz = 1; panz = 2; zwpanz = 2;\n"
        'beznamen = new Array("Rathaus (1.1)");\n'
        'pnamen = new Array("ALP", "BVP");\n'
        'zwpnamen = new Array("ALP", "BVP");\n'
        "erg = new Array(-60, 40, 100, 200);\n"
        "zwerg = new Array(80, -10, 100, 200);\n"
    )
    p_js = tmp_path / "neg_pcwahl.js"
    p_js.write_text(js_doc, encoding="utf-8")
    r_js = read_pcwahl_js(p_js, key=NEUBURG_ARS, area_name="Neuburg am See")
    assert r_js.units[0].contests[0].votes[0].votes == -60
    assert r_js.units[0].contests[1].votes[1].votes == -10
    neg_js = [n for n in r_js.notes if n.code == "negative_vote_count"]
    assert len(neg_js) == 2
    assert any("-60" in n.message for n in neg_js)
    assert any("-10" in n.message for n in neg_js)

    # 2. HTML table (ALP -60, BVP 160, Gesamt 100)
    html_doc = (
        "<html><body><table>"
        "<tr><td>Gemeindewahl 2008</td></tr>"
        "<tr><td></td><td>Anzahl</td></tr>"
        "<tr><td>Wahlberechtigte</td><td>200</td></tr>"
        "<tr><td>Wähler/-innen</td><td>100</td></tr>"
        "<tr><td>Gültig</td><td>100</td></tr>"
        "<tr><td>ALP</td><td>-60</td></tr>"
        "<tr><td>BVP</td><td>160</td></tr>"
        "<tr><td>Gesamt</td><td>100</td></tr>"
        "</table></body></html>"
    )
    p_html = tmp_path / "neg_html.htm"
    p_html.write_text(html_doc, encoding="utf-8")
    r_html = read_html_table(p_html, key=NEUBURG_ARS)
    assert r_html.printed_totals[0].contests[0].votes[0].votes == -60
    neg_html = [n for n in r_html.notes if n.code == "negative_vote_count"]
    assert len(neg_html) == 1
    assert "-60" in neg_html[0].message

    # 3. PDF table (ALP -60, BVP 160, Gültige 100)
    p_pdf = tmp_path / "neg_pdf.pdf"
    p_pdf.write_bytes(
        _build_pdf_table(include_valid_col=True, voters=100, valid=100, alp=-60, bvp=160)
    )
    r_pdf = read_pdf_table(p_pdf, key=NEUBURG_ARS)
    assert r_pdf.units[0].contests[0].votes[0].votes == -60
    neg_pdf = [n for n in r_pdf.notes if n.code == "negative_vote_count"]
    assert len(neg_pdf) == 1
    assert "-60" in neg_pdf[0].message


def test_m7_more_votes_than_voters_emits_note_without_refusal(tmp_path: Path) -> None:
    """Option votes summing above voters emit a note (not a refusal) in PC-Wahl, HTML, PDF."""
    # 1. PC-Wahl JS: 640 votes from 100 voters
    js_doc = (
        'titel = "Bürgermeisterwahl 2016";\n'
        'gemeinde = "Neuburg am See";\n'
        'zw = "Endergebnis";\n'
        "vorl = false;\n"
        "banz = 1; panz = 2;\n"
        'beznamen = new Array("Rathaus (1.1)");\n'
        'pnamen = new Array("Muster, Anna", "Beispiel, Karl");\n'
        "erg = new Array(400, 240, 100, 200);\n"
    )
    p_js = tmp_path / "over_voters.js"
    p_js.write_text(js_doc, encoding="utf-8")
    r_js = read_pcwahl_js(p_js, key=NEUBURG_ARS, area_name="Neuburg am See")
    assert any(
        n.code == "source_remark" and "640" in n.message and "100" in n.message for n in r_js.notes
    ), f"Expected votes>voters note, got: {[n.message for n in r_js.notes]}"

    # 2. HTML table with cumulative votes (Gültig = 600) exceeding 100 voters
    html_doc = (
        "<html><body><table>"
        "<tr><td>Gemeindewahl 2008</td></tr>"
        "<tr><td></td><td>Anzahl</td></tr>"
        "<tr><td>Wahlberechtigte</td><td>200</td></tr>"
        "<tr><td>Wähler/-innen</td><td>100</td></tr>"
        "<tr><td>Gültig</td><td>600</td></tr>"
        "<tr><td>ALP</td><td>350</td></tr>"
        "<tr><td>BVP</td><td>250</td></tr>"
        "<tr><td>Gesamt</td><td>600</td></tr>"
        "</table></body></html>"
    )
    p_html = tmp_path / "over_voters.htm"
    p_html.write_text(html_doc, encoding="utf-8")
    r_html = read_html_table(p_html, key=NEUBURG_ARS)
    assert any(
        n.code == "source_remark" and "600" in n.message and "100" in n.message
        for n in r_html.notes
    ), f"Expected votes>voters note, got: {[n.message for n in r_html.notes]}"

    # 3. PDF table without Gültige column: 600 votes from 100 voters
    p_pdf = tmp_path / "over_voters.pdf"
    p_pdf.write_bytes(_build_pdf_table(include_valid_col=False, voters=100, alp=350, bvp=250))
    r_pdf = read_pdf_table(p_pdf, key=NEUBURG_ARS)
    assert any(
        n.code == "source_remark" and "600" in n.message and "100" in n.message for n in r_pdf.notes
    ), f"Expected votes>voters note, got: {[n.message for n in r_pdf.notes]}"


# ---------------------------------------------------------------------------
# L1: Hard 80-char refusal cap with spaces, apostrophes, and double quotes
# ---------------------------------------------------------------------------


def _echoed_payload_chars(message: str, payload: str) -> int:
    """Count total characters of ``payload`` chunks (length >= 4) echoed in ``message``."""
    # Find longest non-overlapping substrings of message that appear verbatim in payload.
    total = 0
    i = 0
    n = len(message)
    while i < n:
        best = 0
        for end in range(min(n, i + 200), i + 3, -1):
            if message[i:end] in payload:
                best = end - i
                break
        if best:
            total += best
            i += best
        else:
            i += 1
    return total


def test_l1_refusal_cap_enforces_80_chars_with_quotes_apostrophes_and_spaces(
    tmp_path: Path,
) -> None:
    """Refusal messages never echo > 80 characters of a payload containing quotes and spaces."""
    payload = " ".join(f"Ort{i:02d}'s" for i in range(25))

    # 1. PC-Wahl gemeinde mismatch with apostrophes and spaces
    js_doc = (
        'titel = "Bürgermeisterwahl 2016";\n'
        f'gemeinde = "{payload}";\n'
        'zw = "Endergebnis";\n'
        "banz = 1; panz = 2;\n"
        'beznamen = new Array("Rathaus (1.1)");\n'
        'pnamen = new Array("ALP", "BVP");\n'
        "erg = new Array(60, 40, 100, 200);\n"
    )
    p_js = tmp_path / "l1_quotes.js"
    p_js.write_text(js_doc, encoding="utf-8")
    with pytest.raises(ElectionFileError) as exc_js:
        read_pcwahl_js(p_js, key=NEUBURG_ARS, area_name="Neuburg am See")
    msg_js = str(exc_js.value)
    assert "disagrees with file gemeinde" in msg_js
    echoed_js = _echoed_payload_chars(msg_js, payload)
    assert echoed_js <= 80, f"Refusal echoed {echoed_js} payload chars (>80): {msg_js!r}"

    # 2. HTML area heading mismatch with double quotes, apostrophes, and spaces
    payload_mixed = " ".join(f"Amt{i:02d}\"s'x" for i in range(25))
    html_doc = (
        "<html><body><table>"
        "<tr><td>Gemeindewahl 2008</td></tr>"
        f"<tr><td>{payload_mixed.replace('"', '&quot;')}</td></tr>"
        "<tr><td></td><td>Anzahl</td></tr>"
        "<tr><td>Wahlberechtigte</td><td>200</td></tr>"
        "<tr><td>Wähler/-innen</td><td>100</td></tr>"
        "<tr><td>Gültig</td><td>100</td></tr>"
        "<tr><td>ALP</td><td>100</td></tr>"
        "<tr><td>Gesamt</td><td>100</td></tr>"
        "</table></body></html>"
    )
    p_html = tmp_path / "l1_html.htm"
    p_html.write_text(html_doc, encoding="utf-8")
    with pytest.raises(ElectionFileError) as exc_html:
        read_html_table(p_html, key=NEUBURG_ARS, area_name="Neuburg am See")
    msg_html = str(exc_html.value)
    assert "disagrees with table heading" in msg_html
    echoed_html = _echoed_payload_chars(msg_html, payload_mixed)
    assert echoed_html <= 80, f"Refusal echoed {echoed_html} payload chars (>80): {msg_html!r}"


# ---------------------------------------------------------------------------
# L2: 5,000-digit integer refused cleanly (never bare ValueError)
# ---------------------------------------------------------------------------


def test_l2_oversized_5000_digit_integer_refused_cleanly_in_html_and_option(
    tmp_path: Path,
) -> None:
    """5,000-digit integers in HTML cells and PC-Wahl <option value> raise ElectionFileError."""
    huge = "9" * 5000

    # 1. HTML table cell
    html_doc = (
        "<html><body><table>"
        "<tr><td>Gemeindewahl 2008</td></tr>"
        "<tr><td></td><td>Anzahl</td></tr>"
        "<tr><td>Wahlberechtigte</td><td>200</td></tr>"
        "<tr><td>Wähler/-innen</td><td>100</td></tr>"
        "<tr><td>Gültig</td><td>100</td></tr>"
        f"<tr><td>ALP</td><td>{huge}</td></tr>"
        "<tr><td>Gesamt</td><td>100</td></tr>"
        "</table></body></html>"
    )
    p_html = tmp_path / "huge_cell.htm"
    p_html.write_text(html_doc, encoding="utf-8")
    with pytest.raises(ElectionFileError, match=r"\[invalid_integer\].*line"):
        read_html_table(p_html, key=NEUBURG_ARS)

    # 2. PC-Wahl HTML <option value="999...">
    pc_html = (
        "<html><body>"
        f"<select><option value='{huge}'>Neuburg am See</option></select>"
        "<script>\n"
        'titel = "Kreiswahl 2013";\n'
        'gemeinde = "Seelandkreis";\n'
        'zw = "Endergebnis";\n'
        "banz = 1; panz = 2;\n"
        'beznamen = new Array("Rathaus (1.1)");\n'
        'pnamen = new Array("ALP", "BVP");\n'
        "erg = new Array(60, 40, 100, 200);\n"
        "</script></body></html>"
    )
    p_pc = tmp_path / "huge_option.html"
    p_pc.write_text(pc_html, encoding="utf-8")
    with pytest.raises(ElectionFileError, match=r"\[invalid_integer\].*line"):
        read_pcwahl_html(p_pc, key=NEUBURG_ARS)


# ---------------------------------------------------------------------------
# L4: Unparseable wbges, orphan grwbet without groups, wrong-type needed vars
# ---------------------------------------------------------------------------


def test_l4_unparseable_wbges_and_orphan_grwbet_noted_and_wrong_type_vars_refused(
    tmp_path: Path,
) -> None:
    """Non-numeric wbges and orphan grwbet produce notes; wrong-type needed vars are refused."""
    # 1. Non-numeric wbges + grwbet without groups
    js_notes = (
        'titel = "Bürgermeisterwahl 2016";\n'
        'gemeinde = "Neuburg am See";\n'
        'zw = "Endergebnis";\n'
        "vorl = false;\n"
        "banz = 1; panz = 2;\n"
        'beznamen = new Array("Rathaus (1.1)");\n'
        'pnamen = new Array("Muster, Anna", "Beispiel, Karl");\n'
        "erg = new Array(60, 40, 100, 200);\n"
        'wbges = "ca. 99,9 %";\n'
        'grwbet = new Array("50,0");\n'
    )
    p_notes = tmp_path / "l4_shares.js"
    p_notes.write_text(js_notes, encoding="utf-8")
    r_notes = read_election_file(p_notes, key=NEUBURG_ARS, area_name="Neuburg am See")
    remarks = [n.message for n in r_notes.notes if n.code == "source_remark"]
    assert any("ca. 99,9 %" in m for m in remarks), f"Expected wbges note, got: {remarks}"
    assert any("grwbet" in m and "50,0" in m for m in remarks), (
        f"Expected orphan grwbet note, got: {remarks}"
    )

    # 2. Wrong-type needed optional string variables must be refused (never silently ignored!)
    for var_name, bad_rhs in [
        ("erf", 'new Array("0")'),
        ("titel", "123"),
        ("gemeinde", 'new Array("Neuburg")'),
        ("zw", "42"),
        ("wbges", 'new Array("50,0")'),
    ]:
        fields = {
            "titel": '"Bürgermeisterwahl 2016"',
            "gemeinde": '"Neuburg am See"',
            "zw": '"Endergebnis"',
            "vorl": "false",
            "banz": "1",
            "panz": "2",
            "beznamen": 'new Array("Rathaus (1.1)")',
            "pnamen": 'new Array("Muster, Anna", "Beispiel, Karl")',
            "erg": "new Array(60, 40, 100, 200)",
        }
        fields[var_name] = bad_rhs
        base = "".join(f"{k} = {v};\n" for k, v in fields.items())
        p_bad = tmp_path / f"l4_bad_{var_name}.js"
        p_bad.write_text(base, encoding="utf-8")
        with pytest.raises(ElectionFileError, match="invalid_variable_type"):
            read_pcwahl_js(p_bad, key=NEUBURG_ARS)
