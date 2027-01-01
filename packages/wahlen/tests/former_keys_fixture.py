"""Shared invented fixture for a municipality whose regional key changed.

Builds an invented municipality ("Wiesenbach") that carried regional key
``990710012012`` through ``2016-10-31`` and ``990790016016`` from
``2016-11-01`` onward, with real files of two formats (``federal_zip`` and
``state_workbook``) spanning both sides of the change as well as the exact day
of the change (``2016-10-31``) and the day after it (``2016-11-01``).
"""

from __future__ import annotations

import hashlib
import importlib.util
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

CURRENT_ARS = "990790016016"
CURRENT_AGS = "99079016"
FORMER_ARS = "990710012012"
FORMER_AGS = "99071012"
MUNICIPALITY_NAME = "Wiesenbach"

_XLSX_MOD_PATH = Path(__file__).resolve().parent / "integration" / "_xlsx_writer.py"


def _write_minimal_xlsx(path: Path, sheets: list[tuple[str, list[list[Any]]]]) -> str:
    spec = importlib.util.spec_from_file_location("_wahlen_former_keys_xlsx", _XLSX_MOD_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return str(mod.write_minimal_xlsx(path, sheets))


def _write_zip(path: Path, csv_member: str, csv_text: str) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(csv_member, csv_text.encode("utf-8-sig"))
        zf.writestr("Hinweise.txt", b"Endgueltiges Ergebnis")
    return hashlib.sha256(path.read_bytes()).hexdigest()


_FED_HEADER = (
    "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;"
    "Kennziffer Urnenwahlbezirke nach § 68 BWO;Kennziffer Briefwahlzugehörigkeit;"
    "Gemeindename;Wahlbezirk;Bezirksart;Wahlberechtigte (A);"
    "Wahlberechtigte ohne Sperrvermerk (A1);Wahlberechtigte mit Sperrvermerk (A2);"
    "Wahlberechtigte nach § 25 Abs. 2 BWO (A3);Wählende (B);Wählende mit Wahlschein (B1);"
    "Ungültige - Erststimmen;Gültige - Erststimmen;CDU - Erststimmen;SPD - Erststimmen;"
    "Ungültige - Zweitstimmen;Gültige - Zweitstimmen;CDU - Zweitstimmen;SPD - Zweitstimmen;"
    "Ungekürzte Wahlbezirksbezeichnung\n"
)

_BTW13_CSV = (
    _FED_HEADER
    + "901;99;0;71;0012;012;0000;00;Wiesenbach;000001;0;400;340;60;0;280;5;3;277;150;127;"
    "2;278;148;130;000001\n"
    + "901;99;0;71;0012;012;0000;00;Wiesenbach;000002;0;300;250;50;0;200;4;2;198;98;100;"
    "1;199;95;104;000002\n"
    + "901;99;0;71;0012;012;0000;00;Wiesenbach;000901;5;0;0;0;0;90;90;1;89;49;40;"
    "1;89;47;42;000901\n"
    # Neighbour municipality so Germany total differs from Wiesenbach.
     + "901;99;0;71;0099;099;0000;00;Altdorf;000001;0;600;520;80;0;450;10;5;445;200;245;"
    "4;446;196;250;000001\n"
)

_BTW17_CSV = (
    _FED_HEADER
    + "901;99;0;79;0016;016;0000;00;Wiesenbach;000001;0;420;350;70;0;310;6;2;308;140;168;"
    "2;308;138;170;000001\n"
    + "901;99;0;79;0016;016;0000;00;Wiesenbach;000002;0;310;260;50;0;220;4;2;218;100;118;"
    "2;218;98;120;000002\n"
    + "901;99;0;79;0016;016;0000;00;Wiesenbach;000901;5;0;0;0;0;105;105;1;104;50;54;"
    "1;104;48;56;000901\n"
    + "901;99;0;79;0099;099;0000;00;Altdorf;000001;0;620;530;90;0;470;10;4;466;230;236;"
    "3;467;225;242;000001\n"
)


def _state_wb_rows(
    *,
    title: str,
    state: str,
    union_label: str,
    county: str,
    municipality: str,
    districts: list[tuple[str, int, int, int, int, int, int, int, int, int, int, int]],
) -> list[list[Any]]:
    header: list[list[Any]] = [
        [title],
        [
            "Landesschlüssel",
            "Statistische Kennziffer",
            "Gemeindename",
            "Wahlberechtigte insgesamt",
            "Wahlberechtigte mit Sperrvermerk",
            "Wähler insgesamt",
            "Briefwähler",
            "Ungültige Erststimmen",
            "Gültige Erststimmen",
            f"{union_label} Erststimmen",
            "SPD Erststimmen",
            "Ungültige Zweitstimmen",
            "Gültige Zweitstimmen",
            f"{union_label} Zweitstimmen",
            "SPD Zweitstimmen",
        ],
        [
            "",
            "",
            "",
            "A",
            "A2",
            "B",
            "B2b",
            "C",
            "D",
            "D1",
            "D2",
            "E",
            "F",
            "F1",
            "F2",
        ],
    ]
    for wbz, ent, card, vot, postal_v, inv1, val1, cdu1, spd1, inv2, val2, cdu2 in districts:
        spd2 = val2 - cdu2
        header.append(
            [
                f"{state}0",
                f"{county}{municipality}{wbz}",
                MUNICIPALITY_NAME,
                ent,
                card,
                vot,
                postal_v,
                inv1,
                val1,
                cdu1,
                spd1,
                inv2,
                val2,
                cdu2,
                spd2,
            ]
        )
    return header


@dataclass(frozen=True)
class FormerKeyBundle:
    """Paths and archive filenames for the invented key-change municipality."""

    instance_dir: Path
    archive_dir: Path
    files: tuple[Path, ...]


def build_former_key_municipality(
    root: Path,
    *,
    include_former_keys: bool = True,
    former_state: str = "99",
    current_state: str = "99",
    union_label: str = "CDU",
) -> FormerKeyBundle:
    """Write an invented instance and five real files across two formats and a key change.

    ``former_state`` and ``current_state`` move the municipality to another
    federal state; ``union_label`` is what the files print for CDU or CSU.
    """
    btw15_csv = _BTW13_CSV.replace("901;99;", f"901;{former_state};").replace(
        "CDU - ", f"{union_label} - "
    )
    btw19_csv = _BTW17_CSV.replace("901;99;", f"901;{current_state};").replace(
        "CDU - ", f"{union_label} - "
    )
    inst_dir = root / "inst_wiesenbach"
    archive_dir = root / "archive_wiesenbach"
    (inst_dir / "elections").mkdir(parents=True)
    (inst_dir / "sources").mkdir(parents=True)
    archive_dir.mkdir(parents=True)

    btw15_path = archive_dir / "btw15.zip"
    btw15_sha = _write_zip(btw15_path, "btw15_wbz_ergebnisse.csv", btw15_csv)

    btw15_sec_path = archive_dir / "btw15_second.xlsx"
    btw15_sec_sha = _write_minimal_xlsx(
        btw15_sec_path,
        [
            (
                "Ergebnisse",
                _state_wb_rows(
                    title="Bundestagswahl am 20.09.2015 - Endgültiges Ergebnis",
                    state=former_state,
                    union_label=union_label,
                    county="71",
                    municipality="012",
                    districts=[
                        ("001", 400, 60, 280, 0, 3, 277, 150, 127, 2, 278, 148),
                        ("002", 300, 50, 200, 0, 2, 198, 98, 100, 1, 199, 95),
                        ("901", 0, 0, 90, 90, 1, 89, 49, 40, 1, 89, 47),
                    ],
                ),
            )
        ],
    )

    # Exact last day of the former key (2016-10-31).
    change_day_path = archive_dir / "ltw_2016_10_31.xlsx"
    change_day_sha = _write_minimal_xlsx(
        change_day_path,
        [
            (
                "Ergebnisse",
                _state_wb_rows(
                    title="Landtagswahl am 31.10.2016 - Endgültiges Ergebnis",
                    state=former_state,
                    union_label=union_label,
                    county="71",
                    municipality="012",
                    districts=[
                        ("001", 410, 50, 260, 0, 2, 258, 130, 128, 2, 258, 126),
                        ("002", 305, 45, 210, 0, 1, 209, 100, 109, 1, 209, 99),
                        ("901", 0, 0, 80, 80, 1, 79, 40, 39, 0, 80, 41),
                    ],
                ),
            )
        ],
    )

    # Exact day after the change (2016-11-01): now under the current key.
    day_after_path = archive_dir / "ltw_2016_11_01.xlsx"
    day_after_sha = _write_minimal_xlsx(
        day_after_path,
        [
            (
                "Ergebnisse",
                _state_wb_rows(
                    title="Landtagswahl am 01.11.2016 - Endgültiges Ergebnis",
                    state=current_state,
                    union_label=union_label,
                    county="79",
                    municipality="016",
                    districts=[
                        ("001", 412, 52, 270, 0, 2, 268, 138, 130, 2, 268, 135),
                        ("002", 308, 46, 215, 0, 1, 214, 104, 110, 1, 214, 102),
                        ("901", 0, 0, 85, 85, 1, 84, 42, 42, 1, 84, 43),
                    ],
                ),
            )
        ],
    )

    btw19_path = archive_dir / "btw19.zip"
    btw19_sha = _write_zip(btw19_path, "btw19_wbz_ergebnisse.csv", btw19_csv)

    former_block = (
        f"""
[[area.former_keys]]
ars = "{former_state}{FORMER_ARS[2:]}"
valid_to = 2016-10-31
evidence = "Kreisreform im Musterkreis zum 1. November 2016."
evidence_en = "District reform in Musterkreis effective 1 November 2016."
"""
        if include_former_keys
        else ""
    )

    (inst_dir / "instance.toml").write_text(
        f"""
state = "NI"

[area]
ars = "{current_state}{CURRENT_ARS[2:]}"
name = "{MUNICIPALITY_NAME}"
level = "municipality"
{former_block}
[datasets.wahlen]
title = "Wahlen in {MUNICIPALITY_NAME}"
description = "Amtliche Wahlergebnisse für {MUNICIPALITY_NAME}."
licence = "CC-BY-4.0"
cadence = "yearly"
""".strip()
        + "\n",
        encoding="utf-8",
    )

    (inst_dir / "sources" / "wahlen_musteramt.toml").write_text(
        'id = "wahlen_musteramt"\ndataset = "wahlen"\n'
        'title = "Wahlergebnisse Musteramt"\n'
        'publisher = "Wahlamt Musterland"\n'
        'address = "https://example.invalid/musteramt"\n'
        'licence = "DL-DE-BY-2.0"\n\n'
        "[load]\norder = 10\n",
        encoding="utf-8",
    )

    (inst_dir / "elections" / "places.toml").write_text(
        """
[[place]]
slug = "nord"
name = "Wiesenbach Nord"

[[place.units]]
elections = { from = 2010-01-01 }
numbers = ["000001"]
evidence = { de = "Wahlbezirksverzeichnis.", en = "Polling district register." }

[[place]]
slug = "sued"
name = "Wiesenbach Süd"

[[place.units]]
elections = { from = 2010-01-01 }
numbers = ["000002"]
evidence = { de = "Wahlbezirksverzeichnis.", en = "Polling district register." }
""".strip()
        + "\n",
        encoding="utf-8",
    )

    (inst_dir / "elections" / "sources.toml").write_text(
        f"""
[[election]]
slug = "bundestagswahl-2015"
kind = "federal"
date = 2015-09-20
round = 1
title = {{ de = "Bundestagswahl 2015", en = "Federal election 2015" }}

[[election.source]]
id = "ma-btw-2015"
format = "federal_zip"
file = "btw15.zip"
publisher = "Wahlamt Musterland"
title = "Bundestagswahl 2015"
official_url = "https://example.invalid/btw15.zip"
sha256 = "{btw15_sha}"
retrieved_on = 2026-12-25
licence = "DL-DE-BY-2.0"
channel = "official"
role = "primary"

[[election.source]]
id = "ma-btw-2015-second"
format = "state_workbook"
file = "btw15_second.xlsx"
publisher = "Wahlamt Musterland"
title = "Bundestagswahl 2015 (Zweitquelle)"
official_url = "https://example.invalid/btw15_second.xlsx"
sha256 = "{btw15_sec_sha}"
retrieved_on = 2026-12-25
licence = "DL-DE-BY-2.0"
channel = "official"
role = "second_source"

[[election]]
slug = "landtagswahl-2016-alt"
kind = "state"
date = 2016-10-31
round = 1
title = {{ de = "Landtagswahl 31.10.2016", en = "State election 31 Oct 2016" }}

[[election.source]]
id = "ma-ltw-2016-alt"
format = "state_workbook"
file = "ltw_2016_10_31.xlsx"
publisher = "Wahlamt Musterland"
title = "Landtagswahl 31.10.2016"
official_url = "https://example.invalid/ltw_2016_10_31.xlsx"
sha256 = "{change_day_sha}"
retrieved_on = 2026-12-25
licence = "DL-DE-BY-2.0"
channel = "official"
role = "primary"

[[election]]
slug = "landtagswahl-2016-neu"
kind = "state"
date = 2016-11-01
round = 1
title = {{ de = "Landtagswahl 01.11.2016", en = "State election 1 Nov 2016" }}

[[election.source]]
id = "ma-ltw-2016-neu"
format = "state_workbook"
file = "ltw_2016_11_01.xlsx"
publisher = "Wahlamt Musterland"
title = "Landtagswahl 01.11.2016"
official_url = "https://example.invalid/ltw_2016_11_01.xlsx"
sha256 = "{day_after_sha}"
retrieved_on = 2026-12-25
licence = "DL-DE-BY-2.0"
channel = "official"
role = "primary"

[[election]]
slug = "bundestagswahl-2019"
kind = "federal"
date = 2019-09-22
round = 1
title = {{ de = "Bundestagswahl 2019", en = "Federal election 2019" }}

[[election.source]]
id = "ma-btw-2019"
format = "federal_zip"
file = "btw19.zip"
publisher = "Wahlamt Musterland"
title = "Bundestagswahl 2019"
official_url = "https://example.invalid/btw19.zip"
sha256 = "{btw19_sha}"
retrieved_on = 2026-12-25
licence = "DL-DE-BY-2.0"
channel = "official"
role = "primary"
""".strip()
        + "\n",
        encoding="utf-8",
    )

    return FormerKeyBundle(
        instance_dir=inst_dir,
        archive_dir=archive_dir,
        files=(btw15_path, btw15_sec_path, change_day_path, day_after_path, btw19_path),
    )
