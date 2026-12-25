// Thin lookup helpers for precomputed withheld-table answers delivered by `getCaveats`.
// All filtering, statement counting, ancestor rollup, and root confirmed-complete
// resolution happen in the backend (`packages/haushalt/src/haushalt/caveats.py`).
// Imports no catalogue and touches no filesystem.

import type { CaveatDocument, Caveats, CaveatUnit, DocumentHeldBackSummary } from "./api/index.ts";

export interface HeldBackBreakdown {
	total: number;
	result: number;
	financial: number;
	hasBreakdown: boolean;
}

/** Find one released document's precomputed caveat summary by SHA-256. */
export function findCaveatDocumentBySha(caveats: Caveats | null | undefined, sha256: string): CaveatDocument | null {
	if (!caveats) return null;
	return caveats.documents.find((entry) => entry.sha256 === sha256) ?? null;
}

/** Find one released document's precomputed held-back breakdown by SHA-256. */
export function findDocumentHeldBack(
	caveats: Caveats | null | undefined,
	sha256: string,
): DocumentHeldBackSummary | null {
	return findCaveatDocumentBySha(caveats, sha256)?.held_back ?? null;
}

/** Convert a backend `DocumentHeldBackSummary` into the display breakdown shape. */
export function heldBackBreakdownFromSummary(
	summary: DocumentHeldBackSummary | null | undefined,
	fallbackTotal = 0,
): HeldBackBreakdown {
	if (!summary) {
		return { total: fallbackTotal, result: fallbackTotal, financial: 0, hasBreakdown: false };
	}
	return {
		total: summary.total_count,
		result: summary.result_count,
		financial: summary.financial_count,
		hasBreakdown: summary.tables.length > 0,
	};
}

/** Find one unit's precomputed caveat entry for `(planYear, slug)`. */
export function findCaveatUnitEntry(
	caveats: Caveats | null | undefined,
	planYear: number,
	unitSlug: string,
): CaveatUnit | null {
	if (!caveats) return null;
	const plan = caveats.plans.find((p) => p.plan_year === planYear);
	if (!plan) return null;
	return plan.units.find((u) => u.slug === unitSlug) ?? null;
}

/** Count held-back tables belonging to one unit directly from `getCaveats`. */
export function unitHeldBackCountFromCaveats(
	caveats: Caveats | null | undefined,
	planYear: number,
	unitSlug: string,
): number {
	const unit = findCaveatUnitEntry(caveats, planYear, unitSlug);
	if (!unit) return 0;
	return unit.held_back_result_tables.length + unit.held_back_financial_tables.length;
}
