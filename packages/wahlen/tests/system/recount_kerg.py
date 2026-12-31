"""Independent recount of Bundeswahlleiterin ``*_kerg.csv`` row 999 tables.

Reads ``btw_kerg.zip`` / ``ew_kerg.zip`` directly with stdlib ``zipfile`` and
``csv`` — imports nothing from the project. Used by ``recount.py`` both when a
``*_kerg.csv`` table supplies an election's Germany reference and when it
cross-checks a polling-district sum via ``reference_official_total``.
"""

from __future__ import annotations

import csv
import hashlib
import io
import zipfile
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any

import recount_references as ref_recount
import recount_sources as src

_ENCODINGS = ("utf-8-sig", "utf-8", "cp1252", "iso-8859-1", "cp850", "cp437")
_SUB_MARKERS = frozenset({"Erststimmen", "Zweitstimmen", "Endgültig", "Vorperiode"})
_GROUP_LABELS = frozenset({"übrige", "uebrige", "sonstige", "andere", "einzelbewerber"})


def _decode_kerg(raw: bytes, member: str) -> str:
    for enc in _ENCODINGS:
        try:
            text = raw.decode(enc, errors="strict")
        except UnicodeDecodeError:
            continue
        if any(0x80 <= ord(ch) <= 0x9F or ch == "\ufffd" for ch in text):
            continue
        for line in text.splitlines()[:20]:
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            if (
                ("Wähler" in line or "Wählende" in line)
                and ("Ungültige" in line or "Ungültig" in line)
                and ("Gültige" in line or "Gültig" in line)
            ):
                return text
            break
    raise ValueError(f"{member}: could not decode kerg CSV header umlauts")


def read_kerg_row999(
    zip_path: Path,
    member: str,
    area_key: str = "999",
) -> dict[str, dict[str, src.Figures]]:
    """Read row ``area_key`` (default ``'999'``) from one ``*_kerg.csv`` member."""
    with zipfile.ZipFile(zip_path) as zf:
        text = _decode_kerg(zf.read(member), member)
    rows = [
        r
        for r in csv.reader(io.StringIO(text, newline=""), delimiter=";")
        if any(c.strip() for c in r)
    ]
    idx = 0
    while idx < len(rows) and rows[idx][0].strip().startswith("#"):
        idx += 1
    h1 = rows[idx]
    idx += 1
    h2: list[str] | None = None
    if idx < len(rows) and any(c.strip() in _SUB_MARKERS for c in rows[idx]):
        h2 = rows[idx]
        idx += 1
    width = max(len(h1), len(h2) if h2 is not None else 0)
    while width > 0 and not (
        (width - 1 < len(h1) and h1[width - 1].strip())
        or (h2 is not None and width - 1 < len(h2) and h2[width - 1].strip())
    ):
        width -= 1

    key_col = next(
        i for i in range(width) if h1[i].strip() in ("Nr", "Nr.", "Wahlkreis", "Kreis-Nr.")
    )
    matched = [r for r in rows[idx:] if key_col < len(r) and r[key_col].strip() == area_key]
    if len(matched) != 1:
        raise ValueError(f"{member}: expected 1 row for area_key={area_key!r}, got {len(matched)}")
    row = matched[0]

    def _cell(col: int) -> str:
        return row[col].strip() if col < len(row) else ""

    def _sub(col: int) -> str:
        return h2[col].strip() if h2 is not None and col < len(h2) else ""

    def _kind(sub: str) -> str:
        if sub == "Erststimmen":
            return "first_vote"
        if sub == "Zweitstimmen":
            return "second_vote"
        return "single"

    entitled_val: int | None = None
    voters_val: int | None = None
    contests: dict[str, src.Figures] = {}
    in_options = False
    for col in range(width):
        top = h1[col].strip() if col < len(h1) else ""
        sub = _sub(col)
        if sub == "Vorperiode":
            continue
        if not in_options:
            if top in (
                "",
                "Nr",
                "Nr.",
                "Wahlkreis",
                "Kreis-Nr.",
                "Gebiet",
                "Text",
                "Name",
                "Land",
                "gehört zu",
                "gehört",
            ):
                continue
            if top == "Wahlberechtigte":
                entitled_val = int(_cell(col))
                continue
            if top in ("Wähler", "Wählende"):
                voters_val = int(_cell(col))
                continue
            if top in ("Ungültige", "Ungültig"):
                ck = _kind(sub)
                contests.setdefault(ck, src.Figures()).turnout["invalid"] = int(_cell(col))
                continue
            if top in ("Gültige", "Gültig"):
                ck = _kind(sub)
                contests.setdefault(ck, src.Figures()).turnout["valid"] = int(_cell(col))
                continue
            in_options = True
        raw_v = _cell(col)
        if not raw_v or raw_v in ("-", "–", "—"):
            continue
        ck = _kind(sub)
        contests.setdefault(ck, src.Figures()).votes[top] = int(raw_v)

    assert entitled_val is not None and voters_val is not None
    for fig in contests.values():
        fig.turnout["entitled"] = entitled_val
        fig.turnout["voters"] = voters_val
    return {"all": contests}


def _kerg_contest_map(
    fig: src.Figures,
    *,
    election_kind: str,
    election_date: date,
    aliases: Mapping[str, list[tuple[str, tuple[str, ...] | None, str]]],
    alias_rules: Mapping[str, list[tuple[str, date | None, date | None]]],
) -> tuple[dict[str, int], int]:
    by_party: dict[str, int] = {}
    indep = 0
    for col, votes in fig.votes.items():
        if col.casefold() in _GROUP_LABELS:
            indep += votes
            continue
        pkey = ref_recount._lookup_alias(
            aliases, col, election_kind, election_date=election_date, alias_rules=alias_rules
        )
        if pkey is None:
            indep += votes
        else:
            by_party[pkey] = by_party.get(pkey, 0) + votes
    return by_party, indep


def _compare_kerg_official_check(
    tally: Any,
    answer: dict[str, Any],
    kerg_totals: Mapping[str, Mapping[str, src.Figures]],
    *,
    aliases: Mapping[str, list[tuple[str, tuple[str, ...] | None, str]]],
    alliances: Mapping[str, tuple[str, tuple[str, ...], tuple[str, ...]]],
    alias_rules: Mapping[str, list[tuple[str, date | None, date | None]]],
) -> None:
    ref_chk = next(
        (c for c in answer.get("checks", ()) if c["name"] == "reference_official_total"), None
    )
    if ref_chk is None:
        tally.differences.append(f"{tally.slug}: missing reference_official_total check")
        return
    el_kind = answer["election"]["kind"]
    el_date = date.fromisoformat(answer["election"]["date"])
    kerg_all = kerg_totals["all"]
    ref_obj = next(
        (r for r in answer.get("references", ()) if r["area"]["level"] == "country"), None
    )
    if ref_obj is None:
        tally.differences.append(f"{tally.slug}: missing country reference for kerg check")
        return

    observed_diffs: list[tuple[str, int, int]] = []
    for contest in ref_obj["result"]:
        if contest["turnout"]["basis"] != "all":
            continue
        ck = contest["kind"]
        kfig = kerg_all.get(ck)
        if kfig is None:
            tally.differences.append(f"{tally.slug} kerg check {ck}: missing in kerg row 999")
            continue
        for fname in ("entitled", "voters", "invalid", "valid"):
            got = contest["turnout"][fname]
            want = kfig.turnout[fname]
            tally.municipality += 1
            if got != want:
                observed_diffs.append((fname, got, want))

        want_by_party, want_indep = _kerg_contest_map(
            kfig,
            election_kind=el_kind,
            election_date=el_date,
            aliases=aliases,
            alias_rules=alias_rules,
        )
        got_by_party: dict[str, int] = {}
        got_indep = 0
        for opt in contest["options"]:
            v = opt["votes"] or 0
            key = opt["party_key"] or opt["alliance_key"]
            if key is None:
                got_indep += v
            else:
                got_by_party[key] = got_by_party.get(key, 0) + v
        for ak, (_, members, _) in alliances.items():
            if ak in got_by_party and ak not in want_by_party:
                m_sum = sum(want_by_party.pop(m, 0) for m in members)
                if m_sum:
                    want_by_party[ak] = m_sum
        for pkey in sorted(set(got_by_party) | set(want_by_party)):
            got_v = got_by_party.get(pkey, 0)
            want_v = want_by_party.get(pkey, 0)
            tally.municipality += 1
            if got_v != want_v:
                observed_diffs.append((f"party {pkey}", got_v, want_v))
        tally.municipality += 1
        if got_indep != want_indep:
            observed_diffs.append(("independent", got_indep, want_indep))

    if not observed_diffs:
        tally.same("reference_official_total passed", ref_chk["passed"], True)
        return
    tally.same("reference_official_total passed", ref_chk["passed"], False)
    note = ref_chk.get("note") or ""
    for label, got_v, want_v in observed_diffs:
        expected_fragment = f"{label}: got {got_v}, official {want_v} (diff {got_v - want_v:+d})"
        if expected_fragment not in note:
            tally.differences.append(
                f"{tally.slug} reference_official_total note missing {expected_fragment!r}"
            )


def recount_kerg_sources(
    tally: Any,
    answer: dict[str, Any],
    election: Mapping[str, Any],
    archives: Mapping[str, Path],
    *,
    aliases: Mapping[str, list[tuple[str, tuple[str, ...] | None, str]]],
    alliances: Mapping[str, tuple[str, tuple[str, ...], tuple[str, ...]]],
    alias_rules: Mapping[str, list[tuple[str, date | None, date | None]]],
) -> None:
    """Recount every ``federal_kerg_zip`` reference source declared on ``election``."""
    ref_source_ids = {r["source_id"] for r in answer.get("references", ())}
    for entry in election["source"]:
        if entry.get("role") != "reference" or entry.get("format") != "federal_kerg_zip":
            continue
        root = archives[entry.get("archive", "default")]
        path = root / entry["file"]
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != entry["sha256"]:
            raise ValueError(f"{path}: SHA-256 {digest} is not the declared {entry['sha256']}")
        totals = read_kerg_row999(path, entry["member"], entry.get("area_key", "999"))
        if entry["id"] in ref_source_ids:
            ref_recount._compare_reference_totals(
                tally,
                answer,
                totals,
                aliases=aliases,
                alliances=alliances,
                alias_rules=alias_rules,
            )
        else:
            _compare_kerg_official_check(
                tally,
                answer,
                totals,
                aliases=aliases,
                alliances=alliances,
                alias_rules=alias_rules,
            )
