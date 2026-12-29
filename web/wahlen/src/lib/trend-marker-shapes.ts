// Deterministic party marker-shape assignment for TrendPanels and TrendAllInOne.
// Permitted by scripts/check-no-arithmetic.mjs solely to hash stable release
// party keys into the 10 distinct marker shapes, independent of rank or locale.
// Never reads raw API figure fields (votes, share_percent, ...) or imports api/client.ts.

import type { MarkerShape } from "./chart-types.ts";

export const TREND_MARKER_SHAPES: readonly MarkerShape[] = [
	"circle",
	"square",
	"diamond",
	"triangle-up",
	"hollow-circle",
	"triangle-down",
	"hollow-square",
	"hollow-diamond",
	"hollow-triangle-up",
	"hollow-triangle-down",
];

/** Cycle deterministically through the 10 distinct marker shapes by visual series index. */
export function trendMarkerShapeAt(index: number): { readonly markerShape: MarkerShape; readonly styleIndex: number } {
	const styleIndex = ((index % TREND_MARKER_SHAPES.length) + TREND_MARKER_SHAPES.length) % TREND_MARKER_SHAPES.length;
	return { markerShape: TREND_MARKER_SHAPES[styleIndex] ?? "circle", styleIndex };
}

/** Deterministic FNV-1a 32-bit hash of a stable release key, independent of rank or locale. */
function hashPartyKey(key: string): number {
	let h = 2166136261;
	for (let i = 0; i < key.length; i++) {
		h ^= key.charCodeAt(i);
		h = Math.imul(h, 16777619);
	}
	return h >>> 0;
}

function cmpKeys(a: string, b: string): number {
	return a < b ? -1 : a > b ? 1 : 0;
}

/**
 * Assign a stable marker shape per party key, independent of rank or locale:
 * Tier 1: active canonical municipality keys for this kind (sorted by key).
 * Tier 2: ended canonical municipality keys for this kind (sorted by key).
 * Tier 3: extra unfolded keys across all places of this kind (sorted by key),
 *         claimed against the same canonical slot set so every page of the kind
 *         assigns the exact same mark to every party (even one shown by only
 *         some places).
 * Tier 4: any remaining page-local keys (sorted by key), claimed against the
 *         canonical slot set so missing canonical parties on a single page never
 *         shift another party's mark.
 * Guarantees identical marks across Start, History, Place, Council, and Election
 * seats, and distinct marks for every party shown together in one picture.
 */
export function assignStablePartyMarkers(params: {
	readonly panelKeys: readonly string[];
	readonly canonicalActiveKeys: readonly string[];
	readonly canonicalEndedKeys: readonly string[];
	readonly kindExtraKeys?: readonly string[];
	readonly neutralKeys: ReadonlySet<string>;
}): { readonly markerShape: MarkerShape; readonly styleIndex: number }[] {
	const { panelKeys, canonicalActiveKeys, canonicalEndedKeys, kindExtraKeys = [], neutralKeys } = params;
	const n = TREND_MARKER_SHAPES.length;
	const assigned = new Map<string, number>();
	const usedCanonical = new Set<number>();

	const claim = (key: string, taken: Set<number>, takenNeutral: Set<number>): number => {
		const start = hashPartyKey(key) % n;
		for (let offset = 0; offset < n; offset++) {
			const slot = (start + offset) % n;
			if (!taken.has(slot)) {
				taken.add(slot);
				if (neutralKeys.has(key)) takenNeutral.add(slot);
				return slot;
			}
		}
		if (neutralKeys.has(key)) {
			for (let offset = 0; offset < n; offset++) {
				const slot = (start + offset) % n;
				if (!takenNeutral.has(slot)) {
					takenNeutral.add(slot);
					return slot;
				}
			}
		}
		return start;
	};

	const usedCanonicalNeutral = new Set<number>();
	const tier1 = [...new Set(canonicalActiveKeys)].sort(cmpKeys);
	for (const key of tier1) {
		assigned.set(key, claim(key, usedCanonical, usedCanonicalNeutral));
	}
	const tier2 = [...new Set(canonicalEndedKeys)].filter((k) => !assigned.has(k)).sort(cmpKeys);
	for (const key of tier2) {
		assigned.set(key, claim(key, usedCanonical, usedCanonicalNeutral));
	}
	const tier3 = [...new Set(kindExtraKeys)].filter((k) => !assigned.has(k)).sort(cmpKeys);
	for (const key of tier3) {
		assigned.set(key, claim(key, usedCanonical, usedCanonicalNeutral));
	}
	const tier4 = [...new Set(panelKeys)].filter((k) => !assigned.has(k)).sort(cmpKeys);
	for (const key of tier4) {
		assigned.set(key, claim(key, usedCanonical, usedCanonicalNeutral));
	}

	return panelKeys.map((key) => trendMarkerShapeAt(assigned.get(key) ?? 0));
}
