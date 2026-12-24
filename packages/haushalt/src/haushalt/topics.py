"""Curated everyday topic validation and aggregation for ``GET /v1/budget/{ars}/topics``.

Pure functions over an in-memory :class:`haushalt.answers.PublishedRelease` (and a
loader-based variant for fixture generation without a database):

- Reads curated topic declarations parsed from ``instances/<name>/topics.toml``
  (stored in ``published.haushalt_topic`` during :func:`haushalt.release.release`).
- Validates during release that every configured ``codes``, ``unit_names``, and
  ``items`` selector matches at least one node / non-zero account line; dead
  entries abort the release before commit.
- Resolves matched task-lens nodes with ancestor-dominance deduplication (zero
  double counting), computes own income and municipal subsidy for expense
  topics, extracts account-line breakdowns with the single shared
  preliminary-report tax-overview fallback from :mod:`haushalt.income` (L1),
  aggregates whole-budget interest paid / received / net for interest topics,
  builds parts-level and multi-year supplement summaries, detects composition
  changes across years, and computes the comparable core series and multi-year
  per-item course.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from budget_pdf.account_chart import format_account_label
from haushalt.income import (
    _find_col_index,
    _resolve_unit_account_label,
    resolve_tax_overview_row_fallback,
)
from haushalt.instance import TopicConfig

if TYPE_CHECKING:
    from haushalt.answers import PublishedRelease, PublishedTopicRow

__all__ = [
    "TopicsValidationError",
    "build_topics_answer",
    "build_topics_answer_from_loaders",
    "code_matches_pattern",
    "item_matches_pattern",
    "normalize_printed_label",
    "normalize_search_text",
    "topic_config_from_published_row",
    "unit_name_matches_pattern",
    "validate_topics_against_release",
]

_HYPHEN_CONJ_RE = re.compile(r"([^\W\d_])-(und|oder)\b")
_PAREN_SPACE_RE = re.compile(r"([^\W\d_])\((?![ens]\)|er\)|innen\))")
_MULTI_SPACE_RE = re.compile(r"\s{2,}")
_ALL_DIGITS_RE = re.compile(r"^\d+$")
_NON_ID_CHARS_RE = re.compile(r"[^a-z0-9_-]+", re.IGNORECASE)
_CODE_SUFFIX_WILDCARD_RE = re.compile(r"\.(?:x|\*)$", re.IGNORECASE)
_CORE_KEY_CODE_RE = re.compile(r"^(?:unit|code):([^:]+)")


class TopicsValidationError(ValueError):
    """Raised when ``topics.toml`` contains dead selectors against a release."""


def normalize_search_text(text: str | None) -> str:
    """Case- and accent-insensitive normalization matching the portal's search matcher."""
    if not text:
        return ""
    folded = text.lower().replace("ß", "ss")
    decomposed = unicodedata.normalize("NFD", folded)
    stripped = "".join(ch for ch in decomposed if not ("\u0300" <= ch <= "\u036f"))
    return re.sub(r"\s+", " ", stripped).strip()


def normalize_printed_label(text: str) -> str:
    """Normalize missing spaces carried over from printed product-framework names."""
    s = text.strip()
    s = _HYPHEN_CONJ_RE.sub(r"\1- \2", s)
    s = _PAREN_SPACE_RE.sub(r"\1 (", s)
    return _MULTI_SPACE_RE.sub(" ", s)


def _de_sort_key(text: str) -> tuple[str, str, str]:
    return (normalize_search_text(text), text.casefold(), text)


def _slugify_key(key: str) -> str:
    return _NON_ID_CHARS_RE.sub("-", key)


def code_matches_pattern(node_code: str | None, pattern: str) -> bool:
    """Return True when ``node_code`` matches a configured framework code pattern."""
    if not node_code:
        return False
    clean_node = node_code.strip().rstrip(".")
    clean_pat = _CODE_SUFFIX_WILDCARD_RE.sub("", pattern.strip()).rstrip(".")
    if not clean_node or not clean_pat:
        return False
    return clean_node == clean_pat or clean_node.startswith(f"{clean_pat}.")


def _matches_whole_phrase(normalized_text: str, normalized_pattern: str) -> bool:
    pat = re.escape(normalized_pattern)
    return (
        re.search(
            rf"(?:^|[^a-z0-9]){pat}(?:en|er|e|n|s)?(?:$|[^a-z0-9])",
            normalized_text,
        )
        is not None
    )


def unit_name_matches_pattern(node: Mapping[str, Any], pattern: str) -> bool:
    """Return True when a unit node matches a configured word/phrase pattern."""
    if node.get("kind") != "unit":
        return False
    norm_pat = normalize_search_text(pattern)
    if not norm_pat:
        return False
    if _matches_whole_phrase(normalize_search_text(str(node.get("label") or "")), norm_pat):
        return True
    unit = node.get("unit")
    return bool(
        isinstance(unit, Mapping)
        and unit.get("name")
        and _matches_whole_phrase(normalize_search_text(str(unit["name"])), norm_pat)
    )


def item_matches_pattern(item_code: str | None, label: str, pattern: str) -> bool:
    """Return True when an account line matches a configured ``items`` selector."""
    clean_pat = pattern.strip()
    if not clean_pat:
        return False
    if _ALL_DIGITS_RE.fullmatch(clean_pat):
        code = (item_code or "").strip()
        return len(code) > 0 and (code == clean_pat or code.startswith(clean_pat))
    norm_pat = normalize_search_text(clean_pat)
    if not norm_pat:
        return False
    return norm_pat in normalize_search_text(label)


def topic_config_from_published_row(row: PublishedTopicRow) -> TopicConfig:
    """Convert a ``published.haushalt_topic`` row into a :class:`TopicConfig`."""
    return TopicConfig(
        id=row.topic_id,
        name_de=row.name_de,
        name_en=row.name_en,
        description_de=row.description_de,
        description_en=row.description_en,
        measure=row.measure,
        synonyms_de=row.synonyms_de,
        synonyms_en=row.synonyms_en,
        codes=row.codes,
        unit_names=row.unit_names,
        items=row.items,
        items_group_rest=row.items_group_rest,
        featured=row.featured,
        link_development=row.link_development,
    )


def _sum_amounts(values: Sequence[int | None]) -> int | None:
    total = 0
    has_any = False
    for val in values:
        if val is not None:
            total += int(val)
            has_any = True
    return total if has_any else None


@dataclass(frozen=True)
class _LensIndex:
    root: Mapping[str, Any]
    by_id: dict[str, Mapping[str, Any]]
    children_by_parent: dict[str, list[Mapping[str, Any]]]


def _index_lens_tree(tree: Mapping[str, Any] | None) -> _LensIndex | None:
    if not tree:
        return None
    nodes = tree.get("nodes") or ()
    if not nodes:
        return None
    by_id: dict[str, Mapping[str, Any]] = {}
    children_by_parent: dict[str, list[Mapping[str, Any]]] = {}
    root: Mapping[str, Any] | None = None
    for node in nodes:
        nid = str(node["id"])
        by_id[nid] = node
        if node.get("kind") == "root":
            root = node
        parent = node.get("parent")
        if parent is not None:
            children_by_parent.setdefault(str(parent), []).append(node)
    if root is None:
        root = nodes[0]
    return _LensIndex(root=root, by_id=by_id, children_by_parent=children_by_parent)


def _get_trail(index: _LensIndex, node_id: str) -> list[Mapping[str, Any]]:
    trail: list[Mapping[str, Any]] = []
    cur: str | None = node_id
    seen: set[str] = set()
    while cur is not None and cur not in seen:
        seen.add(cur)
        node = index.by_id.get(cur)
        if node is None:
            break
        trail.append(node)
        parent = node.get("parent")
        cur = None if parent is None else str(parent)
    trail.reverse()
    return trail


def _get_col_figure_index(figures: Sequence[Mapping[str, Any]], fiscal_year: int, role: str) -> int:
    for idx, fig in enumerate(figures):
        if fig.get("fiscal_year") == fiscal_year and fig.get("role") == role:
            return idx
    return -1


def _get_col_figure(
    node: Mapping[str, Any], fiscal_year: int, role: str
) -> Mapping[str, Any] | None:
    for fig in node.get("figures") or ():
        if fig.get("fiscal_year") == fiscal_year and fig.get("role") == role:
            return fig
    return None


def _is_moved_zero_unit(node: Mapping[str, Any], expenses: int | None) -> bool:
    if node.get("kind") != "unit":
        return False
    unit = node.get("unit")
    if not isinstance(unit, Mapping) or not unit.get("moved_to"):
        return False
    return expenses is None or expenses == 0


def _single_page_or_none(pages: Sequence[int | None]) -> int | None:
    if not pages:
        return None
    if any(p is None for p in pages):
        return None
    distinct = {int(p) for p in pages if p is not None}
    return next(iter(distinct)) if len(distinct) == 1 else None


@dataclass(frozen=True)
class _NodeInterestPaidSupp:
    in_force: int | None
    original: int | None
    changed: bool
    supplement_number: int | None
    supplement_sha256: str | None
    supplement_page: int | None
    original_page: int | None
    derived: bool


def _extract_node_interest_paid_supplement(
    node: Mapping[str, Any] | None, fiscal_year: int, role: str
) -> _NodeInterestPaidSupp | None:
    if not node:
        return None
    kinds = node.get("kinds") or ()
    if not kinds:
        return None
    col_idx = _get_col_figure_index(node.get("figures") or (), fiscal_year, role)
    if col_idx == -1:
        return None

    in_force_sum = 0
    has_in_force = False
    orig_sum = 0
    has_orig = False
    any_replaced_diff = False
    top_rep: Mapping[str, Any] | None = None
    any_derived = False
    all_derived = True
    supp_pages: list[int | None] = []
    orig_pages: list[int | None] = []

    for kind in kinds:
        if kind.get("block") != "financial" or kind.get("sign") != -1:
            continue
        amounts = kind.get("amounts") or ()
        in_force = amounts[col_idx] if col_idx < len(amounts) else None
        replaced_list = kind.get("replaced") or ()
        rep = replaced_list[col_idx] if col_idx < len(replaced_list) else None
        original = rep.get("amount_eur") if isinstance(rep, Mapping) else in_force
        if in_force is not None:
            in_force_sum += int(in_force)
            has_in_force = True
        if original is not None:
            orig_sum += int(original)
            has_orig = True
        if isinstance(rep, Mapping) and in_force != rep.get("amount_eur"):
            any_replaced_diff = True
            if top_rep is None or int(rep["supplement"]) > int(top_rep["supplement"]):
                top_rep = rep
            is_derived = bool(rep.get("derived"))
            if is_derived:
                any_derived = True
            else:
                all_derived = False
                supp_pages.append(
                    None if rep.get("supplement_page") is None else int(rep["supplement_page"])
                )
            orig_pages.append(None if rep.get("page") is None else int(rep["page"]))

    if not has_in_force and not has_orig:
        return None
    in_force_val = in_force_sum if has_in_force else None
    orig_val = orig_sum if has_orig else None
    return _NodeInterestPaidSupp(
        in_force=in_force_val,
        original=orig_val,
        changed=any_replaced_diff and in_force_val != orig_val,
        supplement_number=None if top_rep is None else int(top_rep["supplement"]),
        supplement_sha256=(
            None
            if top_rep is None or not top_rep.get("supplement_document_sha256")
            else str(top_rep["supplement_document_sha256"])
        ),
        supplement_page=_single_page_or_none(supp_pages),
        original_page=_single_page_or_none(orig_pages),
        derived=any_derived and all_derived,
    )


def _extract_node_financial_interest(
    node: Mapping[str, Any] | None, fiscal_year: int, role: str
) -> tuple[int | None, int | None]:
    if not node:
        return (None, None)
    kinds = node.get("kinds") or ()
    if not kinds:
        return (None, None)
    col_idx = _get_col_figure_index(node.get("figures") or (), fiscal_year, role)
    if col_idx == -1:
        return (None, None)
    paid_info = _extract_node_interest_paid_supplement(node, fiscal_year, role)
    paid = paid_info.in_force if paid_info is not None else None
    received_sum = 0
    has_received = False
    for kind in kinds:
        if kind.get("block") != "financial" or kind.get("sign") != 1:
            continue
        amounts = kind.get("amounts") or ()
        amt = amounts[col_idx] if col_idx < len(amounts) else None
        if amt is None:
            continue
        received_sum += int(amt)
        has_received = True
    return (paid, received_sum if has_received else None)


def _extract_accounts_interest(
    accounts: Mapping[str, Any] | None,
) -> tuple[int | None, int | None]:
    if not accounts:
        return (None, None)
    result_kinds = accounts.get("result") or ()
    if not result_kinds:
        return (None, None)
    fy = accounts.get("fiscal_year")
    if fy is None:
        return (None, None)
    col_idx = _find_col_index(accounts.get("columns") or (), int(fy), "actual")
    if col_idx == -1:
        return (None, None)
    paid_sum = 0
    has_paid = False
    received_sum = 0
    has_received = False
    for kind in result_kinds:
        if kind.get("block") != "financial":
            continue
        amounts = kind.get("amounts") or ()
        amt = amounts[col_idx] if col_idx < len(amounts) else None
        if amt is None:
            continue
        if kind.get("sign") == -1:
            paid_sum += int(amt)
            has_paid = True
        elif kind.get("sign") == 1:
            received_sum += int(amt)
            has_received = True
    return (paid_sum if has_paid else None, received_sum if has_received else None)


def _node_code(node: Mapping[str, Any]) -> str | None:
    raw = node.get("code")
    if raw:
        return str(raw)
    unit = node.get("unit")
    if isinstance(unit, Mapping) and unit.get("code"):
        return str(unit["code"])
    return None


def _canonical_part_key(node: Mapping[str, Any], code: str | None) -> str:
    if node.get("kind") in ("area", "group"):
        return f"code:{code.strip()}" if code and code.strip() else f"node:{node['id']}"
    clean_code = (code or "").strip()
    return f"unit:{clean_code}:{normalize_search_text(str(node.get('label') or ''))}"


def _collect_topic_matched_nodes(
    topic: TopicConfig, index: _LensIndex | None, fiscal_year: int, role: str
) -> tuple[list[Mapping[str, Any]], set[str]]:
    if index is None:
        return ([], set())
    if topic.measure == "interest":
        kept: list[Mapping[str, Any]] = []
        covered: set[str] = set()
        for node in index.by_id.values():
            if node.get("kind") == "root":
                continue
            code = _node_code(node)
            if any(code_matches_pattern(code, pat) for pat in topic.codes):
                covered.add(str(node["id"]))
            if node.get("kind") != "unit":
                continue
            if index.children_by_parent.get(str(node["id"])):
                continue
            paid, _ = _extract_node_financial_interest(node, fiscal_year, role)
            if paid is None or paid <= 0:
                continue
            covered.add(str(node["id"]))
            kept.append(node)
        return (kept, covered)

    matched_ids: set[str] = set()
    for node in index.by_id.values():
        if node.get("kind") == "root":
            continue
        fig = _get_col_figure(node, fiscal_year, role)
        node_expenses = None if fig is None else fig.get("expenses")
        if _is_moved_zero_unit(node, None if node_expenses is None else int(node_expenses)):
            continue
        code = _node_code(node)
        by_code = any(code_matches_pattern(code, pat) for pat in topic.codes)
        by_name = not by_code and any(
            unit_name_matches_pattern(node, pat) for pat in topic.unit_names
        )
        if by_code or by_name:
            matched_ids.add(str(node["id"]))

    if not matched_ids:
        return ([], set())

    # Ancestor-dominance deduplication: walk tree order (not set order) so output is
    # deterministic across PYTHONHASHSEED values.
    kept_nodes: list[Mapping[str, Any]] = []
    for node in index.by_id.values():
        if str(node["id"]) not in matched_ids:
            continue
        anc = node.get("parent")
        shadowed = False
        while anc is not None:
            anc_id = str(anc)
            if anc_id in matched_ids:
                shadowed = True
                break
            anc_node = index.by_id.get(anc_id)
            anc = None if anc_node is None else anc_node.get("parent")
        if not shadowed:
            kept_nodes.append(node)

    covered_ids: set[str] = set()

    def _walk(nid: str) -> None:
        covered_ids.add(nid)
        for child in index.children_by_parent.get(nid, ()):
            _walk(str(child["id"]))

    for node in kept_nodes:
        _walk(str(node["id"]))

    return (kept_nodes, covered_ids)


@dataclass(frozen=True)
class _ResolvedPart:
    node: Mapping[str, Any]
    code: str | None
    area_code: str | None
    area_label: str | None
    canonical_key: str
    income: int | None
    expenses: int | None
    result: int | None
    original_income: int | None
    original_expenses: int | None
    replaced_supplement: int | None
    replaced_derived: bool
    replaced_page: int | None
    replaced_supplement_page: int | None

    def measure_val(self, measure: str) -> int | None:
        return self.income if measure == "income" else self.expenses

    def to_dict(self) -> dict[str, Any]:
        unit = self.node.get("unit")
        is_unit = isinstance(unit, Mapping)
        return {
            "id": str(self.node["id"]),
            "kind": str(self.node["kind"]),
            "code": self.code,
            "label": str(self.node.get("label") or ""),
            "unit_slug": str(unit["slug"]) if is_unit and unit.get("slug") else None,
            "unit_key": str(unit["key"]) if is_unit and unit.get("key") is not None else None,
            "unit_name": str(unit["name"]) if is_unit and unit.get("name") else None,
            "building_for": str(unit["building_for"])
            if is_unit and unit.get("building_for")
            else None,
            "area_code": self.area_code,
            "area_label": self.area_label,
            "canonical_key": self.canonical_key,
            "income_eur": self.income,
            "expenses_eur": self.expenses,
            "result_eur": self.result,
            "original_income_eur": self.original_income,
            "original_expenses_eur": self.original_expenses,
            "replaced_supplement": self.replaced_supplement,
            "replaced_derived": self.replaced_derived,
            "replaced_page": self.replaced_page,
            "replaced_supplement_page": self.replaced_supplement_page,
        }


@dataclass(frozen=True)
class _ResolvedTopic:
    parts: tuple[_ResolvedPart, ...]
    kept_nodes: tuple[Mapping[str, Any], ...]
    total_income: int | None
    total_expenses: int | None
    total_result: int | None
    total_subsidy: int | None
    covered_node_ids: tuple[str, ...]
    leaf_unit_slugs: tuple[str, ...]

    def primary_total(self, measure: str) -> int | None:
        return self.total_income if measure == "income" else self.total_expenses


def _collect_leaf_units(
    parts: Sequence[_ResolvedPart], index: _LensIndex
) -> list[Mapping[str, Any]]:
    units: list[Mapping[str, Any]] = []
    seen: set[str] = set()

    def _walk(node: Mapping[str, Any]) -> None:
        nid = str(node["id"])
        children = index.children_by_parent.get(nid, ())
        unit = node.get("unit")
        if node.get("kind") == "unit" and isinstance(unit, Mapping) and not children:
            slug = str(unit.get("slug") or "")
            if slug and slug not in seen:
                seen.add(slug)
                units.append(node)
            return
        for child in children:
            _walk(child)

    for part in parts:
        _walk(part.node)
    return units


def _resolve_topic_parts(
    topic: TopicConfig, index: _LensIndex | None, fiscal_year: int, role: str
) -> _ResolvedTopic:
    empty = _ResolvedTopic(
        parts=(),
        kept_nodes=(),
        total_income=None,
        total_expenses=None,
        total_result=None,
        total_subsidy=None,
        covered_node_ids=(),
        leaf_unit_slugs=(),
    )
    if index is None:
        return empty

    measure = topic.measure
    kept_nodes, covered_ids = _collect_topic_matched_nodes(topic, index, fiscal_year, role)

    if measure == "interest":
        root_paid, root_received = _extract_node_financial_interest(index.root, fiscal_year, role)
        paying_parts: list[_ResolvedPart] = []
        for node in kept_nodes:
            code = _node_code(node)
            unit_paid, unit_received = _extract_node_financial_interest(node, fiscal_year, role)
            paid_supp = _extract_node_interest_paid_supplement(node, fiscal_year, role)
            trail = _get_trail(index, str(node["id"]))
            area_node = next((step for step in trail if step.get("kind") == "area"), None)
            paid_val = unit_paid or 0
            paying_parts.append(
                _ResolvedPart(
                    node=node,
                    code=code,
                    area_code=str(area_node["code"])
                    if area_node and area_node.get("code")
                    else None,
                    area_label=normalize_printed_label(str(area_node["label"]))
                    if area_node and area_node.get("label")
                    else None,
                    canonical_key=_canonical_part_key(node, code),
                    income=unit_received,
                    expenses=unit_paid,
                    result=unit_received - paid_val if unit_received is not None else None,
                    original_income=None,
                    original_expenses=(
                        paid_supp.original if paid_supp and paid_supp.changed else None
                    ),
                    replaced_supplement=(
                        paid_supp.supplement_number if paid_supp and paid_supp.changed else None
                    ),
                    replaced_derived=bool(paid_supp.derived) if paid_supp else False,
                    replaced_page=paid_supp.original_page if paid_supp else None,
                    replaced_supplement_page=paid_supp.supplement_page if paid_supp else None,
                )
            )
        paying_parts.sort(key=lambda p: (-(p.expenses or 0), _de_sort_key(str(p.node["label"]))))
        sum_paying = _sum_amounts([p.expenses for p in paying_parts if p.expenses is not None])
        total_paid = root_paid if root_paid is not None and root_paid > 0 else sum_paying
        if total_paid is None or total_paid <= 0:
            return empty
        total_net = root_received - total_paid if root_received is not None else None
        leaf_slugs = tuple(
            str(u["unit"]["slug"])
            for u in _collect_leaf_units(paying_parts, index)
            if isinstance(u.get("unit"), Mapping) and u["unit"].get("slug")
        )
        return _ResolvedTopic(
            parts=tuple(paying_parts),
            kept_nodes=tuple(kept_nodes),
            total_income=root_received,
            total_expenses=total_paid,
            total_result=total_net,
            total_subsidy=None,
            covered_node_ids=tuple(sorted(covered_ids)),
            leaf_unit_slugs=leaf_slugs,
        )

    if not kept_nodes:
        return empty

    parts_list: list[_ResolvedPart] = []
    for node in kept_nodes:
        fig = _get_col_figure(node, fiscal_year, role)
        inc = None if fig is None or fig.get("income") is None else int(fig["income"])
        exp = None if fig is None or fig.get("expenses") is None else int(fig["expenses"])
        res = None if fig is None or fig.get("result") is None else int(fig["result"])
        if measure == "income":
            if inc == 0:
                continue
        else:
            if exp == 0 and (inc is None or inc == 0):
                continue

        rep = fig.get("replaced") if isinstance(fig, Mapping) else None
        is_rep = isinstance(rep, Mapping)
        trail = _get_trail(index, str(node["id"]))
        area_node = next((step for step in trail if step.get("kind") == "area"), None)
        code = _node_code(node)
        parts_list.append(
            _ResolvedPart(
                node=node,
                code=code,
                area_code=str(area_node["code"]) if area_node and area_node.get("code") else None,
                area_label=normalize_printed_label(str(area_node["label"]))
                if area_node and area_node.get("label")
                else None,
                canonical_key=_canonical_part_key(node, code),
                income=inc,
                expenses=exp,
                result=res,
                original_income=(
                    None if not is_rep or rep.get("income") is None else int(rep["income"])
                ),
                original_expenses=(
                    None if not is_rep or rep.get("expenses") is None else int(rep["expenses"])
                ),
                replaced_supplement=(
                    None if not is_rep or rep.get("supplement") is None else int(rep["supplement"])
                ),
                replaced_derived=bool(rep.get("derived")) if is_rep else False,
                replaced_page=None if not is_rep or rep.get("page") is None else int(rep["page"]),
                replaced_supplement_page=(
                    None
                    if not is_rep or rep.get("supplement_page") is None
                    else int(rep["supplement_page"])
                ),
            )
        )

    def _part_sort_key(part: _ResolvedPart) -> tuple[int, int, tuple[str, str, str]]:
        val = part.measure_val(measure)
        if val is None:
            return (1, 0, _de_sort_key(str(part.node["label"])))
        return (0, -val, _de_sort_key(str(part.node["label"])))

    parts_list.sort(key=_part_sort_key)

    total_income = _sum_amounts([p.income for p in parts_list])
    total_expenses = _sum_amounts([p.expenses for p in parts_list])
    total_result = _sum_amounts([p.result for p in parts_list])
    total_subsidy = (
        total_expenses - total_income
        if measure == "expenses"
        and not topic.items
        and total_expenses is not None
        and total_income is not None
        else None
    )
    leaf_slugs = tuple(
        str(u["unit"]["slug"])
        for u in _collect_leaf_units(parts_list, index)
        if isinstance(u.get("unit"), Mapping) and u["unit"].get("slug")
    )
    return _ResolvedTopic(
        parts=tuple(parts_list),
        kept_nodes=tuple(kept_nodes),
        total_income=total_income,
        total_expenses=total_expenses,
        total_result=total_result,
        total_subsidy=total_subsidy,
        covered_node_ids=tuple(sorted(covered_ids)),
        leaf_unit_slugs=leaf_slugs,
    )


def _is_line_for_topic_measure(line: Mapping[str, Any], measure: str) -> bool:
    block = line.get("block")
    if measure == "income":
        return block == "ordinary_income"
    return block == "ordinary_expenses"


def _pick_detailed_tables_by_row(
    detail: Mapping[str, Any], measure: str
) -> dict[int, Mapping[str, Any]]:
    by_row: dict[int, Mapping[str, Any]] = {}
    for tbl in detail.get("tables") or ():
        if tbl.get("statement") != "result":
            continue
        for line in tbl.get("lines") or ():
            if line.get("item") is None or line.get("breakdown") is False:
                continue
            if not _is_line_for_topic_measure(line, measure):
                continue
            row_no = int(line["row"])
            existing = by_row.get(row_no)
            if existing is None or (tbl.get("detailed") and not existing.get("detailed")):
                by_row[row_no] = tbl
    return by_row


def _find_row_header_for_col(
    detail: Mapping[str, Any],
    preferred_table: Mapping[str, Any],
    row_no: int,
    fiscal_year: int,
    role: str,
) -> tuple[Mapping[str, Any], Mapping[str, Any], int] | None:
    tables = [preferred_table] + [
        t
        for t in detail.get("tables") or ()
        if t is not preferred_table and t.get("statement") == "result"
    ]
    fallback: tuple[Mapping[str, Any], Mapping[str, Any], int] | None = None
    for tbl in tables:
        col_idx = _find_col_index(tbl.get("columns") or (), fiscal_year, role)
        if col_idx == -1:
            continue
        line = next(
            (
                ln
                for ln in tbl.get("lines") or ()
                if ln.get("row") == row_no and ln.get("item") is None
            ),
            None,
        )
        if line is None:
            continue
        amounts = line.get("amounts") or ()
        if col_idx < len(amounts) and amounts[col_idx] is not None:
            return (line, tbl, col_idx)
        if fallback is None:
            fallback = (line, tbl, col_idx)
    return fallback


def _chart_format_for_line(
    item_code: str,
    label: str,
    display_label: str | None = None,
    label_truncated: bool | None = None,
) -> tuple[str | None, bool]:
    if display_label is not None and label_truncated is not None:
        return (display_label, bool(label_truncated))
    fmt = format_account_label(item_code or None, label)
    return (fmt.display_label, fmt.label_truncated)


def _sum_topic_row_headers(
    leaf_units: Sequence[Mapping[str, Any]],
    details_by_slug: Mapping[str, Mapping[str, Any]],
    target_row: int,
    target_block: str | None,
    target_slug_en: str | None,
    fiscal_year: int,
    role: str,
) -> tuple[int | None, str | None]:
    total = 0
    has_any = False
    row_label: str | None = None
    for unit_node in leaf_units:
        unit = unit_node.get("unit")
        if not isinstance(unit, Mapping) or not unit.get("slug"):
            continue
        detail = details_by_slug.get(str(unit["slug"]))
        if not detail:
            continue
        for tbl in detail.get("tables") or ():
            if tbl.get("statement") != "result":
                continue
            col_idx = _find_col_index(tbl.get("columns") or (), fiscal_year, role)
            if col_idx == -1:
                continue
            hdr = None
            if target_block and target_slug_en:
                hdr = next(
                    (
                        ln
                        for ln in tbl.get("lines") or ()
                        if ln.get("item") is None
                        and ln.get("block") == target_block
                        and ln.get("slug_en") == target_slug_en
                    ),
                    None,
                )
            if hdr is None:
                hdr = next(
                    (
                        ln
                        for ln in tbl.get("lines") or ()
                        if ln.get("item") is None and ln.get("row") == target_row
                    ),
                    None,
                )
            if hdr is None:
                continue
            amounts = hdr.get("amounts") or ()
            val = amounts[col_idx] if col_idx < len(amounts) else None
            if val is not None:
                total += int(val)
                has_any = True
                if row_label is None and hdr.get("label"):
                    row_label = normalize_printed_label(str(hdr["label"]))
                break
    return (total if has_any else None, row_label)


def _extract_topic_account_parts(
    *,
    topic: TopicConfig,
    resolved: _ResolvedTopic,
    index: _LensIndex,
    details_by_slug: Mapping[str, Mapping[str, Any]],
    fiscal_year: int,
    role: str,
    plan_year: int,
    tax_overview: Mapping[str, Any] | None,
) -> dict[str, Any] | None:
    patterns = topic.items
    if not patterns:
        return None
    leaf_units = _collect_leaf_units(resolved.parts, index)
    if not leaf_units:
        return None

    matched_by_key: dict[str, dict[str, Any]] = {}
    unmatched_lines: list[dict[str, Any]] = []
    row_fallback_by_key: dict[str, dict[str, Any]] = {}
    cut_to_zero_by_key: dict[str, dict[str, Any]] = {}
    dropped_original_items: list[dict[str, Any]] = []
    covered_rows_set: set[int] = set()
    covered_block_slugs_map: dict[str, dict[str, str]] = {}
    sources_by_slug: dict[str, dict[str, Any]] = {}
    has_any_detailed_line = False
    has_partial_dropped_row = False
    dropped_supplement_number: int | None = None
    changed_supplement_number: int | None = None
    unreported_count = 0
    items_original_sum = 0
    items_had_replaced = False
    accepted_tov_rows: set[int] = set()
    exact_printed_row_diffs: dict[int, int] = {}
    all_overview_rows_have_exact_printed_total = True
    has_calculated_remainder = False
    tax_overview_source: dict[str, Any] | None = None

    leaf_details: list[Mapping[str, Any]] = []
    for unit_node in leaf_units:
        unit = unit_node.get("unit")
        if isinstance(unit, Mapping) and unit.get("slug"):
            det = details_by_slug.get(str(unit["slug"]))
            if det is not None:
                leaf_details.append(det)
    target_section = "revenue" if topic.measure == "income" else "levy"

    def _record_covered_row(row_no: int, line: Mapping[str, Any] | None = None) -> None:
        covered_rows_set.add(row_no)
        if line and line.get("block") and line.get("slug_en"):
            k = f"{line['block']}:{line['slug_en']}"
            if k not in covered_block_slugs_map:
                covered_block_slugs_map[k] = {
                    "block": str(line["block"]),
                    "slug_en": str(line["slug_en"]),
                }

    def _touch_source(
        detail: Mapping[str, Any], unit_node: Mapping[str, Any], page: int | None
    ) -> None:
        unit_meta = detail["unit"]
        slug = str(unit_meta["slug"])
        entry = sources_by_slug.get(slug)
        if entry is None:
            new_entry: dict[str, Any] = {
                "slug": slug,
                "code": unit_meta.get("code") or _node_code(unit_node),
                "name": str(unit_meta.get("name") or ""),
                "pages": set(),
                "has_null_page": False,
            }
            sources_by_slug[slug] = new_entry
            entry = new_entry
        if page is None:
            entry["has_null_page"] = True
        elif page > 0:
            entry["pages"].add(int(page))

    def _record_account_line(
        *,
        item_code: str,
        label: str,
        display_label: str | None,
        label_truncated: bool | None,
        amount: int,
        original_amount: int,
        row_no: int,
        row_meta_line: Mapping[str, Any] | None,
        detail: Mapping[str, Any],
        unit_node: Mapping[str, Any],
        page: int | None,
    ) -> None:
        matched = any(item_matches_pattern(item_code or None, label, pat) for pat in patterns)
        if matched:
            _record_covered_row(row_no, row_meta_line)
            disp_lbl, is_trunc = _chart_format_for_line(
                item_code, label, display_label, label_truncated
            )
            norm_lbl = normalize_printed_label(label)
            key = f"item:{item_code}" if item_code else f"lbl:{normalize_search_text(norm_lbl)}"
            line_page = int(page) if page is not None else 0
            _touch_source(detail, unit_node, page)
            prev = matched_by_key.get(key)
            if prev is not None:
                prev["amount_eur"] += amount
                if line_page > 0 and line_page not in prev["pages"]:
                    prev["pages"].append(line_page)
            else:
                unit_meta = detail["unit"]
                matched_by_key[key] = {
                    "id": _slugify_key(key),
                    "key": key,
                    "item": item_code,
                    "label": norm_lbl,
                    "display_label": disp_lbl,
                    "label_truncated": is_trunc,
                    "amount_eur": amount,
                    "row": row_no,
                    "block": str(row_meta_line["block"])
                    if row_meta_line and row_meta_line.get("block")
                    else None,
                    "slug_en": str(row_meta_line["slug_en"])
                    if row_meta_line and row_meta_line.get("slug_en")
                    else None,
                    "unit_slug": str(unit_meta["slug"]),
                    "unit_code": unit_meta.get("code") or _node_code(unit_node),
                    "unit_name": str(unit_meta.get("name") or ""),
                    "pages": [line_page] if line_page > 0 else [],
                    "is_other_group": False,
                    "grouped_count": 1,
                    "is_row_fallback": False,
                    "original_row_amount_eur": None,
                    "supplement_number": None,
                    "supplement_page": None,
                    "original_page": None,
                }
        elif topic.items_group_rest:
            _record_covered_row(row_no, row_meta_line)
            line_page = int(page) if page is not None else 0
            _touch_source(detail, unit_node, page)
            unmatched_lines.append(
                {
                    "amount": amount,
                    "original_amount": original_amount,
                    "unit_slug": str(detail["unit"]["slug"]),
                    "page": line_page,
                }
            )

    def _matched_unit_rows_for_row(
        row_no: int,
    ) -> list[tuple[Mapping[str, Any], Mapping[str, Any], int]]:
        rows_out: list[tuple[Mapping[str, Any], Mapping[str, Any], int]] = []
        for det in leaf_details:
            tbls = _pick_detailed_tables_by_row(det, topic.measure)
            tbl = tbls.get(row_no)
            if tbl is not None:
                rows_out.append((det, tbl, row_no))
        return rows_out

    for unit_node in leaf_units:
        unit = unit_node.get("unit")
        if not isinstance(unit, Mapping) or not unit.get("slug"):
            continue
        detail = details_by_slug.get(str(unit["slug"]))
        if detail is None:
            continue

        tables_by_row = _pick_detailed_tables_by_row(detail, topic.measure)
        for row_no, table in tables_by_row.items():
            col_idx = _find_col_index(table.get("columns") or (), fiscal_year, role)
            if col_idx == -1:
                continue
            item_lines = [
                ln
                for ln in table.get("lines") or ()
                if ln.get("row") == row_no
                and ln.get("item") is not None
                and ln.get("breakdown") is not False
            ]
            if not item_lines:
                continue
            has_any_detailed_line = True

            has_any_reported = any(
                (ln.get("amounts")[col_idx] if col_idx < len(ln.get("amounts") or ()) else None)
                is not None
                for ln in item_lines
            )

            if not has_any_reported:
                matched_rows_for_tov = _matched_unit_rows_for_row(row_no)
                accepted = (
                    resolve_tax_overview_row_fallback(
                        tax_overview=tax_overview,
                        matched_unit_rows=matched_rows_for_tov,
                        fiscal_year=fiscal_year,
                        role=role,
                        plan_year=plan_year,
                        section=target_section,
                    )
                    if tax_overview is not None and role == "plan"
                    else None
                )
                details_with_rows = [(d, r) for d, _, r in matched_rows_for_tov]

                if accepted is not None and accepted.kind == "full":
                    row_supp_num: int | None = int(accepted.meta["supplement"])
                    for ln in item_lines:
                        reps = ln.get("replaced") or ()
                        rep = reps[col_idx] if col_idx < len(reps) else None
                        if isinstance(rep, Mapping) and (
                            row_supp_num is None or int(rep["supplement"]) > row_supp_num
                        ):
                            row_supp_num = int(rep["supplement"])
                        orig_amt = rep.get("amount_eur") if isinstance(rep, Mapping) else None
                        matched = any(
                            item_matches_pattern(
                                str(ln.get("item") or ""), str(ln.get("label") or ""), pat
                            )
                            for pat in patterns
                        )
                        if (
                            orig_amt is not None
                            and int(orig_amt) != 0
                            and (matched or topic.items_group_rest)
                        ):
                            items_had_replaced = True
                            items_original_sum += int(orig_amt)
                    if row_supp_num is not None and (
                        dropped_supplement_number is None
                        or row_supp_num > dropped_supplement_number
                    ):
                        dropped_supplement_number = row_supp_num
                    if row_no not in accepted_tov_rows:
                        accepted_tov_rows.add(row_no)
                        if tax_overview_source is None:
                            tax_overview_source = accepted.meta
                        unit_page = accepted.unit_pages[0] if accepted.unit_pages else 0
                        all_row_lines_included = topic.items_group_rest or all(
                            any(
                                item_matches_pattern(
                                    str(ov_ln.get("account") or "") or None,
                                    _resolve_unit_account_label(
                                        details_with_rows,
                                        ov_ln.get("account"),
                                        str(ov_ln.get("label_de") or ""),
                                    ),
                                    pat,
                                )
                                for pat in patterns
                            )
                            for ov_ln, _ in accepted.lines
                        )
                        if all_row_lines_included:
                            exact_printed_row_diffs[row_no] = (
                                accepted.printed_row_sum - accepted.matched_sum
                            )
                        else:
                            all_overview_rows_have_exact_printed_total = False
                        for ov_ln, obs in accepted.lines:
                            ov_acct = str(ov_ln.get("account") or "")
                            ov_label = _resolve_unit_account_label(
                                details_with_rows,
                                ov_ln.get("account"),
                                str(ov_ln.get("label_de") or ""),
                            )
                            _record_account_line(
                                item_code=ov_acct,
                                label=ov_label,
                                display_label=None,
                                label_truncated=None,
                                amount=int(obs["amount_eur"]),
                                original_amount=int(obs["amount_eur"]),
                                row_no=row_no,
                                row_meta_line=item_lines[0],
                                detail=detail,
                                unit_node=unit_node,
                                page=unit_page if unit_page > 0 else None,
                            )
                    continue

                if accepted is not None and accepted.kind == "partial":
                    matched_ov_lines = [
                        (ov_ln, obs)
                        for ov_ln, obs in accepted.lines
                        if topic.items_group_rest
                        or any(
                            item_matches_pattern(
                                str(ov_ln.get("account") or "") or None,
                                _resolve_unit_account_label(
                                    details_with_rows,
                                    ov_ln.get("account"),
                                    str(ov_ln.get("label_de") or ""),
                                ),
                                pat,
                            )
                            for pat in patterns
                        )
                    ]
                    if matched_ov_lines:
                        row_supp_num = int(accepted.meta["supplement"])
                        for ln in item_lines:
                            reps = ln.get("replaced") or ()
                            rep = reps[col_idx] if col_idx < len(reps) else None
                            if isinstance(rep, Mapping) and (
                                row_supp_num is None or int(rep["supplement"]) > row_supp_num
                            ):
                                row_supp_num = int(rep["supplement"])
                            orig_amt = rep.get("amount_eur") if isinstance(rep, Mapping) else None
                            matched = any(
                                item_matches_pattern(
                                    str(ln.get("item") or ""), str(ln.get("label") or ""), pat
                                )
                                for pat in patterns
                            )
                            if (
                                orig_amt is not None
                                and int(orig_amt) != 0
                                and (matched or topic.items_group_rest)
                            ):
                                items_had_replaced = True
                                items_original_sum += int(orig_amt)
                        if row_supp_num is not None and (
                            dropped_supplement_number is None
                            or row_supp_num > dropped_supplement_number
                        ):
                            dropped_supplement_number = row_supp_num
                        if row_no not in accepted_tov_rows:
                            accepted_tov_rows.add(row_no)
                            if tax_overview_source is None:
                                tax_overview_source = accepted.meta
                            unit_page = accepted.unit_pages[0] if accepted.unit_pages else 0
                            if topic.items_group_rest:
                                exact_printed_row_diffs[row_no] = 0
                            else:
                                all_overview_rows_have_exact_printed_total = False
                            for ov_ln, obs in accepted.lines:
                                ov_acct = str(ov_ln.get("account") or "")
                                ov_label = _resolve_unit_account_label(
                                    details_with_rows,
                                    ov_ln.get("account"),
                                    str(ov_ln.get("label_de") or ""),
                                )
                                _record_account_line(
                                    item_code=ov_acct,
                                    label=ov_label,
                                    display_label=None,
                                    label_truncated=None,
                                    amount=int(obs["amount_eur"]),
                                    original_amount=int(obs["amount_eur"]),
                                    row_no=row_no,
                                    row_meta_line=item_lines[0],
                                    detail=detail,
                                    unit_node=unit_node,
                                    page=unit_page if unit_page > 0 else None,
                                )
                            if accepted.remainder_amount > 0 and topic.items_group_rest:
                                has_calculated_remainder = True
                                _record_covered_row(row_no, item_lines[0])
                                _touch_source(
                                    detail, unit_node, unit_page if unit_page > 0 else None
                                )
                                unmatched_lines.append(
                                    {
                                        "amount": accepted.remainder_amount,
                                        "original_amount": accepted.remainder_amount,
                                        "unit_slug": str(detail["unit"]["slug"]),
                                        "page": unit_page,
                                    }
                                )
                        continue

                dropped_lines = [
                    ln
                    for ln in item_lines
                    if (
                        ln.get("replaced")[col_idx]
                        if ln.get("replaced") and col_idx < len(ln["replaced"])
                        else None
                    )
                    is not None
                ]
                if not dropped_lines:
                    unreported_count += len(item_lines)
                    continue

                # Supplement dropped all single accounts of this row.
                row_hdr = _find_row_header_for_col(detail, table, row_no, fiscal_year, role)
                row_hdr_line = row_hdr[0] if row_hdr is not None else None
                row_hdr_col = row_hdr[2] if row_hdr is not None else -1
                row_in_force = (
                    row_hdr_line["amounts"][row_hdr_col]
                    if row_hdr_line is not None
                    and row_hdr_col < len(row_hdr_line.get("amounts") or ())
                    else None
                )
                row_rep_list = row_hdr_line.get("replaced") if row_hdr_line is not None else None
                row_rep = (
                    row_rep_list[row_hdr_col]
                    if isinstance(row_rep_list, list) and row_hdr_col < len(row_rep_list)
                    else None
                )
                row_original = (
                    row_rep.get("amount_eur") if isinstance(row_rep, Mapping) else row_in_force
                )
                row_label = (
                    normalize_printed_label(str(row_hdr_line.get("label") or ""))
                    if row_hdr_line is not None
                    else None
                )

                topic_orig_sum = 0
                topic_non_zero_orig_count = 0
                unmatched_non_zero_orig_count = 0
                row_supp_num = (
                    int(row_rep["supplement"])
                    if isinstance(row_rep, Mapping) and row_rep.get("supplement") is not None
                    else None
                )
                row_dropped_topic_items: list[dict[str, Any]] = []

                for ln in item_lines:
                    reps = ln.get("replaced") or ()
                    rep = reps[col_idx] if col_idx < len(reps) else None
                    if isinstance(rep, Mapping) and (
                        row_supp_num is None or int(rep["supplement"]) > row_supp_num
                    ):
                        row_supp_num = int(rep["supplement"])
                    orig_amt = rep.get("amount_eur") if isinstance(rep, Mapping) else None
                    ln_item = str(ln.get("item") or "").strip()
                    ln_label = str(ln.get("label") or "")
                    matched = any(
                        item_matches_pattern(ln_item or None, ln_label, pat) for pat in patterns
                    )
                    in_topic = matched or topic.items_group_rest
                    if orig_amt is not None and int(orig_amt) != 0:
                        if in_topic:
                            topic_orig_sum += int(orig_amt)
                            topic_non_zero_orig_count += 1
                            disp_lbl, is_trunc = _chart_format_for_line(
                                ln_item,
                                ln_label,
                                ln.get("display_label"),
                                ln.get("label_truncated"),
                            )
                            norm_lbl = normalize_printed_label(ln_label)
                            unit_meta = detail["unit"]
                            rep_page = rep.get("page") if isinstance(rep, Mapping) else None
                            item_page = rep_page if rep_page is not None else ln.get("page")
                            row_dropped_topic_items.append(
                                {
                                    "id": f"orig-{unit_meta['slug']}-{row_no}-{ln_item or normalize_search_text(norm_lbl)}",
                                    "item": ln_item,
                                    "label": norm_lbl,
                                    "display_label": disp_lbl,
                                    "label_truncated": is_trunc,
                                    "row": row_no,
                                    "block": (
                                        str(row_hdr_line["block"])
                                        if row_hdr_line and row_hdr_line.get("block")
                                        else (str(ln["block"]) if ln.get("block") else None)
                                    ),
                                    "slug_en": (
                                        str(row_hdr_line["slug_en"])
                                        if row_hdr_line and row_hdr_line.get("slug_en")
                                        else (str(ln["slug_en"]) if ln.get("slug_en") else None)
                                    ),
                                    "row_label": row_label,
                                    "original_amount_eur": int(orig_amt),
                                    "unit_slug": str(unit_meta["slug"]),
                                    "unit_code": unit_meta.get("code") or _node_code(unit_node),
                                    "unit_name": str(unit_meta.get("name") or ""),
                                    "page": None if item_page is None else int(item_page),
                                    "matched": matched,
                                }
                            )
                        else:
                            unmatched_non_zero_orig_count += 1

                if topic_non_zero_orig_count == 0:
                    continue

                _record_covered_row(row_no, row_hdr_line or item_lines[0])
                if row_supp_num is not None and (
                    dropped_supplement_number is None or row_supp_num > dropped_supplement_number
                ):
                    dropped_supplement_number = row_supp_num
                if row_supp_num is not None and (
                    changed_supplement_number is None or row_supp_num > changed_supplement_number
                ):
                    changed_supplement_number = row_supp_num
                dropped_original_items.extend(row_dropped_topic_items)
                hdr_page = row_hdr_line.get("page") if row_hdr_line is not None else None
                _touch_source(detail, unit_node, None if hdr_page is None else int(hdr_page))

                covers_row_in_full = (
                    row_original is not None
                    and topic_orig_sum == int(row_original)
                    and unmatched_non_zero_orig_count == 0
                    and row_in_force is not None
                )
                if covers_row_in_full and row_hdr_line is not None:
                    row_key = f"row:{row_no}"
                    row_page = int(hdr_page) if hdr_page is not None else 0
                    prev = row_fallback_by_key.get(row_key)
                    if prev is not None:
                        prev["amount_eur"] += int(row_in_force)
                        if prev["original_row_amount_eur"] is not None and row_original is not None:
                            prev["original_row_amount_eur"] += int(row_original)
                        if row_page > 0 and row_page not in prev["pages"]:
                            prev["pages"].append(row_page)
                    else:
                        unit_meta = detail["unit"]
                        rep_supp_page = (
                            row_rep.get("supplement_page") if isinstance(row_rep, Mapping) else None
                        )
                        rep_orig_page = (
                            row_rep.get("page") if isinstance(row_rep, Mapping) else hdr_page
                        )
                        row_fallback_by_key[row_key] = {
                            "id": f"row-{row_no}",
                            "key": row_key,
                            "item": "",
                            "label": row_label or str(row_no),
                            "display_label": None,
                            "label_truncated": False,
                            "amount_eur": int(row_in_force),
                            "row": row_no,
                            "block": str(row_hdr_line["block"])
                            if row_hdr_line.get("block")
                            else None,
                            "slug_en": str(row_hdr_line["slug_en"])
                            if row_hdr_line.get("slug_en")
                            else None,
                            "unit_slug": str(unit_meta["slug"]),
                            "unit_code": unit_meta.get("code") or _node_code(unit_node),
                            "unit_name": str(unit_meta.get("name") or ""),
                            "pages": [row_page] if row_page > 0 else [],
                            "is_other_group": False,
                            "grouped_count": len(row_dropped_topic_items),
                            "is_row_fallback": True,
                            "original_row_amount_eur": None
                            if row_original is None
                            else int(row_original),
                            "supplement_number": row_supp_num,
                            "supplement_page": None
                            if rep_supp_page is None
                            else int(rep_supp_page),
                            "original_page": None if rep_orig_page is None else int(rep_orig_page),
                        }
                else:
                    has_partial_dropped_row = True
                continue

            for ln in item_lines:
                amounts = ln.get("amounts") or ()
                amt = amounts[col_idx] if col_idx < len(amounts) else None
                if amt is None:
                    unreported_count += 1
                    continue
                amt_int = int(amt)
                reps = ln.get("replaced") or ()
                rep = reps[col_idx] if col_idx < len(reps) else None
                ln_item = str(ln.get("item") or "").strip()
                ln_label = str(ln.get("label") or "")
                matched = any(
                    item_matches_pattern(ln_item or None, ln_label, pat) for pat in patterns
                )

                if amt_int == 0:
                    if (
                        isinstance(rep, Mapping)
                        and rep.get("amount_eur") is not None
                        and int(rep["amount_eur"]) != 0
                    ) and (matched or topic.items_group_rest):
                        _record_covered_row(row_no, ln)
                        items_had_replaced = True
                        items_original_sum += int(rep["amount_eur"])
                        rep_supp = rep.get("supplement")
                        if rep_supp is not None:
                            rep_supp_int = int(rep_supp)
                            if (
                                dropped_supplement_number is None
                                or rep_supp_int > dropped_supplement_number
                            ):
                                dropped_supplement_number = rep_supp_int
                            if (
                                changed_supplement_number is None
                                or rep_supp_int > changed_supplement_number
                            ):
                                changed_supplement_number = rep_supp_int
                        ln_page = ln.get("page")
                        _touch_source(detail, unit_node, None if ln_page is None else int(ln_page))
                        if matched:
                            disp_lbl, is_trunc = _chart_format_for_line(
                                ln_item,
                                ln_label,
                                ln.get("display_label"),
                                ln.get("label_truncated"),
                            )
                            norm_lbl = normalize_printed_label(ln_label)
                            key = (
                                f"item:{ln_item}"
                                if ln_item
                                else f"lbl:{normalize_search_text(norm_lbl)}"
                            )
                            if key not in cut_to_zero_by_key:
                                cut_to_zero_by_key[key] = {
                                    "key": key,
                                    "item": ln_item,
                                    "label": norm_lbl,
                                    "display_label": disp_lbl,
                                    "label_truncated": is_trunc,
                                    "is_other_group": False,
                                }
                        elif "__other_items__" not in cut_to_zero_by_key:
                            cut_to_zero_by_key["__other_items__"] = {
                                "key": "__other_items__",
                                "item": "",
                                "label": "",
                                "display_label": None,
                                "label_truncated": False,
                                "is_other_group": True,
                            }
                    continue

                orig_amt = (
                    int(rep["amount_eur"])
                    if isinstance(rep, Mapping) and rep.get("amount_eur") is not None
                    else amt_int
                )
                if matched or topic.items_group_rest:
                    if isinstance(rep, Mapping):
                        items_had_replaced = True
                        if rep.get("amount_eur") != amt_int and rep.get("supplement") is not None:
                            rep_supp_int = int(rep["supplement"])
                            if (
                                changed_supplement_number is None
                                or rep_supp_int > changed_supplement_number
                            ):
                                changed_supplement_number = rep_supp_int
                    items_original_sum += orig_amt
                    ln_page = ln.get("page")
                    _record_account_line(
                        item_code=ln_item,
                        label=ln_label,
                        display_label=ln.get("display_label"),
                        label_truncated=ln.get("label_truncated"),
                        amount=amt_int,
                        original_amount=orig_amt,
                        row_no=row_no,
                        row_meta_line=ln,
                        detail=detail,
                        unit_node=unit_node,
                        page=None if ln_page is None else int(ln_page),
                    )

    if not has_any_detailed_line:
        return None

    dropped_original_items.sort(
        key=lambda a: (int(a["row"]), -int(a["original_amount_eur"]), _de_sort_key(str(a["label"])))
    )
    sources = [
        {
            "slug": slug,
            "code": info["code"],
            "name": info["name"],
            "pages": sorted(info["pages"]),
            "has_null_page": bool(info["has_null_page"]),
        }
        for slug, info in sources_by_slug.items()
    ]
    covered_rows = sorted(covered_rows_set)
    covered_block_slugs = list(covered_block_slugs_map.values())

    def _compute_dropped_row_summaries(
        mode_val: str, entries_val: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        if mode_val == "rows-fallback":
            return [
                {
                    "row": int(e["row"]),
                    "label": normalize_printed_label(str(e["label"])),
                    "amount_eur": int(e["amount_eur"]),
                }
                for e in entries_val
                if e.get("row") is not None
            ]
        if mode_val == "partial-dropped":
            targets: dict[str, tuple[int, str | None, str | None]] = {}
            for d in dropped_original_items:
                k = (
                    f"{d['block']}:{d['slug_en']}"
                    if d.get("block") and d.get("slug_en")
                    else f"row:{d['row']}"
                )
                prev_t = targets.get(k)
                if prev_t is None or int(d["row"]) < prev_t[0]:
                    targets[k] = (int(d["row"]), d.get("block"), d.get("slug_en"))
            out: list[dict[str, Any]] = []
            for r_no, blk, slg in sorted(targets.values(), key=lambda t: t[0]):
                amt_sum, r_lbl = _sum_topic_row_headers(
                    leaf_units, details_by_slug, r_no, blk, slg, fiscal_year, role
                )
                if amt_sum is not None and r_lbl:
                    out.append({"row": r_no, "label": r_lbl, "amount_eur": amt_sum})
            return out
        return []

    if has_partial_dropped_row:
        return {
            "mode": "partial-dropped",
            "entries": [],
            "total_eur": None,
            "original_total_eur": _sum_amounts(
                [int(i["original_amount_eur"]) for i in dropped_original_items]
            ),
            "listed_entries_sum_eur": None,
            "total_is_exact_printed": False,
            "has_calculated_remainder": False,
            "cut_to_zero_by_supplement": False,
            "cut_to_zero_items": [],
            "dropped_original_items": dropped_original_items,
            "dropped_row_summaries": _compute_dropped_row_summaries("partial-dropped", []),
            "dropped_supplement_number": dropped_supplement_number,
            "changed_supplement_number": changed_supplement_number,
            "covered_rows": covered_rows,
            "covered_block_slugs": covered_block_slugs,
            "sources": sources,
            "unreported_count": unreported_count,
            "tax_overview_source": None,
        }

    entries = list(matched_by_key.values()) + list(row_fallback_by_key.values())
    entries.sort(
        key=lambda e: (
            -int(e["amount_eur"]),
            _de_sort_key(str(e.get("display_label") or e["label"])),
        )
    )

    if topic.items_group_rest and unmatched_lines:
        other_sum = _sum_amounts([int(u["amount"]) for u in unmatched_lines])
        if other_sum is not None and other_sum != 0:
            entries.append(
                {
                    "id": "other-items",
                    "key": "__other_items__",
                    "item": "",
                    "label": "",
                    "display_label": None,
                    "label_truncated": False,
                    "amount_eur": other_sum,
                    "row": None,
                    "block": None,
                    "slug_en": None,
                    "unit_slug": None,
                    "unit_code": None,
                    "unit_name": None,
                    "pages": sorted(
                        {int(u["page"]) for u in unmatched_lines if int(u["page"]) > 0}
                    ),
                    "is_other_group": True,
                    "grouped_count": len(unmatched_lines),
                    "is_row_fallback": False,
                    "original_row_amount_eur": None,
                    "supplement_number": None,
                    "supplement_page": None,
                    "original_page": None,
                }
            )

    listed_entries_sum = _sum_amounts([int(e["amount_eur"]) for e in entries])
    total_is_exact_printed = (
        tax_overview_source is not None
        and len(exact_printed_row_diffs) > 0
        and all_overview_rows_have_exact_printed_total
    )
    printed_rounding_delta = sum(exact_printed_row_diffs.values()) if total_is_exact_printed else 0
    total_amount = (
        listed_entries_sum + printed_rounding_delta if listed_entries_sum is not None else None
    )
    cut_to_zero_items = list(cut_to_zero_by_key.values())

    if total_amount is None:
        if cut_to_zero_items and items_had_replaced:
            return {
                "mode": "items",
                "entries": [],
                "total_eur": 0,
                "original_total_eur": items_original_sum,
                "listed_entries_sum_eur": None,
                "total_is_exact_printed": False,
                "has_calculated_remainder": False,
                "cut_to_zero_by_supplement": True,
                "cut_to_zero_items": cut_to_zero_items,
                "dropped_original_items": dropped_original_items,
                "dropped_row_summaries": [],
                "dropped_supplement_number": dropped_supplement_number,
                "changed_supplement_number": changed_supplement_number,
                "covered_rows": covered_rows,
                "covered_block_slugs": covered_block_slugs,
                "sources": sources,
                "unreported_count": unreported_count,
                "tax_overview_source": None,
            }
        return {
            "mode": "unreported",
            "entries": [],
            "total_eur": None,
            "original_total_eur": None,
            "listed_entries_sum_eur": None,
            "total_is_exact_printed": False,
            "has_calculated_remainder": False,
            "cut_to_zero_by_supplement": False,
            "cut_to_zero_items": [],
            "dropped_original_items": dropped_original_items,
            "dropped_row_summaries": [],
            "dropped_supplement_number": dropped_supplement_number,
            "changed_supplement_number": changed_supplement_number,
            "covered_rows": covered_rows,
            "covered_block_slugs": covered_block_slugs,
            "sources": sources,
            "unreported_count": unreported_count,
            "tax_overview_source": None,
        }

    has_row_fallback = len(row_fallback_by_key) > 0
    has_item_entries = len(matched_by_key) > 0 or len(unmatched_lines) > 0
    row_orig_amounts = [
        int(e["original_row_amount_eur"])
        for e in row_fallback_by_key.values()
        if e.get("original_row_amount_eur") is not None
    ]
    if has_row_fallback:
        original_total_amount = _sum_amounts(
            row_orig_amounts + ([items_original_sum] if has_item_entries else [])
        )
    elif items_had_replaced:
        original_total_amount = items_original_sum
    else:
        original_total_amount = None

    mode_str = "rows-fallback" if (has_row_fallback and not has_item_entries) else "items"
    return {
        "mode": mode_str,
        "entries": entries,
        "total_eur": total_amount,
        "original_total_eur": original_total_amount,
        "listed_entries_sum_eur": listed_entries_sum if tax_overview_source is not None else None,
        "total_is_exact_printed": total_is_exact_printed
        if tax_overview_source is not None
        else False,
        "has_calculated_remainder": has_calculated_remainder
        if tax_overview_source is not None
        else False,
        "cut_to_zero_by_supplement": False,
        "cut_to_zero_items": cut_to_zero_items,
        "dropped_original_items": dropped_original_items,
        "dropped_row_summaries": _compute_dropped_row_summaries(mode_str, entries),
        "dropped_supplement_number": dropped_supplement_number,
        "changed_supplement_number": changed_supplement_number,
        "covered_rows": covered_rows,
        "covered_block_slugs": covered_block_slugs,
        "sources": sources,
        "unreported_count": unreported_count,
        "tax_overview_source": tax_overview_source,
    }


def _build_parts_supplement(
    *,
    topic: TopicConfig,
    resolved: _ResolvedTopic,
    index: _LensIndex,
    account_parts: Mapping[str, Any] | None,
    details_by_slug: Mapping[str, Mapping[str, Any]],
    fiscal_year: int,
    role: str,
    plan_year: int,
    supplements: Sequence[Mapping[str, Any]],
    tax_overview: Mapping[str, Any] | None,
) -> dict[str, Any] | None:
    if role == "actual" or not supplements:
        return None

    latest_supp = max(supplements, key=lambda s: int(s.get("number") or 0), default=None)
    latest_supp_num = int(latest_supp["number"]) if latest_supp and latest_supp.get("number") else 1
    latest_supp_sha = (
        str(latest_supp["sha256"]) if latest_supp and latest_supp.get("sha256") else None
    )

    if topic.measure == "interest":
        changes: list[dict[str, Any]] = []
        supp_pages: list[int | None] = []
        orig_pages: list[int | None] = []
        any_derived = False
        all_derived = True
        top_supp_num: int | None = None
        top_supp_sha: str | None = None

        def _rec(label: str, info: _NodeInterestPaidSupp, *, fallback_lbl: bool = False) -> None:
            nonlocal any_derived, all_derived, top_supp_num, top_supp_sha
            if info.supplement_number is not None and (
                top_supp_num is None or info.supplement_number > top_supp_num
            ):
                top_supp_num = info.supplement_number
                top_supp_sha = info.supplement_sha256
            if info.derived:
                any_derived = True
            else:
                all_derived = False
                supp_pages.append(info.supplement_page)
            orig_pages.append(info.original_page)
            changes.append(
                {
                    "item": None,
                    "label": label,
                    "display_label": None,
                    "label_truncated": False,
                    "is_interest_fallback_label": fallback_lbl,
                    "in_force_eur": info.in_force,
                    "original_eur": info.original,
                    "derived": info.derived,
                    "is_tax_overview_rounded": False,
                }
            )

        for node in index.by_id.values():
            if node.get("kind") != "unit":
                continue
            if index.children_by_parent.get(str(node["id"])):
                continue
            info = _extract_node_interest_paid_supplement(node, fiscal_year, role)
            if info is not None and info.changed:
                _rec(normalize_printed_label(str(node.get("label") or "")), info)

        if not changes:
            root_info = _extract_node_interest_paid_supplement(index.root, fiscal_year, role)
            if root_info is not None and root_info.changed:
                root_kind = next(
                    (
                        k
                        for k in index.root.get("kinds") or ()
                        if k.get("block") == "financial" and k.get("sign") == -1
                    ),
                    None,
                )
                if root_kind and root_kind.get("label"):
                    _rec(normalize_printed_label(str(root_kind["label"])), root_info)
                else:
                    _rec("", root_info, fallback_lbl=True)

        if not changes or top_supp_num is None:
            return None
        return {
            "kind": "interest",
            "supplement_number": top_supp_num,
            "supplement_document_sha256": top_supp_sha,
            "any_derived": any_derived,
            "all_derived": all_derived,
            "supplement_pages": supp_pages,
            "original_pages": orig_pages,
            "has_tax_overview_filled_rows": False,
            "dropped_rows": [],
            "changes": changes,
        }

    if topic.items:
        if account_parts is None:
            return None
        mode = account_parts["mode"]
        if mode == "partial-dropped":
            supp_num = account_parts.get("dropped_supplement_number") or latest_supp_num
            return {
                "kind": "partial_dropped",
                "supplement_number": int(supp_num),
                "supplement_document_sha256": latest_supp_sha,
                "any_derived": False,
                "all_derived": False,
                "supplement_pages": [],
                "original_pages": [],
                "has_tax_overview_filled_rows": False,
                "dropped_rows": [],
                "changes": [],
            }
        if mode == "unreported":
            return None

        # Replicate buildAccountLinesSupplementNotice using the single Python tax-overview helper.
        patterns = topic.items
        covered_block_slugs = account_parts.get("covered_block_slugs") or ()
        covered_rows = set(account_parts.get("covered_rows") or ())
        allowed_bs = {(bs["block"], bs["slug_en"]) for bs in covered_block_slugs}
        unit_slugs = list(resolved.leaf_unit_slugs)
        scope_details = [details_by_slug[s] for s in unit_slugs if s in details_by_slug]

        def _line_matches_filter(line: Mapping[str, Any]) -> bool:
            if allowed_bs:
                return (line.get("block"), line.get("slug_en")) in allowed_bs
            if covered_rows:
                return int(line["row"]) in covered_rows
            return True

        def _item_matches(line: Mapping[str, Any]) -> bool:
            if topic.items_group_rest:
                return True
            return any(
                item_matches_pattern(
                    None if line.get("item") is None else str(line["item"]),
                    str(line.get("label") or ""),
                    pat,
                )
                for pat in patterns
            )

        tov_cache: dict[int, dict[str, tuple[int, int]]] = {}

        def _known_tov_accounts(row_no: int) -> dict[str, tuple[int, int]]:
            if row_no in tov_cache:
                return tov_cache[row_no]
            if tax_overview is None or role != "plan":
                tov_cache[row_no] = {}
                return {}
            matched_rows: list[tuple[Mapping[str, Any], Mapping[str, Any], int]] = []
            for det in scope_details:
                for tbl in det.get("tables") or ():
                    if tbl.get("statement") != "result":
                        continue
                    if any(
                        ln.get("row") == row_no
                        and ln.get("item") is not None
                        and ln.get("breakdown") is not False
                        for ln in tbl.get("lines") or ()
                    ):
                        matched_rows.append((det, tbl, row_no))
                        break
            acc = resolve_tax_overview_row_fallback(
                tax_overview=tax_overview,
                matched_unit_rows=matched_rows,
                fiscal_year=fiscal_year,
                role=role,
                plan_year=plan_year,
            )
            if acc is None:
                tov_cache[row_no] = {}
                return {}
            prec = int(acc.meta["precision_eur"])
            mapping = {
                str(ka["item"]).strip(): (int(ka["amount_eur"]), prec)
                for ka in acc.meta.get("known_accounts") or ()
            }
            tov_cache[row_no] = mapping
            return mapping

        changes_acc: list[dict[str, Any]] = []
        supp_pages_acc: list[int | None] = []
        orig_pages_acc: list[int | None] = []
        any_derived_acc = False
        all_derived_acc = True
        top_rep_acc: Mapping[str, Any] | None = None
        seen_keys: set[tuple[Any, ...]] = set()
        dropped_rows_map: dict[str, dict[str, Any]] = {}

        def _rec_rep(rep: Mapping[str, Any]) -> None:
            nonlocal top_rep_acc, any_derived_acc, all_derived_acc
            if top_rep_acc is None or int(rep["supplement"]) > int(top_rep_acc["supplement"]):
                top_rep_acc = rep
            is_der = bool(rep.get("derived"))
            if is_der:
                any_derived_acc = True
            else:
                all_derived_acc = False
                supp_pages_acc.append(
                    None if rep.get("supplement_page") is None else int(rep["supplement_page"])
                )
            orig_pages_acc.append(None if rep.get("page") is None else int(rep["page"]))

        dropped_unit_rows: set[str] = set()
        tov_filled_unit_rows: set[str] = set()
        row_all_items_match: dict[str, bool] = {}

        for slug in unit_slugs:
            det = details_by_slug.get(slug)
            if det is None:
                continue
            items_by_row: dict[int, dict[str, Any]] = {}
            for tbl in det.get("tables") or ():
                if tbl.get("statement") != "result":
                    continue
                c_idx = _find_col_index(tbl.get("columns") or (), fiscal_year, role)
                if c_idx == -1:
                    continue
                for ln in tbl.get("lines") or ():
                    if ln.get("item") is None or ln.get("breakdown") is False:
                        continue
                    if not _line_matches_filter(ln):
                        continue
                    rno = int(ln["row"])
                    info = items_by_row.setdefault(
                        rno,
                        {
                            "has_reported": False,
                            "dropped_reps": [],
                            "all_match": True,
                            "has_any": False,
                        },
                    )
                    info["has_any"] = True
                    if not _item_matches(ln):
                        info["all_match"] = False
                    amts = ln.get("amounts") or ()
                    in_f = amts[c_idx] if c_idx < len(amts) else None
                    if in_f is not None:
                        info["has_reported"] = True
                    else:
                        reps = ln.get("replaced") or ()
                        rp = reps[c_idx] if c_idx < len(reps) else None
                        if isinstance(rp, Mapping):
                            info["dropped_reps"].append(rp)

            for rno, info in items_by_row.items():
                ur_key = f"{slug}:{rno}"
                row_all_items_match[ur_key] = bool(info["has_any"] and info["all_match"])
                if not info["has_reported"] and info["dropped_reps"]:
                    if tax_overview is not None and role == "plan" and _known_tov_accounts(rno):
                        tov_filled_unit_rows.add(ur_key)
                        continue
                    dropped_unit_rows.add(ur_key)
                    hdr_line = next(
                        (
                            ln
                            for tbl in det.get("tables") or ()
                            if tbl.get("statement") == "result"
                            for ln in tbl.get("lines") or ()
                            if ln.get("row") == rno and ln.get("item") is None
                        ),
                        None,
                    )
                    dropped_rows_map[ur_key] = {
                        "row": rno,
                        "label": normalize_printed_label(str(hdr_line.get("label") or ""))
                        if hdr_line
                        else "",
                        "plain_de": hdr_line.get("plain_de") if hdr_line else None,
                        "plain_en": hdr_line.get("plain_en") if hdr_line else None,
                    }
                    for rp in info["dropped_reps"]:
                        _rec_rep(rp)

        for slug in unit_slugs:
            det = details_by_slug.get(slug)
            if det is None:
                continue
            for tbl in det.get("tables") or ():
                if tbl.get("statement") != "result":
                    continue
                c_idx = _find_col_index(tbl.get("columns") or (), fiscal_year, role)
                if c_idx == -1:
                    continue
                for ln in tbl.get("lines") or ():
                    if not _line_matches_filter(ln):
                        continue
                    rno = int(ln["row"])
                    ur_key = f"{slug}:{rno}"
                    row_dropped = ur_key in dropped_unit_rows
                    include_ov_hdr = (
                        ln.get("item") is None
                        and ur_key in tov_filled_unit_rows
                        and row_all_items_match.get(ur_key, False)
                    )
                    if ln.get("item") is not None and row_dropped:
                        continue
                    if (
                        not row_dropped
                        and not include_ov_hdr
                        and (
                            ln.get("item") is None
                            or ln.get("breakdown") is False
                            or not _item_matches(ln)
                        )
                    ):
                        continue
                    reps = ln.get("replaced") or ()
                    rep = reps[c_idx] if c_idx < len(reps) else None
                    if not isinstance(rep, Mapping):
                        continue
                    amts = ln.get("amounts") or ()
                    in_f = amts[c_idx] if c_idx < len(amts) else None
                    in_f_val = None if in_f is None else int(in_f)
                    is_tov_rounded = False
                    tov_prec = 1
                    if (
                        in_f_val is None
                        and ln.get("item") is not None
                        and tax_overview is not None
                        and role == "plan"
                    ):
                        hit = _known_tov_accounts(rno).get(str(ln["item"]).strip())
                        if hit is not None:
                            in_f_val, tov_prec = hit
                            is_tov_rounded = True
                    orig_val = None if rep.get("amount_eur") is None else int(rep["amount_eur"])
                    if in_f_val == orig_val:
                        continue
                    if in_f_val is None and orig_val == 0:
                        continue
                    if (
                        is_tov_rounded
                        and in_f_val is not None
                        and orig_val is not None
                        and abs(in_f_val - orig_val) <= tov_prec
                    ):
                        continue
                    dedup_key = (
                        slug,
                        rno,
                        ln.get("item") or "",
                        ln.get("label") or "",
                        orig_val,
                        in_f_val,
                    )
                    if dedup_key in seen_keys:
                        continue
                    seen_keys.add(dedup_key)
                    _rec_rep(rep)
                    ln_item = None if ln.get("item") is None else str(ln["item"]).strip()
                    ln_lbl = str(ln.get("label") or "")
                    disp_lbl, is_trunc = _chart_format_for_line(
                        ln_item or "", ln_lbl, ln.get("display_label"), ln.get("label_truncated")
                    )
                    changes_acc.append(
                        {
                            "item": ln_item,
                            "label": normalize_printed_label(ln_lbl),
                            "display_label": disp_lbl,
                            "label_truncated": is_trunc,
                            "is_interest_fallback_label": False,
                            "in_force_eur": in_f_val,
                            "original_eur": orig_val,
                            "derived": bool(rep.get("derived")),
                            "is_tax_overview_rounded": is_tov_rounded,
                        }
                    )

        if (not changes_acc and not dropped_rows_map) or top_rep_acc is None:
            return None
        return {
            "kind": "account_lines",
            "supplement_number": int(top_rep_acc["supplement"]),
            "supplement_document_sha256": (
                str(top_rep_acc["supplement_document_sha256"])
                if top_rep_acc.get("supplement_document_sha256")
                else None
            ),
            "any_derived": any_derived_acc,
            "all_derived": all_derived_acc,
            "supplement_pages": supp_pages_acc,
            "original_pages": orig_pages_acc,
            "has_tax_overview_filled_rows": len(tov_filled_unit_rows) > 0,
            "dropped_rows": list(dropped_rows_map.values()),
            "changes": changes_acc,
        }

    # Regular children-based topic (expenses / income).
    is_income = topic.measure == "income"
    changes_ch: list[dict[str, Any]] = []
    supp_pages_ch: list[int | None] = []
    orig_pages_ch: list[int | None] = []
    any_derived_ch = False
    all_derived_ch = True
    top_rep_ch: Mapping[str, Any] | None = None

    for node in resolved.kept_nodes:
        fig = _get_col_figure(node, fiscal_year, role)
        if not isinstance(fig, Mapping):
            continue
        rep = fig.get("replaced")
        if not isinstance(rep, Mapping):
            continue
        in_f_raw = fig.get("income") if is_income else fig.get("expenses")
        orig_raw = rep.get("income") if is_income else rep.get("expenses")
        in_f_val = None if in_f_raw is None else int(in_f_raw)
        orig_val = None if orig_raw is None else int(orig_raw)
        if in_f_val == orig_val:
            continue
        if top_rep_ch is None or int(rep["supplement"]) > int(top_rep_ch["supplement"]):
            top_rep_ch = rep
        is_der = bool(rep.get("derived"))
        if is_der:
            any_derived_ch = True
        else:
            all_derived_ch = False
            supp_pages_ch.append(
                None if rep.get("supplement_page") is None else int(rep["supplement_page"])
            )
        orig_pages_ch.append(None if rep.get("page") is None else int(rep["page"]))
        changes_ch.append(
            {
                "item": None,
                "label": normalize_printed_label(str(node.get("label") or "")),
                "display_label": None,
                "label_truncated": False,
                "is_interest_fallback_label": False,
                "in_force_eur": in_f_val,
                "original_eur": orig_val,
                "derived": is_der,
                "is_tax_overview_rounded": False,
            }
        )

    if not changes_ch or top_rep_ch is None:
        return None
    return {
        "kind": "children",
        "supplement_number": int(top_rep_ch["supplement"]),
        "supplement_document_sha256": (
            str(top_rep_ch["supplement_document_sha256"])
            if top_rep_ch.get("supplement_document_sha256")
            else None
        ),
        "any_derived": any_derived_ch,
        "all_derived": all_derived_ch,
        "supplement_pages": supp_pages_ch,
        "original_pages": orig_pages_ch,
        "has_tax_overview_filled_rows": False,
        "dropped_rows": [],
        "changes": changes_ch,
    }


def _make_part_ref(part: _ResolvedPart, siblings_count: int) -> dict[str, Any]:
    base = normalize_printed_label(str(part.node.get("label") or ""))
    qualifier_kind: str | None = None
    qualifier: str | None = None
    if siblings_count > 1:
        unit = part.node.get("unit")
        is_building = (
            part.node.get("kind") == "unit"
            and isinstance(unit, Mapping)
            and bool(unit.get("building_for"))
        )
        if is_building:
            qualifier_kind = "building"
        elif part.area_label:
            qualifier_kind = "area"
            qualifier = part.area_label
        elif part.code:
            qualifier_kind = "code"
            qualifier = part.code
    return {
        "key": part.canonical_key,
        "label": base,
        "qualifier_kind": qualifier_kind,
        "qualifier": qualifier,
        "is_other_group": False,
    }


def _collect_part_map(
    resolved: _ResolvedTopic, measure: str
) -> tuple[dict[str, dict[str, Any]], dict[str, int | None]]:
    active_parts = [
        p
        for p in resolved.parts
        if p.measure_val(measure) is not None and p.measure_val(measure) != 0
    ]
    by_label: dict[str, int] = {}
    for p in resolved.parts:
        lbl = normalize_printed_label(str(p.node.get("label") or ""))
        by_label[lbl] = by_label.get(lbl, 0) + 1
    part_map: dict[str, dict[str, Any]] = {}
    amounts: dict[str, int | None] = {}
    for p in active_parts:
        lbl = normalize_printed_label(str(p.node.get("label") or ""))
        part_map[p.canonical_key] = _make_part_ref(p, by_label.get(lbl, 1))
        amounts[p.canonical_key] = p.measure_val(measure)
    return (part_map, amounts)


def _has_accounts_result(fy: Mapping[str, Any]) -> bool:
    acc = fy.get("accounts")
    if not isinstance(acc, Mapping):
        return False
    totals = acc.get("totals")
    if not isinstance(totals, Mapping):
        return False
    return any(totals.get(k) is not None for k in ("income", "expenses", "result"))


def _has_plan_actual_column(fy: Mapping[str, Any]) -> bool:
    best = fy.get("best")
    return isinstance(best, Mapping) and best.get("role") == "actual"


def _build_items_course(
    *,
    topic: TopicConfig,
    navigable: Sequence[Mapping[str, Any]],
    planning: Sequence[Mapping[str, Any]],
    task_indexes: Mapping[int, _LensIndex],
    plan_years_desc: Sequence[int],
    load_plan_details: Callable[[int, Sequence[str]], Mapping[str, Mapping[str, Any]]],
    tax_overview: Mapping[str, Any] | None,
) -> dict[str, Any] | None:
    if not topic.items:
        return None
    all_fy = sorted(list(navigable) + list(planning), key=lambda fy: int(fy["fiscal_year"]))

    def _try_extract(
        plan_year: int, fiscal_year: int, role: str
    ) -> tuple[str, dict[str, Any]] | None:
        idx = task_indexes.get(plan_year)
        if idx is None:
            return None
        res = _resolve_topic_parts(topic, idx, fiscal_year, role)
        if not res.parts:
            return None
        details = load_plan_details(plan_year, res.leaf_unit_slugs)
        if not details:
            return None
        extracted = _extract_topic_account_parts(
            topic=topic,
            resolved=res,
            index=idx,
            details_by_slug=details,
            fiscal_year=fiscal_year,
            role=role,
            plan_year=plan_year,
            tax_overview=tax_overview,
        )
        if extracted is None:
            return None
        if (
            extracted["mode"] == "items"
            and extracted["total_eur"] is not None
            and (extracted["entries"] or extracted["cut_to_zero_by_supplement"])
        ):
            return ("in-force", extracted)
        if (
            extracted["mode"] in ("rows-fallback", "partial-dropped")
            and extracted["dropped_original_items"]
        ):
            return ("dropped-original", extracted)
        return None

    def _resolve_for_fy(fy: Mapping[str, Any]) -> tuple[dict[str, Any], str, int | None] | None:
        fy_year = int(fy["fiscal_year"])
        best = fy["best"]
        best_py = int(best["plan_year"])
        best_role = str(best["role"])
        if fy.get("status") == "planning":
            direct = _try_extract(best_py, fy_year, best_role)
            if direct and direct[0] == "in-force":
                return (direct[1], "planning", None)
            if direct and direct[0] == "dropped-original":
                return (direct[1], "original", direct[1].get("dropped_supplement_number"))
            for py in plan_years_desc:
                if py == best_py:
                    continue
                alt = _try_extract(py, fy_year, "planning")
                if alt and alt[0] == "in-force":
                    return (alt[1], "planning", None)
            return None

        if _has_plan_actual_column(fy):
            direct_act = _try_extract(best_py, fy_year, "actual")
            if direct_act and direct_act[0] == "in-force":
                return (direct_act[1], "actual", None)
        for py in plan_years_desc:
            if _has_plan_actual_column(fy) and py == best_py:
                continue
            alt_act = _try_extract(py, fy_year, "actual")
            if alt_act and alt_act[0] == "in-force":
                return (alt_act[1], "actual", None)

        planned = fy.get("planned")
        if isinstance(planned, Mapping):
            direct_plan = _try_extract(int(planned["plan_year"]), fy_year, str(planned["role"]))
            if direct_plan and direct_plan[0] == "in-force":
                return (direct_plan[1], "plan", None)
            if direct_plan and direct_plan[0] == "dropped-original":
                return (
                    direct_plan[1],
                    "original",
                    direct_plan[1].get("dropped_supplement_number"),
                )
        for r in ("plan", "previous_plan"):
            for py in plan_years_desc:
                alt_plan = _try_extract(py, fy_year, r)
                if alt_plan and alt_plan[0] == "in-force":
                    return (alt_plan[1], "plan", None)
        return None

    raw_years: list[dict[str, Any]] = []
    item_meta: dict[str, dict[str, Any]] = {}
    amounts_by_key: dict[str, dict[int, int | None]] = {}

    def _record_item(
        key: str,
        year: int,
        amount: int,
        *,
        item_code: str | None,
        label: str,
        display_label: str | None,
        label_truncated: bool,
        is_other_group: bool,
    ) -> None:
        ym = amounts_by_key.setdefault(key, {})
        prev = ym.get(year)
        new_val = amount if prev is None else prev + amount
        ym[year] = new_val
        existing = item_meta.get(key)
        incoming_non_empty = bool(label.strip())
        if existing is None:
            item_meta[key] = {
                "item": item_code or None,
                "label": label,
                "display_label": display_label,
                "label_truncated": label_truncated,
                "is_other_group": is_other_group,
                "latest_amount_eur": new_val,
                "latest_year": year,
            }
        elif year >= int(existing["latest_year"]):
            keep_existing = (not incoming_non_empty) and bool(str(existing["label"]).strip())
            item_meta[key] = {
                "item": item_code or existing["item"] or None,
                "label": existing["label"] if keep_existing else label,
                "display_label": existing["display_label"] if keep_existing else display_label,
                "label_truncated": existing["label_truncated"]
                if keep_existing
                else label_truncated,
                "is_other_group": is_other_group,
                "latest_amount_eur": new_val,
                "latest_year": year,
            }

    for fy in all_fy:
        hit = _resolve_for_fy(fy)
        if hit is None:
            continue
        extracted, basis, dropped_supp = hit
        fy_year = int(fy["fiscal_year"])
        tov = extracted.get("tax_overview_source")
        raw_years.append(
            {
                "fiscal_year": fy_year,
                "basis": basis,
                "dropped_supplement_number": dropped_supp if basis == "original" else None,
                "precision_eur": int(tov["precision_eur"]) if isinstance(tov, Mapping) else None,
            }
        )
        if basis == "original":
            for dropped in extracted["dropped_original_items"]:
                if dropped["matched"]:
                    key = (
                        f"item:{dropped['item']}"
                        if dropped["item"]
                        else f"lbl:{normalize_search_text(str(dropped['label']))}"
                    )
                    _record_item(
                        key,
                        fy_year,
                        int(dropped["original_amount_eur"]),
                        item_code=dropped["item"] or None,
                        label=str(dropped["label"]),
                        display_label=dropped.get("display_label"),
                        label_truncated=bool(dropped.get("label_truncated")),
                        is_other_group=False,
                    )
                elif topic.items_group_rest:
                    _record_item(
                        "__other_items__",
                        fy_year,
                        int(dropped["original_amount_eur"]),
                        item_code=None,
                        label="",
                        display_label=None,
                        label_truncated=False,
                        is_other_group=True,
                    )
            continue

        for entry in extracted["entries"]:
            _record_item(
                str(entry["key"]),
                fy_year,
                int(entry["amount_eur"]),
                item_code=entry["item"] or None,
                label=str(entry["label"]),
                display_label=entry.get("display_label"),
                label_truncated=bool(entry.get("label_truncated")),
                is_other_group=bool(entry["is_other_group"]),
            )
        present_entry_keys = {str(e["key"]) for e in extracted["entries"]}
        for zero_item in extracted.get("cut_to_zero_items") or ():
            if str(zero_item["key"]) not in present_entry_keys:
                _record_item(
                    str(zero_item["key"]),
                    fy_year,
                    0,
                    item_code=zero_item["item"] or None,
                    label=str(zero_item["label"]),
                    display_label=zero_item.get("display_label"),
                    label_truncated=bool(zero_item.get("label_truncated")),
                    is_other_group=bool(zero_item["is_other_group"]),
                )

    year_order = [int(y["fiscal_year"]) for y in raw_years]
    series: list[dict[str, Any]] = []
    for key, meta in sorted(
        item_meta.items(),
        key=lambda kv: (
            1 if kv[1]["is_other_group"] else 0,
            -int(kv[1]["latest_amount_eur"]),
            _de_sort_key(str(kv[1].get("display_label") or kv[1]["label"])),
        ),
    ):
        ym = amounts_by_key.get(key, {})
        disp_lbl = meta["display_label"]
        is_trunc = bool(meta["label_truncated"])
        if not str(meta["label"]).strip() and meta["item"] and disp_lbl is None:
            fmt = format_account_label(str(meta["item"]), "")
            disp_lbl = fmt.display_label
            is_trunc = fmt.label_truncated
        series.append(
            {
                "id": _slugify_key(key),
                "key": key,
                "item": meta["item"],
                "label": str(meta["label"]),
                "display_label": disp_lbl,
                "label_truncated": is_trunc,
                "is_other_group": bool(meta["is_other_group"]),
                "latest_amount_eur": int(meta["latest_amount_eur"]),
                "amounts": [{"fiscal_year": y, "amount_eur": ym.get(y)} for y in year_order],
            }
        )
    return {"years": raw_years, "series": series}


def _compute_topic_payload(
    *,
    topic: TopicConfig,
    budget: Mapping[str, Any],
    task_indexes: Mapping[int, _LensIndex],
    accounts_by_year: Mapping[int, Mapping[str, Any]],
    tax_overview: Mapping[str, Any] | None,
    load_plan_details: Callable[[int, Sequence[str]], Mapping[str, Mapping[str, Any]]],
) -> dict[str, Any]:
    measure = topic.measure
    is_interest = measure == "interest"
    is_income = measure == "income"
    is_items = bool(topic.items)

    all_budget_years = budget.get("years") or ()
    navigable = sorted(
        [fy for fy in all_budget_years if fy.get("status") in ("actual", "plan")],
        key=lambda fy: int(fy["fiscal_year"]),
        reverse=True,
    )
    planning_years = sorted(
        [fy for fy in all_budget_years if fy.get("status") == "planning"],
        key=lambda fy: int(fy["fiscal_year"]),
    )
    fy_by_year = {int(fy["fiscal_year"]): fy for fy in all_budget_years}
    plan_by_year = {int(p["plan_year"]): p for p in budget.get("plans") or ()}
    plan_years_asc = sorted(task_indexes)
    plan_years_desc = list(reversed(plan_years_asc))

    # Cache extracted items per (plan_year, fiscal_year, role).
    items_cache: dict[tuple[int, int, str], dict[str, Any] | None] = {}

    def _get_items(plan_year: int, fiscal_year: int, role: str) -> dict[str, Any] | None:
        key = (plan_year, fiscal_year, role)
        if key in items_cache:
            return items_cache[key]
        if not is_items:
            items_cache[key] = None
            return None
        idx = task_indexes.get(plan_year)
        if idx is None:
            items_cache[key] = None
            return None
        res = _resolve_topic_parts(topic, idx, fiscal_year, role)
        if not res.parts:
            items_cache[key] = None
            return None
        details = load_plan_details(plan_year, res.leaf_unit_slugs)
        if not details:
            items_cache[key] = None
            return None
        extracted = _extract_topic_account_parts(
            topic=topic,
            resolved=res,
            index=idx,
            details_by_slug=details,
            fiscal_year=fiscal_year,
            role=role,
            plan_year=plan_year,
            tax_overview=tax_overview,
        )
        items_cache[key] = extracted
        return extracted

    def _items_col_resolution(plan_year: int, fiscal_year: int, role: str) -> dict[str, Any]:
        if not is_items:
            return {"status": "no-detail"}
        extracted = _get_items(plan_year, fiscal_year, role)
        if extracted is None:
            return {"status": "no-detail"}
        mode = extracted["mode"]
        if mode == "partial-dropped":
            return {
                "status": "partial-dropped",
                "supplement_number": extracted.get("dropped_supplement_number"),
                "plan_year": plan_year,
            }
        if mode == "unreported":
            return {"status": "unreported", "plan_year": plan_year}
        if extracted["total_eur"] is None or (
            not extracted["entries"] and not extracted["cut_to_zero_by_supplement"]
        ):
            return {"status": "no-detail"}
        part_map: dict[str, dict[str, Any]] = {}
        amounts: dict[str, int | None] = {}
        for e in extracted["entries"]:
            k = str(e["key"])
            part_map[k] = {
                "key": k,
                "label": str(e.get("display_label") or e["label"]),
                "qualifier_kind": None,
                "qualifier": None,
                "is_other_group": bool(e["is_other_group"]),
            }
            amounts[k] = int(e["amount_eur"])
        for z in extracted.get("cut_to_zero_items") or ():
            k = str(z["key"])
            if k not in part_map:
                part_map[k] = {
                    "key": k,
                    "label": str(z.get("display_label") or z["label"]),
                    "qualifier_kind": None,
                    "qualifier": None,
                    "is_other_group": bool(z["is_other_group"]),
                }
                amounts[k] = 0
        return {
            "status": "resolved",
            "total": int(extracted["total_eur"]),
            "part_resolution": "rows" if mode == "rows-fallback" else "items",
            "part_map": part_map,
            "amounts": amounts,
        }

    def _items_fallback(
        fiscal_year: int, roles: Sequence[str], skip_plan_year: int | None = None
    ) -> dict[str, Any] | None:
        if not is_items:
            return None
        for r in roles:
            for py in plan_years_desc:
                if py == skip_plan_year:
                    continue
                hit = _items_col_resolution(py, fiscal_year, r)
                if hit["status"] == "resolved":
                    return hit
        return None

    # Per-navigable-year active page resolution (matches static-paths / Topic.astro / themen.json).
    page_data_by_year: dict[int, dict[str, Any]] = {}
    for fy in navigable:
        fy_year = int(fy["fiscal_year"])
        best = fy["best"]
        best_py = int(best["plan_year"])
        best_role = str(best["role"])
        idx = task_indexes.get(best_py)
        resolved = _resolve_topic_parts(topic, idx, fy_year, best_role)
        has_page = len(resolved.parts) > 0
        account_parts = _get_items(best_py, fy_year, best_role) if (is_items and has_page) else None
        plan_summary = plan_by_year.get(best_py)
        supplements = (plan_summary.get("supplements") or ()) if plan_summary else ()

        # Parts-level supplement notice for the active page year.
        parts_supp: dict[str, Any] | None = None
        if has_page and idx is not None and best_role != "actual" and supplements:
            cur_details = load_plan_details(best_py, resolved.leaf_unit_slugs) if is_items else {}
            parts_supp = _build_parts_supplement(
                topic=topic,
                resolved=resolved,
                index=idx,
                account_parts=account_parts,
                details_by_slug=cur_details,
                fiscal_year=fy_year,
                role=best_role,
                plan_year=best_py,
                supplements=supplements,
                tax_overview=tax_overview,
            )

        # Year-level supplement change entry (for multi-year course notice).
        year_supp: dict[str, Any] | None = None
        if best_role != "actual" and supplements and idx is not None:
            latest_supp = max(supplements, key=lambda s: int(s.get("number") or 0))
            latest_supp_num = int(latest_supp["number"])
            if is_interest:
                root_info = _extract_node_interest_paid_supplement(idx.root, fy_year, best_role)
                if root_info is not None:
                    if root_info.changed and root_info.in_force != root_info.original:
                        year_supp = {
                            "plan_year": best_py,
                            "supplement_number": root_info.supplement_number or latest_supp_num,
                            "in_force_eur": root_info.in_force,
                            "original_eur": root_info.original,
                            "derived": root_info.derived,
                            "supplement_page": root_info.supplement_page,
                            "original_page": root_info.original_page,
                        }
                else:
                    inf_sum = 0
                    org_sum = 0
                    any_ch = False
                    s_num = 0
                    any_der = False
                    for node in idx.by_id.values():
                        if node.get("kind") != "unit" or idx.children_by_parent.get(
                            str(node["id"])
                        ):
                            continue
                        info = _extract_node_interest_paid_supplement(node, fy_year, best_role)
                        if info is None:
                            continue
                        if info.in_force is not None:
                            inf_sum += info.in_force
                        if info.original is not None:
                            org_sum += info.original
                        if info.changed:
                            any_ch = True
                            if (
                                info.supplement_number is not None
                                and info.supplement_number > s_num
                            ):
                                s_num = info.supplement_number
                            if info.derived:
                                any_der = True
                    if any_ch and inf_sum != org_sum:
                        year_supp = {
                            "plan_year": best_py,
                            "supplement_number": s_num or latest_supp_num,
                            "in_force_eur": inf_sum,
                            "original_eur": org_sum,
                            "derived": any_der,
                            "supplement_page": None,
                            "original_page": None,
                        }
            elif is_items and account_parts is not None:
                if (
                    account_parts["mode"] not in ("partial-dropped", "unreported")
                    and account_parts["total_eur"] is not None
                    and account_parts["original_total_eur"] is not None
                    and account_parts["total_eur"] != account_parts["original_total_eur"]
                ):
                    year_supp = {
                        "plan_year": best_py,
                        "supplement_number": int(
                            account_parts.get("changed_supplement_number")
                            or account_parts.get("dropped_supplement_number")
                            or latest_supp_num
                        ),
                        "in_force_eur": int(account_parts["total_eur"]),
                        "original_eur": int(account_parts["original_total_eur"]),
                        "derived": False,
                        "supplement_page": None,
                        "original_page": None,
                    }
            else:
                changed = False
                inf_sum = 0
                org_sum = 0
                s_num = 0
                any_der = False
                for node in resolved.kept_nodes:
                    fig = _get_col_figure(node, fy_year, best_role)
                    if not isinstance(fig, Mapping):
                        continue
                    cur_val = fig.get("income") if is_income else fig.get("expenses")
                    rep = fig.get("replaced")
                    rep_val = (
                        (rep.get("income") if is_income else rep.get("expenses"))
                        if isinstance(rep, Mapping)
                        else cur_val
                    )
                    if cur_val is not None:
                        inf_sum += int(cur_val)
                    if rep_val is not None:
                        org_sum += int(rep_val)
                    if isinstance(rep, Mapping) and cur_val != rep_val:
                        changed = True
                        if rep.get("supplement") is not None and int(rep["supplement"]) > s_num:
                            s_num = int(rep["supplement"])
                        if rep.get("derived"):
                            any_der = True
                if changed and inf_sum != org_sum:
                    year_supp = {
                        "plan_year": best_py,
                        "supplement_number": s_num or latest_supp_num,
                        "in_force_eur": inf_sum,
                        "original_eur": org_sum,
                        "derived": any_der,
                        "supplement_page": None,
                        "original_page": None,
                    }

        # Headline & original amount for the active page year.
        if is_interest:
            headline_amt = resolved.total_expenses
            orig_amt = year_supp["original_eur"] if year_supp else None
        elif is_items and account_parts is not None:
            headline_amt = account_parts["total_eur"]
            orig_amt = account_parts["original_total_eur"]
        else:
            headline_amt = resolved.primary_total(measure)
            orig_amt = year_supp["original_eur"] if year_supp else None

        page_data_by_year[fy_year] = {
            "has_page": has_page,
            "source_plan_year": best_py,
            "source_role": best_role,
            "supplement": best.get("supplement"),
            "resolved": resolved,
            "accounts": account_parts,
            "parts_supplement": parts_supp,
            "year_supplement": year_supp,
            "amount_eur": headline_amt,
            "original_amount_eur": orig_amt,
            "unit_total_eur": resolved.primary_total(measure),
            "own_income_eur": (
                resolved.total_income if (measure == "expenses" and not is_items) else None
            ),
            "subsidy_eur": resolved.total_subsidy,
            "interest_paid_eur": resolved.total_expenses if is_interest else None,
            "interest_income_eur": resolved.total_income if is_interest else None,
            "net_interest_eur": resolved.total_result if is_interest else None,
        }

    # Build multi-year course data (matches prepareTopicYears).
    partial_dropped_years: dict[int, tuple[int, int | None]] = {}
    unreported_items_years: dict[int, int] = {}
    course_data_by_year: dict[int, dict[str, Any]] = {}

    for fy in navigable:
        fy_year = int(fy["fiscal_year"])
        best = fy["best"]
        best_py = int(best["plan_year"])
        best_role = str(best["role"])
        planned = fy.get("planned")

        actual_amt: int | None = None
        planned_amt: int | None = None
        actual_inc: int | None = None
        actual_sub: int | None = None
        planned_inc: int | None = None
        planned_sub: int | None = None
        best_part_map: dict[str, dict[str, Any]] = {}
        actual_part_amts: dict[str, int | None] = {}
        planned_part_amts: dict[str, int | None] = {}
        best_part_count = 0
        part_resolution = "units"
        restated_from_py: int | None = None

        if is_interest:
            if _has_accounts_result(fy):
                acc_paid, acc_rec = _extract_accounts_interest(accounts_by_year.get(fy_year))
                if acc_paid is not None and acc_paid > 0:
                    actual_amt = acc_paid
                    actual_inc = acc_rec
                    actual_sub = acc_rec - acc_paid if acc_rec is not None else None
            if actual_amt is None and _has_plan_actual_column(fy):
                res = _resolve_topic_parts(topic, task_indexes.get(best_py), fy_year, best_role)
                if res.total_expenses is not None:
                    actual_amt = res.total_expenses
                    actual_inc = res.total_income
                    actual_sub = res.total_result
                    best_part_count = len(res.parts)
            if isinstance(planned, Mapping):
                res = _resolve_topic_parts(
                    topic,
                    task_indexes.get(int(planned["plan_year"])),
                    fy_year,
                    str(planned["role"]),
                )
                if res.total_expenses is not None:
                    planned_amt = res.total_expenses
                    planned_inc = res.total_income
                    planned_sub = res.total_result
                    if best_part_count == 0:
                        best_part_count = len(res.parts)
        else:
            if _has_plan_actual_column(fy):
                direct = _items_col_resolution(best_py, fy_year, best_role)
                if direct["status"] == "partial-dropped":
                    partial_dropped_years[fy_year] = (
                        int(direct["plan_year"]),
                        direct.get("supplement_number"),
                    )
                else:
                    item_ov = (
                        direct
                        if direct["status"] == "resolved"
                        else _items_fallback(fy_year, ("actual",), best_py)
                    )
                    if item_ov is not None:
                        actual_amt = int(item_ov["total"])
                        best_part_map = item_ov["part_map"]
                        actual_part_amts = item_ov["amounts"]
                        best_part_count = len(best_part_map)
                        part_resolution = str(item_ov["part_resolution"])
                    elif direct["status"] == "unreported":
                        unreported_items_years[fy_year] = int(direct["plan_year"])
                    else:
                        res = _resolve_topic_parts(
                            topic, task_indexes.get(best_py), fy_year, best_role
                        )
                        tot = res.primary_total(measure)
                        if res.parts and tot is not None:
                            actual_amt = tot
                            actual_inc = res.total_income
                            actual_sub = res.total_subsidy
                            best_part_map, actual_part_amts = _collect_part_map(res, measure)
                            best_part_count = len(best_part_map)
                            part_resolution = "units"

            if isinstance(planned, Mapping):
                p_py = int(planned["plan_year"])
                p_role = str(planned["role"])
                direct = _items_col_resolution(p_py, fy_year, p_role)
                if direct["status"] == "partial-dropped":
                    partial_dropped_years[fy_year] = (
                        int(direct["plan_year"]),
                        direct.get("supplement_number"),
                    )
                else:
                    item_ov = (
                        direct
                        if direct["status"] == "resolved"
                        else _items_fallback(fy_year, ("plan", "previous_plan"), p_py)
                    )
                    if item_ov is not None:
                        planned_amt = int(item_ov["total"])
                        planned_part_amts = item_ov["amounts"]
                        if best_part_count == 0 or (is_items and part_resolution == "units"):
                            best_part_map = item_ov["part_map"]
                            best_part_count = len(best_part_map)
                            part_resolution = str(item_ov["part_resolution"])
                    elif direct["status"] == "unreported":
                        unreported_items_years[fy_year] = int(direct["plan_year"])
                    else:
                        res = _resolve_topic_parts(topic, task_indexes.get(p_py), fy_year, p_role)
                        tot = res.primary_total(measure)
                        if res.parts and tot is not None:
                            planned_amt = tot
                            planned_inc = res.total_income
                            planned_sub = res.total_subsidy
                            c_map, planned_part_amts = _collect_part_map(res, measure)
                            if best_part_count == 0:
                                best_part_map = c_map
                                best_part_count = len(best_part_map)
                                part_resolution = "units"
            elif is_items and part_resolution == "units":
                item_plan_fb = _items_fallback(fy_year, ("plan", "previous_plan"))
                if item_plan_fb is not None:
                    planned_amt = int(item_plan_fb["total"])
                    planned_part_amts = item_plan_fb["amounts"]
                    best_part_map = item_plan_fb["part_map"]
                    best_part_count = len(best_part_map)
                    part_resolution = str(item_plan_fb["part_resolution"])

            if (
                actual_amt is None
                and planned_amt is None
                and fy_year not in partial_dropped_years
                and fy_year not in unreported_items_years
            ):
                for newer_py in plan_years_asc:
                    if newer_py <= fy_year:
                        continue
                    res = _resolve_topic_parts(
                        topic, task_indexes.get(newer_py), fy_year, "previous_plan"
                    )
                    tot = res.primary_total(measure)
                    if res.parts and tot is not None and tot > 0:
                        planned_amt = tot
                        planned_inc = res.total_income
                        planned_sub = res.total_subsidy
                        best_part_map, planned_part_amts = _collect_part_map(res, measure)
                        best_part_count = len(best_part_map)
                        part_resolution = "units"
                        restated_from_py = newer_py
                        break

        if actual_amt is None and planned_amt is None:
            continue
        course_data_by_year[fy_year] = {
            "year": fy_year,
            "is_planning": False,
            "restated_from_plan_year": restated_from_py,
            "actual_eur": actual_amt,
            "planned_eur": planned_amt,
            "planning_eur": None,
            "actual_income": actual_inc,
            "actual_subsidy": actual_sub,
            "planned_income": planned_inc,
            "planned_subsidy": planned_sub,
            "planning_income": None,
            "planning_subsidy": None,
            "part_count": best_part_count,
            "part_resolution": part_resolution,
            "part_map": best_part_map,
            "actual_part_amounts": actual_part_amts,
            "planned_part_amounts": planned_part_amts,
            "planning_part_amounts": {},
        }

    for fy in planning_years:
        fy_year = int(fy["fiscal_year"])
        best = fy["best"]
        best_py = int(best["plan_year"])
        best_role = str(best["role"])
        direct = _items_col_resolution(best_py, fy_year, best_role)
        if direct["status"] == "partial-dropped":
            partial_dropped_years[fy_year] = (
                int(direct["plan_year"]),
                direct.get("supplement_number"),
            )
            continue
        item_ov = (
            direct
            if direct["status"] == "resolved"
            else _items_fallback(fy_year, ("planning",), best_py)
        )
        if item_ov is not None:
            course_data_by_year[fy_year] = {
                "year": fy_year,
                "is_planning": True,
                "restated_from_plan_year": None,
                "actual_eur": None,
                "planned_eur": None,
                "planning_eur": int(item_ov["total"]),
                "actual_income": None,
                "actual_subsidy": None,
                "planned_income": None,
                "planned_subsidy": None,
                "planning_income": None,
                "planning_subsidy": None,
                "part_count": len(item_ov["part_map"]),
                "part_resolution": str(item_ov["part_resolution"]),
                "part_map": item_ov["part_map"],
                "actual_part_amounts": {},
                "planned_part_amounts": {},
                "planning_part_amounts": item_ov["amounts"],
            }
            continue
        res = _resolve_topic_parts(topic, task_indexes.get(best_py), fy_year, best_role)
        plan_tot = res.primary_total(measure)
        if plan_tot is None or (not is_interest and not res.parts):
            continue
        c_map, c_amts = _collect_part_map(res, measure)
        course_data_by_year[fy_year] = {
            "year": fy_year,
            "is_planning": True,
            "restated_from_plan_year": None,
            "actual_eur": None,
            "planned_eur": None,
            "planning_eur": plan_tot,
            "actual_income": None,
            "actual_subsidy": None,
            "planned_income": None,
            "planned_subsidy": None,
            "planning_income": res.total_income,
            "planning_subsidy": res.total_result if is_interest else res.total_subsidy,
            "part_count": len(res.parts) if is_interest else len(c_map),
            "part_resolution": "units",
            "part_map": c_map,
            "actual_part_amounts": {},
            "planned_part_amounts": {},
            "planning_part_amounts": c_amts,
        }

    present_data = sorted(course_data_by_year.values(), key=lambda d: int(d["year"]))
    has_any_planning = any(bool(d["is_planning"]) for d in present_data)
    has_part_count_variation = (not is_interest) and len(
        {int(d["part_count"]) for d in present_data}
    ) > 1

    # Detect composition changes between consecutive present years.
    composition_by_year: dict[int, tuple[bool, list[dict[str, Any]], list[dict[str, Any]]]] = {}
    has_composition_change = False
    if not is_interest:
        for i, cur in enumerate(present_data):
            cur_y = int(cur["year"])
            if i == 0:
                composition_by_year[cur_y] = (False, [], [])
                continue
            prev = present_data[i - 1]
            if is_items and prev["part_resolution"] != cur["part_resolution"]:
                composition_by_year[cur_y] = (False, [], [])
                continue
            added = [ref for k, ref in cur["part_map"].items() if k not in prev["part_map"]]
            removed = [ref for k, ref in prev["part_map"].items() if k not in cur["part_map"]]
            added.sort(key=lambda r: _de_sort_key(str(r["label"])))
            removed.sort(key=lambda r: _de_sort_key(str(r["label"])))
            changed = bool(added or removed)
            if changed:
                has_composition_change = True
            composition_by_year[cur_y] = (changed, added, removed)

    def _row_primary_part_amt(row: Mapping[str, Any], key: str) -> int | None:
        if row["actual_eur"] is not None and row["actual_part_amounts"]:
            return row["actual_part_amounts"].get(key)
        if row["planned_eur"] is not None and row["planned_part_amounts"]:
            return row["planned_part_amounts"].get(key)
        if row["planning_eur"] is not None and row["planning_part_amounts"]:
            return row["planning_part_amounts"].get(key)
        return None

    # Comparable core series (parts present with non-zero figures in EVERY present year).
    core_keys: list[str] = []
    core_series_payload: dict[str, Any] | None = None
    if has_composition_change and len(present_data) >= 2:
        for key in present_data[0]["part_map"]:
            if all(
                key in row["part_map"] and (_row_primary_part_amt(row, key) not in (None, 0))
                for row in present_data
            ):
                core_keys.append(key)
        if core_keys:
            newest_row = present_data[-1]
            raw_refs = [
                dict(newest_row["part_map"].get(k) or present_data[0]["part_map"][k])
                for k in core_keys
            ]
            # Disambiguate colliding base+qualifier labels in core_series by appending code.
            sig_counts: dict[tuple[str, str | None, str | None, bool], int] = {}
            for ref in raw_refs:
                sig = (
                    str(ref["label"]),
                    ref.get("qualifier_kind"),
                    ref.get("qualifier"),
                    bool(ref["is_other_group"]),
                )
                sig_counts[sig] = sig_counts.get(sig, 0) + 1
            for ref in raw_refs:
                sig = (
                    str(ref["label"]),
                    ref.get("qualifier_kind"),
                    ref.get("qualifier"),
                    bool(ref["is_other_group"]),
                )
                if sig_counts[sig] > 1 and ref.get("qualifier_kind") is None:
                    m = _CORE_KEY_CODE_RE.match(str(ref["key"]))
                    if m and m.group(1):
                        ref["qualifier_kind"] = "code"
                        ref["qualifier"] = m.group(1)
            raw_refs.sort(
                key=lambda r: (
                    _de_sort_key(str(r["label"])),
                    str(r.get("qualifier") or ""),
                    str(r["key"]),
                )
            )
            core_series_payload = {"part_count": len(core_keys), "parts": raw_refs}

    def _sum_core(part_amounts: Mapping[str, int | None]) -> int | None:
        if not core_keys or not part_amounts:
            return None
        total = 0
        for k in core_keys:
            val = part_amounts.get(k)
            if val is None or val == 0:
                return None
            total += int(val)
        return total

    def _diagnose_missing(year: int) -> tuple[str, int | None, int | None]:
        if year in partial_dropped_years:
            py, supp_n = partial_dropped_years[year]
            return ("supplement_dropped", py, supp_n or 1)
        if year in unreported_items_years:
            return ("items_unreported", unreported_items_years[year], None)
        fy = fy_by_year.get(year)
        if fy is None:
            return ("no_plan", None, None)
        planned = fy.get("planned")
        src_py = (
            int(planned["plan_year"])
            if isinstance(planned, Mapping)
            else int(fy["best"]["plan_year"])
        )
        plan_sum = plan_by_year.get(src_py)
        doc = plan_sum.get("document") if isinstance(plan_sum, Mapping) else None
        held_back = doc.get("held_back_tables") if isinstance(doc, Mapping) else None
        if held_back:
            for hb in held_back:
                if hb.get("statement") != "result":
                    continue
                hb_name = normalize_search_text(str((hb.get("unit") or {}).get("name") or ""))
                if any(
                    normalize_search_text(pat) in hb_name for pat in topic.unit_names if pat.strip()
                ) or any(
                    normalize_search_text(syn) in hb_name
                    for syn in topic.synonyms_de
                    if syn.strip()
                ):
                    return ("held_back", src_py, None)
        idx = task_indexes.get(src_py)
        if idx is not None:
            c_role = (
                str(planned["role"]) if isinstance(planned, Mapping) else str(fy["best"]["role"])
            )
            res = _resolve_topic_parts(topic, idx, year, c_role)
            if res.parts and res.primary_total(measure) is None:
                return ("unreported", src_py, None)
        return ("not_in_plan", src_py, None)

    # Assemble TopicYear entries covering [min_course_year..max_course_year] union all page years.
    course_years_set: set[int] = set()
    if present_data:
        relevant = [int(d["year"]) for d in present_data] + list(partial_dropped_years)
        course_years_set = set(range(min(relevant), max(relevant) + 1))

    all_output_years = sorted(
        course_years_set | {y for y, pd in page_data_by_year.items() if pd["has_page"]}
    )

    years_payload: list[dict[str, Any]] = []
    for y in all_output_years:
        in_course = y in course_years_set
        cd = course_data_by_year.get(y)
        pd = page_data_by_year.get(y)
        has_page = bool(pd and pd["has_page"])

        is_missing = in_course and (cd is None)
        miss_kind: str | None = None
        miss_py: int | None = None
        miss_supp: int | None = None
        if is_missing:
            miss_kind, miss_py, miss_supp = _diagnose_missing(y)

        if cd is not None:
            comp_changed, added_parts, removed_parts = composition_by_year.get(y, (False, [], []))
            core_act = _sum_core(cd["actual_part_amounts"])
            core_pln = _sum_core(cd["planned_part_amounts"])
            core_plg = _sum_core(cd["planning_part_amounts"])
            best_basis = (
                "actual"
                if cd["actual_eur"] is not None
                else "plan"
                if cd["planned_eur"] is not None
                else "planning"
                if cd["planning_eur"] is not None
                else None
            )
            course_parts_sorted = sorted(
                cd["part_map"].values(), key=lambda r: _de_sort_key(str(r["label"]))
            )
            is_planning = bool(cd["is_planning"])
            part_res = str(cd["part_resolution"])
            part_count = int(cd["part_count"])
            restated_py = cd["restated_from_plan_year"]
            act_eur = cd["actual_eur"]
            pln_eur = cd["planned_eur"]
            plg_eur = cd["planning_eur"]
            act_own = cd["actual_income"] if (measure == "expenses" and not is_items) else None
            act_sub = cd["actual_subsidy"] if (measure == "expenses" and not is_items) else None
            pln_own = cd["planned_income"] if (measure == "expenses" and not is_items) else None
            pln_sub = cd["planned_subsidy"] if (measure == "expenses" and not is_items) else None
            plg_own = cd["planning_income"] if (measure == "expenses" and not is_items) else None
            plg_sub = cd["planning_subsidy"] if (measure == "expenses" and not is_items) else None
            act_int_inc = cd["actual_income"] if is_interest else None
            act_int_net = cd["actual_subsidy"] if is_interest else None
            pln_int_inc = cd["planned_income"] if is_interest else None
            pln_int_net = cd["planned_subsidy"] if is_interest else None
            plg_int_inc = cd["planning_income"] if is_interest else None
            plg_int_net = cd["planning_subsidy"] if is_interest else None
        else:
            comp_changed, added_parts, removed_parts = (False, [], [])
            core_act = core_pln = core_plg = None
            best_basis = None
            course_parts_sorted = []
            is_planning = False
            part_res = "units"
            part_count = 0
            restated_py = None
            act_eur = pln_eur = plg_eur = None
            act_own = act_sub = pln_own = pln_sub = plg_own = plg_sub = None
            act_int_inc = act_int_net = pln_int_inc = pln_int_net = plg_int_inc = plg_int_net = None

        if pd is not None and has_page:
            resolved_p: _ResolvedTopic = pd["resolved"]
            parts_dicts = [p.to_dict() for p in resolved_p.parts]
            covered_ids = list(resolved_p.covered_node_ids)
            leaf_slugs = list(resolved_p.leaf_unit_slugs)
            src_py = pd["source_plan_year"]
            src_role = pd["source_role"]
            supp_num = pd["supplement"]
            amt_eur = pd["amount_eur"]
            orig_eur = pd["original_amount_eur"]
            unit_tot_eur = pd["unit_total_eur"]
            own_inc = pd["own_income_eur"]
            sub_eur = pd["subsidy_eur"]
            int_paid = pd["interest_paid_eur"]
            int_inc = pd["interest_income_eur"]
            int_net = pd["net_interest_eur"]
            acc_payload = pd["accounts"]
            parts_supp_payload = pd["parts_supplement"]
            year_supp_payload = pd["year_supplement"]
        else:
            parts_dicts = []
            covered_ids = []
            leaf_slugs = []
            src_py = pd["source_plan_year"] if pd is not None else None
            src_role = pd["source_role"] if pd is not None else None
            supp_num = pd["supplement"] if pd is not None else None
            amt_eur = (
                act_eur if act_eur is not None else (pln_eur if pln_eur is not None else plg_eur)
            )
            orig_eur = pd["original_amount_eur"] if pd is not None else None
            unit_tot_eur = pd["unit_total_eur"] if pd is not None else None
            own_inc = (
                act_own if act_eur is not None else (pln_own if pln_eur is not None else plg_own)
            )
            sub_eur = (
                act_sub if act_eur is not None else (pln_sub if pln_eur is not None else plg_sub)
            )
            int_paid = amt_eur if is_interest else None
            int_inc = (
                act_int_inc
                if act_eur is not None
                else (pln_int_inc if pln_eur is not None else plg_int_inc)
            )
            int_net = (
                act_int_net
                if act_eur is not None
                else (pln_int_net if pln_eur is not None else plg_int_net)
            )
            acc_payload = None
            parts_supp_payload = None
            year_supp_payload = pd["year_supplement"] if pd is not None else None

        years_payload.append(
            {
                "fiscal_year": y,
                "is_planning": is_planning,
                "is_missing": is_missing,
                "in_course": in_course,
                "has_page": has_page,
                "source_plan_year": src_py,
                "source_role": src_role,
                "supplement": supp_num,
                "best_basis": best_basis,
                "missing_reason_kind": miss_kind,
                "missing_reason_plan_year": miss_py,
                "missing_reason_supplement": miss_supp,
                "restated_from_plan_year": restated_py,
                "amount_eur": amt_eur,
                "original_amount_eur": orig_eur,
                "unit_total_eur": unit_tot_eur,
                "actual_eur": act_eur,
                "planned_eur": pln_eur,
                "planning_eur": plg_eur,
                "own_income_eur": own_inc,
                "subsidy_eur": sub_eur,
                "actual_own_income_eur": act_own,
                "actual_subsidy_eur": act_sub,
                "planned_own_income_eur": pln_own,
                "planned_subsidy_eur": pln_sub,
                "planning_own_income_eur": plg_own,
                "planning_subsidy_eur": plg_sub,
                "interest_paid_eur": int_paid,
                "interest_income_eur": int_inc,
                "net_interest_eur": int_net,
                "actual_interest_income_eur": act_int_inc,
                "actual_net_interest_eur": act_int_net,
                "planned_interest_income_eur": pln_int_inc,
                "planned_net_interest_eur": pln_int_net,
                "planning_interest_income_eur": plg_int_inc,
                "planning_net_interest_eur": plg_int_net,
                "parts": parts_dicts,
                "covered_node_ids": covered_ids,
                "leaf_unit_slugs": leaf_slugs,
                "accounts": acc_payload,
                "parts_supplement": parts_supp_payload,
                "year_supplement": year_supp_payload,
                "part_resolution": part_res,
                "part_count": part_count,
                "course_parts": course_parts_sorted,
                "composition_changed": comp_changed,
                "added_parts": added_parts,
                "removed_parts": removed_parts,
                "core_actual_eur": core_act,
                "core_planned_eur": core_pln,
                "core_planning_eur": core_plg,
            }
        )

    items_course = _build_items_course(
        topic=topic,
        navigable=navigable,
        planning=planning_years,
        task_indexes=task_indexes,
        plan_years_desc=plan_years_desc,
        load_plan_details=load_plan_details,
        tax_overview=tax_overview,
    )

    return {
        "id": topic.id,
        "name_de": topic.name_de,
        "name_en": topic.name_en,
        "description_de": topic.description_de,
        "description_en": topic.description_en,
        "measure": topic.measure,
        "featured": topic.featured,
        "link_development": topic.link_development,
        "synonyms_de": list(topic.synonyms_de),
        "synonyms_en": list(topic.synonyms_en),
        "codes": list(topic.codes),
        "unit_names": list(topic.unit_names),
        "items": list(topic.items),
        "items_group_rest": topic.items_group_rest,
        "years": years_payload,
        "has_any_planning": has_any_planning,
        "has_part_count_variation": has_part_count_variation,
        "has_composition_change": has_composition_change,
        "core_series": core_series_payload,
        "items_course": items_course,
    }


def validate_topics_against_loaders(
    topics: Sequence[TopicConfig],
    *,
    task_trees_by_plan_year: Mapping[int, Mapping[str, Any]],
    load_unit: Callable[[int, str], Mapping[str, Any] | None],
) -> None:
    """Validate every ``codes``, ``unit_names``, and ``items`` selector across all plans.

    Raises :class:`TopicsValidationError` listing every dead selector.
    """
    if not topics or not task_trees_by_plan_year:
        return

    indexes: dict[int, _LensIndex] = {}
    all_nodes: list[Mapping[str, Any]] = []
    for py, tree in sorted(task_trees_by_plan_year.items()):
        idx = _index_lens_tree(tree)
        if idx is None:
            continue
        indexes[py] = idx
        for node in idx.by_id.values():
            if node.get("kind") != "root":
                all_nodes.append(node)

    if not all_nodes:
        return

    dead: list[str] = []
    for topic in topics:
        for code_pat in topic.codes:
            if not any(code_matches_pattern(_node_code(n), code_pat) for n in all_nodes):
                dead.append(
                    f'topic "{topic.id}": code "{code_pat}" matched no node in any plan year'
                )
        for name_pat in topic.unit_names:
            if not any(unit_name_matches_pattern(n, name_pat) for n in all_nodes):
                dead.append(
                    f'topic "{topic.id}": unit_name "{name_pat}" matched no unit in any plan year'
                )

    for topic in topics:
        if not topic.items:
            continue
        lines: list[tuple[str | None, str, bool]] = []
        for py, idx in sorted(indexes.items()):
            leaf_slugs: set[str] = set()
            for col in idx.root.get("figures") or ():
                res = _resolve_topic_parts(topic, idx, int(col["fiscal_year"]), str(col["role"]))
                leaf_slugs.update(res.leaf_unit_slugs)
            for slug in sorted(leaf_slugs):
                detail = load_unit(py, slug)
                if detail is None:
                    continue
                for row_no, tbl in _pick_detailed_tables_by_row(detail, topic.measure).items():
                    for ln in tbl.get("lines") or ():
                        if (
                            ln.get("row") != row_no
                            or ln.get("item") is None
                            or ln.get("breakdown") is False
                        ):
                            continue
                        has_non_zero = any(
                            a is not None and int(a) != 0 for a in ln.get("amounts") or ()
                        ) or any(
                            isinstance(r, Mapping)
                            and r.get("amount_eur") is not None
                            and int(r["amount_eur"]) != 0
                            for r in ln.get("replaced") or ()
                        )
                        lines.append((str(ln["item"]), str(ln.get("label") or ""), has_non_zero))
        # Simplified fixtures without detailed breakdown tables have no lines to check.
        if not lines:
            continue
        for pat in topic.items:
            if not any(
                has_nz and item_matches_pattern(item_c, lbl, pat) for item_c, lbl, has_nz in lines
            ):
                dead.append(
                    f'topic "{topic.id}": item "{pat}" matched no non-zero account line in any detailed plan year'
                )

    if dead:
        bullet_list = "\n- ".join(dead)
        msg = f"Dead entries in topics.toml:\n- {bullet_list}"
        raise TopicsValidationError(msg)


def validate_topics_against_release(
    topics: Sequence[TopicConfig],
    data: PublishedRelease,
    *,
    product_areas: Mapping[str, str] | None = None,
) -> None:
    """Validate ``topics`` against every released plan in ``data`` (aborts release on dead entries)."""
    if not topics:
        return
    from haushalt.answers import ProblemError, get_budget, get_lens, get_plan, get_unit

    ars = data.release.ars
    budget = get_budget(data, ars)
    task_trees: dict[int, Mapping[str, Any]] = {}
    for p in budget.get("plans") or ():
        py = int(p["plan_year"])
        plan_detail = get_plan(data, ars, py)
        if "task" in (plan_detail.get("lenses") or ()):
            task_trees[py] = get_lens(data, ars, py, "task", product_areas=product_areas)

    unit_cache: dict[tuple[int, str], Mapping[str, Any] | None] = {}

    def _load_unit(py: int, slug: str) -> Mapping[str, Any] | None:
        key = (py, slug)
        if key not in unit_cache:
            try:
                unit_cache[key] = get_unit(data, ars, py, slug, product_areas=product_areas)
            except ProblemError as exc:
                if exc.code == "unknown_unit":
                    unit_cache[key] = None
                else:
                    raise
        return unit_cache[key]

    validate_topics_against_loaders(
        topics,
        task_trees_by_plan_year=task_trees,
        load_unit=_load_unit,
    )


def _compute_whole_budget_interest(
    *,
    budget: Mapping[str, Any],
    task_indexes: Mapping[int, _LensIndex],
    accounts_by_year: Mapping[int, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Compute whole-budget interest (paid, received, net) for each released fiscal year."""
    out: list[dict[str, Any]] = []
    for fy_entry in budget.get("years") or ():
        fy = int(fy_entry["fiscal_year"])
        paid: int | None = None
        received: int | None = None
        if _has_accounts_result(fy_entry):
            paid, received = _extract_accounts_interest(accounts_by_year.get(fy))
        if paid is None and received is None:
            best = fy_entry.get("best") or {}
            best_py = best.get("plan_year")
            best_role = best.get("role")
            if best_py is not None and best_role is not None:
                idx = task_indexes.get(int(best_py))
                root = None if idx is None else idx.root
                paid, received = _extract_node_financial_interest(root, fy, str(best_role))
        net = None if (paid is None and received is None) else (received or 0) - (paid or 0)
        out.append(
            {
                "fiscal_year": fy,
                "paid_eur": paid,
                "received_eur": received,
                "net_eur": net,
            }
        )
    return out


def build_topics_answer_from_loaders(
    *,
    release: Mapping[str, Any],
    area: Mapping[str, Any],
    topics: Sequence[TopicConfig],
    budget: Mapping[str, Any],
    task_trees_by_plan_year: Mapping[int, Mapping[str, Any]],
    accounts_by_year: Mapping[int, Mapping[str, Any]],
    tax_overview: Mapping[str, Any] | None,
    load_unit: Callable[[int, str], Mapping[str, Any] | None],
) -> dict[str, Any]:
    """Build ``GET /v1/budget/{ars}/topics`` from plain loaders (shared by backend and fixture generator)."""
    task_indexes: dict[int, _LensIndex] = {}
    for py, tree in task_trees_by_plan_year.items():
        idx = _index_lens_tree(tree)
        if idx is not None:
            task_indexes[py] = idx

    unit_cache: dict[tuple[int, str], Mapping[str, Any] | None] = {}

    def _load_plan_details(plan_year: int, slugs: Sequence[str]) -> dict[str, Mapping[str, Any]]:
        out: dict[str, Mapping[str, Any]] = {}
        for slug in slugs:
            key = (plan_year, slug)
            if key not in unit_cache:
                unit_cache[key] = load_unit(plan_year, slug)
            det = unit_cache[key]
            if det is not None:
                out[slug] = det
        return out

    topics_out = [
        _compute_topic_payload(
            topic=topic,
            budget=budget,
            task_indexes=task_indexes,
            accounts_by_year=accounts_by_year,
            tax_overview=tax_overview,
            load_plan_details=_load_plan_details,
        )
        for topic in topics
    ]
    whole_budget_interest = _compute_whole_budget_interest(
        budget=budget,
        task_indexes=task_indexes,
        accounts_by_year=accounts_by_year,
    )
    return {
        "release": {
            "label": str(release["label"]),
            "released_at": str(release["released_at"]),
            "licence": str(release["licence"]),
        },
        "area": {
            "ars": str(area["ars"]),
            "name": str(area["name"]),
        },
        "topics": topics_out,
        "whole_budget_interest": whole_budget_interest,
    }


def build_topics_answer(
    data: PublishedRelease,
    ars: str,
    *,
    product_areas: Mapping[str, str] | None = None,
    require_released: bool = False,
) -> dict[str, Any]:
    """Build ``GET /v1/budget/{ars}/topics`` from an in-memory :class:`PublishedRelease`."""
    from haushalt.answers import (
        ProblemError,
        _require_area,
        get_accounts,
        get_budget,
        get_lens,
        get_plan,
        get_tax_overview,
        get_unit,
    )

    _require_area(data, ars)
    if require_released and not data.topics_released:
        msg = (
            f"Release {data.release.label!r} predates published.haushalt_topic_release; "
            "run `haushalt release` and `haushalt freeze` again."
        )
        raise ValueError(msg)

    topics = tuple(topic_config_from_published_row(r) for r in data.topics)
    budget = get_budget(data, ars)
    task_trees: dict[int, Mapping[str, Any]] = {}
    for p in budget.get("plans") or ():
        py = int(p["plan_year"])
        plan_detail = get_plan(data, ars, py)
        if "task" in (plan_detail.get("lenses") or ()):
            task_trees[py] = get_lens(data, ars, py, "task", product_areas=product_areas)

    accounts_by_year: dict[int, Mapping[str, Any]] = {}
    for doc in data.documents:
        if doc.kind == "annual_accounts" and doc.plan_year not in accounts_by_year:
            accounts_by_year[doc.plan_year] = get_accounts(data, ars, doc.plan_year)

    tax_overview = get_tax_overview(data, ars)

    def _load_unit(py: int, slug: str) -> Mapping[str, Any] | None:
        try:
            return get_unit(data, ars, py, slug, product_areas=product_areas)
        except ProblemError as exc:
            if exc.code == "unknown_unit":
                return None
            raise

    return build_topics_answer_from_loaders(
        release=budget["release"],
        area=budget["area"],
        topics=topics,
        budget=budget,
        task_trees_by_plan_year=task_trees,
        accounts_by_year=accounts_by_year,
        tax_overview=tax_overview,
        load_unit=_load_unit,
    )
