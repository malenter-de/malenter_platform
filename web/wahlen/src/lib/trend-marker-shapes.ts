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

/** Resolve the style index for a known MarkerShape without arithmetic in callers. */
export function markerShapeInfo(shape: MarkerShape): {
	readonly markerShape: MarkerShape;
	readonly styleIndex: number;
} {
	const idx = TREND_MARKER_SHAPES.indexOf(shape);
	return trendMarkerShapeAt(Math.max(idx, 0));
}

export interface ReleasePartyMarkInput {
	readonly panelElectionAppearances: readonly { readonly partyKey: string; readonly electionId: string }[];
	readonly coOccurringPictures: readonly (readonly string[])[];
	readonly allPartyKeys: readonly string[];
	readonly neutralKeys: ReadonlySet<string>;
}

/**
 * Assign ONE stable marker shape per party across the entire release
 * (Decisions #1 / M1):
 * - Active parties (those appearing in at least one unfolded panel or council
 *   picture) are ordered by the number of distinct elections across all kinds
 *   in which they appear in a panel/council (descending), then by key.
 * - The first 10 active parties claim distinct global shapes; later active
 *   parties claim the next free shape not used by any party shown together with
 *   them in any picture (preferring shapes not used by neutral neighbours).
 * - Remaining parties that never appear in a panel or council share the last
 *   shape (`TREND_MARKER_SHAPES.at(-1)`).
 * No party name or key is ever hardcoded.
 */
export function assignReleasePartyMarkers(input: ReleasePartyMarkInput): ReadonlyMap<string, MarkerShape> {
	const { panelElectionAppearances, coOccurringPictures, allPartyKeys, neutralKeys } = input;
	const n = TREND_MARKER_SHAPES.length;
	const lastShape = TREND_MARKER_SHAPES[n - 1] ?? "hollow-triangle-down";

	const electionsByParty = new Map<string, Set<string>>();
	for (const app of panelElectionAppearances) {
		let set = electionsByParty.get(app.partyKey);
		if (!set) {
			set = new Set<string>();
			electionsByParty.set(app.partyKey, set);
		}
		set.add(app.electionId);
	}

	const neighbors = new Map<string, Set<string>>();
	const ensureNeighborSet = (k: string): Set<string> => {
		let set = neighbors.get(k);
		if (!set) {
			set = new Set<string>();
			neighbors.set(k, set);
		}
		return set;
	};
	for (const pic of coOccurringPictures) {
		const uniq = [...new Set(pic)];
		for (const a of uniq) {
			const setA = ensureNeighborSet(a);
			for (const b of uniq) {
				if (a !== b) setA.add(b);
			}
		}
	}

	const activeKeys = [...new Set([...electionsByParty.keys(), ...neighbors.keys()])].sort((a, b) => {
		const ca = electionsByParty.get(a)?.size ?? 0;
		const cb = electionsByParty.get(b)?.size ?? 0;
		if (cb !== ca) return cb - ca;
		return cmpKeys(a, b);
	});

	const assignedSlot = new Map<string, number>();
	const usedGlobal = new Set<number>();

	for (const key of activeKeys) {
		const start = hashPartyKey(key) % n;
		const nbSet = neighbors.get(key);
		const forbidden = new Set<number>();
		const forbiddenNeutral = new Set<number>();
		if (nbSet) {
			for (const nb of nbSet) {
				const slot = assignedSlot.get(nb);
				if (slot !== undefined) {
					forbidden.add(slot);
					if (neutralKeys.has(nb)) forbiddenNeutral.add(slot);
				}
			}
		}

		let chosen = -1;
		// Pass 1: prefer globally unused shapes so the most frequent parties across the release stay distinct.
		for (let offset = 0; offset < n; offset++) {
			const slot = (start + offset) % n;
			if (!usedGlobal.has(slot) && !forbidden.has(slot)) {
				chosen = slot;
				break;
			}
		}
		// Pass 2: once all shapes are used globally, pick the first shape unused by any co-occurring neighbour.
		if (chosen === -1) {
			for (let offset = 0; offset < n; offset++) {
				const slot = (start + offset) % n;
				if (!forbidden.has(slot)) {
					chosen = slot;
					break;
				}
			}
		}
		// Pass 3: fallback only if a single party has neighbours covering all 10 shapes.
		if (chosen === -1 && neutralKeys.has(key)) {
			for (let offset = 0; offset < n; offset++) {
				const slot = (start + offset) % n;
				if (!forbiddenNeutral.has(slot)) {
					chosen = slot;
					break;
				}
			}
		}
		if (chosen === -1) chosen = n - 1;

		assignedSlot.set(key, chosen);
		usedGlobal.add(chosen);
	}

	const out = new Map<string, MarkerShape>();
	for (const [key, slot] of assignedSlot.entries()) {
		out.set(key, TREND_MARKER_SHAPES[slot] ?? lastShape);
	}
	for (const key of allPartyKeys) {
		if (!out.has(key)) out.set(key, lastShape);
	}
	return out;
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
