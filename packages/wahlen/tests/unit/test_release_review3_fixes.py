"""Failing-first regression tests for Review 1 findings M1, M2, L1 and L3."""

from __future__ import annotations

import contextlib
import csv
import importlib.util
import json
import sys
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from malenter.instance import load_instance
from malenter.release import ReleaseError
from wahlen._load_meta import has_own_area
from wahlen._release_rows import build_unit_keys
from wahlen.instance import ElectionsInstanceConfig, ElectionSourceDecl, load_elections_instance
from wahlen.load import load_election_input
from wahlen.load_source import load_publisher_source
from wahlen.model import (
    BilingualText,
    ContestRow,
    ElectionInput,
    OptionRow,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)
from wahlen.release import release

_FAKE_PATH = Path(__file__).resolve().parents[1] / "fake_wahlen_release_db.py"
_SPEC = importlib.util.spec_from_file_location("_r3_fake_db", _FAKE_PATH)
assert _SPEC is not None and _SPEC.loader is not None
_FAKE_MOD = importlib.util.module_from_spec(_SPEC)
sys.modules["_r3_fake_db"] = _FAKE_MOD
_SPEC.loader.exec_module(_FAKE_MOD)
FakeWahlenReleaseConn = _FAKE_MOD.FakeWahlenReleaseConn

pytestmark = pytest.mark.unit
_TS = datetime(2026, 12, 26, 12, 0, 0, tzinfo=UTC)


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _decl_for(cfg: ElectionsInstanceConfig, source_id: str) -> ElectionSourceDecl:
    for elec in cfg.elections:
        for src in elec.sources:
            if src.meta.id == source_id:
                return src
    raise AssertionError(f"Missing declaration for {source_id}")


def _keep_only_elections(instance_dir: Path, keep_slugs: set[str]) -> None:
    sources_path = instance_dir / "elections" / "sources.toml"
    parts = sources_path.read_text(encoding="utf-8").split("[[election]]\n")
    kept = [block for block in parts[1:] if any(f'"{slug}"' in block for slug in keep_slugs)]
    sources_path.write_text(
        parts[0] + "".join("[[election]]\n" + b for b in kept), encoding="utf-8"
    )


def _load_single_council(
    bundle: Any,
    conn: Any,
    *,
    election_input: ElectionInput | None = None,
    second_input: ElectionInput | None = None,
    second_source_id: str | None = None,
) -> ElectionsInstanceConfig:
    _keep_only_elections(bundle.instance_dir, {"gemeinderatswahl-2021"})
    conn.register_dataset("wahlen", "CC-BY-4.0")
    cfg = load_elections_instance(bundle.instance_dir, catalogue_dir=bundle.catalogue_dir)
    pub = load_publisher_source(bundle.instance_dir, "wahlen_niedersachsen")
    decl = _decl_for(cfg, "ni-grw-2021")
    load_election_input(
        conn,
        election_input or bundle.council,
        cfg=cfg,
        publisher_source=pub,
        source_decl=decl,
        filename="grw21.xlsx",
        sha256=decl.meta.sha256,
        file_bytes=2048,
        fetched_at="2026-12-25",
    )
    if second_input is not None and second_source_id is not None:
        sec_decl = _decl_for(cfg, second_source_id)
        load_election_input(
            conn,
            second_input,
            cfg=cfg,
            publisher_source=pub,
            source_decl=sec_decl,
            filename="grw21_second.xlsx",
            sha256=sec_decl.meta.sha256,
            file_bytes=2048,
            fetched_at="2026-12-25",
        )
    return cfg


# --- M1: declared source metadata and publisher terms/licence drift without reload ---


@pytest.mark.parametrize(
    ("old", "new", "expected_hint"),
    [
        ('licence = "DL-DE-BY-2.0"', 'licence = "other-closed"', "licence"),
        ('official_url = "https://', 'official_url = "https://moved.', "official_url"),
        ('title = { de = "', 'title = { de = "Neu ', "title"),
        ('en = "Municipal council election 2021"', 'en = "Updated council election 2021"', "title"),
        ('channel = "official"', 'channel = "mirror"', "channel"),
    ],
)
def test_m1_refuses_when_sources_toml_metadata_drifts_without_reload(
    tmp_path: Path,
    invented_municipality: Any,
    old: str,
    new: str,
    expected_hint: str,
) -> None:
    """M1: changing licence, official_url, title or channel in sources.toml without reloading fails."""
    b = invented_municipality
    conn = FakeWahlenReleaseConn()
    _load_single_council(b, conn)

    sources_toml = b.instance_dir / "elections" / "sources.toml"
    text = sources_toml.read_text(encoding="utf-8")
    assert old in text
    sources_toml.write_text(text.replace(old, new, 1), encoding="utf-8")

    with pytest.raises(ReleaseError) as exc_info:
        release(
            conn,
            load_instance(b.instance_dir),
            released_by="op",
            out_dir=tmp_path / "out",
            released_at=_TS,
            catalogue_dir=b.catalogue_dir,
        )
    msg = str(exc_info.value)
    assert expected_hint in msg.lower()
    assert "wahlen-load" in msg


def test_m1_refuses_when_publisher_terms_or_licence_drift_without_reload(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """M1: changing publisher licence or terms in sources/<id>.toml without reloading fails."""
    b = invented_municipality
    pub_toml = b.instance_dir / "sources" / "wahlen_niedersachsen.toml"
    orig = pub_toml.read_text(encoding="utf-8")
    pub_toml.write_text(
        orig.replace(
            'licence = "DL-DE-BY-2.0"\n',
            'licence = "DL-DE-BY-2.0"\nterms = "Old sentence, withdrawn."\n',
        ),
        encoding="utf-8",
    )

    conn = FakeWahlenReleaseConn()
    _load_single_council(b, conn)

    pub_toml.write_text(
        orig.replace('licence = "DL-DE-BY-2.0"\n', 'terms = "No licence is stated."\n'),
        encoding="utf-8",
    )

    with pytest.raises(ReleaseError) as exc_info:
        release(
            conn,
            load_instance(b.instance_dir),
            released_by="op",
            out_dir=tmp_path / "out",
            released_at=_TS,
            catalogue_dir=b.catalogue_dir,
        )
    msg = str(exc_info.value)
    assert "wahlen_niedersachsen" in msg
    assert "wahlen-load" in msg


# --- M2: municipality_part units get <ars>:<slug>:part:<n> ---


def test_m2_build_unit_keys_gives_municipality_part_its_own_key_form() -> None:
    """M2: municipality_part units receive <ars>:<slug>:part:<n>, never bare <ars>."""
    ars = "010550028028"
    keys = build_unit_keys(
        [
            (1, ars, "kreiswahl-2013", ars, 1, False, "municipality_part"),
            (2, ars, "kreiswahl-2013", ars, 2, False, "municipality_part"),
        ]
    )
    assert keys == {
        1: f"{ars}:kreiswahl-2013:part:1",
        2: f"{ars}:kreiswahl-2013:part:2",
    }


def test_printed_postal_row_without_a_number_is_the_municipality_itself() -> None:
    """A file that prints the municipality's postal votes on a row of their own gives no district."""
    ars = "010550028028"
    slug = "bundestagswahl-1980"
    assert not has_own_area("postal", "")
    assert not has_own_area("ballot_box", " ")
    assert not has_own_area("municipality_part", "3")
    assert has_own_area("postal", "901")
    keys = build_unit_keys(
        [
            (1, ars, slug, ars, 1, True, "total", None, ""),
            (2, ars, slug, ars, 2, True, "postal", None, ""),
            (3, ars, slug, f"{ars}:{slug}:postal:901", 3, True, "postal", None, "901"),
        ]
    )
    assert keys == {
        1: f"{ars}:{slug}:total",
        2: f"{ars}:{slug}:total:2",
        3: f"{ars}:{slug}:postal:901",
    }


def test_m2_release_writes_municipality_part_unit_keys_and_empty_place_slug(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """M2: a released election with municipality_part units exports <ars>:<slug>:part:<n>."""
    b = invented_municipality
    places_toml = b.instance_dir / "elections" / "places.toml"
    places_toml.write_text(
        places_toml.read_text(encoding="utf-8")
        + '\n[[unresolved]]\nelection = "gemeinderatswahl-2021"\n'
        'reason = { de = "Nur Gemeindeteile.", en = "Municipality parts only." }\n',
        encoding="utf-8",
    )
    conn = FakeWahlenReleaseConn()
    _keep_only_elections(b.instance_dir, {"gemeinderatswahl-2021"})
    conn.register_dataset("wahlen", "CC-BY-4.0")
    cfg = load_elections_instance(b.instance_dir, catalogue_dir=b.catalogue_dir)
    decl = _decl_for(cfg, "ni-grw-2021")
    part_election = ElectionInput(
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
                area_key=b.ars,
                number="",
                printed_name="Musterhausen Teil Nord",
                kind="municipality_part",
                postal_mode="included",
                source_ref="grw21.xlsx:row 2",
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
                area_key=b.ars,
                number="",
                printed_name="Musterhausen Teil Süd",
                kind="municipality_part",
                postal_mode="included",
                source_ref="grw21.xlsx:row 3",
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
        sources=(decl.meta,),
    )
    pub = load_publisher_source(b.instance_dir, "wahlen_niedersachsen")
    load_election_input(
        conn,
        part_election,
        cfg=cfg,
        publisher_source=pub,
        source_decl=decl,
        filename="grw21.xlsx",
        sha256=decl.meta.sha256,
        file_bytes=2048,
        fetched_at="2026-12-25",
    )

    res = release(
        conn,
        load_instance(b.instance_dir),
        released_by="op",
        out_dir=tmp_path / "out",
        released_at=_TS,
        catalogue_dir=b.catalogue_dir,
    )
    assert res.out_dir is not None
    units = _read_csv(res.out_dir / "units.csv")
    assert [u["unit_key"] for u in units] == [
        f"{b.ars}:gemeinderatswahl-2021:part:1",
        f"{b.ars}:gemeinderatswahl-2021:part:2",
    ]
    assert all(u["area_key"] == b.ars for u in units)
    assert all(u["number"] == "" and u["place_slug"] == "" for u in units)


# --- L1: elections.csv result_status matches api/ effective status ---


def test_l1_elections_csv_result_status_matches_api_when_second_source_confirms_final(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """L1: elections.csv publishes effective result_status='final' matching api/ while sources.csv keeps per-file status."""
    b = invented_municipality
    _keep_only_elections(b.instance_dir, {"gemeinderatswahl-2021"})
    sources_path = b.instance_dir / "elections" / "sources.toml"
    sec_sha = "7" * 64
    sources_path.write_text(
        sources_path.read_text(encoding="utf-8")
        + f"""
[[election.source]]
id = "ni-grw-2021-second"
role = "second_source"
publisher = "Landeswahlleitung Niedersachsen"
title = "Zweitquelle Gemeinderatswahl 2021"
official_url = "https://example.invalid/ni/grw21-second.xlsx"
sha256 = "{sec_sha}"
retrieved_on = "2026-12-25"
licence = "DL-DE-BY-2.0"
channel = "official"
format = "municipal_table"
file = "grw21_second.xlsx"
""",
        encoding="utf-8",
    )
    cfg = load_elections_instance(b.instance_dir, catalogue_dir=b.catalogue_dir)
    prim_decl = _decl_for(cfg, "ni-grw-2021")
    sec_decl = _decl_for(cfg, "ni-grw-2021-second")

    primary_unstated = replace(b.council, result_status="unstated", sources=(prim_decl.meta,))
    second_final = replace(b.council, result_status="final", sources=(sec_decl.meta,))

    conn = FakeWahlenReleaseConn()
    _load_single_council(
        b,
        conn,
        election_input=primary_unstated,
        second_input=second_final,
        second_source_id="ni-grw-2021-second",
    )

    res = release(
        conn,
        load_instance(b.instance_dir),
        released_by="op",
        out_dir=tmp_path / "out",
        released_at=_TS,
        catalogue_dir=b.catalogue_dir,
    )
    assert res.out_dir is not None
    elec_row = _read_csv(res.out_dir / "elections.csv")[0]
    api_doc = json.loads(
        (
            res.out_dir
            / "api"
            / "v1"
            / "elections"
            / b.ars
            / "elections"
            / "gemeinderatswahl-2021.json"
        ).read_text(encoding="utf-8")
    )
    assert api_doc["election"]["result_status"] == "final"
    assert elec_row["result_status"] == api_doc["election"]["result_status"]

    src_rows = {r["source_id"]: r for r in _read_csv(res.out_dir / "sources.csv")}
    assert src_rows["ni-grw-2021"]["result_status"] == "unstated"
    assert src_rows["ni-grw-2021-second"]["result_status"] == "final"


# --- L3: single atomic rename prevents published folder without api/ ---


def test_l3_interrupt_on_second_rename_cannot_leave_published_folder_without_api(
    tmp_path: Path,
    invented_municipality: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """L3: release publishes data files and api/ in one rename so no crash leaves a folder without api/."""
    b = invented_municipality
    conn = FakeWahlenReleaseConn()
    _load_single_council(b, conn)
    out_root = tmp_path / "out"

    orig_rename = Path.rename
    rename_calls: list[tuple[Path, Path]] = []

    def _interrupt_on_second_rename(self: Path, target: Path) -> Path:
        rename_calls.append((self, target))
        if len(rename_calls) == 2:
            raise KeyboardInterrupt("simulated crash between renames")
        return orig_rename(self, target)

    monkeypatch.setattr(Path, "rename", _interrupt_on_second_rename)
    with contextlib.suppress(KeyboardInterrupt):
        release(
            conn,
            load_instance(b.instance_dir),
            released_by="op",
            out_dir=out_root,
            released_at=_TS,
            catalogue_dir=b.catalogue_dir,
        )

    target = out_root / "wahlen" / "2026-12-26.1"
    assert len(rename_calls) == 1
    assert target.is_dir()
    assert (target / "manifest.json").is_file()
    assert (target / "api" / "v1" / "elections.json").is_file()
    assert not list((out_root / "wahlen").glob("*.api-tmp-*"))
