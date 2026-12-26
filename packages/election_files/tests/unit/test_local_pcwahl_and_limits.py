"""Unit tests for PC-Wahl tokenizer safety, result status, keys, and untrusted-input limits."""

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
from election_files.local_common import MAX_REFUSAL_SNIPPET_CHARS
from election_files.pcwahl_tokenizer import parse_pcwahl_assignments, tokenize_js

pytestmark = pytest.mark.unit

INVENTED_ARS = "990770042042"
INVENTED_COUNTY = "99077"


def _minimal_pcwahl_js(
    *,
    zw: str = "Endergebnis",
    vorl: str | None = "false",
    about: str = "Status: endg&uuml;ltig<br>Stand: 08.05.2016, 19:00 Uhr",
    erg_expr: str = "new Array(60, 40, 100, 200)",
    wbges: str = '"50,0"',
    extra_lines: str = "",
) -> str:
    vorl_line = f"vorl = {vorl};\n" if vorl is not None else ""
    return (
        'titel = "Bürgermeisterwahl 2016";\n'
        'gemeinde = "Neuburg am See";\n'
        f'zw = "{zw}";\n'
        f"{vorl_line}"
        f'about = "{about}";\n'
        "banz = 1;\n"
        "panz = 2;\n"
        'beznamen = new Array("Rathaus (1.1)");\n'
        'pnamen = new Array("Muster, Anna", "Beispiel, Karl");\n'
        f"erg = {erg_expr};\n"
        f"wbges = {wbges};\n"
        f"{extra_lines}"
    )


def _minimal_html_table(*, extra_head: str = "", extra_rows: str = "") -> str:
    return (
        "<html><head><meta charset='utf-8'>"
        f"{extra_head}"
        "</head><body><table>"
        "<tr><td>Gemeindewahl am 25. Mai 2008</td></tr>"
        "<tr><td>Neuburg am See</td></tr>"
        "<tr><td></td><td>Anzahl</td><td>in %</td><td>Sitze</td></tr>"
        "<tr><td>Wahlberechtigte</td><td>200</td><td></td><td></td></tr>"
        "<tr><td>Wähler/-innen</td><td>100</td><td>50,0%</td><td></td></tr>"
        "<tr><td>Ungültig</td><td>4</td><td>4,0%</td><td></td></tr>"
        "<tr><td>Gültig</td><td>96</td><td>96,0%</td><td></td></tr>"
        "<tr><td>ALP</td><td>60</td><td>62,5%</td><td>6</td></tr>"
        "<tr><td>BVP</td><td>36</td><td>37,5%</td><td>4</td></tr>"
        f"{extra_rows}"
        "<tr><td>Gesamt</td><td>96</td><td>100,0%</td><td>10</td></tr>"
        "</table></body></html>"
    )


def test_tokenizer_refuses_function_call_in_needed_array_by_name_and_line(tmp_path: Path) -> None:
    """Requirement 2: a function call inside a needed array is refused naming var and line."""
    js = _minimal_pcwahl_js(erg_expr="new Array(60, alert(1), 100, 200)")
    p = tmp_path / "evil.js"
    p.write_text(js, encoding="utf-8")

    with pytest.raises(ElectionFileError) as exc_info:
        read_pcwahl_js(p, key=INVENTED_ARS)
    msg = str(exc_info.value)
    assert "erg" in msg
    assert "line 10" in msg


def test_tokenizer_refuses_operator_and_identifier_in_needed_assignment(tmp_path: Path) -> None:
    """Operators or bare identifiers in needed assignments are refused by name and line."""
    for bad_expr in ("new Array(30 + 30, 40, 100, 200)", "new Array(60, secretVar, 100, 200)"):
        p = tmp_path / "op.js"
        p.write_text(_minimal_pcwahl_js(erg_expr=bad_expr), encoding="utf-8")
        with pytest.raises(ElectionFileError) as exc_info:
            read_pcwahl_js(p, key=INVENTED_ARS)
        assert "erg" in str(exc_info.value)
        assert "line 10" in str(exc_info.value)


def test_tokenizer_ignores_non_needed_helper_scripts(tmp_path: Path) -> None:
    """Non-needed JavaScript functions and variables are skipped without executing."""
    js = _minimal_pcwahl_js(
        extra_lines="function renderChart(x) { return x + window.location.href; }\nvar foo = bar();\n"
    )
    p = tmp_path / "page.js"
    p.write_text(js, encoding="utf-8")
    reading = read_pcwahl_js(p, key=INVENTED_ARS, area_name="Neuburg am See")
    assert len(reading.units) == 1
    assert reading.units[0].contests[0].turnout.entitled == 200


def test_result_status_preliminary_final_unstated_and_conflicts(tmp_path: Path) -> None:
    """Requirement 4: heading and flag must agree; disagreement leaves unstated + note."""
    cases = [
        ("Vorläufiges Endergebnis", "true", "Status: vorl&auml;ufig", "preliminary", False),
        ("Endergebnis", "false", "Status: endg&uuml;ltig", "final", False),
        ("", None, "", "unstated", False),
        ("Endergebnis", "true", "Status: endg&uuml;ltig", "unstated", True),
        ("Vorläufiges Endergebnis", "false", "Status: vorl&auml;ufig", "unstated", True),
        ("Endergebnis", "false", "Status: vorl&auml;ufig", "unstated", True),
    ]
    for idx, (zw, vorl, about, expected_status, expect_conflict) in enumerate(cases):
        p = tmp_path / f"status_{idx}.js"
        p.write_text(_minimal_pcwahl_js(zw=zw, vorl=vorl, about=about), encoding="utf-8")
        reading = read_pcwahl_js(p, key=INVENTED_ARS, area_name="Neuburg am See")
        assert reading.result_status == expected_status
        conflict_notes = [
            n
            for n in reading.notes
            if n.code == "source_remark" and "Result status conflict" in n.message
        ]
        assert bool(conflict_notes) is expect_conflict


def test_pcwahl_turnout_share_mismatch_emits_note_with_both_figures(tmp_path: Path) -> None:
    """Requirement 5: printed turnout share disagreeing with recomputed share emits a note."""
    p = tmp_path / "bad_share.js"
    p.write_text(_minimal_pcwahl_js(wbges='"51,2"'), encoding="utf-8")
    reading = read_pcwahl_js(p, key=INVENTED_ARS, area_name="Neuburg am See")
    mismatches = [
        n for n in reading.notes if n.code == "source_remark" and "Share mismatch" in n.message
    ]
    assert len(mismatches) == 1
    assert "51,2" in mismatches[0].message
    assert "50.0" in mismatches[0].message or "50,0" in mismatches[0].message


def test_supplied_key_required_and_recorded(tmp_path: Path) -> None:
    """Requirement 10: missing key is refused; supplied key sets area_key_source='supplied'."""
    p = tmp_path / "nokey.js"
    p.write_text(_minimal_pcwahl_js(), encoding="utf-8")
    with pytest.raises(ElectionFileError, match="missing_area_key"):
        read_pcwahl_js(p, key=None)

    reading = read_pcwahl_js(p, key=INVENTED_ARS, area_name="Neuburg am See")
    assert reading.units[0].area_key == INVENTED_ARS
    assert reading.units[0].area_key_source == "supplied"
    assert any(
        n.code == "source_remark" and "Area key supplied" in n.message for n in reading.notes
    )


def test_multi_area_page_requires_area_name_for_municipality_key(tmp_path: Path) -> None:
    """Supplying a municipality key on a multi-municipality page without area_name fails."""
    html_page = (
        "<html><body><select name='gruppen'>"
        "<option value='0'>Alle</option>"
        "<option value='1'>Neuburg am See</option>"
        "<option value='2'>Altdorf</option>"
        "</select><script>\n"
        'titel = "Kreiswahl 2018";\n'
        'gemeinde = "Seelandkreis";\n'
        'zw = "Endergebnis";\n'
        "banz = 2; panz = 2;\n"
        'beznamen = new Array("Rathaus", "Dorfschule");\n'
        'pnamen = new Array("ALP", "BVP");\n'
        "gidx = new Array(0, 1, 2);\n"
        "gdata = new Array(1, 2);\n"
        "erg = new Array(60, 40, 100, 200, 50, 30, 80, 150);\n"
        "</script></body></html>"
    )
    p = tmp_path / "county.html"
    p.write_text(html_page, encoding="utf-8")
    with pytest.raises(ElectionFileError, match="missing_area_name"):
        read_pcwahl_html(p, key=INVENTED_ARS)

    r_muni = read_pcwahl_html(p, key=INVENTED_ARS, area_name="Neuburg am See")
    assert [u.printed_name for u in r_muni.units] == ["Rathaus"]
    r_county = read_pcwahl_html(p, key=INVENTED_COUNTY)
    assert len(r_county.units) == 2


def test_limit_max_file_bytes_exact_passes_and_plus_one_refused(tmp_path: Path) -> None:
    """Requirement 13: max_file_bytes allows exact size and refuses +1 byte."""
    data = _minimal_pcwahl_js().encode("utf-8")
    p = tmp_path / "size.js"
    p.write_bytes(data)

    ok_limits = LocalReaderLimits(max_file_bytes=len(data))
    assert (
        len(read_pcwahl_js(p, key=INVENTED_ARS, area_name="Neuburg am See", limits=ok_limits).units)
        == 1
    )

    tight = LocalReaderLimits(max_file_bytes=len(data) - 1)
    with pytest.raises(ElectionFileError, match="file_size_limit"):
        read_pcwahl_js(p, key=INVENTED_ARS, limits=tight)


def test_limit_max_line_chars_exact_passes_and_plus_one_refused(tmp_path: Path) -> None:
    """Requirement 13: max_line_chars allows exact max line and refuses +1 char."""
    js = _minimal_pcwahl_js()
    max_len = max(len(ln) for ln in js.splitlines())
    p = tmp_path / "line.js"
    p.write_text(js, encoding="utf-8")

    ok = LocalReaderLimits(max_line_chars=max_len)
    assert (
        len(read_pcwahl_js(p, key=INVENTED_ARS, area_name="Neuburg am See", limits=ok).units) == 1
    )

    tight = LocalReaderLimits(max_line_chars=max_len - 1)
    with pytest.raises(ElectionFileError, match="line_length_limit"):
        read_pcwahl_js(p, key=INVENTED_ARS, limits=tight)


def test_limit_max_tokens_exact_passes_and_plus_one_refused(tmp_path: Path) -> None:
    """Requirement 13: max_tokens allows exact token count and refuses +1 token."""
    js = _minimal_pcwahl_js()
    exact_tokens = len(tokenize_js(js, filename="tok.js"))
    p = tmp_path / "tok.js"
    p.write_text(js, encoding="utf-8")

    ok = LocalReaderLimits(max_tokens=exact_tokens)
    assert (
        len(read_pcwahl_js(p, key=INVENTED_ARS, area_name="Neuburg am See", limits=ok).units) == 1
    )

    tight = LocalReaderLimits(max_tokens=exact_tokens - 1)
    with pytest.raises(ElectionFileError, match="token_limit"):
        read_pcwahl_js(p, key=INVENTED_ARS, limits=tight)


def test_limit_max_rows_exact_passes_and_plus_one_refused(tmp_path: Path) -> None:
    """Requirement 13: max_rows allows exact row count and refuses +1 row (JS and HTML)."""
    p_js = tmp_path / "rows.js"
    p_js.write_text(_minimal_pcwahl_js(), encoding="utf-8")
    assert (
        len(
            read_pcwahl_js(
                p_js,
                key=INVENTED_ARS,
                area_name="Neuburg am See",
                limits=LocalReaderLimits(max_rows=1),
            ).units
        )
        == 1
    )

    js2 = (
        _minimal_pcwahl_js()
        .replace("banz = 1;", "banz = 2;")
        .replace(
            'beznamen = new Array("Rathaus (1.1)");',
            'beznamen = new Array("Rathaus (1.1)", "Schule (1.2)");',
        )
        .replace(
            "erg = new Array(60, 40, 100, 200);",
            "erg = new Array(60, 40, 100, 200, 50, 50, 100, 200);",
        )
    )
    p_js2 = tmp_path / "rows2.js"
    p_js2.write_text(js2, encoding="utf-8")
    with pytest.raises(ElectionFileError, match="row_limit"):
        read_pcwahl_js(p_js2, key=INVENTED_ARS, limits=LocalReaderLimits(max_rows=1))

    p_html = tmp_path / "rows.html"
    p_html.write_text(_minimal_html_table(), encoding="utf-8")
    assert (
        len(
            read_html_table(
                p_html, key=INVENTED_ARS, limits=LocalReaderLimits(max_rows=10)
            ).printed_totals
        )
        == 1
    )
    with pytest.raises(ElectionFileError, match="row_limit"):
        read_html_table(p_html, key=INVENTED_ARS, limits=LocalReaderLimits(max_rows=9))


def test_limit_max_columns_exact_passes_and_plus_one_refused(tmp_path: Path) -> None:
    """Requirement 13: max_columns allows exact column count and refuses +1 column (JS and HTML)."""
    p_js = tmp_path / "cols.js"
    p_js.write_text(_minimal_pcwahl_js(), encoding="utf-8")
    # panz=2 -> 2 options + voters + entitled = 4 columns
    assert (
        len(
            read_pcwahl_js(
                p_js,
                key=INVENTED_ARS,
                area_name="Neuburg am See",
                limits=LocalReaderLimits(max_columns=4),
            ).units
        )
        == 1
    )
    with pytest.raises(ElectionFileError, match="column_limit"):
        read_pcwahl_js(p_js, key=INVENTED_ARS, limits=LocalReaderLimits(max_columns=3))

    p_html = tmp_path / "cols.html"
    p_html.write_text(_minimal_html_table(), encoding="utf-8")
    assert (
        len(
            read_html_table(
                p_html, key=INVENTED_ARS, limits=LocalReaderLimits(max_columns=4)
            ).printed_totals
        )
        == 1
    )
    with pytest.raises(ElectionFileError, match="column_limit"):
        read_html_table(p_html, key=INVENTED_ARS, limits=LocalReaderLimits(max_columns=3))


def test_limit_max_nesting_exact_passes_and_plus_one_refused(tmp_path: Path) -> None:
    """Requirement 13: max_nesting allows exact nesting depth and refuses +1 level (JS and HTML)."""
    # JS nesting depth: new Array(60, ...) is depth 1
    p_js = tmp_path / "nest.js"
    p_js.write_text(_minimal_pcwahl_js(), encoding="utf-8")
    assert (
        len(
            read_pcwahl_js(
                p_js,
                key=INVENTED_ARS,
                area_name="Neuburg am See",
                limits=LocalReaderLimits(max_nesting=1),
            ).units
        )
        == 1
    )

    p_js_deep = tmp_path / "nest2.js"
    p_js_deep.write_text(
        _minimal_pcwahl_js(erg_expr="new Array(new Array(60, 40))"), encoding="utf-8"
    )
    with pytest.raises(ElectionFileError, match="nesting_limit"):
        read_pcwahl_js(p_js_deep, key=INVENTED_ARS, limits=LocalReaderLimits(max_nesting=1))

    # HTML nesting depth: html > body > table > tr > td = depth 5
    p_html = tmp_path / "nest.html"
    p_html.write_text(_minimal_html_table(), encoding="utf-8")
    assert (
        len(
            read_html_table(
                p_html, key=INVENTED_ARS, limits=LocalReaderLimits(max_nesting=5)
            ).printed_totals
        )
        == 1
    )
    with pytest.raises(ElectionFileError, match="nesting_limit"):
        read_html_table(p_html, key=INVENTED_ARS, limits=LocalReaderLimits(max_nesting=4))


def test_refusal_never_repeats_more_than_80_chars_of_file_content(tmp_path: Path) -> None:
    """Requirement 13: refusal messages cap echoed file content at 80 characters."""
    payload = "X" * 300
    js = _minimal_pcwahl_js(erg_expr=f"new Array({payload}, 1, 2, 3)")
    p = tmp_path / "long_payload.js"
    p.write_text(js, encoding="utf-8")

    with pytest.raises(ElectionFileError) as exc_info:
        read_pcwahl_js(p, key=INVENTED_ARS)
    msg = str(exc_info.value)
    assert "X" * (MAX_REFUSAL_SNIPPET_CHARS + 1) not in msg

    # Also test refusal on a 300-char bad integer in HTML table.
    p_html = tmp_path / "long_html.html"
    p_html.write_text(
        _minimal_html_table().replace("<td>60</td>", f"<td>{'Y' * 300}</td>"),
        encoding="utf-8",
    )
    with pytest.raises(ElectionFileError) as exc_html:
        read_html_table(p_html, key=INVENTED_ARS)
    assert "Y" * (MAX_REFUSAL_SNIPPET_CHARS + 1) not in str(exc_html.value)


def test_content_based_dispatch_ignores_filename_and_extension(tmp_path: Path) -> None:
    """Requirement 3: format detection uses file content, never filename or extension."""
    js_path = tmp_path / "opaque_payload_1.dat"
    js_path.write_text(_minimal_pcwahl_js(), encoding="utf-8")
    r_js = read_election_file(js_path, key=INVENTED_ARS, area_name="Neuburg am See")
    assert len(r_js.units) == 1

    html_path = tmp_path / "opaque_payload_2.txt"
    html_path.write_text(_minimal_html_table(), encoding="utf-8")
    r_html = read_election_file(html_path, key=INVENTED_ARS)
    assert len(r_html.printed_totals) == 1
    assert r_html.printed_totals[0].contests[0].turnout.valid == 96


def test_parse_pcwahl_assignments_decodes_escapes_and_entities() -> None:
    """Tokenizer decodes JS escapes and req_str_array decodes HTML entities safely."""
    from election_files.pcwahl_extract import req_str_array

    src = 'beznamen = new Array("Dorf&#44; Ost\\u00201");\nbanz = 1;\n'
    assigns = parse_pcwahl_assignments(tokenize_js(src, filename="t.js"), filename="t.js")
    names, _ = req_str_array(assigns, "beznamen", filename="t.js")
    assert names == ["Dorf, Ost 1"]
    assert assigns["banz"].value == 1
