// Pure view-model shapers for Over the years (/verlauf/<kind>/),
// Turnout (/wahlbeteiligung/), and Start's compact turnout summary.
// Zero arithmetic: every figure, basis, break reason, and ordering comes
// straight from the validated read-API answers.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type { Basis, Catalogue, ElectionDetail, ElectionKind, TurnoutHistory, TurnoutSeries } from "./api/client.ts";
import type { ChartSeriesInput } from "./chart-layout.ts";
import { csvDataHref, serializeCsv } from "./csv.ts";
import { hasSummedValidVotes } from "./election-notes.ts";
import { formatCount, formatIsoDate, formatPercent, isoYear } from "./format.ts";
import { electionPath, isReferendumKind } from "./pages.ts";
import { resolveKindColourClass } from "./party-colours.ts";

export interface TurnoutTableRow {
	readonly slug: string;
	readonly href: string | null;
	readonly title: string;
	readonly date: string;
	readonly dateLabel: string;
	readonly year: string;
	readonly kind: ElectionKind;
	readonly kindLabel: string;
	readonly colourClass: string;
	readonly basis: Basis;
	readonly basisLabel: string;
	readonly entitledText: string;
	readonly votersText: string;
	readonly turnoutPercentText: string;
	readonly withCardPercentText: string;
	readonly withCardCountText: string;
	readonly validText: string;
	readonly validDerived: boolean;
	readonly invalidText: string;
	readonly rawEntitled: number | null;
	readonly rawVoters: number | null;
	readonly rawTurnoutPercent: number | null;
	readonly rawWithCardPercent: number | null;
	readonly rawWithCard: number | null;
	readonly rawValid: number | null;
	readonly rawInvalid: number | null;
}

export interface TurnoutViewModel {
	readonly timelineDates: readonly string[];
	readonly turnoutSeries: readonly ChartSeriesInput[];
	readonly postalSeries: readonly ChartSeriesInput[];
	readonly kindsWithoutOverallLabels: readonly string[];
	readonly omittedTurnoutNotes: readonly string[];
	readonly rows: readonly TurnoutTableRow[];
	readonly csvHref: string;
	readonly csvFileName: string;
}

export interface HomeTurnoutItem {
	readonly kind: ElectionKind;
	readonly colourClass: string;
	readonly text: string;
}

export interface HomeTurnoutSummary {
	readonly earliestYear: string | null;
	readonly timelineDates: readonly string[];
	readonly series: readonly ChartSeriesInput[];
	readonly lastValues: readonly HomeTurnoutItem[];
}

function collectTurnoutTimelineDates(seriesList: readonly TurnoutSeries[]): string[] {
	const seen = new Set<string>();
	const out: string[] = [];
	for (const s of seriesList) {
		for (const pt of s.points) {
			if (!seen.has(pt.date)) {
				seen.add(pt.date);
				out.push(pt.date);
			}
		}
	}
	return out;
}

type OmittedWhy = "withoutPostal" | "unknownBasis" | "both" | "notStated";

/** Why a kind has no overall turnout; "notStated" only where the counting basis explains nothing. */
function omittedWhy(series: TurnoutSeries): OmittedWhy {
	const bases = new Set(series.points.map((pt) => pt.turnout.basis));
	const withoutPostal = bases.delete("without_postal");
	const unknownBasis = bases.delete("unknown");
	if (bases.size > 0) return "notStated";
	if (withoutPostal && unknownBasis) return "both";
	return withoutPostal ? "withoutPostal" : unknownBasis ? "unknownBasis" : "notStated";
}

function buildTurnoutChartSeries(
	seriesList: readonly TurnoutSeries[],
	mode: "turnout" | "postal",
	locale: Locale,
): {
	active: ChartSeriesInput[];
	omittedKinds: { kind: ElectionKind; why: OmittedWhy }[];
} {
	const t = copy[locale];
	const active: ChartSeriesInput[] = [];
	const omittedKinds: { kind: ElectionKind; why: OmittedWhy }[] = [];

	for (const s of seriesList) {
		const pts = s.points.map((pt) => {
			const val = mode === "turnout" ? pt.turnout.turnout_percent : pt.turnout.with_card_percent;
			return {
				election: pt.election,
				date: pt.date,
				value: val,
				valueText: formatPercent(val, locale),
				joined: pt.joined,
				breakReason: pt.break_reason ? pt.break_reason[locale] : null,
			};
		});
		const hasAny = pts.some((pt) => pt.value !== null);
		if (!hasAny) {
			omittedKinds.push({ kind: s.kind, why: omittedWhy(s) });
			continue;
		}
		active.push({
			id: `${mode}:${s.kind}`,
			partyKey: `${mode}:${s.kind}`,
			label: t.kindsShort[s.kind],
			fullName: t.kinds[s.kind],
			colourClass: resolveKindColourClass(s.kind),
			points: pts,
		});
	}

	return { active, omittedKinds };
}

/** Build the complete view model for /wahlbeteiligung/ (turnout chart, postal chart, table, CSV). */
export function buildTurnoutViewModel(
	turnoutHistory: TurnoutHistory,
	catalogue: Catalogue,
	locale: Locale,
	detailsBySlug?: ReadonlyMap<string, ElectionDetail>,
): TurnoutViewModel {
	const t = copy[locale];
	const electionSeries = turnoutHistory.series.filter((s) => !isReferendumKind(s.kind));
	const timelineDates = collectTurnoutTimelineDates(electionSeries);
	const turnoutBuilt = buildTurnoutChartSeries(electionSeries, "turnout", locale);
	const postalBuilt = buildTurnoutChartSeries(electionSeries, "postal", locale);

	const pointBySlug = new Map<string, { kind: ElectionKind; point: TurnoutSeries["points"][number] }>();
	for (const s of electionSeries) {
		for (const pt of s.points) {
			pointBySlug.set(pt.election, { kind: s.kind, point: pt });
		}
	}

	const toRow = (kind: ElectionKind, pt: TurnoutSeries["points"][number]): TurnoutTableRow => {
		const ref = catalogue.elections.find((e) => e.slug === pt.election);
		const detail = detailsBySlug?.get(pt.election);
		const to = pt.turnout;
		const validDerived = Boolean(detail && to.valid !== null && hasSummedValidVotes(detail));
		return {
			slug: pt.election,
			href: ref ? electionPath(locale, ref.slug) : null,
			title: ref ? ref.title[locale] : pt.election,
			date: pt.date,
			dateLabel: formatIsoDate(pt.date, locale),
			year: isoYear(pt.date),
			kind,
			kindLabel: t.kindsShort[kind],
			colourClass: resolveKindColourClass(kind),
			basis: to.basis,
			basisLabel: t.basisShort[to.basis],
			entitledText: formatCount(to.entitled, locale),
			votersText: formatCount(to.voters, locale),
			turnoutPercentText: formatPercent(to.turnout_percent, locale),
			withCardPercentText: formatPercent(to.with_card_percent, locale),
			withCardCountText: formatCount(to.with_card, locale),
			validText: formatCount(to.valid, locale),
			validDerived,
			invalidText: formatCount(to.invalid, locale),
			rawEntitled: to.entitled,
			rawVoters: to.voters,
			rawTurnoutPercent: to.turnout_percent,
			rawWithCardPercent: to.with_card_percent,
			rawWithCard: to.with_card,
			rawValid: to.valid,
			rawInvalid: to.invalid,
		};
	};

	const rows: TurnoutTableRow[] = [];
	const seenSlugs = new Set<string>();
	for (const ref of catalogue.elections) {
		const hit = pointBySlug.get(ref.slug);
		if (!hit) continue;
		seenSlugs.add(ref.slug);
		rows.push(toRow(hit.kind, hit.point));
	}
	for (const s of electionSeries) {
		for (const pt of s.points.slice().reverse()) {
			if (seenSlugs.has(pt.election)) continue;
			seenSlugs.add(pt.election);
			rows.push(toRow(s.kind, pt));
		}
	}

	const csvHeaders = [
		t.turnout.colElection,
		t.turnout.colDate,
		t.turnout.colKind,
		t.turnout.colBasis,
		t.turnout.colEntitled,
		t.turnout.colVoters,
		`${t.turnout.colTurnout} (%)`,
		`${t.turnout.colWithCard} (%)`,
		t.turnout.colWithCard,
		t.turnout.colValid,
		t.turnout.colValidNote,
		t.turnout.colInvalid,
	];
	const csvRows = rows.map((r) => [
		r.title,
		r.date,
		r.kindLabel,
		r.basisLabel,
		r.rawEntitled,
		r.rawVoters,
		r.rawTurnoutPercent,
		r.rawWithCardPercent,
		r.rawWithCard,
		r.rawValid,
		r.validDerived ? t.election.validAddedUpNote : "",
		r.rawInvalid,
	]);

	const omittedNotes: Record<OmittedWhy, string> = {
		withoutPostal: t.turnout.withoutOverallNote,
		unknownBasis: t.turnout.withheldUnknownBasisNote,
		both: t.turnout.withheldMixedBasisNote,
		notStated: t.turnout.withoutTurnoutNote,
	};
	const omittedTurnoutNotes = Object.entries(omittedNotes).flatMap(([why, note]) => {
		const labels = turnoutBuilt.omittedKinds.filter((k) => k.why === why).map((k) => t.kinds[k.kind]);
		return labels.length > 0 ? [fill(note, { kinds: labels.join(", ") })] : [];
	});

	return {
		timelineDates,
		turnoutSeries: turnoutBuilt.active,
		postalSeries: postalBuilt.active,
		kindsWithoutOverallLabels: turnoutBuilt.omittedKinds.map((k) => t.kinds[k.kind]),
		omittedTurnoutNotes,
		rows,
		csvHref: csvDataHref(serializeCsv({ headers: csvHeaders, rows: csvRows })),
		csvFileName: locale === "de" ? "wahlbeteiligung.csv" : "turnout.csv",
	};
}

/** Build the compact turnout preview and latest text values for Start (/). */
export function buildHomeTurnoutSummary(turnoutHistory: TurnoutHistory, locale: Locale): HomeTurnoutSummary {
	const t = copy[locale];
	const electionSeries = turnoutHistory.series.filter((s) => !isReferendumKind(s.kind));
	const timelineDates = collectTurnoutTimelineDates(electionSeries);
	const { active } = buildTurnoutChartSeries(electionSeries, "turnout", locale);

	let earliestDate: string | null = null;
	for (const s of electionSeries) {
		for (const pt of s.points) {
			if (pt.turnout.turnout_percent !== null && (earliestDate === null || pt.date < earliestDate)) {
				earliestDate = pt.date;
			}
		}
	}

	const lastValues: HomeTurnoutItem[] = [];
	for (const s of electionSeries) {
		const latest = s.points.at(-1);
		if (!latest) continue;
		const to = latest.turnout;
		const kind = t.kindsShort[s.kind];
		const year = isoYear(latest.date);
		const text =
			to.turnout_percent !== null && to.voters !== null && to.entitled !== null
				? fill(t.home.turnoutLastWithPercent, {
						kind,
						year,
						percent: formatPercent(to.turnout_percent, locale),
						voters: formatCount(to.voters, locale),
						entitled: formatCount(to.entitled, locale),
					})
				: fill(t.home.turnoutLastWithoutOverall, {
						kind,
						year,
						voters: formatCount(to.voters, locale),
						basis: t.basisShort[to.basis],
					});
		lastValues.push({
			kind: s.kind,
			colourClass: resolveKindColourClass(s.kind),
			text,
		});
	}

	return {
		earliestYear: earliestDate ? isoYear(earliestDate) : null,
		timelineDates,
		series: active,
		lastValues,
	};
}
