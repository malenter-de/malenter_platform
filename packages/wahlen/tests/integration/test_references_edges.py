"""Integration tests for reference edge cases (unknown foreign parties, reader errors, reloads)."""

from __future__ import annotations

import importlib.util
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from election_files import total_federal_zip
from wahlen.checks import CheckFailureError
from wahlen.checks_reference import evaluate_reference_official_totals
from wahlen.db_read import freeze_from_db
from wahlen.freeze import freeze_instance
from wahlen.load import load_election_file
from wahlen.parties import load_party_registry
from wahlen.references import area_totals_to_reference_input, load_reference_registry
from wahlen.references_compare import prepare_reference

pytestmark = pytest.mark.integration

_CSV_HEADER_BASE = (
    "Bundestagswahl 2025\n"
    "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;Wahlbezirk;Bezirksart;"
    "Wahlberechtigte (A);Wahlberechtigte ohne Sperrvermerk (A1);"
    "Wahlberechtigte mit Sperrvermerk (A2);Wahlberechtigte nach § 25 Abs. 2 BWO (A3);"
    "Wählende (B);Wählende mit Wahlschein (B1);"
    "Ungültige - Erststimmen;Gültige - Erststimmen;CDU - Erststimmen;CSU - Erststimmen;SPD - Erststimmen;"
    "Ungültige - Zweitstimmen;Gültige - Zweitstimmen;CDU - Zweitstimmen;CSU - Zweitstimmen;SPD - Zweitstimmen\n"
)


def _load_fake_release_conn() -> type[Any]:
    path = Path(__file__).resolve().parents[1] / "fake_wahlen_release_db.py"
    spec = importlib.util.spec_from_file_location("_wahlen_fake_rel_edges", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_wahlen_fake_rel_edges"] = mod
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
    accept_ref: bool,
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
            'reason = { de = "Synthetisches Testarchiv.", en = "Synthetic test archive." }\n',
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
        f'official_url = "https://example.invalid/{filename}"\n'
        f'sha256 = "{sha256}"\nretrieved_on = 2026-12-28\nlicence = "DL-DE-BY-2.0"\n'
        'channel = "official"\nrole = "primary"\n',
        encoding="utf-8",
    )
    return inst


def test_unknown_foreign_party_with_votes_fails_check_and_can_be_accepted(
    tmp_path: Path,
    helpers: Any,
    empty_catalogue: Path,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """An unknown party standing only elsewhere fails ``reference_official_total``, not the load."""
    del sandbox_worker_if_no_bwrap
    hdr = _CSV_HEADER_BASE.replace(
        "SPD - Erststimmen", "SPD - Erststimmen;Nur Sued - Erststimmen"
    ).replace("SPD - Zweitstimmen", "SPD - Zweitstimmen;Nur Sued - Zweitstimmen")
    csv_text = hdr + "\n".join(
        [
            "1;01;0;55;0028;028;001;0;200;160;40;0;120;2;0;120;70;0;50;0;0;120;72;0;48;0",
            "1;01;0;55;0028;028;901;5;0;0;0;0;60;60;0;60;30;0;30;0;0;60;28;0;32;0",
            "2;09;1;62;0000;000;001;0;300;240;60;0;180;3;0;180;0;110;60;10;0;180;0;108;62;10",
            "2;09;1;62;0000;000;901;5;0;0;0;0;40;40;0;40;0;25;10;5;0;40;0;22;13;5",
        ]
    )
    arch = tmp_path / "archive"
    zp = arch / "foreign_party.zip"
    sha = helpers.write_federal_zip(zp, csv_member="btw25_wbz_ergebnisse.csv", csv_text=csv_text)

    # Without acceptance, fails as CheckFailureError naming label, file and area (not PartyMappingError).
    inst_strict = _write_instance(
        tmp_path,
        name="nordheim_strict",
        ars="010550028028",
        source_id="nord-src",
        filename="foreign_party.zip",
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
    msg = str(exc_info.value)
    assert "reference_official_total" in msg
    assert "Nur Sued" in msg
    assert "foreign_party.zip" in msg
    assert "000000000000" in msg

    # With acceptance, both file freeze and DB freeze succeed, match byte for byte,
    # and keep the unknown option with printed label and party_key=None.
    inst_acc = _write_instance(
        tmp_path,
        name="nordheim_acc",
        ars="010550028028",
        source_id="nord-src",
        filename="foreign_party.zip",
        sha256=sha,
        accept_ref=True,
    )
    out_f = tmp_path / "out_files"
    fp = freeze_instance(
        inst_acc,
        arch,
        out_f,
        release_label="2026-12-28.1",
        released_at="2026-12-28T00:00:00Z",
        catalogue_dir=empty_catalogue,
    )
    conn = _load_fake_release_conn()()
    conn.register_dataset()
    load_election_file(
        conn,
        instance_dir=inst_acc,
        source_id="wahlen_bwl",
        file_path=zp,
        fetched_at="2026-12-28",
        catalogue_dir=empty_catalogue,
    )
    out_d = tmp_path / "out_db"
    dp = freeze_from_db(
        conn,
        inst_acc,
        out_d,
        release_label="2026-12-28.1",
        released_at="2026-12-28T00:00:00Z",
        catalogue_dir=empty_catalogue,
    )
    assert [p.relative_to(out_f) for p in fp] == [p.relative_to(out_d) for p in dp]
    for f_file, d_file in zip(fp, dp, strict=True):
        assert f_file.read_bytes() == d_file.read_bytes()

    detail = json.loads(
        (out_f / "v1/elections/010550028028/elections/bundestagswahl-2025.json").read_text("utf-8")
    )
    ref_opts = detail["references"][0]["result"][0]["options"]
    nur_sued = next(o for o in ref_opts if o["printed_short"] == "Nur Sued")
    assert nur_sued["party_key"] is None
    assert nur_sued["alliance_key"] is None
    assert nur_sued["votes"] == 15
    ref_chk = next(c for c in detail["checks"] if c["name"] == "reference_official_total")
    assert ref_chk["passed"] is False
    assert "Nur Sued" in (ref_chk["note"] or "")
    assert "foreign_party.zip" in (ref_chk["note"] or "")
    assert "000000000000" in (ref_chk["note"] or "")


def test_unknown_foreign_party_without_votes_in_reference_is_silent(
    tmp_path: Path,
    helpers: Any,
) -> None:
    """An unknown party with zero votes across the reference causes no error and no failure."""
    hdr = _CSV_HEADER_BASE.replace(
        "SPD - Erststimmen", "SPD - Erststimmen;Null Partei - Erststimmen"
    ).replace("SPD - Zweitstimmen", "SPD - Zweitstimmen;Null Partei - Zweitstimmen")
    csv_text = hdr + "\n".join(
        [
            "1;01;0;55;0028;028;001;0;200;160;40;0;120;2;0;120;70;0;50;0;0;120;72;0;48;0",
            "2;09;1;62;0000;000;001;0;300;240;60;0;180;3;0;180;0;110;70;0;0;180;0;108;72;0",
        ]
    )
    zp = tmp_path / "zero_unknown.zip"
    helpers.write_federal_zip(zp, csv_member="btw25_wbz_ergebnisse.csv", csv_text=csv_text)

    totals = total_federal_zip(zp)
    ref_reg = load_reference_registry()
    party_reg = load_party_registry()
    ref_in = area_totals_to_reference_input(
        totals,
        area=ref_reg.country,
        election_kind="federal",
        election_date=date(2025, 2, 23),
        round_no=1,
        source_key="zero-src",
    )
    outcome = evaluate_reference_official_totals(
        (ref_in,), party_registry=party_reg, official_totals={}
    )
    assert outcome is not None
    assert outcome.status == "not_compared"
    assert outcome.passed is None

    prepared = prepare_reference(ref_in, party_reg)
    assert all(
        o.printed_short != "Null Partei" for c in prepared.result_contests for o in c.options
    )


def test_non_numeric_foreign_count_reports_general_read_error_not_row_sum(
    tmp_path: Path,
    helpers: Any,
    empty_catalogue: Path,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """A reader error (e.g. non-numeric cell) reports an incomplete read, not a row-sum error."""
    del sandbox_worker_if_no_bwrap
    csv_text = _CSV_HEADER_BASE + "\n".join(
        [
            "1;01;0;55;0028;028;001;0;200;160;40;0;120;2;0;120;70;0;50;0;120;72;0;48",
            "1;01;0;55;0028;028;901;5;0;0;0;0;60;60;0;60;30;0;30;0;60;28;0;32",
            "2;09;1;62;0000;000;001;0;300;240;60;0;180;3;0;180;0;110;70;0;abc;0;108;72",
            "2;09;1;62;0000;000;901;5;0;0;0;0;40;40;0;40;0;25;15;0;40;0;22;18",
        ]
    )
    arch = tmp_path / "archive"
    zp = arch / "bad_int.zip"
    sha = helpers.write_federal_zip(zp, csv_member="btw25_wbz_ergebnisse.csv", csv_text=csv_text)

    inst = _write_instance(
        tmp_path,
        name="nordheim_badint",
        ars="010550028028",
        source_id="nord-src",
        filename="bad_int.zip",
        sha256=sha,
        accept_ref=True,
    )
    out_f = tmp_path / "out_badint"
    freeze_instance(
        inst,
        arch,
        out_f,
        release_label="2026-12-28.1",
        released_at="2026-12-28T00:00:00Z",
        catalogue_dir=empty_catalogue,
    )
    detail = json.loads(
        (out_f / "v1/elections/010550028028/elections/bundestagswahl-2025.json").read_text("utf-8")
    )
    assert detail["references"] == []
    reason = detail["references_reason"]
    assert reason is not None
    assert "row-sum" not in reason["en"].lower()
    assert "zeilenprüfung" not in reason["de"].lower()
    assert "read completely" in reason["en"].lower()
    assert "vollständig" in reason["de"].lower()

    ref_chk = next(c for c in detail["checks"] if c["name"] == "reference_official_total")
    assert ref_chk["passed"] is False
    note = ref_chk["note"] or ""
    assert "row check" not in note.lower()
    assert "could not be read completely" in note.lower()
    assert "abc" in note


def test_later_reader_error_overrides_stale_reference_without_breaking_neighbour(
    tmp_path: Path,
    helpers: Any,
    empty_catalogue: Path,
    monkeypatch: pytest.MonkeyPatch,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """A later reader error on the same SHA hides stale references for that municipality only."""
    del sandbox_worker_if_no_bwrap
    import csv
    from datetime import UTC, datetime

    from election_files import ElectionFileError
    from malenter.instance import load_instance
    from wahlen import verified_sources as verified_sources_mod
    from wahlen.release import release

    csv_text = _CSV_HEADER_BASE + "\n".join(
        [
            "1;01;0;55;0028;028;001;0;200;160;40;0;120;2;0;120;70;0;50;0;120;72;0;48",
            "1;01;0;55;0028;028;901;5;0;0;0;0;60;60;0;60;30;0;30;0;60;28;0;32",
            "2;09;1;62;0000;000;001;0;300;240;60;0;180;3;0;180;0;110;70;0;180;0;108;72",
            "2;09;1;62;0000;000;901;5;0;0;0;0;40;40;0;40;0;25;15;0;40;0;22;18",
        ]
    )
    arch = tmp_path / "archive"
    zp = arch / "shared_ok.zip"
    sha = helpers.write_federal_zip(zp, csv_member="btw25_wbz_ergebnisse.csv", csv_text=csv_text)

    inst1 = _write_instance(
        tmp_path,
        name="nordheim",
        ars="010550028028",
        source_id="nord-src",
        filename="shared_ok.zip",
        sha256=sha,
        accept_ref=True,
    )
    inst2 = _write_instance(
        tmp_path,
        name="suedheim",
        ars="091620000000",
        source_id="sued-src",
        filename="shared_ok.zip",
        sha256=sha,
        accept_ref=True,
    )

    conn = _load_fake_release_conn()()
    conn.register_dataset()
    for inst in (inst1, inst2):
        load_election_file(
            conn,
            instance_dir=inst,
            source_id="wahlen_bwl",
            file_path=zp,
            fetched_at="2026-12-28",
            catalogue_dir=empty_catalogue,
        )
    assert len(conn.reference_loads) == 1

    # Now a stricter reader fails while summing the same archive for inst1.
    def _fail_totals(*args: Any, **kwargs: Any) -> Any:
        del args, kwargs
        raise ElectionFileError("stricter reader rejected foreign row")

    monkeypatch.setattr(verified_sources_mod, "total_election_file_sandboxed", _fail_totals)
    load_election_file(
        conn,
        instance_dir=inst1,
        source_id="wahlen_bwl",
        file_path=zp,
        fetched_at="2026-12-28",
        catalogue_dir=empty_catalogue,
    )

    out_f1 = tmp_path / "m1_files"
    out_d1 = tmp_path / "m1_db"
    fp1 = freeze_instance(
        inst1,
        arch,
        out_f1,
        release_label="2026-12-28.1",
        released_at="2026-12-28T00:00:00Z",
        catalogue_dir=empty_catalogue,
    )
    dp1 = freeze_from_db(
        conn,
        inst1,
        out_d1,
        release_label="2026-12-28.1",
        released_at="2026-12-28T00:00:00Z",
        catalogue_dir=empty_catalogue,
    )
    assert [p.relative_to(out_f1) for p in fp1] == [p.relative_to(out_d1) for p in dp1]
    for f_file, d_file in zip(fp1, dp1, strict=True):
        assert f_file.read_bytes() == d_file.read_bytes()

    d1_detail = json.loads(
        (out_d1 / "v1/elections/010550028028/elections/bundestagswahl-2025.json").read_text("utf-8")
    )
    assert d1_detail["references"] == []
    assert d1_detail["references_reason"] is not None

    rel1 = release(
        conn,
        load_instance(inst1),
        released_by="test",
        out_dir=tmp_path / "rel1",
        released_at=datetime(2026, 12, 28, 12, 0, 0, tzinfo=UTC),
        catalogue_dir=empty_catalogue,
    )
    assert rel1.out_dir is not None
    assert list(csv.DictReader((rel1.out_dir / "references.csv").open(encoding="utf-8"))) == []

    # Neighbour inst2 (whose load succeeded) still keeps its shared reference row untouched.
    out_d2 = tmp_path / "m2_db"
    freeze_from_db(
        conn,
        inst2,
        out_d2,
        release_label="2026-12-28.1",
        released_at="2026-12-28T00:00:00Z",
        catalogue_dir=empty_catalogue,
    )
    d2_detail = json.loads(
        (out_d2 / "v1/elections/091620000000/elections/bundestagswahl-2025.json").read_text("utf-8")
    )
    assert len(d2_detail["references"]) == 1
    assert d2_detail["references_reason"] is None
