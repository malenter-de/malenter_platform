"""End-to-end unit proofs on fakes and shipped-file evidence guard for state-scoped rules."""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import sys
import tomllib
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pytest

from malenter.freeze import format_iso_utc
from malenter.instance import load_instance
from malenter.load import LoadError
from wahlen.db_read import freeze_from_db
from wahlen.freeze import freeze_instance
from wahlen.load import load_election_file
from wahlen.parties import PartyMappingError
from wahlen.release import release

pytestmark = pytest.mark.unit

_DATA_DIR = Path(__file__).resolve().parents[2] / "src" / "wahlen" / "data"


def _load_mod(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


_FIX = _load_mod(
    "_wahlen_state_rules_fixture", Path(__file__).resolve().parents[1] / "state_rules_fixture.py"
)
_FAKE_REL = _load_mod(
    "_wahlen_state_rules_fake_rel",
    Path(__file__).resolve().parents[1] / "fake_wahlen_release_db.py",
)
FakeWahlenReleaseConn = _FAKE_REL.FakeWahlenReleaseConn


def _run_load_release_and_freeze(
    bundle: Any,
    tmp_path: Path,
    empty_catalogue: Path,
) -> tuple[Path, Path]:
    """Load both workbooks into FakeWahlenReleaseConn, release, freeze, and assert byte identity."""
    conn = FakeWahlenReleaseConn()
    conn.register_dataset("wahlen", "CC-BY-4.0")
    for fpath in (bundle.file_1994, bundle.file_1998):
        res = load_election_file(
            conn,
            instance_dir=bundle.instance_dir,
            source_id="wahlen_landesamt",
            file_path=fpath,
            fetched_at="2026-12-25",
            catalogue_dir=empty_catalogue,
        )
        assert res.action == "inserted"

    reloaded = load_election_file(
        conn,
        instance_dir=bundle.instance_dir,
        source_id="wahlen_landesamt",
        file_path=bundle.file_1994,
        fetched_at="2026-12-25",
        catalogue_dir=empty_catalogue,
    )
    assert reloaded.action == "unchanged"

    inst = load_instance(bundle.instance_dir)
    rel = release(
        conn,
        inst,
        released_by="unit-test",
        out_dir=tmp_path / "releases",
        released_at=datetime(2026, 12, 26, 9, 0, 0, tzinfo=UTC),
        catalogue_dir=empty_catalogue,
    )
    assert rel.out_dir is not None
    rel_api = rel.out_dir / "api"

    direct_api = tmp_path / "direct_freeze"
    written = freeze_instance(
        bundle.instance_dir,
        bundle.archive_dir,
        direct_api,
        release_label=rel.label,
        released_at=format_iso_utc(rel.released_at),
        catalogue_dir=empty_catalogue,
    )
    rel_files = sorted(p.relative_to(rel_api) for p in rel_api.rglob("*.json"))
    direct_files = sorted(p.relative_to(direct_api) for p in written)
    assert rel_files == direct_files
    for rel_path in rel_files:
        assert (rel_api / rel_path).read_bytes() == (direct_api / rel_path).read_bytes()

    db_api = tmp_path / "db_freeze"
    db_written = freeze_from_db(
        conn,
        bundle.instance_dir,
        db_api,
        release_label=rel.label,
        released_at=format_iso_utc(rel.released_at),
        catalogue_dir=empty_catalogue,
    )
    db_files = sorted(p.relative_to(db_api) for p in db_written)
    assert db_files == direct_files
    for rel_path in db_files:
        assert (db_api / rel_path).read_bytes() == (direct_api / rel_path).read_bytes()
    return rel_api, direct_api


def test_other_state_gruene_liste_stops_without_rule_on_load_and_freeze(
    tmp_path: Path,
    empty_catalogue: Path,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """An invented state-03 municipality with 'Grüne Liste' fails with the state-scoped hint."""
    _ = sandbox_worker_if_no_bwrap
    bundle = _FIX.build_state_rules_municipality(tmp_path, include_party_rule=False)
    conn = FakeWahlenReleaseConn()

    with pytest.raises(LoadError) as load_exc:
        load_election_file(
            conn,
            instance_dir=bundle.instance_dir,
            source_id="wahlen_landesamt",
            file_path=bundle.file_1994,
            fetched_at="2026-12-25",
            catalogue_dir=empty_catalogue,
        )
    assert isinstance(load_exc.value.__cause__, PartyMappingError)
    msg = str(load_exc.value)
    assert "Grüne Liste" in msg
    assert "01" in msg
    assert "03" in msg
    assert "parties.toml" in msg

    with pytest.raises(PartyMappingError) as freeze_exc:
        freeze_instance(
            bundle.instance_dir,
            bundle.archive_dir,
            tmp_path / "out",
            release_label="test-1",
            released_at="2026-12-26T09:00:00Z",
            catalogue_dir=empty_catalogue,
        )
    assert "Grüne Liste" in str(freeze_exc.value)
    assert "01" in str(freeze_exc.value)
    assert "parties.toml" in str(freeze_exc.value)


def test_other_state_own_party_rule_and_unjoined_ballot_break_through_load_freeze_release(
    tmp_path: Path,
    empty_catalogue: Path,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """With its own party rule and no continuation rule, 'Grüne Liste' maps locally and ballot breaks."""
    _ = sandbox_worker_if_no_bwrap
    bundle = _FIX.build_state_rules_municipality(
        tmp_path, include_party_rule=True, include_continuation_rule=False
    )
    rel_api, _ = _run_load_release_and_freeze(bundle, tmp_path, empty_catalogue)

    base = rel_api / "v1" / "elections" / _FIX.ARS
    e94 = json.loads((base / "elections" / "landtagswahl-1994.json").read_text("utf-8"))
    e98 = json.loads((base / "elections" / "landtagswahl-1998.json").read_text("utf-8"))
    hist = json.loads((base / "history" / "state.json").read_text("utf-8"))
    place = json.loads((base / "places" / "heidestadt-mitte.json").read_text("utf-8"))

    # "Grüne Liste" mapped to the municipality's own party, never SH's grl.
    keys_94 = {o["party_key"] for o in e94["result"][0]["options"]}
    assert _FIX.LOCAL_PARTY_KEY in keys_94
    assert "grl" not in keys_94

    # Ballot change without continuation rule shows as an unjoined break with reader sentence.
    assert {s["contest"] for s in hist["series"]} == {"single", "second_vote", "first_vote"}
    assert "notes" in hist and len(hist["notes"]) == 1
    break_note = hist["notes"][0]
    assert "1994" in break_note["de"] and "1998" in break_note["de"]
    assert "nicht miteinander verglichen" in break_note["de"]
    assert "not compared" in break_note["en"]

    assert {**break_note, "kind": "reading"} in e94["notes"]
    assert {**break_note, "kind": "reading"} in e98["notes"]
    sec98 = next(c for c in e98["result"] if c["kind"] == "second_vote")
    assert sec98["options"][0]["comparison"]["with"] is None
    assert sec98["options"][0]["comparison"]["reason"] == break_note
    assert sec98["findings"]["change_state"] == "not_compared"
    assert sec98["findings"]["change_reason"] == break_note

    glh_sec_hist = next(
        s
        for s in hist["series"]
        if s["party"]["key"] == _FIX.LOCAL_PARTY_KEY and s["contest"] == "second_vote"
    )
    assert glh_sec_hist["points"][0]["comparison"]["with"] is None
    assert glh_sec_hist["points"][0]["comparison"]["reason"] == break_note

    st_place = next(k for k in place["kinds"] if k["kind"] == "state")
    assert {s["contest"] for s in st_place["series"]} == {"single", "second_vote", "first_vote"}
    assert break_note in st_place["notes"]
    glh_sec_place = next(
        s
        for s in st_place["series"]
        if s["party"]["key"] == _FIX.LOCAL_PARTY_KEY and s["contest"] == "second_vote"
    )
    assert glh_sec_place["points"][0]["comparison"]["reason"] == break_note


def test_other_state_own_continuation_rule_joins_series_through_load_freeze_release(
    tmp_path: Path,
    empty_catalogue: Path,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """With its own election_kinds.toml rule, load/freeze/release join single into second_vote."""
    _ = sandbox_worker_if_no_bwrap
    bundle = _FIX.build_state_rules_municipality(
        tmp_path, include_party_rule=True, include_continuation_rule=True
    )
    rel_api, _ = _run_load_release_and_freeze(bundle, tmp_path, empty_catalogue)

    base = rel_api / "v1" / "elections" / _FIX.ARS
    e98 = json.loads((base / "elections" / "landtagswahl-1998.json").read_text("utf-8"))
    hist = json.loads((base / "history" / "state.json").read_text("utf-8"))
    place = json.loads((base / "places" / "heidestadt-mitte.json").read_text("utf-8"))

    assert {s["contest"] for s in hist["series"]} == {"second_vote", "first_vote"}
    glh_series = next(
        s
        for s in hist["series"]
        if s["party"]["key"] == _FIX.LOCAL_PARTY_KEY and s["contest"] == "second_vote"
    )
    assert [p["election"] for p in glh_series["points"]] == [
        "landtagswahl-1994",
        "landtagswahl-1998",
    ]
    assert [p.get("source_contest") for p in glh_series["points"]] == ["single", None]
    assert glh_series["points"][1]["joined"] is True
    assert glh_series["points"][1]["comparison"]["with"] == "landtagswahl-1994"
    assert glh_series["points"][1]["comparison"]["votes"] == 15  # 75 - 60
    assert glh_series["points"][1]["comparison"]["points"] == 5.0  # 25.0% - 20.0%

    sec98 = next(c for c in e98["result"] if c["kind"] == "second_vote")
    glh98 = next(o for o in sec98["options"] if o["party_key"] == _FIX.LOCAL_PARTY_KEY)
    assert glh98["comparison"]["with"] == "landtagswahl-1994"
    assert glh98["comparison"]["votes"] == 15

    st_place = next(k for k in place["kinds"] if k["kind"] == "state")
    assert {s["contest"] for s in st_place["series"]} == {"second_vote", "first_vote"}


def _norm_token(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _catalogue_evidence_markers(
    data_dir: Path,
) -> tuple[set[str], dict[str, set[str]]]:
    """Derive country vs per-state evidence markers dynamically from reference_areas & catalogue."""
    ref_raw = tomllib.loads((data_dir / "reference_areas.toml").read_text("utf-8"))
    state_markers: dict[str, set[str]] = {}
    for st in ref_raw.get("states", ()):
        prefix = str(st["prefix"])
        names = st.get("name", {})
        tokens = {_norm_token(str(v)) for v in names.values() if str(v).strip()}
        state_markers[prefix] = {t for t in tokens if len(t) >= 4}

    cat_dir = data_dir / "catalogue"
    country_markers: set[str] = set()
    for p in sorted((cat_dir / "country").glob("elections_*.toml")):
        raw = tomllib.loads(p.read_text("utf-8"))
        for el in raw.get("election", ()):
            for src in el.get("source", ()):
                for key in ("publisher",):
                    val = src.get(key)
                    if val:
                        country_markers.add(_norm_token(str(val)))
                        for word in _norm_token(str(val)).split():
                            if len(word) >= 8:
                                country_markers.add(word)
                if src.get("official_url"):
                    host = urlparse(str(src["official_url"])).netloc.removeprefix("www.")
                    if host:
                        country_markers.add(_norm_token(host))
                for key in ("file", "member"):
                    if src.get(key):
                        name = Path(str(src[key])).name
                        country_markers.add(_norm_token(name))
                        country_markers.add(_norm_token(Path(name).stem))

    raw_state_hosts: dict[str, set[str]] = {}
    states_dir = cat_dir / "states"
    if states_dir.is_dir():
        for st_dir in sorted(states_dir.iterdir()):
            if not st_dir.is_dir():
                continue
            prefix = st_dir.name
            markers = state_markers.setdefault(prefix, set())
            hosts: set[str] = set()
            for p in sorted(st_dir.glob("elections_*.toml")):
                raw = tomllib.loads(p.read_text("utf-8"))
                for el in raw.get("election", ()):
                    for src in el.get("source", ()):
                        if src.get("publisher"):
                            markers.add(_norm_token(str(src["publisher"])))
                        if src.get("official_url"):
                            host = urlparse(str(src["official_url"])).netloc.removeprefix("www.")
                            if host:
                                hosts.add(_norm_token(host))
                        for key in ("file", "member"):
                            if src.get(key):
                                name = Path(str(src[key])).name
                                markers.add(_norm_token(name))
                                markers.add(_norm_token(Path(name).stem))
            raw_state_hosts[prefix] = hosts

    # Hosts used by a single state directory only belong to that state (exclude shared mirrors).
    for prefix, hosts in raw_state_hosts.items():
        for h in hosts:
            if h not in country_markers and h not in {"github com", "statistischebibliothek de"}:
                state_markers[prefix].add(h)

    return country_markers, state_markers


def check_shipped_rule_evidence(
    rules: list[Mapping[str, Any]],
    *,
    known_states: set[str],
    country_markers: set[str],
    state_markers: Mapping[str, set[str]],
) -> list[str]:
    """Return violations for unscoped rules without nationwide evidence or mismatched single-state rules."""
    errors: list[str] = []
    for idx, rule in enumerate(rules):
        ev = str(rule.get("evidence", "")).strip()
        desc = (
            f"alias_rules[{idx}] ({rule.get('label')!r})"
            if "label" in rule
            else f"contest_continuation[{idx}] ({rule.get('election_kind')!r})"
        )
        if not ev:
            errors.append(f"{desc}: missing evidence")
            continue
        norm_ev = _norm_token(ev)
        has_country = any(m in norm_ev for m in country_markers)
        # Match longer catalogue publisher/file markers first so a multi-state publisher name
        # owned by one state catalogue (e.g. "Statistisches Amt für Hamburg und Schleswig-Holstein")
        # does not double-count bare state names embedded inside it.
        residual_ev = norm_ev
        matched_set: set[str] = set()
        for st, markers in state_markers.items():
            long_hits = [m for m in markers if " " in m and m in norm_ev]
            if long_hits:
                matched_set.add(st)
                for hit in long_hits:
                    residual_ev = residual_ev.replace(hit, " ")
        for st, markers in state_markers.items():
            if any(m in residual_ev for m in markers if " " not in m):
                matched_set.add(st)
        matched_states = sorted(matched_set)
        declared = rule.get("states")
        if declared is not None:
            unknown = [s for s in declared if s not in known_states]
            if unknown:
                errors.append(f"{desc}: unknown state key(s) {unknown}")
        if not has_country and declared is None:
            errors.append(
                f"{desc}: unscoped rule has no nationwide evidence (matched_states={matched_states})"
            )
        elif not has_country and len(matched_states) == 1:
            only_state = matched_states[0]
            if not declared or only_state not in declared:
                errors.append(
                    f"{desc}: evidence cites only state {only_state!r} files/publishers "
                    f"but states={declared!r}"
                )
    return errors


def _state_naming_tokens(data_dir: Path) -> tuple[set[str], set[str]]:
    """Derive full state names and uppercase hyphen-split initials from ``reference_areas.toml``."""
    ref_raw = tomllib.loads((data_dir / "reference_areas.toml").read_text("utf-8"))
    full_names: set[str] = set()
    upper_initials: set[str] = set()
    for st in ref_raw.get("states", ()):
        names = st.get("name", {})
        for v in names.values():
            norm = _norm_token(str(v))
            if len(norm) >= 4:
                full_names.add(norm)
        de_name = str(names.get("de", "")).strip()
        parts = [p for p in re.split(r"[\s-]+", de_name) if p]
        if len(parts) >= 2:
            upper_initials.add("".join(p[0].upper() for p in parts))
            upper_initials.add("-".join(p[0].upper() for p in parts))
    return full_names, upper_initials


def check_shipped_party_aliases(
    parties: list[Mapping[str, Any]],
    alias_rules: list[Mapping[str, Any]],
    *,
    country_markers: set[str],
    full_state_names: set[str],
    upper_state_initials: set[str],
) -> list[str]:
    """Return violations for plain party aliases lacking nationwide evidence without ``states``."""
    scoped_keys = {str(r["key"]) for r in alias_rules if r.get("states") is not None}
    errors: list[str] = []
    for party in parties:
        ev = str(party.get("evidence", "")).strip()
        norm_ev = _norm_token(ev)
        if ev and any(m in norm_ev for m in country_markers):
            continue
        key = str(party["key"])
        full_name = str(party.get("name", ""))
        raw_aliases = party.get("aliases")
        aliases = [party["short_name"]] if raw_aliases is None else list(raw_aliases)
        for alias in aliases:
            alias_str = str(alias)
            if alias_str == full_name and key in scoped_keys:
                continue
            norm_alias = _norm_token(alias_str)
            if any(name in norm_alias for name in full_state_names):
                continue
            if any(
                re.search(rf"{re.escape(t)}(?![^\W_])", alias_str) for t in upper_state_initials
            ):
                continue
            reason = "evidence missing" if not ev else "evidence cites no nationwide file"
            errors.append(
                f"parties[{key!r}] plain alias {alias_str!r}: {reason} "
                f"and label does not name a state; move to [[alias_rules]] with states or cite "
                "a nationwide file"
            )
    return errors


def validate_shipped_data_dir(data_dir: Path) -> list[str]:
    """Run shipped-data state-scoping checks over ``data_dir`` and return any violations."""
    country_markers, state_markers = _catalogue_evidence_markers(data_dir)
    known_states = set(state_markers)
    full_state_names, upper_state_initials = _state_naming_tokens(data_dir)

    parties_raw = tomllib.loads((data_dir / "national_parties.toml").read_text("utf-8"))
    kinds_raw = tomllib.loads((data_dir / "election_kinds.toml").read_text("utf-8"))

    alias_rules = list(parties_raw.get("alias_rules", ()))
    cont_rules = list(kinds_raw.get("contest_continuation", ()))
    assert alias_rules, "expected shipped [[alias_rules]]"
    assert cont_rules, "expected shipped [[contest_continuation]]"

    violations = check_shipped_rule_evidence(
        alias_rules + cont_rules,
        known_states=known_states,
        country_markers=country_markers,
        state_markers=state_markers,
    )
    violations.extend(
        check_shipped_party_aliases(
            list(parties_raw.get("parties", ())),
            alias_rules,
            country_markers=country_markers,
            full_state_names=full_state_names,
            upper_state_initials=upper_state_initials,
        )
    )
    flat_aliases = {
        str(a).strip().casefold()
        for p in parties_raw.get("parties", ())
        for a in ([p["short_name"]] if p.get("aliases") is None else list(p.get("aliases", ())))
    }
    leaked = [
        r["label"]
        for r in alias_rules
        if r.get("states") is not None and str(r["label"]).strip().casefold() in flat_aliases
    ]
    if leaked:
        violations.append(f"state-scoped alias_rules label(s) also in flat aliases: {leaked}")
    return violations


def test_shipped_rules_with_single_state_evidence_carry_states() -> None:
    """Every shipped rule and plain alias with single-state evidence must be scoped by state."""
    violations = validate_shipped_data_dir(_DATA_DIR)
    assert violations == [], "\n".join(violations)


def test_shipped_file_check_rejects_new_party_with_single_state_plain_alias(
    tmp_path: Path,
) -> None:
    """Adding a party with a generic plain alias backed only by one state's file must fail."""
    copy_dir = tmp_path / "data"
    shutil.copytree(_DATA_DIR, copy_dir)
    np_path = copy_dir / "national_parties.toml"
    orig = np_path.read_text("utf-8")
    injected = orig.replace(
        "\nparties = [\n",
        "\nparties = [\n"
        '  { key = "bunte", short_name = "BL", name = "Bunte Liste SH", kind = "party", '
        'aliases = ["Bunte Liste"], '
        "evidence = \"Printed as 'Bunte Liste' in SH 1983 state election (B_VII_2_5_1983.pdf, p. 4).\" },\n",
        1,
    )
    assert injected != orig
    np_path.write_text(injected, encoding="utf-8")
    violations = validate_shipped_data_dir(copy_dir)
    assert any("bunte" in v or "Bunte Liste" in v for v in violations), violations


def test_shipped_file_check_rejects_party_without_evidence_or_without_aliases(
    tmp_path: Path,
) -> None:
    """A party with no evidence, or omitting ``aliases`` (defaulting to ``short_name``), must fail."""
    cases = [
        (
            "bunte-no-ev",
            '  { key = "bunte-no-ev", short_name = "BNE", name = "Bunte Liste", '
            'kind = "party", aliases = ["Bunte Liste"] },\n',
        ),
        (
            "bunte-implicit-alias",
            '  { key = "bunte-implicit-alias", short_name = "Bunte", name = "Bunte SH", '
            'kind = "party", evidence = "Printed in SH 1983 (B_VII_2_5_1983.pdf, p. 4)." },\n',
        ),
        (
            # Starts with the initials of a state without naming it.
            "sap-initials",
            '  { key = "sap-initials", short_name = "SAP", name = "Soziale Arbeiterpartei", '
            'kind = "party", aliases = ["SAP"], '
            'evidence = "Printed in SH 1983 (B_VII_2_5_1983.pdf, p. 4)." },\n',
        ),
    ]
    for expected_key, line in cases:
        copy_dir = tmp_path / expected_key
        shutil.copytree(_DATA_DIR, copy_dir)
        np_path = copy_dir / "national_parties.toml"
        orig = np_path.read_text("utf-8")
        np_path.write_text(orig.replace("\nparties = [\n", f"\nparties = [\n{line}", 1), "utf-8")
        violations = validate_shipped_data_dir(copy_dir)
        assert any(expected_key in v for v in violations), (expected_key, violations)


def test_shipped_rule_evidence_guard_rejects_stripping_states_from_every_shipped_scoped_rule() -> (
    None
):
    """Stripping ``states`` from any shipped scoped rule, or citing unknown files, must fail."""
    country_markers, state_markers = _catalogue_evidence_markers(_DATA_DIR)
    known_states = set(state_markers)

    parties_raw = tomllib.loads((_DATA_DIR / "national_parties.toml").read_text("utf-8"))
    kinds_raw = tomllib.loads((_DATA_DIR / "election_kinds.toml").read_text("utf-8"))
    scoped_rules = [
        r
        for r in (*parties_raw.get("alias_rules", ()), *kinds_raw.get("contest_continuation", ()))
        if r.get("states") is not None
    ]
    assert len(scoped_rules) >= 15

    for rule in scoped_rules:
        stripped = {k: v for k, v in rule.items() if k != "states"}
        violations = check_shipped_rule_evidence(
            [stripped],
            known_states=known_states,
            country_markers=country_markers,
            state_markers=state_markers,
        )
        assert len(violations) == 1, f"expected violation when stripping states from {rule!r}"

    # An unscoped rule whose evidence cites neither nationwide nor known state files must also fail.
    unknown_ev = check_shipped_rule_evidence(
        [
            {
                "label": "Musterliste",
                "key": "musterliste",
                "evidence": "Printed in uncatalogued_local_report_1999.pdf.",
            }
        ],
        known_states=known_states,
        country_markers=country_markers,
        state_markers=state_markers,
    )
    assert len(unknown_ev) == 1
