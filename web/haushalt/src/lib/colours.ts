// Single source of truth for mapping budget nodes to colour slots and shade steps.
// No other module computes a slot.
//
// Rules:
// - Top-level task area with one-segment framework code 1..7 -> slot "1".."7".
// - Top-level task node without a one-segment code (e.g. "unassigned") -> "unassigned"
//   (a distinct neutral separate from the combined "Übrige" ring segment "other").
// - Descendants of a task area inherit the area's slot; when a sibling rank is
//   passed, they receive a shade step 1..5 cycling by rank.
// - Whole-budget root and the "department" ("Nach Amt") lens use the neutral
//   slot ("neutral", backed by --hh-whole / --arbo-cat-slate), with shade steps
//   1..5 cycling by rank for department entries — never slots 1..8.

export interface ColourNodeLike {
	readonly id: string;
	readonly parent: string | null;
	readonly code?: string | null;
}

export interface ColourTreeLike {
	readonly lens: string;
	readonly root: { readonly id: string };
	readonly byId: ReadonlyMap<string, ColourNodeLike>;
}

export const AREA_SLOTS = ["1", "2", "3", "4", "5", "6", "7"] as const;
export type AreaSlot = (typeof AREA_SLOTS)[number];

export const CHART_SLOTS = ["1", "2", "3", "4", "5", "6", "7", "8"] as const;
export type ChartSlot = (typeof CHART_SLOTS)[number] | "other" | "unassigned" | "neutral";

/** Fixed slot for income views and income bands (--hh-income, slot 8, never a task area slot). */
export const INCOME_SLOT: ChartSlot = "8";

export const SHADE_STEPS = [1, 2, 3, 4, 5] as const;
export type ShadeStep = (typeof SHADE_STEPS)[number];

/** Maximum individual segments on any shaded ring (departments, task descendants, income, unit kinds). */
export const MAX_SHADED_SEGMENTS = SHADE_STEPS.length;

export interface NodeColour {
	slot: ChartSlot;
	shade?: ShadeStep;
}

const SINGLE_SEGMENT_AREA_CODE = /^[1-7]$/;

/** Return the income chart colour (slot 8, --hh-income) with an optional shade step by rank. */
export function incomeColour(rank?: number): NodeColour {
	return rank !== undefined ? { slot: INCOME_SLOT, shade: shadeForRank(rank) } : { slot: INCOME_SLOT };
}

/**
 * Return the fixed chart slot for a top-level task node from its one-segment
 * product-framework code ("1".."7"), or "unassigned" when no such code is present.
 */
export function areaSlot(node: { readonly code?: string | null } | null | undefined): AreaSlot | "unassigned" {
	const code = node?.code?.trim();
	if (code && SINGLE_SEGMENT_AREA_CODE.test(code)) {
		return code as AreaSlot;
	}
	return "unassigned";
}

/** Cycle a non-negative sibling rank across the 5 shade steps (1..5). */
export function shadeForRank(rank: number): ShadeStep {
	const count = SHADE_STEPS.length;
	const idx = ((Math.trunc(rank) % count) + count) % count;
	return SHADE_STEPS[idx];
}

/**
 * Resolve a node's chart slot and optional shade step inside a lens tree:
 * - "department" lens: always the neutral slate ramp ("neutral" + shade when ranked).
 * - "task" lens root: "neutral" (--hh-whole).
 * - "task" lens top-level node: areaSlot(node), base colour (no shade).
 * - "task" lens descendant: areaSlot(topAncestor), plus shade step when rank is provided.
 */
export function nodeColour(index: ColourTreeLike, nodeId: string, rank?: number): NodeColour {
	if (index.lens === "department") {
		return rank !== undefined ? { slot: "neutral", shade: shadeForRank(rank) } : { slot: "neutral" };
	}

	if (nodeId === index.root.id) {
		return { slot: "neutral" };
	}

	const chain: ColourNodeLike[] = [];
	let current = index.byId.get(nodeId);
	while (current) {
		chain.unshift(current);
		current = current.parent !== null ? index.byId.get(current.parent) : undefined;
	}

	if (chain.length < 2) {
		return { slot: "unassigned" };
	}

	const slot = areaSlot(chain[1]);
	if (chain.length === 2 || rank === undefined) {
		return { slot };
	}
	return { slot, shade: shadeForRank(rank) };
}
