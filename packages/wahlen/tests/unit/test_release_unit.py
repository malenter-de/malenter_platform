"""Unit tests for ``wahlen.release`` and ``python -m wahlen release``."""

from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
import sys
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from malenter.config import DATABASE_URL_ENV
from malenter.export import load_table_spec
from malenter.freeze import format_iso_utc
from malenter.instance import load_instance
from malenter.pipeline import _RELEASE_LABEL_RE
from malenter.release import ReleaseError
from wahlen._release_spec import RELEASE_EXPORTS
from wahlen.answers import prepare_wahlen_data
from wahlen.cli import main as wahlen_main
from wahlen.freeze import freeze_prepared_data
from wahlen.instance import load_elections_instance
from wahlen.load import load_election_input
from wahlen.load_source import load_publisher_source
from wahlen.model import ReleaseMeta
from wahlen.release import format_wahlen_release_summary, release

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[4]
SPEC_TABLES_DIR = REPO_ROOT / "spec" / "tables"

EXPECTED_DATA_FILES = frozenset(
    {"elections.csv", "options.csv", "places.csv", "units.csv", "turnout.csv", "turnout.parquet"}
    | {"votes.csv", "votes.parquet", "seats.csv", "gaps.csv", "dates.csv", "council.csv"}
    | {"sources.csv", "checks.csv", "reference_turnout.csv", "references.csv", "direct_votes.csv"}
    | {"direct_vote_options.csv", "direct_vote_results.csv", "direct_vote_counts.csv"}
    | {"direct_vote_rules.csv", "council_earlier.csv", "council_changes.csv"}
    | {"council_elsewhere.csv", "election_notes.csv"}
)
EXPECTED_TOP_FILES = EXPECTED_DATA_FILES | {"LICENSE.txt", "datapackage.json", "manifest.json"}


def _load_fake_release_conn_cls() -> type[Any]:
    path = Path(__file__).resolve().parents[1] / "fake_wahlen_release_db.py"
    spec = importlib.util.spec_from_file_location("_wahlen_fake_release_db", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod.FakeWahlenReleaseConn


FakeWahlenReleaseConn = _load_fake_release_conn_cls()


def _augment_instance_records(instance_dir: Path) -> None:
    """Add coming.toml, council.toml and votes.toml to the Musterhausen instance."""
    elections_dir = instance_dir / "elections"
    (elections_dir / "gaps.toml").write_text(
        '[[gap]]\nkind = "european"\nfrom = 2019-05-26\nto = 2019-05-26\n'
        'missing = "everything"\n'
        'note = { de = "Europawahl 2019 fehlt im Test.", en = "2019 European election missing in test." }\n',
        encoding="utf-8",
    )
    (elections_dir / "coming.toml").write_text(
        """
[[coming]]
kind = "federal"
certainty = "fixed"
date = 2025-02-23
title = { de = "Vergangene Wahl", en = "Past election" }
when = { de = "Sonntag, 23. Februar 2025", en = "Sunday, 23 February 2025" }
source_url = "https://example.invalid/ni/past"
checked_on = 2026-12-25

[[coming]]
kind = "state"
certainty = "fixed"
date = 2027-10-10
title = { de = "Landtagswahl Niedersachsen", en = "Lower Saxony state election" }
when = { de = "Sonntag, 10. Oktober 2027", en = "Sunday, 10 October 2027" }
source_url = "https://example.invalid/ni/dates"
checked_on = 2026-12-25

[[coming]]
kind = "municipal_council"
certainty = "window"
from = 2027-09-01
to = 2027-10-31
title = { de = "Gemeinderatswahl", en = "Municipal council election" }
when = { de = "Herbst 2027", en = "autumn 2027" }
note = { de = "Der genaue Tag steht noch aus.", en = "Exact date not yet set." }
source_url = "https://example.invalid/ni/dates"
checked_on = 2026-12-25
""",
        encoding="utf-8",
    )

    members: list[str] = []
    specs = [("CDU", 10), ("SPD", 7), ("BLM", 4)]
    idx = 0
    for grp, count in specs:
        for n in range(1, count + 1):
            idx += 1
            role_block = (
                'role = { de = "Ratsvorsitzende", en = "Council chair" }\n' if idx == 1 else ""
            )
            members.append(
                f'[[member]]\nname = "Mitglied {grp} {n}"\ngroup = "{grp}"\n'
                f"{role_block}"
                "since = 2021-09-12\n"
                'since_url = "https://example.invalid/ni/notice-2021.pdf"\n'
                f'profile_url = "https://example.invalid/ni/council/{idx}"\n'
            )

    (elections_dir / "council.toml").write_text(
        'as_of = 2026-12-25\nelection = "gemeinderatswahl-2021"\ntotal = 21\n'
        'source_url = "https://example.invalid/ni/council"\n'
        'election_notice_url = "https://example.invalid/ni/notice-2021.pdf"\n\n'
        '[[group]]\nname = "CDU"\nparty = "cdu"\nseats = 10\n\n'
        '[[group]]\nname = "SPD"\nparty = "spd"\nseats = 7\n\n'
        '[[group]]\nname = "BLM"\nparty = "buergerliste-musterhausen"\nseats = 4\n\n'
        + "\n".join(members),
        encoding="utf-8",
    )

    (elections_dir / "votes.toml").write_text(
        """
[[vote]]
kind = "state_referendum"
date = 2022-05-15
title = { de = "Volksentscheid Testfrage", en = "State referendum test question" }
question_note = { de = "Synthetische Beispielabstimmung.", en = "Synthetic sample vote." }
scope = "state"
outcome = "accepted"
source_url = "https://example.invalid/ni/referendum"
source_title = { de = "Landeswahlleitung Niedersachsen", en = "Lower Saxony Returning Officer" }
checked_on = 2026-12-25

[[vote.option]]
name = { de = "Ja", en = "Yes" }
text = { de = "Zustimmung", en = "Approve" }

[[vote.option]]
name = { de = "Nein", en = "No" }
text = { de = "Ablehnung", en = "Reject" }

[[vote.result]]
area_name = { de = "Niedersachsen", en = "Lower Saxony" }
area_level = "state"
entitled = 1000
voters = 600
invalid = 10
valid = 590
votes = [350, 240]
source_url = "https://example.invalid/ni/referendum-table"
source_title = { de = "Amtliche Tabelle", en = "Official table" }
source_ref = "S. 1"
""",
        encoding="utf-8",
    )


def _decl_for(cfg: Any, source_id: str) -> Any:
    for decl in cfg.elections:
        for src in decl.sources:
            if src.meta.id == source_id:
                return src
    raise AssertionError(f"Source {source_id!r} not found")


def _load_full_musterhausen(bundle: Any, conn: Any) -> tuple[Any, tuple[Any, ...]]:
    _augment_instance_records(bundle.instance_dir)
    sources_toml = bundle.instance_dir / "elections" / "sources.toml"
    raw_sources = sources_toml.read_text(encoding="utf-8")
    updated = raw_sources.replace(
        'id = "ni-btw-2025"\narchive = "niedersachsen"\nformat = "federal_zip"\n'
        'file = "bundestag-2025/btw25_wbz.zip"\npublisher = "Landeswahlleitung Niedersachsen"\n',
        'id = "ni-btw-2025"\narchive = "federal"\nformat = "federal_zip"\n'
        'file = "bundestag-2025/btw25_wbz.zip"\npublisher = "Die Bundeswahlleiterin"\n',
        1,
    ).replace('licence = "DL-DE-BY-2.0"\n', "", 1)
    assert updated != raw_sources
    sources_toml.write_text(updated, encoding="utf-8")
    cfg = load_elections_instance(bundle.instance_dir, catalogue_dir=bundle.catalogue_dir)
    conn.register_dataset("wahlen", "CC-BY-4.0")

    bund_toml = bundle.instance_dir / "sources" / "wahlen_bund_test.toml"
    bund_toml.write_text(
        'id = "wahlen_bund_test"\ndataset = "wahlen"\n'
        'title = "Bundeswahlergebnisse (Test)"\n'
        'publisher = "Die Bundeswahlleiterin"\n'
        'address = "https://example.invalid/bund"\n'
        'terms = "Reproduce with source attribution."\n\n'
        '[load]\narchive = "federal"\norder = 10\n',
        encoding="utf-8",
    )
    federal_pub = load_publisher_source(bundle.instance_dir, "wahlen_bund_test")
    fed_decl = _decl_for(cfg, "ni-btw-2025")
    fed_primary = replace(bundle.federal_primary, sources=(fed_decl.meta,))

    loads = [
        (fed_primary, "ni-btw-2025", "btw25_wbz.zip", federal_pub),
        (bundle.federal_second, "ni-btw-2025-second", "btw25_second.xlsx", bundle.publisher_source),
        (bundle.mayor_round1, "ni-bm-2024-r1", "bm24_r1.xlsx", bundle.publisher_source),
        (bundle.mayor_round2, "ni-bm-2024-r2", "bm24_r2.xlsx", bundle.publisher_source),
        (bundle.referendum_primary, "ni-be-2024", "be24.xlsx", bundle.publisher_source),
        (
            bundle.referendum_second,
            "ni-be-2024-second",
            "be24_second.xlsx",
            bundle.publisher_source,
        ),
        (bundle.council, "ni-grw-2021", "grw21.xlsx", bundle.publisher_source),
    ]
    for inp, sid, fname, pub in loads:
        src_decl = _decl_for(cfg, sid)
        res = load_election_input(
            conn,
            inp,
            cfg=cfg,
            publisher_source=pub,
            source_decl=src_decl,
            filename=fname,
            sha256=src_decl.meta.sha256,
            file_bytes=2048,
            fetched_at="2026-12-25",
        )
        assert res.action == "inserted"

    combined = list(bundle.all_combined_inputs())
    combined[0] = replace(
        combined[0],
        sources=(fed_decl.meta, *bundle.federal_second.sources),
    )
    return cfg, tuple(combined)


def _read_csv_dicts(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _rel(conn: Any, bundle: Any, out: Path, **kw: Any) -> Any:
    return release(
        conn,
        load_instance(bundle.instance_dir),
        out_dir=out,
        catalogue_dir=bundle.catalogue_dir,
        **kw,
    )


def test_release_full_folder_contract_parquet_sums_and_api_parity(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """Req. 1-4, 6-8: full invented municipality release matches contract, Parquet, sums and freeze."""
    conn = FakeWahlenReleaseConn()
    cfg, combined_inputs = _load_full_musterhausen(invented_municipality, conn)
    out_root = tmp_path / "releases"
    rel_at = datetime(2026, 12, 26, 10, 30, 0, tzinfo=UTC)

    res = _rel(
        conn,
        invented_municipality,
        out_root,
        released_by="test-operator",
        note="Initial test release",
        released_at=rel_at,
    )

    assert res.label == "2026-12-26.1"
    assert res.ars == invented_municipality.ars
    assert res.out_dir == out_root / "wahlen" / "2026-12-26.1"
    assert res.out_dir is not None
    release_dir = res.out_dir

    # Top-level files and api/ folder match contract exactly.
    top_entries = {p.name for p in release_dir.iterdir()}
    assert top_entries == EXPECTED_TOP_FILES | {"api"}

    # Manifest verifies every data file's byte length and SHA-256 and lists publishers.
    manifest = json.loads((release_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["dataset"] == "wahlen"
    assert manifest["release"] == "2026-12-26.1"
    assert manifest["licence"] == "CC-BY-4.0"
    assert manifest["area"] == {"ars": invented_municipality.ars, "name": "Musterhausen"}
    assert {entry["path"] for entry in manifest["files"]} == EXPECTED_TOP_FILES - {"manifest.json"}
    for entry in manifest["files"]:
        raw = (release_dir / entry["path"]).read_bytes()
        assert entry["bytes"] == len(raw)
        assert entry["sha256"] == hashlib.sha256(raw).hexdigest()
    assert {s["id"] for s in manifest["sources"]} == {"wahlen_bund_test", "wahlen_niedersachsen"}

    # LICENSE.txt names both publishers and their distinct terms.
    license_text = (release_dir / "LICENSE.txt").read_text(encoding="utf-8")
    assert "Die Bundeswahlleiterin" in license_text
    assert "Landeswahlleitung Niedersachsen" in license_text
    assert "DL-DE-BY-2.0" in license_text
    assert "Reproduce with source attribution." in license_text

    # datapackage.json declares all 12 CSV resources matching spec/tables/published.wahlen_*.yaml.
    dp = json.loads((release_dir / "datapackage.json").read_text(encoding="utf-8"))
    assert [r["name"] for r in dp["resources"]] == [e.name for e in RELEASE_EXPORTS]
    for exp, resource in zip(RELEASE_EXPORTS, dp["resources"], strict=True):
        spec = load_table_spec(SPEC_TABLES_DIR / exp.table_spec_file)
        expected_cols = [c.name for c in spec.columns if c.name != "release_id"]
        assert [f["name"] for f in resource["schema"]["fields"]] == expected_cols
        csv_rows = _read_csv_dicts(release_dir / exp.file)
        assert len(csv_rows) == res.row_counts[exp.name]

    # Parquet files match CSVs row-for-row and preserve NULL distinct from 0.
    for name, expected_types in (
        ("turnout", {"entitled": pl.Int32, "valid": pl.Int32, "voters": pl.Int32}),
        ("votes", {"votes": pl.Int32, "printed_share": pl.Decimal(9, 6)}),
    ):
        df = pl.read_parquet(release_dir / f"{name}.parquet")
        csv_rows = _read_csv_dicts(release_dir / f"{name}.csv")
        assert df.height == len(csv_rows)
        for col, dtype in expected_types.items():
            assert df.schema[col] == dtype
        for row_idx, csv_row in enumerate(csv_rows):
            for col in df.columns:
                pq_val = df[col][row_idx]
                csv_val = csv_row[col]
                if csv_val == "":
                    assert pq_val is None, f"{name}[{row_idx}].{col} expected None"
                elif isinstance(pq_val, Decimal):
                    assert pq_val == Decimal(csv_val)
                else:
                    assert str(pq_val) == csv_val

    # Req. 8: every sum of votes.csv equals turnout.csv valid where both are present.
    turnout_rows = _read_csv_dicts(release_dir / "turnout.csv")
    vote_rows = _read_csv_dicts(release_dir / "votes.csv")
    sums_by_key: dict[tuple[str, str, str, str], int] = {}
    has_null_vote: set[tuple[str, str, str, str]] = set()
    for vr in vote_rows:
        key = (vr["election_slug"], vr["unit_key"], vr["contest_kind"], vr["contest_position"])
        if vr["votes"] == "":
            has_null_vote.add(key)
        else:
            sums_by_key[key] = sums_by_key.get(key, 0) + int(vr["votes"])
    checked_pairs = 0
    for tr in turnout_rows:
        key = (tr["election_slug"], tr["unit_key"], tr["contest_kind"], tr["contest_position"])
        if tr["valid"] != "" and key in sums_by_key and key not in has_null_vote:
            assert sums_by_key[key] == int(tr["valid"]), f"Mismatch for {key}"
            checked_pairs += 1
    assert checked_pairs > 0

    # Req. 3: dates.csv omits past 2025-02-23 entry and keeps future ones; council.csv has 21 rows.
    date_rows = _read_csv_dicts(release_dir / "dates.csv")
    assert [r["title_en"] for r in date_rows] == [
        "Municipal council election",
        "Lower Saxony state election",
    ]
    council_rows = _read_csv_dicts(release_dir / "council.csv")
    assert len(council_rows) == 21
    gap_rows = _read_csv_dicts(release_dir / "gaps.csv")
    assert len(gap_rows) == len(cfg.gaps)

    # Req. 6: personal data boundaries — council only public office, mayoral candidates only printed name.
    forbidden_cols = {"address", "street", "phone", "telephone", "email", "mail", "birth_date"}
    assert forbidden_cols.isdisjoint(council_rows[0].keys())
    mayor_opts = [
        r
        for r in _read_csv_dicts(release_dir / "options.csv")
        if r["election_slug"] == "buergermeisterwahl-2024" and r["option_kind"] == "candidate"
    ]
    assert {r["printed_name"] for r in mayor_opts} == {"Dr. Anna Beispiel", "Max Muster", "SPD"}
    assert forbidden_cols.isdisjoint(mayor_opts[0].keys())

    # Req. 4: api/ matches direct file-based freeze byte for byte.
    direct_api = tmp_path / "direct_api"
    rel_meta = ReleaseMeta(
        label=res.label,
        released_at=format_iso_utc(res.released_at),
        licence=res.licence,
    )
    direct_data = prepare_wahlen_data(
        release=rel_meta,
        area=cfg.area,
        elections=combined_inputs,
        places_config=cfg.places,
        party_registry=cfg.parties,
        gaps=cfg.gaps,
        accepted_checks=cfg.accepted_checks,
        coming=cfg.coming,
        council=cfg.council,
    )
    written_direct = freeze_prepared_data(direct_data, direct_api, votes=cfg.votes)
    rel_api_files = sorted(
        p.relative_to(release_dir / "api") for p in (release_dir / "api").rglob("*.json")
    )
    direct_rel_files = sorted(p.relative_to(direct_api) for p in written_direct)
    assert rel_api_files == direct_rel_files
    assert res.api_files == len(rel_api_files)
    for rel_path in rel_api_files:
        assert (release_dir / "api" / rel_path).read_bytes() == (
            direct_api / rel_path
        ).read_bytes(), str(rel_path)

    # Operator summary matches malenter.pipeline._RELEASE_LABEL_RE.
    summary = format_wahlen_release_summary(res)
    m = _RELEASE_LABEL_RE.search(summary)
    assert m is not None and m.group(1) == "2026-12-26.1"


def test_second_release_leaves_first_untouched(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """Req. 2 & 8: a second release writes .2 beside .1 without touching .1 in DB or on disk."""
    conn = FakeWahlenReleaseConn()
    _load_full_musterhausen(invented_municipality, conn)
    out_root = tmp_path / "releases"
    ts = datetime(2026, 12, 26, 12, 0, 0, tzinfo=UTC)

    r1 = _rel(conn, invented_municipality, out_root, released_by="op", released_at=ts)
    assert r1.label == "2026-12-26.1"
    assert r1.out_dir is not None
    r1_snapshot = {
        p.relative_to(r1.out_dir): p.read_bytes()
        for p in sorted(r1.out_dir.rglob("*"))
        if p.is_file()
    }
    r1_db_votes = [row for row in conn.pub_tables["wahlen_vote"] if row[0] == r1.release_id]

    r2 = _rel(
        conn, invented_municipality, out_root, released_by="op", released_at=ts, note="Second run"
    )
    assert r2.label == "2026-12-26.2"
    assert r2.release_id != r1.release_id
    assert r2.out_dir == out_root / "wahlen" / "2026-12-26.2"

    # First release on disk and in DB is untouched.
    r1_after = {
        p.relative_to(r1.out_dir): p.read_bytes()
        for p in sorted(r1.out_dir.rglob("*"))
        if p.is_file()
    }
    assert r1_after == r1_snapshot
    assert [row for row in conn.pub_tables["wahlen_vote"] if row[0] == r1.release_id] == r1_db_votes
    assert len([row for row in conn.pub_tables["wahlen_vote"] if row[0] == r2.release_id]) == len(
        r1_db_votes
    )


def test_broken_releases_leave_nothing_in_db_or_on_disk(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """Req. 2 & 8: unaccepted failed check, bad council.toml or existing dir rolls back cleanly."""
    conn = FakeWahlenReleaseConn()
    _load_full_musterhausen(invented_municipality, conn)
    out_root = tmp_path / "releases"
    ts = datetime(2026, 12, 26, 12, 0, 0, tzinfo=UTC)

    # Case 1: unaccepted failed check in wahlen.check.
    any_key = next(iter(conn.checks))
    orig_check = dict(conn.checks[any_key])
    conn.checks[any_key]["status"] = "failed"
    conn.checks[any_key]["passed"] = False
    conn.checks[any_key]["accepted"] = False
    conn.checks[any_key]["accepted_reason"] = None
    with pytest.raises(ReleaseError, match="unaccepted failed check"):
        _rel(conn, invented_municipality, out_root, released_by="op", released_at=ts)
    assert conn.core_releases == []
    assert conn.pub_releases == {}
    assert conn.pub_tables == {}
    assert not (out_root / "wahlen").exists()
    conn.checks[any_key] = orig_check

    # Case 2: mid-transaction failure in after_insert (council.toml valid on its own,
    # but seat count disagrees with loaded gemeinderatswahl-2021) rolls back all inserted rows.
    council_path = invented_municipality.instance_dir / "elections" / "council.toml"
    orig_council = council_path.read_text(encoding="utf-8")
    broken_council = orig_council.replace("seats = 10", "seats = 9").replace(
        "total = 21", "total = 20"
    )
    # Remove the 10th CDU member so council.toml parses cleanly and fails mid-transaction.
    drop_block = (
        '[[member]]\nname = "Mitglied CDU 10"\ngroup = "CDU"\n'
        "since = 2021-09-12\n"
        'since_url = "https://example.invalid/ni/notice-2021.pdf"\n'
        'profile_url = "https://example.invalid/ni/council/10"\n'
    )
    assert drop_block in broken_council
    council_path.write_text(broken_council.replace(drop_block, ""), encoding="utf-8")
    with pytest.raises(ReleaseError):
        _rel(conn, invented_municipality, out_root, released_by="op", released_at=ts)
    assert conn.core_releases == []
    assert conn.pub_releases == {}
    assert conn.pub_tables == {}
    assert not (out_root / "wahlen").exists()
    council_path.write_text(orig_council, encoding="utf-8")

    # Case 3: pre-existing output directory refuses and leaves DB empty.
    collision = out_root / "wahlen" / "2026-12-26.1"
    collision.mkdir(parents=True)
    sentinel = collision / "keep.txt"
    sentinel.write_text("existing", encoding="utf-8")
    with pytest.raises(ReleaseError, match="already exists"):
        _rel(conn, invented_municipality, out_root, released_by="op", released_at=ts)
    assert conn.core_releases == []
    assert conn.pub_tables == {}
    assert sentinel.read_text(encoding="utf-8") == "existing"
    assert [p.name for p in (out_root / "wahlen").iterdir()] == ["2026-12-26.1"]


def test_cli_release_runs_and_prints_pipeline_label(
    tmp_path: Path,
    invented_municipality: Any,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Req. 4: ``python -m wahlen release`` parses flags, writes folder and prints label."""
    conn = FakeWahlenReleaseConn()
    _load_full_musterhausen(invented_municipality, conn)
    out_root = tmp_path / "cli_releases"

    class _ConnCtx:
        def __enter__(self) -> Any:
            return conn

        def __exit__(self, *_args: object) -> None:
            return None

    monkeypatch.setenv(DATABASE_URL_ENV, "postgresql://unused/test")
    monkeypatch.setattr("wahlen.cli.psycopg.connect", lambda _url: _ConnCtx())

    rc = wahlen_main(
        [
            "release",
            "--instance",
            str(invented_municipality.instance_dir),
            "--catalogue",
            str(invented_municipality.catalogue_dir),
            "--out",
            str(out_root),
            "--released-by",
            "cli-operator",
            "--note",
            "CLI test",
        ]
    )
    assert rc == 0
    out = capsys.readouterr().out.strip()
    m = _RELEASE_LABEL_RE.search(out)
    assert m is not None
    label = m.group(1)
    assert (out_root / "wahlen" / label / "manifest.json").is_file()
    assert (out_root / "wahlen" / label / "api" / "v1" / "elections.json").is_file()


def test_release_preserves_null_vs_zero_and_printed_share_and_checks_registration(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """Req. 1, 7: empty cell != 0 in CSV and Parquet; unregistered dataset refuses cleanly."""
    conn = FakeWahlenReleaseConn()
    _load_full_musterhausen(invented_municipality, conn)
    out_root = tmp_path / "releases"
    ts = datetime(2026, 12, 26, 15, 0, 0, tzinfo=UTC)

    # Unregistered dataset fails cleanly and leaves no folder.
    conn.datasets.clear()
    with pytest.raises(ReleaseError, match="not registered"):
        _rel(conn, invented_municipality, out_root, released_by="op", released_at=ts)
    assert not (out_root / "wahlen").exists()
    conn.register_dataset("wahlen", "CC-BY-4.0")

    # Verify both votes=0 and NULL entitled/printed_share survive CSV + Parquet unchanged.
    res = _rel(conn, invented_municipality, out_root, released_by="op", released_at=ts)
    assert res.out_dir is not None
    votes_df = pl.read_parquet(res.out_dir / "votes.parquet")
    turnout_df = pl.read_parquet(res.out_dir / "turnout.parquet")
    assert 0 in votes_df["votes"].to_list()
    assert votes_df["printed_share"].null_count() > 0
    assert turnout_df["entitled"].null_count() > 0
    # Confirm empty CSV cells map to None in Parquet while zero stays "0" -> 0.
    zero_csv = [r for r in _read_csv_dicts(res.out_dir / "votes.csv") if r["votes"] == "0"]
    assert zero_csv and all(r["printed_share"] == "" for r in zero_csv)
