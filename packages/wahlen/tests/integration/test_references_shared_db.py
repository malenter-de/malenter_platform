"""Integration tests for multi-municipality reference isolation and sharing (Review Finding 1).

Verifies that:
1. Two municipalities pinning different editions of the same election's federal
   archive keep their own reference totals, match file-based freeze byte for
   byte, and both release cleanly with their own ``source_id``.
2. A neighbour whose election does not come from a ``federal_zip`` (or one
   municipality moving its primary source away from ``federal_zip``) never
   inherits another file's reference row and releases cleanly.
3. Two municipalities pinning the exact same archive still share one
   ``wahlen.reference_load`` row.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from malenter.instance import load_instance
from wahlen.db_read import freeze_from_db
from wahlen.freeze import freeze_instance, read_verified_election_source
from wahlen.instance import load_elections_instance
from wahlen.load import load_election_input
from wahlen.load_source import load_publisher_source
from wahlen.model import ElectionInput
from wahlen.release import release

pytestmark = pytest.mark.integration

_CSV_HEADER = (
    "Bundestagswahl 2025\n"
    "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;Wahlbezirk;Bezirksart;"
    "Wahlberechtigte (A);Wahlberechtigte ohne Sperrvermerk (A1);"
    "Wahlberechtigte mit Sperrvermerk (A2);Wahlberechtigte nach § 25 Abs. 2 BWO (A3);"
    "Wählende (B);Wählende mit Wahlschein (B1);"
    "Ungültige - Erststimmen;Gültige - Erststimmen;CDU - Erststimmen;CSU - Erststimmen;SPD - Erststimmen;"
    "Ungültige - Zweitstimmen;Gültige - Zweitstimmen;CDU - Zweitstimmen;CSU - Zweitstimmen;SPD - Zweitstimmen\n"
)

_EDITION_1 = _CSV_HEADER + "\n".join(
    [
        "1;01;0;55;0028;028;001;0;200;160;40;0;120;2;0;120;70;0;50;0;120;72;0;48",
        "1;01;0;55;0028;028;901;5;0;0;0;0;60;60;0;60;30;0;30;0;60;28;0;32",
        "2;09;1;62;0000;000;001;0;300;240;60;0;180;3;0;180;0;110;70;0;180;0;108;72",
        "2;09;1;62;0000;000;901;5;0;0;0;0;40;40;0;40;0;25;15;0;40;0;22;18",
    ]
)

_EDITION_2 = _CSV_HEADER + "\n".join(
    [
        "1;01;0;55;0028;028;001;0;200;160;40;0;120;2;0;120;70;0;50;0;120;70;0;50",
        "1;01;0;55;0028;028;901;5;0;0;0;0;60;60;0;60;30;0;30;0;60;28;0;32",
        "2;09;1;62;0000;000;001;0;300;240;60;0;180;3;0;180;0;110;70;0;180;0;104;76",
        "2;09;1;62;0000;000;901;5;0;0;0;0;40;40;0;40;0;25;15;0;40;0;20;20",
    ]
)


def _load_fake_release_conn() -> type[Any]:
    path = Path(__file__).resolve().parents[1] / "fake_wahlen_release_db.py"
    spec = importlib.util.spec_from_file_location("_wahlen_fake_rel_shared", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod.FakeWahlenReleaseConn


def _write_instance(
    base: Path,
    *,
    name: str,
    ars: str,
    source_id: str,
    filename: str,
    sha256: str,
    fmt: str = "federal_zip",
    accept_ref: bool = True,
) -> Path:
    inst = base / name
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
            'reason = { de = "Synthetisches Archiv.", en = "Synthetic archive." }\n',
            encoding="utf-8",
        )
    elif (inst / "elections" / "checks.toml").exists():
        (inst / "elections" / "checks.toml").unlink()
    (inst / "elections" / "sources.toml").write_text(
        '[[election]]\nslug = "bundestagswahl-2025"\nkind = "federal"\n'
        "date = 2025-02-23\nround = 1\n"
        'title = { de = "Bundestagswahl 2025", en = "Federal election 2025" }\n\n'
        f'[[election.source]]\nid = "{source_id}"\nformat = "{fmt}"\nfile = "{filename}"\n'
        'publisher = "Die Bundeswahlleiterin"\ntitle = "BTW 2025"\n'
        f'official_url = "https://example.invalid/{filename}"\nsha256 = "{sha256}"\n'
        'retrieved_on = 2026-12-28\nlicence = "DL-DE-BY-2.0"\nchannel = "official"\nrole = "primary"\n',
        encoding="utf-8",
    )
    return inst


def _load_zip_into(
    conn: Any, inst: Path, zp: Path, *, catalogue_dir: Path, strip_references: bool = False
) -> None:
    cfg = load_elections_instance(inst, catalogue_dir=catalogue_dir)
    pub = load_publisher_source(inst, "wahlen_bwl")
    decl = cfg.elections[0]
    sdecl = decl.sources[0]
    if strip_references:
        # Read municipality rows via federal_zip helper but clear references to simulate a non-ZIP source.
        el_in, _, fbytes = read_verified_election_source(
            decl,
            sdecl,
            file_path=zp,
            companion_path=None,
            ars=cfg.area.ars,
            area_name=cfg.area.name,
            party_registry=cfg.parties,
            verify_sha256=False,
        )
        el_in = ElectionInput(**{**el_in.__dict__, "references": ()})
        sha = sdecl.meta.sha256
    else:
        el_in, sha, fbytes = read_verified_election_source(
            decl,
            sdecl,
            file_path=zp,
            companion_path=None,
            ars=cfg.area.ars,
            area_name=cfg.area.name,
            party_registry=cfg.parties,
        )
    load_election_input(
        conn,
        el_in,
        cfg=cfg,
        publisher_source=pub,
        source_decl=sdecl,
        filename=sdecl.file,
        sha256=sha,
        file_bytes=fbytes,
        fetched_at="2026-12-28",
    )


def test_two_editions_of_same_election_stay_isolated_across_municipalities(
    tmp_path: Path,
    helpers: Any,
    empty_catalogue: Path,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """Two municipalities pinning different archive editions keep their own totals and both release."""
    del sandbox_worker_if_no_bwrap
    FakeReleaseConn = _load_fake_release_conn()
    conn = FakeReleaseConn()
    conn.register_dataset("wahlen", "CC-BY-4.0")

    arch = tmp_path / "archive"
    zp1 = arch / "first.zip"
    zp2 = arch / "corrected.zip"
    sha1 = helpers.write_federal_zip(
        zp1, csv_member="btw25_wbz_ergebnisse.csv", csv_text=_EDITION_1
    )
    sha2 = helpers.write_federal_zip(
        zp2, csv_member="btw25_wbz_ergebnisse.csv", csv_text=_EDITION_2
    )

    inst1 = _write_instance(
        tmp_path,
        name="nordheim",
        ars="010550028028",
        source_id="nord-src",
        filename="first.zip",
        sha256=sha1,
    )
    inst2 = _write_instance(
        tmp_path,
        name="suedheim",
        ars="091620000000",
        source_id="sued-src",
        filename="corrected.zip",
        sha256=sha2,
    )

    _load_zip_into(conn, inst1, zp1, catalogue_dir=empty_catalogue)
    _load_zip_into(conn, inst2, zp2, catalogue_dir=empty_catalogue)

    kw = {
        "release_label": "2026-12-28.1",
        "released_at": "2026-12-28T00:00:00Z",
        "catalogue_dir": empty_catalogue,
    }
    for inst, expected_sid, expected_union in (
        (inst1, "nord-src", 230),
        (inst2, "sued-src", 222),
    ):
        out_f, out_d = tmp_path / f"{inst.name}_files", tmp_path / f"{inst.name}_db"
        fp = freeze_instance(inst, arch, out_f, **kw)
        dp = freeze_from_db(conn, inst, out_d, **kw)
        assert [p.relative_to(out_f) for p in fp] == [p.relative_to(out_d) for p in dp]
        for f_file, d_file in zip(fp, dp, strict=True):
            assert f_file.read_bytes() == d_file.read_bytes()

        ars = load_elections_instance(inst, catalogue_dir=empty_catalogue).area.ars
        el_json = json.loads(
            (out_d / "v1/elections" / ars / "elections/bundestagswahl-2025.json").read_text("utf-8")
        )
        assert el_json["references"][0]["source_id"] == expected_sid
        sec = next(c for c in el_json["references"][0]["result"] if c["kind"] == "second_vote")
        union = next(o for o in sec["options"] if o["alliance_key"] == "cdu-csu")
        assert union["votes"] == expected_union

        rel = release(
            conn,
            load_instance(inst),
            released_by="test",
            out_dir=tmp_path / f"rel_{inst.name}",
            released_at=datetime(2026, 12, 28, 12, 0, 0, tzinfo=UTC),
            catalogue_dir=empty_catalogue,
        )
        assert rel.out_dir is not None


def test_non_zip_neighbour_and_format_switch_never_inherit_foreign_reference(
    tmp_path: Path,
    helpers: Any,
    empty_catalogue: Path,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """A municipality without a federal_zip primary (or moving away from one) gets no reference."""
    del sandbox_worker_if_no_bwrap
    FakeReleaseConn = _load_fake_release_conn()
    conn = FakeReleaseConn()
    conn.register_dataset("wahlen", "CC-BY-4.0")

    arch = tmp_path / "archive"
    zp1 = arch / "first.zip"
    sha1 = helpers.write_federal_zip(
        zp1, csv_member="btw25_wbz_ergebnisse.csv", csv_text=_EDITION_1
    )
    sha_other = hashlib.sha256(b"non-zip-source-payload").hexdigest()

    inst1 = _write_instance(
        tmp_path,
        name="nordheim",
        ars="010550028028",
        source_id="nord-src",
        filename="first.zip",
        sha256=sha1,
    )
    inst2 = _write_instance(
        tmp_path,
        name="suedheim",
        ars="091620000000",
        source_id="sued-nonzip",
        filename="btw25.zip",
        sha256=sha_other,
        accept_ref=False,
    )

    # Municipality 1 loads federal_zip; Municipality 2 loads a non-ZIP source without references.
    _load_zip_into(conn, inst1, zp1, catalogue_dir=empty_catalogue)
    _load_zip_into(conn, inst2, zp1, catalogue_dir=empty_catalogue, strip_references=True)

    out_m2 = tmp_path / "m2_db"
    freeze_from_db(
        conn,
        inst2,
        out_m2,
        release_label="2026-12-28.1",
        released_at="2026-12-28T00:00:00Z",
        catalogue_dir=empty_catalogue,
    )
    m2_json = json.loads(
        (out_m2 / "v1/elections/091620000000/elections/bundestagswahl-2025.json").read_text("utf-8")
    )
    assert m2_json["references"] == []
    assert m2_json["references_reason"] is not None

    rel_m2 = release(
        conn,
        load_instance(inst2),
        released_by="test",
        out_dir=tmp_path / "rel_m2",
        released_at=datetime(2026, 12, 28, 12, 0, 0, tzinfo=UTC),
        catalogue_dir=empty_catalogue,
    )
    assert rel_m2.out_dir is not None

    # Municipality 1 then switches its own primary to a non-ZIP file with a new SHA-256.
    sha_m1_new = hashlib.sha256(b"m1-moved-off-zip").hexdigest()
    inst1_moved = _write_instance(
        tmp_path,
        name="nordheim",
        ars="010550028028",
        source_id="nord-nonzip",
        filename="btw25.zip",
        sha256=sha_m1_new,
        accept_ref=False,
    )
    _load_zip_into(conn, inst1_moved, zp1, catalogue_dir=empty_catalogue, strip_references=True)

    out_m1_moved = tmp_path / "m1_moved_db"
    freeze_from_db(
        conn,
        inst1_moved,
        out_m1_moved,
        release_label="2026-12-28.2",
        released_at="2026-12-28T01:00:00Z",
        catalogue_dir=empty_catalogue,
    )
    m1_json = json.loads(
        (out_m1_moved / "v1/elections/010550028028/elections/bundestagswahl-2025.json").read_text(
            "utf-8"
        )
    )
    assert m1_json["references"] == []
    rel_m1 = release(
        conn,
        load_instance(inst1_moved),
        released_by="test",
        out_dir=tmp_path / "rel_m1_moved",
        released_at=datetime(2026, 12, 28, 13, 0, 0, tzinfo=UTC),
        catalogue_dir=empty_catalogue,
    )
    assert rel_m1.out_dir is not None


def test_foreign_reference_row_error_becomes_checkable_failure_not_lost_election(
    tmp_path: Path,
    helpers: Any,
    empty_catalogue: Path,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """A row-sum error in another municipality fails ``reference_official_total``, not the load."""
    del sandbox_worker_if_no_bwrap
    from wahlen.checks import CheckFailureError
    from wahlen.load import load_election_file

    # Nordheim (010550028028) rows are completely valid; Suedheim (091620000000) row 1
    # has a printed option-sum error (107 + 72 = 179 != valid 180), mirroring btw80_wbz.zip.
    bad_foreign_csv = _CSV_HEADER + "\n".join(
        [
            "1;01;0;55;0028;028;001;0;200;160;40;0;120;2;0;120;70;0;50;0;120;72;0;48",
            "1;01;0;55;0028;028;901;5;0;0;0;0;60;60;0;60;30;0;30;0;60;28;0;32",
            "2;09;1;62;0000;000;001;0;300;240;60;0;180;3;0;180;0;110;70;0;180;0;107;72",
            "2;09;1;62;0000;000;901;5;0;0;0;0;40;40;0;40;0;25;15;0;40;0;22;18",
        ]
    )
    arch = tmp_path / "archive"
    zp = arch / "foreign_bad.zip"
    sha = helpers.write_federal_zip(
        zp, csv_member="btw25_wbz_ergebnisse.csv", csv_text=bad_foreign_csv
    )

    # Without accepting reference_official_total, freeze_instance blocks with CheckFailureError
    # (never crashes with ElectionFileError, and never hides the error silently).
    inst_unaccepted = _write_instance(
        tmp_path,
        name="nordheim_strict",
        ars="010550028028",
        source_id="nord-src",
        filename="foreign_bad.zip",
        sha256=sha,
        accept_ref=False,
    )
    with pytest.raises(CheckFailureError, match="reference_official_total"):
        freeze_instance(
            inst_unaccepted,
            arch,
            tmp_path / "out_strict",
            release_label="2026-12-28.1",
            released_at="2026-12-28T00:00:00Z",
            catalogue_dir=empty_catalogue,
        )

    # With reference_official_total explicitly accepted in checks.toml, Nordheim's own valid
    # election loads into DB and freezes with byte-for-byte parity, passed=False check, and
    # empty references with a bilingual reason.
    inst_accepted = _write_instance(
        tmp_path,
        name="nordheim_accepted",
        ars="010550028028",
        source_id="nord-src",
        filename="foreign_bad.zip",
        sha256=sha,
        accept_ref=True,
    )
    out_files = tmp_path / "out_files"
    fp = freeze_instance(
        inst_accepted,
        arch,
        out_files,
        release_label="2026-12-28.1",
        released_at="2026-12-28T00:00:00Z",
        catalogue_dir=empty_catalogue,
    )

    conn = _load_fake_release_conn()()
    load_election_file(
        conn,
        instance_dir=inst_accepted,
        source_id="wahlen_bwl",
        file_path=zp,
        fetched_at="2026-12-28",
        catalogue_dir=empty_catalogue,
    )
    out_db = tmp_path / "out_db"
    dp = freeze_from_db(
        conn,
        inst_accepted,
        out_db,
        release_label="2026-12-28.1",
        released_at="2026-12-28T00:00:00Z",
        catalogue_dir=empty_catalogue,
    )
    assert [p.relative_to(out_files) for p in fp] == [p.relative_to(out_db) for p in dp]
    for f_file, d_file in zip(fp, dp, strict=True):
        assert f_file.read_bytes() == d_file.read_bytes()

    detail = json.loads(
        (out_files / "v1/elections/010550028028/elections/bundestagswahl-2025.json").read_text(
            "utf-8"
        )
    )
    assert detail["references"] == []
    assert detail["references_reason"] is not None
    assert detail["references_reason"]["de"]
    assert detail["references_reason"]["en"]
    ref_chk = next(c for c in detail["checks"] if c["name"] == "reference_official_total")
    assert ref_chk["passed"] is False
    assert "Option votes sum" in (ref_chk["note"] or "")


def test_two_municipalities_with_different_party_registries_share_one_reference_row(
    tmp_path: Path,
    helpers: Any,
    empty_catalogue: Path,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """Two municipalities with different ``parties.toml`` share one ``reference_load`` row."""
    del sandbox_worker_if_no_bwrap
    hdr = _CSV_HEADER.replace(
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
    zp = arch / "shared.zip"
    sha = helpers.write_federal_zip(zp, csv_member="btw25_wbz_ergebnisse.csv", csv_text=csv_text)

    instances: list[tuple[Path, str, str]] = []
    for name, ars, pkey in (
        ("nordheim", "010550028028", "nur-sued-nord"),
        ("suedheim", "091620000000", "nur-sued-sued"),
    ):
        inst = _write_instance(
            tmp_path,
            name=name,
            ars=ars,
            source_id=f"{name}-src",
            filename="shared.zip",
            sha256=sha,
            accept_ref=True,
        )
        (inst / "elections" / "parties.toml").write_text(
            f'[[party]]\nkey = "{pkey}"\nshort_name = "NS"\nname = "Nur Sued"\n'
            'kind = "party"\naliases = ["Nur Sued"]\n',
            encoding="utf-8",
        )
        instances.append((inst, ars, pkey))

    conn = _load_fake_release_conn()()
    row_counts: list[int] = []
    for _ in range(2):
        for inst, _ars, _pkey in instances:
            _load_zip_into(conn, inst, zp, catalogue_dir=empty_catalogue)
            row_counts.append(len(conn.reference_loads))
    assert row_counts == [1, 1, 1, 1]

    kw = {
        "release_label": "2026-12-28.1",
        "released_at": "2026-12-28T00:00:00Z",
        "catalogue_dir": empty_catalogue,
    }
    for inst, ars, pkey in instances:
        out_f, out_d = tmp_path / f"{inst.name}_files", tmp_path / f"{inst.name}_db"
        fp = freeze_instance(inst, arch, out_f, **kw)
        dp = freeze_from_db(conn, inst, out_d, **kw)
        assert [p.relative_to(out_f) for p in fp] == [p.relative_to(out_d) for p in dp]
        for f_file, d_file in zip(fp, dp, strict=True):
            assert f_file.read_bytes() == d_file.read_bytes()
        detail = json.loads(
            (out_d / f"v1/elections/{ars}/elections/bundestagswahl-2025.json").read_text("utf-8")
        )
        ref_keys = {
            o["party_key"]
            for o in detail["references"][0]["result"][0]["options"]
            if o["party_key"] is not None
        }
        assert pkey in ref_keys
