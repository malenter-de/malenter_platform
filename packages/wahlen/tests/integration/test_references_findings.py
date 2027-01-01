"""Integration tests for wa-reference follow-up findings (0a–0c)."""

from __future__ import annotations

import csv
import importlib.util
import json
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from election_files import total_federal_zip
from malenter.instance import load_instance
from wahlen.checks import CheckFailureError
from wahlen.checks_reference import evaluate_reference_official_totals
from wahlen.db_read import freeze_from_db
from wahlen.freeze import freeze_instance
from wahlen.load import load_election_file
from wahlen.parties import load_party_registry
from wahlen.references import area_totals_to_reference_input, load_reference_registry
from wahlen.references_compare import prepare_reference
from wahlen.release import release

pytestmark = pytest.mark.integration

_CSV_HEADER_WITH_UNKNOWN = (
    "Bundestagswahl 2025\n"
    "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;Wahlbezirk;Bezirksart;"
    "Wahlberechtigte (A);Wahlberechtigte ohne Sperrvermerk (A1);"
    "Wahlberechtigte mit Sperrvermerk (A2);Wahlberechtigte nach § 25 Abs. 2 BWO (A3);"
    "Wählende (B);Wählende mit Wahlschein (B1);"
    "Ungültige - Erststimmen;Gültige - Erststimmen;CDU - Erststimmen;CSU - Erststimmen;"
    "SPD - Erststimmen;Nur Sued - Erststimmen;"
    "Ungültige - Zweitstimmen;Gültige - Zweitstimmen;CDU - Zweitstimmen;CSU - Zweitstimmen;"
    "SPD - Zweitstimmen;Nur Sued - Zweitstimmen\n"
)

_CSV_ROWS_WITH_UNKNOWN = (
    "1;01;0;55;0028;028;001;0;200;160;40;0;120;2;0;120;70;0;50;0;0;120;72;0;48;0",
    "1;01;0;55;0028;028;901;5;0;0;0;0;60;60;0;60;30;0;30;0;0;60;28;0;32;0",
    "2;09;1;62;0000;000;001;0;300;240;60;0;180;3;0;180;0;110;60;10;0;180;0;108;62;10",
    "2;09;1;62;0000;000;901;5;0;0;0;0;40;40;0;40;0;25;10;5;0;40;0;22;13;5",
    "3;02;0;00;0000;000;001;0;100;90;10;0;60;1;0;60;30;0;30;0;0;60;30;0;30;0",
)


def _load_fake_release_conn() -> type[Any]:
    path = Path(__file__).resolve().parents[1] / "fake_wahlen_release_db.py"
    spec = importlib.util.spec_from_file_location("_wahlen_fake_rel_findings", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_wahlen_fake_rel_findings"] = mod
    spec.loader.exec_module(mod)
    return mod.FakeWahlenReleaseConn


def _write_instance(
    root: Path,
    *,
    name: str,
    ars: str,
    source_id: str,
    filename: str,
    sha256: str,
    accept_ref: bool = True,
    accept_de: str = "Synthetisches Testarchiv.",
    accept_en: str = "Synthetic test archive.",
) -> Path:
    inst = root / name
    (inst / "elections").mkdir(parents=True, exist_ok=True)
    (inst / "sources").mkdir(parents=True, exist_ok=True)
    (inst / "instance.toml").write_text(
        f'[area]\nars = "{ars}"\nname = "{name}"\nlevel = "municipality"\n', encoding="utf-8"
    )
    (inst / "sources" / "wahlen_bwl.toml").write_text(
        'id = "wahlen_bwl"\ndataset = "wahlen"\ntitle = "Bundeswahlleiterin"\n'
        'publisher = "Die Bundeswahlleiterin"\naddress = "https://example.invalid/bwl"\n'
        'licence = "DL-DE-BY-2.0"\n[load]\norder = 10\n',
        encoding="utf-8",
    )
    (inst / "elections" / "places.toml").write_text(
        '[[place]]\nslug = "mitte"\nname = "Mitte"\n'
        '[[place.units]]\nelections = { from = 2020-01-01 }\nnumbers = ["001"]\n'
        'evidence = { de = "Bezirk 001.", en = "District 001." }\n',
        encoding="utf-8",
    )
    if accept_ref:
        (inst / "elections" / "checks.toml").write_text(
            '[[accepted]]\nelection = "bundestagswahl-2025"\ncheck = "reference_official_total"\n'
            f'reason = {{ de = "{accept_de}", en = "{accept_en}" }}\n',
            encoding="utf-8",
        )
    elif (inst / "elections" / "checks.toml").exists():
        (inst / "elections" / "checks.toml").unlink()
    (inst / "elections" / "sources.toml").write_text(
        '[[election]]\nslug = "bundestagswahl-2025"\nkind = "federal"\n'
        "date = 2025-02-23\nround = 1\n"
        'title = { de = "Bundestagswahl 2025", en = "Federal election 2025" }\n\n'
        f'[[election.source]]\nid = "{source_id}"\nformat = "federal_zip"\nfile = "{filename}"\n'
        'publisher = "Die Bundeswahlleiterin"\ntitle = "BTW 2025"\n'
        'official_url = "https://example.invalid/btw25"\n'
        f'sha256 = "{sha256}"\nretrieved_on = 2026-12-28\nlicence = "DL-DE-BY-2.0"\n'
        'channel = "official"\nrole = "primary"\n',
        encoding="utf-8",
    )
    return inst


def test_same_file_under_two_names_uses_declared_filename(
    tmp_path: Path,
    helpers: Any,
    empty_catalogue: Path,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """Finding 0(a): check note names the file declared by the prepared municipality."""
    del sandbox_worker_if_no_bwrap
    arch = tmp_path / "arch"
    csv_text = _CSV_HEADER_WITH_UNKNOWN + "\n".join(_CSV_ROWS_WITH_UNKNOWN)
    sha = helpers.write_federal_zip(
        arch / "btw25_wbz.zip", csv_member="btw25_wbz_ergebnisse.csv", csv_text=csv_text
    )
    (arch / "bundestag-2025.zip").write_bytes((arch / "btw25_wbz.zip").read_bytes())

    conn = _load_fake_release_conn()()
    conn.register_dataset()
    insts: list[tuple[Path, str, str]] = []
    for name, ars, fn in (
        ("nord", "010550028028", "btw25_wbz.zip"),
        ("hafen", "020000000000", "bundestag-2025.zip"),
    ):
        inst = _write_instance(
            tmp_path, name=name, ars=ars, source_id=f"{name}-src", filename=fn, sha256=sha
        )
        load_election_file(
            conn,
            instance_dir=inst,
            source_id="wahlen_bwl",
            file_path=arch / fn,
            fetched_at="2026-12-28",
            catalogue_dir=empty_catalogue,
        )
        insts.append((inst, ars, fn))

    kw = {
        "release_label": "2026-12-28.1",
        "released_at": "2026-12-28T00:00:00Z",
        "catalogue_dir": empty_catalogue,
    }
    for inst, ars, fn in insts:
        out_f, out_d = tmp_path / f"{inst.name}_f", tmp_path / f"{inst.name}_d"
        fp = freeze_instance(inst, arch, out_f, **kw)
        dp = freeze_from_db(conn, inst, out_d, **kw)
        assert [p.relative_to(out_f) for p in fp] == [p.relative_to(out_d) for p in dp]
        for f_file, d_file in zip(fp, dp, strict=True):
            assert f_file.read_bytes() == d_file.read_bytes()
        detail = json.loads(
            (out_d / f"v1/elections/{ars}/elections/bundestagswahl-2025.json").read_text("utf-8")
        )
        ref_chk = next(c for c in detail["checks"] if c["name"] == "reference_official_total")
        assert f"in file {fn!r}" in (ref_chk["note"] or "")

    # Release for the second municipality also keeps its own declared filename in both checks.csv and API.
    hafen_inst, hafen_ars, hafen_fn = insts[1]
    rel = release(
        conn,
        load_instance(hafen_inst),
        released_by="test",
        out_dir=tmp_path / "rel_hafen",
        released_at=datetime(2026, 12, 28, 12, tzinfo=UTC),
        catalogue_dir=empty_catalogue,
    )
    assert rel.out_dir is not None
    with (rel.out_dir / "checks.csv").open(encoding="utf-8") as fh:
        chk_rows = list(csv.DictReader(fh))
    ref_csv = next(r for r in chk_rows if r["name"] == "reference_official_total")
    assert f"in file {hafen_fn!r}" in ref_csv["note"]
    api_detail = json.loads(
        (
            rel.out_dir / f"api/v1/elections/{hafen_ars}/elections/bundestagswahl-2025.json"
        ).read_text("utf-8")
    )
    ref_api = next(c for c in api_detail["checks"] if c["name"] == "reference_official_total")
    assert ref_api["note"] == ref_csv["note"]


def test_reference_error_with_bar_in_reason_and_reason_change_without_reload(
    tmp_path: Path,
    helpers: Any,
    empty_catalogue: Path,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """Finding 0(b): reference reader error is stored verbatim, never sliced from check text."""
    del sandbox_worker_if_no_bwrap
    arch = tmp_path / "arch"
    rows = list(_CSV_ROWS_WITH_UNKNOWN[:4])
    rows[2] = rows[2].replace(";108;", ";abc;")
    sha = helpers.write_federal_zip(
        arch / "bad_ref.zip",
        csv_member="btw25_wbz_ergebnisse.csv",
        csv_text=_CSV_HEADER_WITH_UNKNOWN + "\n".join(rows),
    )
    inst = _write_instance(
        tmp_path,
        name="nord_bar",
        ars="010550028028",
        source_id="nord-src",
        filename="bad_ref.zip",
        sha256=sha,
        accept_ref=True,
        accept_de="Archiv A | B defekt.",
        accept_en="Synthetic test archive.",
    )
    conn = _load_fake_release_conn()()
    conn.register_dataset()
    load_election_file(
        conn,
        instance_dir=inst,
        source_id="wahlen_bwl",
        file_path=arch / "bad_ref.zip",
        fetched_at="2026-12-28",
        catalogue_dir=empty_catalogue,
    )

    kw = {
        "release_label": "2026-12-28.1",
        "released_at": "2026-12-28T00:00:00Z",
        "catalogue_dir": empty_catalogue,
    }
    out_f1, out_d1 = tmp_path / "bar_f1", tmp_path / "bar_d1"
    fp1 = freeze_instance(inst, arch, out_f1, **kw)
    dp1 = freeze_from_db(conn, inst, out_d1, **kw)
    assert [p.relative_to(out_f1) for p in fp1] == [p.relative_to(out_d1) for p in dp1]
    for f_file, d_file in zip(fp1, dp1, strict=True):
        assert f_file.read_bytes() == d_file.read_bytes()

    detail = json.loads(
        (out_d1 / "v1/elections/010550028028/elections/bundestagswahl-2025.json").read_text("utf-8")
    )
    ref_chk = next(c for c in detail["checks"] if c["name"] == "reference_official_total")
    assert (ref_chk["note"] or "").count("(accepted: Synthetic test archive.)") == 1

    # Editing acceptance reason in checks.toml without reloading still produces byte-identical freeze.
    checks_path = inst / "elections" / "checks.toml"
    checks_path.write_text(
        checks_path.read_text("utf-8").replace("Synthetic test archive.", "Other words."),
        encoding="utf-8",
    )
    out_f2, out_d2 = tmp_path / "bar_f2", tmp_path / "bar_d2"
    fp2 = freeze_instance(inst, arch, out_f2, **kw)
    dp2 = freeze_from_db(conn, inst, out_d2, **kw)
    assert [p.relative_to(out_f2) for p in fp2] == [p.relative_to(out_d2) for p in dp2]
    for f_file, d_file in zip(fp2, dp2, strict=True):
        assert f_file.read_bytes() == d_file.read_bytes()


def test_duplicate_reference_party_columns_reported_and_never_overwritten(
    tmp_path: Path,
    helpers: Any,
    empty_catalogue: Path,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """Finding 0(c): two active reference columns for one party fail reference_official_total."""
    del sandbox_worker_if_no_bwrap
    hdr = _CSV_HEADER_WITH_UNKNOWN.replace("Nur Sued", "PDS").replace("SPD", "DIE LINKE")
    csv_text = hdr + "\n".join(_CSV_ROWS_WITH_UNKNOWN[:4])
    arch = tmp_path / "arch"
    zp = arch / "dup_party.zip"
    sha = helpers.write_federal_zip(zp, csv_member="btw25_wbz_ergebnisse.csv", csv_text=csv_text)

    # 1. Direct evaluation with no official totals still fails (not not_compared).
    party_reg = load_party_registry()
    ref_in = area_totals_to_reference_input(
        total_federal_zip(zp),
        area=load_reference_registry().country,
        election_kind="federal",
        election_date=date(2025, 2, 23),
        round_no=1,
        source_key="dup-src",
        filename="dup_party.zip",
    )
    outcome = evaluate_reference_official_totals(
        (ref_in,), party_registry=party_reg, official_totals={}
    )
    assert outcome is not None
    assert outcome.passed is False
    assert outcome.status == "failed"
    assert outcome.note is not None
    assert "die-linke" in outcome.note
    assert "DIE LINKE" in outcome.note
    assert "PDS" in outcome.note
    assert "dup_party.zip" in outcome.note
    assert "000000000000" in outcome.note

    # 2. prepare_reference must never silently overwrite die-linke with the 15-vote PDS column.
    prepared = prepare_reference(ref_in, party_reg)
    c_all = prepared.contest_for("second_vote", "all")
    assert c_all is not None
    assert "die-linke" not in c_all.by_lookup_party
    assert "die-linke" in c_all.ambiguous_party_keys

    # 3. Unaccepted freeze raises CheckFailureError; accepted freeze refuses against[] cleanly.
    inst_strict = _write_instance(
        tmp_path,
        name="nord_dup_strict",
        ars="010550028028",
        source_id="nord-src",
        filename="dup_party.zip",
        sha256=sha,
        accept_ref=False,
    )
    with pytest.raises(CheckFailureError) as exc_info:
        freeze_instance(
            inst_strict,
            arch,
            tmp_path / "out_strict",
            release_label="2026-12-28.1",
            released_at="2026-12-28T00:00:00Z",
            catalogue_dir=empty_catalogue,
        )
    err_msg = str(exc_info.value)
    assert "reference_official_total" in err_msg
    assert "die-linke" in err_msg
    assert "dup_party.zip" in err_msg

    inst_acc = _write_instance(
        tmp_path,
        name="nord_dup_acc",
        ars="010550028028",
        source_id="nord-src",
        filename="dup_party.zip",
        sha256=sha,
        accept_ref=True,
    )
    out_acc = tmp_path / "out_acc"
    freeze_instance(
        inst_acc,
        arch,
        out_acc,
        release_label="2026-12-28.1",
        released_at="2026-12-28T00:00:00Z",
        catalogue_dir=empty_catalogue,
    )
    detail = json.loads(
        (out_acc / "v1/elections/010550028028/elections/bundestagswahl-2025.json").read_text(
            "utf-8"
        )
    )
    linke_opt = next(o for o in detail["result"][0]["options"] if o["party_key"] == "die-linke")
    against_de = next(a for a in linke_opt["against"] if a["area_key"] == "000000000000")
    assert against_de["points"] is None
    assert against_de["share_percent"] is None
    assert against_de["reason"] is not None


def test_reference_reload_with_changed_vote_count_creates_new_version(
    tmp_path: Path,
    helpers: Any,
    empty_catalogue: Path,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """Finding 0(d): same SHA and reader label with a changed reference vote count writes version 2."""
    del sandbox_worker_if_no_bwrap
    from dataclasses import replace

    from wahlen.freeze import read_verified_election_source
    from wahlen.instance import load_elections_instance
    from wahlen.load import load_election_input
    from wahlen.load_source import load_publisher_source

    hdr = _CSV_HEADER_WITH_UNKNOWN.replace(";Nur Sued - Erststimmen", "").replace(
        ";Nur Sued - Zweitstimmen", ""
    )
    rows = [
        "1;01;0;55;0028;028;001;0;200;160;40;0;120;2;0;120;70;0;50;0;120;72;0;48",
        "1;01;0;55;0028;028;901;5;0;0;0;0;60;60;0;60;30;0;30;0;60;28;0;32",
        "2;09;1;62;0000;000;001;0;300;240;60;0;180;3;0;180;0;110;70;0;180;0;108;72",
        "2;09;1;62;0000;000;901;5;0;0;0;0;40;40;0;40;0;25;15;0;40;0;22;18",
    ]
    arch = tmp_path / "arch"
    zp = arch / "ref_change.zip"
    sha = helpers.write_federal_zip(
        zp, csv_member="btw25_wbz_ergebnisse.csv", csv_text=hdr + "\n".join(rows)
    )
    inst = _write_instance(
        tmp_path,
        name="nord_payload_change",
        ars="010550028028",
        source_id="nord-src",
        filename="ref_change.zip",
        sha256=sha,
        accept_ref=True,
    )
    cfg = load_elections_instance(inst, catalogue_dir=empty_catalogue)
    pub = load_publisher_source(inst, "wahlen_bwl")
    decl = cfg.elections[0]
    src_decl = decl.sources[0]
    elec_in, actual_sha, file_bytes = read_verified_election_source(
        decl,
        src_decl,
        file_path=zp,
        companion_path=None,
        ars=cfg.area.ars,
        area_name=cfg.area.name,
    )

    conn = _load_fake_release_conn()()
    conn.register_dataset()
    load_election_input(
        conn,
        elec_in,
        cfg=cfg,
        publisher_source=pub,
        source_decl=src_decl,
        filename=zp.name,
        sha256=actual_sha,
        file_bytes=file_bytes,
        fetched_at="2026-12-28",
    )
    assert len(conn.reference_loads) == 1
    assert conn.reference_loads[0]["version"] == 1
    assert conn.reference_loads[0]["is_current"] is True

    # Mutate one option vote count in the reference payload while keeping SHA and reader identical.
    orig_ref = elec_in.references[0]
    updated_contests = []
    for c in orig_ref.contests:
        updated_bases = []
        for b in c.bases:
            if c.contest_kind == "second_vote" and b.basis == "all":
                new_opts = tuple(
                    replace(o, votes=(o.votes + 1 if o.votes is not None else None))
                    if o.option_position == 1
                    else o
                    for o in b.options
                )
                updated_bases.append(replace(b, options=new_opts))
            else:
                updated_bases.append(b)
        updated_contests.append(replace(c, bases=tuple(updated_bases)))
    changed_ref = replace(orig_ref, contests=tuple(updated_contests))
    elec_in_v2 = replace(elec_in, references=(changed_ref,))

    load_election_input(
        conn,
        elec_in_v2,
        cfg=cfg,
        publisher_source=pub,
        source_decl=src_decl,
        filename=zp.name,
        sha256=actual_sha,
        file_bytes=file_bytes,
        fetched_at="2026-12-28",
    )
    assert len(conn.reference_loads) == 2
    assert conn.reference_loads[0]["is_current"] is False
    assert conn.reference_loads[1]["version"] == 2
    assert conn.reference_loads[1]["is_current"] is True

    out_db = tmp_path / "out_v2"
    freeze_from_db(
        conn,
        inst,
        out_db,
        release_label="2026-12-28.1",
        released_at="2026-12-28T00:00:00Z",
        catalogue_dir=empty_catalogue,
    )
    detail = json.loads(
        (out_db / "v1/elections/010550028028/elections/bundestagswahl-2025.json").read_text("utf-8")
    )
    cdu_csu = next(
        o for o in detail["references"][0]["result"][0]["options"] if o["alliance_key"] == "cdu-csu"
    )
    assert cdu_csu["votes"] == 231  # 72 + 28 + 108 + 22 + 1


def test_upgrade_empty_reference_error_repaired_by_reload(
    tmp_path: Path,
    helpers: Any,
    empty_catalogue: Path,
    monkeypatch: pytest.MonkeyPatch,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """Review 1 Finding 6: loads older than the column have NULL reference_error until reloaded."""
    del sandbox_worker_if_no_bwrap
    arch = tmp_path / "arch"
    csv_text = _CSV_HEADER_WITH_UNKNOWN + "\n".join(_CSV_ROWS_WITH_UNKNOWN)
    zp = arch / "btw25_bad.zip"
    sha = helpers.write_federal_zip(zp, csv_member="btw25_wbz.csv", csv_text=csv_text)
    inst = _write_instance(
        tmp_path,
        name="Upgradeort",
        ars="010550028028",
        source_id="src-up",
        filename="btw25_bad.zip",
        sha256=sha,
        accept_ref=True,
    )

    def _boom(*_args: Any, **_kwargs: Any) -> Any:
        from election_files import ElectionFileError

        raise ElectionFileError("corrupt reference total")

    monkeypatch.setattr("wahlen.verified_sources.total_election_file_sandboxed", _boom)

    conn = _load_fake_release_conn()()
    load_election_file(
        conn,
        instance_dir=inst,
        source_id="wahlen_bwl",
        election_source_id="src-up",
        file_path=zp,
        fetched_at="2026-12-28",
        catalogue_dir=empty_catalogue,
    )
    assert conn.loads[0]["reference_error"] == "corrupt reference total"

    # Simulate a row older than the column, where the migration added reference_error as NULL.
    conn.loads[0]["reference_error"] = None
    out_before = tmp_path / "out_before_reload"
    freeze_from_db(
        conn,
        inst,
        out_before,
        release_label="2026-12-28.1",
        released_at="2026-12-28T00:00:00Z",
        catalogue_dir=empty_catalogue,
    )
    d_before = json.loads(
        (out_before / "v1/elections/010550028028/elections/bundestagswahl-2025.json").read_text(
            "utf-8"
        )
    )
    assert d_before["references_reason"] is not None
    assert not any(c["name"] == "reference_official_total" for c in d_before["checks"])

    # Reloading the same file repairs reference_error and restores the check.
    load_election_file(
        conn,
        instance_dir=inst,
        source_id="wahlen_bwl",
        election_source_id="src-up",
        file_path=zp,
        fetched_at="2026-12-28",
        catalogue_dir=empty_catalogue,
    )
    assert conn.loads[-1]["reference_error"] == "corrupt reference total"
    out_after = tmp_path / "out_after_reload"
    freeze_from_db(
        conn,
        inst,
        out_after,
        release_label="2026-12-28.1",
        released_at="2026-12-28T00:00:00Z",
        catalogue_dir=empty_catalogue,
    )
    d_after = json.loads(
        (out_after / "v1/elections/010550028028/elections/bundestagswahl-2025.json").read_text(
            "utf-8"
        )
    )
    ref_chk = next(c for c in d_after["checks"] if c["name"] == "reference_official_total")
    assert "corrupt reference total" in ref_chk["note"]
