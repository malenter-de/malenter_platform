"""Failing-first regression tests for Review 5 Group B: HTML M2, M3, M4, and L6."""

from __future__ import annotations

from pathlib import Path

import pytest

from election_files import ElectionFileError, read_html_table

pytestmark = pytest.mark.unit

NEUBURG_ARS = "010990001001"


def _html_doc(
    *,
    caption: str = "",
    alp_cell: str = "<td>60</td>",
    between_rows: str = "",
    after_table: str = "",
    include_total: bool = True,
) -> str:
    total_row = "<tr><td>Gesamt</td><td>100</td><td>100,0%</td></tr>" if include_total else ""
    valid_row = "<tr><td>Gültig</td><td>100</td><td>100,0%</td></tr>" if include_total else ""
    return (
        "<html><body><table>"
        f"{caption}"
        "<tr><td>Gemeindewahl 2008</td></tr>"
        "<tr><td></td><td>Anzahl</td><td>in %</td></tr>"
        "<tr><td>Wahlberechtigte</td><td>200</td><td></td></tr>"
        "<tr><td>Wähler/-innen</td><td>100</td><td>50,0%</td></tr>"
        f"{valid_row}"
        f"<tr><td>ALP</td>{alp_cell}<td>60,0%</td></tr>"
        f"{between_rows}"
        "<tr><td>BVP</td><td>40</td><td>40,0%</td></tr>"
        f"{total_row}"
        f"</table>{after_table}</body></html>"
    )


@pytest.mark.parametrize(
    ("case", "kwargs"),
    [
        ("embed_mid", {"between_rows": "<embed src=x>", "include_total": False}),
        (
            "embed_after",
            {"after_table": "<embed src=x><p>Vorläufiges Endergebnis</p>"},
        ),
        ("frame_mid", {"between_rows": "<frame src=x>", "include_total": False}),
    ],
)
def test_m2_embed_and_frame_never_swallow_following_rows_or_status(
    tmp_path: Path, case: str, kwargs: dict[str, object]
) -> None:
    """M2: void elements <embed>/<frame> are refused instead of swallowing the rest of the page."""
    p = tmp_path / f"{case}.htm"
    p.write_text(_html_doc(**kwargs), encoding="utf-8")  # type: ignore[arg-type]
    with pytest.raises(ElectionFileError, match=r"\[unsupported_style\].*line"):
        read_html_table(p, key=NEUBURG_ARS)


@pytest.mark.parametrize(
    "elem",
    ["datalist", "audio", "noframes", "del", "xyz", "svg", "select", "object"],
)
def test_m3_unlisted_html_element_refused_by_name_and_line(tmp_path: Path, elem: str) -> None:
    """M3: every HTML element outside the real-file allowlist is refused by name and line."""
    p = tmp_path / f"el_{elem}.htm"
    p.write_text(_html_doc(alp_cell=f"<td><{elem}>60</{elem}></td>"), encoding="utf-8")
    with pytest.raises(ElectionFileError) as exc_info:
        read_html_table(p, key=NEUBURG_ARS)
    msg = str(exc_info.value)
    assert "[unsupported_style]" in msg
    assert f"<{elem}>" in msg.lower()
    assert "line " in msg


def test_m4_caption_status_caption_remark_and_nested_table_text_are_not_lost(
    tmp_path: Path,
) -> None:
    """M4: <caption> status sets result_status; <caption> remarks and nested table text become notes."""
    p_status = tmp_path / "cap_status.htm"
    p_status.write_text(
        _html_doc(caption="<caption>Vorläufiges Endergebnis</caption>"), encoding="utf-8"
    )
    r_status = read_html_table(p_status, key=NEUBURG_ARS)
    assert r_status.result_status == "preliminary"

    p_rem = tmp_path / "cap_remark.htm"
    p_rem.write_text(_html_doc(caption="<caption>ohne Briefwahl</caption>"), encoding="utf-8")
    r_rem = read_html_table(p_rem, key=NEUBURG_ARS)
    assert any("ohne Briefwahl" in n.message for n in r_rem.notes)

    p_nested = tmp_path / "nested_remark.htm"
    p_nested.write_text(
        _html_doc(
            alp_cell="<td>60<table><tr><td>Hinweis: Bezirk 3 fehlt</td></tr></table></td>",
        ),
        encoding="utf-8",
    )
    r_nested = read_html_table(p_nested, key=NEUBURG_ARS)
    assert any("Hinweis: Bezirk 3 fehlt" in n.message for n in r_nested.notes)


@pytest.mark.parametrize(
    ("case", "alp_cell"),
    [
        ("bgcolor_red", "<td bgcolor=red><font color=red>60</font></td>"),
        ("bg_black", '<td style="background:black">60</td>'),
        ("bgcolor_hex_dark", '<td style="background-color:#000000">60</td>'),
        ("line_through", '<td style="text-decoration:line-through">60</td>'),
    ],
)
def test_l6_html_dark_background_bgcolor_and_line_through_refused(
    tmp_path: Path, case: str, alp_cell: str
) -> None:
    """L6: HTML bgcolor, dark/non-pastel backgrounds, and text-decoration:line-through are refused."""
    p = tmp_path / f"l6_{case}.htm"
    p.write_text(_html_doc(alp_cell=alp_cell), encoding="utf-8")
    with pytest.raises(ElectionFileError, match=r"\[unsupported_style\].*line"):
        read_html_table(p, key=NEUBURG_ARS)
