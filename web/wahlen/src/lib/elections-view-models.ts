// Pure view model for the All Elections overview page (/wahlen/, /en/elections/).
// Zero arithmetic.

import type { Locale } from "web-shared/locales";
import { fill } from "web-shared/text";
import { copy } from "../copy/index.ts";
import type { Catalogue, ElectionKind, ElectionRef, History } from "./api/client.ts";
import { formatCount, formatGapPeriod, isoYear } from "./format.ts";
import { electionPath, historyPath, isReferendumKind, publishedElectionKinds } from "./pages.ts";
import { gapMissingLabel } from "./view-models.ts";

export interface ElectionYearButtonItem {
	readonly slug: string;
	readonly href: string;
	readonly label: string;
	readonly ariaLabel: string | undefined;
	readonly isSeatsOnly: boolean;
}

export interface ElectionKindCardModel {
	readonly kind: string;
	readonly title: string;
	readonly historyHref: string | null;
	readonly hasSeatsOnly: boolean;
	readonly items: readonly ElectionYearButtonItem[];
}

export interface ElectionsGapItem {
	readonly kindLabel: string;
	readonly period: string;
	readonly missingLabel: string;
	readonly note: string;
	readonly showDirectVotesLink: boolean;
}

export interface ElectionsPageModel {
	readonly heading: string;
	readonly leadText: string;
	readonly kindCards: readonly ElectionKindCardModel[];
	readonly gaps: readonly ElectionsGapItem[];
	readonly gapsSummary: string;
	readonly hasDirectVotes: boolean;
}

function sentenceCase(text: string): string {
	return `${text.slice(0, 1).toUpperCase()}${text.slice(1)}`;
}

function yearButtonLabel(ref: ElectionRef, duplicateYears: ReadonlySet<string>, roundSecondLabel: string): string {
	const year = isoYear(ref.date);
	if (ref.round === 2) return `${year} (${roundSecondLabel})`;
	if (duplicateYears.has(year)) {
		const [, m] = ref.date.split("-");
		return m ? `${m}/${year}` : year;
	}
	return year;
}

export function buildElectionsPageModel(options: {
	readonly locale: Locale;
	readonly catalogue: Catalogue;
	readonly historiesByKind?: ReadonlyMap<ElectionKind, History>;
	readonly hasDirectVotes?: boolean;
}): ElectionsPageModel {
	const { locale, catalogue, historiesByKind, hasDirectVotes = false } = options;
	const t = copy[locale];
	const publishedKinds = publishedElectionKinds(catalogue);

	const kindCards: ElectionKindCardModel[] = publishedKinds.map((kind) => {
		const items = catalogue.elections.filter((e) => e.kind === kind);
		const seenYears = new Set<string>();
		const duplicateYears = new Set<string>();
		for (const ref of items) {
			if (ref.round === 2) continue;
			const year = isoYear(ref.date);
			if (seenYears.has(year)) duplicateYears.add(year);
			else seenYears.add(year);
		}
		const history = historiesByKind?.get(kind);
		const hasHistorySeries = Boolean(history && history.series.length > 0 && history.turnout.points.length >= 2);
		const hasSeatsOnly = items.some((ref) => ref.coverage === "seats_only");
		return {
			kind,
			title: sentenceCase(t.kindsPlural[kind]),
			historyHref: hasHistorySeries ? historyPath(locale, kind) : null,
			hasSeatsOnly,
			items: items.map((ref) => {
				const isSeatsOnly = ref.coverage === "seats_only";
				const label = yearButtonLabel(ref, duplicateYears, t.elections.roundSecond);
				const ariaLabel = isSeatsOnly
					? fill(t.elections.seatsOnlyAria, { title: ref.title[locale] })
					: ref.round === 2 || duplicateYears.has(isoYear(ref.date))
						? ref.title[locale]
						: undefined;
				return {
					slug: ref.slug,
					href: electionPath(locale, ref.slug),
					label,
					ariaLabel,
					isSeatsOnly,
				};
			}),
		};
	});

	const heading = fill(t.elections.heading, { municipality: catalogue.area.name });
	let earliestYear = "";
	let latestYear = "";
	for (const ref of catalogue.elections) {
		const y = isoYear(ref.date);
		if (!earliestYear || y < earliestYear) earliestYear = y;
		if (!latestYear || y > latestYear) latestYear = y;
	}
	const electionCount = catalogue.elections.length;
	const leadText =
		electionCount === 0
			? t.elections.lead
			: electionCount === 1
				? fill(t.elections.leadSingle, { year: earliestYear })
				: earliestYear === latestYear
					? fill(t.elections.leadSingleYear, { count: formatCount(electionCount, locale), year: earliestYear })
					: fill(t.elections.leadSpan, {
							count: formatCount(electionCount, locale),
							from: earliestYear,
							to: latestYear,
						});

	const gaps: ElectionsGapItem[] = catalogue.gaps.map((gap) => ({
		kindLabel: t.kinds[gap.kind],
		period: formatGapPeriod(gap.from, gap.to, locale),
		missingLabel: gapMissingLabel(gap.kind, gap.missing, locale),
		note: gap.note[locale],
		showDirectVotesLink: isReferendumKind(gap.kind) && hasDirectVotes,
	}));

	return {
		heading,
		leadText,
		kindCards,
		gaps,
		gapsSummary: fill(t.elections.gapsFoldSummary, { count: catalogue.gaps.length }),
		hasDirectVotes,
	};
}
