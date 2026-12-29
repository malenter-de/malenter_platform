"""Readers of the recount: the originals read with other means than ``election_files``.

``zipfile`` + ``csv`` for the federal archives, ``zipfile`` + ``xml`` for XLSX,
``xls2csv`` (catdoc) for XLS, ``html.parser`` and regular expressions for the
county pages, ``pdftotext`` for PDFs. Nothing here imports this project.
How one file is laid out is stated by the instance's ``recount.toml``.
"""

from __future__ import annotations

import csv
import html
import io
import re
import subprocess
import zipfile
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree

TURNOUT = ("entitled", "with_card", "voters", "invalid", "valid")
_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


@dataclass
class Figures:
    """What one row prints for one contest; a figure it does not print is absent."""

    turnout: dict[str, int] = field(default_factory=dict)
    votes: dict[str, int] = field(default_factory=dict)


@dataclass
class Row:
    """One polling district, or one printed total, of one source."""

    number: str
    name: str
    postal: bool
    contests: dict[str, Figures]


@dataclass
class Source:
    """What the recount read from one original."""

    districts: list[Row] = field(default_factory=list)
    totals: list[Row] = field(default_factory=list)
    seats: dict[str, object] = field(default_factory=dict)


def clean(label: str) -> str:
    """Join a header cell broken over several lines and collapse white space."""
    text = " ".join(label.replace("-\n", "").split())
    return text[:-1] if text.endswith('"') and '"' not in text[:-1] else text


def whole(text: str) -> int | None:
    """Read a printed count (``9.134`` is nine thousand; ``-125`` in correction rows); ``None`` when empty or dash."""
    text = text.strip()
    if not text or text in ("-", "–", "—", "_"):
        return None
    if not re.fullmatch(r"-?(\d+|\d{1,3}(\.\d{3})+)", text):
        raise ValueError(f"not a count: {text!r}")
    return int(text.replace(".", ""))


def _figures(turnout: dict[str, int | None], votes: dict[str, int | None]) -> Figures:
    return Figures(
        {k: v for k, v in turnout.items() if v is not None},
        {k: v for k, v in votes.items() if v is not None},
    )


def decode(raw: bytes) -> str:
    """Decode UTF-16 by its mark, else UTF-8, else Windows-1252."""
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252")


# --- Federal ZIP archives ----------------------------------------------------

_FEDERAL = {
    "entitled": r"Wahlberechtigte( \(A\))?",
    "with_card": r"Wahlberechtigte mit Sperrvermerk \(A2\)",
    "voters": r"(Wähler|Wählende)( \(B\))?",
}


def read_federal_zip(path: Path, *, ars: str) -> Source:
    """Read the district and municipality-total rows of one municipality from a federal ``*_wbz.zip``."""
    # Compared as numbers: one publisher year writes "01", another "1".
    land_want, kreis_want, gem_want = int(ars[:2]), int(ars[3:5]), int(ars[9:])
    by_district: dict[tuple[str, bool, int | None], Row] = {}
    by_total: dict[bool, Row] = {}
    with zipfile.ZipFile(path) as archive:
        members = [
            name
            for name in archive.namelist()
            if name.lower().endswith(".csv") and "leitband" not in name.lower()
        ]
        for member in members:
            text = decode(archive.read(member))
            separator = "\t" if text.count("\t") > text.count(";") else ";"
            table = list(csv.reader(io.StringIO(text, newline=""), delimiter=separator))
            start = next(
                i
                for i, r in enumerate(table)
                if "Land" in r and ("Gemeinde" in r or "Verbandsgemeinde und Gemeinde" in r)
            )
            header = [clean(cell) for cell in table[start]]
            columns = _federal_contests(header, member)
            is_muni_member = "gemeinden" in member.lower() or "Wahlbezirk" not in header
            has_shared = {
                name: next((h for h in header if re.fullmatch(pattern, h)), None)
                for name, pattern in _FEDERAL.items()
            }
            for cells in table[start + 1 :]:
                record = dict(zip(header, cells, strict=False))
                district = record.get("Regierungsbezirk", record.get("Reg.-Bezirk"))
                if district != ars[2]:
                    continue
                land_s = record.get("Land", "").strip()
                kreis_s = record.get("Kreis", "").strip()
                if not (land_s.isdigit() and int(land_s) == land_want):
                    continue
                if not (kreis_s.isdigit() and int(kreis_s) == kreis_want):
                    continue
                if "Gemeinde" in record:
                    gem_s = record["Gemeinde"].strip()
                    if not (gem_s.isdigit() and int(gem_s) == gem_want):
                        continue
                else:
                    vg_gem = record.get("Verbandsgemeinde und Gemeinde", "").strip()
                    if len(vg_gem) < 3 or not vg_gem[-3:].isdigit() or int(vg_gem[-3:]) != gem_want:
                        continue
                postal = record.get("Bezirksart", "").strip() == "5"
                shared = {
                    name: whole(record[h]) if h is not None else None
                    for name, h in has_shared.items()
                }
                if is_muni_member:
                    row = by_total.setdefault(postal, Row("", "", postal, {}))
                else:
                    number = record["Wahlbezirk"].strip()
                    ent = shared.get("entitled")
                    dkey = (number, postal, None if postal else ent)
                    if dkey not in by_district:
                        # Reuse existing row when a second CSV member adds another contest for the same district.
                        existing = [
                            r
                            for (num, po, _e), r in by_district.items()
                            if num == number
                            and po == postal
                            and not any(k in r.contests for k in columns)
                        ]
                        if len(existing) == 1:
                            row = existing[0]
                        else:
                            row = Row(number, "", postal, {})
                            by_district[dkey] = row
                    else:
                        row = by_district[dkey]
                for kind, (invalid, valid, options) in columns.items():
                    if kind in row.contests:
                        raise ValueError(f"{path.name}: district {row.number} twice for {kind}")
                    turnout = dict(shared)
                    turnout["invalid"] = whole(record[invalid])
                    turnout["valid"] = whole(record[valid])
                    votes = {name: whole(record[h]) for name, h in options.items()}
                    row.contests[kind] = _figures(turnout, votes)
    return Source(districts=list(by_district.values()), totals=list(by_total.values()))


def _federal_contests(header: list[str], member: str) -> dict[str, tuple[str, str, dict[str, str]]]:
    """``kind -> (invalid column, valid column, {option name: column})`` of one CSV member."""
    end = next(
        (
            i
            for i, h in enumerate(header)
            if h.startswith(("Ungekürzte", "Bezeichnung des", "Optional"))
        ),
        len(header),
    )
    header = header[:end]
    marks = (("first_vote", "E_", " - Erststimmen"), ("second_vote", "Z_", " - Zweitstimmen"))
    found: dict[str, tuple[str, str, dict[str, str]]] = {}
    for kind, prefix, suffix in marks:
        mine = {
            h.removeprefix(prefix).removesuffix(suffix): h
            for h in header
            if h.startswith(prefix) or h.endswith(suffix)
        }
        invalid = next((n for n in mine if n in ("Ungültige", "Ungültig")), None)
        if invalid is None:
            continue
        valid = next(n for n in mine if n in ("Gültige", "Gültig"))
        options = {n: h for n, h in mine.items() if n not in (invalid, valid)}
        found[kind] = (mine[invalid], mine[valid], options)
    if found:
        return found
    name = member.lower()
    kind = "single"
    if "erststimmen" in name:
        kind = "first_vote"
    elif "zweitstimmen" in name:
        kind = "second_vote"
    invalid = next(h for h in header if h.casefold() in ("ungültige", "ungültig"))
    valid = next(h for h in header if h.casefold() in ("gültige", "gültig"))
    options = {h: h for h in header[header.index(valid) + 1 :] if h}
    return {kind: (invalid, valid, options)}


# --- Spreadsheets and CSV ----------------------------------------------------


def column_index(letters: str) -> int:
    """``A`` is 0, ``AA`` is 26."""
    number = 0
    for char in letters:
        number = number * 26 + ord(char) - ord("A") + 1
    return number - 1


def xlsx_sheets(path: Path) -> dict[str, list[list[str]]]:
    """Every sheet of an XLSX workbook as rows of strings, read from its XML."""
    with zipfile.ZipFile(path) as book:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in book.namelist():
            root = ElementTree.fromstring(book.read("xl/sharedStrings.xml"))
            shared = ["".join(t.text or "" for t in si.iter(f"{_NS}t")) for si in root]
        relations = ElementTree.fromstring(book.read("xl/_rels/workbook.xml.rels"))
        targets = {r.get("Id"): r.get("Target", "") for r in relations}
        sheets: dict[str, list[list[str]]] = {}
        for sheet in ElementTree.fromstring(book.read("xl/workbook.xml")).iter(f"{_NS}sheet"):
            target = targets[sheet.get(_REL)].lstrip("/")
            if not target.startswith("xl/"):
                target = f"xl/{target}"
            rows: list[list[str]] = []
            for row in ElementTree.fromstring(book.read(target)).iter(f"{_NS}row"):
                cells: dict[int, str] = {}
                for cell in row.iter(f"{_NS}c"):
                    letters = re.match(r"[A-Z]+", cell.get("r", ""))
                    if letters is None:
                        raise ValueError(f"{path.name}: a cell without its reference")
                    value = cell.findtext(f"{_NS}v") or ""
                    if cell.get("t") == "s":
                        value = shared[int(value)]
                    elif cell.get("t") == "inlineStr":
                        value = "".join(t.text or "" for t in cell.iter(f"{_NS}t"))
                    cells[column_index(letters.group())] = value
                width = max(cells, default=-1) + 1
                position = int(row.get("r", len(rows) + 1)) - 1
                rows.extend([] for _ in range(position - len(rows)))
                rows.append([cells.get(i, "") for i in range(width)])
            sheets[sheet.get("name", "")] = rows
    return sheets


def xls_rows(path: Path) -> list[list[str]]:
    """The rows of an old XLS workbook's first sheet, converted by catdoc's ``xls2csv``."""
    text = subprocess.run(
        ["xls2csv", "-s", "cp1252", "-d", "utf-8", str(path)], capture_output=True, check=True
    ).stdout.decode("utf-8")
    return list(csv.reader(io.StringIO(text.split("\f", 1)[0], newline="")))


def _cell(row: list[str], index: int) -> str:
    return row[index] if index < len(row) else ""


def _selected(row: list[str], specs: list[tuple[int, dict]]) -> bool:
    """Whether any of the instance's marks picks the row."""
    for index, spec in specs:
        value = _cell(row, index).strip()
        if value.startswith(spec["prefix"]) if "prefix" in spec else value == spec["equals"]:
            return True
    return False


def _district(row: list[str], layout: dict, column: dict[str, int], contests: list) -> Row:
    shared = {name: whole(_cell(row, i)) for name, i in column.items()}
    figures: dict[str, Figures] = {}
    for kind, invalid, valid, options in contests:
        turnout = dict(shared)
        turnout["invalid"] = whole(_cell(row, invalid))
        turnout["valid"] = whole(_cell(row, valid))
        votes = {name: whole(_cell(row, i)) for i, name in options}
        figures[kind] = _figures(turnout, votes)
    name = _cell(row, layout["_name"]).strip() if "_name" in layout else ""
    mark = layout.get("postal")
    postal = mark is not None and mark["contains"] in _cell(row, mark["_at"])
    return Row(_cell(row, layout["_number"]).strip()[-3:], name, postal, figures)


def read_letters(rows: list[list[str]], layout: dict) -> Source:
    """A table without a usable header: the publisher's description names the columns."""
    layout = dict(layout)
    layout["_number"] = column_index(layout["number"])
    layout["_name"] = column_index(layout["name"])
    column = {k: column_index(v) for k, v in layout["turnout"].items()}
    contests = [
        (
            c["kind"],
            column_index(c["invalid"]),
            column_index(c["valid"]),
            [(column_index(c["first"]) + i, name) for i, name in enumerate(c["options"])],
        )
        for c in layout["contest"]
    ]
    match = [(column_index(m["column"]), m) for m in layout["match"]]
    return Source(
        districts=[
            _district(row, layout, column, contests) for row in rows if _selected(row, match)
        ]
    )


def read_coded(rows: list[list[str]], layout: dict, names: dict[str, str] | None = None) -> Source:
    """A table whose header row holds the column codes (``A``, ``D1``) or full titles.

    ``names`` maps an option's code to its name; without it the row
    ``layout["name_row"]`` of the same table holds the names.
    """
    layout = dict(layout)
    start = next(i for i, row in enumerate(rows) if layout["turnout"]["entitled"] in row)
    codes = [code.strip() for code in rows[start]]
    title = [clean(cell) for cell in rows[layout.get("header_row", start)]]

    def at(label: str) -> int:
        return codes.index(label) if label in codes else title.index(label)

    layout["_number"] = at(layout["number"])
    if "name" in layout:
        layout["_name"] = at(layout["name"])
    if "postal" in layout:
        layout["postal"] = {**layout["postal"], "_at": at(layout["postal"]["column"])}
    column = {k: codes.index(v) for k, v in layout["turnout"].items()}
    contests = []
    for contest in layout["contest"]:
        options = []
        for i, code in enumerate(codes):
            if not re.fullmatch(f"{contest['option_prefix']}\\d+", code):
                continue
            if names is None:
                label = clean(_cell(rows[layout["name_row"]], i).split("\nErststimmen")[0])
                label = label.removesuffix(" Erststimmen").removesuffix(" Zweitstimmen")
            else:
                label = names.get(code, code)
            options.append((i, label))
        contests.append(
            (
                contest["kind"],
                codes.index(contest["invalid"]),
                codes.index(contest["valid"]),
                options,
            )
        )
    match = [(at(m["column"]), m) for m in layout["match"]]
    return Source(
        districts=[
            _district(row, layout, column, contests)
            for row in rows[start + 1 :]
            if _selected(row, match)
        ]
    )


def companion_names(path: Path, spec: dict) -> dict[str, str]:
    """``column code -> option name`` from the field description beside a portal CSV."""
    rows = xlsx_sheets(path)[spec["sheet"]]
    if "code_row" in spec:
        titles, codes = rows[spec["name_row"]], rows[spec["code_row"]]
        return {
            code.strip(): clean(_cell(titles, i))
            for i, code in enumerate(codes)
            if re.fullmatch(r"[DF]\d+", code.strip()) and _cell(titles, i).strip()
        }
    names: dict[str, str] = {}
    current = ""
    for row in rows:
        current = _cell(row, 1).strip() or current
        if current == spec["key"] and _cell(row, 2).strip():
            names[_cell(row, 2).strip()] = clean(_cell(row, 4))
    if not names:
        raise ValueError(f"{path.name}: no field names for {spec['key']}")
    return names


def csv_rows(path: Path) -> list[list[str]]:
    """The rows of a semicolon CSV."""
    return list(csv.reader(io.StringIO(decode(path.read_bytes()), newline=""), delimiter=";"))


def read_group_total(rows: list[list[str]], layout: dict) -> Source:
    """A table with one row per municipality and three columns per option: votes, women, men."""
    row = next(
        r for r in rows if _cell(r, column_index(layout["match"]["column"])) == layout["equals"]
    )
    titles = rows[layout["name_row"]]
    turnout = {k: whole(_cell(row, column_index(v))) for k, v in layout["turnout"].items()}
    votes: dict[str, int | None] = {}
    groups: dict[str, tuple[int, int]] = {}
    for i in range(column_index(layout["first"]), len(row), 3):
        name = clean(_cell(titles, i + 1))
        count = whole(_cell(row, i))
        if not name or not count:
            continue
        votes[name] = count
        groups[name] = (whole(_cell(row, i + 1)) or 0, whole(_cell(row, i + 2)) or 0)
    seats = {
        "regular": whole(_cell(row, column_index(layout["seats_regular"]))),
        "total": whole(_cell(row, column_index(layout["seats_total"]))),
        "women_men": groups,
    }
    total = Row("", "total", False, {layout["kind"]: _figures(turnout, votes)})
    return Source(totals=[total], seats=seats)


def read_summary_total(rows: list[list[str]], layout: dict) -> Source:
    """A municipality-per-row summary table with explicit column letters and dashes for None."""
    col_i = column_index(layout["match"]["column"])
    want = layout["equals"].strip()
    row = next(r for r in rows if _cell(r, col_i).strip() == want)
    turnout = {k: whole(_cell(row, column_index(v))) for k, v in layout["turnout"].items()}
    start = column_index(layout["first"])
    votes = {name: whole(_cell(row, start + i)) for i, name in enumerate(layout["options"])}
    total = Row("", "total", False, {layout["kind"]: _figures(turnout, votes)})
    return Source(totals=[total])


# --- PC-Wahl pages and scripts ------------------------------------------------


def _array(text: str, name: str) -> str:
    found = re.search(rf"(?<![\w]){name}=new Array\((.*?)\);", text, flags=re.DOTALL)
    if found is None:
        raise ValueError(f"no array {name}")
    return found.group(1)


def _strings(body: str) -> list[str]:
    out = []
    for single, double in re.findall(r"""'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)\"""", body):
        raw = single or double
        raw = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), raw)
        out.append(html.unescape(raw))
    return out


def read_pcwahl(path: Path, layout: dict) -> Source:
    """District rows of the arrays a PC-Wahl page draws its table from."""
    text = decode(path.read_bytes())
    districts = _strings(_array(text, "beznamen"))
    pattern = re.compile(layout["row"])
    wanted = {i: m for i, name in enumerate(districts) if (m := pattern.search(name))}
    rows = {
        i: Row(m.group(1) if m.groups() else "", districts[i], False, {}) for i, m in wanted.items()
    }
    for contest in layout["contest"]:
        names = _strings(_array(text, contest["names"]))
        values = [int(v) for v in _array(text, contest["values"]).split(",") if v.strip()]
        width = len(names)
        if not names[-2].startswith("Wähler") or not names[-1].startswith("Wahlbe"):
            raise ValueError(f"{path.name}: {contest['names']} does not end in voters and entitled")
        for i, row in rows.items():
            cells = values[i * width : (i + 1) * width]
            row.contests[contest["kind"]] = _figures(
                {"voters": cells[-2], "entitled": cells[-1]},
                dict(zip(names[:-2], cells[:-2], strict=True)),
            )
    return Source(districts=list(rows.values()))


# --- A plain HTML result table ------------------------------------------------


class _Cells(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self._cell: list[str] | None = None

    def handle_starttag(self, tag: str, _attrs: list) -> None:
        if tag == "tr":
            self.rows.append([])
        elif tag == "td" and self.rows:
            self._cell = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "td" and self._cell is not None:
            self.rows[-1].append(" ".join("".join(self._cell).split()))
            self._cell = None

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)


def read_html_total(path: Path, layout: dict) -> Source:
    """A page printing one table for the municipality: turnout lines, then votes and seats."""
    parser = _Cells()
    parser.feed(decode(path.read_bytes()))
    labels = {v: k for k, v in layout["turnout"].items()}
    turnout: dict[str, int | None] = {}
    votes: dict[str, int | None] = {}
    seats: dict[str, object] = {}
    by_name: dict[str, int] = {}
    for row in parser.rows:
        cells = [c for c in row if c]
        if len(cells) < 2:
            continue
        label, value = cells[0], cells[1]
        if label in labels:
            turnout[labels[label]] = whole(value)
        elif label == "Gesamt" and turnout:
            seats["total"] = whole(cells[-1])
        elif "valid" in turnout and "total" not in seats and re.fullmatch(r"[\d.]+", value):
            votes[label] = whole(value)
            if len(cells) == 4:
                by_name[label] = int(cells[3])
    seats["by_name"] = by_name
    total = Row("", "total", False, {layout["kind"]: _figures(turnout, votes)})
    return Source(totals=[total], seats=seats)


# --- PDF tables ---------------------------------------------------------------


def pdf_text(path: Path) -> str:
    """The text of a PDF with its columns kept, from ``pdftotext -layout``."""
    return subprocess.run(
        ["pdftotext", "-layout", str(path), "-"], capture_output=True, check=True
    ).stdout.decode("utf-8")


def parse_pdf_table(text: str, layout: dict) -> Source:
    """District lines (number, name, counts) and the printed total line."""
    columns = layout["columns"]
    source = Source()
    for line in text.splitlines():
        tokens = line.split()
        if not tokens:
            continue
        total = tokens[0].startswith("Gesamt")
        if not total and not tokens[0].isdigit():
            continue
        body = tokens[1:]
        cut = next((i for i, t in enumerate(body) if "%" in t or "," in t), len(body))
        body = body[:cut]
        counts = 0
        while counts < len(body) and re.fullmatch(r"[\d.]+", body[-1 - counts]):
            counts += 1
        name = " ".join(body[: len(body) - counts])
        if counts != len(columns) or (not total and not name):
            continue
        values = dict(zip(columns, map(whole, body[len(body) - counts :]), strict=True))
        figures = _figures(
            {k: values[k] for k in TURNOUT if k in values},
            {k.removeprefix("="): v for k, v in values.items() if k.startswith("=")},
        )
        row = Row("" if total else tokens[0], name, False, {layout["kind"]: figures})
        (source.totals if total else source.districts).append(row)
    return source
