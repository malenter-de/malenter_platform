"""Integration proof: invented municipality across a regional-key change.

Covers two file formats (``federal_zip`` and ``state_workbook``), primary and
second source, exact boundary dates (last day of the former key and the day
after it), load + freeze + release parity on fakes, current ``core.area``
identity, stored file ``area_key``, and cross-change comparisons (previous
election, places over time, and Germany reference).
"""

from __future__ import annotations

import csv
import importlib.util
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from malenter.freeze import ContractValidator, format_iso_utc
from malenter.instance import InstanceConfigError, load_instance
from wahlen.db_read import freeze_from_db
from wahlen.freeze import freeze_instance
from wahlen.instance import load_elections_instance
from wahlen.load import load_election_file
from wahlen.model import AreaKeyNotFoundError
from wahlen.release import release

pytestmark = [pytest.mark.integration, pytest.mark.timeout(40)]


def _load_module(name: str, filename: str) -> Any:
    path = Path(__file__).resolve().parents[1] / filename
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


_FIX = _load_module("_wahlen_former_keys_fixture_int", "former_keys_fixture.py")
_REL_DB = _load_module("_wahlen_fake_release_db_fk_int", "fake_wahlen_release_db.py")


def _read_csv_dicts(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def test_former_key_load_freeze_release_and_comparisons_across_change(
    tmp_path: Path,
    empty_catalogue: Path,
    wahlen_validator: ContractValidator,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """Load, freeze and release on two formats across a key change and its exact boundary days."""
    _ = sandbox_worker_if_no_bwrap
    bundle = _FIX.build_former_key_municipality(tmp_path, include_former_keys=True)

    conn = _REL_DB.FakeWahlenReleaseConn()
    conn.register_dataset("wahlen", "CC-BY-4.0")

    for file_path in bundle.files:
        loaded = load_election_file(
            conn,
            instance_dir=bundle.instance_dir,
            source_id="wahlen_musteramt",
            file_path=file_path,
            fetched_at="2026-12-25",
            catalogue_dir=empty_catalogue,
        )
        assert loaded.action == "inserted"

    # Identity: exactly one municipality row in core.area, carrying the current ARS.
    muni_rows = [a for a in conn.areas if a["level"] == "municipality"]
    assert len(muni_rows) == 1
    assert muni_rows[0]["ars"] == _FIX.CURRENT_ARS

    # Stored unit.area_key keeps the key each file actually used.
    elec_by_id = {e["id"]: e["slug"] for e in conn.elections}
    load_to_slug = {ld["id"]: elec_by_id[ld["election_id"]] for ld in conn.loads}
    unit_keys_by_slug: dict[str, set[str]] = {}
    for u in conn.units:
        unit_keys_by_slug.setdefault(load_to_slug[u["load_id"]], set()).add(u["area_key"])
    assert unit_keys_by_slug["bundestagswahl-2015"] == {_FIX.FORMER_ARS, _FIX.FORMER_AGS}
    assert unit_keys_by_slug["landtagswahl-2016-alt"] == {_FIX.FORMER_AGS}
    assert unit_keys_by_slug["landtagswahl-2016-neu"] == {_FIX.CURRENT_AGS}
    assert unit_keys_by_slug["bundestagswahl-2019"] == {_FIX.CURRENT_ARS}

    # Release and freeze_instance produce byte-identical API trees under the current ARS.
    inst = load_instance(bundle.instance_dir)
    rel_at = datetime(2026, 12, 26, 9, 0, 0, tzinfo=UTC)
    rel = release(
        conn,
        inst,
        released_by="integration-test",
        out_dir=tmp_path / "releases",
        released_at=rel_at,
        catalogue_dir=empty_catalogue,
    )
    assert rel.out_dir is not None
    assert rel.ars == _FIX.CURRENT_ARS

    direct_api = tmp_path / "direct_freeze"
    written_direct = freeze_instance(
        bundle.instance_dir,
        bundle.archive_dir,
        direct_api,
        release_label=rel.label,
        released_at=format_iso_utc(rel.released_at),
        catalogue_dir=empty_catalogue,
    )
    rel_api_dir = rel.out_dir / "api"
    rel_api_files = sorted(p.relative_to(rel_api_dir) for p in rel_api_dir.rglob("*.json"))
    direct_files = sorted(p.relative_to(direct_api) for p in written_direct)
    assert rel_api_files == direct_files
    for rel_path in rel_api_files:
        assert (rel_api_dir / rel_path).read_bytes() == (direct_api / rel_path).read_bytes(), str(
            rel_path
        )

    # Released CSVs keep the current ARS across all elections.
    elec_csv = _read_csv_dicts(rel.out_dir / "elections.csv")
    assert {row["ars"] for row in elec_csv} == {_FIX.CURRENT_ARS}
    assert {row["slug"] for row in elec_csv} == {
        "bundestagswahl-2015",
        "landtagswahl-2016-alt",
        "landtagswahl-2016-neu",
        "bundestagswahl-2019",
    }

    base = direct_api / "v1" / "elections" / _FIX.CURRENT_ARS
    overview = json.loads(
        (direct_api / "v1" / "elections" / f"{_FIX.CURRENT_ARS}.json").read_text("utf-8")
    )
    wahlen_validator.validate("getElections", f"/v1/elections/{_FIX.CURRENT_ARS}", overview)
    assert overview["area"]["ars"] == _FIX.CURRENT_ARS

    # Previous-election comparison, second-source check, and Germany comparison across the change.
    btw15 = json.loads((base / "elections" / "bundestagswahl-2015.json").read_text("utf-8"))
    btw19 = json.loads((base / "elections" / "bundestagswahl-2019.json").read_text("utf-8"))
    wahlen_validator.validate(
        "getElection", f"/v1/elections/{_FIX.CURRENT_ARS}/elections/bundestagswahl-2015", btw15
    )
    wahlen_validator.validate(
        "getElection", f"/v1/elections/{_FIX.CURRENT_ARS}/elections/bundestagswahl-2019", btw19
    )
    assert any(c["name"] == "second_source" and c["passed"] is True for c in btw15["checks"])
    assert btw19["previous"] == "bundestagswahl-2015"
    assert btw15["next"] == "bundestagswahl-2019"
    cdu_19 = next(o for o in btw19["result"][0]["options"] if o["party_key"] == "cdu")
    assert cdu_19["comparison"]["with"] == "bundestagswahl-2015"
    assert cdu_19["comparison"]["points"] is not None

    # Germany (000000000000) reference comparison works on both sides of the change.
    assert [r["area"]["key"] for r in btw15["references"]] == ["000000000000"]
    assert [r["area"]["key"] for r in btw19["references"]] == ["000000000000"]
    assert any(
        a["area_key"] == "000000000000" and a["points"] is not None for a in cdu_19["against"]
    )

    hist_fed = json.loads((base / "history" / "federal.json").read_text("utf-8"))
    wahlen_validator.validate(
        "getHistory", f"/v1/elections/{_FIX.CURRENT_ARS}/history/federal", hist_fed
    )
    cdu_series = next(
        s
        for s in hist_fed["series"]
        if s["party"]["key"] == "cdu" and s["contest"] == "second_vote"
    )
    assert [pt["election"] for pt in cdu_series["points"]] == [
        "bundestagswahl-2015",
        "bundestagswahl-2019",
    ]
    assert cdu_series["points"][1]["break_reason"] is None
    assert [rs["area"]["key"] for rs in hist_fed["reference_series"]] == ["000000000000"]

    # Boundary day (2016-10-31, former key) and day after (2016-11-01, current key) compare cleanly.
    ltw_neu = json.loads((base / "elections" / "landtagswahl-2016-neu.json").read_text("utf-8"))
    assert ltw_neu["previous"] == "landtagswahl-2016-alt"
    cdu_ltw = next(o for o in ltw_neu["result"][0]["options"] if o["party_key"] == "cdu")
    assert cdu_ltw["comparison"]["with"] == "landtagswahl-2016-alt"
    assert cdu_ltw["comparison"]["points"] is not None

    # Places over time remain unbroken across the key change.
    nord = json.loads((base / "places" / "nord.json").read_text("utf-8"))
    wahlen_validator.validate("getPlace", f"/v1/elections/{_FIX.CURRENT_ARS}/places/nord", nord)
    nord_fed = next(k for k in nord["kinds"] if k["kind"] == "federal")
    nord_cdu = next(
        s
        for s in nord_fed["series"]
        if s["party"]["key"] == "cdu" and s["contest"] == "second_vote"
    )
    assert [pt["election"] for pt in nord_cdu["points"]] == [
        "bundestagswahl-2015",
        "bundestagswahl-2019",
    ]
    assert nord_cdu["points"][1]["break_reason"] is None
    assert all(m["comparable"] is True for m in nord["membership"])


def test_former_key_of_another_state_keeps_that_states_parties_and_references(
    tmp_path: Path,
    empty_catalogue: Path,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """``CDU/CSU`` is the CSU while the key is Bavarian, the CDU after the move to another state."""
    _ = sandbox_worker_if_no_bwrap
    bundle = _FIX.build_former_key_municipality(
        tmp_path, former_state="09", current_state="03", union_label="CDU/CSU"
    )
    conn = _REL_DB.FakeWahlenReleaseConn()
    conn.register_dataset("wahlen", "CC-BY-4.0")
    for action in ("inserted", "unchanged"):
        for file_path in bundle.files:
            loaded = load_election_file(
                conn,
                instance_dir=bundle.instance_dir,
                source_id="wahlen_musteramt",
                file_path=file_path,
                fetched_at="2026-12-25",
            )
            assert loaded.action == action

    rel = release(
        conn,
        load_instance(bundle.instance_dir),
        released_by="integration-test",
        out_dir=tmp_path / "releases",
        released_at=datetime(2026, 12, 26, 9, 0, 0, tzinfo=UTC),
        catalogue_dir=empty_catalogue,
    )
    assert rel.out_dir is not None
    stamp = {
        "release_label": rel.label,
        "released_at": format_iso_utc(rel.released_at),
        "catalogue_dir": empty_catalogue,
    }
    from_files = tmp_path / "from_files"
    from_db = tmp_path / "from_db"
    written = freeze_instance(bundle.instance_dir, bundle.archive_dir, from_files, **stamp)
    freeze_from_db(conn, bundle.instance_dir, from_db, **stamp)
    for path in written:
        name = path.relative_to(from_files)
        assert (rel.out_dir / "api" / name).read_bytes() == path.read_bytes(), str(name)
        assert (from_db / name).read_bytes() == path.read_bytes(), str(name)

    elections = from_files / "v1" / "elections" / f"03{_FIX.CURRENT_ARS[2:]}" / "elections"
    union_party = {
        path.stem: option["party_key"]
        for path in elections.glob("*.json")
        for option in json.loads(path.read_text("utf-8"))["result"][0]["options"]
        if option["printed_name"] == "CDU/CSU"
    }
    assert union_party == {
        "bundestagswahl-2015": "csu",
        "landtagswahl-2016-alt": "csu",
        "landtagswahl-2016-neu": "cdu",
        "bundestagswahl-2019": "cdu",
    }


def test_election_before_the_first_declared_key_names_election_and_file(
    tmp_path: Path, empty_catalogue: Path
) -> None:
    """A declared ``valid_from`` leaves earlier elections without a key; the instance says which."""
    bundle = _FIX.build_former_key_municipality(tmp_path)
    instance_toml = bundle.instance_dir / "instance.toml"
    instance_toml.write_text(
        instance_toml.read_text("utf-8").replace(
            "valid_to = 2016-10-31", "valid_from = 2016-01-01\nvalid_to = 2016-10-31"
        ),
        encoding="utf-8",
    )
    with pytest.raises(
        InstanceConfigError, match=r"bundestagswahl-2015.*btw15\.zip.*2015-09-20.*former_keys"
    ):
        load_elections_instance(bundle.instance_dir, catalogue_dir=empty_catalogue)


def test_omitting_former_keys_fails_load_with_named_area_key_error(
    tmp_path: Path,
    empty_catalogue: Path,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """Without ``[[area.former_keys]]``, loading the pre-change file raises AreaKeyNotFoundError."""
    _ = sandbox_worker_if_no_bwrap
    bundle = _FIX.build_former_key_municipality(tmp_path, include_former_keys=False)
    conn = _REL_DB.FakeWahlenReleaseConn()
    conn.register_dataset("wahlen", "CC-BY-4.0")

    with pytest.raises(AreaKeyNotFoundError) as exc_info:
        load_election_file(
            conn,
            instance_dir=bundle.instance_dir,
            source_id="wahlen_musteramt",
            file_path=bundle.files[0],
            fetched_at="2026-12-25",
            catalogue_dir=empty_catalogue,
        )
    msg = str(exc_info.value)
    assert _FIX.CURRENT_ARS in msg
    assert "btw15.zip" in msg
    assert "bundestagswahl-2015" in msg
    assert "2015-09-20" in msg
    assert "[[area.former_keys]]" in msg
