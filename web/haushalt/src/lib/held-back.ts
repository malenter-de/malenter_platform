// Pure held-back table scoping rules (Requirement 7):
// A figure carries the held-back warning mark only where a table named in
// `Document.held_back_tables` actually feeds it:
// - a held-back `result` table marks its unit, every level above it in the
//   lens, and the year's total built from units;
// - a held-back `financial` table marks only financial figures, never result
//   totals or unit result pages;
// - older frozen answers that carry `held_back > 0` without `held_back_tables`
//   fall back conservatively to marking result figures as before.
// Imports no catalogue and touches no filesystem.

import type { Budget, Document, HeldBackTable, Role } from "./api/index.ts";
import { type ColumnRef, getTrail, type LensIndex } from "./budget.ts";

export interface HeldBackBreakdown {
	total: number;
	result: number;
	financial: number;
	hasBreakdown: boolean;
}

/** Return the held-back `result` tables named by `doc`, or null for legacy documents lacking `held_back_tables`. */
export function getResultHeldBackTables(doc: Document): readonly HeldBackTable[] | null {
	if (doc.held_back <= 0) return [];
	if (doc.held_back_tables === undefined) return null;
	return doc.held_back_tables.filter((table) => table.statement === "result");
}

/** Return the held-back `financial` tables named by `doc` (empty for legacy documents without `held_back_tables`). */
export function getFinancialHeldBackTables(doc: Document): readonly HeldBackTable[] {
	if (doc.held_back <= 0 || doc.held_back_tables === undefined) return [];
	return doc.held_back_tables.filter((table) => table.statement === "financial");
}

/** Count held-back tables by statement kind from `Document.held_back_tables` (or legacy total). */
export function countHeldBackBreakdown(doc: Document | undefined | null): HeldBackBreakdown {
	if (!doc || doc.held_back <= 0) {
		return { total: 0, result: 0, financial: 0, hasBreakdown: doc?.held_back_tables !== undefined };
	}
	if (doc.held_back_tables === undefined) {
		return { total: doc.held_back, result: doc.held_back, financial: 0, hasBreakdown: false };
	}
	let result = 0;
	let financial = 0;
	for (const table of doc.held_back_tables) {
		if (table.statement === "result") result += 1;
		else if (table.statement === "financial") financial += 1;
	}
	const total = doc.held_back_tables.length || doc.held_back;
	return { total, result, financial, hasBreakdown: true };
}

function rolesMatchBasis(a: Role, b: Role): boolean {
	if (a === "actual" || b === "actual") return a === "actual" && b === "actual";
	const aPlan = a === "plan" || a === "previous_plan";
	const bPlan = b === "plan" || b === "previous_plan";
	if (aPlan || bPlan) return aPlan && bPlan;
	return a === b;
}

/**
 * Whether a plan's whole-budget result total for `col` is proven complete by
 * the released data despite held-back unit tables in that document:
 * - true when the document has no held-back `result` tables;
 * - true when another released plan without held-back `result` tables prints
 *   the exact same same-basis `(income, expenses, result)` totals for that
 *   fiscal year (confirming the overall total is complete);
 * - true for an `actual` column when released annual accounts for that fiscal
 *   year confirm the exact same `(income, expenses, result)` totals.
 * Derived strictly from the data, never from a year number.
 */
export function isPlanColumnConfirmedComplete(
	budget: Budget | undefined | null,
	planYear: number,
	col: ColumnRef,
): boolean {
	if (!budget) return false;
	const plan = budget.plans.find((p) => p.plan_year === planYear);
	if (!plan) return false;
	if (wholeResultHeldBackCount(plan.document) === 0) return true;

	const colTotals = plan.totals.find((t) => t.fiscal_year === col.fiscalYear && t.role === col.role);
	if (!colTotals || colTotals.expenses === null) return false;

	for (const other of budget.plans) {
		if (other.plan_year === planYear) continue;
		if (wholeResultHeldBackCount(other.document) > 0) continue;
		const match = other.totals.find(
			(t) =>
				t.fiscal_year === col.fiscalYear &&
				rolesMatchBasis(t.role, col.role) &&
				t.income === colTotals.income &&
				t.expenses === colTotals.expenses &&
				t.result === colTotals.result,
		);
		if (match) return true;
	}

	if (col.role === "actual") {
		const fy = budget.years?.find((y) => y.fiscal_year === col.fiscalYear);
		const acc = fy?.accounts?.totals;
		if (
			acc &&
			acc.income === colTotals.income &&
			acc.expenses === colTotals.expenses &&
			acc.result === colTotals.result
		) {
			return true;
		}
	}

	return false;
}

/**
 * Count of held-back tables that feed the whole budget's result total built
 * from partial plans. A financial-only hold-back returns 0.
 */
export function wholeResultHeldBackCount(doc: Document): number {
	const resultTables = getResultHeldBackTables(doc);
	if (resultTables === null) return doc.held_back;
	return resultTables.length;
}

/**
 * Effective held-back `result` table count for a plan's whole-budget total in
 * `col`: returns 0 when the overall total is confirmed complete by the data.
 */
export function planColumnResultHeldBackCount(
	doc: Document,
	budget: Budget | undefined | null,
	planYear: number,
	col: ColumnRef,
): number {
	const raw = wholeResultHeldBackCount(doc);
	if (raw === 0) return 0;
	if (isPlanColumnConfirmedComplete(budget, planYear, col)) return 0;
	return raw;
}

/**
 * Count of held-back `result` tables that feed `nodeId` under `index`:
 * - at `"root"`, every held-back `result` table in the document;
 * - at any other node, only held-back `result` tables whose unit sits at or
 *   below `nodeId` in `index`.
 */
export function nodeResultHeldBackCount(doc: Document, index: LensIndex | null, nodeId: string): number {
	const resultTables = getResultHeldBackTables(doc);
	if (resultTables === null) return doc.held_back;
	if (resultTables.length === 0) return 0;
	if (nodeId === "root") return resultTables.length;
	if (!index) return resultTables.length;

	let count = 0;
	for (const table of resultTables) {
		const unitNode = index.unitNodeBySlug.get(table.unit.slug);
		if (!unitNode) continue;
		const trail = getTrail(index, unitNode.id);
		if (trail.some((ancestor) => ancestor.id === nodeId)) {
			count += 1;
		}
	}
	return count;
}

/**
 * Effective held-back `result` table count for `nodeId` in `col`:
 * at `"root"`, returns 0 when the overall plan total for `col` is confirmed
 * complete by the data; below `"root"`, marks only units and levels whose sums
 * depend on a held-back `result` table.
 */
export function nodeColumnResultHeldBackCount(
	doc: Document,
	index: LensIndex | null,
	nodeId: string,
	budget: Budget | undefined | null,
	planYear: number,
	col: ColumnRef,
): number {
	if (nodeId === "root") {
		return planColumnResultHeldBackCount(doc, budget, planYear, col);
	}
	return nodeResultHeldBackCount(doc, index, nodeId);
}

/** Count of held-back `result` tables belonging directly to `unitSlug` (or legacy fallback). */
export function unitResultHeldBackCount(doc: Document, unitSlug: string): number {
	const resultTables = getResultHeldBackTables(doc);
	if (resultTables === null) return doc.held_back;
	return resultTables.filter((table) => table.unit.slug === unitSlug).length;
}

/** Count of held-back `financial` tables belonging directly to `unitSlug`. */
export function unitFinancialHeldBackCount(doc: Document, unitSlug: string): number {
	return getFinancialHeldBackTables(doc).filter((table) => table.unit.slug === unitSlug).length;
}
