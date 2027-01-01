"""Mutation-guard tests for review_1 finding L2 across checks_reasons, aggregate, math_rules, checks_second, and freeze."""

from __future__ import annotations

import hashlib
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from wahlen.aggregate import aggregate_contest
from wahlen.checks import CheckFailureError, run_election_checks
from wahlen.freeze import _read_verified_source
from wahlen.instance import ElectionDecl, ElectionSourceDecl
from wahlen.math_rules import (
    NOTE_CODE_UNLINKED_POSTAL,
    inspect_anomalies,
    resolve_postal_basis,
)
from wahlen.model import (
    BilingualText,
    ContestRow,
    NoteRow,
    OptionRow,
    SourceMeta,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)
from wahlen.parties import load_party_registry
from wahlen.places import parse_places_config

pytestmark = pytest.mark.unit

REG = load_party_registry()


def _places(*groups: tuple[str, list[str]]) -> Any:
    return parse_places_config(
        {
            "place": [
                {
                    "slug": slug,
                    "name": slug.title(),
                    "units": [
                        {
                            "elections": {"from": date(1990, 1, 1)},
                            "numbers": nums,
                            "evidence": {"de": f"Beleg für {slug}", "en": f"Evidence for {slug}"},
                        }
                    ],
                }
                for slug, nums in groups
            ]
        },
        Path("places.toml"),
    )


# --- Row 1, 2 & 3: bilingual reasons on every not_compared / partial second_source outcome ---


def test_l2_not_compared_and_partial_reasons_are_distinct_and_bilingual(helpers: Any) -> None:
    """Every not_compared/partial branch emits German DE and English EN reasons without leaking English into DE."""
    h = helpers
    pl = _places(("a", ["1"]))

    # 1. Different counting basis -> not_compared with bilingual reason
    p_incl = h.make_unit("1", postal_mode="included", votes=((1, 60), (2, 58)))
    s_excl = h.make_unit("", kind="total", postal_mode="excluded", votes=((1, 60), (2, 58)))
    chks_basis = run_election_checks(
        h.make_election(
            "w-basis",
            units=(p_incl,),
            second_sources=(h.make_election("w-basis", printed_totals=(s_excl,)),),
        ),
        places_config=pl,
        party_registry=REG,
    )
    sec_basis = next(c for c in chks_basis if c.name == "second_source")
    assert sec_basis.status == "not_compared"
    assert sec_basis.reason is not None
    assert "Zählgrundlage" in sec_basis.reason.de
    assert "counting basis" in sec_basis.reason.en.lower()
    assert "different counting basis" not in sec_basis.reason.de.lower()

    # 2. Joint postal district -> not_compared with bilingual reason
    p_joint = h.make_election(
        "w-joint",
        units=(h.make_unit("1", postal_mode="separate", votes=((1, 60), (2, 58))),),
        notes=(NoteRow(code="joint_postal_district", message="joint", source_ref="p:1"),),
        second_sources=(
            h.make_election(
                "w-joint",
                units=(h.make_unit("1", postal_mode="included", votes=((1, 60), (2, 58))),),
            ),
        ),
    )
    sec_joint = next(
        c
        for c in run_election_checks(p_joint, places_config=pl, party_registry=REG)
        if c.name == "second_source"
    )
    assert sec_joint.status == "not_compared"
    assert sec_joint.reason is not None
    assert "Briefwahlbezirk" in sec_joint.reason.de
    assert "joint postal district or shared across local authorities" in sec_joint.reason.en.lower()

    # 3. Absent contest in second source + omitted figures (invalid & valid) -> German labels in DE, English in EN
    c_both = (
        ContestRow("first_vote", 1, (h.make_option(1, "CDU"), h.make_option(2, "SPD"))),
        ContestRow("second_vote", 2, (h.make_option(1, "CDU"), h.make_option(2, "SPD"))),
    )
    p_two = UnitRow(
        area_key="031590016016",
        number="1",
        printed_name=None,
        kind="ballot_box",
        postal_mode="included",
        source_ref="p:1",
        contests=(
            UnitContestRow(
                "first_vote",
                1,
                TurnoutRow(entitled=200, entitled_with_card=40, voters=120, invalid=2, valid=118),
                (VoteRow(1, 60), VoteRow(2, 58)),
            ),
            UnitContestRow(
                "second_vote",
                2,
                TurnoutRow(entitled=200, entitled_with_card=40, voters=120, invalid=2, valid=118),
                (VoteRow(1, 60), VoteRow(2, 58)),
            ),
        ),
    )
    s_second_only = h.make_unit(
        "1",
        contest_kind="second_vote",
        contest_position=2,
        postal_mode="included",
        entitled=None,
        with_card=None,
        voters=120,
        invalid=None,
        valid=None,
        votes=((1, 60), (2, 58)),
    )
    e_abs = h.make_election(
        "w-abs",
        contests=c_both,
        units=(p_two,),
        second_sources=(h.make_election("w-abs", contests=(c_both[1],), units=(s_second_only,)),),
    )
    sec_abs = next(
        c
        for c in run_election_checks(e_abs, places_config=pl, party_registry=REG)
        if c.name == "second_source"
    )
    assert sec_abs.status == "not_compared"
    assert sec_abs.reason is not None
    for de_token in (
        "Erststimme",
        "fehlt in der Zweitquelle",
        "Zweitstimme",
        "ungültige Stimmen",
        "gültige Stimmen",
        "Wahlberechtigte",
    ):
        assert de_token in sec_abs.reason.de, (de_token, sec_abs.reason.de)
    for en_bad in ("invalid votes", "valid votes", "entitled voters", "absent in"):
        assert en_bad not in sec_abs.reason.de.lower()
    for en_token in (
        "First vote",
        "absent in the second source",
        "Second vote",
        "invalid votes",
        "valid votes",
        "entitled voters",
    ):
        assert en_token in sec_abs.reason.en, (en_token, sec_abs.reason.en)

    # 4. Postal districts compared as total only -> German & English reason
    p_post = (
        h.make_unit("1", postal_mode="separate", votes=((1, 60), (2, 58))),
        h.make_unit(
            "901",
            kind="postal",
            postal_mode=None,
            entitled=0,
            voters=20,
            invalid=0,
            valid=20,
            votes=((1, 12), (2, 8)),
        ),
        h.make_unit(
            "902",
            kind="postal",
            postal_mode=None,
            entitled=0,
            voters=10,
            invalid=0,
            valid=10,
            votes=((1, 6), (2, 4)),
        ),
    )
    s_post = (
        h.make_unit("1", postal_mode="separate", votes=((1, 60), (2, 58))),
        h.make_unit(
            "001",
            kind="postal",
            postal_mode=None,
            entitled=0,
            voters=30,
            invalid=0,
            valid=30,
            votes=((1, 18), (2, 12)),
        ),
    )
    sec_post = next(
        c
        for c in run_election_checks(
            h.make_election(
                "w-post", units=p_post, second_sources=(h.make_election("w-post", units=s_post),)
            ),
            places_config=pl,
            party_registry=REG,
        )
        if c.name == "second_source"
    )
    assert sec_post.status == "partial"
    assert sec_post.reason is not None
    assert "Briefwahlbezirke nur als Summe verglichen" in sec_post.reason.de
    assert "postal districts compared as total only" in sec_post.reason.en


# --- Row 4: all three guards on derived valid votes in aggregate.py ---


def test_l2_derived_valid_guards_refuse_multivote_exceeding_voters_and_partial(
    helpers: Any,
) -> None:
    """Derived valid votes must never fire on votes_per_voter > 1, sum > voters, partial valid, or missing option votes."""
    h = helpers

    opt_map = {("single", 1, 1): "cdu", ("single", 1, 2): "spd"}

    # 1. Multi-vote ballot (votes_per_voter = 3): option sum must NOT become valid ballots
    c_multi = ContestRow(
        kind="single",
        position=1,
        options=(h.make_option(1, "CDU"), h.make_option(2, "SPD")),
        votes_per_voter=3,
    )
    u_multi = h.make_unit(
        "1",
        contest_kind="single",
        postal_mode=None,
        voters=100,
        invalid=None,
        valid=None,
        votes=((1, 120), (2, 90)),
    )
    agg_multi = aggregate_contest(
        c_multi, (u_multi,), basis="unknown", leads=True, option_party_map=opt_map
    )
    assert agg_multi.valid is None
    assert agg_multi.valid_derived_from_options is False

    # 2. Sum of options > voters on a single-vote ballot: must NOT derive valid
    c_one = ContestRow(
        kind="single",
        position=1,
        options=(h.make_option(1, "CDU"), h.make_option(2, "SPD")),
        votes_per_voter=1,
    )
    u_over = h.make_unit(
        "1",
        contest_kind="single",
        postal_mode=None,
        voters=100,
        invalid=None,
        valid=None,
        votes=((1, 60), (2, 50)),
    )
    agg_over = aggregate_contest(
        c_one, (u_over,), basis="unknown", leads=True, option_party_map=opt_map
    )
    assert agg_over.valid is None
    assert agg_over.valid_derived_from_options is False

    # 3. Partial valid (unit 1 prints valid, unit 2 omits valid): must NOT synthesize valid
    u_has = h.make_unit(
        "1",
        contest_kind="single",
        postal_mode=None,
        voters=100,
        invalid=2,
        valid=98,
        votes=((1, 50), (2, 48)),
    )
    u_miss = h.make_unit(
        "2",
        contest_kind="single",
        postal_mode=None,
        voters=100,
        invalid=None,
        valid=None,
        votes=((1, 50), (2, 48)),
    )
    agg_part = aggregate_contest(
        c_one, (u_has, u_miss), basis="unknown", leads=True, option_party_map=opt_map
    )
    assert agg_part.valid is None
    assert agg_part.valid_derived_from_options is False

    # 4. Missing option vote count: must NOT synthesize valid from incomplete options
    u_incomp = h.make_unit(
        "1",
        contest_kind="single",
        postal_mode=None,
        voters=100,
        invalid=None,
        valid=None,
        votes=((1, 50),),
    )
    agg_inc = aggregate_contest(
        c_one, (u_incomp,), basis="unknown", leads=True, option_party_map=opt_map
    )
    assert agg_inc.valid is None
    assert agg_inc.valid_derived_from_options is False


# --- Row 5: all municipality_part branches in math_rules.resolve_postal_basis ---


def test_l2_municipality_part_postal_basis_branches(helpers: Any) -> None:
    """Every municipality_part branch (separate/excluded/included/other_muni_postal, municipality True & False) behaves strictly."""
    h = helpers
    no_anom = inspect_anomalies((), ())
    other_anom = inspect_anomalies(
        (NoteRow(code=NOTE_CODE_UNLINKED_POSTAL, message="x", source_ref="p:1"),),
        (),
    )
    postal = h.make_unit(
        "B1",
        kind="postal",
        postal_mode=None,
        entitled=0,
        voters=30,
        invalid=0,
        valid=30,
        votes=((1, 18), (2, 12)),
    )

    p_sep = h.make_unit("P1", kind="municipality_part", postal_mode="separate")
    p_excl = h.make_unit("P1", kind="municipality_part", postal_mode="excluded")
    p_incl = h.make_unit("P1", kind="municipality_part", postal_mode="included")
    p_none = h.make_unit("P1", kind="municipality_part", postal_mode=None)

    # municipality=True
    r_sep_p = resolve_postal_basis((p_sep, postal), no_anom, municipality=True)
    assert (r_sep_p.basis, len(r_sep_p.units)) == ("all", 2)
    r_sep_np = resolve_postal_basis((p_sep,), no_anom, municipality=True)
    assert (r_sep_np.basis, len(r_sep_np.units)) == ("without_postal", 1)

    r_excl_p = resolve_postal_basis((p_excl, postal), no_anom, municipality=True)
    assert (r_excl_p.basis, len(r_excl_p.units)) == ("all", 2)
    r_excl_np = resolve_postal_basis((p_excl,), no_anom, municipality=True)
    assert (r_excl_np.basis, len(r_excl_np.units)) == ("without_postal", 1)

    r_incl_np = resolve_postal_basis((p_incl,), no_anom, municipality=True)
    assert (r_incl_np.basis, len(r_incl_np.units)) == ("all", 1)
    r_incl_p = resolve_postal_basis((p_incl, postal), no_anom, municipality=True)
    assert (r_incl_p.basis, len(r_incl_p.units)) == ("unknown", 2)

    r_mix_p = resolve_postal_basis((p_incl, p_sep, postal), no_anom, municipality=True)
    assert (r_mix_p.basis, len(r_mix_p.units)) == ("all", 3)
    r_mix_np = resolve_postal_basis((p_incl, p_sep), no_anom, municipality=True)
    assert (r_mix_np.basis, len(r_mix_np.units)) == ("unknown", 2)

    r_oth_sep = resolve_postal_basis((p_sep, postal), other_anom, municipality=True)
    assert (r_oth_sep.basis, r_oth_sep.suppress_percentages, len(r_oth_sep.units)) == (
        "without_postal",
        True,
        1,
    )
    r_oth_incl = resolve_postal_basis((p_incl, postal), other_anom, municipality=True)
    assert (r_oth_incl.basis, r_oth_incl.suppress_percentages, len(r_oth_incl.units)) == (
        "unknown",
        True,
        1,
    )

    # municipality=False
    assert resolve_postal_basis((p_incl,), no_anom, municipality=False).basis == "all"
    assert resolve_postal_basis((p_sep,), no_anom, municipality=False).basis == "ballot_box"
    assert resolve_postal_basis((p_excl,), no_anom, municipality=False).basis == "without_postal"
    assert resolve_postal_basis((p_none,), no_anom, municipality=False).basis == "unknown"
    assert resolve_postal_basis((p_incl, postal), no_anom, municipality=False).basis == "unknown"


# --- Row 6: candidate pooling guards (has_group and peer_candidate_names) ---


def test_l2_candidate_pooling_respects_has_group_and_peer_candidate_names(helpers: Any) -> None:
    """Candidates pool only into a peer's residual group column, never when both peers name the candidate."""
    h = helpers
    # Independent direct candidates are declared as party-less, as in parties.toml.
    reg = replace(REG, unaligned_labels=REG.unaligned_labels | {"Alice", "Bob", "Carol"})
    pl = _places(("a", ["1"]))

    # Peer has a named candidate (Alice) AND a residual group ("Sonstige"):
    # primary has Alice, Bob, Carol -> Alice must match Alice by name, while Bob+Carol pool into Sonstige.
    p_contest = ContestRow(
        kind="first_vote",
        position=1,
        options=(
            OptionRow(1, "candidate", "Alice", "Alice", "Alice"),
            OptionRow(2, "candidate", "Bob", "Bob", "Bob"),
            OptionRow(3, "candidate", "Carol", "Carol", "Carol"),
        ),
    )
    s_contest = ContestRow(
        kind="first_vote",
        position=1,
        options=(
            OptionRow(1, "candidate", "Alice", "Alice", "Alice"),
            OptionRow(2, "group", "Sonstige", "Sonstige", "Sonstige"),
        ),
    )
    p_u = h.make_unit(
        "1",
        contest_kind="first_vote",
        postal_mode="included",
        valid=100,
        voters=100,
        invalid=0,
        votes=((1, 60), (2, 25), (3, 15)),
    )
    s_ok = h.make_unit(
        "1",
        contest_kind="first_vote",
        postal_mode="included",
        valid=100,
        voters=100,
        invalid=0,
        votes=((1, 60), (2, 40)),
    )
    chks_ok = run_election_checks(
        h.make_election(
            "w-pool-ok",
            contests=(p_contest,),
            units=(p_u,),
            second_sources=(h.make_election("w-pool-ok", contests=(s_contest,), units=(s_ok,)),),
        ),
        places_config=pl,
        party_registry=reg,
    )
    assert next(c for c in chks_ok if c.name == "second_source").passed is True

    # Moving 5 votes from named candidate Alice into Sonstige MUST fail (proves peer_candidate_names keeps Alice out of pool)
    s_bad = h.make_unit(
        "1",
        contest_kind="first_vote",
        postal_mode="included",
        valid=100,
        voters=100,
        invalid=0,
        votes=((1, 55), (2, 45)),
    )
    with pytest.raises(CheckFailureError, match="candidate:alice"):
        run_election_checks(
            h.make_election(
                "w-pool-bad",
                contests=(p_contest,),
                units=(p_u,),
                second_sources=(
                    h.make_election("w-pool-bad", contests=(s_contest,), units=(s_bad,)),
                ),
            ),
            places_config=pl,
            party_registry=reg,
        )


# --- Row 7: freeze format extension validation (.js, .html, .htm, .pdf) and source area_name forwarding ---


@pytest.mark.parametrize(
    ("fmt", "bad_name"),
    [
        ("pcwahl_js", "file.html"),
        ("pcwahl_html", "file.js"),
        ("html_table", "file.pdf"),
        ("pdf_table", "file.js"),
    ],
)
def test_l2_freeze_rejects_mismatched_local_extensions(
    tmp_path: Path, fmt: Any, bad_name: str
) -> None:
    """Format declarations in sources.toml must match the file extension for every local format."""
    f = tmp_path / bad_name
    f.write_bytes(b"dummy")
    sha = hashlib.sha256(f.read_bytes()).hexdigest()
    meta = SourceMeta(
        id="src-bad",
        publisher="Test",
        title="Test",
        official_url="https://example.invalid/x",
        sha256=sha,
        retrieved_on=date(2026, 12, 25),
        licence=None,
        channel="official",
        role="primary",
    )
    src_decl = ElectionSourceDecl(meta=meta, format=fmt, file=bad_name)
    el_decl = ElectionDecl(
        slug="w-bad",
        kind="state",
        election_date=date(2012, 5, 6),
        round=1,
        title=BilingualText(de="Wahl", en="Election"),
        sources=(src_decl,),
    )
    with pytest.raises(ValueError, match=fmt):
        _read_verified_source(
            el_decl,
            src_decl,
            archive_dir=tmp_path,
            ars="031590016016",
            area_name="Musterhausen",
        )


def test_l2_freeze_forwards_source_area_name_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When ElectionSourceDecl.area_name is set, freeze passes it rather than cfg.area.name."""
    f = tmp_path / "ltw.js"
    f.write_text("// stub\n", encoding="utf-8")
    sha = hashlib.sha256(f.read_bytes()).hexdigest()
    meta = SourceMeta(
        id="src-js",
        publisher="Test",
        title="Test",
        official_url="https://example.invalid/ltw.js",
        sha256=sha,
        retrieved_on=date(2026, 12, 25),
        licence=None,
        channel="official",
        role="primary",
    )
    src_decl = ElectionSourceDecl(
        meta=meta,
        format="pcwahl_js",
        file="ltw.js",
        area_name="Custom Area Label",
    )
    el_decl = ElectionDecl(
        slug="w-js",
        kind="state",
        election_date=date(2012, 5, 6),
        round=1,
        title=BilingualText(de="Wahl", en="Election"),
        sources=(src_decl,),
    )

    class _StopAfterCapture(RuntimeError):
        pass

    seen: list[str | None] = []

    def _fake_read(path: Path, **kwargs: Any) -> Any:
        _ = path
        seen.append(kwargs.get("area_name"))
        raise _StopAfterCapture

    monkeypatch.setattr("wahlen.verified_sources.read_election_file_sandboxed", _fake_read)
    with pytest.raises(_StopAfterCapture):
        _read_verified_source(
            el_decl,
            src_decl,
            archive_dir=tmp_path,
            ars="031590016016",
            area_name="Musterhausen",
        )
    assert seen == ["Custom Area Label"]
