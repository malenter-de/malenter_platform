// Zero-arithmetic note and alias formatters for TrendPanels (Decisions2 #1 & #5):
// - formatReferenceAlias: attaches year spans when a party's printed name in a
//   reference area changed over the series ("bis 2002 PDS"), keeping plain names
//   when the same other name held across every present election ("CDU/CSU").
// - collectFewElectionReasons: formats 1–2 election break/comparison reasons with
//   year and party (or area when shared by all standing parties), collapsing
//   identical reasons per year and emitting at most one line per party and year.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type {
	ElectionDetail,
	ElectionKind,
	OptionResult,
	PartySeries,
	ReferenceSeries,
	SeriesPoint,
	TurnoutSeries,
} from "./api/client.ts";
import { isoYear } from "./format.ts";
import type { TimelineElectionInfo } from "./series-tables.ts";
import { annotateTextWithTerms, type PageTermTracker, type TermTextSegment } from "./terms.ts";
import type { TrendLegendRef } from "./trend-panels-types.ts";

export interface TrendFewElectionReason {
	readonly key: string;
	readonly findingKey: string;
	readonly text: string;
	readonly segments?: readonly TermTextSegment[];
}

function slugToken(value: string): string {
	return (
		value
			.toLowerCase()
			.replace(/[^a-z0-9]+/g, "-")
			.replace(/^-+|-+$/g, "")
			.slice(0, 40) || "item"
	);
}

/** Format a reference-area printed-name alias with year spans whenever it changed across the series. */
export function formatReferenceAlias(
	ownShortName: string,
	points: readonly SeriesPoint[],
	locale: Locale,
): string | null {
	const tr = copy[locale].findings.trends;
	const present = points.filter((p) => p.share_percent !== null || p.votes !== null);
	if (present.length === 0) return null;

	const firstPt = present[0];
	const lastPt = present.at(-1);
	const firstOther = firstPt?.printed_name && firstPt.printed_name !== ownShortName ? firstPt.printed_name : null;
	if (firstOther && present.every((p) => p.printed_name === firstOther)) {
		return firstOther;
	}

	interface AliasSpan {
		name: string;
		firstYear: string;
		lastYear: string;
		startsAtFirst: boolean;
		endsAtLast: boolean;
	}

	const spans: AliasSpan[] = [];
	let current: AliasSpan | null = null;

	for (const pt of present) {
		const other = pt.printed_name && pt.printed_name !== ownShortName ? pt.printed_name : null;
		const yr = isoYear(pt.date);
		if (other) {
			if (current && current.name === other) {
				current.lastYear = yr;
				current.endsAtLast = pt === lastPt;
			} else {
				current = {
					name: other,
					firstYear: yr,
					lastYear: yr,
					startsAtFirst: pt === firstPt,
					endsAtLast: pt === lastPt,
				};
				spans.push(current);
			}
		} else {
			current = null;
		}
	}

	if (spans.length === 0) return null;

	return spans
		.map((span) => {
			if (span.firstYear === span.lastYear) {
				return fill(tr.aliasSingle, { year: span.firstYear, name: span.name });
			}
			if (span.startsAtFirst && !span.endsAtLast) {
				return fill(tr.aliasUntil, { year: span.lastYear, name: span.name });
			}
			if (!span.startsAtFirst && span.endsAtLast) {
				return fill(tr.aliasFrom, { year: span.firstYear, name: span.name });
			}
			return fill(tr.aliasSpan, { from: span.firstYear, to: span.lastYear, name: span.name });
		})
		.join(", ");
}

/** Collect 1–2 election break and comparison reasons naming year and party (or area when shared). */
export function collectFewElectionReasons(params: {
	readonly areaKey: string;
	readonly kind: ElectionKind;
	readonly ownAreaName: string;
	readonly timelineInfo: readonly TimelineElectionInfo[];
	readonly turnoutPoints: TurnoutSeries["points"];
	readonly orderedSeries: readonly PartySeries[];
	readonly municipalitySeries: readonly PartySeries[];
	readonly referenceSeries: readonly ReferenceSeries[];
	readonly contest: PartySeries["contest"];
	readonly fallbackOptionBySlug: ReadonlyMap<string, ReadonlyMap<string, OptionResult>>;
	readonly locale: Locale;
	readonly termTracker?: PageTermTracker;
	readonly governedWithoutPostal?: boolean;
}): TrendFewElectionReason[] {
	const {
		areaKey,
		kind,
		ownAreaName,
		timelineInfo,
		turnoutPoints,
		orderedSeries,
		municipalitySeries,
		referenceSeries,
		contest,
		fallbackOptionBySlug,
		locale,
		termTracker,
		governedWithoutPostal = false,
	} = params;
	const tr = copy[locale].findings.trends;
	const seen = new Set<string>();
	const usedKeys = new Set<string>();
	const out: TrendFewElectionReason[] = [];

	const isRedundantWithoutPostal = (basis: string, reason: string): boolean =>
		governedWithoutPostal &&
		basis === "without_postal" &&
		/ohne Briefwahl|keine Briefwahlstimmen|without postal|omits postal/i.test(reason);

	const pushLine = (text: string, semanticId: string) => {
		if (!text || seen.has(text)) return;
		seen.add(text);
		let findingKey = `finding:${areaKey}:${kind}:few:${semanticId}`;
		if (usedKeys.has(findingKey)) {
			findingKey = `${findingKey}:${slugToken(text)}`;
		}
		usedKeys.add(findingKey);
		out.push({
			key: findingKey,
			findingKey,
			text,
			segments: termTracker ? annotateTextWithTerms(text, termTracker) : undefined,
		});
	};

	const extraSeries: PartySeries[] = [...municipalitySeries];
	for (const rs of referenceSeries) {
		for (const s of rs.series) {
			if (s.contest === contest) extraSeries.push(s);
		}
	}

	for (const el of timelineInfo) {
		const stoodNames: string[] = [];
		const groups = new Map<string, { isComparison: boolean; reason: string; partyLabels: string[] }>();
		const coveredBreaks = new Set<string>();

		for (const s of orderedSeries) {
			const pt = s.points.find((p) => p.election === el.slug);
			const stood = Boolean(pt && (pt.share_percent !== null || pt.votes !== null));
			if (stood) stoodNames.push(s.party.short_name);

			const brk = pt?.break_reason?.[locale]?.trim() || null;
			const comp = pt?.comparison ?? fallbackOptionBySlug.get(el.slug)?.get(s.party.key)?.comparison;
			const rawCmp = comp?.reason?.[locale]?.trim() || null;
			const cmp = rawCmp && !isRedundantWithoutPostal(el.basis, rawCmp) ? rawCmp : null;
			if (!brk && !cmp) continue;

			if (brk) coveredBreaks.add(brk);
			const combined = brk && cmp && brk !== cmp ? `${brk} ${cmp}` : (cmp ?? brk ?? "");
			const isComparison = Boolean(cmp);
			const gKey = `${isComparison ? "c" : "b"}|${combined}`;
			const hit = groups.get(gKey);
			if (hit) {
				if (!hit.partyLabels.includes(s.party.short_name)) hit.partyLabels.push(s.party.short_name);
			} else {
				groups.set(gKey, { isComparison, reason: combined, partyLabels: [s.party.short_name] });
			}
		}

		for (const group of groups.values()) {
			const sharedByAll = stoodNames.length > 0 && stoodNames.every((name) => group.partyLabels.includes(name));
			const target = sharedByAll ? ownAreaName : group.partyLabels.join(", ");
			const template = group.isComparison ? tr.fewComparisonReason : tr.fewBreakReason;
			const kindTag = group.isComparison ? "cmp" : "brk";
			const targetTag = sharedByAll ? "area" : slugToken(group.partyLabels.join("-"));
			pushLine(fill(template, { year: el.label, target, reason: group.reason }), `${el.slug}:${kindTag}:${targetTag}`);
		}

		const turnoutBrk = turnoutPoints.find((tp) => tp.election === el.slug)?.break_reason?.[locale]?.trim() || null;
		if (turnoutBrk && !coveredBreaks.has(turnoutBrk)) {
			coveredBreaks.add(turnoutBrk);
			pushLine(
				fill(tr.fewBreakReason, { year: el.label, target: ownAreaName, reason: turnoutBrk }),
				`${el.slug}:turnout-brk:area`,
			);
		}

		for (const s of extraSeries) {
			const brk = s.points.find((p) => p.election === el.slug)?.break_reason?.[locale]?.trim() || null;
			if (brk && !coveredBreaks.has(brk)) {
				coveredBreaks.add(brk);
				pushLine(
					fill(tr.fewBreakReason, { year: el.label, target: ownAreaName, reason: brk }),
					`${el.slug}:extra-brk:${slugToken(s.party.key)}`,
				);
			}
		}
	}

	return out;
}

export interface ActiveTrendReferenceArea {
	readonly areaKey: string;
	readonly areaName: string;
	readonly style: "dotted" | "dotted-wide";
	readonly seriesByParty: ReadonlyMap<string, PartySeries>;
}

/** Select up to maxRefLines active reference areas and format their legend items and alliance notes. */
export function buildTrendReferenceLegend(params: {
	readonly referenceSeries: readonly ReferenceSeries[];
	readonly panelSeries: readonly PartySeries[];
	readonly contest: PartySeries["contest"];
	readonly maxRefLines: number;
	readonly latestDetail: ElectionDetail | undefined;
	readonly locale: Locale;
}): {
	readonly activeRefAreas: readonly ActiveTrendReferenceArea[];
	readonly referenceLegendItems: readonly TrendLegendRef[];
	readonly allianceNotes: readonly string[];
} {
	const { referenceSeries, panelSeries, contest, maxRefLines, latestDetail, locale } = params;
	const tr = copy[locale].findings.trends;
	const activeRefAreas: ActiveTrendReferenceArea[] = [];

	for (const rs of referenceSeries) {
		if (activeRefAreas.length >= maxRefLines) break;
		const byParty = new Map(rs.series.filter((s) => s.contest === contest).map((s) => [s.party.key, s]));
		if (!panelSeries.some((ps) => byParty.get(ps.party.key)?.points.some((pt) => pt.share_percent !== null))) continue;
		activeRefAreas.push({
			areaKey: rs.area.key,
			areaName: rs.area.name[locale],
			style: activeRefAreas.length === 0 ? "dotted" : "dotted-wide",
			seriesByParty: byParty,
		});
	}

	const refAliasesByArea = new Map<string, string[]>();
	for (const refArea of activeRefAreas) {
		const aliases: string[] = [];
		for (const ps of panelSeries) {
			const refSeries = refArea.seriesByParty.get(ps.party.key);
			const formatted = refSeries ? formatReferenceAlias(ps.party.short_name, refSeries.points, locale) : null;
			if (!formatted) continue;
			const item = fill(tr.legendAliasItem, { own: ps.party.short_name, ref: formatted });
			if (!aliases.includes(item)) aliases.push(item);
		}
		refAliasesByArea.set(refArea.areaKey, aliases);
	}

	const referenceLegendItems: TrendLegendRef[] = activeRefAreas.map((refArea) => {
		const aliases = refAliasesByArea.get(refArea.areaKey) ?? [];
		return {
			areaKey: refArea.areaKey,
			areaName: refArea.areaName,
			style: refArea.style,
			text:
				aliases.length > 0
					? fill(tr.legendReferenceWithAlias, { area: refArea.areaName, aliases: aliases.join(", ") })
					: fill(tr.legendReference, { area: refArea.areaName }),
		};
	});

	const allianceNotes: string[] = [];
	for (const ref of latestDetail?.references ?? []) {
		if (ref.reason && (refAliasesByArea.get(ref.area.key)?.length ?? 0) > 0) allianceNotes.push(ref.reason[locale]);
	}

	return { activeRefAreas, referenceLegendItems, allianceNotes };
}
