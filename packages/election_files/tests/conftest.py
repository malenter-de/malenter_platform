"""Fixtures for ``election_files`` tests: five invented federal election forms.

No real municipality, key or archived file is copied into the repository. Every
fixture builds a small ZIP archive for the invented municipality "Neuburg am See"
(state 99, district 77, association 0042, municipality 042) alongside a neighbour
"Altdorf" (990770099099) so key filtering and full-archive reads are both tested.
"""

from __future__ import annotations

import os
import re
import zipfile
from pathlib import Path

import pytest

INVENTED_ARS = "990770042042"
INVENTED_AGS = "99077042"
INVENTED_KEY11 = "99077000042"
NEIGHBOUR_ARS = "990770099099"

_MANIFEST_DIR_RE = re.compile(r"^\s*-\s*dir:\s*'(?P<dir>[^']+)'")
_MANIFEST_ZIP_RE = re.compile(r"^\s*-\s*file:\s*'(?P<file>[^']+\.zip)'")


def _discover_manifest_archive_rels(archive_root: Path) -> list[str]:
    manifest = archive_root / "manifest.yaml"
    if not manifest.is_file():
        return []
    rels: list[str] = []
    current_dir: str | None = None
    for line in manifest.read_text(encoding="utf-8").splitlines():
        dir_match = _MANIFEST_DIR_RE.match(line)
        if dir_match:
            current_dir = dir_match.group("dir")
            continue
        zip_match = _MANIFEST_ZIP_RE.match(line)
        if zip_match and current_dir is not None:
            rels.append(f"{current_dir}/{zip_match.group('file')}")
    return rels


def pytest_generate_tests(metafunc: pytest.Metafunc) -> None:
    """Parametrize per-archive system proof tests once per manifest ZIP."""
    if "archive_rel" not in metafunc.fixturenames:
        return
    raw = os.environ.get("ELECTION_FILES_FEDERAL_ARCHIVE")
    if raw:
        root = Path(raw).expanduser()
        if root.is_dir():
            rels = _discover_manifest_archive_rels(root)
            if rels:
                metafunc.parametrize("archive_rel", rels, ids=rels)
                return
    metafunc.parametrize("archive_rel", [None], ids=["no-archive"])


@pytest.fixture(scope="session")
def federal_archive() -> Path:
    """Return the path to the archived federal polling-district ZIP folder, or skip."""
    raw = os.environ.get("ELECTION_FILES_FEDERAL_ARCHIVE")
    if not raw:
        pytest.skip("ELECTION_FILES_FEDERAL_ARCHIVE is not set")
    path = Path(raw).expanduser()
    if not path.is_dir():
        pytest.skip(f"ELECTION_FILES_FEDERAL_ARCHIVE does not exist: {path}")
    return path


@pytest.fixture(scope="session")
def statistik_nord_archive() -> Path:
    """Return the path to the archived STATISTIK_NORD/WAHLEN_SH folder, or skip."""
    raw = os.environ.get("ELECTION_FILES_STATISTIK_NORD_ARCHIVE")
    if not raw:
        pytest.skip("ELECTION_FILES_STATISTIK_NORD_ARCHIVE is not set")
    path = Path(raw).expanduser()
    if not path.is_dir():
        pytest.skip(f"ELECTION_FILES_STATISTIK_NORD_ARCHIVE does not exist: {path}")
    return path


@pytest.fixture(scope="session")
def wahlen_sh_archive() -> Path:
    """Return the path to the archived WAHLEN_SH/WAHLBEZIRKE folder, or skip."""
    raw = os.environ.get("ELECTION_FILES_WAHLEN_SH_ARCHIVE")
    if not raw:
        pytest.skip("ELECTION_FILES_WAHLEN_SH_ARCHIVE is not set")
    path = Path(raw).expanduser()
    if not path.is_dir():
        pytest.skip(f"ELECTION_FILES_WAHLEN_SH_ARCHIVE does not exist: {path}")
    return path


@pytest.fixture(scope="session")
def kreis_ploen_archive() -> Path:
    """Return the path to the archived KREIS_PLOEN/LANDTAGSWAHL folder, or skip."""
    raw = os.environ.get("ELECTION_FILES_KREIS_PLOEN_ARCHIVE")
    if not raw:
        pytest.skip("ELECTION_FILES_KREIS_PLOEN_ARCHIVE is not set")
    path = Path(raw).expanduser()
    if not path.is_dir():
        pytest.skip(f"ELECTION_FILES_KREIS_PLOEN_ARCHIVE does not exist: {path}")
    return path


@pytest.fixture(scope="session")
def kreis_oh_archive() -> Path:
    """Return the path to the archived KREIS_OH/WAHLEN folder, or skip."""
    raw = os.environ.get("ELECTION_FILES_KREIS_OH_ARCHIVE")
    if not raw:
        pytest.skip("ELECTION_FILES_KREIS_OH_ARCHIVE is not set")
    path = Path(raw).expanduser()
    if not path.is_dir():
        pytest.skip(f"ELECTION_FILES_KREIS_OH_ARCHIVE does not exist: {path}")
    return path


@pytest.fixture(scope="session")
def malente_archive() -> Path:
    """Return the path to the archived MALENTE_DE/WAHLEN folder, or skip."""
    raw = os.environ.get("ELECTION_FILES_MALENTE_ARCHIVE")
    if not raw:
        pytest.skip("ELECTION_FILES_MALENTE_ARCHIVE is not set")
    path = Path(raw).expanduser()
    if not path.is_dir():
        pytest.skip(f"ELECTION_FILES_MALENTE_ARCHIVE does not exist: {path}")
    return path


@pytest.fixture(scope="session")
def gerda_archive() -> Path:
    """Return the path to the archived GERDA/WAHLDATEIEN_SH folder, or skip."""
    raw = os.environ.get("ELECTION_FILES_GERDA_ARCHIVE")
    if not raw:
        pytest.skip("ELECTION_FILES_GERDA_ARCHIVE is not set")
    path = Path(raw).expanduser()
    if not path.is_dir():
        pytest.skip(f"ELECTION_FILES_GERDA_ARCHIVE does not exist: {path}")
    return path


@pytest.fixture(scope="session")
def statistische_bibliothek_archive() -> Path:
    """Return the path to the archived STATISTISCHE_BIBLIOTHEK/WAHLBERICHTE_SH folder, or skip."""
    raw = os.environ.get("ELECTION_FILES_STATISTISCHE_BIBLIOTHEK_ARCHIVE")
    if not raw:
        pytest.skip("ELECTION_FILES_STATISTISCHE_BIBLIOTHEK_ARCHIVE is not set")
    path = Path(raw).expanduser()
    if not path.is_dir():
        pytest.skip(f"ELECTION_FILES_STATISTISCHE_BIBLIOTHEK_ARCHIVE does not exist: {path}")
    return path


@pytest.fixture(scope="session")
def bundeswahlleiterin_laender_archive() -> Path:
    """Return the path to the archived BUNDESWAHLLEITERIN/WAHLERGEBNISSE_LAENDER folder, or skip."""
    raw = os.environ.get("ELECTION_FILES_BUNDESWAHLLEITERIN_LAENDER_ARCHIVE")
    if not raw:
        pytest.skip("ELECTION_FILES_BUNDESWAHLLEITERIN_LAENDER_ARCHIVE is not set")
    path = Path(raw).expanduser()
    if not path.is_dir():
        pytest.skip(f"ELECTION_FILES_BUNDESWAHLLEITERIN_LAENDER_ARCHIVE does not exist: {path}")
    return path


def write_zip(path: Path, members: dict[str, bytes]) -> Path:
    """Write an in-memory mapping of ``member_name -> bytes`` into a ZIP file."""
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return path


@pytest.fixture
def make_zip(tmp_path: Path):
    """Return a helper creating a ZIP archive under ``tmp_path``."""

    def _make(filename: str, members: dict[str, bytes]) -> Path:
        return write_zip(tmp_path / filename, members)

    return _make


@pytest.fixture
def form_1983_zip(tmp_path: Path) -> Path:
    return build_form_1983_zip(tmp_path)


@pytest.fixture
def form_1990_zip(tmp_path: Path) -> Path:
    return build_form_1990_zip(tmp_path)


@pytest.fixture
def form_1998_zip(tmp_path: Path) -> Path:
    return build_form_1998_zip(tmp_path)


@pytest.fixture
def form_ew09_zip(tmp_path: Path) -> Path:
    return build_form_ew09_zip(tmp_path)


@pytest.fixture
def form_2025_zip(tmp_path: Path) -> Path:
    return build_form_2025_zip(tmp_path)


@pytest.fixture
def form_two_file_paired_zip(tmp_path: Path) -> Path:
    return build_form_two_file_paired_zip(tmp_path)


@pytest.fixture
def form_2021_ez_zip(tmp_path: Path) -> Path:
    return build_form_2021_ez_zip(tmp_path)


def build_form_1983_zip(directory: Path) -> Path:
    """Form 1 (1983 style): UTF-8 BOM, 8-digit AGS, A+A2 only, municipality Erststimmen, Hinweise."""
    erst = (
        "(c) Test Publisher, 2018\n"
        "\n"
        "Ergebnisse der Wahlbezirksstatistik zur Bundestagswahl 1983 (Erststimmen nach Gemeinden)\n"
        "\n"
        '"Satzart";"Wahlkreis";"Land";"Regierungsbezirk";"Kreis";"Gemeinde";'
        '"Gemeindegröße";"evangelische Bevölkerung";"Anteil Selbstständige und Mithelfende";'
        '"Anteil Beamte und Angestellte";"Bezirksart";"Wahlberechtigte (A)";'
        '"Wahlberechtigte mit Sperrvermerk (A2)";"Wähler (B)";"Ungültige";"Gültige";'
        '"ALP";"BVP";"CVP";"Übrige"\n'
        '"2";"901";"99";"0";"77";"042";"31";"50";"10";"40";"0";500;60;350;5;345;150;120;70;5\n'
        '"2";"901";"99";"0";"77";"042";"31";"50";"10";"40";"5";0;0;55;1;54;24;20;9;1\n'
        '"2";"901";"99";"0";"77";"099";"21";"50";"10";"40";"0";200;20;150;2;148;60;60;28;0\n'
    ).encode("utf-8-sig")

    # Includes the real-world stray trailing quote on 'Wahlberechtigte (A)"'.
    zweit = (
        "(c) Test Publisher, 2018\n"
        "\n"
        "Ergebnisse der Wahlbezirksstatistik zur Bundestagswahl 1983 (Zweitstimmen)\n"
        "\n"
        '"Wahlkreis";"Land";"Regierungsbezirk";"Kreis";"Gemeinde";"Wahlbezirk";"Bezirksart";'
        'Wahlberechtigte (A)";"Wahlberechtigte mit Sperrvermerk (A2)";"Wähler (B)";'
        '"Ungültige";"Gültige";"ALP";"BVP";"CVP";"Übrige"\n'
        '"901";"99";"0";"77";"042";"000010";"0";260;32;185;3;182;80;62;38;2\n'
        '"901";"99";"0";"77";"042";"000020";"0";240;28;165;2;163;70;58;32;3\n'
        '"901";"99";"0";"77";"042";"999990";"5";0;0;55;1;54;22;21;10;1\n'
        '"901";"99";"0";"77";"099";"000010";"0";200;20;150;2;148;60;60;28;0\n'
    ).encode("utf-8-sig")

    leitband = (
        "(c) Test Publisher, 2018\n"
        "\n"
        "Ergebnisse der Wahlbezirksstatistik zur Bundestagswahl 1983 (Leitband)\n"
        "\n"
        '"Satzart";"Wahlkreis";"Land";"Regierungsbezirk";"Kreis";"Gemeinde";'
        '"Gemeindegröße";"evangelische Bevölkerung";"Anteil Selbstständige und Mithelfende";'
        '"Anteil Beamte und Angestellte";"Name";"Bemerkungen"\n'
        '"1";"901";"99";"0";"77";"042";"31";"50";"10";"40";"NEUBURG AM SEE ";""\n'
        '"1";"901";"99";"0";"77";"099";"21";"50";"10";"40";"ALTDORF";""\n'
        '"7";"000";"99";"0";"77";"000";"00";"00";"00";"00";"SEELANDKREIS (901)";""\n'
        '"8";"901";"99";"0";"00";"000";"00";"00";"00";"00";"SEELAND - NORD";""\n'
    ).encode("utf-8-sig")

    hinweise = (
        "Hinweise zur Wahlbezirksstatistik zur Bundestagswahl 1983\n"
        "\n"
        "Die Zahlen wurden dahingehend überprüft, dass sich durch Summierung das amtliche\n"
        "Endergebnis ergibt. Aus Kostengründen haben wir stattdessen die Wahlbezirks-\n"
        "ergebnisse mit rechnerischen Methoden an das amtliche Ergebnis angepasst.\n"
    ).encode()

    return write_zip(
        directory / "form_1983.zip",
        {
            "BTW83_Erststimmen_Gemeinden.csv": erst,
            "BTW83_Zweitstimmen_Wahlbezirke.csv": zweit,
            "BTW83_Leitband.csv": leitband,
            "BTW80_87_Hinweise_Wbz.txt": hinweise,
        },
    )


def build_form_1990_zip(directory: Path) -> Path:
    """Form 2 (1990 style): combined VG+Gem column, A1/A2/A3/B1, duplicate 100000 district."""
    erst = (
        "(c) Test Publisher, 2018\n"
        "\n"
        "Ergebnisse der Wahlbezirksstatistik zur Bundestagswahl 1990 (Erststimmen nach Gemeinden)\n"
        "\n"
        '"Wahlkreis";"Land";"Regierungsbezirk";"Kreis";"Verbandsgemeinde und Gemeinde";'
        '"Wahlbezirk";"Bezirksart";"Wahlberechtigte (A)";'
        '"Wahlberechtigte ohne Sperrvermerk (A1)";"Wahlberechtigte mit Sperrvermerk (A2)";'
        '"Wahlberechtigte nach § 25 Abs. 2 BWO (A3)";"Wähler (B)";"Wähler mit Wahlschein (B1)";'
        '"Ungültig";"Gültig";"ALP";"BVP";"Übrige"\n'
        '"901";"99";"0";"77";"000042";"000000";"0";600;517;80;3;410;12;4;406;220;180;6\n'
        '"901";"99";"0";"77";"000042";"000000";"5";0;0;0;0;75;75;1;74;40;32;2\n'
        '"901";"99";"0";"77";"000099";"000000";"0";210;190;20;0;140;0;2;138;70;65;3\n'
    ).encode("utf-8-sig")

    # Two ballot-box districts share number 100000 (1987 numbering fault).
    zweit = (
        "(c) Test Publisher, 2018\n"
        "\n"
        "Ergebnisse der Wahlbezirksstatistik zur Bundestagswahl 1990 (Zweitstimmen)\n"
        "\n"
        '"Wahlkreis";"Land";"Regierungsbezirk";"Kreis";"Verbandsgemeinde und Gemeinde";'
        '"Wahlbezirk";"Bezirksart";"Wahlberechtigte (A)";'
        '"Wahlberechtigte ohne Sperrvermerk (A1)";"Wahlberechtigte mit Sperrvermerk (A2)";'
        '"Wahlberechtigte nach § 25 Abs. 2 BWO (A3)";"Wähler (B)";"Wähler mit Wahlschein (B1)";'
        '"Ungültig";"Gültig";"ALP";"BVP";"CVP"\n'
        '"901";"99";"0";"77";"000042";"100000";"0";310;267;40;3;215;11;2;213;110;90;13\n'
        '"901";"99";"0";"77";"000042";"100000";"0";290;250;40;0;195;1;2;193;100;80;13\n'
        '"901";"99";"0";"77";"000042";"999990";"5";0;0;0;0;75;75;1;74;38;30;6\n'
        '"901";"99";"0";"77";"000099";"010000";"0";210;190;20;0;140;0;2;138;70;60;8\n'
    ).encode("utf-8-sig")

    leitband = (
        "(c) Test Publisher, 2018\n"
        "\n"
        "Ergebnisse der Wahlbezirksstatistik zur Bundestagswahl 1990 (Leitband)\n"
        "\n"
        '"Wahlkreis";"Land";"Regierungsbezirk";"Kreis";"Verbandsgemeinde";"Gemeinde";"Name";"Gemeindegröße"\n'
        '"000";"99";"0";"00";"000";"000";"TESTLAND";"00"\n'
        '"000";"99";"0";"77";"000";"000";"SEELANDKREIS (901)";"00"\n'
        '"901";"99";"0";"00";"000";"000";"SEELAND - NORD";"00"\n'
        '"901";"99";"0";"77";"000";"042";"NEUBURG AM SEE";"09"\n'
        '"901";"99";"0";"77";"000";"099";"ALTDORF";"05"\n'
    ).encode("utf-8-sig")

    hinweise = (
        "Hinweise zur Wahlbezirksstatistik zur Bundestagswahl 1990\n"
        "\n"
        "Die Zahlen wurden überprüft, dass sich durch Summierung das amtliche Endergebnis ergibt.\n"
        "\n"
        "Die Daten zu den Wahlberechtigten ohne und mit Wahlscheinvermerk weichen teilweise geringfügig ab.\n"
    ).encode()

    return write_zip(
        directory / "form_1990.zip",
        {
            "BTW90_Erststimmen_Gemeinden.csv": erst,
            "BTW90_Zweitstimmen_Wahlbezirke.csv": zweit,
            "BTW90_Leitband.csv": leitband,
            "BTW90_Hinweise_Wbz.txt": hinweise,
        },
    )


def build_form_1998_zip(directory: Path) -> Path:
    """Form 3 (1998 style): cp1252, 4-digit VG, solo Erststimmen total, two postal units, blank cell."""
    erst = (
        "(c) Test Publisher, 2018\n"
        "\n"
        "Ergebnisse der Wahlbezirksstatistik zur Bundestagswahl 1998 (Erststimmen nach Gemeinden)\n"
        "\n"
        '"Wahlkreis";"Land";"Regierungsbezirk";"Kreis";"Verbandsgemeinde";"Gemeinde";"Bezirksart";'
        '"Wahlberechtigte (A)";"Wahlberechtigte ohne Sperrvermerk (A1)";'
        '"Wahlberechtigte mit Sperrvermerk (A2)";"Wahlberechtigte nach § 25 Abs. 2 BWO (A3)";'
        '"Wähler (B)";"Wähler mit Wahlschein (B1)";"Ungültig";"Gültig";"ALP";"GRÜNE";"ödp";"Übrige"\n'
        '"901";"99";"0";"77";"0000";"042";"0";640;540;100;0;520;92;5;515;250;150;100;15\n'
        '"901";"99";"0";"77";"0000";"099";"0";220;200;20;0;160;18;1;159;90;40;25;4\n'
    ).encode("cp1252")

    # Includes two separate postal districts (like 2021) and one empty option cell (null != 0).
    zweit = (
        "(c) Test Publisher, 2018\n"
        "\n"
        "Ergebnisse der Wahlbezirksstatistik zur Bundestagswahl 1998 (Zweitstimmen)\n"
        "\n"
        '"Wahlkreis";"Land";"Regierungsbezirk";"Kreis";"Verbandsgemeinde";"Gemeinde";"Wahlbezirk";'
        '"Bezirksart";"Wahlberechtigte (A)";"Wahlberechtigte ohne Sperrvermerk (A1)";'
        '"Wahlberechtigte mit Sperrvermerk (A2)";"Wahlberechtigte nach § 25 Abs. 2 BWO (A3)";'
        '"Wähler (B)";"Wähler mit Wahlschein (B1)";"Ungültig";"Gültig";"ALP";"GRÜNE";"ödp"\n'
        '"901";"99";"0";"77";"0000";"042";"000001";"0";640;540;100;0;428;2;3;425;210;130;85\n'
        '"901";"99";"0";"77";"0000";"042";"000901";"5";0;0;0;0;50;50;1;49;25;24;\n'
        '"901";"99";"0";"77";"0000";"042";"000902";"5";0;0;0;0;42;42;0;42;20;12;10\n'
        '"901";"99";"0";"77";"0000";"099";"000001";"0";220;200;20;0;160;18;1;159;90;44;25\n'
    ).encode("cp1252")

    leitband = (
        "(c) Test Publisher, 2018\n"
        "\n"
        "Ergebnisse der Wahlbezirksstatistik zur Bundestagswahl 1998 (Leitband)\n"
        "\n"
        '"Wahlkreis";"Land";"Regierungsbezirk";"Kreis";"Verbandsgemeinde";"Gemeinde";"Name";"Größenklasse"\n'
        '"000";"99";"0";"00";"0000";"000";"Testland";"00"\n'
        '"000";"99";"0";"77";"0000";"000";"Seelandkreis (901)";"00"\n'
        '"901";"99";"0";"00";"0000";"000";"Seeland – Nord";"00"\n'
        '"901";"99";"0";"77";"0000";"042";"Neuburg am See";"09"\n'
        '"901";"99";"0";"77";"0000";"099";"Altdorf";"05"\n'
    ).encode("cp1252")

    return write_zip(
        directory / "form_1998.zip",
        {
            "BTW98_Erststimmen_Gemeinden.csv": erst,
            "BTW98_Zweitstimmen_Wahlbezirke.csv": zweit,
            "BTW98_Leitband.csv": leitband,
        },
    )


def build_form_ew09_zip(directory: Path) -> Path:
    """Form 4 (2009 Europe style): UTF-16 with tabs, unpadded integer keys, single contest."""
    results = (
        "(c) Test Publisher, 2019\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\n"
        "\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\n"
        "Ergebnisse der Wahlbezirksstatistik zur Europawahl 2009\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\n"
        "\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\n"
        "Land\tRegierungsbezirk\tKreis\tVerbandsgemeinde\tGemeinde\t"
        "Kennziffer Briefwahlzugehörigkeit\tWahlbezirk\tBezirksart\tWahlberechtigte (A)\t"
        "Wahlberechtigte ohne Sperrvermerk (A1)\tWahlberechtigte mit Sperrvermerk (A2)\t"
        "Wahlberechtigte nach § 25 Abs. 2 BWO (A3)\tWähler (B)\tWähler mit Wahlschein (B1)\t"
        "Ungültig\tGültig\tALP\tGRÜNE\tBVP\n"
        "99\t0\t77\t42\t42\t0\t1\t0\t400\t353\t40\t7\t190\t14\t2\t188\t90\t58\t40\n"
        "99\t0\t77\t42\t42\t0\t901\t5\t0\t0\t0\t0\t35\t35\t1\t34\t16\t12\t6\n"
        "99\t0\t77\t99\t99\t0\t1\t0\t180\t170\t10\t0\t80\t0\t0\t80\t40\t25\t15\n"
    ).encode("utf-16")

    leitband = (
        "(c) Test Publisher, 2019\t\t\t\t\t\t\t\t\n"
        "\t\t\t\t\t\t\t\t\n"
        "Ergebnisse der Wahlbezirksstatistik zur Europawahl 2009 (Leitband)\t\t\t\t\t\t\t\t\n"
        "\t\t\t\t\t\t\t\t\n"
        "Satzart\tLand\tRegierungsbezirk\tKreis\tVerbandsgemeinde\tGemeinde\t"
        "Kennziffer Briefwahlzugehörigkeit\tName\tTextkennzeichen\n"
        "10\t99\t0\t0\t0\t0\t0\tTestland\t11\n"
        "40\t99\t0\t77\t0\t0\t0\tSeelandkreis\t43\n"
        "50\t99\t0\t77\t42\t0\t0\tAmt Neuburg\t51\n"
        "60\t99\t0\t77\t42\t42\t0\tNeuburg am See\t64\n"
        "60\t99\t0\t77\t99\t99\t0\tAltdorf\t64\n"
    ).encode("utf-16")

    return write_zip(
        directory / "form_ew09.zip",
        {
            "EW09_Wbz_Ergebnisse.csv": results,
            "EW09_Leitband.csv": leitband,
        },
    )


def build_form_2025_zip(directory: Path) -> Path:
    """Form 5 (2025 style): combined E+Z suffix, Anlage 30 names, duplicate 000001 across 0 and 5."""
    results = (
        "(c) Test Publisher, 2025;;;;;;;;;;;;;;;;;;;;;;;;;;;;\n"
        ";;;;;;;;;;;;;;;;;;;;;;;;;;;;\n"
        "Ergebnisse der Wahlbezirksstatistik zur Bundestagswahl 2025 (Erst- und Zweitstimmen);;;;;;;;;;;;;;;;;;;;;;;;;;;;\n"
        ";;;;;;;;;;;;;;;;;;;;;;;;;;;;\n"
        "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;"
        "Kennziffer Urnenwahlbezirke nach § 68 BWO;Kennziffer Briefwahlzugehörigkeit;"
        "Gemeindename;Wahlbezirk;Bezirksart;Wahlberechtigte (A);"
        "Wahlberechtigte ohne Sperrvermerk (A1);Wahlberechtigte mit Sperrvermerk (A2);"
        "Wahlberechtigte nach § 25 Abs. 2 BWO (A3);Wählende (B);Wählende mit Wahlschein (B1);"
        "Ungültige - Erststimmen;Gültige - Erststimmen;ALP - Erststimmen;BVP - Erststimmen;"
        "Übrige - Erststimmen;Ungültige - Zweitstimmen;Gültige - Zweitstimmen;"
        "ALP - Zweitstimmen;BVP - Zweitstimmen;Ungekürzte Wahlbezirksbezeichnung;"
        "Bezeichnung des Wahlbezirkes gemäß Anlage 30 zur BWO\n"
        "901;99;0;77;0042;042;0000;00;Neuburg am See;000001;0;500;375;120;5;310;19;4;306;160;140;6;2;308;158;150;000001;Rathaus Nord\n"
        "901;99;0;77;0042;042;0000;00;Neuburg am See;000001;5;0;0;0;0;115;115;1;114;64;48;2;3;112;59;53;000001;–\n"
        "901;99;0;77;0099;099;0000;00;Altdorf;000001;0;250;210;40;0;180;1;2;178;90;85;3;1;179;89;90;000001;Dorfgemeinschaftshaus\n"
    ).encode("utf-8-sig")

    leitband = (
        "(c) Test Publisher, 2025;;;;;;;;;\n"
        ";;;;;;;;;\n"
        "Ergebnisse der Wahlbezirksstatistik zur Bundestagswahl 2025 (Leitband);;;;;;;;;\n"
        ";;;;;;;;;\n"
        "Satzart;Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;"
        "Kennziffer Briefwahlzugehörigkeit;"
        "Gemeinde-/Verbands-/Kreis-/Regierungsbezirks-/Land-/Wahlkreistext;Textkennzeichen\n"
        "10;000;99;0;00;0000;000;00;Testland;11\n"
        "30;901;99;0;00;0000;000;00;Seeland – Nord;31\n"
        "40;000;99;0;77;0000;000;00;Seelandkreis;43\n"
        "50;000;99;0;77;0042;000;00;Amt Neuburg;51\n"
        "60;901;99;0;77;0042;042;00;Neuburg am See;64\n"
        "60;901;99;0;77;0099;099;00;Altdorf;64\n"
    ).encode("utf-8-sig")

    hinweise = (
        "Hinweise zur Wahlbezirksstatistik zur Bundestagswahl 2025\n"
        "\n"
        "Die Ergebnisse wurden überprüft, dass sich das amtliche Endergebnis ergibt.\n"
    ).encode()

    return write_zip(
        directory / "form_2025.zip",
        {
            "btw25_wbz_ergebnisse.csv": results,
            "btw25_wbz_leitband.csv": leitband,
            "btw25_wbz_hinweise.txt": hinweise,
        },
    )


def build_form_two_file_paired_zip(directory: Path) -> Path:
    """Two-file district fixture (2005-2017 style): shuffled order, duplicate number, Bezirksart 6, unpaired row."""
    erst = (
        "(c) Test Publisher, 2018\n"
        "\n"
        "Ergebnisse der Wahlbezirksstatistik zur Bundestagswahl 2013 (Erststimmen)\n"
        "\n"
        "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;"
        "Kennziffer Briefwahlzugehörigkeit;Wahlbezirk;Bezirksart;Wahlberechtigte (A);"
        "Wahlberechtigte ohne Sperrvermerk (A1);Wahlberechtigte mit Sperrvermerk (A2);"
        "Wahlberechtigte nach § 25 Abs. 2 BWO (A3);Wähler (B);Wähler mit Wahlschein (B1);"
        "Ungültig;Gültig;ALP;BVP\n"
        "901;99;0;77;0042;042;00;000010;0;300;260;40;0;210;1;2;208;120;88\n"
        "901;99;0;77;0042;042;00;000010;0;250;220;30;0;170;0;1;169;90;79\n"
        "901;99;0;77;0042;042;00;000060;6;100;90;10;0;60;0;0;60;35;25\n"
        "901;99;0;77;0042;042;00;000099;0;80;70;10;0;50;0;0;50;30;20\n"
        "901;99;0;77;0042;042;00;000901;5;0;0;0;0;90;90;1;89;49;40\n"
    ).encode("utf-8-sig")

    # Different row order from Erststimmen; omits 000099 and adds 000088.
    zweit = (
        "(c) Test Publisher, 2018\n"
        "\n"
        "Ergebnisse der Wahlbezirksstatistik zur Bundestagswahl 2013 (Zweitstimmen)\n"
        "\n"
        "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;"
        "Kennziffer Briefwahlzugehörigkeit;Wahlbezirk;Bezirksart;Wahlberechtigte (A);"
        "Wahlberechtigte ohne Sperrvermerk (A1);Wahlberechtigte mit Sperrvermerk (A2);"
        "Wahlberechtigte nach § 25 Abs. 2 BWO (A3);Wähler (B);Wähler mit Wahlschein (B1);"
        "Ungültig;Gültig;ALP;BVP\n"
        "901;99;0;77;0042;042;00;000901;5;0;0;0;0;90;90;0;90;50;40\n"
        "901;99;0;77;0042;042;00;000010;0;300;260;40;0;210;1;3;207;115;92\n"
        "901;99;0;77;0042;042;00;000060;6;100;90;10;0;60;0;1;59;34;25\n"
        "901;99;0;77;0042;042;00;000010;0;250;220;30;0;170;0;2;168;88;80\n"
        "901;99;0;77;0042;042;00;000088;0;70;60;10;0;40;0;0;40;22;18\n"
    ).encode("utf-8-sig")

    leitband = (
        "(c) Test Publisher, 2018\n"
        "\n"
        "Ergebnisse der Wahlbezirksstatistik zur Bundestagswahl 2013 (Leitband)\n"
        "\n"
        "Satzart;Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;"
        "Kennziffer Briefwahlzugehörigkeit;Name;Textkennzeichen\n"
        "10;000;99;0;00;0000;000;00;Testland;11\n"
        "60;901;99;0;77;0042;042;00;Neuburg am See;64\n"
    ).encode("utf-8-sig")

    return write_zip(
        directory / "form_two_file_paired.zip",
        {
            "BTW13_Erststimmen_Wahlbezirke.csv": erst,
            "BTW13_Zweitstimmen_Wahlbezirke.csv": zweit,
            "BTW13_Leitband.csv": leitband,
        },
    )


def build_form_2021_ez_zip(directory: Path) -> Path:
    """Combined E_/Z_ fixture (2021 style) with merged ballot box, joint postal group, and repeat note."""
    results = (
        "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;"
        "Kennziffer Urnenwahlbezirke nach § 68 BWO;Kennziffer Briefwahlzugehörigkeit;"
        "Gemeinde Name;Wahlbezirk;Bezirksart;Wahlberechtigte (A);"
        "Wahlberechtigte ohne Sperrvermerk (A1);Wahlberechtigte mit Sperrvermerk (A2);"
        "Wahlberechtigte nach § 25 Abs. 2 BWO (A3);Wählende (B);Wählende mit Wahlschein (B1);"
        "E_Ungültige;E_Gültige;E_ALP;E_BVP;E_Übrige;"
        "Z_Ungültige;Z_Gültige;Z_ALP;Z_BVP;Ungekürzte Wahlbezirksbezeichnung\n"
        "901;99;0;77;0042;042;901a;24;Neuburg am See;0006;0;0;0;0;0;0;0;0;0;0;0;0;0;0;0;0;0006\n"
        "901;99;0;77;0042;042;901a;24;Neuburg am See;0013;0;420;336;80;4;290;17;2;288;160;120;8;1;289;155;134;0013\n"
        "901;99;0;77;1124;924;0000;24;Briefwahl Neuburg und Altdorf;903;5;0;0;0;0;120;120;1;119;65;50;4;3;117;61;56;903\n"
    ).encode("utf-8-sig")

    leitband = (
        "(c) Test Publisher, 2024;;;;;;;;;\n"
        ";;;;;;;;;\n"
        "Ergebnisse der Wahlbezirksstatistik zur Bundestagswahl 2021 (Einschließlich der Wiederholung der Wahl in Teilen einer Stadt) (Leitband);;;;;;;;;\n"
        ";;;;;;;;;\n"
        "Satzart;Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;"
        "Kennziffer Briefwahlzugehörigkeit;Gemeinde Name;Textkennzeichen\n"
        "10;000;99;0;00;0000;000;00;Testland;11\n"
        "30;901;99;0;00;0000;000;00;Seeland – Nord;31\n"
        "40;000;99;0;77;0000;000;00;Seelandkreis;43\n"
        "60;901;99;0;77;0042;042;24;Neuburg am See;64\n"
        "60;901;99;0;77;1124;924;24;Briefwahl Neuburg und Altdorf;75\n"
    ).encode("utf-8-sig")

    hinweise = (
        "Hinweise zur Wahlbezirksstatistik zur Bundestagswahl 2021\n"
        "Einschließlich der Wiederholung der Wahl in Teilen einer Stadt\n"
        "\n"
        "Die Ergebnisse wurden überprüft, dass sich das amtliche Endergebnis ergibt.\n"
    ).encode()

    return write_zip(
        directory / "form_2021_ez.zip",
        {
            "btw21_wbz_ergebnisse.csv": results,
            "Wbz_BTW21_Leitband.csv": leitband,
            "btw21_wbz_hinweise.txt": hinweise,
        },
    )
