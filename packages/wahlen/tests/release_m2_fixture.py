"""Shared M2 fixture setup helpers for fake-DB unit tests and PostgreSQL system tests."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import date
from typing import Any

from wahlen.instance import load_elections_instance
from wahlen.load import load_election_input
from wahlen.load_source import load_publisher_source
from wahlen.model import (
    BilingualText,
    ContestRow,
    ElectionInput,
    ElectionNote,
    NoteRow,
    OptionRow,
    OptionSeatRow,
    SeatAllocationRow,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)


def _decl_for(cfg: Any, source_id: str) -> Any:
    for decl in cfg.elections:
        for src in decl.sources:
            if src.meta.id == source_id:
                return src
    raise AssertionError(f"Source {source_id!r} not found")


def _write_m2_instance_files(bundle: Any) -> None:
    elections_dir = bundle.instance_dir / "elections"
    parties_toml = elections_dir / "parties.toml"
    parties_toml.write_text(
        parties_toml.read_text(encoding="utf-8").replace(
            'evidence = "Local voter group registered in Musterhausen."\n',
            'successor_of = "buergerliste-alt"\n'
            'evidence = "Local voter group registered in Musterhausen."\n\n'
            '[[parties]]\nkey = "buergerliste-alt"\nshort_name = "BLA"\n'
            'name = "Bürgerliste Alt"\nkind = "voter_group"\n'
            'aliases = ["BLA"]\nevidence = "Predecessor local voter group."\n',
        ),
        encoding="utf-8",
    )
    (elections_dir / "gaps.toml").write_text(
        '[[gap]]\nkind = "european"\nfrom = 2019-05-26\nto = 2019-05-26\n'
        'missing = "everything"\n'
        'note = { de = "Europawahl 2019 fehlt im Test.", en = "2019 European election missing in test." }\n',
        encoding="utf-8",
    )
    (elections_dir / "coming.toml").write_text(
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

[[coming]]
kind = "european"
certainty = "announced"
year = 2029
title = { de = "Europawahl 2029", en = "European election 2029" }
when = { de = "Frühjahr 2029", en = "spring 2029" }
source_url = "https://example.invalid/ni/dates-eu"
checked_on = 2026-12-25
""",
        encoding="utf-8",
    )
    (elections_dir / "checks.toml").write_text(
        '[[accepted]]\nelection = "buergerentscheid-2024"\ncheck = "votes_equal_valid"\n'
        'reason = { de = "Amtliche Berichtigung: gültige Stimmen um einen Zettel falsch.", '
        'en = "Official erratum: printed valid total off by one ballot." }\n',
        encoding="utf-8",
    )

    members: list[str] = []
    idx = 0
    for grp, count in (("CDU", 10), ("SPD", 7), ("BLM", 4)):
        for n in range(1, count + 1):
            idx += 1
            role = 'role = { de = "Ratsvorsitzende", en = "Council chair" }\n' if idx == 1 else ""
            members.append(
                f'[[member]]\nname = "Mitglied {grp} {n}"\ngroup = "{grp}"\n'
                f"{role}since = 2021-09-12\n"
                'since_url = "https://example.invalid/ni/notice-2021.pdf"\n'
                f'profile_url = "https://example.invalid/ni/council/{idx}"\n'
            )
    (elections_dir / "council.toml").write_text(
        'as_of = 2026-12-25\nelection = "gemeinderatswahl-2021"\ntotal = 21\n'
        'source_url = "https://example.invalid/ni/council"\n'
        'election_notice_url = "https://example.invalid/ni/notice-2021.pdf"\n\n'
        '[[group]]\nname = "CDU"\nparty = "cdu"\nseats = 10\ndirect_seats = 7\n\n'
        '[[group]]\nname = "SPD"\nparty = "spd"\nseats = 7\ndirect_seats = 3\n\n'
        '[[group]]\nname = "BLM"\nparty = "buergerliste-musterhausen"\nseats = 4\ndirect_seats = 0\n\n'
        + "\n".join(members),
        encoding="utf-8",
    )

    sources_toml = elections_dir / "sources.toml"
    raw = sources_toml.read_text(encoding="utf-8")
    sources_toml.write_text(
        raw.replace(
            'title = { de = "Bundestagswahl 2025", en = "Federal election 2025" }\n',
            'title = { de = "Bundestagswahl 2025", en = "Federal election 2025" }\n'
            'note = { de = "Hinweis Deutsch 2025.", en = "English note 2025." }\n',
            1,
        )
        .replace(
            'id = "ni-btw-2025"\narchive = "niedersachsen"\nformat = "federal_zip"\n'
            'file = "bundestag-2025/btw25_wbz.zip"\npublisher = "Landeswahlleitung Niedersachsen"\n',
            'id = "ni-btw-2025"\narchive = "federal"\nformat = "federal_zip"\n'
            'file = "bundestag-2025/btw25_wbz.zip"\npublisher = "Die Bundeswahlleiterin"\n',
            1,
        )
        .replace('licence = "DL-DE-BY-2.0"\n', "", 1),
        encoding="utf-8",
    )
    (bundle.instance_dir / "sources" / "wahlen_bund_test.toml").write_text(
        'id = "wahlen_bund_test"\ndataset = "wahlen"\n'
        'title = "Bundeswahlergebnisse (Test)"\n'
        'publisher = "Die Bundeswahlleiterin"\n'
        'address = "https://example.invalid/bund"\n'
        'terms = "Reproduce with source attribution."\n\n'
        '[load]\narchive = "federal"\norder = 10\n',
        encoding="utf-8",
    )


def prepare_and_load_m2_musterhausen(
    conn: Any,
    bundle: Any,
    *,
    register_fn: Callable[[], None],
) -> tuple[Any, tuple[Any, ...], dict[str, str]]:
    """Load the enriched Musterhausen fixture exercising all 149 exported columns."""
    _write_m2_instance_files(bundle)
    register_fn()
    cfg = load_elections_instance(bundle.instance_dir, catalogue_dir=bundle.catalogue_dir)
    federal_pub = load_publisher_source(
        bundle.instance_dir, "wahlen_bund_test", catalogue_dir=bundle.catalogue_dir
    )
    fed_decl = _decl_for(cfg, "ni-btw-2025")
    fed_note = (ElectionNote("Hinweis Deutsch 2025.", "English note 2025.", "reading"),)
    fed_primary = replace(bundle.federal_primary, sources=(fed_decl.meta,), reader_notes=fed_note)
    fed_second = replace(bundle.federal_second, reader_notes=fed_note)

    # All 11 turnout figures strictly distinct (413+82+5=500, 301+70=371, 19+51=70, 11+360=371).
    distinct_turnout = TurnoutRow(
        entitled=500,
        entitled_without_card=413,
        entitled_with_card=82,
        entitled_added=5,
        voters=371,
        voters_without_card=301,
        voters_with_card=70,
        voters_ballot_box_with_card=19,
        voters_postal=51,
        invalid=11,
        valid=360,
    )
    m1_units = list(bundle.mayor_round1.units)
    m1_u0 = m1_units[0]
    m1_units[0] = replace(
        m1_u0,
        contests=(
            replace(
                m1_u0.contests[0],
                turnout=distinct_turnout,
                votes=(
                    VoteRow(option_position=1, votes=170),
                    VoteRow(option_position=2, votes=125),
                    VoteRow(option_position=3, votes=65),
                ),
            ),
        ),
    )
    mayor_r1 = replace(bundle.mayor_round1, units=tuple(m1_units))

    # Off-by-one vote sum on referendum unit 001 (accepted in checks.toml) keeps ballots_equal_voters green.
    ref_units = list(bundle.referendum_primary.units)
    ref_u0 = ref_units[0]
    ref_uc0 = ref_u0.contests[0]
    ref_votes = list(ref_uc0.votes)
    ref_votes[0] = replace(ref_votes[0], votes=(ref_votes[0].votes or 0) + 1)
    ref_units[0] = replace(ref_u0, contests=(replace(ref_uc0, votes=tuple(ref_votes)),))
    ref_primary = replace(bundle.referendum_primary, units=tuple(ref_units))
    ref_second = replace(bundle.referendum_second, units=tuple(ref_units))

    # Explicit seats + direct_seats + women + men on gemeinderatswahl-2021.
    grw_tot = bundle.council.printed_totals[0]
    grw_council = replace(
        bundle.council,
        printed_totals=(
            replace(
                grw_tot,
                contests=(
                    replace(
                        grw_tot.contests[0],
                        seats=SeatAllocationRow(
                            regular=19,
                            awarded=21,
                            options=(
                                OptionSeatRow(1, seats=10, direct_seats=7, women=4, men=6),
                                OptionSeatRow(2, seats=7, direct_seats=3, women=3, men=4),
                                OptionSeatRow(3, seats=4, direct_seats=0, women=2, men=2),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )

    sha_by_source: dict[str, str] = {}
    for inp, sid, fname, pub in (
        (fed_primary, "ni-btw-2025", "btw25_wbz.zip", federal_pub),
        (fed_second, "ni-btw-2025-second", "btw25_second.xlsx", bundle.publisher_source),
        (mayor_r1, "ni-bm-2024-r1", "bm24_r1.xlsx", bundle.publisher_source),
        (bundle.mayor_round2, "ni-bm-2024-r2", "bm24_r2.xlsx", bundle.publisher_source),
        (ref_primary, "ni-be-2024", "be24.xlsx", bundle.publisher_source),
        (ref_second, "ni-be-2024-second", "be24_second.xlsx", bundle.publisher_source),
        (grw_council, "ni-grw-2021", "grw21.xlsx", bundle.publisher_source),
    ):
        decl = _decl_for(cfg, sid)
        sha_by_source[sid] = decl.meta.sha256
        load_election_input(
            conn,
            inp,
            cfg=cfg,
            publisher_source=pub,
            source_decl=decl,
            filename=fname,
            sha256=decl.meta.sha256,
            file_bytes=2048,
            fetched_at="2026-12-25",
        )

    combined = (
        replace(
            fed_primary, sources=(fed_decl.meta, *fed_second.sources), second_sources=(fed_second,)
        ),
        mayor_r1,
        bundle.mayor_round2,
        replace(
            ref_primary,
            sources=(*ref_primary.sources, *ref_second.sources),
            second_sources=(ref_second,),
        ),
        grw_council,
    )
    return cfg, combined, sha_by_source


def prepare_and_load_share_and_negative(
    conn: Any,
    bundle: Any,
    *,
    register_fn: Callable[[], None],
) -> None:
    """Load council share/negative votes and a municipality_part district election."""
    sources_toml = bundle.instance_dir / "elections" / "sources.toml"
    parts = sources_toml.read_text(encoding="utf-8").split("[[election]]\n")
    part_sha = "8" * 64
    part_block = (
        "\n[[election]]\n"
        'slug = "kreiswahl-2013"\n'
        'kind = "district_council"\n'
        "date = 2013-05-26\n"
        "round = 1\n"
        'title = { de = "Kreiswahl 2013", en = "County council election 2013" }\n\n'
        "[[election.source]]\n"
        'id = "ni-kw-2013"\n'
        'role = "primary"\n'
        'publisher = "Landeswahlleitung Niedersachsen"\n'
        'title = "Amtliches Ergebnis ni-kw-2013"\n'
        'official_url = "https://example.invalid/ni/ni-kw-2013.xlsx"\n'
        f'sha256 = "{part_sha}"\n'
        'retrieved_on = "2026-12-25"\n'
        'licence = "DL-DE-BY-2.0"\n'
        'channel = "official"\n'
        'format = "state_workbook"\n'
        'file = "kw13.xlsx"\n'
    )
    sources_toml.write_text(
        parts[0]
        + "".join("[[election]]\n" + b for b in parts[1:] if '"gemeinderatswahl-2021"' in b)
        + part_block,
        encoding="utf-8",
    )
    places_toml = bundle.instance_dir / "elections" / "places.toml"
    places_toml.write_text(
        places_toml.read_text(encoding="utf-8")
        + '\n[[unresolved]]\nelection = "gemeinderatswahl-2021"\n'
        'reason = { de = "Test.", en = "Test." }\n'
        '\n[[unresolved]]\nelection = "kreiswahl-2013"\n'
        'reason = { de = "Nur Gemeindeteile.", en = "Municipality parts only." }\n',
        encoding="utf-8",
    )
    register_fn()
    cfg = load_elections_instance(bundle.instance_dir, catalogue_dir=bundle.catalogue_dir)
    decl = _decl_for(cfg, "ni-grw-2021")
    special_inp = ElectionInput(
        slug="gemeinderatswahl-2021",
        kind="municipal_council",
        election_date=date(2021, 9, 12),
        round=1,
        title=BilingualText("Gemeinderatswahl 2021", "Municipal council election 2021"),
        result_status="final",
        contests=(
            ContestRow(
                "single",
                1,
                (
                    OptionRow(1, "list", "CDU", "CDU", "CDU"),
                    OptionRow(2, "list", "SPD", "SPD", "SPD"),
                ),
                votes_per_voter=3,
            ),
        ),
        units=(
            UnitRow(
                area_key=bundle.ars,
                number="001",
                printed_name="Norddorf 1",
                kind="ballot_box",
                postal_mode="included",
                source_ref="grw21.xlsx:row 5",
                contests=(
                    UnitContestRow(
                        contest_kind="single",
                        contest_position=1,
                        turnout=TurnoutRow(entitled=200, voters=100, invalid=1, valid=99),
                        votes=(
                            VoteRow(option_position=1, votes=100),
                            VoteRow(option_position=2, votes=-1),
                        ),
                    ),
                ),
            ),
        ),
        printed_totals=(
            UnitRow(
                area_key=bundle.ars,
                number="",
                printed_name="Musterhausen",
                kind="total",
                postal_mode="included",
                source_ref="grw21.xlsx:row 4",
                contests=(
                    UnitContestRow(
                        contest_kind="single",
                        contest_position=1,
                        turnout=TurnoutRow(entitled=200, voters=100),
                        votes=(
                            VoteRow(option_position=1, votes=None, printed_share="62.500000"),
                            VoteRow(option_position=2, votes=None, printed_share="37.500000"),
                        ),
                    ),
                ),
            ),
        ),
        notes=(
            NoteRow(
                code="negative_vote_count",
                message="Correction from returning officer notice",
                source_ref="grw21.xlsx:row 5",
            ),
        ),
        sources=(decl.meta,),
    )
    load_election_input(
        conn,
        special_inp,
        cfg=cfg,
        publisher_source=bundle.publisher_source,
        source_decl=decl,
        filename="grw21.xlsx",
        sha256=decl.meta.sha256,
        file_bytes=2048,
        fetched_at="2026-12-25",
    )

    part_decl = _decl_for(cfg, "ni-kw-2013")
    part_inp = ElectionInput(
        slug="kreiswahl-2013",
        kind="district_council",
        election_date=date(2013, 5, 26),
        round=1,
        title=BilingualText("Kreiswahl 2013", "County council election 2013"),
        result_status="final",
        contests=(
            ContestRow(
                "single",
                1,
                (
                    OptionRow(1, "list", "CDU", "CDU", "CDU"),
                    OptionRow(2, "list", "SPD", "SPD", "SPD"),
                ),
                votes_per_voter=1,
            ),
        ),
        units=(
            UnitRow(
                area_key=bundle.ars,
                number="",
                printed_name="Musterhausen WK 1 bis 4",
                kind="municipality_part",
                postal_mode="included",
                source_ref="kw13.xlsx:row 2",
                contests=(
                    UnitContestRow(
                        contest_kind="single",
                        contest_position=1,
                        turnout=TurnoutRow(entitled=300, voters=200, invalid=2, valid=198),
                        votes=(
                            VoteRow(option_position=1, votes=110),
                            VoteRow(option_position=2, votes=88),
                        ),
                    ),
                ),
            ),
            UnitRow(
                area_key=bundle.ars,
                number="",
                printed_name="Musterhausen WK 5 bis 8",
                kind="municipality_part",
                postal_mode="included",
                source_ref="kw13.xlsx:row 3",
                contests=(
                    UnitContestRow(
                        contest_kind="single",
                        contest_position=1,
                        turnout=TurnoutRow(entitled=250, voters=170, invalid=1, valid=169),
                        votes=(
                            VoteRow(option_position=1, votes=90),
                            VoteRow(option_position=2, votes=79),
                        ),
                    ),
                ),
            ),
        ),
        printed_totals=(),
        notes=(),
        sources=(part_decl.meta,),
    )
    load_election_input(
        conn,
        part_inp,
        cfg=cfg,
        publisher_source=bundle.publisher_source,
        source_decl=part_decl,
        filename="kw13.xlsx",
        sha256=part_decl.meta.sha256,
        file_bytes=2048,
        fetched_at="2026-12-25",
    )
