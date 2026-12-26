// Pure view models for the coming elections page (/termine/, /en/dates/).
// Preserves the exact order of the read API and never computes dates or turns
// a span into a single day.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type { ComingList } from "./api/client.ts";
import { formatIsoDate } from "./format.ts";
import { icsPath } from "./pages.ts";
import { urlHost } from "./portal-config.ts";

export type ComingCertainty = ComingList["coming"][number]["certainty"];

export interface ComingEntryModel {
	readonly kind: ComingList["coming"][number]["kind"];
	readonly kindLabel: string;
	readonly title: string;
	readonly certainty: ComingCertainty;
	readonly certaintyLabel: string;
	readonly certaintyExplanation: string;
	readonly when: string;
	readonly fixedIsoDate: string | null;
	readonly spanText: string | null;
	readonly year: number;
	readonly note: string | null;
	readonly sourceUrl: string;
	readonly sourceHost: string;
	readonly checkedOnFormatted: string;
	readonly checkedOnIso: string;
}

export interface ComingViewModel {
	readonly municipality: string;
	readonly entries: readonly ComingEntryModel[];
	readonly fixedCount: number;
	readonly icsHref: string;
	readonly icsFileName: string;
	readonly icsSubscribeUrl: string;
}

/** Build the complete view model for the coming elections page. */
export function buildComingViewModel(coming: ComingList, locale: Locale, siteOrigin: string): ComingViewModel {
	const t = copy[locale];
	const d = t.dates;

	const entries: ComingEntryModel[] = coming.coming.map((entry) => {
		const isFixed = entry.certainty === "fixed" && entry.from !== null;
		const hasSpan =
			(entry.certainty === "window" || entry.certainty === "calculated") && entry.from !== null && entry.to !== null;

		const spanText = hasSpan
			? fill(d.spanRange, {
					from: formatIsoDate(entry.from as string, locale),
					to: formatIsoDate(entry.to as string, locale),
				})
			: null;

		return {
			kind: entry.kind,
			kindLabel: t.kinds[entry.kind],
			title: entry.title[locale],
			certainty: entry.certainty,
			certaintyLabel: d.certaintyLabel[entry.certainty],
			certaintyExplanation: d.certaintyExplanation[entry.certainty],
			when: entry.when[locale],
			fixedIsoDate: isFixed ? entry.from : null,
			spanText,
			year: entry.year,
			note: entry.note ? entry.note[locale] : null,
			sourceUrl: entry.source_url,
			sourceHost: urlHost(entry.source_url),
			checkedOnFormatted: formatIsoDate(entry.checked_on, locale),
			checkedOnIso: entry.checked_on,
		};
	});

	const fixedCount = entries.filter((item) => item.certainty === "fixed" && item.fixedIsoDate !== null).length;
	const href = icsPath(locale);

	return {
		municipality: coming.area.name,
		entries,
		fixedCount,
		icsHref: href,
		icsFileName: locale === "de" ? "wahlen.ics" : "elections.ics",
		icsSubscribeUrl: new URL(href, siteOrigin).href,
	};
}
