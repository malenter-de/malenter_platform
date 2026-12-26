"""Reproducing tests for review_1 findings M1, M2, L1, L2, L3, L4, L5, L6."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from election_files import (
    ElectionFileError,
    LocalReaderLimits,
    read_html_table,
    read_pcwahl_html,
    read_pcwahl_js,
    read_pdf_table,
)
from election_files.local_common import MAX_REFUSAL_SNIPPET_CHARS
from election_files.pcwahl_extract import PcWahlHtmlExtractor, is_pcwahl_js
from election_files.pcwahl_tokenizer import tokenize_js

from .._pdf_builder import PdfPageSpec, build_pdf_bytes

pytestmark = pytest.mark.unit

INVENTED_ARS = "990770042042"


def _base_js(**overrides: str) -> str:
    fields = {
        "titel": '"Bürgermeisterwahl 2016"',
        "gemeinde": '"Neuburg am See"',
        "zw": '"Endergebnis"',
        "vorl": "false",
        "banz": "1",
        "panz": "2",
        "beznamen": 'new Array("Rathaus (1.1)")',
        "pnamen": 'new Array("ALP", "BVP")',
        "erg": "new Array(60, 40, 100, 200)",
        "wbges": '"50,0"',
    }
    fields.update(overrides)
    return "\n".join(f"{k} = {v};" for k, v in fields.items()) + "\n"


def _base_pcwahl_html(extra_body: str = "", extra_js: str = "") -> str:
    return f"<html><body>{extra_body}<script>\n{_base_js()}{extra_js}</script></body></html>"


def test_m1_refusals_never_repeat_more_than_80_chars_across_all_detail_paths(
    tmp_path: Path,
) -> None:
    """M1: long file payloads in tokenizer, pcwahl, html_table, and pdf_table must be capped."""
    long_tok = "Z" * 300
    cap_marker = "Z" * (MAX_REFUSAL_SNIPPET_CHARS + 1)

    # 1. Trailing string token in PC-Wahl assignment (pcwahl_tokenizer detail)
    p_tok = tmp_path / "m1_tok.js"
    p_tok.write_text(_base_js(erg=f'new Array(60, 40, 100, 200) "{long_tok}"'), encoding="utf-8")
    with pytest.raises(ElectionFileError) as exc1:
        read_pcwahl_js(p_tok, key=INVENTED_ARS)
    assert cap_marker not in str(exc1.value)

    # 2. Long gemeinde mismatch (pcwahl.py detail)
    p_gem = tmp_path / "m1_gem.js"
    p_gem.write_text(_base_js(gemeinde=f'"{long_tok}"'), encoding="utf-8")
    with pytest.raises(ElectionFileError) as exc2:
        read_pcwahl_js(p_gem, key=INVENTED_ARS, area_name="Neuburg am See")
    assert cap_marker not in str(exc2.value)

    # 3. Long percentage string in HTML votes column (html_table.py detail)
    p_html = tmp_path / "m1_html.htm"
    p_html.write_text(
        "<html><body><table>"
        "<tr><td>Gemeindewahl 2008</td></tr>"
        "<tr><td></td><td>Anzahl</td></tr>"
        "<tr><td>Wahlberechtigte</td><td>200</td></tr>"
        "<tr><td>Wähler/-innen</td><td>100</td></tr>"
        f"<tr><td>ALP</td><td>{long_tok}%</td></tr>"
        "</table></body></html>",
        encoding="utf-8",
    )
    with pytest.raises(ElectionFileError) as exc3:
        read_html_table(p_html, key=INVENTED_ARS)
    assert cap_marker not in str(exc3.value)

    # 4. Long PDF cell string in share-in-votes refusal (pdf_table.py detail)
    page = PdfPageSpec(width=1200.0, height=595.0)
    xs = [20.0, 50.0, 170.0, 230.0, 290.0, 350.0, 410.0, 470.0, 1180.0]
    for x in xs:
        page.add_line(x, 350.0, x, 530.0)
    for x, t in [
        (25.0, "Nr"),
        (55.0, "Bereich"),
        (175.0, "A"),
        (235.0, "B"),
        (295.0, "C"),
        (355.0, "D"),
        (415.0, "D1"),
        (475.0, "D2"),
    ]:
        page.add_text(x, 495.0, t, size=9.0)
    for x, t in [
        (28.0, "1"),
        (55.0, "Nord"),
        (180.0, "200"),
        (240.0, "100"),
        (300.0, "0"),
        (360.0, "100"),
        (420.0, "60"),
        (480.0, f"{'Z' * 120}%"),
    ]:
        page.add_text(x, 475.0, t, size=6.0)
    p_pdf = tmp_path / "m1_pdf.pdf"
    p_pdf.write_bytes(build_pdf_bytes([page]))
    with pytest.raises(ElectionFileError) as exc4:
        read_pdf_table(p_pdf, key=INVENTED_ARS)
    assert cap_marker not in str(exc4.value)


@pytest.mark.parametrize(
    ("mutation", "expected_var"),
    [
        ("erg[0] = 10; erg[1] = 90;\n", "erg"),
        ("erg.push(1);\n", "erg"),
        ("panz += 1;\n", "panz"),
        ("if (1) erg = foo();\n", "erg"),
        ("x = 1, erg = foo();\n", "erg"),
    ],
)
def test_m2_later_mutation_or_conditional_assignment_to_needed_var_refused(
    tmp_path: Path, mutation: str, expected_var: str
) -> None:
    """M2: any mutation or non-literal reassignment to a needed variable is refused by name and line."""
    js = _base_js() + mutation
    p = tmp_path / "mutate.js"
    p.write_text(js, encoding="utf-8")
    with pytest.raises(ElectionFileError) as exc_info:
        read_pcwahl_js(p, key=INVENTED_ARS)
    msg = str(exc_info.value)
    assert expected_var in msg
    assert "line 11" in msg


def test_l1_huge_number_and_unicode_superscript_raise_election_file_error(
    tmp_path: Path,
) -> None:
    """L1: 5000-digit integer and Unicode superscript digit raise ElectionFileError, not ValueError."""
    p_big = tmp_path / "big.js"
    p_big.write_text(_base_js(banz="9" * 5000), encoding="utf-8")
    with pytest.raises(ElectionFileError, match="line 5"):
        read_pcwahl_js(p_big, key=INVENTED_ARS)

    p_sup = tmp_path / "sup.js"
    p_sup.write_text(_base_js(banz="6²"), encoding="utf-8")
    with pytest.raises(ElectionFileError, match="line 5"):
        read_pcwahl_js(p_sup, key=INVENTED_ARS)


def test_l2_void_element_hidden_or_inside_hidden_div_does_not_hide_script(
    tmp_path: Path,
) -> None:
    """L2 (rewritten per decisions-3 M2): unlisted <input>/<div style='display:none'> in PC-Wahl HTML refused."""
    for idx, snippet in enumerate(
        (
            "<input type='text' hidden>",
            "<div style='display:none'>x<br>y</div>",
        )
    ):
        p = tmp_path / f"void_{idx}.html"
        p.write_text(_base_pcwahl_html(extra_body=snippet), encoding="utf-8")
        with pytest.raises(ElectionFileError, match=r"\[unsupported_style\]"):
            read_pcwahl_html(p, key=INVENTED_ARS)


def test_l3_postal_zero_entitled_beats_part_name_and_single_wk_venue_is_ballot_box(
    tmp_path: Path,
) -> None:
    """L3: entitled==0 is always postal even if name mentions 'Wahlbezirke'; 'Rathaus WK 3' is ballot_box."""
    js = _base_js(
        banz="2",
        beznamen='new Array("Briefwahl Wahlbezirke 1 bis 4", "Rathaus WK 3")',
        erg="new Array(30, 20, 50, 0, 60, 40, 100, 200)",
        wbges='"75,0"',
    )
    p = tmp_path / "l3.js"
    p.write_text(js, encoding="utf-8")
    reading = read_pcwahl_js(p, key=INVENTED_ARS, area_name="Neuburg am See")
    assert [u.kind for u in reading.units] == ["postal", "ballot_box"]


def test_l4_all_six_limits_for_pcwahl_html_and_remaining_limits_for_html_table(
    tmp_path: Path,
) -> None:
    """L4: exact-limit pass and +1 refusal for all 6 limits on PC-Wahl HTML and HTML table."""
    html_src = _base_pcwahl_html()
    raw = html_src.encode("utf-8")
    p_pc = tmp_path / "pc_lim.html"
    p_pc.write_bytes(raw)

    # 1. max_file_bytes
    assert (
        len(
            read_pcwahl_html(
                p_pc,
                key=INVENTED_ARS,
                area_name="Neuburg am See",
                limits=LocalReaderLimits(max_file_bytes=len(raw)),
            ).units
        )
        == 1
    )
    with pytest.raises(ElectionFileError, match="file_size_limit"):
        read_pcwahl_html(
            p_pc, key=INVENTED_ARS, limits=LocalReaderLimits(max_file_bytes=len(raw) - 1)
        )

    # 2. max_line_chars
    max_ln = max(len(ln) for ln in html_src.splitlines())
    assert (
        len(
            read_pcwahl_html(
                p_pc,
                key=INVENTED_ARS,
                area_name="Neuburg am See",
                limits=LocalReaderLimits(max_line_chars=max_ln),
            ).units
        )
        == 1
    )
    with pytest.raises(ElectionFileError, match="line_length_limit"):
        read_pcwahl_html(
            p_pc, key=INVENTED_ARS, limits=LocalReaderLimits(max_line_chars=max_ln - 1)
        )

    # 3. max_tokens (exact HTML/JS token bound: exact passes, exact - 1 refuses)
    ext = PcWahlHtmlExtractor(filename=p_pc.name, limits=LocalReaderLimits())
    ext.feed(html_src)
    ext.close()
    js_token_count = sum(
        len(
            tokenize_js(body, filename=p_pc.name, line_offset=start - 1, limits=LocalReaderLimits())
        )
        for start, body in ext.scripts
    )
    exact_pc_tokens = max(ext._events, js_token_count)
    assert (
        len(
            read_pcwahl_html(
                p_pc,
                key=INVENTED_ARS,
                area_name="Neuburg am See",
                limits=LocalReaderLimits(max_tokens=exact_pc_tokens),
            ).units
        )
        == 1
    )
    with pytest.raises(ElectionFileError, match="token_limit"):
        read_pcwahl_html(
            p_pc, key=INVENTED_ARS, limits=LocalReaderLimits(max_tokens=exact_pc_tokens - 1)
        )

    # 4. max_rows
    assert (
        len(
            read_pcwahl_html(
                p_pc,
                key=INVENTED_ARS,
                area_name="Neuburg am See",
                limits=LocalReaderLimits(max_rows=1),
            ).units
        )
        == 1
    )
    p_pc2 = tmp_path / "pc_lim2.html"
    p_pc2.write_text(
        _base_pcwahl_html()
        .replace("banz = 1;", "banz = 2;")
        .replace('new Array("Rathaus (1.1)")', 'new Array("Rathaus (1.1)", "Schule (1.2)")')
        .replace("new Array(60, 40, 100, 200)", "new Array(60, 40, 100, 200, 50, 50, 100, 200)"),
        encoding="utf-8",
    )
    with pytest.raises(ElectionFileError, match="row_limit"):
        read_pcwahl_html(p_pc2, key=INVENTED_ARS, limits=LocalReaderLimits(max_rows=1))

    # 5. max_columns
    assert (
        len(
            read_pcwahl_html(
                p_pc,
                key=INVENTED_ARS,
                area_name="Neuburg am See",
                limits=LocalReaderLimits(max_columns=4),
            ).units
        )
        == 1
    )
    with pytest.raises(ElectionFileError, match="column_limit"):
        read_pcwahl_html(p_pc, key=INVENTED_ARS, limits=LocalReaderLimits(max_columns=3))

    # 6. max_nesting (html > body > script = 3)
    assert (
        len(
            read_pcwahl_html(
                p_pc,
                key=INVENTED_ARS,
                area_name="Neuburg am See",
                limits=LocalReaderLimits(max_nesting=3),
            ).units
        )
        == 1
    )
    with pytest.raises(ElectionFileError, match="nesting_limit"):
        read_pcwahl_html(p_pc, key=INVENTED_ARS, limits=LocalReaderLimits(max_nesting=2))

    # Remaining 3 limits for read_html_table (size, line length, tokens)
    tbl_src = (
        "<html><body><table>\n"
        "<tr><td>Gemeindewahl 2008</td></tr>\n"
        "<tr><td></td><td>Anzahl</td></tr>\n"
        "<tr><td>Wahlberechtigte</td><td>200</td></tr>\n"
        "<tr><td>Wähler/-innen</td><td>100</td></tr>\n"
        "<tr><td>Gültig</td><td>100</td></tr>\n"
        "<tr><td>ALP</td><td>100</td></tr>\n"
        "<tr><td>Gesamt</td><td>100</td></tr>\n"
        "</table></body></html>\n"
    )
    tbl_raw = tbl_src.encode("utf-8")
    p_tbl = tmp_path / "tbl_lim.htm"
    p_tbl.write_bytes(tbl_raw)
    assert (
        len(
            read_html_table(
                p_tbl, key=INVENTED_ARS, limits=LocalReaderLimits(max_file_bytes=len(tbl_raw))
            ).printed_totals
        )
        == 1
    )
    with pytest.raises(ElectionFileError, match="file_size_limit"):
        read_html_table(
            p_tbl, key=INVENTED_ARS, limits=LocalReaderLimits(max_file_bytes=len(tbl_raw) - 1)
        )

    tbl_max_ln = max(len(ln) for ln in tbl_src.splitlines())
    assert (
        len(
            read_html_table(
                p_tbl, key=INVENTED_ARS, limits=LocalReaderLimits(max_line_chars=tbl_max_ln)
            ).printed_totals
        )
        == 1
    )
    with pytest.raises(ElectionFileError, match="line_length_limit"):
        read_html_table(
            p_tbl, key=INVENTED_ARS, limits=LocalReaderLimits(max_line_chars=tbl_max_ln - 1)
        )

    lo_t, hi_t = 1, 500
    while lo_t < hi_t:
        mid_t = (lo_t + hi_t) // 2
        try:
            read_html_table(p_tbl, key=INVENTED_ARS, limits=LocalReaderLimits(max_tokens=mid_t))
            hi_t = mid_t
        except ElectionFileError:
            lo_t = mid_t + 1
    exact_tbl_tokens = lo_t
    assert exact_tbl_tokens > 15
    assert (
        len(
            read_html_table(
                p_tbl, key=INVENTED_ARS, limits=LocalReaderLimits(max_tokens=exact_tbl_tokens)
            ).printed_totals
        )
        == 1
    )
    with pytest.raises(ElectionFileError, match="token_limit"):
        read_html_table(
            p_tbl, key=INVENTED_ARS, limits=LocalReaderLimits(max_tokens=exact_tbl_tokens - 1)
        )


def test_l5_zw_and_origzw_disagreement_leaves_unstated_with_note(tmp_path: Path) -> None:
    """L5: zw='Endergebnis' disagreeing with origzw='Vorläufiges Endergebnis' leaves unstated + note."""
    js = _base_js(zw='"Endergebnis"', origzw='"Vorläufiges Endergebnis"', vorl="false")
    p = tmp_path / "l5.js"
    p.write_text(js, encoding="utf-8")
    reading = read_pcwahl_js(p, key=INVENTED_ARS, area_name="Neuburg am See")
    assert reading.result_status == "unstated"
    assert any("Result status conflict" in n.message for n in reading.notes)


def test_l6_pcwahl_detection_is_linear_time_on_repeated_markers() -> None:
    """L6: sniffing 200 KB of repeated 'beznamen = new Array' lines finishes quickly (non-quadratic)."""
    payload = "beznamen = new Array(1);\n" * 8000  # ~200 KB without erg
    start = time.monotonic()
    assert is_pcwahl_js(payload) is False
    elapsed = time.monotonic() - start
    assert elapsed < 0.25, f"is_pcwahl_js took {elapsed:.2f}s (quadratic backtracking)"
