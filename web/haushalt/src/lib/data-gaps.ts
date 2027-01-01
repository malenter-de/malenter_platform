// Single source for the portal's five "honest no" data gaps — items the portal
// does not hold and where residents find them (document kind, plus a link where
// the repository already knows one). Consumed identically by both `/fragen/`
// (`/en/questions/`) and `/methode/` (`/en/method/`, under "Was noch fehlt").
// Pure transformation only; touches no filesystem or network.

import type { Locale } from "web-shared/locales";
import { fill } from "web-shared/text";
import { copy } from "../copy/index.ts";
import { dataDocumentsRoute, urlHost } from "../i18n/routes.ts";
import type { Document, FinanceStats } from "./api/index.ts";

export const DATA_GAP_IDS = [
	"reserves",
	"staff-plan",
	"municipal-works",
	"municipality-comparison",
	"reasons-for-changes",
] as const;

export type DataGapId = (typeof DATA_GAP_IDS)[number];

export interface DataGapLink {
	href: string;
	label: string;
	external: boolean;
}

export interface DataGapItem {
	id: DataGapId;
	/** Short topic label used as lead-in on `/methode/`. */
	title: string;
	/** One concise, plain-language sentence naming the gap and where to find it. */
	sentence: string;
	/** Optional link when the release or statistics dataset already knows an address. */
	link: DataGapLink | null;
}

/**
 * Build the five "honest no" items for `locale` from the released documents
 * and optional finance-statistics sources. Never invents reasons, advice, or
 * external URLs outside the active release's own sources.
 */
export function buildDataGaps(params: {
	documents: readonly Document[];
	financeStats: FinanceStats | null;
	locale: Locale;
	/** True when `#ruecklagen` is built from released schedules; narrows the reserves gap to the full balance sheet (H1). */
	hasReserves?: boolean;
}): readonly DataGapItem[] {
	const { documents, financeStats, locale, hasReserves = false } = params;
	const g = copy[locale].dataGaps;

	const docsLink: DataGapLink | null =
		documents.length > 0
			? {
					href: dataDocumentsRoute(locale),
					label: g.documentsLinkLabel,
					external: false,
				}
			: null;

	const wegweiserSource =
		financeStats?.sources.find(
			(s) => s.key === "wegweiser_finances" || /wegweiser/i.test(s.title) || /wegweiser/i.test(s.address),
		) ?? null;

	const reservesEntry = hasReserves ? g.items.balanceSheetOnly : g.items.reserves;

	return [
		{
			id: "reserves",
			title: reservesEntry.title,
			sentence: reservesEntry.sentence,
			link: docsLink,
		},
		{
			id: "staff-plan",
			title: g.items.staffPlan.title,
			sentence: g.items.staffPlan.sentence,
			link: docsLink,
		},
		{
			id: "municipal-works",
			title: g.items.municipalWorks.title,
			sentence: g.items.municipalWorks.sentence,
			link: docsLink,
		},
		{
			id: "municipality-comparison",
			title: g.items.comparison.title,
			sentence: wegweiserSource ? g.items.comparison.sentenceWithSource : g.items.comparison.sentenceNoSource,
			link: wegweiserSource
				? {
						href: wegweiserSource.address,
						label: fill(g.comparisonLinkLabel, {
							name: wegweiserSource.title,
							host: urlHost(wegweiserSource.address),
						}),
						external: true,
					}
				: null,
		},
		{
			id: "reasons-for-changes",
			title: g.items.reasons.title,
			sentence: g.items.reasons.sentence,
			link: docsLink,
		},
	];
}

/** Look up a single gap by id from a list produced by `buildDataGaps`. */
export function findDataGap(gaps: readonly DataGapItem[], id: DataGapId): DataGapItem {
	const found = gaps.find((entry) => entry.id === id);
	if (!found) {
		throw new Error(`Missing data gap "${id}" in buildDataGaps().`);
	}
	return found;
}
