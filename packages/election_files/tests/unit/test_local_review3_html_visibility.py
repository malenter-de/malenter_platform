"""Regression tests for Review 3 findings M3, L1, L6 (HTML CSS), and L7 (hidden nested table).

Written failing-first against the class of each defect:
- M3: CSS4 colours (``rgba``, ``#rrggbbaa``, ``transparent``, ``hsl``, space
  ``rgb``, percent ``rgb``, named ``snow``), off-screen/zero-box hiding
  (``font:0/0``, ``text-indent``, ``left``, ``height:0;overflow:hidden``,
  ``clip-path``, ``scale(0)``), compound/attribute/``:nth-child`` selectors,
  ``<template>``, and ``<style>`` after ``<table>`` all hide text; unknown
  colours or unsupported hiding selectors refuse with
  ``undecidable_text_visibility``; linked stylesheets emit a note.
- L1: HTML preamble remarks (such as ``ohne Briefwahlbezirk 7`` below the place
  name) stay notes while preserving the municipality name, and extra column
  cells emit notes rather than disappearing silently.
- L6: a 200 KB brace-free ``<style>`` block parses in linear time (no regex
  quadratic backtracking).
- L7: a hidden inner ``<table>`` inside a cell does not close the outer table.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from election_files import ElectionFileError, read_html_table

pytestmark = pytest.mark.unit

NEUBURG_ARS = "990770042042"


def _html_with_postal_row(
    postal_row_html: str,
    *,
    head_extra: str = "",
    tail_extra: str = "",
) -> str:
    return (
        f"<html><head><meta charset='utf-8'>{head_extra}</head><body><table>"
        "<tr><td>Gemeindewahl 2008</td></tr>"
        "<tr><td>Neuburg am See</td></tr>"
        "<tr><td></td><td>Anzahl</td></tr>"
        "<tr><td>Wahlberechtigte</td><td>200</td></tr>"
        "<tr><td>Wähler/-innen</td><td>100</td></tr>"
        f"{postal_row_html}"
        "<tr><td>Gültig</td><td>100</td></tr>"
        "<tr><td>ALP</td><td>60</td></tr>"
        "<tr><td>BVP</td><td>40</td></tr>"
        "<tr><td>Gesamt</td><td>100</td></tr>"
        f"</table>{tail_extra}</body></html>"
    )


# ---------------------------------------------------------------------------
# M3: HTML hidden text across CSS colours, layout hiding, selectors, <template>,
# trailing <style>, undecidable colours/selectors, and linked stylesheets
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "style_decl",
    [
        "color:rgba(255,255,255,1)",
        "color:#ffffffff",
        "color:transparent",
        "color:hsl(0, 0%, 100%)",
        "color:rgb(255 255 255)",
        "color:rgb(100%, 100%, 100%)",
        "color:snow",
        "color:rgba(0,0,0,0)",
        "font:0/0 a",
        "text-indent:-9999px",
        "left:-9999px;position:absolute",
        "height:0;overflow:hidden",
        "clip-path:inset(100%)",
        "transform:scale(0)",
    ],
)
def test_m3_hidden_postal_row_via_css_colors_and_styles_is_never_read(
    tmp_path: Path, style_decl: str
) -> None:
    """Hidden Briefwähler row via CSS colours or hiding styles is refused with [unsupported_style]."""
    doc = _html_with_postal_row(f"<tr style='{style_decl}'><td>Briefwähler</td><td>40</td></tr>")
    p = tmp_path / "hidden_postal.htm"
    p.write_text(doc, encoding="utf-8")
    with pytest.raises(ElectionFileError, match=r"\[unsupported_style\]"):
        read_html_table(p, key=NEUBURG_ARS, area_name="Neuburg am See")


def test_m3_hidden_postal_row_via_selectors_template_and_trailing_style(tmp_path: Path) -> None:
    """Multi-class, attribute, :nth-child, <template>, and trailing <style> are all refused."""
    cases = [
        (
            "multiclass",
            "<style>.a.b { display: none; }</style>",
            "<tr class='a b'><td>Briefwähler</td><td>40</td></tr>",
            "",
        ),
        (
            "attr",
            "<style>tr[data-x] { display: none; }</style>",
            "<tr data-x='1'><td>Briefwähler</td><td>40</td></tr>",
            "",
        ),
        (
            "nth_child",
            "<style>tr:nth-child(6) { display: none; }</style>",
            "<tr><td>Briefwähler</td><td>40</td></tr>",
            "",
        ),
        (
            "template",
            "",
            "<template><tr><td>Briefwähler</td><td>40</td></tr></template>",
            "",
        ),
        (
            "trailing_style",
            "",
            "<tr class='late'><td>Briefwähler</td><td>40</td></tr>",
            "<style>.late { display: none; }</style>",
        ),
    ]
    for name, head, row_html, tail in cases:
        p = tmp_path / f"hide_{name}.htm"
        p.write_text(
            _html_with_postal_row(row_html, head_extra=head, tail_extra=tail), encoding="utf-8"
        )
        with pytest.raises(ElectionFileError, match=r"\[unsupported_style\]"):
            read_html_table(p, key=NEUBURG_ARS, area_name="Neuburg am See")


def test_m3_undecidable_css_color_or_selector_refused_and_linked_stylesheet_noted(
    tmp_path: Path,
) -> None:
    """Unknown CSS colour or unsupported hiding selector refuses; linked stylesheet emits a note."""
    # 1. Unknown CSS colour on a row
    p_col = tmp_path / "unknown_color.htm"
    p_col.write_text(
        _html_with_postal_row(
            "<tr style='color:oklch(1 0 0)'><td>Briefwähler</td><td>40</td></tr>"
        ),
        encoding="utf-8",
    )
    with pytest.raises(ElectionFileError, match="unsupported_style"):
        read_html_table(p_col, key=NEUBURG_ARS)

    # 2. Unsupported CSS hiding selector
    p_sel = tmp_path / "unsupported_sel.htm"
    p_sel.write_text(
        _html_with_postal_row(
            "<tr><td>Briefwähler</td><td>40</td></tr>",
            head_extra="<style>tr:has(td) { display: none; }</style>",
        ),
        encoding="utf-8",
    )
    with pytest.raises(ElectionFileError, match="unsupported_style"):
        read_html_table(p_sel, key=NEUBURG_ARS)

    # 3. Linked stylesheet cannot be loaded -> must emit a source_remark note
    p_link = tmp_path / "linked_css.htm"
    p_link.write_text(
        _html_with_postal_row(
            "",
            head_extra="<link rel='stylesheet' href='hide.css'>",
        ),
        encoding="utf-8",
    )
    r_link = read_html_table(p_link, key=NEUBURG_ARS)
    assert any(
        n.code == "source_remark" and "stylesheet" in n.message.lower() for n in r_link.notes
    ), f"Expected linked-stylesheet note, got: {[n.message for n in r_link.notes]}"


# ---------------------------------------------------------------------------
# L1: HTML preamble remarks & extra columns preserved as notes
# ---------------------------------------------------------------------------


def test_l1_html_preamble_remark_and_extra_column_preserved_as_notes(tmp_path: Path) -> None:
    """Preamble remark below place name stays a note (not printed_name); extra column is noted."""
    doc = (
        "<html><body><table>"
        "<tr><td>Gemeindewahl 2008</td></tr>"
        "<tr><td>Neuburg am See</td></tr>"
        "<tr><td>ohne Briefwahlbezirk 7</td></tr>"
        "<tr><td></td><td>Anzahl</td><td>in %</td><td>Bemerkung</td></tr>"
        "<tr><td>Wahlberechtigte</td><td>200</td><td></td><td></td></tr>"
        "<tr><td>Wähler/-innen</td><td>100</td><td>50,0%</td><td></td></tr>"
        "<tr><td>Gültig</td><td>100</td><td>100,0%</td><td></td></tr>"
        "<tr><td>ALP</td><td>60</td><td>60,0%</td><td>Nachzählung</td></tr>"
        "<tr><td>BVP</td><td>40</td><td>40,0%</td><td></td></tr>"
        "<tr><td>Gesamt</td><td>100</td><td>100,0%</td><td></td></tr>"
        "</table></body></html>"
    )
    p = tmp_path / "preamble_and_extra_col.htm"
    p.write_text(doc, encoding="utf-8")
    r = read_html_table(p, key=NEUBURG_ARS, area_name="Neuburg am See")
    assert r.printed_totals[0].printed_name == "Neuburg am See"
    remarks = [n.message for n in r.notes if n.code == "source_remark"]
    assert any("ohne Briefwahlbezirk 7" in m for m in remarks), (
        f"Expected preamble remark in notes, got: {remarks}"
    )
    assert any("Nachzählung" in m for m in remarks), (
        f"Expected extra column cell in notes, got: {remarks}"
    )


# ---------------------------------------------------------------------------
# L6: Linear-time CSS parsing on 200 KB brace-free <style>
# ---------------------------------------------------------------------------


def test_l6_brace_free_200kb_style_block_is_linear_time(tmp_path: Path) -> None:
    """200 KB of brace-free text inside <style> refuses in linear time (< 0.5s)."""
    huge_css = ("a " * 100 + "\n") * 1000  # ~200 KB, no braces, short lines
    doc = _html_with_postal_row("", head_extra=f"<style>{huge_css}</style>")
    p = tmp_path / "huge_style.htm"
    p.write_text(doc, encoding="utf-8")
    t0 = time.monotonic()
    with pytest.raises(ElectionFileError, match=r"\[unsupported_style\]"):
        read_html_table(p, key=NEUBURG_ARS)
    elapsed = time.monotonic() - t0
    assert elapsed < 0.5, f"CSS parsing took {elapsed:.2f}s (quadratic backtracking)"


# ---------------------------------------------------------------------------
# L7: Nested <table> inside a cell does not close the outer table
# ---------------------------------------------------------------------------


def test_l7_hidden_nested_table_does_not_close_outer_table(tmp_path: Path) -> None:
    """A nested <table> inside a cell keeps outer rows intact; display:none on it is refused."""
    base = (
        "<html><body><table>"
        "<tr><td>Gemeindewahl 2008</td></tr>"
        "<tr><td>Neuburg am See</td></tr>"
        "<tr><td></td><td>Anzahl</td></tr>"
        "<tr><td>Wahlberechtigte</td><td>200</td></tr>"
        "<tr><td>Wähler/-innen</td><td>100</td></tr>"
        "<tr><td>Gültig</td><td>100</td></tr>"
        "<tr><td>ALP<table><tr><td>NOTE</td></tr></table></td><td>50</td></tr>"
        "<tr><td>BVP</td><td>30</td></tr>"
        "<tr><td>DVP</td><td>20</td></tr>"
        "<tr><td>Gesamt</td><td>{TOTAL}</td></tr>"
        "</table></body></html>"
    )
    p_bad = tmp_path / "nested_bad.htm"
    p_bad.write_text(base.replace("{TOTAL}", "999"), encoding="utf-8")
    with pytest.raises(ElectionFileError, match="column_sum_mismatch"):
        read_html_table(p_bad, key=NEUBURG_ARS)

    p_ok = tmp_path / "nested_ok.htm"
    p_ok.write_text(base.replace("{TOTAL}", "100"), encoding="utf-8")
    r_ok = read_html_table(p_ok, key=NEUBURG_ARS)
    assert [o.printed_name for o in r_ok.contests[0].options] == ["ALP", "BVP", "DVP"]
    assert [v.votes for v in r_ok.printed_totals[0].contests[0].votes] == [50, 30, 20]
    assert any("NOTE" in n.message for n in r_ok.notes)

    p_hidden = tmp_path / "nested_hidden.htm"
    p_hidden.write_text(
        base.replace("<table><tr><td>NOTE", "<table style='display:none'><tr><td>HIDDEN").replace(
            "{TOTAL}", "100"
        ),
        encoding="utf-8",
    )
    with pytest.raises(ElectionFileError, match=r"\[unsupported_style\]"):
        read_html_table(p_hidden, key=NEUBURG_ARS)
