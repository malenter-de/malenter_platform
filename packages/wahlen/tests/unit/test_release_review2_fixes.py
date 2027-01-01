"""Regression tests reproducing review-last findings (H1, M1, L1, L3, L4, other-closed)."""

from __future__ import annotations

import csv
import importlib.util
import json
import sys
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from malenter.instance import load_instance
from malenter.pipeline import compare_releases
from malenter.release import ReleaseError
from wahlen.instance import load_elections_instance
from wahlen.load import load_election_input
from wahlen.load_source import load_publisher_source
from wahlen.model import OptionRow, VoteRow
from wahlen.release import release

pytestmark = pytest.mark.unit
TS = datetime(2026, 12, 26, 12, 0, 0, tzinfo=UTC)


def _load_mod(name: str, rel: str) -> Any:
    path = Path(__file__).resolve().parents[1] / rel
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


FakeWahlenReleaseConn = _load_mod("_r2_fake_db", "fake_wahlen_release_db.py").FakeWahlenReleaseConn
_FIX = _load_mod("_r2_fix", "unit/test_release_review_fixes.py")
_UNIT = _load_mod("_r2_unit", "unit/test_release_unit.py")


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _keep_only_elections(instance_dir: Path, keep_slugs: set[str]) -> None:
    """Trim elections/sources.toml to only the named election slugs."""
    sources_toml = instance_dir / "elections" / "sources.toml"
    raw = sources_toml.read_text(encoding="utf-8")
    parts = raw.split("[[election]]\n")
    kept = [parts[0]]
    for block in parts[1:]:
        slug_line = next(ln for ln in block.splitlines() if ln.startswith("slug = "))
        slug = slug_line.split('"', 2)[1]
        if slug in keep_slugs:
            kept.append("[[election]]\n" + block)
    sources_toml.write_text("".join(kept), encoding="utf-8")


def test_h1_foreign_zero_candidate_is_not_published_and_options_match_api(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """H1: a zero-vote candidate from another municipality must not leave the DB; active ones stay."""
    b = invented_municipality
    _keep_only_elections(b.instance_dir, {"gemeinderatswahl-2021", "buergermeisterwahl-2024"})
    parties_toml = b.instance_dir / "elections" / "parties.toml"
    parties_toml.write_text(
        parties_toml.read_text(encoding="utf-8").replace(
            '"Max Muster"]', '"Max Muster", "Lokal, Hans"]'
        ),
        encoding="utf-8",
    )
    c = FakeWahlenReleaseConn()
    c.register_dataset("wahlen", "CC-BY-4.0")
    cfg = load_elections_instance(b.instance_dir, catalogue_dir=b.catalogue_dir)

    # Add one foreign independent candidate (0 votes everywhere) and one local independent candidate (>0 votes).
    d_grw = _FIX._decl_for(cfg, "ni-grw-2021")
    e = b.council
    ct = e.contests[0]
    p_foreign = max(o.position for o in ct.options) + 1
    p_local = p_foreign + 1
    e = replace(
        e,
        contests=(
            replace(
                ct,
                options=(
                    *ct.options,
                    OptionRow(
                        p_foreign,
                        "candidate",
                        "Fremd, Petra",
                        "Fremd, Petra",
                        f"{p_foreign}: Fremd, Petra (Einzelkandidat/in)",
                    ),
                    OptionRow(
                        p_local,
                        "candidate",
                        "Lokal, Hans",
                        "Lokal, Hans",
                        f"{p_local}: Lokal, Hans (Einzelkandidat/in)",
                    ),
                ),
            ),
        ),
    )

    def _add_votes(u: Any) -> Any:
        return replace(
            u,
            contests=tuple(
                replace(
                    uc,
                    turnout=replace(uc.turnout, valid=(uc.turnout.valid or 0) + 10),
                    votes=(
                        *uc.votes,
                        VoteRow(option_position=p_foreign, votes=0),
                        VoteRow(option_position=p_local, votes=10),
                    ),
                )
                for uc in u.contests
            ),
        )

    e = replace(
        e,
        units=tuple(_add_votes(u) for u in e.units),
        printed_totals=tuple(_add_votes(u) for u in e.printed_totals),
    )
    load_election_input(
        c,
        e,
        cfg=cfg,
        publisher_source=b.publisher_source,
        source_decl=d_grw,
        filename="grw21.xlsx",
        sha256=d_grw.meta.sha256,
        file_bytes=2048,
        fetched_at="2026-12-25",
    )
    d_bm = _FIX._decl_for(cfg, "ni-bm-2024-r1")
    load_election_input(
        c,
        b.mayor_round1,
        cfg=cfg,
        publisher_source=b.publisher_source,
        source_decl=d_bm,
        filename="bm24_r1.xlsx",
        sha256=d_bm.meta.sha256,
        file_bytes=2048,
        fetched_at="2026-12-25",
    )

    r = release(
        c,
        load_instance(b.instance_dir),
        released_by="op",
        out_dir=tmp_path / "o",
        released_at=TS,
        catalogue_dir=b.catalogue_dir,
    )
    assert r.out_dir is not None

    opt_rows = _read_csv(r.out_dir / "options.csv")
    vote_rows = _read_csv(r.out_dir / "votes.csv")
    seat_rows = _read_csv(r.out_dir / "seats.csv")

    # Foreign candidate never appears in options, votes, seats, or api/.
    assert "Fremd, Petra" not in {o["printed_name"] for o in opt_rows}
    assert all(
        not (
            v["election_slug"] == "gemeinderatswahl-2021" and v["option_position"] == str(p_foreign)
        )
        for v in vote_rows
    )
    assert all(
        not (
            s["election_slug"] == "gemeinderatswahl-2021" and s["option_position"] == str(p_foreign)
        )
        for s in seat_rows
    )
    # Local independent candidate and mayoral candidates stay and match api/ options exactly.
    assert "Lokal, Hans" in {o["printed_name"] for o in opt_rows}
    for slug in ("gemeinderatswahl-2021", "buergermeisterwahl-2024"):
        api_doc = json.loads(
            (
                r.out_dir / "api" / "v1" / "elections" / b.ars / "elections" / f"{slug}.json"
            ).read_text(encoding="utf-8")
        )
        api_names = sorted(
            (c_obj["kind"], o["printed_name"])
            for c_obj in api_doc["result"]
            for o in c_obj["options"]
        )
        csv_names = sorted(
            (o["contest_kind"], o["printed_name"]) for o in opt_rows if o["election_slug"] == slug
        )
        assert csv_names == api_names, f"options.csv != api/ for {slug}"


def test_m1_declared_but_unloaded_election_is_refused(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """M1: omitting a declared election/source from the DB must fail naming source id and load cmd."""
    b = invented_municipality
    c = FakeWahlenReleaseConn()
    _FIX._load_all_musterhausen(b, c, skip_slugs={"bundestagswahl-2025"})
    with pytest.raises(ReleaseError) as exc_info:
        release(
            c,
            load_instance(b.instance_dir),
            released_by="op",
            out_dir=tmp_path / "o",
            released_at=TS,
            catalogue_dir=b.catalogue_dir,
        )
    msg = str(exc_info.value)
    assert "ni-btw-2025" in msg
    assert "wahlen-load" in msg or "wahlen load" in msg
    assert c.core_releases == []


def test_m1_changed_sha_in_sources_toml_is_refused(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """M1: changing a declared SHA-256 in sources.toml without reloading must fail naming source id."""
    b = invented_municipality
    c = FakeWahlenReleaseConn()
    cfg = _FIX._load_all_musterhausen(b, c)
    sha = _FIX._decl_for(cfg, "ni-grw-2021").meta.sha256
    p = b.instance_dir / "elections" / "sources.toml"
    t = p.read_text(encoding="utf-8")
    assert sha in t
    p.write_text(t.replace(sha, "ab" * 32), encoding="utf-8")

    with pytest.raises(ReleaseError) as exc_info:
        release(
            c,
            load_instance(b.instance_dir),
            released_by="op",
            out_dir=tmp_path / "o",
            released_at=TS,
            catalogue_dir=b.catalogue_dir,
        )
    msg = str(exc_info.value)
    assert "ni-grw-2021" in msg
    assert "wahlen-load" in msg or "wahlen load" in msg
    assert c.core_releases == []


def test_l1_rebuild_after_an_election_day_compares_identical(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """L1: dates.csv depends on release date, so rebuild after an election day must still compare identical."""
    b = invented_municipality
    c = FakeWahlenReleaseConn()
    _UNIT._load_full_musterhausen(b, c)
    inst = load_instance(b.instance_dir)
    r1 = release(
        c,
        inst,
        released_by="op",
        out_dir=tmp_path / "a",
        released_at=TS,
        catalogue_dir=b.catalogue_dir,
    )
    r2 = release(
        c,
        inst,
        released_by="op",
        out_dir=tmp_path / "b",
        released_at=datetime(2027, 11, 5, tzinfo=UTC),
        catalogue_dir=b.catalogue_dir,
    )
    assert r1.out_dir is not None and r2.out_dir is not None
    diffs = [
        x.filename
        for x in compare_releases({"wahlen": r1.out_dir}, {"wahlen": r2.out_dir})
        if not x.identical
    ]
    assert diffs == []


def test_l3_license_has_no_doubled_full_stops_and_allows_other_closed_with_terms(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """L3 + other-closed: no line in LICENSE.txt ends in '..', and other-closed with terms is allowed."""
    b = invented_municipality
    _keep_only_elections(b.instance_dir, {"gemeinderatswahl-2021"})
    sources_toml = b.instance_dir / "elections" / "sources.toml"
    sources_toml.write_text(
        sources_toml.read_text(encoding="utf-8").replace(
            'licence = "DL-DE-BY-2.0"', 'licence = "other-closed"'
        ),
        encoding="utf-8",
    )
    pub_toml = b.instance_dir / "sources" / "wahlen_niedersachsen.toml"
    pub_toml.write_text(
        pub_toml.read_text(encoding="utf-8").replace(
            'licence = "DL-DE-BY-2.0"\n',
            'terms = "No licence is stated; only the election figures are taken, the original file is not redistributed."\n',
        ),
        encoding="utf-8",
    )
    pub = load_publisher_source(b.instance_dir, "wahlen_niedersachsen")
    cfg = load_elections_instance(b.instance_dir, catalogue_dir=b.catalogue_dir)
    decl = _FIX._decl_for(cfg, "ni-grw-2021")
    c = FakeWahlenReleaseConn()
    c.register_dataset("wahlen", "CC-BY-4.0")
    load_election_input(
        c,
        replace(b.council, sources=(decl.meta,)),
        cfg=cfg,
        publisher_source=pub,
        source_decl=decl,
        filename="grw21.xlsx",
        sha256=decl.meta.sha256,
        file_bytes=2048,
        fetched_at="2026-12-25",
    )
    res = release(
        c,
        load_instance(b.instance_dir),
        released_by="op",
        out_dir=tmp_path / "o",
        released_at=TS,
        catalogue_dir=b.catalogue_dir,
    )
    assert res.out_dir is not None
    lic = (res.out_dir / "LICENSE.txt").read_text(encoding="utf-8")
    assert all(not line.endswith("..") for line in lic.splitlines()), lic
    assert "only the election figures are taken" in lic
    assert "other-closed" not in lic


def test_l4_missing_db_terms_after_upgrade_advises_reload(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """L4: if DB was loaded without terms and TOML now has terms, release error advises reload."""
    b = invented_municipality
    _keep_only_elections(b.instance_dir, {"gemeinderatswahl-2021"})
    sources_toml = b.instance_dir / "elections" / "sources.toml"
    sources_toml.write_text(
        sources_toml.read_text(encoding="utf-8").replace('licence = "DL-DE-BY-2.0"\n', ""),
        encoding="utf-8",
    )
    pub_toml = b.instance_dir / "sources" / "wahlen_niedersachsen.toml"
    orig_pub = pub_toml.read_text(encoding="utf-8")
    pub_toml.write_text(orig_pub.replace('licence = "DL-DE-BY-2.0"\n', ""), encoding="utf-8")

    # Load before terms were added to TOML (DB core.source.terms is NULL).
    pub_before = load_publisher_source(b.instance_dir, "wahlen_niedersachsen")
    cfg = load_elections_instance(b.instance_dir, catalogue_dir=b.catalogue_dir)
    decl = _FIX._decl_for(cfg, "ni-grw-2021")
    c = FakeWahlenReleaseConn()
    c.register_dataset("wahlen", "CC-BY-4.0")
    load_election_input(
        c,
        replace(b.council, sources=(decl.meta,)),
        cfg=cfg,
        publisher_source=pub_before,
        source_decl=decl,
        filename="grw21.xlsx",
        sha256=decl.meta.sha256,
        file_bytes=2048,
        fetched_at="2026-12-25",
    )

    # Now add terms to the TOML without reloading yet.
    pub_toml.write_text(
        orig_pub.replace('licence = "DL-DE-BY-2.0"\n', 'terms = "Reproduce with attribution."\n'),
        encoding="utf-8",
    )
    with pytest.raises(ReleaseError, match="reload"):
        release(
            c,
            load_instance(b.instance_dir),
            released_by="op",
            out_dir=tmp_path / "o",
            released_at=TS,
            catalogue_dir=b.catalogue_dir,
        )
