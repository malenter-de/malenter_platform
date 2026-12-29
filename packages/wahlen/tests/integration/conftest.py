"""Shared invented-municipality fixture (Musterhausen, Lower Saxony) for integration tests."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

_HEADER_BTW = (
    "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;"
    "Wahlbezirk;Bezirksart;"
    "Wahlberechtigte (A);Wahlberechtigte ohne Sperrvermerk (A1);"
    "Wahlberechtigte mit Sperrvermerk (A2);Wahlberechtigte nach § 25 Abs. 2 BWO (A3);"
    "Wählende (B);Wählende mit Wahlschein (B1);"
    "Ungültige - Erststimmen;Gültige - Erststimmen;"
    "CDU - Erststimmen;SPD - Erststimmen;{left} - Erststimmen;{local} - Erststimmen;"
    "Ungültige - Zweitstimmen;Gültige - Zweitstimmen;"
    "CDU - Zweitstimmen;SPD - Zweitstimmen;{left} - Zweitstimmen;{local} - Zweitstimmen"
)

_HEADER_EU = (
    "Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;"
    "Wahlbezirk;Bezirksart;"
    "Wahlberechtigte (A);Wahlberechtigte ohne Sperrvermerk (A1);"
    "Wahlberechtigte mit Sperrvermerk (A2);Wahlberechtigte nach § 25 Abs. 2 BWO (A3);"
    "Wähler (B);Wähler mit Wahlschein (B1);"
    "Ungültig;Gültig;CDU;SPD;Die Linke;UWG Neu"
)


def _btw_row(
    wbz: str,
    b_art: str,
    a: int,
    a2: int,
    b: int,
    b1: int,
    inv: int,
    votes: tuple[int, int, int, int],
) -> str:
    val = b - inv
    assert sum(votes) == val
    a1 = a - a2
    v_str = ";".join(str(x) for x in votes)
    return (
        f"52;03;1;59;0016;016;{wbz};{b_art};"
        f"{a};{a1};{a2};0;{b};{b1};"
        f"{inv};{val};{v_str};"
        f"{inv};{val};{v_str}"
    )


def _eu_row(
    wbz: str,
    b_art: str,
    a: int,
    a2: int,
    b: int,
    b1: int,
    inv: int,
    votes: tuple[int, int, int, int],
) -> str:
    val = b - inv
    assert sum(votes) == val
    a1 = a - a2
    v_str = ";".join(str(x) for x in votes)
    return f"03;1;59;0016;016;{wbz};{b_art};{a};{a1};{a2};0;{b};{b1};{inv};{val};{v_str}"


def _build_invented_fixture(tmp_path: Path, helpers: Any) -> tuple[Path, Path]:
    invented_ars = helpers.invented_ars
    write_federal_zip = helpers.write_federal_zip
    archive = tmp_path / "archive"
    inst = tmp_path / "musterhausen"
    (inst / "elections").mkdir(parents=True)

    csv_2013 = "\n".join(
        [
            "Bundestagswahl 2013",
            _HEADER_BTW.format(left="PDS", local="UWG Alt"),
            _btw_row("001", "0", 300, 30, 200, 0, 2, (80, 70, 30, 18)),
            _btw_row("002", "0", 300, 30, 200, 0, 2, (75, 75, 28, 20)),
            _btw_row("901", "5", 0, 0, 60, 60, 0, (25, 20, 10, 5)),
        ]
    )
    sha_2013 = write_federal_zip(
        archive / "btw13.zip",
        csv_member="btw13_wbz_ergebnisse.csv",
        csv_text=csv_2013,
    )

    csv_2017 = "\n".join(
        [
            "Bundestagswahl 2017",
            _HEADER_BTW.format(left="DIE LINKE", local="UWG Alt"),
            _btw_row("001", "0", 200, 30, 130, 0, 2, (50, 40, 20, 18)),
            _btw_row("002", "0", 180, 20, 120, 0, 0, (45, 35, 20, 20)),
            _btw_row("003", "0", 250, 40, 160, 0, 0, (60, 50, 30, 20)),
            _btw_row("901", "5", 0, 0, 90, 90, 0, (40, 25, 15, 10)),
        ]
    )
    sha_2017 = write_federal_zip(
        archive / "btw17.zip",
        csv_member="btw17_wbz_ergebnisse.csv",
        csv_text=csv_2017,
    )

    csv_2021 = "\n".join(
        [
            "Bundestagswahl 2021",
            _HEADER_BTW.format(left="Die Linke", local="UWG Neu"),
            _btw_row("001", "0", 380, 70, 230, 0, 2, (90, 70, 40, 28)),
            _btw_row("002", "0", 260, 50, 170, 0, 0, (70, 50, 35, 15)),
            _btw_row("901", "5", 0, 0, 70, 70, 0, (30, 20, 12, 8)),
            _btw_row("902", "5", 0, 0, 50, 50, 0, (20, 15, 10, 5)),
        ]
    )
    sha_2021 = write_federal_zip(
        archive / "btw21.zip",
        csv_member="btw21_wbz_ergebnisse.csv",
        csv_text=csv_2021,
    )

    csv_2024 = "\n".join(
        [
            "Europawahl 2024",
            _HEADER_EU,
            _eu_row("001", "0", 390, 60, 200, 0, 0, (80, 60, 30, 30)),
            _eu_row("002", "0", 265, 45, 150, 0, 0, (60, 45, 25, 20)),
            _eu_row("901", "5", 0, 0, 100, 100, 0, (45, 25, 15, 15)),
        ]
    )
    sha_2024 = write_federal_zip(
        archive / "ew24.zip",
        csv_member="ew24_wbz_ergebnisse.csv",
        csv_text=csv_2024,
    )

    (inst / "instance.toml").write_text(
        f"""
[area]
ars = "{invented_ars}"
name = "Musterhausen"
level = "municipality"
""",
        encoding="utf-8",
    )
    (inst / "elections" / "parties.toml").write_text(
        """
[[party]]
key = "uwg-musterhausen"
short_name = "UWG"
name = "Unabhängige Wählergemeinschaft Musterhausen"
kind = "voter_group"
aliases = ["UWG Alt", "UWG Neu"]
""",
        encoding="utf-8",
    )
    (inst / "elections" / "places.toml").write_text(
        """
[[place]]
slug = "nord-sued"
name = "Norddorf und Süddorf"

[[place.units]]
elections = { from = 2017-01-01, to = 2019-12-31 }
numbers = ["1", "2"]
evidence = { de = "Wahlbezirke 1 und 2 im Jahr 2017.", en = "Districts 1 and 2 in 2017." }
comparable_with_next = false
break_reason = { de = "Wahlbezirke 1 und 2 wurden 2021 mit neuem Zuschnitt zusammengelegt.", en = "Districts 1 and 2 were merged with redrawn boundaries in 2021." }

[[place.units]]
elections = { from = 2020-01-01 }
numbers = ["1"]
evidence = { de = "Zusammengelegter Wahlbezirk 1 ab 2021.", en = "Merged district 1 from 2021 onward." }

[[place]]
slug = "westfeld"
name = "Westfeld"

[[place.units]]
elections = { from = 2017-01-01, to = 2019-12-31 }
numbers = ["3"]
evidence = { de = "Wahlbezirk 3 im Jahr 2017.", en = "District 3 in 2017." }
comparable_with_next = true

[[place.units]]
elections = { from = 2020-01-01 }
numbers = ["2"]
evidence = { de = "2021 ohne Zuschnittsänderung in Wahlbezirk 2 umnummeriert.", en = "Renumbered to district 2 in 2021 without boundary change." }

[[unresolved]]
election = "bundestagswahl-2013"
reason = { de = "Wahlbezirke 2013 sind keinem Ort zuzuordnen.", en = "2013 polling districts cannot be resolved into places." }
""",
        encoding="utf-8",
    )
    (inst / "elections" / "gaps.toml").write_text(
        """
[[gap]]
kind = "european"
from = 2019-05-26
to = 2019-05-26
missing = "everything"
note = { de = "Europawahl 2019 fehlt im Beispielarchiv.", en = "2019 European election missing in fixture archive." }
""",
        encoding="utf-8",
    )
    (inst / "elections" / "checks.toml").write_text(
        """
[[accepted]]
election = "bundestagswahl-2013"
check = "reference_official_total"
reason = { de = "Synthetisches Testarchiv ohne bundesweite Bezirke.", en = "Synthetic test archive without nationwide districts." }

[[accepted]]
election = "bundestagswahl-2017"
check = "reference_official_total"
reason = { de = "Synthetisches Testarchiv ohne bundesweite Bezirke.", en = "Synthetic test archive without nationwide districts." }

[[accepted]]
election = "bundestagswahl-2021"
check = "reference_official_total"
reason = { de = "Synthetisches Testarchiv ohne bundesweite Bezirke.", en = "Synthetic test archive without nationwide districts." }

[[accepted]]
election = "europawahl-2024"
check = "reference_official_total"
reason = { de = "Synthetisches Testarchiv ohne bundesweite Bezirke.", en = "Synthetic test archive without nationwide districts." }
""",
        encoding="utf-8",
    )
    (inst / "elections" / "sources.toml").write_text(
        f"""
[[election]]
slug = "bundestagswahl-2013"
kind = "federal"
date = 2013-09-22
round = 1
title = {{ de = "Bundestagswahl 2013", en = "Federal election 2013" }}

[[election.source]]
id = "test-btw-2013"
format = "federal_zip"
file = "btw13.zip"
publisher = "Test Office"
title = "BTW 2013"
official_url = "https://example.invalid/btw13.zip"
sha256 = "{sha_2013}"
retrieved_on = 2026-12-25
channel = "official"
role = "primary"

[[election]]
slug = "bundestagswahl-2017"
kind = "federal"
date = 2017-09-24
round = 1
title = {{ de = "Bundestagswahl 2017", en = "Federal election 2017" }}

[[election.source]]
id = "test-btw-2017"
format = "federal_zip"
file = "btw17.zip"
publisher = "Test Office"
title = "BTW 2017"
official_url = "https://example.invalid/btw17.zip"
sha256 = "{sha_2017}"
retrieved_on = 2026-12-25
channel = "official"
role = "primary"

[[election]]
slug = "bundestagswahl-2021"
kind = "federal"
date = 2021-09-26
round = 1
title = {{ de = "Bundestagswahl 2021", en = "Federal election 2021" }}

[[election.source]]
id = "test-btw-2021"
format = "federal_zip"
file = "btw21.zip"
publisher = "Test Office"
title = "BTW 2021"
official_url = "https://example.invalid/btw21.zip"
sha256 = "{sha_2021}"
retrieved_on = 2026-12-25
channel = "official"
role = "primary"

[[election]]
slug = "europawahl-2024"
kind = "european"
date = 2024-06-09
round = 1
title = {{ de = "Europawahl 2024", en = "European election 2024" }}

[[election.source]]
id = "test-ew-2024"
format = "federal_zip"
file = "ew24.zip"
publisher = "Test Office"
title = "EW 2024"
official_url = "https://example.invalid/ew24.zip"
sha256 = "{sha_2024}"
retrieved_on = 2026-12-25
channel = "official"
role = "primary"
""",
        encoding="utf-8",
    )
    return inst, archive


@pytest.fixture
def build_invented_municipality(
    helpers: Any,
) -> Callable[[Path], tuple[Path, Path]]:
    """Return a builder creating Musterhausen's instance and archive under a given directory."""
    return lambda base_dir: _build_invented_fixture(base_dir, helpers)
