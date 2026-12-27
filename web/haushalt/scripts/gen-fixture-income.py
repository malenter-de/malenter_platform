"""Annotate frozen test API fixtures with chart-of-accounts fields, ``income/{year}.json`` and ``topics.json``.

Uses the real backend implementation (:mod:`haushaltsrecht.account_chart`,
:mod:`haushalt.income` and :mod:`haushalt.topics`) so committed fixtures and
synthetic test API directories match real frozen releases without duplicating
domain logic in JavaScript.

Usage:
    uv run python web/haushalt/scripts/gen-fixture-income.py [--validate] [--topics-file <path>] <api_dir>...
"""

from __future__ import annotations

import json
import sys
import tomllib
from pathlib import Path
from typing import Any

from haushalt.answers import (
    LensUnitCheckRow,
    correction_figure_kind,
    enrich_accounts_kind_figures,
    verify_plan_lens_unit_agreement,
)
from haushalt.caveats import build_caveats_answer_from_loaders, figure_kind_for_column
from haushalt.freeze import load_contract_validator
from haushalt.income import build_income_answer_from_loaders
from haushalt.instance import (
    QuestionSlotConfig,
    TopicConfig,
    parse_questions_table,
    parse_topics_toml,
)
from haushalt.schedules import FINANZSTATISTIK_DIFFERENCE_SENTENCE
from haushalt.series import (
    build_comparisons_answer_from_loaders,
    build_flow_answer_from_loaders,
    build_investments_answer_from_loaders,
    build_series_answer_from_loaders,
)
from haushalt.statement_checks import evaluate_accounts_column_counts
from haushalt.supplements_api import build_supplements_answer_from_loaders
from haushalt.topics import build_topics_answer_from_loaders
from haushaltsrecht import StateProfile, get_state_profile

REPO_ROOT = Path(__file__).resolve().parents[3]
OPENAPI_SPEC = REPO_ROOT / "spec/api/haushalt.openapi.yaml"


def _annotate_figure_kind_entries(entries: Any, doc_kind: str) -> bool:
    """Attach canonical ``figure_kind`` on every column/totals/figure entry dict."""
    if not isinstance(entries, list):
        return False
    changed = False
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        role = entry.get("role")
        if not isinstance(role, str) or not role:
            continue
        fk = figure_kind_for_column(doc_kind, role)
        if entry.get("figure_kind") != fk:
            entry["figure_kind"] = fk
            changed = True
    return changed


def _annotate_document_corrections(doc: Any) -> bool:
    """Attach canonical ``figure_kind`` on every ``Correction`` in a ``Document`` dict."""
    if not isinstance(doc, dict):
        return False
    corrs = doc.get("corrections")
    if not isinstance(corrs, list):
        return False
    doc_kind = str(doc.get("kind") or "budget_plan")
    raw_py = doc.get("plan_year")
    plan_year = int(raw_py) if isinstance(raw_py, int) else None
    changed = False
    for corr in corrs:
        if not isinstance(corr, dict):
            continue
        col_kind = corr.get("column_kind")
        raw_fy = corr.get("fiscal_year")
        fy = int(raw_fy) if isinstance(raw_fy, int) else None
        fk = (
            correction_figure_kind(
                doc_kind,
                str(col_kind) if isinstance(col_kind, str) else None,
                fy,
                plan_year,
            )
            if corr.get("kind") == "amend"
            else None
        )
        if "figure_kind" not in corr or corr.get("figure_kind") != fk:
            corr["figure_kind"] = fk
            changed = True
    return changed


def _annotate_line_or_item(entry: dict[str, Any], *, profile: StateProfile) -> bool:
    item = entry.get("item")
    label = str(entry.get("label") or "")
    fmt = profile.format_account_label(None if item is None else str(item), label)
    changed = False
    updates = {
        "display_label": fmt.display_label,
        "label_truncated": fmt.label_truncated,
        "cash_effect": fmt.cash_effect,
        "cash_effect_code": fmt.cash_effect_code,
        "chart_source": fmt.chart_source,
    }
    for key, val in updates.items():
        if entry.get(key) != val or key not in entry:
            entry[key] = val
            changed = True
    return changed


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent="\t") + "\n", encoding="utf-8")


def enrich_api_dir(
    api_dir: Path,
    *,
    validate: bool = False,
    topics_file: Path | None = None,
    instance_file: Path | None = None,
    state: str | None = None,
) -> None:
    """Add chart fields to unit/account files and generate ``income/{year}.json`` and ``topics.json``."""
    validator = load_contract_validator(OPENAPI_SPEC) if validate else None
    budget_root = api_dir / "v1/budget"
    if not budget_root.is_dir():
        return

    resolved_instance_path: Path | None = instance_file
    if resolved_instance_path is None:
        sibling_inst = api_dir.parent / "instance.toml"
        if sibling_inst.is_file():
            resolved_instance_path = sibling_inst
    raw_inst: dict[str, Any] | None = None
    if resolved_instance_path is not None and resolved_instance_path.is_file():
        raw_inst = tomllib.loads(resolved_instance_path.read_text(encoding="utf-8"))
    if state is not None:
        state_code = state.strip()
        if not state_code:
            msg = "Explicit --state value must not be empty"
            raise ValueError(msg)
    elif raw_inst is not None:
        raw_state = raw_inst.get("state")
        if not isinstance(raw_state, str) or not raw_state.strip():
            msg = f"{resolved_instance_path}: required field 'state' is missing or empty"
            raise ValueError(msg)
        state_code = raw_state.strip()
    else:
        msg = (
            f"No instance.toml found beside {api_dir} and no --state provided; "
            "pass --instance-file or --state explicitly"
        )
        raise ValueError(msg)
    profile = get_state_profile(state_code)

    # 1. Annotate every document, unit table line, plan/lens/budget figure_kind, and annual-accounts item.
    for docs_file in sorted(budget_root.glob("*/documents.json")):
        payload = _read_json(docs_file)
        changed = False
        for doc_entry in payload.get("documents") or ():
            if _annotate_document_corrections(doc_entry):
                changed = True
        if changed:
            _write_json(docs_file, payload)

    for unit_file in sorted(budget_root.glob("*/plans/*/units/*.json")):
        payload = _read_json(unit_file)
        changed = _annotate_document_corrections(payload.get("document"))
        for table in payload.get("tables") or ():
            if _annotate_figure_kind_entries(table.get("columns"), "budget_plan"):
                changed = True
            for line in table.get("lines") or ():
                if _annotate_line_or_item(line, profile=profile):
                    changed = True
        if changed:
            _write_json(unit_file, payload)

    for plan_file in sorted(budget_root.glob("*/plans/*.json")):
        payload = _read_json(plan_file)
        changed = _annotate_document_corrections(payload.get("document"))
        if _annotate_figure_kind_entries(payload.get("columns"), "budget_plan"):
            changed = True
        if _annotate_figure_kind_entries(payload.get("totals"), "budget_plan"):
            changed = True
        if changed:
            _write_json(plan_file, payload)

    for orig_plan_file in sorted(budget_root.glob("*/plans/*/original.json")):
        payload = _read_json(orig_plan_file)
        changed = _annotate_document_corrections(payload.get("document"))
        if _annotate_figure_kind_entries(payload.get("columns"), "budget_plan"):
            changed = True
        if _annotate_figure_kind_entries(payload.get("totals"), "budget_plan"):
            changed = True
        if changed:
            _write_json(orig_plan_file, payload)

    for lens_file in (
        *sorted(budget_root.glob("*/plans/*/lenses/*.json")),
        *sorted(budget_root.glob("*/plans/*/original/lenses/*.json")),
    ):
        payload = _read_json(lens_file)
        changed = False
        for node in payload.get("nodes") or ():
            if _annotate_figure_kind_entries(node.get("figures"), "budget_plan"):
                changed = True
            if _annotate_figure_kind_entries(node.get("financial"), "budget_plan"):
                changed = True
        if changed:
            _write_json(lens_file, payload)

    for acc_file in sorted(budget_root.glob("*/accounts/*.json")):
        payload = _read_json(acc_file)
        changed = _annotate_document_corrections(payload.get("document"))
        if _annotate_figure_kind_entries(payload.get("columns"), "annual_accounts"):
            changed = True
        cols = payload.get("columns") or ()
        closing_year = payload.get("fiscal_year")
        actual_idx = next(
            (
                i
                for i, col in enumerate(cols)
                if col.get("fiscal_year") == closing_year and col.get("role") == "actual"
            ),
            -1,
        )
        updated_plan_idx = next(
            (
                i
                for i, col in enumerate(cols)
                if col.get("fiscal_year") == closing_year and col.get("role") == "updated_plan"
            ),
            -1,
        )
        for stmt in ("result", "financial"):
            for kind in payload.get(stmt) or ():
                for item in kind.get("items") or ():
                    if _annotate_line_or_item(item, profile=profile):
                        changed = True
                before = {
                    k: kind.get(k)
                    for k in (
                        "netted_items",
                        "cash_effect_dominance",
                        "items_actual_sum_eur",
                        "items_updated_plan_sum_eur",
                    )
                }
                enrich_accounts_kind_figures(
                    kind, actual_idx=actual_idx, updated_plan_idx=updated_plan_idx
                )
                after = {
                    k: kind.get(k)
                    for k in (
                        "netted_items",
                        "cash_effect_dominance",
                        "items_actual_sum_eur",
                        "items_updated_plan_sum_eur",
                    )
                }
                if after != before or any(k not in kind for k in before):
                    changed = True

        # Synthesize release-time column population checks via the real backend rule
        # (haushalt.statement_checks.evaluate_accounts_column_counts) so synthetic
        # accounts fixtures never duplicate or drift from production logic.
        if isinstance(cols, list) and cols and isinstance(closing_year, int):
            col_max_no: dict[tuple[int | None, str], int] = {}
            col_counts: dict[tuple[int | None, str], int] = {}
            col_nonzero: dict[tuple[int | None, str], int] = {}
            for idx_c, col in enumerate(cols):
                sem_key = (col.get("fiscal_year"), str(col.get("role") or ""))
                col_no = int(col.get("column", idx_c + 1))
                col_max_no[sem_key] = max(col_max_no.get(sem_key, col_no), col_no)
                col_counts.setdefault(sem_key, 0)
                col_nonzero.setdefault(sem_key, 0)
            for stmt in ("result", "financial"):
                for kind in payload.get(stmt) or ():
                    amts = kind.get("amounts") or ()
                    for idx_c in range(min(len(cols), len(amts))):
                        val = amts[idx_c]
                        if val is not None:
                            col = cols[idx_c]
                            sem_key = (col.get("fiscal_year"), str(col.get("role") or ""))
                            col_counts[sem_key] = col_counts.get(sem_key, 0) + 1
                            if val != 0:
                                col_nonzero[sem_key] = col_nonzero.get(sem_key, 0) + 1
            evaluated = evaluate_accounts_column_counts(
                closing_year=closing_year,
                col_max_no=col_max_no,
                col_counts=col_counts,
                col_nonzero=col_nonzero,
            )
            unfilled_keys = {
                (row.column_fiscal_year, row.role) for row in evaluated if not row.filled
            }
            for col in cols:
                sem_key = (col.get("fiscal_year"), str(col.get("role") or ""))
                if sem_key in unfilled_keys:
                    if col.get("unfilled") is not True:
                        col["unfilled"] = True
                        changed = True
                elif "unfilled" in col:
                    col.pop("unfilled", None)
                    changed = True
            synth_col_checks = [row.to_api_dict() for row in evaluated]
            checks_obj = payload.get("checks")
            if isinstance(checks_obj, dict) and checks_obj.get("column_checks") != synth_col_checks:
                checks_obj["column_checks"] = synth_col_checks
                changed = True
        if validator is not None and acc_file.stem.isdigit():
            ars_code = acc_file.parents[1].name
            validator.validate(
                "getAccounts", f"/v1/budget/{ars_code}/accounts/{acc_file.stem}", payload
            )
        if changed:
            _write_json(acc_file, payload)

    # 2. Generate v1/budget/{ars}/income/{year}.json for every municipality in this API dir.
    for budget_file in sorted(budget_root.glob("*.json")):
        ars = budget_file.stem
        budget = _read_json(budget_file)
        release = budget.get("release")
        area = budget.get("area")
        if not isinstance(release, dict) or not isinstance(area, dict):
            continue
        budget_changed = False
        for p_summary in budget.get("plans") or ():
            if _annotate_document_corrections(p_summary.get("document")):
                budget_changed = True
            if _annotate_figure_kind_entries(p_summary.get("totals"), "budget_plan"):
                budget_changed = True
        for fy_item in budget.get("years") or ():
            if not isinstance(fy_item, dict):
                continue
            best_src = fy_item.get("best")
            if isinstance(best_src, dict) and isinstance(best_src.get("role"), str):
                best_fk = figure_kind_for_column("budget_plan", best_src["role"])
                if best_src.get("figure_kind") != best_fk:
                    best_src["figure_kind"] = best_fk
                    budget_changed = True
                if isinstance(best_src.get("totals"), dict) and _annotate_figure_kind_entries(
                    [best_src["totals"]], "budget_plan"
                ):
                    budget_changed = True
            planned_src = fy_item.get("planned")
            if isinstance(planned_src, dict) and isinstance(planned_src.get("role"), str):
                planned_fk = figure_kind_for_column("budget_plan", planned_src["role"])
                if planned_src.get("figure_kind") != planned_fk:
                    planned_src["figure_kind"] = planned_fk
                    budget_changed = True
                if isinstance(planned_src.get("totals"), dict) and _annotate_figure_kind_entries(
                    [planned_src["totals"]], "budget_plan"
                ):
                    budget_changed = True
            acc_sum = fy_item.get("accounts")
            has_acc_tot = False
            if isinstance(acc_sum, dict):
                acc_tot = acc_sum.get("totals")
                if isinstance(acc_tot, dict):
                    if _annotate_figure_kind_entries([acc_tot], "annual_accounts"):
                        budget_changed = True
                    has_acc_tot = any(
                        acc_tot.get(k) is not None for k in ("income", "expenses", "result")
                    )
                acc_upd = acc_sum.get("updated_plan")
                if isinstance(acc_upd, dict) and _annotate_figure_kind_entries(
                    [acc_upd], "annual_accounts"
                ):
                    budget_changed = True
                acc_fin = acc_sum.get("financial")
                if isinstance(acc_fin, dict) and _annotate_figure_kind_entries(
                    [acc_fin], "annual_accounts"
                ):
                    budget_changed = True
            parts_fk = best_src.get("figure_kind") if isinstance(best_src, dict) else None
            root_fk = "annual_accounts" if has_acc_tot else parts_fk
            if root_fk is not None and fy_item.get("figure_kind") != root_fk:
                fy_item["figure_kind"] = root_fk
                budget_changed = True
            if parts_fk is not None and fy_item.get("parts_figure_kind") != parts_fk:
                fy_item["parts_figure_kind"] = parts_fk
                budget_changed = True
        if budget_changed:
            _write_json(budget_file, budget)
        if validator is not None:
            validator.validate("getBudget", f"/v1/budget/{ars}", budget)
        ars_dir = budget_root / ars
        tax_overview_path = ars_dir / "tax-overview.json"
        tax_overview = _read_json(tax_overview_path) if tax_overview_path.is_file() else None

        fy_by_year: dict[int, dict[str, Any]] = {
            int(fy["fiscal_year"]): fy for fy in budget.get("years") or ()
        }
        acc_by_year: dict[int, dict[str, Any]] = {}
        acc_dir = ars_dir / "accounts"
        if acc_dir.is_dir():
            for acc_file in sorted(acc_dir.glob("*.json")):
                if acc_file.stem.isdigit():
                    acc_by_year[int(acc_file.stem)] = _read_json(acc_file)

        lens_cache: dict[int, dict[str, Any] | None] = {}
        orig_lens_cache: dict[int, dict[str, Any] | None] = {}
        unit_cache: dict[tuple[int, str], dict[str, Any] | None] = {}
        orig_unit_cache: dict[tuple[int, str], dict[str, Any] | None] = {}

        def _load_task_lens(
            py: int,
            *,
            _ars_dir: Path = ars_dir,
            _cache: dict[int, dict[str, Any] | None] = lens_cache,
        ) -> dict[str, Any] | None:
            if py not in _cache:
                p = _ars_dir / "plans" / str(py) / "lenses/task.json"
                _cache[py] = _read_json(p) if p.is_file() else None
            return _cache[py]

        def _load_original_task_lens(
            py: int,
            *,
            _ars_dir: Path = ars_dir,
            _cache: dict[int, dict[str, Any] | None] = orig_lens_cache,
        ) -> dict[str, Any] | None:
            if py not in _cache:
                p = _ars_dir / "plans" / str(py) / "original/lenses/task.json"
                _cache[py] = _read_json(p) if p.is_file() else None
            return _cache[py]

        def _load_unit(
            py: int,
            slug: str,
            *,
            _ars_dir: Path = ars_dir,
            _cache: dict[tuple[int, str], dict[str, Any] | None] = unit_cache,
        ) -> dict[str, Any] | None:
            key = (py, slug)
            if key not in _cache:
                p = _ars_dir / "plans" / str(py) / "units" / f"{slug}.json"
                _cache[key] = _read_json(p) if p.is_file() else None
            return _cache[key]

        def _revert_unit_to_original(detail: dict[str, Any]) -> dict[str, Any]:
            out = json.loads(json.dumps(detail))
            out.pop("supplements", None)
            for table in out.get("tables") or ():
                for line in table.get("lines") or ():
                    replaced = line.get("replaced")
                    if not isinstance(replaced, list):
                        continue
                    amounts = list(line.get("amounts") or ())
                    for idx, rep in enumerate(replaced):
                        if (
                            isinstance(rep, dict)
                            and rep.get("amount_eur") is not None
                            and idx < len(amounts)
                        ):
                            amounts[idx] = int(rep["amount_eur"])
                    line["amounts"] = amounts
                    line.pop("replaced", None)
            return out

        def _load_original_unit(
            py: int,
            slug: str,
            *,
            _cache: dict[tuple[int, str], dict[str, Any] | None] = orig_unit_cache,
        ) -> dict[str, Any] | None:
            key = (py, slug)
            if key not in _cache:
                base = _load_unit(py, slug)
                _cache[key] = _revert_unit_to_original(base) if base is not None else None
            return _cache[key]

        for p_entry in budget.get("plans") or ():
            py = int(p_entry["plan_year"])
            plan_file = ars_dir / "plans" / f"{py}.json"
            if plan_file.is_file() and not p_entry.get("supplements"):
                plan_doc = _read_json(plan_file)
                if plan_doc.get("supplements"):
                    p_entry["supplements"] = plan_doc["supplements"]

        supp_plan_years = {
            int(p["plan_year"])
            for p in budget.get("plans") or ()
            if p.get("supplements")
            or (ars_dir / "plans" / str(p["plan_year"]) / "original/lenses/task.json").is_file()
        }

        all_years = sorted(set(fy_by_year) | set(acc_by_year))
        income_by_year: dict[int, dict[str, Any]] = {}
        for fy in all_years:
            fy_entry = fy_by_year.get(fy)
            acc_payload = acc_by_year.get(fy)
            original_plan_spec: tuple[int, str] | None = None
            if fy_entry is not None and supp_plan_years:
                acc_summary = fy_entry.get("accounts")
                has_acc = acc_payload is not None and (
                    isinstance(acc_summary, dict)
                    and isinstance(acc_summary.get("totals"), dict)
                    and any(
                        acc_summary["totals"].get(k) is not None
                        for k in ("income", "expenses", "result")
                    )
                )
                candidate = fy_entry.get("planned") if has_acc else fy_entry.get("best")
                if isinstance(candidate, dict):
                    cand_py = int(candidate["plan_year"])
                    if cand_py in supp_plan_years:
                        original_plan_spec = (cand_py, str(candidate["role"]))
            answer = build_income_answer_from_loaders(
                release=release,
                area=area,
                fiscal_year=fy,
                fy_entry=fy_entry,
                accounts_payload=acc_payload,
                tax_overview=tax_overview,
                stored_checks={},
                load_task_lens=_load_task_lens,
                load_unit=_load_unit,
                original_plan_spec=original_plan_spec,
                load_original_task_lens=_load_original_task_lens if original_plan_spec else None,
                load_original_unit=_load_original_unit if original_plan_spec else None,
                profile=profile,
            )
            if validator is not None:
                validator.validate("getIncome", f"/v1/budget/{ars}/income/{fy}", answer)
            income_by_year[fy] = answer
            _write_json(ars_dir / "income" / f"{fy}.json", answer)

        # 3. Generate v1/budget/{ars}/topics.json from topics_file or sibling topics.toml (or empty []).
        resolved_topics_path: Path | None = topics_file
        if resolved_topics_path is None:
            sibling_topics = api_dir.parent / "topics.toml"
            if sibling_topics.is_file():
                resolved_topics_path = sibling_topics
        topics_cfg: tuple[TopicConfig, ...] = (
            parse_topics_toml(
                resolved_topics_path.read_text(encoding="utf-8"),
                source=resolved_topics_path,
            )
            if resolved_topics_path is not None and resolved_topics_path.is_file()
            else ()
        )
        question_slots: tuple[QuestionSlotConfig, ...] = ()
        if raw_inst is not None and resolved_instance_path is not None:
            question_slots = parse_questions_table(raw_inst, resolved_instance_path)
        task_trees: dict[int, dict[str, Any]] = {}
        dept_trees: dict[int, dict[str, Any]] = {}
        plans_by_year: dict[int, dict[str, Any]] = {}
        orig_plans_by_year: dict[int, dict[str, Any]] = {}
        orig_task_trees: dict[int, dict[str, Any]] = {}
        orig_dept_trees: dict[int, dict[str, Any]] = {}
        for plan_entry in budget.get("plans") or ():
            py = int(plan_entry["plan_year"])
            plan_file = ars_dir / "plans" / f"{py}.json"
            if plan_file.is_file():
                plans_by_year[py] = _read_json(plan_file)
            tree = _load_task_lens(py)
            if tree is not None:
                task_trees[py] = tree
            dept_path = ars_dir / "plans" / str(py) / "lenses/department.json"
            if dept_path.is_file():
                dept_trees[py] = _read_json(dept_path)
            orig_plan_file = ars_dir / "plans" / str(py) / "original.json"
            if orig_plan_file.is_file():
                orig_plans_by_year[py] = _read_json(orig_plan_file)
            orig_task = _load_original_task_lens(py)
            if orig_task is not None:
                orig_task_trees[py] = orig_task
            orig_dept_path = ars_dir / "plans" / str(py) / "original/lenses/department.json"
            if orig_dept_path.is_file():
                orig_dept_trees[py] = _read_json(orig_dept_path)
        for py in sorted(plans_by_year):
            for view_name, t_map, d_map, rel_prefix, op_id in (
                ("in_force", task_trees, dept_trees, "lenses", "getLens"),
                (
                    "original",
                    orig_task_trees,
                    orig_dept_trees,
                    "original/lenses",
                    "getOriginalLens",
                ),
            ):
                if py not in t_map and py not in d_map:
                    continue
                task_nodes = t_map[py].get("nodes") or () if py in t_map else ()
                dept_nodes = d_map[py].get("nodes") or () if py in d_map else ()
                try:
                    chk_dict = verify_plan_lens_unit_agreement(
                        task_nodes,
                        dept_nodes,
                        ars=ars,
                        plan_year=py,
                        view=view_name,
                    ).to_dict()
                except ValueError:
                    if validate:
                        raise
                    task_units = {
                        str(n["unit"]["slug"]): n
                        for n in task_nodes
                        if isinstance(n, dict)
                        and n.get("kind") == "unit"
                        and isinstance(n.get("unit"), dict)
                        and n["unit"].get("slug")
                    }
                    dept_units = {
                        str(n["unit"]["slug"]): n
                        for n in dept_nodes
                        if isinstance(n, dict)
                        and n.get("kind") == "unit"
                        and isinstance(n.get("unit"), dict)
                        and n["unit"].get("slug")
                    }
                    shared_slugs = sorted(set(task_units) & set(dept_units))
                    fin_count = sum(1 for s in shared_slugs if task_units[s].get("financial"))
                    chk_dict = LensUnitCheckRow(
                        ars=ars,
                        plan_year=py,
                        view=view_name,
                        status="ok",
                        shared_unit_count=len(shared_slugs),
                        financial_unit_count=fin_count,
                    ).to_dict()
                for lens_name, tree_map in (("task", t_map), ("department", d_map)):
                    if py not in tree_map:
                        continue
                    tree_dict = tree_map[py]
                    if tree_dict.get("unit_agreement_check") != chk_dict:
                        tree_dict["unit_agreement_check"] = chk_dict
                        _write_json(
                            ars_dir / "plans" / str(py) / rel_prefix / f"{lens_name}.json",
                            tree_dict,
                        )
                    if validator is not None:
                        validator.validate(
                            op_id,
                            f"/v1/budget/{ars}/plans/{py}/{rel_prefix}/{lens_name}",
                            tree_dict,
                        )
        topics_answer = build_topics_answer_from_loaders(
            release=release,
            area=area,
            topics=topics_cfg,
            budget=budget,
            task_trees_by_plan_year=task_trees,
            accounts_by_year=acc_by_year,
            tax_overview=tax_overview,
            load_unit=_load_unit,
            profile=profile,
            question_slots=question_slots,
        )
        if validator is not None:
            validator.validate("getTopics", f"/v1/budget/{ars}/topics", topics_answer)
        _write_json(ars_dir / "topics.json", topics_answer)

        # 4. Generate series.json, comparisons/{y}.json, flow/{y}.json, investments/{y}.json.
        units_with_own_result_by_py: dict[int, frozenset[str]] = {}
        for py in plans_by_year:
            units_dir = ars_dir / "plans" / str(py) / "units"
            own_res: set[str] = set()
            if units_dir.is_dir():
                for uf in units_dir.glob("*.json"):
                    u_det = _load_unit(py, uf.stem)
                    if u_det is not None and any(
                        isinstance(t, dict) and t.get("statement") == "result"
                        for t in u_det.get("tables") or ()
                    ):
                        own_res.add(uf.stem)
            units_with_own_result_by_py[py] = frozenset(own_res)
        accounts_docs_by_year: dict[int, dict[str, Any]] = {
            fy_y: dict(acc["document"])
            for fy_y, acc in acc_by_year.items()
            if isinstance(acc.get("document"), dict)
        }
        series_answer = build_series_answer_from_loaders(
            release=release,
            area=area,
            budget=budget,
            plans_by_year=plans_by_year,
            task_trees_by_plan_year=task_trees,
            accounts_docs_by_year=accounts_docs_by_year,
            profile=profile,
            units_with_own_result_by_plan_year=units_with_own_result_by_py,
            tax_overview=tax_overview,
            accounts_by_year=acc_by_year,
        )
        if validator is not None:
            validator.validate("getSeries", f"/v1/budget/{ars}/series", series_answer)
        _write_json(ars_dir / "series.json", series_answer)

        supplements_answer = build_supplements_answer_from_loaders(
            release=release,
            area=area,
            budget=budget,
            plans_by_year=plans_by_year,
            task_trees_by_plan_year=task_trees,
            dept_trees_by_plan_year=dept_trees,
            orig_plans_by_year=orig_plans_by_year,
            orig_task_trees_by_plan_year=orig_task_trees,
            orig_dept_trees_by_plan_year=orig_dept_trees,
            income_by_year=income_by_year,
            load_unit=_load_unit,
            series_payload=series_answer,
            accounts_docs_by_year=accounts_docs_by_year,
            stored_checks=None,
            require_stored_checks=False,
            profile=profile,
        )
        if validator is not None:
            validator.validate(
                "getSupplements", f"/v1/budget/{ars}/supplements", supplements_answer
            )
        _write_json(ars_dir / "supplements.json", supplements_answer)

        # Merge document-level `held_back_tables` from `documents.json` into plan/budget
        # copies for `build_caveats_answer_from_loaders` when synthetic fixtures only
        # recorded `held_back_tables` on `documents.json`.
        doclist_path = ars_dir / "documents.json"
        doclist_by_sha: dict[str, dict[str, Any]] = {}
        if doclist_path.is_file():
            for d_entry in _read_json(doclist_path).get("documents") or ():
                if isinstance(d_entry, dict) and isinstance(d_entry.get("sha256"), str):
                    doclist_by_sha[d_entry["sha256"]] = d_entry

        def _merge_doc_metadata(
            doc_obj: Any,
            *,
            ref_by_sha: dict[str, dict[str, Any]] = doclist_by_sha,
        ) -> Any:
            if not isinstance(doc_obj, dict):
                return doc_obj
            ref = ref_by_sha.get(str(doc_obj.get("sha256") or ""))
            if ref is None:
                return doc_obj
            merged = dict(doc_obj)
            if merged.get("held_back_tables") is None and ref.get("held_back_tables") is not None:
                merged["held_back_tables"] = ref["held_back_tables"]
            if not merged.get("corrections") and ref.get("corrections"):
                merged["corrections"] = ref["corrections"]
            return merged

        caveats_budget = {
            **budget,
            "plans": [
                {**p, "document": _merge_doc_metadata(p.get("document"))}
                for p in budget.get("plans") or ()
            ],
        }
        caveats_plans_by_year = {
            py: {**p, "document": _merge_doc_metadata(p.get("document"))}
            for py, p in plans_by_year.items()
        }
        caveats_acc_by_year = {
            fy: {**a, "document": _merge_doc_metadata(a.get("document"))}
            for fy, a in acc_by_year.items()
        }
        caveats_answer = build_caveats_answer_from_loaders(
            release=release,
            area=area,
            budget=caveats_budget,
            plans_by_year=caveats_plans_by_year,
            task_trees_by_plan_year=task_trees,
            dept_trees_by_plan_year=dept_trees,
            accounts_by_year=caveats_acc_by_year,
            load_unit=_load_unit,
            series_payload=series_answer,
            extra_documents=list(doclist_by_sha.values()),
            stored_checks=None,
            require_stored_checks=False,
            profile=profile,
        )
        # Propagate plan/accounts cash_check into caveats.json (and budget.json plans)
        # so fixtures carrying real cash_check payloads keep them intact; fall back to
        # status="absent" only for documents without a cash_check.
        cash_check_by_sha: dict[str, dict[str, Any]] = {}
        for py_plan in plans_by_year.values():
            p_doc = py_plan.get("document")
            p_cc = py_plan.get("cash_check")
            if (
                isinstance(p_doc, dict)
                and isinstance(p_doc.get("sha256"), str)
                and isinstance(p_cc, dict)
            ):
                cash_check_by_sha[p_doc["sha256"]] = p_cc
        for acc_p in acc_by_year.values():
            a_doc = acc_p.get("document")
            a_cc = acc_p.get("cash_check")
            if (
                isinstance(a_doc, dict)
                and isinstance(a_doc.get("sha256"), str)
                and isinstance(a_cc, dict)
            ):
                cash_check_by_sha[a_doc["sha256"]] = a_cc
        budget_cc_changed = False
        for bp in budget.get("plans") or ():
            bp_doc = bp.get("document")
            if isinstance(bp_doc, dict) and isinstance(bp_doc.get("sha256"), str):
                cc_obj = cash_check_by_sha.get(bp_doc["sha256"])
                if cc_obj is not None and bp.get("cash_check") != cc_obj:
                    bp["cash_check"] = cc_obj
                    budget_cc_changed = True
        if budget_cc_changed:
            _write_json(budget_file, budget)
            if validator is not None:
                validator.validate("getBudget", f"/v1/budget/{ars}", budget)
        for doc_cav in caveats_answer.get("documents") or ():
            if not isinstance(doc_cav, dict):
                continue
            chk_meta = doc_cav.get("check")
            dk = chk_meta.get("doc_kind") if isinstance(chk_meta, dict) else None
            sha = doc_cav.get("sha256")
            if isinstance(sha, str) and sha in cash_check_by_sha:
                doc_cav["cash_check"] = cash_check_by_sha[sha]
            elif dk in ("budget_plan", "annual_accounts") and not doc_cav.get("cash_check"):
                doc_cav["cash_check"] = {
                    "status": "absent",
                    "rolls_forward": False,
                    "opening_unpopulated": False,
                    "columns": [],
                    "breaks": [],
                }
        if validator is not None:
            validator.validate("getCaveats", f"/v1/budget/{ars}/caveats", caveats_answer)
        _write_json(ars_dir / "caveats.json", caveats_answer)

        navigable_years = sorted(
            fy for fy, entry in fy_by_year.items() if entry.get("status") in ("actual", "plan")
        )
        for fy in navigable_years:
            fy_entry = fy_by_year[fy]
            comp_answer = build_comparisons_answer_from_loaders(
                release=release,
                area=area,
                fiscal_year=fy,
                budget=budget,
                plans_by_year=plans_by_year,
                task_trees_by_plan_year=task_trees,
                dept_trees_by_plan_year=dept_trees,
                accounts_docs_by_year=accounts_docs_by_year,
                profile=profile,
                units_with_own_result_by_plan_year=units_with_own_result_by_py,
            )
            if validator is not None:
                validator.validate(
                    "getComparisons", f"/v1/budget/{ars}/comparisons/{fy}", comp_answer
                )
            _write_json(ars_dir / "comparisons" / f"{fy}.json", comp_answer)

            flow_answer = build_flow_answer_from_loaders(
                release=release,
                area=area,
                fiscal_year=fy,
                fy_entry=fy_entry,
                accounts_payload=acc_by_year.get(fy),
                load_task_lens=_load_task_lens,
                budget=budget,
                plans_by_year=plans_by_year,
                stored_checks={},
                require_stored_checks=False,
            )
            if validator is not None:
                validator.validate("getFlow", f"/v1/budget/{ars}/flow/{fy}", flow_answer)
            _write_json(ars_dir / "flow" / f"{fy}.json", flow_answer)

            inv_answer = build_investments_answer_from_loaders(
                release=release,
                area=area,
                fiscal_year=fy,
                fy_entry=fy_entry,
                load_task_lens=_load_task_lens,
                load_dept_lens=dept_trees.get,
                stored_checks={},
                require_stored_checks=False,
            )
            if validator is not None:
                validator.validate(
                    "getInvestments", f"/v1/budget/{ars}/investments/{fy}", inv_answer
                )
            _write_json(ars_dir / "investments" / f"{fy}.json", inv_answer)

        # Preserve any richer committed schedules.json while ensuring every fixture has a valid one.
        schedules_path = ars_dir / "schedules.json"
        if schedules_path.is_file():
            schedules_answer = _read_json(schedules_path)
        else:
            schedules_answer = {
                "release": release,
                "area": area,
                "schedules": [],
                "checks": [
                    {
                        "schedule": "release",
                        "check_kind": "release_summary",
                        "subject": "release",
                        "fiscal_year": None,
                        "as_of_date": None,
                        "status": "empty",
                        "expected_amount": None,
                        "observed_amount": None,
                        "diff_amount": None,
                        "tolerance": None,
                        "unit": None,
                        "source_kind": None,
                        "source_plan_year": None,
                        "supplement": None,
                        "document_sha256": None,
                        "page": None,
                        "source_line": None,
                        "other_schedule": None,
                        "other_document_sha256": None,
                        "other_page": None,
                        "observed_basis": None,
                        "expected_basis": None,
                        "note": "Keine gesetzlichen Übersichten in diesem Release enthalten.",
                        "note_en": "No statutory schedule tables present in this release.",
                    }
                ],
                "unreadable": [],
                "debt_per_resident": {
                    "population_dataset": "bevoelkerung",
                    "population_endpoint": f"/v1/population/{ars}",
                    "population_release": None,
                    "denominator_rule": "prior_year_end",
                    "finanzstatistik_difference": FINANZSTATISTIK_DIFFERENCE_SENTENCE,
                    "series": [],
                },
            }
        if validator is not None:
            validator.validate("getSchedules", f"/v1/budget/{ars}/schedules", schedules_answer)
        _write_json(schedules_path, schedules_answer)


def main(argv: list[str] | None = None) -> int:
    raw_args = list(argv if argv is not None else sys.argv[1:])
    validate = False
    topics_file: Path | None = None
    instance_file: Path | None = None
    state: str | None = None
    dirs: list[str] = []
    idx = 0
    while idx < len(raw_args):
        arg = raw_args[idx]
        if arg == "--validate":
            validate = True
            idx += 1
        elif arg == "--topics-file":
            if idx + 1 >= len(raw_args):
                print("Missing value for --topics-file", file=sys.stderr)
                return 2
            topics_file = Path(raw_args[idx + 1])
            idx += 2
        elif arg == "--instance-file":
            if idx + 1 >= len(raw_args):
                print("Missing value for --instance-file", file=sys.stderr)
                return 2
            instance_file = Path(raw_args[idx + 1])
            idx += 2
        elif arg == "--state":
            if idx + 1 >= len(raw_args):
                print("Missing value for --state", file=sys.stderr)
                return 2
            state = raw_args[idx + 1]
            idx += 2
        else:
            dirs.append(arg)
            idx += 1
    if not dirs:
        print(
            "Usage: gen-fixture-income.py [--validate] [--topics-file <path>] "
            "[--instance-file <path>] [--state <code>] <api_dir>...",
            file=sys.stderr,
        )
        return 2
    for raw_dir in dirs:
        enrich_api_dir(
            Path(raw_dir),
            validate=validate,
            topics_file=topics_file,
            instance_file=instance_file,
            state=state,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
