// Shared test helper that invokes the real Python backend (`haushalt.series`)
// for synthetic in-memory web unit tests without duplicating cross-year series,
// comparison, money-flow, or investments logic in JavaScript.

import { execFileSync } from "node:child_process";
import { existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HELPER_DIR = path.dirname(fileURLToPath(import.meta.url));
function findUp(startDirs, relPath) {
	for (const start of startDirs) {
		let cur = path.resolve(start);
		while (true) {
			const candidate = path.join(cur, relPath);
			if (existsSync(candidate)) return candidate;
			const parent = path.dirname(cur);
			if (parent === cur) break;
			cur = parent;
		}
	}
	return undefined;
}
const REPO_ROOT = path.resolve(HELPER_DIR, "../../../..");
const VENV_PYTHON = findUp([HELPER_DIR, process.cwd()], ".venv/bin/python") ?? "python3";

const DEFAULT_RELEASE = {
	label: "2026-01-01.1",
	released_at: "2026-01-01T00:00:00Z",
	licence: "CC-BY-4.0",
};
const DEFAULT_AREA = { ars: "999990000000", name: "Musterstadt" };

const PYTHON_RUNNER = `
import json, sys
from haushalt.series import (
    build_comparisons_answer_from_loaders,
    build_flow_answer_from_loaders,
    build_investments_answer_from_loaders,
    build_series_answer_from_loaders,
)
from haushaltsrecht import SCHLESWIG_HOLSTEIN

inp = json.loads(sys.stdin.read())
op = inp["op"]
task_trees = {int(k): v for k, v in (inp.get("task_trees") or {}).items()}
dept_trees = {int(k): v for k, v in (inp.get("dept_trees") or {}).items()}
plans_by_year = {int(k): v for k, v in (inp.get("plans_by_year") or {}).items()}
accounts_docs = {int(k): v for k, v in (inp.get("accounts_docs") or {}).items()}

def load_task(py):
    return task_trees.get(int(py))

def load_dept(py):
    return dept_trees.get(int(py))

if op == "series":
    budget = inp["budget"]
    acc_docs_only = {
        yr: (doc["document"] if isinstance(doc, dict) and isinstance(doc.get("document"), dict) else doc)
        for yr, doc in accounts_docs.items()
    }
    acc_full = {
        yr: doc
        for yr, doc in accounts_docs.items()
        if isinstance(doc, dict) and isinstance(doc.get("result"), list)
    }
    ans = build_series_answer_from_loaders(
        release=budget.get("release") or inp["release"],
        area=budget.get("area") or inp["area"],
        budget=budget,
        plans_by_year=plans_by_year,
        task_trees_by_plan_year=task_trees,
        accounts_docs_by_year=acc_docs_only,
        profile=SCHLESWIG_HOLSTEIN,
        tax_overview=inp.get("tax_overview"),
        accounts_by_year=acc_full,
    )
elif op == "comparisons":
    budget = inp["budget"]
    ans = build_comparisons_answer_from_loaders(
        release=budget.get("release") or inp["release"],
        area=budget.get("area") or inp["area"],
        fiscal_year=int(inp["fiscal_year"]),
        budget=budget,
        plans_by_year=plans_by_year,
        task_trees_by_plan_year=task_trees,
        dept_trees_by_plan_year=dept_trees,
        accounts_docs_by_year=accounts_docs,
        profile=SCHLESWIG_HOLSTEIN,
    )
elif op == "flow":
    ans = build_flow_answer_from_loaders(
        release=inp["release"],
        area=inp["area"],
        fiscal_year=int(inp["fiscal_year"]),
        fy_entry=inp["fy_entry"],
        accounts_payload=inp.get("accounts_payload"),
        load_task_lens=load_task,
        budget=inp.get("budget"),
        plans_by_year=plans_by_year or None,
        stored_checks={},
        require_stored_checks=False,
    )
elif op == "investments":
    ans = build_investments_answer_from_loaders(
        release=inp["release"],
        area=inp["area"],
        fiscal_year=int(inp["fiscal_year"]),
        fy_entry=inp["fy_entry"],
        load_task_lens=load_task,
        load_dept_lens=load_dept if dept_trees else None,
        stored_checks={},
        require_stored_checks=False,
    )
else:
    raise ValueError(f"Unknown op: {op}")

sys.stdout.write(json.dumps(ans, ensure_ascii=False))
`;

function toObj(m) {
	if (!m) return {};
	return m instanceof Map ? Object.fromEntries(m.entries()) : m;
}

function normalizeTreeMap(raw) {
	const out = {};
	for (const [k, v] of Object.entries(toObj(raw))) {
		if (!v) continue;
		out[String(k)] = typeof v === "object" && "byId" in v ? { lens: v.lens ?? "task", nodes: [...v.byId.values()] } : v;
	}
	return out;
}

function normalizePlansFromSnapshots(snapshots) {
	const plans = {};
	const taskTrees = {};
	for (const [k, snap] of Object.entries(toObj(snapshots))) {
		if (!snap) continue;
		const py = String(snap.planYear ?? k);
		const defaultDoc = {
			plan_year: Number(py),
			kind: "budget_plan",
			title: `Haushaltsplan ${py}`,
			official_url: "https://example.invalid/plan.pdf",
			sha256: "0".repeat(64),
			pages: 1,
			fetched_at: "2026-01-01T00:00:00Z",
			tables: 1,
			held_back: snap.heldBack ?? 0,
			held_back_tables: [],
			corrections: [],
		};
		plans[py] = {
			plan_year: Number(py),
			columns: snap.columns ?? [],
			document: snap.document
				? { ...defaultDoc, ...snap.document, held_back: snap.document.held_back ?? snap.heldBack ?? 0 }
				: defaultDoc,
			supplements: snap.supplements ?? [],
			lenses: snap.taskIndex ? ["task"] : [],
		};
		if (snap.taskIndex) {
			taskTrees[py] = { lens: "task", nodes: [...snap.taskIndex.byId.values()] };
		}
	}
	return { plans, taskTrees };
}

function runPython(payload) {
	const out = execFileSync(VENV_PYTHON, ["-c", PYTHON_RUNNER], {
		cwd: REPO_ROOT,
		input: JSON.stringify(payload),
		encoding: "utf8",
		maxBuffer: 32 * 1024 * 1024,
	});
	return JSON.parse(out);
}

/** Build a real backend `SeriesList` from synthetic `budget` + `snapshots` (or explicit plans/trees). */
export function buildSyntheticSeries({
	budget,
	snapshots = null,
	plansByYear = null,
	taskTreesByPlanYear = null,
	accountsDocsByYear = null,
	taxOverview = null,
}) {
	const fromSnaps = snapshots ? normalizePlansFromSnapshots(snapshots) : { plans: {}, taskTrees: {} };
	return runPython({
		op: "series",
		release: budget.release ?? DEFAULT_RELEASE,
		area: budget.area ?? DEFAULT_AREA,
		budget,
		plans_by_year: plansByYear ? toObj(plansByYear) : fromSnaps.plans,
		task_trees: taskTreesByPlanYear ? normalizeTreeMap(taskTreesByPlanYear) : fromSnaps.taskTrees,
		accounts_docs: toObj(accountsDocsByYear),
		tax_overview: taxOverview,
	});
}

/** Build a real backend `YearComparisons` from synthetic `budget` + `snapshots` (or explicit plans/trees). */
export function buildSyntheticComparisons({
	fiscalYear,
	budget,
	snapshots = null,
	plansByYear = null,
	taskTreesByPlanYear = null,
	deptTreesByPlanYear = null,
	accountsDocsByYear = null,
}) {
	const fromSnaps = snapshots ? normalizePlansFromSnapshots(snapshots) : { plans: {}, taskTrees: {} };
	const plans = plansByYear ? toObj(plansByYear) : fromSnaps.plans;
	const deptTrees = normalizeTreeMap(deptTreesByPlanYear);
	for (const py of Object.keys(deptTrees)) {
		if (plans[py] && Array.isArray(plans[py].lenses) && !plans[py].lenses.includes("department")) {
			plans[py] = { ...plans[py], lenses: [...plans[py].lenses, "department"] };
		}
	}
	return runPython({
		op: "comparisons",
		release: budget.release ?? DEFAULT_RELEASE,
		area: budget.area ?? DEFAULT_AREA,
		fiscal_year: fiscalYear,
		budget,
		plans_by_year: plans,
		task_trees: taskTreesByPlanYear ? normalizeTreeMap(taskTreesByPlanYear) : fromSnaps.taskTrees,
		dept_trees: deptTrees,
		accounts_docs: toObj(accountsDocsByYear),
	});
}

/** Build a real backend `MoneyFlow` for one fiscal year from synthetic lens index / accounts. */
export function buildSyntheticFlow({
	fiscalYear,
	fyEntry,
	release = DEFAULT_RELEASE,
	area = DEFAULT_AREA,
	accountsPayload = null,
	taskTreesByPlanYear = null,
	budget = null,
	plansByYear = null,
}) {
	return runPython({
		op: "flow",
		release,
		area,
		fiscal_year: fiscalYear,
		fy_entry: fyEntry,
		accounts_payload: accountsPayload,
		task_trees: normalizeTreeMap(taskTreesByPlanYear),
		budget,
		plans_by_year: plansByYear ? toObj(plansByYear) : null,
	});
}

/** Build a real backend `Investments` for one fiscal year from synthetic lens index / fiscal year. */
export function buildSyntheticInvestments({
	fiscalYear,
	fyEntry,
	release = DEFAULT_RELEASE,
	area = DEFAULT_AREA,
	taskTreesByPlanYear = null,
	deptTreesByPlanYear = null,
}) {
	return runPython({
		op: "investments",
		release,
		area,
		fiscal_year: fiscalYear,
		fy_entry: fyEntry,
		task_trees: normalizeTreeMap(taskTreesByPlanYear),
		dept_trees: normalizeTreeMap(deptTreesByPlanYear),
	});
}
