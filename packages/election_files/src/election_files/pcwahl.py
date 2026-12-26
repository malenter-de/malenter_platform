"""Reader for PC-Wahl JavaScript data files and embedded-HTML result pages.

Never executes JavaScript and never follows any URL or ``<script src=...>``
reference. Array stride, column ordering, first/second-vote selection, postal
district detection, reporting masks, groups and seats follow the contract
recorded in ``spec/readings/election_files.md`` from ``wahlen.js`` and
``pcwahl.js``.
"""

from __future__ import annotations

import re
from pathlib import Path

from election_files.local_common import (
    DEFAULT_LOCAL_LIMITS,
    LocalReaderLimits,
    check_share,
    classify_local_option_kind,
    decode_text_checked,
    detect_declared_charset,
    infer_election_kind_and_year,
    infer_result_status,
    is_municipality_key,
    normalize_area_label,
    parse_supplied_area_key,
    read_bounded_bytes,
    refusal,
    strip_html_tags,
)
from election_files.pcwahl_extract import (
    PcWahlHtmlExtractor,
    build_groups,
    classify_pcwahl_unit_kind,
    extract_unit_code_parts,
    find_whole_municipality_indices,
    is_pcwahl_html,
    is_pcwahl_js,
    opt_bool_var,
    opt_str_var,
    req_int_array,
    req_int_var,
    req_str_array,
    select_units_for_area,
)
from election_files.pcwahl_tokenizer import (
    ParsedAssignment,
    parse_pcwahl_assignments,
    tokenize_js,
)
from election_files.reading import (
    AreaRef,
    Contest,
    ContestKind,
    DocumentMeta,
    ElectionMeta,
    Option,
    OptionSeat,
    OptionVote,
    PostalMode,
    Reading,
    ReadingNote,
    SeatAllocation,
    Turnout,
    Unit,
    UnitContestResult,
)

__all__ = ["is_pcwahl_html", "is_pcwahl_js", "read_pcwahl_html", "read_pcwahl_js"]

_LEADING_SHARE_RE = re.compile(r"^\s*(\d+(?:[.,]\d+)?)\s*%?")


def _resolve_reporting_slots(
    assigns: dict[str, ParsedAssignment],
    *,
    banz: int,
    filename: str,
    notes: list[ReadingNote],
) -> tuple[dict[int, int], int]:
    erf = opt_str_var(assigns, "erf") or ""
    if not erf:
        return {idx: idx for idx in range(banz)}, banz
    if len(erf) != banz or any(ch not in ("0", "1") for ch in erf):
        raise refusal(
            "invalid_reporting_mask",
            f"{filename}:line {assigns['erf'].line}",
            f"erf must be a {banz}-character 0/1 mask",
        )
    slot_by_unit: dict[int, int] = {}
    slot = 0
    for idx, flag in enumerate(erf):
        if flag == "1":
            slot_by_unit[idx] = slot
            slot += 1
    if slot < banz:
        notes.append(
            ReadingNote(
                code="source_remark",
                message=f"Unreported districts: {banz - slot} of {banz} units are marked unreported in erf",
                source_ref=f"{filename}:line {assigns['erf'].line}",
            )
        )
    return slot_by_unit, slot


def _check_printed_turnout_shares(
    assigns: dict[str, ParsedAssignment],
    *,
    erg: list[int],
    panz: int,
    reported_count: int,
    slot_by_unit: dict[int, int],
    groups: list[tuple[int, str, list[int]]],
    filename: str,
    notes: list[ReadingNote],
) -> None:
    stride = panz + 2
    prozform = req_int_var(assigns, "prozform", filename=filename) if "prozform" in assigns else 0
    share_dp = 2 if prozform == 1 else 1

    wbges = opt_str_var(assigns, "wbges")
    if wbges and reported_count > 0:
        m_share = _LEADING_SHARE_RE.match(wbges)
        if m_share is not None:
            tot_vot = sum(erg[slot * stride + panz] for slot in range(reported_count))
            tot_ent = sum(erg[slot * stride + panz + 1] for slot in range(reported_count))
            note = check_share(
                m_share.group(1),
                numerator=tot_vot,
                denominator=tot_ent,
                decimal_places=share_dp,
                label="wbges turnout",
                source_ref=f"{filename}:line {assigns['wbges'].line}",
            )
            if note is not None:
                notes.append(note)

    if "grwbet" in assigns and groups:
        grwbet, grwbet_line = req_str_array(assigns, "grwbet", filename=filename)
        for gid, gname, members in groups:
            if gid - 1 >= len(grwbet):
                break
            m_share = _LEADING_SHARE_RE.match(grwbet[gid - 1])
            if m_share is None:
                continue
            gv = sum(erg[slot_by_unit[u] * stride + panz] for u in members if u in slot_by_unit)
            ge = sum(erg[slot_by_unit[u] * stride + panz + 1] for u in members if u in slot_by_unit)
            note = check_share(
                m_share.group(1),
                numerator=gv,
                denominator=ge,
                decimal_places=share_dp,
                label=f"group {gname or gid} turnout",
                source_ref=f"{filename}:line {grwbet_line}",
            )
            if note is not None:
                notes.append(note)


def _parse_pcwahl_core(
    *,
    filename: str,
    digest: str,
    assigns: dict[str, ParsedAssignment],
    select_options: dict[int, str],
    key: str | None,
    area_name: str | None,
    publisher_url: str | None,
    limits: LocalReaderLimits,
) -> Reading:
    supplied_key = parse_supplied_area_key(key, filename=filename, allow_higher_level=True)
    banz = req_int_var(assigns, "banz", filename=filename, min_value=1)
    panz = req_int_var(assigns, "panz", filename=filename, min_value=1)
    if banz > limits.max_rows:
        raise refusal(
            "row_limit",
            f"{filename}:line {assigns['banz'].line}",
            f"unit count {banz} exceeds limit {limits.max_rows}",
        )
    if panz + 2 > limits.max_columns:
        raise refusal(
            "column_limit",
            f"{filename}:line {assigns['panz'].line}",
            f"column count {panz + 2} exceeds limit {limits.max_columns}",
        )

    beznamen, bez_line = req_str_array(assigns, "beznamen", filename=filename)
    if len(beznamen) != banz:
        raise refusal(
            "array_length_mismatch",
            f"{filename}:line {bez_line}",
            f"beznamen has {len(beznamen)} entries, expected banz={banz}",
        )
    pnamen, pnamen_line = req_str_array(assigns, "pnamen", filename=filename)
    if len(pnamen) < panz:
        raise refusal(
            "array_length_mismatch",
            f"{filename}:line {pnamen_line}",
            f"pnamen has {len(pnamen)} entries, expected at least panz={panz}",
        )
    erg, erg_line = req_int_array(assigns, "erg", filename=filename)

    notes: list[ReadingNote] = []
    slot_by_unit, reported_count = _resolve_reporting_slots(
        assigns, banz=banz, filename=filename, notes=notes
    )
    stride1 = panz + 2
    expected_erg = reported_count * stride1
    if len(erg) not in (expected_erg, expected_erg + 1):
        raise refusal(
            "array_length_mismatch",
            f"{filename}:line {erg_line}",
            f"erg has {len(erg)} entries, expected {expected_erg} (or +1 trailing sentinel)",
        )

    has_second = "zwerg" in assigns or "zwpanz" in assigns
    zwpanz = 0
    zwpnamen: list[str] = []
    zwerg: list[int] = []
    if has_second:
        zwpanz = req_int_var(assigns, "zwpanz", filename=filename, min_value=1)
        if zwpanz + 2 > limits.max_columns:
            raise refusal(
                "column_limit",
                f"{filename}:line {assigns['zwpanz'].line}",
                f"second-vote column count {zwpanz + 2} exceeds limit {limits.max_columns}",
            )
        zwpnamen, zwp_line = req_str_array(assigns, "zwpnamen", filename=filename)
        if len(zwpnamen) < zwpanz:
            raise refusal(
                "array_length_mismatch",
                f"{filename}:line {zwp_line}",
                f"zwpnamen has {len(zwpnamen)} entries, expected at least zwpanz={zwpanz}",
            )
        zwerg, zwerg_line = req_int_array(assigns, "zwerg", filename=filename)
        expected_zwerg = reported_count * (zwpanz + 2)
        if len(zwerg) not in (expected_zwerg, expected_zwerg + 1):
            raise refusal(
                "array_length_mismatch",
                f"{filename}:line {zwerg_line}",
                f"zwerg has {len(zwerg)} entries, expected {expected_zwerg} (or +1 trailing sentinel)",
            )

    titel = opt_str_var(assigns, "titel") or ""
    gemeinde = opt_str_var(assigns, "gemeinde")
    zw = opt_str_var(assigns, "zw")
    origzw = opt_str_var(assigns, "origzw")
    about = opt_str_var(assigns, "about")
    vorl = opt_bool_var(assigns, "vorl", filename=filename)

    status_line = (
        assigns["zw"].line
        if "zw" in assigns
        else (assigns["vorl"].line if "vorl" in assigns else 1)
    )
    result_status, status_notes = infer_result_status(
        zw,
        alt_heading=origzw,
        preliminary_flag=vorl,
        about_text=about,
        source_ref=f"{filename}:line {status_line}",
    )
    notes.extend(status_notes)

    el_kind, el_date, el_year = infer_election_kind_and_year(
        titel, about_text=about, filename=filename
    )
    if about:
        clean_about = strip_html_tags(about)
        if clean_about:
            notes.append(
                ReadingNote(
                    code="source_remark",
                    message=clean_about,
                    source_ref=f"{filename}:line {assigns['about'].line}",
                )
            )

    groups = build_groups(assigns, select_options, banz=banz, filename=filename)
    _check_printed_turnout_shares(
        assigns,
        erg=erg,
        panz=panz,
        reported_count=reported_count,
        slot_by_unit=slot_by_unit,
        groups=groups,
        filename=filename,
        notes=notes,
    )

    is_multi_area = len(groups) > 0
    if area_name is not None:
        if is_multi_area:
            selected = select_units_for_area(beznamen, groups, area_name=area_name)
        else:
            if gemeinde and normalize_area_label(gemeinde) != normalize_area_label(area_name):
                raise refusal(
                    "area_name_mismatch",
                    f"{filename}:line {assigns['gemeinde'].line}",
                    f"caller area_name {area_name!r} disagrees with file gemeinde {gemeinde!r}",
                )
            selected = list(range(banz))
    else:
        if is_multi_area and is_municipality_key(supplied_key):
            raise refusal(
                "missing_area_name",
                filename,
                "multi-municipality page requires area_name when supplying a municipality key",
            )
        selected = list(range(banz))

    first_kind: ContestKind = "first_vote" if has_second else "single"
    first_options = tuple(
        Option(
            position=idx + 1,
            kind=classify_local_option_kind(pnamen[idx], election_kind=el_kind),
            printed_name=pnamen[idx].strip(),
            printed_short=pnamen[idx].strip(),
            source_column=f"pnamen[{idx}]: {pnamen[idx].strip()}",
        )
        for idx in range(panz)
    )
    contests: list[Contest] = [Contest(kind=first_kind, position=1, options=first_options)]
    if has_second:
        second_options = tuple(
            Option(
                position=idx + 1,
                kind=classify_local_option_kind(zwpnamen[idx], election_kind=el_kind),
                printed_name=zwpnamen[idx].strip(),
                printed_short=zwpnamen[idx].strip(),
                source_column=f"zwpnamen[{idx}]: {zwpnamen[idx].strip()}",
            )
            for idx in range(zwpanz)
        )
        contests.append(Contest(kind="second_vote", position=2, options=second_options))

    selected_reported = [u for u in selected if u in slot_by_unit]
    postal_by_unit: dict[int, bool] = {
        u: (erg[slot_by_unit[u] * stride1 + panz + 1] == 0) for u in selected_reported
    }
    group_has_postal: set[int] = set()
    unit_groups: dict[int, list[int]] = {u: [] for u in selected_reported}
    if area_name is not None:
        if any(postal_by_unit.values()):
            group_has_postal.add(0)
        for u in selected_reported:
            unit_groups[u].append(0)
    else:
        for gid, _gname, members in groups:
            if any(
                m in slot_by_unit and erg[slot_by_unit[m] * stride1 + panz + 1] == 0
                for m in members
            ):
                group_has_postal.add(gid)
            for m in members:
                if m in unit_groups:
                    unit_groups[m].append(gid)

    notes.append(
        ReadingNote(
            code="source_remark",
            message=(
                f"Area key supplied: {supplied_key!r} was supplied by the caller; "
                f"{filename} carries no regional key."
            ),
            source_ref=filename,
        )
    )

    whole_muni_indices = find_whole_municipality_indices(beznamen, groups)
    units: list[Unit] = []
    stride2 = zwpanz + 2
    for u_idx in selected_reported:
        slot = slot_by_unit[u_idx]
        printed_name = beznamen[u_idx].strip()
        row1 = erg[slot * stride1 : (slot + 1) * stride1]
        voters1 = row1[panz]
        entitled1 = row1[panz + 1]
        src_ref = f"{filename}:beznamen[{u_idx + 1}]"

        raw_number, constituency = extract_unit_code_parts(printed_name)
        kind, number, kind_note = classify_pcwahl_unit_kind(
            printed_name,
            entitled=entitled1,
            number=raw_number,
            is_whole_municipality=u_idx in whole_muni_indices,
            source_ref=src_ref,
        )
        if kind_note is not None:
            notes.append(kind_note)

        postal_mode: PostalMode | None
        if kind == "postal":
            postal_mode = None
        elif voters1 > entitled1:
            postal_mode = None
            notes.append(
                ReadingNote(
                    code="collects_other_postal_votes",
                    message=f"Unit {printed_name!r} has voters ({voters1}) > entitled ({entitled1})",
                    source_ref=src_ref,
                )
            )
        elif any(g in group_has_postal for g in unit_groups.get(u_idx, ())):
            postal_mode = "excluded" if kind == "total" else "separate"
        else:
            postal_mode = None
            notes.append(
                ReadingNote(
                    code="postal_mode_unstated",
                    message=f"File does not state postal-vote coverage for unit {printed_name!r}",
                    source_ref=src_ref,
                )
            )

        votes1 = tuple(OptionVote(option_position=j + 1, votes=row1[j]) for j in range(panz))
        uc_list: list[UnitContestResult] = [
            UnitContestResult(
                contest_kind=first_kind,
                contest_position=1,
                turnout=Turnout(entitled=entitled1, voters=voters1),
                votes=votes1,
            )
        ]
        if has_second:
            row2 = zwerg[slot * stride2 : (slot + 1) * stride2]
            votes2 = tuple(OptionVote(option_position=j + 1, votes=row2[j]) for j in range(zwpanz))
            uc_list.append(
                UnitContestResult(
                    contest_kind="second_vote",
                    contest_position=2,
                    turnout=Turnout(entitled=row2[zwpanz + 1], voters=row2[zwpanz]),
                    votes=votes2,
                )
            )

        area_refs: list[AreaRef] = []
        if is_municipality_key(supplied_key):
            area_refs.append(
                AreaRef(
                    "municipality",
                    supplied_key,
                    area_name or (gemeinde if not is_multi_area else None),
                )
            )
        elif len(supplied_key) == 5:
            area_refs.append(AreaRef("district", supplied_key, gemeinde))
        elif len(supplied_key) == 2:
            area_refs.append(AreaRef("state", supplied_key, gemeinde))
        if constituency is not None and el_kind == "state":
            area_refs.append(AreaRef("state_constituency", constituency, None))

        units.append(
            Unit(
                area_key=supplied_key,
                number=number,
                printed_name=printed_name,
                kind=kind,
                postal_mode=postal_mode,
                source_ref=src_ref,
                areas=tuple(area_refs),
                contests=tuple(uc_list),
                area_key_source="supplied",
            )
        )

    if area_name is not None and not units:
        notes.append(
            ReadingNote(
                code="key_not_found",
                message=f"Area {area_name!r} ({supplied_key}) matched no units in {filename}",
                source_ref=filename,
            )
        )

    printed_totals: list[Unit] = []
    mitsitz = opt_bool_var(assigns, "mitsitz", filename=filename)
    if area_name is None and mitsitz and "sitze" in assigns:
        sitze, sitze_line = req_int_array(assigns, "sitze", filename=filename)
        if len(sitze) < panz:
            raise refusal(
                "array_length_mismatch",
                f"{filename}:line {sitze_line}",
                f"sitze has {len(sitze)} entries, expected at least panz={panz}",
            )
        seat_opts = tuple(OptionSeat(option_position=j + 1, seats=sitze[j]) for j in range(panz))
        seat_ref = f"{filename}:line {sitze_line}"
        notes.append(
            ReadingNote(
                code="postal_mode_unstated",
                message="Whole-election seat allocation carries no postal-vote coverage flag",
                source_ref=seat_ref,
            )
        )
        printed_totals.append(
            Unit(
                area_key=supplied_key,
                number="",
                printed_name=gemeinde,
                kind="total",
                postal_mode=None,
                source_ref=seat_ref,
                areas=(),
                contests=(
                    UnitContestResult(
                        contest_kind=first_kind,
                        contest_position=1,
                        turnout=Turnout(),
                        votes=(),
                        seats=SeatAllocation(regular=None, awarded=None, options=seat_opts),
                    ),
                ),
                area_key_source="supplied",
            )
        )

    return Reading(
        document=DocumentMeta(sha256=digest, filename=filename, publisher_url=publisher_url),
        election=ElectionMeta(kind=el_kind, election_date=el_date, year=el_year, round=None),
        result_status=result_status,
        contests=tuple(contests),
        units=tuple(units),
        printed_totals=tuple(printed_totals),
        notes=tuple(notes),
    )


def read_pcwahl_js(
    path: Path,
    *,
    key: str | None = None,
    area_name: str | None = None,
    publisher_url: str | None = None,
    limits: LocalReaderLimits = DEFAULT_LOCAL_LIMITS,
) -> Reading:
    """Read a standalone PC-Wahl JavaScript data file without executing any code."""
    raw, digest = read_bounded_bytes(path, limits=limits)
    text = decode_text_checked(raw, filename=path.name, limits=limits)
    tokens = tokenize_js(text, filename=path.name, limits=limits)
    assigns = parse_pcwahl_assignments(tokens, filename=path.name)
    return _parse_pcwahl_core(
        filename=path.name,
        digest=digest,
        assigns=assigns,
        select_options={},
        key=key,
        area_name=area_name,
        publisher_url=publisher_url,
        limits=limits,
    )


def read_pcwahl_html(
    path: Path,
    *,
    key: str | None = None,
    area_name: str | None = None,
    publisher_url: str | None = None,
    limits: LocalReaderLimits = DEFAULT_LOCAL_LIMITS,
) -> Reading:
    """Read an HTML page embedding PC-Wahl JS arrays without executing scripts or following URLs."""
    raw, digest = read_bounded_bytes(path, limits=limits)
    charset = detect_declared_charset(raw)
    text = decode_text_checked(raw, filename=path.name, limits=limits, declared_charset=charset)
    extractor = PcWahlHtmlExtractor(filename=path.name, limits=limits)
    extractor.feed(text)
    extractor.close()
    if not extractor.scripts:
        raise refusal(
            "missing_inline_script", path.name, "HTML page contains no inline <script> data"
        )

    all_tokens = []
    for start_line, body in extractor.scripts:
        script_tokens = tokenize_js(
            body,
            filename=path.name,
            line_offset=start_line - 1,
            limits=limits,
        )
        if len(all_tokens) + len(script_tokens) > limits.max_tokens:
            raise refusal(
                "token_limit",
                f"{path.name}:line {start_line}",
                f"combined script token count exceeds limit {limits.max_tokens}",
            )
        all_tokens.extend(script_tokens)

    assigns = parse_pcwahl_assignments(all_tokens, filename=path.name)
    return _parse_pcwahl_core(
        filename=path.name,
        digest=digest,
        assigns=assigns,
        select_options=extractor.select_options,
        key=key,
        area_name=area_name,
        publisher_url=publisher_url,
        limits=limits,
    )
