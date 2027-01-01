"""Integration tests for ``votes.toml`` on the invented municipality (Musterhausen).

Exercises Musterhausen (Lower Saxony, ARS ``031590016016``) with:
- one vote with all printed numbers (3 options, state + county areas);
- one vote with no numbers (``outcome = "unknown"``, no source, matching gap);
- one vote with some numbers (``entitled`` and ``invalid`` missing -> null, never 0);
- one inadmissible petition with official source;
- two procedural rules (municipality and state, in file order).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from malenter.freeze import ContractValidator
from wahlen.cli import main as wahlen_main

pytestmark = pytest.mark.integration

_VOTES_TOML = """
[[vote]]
kind = "state_referendum"
date = 2005-09-18
title = { de = "Volksentscheid Musterreform", en = "State referendum on sample reform" }
question_note = { de = "Ob die Musterregelung im Land gilt.", en = "Whether the sample rule applies in the state." }
scope = "state"
outcome = "accepted"
note = { de = "Fand am Tag der Bundestagswahl statt.", en = "Held on the day of the federal election." }
source_url = "https://land.example.invalid/volksentscheide"
source_title = { de = "Musterland: Volksentscheide", en = "Musterland: State referendums" }
checked_on = 2026-12-26

[[vote.option]]
name = { de = "Entwurf A", en = "Draft A" }
text = { de = "Die erste Fassung gilt.", en = "The first version applies." }

[[vote.option]]
name = { de = "Entwurf B", en = "Draft B" }
text = { de = "Die zweite Fassung gilt.", en = "The second version applies." }

[[vote.option]]
name = { de = "Keine der beiden", en = "Neither" }
text = { de = "Weder Entwurf A noch Entwurf B.", en = "Neither draft A nor draft B." }

[[vote.result]]
area_name = { de = "Musterland", en = "Musterland" }
area_level = "state"
entitled = 10000
voters = 7640
invalid = 140
valid = 7500
votes = [4200, 2250, 1050]
source_url = "https://statistik.example.invalid/2005-heft"
source_title = { de = "Statistisches Landesamt: Monatsheft 2005", en = "State Statistical Office: Monthly Bulletin 2005" }
source_ref = "S. 42, Tabelle 3"

[[vote.result]]
area_name = { de = "Musterkreis", en = "Musterkreis County" }
area_level = "county"
entitled = 1000
voters = 750
invalid = 20
valid = 730
votes = [400, 230, 100]
source_url = "https://statistik.example.invalid/2005-heft"
source_title = { de = "Statistisches Landesamt: Monatsheft 2005", en = "State Statistical Office: Monthly Bulletin 2005" }
source_ref = "S. 42, Tabelle 3"

[[vote]]
kind = "municipal_referendum"
date = 2016-06-12
title = { de = "Bürgerentscheid Freibad", en = "Municipal referendum on outdoor pool" }
question_note = { de = "Ob das Freibad saniert wird.", en = "Whether the outdoor pool is renovated." }
scope = "municipality"
outcome = "unknown"
note = { de = "Nur aus der Presse bekannt; ein amtliches Ergebnis ist nicht veröffentlicht.", en = "Known from press reports only; no official result is published." }
checked_on = 2026-12-26

[[vote]]
kind = "municipal_referendum"
date = 2022-10-09
title = { de = "Bürgerentscheid Ortsmitte", en = "Municipal referendum on town centre" }
question_note = { de = "Ob die Hauptstraße verkehrsberuhigt wird.", en = "Whether the main street becomes traffic-calmed." }
scope = "municipality"
outcome = "rejected"
note = { de = "Amtliche Bekanntmachung nennt nur gültige Stimmen je Antwort.", en = "Official notice reports valid votes per answer only." }
source_url = "https://musterhausen.example.invalid/bekanntmachungen/2022-buergerentscheid"
source_title = { de = "Gemeinde Musterhausen: Bekanntmachung", en = "Municipality of Musterhausen: Notice" }
checked_on = 2026-12-26

[[vote.option]]
name = { de = "Ja", en = "Yes" }
text = { de = "Die Hauptstraße wird verkehrsberuhigt.", en = "The main street becomes traffic-calmed." }

[[vote.option]]
name = { de = "Nein", en = "No" }
text = { de = "Die Hauptstraße bleibt unverändert.", en = "The main street remains unchanged." }

[[vote.result]]
area_name = { de = "Musterhausen", en = "Musterhausen" }
area_level = "municipality"
valid = 800
votes = [340, 460]
source_url = "https://musterhausen.example.invalid/bekanntmachungen/2022-buergerentscheid"
source_title = { de = "Gemeinde Musterhausen: Bekanntmachung", en = "Municipality of Musterhausen: Notice" }
source_ref = "Bekanntmachung Nr. 12/2022"

[[petition]]
date = 2024-02-15
title = { de = "Bürgerbegehren Parkplatz", en = "Citizens' petition on car park" }
note = { de = "Vom Rat als unzulässig zurückgewiesen, da der Haushalt betroffen war.", en = "Held inadmissible by the council because it concerned the budget." }
source_url = "https://musterhausen.example.invalid/rat/beschluss-2024-02"
source_title = { de = "Gemeinderat Musterhausen: Niederschrift", en = "Musterhausen Municipal Council: Minutes" }

[[rule]]
level = "state"
title = { de = "So kommt ein Volksentscheid zustande", en = "How a state referendum comes about" }
steps = [
  { de = "Volksinitiative, Volksbegehren und Volksentscheid folgen aufeinander.", en = "Popular initiative, popular petition and state referendum follow in order." },
]
source_url = "https://land.example.invalid/landesrecht/volksentscheid"
source_title = { de = "Musterland: Volksentscheid", en = "Musterland: State referendum" }
as_of = 2025-06-01
checked_on = 2026-12-26

[[rule]]
level = "municipality"
title = { de = "So kommt ein Bürgerentscheid zustande", en = "How a municipal referendum comes about" }
steps = [
  { de = "Bürgerinnen und Bürger beantragen einen Bürgerentscheid mit einem Bürgerbegehren.", en = "Citizens request a municipal referendum through a citizens' petition." },
  { de = "Eine Mehrheit mit Ja ist erfolgreich, wenn das gesetzliche Quorum erreicht wird.", en = "A yes majority succeeds if the statutory quorum is reached." },
]
source_url = "https://land.example.invalid/kommunalrecht/buergerentscheid"
source_title = { de = "Musterland: Bürgerentscheid", en = "Musterland: Municipal referendum" }
as_of = 2025-06-01
checked_on = 2026-12-26
"""

_EXTRA_GAPS = """
[[gap]]
kind = "municipal_referendum"
from = 2016-06-12
to = 2016-06-12
missing = "everything"
note = { de = "Bürgerentscheid 2016: kein amtliches Ergebnis veröffentlicht.", en = "2016 municipal referendum: no official result published." }
"""


def test_invented_municipality_direct_votes_freeze_records_and_pruning(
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

    # Without votes.toml: freezes 12 files, no direct-votes.json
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
    assert len(list(out_plain.rglob("*.json"))) == 12
    assert not (out_plain / "v1" / "elections" / ars / "direct-votes.json").exists()

    # Add votes.toml BEFORE adding the gap -> freeze must stop naming both files
    (inst / "elections" / "votes.toml").write_text(_VOTES_TOML, encoding="utf-8")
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
                str(out_plain),
            ]
        )
        == 1
    )
    err = capsys.readouterr().err
    assert "votes.toml" in err
    assert "gaps.toml" in err
    assert "2016-06-12" in err

    # Add the matching gap to gaps.toml -> deterministic freeze of 13 files
    gaps_path = inst / "elections" / "gaps.toml"
    gaps_path.write_text(gaps_path.read_text(encoding="utf-8") + _EXTRA_GAPS, encoding="utf-8")

    out1 = tmp_path / "out1"
    out2 = tmp_path / "out2"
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
    assert len(files1) == 13
    assert files1 == files2
    for rel in files1:
        assert (out1 / rel).read_bytes() == (out2 / rel).read_bytes()

    base = out1 / "v1" / "elections" / ars
    dv = json.loads((base / "direct-votes.json").read_text(encoding="utf-8"))
    wahlen_validator.validate("getDirectVotes", f"/v1/elections/{ars}/direct-votes", dv)

    # Gap stays in getElections and is not repeated in direct-votes
    catalogue = json.loads((out1 / "v1" / "elections" / f"{ars}.json").read_text(encoding="utf-8"))
    assert any(g["kind"] == "municipal_referendum" for g in catalogue["gaps"])
    assert "gaps" not in dv

    # Order: votes newest first, petitions newest first, rules in file order (state before municipality)
    assert [v["date"] for v in dv["votes"]] == ["2022-10-09", "2016-06-12", "2005-09-18"]
    assert len(dv["petitions"]) == 1
    assert dv["petitions"][0]["date"] == "2024-02-15"
    assert [r["level"] for r in dv["rules"]] == ["state", "municipality"]

    # Partial vote (2022): null stays null, share_percent computed
    r_partial = dv["votes"][0]["results"][0]
    assert r_partial["entitled"] is None
    assert r_partial["voters"] is None
    assert r_partial["invalid"] is None
    assert r_partial["turnout_percent"] is None
    assert [o["share_percent"] for o in r_partial["options"]] == [42.5, 57.5]
    assert [o["of_entitled_percent"] for o in r_partial["options"]] == [None, None]

    # Unknown vote (2016): no source, no results
    assert dv["votes"][1]["outcome"] == "unknown"
    assert dv["votes"][1]["source_url"] is None
    assert dv["votes"][1]["results"] == []

    # Full vote (2005): state + county areas, 3 options, all shares computed
    r_state = dv["votes"][2]["results"][0]
    assert r_state["area_level"] == "state"
    assert r_state["turnout_percent"] == 76.4
    assert [o["share_percent"] for o in r_state["options"]] == [56.0, 30.0, 14.0]
    assert [o["of_entitled_percent"] for o in r_state["options"]] == [42.0, 22.5, 10.5]

    # records CLI checks 120-day freshness on votes.toml
    capsys.readouterr()
    assert wahlen_main(["records", "--instance", str(inst), "--today", "2026-12-26"]) == 0
    assert wahlen_main(["records", "--instance", str(inst), "--today", "2027-04-26"]) == 1
    rec_out = capsys.readouterr().out
    assert "121 days old" in rec_out
    assert "https://land.example.invalid/kommunalrecht/buergerentscheid" in rec_out

    # L3 (votes.py default today): a future date in votes.toml stops CLI freeze
    (inst / "elections" / "votes.toml").write_text(
        _VOTES_TOML.replace("checked_on = 2026-12-26", "checked_on = 2099-01-01", 1),
        encoding="utf-8",
    )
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
        == 1
    )
    future_err = capsys.readouterr().err
    assert "votes.toml" in future_err
    assert "2099-01-01" in future_err
    assert "is in the future" in future_err

    # Removing votes.toml prunes direct-votes.json cleanly
    (inst / "elections" / "votes.toml").unlink()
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
    assert not (base / "direct-votes.json").exists()
    assert len(list(out1.rglob("*.json"))) == 12
