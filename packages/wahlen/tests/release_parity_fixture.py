"""Shared rich invented-municipality fixture covering every published wahlen table and column."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

from wahlen.instance import load_elections_instance
from wahlen.load import load_election_input
from wahlen.model import (
    BilingualText,
    ContestRow,
    ElectionInput,
    ElectionNote,
    OptionRow,
    OptionSeatRow,
    SeatAllocationRow,
    SourceMeta,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)
from wahlen.references import (
    ReferenceBasisInput,
    ReferenceContestInput,
    ReferenceOptionInput,
    ReferenceTotalInput,
    load_reference_registry,
)


def _decl_for(cfg: Any, source_id: str) -> Any:
    for decl in cfg.elections:
        for src in decl.sources:
            if src.meta.id == source_id:
                return src
    raise AssertionError(f"Source {source_id!r} not found")


def write_rich_parity_records(instance_dir: Path, *, include_votes: bool = True) -> None:
    """Populate gaps, coming, votes, council, unresolved places and extra sources."""
    ed = instance_dir / "elections"
    (ed / "gaps.toml").write_text(
        """
[[gap]]
kind = "federal"
from = 2021-09-26
to = 2021-09-26
missing = "votes"
contest = "first_vote"
note = { de = "Nur Zweitstimmen vorhanden; Erststimmen fehlen.", en = "Second votes only; first votes are absent." }

[[gap]]
kind = "european"
from = 2019-05-26
to = 2019-05-26
missing = "everything"
note = { de = "Europawahl 2019 liegt nicht vor.", en = "2019 European election is not on file." }

[[gap]]
kind = "municipal_referendum"
from = 2015-04-12
to = 2015-04-12
missing = "everything"
note = { de = "Bürgerentscheid 2015 ohne amtliches Ergebnis.", en = "2015 municipal referendum without official result." }
""",
        encoding="utf-8",
    )
    (ed / "coming.toml").write_text(
        """
[[coming]]
kind = "state"
certainty = "window"
from = 2027-09-01
to = 2027-10-31
title = { de = "Landtagswahl Niedersachsen", en = "Lower Saxony state election" }
when = { de = "Herbst 2027", en = "autumn 2027" }
note = { de = "Vorläufiger Zeitraum.", en = "Provisional window." }
source_url = "https://example.invalid/ni/dates-window"
checked_on = 2026-12-25
""",
        encoding="utf-8",
    )
    votes_path = ed / "votes.toml"
    if include_votes:
        votes_path.write_text(
            """
[[vote]]
kind = "state_referendum"
date = 2022-05-15
title = { de = "Volksentscheid Beispiel", en = "State referendum example" }
question_note = { de = "Ob Regel A gilt.", en = "Whether rule A applies." }
scope = "state"
outcome = "accepted"
note = { de = "Am Tag der Landtagswahl abgestimmt.", en = "Held on state election day." }
source_url = "https://example.invalid/ni/ref-2022"
source_title = { de = "Landeswahlleitung Niedersachsen", en = "Lower Saxony Returning Officer" }
checked_on = 2026-12-25

[[vote.option]]
name = { de = "Entwurf A", en = "Draft A" }
text = { de = "Text A.", en = "Text A." }

[[vote.option]]
name = { de = "Entwurf B", en = "Draft B" }
text = { de = "Text B.", en = "Text B." }

[[vote.option]]
name = { de = "Ablehnung", en = "Reject both" }
text = { de = "Keiner der Entwürfe.", en = "Neither draft." }

[[vote.result]]
area_name = { de = "Niedersachsen", en = "Lower Saxony" }
area_level = "state"
entitled = 1000
voters = 600
invalid = 10
valid = 590
votes = [350, 140, 100]
source_url = "https://example.invalid/ni/ref-2022-table"
source_title = { de = "Amtlicher Bericht 2022", en = "Official report 2022" }
source_ref = "S. 12"

[[vote.result]]
area_name = { de = "Landkreis Musterland", en = "Musterland County" }
area_level = "county"
entitled = 200
voters = 120
invalid = 2
valid = 118
votes = [70, 30, 18]
source_url = "https://example.invalid/ni/ref-2022-table"
source_title = { de = "Amtlicher Bericht 2022", en = "Official report 2022" }
source_ref = "S. 13"

[[vote]]
kind = "state_referendum"
date = 2020-03-08
title = { de = "Volksentscheid ohne Einzelstimmen", en = "State referendum without option counts" }
question_note = { de = "Ob Regel B gilt.", en = "Whether rule B applies." }
scope = "state"
outcome = "quorum_missed"
source_url = "https://example.invalid/ni/ref-2020"
source_title = { de = "Landeswahlleitung Niedersachsen", en = "Lower Saxony Returning Officer" }
checked_on = 2026-12-25

[[vote.option]]
name = { de = "Ja", en = "Yes" }
text = { de = "Zustimmung.", en = "Approve." }

[[vote.option]]
name = { de = "Nein", en = "No" }
text = { de = "Ablehnung.", en = "Reject." }

[[vote.result]]
area_name = { de = "Niedersachsen", en = "Lower Saxony" }
area_level = "state"
entitled = 1000
voters = 250
invalid = 5
valid = 245
source_url = "https://example.invalid/ni/ref-2020-table"
source_title = { de = "Amtlicher Bericht 2020", en = "Official report 2020" }
source_ref = "S. 4"

[[vote]]
kind = "municipal_referendum"
date = 2015-04-12
title = { de = "Bürgerentscheid 2015", en = "Municipal referendum 2015" }
question_note = { de = "Ob das Bad saniert wird.", en = "Whether the pool is renovated." }
scope = "municipality"
outcome = "unknown"
note = { de = "Nur aus der Presse bekannt.", en = "Known from press reports only." }
checked_on = 2026-12-25

[[petition]]
date = 2023-06-15
title = { de = "Bürgerbegehren Parkplatz", en = "Citizens' petition on parking" }
note = { de = "Vom Rat für unzulässig erklärt.", en = "Held inadmissible by the council." }
source_url = "https://example.invalid/ni/petition-2023"
source_title = { de = "Amtliche Bekanntmachung 2023", en = "Official notice 2023" }
checked_on = 2026-12-25

[[petition]]
year = 2018
title = { de = "Bürgerbegehren Haushalt", en = "Citizens' petition on budget" }
note = { de = "Haushaltssatzungen sind ausgeschlossen.", en = "Budget bylaws are excluded." }
source_url = "https://example.invalid/ni/petition-2018"
source_title = { de = "Amtliche Bekanntmachung 2018", en = "Official notice 2018" }

[[rule]]
level = "municipality"
title = { de = "So kommt ein Bürgerentscheid zustande", en = "How a municipal referendum comes about" }
source_url = "https://example.invalid/ni/rules-muni"
source_title = { de = "Landesportal Kommunalrecht", en = "State municipal law portal" }
as_of = 2025-01-01
checked_on = 2026-12-25
steps = [
  { de = "Schritt eins.", en = "Step one." },
  { de = "Schritt zwei.", en = "Step two." },
]

[[rule]]
level = "state"
title = { de = "So kommt ein Volksentscheid zustande", en = "How a state referendum comes about" }
source_url = "https://example.invalid/ni/rules-state"
source_title = { de = "Landesportal Volksabstimmungen", en = "State referendum portal" }
as_of = 2025-01-01
checked_on = 2026-12-25
steps = [
  { de = "Landesschritt eins.", en = "State step one." },
]
""",
            encoding="utf-8",
        )
    elif votes_path.exists():
        votes_path.unlink()

    members: list[str] = []
    idx = 0
    for grp, count in (("CDU", 10), ("SPD", 7), ("BLM", 4)):
        for n in range(1, count + 1):
            idx += 1
            members.append(
                f'[[member]]\nname = "Mitglied {grp} {n}"\ngroup = "{grp}"\n'
                "since = 2021-09-12\n"
                'since_url = "https://example.invalid/ni/notice-2021.pdf"\n'
                f'profile_url = "https://example.invalid/ni/council/{idx}"\n'
            )
    (ed / "council.toml").write_text(
        'as_of = 2026-12-25\nelection = "gemeinderatswahl-2021"\ntotal = 21\n'
        'source_url = "https://example.invalid/ni/council"\n'
        'election_notice_url = "https://example.invalid/ni/notice-2021.pdf"\n\n'
        '[[group]]\nname = "CDU"\nparty = "cdu"\nseats = 10\n\n'
        '[[group]]\nname = "SPD"\nparty = "spd"\nseats = 7\n\n'
        '[[group]]\nname = "BLM"\nparty = "buergerliste-musterhausen"\nseats = 4\n\n'
        '[[election_group]]\nname = "CDU"\nparty = "cdu"\nseats = 10\n\n'
        '[[election_group]]\nname = "SPD"\nparty = "spd"\nseats = 7\n\n'
        '[[election_group]]\nname = "BLM"\nparty = "buergerliste-musterhausen"\nseats = 4\n\n'
        + "\n".join(members)
        + """
[[change]]
date = 2024-04-01
group = "SPD"
source_url = "https://example.invalid/ni/change-2024.pdf"

[[change]]
group = "CDU"
note = { de = "Ein Sitz neu besetzt; Bekanntmachung fehlt.", en = "One seat refilled; notice absent." }

[[earlier]]
election = "gemeinderatswahl-2011"
date = 2011-09-11
total = 19
source_url = "https://example.invalid/ni/council-2011.pdf"
groups = [
  { name = "CDU", party = "cdu", seats = 9, direct_seats = 6 },
  { name = "SPD", party = "spd", seats = 7, direct_seats = 3 },
  { name = "Wählergruppen", seats = 3 },
]

[[elsewhere]]
level = "district"
title = { de = "Kreistag Musterland", en = "Musterland county council" }
url = "https://example.invalid/ni/county-council"

[[elsewhere]]
level = "state"
title = { de = "Landtag Niedersachsen", en = "Lower Saxony state parliament" }
url = "https://example.invalid/ni/state-parliament"
""",
        encoding="utf-8",
    )

    places_toml = ed / "places.toml"
    places_toml.write_text(
        places_toml.read_text(encoding="utf-8")
        + '\n[[unresolved]]\nelection = "gemeinderatswahl-2016"\n'
        'reason = { de = "Nur Gemeindesumme ohne Wahlbezirke.", en = "Municipal total without polling districts." }\n',
        encoding="utf-8",
    )

    sources_toml = ed / "sources.toml"
    raw = sources_toml.read_text(encoding="utf-8")
    grw16_p_sha = "5" * 64
    grw16_s_sha = "6" * 64
    sources_toml.write_text(
        raw.replace(
            'title = { de = "Bundestagswahl 2025", en = "Federal election 2025" }\n',
            'title = { de = "Bundestagswahl 2025", en = "Federal election 2025" }\n'
            'note = { de = "Hinweis zur Bundestagswahl 2025.", en = "Reader note on 2025 federal election.", kind = "provenance" }\n',
            1,
        ).replace(
            'channel = "official"\n',
            'channel = "official"\n'
            'note = { de = "Quellenhinweis Deutsch.", en = "Source provenance note." }\n',
            1,
        )
        + f"""
[[election]]
slug = "gemeinderatswahl-2016"
kind = "municipal_council"
date = 2016-09-11
round = 1
title = {{ de = "Gemeinderatswahl 2016", en = "Municipal council election 2016" }}

[[election.source]]
id = "ni-grw-2016"
role = "primary"
publisher = "Landeswahlleitung Niedersachsen"
title = "Gemeinderatswahl 2016 (Stimmen)"
official_url = "https://example.invalid/ni/grw16.xlsx"
sha256 = "{grw16_p_sha}"
retrieved_on = "2026-12-25"
licence = "DL-DE-BY-2.0"
channel = "official"
format = "state_workbook"
file = "grw16.xlsx"

[[election.source]]
id = "ni-grw-2016-second"
role = "second_source"
publisher = "Landeswahlleitung Niedersachsen"
title = "Gemeinderatswahl 2016 (Stimmen und Sitze)"
official_url = "https://example.invalid/ni/grw16_second.xlsx"
sha256 = "{grw16_s_sha}"
retrieved_on = "2026-12-25"
licence = "DL-DE-BY-2.0"
channel = "official"
format = "state_workbook"
file = "grw16_second.xlsx"
""",
        encoding="utf-8",
    )


def prepare_and_load_rich_parity_instance(
    conn: Any,
    bundle: Any,
    *,
    register_fn: Callable[[], None] | None = None,
    include_votes: bool = True,
) -> Any:
    """Write and load the rich parity fixture exercising every published table and trailing column."""
    write_rich_parity_records(bundle.instance_dir, include_votes=include_votes)
    if register_fn is not None:
        register_fn()
    else:
        conn.register_dataset("wahlen", "CC-BY-4.0")

    cfg = load_elections_instance(bundle.instance_dir, catalogue_dir=bundle.catalogue_dir)
    fed_decl = _decl_for(cfg, "ni-btw-2025")

    # State reference with basis="unknown" triggers a real reason_de/reason_en in reference_turnout.csv.
    state_area = load_reference_registry().state_for_municipality(bundle.ars)
    assert state_area is not None
    state_ref = ReferenceTotalInput(
        area=state_area,
        election_kind="federal",
        election_date=date(2025, 2, 23),
        round=1,
        source_key=fed_decl.meta.id,
        sha256=fed_decl.meta.sha256,
        result_status="final",
        contests=(
            ReferenceContestInput(
                contest_kind="second_vote",
                contest_position=1,
                bases=(
                    ReferenceBasisInput(
                        basis="unknown",
                        districts=10,
                        entitled=2000,
                        entitled_with_card=400,
                        voters=1500,
                        voters_with_card=300,
                        invalid=20,
                        valid=1480,
                        options=(
                            ReferenceOptionInput(1, "CDU", "CDU", "list", 550),
                            ReferenceOptionInput(2, "SPD", "SPD", "list", 430),
                            ReferenceOptionInput(3, "GRÜNE", "GRÜNE", "list", 300),
                            ReferenceOptionInput(4, "AfD", "AfD", "list", 200),
                        ),
                    ),
                ),
            ),
        ),
        notes=(),
        reader="test",
        filename="btw25_wbz.zip",
    )
    fed_note = (
        ElectionNote(
            "Hinweis zur Bundestagswahl 2025.",
            "Reader note on 2025 federal election.",
            "provenance",
        ),
    )
    fed_primary = replace(
        bundle.federal_primary,
        sources=(fed_decl.meta,),
        reader_notes=fed_note,
        references=(state_ref,),
    )
    fed_second = replace(bundle.federal_second, reader_notes=fed_note)

    # 2021 council primary omits seats so council.toml backfills them (filling seats.source_url).
    c21_tot = bundle.council.printed_totals[0]
    council_2021 = replace(
        bundle.council,
        printed_totals=(replace(c21_tot, contests=(replace(c21_tot.contests[0], seats=None),)),),
    )

    # 2016 council primary has votes only; agreeing second_source supplies the seats (empty source_url).
    grw16_p_decl = _decl_for(cfg, "ni-grw-2016")
    grw16_s_decl = _decl_for(cfg, "ni-grw-2016-second")
    c16_contests = (
        ContestRow(
            "single",
            1,
            (
                OptionRow(1, "list", "CDU", "CDU", "CDU"),
                OptionRow(2, "list", "SPD", "SPD", "SPD"),
                OptionRow(3, "list", "BLM", "BLM", "BLM"),
            ),
            votes_per_voter=3,
        ),
    )
    c16_base_contest = UnitContestRow(
        contest_kind="single",
        contest_position=1,
        turnout=TurnoutRow(entitled=580, voters=340, invalid=4, valid=990),
        votes=(VoteRow(1, 450), VoteRow(2, 330), VoteRow(3, 210)),
    )
    council_2016_primary = ElectionInput(
        slug="gemeinderatswahl-2016",
        kind="municipal_council",
        election_date=date(2016, 9, 11),
        round=1,
        title=BilingualText("Gemeinderatswahl 2016", "Municipal council election 2016"),
        result_status="final",
        contests=c16_contests,
        units=(),
        printed_totals=(
            UnitRow(
                area_key=bundle.ars,
                number="",
                printed_name="Musterhausen",
                kind="total",
                postal_mode="included",
                source_ref="grw16.xlsx:row 4",
                contests=(c16_base_contest,),
            ),
        ),
        notes=(),
        sources=(
            SourceMeta(
                id=grw16_p_decl.meta.id,
                role="primary",
                publisher=grw16_p_decl.meta.publisher,
                title=grw16_p_decl.meta.title,
                official_url=grw16_p_decl.meta.official_url,
                sha256=grw16_p_decl.meta.sha256,
                retrieved_on=grw16_p_decl.meta.retrieved_on,
                licence=grw16_p_decl.meta.licence,
                channel=grw16_p_decl.meta.channel,
            ),
        ),
    )
    council_2016_second = replace(
        council_2016_primary,
        printed_totals=(
            UnitRow(
                area_key=bundle.ars,
                number="",
                printed_name="Musterhausen",
                kind="total",
                postal_mode="included",
                source_ref="grw16_second.xlsx:row 4",
                contests=(
                    replace(
                        c16_base_contest,
                        seats=SeatAllocationRow(
                            regular=19,
                            awarded=19,
                            options=(
                                OptionSeatRow(1, seats=9, direct_seats=6, women=4, men=5),
                                OptionSeatRow(2, seats=6, direct_seats=3, women=3, men=3),
                                OptionSeatRow(3, seats=4, direct_seats=0, women=2, men=2),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        sources=(
            SourceMeta(
                id=grw16_s_decl.meta.id,
                role="second_source",
                publisher=grw16_s_decl.meta.publisher,
                title=grw16_s_decl.meta.title,
                official_url=grw16_s_decl.meta.official_url,
                sha256=grw16_s_decl.meta.sha256,
                retrieved_on=grw16_s_decl.meta.retrieved_on,
                licence=grw16_s_decl.meta.licence,
                channel=grw16_s_decl.meta.channel,
            ),
        ),
    )

    for inp, sid, fname in (
        (fed_primary, "ni-btw-2025", "btw25_wbz.zip"),
        (fed_second, "ni-btw-2025-second", "btw25_second.xlsx"),
        (bundle.mayor_round1, "ni-bm-2024-r1", "bm24_r1.xlsx"),
        (bundle.mayor_round2, "ni-bm-2024-r2", "bm24_r2.xlsx"),
        (bundle.referendum_primary, "ni-be-2024", "be24.xlsx"),
        (bundle.referendum_second, "ni-be-2024-second", "be24_second.xlsx"),
        (council_2021, "ni-grw-2021", "grw21.xlsx"),
        (council_2016_primary, "ni-grw-2016", "grw16.xlsx"),
        (council_2016_second, "ni-grw-2016-second", "grw16_second.xlsx"),
    ):
        src_decl = _decl_for(cfg, sid)
        load_election_input(
            conn,
            inp,
            cfg=cfg,
            publisher_source=bundle.publisher_source,
            source_decl=src_decl,
            filename=fname,
            sha256=src_decl.meta.sha256,
            file_bytes=2048,
            fetched_at="2026-12-25",
        )
    return cfg
