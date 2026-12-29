"""Generic reference-area registry, models and official-totals loader.

Loads reference-area definitions (``data/reference_areas.toml``) and published
official final totals (``data/official_national_totals.toml``) from package
data. Knows no municipality, state, year, or party in code.
"""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from functools import cache
from pathlib import Path
from typing import Any, Literal, cast

from election_files import (
    AreaTotals,
    AreaTotalsBasis,
    ContestKind,
    ElectionKind,
    OptionKind,
    ResultStatus,
)
from election_files.reading import CONTEST_KINDS, ELECTION_KINDS
from malenter.instance import field_error, require_non_empty_str
from wahlen.model import (
    Basis,
    BilingualText,
    NoteRow,
    OptionRow,
    ReadingContradictionError,
)
from wahlen.parties import PartyAlliance, PartyMappingError, PartyRegistry

ReferenceAreaLevel = Literal["country", "state"]
ReferenceRuleLevel = Literal["country", "state", "none"]

_DATA_DIR = Path(__file__).resolve().parent / "data"
_REFERENCE_AREAS_PATH = _DATA_DIR / "reference_areas.toml"
_OFFICIAL_TOTALS_PATH = _DATA_DIR / "official_national_totals.toml"


@dataclass(frozen=True)
class ReferenceAreaDef:
    """One larger reference area (country or state) with official key and bilingual name."""

    level: ReferenceAreaLevel
    key: str
    name: BilingualText
    prefix: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialise to the OpenAPI ``ReferenceArea`` schema."""
        return {
            "level": self.level,
            "key": self.key,
            "name": self.name.to_dict(),
        }


@dataclass(frozen=True)
class ElectionKindReferenceRule:
    """Mapping from one election kind to its reference area level (or none + reason)."""

    level: ReferenceRuleLevel
    reason: BilingualText | None = None
    pending_reason: BilingualText | None = None


@dataclass(frozen=True)
class ReferenceScopeNote:
    """Historical scope or electoral-rule note for one reference area and period."""

    area_key: str
    election_kind: ElectionKind
    from_date: date | None
    to_date: date | None
    note: BilingualText

    def matches(self, area_key: str, election_kind: ElectionKind, election_date: date) -> bool:
        """Return whether this note applies to ``(area_key, election_kind, election_date)``."""
        if self.area_key != area_key or self.election_kind != election_kind:
            return False
        if self.from_date is not None and election_date < self.from_date:
            return False
        return self.to_date is None or election_date <= self.to_date


@dataclass(frozen=True)
class ReferenceRegistry:
    """Package-level mapping from election kinds and municipality keys to reference areas."""

    country: ReferenceAreaDef
    states_by_prefix: Mapping[str, ReferenceAreaDef]
    rules_by_kind: Mapping[ElectionKind, ElectionKindReferenceRule]
    scope_notes: tuple[ReferenceScopeNote, ...] = ()

    def scope_notes_for(
        self,
        area_key: str,
        election_kind: ElectionKind,
        election_date: date,
    ) -> tuple[BilingualText, ...]:
        """Return matching historical scope notes for ``(area_key, election_kind, election_date)``."""
        return tuple(
            entry.note
            for entry in self.scope_notes
            if entry.matches(area_key, election_kind, election_date)
        )

    def state_for_municipality(self, ars: str) -> ReferenceAreaDef | None:
        """Derive the federal state from a municipality's official key."""
        clean = ars.strip()
        if len(clean) < 2:
            return None
        return self.states_by_prefix.get(clean[:2])

    def expected_for(
        self,
        kind: ElectionKind,
        municipality_ars: str,
    ) -> tuple[ReferenceAreaDef | None, BilingualText | None]:
        """Return ``(area, reason_when_absent)`` for ``kind`` and ``municipality_ars``."""
        rule = self.rules_by_kind.get(kind)
        if rule is None:
            return None, None
        if rule.level == "country":
            return self.country, None
        if rule.level == "state":
            state = self.state_for_municipality(municipality_ars)
            return state, rule.pending_reason
        return None, rule.reason


@dataclass(frozen=True)
class OfficialExpectedTotal:
    """Published official final overall result for cross-checking a reference total."""

    area_key: str
    election_kind: ElectionKind
    year: int
    contest_kind: ContestKind
    official_url: str
    entitled: int
    voters: int
    invalid: int
    valid: int
    votes_by_party: Mapping[str, int]


@dataclass(frozen=True)
class ReferenceOptionInput:
    """Raw option total as printed in the source file for one contest and basis."""

    option_position: int
    printed_name: str
    printed_short: str | None
    option_kind: OptionKind
    votes: int | None


@dataclass(frozen=True)
class ReferenceBasisInput:
    """Raw counts for one contest and counting basis inside a reference area."""

    basis: AreaTotalsBasis
    districts: int
    entitled: int | None
    entitled_with_card: int | None
    voters: int | None
    voters_with_card: int | None
    invalid: int | None
    valid: int | None
    options: tuple[ReferenceOptionInput, ...]


@dataclass(frozen=True)
class ReferenceContestInput:
    """Raw per-basis totals for one contest inside a reference area."""

    contest_kind: ContestKind
    contest_position: int
    bases: tuple[ReferenceBasisInput, ...]

    def by_basis(self, basis: AreaTotalsBasis) -> ReferenceBasisInput | None:
        """Return the raw totals for ``basis`` if present."""
        for entry in self.bases:
            if entry.basis == basis:
                return entry
        return None


@dataclass(frozen=True)
class ReferenceTotalInput:
    """Plain-row representation of one reference area's totals for one election."""

    area: ReferenceAreaDef
    election_kind: ElectionKind
    election_date: date
    round: int
    source_key: str
    sha256: str
    result_status: ResultStatus
    contests: tuple[ReferenceContestInput, ...]
    notes: tuple[NoteRow, ...] = ()
    reader: str | None = None
    filename: str | None = None


@dataclass(frozen=True)
class ResolvedReferenceOption:
    """One option or combined alliance in a resolved reference contest."""

    party_key: str | None
    alliance_key: str | None
    printed_short: str
    votes: int | None
    share_percent: float | None
    alliance_reason: BilingualText | None = None
    member_party_keys: tuple[str, ...] = ()
    option_kind: OptionKind = "list"

    def to_dict(self) -> dict[str, Any]:
        """Serialise to the OpenAPI ``ReferenceOption`` schema."""
        return {
            "party_key": self.party_key,
            "alliance_key": self.alliance_key,
            "printed_short": self.printed_short,
            "votes": self.votes,
            "share_percent": self.share_percent,
        }


@dataclass(frozen=True)
class ResolvedReferenceContest:
    """Resolved reference contest for one basis with alliances summed once."""

    kind: ContestKind
    position: int
    basis: Basis
    districts: int
    turnout: dict[str, Any]
    valid: int | None
    options: tuple[ResolvedReferenceOption, ...]
    by_lookup_party: Mapping[str, ResolvedReferenceOption]
    applied_alliances: tuple[PartyAlliance, ...] = ()
    voters_with_card: int | None = None
    ambiguous_party_keys: frozenset[str] = frozenset()

    def to_dict(self) -> dict[str, Any]:
        """Serialise to the OpenAPI ``ReferenceContestResult`` schema."""
        return {
            "kind": self.kind,
            "turnout": self.turnout,
            "options": [opt.to_dict() for opt in self.options],
        }


@dataclass(frozen=True)
class PreparedReference:
    """Resolved reference area snapshot ready for election, place and history answers."""

    area: ReferenceAreaDef
    source_id: str
    sha256: str
    result_contests: tuple[ResolvedReferenceContest, ...]
    ballot_box_contests: tuple[ResolvedReferenceContest, ...]
    postal_contests: tuple[ResolvedReferenceContest, ...]
    reason: BilingualText | None = None
    mixed_postal_contests: frozenset[ContestKind] = frozenset()

    def contest_for(
        self, contest_kind: ContestKind, basis: Basis
    ) -> ResolvedReferenceContest | None:
        """Return the resolved contest matching ``(contest_kind, basis)``, or ``None``."""
        if basis == "all":
            pool = self.result_contests
        elif basis == "ballot_box":
            pool = self.ballot_box_contests
        elif basis == "postal":
            pool = self.postal_contests
        else:
            return None
        return next((c for c in pool if c.kind == contest_kind), None)

    def to_dict(self) -> dict[str, Any]:
        """Serialise to the OpenAPI ``ElectionReference`` schema."""
        return {
            "area": self.area.to_dict(),
            "result": [c.to_dict() for c in self.result_contests],
            "ballot_box_result": [c.to_dict() for c in self.ballot_box_contests],
            "reason": None if self.reason is None else self.reason.to_dict(),
            "source_id": self.source_id,
        }


def _parse_optional_iso_date(val: Any) -> date | None:
    if val is None:
        return None
    return val if isinstance(val, date) else date.fromisoformat(str(val))


def _parse_bilingual(raw: Any, path: Path, field: str) -> BilingualText:
    if not isinstance(raw, Mapping):
        raise field_error(path, field, "must be a table with 'de' and 'en'")
    return BilingualText(
        de=require_non_empty_str(raw, "de", path, f"{field}.de"),
        en=require_non_empty_str(raw, "en", path, f"{field}.en"),
    )


def parse_reference_registry(raw: Mapping[str, Any], path: Path) -> ReferenceRegistry:
    """Parse a ``reference_areas.toml`` mapping into a :class:`ReferenceRegistry`."""
    country_raw = raw.get("country")
    if not isinstance(country_raw, Mapping):
        raise field_error(path, "country", "must be a table")
    country = ReferenceAreaDef(
        level="country",
        key=require_non_empty_str(country_raw, "key", path, "country.key"),
        name=_parse_bilingual(country_raw.get("name"), path, "country.name"),
        prefix=None,
    )

    states_raw = raw.get("states", [])
    if not isinstance(states_raw, list):
        raise field_error(path, "states", "must be a list of tables")
    states_by_prefix: dict[str, ReferenceAreaDef] = {}
    for idx, item in enumerate(states_raw):
        prefix_path = f"states[{idx}]"
        if not isinstance(item, Mapping):
            raise field_error(path, prefix_path, "must be a table")
        st_prefix = require_non_empty_str(item, "prefix", path, f"{prefix_path}.prefix")
        st_key = require_non_empty_str(item, "key", path, f"{prefix_path}.key")
        st_name = _parse_bilingual(item.get("name"), path, f"{prefix_path}.name")
        states_by_prefix[st_prefix] = ReferenceAreaDef(
            level="state", key=st_key, name=st_name, prefix=st_prefix
        )

    rules_raw = raw.get("election_kind_reference")
    if not isinstance(rules_raw, Mapping):
        raise field_error(path, "election_kind_reference", "must be a table")
    rules_by_kind: dict[ElectionKind, ElectionKindReferenceRule] = {}
    for kind_str, r_raw in rules_raw.items():
        if kind_str not in ELECTION_KINDS:
            raise field_error(path, f"election_kind_reference.{kind_str}", "unknown election kind")
        if not isinstance(r_raw, Mapping):
            raise field_error(path, f"election_kind_reference.{kind_str}", "must be a table")
        lvl = require_non_empty_str(
            r_raw, "level", path, f"election_kind_reference.{kind_str}.level"
        )
        if lvl not in ("country", "state", "none"):
            raise field_error(
                path,
                f"election_kind_reference.{kind_str}.level",
                f"must be 'country', 'state', or 'none', got {lvl!r}",
            )
        reason = (
            _parse_bilingual(r_raw["reason"], path, f"election_kind_reference.{kind_str}.reason")
            if r_raw.get("reason") is not None
            else None
        )
        pending_reason = (
            _parse_bilingual(
                r_raw["pending_reason"],
                path,
                f"election_kind_reference.{kind_str}.pending_reason",
            )
            if r_raw.get("pending_reason") is not None
            else None
        )
        rules_by_kind[cast("ElectionKind", kind_str)] = ElectionKindReferenceRule(
            level=lvl,
            reason=reason,
            pending_reason=pending_reason,
        )

    notes_raw = raw.get("reference_notes", [])
    if not isinstance(notes_raw, list):
        raise field_error(path, "reference_notes", "must be a list of tables")
    scope_notes: list[ReferenceScopeNote] = []
    for idx, item in enumerate(notes_raw):
        p = f"reference_notes[{idx}]"
        if not isinstance(item, Mapping):
            raise field_error(path, p, "must be a table")
        area_key = require_non_empty_str(item, "area_key", path, f"{p}.area_key")
        kind_raw = require_non_empty_str(item, "election_kind", path, f"{p}.election_kind")
        if kind_raw not in ELECTION_KINDS:
            raise field_error(path, f"{p}.election_kind", f"unknown election kind {kind_raw!r}")
        from_d = _parse_optional_iso_date(item.get("from"))
        to_d = _parse_optional_iso_date(item.get("to"))
        if from_d is not None and to_d is not None and to_d < from_d:
            raise field_error(path, f"{p}.to", f"({to_d}) precedes from ({from_d})")
        scope_notes.append(
            ReferenceScopeNote(
                area_key=area_key,
                election_kind=cast("ElectionKind", kind_raw),
                from_date=from_d,
                to_date=to_d,
                note=_parse_bilingual(item.get("note"), path, f"{p}.note"),
            )
        )

    return ReferenceRegistry(
        country=country,
        states_by_prefix=states_by_prefix,
        rules_by_kind=rules_by_kind,
        scope_notes=tuple(scope_notes),
    )


@cache
def load_reference_registry() -> ReferenceRegistry:
    """Load the package-level reference area registry."""
    raw = tomllib.loads(_REFERENCE_AREAS_PATH.read_text(encoding="utf-8"))
    return parse_reference_registry(raw, _REFERENCE_AREAS_PATH)


def parse_official_totals(
    raw: Mapping[str, Any], path: Path
) -> dict[tuple[str, ElectionKind, int], OfficialExpectedTotal]:
    """Parse an ``official_national_totals.toml`` mapping."""
    items = raw.get("official_total", [])
    if not isinstance(items, list):
        raise field_error(path, "official_total", "must be a list of tables")
    result: dict[tuple[str, ElectionKind, int], OfficialExpectedTotal] = {}
    for idx, item in enumerate(items):
        p = f"official_total[{idx}]"
        if not isinstance(item, Mapping):
            raise field_error(path, p, "must be a table")
        area_key = require_non_empty_str(item, "area_key", path, f"{p}.area_key")
        kind_raw = require_non_empty_str(item, "election_kind", path, f"{p}.election_kind")
        if kind_raw not in ELECTION_KINDS:
            raise field_error(path, f"{p}.election_kind", f"unknown election kind {kind_raw!r}")
        year_raw = item.get("year")
        if isinstance(year_raw, bool) or not isinstance(year_raw, int):
            raise field_error(path, f"{p}.year", "must be an integer")
        ckind_raw = require_non_empty_str(item, "contest_kind", path, f"{p}.contest_kind")
        if ckind_raw not in CONTEST_KINDS:
            raise field_error(path, f"{p}.contest_kind", f"unknown contest kind {ckind_raw!r}")
        official_url = require_non_empty_str(item, "official_url", path, f"{p}.official_url")
        counts: dict[str, int] = {}
        for fname in ("entitled", "voters", "invalid", "valid"):
            val = item.get(fname)
            if isinstance(val, bool) or not isinstance(val, int) or val < 0:
                raise field_error(path, f"{p}.{fname}", "must be a non-negative integer")
            counts[fname] = val
        votes_raw = item.get("votes")
        if not isinstance(votes_raw, Mapping):
            raise field_error(path, f"{p}.votes", "must be a table")
        votes_by_party: dict[str, int] = {}
        for pkey, v in votes_raw.items():
            if not isinstance(pkey, str) or not pkey.strip():
                raise field_error(path, f"{p}.votes", "party keys must be non-empty strings")
            if isinstance(v, bool) or not isinstance(v, int) or v < 0:
                raise field_error(path, f"{p}.votes.{pkey}", "must be a non-negative integer")
            votes_by_party[pkey] = v
        kind = cast("ElectionKind", kind_raw)
        result[(area_key, kind, year_raw)] = OfficialExpectedTotal(
            area_key=area_key,
            election_kind=kind,
            year=year_raw,
            contest_kind=cast("ContestKind", ckind_raw),
            official_url=official_url,
            entitled=counts["entitled"],
            voters=counts["voters"],
            invalid=counts["invalid"],
            valid=counts["valid"],
            votes_by_party=votes_by_party,
        )
    return result


@cache
def load_official_national_totals() -> Mapping[
    tuple[str, ElectionKind, int], OfficialExpectedTotal
]:
    """Load published official overall results shipped as package data."""
    if not _OFFICIAL_TOTALS_PATH.is_file():
        return {}
    raw = tomllib.loads(_OFFICIAL_TOTALS_PATH.read_text(encoding="utf-8"))
    return parse_official_totals(raw, _OFFICIAL_TOTALS_PATH)


def resolve_reference_option_key(
    opt: ReferenceOptionInput,
    party_registry: PartyRegistry,
) -> tuple[str | None, bool]:
    """Resolve one printed reference option against ``party_registry``.

    Returns ``(party_key, True)`` when the registry knows the label (including
    explicitly unaligned labels and sum groups) and ``(None, False)`` when the
    label is unknown to ``party_registry``.
    """
    try:
        key = party_registry.lookup(
            OptionRow(
                position=opt.option_position,
                kind=opt.option_kind,
                printed_name=opt.printed_name,
                printed_short=opt.printed_short,
                source_column=opt.printed_name,
            )
        )
    except PartyMappingError:
        return None, False
    return key, True


def area_totals_to_reference_input(
    totals: AreaTotals,
    *,
    area: ReferenceAreaDef,
    election_kind: ElectionKind,
    election_date: date,
    round_no: int,
    source_key: str,
    reader: str | None = None,
    filename: str | None = None,
) -> ReferenceTotalInput:
    """Convert :class:`election_files.AreaTotals` into a :class:`ReferenceTotalInput`."""
    meta = totals.election
    if meta.kind is not None and meta.kind != election_kind:
        raise ReadingContradictionError(
            f"{source_key}: reference file reports election kind {meta.kind!r}, "
            f"declared {election_kind!r}"
        )
    if meta.election_date is not None and meta.election_date != election_date:
        raise ReadingContradictionError(
            f"{source_key}: reference file reports date {meta.election_date.isoformat()}, "
            f"declared {election_date.isoformat()}"
        )
    if meta.year is not None and meta.year != election_date.year:
        raise ReadingContradictionError(
            f"{source_key}: reference file reports year {meta.year}, "
            f"declared date {election_date.isoformat()}"
        )
    if meta.round is not None and meta.round != round_no:
        raise ReadingContradictionError(
            f"{source_key}: reference file reports round {meta.round}, declared {round_no}"
        )

    contest_map = {(c.kind, c.position): c for c in totals.contests}
    contests_out: list[ReferenceContestInput] = []

    for ct in totals.totals:
        contest = contest_map[(ct.contest_kind, ct.contest_position)]
        opt_by_pos = {o.position: o for o in contest.options}
        bases_out: list[ReferenceBasisInput] = []
        for bt in ct.bases:
            opts_out = tuple(
                ReferenceOptionInput(
                    option_position=v.option_position,
                    printed_name=opt_by_pos[v.option_position].printed_name,
                    printed_short=opt_by_pos[v.option_position].printed_short,
                    option_kind=opt_by_pos[v.option_position].kind,
                    votes=v.votes,
                )
                for v in bt.votes
            )
            bases_out.append(
                ReferenceBasisInput(
                    basis=bt.basis,
                    districts=bt.districts,
                    entitled=bt.entitled,
                    entitled_with_card=bt.entitled_with_card,
                    voters=bt.voters,
                    voters_with_card=bt.voters_with_card,
                    invalid=bt.invalid,
                    valid=bt.valid,
                    options=opts_out,
                )
            )
        contests_out.append(
            ReferenceContestInput(
                contest_kind=ct.contest_kind,
                contest_position=ct.contest_position,
                bases=tuple(bases_out),
            )
        )

    return ReferenceTotalInput(
        area=area,
        election_kind=election_kind,
        election_date=election_date,
        round=round_no,
        source_key=source_key,
        sha256=totals.document.sha256,
        result_status=totals.result_status,
        contests=tuple(contests_out),
        notes=tuple(NoteRow(n.code, n.message, n.source_ref) for n in totals.notes),
        reader=reader,
        filename=filename if filename is not None else totals.document.filename,
    )
