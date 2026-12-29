// Pure zero-arithmetic view-model builder for interactive Turnout LineChart
// readouts and election-kind filter chips (/wahlbeteiligung/).

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type { Catalogue, ElectionKind, TurnoutHistory, TurnoutSeries } from "./api/client.ts";
import type { ChartSeriesInput, ChartYearTargetInput } from "./chart-types.ts";
import { formatCount, formatIsoDate, formatPercent, isoYear } from "./format.ts";
import { electionPath, isReferendumKind } from "./pages.ts";
import { resolveKindColourClass } from "./party-colours.ts";
import { annotateTextWithTerms, type PageTermTracker, type TermTextSegment } from "./terms.ts";

export interface ReadoutRow {
	readonly key: string;
	readonly label: string;
	readonly labelSegments?: readonly TermTextSegment[];
	readonly fullName: string;
	readonly colourClass: string;
	readonly shareText: string;
	readonly votesText: string;
	readonly pointsDiffText: string;
	readonly pointsDiffSegments?: readonly TermTextSegment[];
	readonly votesDiffText: string;
	readonly subText?: string;
	readonly href?: string | null;
	readonly electionTitle?: string;
}

export interface ReadoutPanel {
	readonly key: string;
	readonly date: string;
	readonly year: string;
	readonly title: string;
	readonly metaText: string | null;
	readonly metaSegments?: readonly TermTextSegment[];
	readonly href: string | null;
	readonly rows: readonly ReadoutRow[];
	readonly omitsParties?: boolean;
	readonly announceShare: string;
	readonly announceVotes: string;
}

export interface ChartPartyChip {
	readonly key: string;
	readonly label: string;
	readonly fullName: string;
	readonly colourClass: string;
}

export interface InteractiveChartModel {
	readonly defaultKey: string;
	readonly targetMode: "election" | "date";
	readonly targets: readonly ChartYearTargetInput[];
	readonly panels: readonly ReadoutPanel[];
	readonly chips: readonly ChartPartyChip[];
	readonly chipFilterLabel: string;
	readonly votesSeries: readonly ChartSeriesInput[] | null;
	readonly hasVotesSwitch: boolean;
	readonly isTurnout: boolean;
}

/** Build the interactive year-selection model for /wahlbeteiligung/ (turnout or postal chart). */
export function buildTurnoutInteractiveModel(params: {
	readonly turnoutHistory: TurnoutHistory;
	readonly mode: "turnout" | "postal";
	readonly catalogue: Catalogue;
	readonly locale: Locale;
	readonly termTracker?: PageTermTracker;
}): InteractiveChartModel | null {
	const { turnoutHistory, mode, catalogue, locale, termTracker } = params;
	const t = copy[locale];
	const electionSeries = turnoutHistory.series.filter((s) => !isReferendumKind(s.kind));
	const electionBySlug = new Map(catalogue.elections.map((e) => [e.slug, e]));

	interface DateEntry {
		readonly kind: ElectionKind;
		readonly point: TurnoutSeries["points"][number];
		readonly value: number;
	}

	const byDate = new Map<string, DateEntry[]>();
	const activeKinds: ElectionKind[] = [];
	const seenKinds = new Set<ElectionKind>();

	for (const s of electionSeries) {
		for (const pt of s.points) {
			const val = mode === "turnout" ? pt.turnout.turnout_percent : pt.turnout.with_card_percent;
			if (val === null) continue;
			if (!seenKinds.has(s.kind)) {
				seenKinds.add(s.kind);
				activeKinds.push(s.kind);
			}
			const list = byDate.get(pt.date) ?? [];
			list.push({ kind: s.kind, point: pt, value: val });
			byDate.set(pt.date, list);
		}
	}

	if (byDate.size === 0) return null;

	const orderedDates: string[] = [];
	const seenDates = new Set<string>();
	for (const ref of catalogue.elections.slice().reverse()) {
		if (byDate.has(ref.date) && !seenDates.has(ref.date)) {
			seenDates.add(ref.date);
			orderedDates.push(ref.date);
		}
	}
	for (const date of byDate.keys()) {
		if (!seenDates.has(date)) {
			seenDates.add(date);
			orderedDates.push(date);
		}
	}

	const defaultKey = orderedDates.at(-1) ?? "";
	const targets: ChartYearTargetInput[] = orderedDates.map((date) => {
		const entries = byDate.get(date) ?? [];
		const firstRef = entries[0] ? electionBySlug.get(entries[0].point.election) : undefined;
		const title = entries.length === 1 && firstRef ? firstRef.title[locale] : formatIsoDate(date, locale);
		return {
			key: date,
			date,
			year: isoYear(date),
			ariaLabel: fill(t.charts.selectYearAria, { title }),
		};
	});

	const chips: ChartPartyChip[] = activeKinds.map((kind) => ({
		key: `${mode}:${kind}`,
		label: t.kindsShort[kind],
		fullName: t.kinds[kind],
		colourClass: resolveKindColourClass(kind),
	}));

	const panels: ReadoutPanel[] = orderedDates
		.slice()
		.reverse()
		.map((date) => {
			const entries = byDate.get(date) ?? [];
			const dateLabel = formatIsoDate(date, locale);
			const singleRef = entries.length === 1 ? electionBySlug.get(entries[0].point.election) : undefined;
			const title = singleRef ? singleRef.title[locale] : dateLabel;
			const metaText = singleRef ? dateLabel : null;
			const singleHref = singleRef ? electionPath(locale, singleRef.slug) : null;

			const rows: ReadoutRow[] = entries.map((entry) => {
				const ref = electionBySlug.get(entry.point.election);
				const to = entry.point.turnout;
				const subText =
					mode === "turnout" && to.voters !== null && to.entitled !== null
						? fill(t.charts.readoutVotersOf, {
								voters: formatCount(to.voters, locale),
								entitled: formatCount(to.entitled, locale),
							})
						: mode === "postal" && to.with_card !== null
							? fill(t.place.withCardCount, { count: formatCount(to.with_card, locale) })
							: undefined;
				const rowHref = entries.length > 1 && ref ? electionPath(locale, ref.slug) : null;
				const rowLabel = entries.length > 1 && ref ? ref.title[locale] : t.kindsShort[entry.kind];
				return {
					key: `${mode}:${entry.kind}`,
					label: rowLabel,
					labelSegments: !rowHref && termTracker ? annotateTextWithTerms(rowLabel, termTracker) : undefined,
					fullName: ref ? ref.title[locale] : t.kinds[entry.kind],
					colourClass: resolveKindColourClass(entry.kind),
					shareText: formatPercent(entry.value, locale),
					votesText: "",
					pointsDiffText: "",
					votesDiffText: "",
					subText,
					href: rowHref,
				};
			});

			const summary = rows.map((r) => `${r.label} ${r.shareText}`).join(", ");
			const announce = fill(t.charts.announceYear, { title, summary });

			return {
				key: date,
				date,
				year: isoYear(date),
				title,
				metaText,
				href: singleHref,
				rows,
				announceShare: announce,
				announceVotes: announce,
			};
		});

	return {
		defaultKey,
		targetMode: "date",
		targets,
		panels,
		chips,
		chipFilterLabel: t.charts.kindFilterLabel,
		votesSeries: null,
		hasVotesSwitch: false,
		isTurnout: true,
	};
}
