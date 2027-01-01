"""A release refuses facts changed in the instance files and not reloaded."""

from __future__ import annotations

import csv
import importlib.util
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from malenter.instance import load_instance
from malenter.release import ReleaseError
from wahlen.release import release

pytestmark = pytest.mark.unit
_TS = datetime(2026, 12, 26, 12, 0, 0, tzinfo=UTC)


def _load_helper(name: str, filename: str) -> Any:
    path = Path(__file__).resolve().parents[1] / filename
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


_FAKE = _load_helper("_drift_fake_db", "fake_wahlen_release_db.py")
_FIX = _load_helper("_drift_m2_fixture", "release_m2_fixture.py")


def _loaded(bundle: Any) -> Any:
    conn = _FAKE.FakeWahlenReleaseConn()
    _FIX.prepare_and_load_m2_musterhausen(
        conn, bundle, register_fn=lambda: conn.register_dataset("wahlen", "CC-BY-4.0")
    )
    return conn


def _release(conn: Any, bundle: Any, out: Path) -> Path:
    return release(
        conn,
        load_instance(bundle.instance_dir),
        released_by="op",
        out_dir=out,
        released_at=_TS,
        catalogue_dir=bundle.catalogue_dir,
    ).out_dir


def _edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")


def test_refuses_a_votes_per_voter_declared_after_the_load(
    tmp_path: Path, invented_municipality: Any
) -> None:
    """The federal election was loaded without the figure; the declaration now states one."""
    b = invented_municipality
    conn = _loaded(b)
    sources = b.instance_dir / "elections" / "sources.toml"
    head, tail = sources.read_text(encoding="utf-8").split('slug = "bundestagswahl-2025"', 1)
    tail = tail.replace(
        "\n[[election.source]]",
        '\nvotes_per_voter = 2\nvotes_per_voter_source = "law"\n\n[[election.source]]',
        1,
    )
    sources.write_text(head + 'slug = "bundestagswahl-2025"' + tail, encoding="utf-8")

    with pytest.raises(ReleaseError, match=r"bundestagswahl-2025.*votes_per_voter") as exc_info:
        _release(conn, b, tmp_path / "out")
    assert "wahlen-load" in str(exc_info.value)


@pytest.mark.parametrize(
    "stated",
    [
        "Amtliche Berichtigung: gültige Stimmen um einen Zettel falsch.",
        "Official erratum: printed valid total off by one ballot.",
    ],
)
def test_refuses_an_accepted_reason_reworded_after_the_load(
    tmp_path: Path, invented_municipality: Any, stated: str
) -> None:
    """checks.csv and the answers would otherwise give two reasons for one failed check."""
    b = invented_municipality
    conn = _loaded(b)
    _edit(b.instance_dir / "elections" / "checks.toml", stated, "Another reason.")

    with pytest.raises(ReleaseError, match=r"checks\.toml.*Another reason") as exc_info:
        _release(conn, b, tmp_path / "out")
    assert "wahlen-load" in str(exc_info.value)


@pytest.mark.parametrize(
    ("field_name", "old_line", "new_line", "stored_val", "declared_val"),
    [
        (
            "name",
            'name = "Bürgerliste Musterhausen"',
            'name = "Bürgerliste Musterhausen Neu"',
            "Bürgerliste Musterhausen",
            "Bürgerliste Musterhausen Neu",
        ),
        (
            "short_name",
            'short_name = "BLM"',
            'short_name = "BLMN"',
            "BLM",
            "BLMN",
        ),
        (
            "kind",
            'kind = "voter_group"',
            'kind = "party"',
            "voter_group",
            "party",
        ),
        (
            "successor_of",
            'successor_of = "buergerliste-alt"',
            'successor_of = "spd"',
            "buergerliste-alt",
            "spd",
        ),
    ],
)
def test_refuses_party_metadata_drift_naming_field_stored_and_declared_values(
    tmp_path: Path,
    invented_municipality: Any,
    field_name: str,
    old_line: str,
    new_line: str,
    stored_val: str,
    declared_val: str,
) -> None:
    """A party metadata edit after load is refused naming the field, stored and declared values."""
    b = invented_municipality
    conn = _loaded(b)
    parties_toml = b.instance_dir / "elections" / "parties.toml"
    text = parties_toml.read_text(encoding="utf-8")
    assert old_line in text
    parties_toml.write_text(text.replace(old_line, new_line, 1), encoding="utf-8")

    with pytest.raises(ReleaseError) as exc_info:
        _release(conn, b, tmp_path / "out")
    msg = str(exc_info.value)
    assert "buergerliste-musterhausen" in msg
    assert field_name in msg
    assert stored_val in msg
    assert declared_val in msg


def test_check_status_differs_from_the_answers_only_for_a_partial_comparison(
    tmp_path: Path, invented_municipality: Any
) -> None:
    """The exception the contract names: ``partial`` in an answer is ``passed`` in checks.csv."""
    b = invented_municipality
    out = _release(_loaded(b), b, tmp_path / "out")

    def rows(name: str) -> list[dict[str, str]]:
        with (out / name).open(encoding="utf-8", newline="") as handle:
            return list(csv.DictReader(handle))

    stored = {(r["election_slug"], r["source_id"], r["name"]): r for r in rows("checks.csv")}
    compared = 0
    for election in rows("elections.csv"):
        slug = election["slug"]
        answer = json.loads(
            (out / f"api/v1/elections/{b.ars}/elections/{slug}.json").read_text(encoding="utf-8")
        )
        for check in answer["checks"]:
            row = stored[(slug, election["primary_source_id"], check["name"])]
            outcome = {True: "passed", False: "failed", None: "not_compared"}[check["passed"]]
            expected = "passed" if check.get("status") == "partial" else outcome
            assert (row["status"], row["note"]) == (expected, check["note"] or "")
            compared += 1
    assert compared > 0
