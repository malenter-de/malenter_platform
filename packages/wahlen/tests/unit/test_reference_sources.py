"""Unit tests for ``role='reference'`` sources, period area names and file-based official checks."""

from __future__ import annotations

import hashlib
import zipfile
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from election_files import total_federal_kerg_zip
from malenter.instance import AreaConfig, InstanceConfigError, SourceHeader
from wahlen.answers import get_election, prepare_wahlen_data
from wahlen.checks import AcceptedCheck, AcceptedDifference, CheckFailureError, run_election_checks
from wahlen.checks_reference import evaluate_reference_official_totals
from wahlen.db_read import read_checks_from_db, read_election_inputs_from_db
from wahlen.freeze import load_election_inputs_from_archive, read_verified_election_source
from wahlen.instance import load_elections_instance
from wahlen.load import load_election_input
from wahlen.load_source import PublisherSourceConfig
from wahlen.model import (
    BilingualText,
    ContestRow,
    ElectionInput,
    OptionRow,
    ReleaseMeta,
    SourceMeta,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)
from wahlen.parties import load_party_registry
from wahlen.places import PlaceDef, PlacePeriod, PlacesConfig
from wahlen.references import (
    ReferenceBasisInput,
    ReferenceContestInput,
    ReferenceOptionInput,
    ReferenceTotalInput,
    area_totals_to_reference_input,
    load_reference_registry,
)

from ..fake_wahlen_db import FakeWahlenConn

pytestmark = pytest.mark.unit


def _write_zip(path: Path, members: dict[str, bytes]) -> str:
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _kerg_btw_bytes(
    *,
    date_de: str,
    spd_votes: int = 1000,
    cdu_votes: int = 600,
    csu_votes: int = 400,
    du_votes: int = 0,
    uap_votes: int = 0,
) -> bytes:
    valid = spd_votes + cdu_votes + csu_votes
    voters = valid + 20
    entitled = voters + 100
    f_valid = valid + du_votes + uap_votes
    f_invalid = voters - f_valid if voters >= f_valid else 0
    if voters < f_valid:
        voters = f_valid + 20
        entitled = voters + 100
        f_invalid = 20
    s_invalid = voters - valid
    extra_h1 = ";D U;U A P" if (du_votes or uap_votes) else ""
    extra_h2 = ";Erststimmen;Erststimmen" if (du_votes or uap_votes) else ""
    extra_row = f";{du_votes};{uap_votes}" if (du_votes or uap_votes) else ""
    text = (
        "# Der Bundeswahlleiter\n"
        f"# Endgültiges Ergebnis der Wahl zum Deutschen Bundestag am {date_de}\n"
        "Nr;Gebiet;gehört zu;Wahlberechtigte;Wähler;Ungültige;Ungültige;Gültige;Gültige;"
        f"S P D;S P D;C D U;C D U;C S U;C S U{extra_h1}\n"
        ";;;;;Erststimmen;Zweitstimmen;Erststimmen;Zweitstimmen;"
        f"Erststimmen;Zweitstimmen;Erststimmen;Zweitstimmen;Erststimmen;Zweitstimmen{extra_h2}\n"
        f"999;Bundesgebiet ohne Berlin;;{entitled};{voters};{f_invalid};{s_invalid};"
        f"{f_valid};{valid};{spd_votes};{spd_votes};{cdu_votes};{cdu_votes};"
        f"{csu_votes};{csu_votes}{extra_row}\n"
    )
    return text.encode("cp1252")


def _kerg_ew_bytes(*, year: int, date_de: str) -> bytes:
    text = (
        "# Der Bundeswahlleiter\n"
        f"# Endgültiges Ergebnis der Europawahl {year} am {date_de}\n"
        "Nr;Gebiet;gehört zu;Wahlberechtigte;Wähler;Ungültige;Gültige;CDU;CSU;SPD\n"
        "999;Bundesgebiet ohne Berlin;;2000;1200;20;1180;400;180;600\n"
    )
    return text.encode("iso-8859-1")


def _sample_places() -> PlacesConfig:
    return PlacesConfig(
        places=(
            PlaceDef(
                slug="ort",
                name="Musterort",
                periods=(
                    PlacePeriod(
                        from_date=date(1970, 1, 1),
                        to_date=None,
                        numbers=("001",),
                        evidence=BilingualText(de="Testbeleg.", en="Test evidence."),
                        comparable_with_next=True,
                        break_reason=None,
                    ),
                ),
            ),
        ),
        unresolved=(),
    )


def _sample_primary_election(
    *,
    slug: str,
    el_date: date,
    postal_mode: Any = "excluded",
    municipality_total_only: bool = False,
    references: tuple[ReferenceTotalInput, ...] = (),
    official_checks: tuple[ReferenceTotalInput, ...] = (),
    extra_sources: tuple[SourceMeta, ...] = (),
) -> ElectionInput:
    primary_meta = SourceMeta(
        id=f"src-{slug}",
        publisher="Statistisches Landesamt",
        title=f"Wahl {el_date.year}",
        official_url="https://example.invalid/primary",
        sha256="a" * 64,
        retrieved_on=date(2026, 12, 30),
        licence="DL-DE-BY-2.0",
        channel="official",
        role="primary",
    )
    contest = ContestRow(
        kind="second_vote",
        position=2,
        options=(
            OptionRow(1, "list", "CDU", "CDU", "CDU"),
            OptionRow(2, "list", "SPD", "SPD", "SPD"),
        ),
    )
    unit = UnitRow(
        area_key="010550099099",
        number="" if municipality_total_only else "001",
        printed_name="Musterort",
        kind="total" if municipality_total_only else "ballot_box",
        postal_mode=postal_mode,
        source_ref="row:1",
        contests=(
            UnitContestRow(
                contest_kind="second_vote",
                contest_position=2,
                turnout=TurnoutRow(entitled=100, voters=80, invalid=2, valid=78),
                votes=(VoteRow(1, 38), VoteRow(2, 40)),
            ),
        ),
    )
    return ElectionInput(
        slug=slug,
        kind="federal",
        election_date=el_date,
        round=1,
        title=BilingualText(de=f"Bundestagswahl {el_date.year}", en=f"Bundestag {el_date.year}"),
        result_status="final",
        contests=(contest,),
        units=() if municipality_total_only else (unit,),
        printed_totals=(unit,) if municipality_total_only else (),
        notes=(),
        sources=(primary_meta, *extra_sources),
        references=references,
        official_reference_checks=official_checks,
    )


def test_period_area_name_overrides_apply_before_reunification_and_keep_canonical_core_name() -> (
    None
):
    """Federal/European references before 1990-10-03 carry 'Bundesgebiet ohne Berlin'."""
    reg = load_reference_registry()
    expected_pre = BilingualText(
        de="Bundesgebiet ohne Berlin",
        en="Federal territory excluding Berlin",
    )
    assert reg.area_for(reg.country, "federal", date(1976, 10, 3)).name == expected_pre
    assert reg.area_for(reg.country, "federal", date(1987, 1, 25)).name == expected_pre
    assert reg.area_for(reg.country, "european", date(1989, 6, 18)).name == expected_pre
    assert reg.area_for(reg.country, "federal", date(1990, 12, 2)).name == BilingualText(
        de="Deutschland", en="Germany"
    )
    assert reg.area_for(reg.country, "european", date(1994, 6, 12)).name == BilingualText(
        de="Deutschland", en="Germany"
    )
    assert (
        reg.canonical_name_for(reg.area_for(reg.country, "federal", date(1976, 10, 3)))
        == "Deutschland"
    )
    assert reg.scope_notes_for(reg.country.key, "european", date(1989, 6, 18))


def test_without_postal_refuses_comparison_while_reference_shows_its_own_shares(
    tmp_path: Path,
) -> None:
    """Ballot-box-only municipal counts refuse comparison against all-votes country reference."""
    zip_path = tmp_path / "btw_kerg.zip"
    kerg_sha = _write_zip(
        zip_path,
        {"btw1976_kerg.csv": _kerg_btw_bytes(date_de="3. Oktober 1976")},
    )
    totals = total_federal_kerg_zip(zip_path, member="btw1976_kerg.csv")
    ref_reg = load_reference_registry()
    area = ref_reg.area_for(ref_reg.country, "federal", date(1976, 10, 3))
    ref_in = area_totals_to_reference_input(
        totals,
        area=area,
        election_kind="federal",
        election_date=date(1976, 10, 3),
        round_no=1,
        source_key="bwl-kerg-btw-1976",
    )
    ref_meta = SourceMeta(
        id="bwl-kerg-btw-1976",
        publisher="Die Bundeswahlleiterin",
        title="Bundestagswahl 1976",
        official_url="https://example.invalid/kerg",
        sha256=kerg_sha,
        retrieved_on=date(2026, 12, 30),
        licence="DL-DE-BY-2.0",
        channel="official",
        role="reference",
    )
    el_in = _sample_primary_election(
        slug="bundestagswahl-1976",
        el_date=date(1976, 10, 3),
        postal_mode="excluded",
        municipality_total_only=True,
        references=(ref_in,),
        extra_sources=(ref_meta,),
    )
    data = prepare_wahlen_data(
        release=ReleaseMeta(
            label="2026-12-30.1", released_at="2026-12-30T00:00:00Z", licence="CC-BY-4.0"
        ),
        area=AreaConfig(ars="010550099099", name="Musterort", level="municipality"),
        elections=(el_in,),
        places_config=_sample_places(),
        party_registry=load_party_registry(),
    )
    detail = get_election(data, "010550099099", "bundestagswahl-1976")
    ref_out = detail["references"][0]
    assert ref_out["area"]["name"] == {
        "de": "Bundesgebiet ohne Berlin",
        "en": "Federal territory excluding Berlin",
    }
    assert ref_out["source_id"] == "bwl-kerg-btw-1976"
    ref_second = next(c for c in ref_out["result"] if c["kind"] == "second_vote")
    assert ref_second["turnout"]["valid"] == 2000
    assert any(
        o["alliance_key"] == "cdu-csu" and o["share_percent"] == 50.0 for o in ref_second["options"]
    )

    muni_second = next(c for c in detail["result"] if c["kind"] == "second_vote")
    assert muni_second["turnout"]["basis"] == "without_postal"
    for opt in muni_second["options"]:
        against = opt["against"][0]
        assert against["area_key"] == "000000000000"
        assert against["points"] is None
        assert against["reason"] is not None
        if opt["party_key"] == "cdu":
            assert against["name"] == "CDU/CSU"
            assert against["share_percent"] == 50.0
            assert "CDU/CSU" in against["reason"]["de"]
            assert "CDU/CSU" in against["reason"]["en"]
        elif opt["party_key"] == "spd":
            assert against["name"] == "S P D"
            assert against["share_percent"] == 50.0


def test_file_based_official_total_check_passes_with_combined_alliances_and_names_diffs(
    tmp_path: Path,
) -> None:
    """Official kerg table cross-check handles CDU/CSU + DU/UAP and names every differing figure."""
    zip_path = tmp_path / "btw_kerg.zip"
    _write_zip(
        zip_path,
        {
            "btw1980_kerg.csv": _kerg_btw_bytes(
                date_de="5. Oktober 1980",
                spd_votes=1000,
                cdu_votes=600,
                csu_votes=400,
                du_votes=421,
                uap_votes=159,
            )
        },
    )
    totals = total_federal_kerg_zip(zip_path, member="btw1980_kerg.csv")
    ref_reg = load_reference_registry()
    area = ref_reg.area_for(ref_reg.country, "federal", date(1980, 10, 5))
    official_ref = area_totals_to_reference_input(
        totals,
        area=area,
        election_kind="federal",
        election_date=date(1980, 10, 5),
        round_no=1,
        source_key="bwl-kerg-btw-1980",
        filename="btw_kerg.zip:btw1980_kerg.csv",
    )

    def _summed_ref(*, spd_second: int) -> ReferenceTotalInput:
        first_opts = (
            ReferenceOptionInput(1, "SPD", "SPD", "candidate", 1000),
            ReferenceOptionInput(2, "CDU/CSU", "CDU/CSU", "candidate", 1000),
            ReferenceOptionInput(3, "DU/UAP", "DU/UAP", "candidate", 580),
        )
        second_opts = (
            ReferenceOptionInput(1, "SPD", "SPD", "list", spd_second),
            ReferenceOptionInput(2, "CDU/CSU", "CDU/CSU", "list", 2000 - spd_second),
        )
        return ReferenceTotalInput(
            area=area,
            election_kind="federal",
            election_date=date(1980, 10, 5),
            round=1,
            source_key="bwl-btw-1980",
            sha256="b" * 64,
            result_status="final",
            contests=(
                ReferenceContestInput(
                    "first_vote",
                    1,
                    (ReferenceBasisInput("all", 10, 2700, None, 2600, None, 20, 2580, first_opts),),
                ),
                ReferenceContestInput(
                    "second_vote",
                    2,
                    (
                        ReferenceBasisInput(
                            "all", 10, 2700, None, 2600, None, 600, 2000, second_opts
                        ),
                    ),
                ),
            ),
        )

    reg = load_party_registry()
    ok = evaluate_reference_official_totals(
        (_summed_ref(spd_second=1000),),
        party_registry=reg,
        official_totals={},
        official_references=(official_ref,),
    )
    assert ok is not None and ok.passed is True and ok.status == "passed"

    mismatch = evaluate_reference_official_totals(
        (_summed_ref(spd_second=1005),),
        party_registry=reg,
        official_totals={},
        official_references=(official_ref,),
    )
    assert mismatch is not None and mismatch.note is not None
    assert (mismatch.passed, mismatch.status) == (False, "failed")
    assert "second_vote: party spd: got 1005, official 1000 (diff +5)" in mismatch.note
    assert "second_vote: party cdu-csu: got 995, official 1000 (diff -5)" in mismatch.note
    assert "btw_kerg.zip:btw1980_kerg.csv" in mismatch.note

    el_in = _sample_primary_election(
        slug="bundestagswahl-1980",
        el_date=date(1980, 10, 5),
        references=(_summed_ref(spd_second=1005),),
        official_checks=(official_ref,),
    )
    with pytest.raises(CheckFailureError, match="reference_official_total"):
        run_election_checks(el_in, places_config=_sample_places(), party_registry=reg)
    acc = AcceptedCheck(
        election="bundestagswahl-1980",
        check="reference_official_total",
        reason=BilingualText(de="Dokumentierte Abweichung.", en="Documented difference."),
        differences=tuple(
            AcceptedDifference("000000000000", "second_vote", party, summed, 1000)
            for party, summed in (("spd", 1005), ("cdu-csu", 995))
        ),
    )
    checks = run_election_checks(
        el_in, places_config=_sample_places(), party_registry=reg, accepted_checks=(acc,)
    )
    ref_chk = next(c for c in checks if c.name == "reference_official_total")
    assert (ref_chk.passed, ref_chk.status) == (False, "failed")
    assert ref_chk.reason is not None and "Documented difference" in ref_chk.reason.en


def _write_minimal_instance(inst: Path, sources_body: str) -> None:
    (inst / "elections").mkdir(parents=True, exist_ok=True)
    (inst / "instance.toml").write_text(
        'state = "SH"\n[area]\nars = "010550099099"\nname = "Musterort"\nlevel = "municipality"\n',
        encoding="utf-8",
    )
    (inst / "elections" / "places.toml").write_text(
        '[[place]]\nslug = "ort"\nname = "Musterort"\n'
        '[[place.units]]\nelections = { from = 1970-01-01 }\nnumbers = ["001"]\n'
        'evidence = { de = "Test.", en = "Test." }\n',
        encoding="utf-8",
    )
    (inst / "elections" / "sources.toml").write_text(sources_body, encoding="utf-8")


def test_sources_toml_validates_member_and_reference_role(tmp_path: Path) -> None:
    """sources.toml requires member for federal_kerg_zip and rejects reference role on non-totals formats."""
    inst = tmp_path / "inst"
    base_primary = (
        '[[election]]\nslug = "europawahl-1984"\nkind = "european"\ndate = 1984-06-17\n'
        'title = { de = "Europawahl 1984", en = "European election 1984" }\n'
        '[[election.source]]\nid = "p1"\nformat = "html_table"\nfile = "p1.html"\n'
        'publisher = "Amt"\ntitle = "T"\nofficial_url = "https://example.invalid/p1"\n'
        f'sha256 = "{"a" * 64}"\nretrieved_on = 2026-12-30\nchannel = "official"\nrole = "primary"\n'
    )
    _write_minimal_instance(
        inst,
        base_primary
        + '[[election.source]]\nid = "r1"\nformat = "federal_kerg_zip"\nfile = "ew_kerg.zip"\n'
        + 'publisher = "Die Bundeswahlleiterin"\ntitle = "T2"\n'
        + f'official_url = "https://example.invalid/r1"\nsha256 = "{"b" * 64}"\n'
        + 'retrieved_on = 2026-12-30\nchannel = "official"\nrole = "reference"\n',
    )
    with pytest.raises(InstanceConfigError, match="member"):
        load_elections_instance(inst)

    _write_minimal_instance(
        inst,
        base_primary
        + '[[election.source]]\nid = "r1"\nformat = "html_table"\nfile = "r1.html"\n'
        + 'publisher = "Amt"\ntitle = "T2"\n'
        + f'official_url = "https://example.invalid/r1"\nsha256 = "{"b" * 64}"\n'
        + 'retrieved_on = 2026-12-30\nchannel = "official"\nrole = "reference"\n',
    )
    with pytest.raises(InstanceConfigError, match="area totals"):
        load_elections_instance(inst)


def test_fake_db_roundtrip_loads_reference_role_and_keeps_core_area_canonical(
    tmp_path: Path,
    sandbox_worker_without_bwrap: None,
    empty_catalogue: Path,
) -> None:
    """Loading primary and role='reference' sources keeps core.area canonical and runs checks."""
    _ = sandbox_worker_without_bwrap
    arch = tmp_path / "archive"
    arch.mkdir()
    html_file = arch / "ew1984.html"
    html_file.write_text(
        "<html><body><h1>Europawahl 1984 Musterort</h1><p>Endergebnis</p><table>"
        "<tr><th>Partei</th><th>Stimmen</th></tr>"
        "<tr><td>Wahlberechtigte</td><td>100</td></tr>"
        "<tr><td>Wähler</td><td>60</td></tr>"
        "<tr><td>Ungültige Stimmen</td><td>2</td></tr>"
        "<tr><td>Gültige Stimmen</td><td>58</td></tr>"
        "<tr><td>CDU</td><td>30</td></tr><tr><td>SPD</td><td>28</td></tr>"
        "</table></body></html>",
        encoding="utf-8",
    )
    html_sha = hashlib.sha256(html_file.read_bytes()).hexdigest()
    kerg_zip = arch / "ew_kerg.zip"
    kerg_sha = _write_zip(
        kerg_zip,
        {"ew1984_kerg.csv": _kerg_ew_bytes(year=1984, date_de="17. Juni 1984")},
    )

    inst = tmp_path / "inst"
    _write_minimal_instance(
        inst,
        f"""
[[election]]
slug = "europawahl-1984"
kind = "european"
date = 1984-06-17
title = {{ de = "Europawahl 1984", en = "European election 1984" }}
[[election.source]]
id = "p-ew-1984"
format = "html_table"
file = "ew1984.html"
publisher = "Gemeinde"
title = "Europawahl 1984"
official_url = "https://example.invalid/ew1984.html"
sha256 = "{html_sha}"
retrieved_on = 2026-12-30
licence = "DL-DE-BY-2.0"
channel = "official"
role = "primary"
[[election.source]]
id = "bwl-kerg-ew-1984"
format = "federal_kerg_zip"
file = "ew_kerg.zip"
member = "ew1984_kerg.csv"
publisher = "Die Bundeswahlleiterin"
title = "Europawahl 1984 Bund"
official_url = "https://example.invalid/ew_kerg.zip"
sha256 = "{kerg_sha}"
retrieved_on = 2026-12-30
licence = "DL-DE-BY-2.0"
channel = "official"
role = "reference"
""",
    )
    cfg = load_elections_instance(inst, catalogue_dir=empty_catalogue)
    inputs_from_archive = load_election_inputs_from_archive(cfg, arch)
    assert len(inputs_from_archive) == 1
    assert inputs_from_archive[0].references[0].area.name.de == "Bundesgebiet ohne Berlin"

    pub_primary = PublisherSourceConfig(
        toml_path=inst / "sources" / "p.toml",
        header=SourceHeader(
            "p", "P", "Gemeinde", "https://example.invalid/p", "DL-DE-BY-2.0", None
        ),
    )
    pub_ref = PublisherSourceConfig(
        toml_path=inst / "sources" / "r.toml",
        header=SourceHeader(
            "r", "R", "Die Bundeswahlleiterin", "https://example.invalid/r", "DL-DE-BY-2.0", None
        ),
    )
    decl = cfg.elections[0]
    p_decl, r_decl = decl.sources[0], decl.sources[1]
    rkw = {"companion_path": None, "ars": cfg.area.ars, "area_name": cfg.area.name}
    p_in, p_sha, p_bytes = read_verified_election_source(decl, p_decl, file_path=html_file, **rkw)
    r_in, r_sha, r_bytes = read_verified_election_source(decl, r_decl, file_path=kerg_zip, **rkw)

    conn = FakeWahlenConn()
    res_r = load_election_input(
        conn,
        r_in,
        cfg=cfg,
        publisher_source=pub_ref,
        source_decl=r_decl,
        filename=kerg_zip.name,
        sha256=r_sha,
        file_bytes=r_bytes,
        fetched_at="2026-12-30",
    )
    assert res_r.action == "inserted" and res_r.role == "reference"
    assert next(a for a in conn.areas if a["key"] == "000000000000")["name"] == "Deutschland"
    assert conn.reference_loads[0]["area_name_de"] == "Bundesgebiet ohne Berlin"

    res_p = load_election_input(
        conn,
        p_in,
        cfg=cfg,
        publisher_source=pub_primary,
        source_decl=p_decl,
        filename=html_file.name,
        sha256=p_sha,
        file_bytes=p_bytes,
        fetched_at="2026-12-30",
    )
    assert res_p.action == "inserted"
    with conn.cursor() as cur:
        assert not any(
            c.name == "reference_official_total"
            for c in read_checks_from_db(cur, load_id=res_p.load_id)
        )

    res_r2 = load_election_input(
        conn,
        r_in,
        cfg=cfg,
        publisher_source=pub_ref,
        source_decl=r_decl,
        filename=kerg_zip.name,
        sha256=r_sha,
        file_bytes=r_bytes,
        fetched_at="2026-12-30",
    )
    assert res_r2.action == "unchanged"

    db_inputs = read_election_inputs_from_db(
        conn,
        ars=cfg.area.ars,
        source_order={decl.slug: (p_decl.meta.id, r_decl.meta.id)},
        source_filenames={
            p_decl.meta.id: html_file.name,
            r_decl.meta.id: f"{kerg_zip.name}:ew1984_kerg.csv",
        },
    )
    assert [s.role for s in db_inputs[0].sources] == ["primary", "reference"]
    assert db_inputs[0].references[0].area.name.de == "Bundesgebiet ohne Berlin"
