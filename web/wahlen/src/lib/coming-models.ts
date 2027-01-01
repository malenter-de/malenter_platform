// Pure view models for the coming elections page (/termine/, /en/dates/).
// Preserves the exact order of the read API and never computes dates or turns
// a span into a single day.

import type { Locale } from "web-shared/locales";
import { fill } from "web-shared/text";
import { copy } from "../copy/index.ts";
import type { ComingList } from "./api/client.ts";
import { formatIsoDate } from "./format.ts";
import { icsPath } from "./pages.ts";
import { urlHost } from "./portal-config.ts";
import { type ReleasePublisherIndex, resolveSourcePublisher } from "./source-publishers.ts";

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

		return {
			kind: entry.kind,
			kindLabel: t.kinds[entry.kind],
			title: entry.title[locale],
			certainty: entry.certainty,
			certaintyLabel: d.certaintyLabel[entry.certainty],
			certaintyExplanation: d.certaintyExplanation[entry.certainty],
			when: entry.when[locale],
			fixedIsoDate: isFixed ? entry.from : null,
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

export interface DatesPageModel {
	readonly vm: ComingViewModel;
	readonly checkedSummaryLabel: string | null;
	readonly sourcePublishers: readonly string[];
	readonly releaseLicence: string;
}

export function buildDatesPageModel(options: {
	readonly coming: ComingList;
	readonly locale: Locale;
	readonly siteOrigin: string;
	readonly publisherIndex?: ReleasePublisherIndex;
	readonly municipalitySourceUrl?: string | null;
}): DatesPageModel {
	const { coming, locale, siteOrigin, publisherIndex, municipalitySourceUrl = null } = options;
	const d = copy[locale].dates;
	const municipalityHost = municipalitySourceUrl ? urlHost(municipalitySourceUrl) : null;
	const vm = buildComingViewModel(coming, locale, siteOrigin);

	let oldestCheckedIso = "";
	let newestCheckedIso = "";
	for (const entry of coming.coming) {
		if (!oldestCheckedIso || entry.checked_on < oldestCheckedIso) oldestCheckedIso = entry.checked_on;
		if (!newestCheckedIso || entry.checked_on > newestCheckedIso) newestCheckedIso = entry.checked_on;
	}
	const checkedSummaryLabel = !oldestCheckedIso
		? null
		: oldestCheckedIso === newestCheckedIso
			? fill(d.checkedOn, { date: formatIsoDate(oldestCheckedIso, locale) })
			: fill(d.checkedRange, {
					from: formatIsoDate(oldestCheckedIso, locale),
					to: formatIsoDate(newestCheckedIso, locale),
				});
	const sourcePublishers = [
		...new Set(
			vm.entries.map((entry) =>
				resolveSourcePublisher({
					url: entry.sourceUrl,
					municipality: vm.municipality,
					locale,
					publisherIndex,
					municipalityHost,
					kind: entry.kind,
					certainty: entry.certainty,
				}),
			),
		),
	];

	return {
		vm,
		checkedSummaryLabel,
		sourcePublishers,
		releaseLicence: coming.release.licence,
	};
}
