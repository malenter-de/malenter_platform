"""Integration tests for coming elections and council records on the invented municipality.

Exercises Musterhausen (Lower Saxony, ARS ``031590016016``) with both
``coming.toml`` and ``council.toml`` covering:
- a fixed coming date, a window, an announced season, and a past date;
- a council with a voter group, a deputy, a member without a profile, a member
  without ``since``, a change without a notice, and two earlier councils;
- deterministic freeze, OpenAPI validation of all 14 files, unchanged
  ``getElections`` form, single-line past-date notice, ``records`` CLI, and
  clean omission/pruning when only one or neither record file is present.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from malenter.freeze import ContractValidator
from wahlen.cli import main as wahlen_main

pytestmark = [pytest.mark.integration, pytest.mark.timeout(60)]

_COMING_TOML = """
[[coming]]
kind = "mayor"
certainty = "fixed"
date = 2025-05-11
title = { de = "Bürgermeisterwahl 2025", en = "Mayoral election 2025" }
when = { de = "Sonntag, 11. Mai 2025", en = "Sunday, 11 May 2025" }
source_url = "https://musterhausen.example.invalid/wahlen/bm2025"
checked_on = 2026-12-25

[[coming]]
kind = "state"
certainty = "fixed"
date = 2027-10-10
title = { de = "Landtagswahl", en = "State election" }
when = { de = "Sonntag, 10. Oktober 2027", en = "Sunday, 10 October 2027" }
source_url = "https://landeswahlleitung.example.invalid/termine"
checked_on = 2026-12-25

[[coming]]
kind = "municipal_council"
certainty = "announced"
year = 2028
title = { de = "Gemeinderatswahl", en = "Municipal council election" }
when = { de = "Herbst 2028", en = "autumn 2028" }
note = { de = "Der Wahltag ist noch nicht festgelegt.", en = "The election day has not been set." }
source_url = "https://musterhausen.example.invalid/wahlen/termine"
checked_on = 2026-12-25

[[coming]]
kind = "federal"
certainty = "window"
from = 2029-01-26
to = 2029-03-25
title = { de = "Bundestagswahl", en = "Federal election" }
when = { de = "Ende Januar bis Ende März 2029", en = "late January to late March 2029" }
source_url = "https://bundeswahlleitung.example.invalid/termine"
checked_on = 2026-12-25
"""

_COUNCIL_TOML = """
as_of = 2026-12-25
election = "gemeinderatswahl-2021"
total = 7
source_url = "https://ris.musterhausen.example.invalid/gremium/1"
election_notice_url = "https://musterhausen.example.invalid/bekanntmachungen/2021-wahl.pdf"

[[group]]
name = "CDU"
party = "cdu"
seats = 3
direct_seats = 3

[[group]]
name = "SPD"
party = "spd"
seats = 2
direct_seats = 1

[[group]]
name = "UWG"
party = "uwg-musterhausen"
seats = 1
direct_seats = 0

[[group]]
name = "Bürgerliste West"
seats = 1
direct_seats = 0

[[election_group]]
name = "CDU"
party = "cdu"
seats = 3
direct_seats = 3

[[election_group]]
name = "SPD"
party = "spd"
seats = 2
direct_seats = 1

[[election_group]]
name = "UWG"
party = "uwg-musterhausen"
seats = 1
direct_seats = 0

[[election_group]]
name = "Bürgerliste West"
seats = 1
direct_seats = 0

[[member]]
name = "Anna Alberts"
group = "CDU"
role = { de = "Ratsvorsitzende", en = "Chair of the council" }
since = 2021-09-12
since_url = "https://musterhausen.example.invalid/bekanntmachungen/2021-wahl.pdf"
profile_url = "https://ris.musterhausen.example.invalid/person/1"

[[member]]
name = "Bernd Bauer"
group = "CDU"
role = { de = "Stellvertretender Bürgermeister", en = "Deputy mayor" }
since = 2021-09-12
since_url = "https://musterhausen.example.invalid/bekanntmachungen/2021-wahl.pdf"

[[member]]
name = "Carla Cordes"
group = "CDU"
profile_url = "https://ris.musterhausen.example.invalid/person/3"

[[member]]
name = "Doris Drees"
group = "SPD"
since = 2021-09-12
since_url = "https://musterhausen.example.invalid/bekanntmachungen/2021-wahl.pdf"
profile_url = "https://ris.musterhausen.example.invalid/person/4"

[[member]]
name = "Emil Ehlers"
group = "SPD"
since = 2024-04-02
since_url = "https://musterhausen.example.invalid/bekanntmachungen/2024-nachruecker.pdf"
profile_url = "https://ris.musterhausen.example.invalid/person/5"

[[member]]
name = "Frieda Frank"
group = "UWG"
since = 2021-09-12
since_url = "https://musterhausen.example.invalid/bekanntmachungen/2021-wahl.pdf"
profile_url = "https://ris.musterhausen.example.invalid/person/6"

[[member]]
name = "Georg Graf"
group = "Bürgerliste West"
since = 2021-09-12
since_url = "https://musterhausen.example.invalid/bekanntmachungen/2021-wahl.pdf"
profile_url = "https://ris.musterhausen.example.invalid/person/7"

[[change]]
date = 2024-04-02
group = "SPD"
source_url = "https://musterhausen.example.invalid/bekanntmachungen/2024-nachruecker.pdf"

[[change]]
group = "CDU"
note = { de = "Ein Sitz wurde nach der Wahl neu besetzt; die Bekanntmachung liegt nicht vor.", en = "One seat was filled again after the election; the notice is not at hand." }

[[earlier]]
election = "gemeinderatswahl-2016"
date = 2016-09-11
total = 7
source_url = "https://musterhausen.example.invalid/bekanntmachungen/2016-wahl.pdf"
groups = [
  { name = "CDU", party = "cdu", seats = 3 },
  { name = "SPD", party = "spd", seats = 3 },
  { name = "UWG", party = "uwg-musterhausen", seats = 1 },
]

[[earlier]]
election = "gemeinderatswahl-2011"
date = 2011-09-11
total = 7
source_url = "https://musterhausen.example.invalid/bekanntmachungen/2011-wahl.pdf"
groups = [
  { name = "CDU", party = "cdu", seats = 4 },
  { name = "SPD", party = "spd", seats = 3 },
]

[[elsewhere]]
level = "district"
title = { de = "Kreistag Musterkreis", en = "Musterkreis county council" }
url = "https://musterkreis.example.invalid/kreistag"
[[elsewhere]]
level = "state"
title = { de = "Landtag Niedersachsen", en = "State parliament of Lower Saxony" }
url = "https://landtag.example.invalid/fraktionen"
[[elsewhere]]
level = "federal"
title = { de = "Deutscher Bundestag", en = "German Bundestag" }
url = "https://bundestag.example.invalid/sitzverteilung"
[[elsewhere]]
level = "european"
title = { de = "Europäisches Parlament", en = "European Parliament" }
url = "https://europa.example.invalid/seats"
"""


def test_invented_municipality_with_coming_and_council_records(
    tmp_path: Path,
    empty_catalogue: Path,
    wahlen_validator: ContractValidator,
    capsys: pytest.CaptureFixture[str],
    helpers: Any,
    build_invented_municipality: Callable[[Path], tuple[Path, Path]],
    sandbox_worker_if_no_bwrap: None,
) -> None:
    _ = sandbox_worker_if_no_bwrap
    ars = helpers.invented_ars
    inst, archive = build_invented_municipality(tmp_path)
    cat_args = ["--catalogue", str(empty_catalogue)]

    # First freeze without the two files so we can prove getElections is identical
    out_plain = tmp_path / "out_plain"
    assert (
        wahlen_main(
            [
                "freeze",
                "--instance",
                str(inst),
                *cat_args,
                "--archive",
                str(archive),
                "--out",
                str(out_plain),
            ]
        )
        == 0
    )
    plain_catalogue = (out_plain / "v1" / "elections" / f"{ars}.json").read_bytes()
    assert not (out_plain / "v1" / "elections" / ars / "coming.json").exists()
    assert not (out_plain / "v1" / "elections" / ars / "council.json").exists()

    # Now add both coming.toml and council.toml
    (inst / "elections" / "coming.toml").write_text(_COMING_TOML, encoding="utf-8")
    (inst / "elections" / "council.toml").write_text(_COUNCIL_TOML, encoding="utf-8")

    out1 = tmp_path / "out1"
    out2 = tmp_path / "out2"
    capsys.readouterr()
    assert (
        wahlen_main(
            [
                "freeze",
                "--instance",
                str(inst),
                *cat_args,
                "--archive",
                str(archive),
                "--out",
                str(out1),
            ]
        )
        == 0
    )
    err1 = [line for line in capsys.readouterr().err.splitlines() if line.strip()]
    assert len(err1) == 1
    assert "omitted 1 past coming election(s)" in err1[0]
    assert "mayor (2025-05-11)" in err1[0]

    assert (
        wahlen_main(
            [
                "freeze",
                "--instance",
                str(inst),
                *cat_args,
                "--archive",
                str(archive),
                "--out",
                str(out2),
            ]
        )
        == 0
    )

    files1 = sorted(p.relative_to(out1) for p in out1.rglob("*.json"))
    files2 = sorted(p.relative_to(out2) for p in out2.rglob("*.json"))
    assert len(files1) == 14
    assert files1 == files2
    for rel in files1:
        assert (out1 / rel).read_bytes() == (out2 / rel).read_bytes()

    # getElections keeps its exact form
    assert (out1 / "v1" / "elections" / f"{ars}.json").read_bytes() == plain_catalogue

    base = out1 / "v1" / "elections" / ars
    coming = json.loads((base / "coming.json").read_text(encoding="utf-8"))
    council = json.loads((base / "council.json").read_text(encoding="utf-8"))
    wahlen_validator.validate("getComingElections", f"/v1/elections/{ars}/coming", coming)
    wahlen_validator.validate("getCouncil", f"/v1/elections/{ars}/council", council)

    # Coming: past 2025 mayor omitted, remaining 3 sorted soonest first
    assert [c["kind"] for c in coming["coming"]] == ["state", "municipal_council", "federal"]
    assert coming["coming"][0]["certainty"] == "fixed"
    assert coming["coming"][1]["certainty"] == "announced"
    assert coming["coming"][1]["from"] is None
    assert coming["coming"][1]["to"] is None
    assert coming["coming"][2]["certainty"] == "window"

    # Council: voter group, deputy, member without profile, member without since,
    # change without notice, two earlier councils, computed majority
    assert council["seats"]["total"] == 7
    assert council["seats"]["majority"] == 4
    groups_by_name = {g["name"]: g for g in council["seats"]["groups"]}
    assert groups_by_name["UWG"]["party_key"] == "uwg-musterhausen"
    assert groups_by_name["Bürgerliste West"]["party_key"] is None

    members_by_name = {m["name"]: m for m in council["members"]}
    assert members_by_name["Bernd Bauer"]["role"] == {
        "de": "Stellvertretender Bürgermeister",
        "en": "Deputy mayor",
    }
    assert members_by_name["Bernd Bauer"]["profile_url"] is None
    assert members_by_name["Carla Cordes"]["since"] is None
    assert members_by_name["Carla Cordes"]["since_url"] is None

    assert len(council["changes"]) == 2
    assert council["changes"][0]["date"] == "2024-04-02"
    assert council["changes"][1]["date"] is None
    assert council["changes"][1]["source_url"] is None
    assert council["changes"][1]["note"] is not None

    assert [e["election"] for e in council["earlier"]] == [
        "gemeinderatswahl-2016",
        "gemeinderatswahl-2011",
    ]
    assert all(e["seats"]["majority"] == 4 for e in council["earlier"])

    # records CLI reports the past coming election with its official page and exits 1
    capsys.readouterr()
    assert (
        wahlen_main(["records", "--instance", str(inst), *cat_args, "--today", "2026-12-25"]) == 1
    )
    rec_out = capsys.readouterr().out
    assert "past (due by 2025-05-11)" in rec_out
    assert "https://musterhausen.example.invalid/wahlen/bm2025" in rec_out

    # Single-file cases and pruning: coming.toml only, then council.toml only, then neither
    (inst / "elections" / "council.toml").unlink()
    assert (
        wahlen_main(
            [
                "freeze",
                "--instance",
                str(inst),
                *cat_args,
                "--archive",
                str(archive),
                "--out",
                str(out1),
            ]
        )
        == 0
    )
    assert (base / "coming.json").exists()
    assert not (base / "council.json").exists()
    assert len(list(out1.rglob("*.json"))) == 13

    (inst / "elections" / "coming.toml").unlink()
    (inst / "elections" / "council.toml").write_text(_COUNCIL_TOML, encoding="utf-8")
    assert (
        wahlen_main(
            [
                "freeze",
                "--instance",
                str(inst),
                *cat_args,
                "--archive",
                str(archive),
                "--out",
                str(out1),
            ]
        )
        == 0
    )
    assert not (base / "coming.json").exists()
    assert (base / "council.json").exists()
    assert len(list(out1.rglob("*.json"))) == 13

    (inst / "elections" / "council.toml").unlink()
    assert (
        wahlen_main(
            [
                "freeze",
                "--instance",
                str(inst),
                *cat_args,
                "--archive",
                str(archive),
                "--out",
                str(out1),
            ]
        )
        == 0
    )
    assert not (base / "coming.json").exists()
    assert not (base / "council.json").exists()
    assert len(list(out1.rglob("*.json"))) == 12
