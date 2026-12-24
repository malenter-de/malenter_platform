// Pure document-level and unit-level held-back table helpers.
// Cross-plan confirmation and per-node ancestor rollup live in the backend
// (`haushalt.series`: `getSeries`, `getComparisons`, `getFlow`); the portal
// keeps only single-document/unit breakdown helpers for `/daten/`, `/methode/`,
// unit detail pages and the compact brief.
// Imports no catalogue and touches no filesystem.

import type { Document, HeldBackTable } from "./api/index.ts";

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

/**
 * Count of held-back tables that feed the whole budget's result total built
 * from partial plans. A financial-only hold-back returns 0.
 */
export function wholeResultHeldBackCount(doc: Document): number {
	const resultTables = getResultHeldBackTables(doc);
	if (resultTables === null) return doc.held_back;
	return resultTables.length;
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
