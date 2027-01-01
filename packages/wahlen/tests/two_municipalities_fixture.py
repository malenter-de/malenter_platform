"""Shared two-municipality fixture and byte-for-byte release comparison helper.

Constructs two invented municipalities (``Musterhausen`` and ``Anderstadt``)
sharing the same nationwide parties (``cdu``, ``spd``) and declaring a local
voter group under the exact same local key (``buergerliste``) and predecessor
key (``buergerliste-alt``) with different names and short names.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from wahlen.instance import ElectionsInstanceConfig, load_elections_instance
from wahlen.load import load_election_input
from wahlen.load_source import PublisherSourceConfig, load_publisher_source
from wahlen.model import (
    BilingualText,
    ContestRow,
    ElectionInput,
    OptionRow,
    OptionSeatRow,
    SeatAllocationRow,
    SourceMeta,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)

RETRIEVED = date(2026, 12, 25)


def _sha(tag: str) -> str:
    return hashlib.sha256(tag.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class MunicipalityFixture:
    """One self-contained synthetic municipality instance and its election inputs."""

    ars: str
    name: str
    instance_dir: Path
    cfg: ElectionsInstanceConfig
    publisher_source: PublisherSourceConfig
    federal: ElectionInput
    council: ElectionInput
    federal_source_id: str
    council_source_id: str


def build_municipality_fixture(
    root: Path,
    *,
    tag: str,
    ars: str,
    name: str,
    place_slug: str,
    place_name: str,
    local_name: str,
    local_short: str,
    prev_local_name: str,
    prev_local_short: str,
    vote_offset: int,
    federal_sha256: str | None = None,
    federal_retrieved_on: date = RETRIEVED,
    federal_url: str | None = None,
) -> MunicipalityFixture:
    """Write a minimal valid instance and matching federal + council inputs."""
    inst_dir = root / f"inst_{tag}"
    (inst_dir / "elections").mkdir(parents=True)
    (inst_dir / "sources").mkdir(parents=True)

    pub_id = f"wahlen_{tag}"
    fed_sid = f"{tag}-btw-2025"
    grw_sid = f"{tag}-grw-2021"
    fed_sha = federal_sha256 or _sha(f"{tag}-btw-2025")
    fed_url = federal_url or f"https://example.invalid/{tag}/btw25.zip"
    grw_sha = _sha(f"{tag}-grw-2021")

    (inst_dir / "instance.toml").write_text(
        f'state = "NI"\n[area]\nars = "{ars}"\nname = "{name}"\nlevel = "municipality"\n\n'
        "[datasets.wahlen]\n"
        f'title = "Wahlen in {name}"\n'
        f'description = "Amtliche Wahlergebnisse für {name}."\n'
        'licence = "CC-BY-4.0"\n'
        'cadence = "yearly"\n',
        encoding="utf-8",
    )
    (inst_dir / "sources" / f"{pub_id}.toml").write_text(
        f'id = "{pub_id}"\ndataset = "wahlen"\n'
        f'title = "Wahlergebnisse {name}"\n'
        f'publisher = "Wahlamt {name}"\n'
        f'address = "https://example.invalid/{tag}"\n'
        'licence = "DL-DE-BY-2.0"\n\n'
        f'[load]\narchive = "{tag}"\norder = 80\n',
        encoding="utf-8",
    )
    (inst_dir / "elections" / "parties.toml").write_text(
        f'[[party]]\nkey = "buergerliste-alt"\nshort_name = "{prev_local_short}"\n'
        f'name = "{prev_local_name}"\nkind = "voter_group"\n'
        f'aliases = ["{prev_local_short}", "{prev_local_name}"]\n'
        f'evidence = "Predecessor local group in {name}."\n\n'
        f'[[party]]\nkey = "buergerliste"\nshort_name = "{local_short}"\n'
        f'name = "{local_name}"\nkind = "voter_group"\n'
        f'aliases = ["{local_short}", "{local_name}"]\n'
        'successor_of = "buergerliste-alt"\n'
        f'evidence = "Local voter group in {name}."\n',
        encoding="utf-8",
    )
    (inst_dir / "elections" / "places.toml").write_text(
        f'[[place]]\nslug = "{place_slug}"\nname = "{place_name}"\n'
        '[[place.units]]\nelections = { from = 2020-01-01 }\nnumbers = ["001"]\n'
        'evidence = { de = "Wahlbezirksverzeichnis.", en = "Polling district register." }\n',
        encoding="utf-8",
    )
    (inst_dir / "elections" / "sources.toml").write_text(
        '[[election]]\nslug = "bundestagswahl-2025"\nkind = "federal"\n'
        "date = 2025-02-23\nround = 1\n"
        'title = { de = "Bundestagswahl 2025", en = "Federal election 2025" }\n'
        f'[[election.source]]\nid = "{fed_sid}"\narchive = "{tag}"\nformat = "federal_zip"\n'
        f'file = "btw25_{tag}.zip"\npublisher = "Wahlamt {name}"\n'
        f'title = "Bundestagswahl 2025 {name}"\n'
        f'official_url = "{fed_url}"\n'
        f'sha256 = "{fed_sha}"\nretrieved_on = {federal_retrieved_on.isoformat()}\n'
        'licence = "DL-DE-BY-2.0"\nchannel = "official"\nrole = "primary"\n\n'
        '[[election]]\nslug = "gemeinderatswahl-2021"\nkind = "municipal_council"\n'
        "date = 2021-09-12\nround = 1\n"
        'title = { de = "Gemeinderatswahl 2021", en = "Municipal council election 2021" }\n'
        f'[[election.source]]\nid = "{grw_sid}"\narchive = "{tag}"\nformat = "state_workbook"\n'
        f'file = "grw21_{tag}.xlsx"\npublisher = "Wahlamt {name}"\n'
        f'title = "Gemeinderatswahl 2021 {name}"\n'
        f'official_url = "https://example.invalid/{tag}/grw21.xlsx"\n'
        f'sha256 = "{grw_sha}"\nretrieved_on = 2026-12-25\n'
        'licence = "DL-DE-BY-2.0"\nchannel = "official"\nrole = "primary"\n',
        encoding="utf-8",
    )

    cfg = load_elections_instance(inst_dir)
    pub = load_publisher_source(inst_dir, pub_id)

    fed_src = SourceMeta(
        id=fed_sid,
        publisher=f"Wahlamt {name}",
        title=f"Bundestagswahl 2025 {name}",
        official_url=fed_url,
        sha256=fed_sha,
        retrieved_on=federal_retrieved_on,
        licence="DL-DE-BY-2.0",
        channel="official",
        role="primary",
    )
    grw_src = SourceMeta(
        id=grw_sid,
        publisher=f"Wahlamt {name}",
        title=f"Gemeinderatswahl 2021 {name}",
        official_url=f"https://example.invalid/{tag}/grw21.xlsx",
        sha256=grw_sha,
        retrieved_on=RETRIEVED,
        licence="DL-DE-BY-2.0",
        channel="official",
        role="primary",
    )

    cdu_fed = 120 + vote_offset
    spd_fed = 80 + vote_offset
    valid_fed = cdu_fed + spd_fed
    federal = ElectionInput(
        slug="bundestagswahl-2025",
        kind="federal",
        election_date=date(2025, 2, 23),
        round=1,
        title=BilingualText("Bundestagswahl 2025", "Federal election 2025"),
        result_status="final",
        contests=(
            ContestRow(
                kind="second_vote",
                position=1,
                options=(
                    OptionRow(1, "list", "CDU", "CDU", "CDU"),
                    OptionRow(2, "list", "SPD", "SPD", "SPD"),
                ),
            ),
        ),
        units=(
            UnitRow(
                area_key=ars,
                number="001",
                printed_name=place_name,
                kind="ballot_box",
                postal_mode="included",
                source_ref="btw25.csv:line 2",
                contests=(
                    UnitContestRow(
                        contest_kind="second_vote",
                        contest_position=1,
                        turnout=TurnoutRow(
                            entitled=400, voters=valid_fed + 2, invalid=2, valid=valid_fed
                        ),
                        votes=(
                            VoteRow(1, votes=cdu_fed),
                            VoteRow(2, votes=spd_fed),
                        ),
                    ),
                ),
            ),
        ),
        printed_totals=(),
        notes=(),
        sources=(fed_src,),
    )

    cdu_grw = 90 + vote_offset
    spd_grw = 60 + vote_offset
    loc_grw = 50 + vote_offset * 2
    valid_grw = cdu_grw + spd_grw + loc_grw
    council = ElectionInput(
        slug="gemeinderatswahl-2021",
        kind="municipal_council",
        election_date=date(2021, 9, 12),
        round=1,
        title=BilingualText("Gemeinderatswahl 2021", "Municipal council election 2021"),
        result_status="final",
        contests=(
            ContestRow(
                kind="single",
                position=1,
                votes_per_voter=1,
                options=(
                    OptionRow(1, "list", "CDU", "CDU", "CDU"),
                    OptionRow(2, "list", "SPD", "SPD", "SPD"),
                    OptionRow(3, "list", local_name, local_short, local_short),
                ),
            ),
        ),
        units=(
            UnitRow(
                area_key=ars,
                number="001",
                printed_name=place_name,
                kind="ballot_box",
                postal_mode="included",
                source_ref="grw21.xlsx:row 2",
                contests=(
                    UnitContestRow(
                        contest_kind="single",
                        contest_position=1,
                        turnout=TurnoutRow(
                            entitled=400, voters=valid_grw + 1, invalid=1, valid=valid_grw
                        ),
                        votes=(
                            VoteRow(1, votes=cdu_grw),
                            VoteRow(2, votes=spd_grw),
                            VoteRow(3, votes=loc_grw),
                        ),
                        seats=SeatAllocationRow(
                            regular=11,
                            awarded=11,
                            options=(
                                OptionSeatRow(1, seats=5, women=2, men=3),
                                OptionSeatRow(2, seats=3, women=2, men=1),
                                OptionSeatRow(3, seats=3, women=1, men=2),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        printed_totals=(),
        notes=(),
        sources=(grw_src,),
    )

    return MunicipalityFixture(
        ars=ars,
        name=name,
        instance_dir=inst_dir,
        cfg=cfg,
        publisher_source=pub,
        federal=federal,
        council=council,
        federal_source_id=fed_sid,
        council_source_id=grw_sid,
    )


def load_municipality(
    conn: Any,
    muni: MunicipalityFixture,
    *,
    register_fn: Callable[[], None] | None = None,
) -> tuple[Any, Any]:
    """Load both federal and council elections of ``muni`` into ``conn``."""
    if register_fn is not None:
        register_fn()
    decl_by_id = {s.meta.id: s for d in muni.cfg.elections for s in d.sources}
    r_fed = load_election_input(
        conn,
        muni.federal,
        cfg=muni.cfg,
        publisher_source=muni.publisher_source,
        source_decl=decl_by_id[muni.federal_source_id],
        filename=f"btw25_{muni.ars}.zip",
        sha256=decl_by_id[muni.federal_source_id].meta.sha256,
        file_bytes=2048,
        fetched_at=decl_by_id[muni.federal_source_id].meta.retrieved_on.isoformat(),
    )
    r_grw = load_election_input(
        conn,
        muni.council,
        cfg=muni.cfg,
        publisher_source=muni.publisher_source,
        source_decl=decl_by_id[muni.council_source_id],
        filename=f"grw21_{muni.ars}.xlsx",
        sha256=decl_by_id[muni.council_source_id].meta.sha256,
        file_bytes=2048,
        fetched_at="2026-12-25",
    )
    return r_fed, r_grw


def _normalize_label_and_timestamp(
    raw: bytes,
    *,
    label: str,
    released_at_iso: str,
) -> bytes:
    text = raw.decode("utf-8")
    text = text.replace(label, "<RELEASE_LABEL>")
    text = text.replace(released_at_iso, "<RELEASED_AT>")
    if released_at_iso.endswith("Z"):
        text = text.replace(released_at_iso[:-1] + "+00:00", "<RELEASED_AT>")
    return text.encode("utf-8")


def assert_releases_match_except_meta(
    shared_dir: Path,
    solo_dir: Path,
    *,
    shared_label: str,
    solo_label: str,
    shared_released_at: str,
    solo_released_at: str,
) -> None:
    """Assert two release folders are byte-identical except labels, timestamps, ids and hashes over them."""
    shared_files = sorted(p.relative_to(shared_dir) for p in shared_dir.rglob("*") if p.is_file())
    solo_files = sorted(p.relative_to(solo_dir) for p in solo_dir.rglob("*") if p.is_file())
    assert shared_files == solo_files

    meta_text_files = {"LICENSE.txt", "datapackage.json"}
    for rel in shared_files:
        p_shared = shared_dir / rel
        p_solo = solo_dir / rel
        rel_str = rel.as_posix()

        if rel_str == "manifest.json":
            m_shared = json.loads(p_shared.read_text(encoding="utf-8"))
            m_solo = json.loads(p_solo.read_text(encoding="utf-8"))
            for m in (m_shared, m_solo):
                m.pop("release", None)
                m.pop("label", None)
                m.pop("released_at", None)
                m.pop("release_id", None)
                for entry in m.get("files", []):
                    if entry["path"] in meta_text_files:
                        entry["sha256"] = "<META_HASH>"
                        entry["bytes"] = -1
            assert m_shared == m_solo, f"manifest.json mismatch: {m_shared!r} != {m_solo!r}"
            continue

        if rel_str in meta_text_files or rel_str.startswith("api/"):
            b_shared = _normalize_label_and_timestamp(
                p_shared.read_bytes(), label=shared_label, released_at_iso=shared_released_at
            )
            b_solo = _normalize_label_and_timestamp(
                p_solo.read_bytes(), label=solo_label, released_at_iso=solo_released_at
            )
            assert b_shared == b_solo, f"Mismatch in {rel_str}"
            continue

        # Every CSV and Parquet file must be strictly byte-for-byte identical.
        assert p_shared.read_bytes() == p_solo.read_bytes(), f"Byte mismatch in {rel_str}"
