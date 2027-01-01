"""PostgreSQL system test proving state-scoped alias and continuation rules end-to-end.

Skipped cleanly when ``MALENTER_TEST_DATABASE_URL`` is unset; runs against a
throwaway PostgreSQL database under ``just test-db`` and in the GitHub ``full``
job.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg
import pytest

from malenter import db
from malenter.freeze import format_iso_utc
from malenter.instance import load_instance
from malenter.load import LoadError
from malenter.register import register_datasets
from wahlen.db_read import freeze_from_db
from wahlen.freeze import freeze_instance
from wahlen.load import load_election_file
from wahlen.parties import PartyMappingError
from wahlen.release import release

pytestmark = pytest.mark.system


def _load_fixture() -> Any:
    path = Path(__file__).resolve().parents[1] / "state_rules_fixture.py"
    spec = importlib.util.spec_from_file_location("_db_state_rules_fixture", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


_FIX = _load_fixture()


@pytest.mark.timeout(120)
def test_db_other_state_rules_block_break_and_join_across_load_release_and_freeze(
    database_url: str,
    tmp_path: Path,
    empty_catalogue: Path,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """Verify state-03 'Grüne Liste' refusal, own-party break, and own continuation on PostgreSQL."""
    _ = sandbox_worker_if_no_bwrap
    db.upgrade(database_url, "head")

    # 1. Without a state-03 rule, "Grüne Liste" stops load with the named message.
    no_rule_bundle = _FIX.build_state_rules_municipality(
        tmp_path / "no_rule", include_party_rule=False
    )
    inst_no_rule = load_instance(no_rule_bundle.instance_dir)
    with psycopg.connect(database_url) as conn:
        register_datasets(conn, inst_no_rule)
        with pytest.raises(LoadError) as exc:
            load_election_file(
                conn,
                instance_dir=no_rule_bundle.instance_dir,
                source_id="wahlen_landesamt",
                file_path=no_rule_bundle.file_1994,
                fetched_at="2026-12-25",
                catalogue_dir=empty_catalogue,
            )
        assert isinstance(exc.value.__cause__, PartyMappingError)
        assert "Grüne Liste" in str(exc.value)
        assert "01" in str(exc.value)
        assert "parties.toml" in str(exc.value)
        conn.rollback()

    # 2. With own party rule and no continuation rule -> loads, releases with break, matches freeze.
    break_bundle = _FIX.build_state_rules_municipality(
        tmp_path / "break_case", include_party_rule=True, include_continuation_rule=False
    )
    inst_break = load_instance(break_bundle.instance_dir)
    with psycopg.connect(database_url) as conn:
        register_datasets(conn, inst_break)
        for fpath in (break_bundle.file_1994, break_bundle.file_1998):
            res = load_election_file(
                conn,
                instance_dir=break_bundle.instance_dir,
                source_id="wahlen_landesamt",
                file_path=fpath,
                fetched_at="2026-12-25",
                catalogue_dir=empty_catalogue,
            )
            assert res.action == "inserted"
        # Reloading is unchanged.
        reloaded = load_election_file(
            conn,
            instance_dir=break_bundle.instance_dir,
            source_id="wahlen_landesamt",
            file_path=break_bundle.file_1994,
            fetched_at="2026-12-25",
            catalogue_dir=empty_catalogue,
        )
        assert reloaded.action == "unchanged"
        conn.commit()

        rel_at = datetime(2026, 12, 26, 9, 0, 0, tzinfo=UTC)
        rel_break = release(
            conn,
            inst_break,
            released_by="system-test",
            out_dir=tmp_path / "releases_break",
            released_at=rel_at,
            catalogue_dir=empty_catalogue,
        )
        assert rel_break.out_dir is not None

        # 3. Adding instance election_kinds.toml joins single -> second_vote without reloading DB.
        (break_bundle.instance_dir / "elections" / "election_kinds.toml").write_text(
            f"""
[[contest_continuation]]
election_kind = "state"
from_contest = "single"
to_contest = "second_vote"
states = ["{_FIX.STATE_PREFIX}"]
evidence = "Landeswahlgesetz Musterbeleg 1998."
""",
            encoding="utf-8",
        )
        rel_join = release(
            conn,
            inst_break,
            released_by="system-test",
            out_dir=tmp_path / "releases_join",
            released_at=datetime(2026, 12, 26, 10, 0, 0, tzinfo=UTC),
            catalogue_dir=empty_catalogue,
        )
        assert rel_join.out_dir is not None

        db_freeze_api = tmp_path / "db_freeze"
        db_written = freeze_from_db(
            conn,
            break_bundle.instance_dir,
            db_freeze_api,
            release_label=rel_join.label,
            released_at=format_iso_utc(rel_join.released_at),
            catalogue_dir=empty_catalogue,
        )

    # Verify break release answers
    break_base = rel_break.out_dir / "api" / "v1" / "elections" / _FIX.ARS
    break_hist = json.loads((break_base / "history" / "state.json").read_text("utf-8"))
    assert {s["contest"] for s in break_hist["series"]} == {"single", "second_vote", "first_vote"}
    assert "not compared" in break_hist["notes"][0]["en"]

    # Verify joined release answers match direct freeze byte-for-byte
    join_api = rel_join.out_dir / "api"
    join_hist = json.loads(
        (join_api / "v1" / "elections" / _FIX.ARS / "history" / "state.json").read_text("utf-8")
    )
    assert {s["contest"] for s in join_hist["series"]} == {"second_vote", "first_vote"}

    direct_api = tmp_path / "direct_freeze"
    written = freeze_instance(
        break_bundle.instance_dir,
        break_bundle.archive_dir,
        direct_api,
        release_label=rel_join.label,
        released_at=format_iso_utc(rel_join.released_at),
        catalogue_dir=empty_catalogue,
    )
    rel_files = sorted(p.relative_to(join_api) for p in join_api.rglob("*.json"))
    direct_files = sorted(p.relative_to(direct_api) for p in written)
    db_files = sorted(p.relative_to(db_freeze_api) for p in db_written)
    assert rel_files == direct_files == db_files
    for rel_path in rel_files:
        expected = (direct_api / rel_path).read_bytes()
        assert (join_api / rel_path).read_bytes() == expected
        assert (db_freeze_api / rel_path).read_bytes() == expected
