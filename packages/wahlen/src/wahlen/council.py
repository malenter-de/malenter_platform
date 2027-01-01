"""Municipal council record parsing, strict checks and election seat cross-checks.

Reads ``instances/<name>/elections/council.toml``, checks seat sums, member
counts, duplicate members, host match for ``profile_url``, strict key
allowlists (no contact details, no departure reasons, no former member names),
and verifies agreement with any election result carrying seats. Knows no
municipality.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Literal, cast
from urllib.parse import urlsplit

from malenter.instance import AreaConfig, ars_on_date, read_toml
from wahlen.model import (
    BilingualText,
    ElectionInput,
    OptionRow,
    SeatGroupRow,
    SeatsRow,
    compute_majority,
)
from wahlen.parties import PartyMappingError, PartyRegistry, is_printed_sum_group_label
from wahlen.records import (
    normalize_name,
    optional_str,
    parse_bilingual_text,
    parse_date,
    parse_int,
    rec_error,
    reject_unknown_keys,
    require_str,
    validate_http_url,
)

ElsewhereLevel = Literal["district", "state", "federal", "european"]
ELSEWHERE_LEVELS = frozenset({"district", "state", "federal", "european"})
ELSEWHERE_LEVEL_ORDER: Mapping[str, int] = {"district": 0, "state": 1, "federal": 2, "european": 3}

_COUNCIL_TOP_KEYS = frozenset(
    {
        "as_of",
        "election",
        "total",
        "source_url",
        "election_notice_url",
        "group",
        "election_group",
        "member",
        "change",
        "earlier",
        "elsewhere",
    }
)
_GROUP_KEYS = frozenset({"name", "party", "seats", "direct_seats"})
_MEMBER_KEYS = frozenset({"name", "group", "role", "since", "since_url", "profile_url"})
_CHANGE_KEYS = frozenset({"date", "group", "source_url", "note"})
_EARLIER_KEYS = frozenset({"election", "date", "source_url", "total", "groups"})
_ELSEWHERE_KEYS = frozenset({"level", "title", "url"})


@dataclass(frozen=True)
class CouncilMember:
    """One current council member in their public office only."""

    name: str
    group: str
    role: BilingualText | None
    since: date | None
    since_url: str | None
    profile_url: str | None


@dataclass(frozen=True)
class CouncilChange:
    """One seat change since the council election, without departure reason or former name."""

    change_date: date | None
    group: str
    source_url: str | None
    note: BilingualText | None


@dataclass(frozen=True)
class EarlierCouncil:
    """Seat distribution of an earlier council term."""

    election: str
    election_date: date
    source_url: str
    seats: SeatsRow


@dataclass(frozen=True)
class ElsewhereLink:
    """Official page link for another level of representation."""

    level: ElsewhereLevel
    title: BilingualText
    url: str


@dataclass(frozen=True)
class CouncilConfig:
    """Parsed ``council.toml`` file."""

    path: Path
    as_of: date
    election: str
    source_url: str
    election_notice_url: str | None
    seats: SeatsRow
    members: tuple[CouncilMember, ...]
    changes: tuple[CouncilChange, ...]
    earlier: tuple[EarlierCouncil, ...]
    elsewhere: tuple[ElsewhereLink, ...]
    election_seats: SeatsRow | None = None

    def seats_for_election(self) -> SeatsRow:
        """Return election-day seats (``election_group`` when set, else ``seats`` if unchanged)."""
        if self.election_seats is not None:
            return self.election_seats
        if self.changes:
            raise _missing_election_group_error(self.path)
        return self.seats


def _missing_election_group_error(path: Path) -> Exception:
    return rec_error(
        path,
        "council",
        "declares [[change]] without [[election_group]]; add [[election_group]] with the "
        "election-day seats from the election notice.",
    )


_DEFAULT_PORTS: Mapping[str, int] = {"http": 80, "https": 443}


def _host_key(url: str) -> tuple[str, int]:
    parts = urlsplit(url)
    assert parts.hostname is not None
    port = parts.port if parts.port is not None else _DEFAULT_PORTS[parts.scheme]
    return (parts.hostname.casefold(), port)


def _state_prefix_on(area: AreaConfig | None, on_date: date) -> str | None:
    if area is None:
        return None
    return ars_on_date(area, on_date).strip()[:2] or None


def _parse_seat_groups(
    raw_groups: Any,
    *,
    total: int,
    path: Path,
    owner_label: str,
    group_prefix: str,
    party_registry: PartyRegistry | None,
    state_prefix: str | None = None,
    election_date: date | None = None,
) -> SeatsRow:
    if not isinstance(raw_groups, list) or not raw_groups:
        raise rec_error(path, owner_label, "must declare a non-empty list of groups.")

    parsed: list[SeatGroupRow] = []
    seen_names: set[str] = set()
    for idx, g_raw in enumerate(raw_groups):
        g_entry = f"{group_prefix}[{idx}]"
        if not isinstance(g_raw, Mapping):
            raise rec_error(path, g_entry, "must be a table.")
        reject_unknown_keys(g_raw, _GROUP_KEYS, path, g_entry)
        name = require_str(g_raw, "name", path, g_entry)
        g_label = f"{group_prefix}[{idx}] ({name})"
        norm = normalize_name(name)
        if norm in seen_names:
            raise rec_error(path, g_label, f"duplicates group {name!r}.")
        seen_names.add(norm)

        party_key = optional_str(g_raw, "party", path, g_label)
        if party_key is not None:
            if party_registry is not None and party_key not in party_registry.parties_by_key:
                raise rec_error(path, g_label, f"references unknown party key {party_key!r}.")
        elif party_registry is not None and not is_printed_sum_group_label(name):
            try:
                scoped = party_registry.for_election(
                    "municipal_council", state_prefix=state_prefix, election_date=election_date
                )
                party_key = scoped.lookup(OptionRow(idx + 1, "list", name, name, name))
            except PartyMappingError as exc:
                if exc.other_state_hints:
                    raise
                party_key = None

        if "seats" not in g_raw:
            raise rec_error(path, g_label, "field 'seats' is missing.")
        seats = parse_int(g_raw["seats"], path, g_label, "seats", minimum=1)
        direct_seats: int | None = None
        if "direct_seats" in g_raw:
            direct_seats = parse_int(
                g_raw["direct_seats"], path, g_label, "direct_seats", minimum=0, maximum=seats
            )
        parsed.append(
            SeatGroupRow(name=name, party_key=party_key, seats=seats, direct_seats=direct_seats)
        )

    seat_sum = sum(g.seats for g in parsed)
    if seat_sum != total:
        raise rec_error(
            path,
            owner_label,
            f"group seats sum to {seat_sum}, which does not equal total {total}.",
        )
    return SeatsRow(total=total, majority=compute_majority(total), groups=tuple(parsed))


def _parse_members(
    raw_members: Any,
    *,
    seats: SeatsRow,
    source_url: str,
    path: Path,
) -> tuple[CouncilMember, ...]:
    if not isinstance(raw_members, list) or not raw_members:
        raise rec_error(path, "council", "must declare a non-empty list of members.")

    source_parts = urlsplit(source_url)
    source_host = _host_key(source_url)
    group_seat_map = {g.name: g.seats for g in seats.groups}
    member_counts: dict[str, int] = {g.name: 0 for g in seats.groups}
    seen_members: set[str] = set()
    members: list[CouncilMember] = []

    for idx, m_raw in enumerate(raw_members):
        m_entry = f"member[{idx}]"
        if not isinstance(m_raw, Mapping):
            raise rec_error(path, m_entry, "must be a table.")
        reject_unknown_keys(m_raw, _MEMBER_KEYS, path, m_entry)
        name = require_str(m_raw, "name", path, m_entry)
        m_label = f"member[{idx}] ({name})"
        norm_member = normalize_name(name)
        if norm_member in seen_members:
            raise rec_error(path, m_label, f"member {name!r} is listed more than once.")
        seen_members.add(norm_member)

        group_name = require_str(m_raw, "group", path, m_label)
        if group_name not in group_seat_map:
            raise rec_error(path, m_label, f"belongs to unknown group {group_name!r}.")
        member_counts[group_name] += 1

        role = (
            parse_bilingual_text(m_raw["role"], path, m_label, "role") if "role" in m_raw else None
        )
        since = parse_date(m_raw["since"], path, m_label, "since") if "since" in m_raw else None
        since_url = (
            validate_http_url(m_raw["since_url"], path, m_label, "since_url")
            if "since_url" in m_raw
            else None
        )
        if since is not None and since_url is None:
            raise rec_error(path, m_label, "sets 'since' without 'since_url'.")
        if since is None and since_url is not None:
            raise rec_error(path, m_label, "sets 'since_url' without 'since'.")

        profile_url = (
            validate_http_url(m_raw["profile_url"], path, m_label, "profile_url")
            if "profile_url" in m_raw
            else None
        )
        if profile_url is not None and _host_key(profile_url) != source_host:
            prof_netloc = urlsplit(profile_url).netloc
            raise rec_error(
                path,
                m_label,
                f"'profile_url' host {prof_netloc!r} differs from member list host "
                f"{source_parts.netloc!r}.",
            )

        members.append(CouncilMember(name, group_name, role, since, since_url, profile_url))

    for grp in seats.groups:
        actual = member_counts[grp.name]
        if actual != grp.seats:
            raise rec_error(
                path,
                f"group ({grp.name})",
                f"declares {grp.seats} seat(s) but lists {actual} member(s).",
            )

    return tuple(members)


def _parse_changes(
    raw_changes: Any,
    *,
    known_groups: frozenset[str],
    path: Path,
) -> tuple[CouncilChange, ...]:
    if not isinstance(raw_changes, list):
        raise rec_error(path, "change", "must be a list of tables.")
    changes: list[CouncilChange] = []
    for idx, c_raw in enumerate(raw_changes):
        c_entry = f"change[{idx}]"
        if not isinstance(c_raw, Mapping):
            raise rec_error(path, c_entry, "must be a table.")
        reject_unknown_keys(c_raw, _CHANGE_KEYS, path, c_entry)
        group_name = require_str(c_raw, "group", path, c_entry)
        c_label = f"change[{idx}] ({group_name})"
        if group_name not in known_groups:
            raise rec_error(path, c_label, f"references unknown group {group_name!r}.")
        c_date = parse_date(c_raw["date"], path, c_label, "date") if "date" in c_raw else None
        c_url = (
            validate_http_url(c_raw["source_url"], path, c_label, "source_url")
            if "source_url" in c_raw
            else None
        )
        c_note = (
            parse_bilingual_text(c_raw["note"], path, c_label, "note") if "note" in c_raw else None
        )
        if c_date is None and c_note is None:
            raise rec_error(path, c_label, "has neither 'date' nor 'note'.")
        if c_date is not None and c_url is None:
            raise rec_error(path, c_label, "sets 'date' without 'source_url'.")
        if c_date is None and c_url is not None:
            raise rec_error(path, c_label, "sets 'source_url' without 'date'.")
        changes.append(
            CouncilChange(change_date=c_date, group=group_name, source_url=c_url, note=c_note)
        )
    return tuple(changes)


def _parse_earlier(
    raw_earlier: Any,
    *,
    current_election: str,
    party_registry: PartyRegistry | None,
    path: Path,
    area: AreaConfig | None = None,
) -> tuple[EarlierCouncil, ...]:
    if not isinstance(raw_earlier, list):
        raise rec_error(path, "earlier", "must be a list of tables.")
    earlier: list[EarlierCouncil] = []
    seen_earlier: set[str] = {current_election}
    for idx, e_raw in enumerate(raw_earlier):
        e_entry = f"earlier[{idx}]"
        if not isinstance(e_raw, Mapping):
            raise rec_error(path, e_entry, "must be a table.")
        reject_unknown_keys(e_raw, _EARLIER_KEYS, path, e_entry)
        e_slug = require_str(e_raw, "election", path, e_entry)
        e_label = f"earlier[{idx}] ({e_slug})"
        if e_slug in seen_earlier:
            raise rec_error(path, e_label, f"duplicates election {e_slug!r}.")
        seen_earlier.add(e_slug)
        if "date" not in e_raw:
            raise rec_error(path, e_label, "field 'date' is missing.")
        e_date = parse_date(e_raw["date"], path, e_label, "date")
        e_url = validate_http_url(e_raw.get("source_url"), path, e_label, "source_url")
        if "total" not in e_raw:
            raise rec_error(path, e_label, "field 'total' is missing.")
        e_total = parse_int(e_raw["total"], path, e_label, "total", minimum=1)
        e_seats = _parse_seat_groups(
            e_raw.get("groups"),
            total=e_total,
            path=path,
            owner_label=e_label,
            group_prefix=f"{e_label}.groups",
            party_registry=party_registry,
            state_prefix=_state_prefix_on(area, e_date),
            election_date=e_date,
        )
        earlier.append(
            EarlierCouncil(election=e_slug, election_date=e_date, source_url=e_url, seats=e_seats)
        )
    return tuple(earlier)


def _parse_elsewhere(raw_elsewhere: Any, *, path: Path) -> tuple[ElsewhereLink, ...]:
    if not isinstance(raw_elsewhere, list):
        raise rec_error(path, "elsewhere", "must be a list of tables.")
    elsewhere: list[ElsewhereLink] = []
    seen_levels: set[str] = set()
    for idx, l_raw in enumerate(raw_elsewhere):
        l_entry = f"elsewhere[{idx}]"
        if not isinstance(l_raw, Mapping):
            raise rec_error(path, l_entry, "must be a table.")
        reject_unknown_keys(l_raw, _ELSEWHERE_KEYS, path, l_entry)
        level_raw = require_str(l_raw, "level", path, l_entry)
        if level_raw not in ELSEWHERE_LEVELS:
            raise rec_error(
                path,
                l_entry,
                f"field 'level' must be one of {sorted(ELSEWHERE_LEVELS)}, got {level_raw!r}.",
            )
        l_label = f"elsewhere[{idx}] ({level_raw})"
        if level_raw in seen_levels:
            raise rec_error(path, l_label, f"duplicates level {level_raw!r}.")
        seen_levels.add(level_raw)
        title = parse_bilingual_text(l_raw.get("title"), path, l_label, "title")
        url = validate_http_url(l_raw.get("url"), path, l_label, "url")
        elsewhere.append(
            ElsewhereLink(level=cast("ElsewhereLevel", level_raw), title=title, url=url)
        )
    return tuple(elsewhere)


def parse_council_config(
    raw: Mapping[str, Any],
    path: Path,
    *,
    party_registry: PartyRegistry | None = None,
    area: AreaConfig | None = None,
    election_dates: Mapping[str, date] | None = None,
) -> CouncilConfig:
    """Validate and parse a ``council.toml`` mapping into ``CouncilConfig``."""
    reject_unknown_keys(raw, _COUNCIL_TOP_KEYS, path, "council")
    if "as_of" not in raw:
        raise rec_error(path, "council", "field 'as_of' is missing.")
    as_of = parse_date(raw["as_of"], path, "council", "as_of")
    election = require_str(raw, "election", path, "council")
    if "total" not in raw:
        raise rec_error(path, "council", "field 'total' is missing.")
    total = parse_int(raw["total"], path, "council", "total", minimum=1)
    source_url = validate_http_url(raw.get("source_url"), path, "council", "source_url")
    election_notice_url = (
        validate_http_url(raw["election_notice_url"], path, "council", "election_notice_url")
        if "election_notice_url" in raw
        else None
    )

    council_date = election_dates.get(election, as_of) if election_dates else as_of
    council_state = _state_prefix_on(area, council_date)
    seats = _parse_seat_groups(
        raw.get("group"),
        total=total,
        path=path,
        owner_label="council",
        group_prefix="group",
        party_registry=party_registry,
        state_prefix=council_state,
        election_date=council_date,
    )
    election_seats = (
        _parse_seat_groups(
            raw["election_group"],
            total=total,
            path=path,
            owner_label="council",
            group_prefix="election_group",
            party_registry=party_registry,
            state_prefix=council_state,
            election_date=council_date,
        )
        if "election_group" in raw
        else None
    )
    members = _parse_members(raw.get("member"), seats=seats, source_url=source_url, path=path)
    known_groups = frozenset(g.name for g in seats.groups)
    changes = _parse_changes(raw.get("change", []), known_groups=known_groups, path=path)
    if changes and election_seats is None:
        raise _missing_election_group_error(path)
    earlier = _parse_earlier(
        raw.get("earlier", []),
        current_election=election,
        party_registry=party_registry,
        path=path,
        area=area,
    )
    elsewhere = _parse_elsewhere(raw.get("elsewhere", []), path=path)

    return CouncilConfig(
        path=path,
        as_of=as_of,
        election=election,
        source_url=source_url,
        election_notice_url=election_notice_url,
        seats=seats,
        members=members,
        changes=changes,
        earlier=earlier,
        elsewhere=elsewhere,
        election_seats=election_seats,
    )


def load_council_config(
    path: Path,
    *,
    party_registry: PartyRegistry | None = None,
    area: AreaConfig | None = None,
    election_dates: Mapping[str, date] | None = None,
) -> CouncilConfig | None:
    """Load ``council.toml`` if present, else return ``None``."""
    if not path.is_file():
        return None
    return parse_council_config(
        read_toml(path),
        path,
        party_registry=party_registry,
        area=area,
        election_dates=election_dates,
    )


def _seat_group_key(group: SeatGroupRow) -> tuple[str, str]:
    if group.party_key is not None:
        return ("party", group.party_key)
    return ("name", normalize_name(group.name))


def _compare_seat_tables(
    council_seats: SeatsRow, election_seats: SeatsRow, *, path: Path, entry: str
) -> None:
    if council_seats.total != election_seats.total:
        msg = f"council total seats ({council_seats.total}) differ from election seats ({election_seats.total})."
        raise rec_error(path, entry, msg)
    if council_seats.majority != election_seats.majority:
        msg = f"council majority ({council_seats.majority}) differs from election majority ({election_seats.majority})."
        raise rec_error(path, entry, msg)
    c_map = {_seat_group_key(g): g for g in council_seats.groups}
    e_map = {_seat_group_key(g): g for g in election_seats.groups}
    if set(c_map) != set(e_map):
        unmatched_c = {normalize_name(c_map[k].name): c_map[k] for k in set(c_map) - set(e_map)}
        unmatched_e = {normalize_name(e_map[k].name): e_map[k] for k in set(e_map) - set(c_map)}
        shared_names = sorted(set(unmatched_c) & set(unmatched_e))
        if shared_names:
            cg, eg = unmatched_c[shared_names[0]], unmatched_e[shared_names[0]]
            if cg.party_key is None and eg.party_key is not None:
                msg = f"group {cg.name!r} has no 'party' key in council.toml while election carries party_key {eg.party_key!r}."
                raise rec_error(path, entry, msg)
            if cg.party_key is not None and eg.party_key is None:
                msg = f"group {cg.name!r} sets 'party = {cg.party_key!r}' in council.toml while election has no party_key."
                raise rec_error(path, entry, msg)
            msg = f"group {cg.name!r} sets 'party = {cg.party_key!r}' in council.toml while election carries party_key {eg.party_key!r}."
            raise rec_error(path, entry, msg)
        only_c = sorted(c_map[k].name for k in set(c_map) - set(e_map))
        only_e = sorted(e_map[k].name for k in set(e_map) - set(c_map))
        msg = f"council seat groups differ from election seat groups (only in council: {only_c}; only in election: {only_e})."
        raise rec_error(path, entry, msg)
    for key in sorted(c_map):
        cg, eg = c_map[key], e_map[key]
        if cg.seats != eg.seats:
            msg = f"group {cg.name!r} has {cg.seats} seat(s) in council but {eg.seats} in election."
            raise rec_error(path, entry, msg)
        if (
            cg.direct_seats is not None
            and eg.direct_seats is not None
            and cg.direct_seats != eg.direct_seats
        ):
            msg = f"group {cg.name!r} has {cg.direct_seats} direct seat(s) in council but {eg.direct_seats} in election."
            raise rec_error(path, entry, msg)


def validate_council_seats_against_elections(
    council: CouncilConfig,
    elections: Sequence[ElectionInput],
) -> None:
    """Verify council and earlier-council seats against any matching election carrying seats."""
    by_slug = {el.slug: el for el in elections}
    checks: list[tuple[str, str, SeatsRow]] = [
        (f"council ({council.election})", council.election, council.seats_for_election()),
        *((f"earlier ({item.election})", item.election, item.seats) for item in council.earlier),
    ]
    for entry_label, slug, council_seats in checks:
        matched = by_slug.get(slug)
        if matched is None or matched.seats is None:
            continue
        _compare_seat_tables(council_seats, matched.seats, path=council.path, entry=entry_label)
