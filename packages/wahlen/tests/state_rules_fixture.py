"""Shared invented fixture for proving state-scoped alias and continuation rules.

Builds an invented municipality ("Heidestadt", ARS ``030990001001``) in state
``03`` with two real ``state_workbook`` XLSX files:
- 1994 single-vote state election with ``CDU``, ``SPD`` and ``Grüne Liste``;
- 1998 two-vote state election with ``CDU``, ``SPD`` and ``Grüne Liste``.

Callers toggle ``include_party_rule`` (``elections/parties.toml``) and
``include_continuation_rule`` (``elections/election_kinds.toml``) to exercise
the error, unjoined-break, and joined-continuation paths end-to-end.
"""

from __future__ import annotations

import importlib.util
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ARS = "030990001001"
AGS = "03099001"
STATE_PREFIX = "03"
MUNICIPALITY_NAME = "Heidestadt"
LOCAL_PARTY_KEY = "gruene-liste-heidestadt"

_XLSX_MOD_PATH = Path(__file__).resolve().parent / "integration" / "_xlsx_writer.py"


def _write_xlsx(path: Path, sheets: list[tuple[str, list[list[Any]]]]) -> str:
    spec = importlib.util.spec_from_file_location("_wahlen_state_rules_xlsx", _XLSX_MOD_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return str(mod.write_minimal_xlsx(path, sheets))


def _single_vote_rows() -> list[list[Any]]:
    return [
        ["Landtagswahl 1994 am 20.03.1994 — Endgültiges Ergebnis"],
        [
            "Landesschlüssel",
            "Statistische Kennziffer",
            "Gemeindename",
            "Wahlberechtigte insgesamt",
            "Wahlberechtigte mit Sperrvermerk",
            "Wähler insgesamt",
            "Briefwähler",
            "Ungültige Stimmen",
            "Gültige Stimmen",
            "CDU",
            "SPD",
            "Grüne Liste",
        ],
        ["", "", "", "A", "A2", "B", "B2b", "C", "D", "D1", "D2", "D3"],
        ["030", "99001001", MUNICIPALITY_NAME, 300, 30, 162, 0, 2, 160, 72, 56, 32],
        ["030", "99001002", MUNICIPALITY_NAME, 200, 20, 101, 0, 1, 100, 40, 40, 20],
        ["030", "99001901", MUNICIPALITY_NAME, 0, 0, 41, 41, 1, 40, 18, 14, 8],
        # Neighbour municipality so state reference total differs from Heidestadt.
        ["030", "99099001", "Moorbach", 500, 50, 303, 30, 3, 300, 150, 120, 30],
    ]


def _two_vote_rows() -> list[list[Any]]:
    return [
        ["Landtagswahl 1998 am 22.03.1998 — Endgültiges Ergebnis"],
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
            "CDU Erststimmen",
            "SPD Erststimmen",
            "Grüne Liste Erststimmen",
            "Ungültige Zweitstimmen",
            "Gültige Zweitstimmen",
            "CDU Zweitstimmen",
            "SPD Zweitstimmen",
            "Grüne Liste Zweitstimmen",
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
            "D3",
            "E",
            "F",
            "F1",
            "F2",
            "F3",
        ],
        [
            "030",
            "99001001",
            MUNICIPALITY_NAME,
            300,
            30,
            162,
            0,
            2,
            160,
            68,
            60,
            32,
            2,
            160,
            64,
            56,
            40,
        ],
        [
            "030",
            "99001002",
            MUNICIPALITY_NAME,
            200,
            20,
            101,
            0,
            1,
            100,
            38,
            42,
            20,
            1,
            100,
            40,
            35,
            25,
        ],
        [
            "030",
            "99001901",
            MUNICIPALITY_NAME,
            0,
            0,
            41,
            41,
            1,
            40,
            17,
            15,
            8,
            1,
            40,
            16,
            14,
            10,
        ],
        [
            "030",
            "99099001",
            "Moorbach",
            500,
            50,
            303,
            30,
            3,
            300,
            145,
            125,
            30,
            3,
            300,
            140,
            120,
            40,
        ],
    ]


@dataclass(frozen=True)
class StateRulesBundle:
    """Paths and archive files for the invented state-03 test municipality."""

    instance_dir: Path
    archive_dir: Path
    file_1994: Path
    file_1998: Path


def build_state_rules_municipality(
    root: Path,
    *,
    include_party_rule: bool = False,
    include_continuation_rule: bool = False,
) -> StateRulesBundle:
    """Create the invented Heidestadt instance and its 1994/1998 state election workbooks."""
    inst = root / "instance"
    elections_dir = inst / "elections"
    sources_dir = inst / "sources"
    archive = root / "archive"
    elections_dir.mkdir(parents=True, exist_ok=True)
    sources_dir.mkdir(parents=True, exist_ok=True)
    archive.mkdir(parents=True, exist_ok=True)

    f94 = archive / "ltw_1994.xlsx"
    f98 = archive / "ltw_1998.xlsx"
    sha94 = _write_xlsx(f94, [("Ergebnis", _single_vote_rows())])
    sha98 = _write_xlsx(f98, [("Ergebnis", _two_vote_rows())])

    (inst / "instance.toml").write_text(
        f"""
state = "NI"

[area]
ars = "{ARS}"
name = "{MUNICIPALITY_NAME}"
level = "municipality"

[datasets.wahlen]
title = "Wahlen in {MUNICIPALITY_NAME}"
description = "Amtliche Wahlergebnisse für {MUNICIPALITY_NAME}."
licence = "CC-BY-4.0"
cadence = "yearly"
""".strip()
        + "\n",
        encoding="utf-8",
    )

    (sources_dir / "wahlen_landesamt.toml").write_text(
        'id = "wahlen_landesamt"\n'
        'dataset = "wahlen"\n'
        'title = "Landtagswahlen Musterarchiv"\n'
        'publisher = "Landeswahlleitung"\n'
        'address = "https://example.invalid/ltw"\n'
        'licence = "DL-DE-BY-2.0"\n\n'
        "[load]\n"
        "order = 10\n",
        encoding="utf-8",
    )

    (elections_dir / "places.toml").write_text(
        """
[[place]]
slug = "heidestadt-mitte"
name = "Heidestadt-Mitte"

[[place.units]]
elections = { from = 1990-01-01 }
numbers = ["001", "002"]
evidence = { de = "Wahlbezirksverzeichnis.", en = "Polling-district register." }
comparable_with_next = true
""",
        encoding="utf-8",
    )

    (elections_dir / "sources.toml").write_text(
        f"""
[[election]]
slug = "landtagswahl-1994"
kind = "state"
date = 1994-03-20
round = 1
title = {{ de = "Landtagswahl 1994", en = "State election 1994" }}

[[election.source]]
id = "ltw-1994"
format = "state_workbook"
file = "ltw_1994.xlsx"
publisher = "Landeswahlleitung"
title = "Landtagswahl 1994"
official_url = "https://example.invalid/ltw-1994.xlsx"
sha256 = "{sha94}"
retrieved_on = 2026-12-25
licence = "DL-DE-BY-2.0"
channel = "official"
role = "primary"

[[election]]
slug = "landtagswahl-1998"
kind = "state"
date = 1998-03-22
round = 1
title = {{ de = "Landtagswahl 1998", en = "State election 1998" }}

[[election.source]]
id = "ltw-1998"
format = "state_workbook"
file = "ltw_1998.xlsx"
publisher = "Landeswahlleitung"
title = "Landtagswahl 1998"
official_url = "https://example.invalid/ltw-1998.xlsx"
sha256 = "{sha98}"
retrieved_on = 2026-12-25
licence = "DL-DE-BY-2.0"
channel = "official"
role = "primary"
""",
        encoding="utf-8",
    )

    if include_party_rule:
        (elections_dir / "parties.toml").write_text(
            f"""
[[parties]]
key = "{LOCAL_PARTY_KEY}"
short_name = "GLH"
name = "Grüne Liste Heidestadt"
kind = "voter_group"
aliases = ["GLH"]
evidence = "Landeswahlleitung Musterbeleg 1994/1998."

[[alias_rules]]
label = "Grüne Liste"
key = "{LOCAL_PARTY_KEY}"
states = ["{STATE_PREFIX}"]
evidence = "Gedruckt als 'Grüne Liste' in Heidestadt 1994 und 1998."
""",
            encoding="utf-8",
        )

    if include_continuation_rule:
        (elections_dir / "election_kinds.toml").write_text(
            f"""
[[contest_continuation]]
election_kind = "state"
from_contest = "single"
to_contest = "second_vote"
states = ["{STATE_PREFIX}"]
evidence = "Landeswahlgesetz Musterbeleg 1998."
""",
            encoding="utf-8",
        )

    return StateRulesBundle(
        instance_dir=inst,
        archive_dir=archive,
        file_1994=f94,
        file_1998=f98,
    )
