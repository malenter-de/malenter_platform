"""Regression unit tests for review 1 findings (M1-M6, L1-L4, L7)."""

from __future__ import annotations

import tomllib
from datetime import date
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest

from wahlen.answers import get_election, get_history, prepare_wahlen_data
from wahlen.checks import CheckFailureError, run_election_checks
from wahlen.freeze import load_election_inputs_from_archive
from wahlen.instance import load_elections_instance
from wahlen.math_rules import UnknownNoteCodeError, inspect_anomalies, round_diff_percent
from wahlen.model import ContestRow, NoteRow
from wahlen.parties import load_party_registry
from wahlen.places import PlaceAssignmentError, parse_places_config, resolve_election_places

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[4]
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
                            "elections": {"from": date(2000, 1, 1)},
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


def _el(
    h: Any,
    slug: str,
    el_date: date,
    units: tuple[Any, ...],
    opts: tuple[str, ...] = ("CDU", "SPD"),
    **kwargs: Any,
) -> Any:
    return h.make_election(
        slug,
        election_date=el_date,
        units=units,
        contests=(
            ContestRow(
                kind="second_vote",
                position=1,
                options=tuple(h.make_option(i + 1, name) for i, name in enumerate(opts)),
            ),
        ),
        **kwargs,
    )


def _prep(h: Any, elections: tuple[Any, ...], pl: Any, **kwargs: Any) -> Any:
    return prepare_wahlen_data(
        release=h.test_release,
        area=h.invented_area,
        elections=elections,
        places_config=pl,
        party_registry=REG,
        **kwargs,
    )


# --- M1: 0-vote option printed in earlier file vs truly absent option ---


def test_m1_zero_vote_option_leaves_list_and_uses_honest_reason_in_detail_and_history(
    helpers: Any,
) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    e1 = _el(
        h,
        "w1",
        date(2014, 5, 25),
        (h.make_unit("1", voters=100, invalid=0, valid=100, votes=((1, 60), (2, 39), (3, 1))),),
        ("CDU", "SPD", "MLPD"),
    )
    e2 = _el(
        h,
        "w2",
        date(2019, 5, 26),
        (h.make_unit("1", voters=100, invalid=0, valid=100, votes=((1, 60), (2, 40), (3, 0))),),
        ("CDU", "SPD", "MLPD"),
    )
    e3 = _el(
        h,
        "w3",
        date(2024, 6, 9),
        (
            h.make_unit(
                "1", voters=100, invalid=0, valid=100, votes=((1, 55), (2, 38), (3, 2), (4, 5))
            ),
        ),
        ("CDU", "SPD", "MLPD", "AfD"),
    )
    data = _prep(h, (e1, e2, e3), pl)

    w2_opts = get_election(data, h.invented_ars, "w2")["result"][0]["options"]
    assert not any(o["party_key"] == "mlpd" for o in w2_opts)

    w3_opts = get_election(data, h.invented_ars, "w3")["result"][0]["options"]
    mlpd_w3 = next(o for o in w3_opts if o["party_key"] == "mlpd")
    expected_de = (
        f"Bei der vorherigen Wahl keine Stimmen in {h.invented_area.name} oder nicht angetreten."
    )
    assert mlpd_w3["comparison"]["with"] is None
    assert mlpd_w3["comparison"]["reason"]["de"] == expected_de

    afd_w3 = next(o for o in w3_opts if o["party_key"] == "afd")
    assert afd_w3["comparison"]["reason"]["de"] == "Trat bei der vorherigen Wahl nicht an."

    hist = get_history(data, h.invented_ars, "federal")
    mlpd_pts = next(s["points"] for s in hist["series"] if s["party"]["key"] == "mlpd")
    assert [p["election"] for p in mlpd_pts] == ["w1", "w3"]
    assert mlpd_pts[1]["joined"] is False
    assert mlpd_pts[1]["break_reason"]["de"] == expected_de


# --- M2: Exact note codes (merged_ballot_box, joint_postal_district), partner & unknown stop ---


def test_m2_merged_ballot_box_with_partner_refuses_both_places_only(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]), ("b", ["2"]), ("c", ["3"]))

    def _u(num: str, voters: int, ref: str | None = None) -> Any:
        return h.make_unit(
            num,
            entitled=200,
            voters=voters,
            invalid=0,
            valid=voters,
            votes=((1, voters // 2), (2, voters - voters // 2)),
            source_ref=ref,
        )

    e1 = _el(h, "w1", date(2017, 9, 24), (_u("1", 60), _u("2", 100), _u("3", 90)))
    e2 = _el(
        h,
        "w2",
        date(2021, 9, 26),
        (_u("1", 0, "f:2"), _u("2", 160, "f:3"), _u("3", 96, "f:4")),
        notes=(
            NoteRow(
                "merged_ballot_box",
                f"Ballot box 1 (code 0001) was counted in 2 ({h.invented_ars})",
                "f:2",
                partner_area=h.invented_ars,
                partner_number="2",
            ),
        ),
    )
    det = get_election(_prep(h, (e1, e2), pl), h.invented_ars, "w2")
    by_slug = {p["slug"]: p for p in det["places"]}
    assert by_slug["a"]["contests"][0]["options"][0]["comparison"]["with"] is None
    assert by_slug["b"]["contests"][0]["options"][0]["comparison"]["with"] is None
    assert by_slug["c"]["contests"][0]["options"][0]["comparison"]["with"] == "w1"


def test_m2_merged_ballot_box_without_partner_refuses_every_ballot_box_place(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]), ("b", ["2"]), ("c", ["3"]))

    def _u(num: str, voters: int, ref: str | None = None) -> Any:
        return h.make_unit(
            num,
            entitled=200,
            voters=voters,
            invalid=0,
            valid=voters,
            votes=((1, voters // 2), (2, voters - voters // 2)),
            source_ref=ref,
        )

    e1 = _el(h, "w1", date(2017, 9, 24), (_u("1", 60), _u("2", 100), _u("3", 90)))
    e2 = _el(
        h,
        "w2",
        date(2021, 9, 26),
        (_u("1", 0, "f:2"), _u("2", 160, "f:3"), _u("3", 96, "f:4")),
        notes=(NoteRow("merged_ballot_box", "Ballot box 1 was counted elsewhere.", "f:2"),),
    )
    det = get_election(_prep(h, (e1, e2), pl), h.invented_ars, "w2")
    for place_res in det["places"]:
        assert place_res["contests"][0]["options"][0]["comparison"]["with"] is None


def test_m2_unknown_note_code_stops_run(helpers: Any) -> None:
    h = helpers
    u1 = h.make_unit("1")
    with pytest.raises(UnknownNoteCodeError, match="unbekannter_hinweis"):
        inspect_anomalies(
            (NoteRow("unbekannter_hinweis", "Some future reader remark", None),), (u1,)
        )


# --- M3, M4, M6: Malente places.toml and gaps.toml integrity ---


def test_m3_m4_m6_malente_places_and_gaps_honesty() -> None:
    places_path = REPO_ROOT / "instances" / "malente" / "elections" / "places.toml"
    places_text = places_path.read_text(encoding="utf-8")
    assert "2005-2012 street-list" not in places_text
    raw_places = tomllib.loads(places_text)
    for place in raw_places["place"]:
        for period in place["units"]:
            ev_tbl = period["evidence"]
            assert isinstance(ev_tbl, dict) and ev_tbl.get("de") and ev_tbl.get("en")
            is_pre_2012 = (
                period["elections"]["from"] < date(2012, 1, 1)
                if "elections" in period
                else period["election"] in ("bundestagswahl-1983", "bundestagswahl-1987")
            )
            if is_pre_2012:
                ev_en = ev_tbl["en"].lower()
                ev_de = ev_tbl["de"].lower()
                assert "plausible" in ev_en and "not proven" in ev_en and "2012" in ev_en, (
                    f"{place['slug']} pre-2012 English evidence lacks research-note reservation"
                )
                assert "plausibel" in ev_de and "nicht belegt" in ev_de and "2012" in ev_de, (
                    f"{place['slug']} pre-2012 German evidence lacks research-note reservation"
                )

    gaps_path = REPO_ROOT / "instances" / "malente" / "elections" / "gaps.toml"
    gaps_text = gaps_path.read_text(encoding="utf-8")
    assert "angefragt" not in gaps_text.lower()
    assert "requested from" not in gaps_text.lower()
    raw_gaps = tomllib.loads(gaps_text)["gap"]
    assert any(
        g["kind"] == "district_council"
        and g["from"] == date(2003, 3, 2)
        and g["missing"] == "districts"
        for g in raw_gaps
    ), "2003 Kreistag districts gap missing"


# --- M5: Declared unit absent from file & single-election place override ---


def test_m5_declared_unit_absent_from_file_is_refused_and_single_election_override_works(
    helpers: Any,
) -> None:
    h = helpers
    pl = _places(("a", ["1"]), ("centre", ["2", "3"]))
    e = _el(h, "w2021", date(2021, 9, 26), (h.make_unit("1"), h.make_unit("2")))
    with pytest.raises(PlaceAssignmentError) as exc_info:
        resolve_election_places(e, pl)
    msg = str(exc_info.value)
    assert "3" in msg and "centre" in msg and "w2021" in msg

    pl_override = parse_places_config(
        {
            "place": [
                {
                    "slug": "a",
                    "name": "A",
                    "units": [
                        {
                            "elections": {"from": date(2000, 1, 1)},
                            "numbers": ["1"],
                            "evidence": {"de": "Beleg", "en": "e"},
                        }
                    ],
                },
                {
                    "slug": "centre",
                    "name": "Centre",
                    "units": [
                        {
                            "elections": {"from": date(2000, 1, 1)},
                            "numbers": ["2", "3"],
                            "evidence": {"de": "Beleg", "en": "e"},
                        },
                        {
                            "election": "w2021",
                            "numbers": ["2"],
                            "evidence": {
                                "de": "Ausnahme für eine Wahl 2021",
                                "en": "2021 single-election override",
                            },
                            "comparable_with_next": True,
                        },
                    ],
                },
            ]
        },
        Path("places.toml"),
    )
    res = resolve_election_places(e, pl_override)
    centre = next(p for p in res.places if p.place.slug == "centre")
    assert centre.unit_numbers == ("2",)
    assert centre.period.evidence.en == "2021 single-election override"


# --- L1: Exact points over common denominator ---


def test_l1_points_are_exact_on_rational_half_tie() -> None:
    exact = (Fraction(301, 3000) - Fraction(599, 6000)) * 100
    assert exact == Fraction(1, 20)
    assert round_diff_percent(301, 3000, 599, 6000) == 0.1
    assert round_diff_percent(599, 6000, 301, 3000) == -0.1


# --- L2, L3, L4, L7: Second source null-mode, multiple second sources, missing votes, omit checks ---


def test_l2_l7_second_source_and_units_equal_total_omit_uncompared_checks(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    null_tot = h.make_unit(
        "",
        kind="total",
        postal_mode=None,
        entitled=200,
        voters=150,
        invalid=2,
        valid=148,
        votes=((1, 80), (2, 68)),
    )
    second_null = h.make_election("w", units=(null_tot,))
    el_with_null_second = h.make_election(
        "w",
        units=(h.make_unit("1"),),
        printed_totals=(null_tot,),
        second_sources=(second_null,),
    )
    checks = run_election_checks(el_with_null_second, places_config=pl, party_registry=REG)
    by_name = {c.name: c for c in checks}
    assert "units_equal_total" not in by_name
    assert "second_source" in by_name
    assert by_name["second_source"].passed is None
    assert by_name["second_source"].status == "not_compared"
    assert by_name["second_source"].note is not None
    assert by_name["second_source"].note.startswith("not compared:")


@pytest.mark.timeout(30)
def test_l3_every_second_source_is_hashed_opened_and_compared(
    tmp_path: Path,
    helpers: Any,
    empty_catalogue: Path,
    sandbox_worker_without_bwrap: None,
) -> None:
    _ = sandbox_worker_without_bwrap
    h = helpers
    archive = tmp_path / "archive"
    inst = tmp_path / "muni"
    (inst / "elections").mkdir(parents=True)

    header = (
        "Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;Wahlbezirk;Bezirksart;"
        "Wahlberechtigte (A);Wahlberechtigte ohne Sperrvermerk (A1);"
        "Wahlberechtigte mit Sperrvermerk (A2);Wahlberechtigte nach § 25 Abs. 2 BWO (A3);"
        "Wähler (B);Wähler mit Wahlschein (B1);Ungültig;Gültig;CDU;SPD"
    )
    # Without a postal row of its own the postal votes count as given elsewhere,
    # and such a file is not compared.
    postal = "03;1;59;0016;016;900;5;0;0;0;0;20;20;0;20;12;8\n"
    csv_ok = (
        f"Europawahl 2024\n{header}\n"
        f"03;1;59;0016;016;001;0;200;180;20;0;100;0;0;100;60;40\n{postal}"
    )
    csv_bad = (
        f"Europawahl 2024\n{header}\n"
        f"03;1;59;0016;016;001;0;200;180;20;0;100;0;0;100;61;39\n{postal}"
    )
    sha_p = h.write_federal_zip(archive / "p.zip", csv_member="ew24.csv", csv_text=csv_ok)
    sha_s1 = h.write_federal_zip(archive / "s1.zip", csv_member="ew24.csv", csv_text=csv_ok)
    sha_s2 = h.write_federal_zip(archive / "s2.zip", csv_member="ew24.csv", csv_text=csv_bad)

    (inst / "instance.toml").write_text(
        f'[area]\nars = "{h.invented_ars}"\nname = "Musterhausen"\nlevel = "municipality"\n',
        encoding="utf-8",
    )
    (inst / "elections" / "places.toml").write_text(
        '[[place]]\nslug = "a"\nname = "A"\n[[place.units]]\n'
        'elections = { from = 2000-01-01 }\nnumbers = ["1"]\nevidence = { de = "Beleg", en = "e" }\n',
        encoding="utf-8",
    )
    (inst / "elections" / "sources.toml").write_text(
        f"""
[[election]]
slug = "europawahl-2024"
kind = "european"
date = 2024-06-09
round = 1
title = {{ de = "Europawahl 2024", en = "European election 2024" }}

[[election.source]]
id = "p"
format = "federal_zip"
file = "p.zip"
publisher = "Pub"
title = "Primary"
official_url = "https://example.invalid/p.zip"
sha256 = "{sha_p}"
retrieved_on = 2026-12-25
channel = "official"
role = "primary"

[[election.source]]
id = "s1"
format = "federal_zip"
file = "s1.zip"
publisher = "Pub"
title = "Second 1"
official_url = "https://example.invalid/s1.zip"
sha256 = "{sha_s1}"
retrieved_on = 2026-12-25
channel = "official"
role = "second_source"

[[election.source]]
id = "s2"
format = "federal_zip"
file = "s2.zip"
publisher = "Pub"
title = "Second 2"
official_url = "https://example.invalid/s2.zip"
sha256 = "{sha_s2}"
retrieved_on = 2026-12-25
channel = "official"
role = "second_source"
""",
        encoding="utf-8",
    )
    cfg = load_elections_instance(inst, catalogue_dir=empty_catalogue)
    inputs = load_election_inputs_from_archive(cfg, archive)
    assert len(inputs[0].second_sources) == 2
    with pytest.raises(CheckFailureError, match="second_source"):
        run_election_checks(inputs[0], places_config=cfg.places, party_registry=cfg.parties)


def test_l4_missing_votes_are_not_silently_completed(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]), ("b", ["2"]))
    e = _el(
        h,
        "w",
        date(2021, 9, 26),
        (
            h.make_unit("1", voters=None, invalid=None, valid=None, votes=((1, 60), (2, 58))),
            h.make_unit("2", voters=None, invalid=None, valid=None, votes=((1, 50),)),
        ),
    )
    det = get_election(_prep(h, (e,), pl), h.invented_ars, "w")
    spd = next(o for o in det["result"][0]["options"] if o["party_key"] == "spd")
    assert spd["votes"] is None
