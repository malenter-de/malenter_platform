// One line in a picture of the years stands for one area key, but the official
// area behind that key can have carried another name in earlier elections (for
// example a national territory before a reunification). These helpers name the
// line after its latest election and say up to which year another area is meant.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type { ElectionDetail } from "./api/client.ts";
import { isoYear } from "./format.ts";

interface DatedElection {
	readonly slug: string;
	readonly date: string;
}

/** Name every reference area by the latest of `elections` that carries it (elections oldest first). */
export function latestReferenceAreaNames(
	elections: readonly DatedElection[],
	detailsBySlug: ReadonlyMap<string, ElectionDetail> | undefined,
	locale: Locale,
): ReadonlyMap<string, string> {
	const names = new Map<string, string>();
	for (const election of elections) {
		for (const ref of detailsBySlug?.get(election.slug)?.references ?? []) {
			names.set(ref.area.key, ref.area.name[locale]);
		}
	}
	return names;
}

/** Say up to which year a line stands for an area of another name (elections oldest first). */
export function referenceAreaPeriodNotes(
	areas: readonly { readonly areaKey: string; readonly areaName: string }[],
	elections: readonly DatedElection[],
	detailsBySlug: ReadonlyMap<string, ElectionDetail> | undefined,
	locale: Locale,
): readonly string[] {
	return areas.flatMap(({ areaKey, areaName }) => {
		const lastYearByName = new Map<string, string>();
		for (const election of elections) {
			const ref = detailsBySlug?.get(election.slug)?.references.find((r) => r.area.key === areaKey);
			const name = ref?.area.name[locale];
			if (name && name !== areaName) lastYearByName.set(name, isoYear(election.date));
		}
		return [...lastYearByName].map(([period, year]) =>
			fill(copy[locale].findings.trends.referenceAreaUntil, { area: areaName, year, period }),
		);
	});
}
