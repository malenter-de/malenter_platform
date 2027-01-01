"""Shared two-municipality fixture and byte-for-byte release comparison helper.

Constructs two invented municipalities (``Musterhausen`` and ``Anderstadt``)
sharing:
- one invented country catalogue declaring ``bundestagswahl-2025``, its shared
  publisher ``wahlen_bund``, and its country-wide accepted reference check,
- a shared nationwide reference total (``000000000000``) on that file,
- the same nationwide parties (``cdu``, ``spd``), and
- two local council elections (2016 and 2021) using a local voter group under
  the exact same local keys (``buergerliste-alt`` -> ``buergerliste``) with
  distinct names and short names per municipality.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, replace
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
from wahlen.references import (
    ReferenceBasisInput,
    ReferenceContestInput,
    ReferenceOptionInput,
    ReferenceTotalInput,
    load_reference_registry,
)

RETRIEVED = date(2026, 12, 25)
SHARED_FEDERAL_ID = "bund-btw-2025"
SHARED_FEDERAL_PUBLISHER_ID = "wahlen_bund"
SHARED_FEDERAL_FILE = "btw25_shared.zip"
SHARED_FEDERAL_URL = "https://example.invalid/shared/btw25.zip"


def _sha(tag: str) -> str:
    return hashlib.sha256(tag.encode("utf-8")).hexdigest()


def build_shared_catalogue(
    root: Path,
    *,
    federal_sha256: str | None = None,
    federal_retrieved_on: date = RETRIEVED,
    federal_url: str = SHARED_FEDERAL_URL,
) -> Path:
    """Create a small invented catalogue with one shared federal file and publisher."""
    cat_dir = root / "shared_catalogue"
    (cat_dir / "country" / "publishers").mkdir(parents=True, exist_ok=True)
    fed_sha = federal_sha256 or _sha("shared-btw-2025")

    (cat_dir / "country" / "publishers" / f"{SHARED_FEDERAL_PUBLISHER_ID}.toml").write_text(
        f'id = "{SHARED_FEDERAL_PUBLISHER_ID}"\ndataset = "wahlen"\n'
        'title = "Bundeswahlergebnisse (Test)"\n'
        'publisher = "Die Bundeswahlleiterin"\n'
        'address = "https://example.invalid/bund"\n'
        'licence = "DL-DE-BY-2.0"\n\n'
        '[load]\narchive = "bund"\norder = 80\n',
        encoding="utf-8",
    )
    (cat_dir / "country" / "elections_federal.toml").write_text(
        '[[election]]\nslug = "bundestagswahl-2025"\nkind = "federal"\n'
        "date = 2025-02-23\nround = 1\n"
        'title = { de = "Bundestagswahl 2025", en = "Federal election 2025" }\n'
        f'[[election.source]]\nid = "{SHARED_FEDERAL_ID}"\narchive = "bund"\n'
        f'format = "federal_zip"\nfile = "{SHARED_FEDERAL_FILE}"\n'
        'publisher = "Die Bundeswahlleiterin"\n'
        'title = "Bundestagswahl 2025"\n'
        f'official_url = "{federal_url}"\n'
        f'sha256 = "{fed_sha}"\nretrieved_on = {federal_retrieved_on.isoformat()}\n'
        'licence = "DL-DE-BY-2.0"\nchannel = "official"\nrole = "primary"\n',
        encoding="utf-8",
    )
    (cat_dir / "country" / "checks.toml").write_text(
        '[[accepted]]\nelection = "bundestagswahl-2025"\n'
        'check = "reference_official_total"\n'
        'reason = { de = "Synthetisches Referenz-Gesamtergebnis im Test.", '
        'en = "Synthetic reference total in test fixture." }\n',
        encoding="utf-8",
    )
    return cat_dir


def _build_shared_reference(fed_meta: SourceMeta) -> ReferenceTotalInput:
    country = load_reference_registry().country
    return ReferenceTotalInput(
        area=country,
        election_kind="federal",
        election_date=date(2025, 2, 23),
        round=1,
        source_key=fed_meta.id,
        sha256=fed_meta.sha256,
        result_status="final",
        contests=(
            ReferenceContestInput(
                contest_kind="second_vote",
                contest_position=1,
                bases=(
                    ReferenceBasisInput(
                        basis="all",
                        districts=10,
                        entitled=2000,
                        entitled_with_card=None,
                        voters=1400,
                        voters_with_card=None,
                        invalid=20,
                        valid=1380,
                        options=(
                            ReferenceOptionInput(1, "CDU", "CDU", "list", 780),
                            ReferenceOptionInput(2, "SPD", "SPD", "list", 600),
                        ),
                    ),
                ),
            ),
        ),
        filename=SHARED_FEDERAL_FILE,
    )


@dataclass(frozen=True)
class MunicipalityFixture:
    """One self-contained synthetic municipality instance and its election inputs."""

    ars: str
    name: str
    instance_dir: Path
    catalogue_dir: Path
    cfg: ElectionsInstanceConfig
    publisher_source: PublisherSourceConfig
    shared_publisher_source: PublisherSourceConfig
    federal: ElectionInput
    council_prev: ElectionInput
    council: ElectionInput
    federal_source_id: str
    council_prev_source_id: str
    council_source_id: str


def _council_input(
    *,
    slug: str,
    election_date: date,
    title: BilingualText,
    ars: str,
    place_name: str,
    local_name: str,
    local_short: str,
    cdu: int,
    spd: int,
    loc: int,
    src_meta: SourceMeta,
    source_ref: str,
) -> ElectionInput:
    valid = cdu + spd + loc
    return ElectionInput(
        slug=slug,
        kind="municipal_council",
        election_date=election_date,
        round=1,
        title=title,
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
                source_ref=source_ref,
                contests=(
                    UnitContestRow(
                        contest_kind="single",
                        contest_position=1,
                        turnout=TurnoutRow(entitled=400, voters=valid + 1, invalid=1, valid=valid),
                        votes=(
                            VoteRow(1, votes=cdu),
                            VoteRow(2, votes=spd),
                            VoteRow(3, votes=loc),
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
        sources=(src_meta,),
    )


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
    catalogue_dir: Path | None = None,
    federal_sha256: str | None = None,
    federal_retrieved_on: date = RETRIEVED,
    federal_url: str | None = None,
) -> MunicipalityFixture:
    """Write a minimal valid instance and matching federal + two council inputs.

    When ``catalogue_dir`` is given, ``bundestagswahl-2025`` and its publisher
    are inherited from the catalogue; otherwise an empty catalogue is created
    and the federal file is declared locally in the instance.
    """
    inst_dir = root / f"inst_{tag}"
    (inst_dir / "elections").mkdir(parents=True)
    (inst_dir / "sources").mkdir(parents=True)

    use_shared_catalogue = catalogue_dir is not None
    if catalogue_dir is None:
        catalogue_dir = root / f"empty_catalogue_{tag}"
        catalogue_dir.mkdir(exist_ok=True)

    pub_id = f"wahlen_{tag}"
    grw16_sid = f"{tag}-grw-2016"
    grw21_sid = f"{tag}-grw-2021"
    grw16_sha = _sha(f"{tag}-grw-2016")
    grw21_sha = _sha(f"{tag}-grw-2021")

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
        f'[load]\narchive = "{tag}"\norder = 90\n',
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
        '[[place.units]]\nelections = { from = 2015-01-01 }\nnumbers = ["001"]\n'
        'evidence = { de = "Wahlbezirksverzeichnis.", en = "Polling district register." }\n',
        encoding="utf-8",
    )

    local_sources_parts: list[str] = []
    if not use_shared_catalogue:
        fed_sid = f"{tag}-btw-2025"
        fed_sha = federal_sha256 or _sha(f"{tag}-btw-2025")
        fed_url = federal_url or f"https://example.invalid/{tag}/btw25.zip"
        local_sources_parts.append(
            '[[election]]\nslug = "bundestagswahl-2025"\nkind = "federal"\n'
            "date = 2025-02-23\nround = 1\n"
            'title = { de = "Bundestagswahl 2025", en = "Federal election 2025" }\n'
            f'[[election.source]]\nid = "{fed_sid}"\narchive = "{tag}"\nformat = "federal_zip"\n'
            f'file = "btw25_{tag}.zip"\npublisher = "Wahlamt {name}"\n'
            f'title = "Bundestagswahl 2025 {name}"\n'
            f'official_url = "{fed_url}"\n'
            f'sha256 = "{fed_sha}"\nretrieved_on = {federal_retrieved_on.isoformat()}\n'
            'licence = "DL-DE-BY-2.0"\nchannel = "official"\nrole = "primary"\n'
        )
    else:
        fed_sid = SHARED_FEDERAL_ID

    local_sources_parts.append(
        '[[election]]\nslug = "gemeinderatswahl-2016"\nkind = "municipal_council"\n'
        "date = 2016-09-11\nround = 1\n"
        'title = { de = "Gemeinderatswahl 2016", en = "Municipal council election 2016" }\n'
        f'[[election.source]]\nid = "{grw16_sid}"\narchive = "{tag}"\nformat = "state_workbook"\n'
        f'file = "grw16_{tag}.xlsx"\npublisher = "Wahlamt {name}"\n'
        f'title = "Gemeinderatswahl 2016 {name}"\n'
        f'official_url = "https://example.invalid/{tag}/grw16.xlsx"\n'
        f'sha256 = "{grw16_sha}"\nretrieved_on = 2026-12-25\n'
        'licence = "DL-DE-BY-2.0"\nchannel = "official"\nrole = "primary"\n'
    )
    local_sources_parts.append(
        '[[election]]\nslug = "gemeinderatswahl-2021"\nkind = "municipal_council"\n'
        "date = 2021-09-12\nround = 1\n"
        'title = { de = "Gemeinderatswahl 2021", en = "Municipal council election 2021" }\n'
        f'[[election.source]]\nid = "{grw21_sid}"\narchive = "{tag}"\nformat = "state_workbook"\n'
        f'file = "grw21_{tag}.xlsx"\npublisher = "Wahlamt {name}"\n'
        f'title = "Gemeinderatswahl 2021 {name}"\n'
        f'official_url = "https://example.invalid/{tag}/grw21.xlsx"\n'
        f'sha256 = "{grw21_sha}"\nretrieved_on = 2026-12-25\n'
        'licence = "DL-DE-BY-2.0"\nchannel = "official"\nrole = "primary"\n'
    )
    (inst_dir / "elections" / "sources.toml").write_text(
        "\n".join(local_sources_parts), encoding="utf-8"
    )

    cfg = load_elections_instance(inst_dir, catalogue_dir=catalogue_dir)
    pub = load_publisher_source(inst_dir, pub_id, catalogue_dir=catalogue_dir)
    shared_pub = (
        load_publisher_source(inst_dir, SHARED_FEDERAL_PUBLISHER_ID, catalogue_dir=catalogue_dir)
        if use_shared_catalogue
        else pub
    )

    decl_by_id = {s.meta.id: s for d in cfg.elections for s in d.sources}
    fed_meta = decl_by_id[fed_sid].meta
    grw16_meta = decl_by_id[grw16_sid].meta
    grw21_meta = decl_by_id[grw21_sid].meta

    cdu_fed = 120 + vote_offset
    spd_fed = 80 + vote_offset
    valid_fed = cdu_fed + spd_fed
    refs = (_build_shared_reference(fed_meta),) if use_shared_catalogue else ()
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
                        votes=(VoteRow(1, votes=cdu_fed), VoteRow(2, votes=spd_fed)),
                    ),
                ),
            ),
        ),
        printed_totals=(),
        notes=(),
        sources=(fed_meta,),
        references=refs,
    )

    council_prev = _council_input(
        slug="gemeinderatswahl-2016",
        election_date=date(2016, 9, 11),
        title=BilingualText("Gemeinderatswahl 2016", "Municipal council election 2016"),
        ars=ars,
        place_name=place_name,
        local_name=prev_local_name,
        local_short=prev_local_short,
        cdu=85 + vote_offset,
        spd=65 + vote_offset,
        loc=45 + vote_offset * 2,
        src_meta=grw16_meta,
        source_ref="grw16.xlsx:row 2",
    )
    council = _council_input(
        slug="gemeinderatswahl-2021",
        election_date=date(2021, 9, 12),
        title=BilingualText("Gemeinderatswahl 2021", "Municipal council election 2021"),
        ars=ars,
        place_name=place_name,
        local_name=local_name,
        local_short=local_short,
        cdu=90 + vote_offset,
        spd=60 + vote_offset,
        loc=50 + vote_offset * 2,
        src_meta=grw21_meta,
        source_ref="grw21.xlsx:row 2",
    )

    return MunicipalityFixture(
        ars=ars,
        name=name,
        instance_dir=inst_dir,
        catalogue_dir=catalogue_dir,
        cfg=cfg,
        publisher_source=pub,
        shared_publisher_source=shared_pub,
        federal=federal,
        council_prev=council_prev,
        council=council,
        federal_source_id=fed_sid,
        council_prev_source_id=grw16_sid,
        council_source_id=grw21_sid,
    )


def update_municipality_council(
    muni: MunicipalityFixture, *, vote_delta: int = 5
) -> MunicipalityFixture:
    """Return an updated copy of ``muni`` whose 2021 council file has new SHA and vote counts."""
    sources_path = muni.instance_dir / "elections" / "sources.toml"
    old_sha = muni.council.sources[0].sha256
    new_sha = _sha(f"{muni.ars}-grw-2021-updated-{vote_delta}")
    raw = sources_path.read_text(encoding="utf-8")
    assert old_sha in raw
    sources_path.write_text(raw.replace(old_sha, new_sha, 1), encoding="utf-8")

    cfg = load_elections_instance(muni.instance_dir, catalogue_dir=muni.catalogue_dir)
    new_meta = next(
        s.meta for d in cfg.elections for s in d.sources if s.meta.id == muni.council_source_id
    )
    old_unit = muni.council.units[0]
    old_uc = old_unit.contests[0]
    v0, v1, v2 = old_uc.votes
    assert v0.votes is not None and v1.votes is not None
    new_uc = replace(
        old_uc,
        votes=(
            replace(v0, votes=v0.votes + vote_delta),
            replace(v1, votes=v1.votes - vote_delta),
            v2,
        ),
    )
    new_council = replace(
        muni.council,
        units=(replace(old_unit, contests=(new_uc,)),),
        sources=(new_meta,),
    )
    return replace(muni, cfg=cfg, council=new_council)


def load_municipality(
    conn: Any,
    muni: MunicipalityFixture,
    *,
    register_fn: Callable[[], None] | None = None,
) -> tuple[Any, Any, Any]:
    """Load the federal election and both council elections of ``muni`` into ``conn``."""
    if register_fn is not None:
        register_fn()
    decl_by_id = {s.meta.id: s for d in muni.cfg.elections for s in d.sources}
    specs = (
        (muni.federal, muni.shared_publisher_source, decl_by_id[muni.federal_source_id]),
        (muni.council_prev, muni.publisher_source, decl_by_id[muni.council_prev_source_id]),
        (muni.council, muni.publisher_source, decl_by_id[muni.council_source_id]),
    )
    results = [
        load_election_input(
            conn,
            inp,
            cfg=muni.cfg,
            publisher_source=pub,
            source_decl=decl,
            filename=decl.file,
            sha256=decl.meta.sha256,
            file_bytes=2048,
            fetched_at=decl.meta.retrieved_on.isoformat(),
        )
        for inp, pub, decl in specs
    ]
    return results[0], results[1], results[2]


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
