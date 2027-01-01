// Pure view model for SeatsSummary.svelte so the Svelte component never imports
// generated API contract types. Zero arithmetic.

import type { Locale } from "web-shared/locales";
import type { History, Party, Seats } from "./api/client.ts";
import type { MarkerShape } from "./chart-types.ts";
import { formatSeatGroupWords, resolveSeatGroupMarkers } from "./council-models.ts";
import { computeSeatStripLayouts } from "./hemicycle-geometry.ts";
import { indexParties, resolvePartyColourClass } from "./party-colours.ts";

export interface SeatsSummaryGroupItem {
	readonly name: string;
	readonly seats: number;
	readonly directSeatsText: string;
	readonly colourClass: string;
	readonly isNeutral: boolean;
	readonly shape: MarkerShape;
	readonly words: string;
}

export interface SeatsSummaryModel {
	readonly total: number;
	readonly majority: number;
	readonly hasDirectSeats: boolean;
	readonly majorityLeftPct: number | null;
	readonly groups: readonly SeatsSummaryGroupItem[];
}

export interface BuildSeatsSummaryOptions {
	readonly seats: Seats;
	readonly parties: readonly Party[];
	readonly locale: Locale;
	readonly municipalHistory?: History;
	readonly releasePartyMarkers?: ReadonlyMap<string, MarkerShape>;
}

export function buildSeatsSummaryModel(options: BuildSeatsSummaryOptions): SeatsSummaryModel {
	const { seats, parties, locale, municipalHistory, releasePartyMarkers } = options;
	const partyMap = indexParties(parties);
	const hasDirectSeats = seats.groups.some((g) => g.direct_seats !== null);

	const shapes = resolveSeatGroupMarkers({
		groups: seats.groups,
		partyMap,
		municipalHistory,
		releasePartyMarkers,
		extraCanonicalActive: seats.groups.map((g) => g.party_key ?? `unmapped:${g.name}`),
	});

	const stripLayout = computeSeatStripLayouts([
		{
			id: "election-seats",
			total: seats.total,
			majority: seats.majority,
			segments: seats.groups.map((g) => ({
				key: g.party_key ?? `unmapped:${g.name}`,
				seats: g.seats,
			})),
		},
	])[0];

	const groups: SeatsSummaryGroupItem[] = seats.groups.map((group, idx) => {
		const colourClass = resolvePartyColourClass(group.party_key, partyMap);
		const shape = shapes[idx] ?? "circle";
		return {
			name: group.name,
			seats: group.seats,
			directSeatsText: group.direct_seats !== null ? `${group.direct_seats}` : "–",
			colourClass,
			isNeutral: colourClass === "party-neutral",
			shape,
			words: formatSeatGroupWords(group, locale),
		};
	});

	return {
		total: seats.total,
		majority: seats.majority,
		hasDirectSeats,
		majorityLeftPct: stripLayout ? stripLayout.majorityLeftPct : null,
		groups,
	};
}
