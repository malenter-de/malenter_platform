"""Invented Lower Saxony municipality fixture covering cases Malente does not have.

Provides a complete synthetic instance (``031590016016``, ``Musterhausen``)
and ``ElectionInput`` builders exercising all five scenarios required by the
``wa-load`` brief:
1. A postal district shared with a neighbouring municipality (``bundestagswahl-2025``).
2. Two polling districts merged on election day (``001`` counted in ``002``).
3. A mayoral run-off (``round = 1`` and ``round = 2``) with a place break.
4. A municipal referendum with an explicit ballot question (Ja/Nein) and a
   matching ``second_source``.
5. A village (``norddorf``) split between two polling districts (``001``, ``002``),
   plus a municipal council election with 3 votes per voter and official women/men
   seat counts.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from malenter.instance import AreaConfig
from wahlen.instance import ElectionsInstanceConfig, load_elections_instance
from wahlen.load_source import PublisherSourceConfig, load_publisher_source
from wahlen.model import (
    BilingualText,
    ContestRow,
    ElectionInput,
    NoteRow,
    OptionRow,
    OptionSeatRow,
    SeatAllocationRow,
    SourceMeta,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)

NI_ARS = "031590016016"
NI_NAME = "Musterhausen"
NI_AREA = AreaConfig(ars=NI_ARS, name=NI_NAME, level="municipality")
NI_RETRIEVED = date(2026, 12, 25)


def _sha(tag: str) -> str:
    return hashlib.sha256(tag.encode("utf-8")).hexdigest()


def _src(source_id: str, *, role: str = "primary") -> SourceMeta:
    return SourceMeta(
        id=source_id,
        publisher="Landeswahlleitung Niedersachsen",
        title=f"Amtliches Ergebnis {source_id}",
        official_url=f"https://example.invalid/ni/{source_id}.csv",
        sha256=_sha(source_id),
        retrieved_on=NI_RETRIEVED,
        licence="DL-DE-BY-2.0",
        channel="official",
        role="second_source" if role == "second_source" else "primary",
    )


def _opt(pos: int, name: str, *, kind: str = "list") -> OptionRow:
    return OptionRow(pos, kind, name, name, name)  # type: ignore[arg-type]


def _mk_unit(
    number: str,
    printed_name: str,
    *,
    kind: str = "ballot_box",
    postal_mode: str | None = "included",
    contest_kind: str = "single",
    source_ref: str,
    turnout: TurnoutRow,
    votes: tuple[tuple[int, int], ...],
    seats: SeatAllocationRow | None = None,
) -> UnitRow:
    return UnitRow(
        area_key=NI_ARS,
        number=number,
        printed_name=printed_name,
        kind=kind,  # type: ignore[arg-type]
        postal_mode=postal_mode,  # type: ignore[arg-type]
        source_ref=source_ref,
        contests=(
            UnitContestRow(
                contest_kind=contest_kind,  # type: ignore[arg-type]
                contest_position=1,
                turnout=turnout,
                votes=tuple(VoteRow(option_position=p, votes=v) for p, v in votes),
                seats=seats,
            ),
        ),
    )


@dataclass(frozen=True)
class InventedMunicipalityBundle:
    """Complete invented Lower Saxony instance on disk plus plain ``ElectionInput`` fixtures."""

    ars: str
    instance_dir: Path
    cfg: ElectionsInstanceConfig
    publisher_source: PublisherSourceConfig
    federal_primary: ElectionInput
    federal_second: ElectionInput
    mayor_round1: ElectionInput
    mayor_round2: ElectionInput
    referendum_primary: ElectionInput
    referendum_second: ElectionInput
    council: ElectionInput

    def all_combined_inputs(self) -> tuple[ElectionInput, ...]:
        """Return every election with second sources attached (matching file-freeze shape)."""
        fed_combined = ElectionInput(
            slug=self.federal_primary.slug,
            kind=self.federal_primary.kind,
            election_date=self.federal_primary.election_date,
            round=self.federal_primary.round,
            title=self.federal_primary.title,
            result_status=self.federal_primary.result_status,
            contests=self.federal_primary.contests,
            units=self.federal_primary.units,
            printed_totals=self.federal_primary.printed_totals,
            notes=self.federal_primary.notes,
            sources=(*self.federal_primary.sources, *self.federal_second.sources),
            second_sources=(self.federal_second,),
            reader_notes=self.federal_primary.reader_notes,
        )
        ref_combined = ElectionInput(
            slug=self.referendum_primary.slug,
            kind=self.referendum_primary.kind,
            election_date=self.referendum_primary.election_date,
            round=self.referendum_primary.round,
            title=self.referendum_primary.title,
            result_status=self.referendum_primary.result_status,
            contests=self.referendum_primary.contests,
            units=self.referendum_primary.units,
            printed_totals=self.referendum_primary.printed_totals,
            notes=self.referendum_primary.notes,
            sources=(*self.referendum_primary.sources, *self.referendum_second.sources),
            second_sources=(self.referendum_second,),
            reader_notes=self.referendum_primary.reader_notes,
        )
        return (
            fed_combined,
            self.mayor_round1,
            self.mayor_round2,
            ref_combined,
            self.council,
        )


def _write_instance_files(root: Path) -> None:
    elections_dir = root / "elections"
    sources_dir = root / "sources"
    elections_dir.mkdir(parents=True, exist_ok=True)
    sources_dir.mkdir(parents=True, exist_ok=True)

    (root / "instance.toml").write_text(
        f'state = "NI"\n\n[area]\nars = "{NI_ARS}"\nname = "{NI_NAME}"\nlevel = "municipality"\n\n'
        '[[area.localities]]\nslug = "norddorf"\nname = "Norddorf"\n\n'
        '[[area.localities]]\nslug = "sueddorf"\nname = "Süddorf"\n\n'
        '[datasets.wahlen]\ntitle = "Wahlen in Musterhausen"\n'
        'description = "Ergebnisse der fiktiven Gemeinde Musterhausen."\n'
        'licence = "CC-BY-4.0"\ncadence = "yearly"\n',
        encoding="utf-8",
    )
    (sources_dir / "wahlen_niedersachsen.toml").write_text(
        'id = "wahlen_niedersachsen"\ndataset = "wahlen"\n'
        'title = "Wahlergebnisse Niedersachsen"\n'
        'publisher = "Landeswahlleitung Niedersachsen"\n'
        'address = "https://example.invalid/ni"\nlicence = "DL-DE-BY-2.0"\n\n'
        '[manual_check]\nmonth = 10\nreason = "Synthetic test publisher."\n\n'
        '[ingest]\nfile = "instances/musterhausen/elections/sources.toml"\n'
        'entry = "[[election]]"\ncatalogue = "NI/WAHLEN"\n\n'
        '[load]\narchive = "niedersachsen"\norder = 80\n',
        encoding="utf-8",
    )
    (elections_dir / "places.toml").write_text(
        '[[place]]\nslug = "norddorf"\nname = "Norddorf"\n\n'
        '[[place.units]]\nelections = { from = 2020-01-01 }\nnumbers = ["001", "002"]\n'
        'evidence = { de = "Wahlbezirksverzeichnis Norddorf.", en = "Norddorf district register." }\n\n'
        '[[place]]\nslug = "sueddorf"\nname = "Süddorf"\n\n'
        '[[place.units]]\nelections = { from = 2020-01-01, to = 2024-09-15 }\nnumbers = ["003"]\n'
        'evidence = { de = "Wahlbezirksverzeichnis Süddorf.", en = "Süddorf district register." }\n'
        "comparable_with_next = false\n"
        'break_reason = { de = "Neuer Zuschnitt vor der Stichwahl.", en = "Boundary changed before run-off." }\n\n'
        '[[place.units]]\nelections = { from = 2024-09-16 }\nnumbers = ["003"]\n'
        'evidence = { de = "Geändertes Verzeichnis Süddorf.", en = "Updated Süddorf register." }\n',
        encoding="utf-8",
    )
    (elections_dir / "parties.toml").write_text(
        'no_party = ["Dr. Anna Beispiel", "Max Muster"]\n\n'
        '[[parties]]\nkey = "buergerliste-musterhausen"\nshort_name = "BLM"\n'
        'name = "Bürgerliste Musterhausen"\nkind = "voter_group"\n'
        'aliases = ["BLM", "Bürgerliste Musterhausen"]\n'
        'evidence = "Local voter group registered in Musterhausen."\n',
        encoding="utf-8",
    )
    (elections_dir / "gaps.toml").write_text("", encoding="utf-8")

    def _src_block(sid: str, fmt: str, rel: str, role: str = "primary") -> str:
        return (
            f'[[election.source]]\nid = "{sid}"\narchive = "niedersachsen"\nformat = "{fmt}"\n'
            f'file = "{rel}"\npublisher = "Landeswahlleitung Niedersachsen"\n'
            f'title = "Amtliches Ergebnis {sid}"\n'
            f'official_url = "https://example.invalid/ni/{sid}.csv"\n'
            f'sha256 = "{_sha(sid)}"\nretrieved_on = 2026-12-25\n'
            f'licence = "DL-DE-BY-2.0"\nchannel = "official"\nrole = "{role}"\n'
        )

    sources_toml = "\n".join(
        [
            '[[election]]\nslug = "bundestagswahl-2025"\nkind = "federal"\ndate = 2025-02-23\nround = 1\n'
            'title = { de = "Bundestagswahl 2025", en = "Federal election 2025" }\n',
            _src_block("ni-btw-2025", "federal_zip", "bundestag-2025/btw25_wbz.zip", "primary"),
            _src_block(
                "ni-btw-2025-second",
                "state_workbook",
                "bundestag-2025/btw25_second.xlsx",
                "second_source",
            ),
            '[[election]]\nslug = "buergermeisterwahl-2024"\nkind = "mayor"\ndate = 2024-09-08\nround = 1\n'
            'title = { de = "Bürgermeisterwahl 2024", en = "Mayoral election 2024" }\n',
            _src_block("ni-bm-2024-r1", "state_workbook", "mayor-2024/bm24_r1.xlsx"),
            '[[election]]\nslug = "buergermeisterwahl-2024-stichwahl"\nkind = "mayor"\ndate = 2024-09-22\nround = 2\n'
            'title = { de = "Bürgermeisterwahl 2024 (Stichwahl)", en = "Mayoral election 2024 (run-off)" }\n',
            _src_block("ni-bm-2024-r2", "state_workbook", "mayor-2024/bm24_r2.xlsx"),
            '[[election]]\nslug = "buergerentscheid-2024"\nkind = "municipal_referendum"\ndate = 2024-06-09\nround = 1\n'
            'title = { de = "Bürgerentscheid Freibad 2024", en = "Municipal referendum swimming pool 2024" }\n',
            _src_block("ni-be-2024", "state_workbook", "referendum-2024/be24.xlsx", "primary"),
            _src_block(
                "ni-be-2024-second",
                "state_workbook",
                "referendum-2024/be24_second.xlsx",
                "second_source",
            ),
            '[[election]]\nslug = "gemeinderatswahl-2021"\nkind = "municipal_council"\ndate = 2021-09-12\nround = 1\n'
            'title = { de = "Gemeinderatswahl 2021", en = "Municipal council election 2021" }\n'
            'votes_per_voter = 3\nvotes_per_voter_source = "§ 30 NKWG (drei Stimmen je Person)"\n',
            _src_block("ni-grw-2021", "municipal_table", "council-2021/grw21.xlsx"),
        ]
    )
    (elections_dir / "sources.toml").write_text(sources_toml, encoding="utf-8")


def build_invented_municipality(tmp_path: Path) -> InventedMunicipalityBundle:
    """Create the invented Lower Saxony municipality instance and all 5 scenario fixtures."""
    instance_dir = tmp_path / "instances" / "musterhausen"
    _write_instance_files(instance_dir)
    cfg = load_elections_instance(instance_dir)
    pub_src = load_publisher_source(instance_dir, "wahlen_niedersachsen")

    # 1 & 2: Federal 2025 — merged ballot box (001 in 002), shared postal district (9001),
    # split village Norddorf (001 + 002), split turnout, 0 vs absent option, second_source (not_compared).
    fed_contests = (
        ContestRow(
            kind="second_vote",
            position=1,
            votes_per_voter=1,
            options=(_opt(1, "CDU"), _opt(2, "SPD"), _opt(3, "FDP"), _opt(4, "GRÜNE")),
        ),
    )
    fed_units = (
        _mk_unit(
            "001",
            "Grundschule Norddorf Nord",
            postal_mode="separate",
            contest_kind="second_vote",
            source_ref="btw25.csv:line 2",
            turnout=TurnoutRow(
                entitled=180,
                entitled_without_card=140,
                entitled_with_card=40,
                entitled_added=0,
                voters=0,
                voters_without_card=0,
                voters_with_card=0,
                voters_ballot_box_with_card=0,
                voters_postal=None,
                invalid=0,
                valid=0,
            ),
            votes=((1, 0), (2, 0), (3, 0)),  # option 4 absent here!
        ),
        _mk_unit(
            "002",
            "Sporthalle Norddorf Süd",
            postal_mode="separate",
            contest_kind="second_vote",
            source_ref="btw25.csv:line 3",
            turnout=TurnoutRow(
                entitled=220,
                entitled_without_card=170,
                entitled_with_card=50,
                entitled_added=0,
                voters=210,
                voters_without_card=205,
                voters_with_card=5,
                voters_ballot_box_with_card=5,
                voters_postal=None,
                invalid=2,
                valid=208,
            ),
            votes=((1, 110), (2, 88), (3, 0), (4, 10)),
        ),
        _mk_unit(
            "003",
            "Dorfgemeinschaftshaus Süddorf",
            postal_mode="separate",
            contest_kind="second_vote",
            source_ref="btw25.csv:line 4",
            turnout=TurnoutRow(
                entitled=200,
                entitled_without_card=160,
                entitled_with_card=40,
                entitled_added=None,
                voters=120,
                voters_without_card=118,
                voters_with_card=2,
                voters_ballot_box_with_card=2,
                voters_postal=None,
                invalid=1,
                valid=119,
            ),
            votes=((1, 60), (2, 50), (3, 4), (4, 5)),
        ),
        _mk_unit(
            "9001",
            "Gemeinsamer Briefwahlbezirk Musterhausen / Nachbardorf",
            kind="postal",
            postal_mode=None,
            contest_kind="second_vote",
            source_ref="btw25.csv:line 5",
            turnout=TurnoutRow(
                entitled=None,
                entitled_with_card=None,
                voters=180,
                voters_with_card=180,
                voters_postal=180,
                invalid=2,
                valid=178,
            ),
            votes=((1, 80), (2, 70), (3, 8), (4, 20)),
        ),
    )
    fed_notes = (
        NoteRow("merged_ballot_box", "001 counted in 002.", "btw25.csv:line 2"),
        NoteRow("joint_postal_district", "9001 shared with neighbour.", "btw25.csv:line 5"),
    )
    federal_primary = ElectionInput(
        slug="bundestagswahl-2025",
        kind="federal",
        election_date=date(2025, 2, 23),
        round=1,
        title=BilingualText("Bundestagswahl 2025", "Federal election 2025"),
        result_status="final",
        contests=fed_contests,
        units=fed_units,
        printed_totals=(),
        notes=fed_notes,
        sources=(_src("ni-btw-2025", role="primary"),),
    )
    federal_second = ElectionInput(
        slug="bundestagswahl-2025",
        kind="federal",
        election_date=date(2025, 2, 23),
        round=1,
        title=BilingualText("Bundestagswahl 2025", "Federal election 2025"),
        result_status="final",
        contests=fed_contests,
        units=fed_units,
        printed_totals=(),
        notes=fed_notes,
        sources=(_src("ni-btw-2025-second", role="second_source"),),
    )

    # 3: Mayoral election round 1 and round 2 (run-off) with Süddorf break.
    mayor_round1 = ElectionInput(
        slug="buergermeisterwahl-2024",
        kind="mayor",
        election_date=date(2024, 9, 8),
        round=1,
        title=BilingualText("Bürgermeisterwahl 2024", "Mayoral election 2024"),
        result_status="final",
        contests=(
            ContestRow(
                "single",
                1,
                (
                    _opt(1, "Dr. Anna Beispiel", kind="candidate"),
                    _opt(2, "Max Muster", kind="candidate"),
                    _opt(3, "SPD", kind="candidate"),
                ),
                votes_per_voter=1,
            ),
        ),
        units=(
            _mk_unit(
                "001",
                "Norddorf Nord",
                source_ref="bm24_r1.xlsx:row 2",
                turnout=TurnoutRow(entitled=180, voters=120, invalid=1, valid=119),
                votes=((1, 50), (2, 45), (3, 24)),
            ),
            _mk_unit(
                "002",
                "Norddorf Süd",
                source_ref="bm24_r1.xlsx:row 3",
                turnout=TurnoutRow(entitled=220, voters=140, invalid=2, valid=138),
                votes=((1, 60), (2, 50), (3, 28)),
            ),
            _mk_unit(
                "003",
                "Süddorf",
                source_ref="bm24_r1.xlsx:row 4",
                turnout=TurnoutRow(entitled=200, voters=130, invalid=1, valid=129),
                votes=((1, 55), (2, 50), (3, 24)),
            ),
        ),
        printed_totals=(),
        notes=(),
        sources=(_src("ni-bm-2024-r1"),),
    )
    mayor_round2 = ElectionInput(
        slug="buergermeisterwahl-2024-stichwahl",
        kind="mayor",
        election_date=date(2024, 9, 22),
        round=2,
        title=BilingualText(
            "Bürgermeisterwahl 2024 (Stichwahl)", "Mayoral election 2024 (run-off)"
        ),
        result_status="final",
        contests=(
            ContestRow(
                "single",
                1,
                (
                    _opt(1, "Dr. Anna Beispiel", kind="candidate"),
                    _opt(2, "Max Muster", kind="candidate"),
                ),
                votes_per_voter=1,
            ),
        ),
        units=(
            _mk_unit(
                "001",
                "Norddorf Nord",
                source_ref="bm24_r2.xlsx:row 2",
                turnout=TurnoutRow(entitled=180, voters=110, invalid=1, valid=109),
                votes=((1, 60), (2, 49)),
            ),
            _mk_unit(
                "002",
                "Norddorf Süd",
                source_ref="bm24_r2.xlsx:row 3",
                turnout=TurnoutRow(entitled=220, voters=130, invalid=1, valid=129),
                votes=((1, 72), (2, 57)),
            ),
            _mk_unit(
                "003",
                "Süddorf",
                source_ref="bm24_r2.xlsx:row 4",
                turnout=TurnoutRow(entitled=200, voters=125, invalid=0, valid=125),
                votes=((1, 68), (2, 57)),
            ),
        ),
        printed_totals=(),
        notes=(),
        sources=(_src("ni-bm-2024-r2"),),
    )

    # 4: Municipal referendum with ballot question + comparable second_source (passes!).
    ref_contests = (
        ContestRow(
            kind="question",
            position=1,
            votes_per_voter=1,
            question="Soll das Freibad Musterhausen saniert werden?",
            options=(_opt(1, "Ja", kind="answer"), _opt(2, "Nein", kind="answer")),
        ),
    )
    ref_units = (
        _mk_unit(
            "001",
            "Norddorf Nord",
            contest_kind="question",
            source_ref="be24.xlsx:row 2",
            turnout=TurnoutRow(entitled=180, voters=100, invalid=0, valid=100),
            votes=((1, 64), (2, 36)),
        ),
        _mk_unit(
            "002",
            "Norddorf Süd",
            contest_kind="question",
            source_ref="be24.xlsx:row 3",
            turnout=TurnoutRow(entitled=220, voters=130, invalid=2, valid=128),
            votes=((1, 78), (2, 50)),
        ),
        _mk_unit(
            "003",
            "Süddorf",
            contest_kind="question",
            source_ref="be24.xlsx:row 4",
            turnout=TurnoutRow(entitled=200, voters=110, invalid=1, valid=109),
            votes=((1, 59), (2, 50)),
        ),
    )
    referendum_primary = ElectionInput(
        slug="buergerentscheid-2024",
        kind="municipal_referendum",
        election_date=date(2024, 6, 9),
        round=1,
        title=BilingualText(
            "Bürgerentscheid Freibad 2024", "Municipal referendum swimming pool 2024"
        ),
        result_status="final",
        contests=ref_contests,
        units=ref_units,
        printed_totals=(),
        notes=(),
        sources=(_src("ni-be-2024", role="primary"),),
    )
    referendum_second = ElectionInput(
        slug="buergerentscheid-2024",
        kind="municipal_referendum",
        election_date=date(2024, 6, 9),
        round=1,
        title=BilingualText(
            "Bürgerentscheid Freibad 2024", "Municipal referendum swimming pool 2024"
        ),
        result_status="final",
        contests=ref_contests,
        units=ref_units,
        printed_totals=(),
        notes=(),
        sources=(_src("ni-be-2024-second", role="second_source"),),
    )

    # 5: Municipal council with 3 votes per voter and official seat table (women/men).
    council = ElectionInput(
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
                (_opt(1, "CDU"), _opt(2, "SPD"), _opt(3, "BLM")),
                votes_per_voter=3,
            ),
        ),
        units=(),
        printed_totals=(
            _mk_unit(
                "",
                NI_NAME,
                kind="total",
                postal_mode="included",
                contest_kind="single",
                source_ref="grw21.xlsx:row 4",
                turnout=TurnoutRow(entitled=600, voters=360, invalid=5, valid=1050),
                votes=((1, 480), (2, 360), (3, 210)),
                seats=SeatAllocationRow(
                    regular=19,
                    awarded=21,
                    options=(
                        OptionSeatRow(1, seats=None, women=4, men=6),
                        OptionSeatRow(2, seats=None, women=3, men=4),
                        OptionSeatRow(3, seats=None, women=2, men=2),
                    ),
                ),
            ),
        ),
        notes=(),
        sources=(_src("ni-grw-2021"),),
    )

    return InventedMunicipalityBundle(
        ars=NI_ARS,
        instance_dir=instance_dir,
        cfg=cfg,
        publisher_source=pub_src,
        federal_primary=federal_primary,
        federal_second=federal_second,
        mayor_round1=mayor_round1,
        mayor_round2=mayor_round2,
        referendum_primary=referendum_primary,
        referendum_second=referendum_second,
        council=council,
    )
