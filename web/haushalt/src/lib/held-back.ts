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

import type { Document, HeldBackTable } from "./api/index.ts";
import { getTrail, type LensIndex } from "./budget.ts";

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
