"""Synthetic local-format fixture writers (.js, .html, .htm, .pdf) for wahlen integration tests."""

from __future__ import annotations

import hashlib
from pathlib import Path


def _pdf_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _build_simple_pdf(
    *,
    width: float,
    height: float,
    texts: list[tuple[float, float, float, str]],
    lines: list[tuple[float, float, float, float]] = (),
) -> bytes:
    ops: list[str] = ["0 0 0 RG", "0 0 0 rg"]
    for x1, y1, x2, y2 in lines:
        ops.append(f"0.5 w {x1:.1f} {y1:.1f} m {x2:.1f} {y2:.1f} l S")
    for x, y, size, text in texts:
        ops.append(f"BT /F1 {size:.1f} Tf 1 0 0 1 {x:.1f} {y:.1f} Tm ({_pdf_escape(text)}) Tj ET")
    stream = ("\n".join(ops) + "\n").encode("latin-1")

    objs: list[bytes] = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        (
            f"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 {width:.1f} {height:.1f}] "
            "/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n"
        ).encode("ascii"),
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >> endobj\n",
        (
            f"5 0 obj << /Length {len(stream)} >> stream\n".encode("ascii")
            + stream
            + b"endstream endobj\n"
        ),
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return bytes(out)


def write_pcwahl_state_js(path: Path) -> str:
    """Write a synthetic PC-Wahl state-election .js file and return its SHA-256."""
    content = """
vorl=false;
var gemeinde="Kreis Muster";
var titel="Landtagswahl 2012";
var zw="Endergebnis";
var panz=2;
var zwpanz=2;
var banz=3;
var beznamen=new Array('Musterhausen 1 (16.15.16016.1)','Musterhausen 2 (16.15.16016.2)','Nachbardorf 1 (16.15.99999.1)');
var pnamen=new Array('CDU','SPD','Wähler/innen','Wahlberechtigte');
var zwpnamen=new Array('CDU','SPD','Wähler/innen','Wahlberechtigte');
var erg=new Array(70,48,120,200, 55,63,120,200, 40,30,72,150, 0);
var zwerg=new Array(65,53,120,200, 60,58,120,200, 35,35,72,150, 0);
var granz=2;
var gidx=new Array(0,2,3);
var gdata=new Array(1,2,3);
var befnamen=new Array('Endergebnis','Musterhausen','Nachbardorf');
var befnr=new Array(0,1,2);
"""
    path.write_text(content.strip() + "\n", encoding="cp1252")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_pcwahl_county_html(path: Path) -> str:
    """Write a synthetic PC-Wahl county-election .html file and return its SHA-256."""
    content = """<!DOCTYPE html>
<html><head><title>Kreistagswahl 2013</title></head><body>
<form><select>
<option value=0>Gesamt</option>
<option value=1>Musterhausen</option>
</select></form>
<script>
vorl=false;
var titel="Kreistagswahl 2013";
var zw="Endergebnis";
var panz=2;
var banz=3;
var beznamen=new Array('Musterhausen GW WK 1 bis 2','Musterhausen GW WK 3 bis 4','Nachbardorf WK 5');
var pnamen=new Array('CDU','SPD','Wähler/innen','Wahlberechtigte');
var erg=new Array(110,85,200,400, 90,105,200,380, 50,40,95,200, 0);
var granz=1;
var gidx=new Array(0,2);
var gdata=new Array(1,2);
</script></body></html>
"""
    path.write_text(content, encoding="cp1252")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_municipal_2008_htm(path: Path) -> str:
    """Write a synthetic municipal-2008 .htm table with seats and return its SHA-256."""
    content = """<!DOCTYPE html>
<html><head><title>Gemeindewahl 2008</title></head><body>
<table>
<tr><td>Gemeindewahl am 25.05.2008</td></tr>
<tr><td>Musterhausen</td></tr>
<tr><th>Partei</th><th>Stimmen</th><th>in %</th><th>Sitze</th></tr>
<tr><td>Wahlberechtigte</td><td>400</td><td></td><td></td></tr>
<tr><td>Wähler</td><td>240</td><td>60,0%</td><td></td></tr>
<tr><td>Ungültige Stimmen</td><td>4</td><td>1,7%</td><td></td></tr>
<tr><td>Gültige Stimmen</td><td>236</td><td>98,3%</td><td></td></tr>
<tr><td>CDU</td><td>130</td><td>55,1%</td><td>6</td></tr>
<tr><td>SPD</td><td>106</td><td>44,9%</td><td>5</td></tr>
<tr><td>Gesamt</td><td>236</td><td>100,0%</td><td>11</td></tr>
</table></body></html>
"""
    path.write_text(content, encoding="utf-8")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_municipal_2018_pdf(path: Path) -> str:
    """Write a synthetic municipal-2018 district PDF table and return its SHA-256."""
    xs = [20.0, 50.0, 170.0, 230.0, 290.0, 360.0, 420.0, 480.0, 540.0, 600.0]
    lines = [(x, 300.0, x, 530.0) for x in xs]
    texts = [
        (175.0, 510.0, 9.0, "Wahlb."),
        (235.0, 510.0, 9.0, "Wähler"),
        (295.0, 510.0, 9.0, "gemäß"),
        (365.0, 510.0, 9.0, "Ungült."),
        (425.0, 510.0, 9.0, "Gültige"),
        (485.0, 510.0, 9.0, "CDU"),
        (545.0, 510.0, 9.0, "SPD"),
        (25.0, 495.0, 9.0, "Nr"),
        (55.0, 495.0, 9.0, "Bereich"),
        (175.0, 495.0, 9.0, "A"),
        (235.0, 495.0, 9.0, "B"),
        (295.0, 495.0, 9.0, "B1+B2b"),
        (365.0, 495.0, 9.0, "C"),
        (425.0, 495.0, 9.0, "D"),
        (485.0, 495.0, 9.0, "D1"),
        (545.0, 495.0, 9.0, "D2"),
        (28.0, 475.0, 9.0, "1"),
        (55.0, 475.0, 9.0, "Dorf Nord"),
        (185.0, 475.0, 9.0, "200"),
        (245.0, 475.0, 9.0, "100"),
        (305.0, 475.0, 9.0, "100"),
        (375.0, 475.0, 9.0, "2"),
        (435.0, 475.0, 9.0, "98"),
        (495.0, 475.0, 9.0, "58"),
        (555.0, 475.0, 9.0, "40"),
        (28.0, 455.0, 9.0, "2"),
        (55.0, 455.0, 9.0, "Dorf Süd"),
        (185.0, 455.0, 9.0, "200"),
        (245.0, 455.0, 9.0, "100"),
        (305.0, 455.0, 9.0, "100"),
        (375.0, 455.0, 9.0, "2"),
        (435.0, 455.0, 9.0, "98"),
        (495.0, 455.0, 9.0, "42"),
        (555.0, 455.0, 9.0, "56"),
        (55.0, 435.0, 9.0, "Gesamt"),
        (185.0, 435.0, 9.0, "400"),
        (245.0, 435.0, 9.0, "200"),
        (305.0, 435.0, 9.0, "200"),
        (375.0, 435.0, 9.0, "4"),
        (435.0, 435.0, 9.0, "196"),
        (495.0, 435.0, 9.0, "100"),
        (555.0, 435.0, 9.0, "96"),
    ]
    path.write_bytes(_build_simple_pdf(width=842.0, height=595.0, texts=texts, lines=lines))
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_mayor_js(
    path: Path, *, title: str, status: str, c1: tuple[int, int], c2: tuple[int, int]
) -> str:
    """Write a synthetic PC-Wahl mayoral .js file and return its SHA-256."""
    v1 = c1[0] + c2[0] + 2
    v2 = c1[1] + c2[1] + 1
    content = f"""
vorl={"true" if "Vorl" in status else "false"};
var gemeinde="Musterhausen";
var titel="{title}";
var zw="{status}";
var panz=2;
var banz=2;
var beznamen=new Array('Dorf Nord (1.1)','Dorf Süd (1.2)');
var pnamen=new Array('Weber, Anna','Klein, Jonas','Wähler/innen','Wahlberechtigte');
var erg=new Array({c1[0]},{c2[0]},{v1},200, {c1[1]},{c2[1]},{v2},200, 0);
var granz=0;
var gidx=new Array(0);
var gdata=new Array(0);
var befnamen=new Array('{status}');
var befnr=new Array(0);
"""
    path.write_text(content.strip() + "\n", encoding="cp1252")
    return hashlib.sha256(path.read_bytes()).hexdigest()
