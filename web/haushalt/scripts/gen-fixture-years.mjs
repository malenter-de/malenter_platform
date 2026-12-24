// Compute Budget.years from a municipality's released plans according to the
// OpenAPI contract (spec/api/haushalt.openapi.yaml: FiscalYear, YearSource)
// and write or verify it on the frozen test fixtures.
//
// Usage:
//   node scripts/gen-fixture-years.mjs          # update fixture budget files
//   node scripts/gen-fixture-years.mjs --check  # exit 1 if any fixture drifts

import { readdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";

const BEST_PRIORITY = {
	actual: 0,
	plan: 1,
	previous_plan: 2,
	planning: 3,
};

const PLANNED_PRIORITY = {
	plan: 0,
	previous_plan: 1,
};

const STATUS_BY_ROLE = {
	actual: "actual",
	plan: "plan",
	previous_plan: "plan",
	planning: "planning",
};

function figureKindForPlanRole(role) {
	if (role === "actual") return "preliminary_result";
	if (role === "planning") return "financial_planning";
	return "planned";
}

function toYearSource(candidate) {
	const { totals } = candidate;
	const totalsObj = {
		fiscal_year: candidate.fiscal_year,
		role: candidate.role,
		income: totals.income === null ? null : Math.trunc(totals.income),
		expenses: totals.expenses === null ? null : Math.trunc(totals.expenses),
		result: totals.result === null ? null : Math.trunc(totals.result),
	};
	if (totals.replaced && typeof totals.replaced === "object") {
		totalsObj.replaced = { ...totals.replaced };
	}
	totalsObj.figure_kind = figureKindForPlanRole(candidate.role);
	const out = {
		plan_year: candidate.plan_year,
		role: candidate.role,
		totals: totalsObj,
	};
	if (candidate.supplement !== null && candidate.supplement !== undefined) {
		out.supplement = candidate.supplement;
	}
	out.figure_kind = figureKindForPlanRole(candidate.role);
	return out;
}

function pickBest(candidates, priorityMap) {
	return candidates.reduce((best, candidate) => {
		const pDiff = priorityMap[candidate.role] - priorityMap[best.role];
		if (pDiff !== 0) return pDiff < 0 ? candidate : best;
		return candidate.plan_year > best.plan_year ? candidate : best;
	});
}

/**
 * Pure implementation of the OpenAPI FiscalYear selection rule over a budget's
 * `plans` array and optional `accounts` map (fiscal_year -> AccountsSummary).
 * Mirrors `packages/haushalt/src/haushalt/years.py`.
 */
export function computeFiscalYears(plans, accounts = null) {
	const seenPlanYears = new Set();
	const candidatesByYear = new Map();

	for (const plan of plans) {
		const planYear = Number(plan.plan_year);
		if (seenPlanYears.has(planYear)) {
			throw new Error(`Duplicate plan_year ${planYear}`);
		}
		seenPlanYears.add(planYear);

		const planSupplements = Array.isArray(plan.supplements) ? plan.supplements : [];
		const maxPlanSupp = planSupplements.length > 0 ? Math.max(...planSupplements.map((s) => Number(s.number))) : null;
		const seenPlanCols = new Set();
		for (const column of plan.totals) {
			const role = String(column.role);
			if (role === "commitment") continue;
			if (!(role in BEST_PRIORITY)) {
				throw new Error(`Unsupported column role "${role}" in plan ${planYear}`);
			}
			if (column.fiscal_year === null || column.fiscal_year === undefined) continue;
			const fy = Number(column.fiscal_year);
			if (role === "plan" && fy !== planYear) {
				throw new Error(`Plan ${planYear} has role "plan" for mismatched fiscal_year ${fy}`);
			}
			const colKey = `${fy}:${role}`;
			if (seenPlanCols.has(colKey)) {
				throw new Error(`Duplicate column (${fy}, "${role}") in plan ${planYear}`);
			}
			seenPlanCols.add(colKey);

			const replaced = column.replaced;
			let colSupp = null;
			if (replaced && typeof replaced === "object" && replaced.supplement != null) {
				colSupp = Number(replaced.supplement);
			} else if (role === "plan" && maxPlanSupp !== null) {
				colSupp = maxPlanSupp;
			}

			const list = candidatesByYear.get(fy) ?? [];
			list.push({ plan_year: planYear, fiscal_year: fy, role, totals: column, supplement: colSupp });
			candidatesByYear.set(fy, list);
		}
	}

	const sortedYears = [...candidatesByYear.keys()].sort((a, b) => a - b);
	return sortedYears.map((fy) => {
		const candidates = candidatesByYear.get(fy);
		const best = pickBest(candidates, BEST_PRIORITY);
		const plannedCandidates = candidates.filter((c) => c.role in PLANNED_PRIORITY);
		const planned = plannedCandidates.length > 0 ? pickBest(plannedCandidates, PLANNED_PRIORITY) : null;
		const accSummary = accounts ? (accounts.get(fy) ?? null) : null;
		const accTotals = accSummary?.totals ?? null;
		const hasAccountsResult =
			accTotals !== null && (accTotals.income !== null || accTotals.expenses !== null || accTotals.result !== null);
		const status = hasAccountsResult ? "actual" : STATUS_BY_ROLE[best.role];
		const partsFigureKind = figureKindForPlanRole(best.role);
		const figureKind = hasAccountsResult ? "annual_accounts" : partsFigureKind;
		const entry = {
			fiscal_year: fy,
			status,
			best: toYearSource(best),
			planned: planned ? toYearSource(planned) : null,
			figure_kind: figureKind,
			parts_figure_kind: partsFigureKind,
		};
		if (accounts !== null) {
			entry.accounts = accSummary;
		}
		return entry;
	});
}

async function collectBudgetFiles(pkgRoot) {
	const files = [];
	for (const relDir of ["tests/fixture/api/v1/budget", "tests/fixture-multi/api/v1/budget"]) {
		const dir = path.join(pkgRoot, relDir);
		const entries = await readdir(dir, { withFileTypes: true });
		for (const entry of entries) {
			if (entry.isFile() && /^[0-9]{12}\.json$/.test(entry.name)) {
				files.push(path.join(dir, entry.name));
			}
		}
	}
	return files.sort();
}

const isMain = process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (isMain) {
	const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
	const checkOnly = process.argv.includes("--check");
	const files = await collectBudgetFiles(pkgRoot);
	let drifted = false;

	for (const filePath of files) {
		const raw = await readFile(filePath, "utf8");
		const parsed = JSON.parse(raw);
		const years = computeFiscalYears(parsed.plans);
		const updated = {
			release: parsed.release,
			area: parsed.area,
			plans: parsed.plans,
			years,
		};
		const formatted = `${JSON.stringify(updated, null, "\t")}\n`;
		if (checkOnly) {
			if (raw !== formatted) {
				console.error(
					`${path.relative(pkgRoot, filePath)} has drifted from the fiscal-years rule; run "node scripts/gen-fixture-years.mjs".`,
				);
				drifted = true;
			}
		} else if (raw !== formatted) {
			await writeFile(filePath, formatted, "utf8");
		}
	}

	if (checkOnly && drifted) {
		process.exit(1);
	}
}
