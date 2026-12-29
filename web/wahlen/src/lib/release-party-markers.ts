// Release-wide party marker-shape collector (Decisions #1 / Review 2 M1).
// Pure zero-arithmetic data collector: walks the frozen release once during
// static path generation and delegates deterministic slot assignment to
// assignReleasePartyMarkers in trend-marker-shapes.ts.

import type { Catalogue, Council, ElectionDetail, ElectionKind, History, PlaceDetail } from "./api/client.ts";
import type { MarkerShape } from "./chart-types.ts";
import { indexParties, resolvePartyColourClass } from "./party-colours.ts";
import { assignReleasePartyMarkers } from "./trend-marker-shapes.ts";

function seatGroupKey(group: { readonly party_key: string | null; readonly name: string }): string {
	return group.party_key ?? `unmapped:${group.name}`;
}

export function buildReleasePartyMarkers(params: {
	readonly catalogue: Catalogue;
	readonly historiesByKind: ReadonlyMap<ElectionKind, History>;
	readonly placesBySlug: ReadonlyMap<string, PlaceDetail>;
	readonly detailsBySlug: ReadonlyMap<string, ElectionDetail>;
	readonly council: Council | null;
}): ReadonlyMap<string, MarkerShape> {
	const { catalogue, historiesByKind, placesBySlug, detailsBySlug, council } = params;
	const partyMap = indexParties(catalogue.parties);

	const panelElectionAppearances: { readonly partyKey: string; readonly electionId: string }[] = [];
	const coOccurringPictures: string[][] = [];
	const allKeys = new Set<string>(catalogue.parties.map((p) => p.key));

	const recordSeriesSet = (
		kind: ElectionKind,
		turnoutPoints: readonly { readonly election: string }[],
		series: readonly {
			readonly contest: string;
			readonly folded: boolean;
			readonly party: { readonly key: string };
			readonly points: readonly {
				readonly election: string;
				readonly share_percent: number | null;
				readonly votes: number | null;
			}[];
		}[],
	) => {
		const byContest = new Map<string, (typeof series)[number][]>();
		for (const s of series) {
			allKeys.add(s.party.key);
			if (s.folded) continue;
			const list = byContest.get(s.contest) ?? [];
			list.push(s);
			byContest.set(s.contest, list);
		}
		if (turnoutPoints.length < 3) return;
		const latestSlug = turnoutPoints.at(-1)?.election ?? "";
		const hasLatest = (s: (typeof series)[number]): boolean => {
			if (!latestSlug) return true;
			const pt = s.points.find((p) => p.election === latestSlug);
			return Boolean(pt && (pt.share_percent !== null || pt.votes !== null));
		};
		for (const unfolded of byContest.values()) {
			let shown = unfolded;
			if (unfolded.length > 10) {
				const active = unfolded.filter(hasLatest);
				shown = active.length > 0 ? active : unfolded.slice(0, 10);
			}
			const keys: string[] = [];
			for (const s of shown) {
				keys.push(s.party.key);
				for (const pt of s.points) {
					if (pt.share_percent !== null || pt.votes !== null) {
						panelElectionAppearances.push({ partyKey: s.party.key, electionId: `${kind}:${pt.election}` });
					}
				}
			}
			if (keys.length > 0) coOccurringPictures.push(keys);
		}
	};

	for (const history of historiesByKind.values()) {
		recordSeriesSet(history.kind, history.turnout.points, history.series);
	}
	for (const placeDetail of placesBySlug.values()) {
		for (const kindEntry of placeDetail.kinds) {
			recordSeriesSet(kindEntry.kind, kindEntry.turnout.points, kindEntry.series);
		}
	}

	if (council) {
		const currentKeys = council.seats.groups.map(seatGroupKey);
		for (const k of currentKeys) {
			allKeys.add(k);
			panelElectionAppearances.push({ partyKey: k, electionId: `council:${council.election}` });
		}
		if (currentKeys.length > 0) coOccurringPictures.push(currentKeys);

		for (const [idx, earlier] of council.earlier.entries()) {
			const keys = earlier.seats.groups.map(seatGroupKey);
			for (const k of keys) {
				allKeys.add(k);
				panelElectionAppearances.push({ partyKey: k, electionId: `council:${earlier.election}` });
			}
			if (keys.length > 0) coOccurringPictures.push(keys);
			if (idx === 0) coOccurringPictures.push([...currentKeys, ...keys]);
		}
	}

	for (const detail of detailsBySlug.values()) {
		if (!detail.seats) continue;
		const keys = detail.seats.groups.map(seatGroupKey);
		for (const k of keys) {
			allKeys.add(k);
			panelElectionAppearances.push({ partyKey: k, electionId: `seats:${detail.election.slug}` });
		}
		if (keys.length > 0) coOccurringPictures.push(keys);
	}

	const neutralKeys = new Set<string>();
	for (const key of allKeys) {
		if (key.startsWith("unmapped:") || resolvePartyColourClass(key, partyMap) === "party-neutral") {
			neutralKeys.add(key);
		}
	}

	return assignReleasePartyMarkers({
		panelElectionAppearances,
		coOccurringPictures,
		allPartyKeys: [...allKeys],
		neutralKeys,
	});
}
