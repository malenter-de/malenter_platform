"""Real-archive system test comparing published CSV files against frozen ``api/`` answers."""

from __future__ import annotations

import csv
import importlib.util
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from malenter.freeze import format_iso_utc
from malenter.instance import load_instance
from wahlen.catalogue import list_applicable_publishers
from wahlen.freeze import (
    freeze_instance,
    read_verified_election_source,
)
from wahlen.instance import load_elections_instance
from wahlen.load import load_election_input
from wahlen.load_source import load_publisher_source
from wahlen.release import release

pytestmark = pytest.mark.system

REPO_ROOT = Path(__file__).resolve().parents[4]
REAL_INSTANCE = REPO_ROOT / "instances" / "malente"


def _load_helper(name: str, filename: str) -> Any:
    path = Path(__file__).resolve().parents[1] / filename
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


FakeWahlenReleaseConn = _load_helper(
    "_sys_parity_fake_db", "fake_wahlen_release_db.py"
).FakeWahlenReleaseConn
_PARITY = _load_helper("_sys_parity_checks", "release_parity.py")


@pytest.mark.timeout(240)
def test_real_instance_release_gaps_direct_votes_and_notes_match_api(
    federal_archive: Path,
    statistik_nord_archive: Path,
    wahlen_sh_archive: Path,
    kreis_oh_archive: Path,
    kreis_ploen_archive: Path,
    malente_archive: Path,
    gerda_archive: Path,
    statistische_bibliothek_archive: Path,
    bundeswahlleiterin_laender_archive: Path,
    tmp_path: Path,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """Release the real instance from archived originals and compare gaps, direct votes, notes and api/."""
    _ = sandbox_worker_if_no_bwrap
    archives = {
        "bundeswahlleiterin": federal_archive,
        "bundeswahlleiterin_laender": bundeswahlleiterin_laender_archive,
        "statistik_nord": statistik_nord_archive,
        "wahlen_sh": wahlen_sh_archive,
        "kreis_oh": kreis_oh_archive,
        "kreis_ploen": kreis_ploen_archive,
        "malente_de": malente_archive,
        "gerda": gerda_archive,
        "statistische_bibliothek": statistische_bibliothek_archive,
    }
    inst = load_instance(REAL_INSTANCE)
    cfg = load_elections_instance(REAL_INSTANCE)

    pub_by_archive: dict[str, Any] = {
        pub.archive: load_publisher_source(REAL_INSTANCE, pub.id)
        for pub in list_applicable_publishers(cfg.area, instance_dir=REAL_INSTANCE)
        if pub.archive is not None
    }

    conn = FakeWahlenReleaseConn()
    conn.register_dataset("wahlen", cfg.licence)
    for decl in cfg.elections:
        for sdecl in decl.sources:
            assert sdecl.archive is not None
            pub = pub_by_archive[sdecl.archive]
            arch_root = archives[sdecl.archive]
            file_path = arch_root / sdecl.file
            comp_path = arch_root / sdecl.companion if sdecl.companion is not None else None
            tx_path = (
                cfg.root / "elections" / sdecl.transcription
                if sdecl.transcription is not None
                else None
            )
            source_inp, actual_sha, file_bytes = read_verified_election_source(
                decl,
                sdecl,
                file_path=file_path,
                companion_path=comp_path,
                transcription_path=tx_path,
                ars=cfg.area.ars,
                area_name=cfg.area.name,
                intake_exceptions=cfg.intake_exceptions,
                party_registry=cfg.parties,
            )
            load_election_input(
                conn,
                source_inp,
                cfg=cfg,
                publisher_source=pub,
                source_decl=sdecl,
                filename=file_path.name,
                sha256=actual_sha,
                file_bytes=file_bytes,
                fetched_at=sdecl.meta.retrieved_on.isoformat(),
            )

    rel = release(
        conn,
        inst,
        released_by="system-parity-test",
        out_dir=tmp_path / "releases",
        released_at=datetime(2026, 12, 29, 0, 0, 0, tzinfo=UTC),
    )
    assert rel.out_dir is not None
    release_dir = rel.out_dir

    _PARITY.assert_gaps_api_matches_csv(release_dir, ars=cfg.area.ars)
    _PARITY.assert_direct_votes_api_matches_csv(release_dir, ars=cfg.area.ars)
    _PARITY.assert_council_and_notes_api_matches_csv(release_dir, ars=cfg.area.ars)
    _PARITY.assert_unit_place_comparability_matches_api(release_dir, ars=cfg.area.ars)

    # First-vote gaps carry contest='first_vote' rather than looking like whole-election gaps.
    with (release_dir / "gaps.csv").open(encoding="utf-8", newline="") as handle:
        gap_rows = list(csv.DictReader(handle))
    first_vote_gaps = [r for r in gap_rows if r["contest"] == "first_vote"]
    assert len(first_vote_gaps) >= 2
    assert any(r["contest"] == "" for r in gap_rows)

    # Release api/ matches direct file freeze byte for byte.
    direct_api = tmp_path / "direct_api"
    written_direct = freeze_instance(
        REAL_INSTANCE,
        archives,
        direct_api,
        release_label=rel.label,
        released_at=format_iso_utc(rel.released_at),
    )
    rel_api_files = sorted(
        p.relative_to(release_dir / "api") for p in (release_dir / "api").rglob("*.json")
    )
    assert rel_api_files == sorted(p.relative_to(direct_api) for p in written_direct)
    for rel_path in rel_api_files:
        assert (release_dir / "api" / rel_path).read_bytes() == (
            direct_api / rel_path
        ).read_bytes(), str(rel_path)
