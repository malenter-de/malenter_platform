// Pure analysis of an event's occurrences for EventDetail.astro (F8 & Item 1):
// determines which fields are uniform across a series (shown once above the dates)
// vs. differing per date (shown on each date card), and splits long series after 10 dates.

import type { CalendarDate, Place, SourceRef } from "./api/types.ts";

export const MAX_VISIBLE_SERIES_DATES = 10;

export interface SeriesSummary {
	readonly allCancelled: boolean;
	readonly allWithdrawn: boolean;
	readonly allTentative: boolean;
	readonly allStruck: boolean;
	readonly placeUniform: boolean;
	readonly commonPlace: Place | null;
	readonly organiserUniform: boolean;
	readonly commonOrganiser: string | null;
	readonly sourceUniform: boolean;
	readonly commonSource: SourceRef;
	readonly uniqueSources: readonly SourceRef[];
	readonly furtherSourcesUniform: boolean;
	readonly commonFurtherSources: readonly SourceRef[];
	readonly correctedUniform: boolean;
	readonly commonCorrected: readonly string[];
	readonly readByModelUniform: boolean;
	readonly commonReadByModel: boolean;
	readonly licenceUniform: boolean;
	readonly commonLicence: string | null;
	readonly visibleOccurrences: readonly CalendarDate[];
	readonly foldedOccurrences: readonly CalendarDate[];
}

function placeKey(place: Place | null): string {
	if (!place) return "null";
	return JSON.stringify([place.name, place.address, place.village, place.outside]);
}

function sourceKey(source: SourceRef): string {
	return JSON.stringify([source.id, source.name, source.url]);
}

function furtherSourcesKey(list: readonly SourceRef[]): string {
	return JSON.stringify(list.map((s) => [s.id, s.name, s.url]));
}

function stringListKey(list: readonly string[]): string {
	return JSON.stringify(list);
}

/** Analyze uniform vs. per-date differing attributes of one event's occurrences. */
export function analyzeEventSeries(occurrences: readonly CalendarDate[]): SeriesSummary {
	const first = occurrences[0];

	const firstPlaceKey = placeKey(first.place);
	const placeUniform = occurrences.every((d) => placeKey(d.place) === firstPlaceKey);

	const organiserUniform = occurrences.every((d) => d.organiser === first.organiser);

	const firstSourceKey = sourceKey(first.source);
	const sourceUniform = occurrences.every((d) => sourceKey(d.source) === firstSourceKey);

	const seenSources = new Set<string>();
	const uniqueSources: SourceRef[] = [];
	for (const d of occurrences) {
		const k = sourceKey(d.source);
		if (!seenSources.has(k)) {
			seenSources.add(k);
			uniqueSources.push(d.source);
		}
	}

	const firstFurtherKey = furtherSourcesKey(first.further_sources);
	const furtherSourcesUniform = occurrences.every((d) => furtherSourcesKey(d.further_sources) === firstFurtherKey);

	const firstCorrectedKey = stringListKey(first.corrected);
	const correctedUniform = occurrences.every((d) => stringListKey(d.corrected) === firstCorrectedKey);

	const readByModelUniform = occurrences.every((d) => d.read_by_model === first.read_by_model);

	const firstLicence = first.licence ?? null;
	const licenceUniform = occurrences.every((d) => (d.licence ?? null) === firstLicence);

	return {
		allCancelled: occurrences.every((d) => d.status === "cancelled"),
		allWithdrawn: occurrences.every((d) => d.status === "withdrawn"),
		allTentative: occurrences.every((d) => d.status === "tentative"),
		allStruck: occurrences.every((d) => d.status === "cancelled" || d.status === "withdrawn"),
		placeUniform,
		commonPlace: placeUniform ? first.place : null,
		organiserUniform,
		commonOrganiser: organiserUniform ? first.organiser : null,
		sourceUniform,
		commonSource: first.source,
		uniqueSources,
		furtherSourcesUniform,
		commonFurtherSources: furtherSourcesUniform ? first.further_sources : [],
		correctedUniform,
		commonCorrected: correctedUniform ? first.corrected : [],
		readByModelUniform,
		commonReadByModel: readByModelUniform ? first.read_by_model : false,
		licenceUniform,
		commonLicence: licenceUniform ? firstLicence : null,
		visibleOccurrences: occurrences.slice(0, MAX_VISIBLE_SERIES_DATES),
		foldedOccurrences: occurrences.slice(MAX_VISIBLE_SERIES_DATES),
	};
}
