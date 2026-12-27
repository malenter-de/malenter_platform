// Pure zero-arithmetic view-model builders for "Gewinne und Verluste von Wahl
// zu Wahl" (on /verlauf/<kind>/ and /ort/<slug>/). Reads pre-computed
// comparison fields straight from ElectionDetail answers (municipality result
// and places[].contests[]).

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type {
	Catalogue,
	ContestResult,
	ElectionDetail,
	ElectionKind,
	History,
	OptionResult,
	Party,
	PartySeries,
	PlaceDetail,
} from "./api/client.ts";
import {
	formatCount,
	formatPoints,
	formatSharePercent,
	formatSignedCount,
	formatSignedDecimal,
	isoYear,
} from "./format.ts";
import type { GainsLossesBarInput, GainsLossesFieldInput, GainsLossesSlotStatus } from "./gains-losses-layout.ts";
import { indexParties, resolvePartyColourClass } from "./party-colours.ts";
import { isNewPartyReason } from "./series-tables.ts";
import { annotateTextWithTerms, type PageTermTracker, type TermTextSegment } from "./terms.ts";

export interface GainsLossesReasonItem {
	readonly key: string;
	readonly year: string;
	readonly partyLabels: readonly string[];
	readonly isShared: boolean;
	readonly reason: string;
	readonly reasonSegments?: readonly TermTextSegment[];
}

export interface GainsLossesFieldMeta {
	readonly partyKey: string;
	readonly shortName: string;
	readonly fullName: string;
	readonly colourClass: string;
	readonly latestShareText: string;
	readonly latestVotesText: string;
}

export interface GainsLossesModel {
	readonly hasAnyComparison: boolean;
	readonly hasVotesComparison: boolean;
	readonly noComparisonReason: string | null;
	readonly noComparisonReasonSegments?: readonly TermTextSegment[];
	readonly defaultYearKey: string;
	readonly fieldsMeta: readonly GainsLossesFieldMeta[];
	readonly pointsFields: readonly GainsLossesFieldInput[];
	readonly votesFields: readonly GainsLossesFieldInput[];
	readonly reasons: readonly GainsLossesReasonItem[];
}

function getContestOptions(
	detail: ElectionDetail | undefined,
	activeContest: PartySeries["contest"],
	placeSlug?: string,
): readonly OptionResult[] {
	if (!detail) return [];
	const container: readonly ContestResult[] = placeSlug
		? (detail.places.find((p) => p.slug === placeSlug)?.contests ?? [])
		: detail.result;
	return container.find((c) => c.kind === activeContest)?.options ?? [];
}

function hasAnyNumericComparison(options: readonly OptionResult[], allowedPartyKeys?: ReadonlySet<string>): boolean {
	for (const opt of options) {
		if (allowedPartyKeys && (!opt.party_key || !allowedPartyKeys.has(opt.party_key))) continue;
		if (opt.comparison.points !== null || opt.comparison.votes !== null) return true;
	}
	return false;
}

function pickNoComparisonReason(
	timelineSlugs: readonly string[],
	detailsBySlug: ReadonlyMap<string, ElectionDetail> | undefined,
	activeContest: PartySeries["contest"],
	placeSlug: string | undefined,
	locale: Locale,
): string {
	const t = copy[locale];
	for (const slug of timelineSlugs.slice().reverse()) {
		const opts = getContestOptions(detailsBySlug?.get(slug), activeContest, placeSlug);
		let firstFallback: string | null = null;
		for (const opt of opts) {
			if (!opt.comparison.reason) continue;
			const text = opt.comparison.reason[locale];
			if (!isNewPartyReason(opt.comparison.reason)) return text;
			firstFallback ??= text;
		}
		if (firstFallback) return firstFallback;
	}
	return t.charts.glNoComparisonsFallback;
}

function buildLatestText(
	series: PartySeries,
	latestTimelineSlug: string,
	locale: Locale,
): { latestShareText: string; latestVotesText: string } {
	const t = copy[locale];
	const lastPt = series.points.at(-1);
	if (!lastPt) return { latestShareText: "", latestVotesText: "" };
	const shareVal = formatSharePercent(lastPt.share_percent, lastPt.votes, locale);
	const votesVal =
		lastPt.votes !== null
			? `${formatCount(lastPt.votes, locale)} ${t.charts.readoutVotesUnit}`
			: formatCount(lastPt.votes, locale);
	const isLatest = lastPt.election === latestTimelineSlug;
	const year = isoYear(lastPt.date);
	return {
		latestShareText: isLatest
			? fill(t.charts.glLatest, { value: shareVal })
			: fill(t.charts.glLatestYear, { value: shareVal, year }),
		latestVotesText: isLatest
			? fill(t.charts.glLatest, { value: votesVal })
			: fill(t.charts.glLatestYear, { value: votesVal, year }),
	};
}

/** Build the Gains & Losses view model for either municipality history or a single place. */
export function buildGainsLossesModel(params: {
	readonly unfoldedSeries: readonly PartySeries[];
	readonly timeline: readonly { readonly slug: string; readonly date: string; readonly year: string }[];
	readonly activeContest: PartySeries["contest"];
	readonly selectedElectionSlug?: string;
	readonly detailsBySlug: ReadonlyMap<string, ElectionDetail> | undefined;
	readonly placeSlug?: string;
	readonly parties: readonly Party[];
	readonly locale: Locale;
	readonly termTracker?: PageTermTracker;
}): GainsLossesModel {
	const {
		unfoldedSeries,
		timeline,
		activeContest,
		selectedElectionSlug,
		detailsBySlug,
		placeSlug,
		parties,
		locale,
		termTracker,
	} = params;
	const t = copy[locale];
	const partyMap = indexParties(parties);
	const unfoldedKeys = new Set(unfoldedSeries.map((s) => s.party.key));

	if (unfoldedSeries.length === 0 || timeline.length === 0) {
		const reason = pickNoComparisonReason(
			timeline.map((e) => e.slug),
			detailsBySlug,
			activeContest,
			placeSlug,
			locale,
		);
		return {
			hasAnyComparison: false,
			hasVotesComparison: false,
			noComparisonReason: reason,
			noComparisonReasonSegments: termTracker ? annotateTextWithTerms(reason, termTracker) : undefined,
			defaultYearKey: timeline.at(-1)?.slug ?? "",
			fieldsMeta: [],
			pointsFields: [],
			votesFields: [],
			reasons: [],
		};
	}

	const firstHasComp = hasAnyNumericComparison(
		getContestOptions(detailsBySlug?.get(timeline[0].slug), activeContest, placeSlug),
		unfoldedKeys,
	);
	const barElections = firstHasComp ? timeline : timeline.slice(1);
	const latestTimelineSlug = timeline.at(-1)?.slug ?? "";
	const resolvedDefaultSlug =
		selectedElectionSlug && timeline.some((e) => e.slug === selectedElectionSlug)
			? selectedElectionSlug
			: latestTimelineSlug;

	// Track first timeline index where each party appeared so a party returning
	// after a gap is marked "returned" ("wieder dabei"), never "new" ("neu").
	const firstAppearanceByParty = new Map<string, number>();
	for (const [tIdx, el] of timeline.entries()) {
		const opts = getContestOptions(detailsBySlug?.get(el.slug), activeContest, placeSlug);
		for (const opt of opts) {
			if (!opt.party_key || !unfoldedKeys.has(opt.party_key)) continue;
			if ((opt.share_percent !== null || opt.votes !== null) && !firstAppearanceByParty.has(opt.party_key)) {
				firstAppearanceByParty.set(opt.party_key, tIdx);
			}
		}
	}
	const timelineIdxBySlug = new Map(timeline.map((e, idx) => [e.slug, idx]));

	const optionsByElection = new Map<string, ReadonlyMap<string, OptionResult>>();
	const stoodCountByElection = new Map<string, number>();
	let hasAnyPoints = false;
	let hasAnyVotes = false;

	for (const el of barElections) {
		const opts = getContestOptions(detailsBySlug?.get(el.slug), activeContest, placeSlug);
		const map = new Map<string, OptionResult>();
		const stoodSet = new Set<string>();
		for (const opt of opts) {
			if (!opt.party_key || !unfoldedKeys.has(opt.party_key) || map.has(opt.party_key)) continue;
			map.set(opt.party_key, opt);
			if (opt.share_percent !== null || opt.votes !== null) stoodSet.add(opt.party_key);
			if (opt.comparison.points !== null) hasAnyPoints = true;
			if (opt.comparison.votes !== null) hasAnyVotes = true;
		}
		optionsByElection.set(el.slug, map);
		stoodCountByElection.set(el.slug, stoodSet.size);
	}

	if (!hasAnyPoints && !hasAnyVotes) {
		const reason = pickNoComparisonReason(
			timeline.map((e) => e.slug),
			detailsBySlug,
			activeContest,
			placeSlug,
			locale,
		);
		return {
			hasAnyComparison: false,
			hasVotesComparison: false,
			noComparisonReason: reason,
			noComparisonReasonSegments: termTracker ? annotateTextWithTerms(reason, termTracker) : undefined,
			defaultYearKey: latestTimelineSlug,
			fieldsMeta: [],
			pointsFields: [],
			votesFields: [],
			reasons: [],
		};
	}

	const reasonAcc = new Map<
		string,
		{ key: string; slug: string; year: string; reason: string; partyLabels: string[] }
	>();

	const recordReason = (slug: string, year: string, partyLabel: string, reasonText: string) => {
		const k = `${slug}|${reasonText}`;
		const existing = reasonAcc.get(k);
		if (existing) {
			if (!existing.partyLabels.includes(partyLabel)) existing.partyLabels.push(partyLabel);
		} else {
			reasonAcc.set(k, { key: k, slug, year, reason: reasonText, partyLabels: [partyLabel] });
		}
	};

	const fieldsMeta: GainsLossesFieldMeta[] = [];
	const pointsFields: GainsLossesFieldInput[] = [];
	const votesFields: GainsLossesFieldInput[] = [];

	for (const s of unfoldedSeries) {
		const colourClass = resolvePartyColourClass(s.party.key, partyMap);
		const latest = buildLatestText(s, latestTimelineSlug, locale);
		fieldsMeta.push({
			partyKey: s.party.key,
			shortName: s.party.short_name,
			fullName: s.party.name,
			colourClass,
			latestShareText: latest.latestShareText,
			latestVotesText: latest.latestVotesText,
		});

		const ppBars: GainsLossesBarInput[] = [];
		const voteBars: GainsLossesBarInput[] = [];

		for (const el of barElections) {
			const opt = optionsByElection.get(el.slug)?.get(s.party.key);
			const stood = Boolean(opt && (opt.share_percent !== null || opt.votes !== null));
			if (!stood || !opt) {
				const absentAria = fill(t.charts.glSlotAbsentAria, { year: el.year });
				const absentBar: GainsLossesBarInput = {
					key: el.slug,
					date: el.date,
					year: el.year,
					value: null,
					valueText: "",
					status: "absent",
					ariaLabel: absentAria,
				};
				ppBars.push(absentBar);
				voteBars.push(absentBar);
				continue;
			}

			const reasonObj = opt.comparison.reason;
			const reasonText = reasonObj ? reasonObj[locale] : null;
			const elIdx = timelineIdxBySlug.get(el.slug) ?? 0;
			const firstIdx = firstAppearanceByParty.get(s.party.key);
			const appearedEarlier = firstIdx !== undefined && firstIdx < elIdx;
			const missingStatus: GainsLossesSlotStatus = isNewPartyReason(reasonObj)
				? appearedEarlier
					? "returned"
					: "new"
				: "not_stated";
			const missingAria =
				missingStatus === "new" || missingStatus === "returned"
					? fill(t.charts.glSlotNewAria, { year: el.year })
					: fill(t.charts.glSlotNotStatedAria, { year: el.year });

			if (opt.comparison.points !== null) {
				const formatted = formatSignedDecimal(opt.comparison.points, locale);
				ppBars.push({
					key: el.slug,
					date: el.date,
					year: el.year,
					value: opt.comparison.points,
					valueText: formatted,
					status: "value",
					ariaLabel: fill(t.charts.glBarAria, {
						party: s.party.short_name,
						year: el.year,
						value: formatPoints(opt.comparison.points, locale),
					}),
				});
			} else {
				if (reasonText) recordReason(el.slug, el.year, s.party.short_name, reasonText);
				ppBars.push({
					key: el.slug,
					date: el.date,
					year: el.year,
					value: null,
					valueText: "",
					status: missingStatus,
					ariaLabel: missingAria,
				});
			}

			if (opt.comparison.votes !== null) {
				const formatted = formatSignedCount(opt.comparison.votes, locale);
				voteBars.push({
					key: el.slug,
					date: el.date,
					year: el.year,
					value: opt.comparison.votes,
					valueText: formatted,
					status: "value",
					ariaLabel: fill(t.charts.glBarAria, {
						party: s.party.short_name,
						year: el.year,
						value: `${formatted} ${t.charts.readoutVotesUnit}`,
					}),
				});
			} else {
				if (reasonText && opt.comparison.points !== null) {
					recordReason(el.slug, el.year, s.party.short_name, reasonText);
				}
				voteBars.push({
					key: el.slug,
					date: el.date,
					year: el.year,
					value: null,
					valueText: "",
					status: missingStatus,
					ariaLabel: missingAria,
				});
			}
		}

		pointsFields.push({
			id: `gl-pp:${s.party.key}`,
			partyKey: s.party.key,
			label: s.party.short_name,
			colourClass,
			bars: ppBars,
		});
		votesFields.push({
			id: `gl-votes:${s.party.key}`,
			partyKey: s.party.key,
			label: s.party.short_name,
			colourClass,
			bars: voteBars,
		});
	}

	// Emit reasons in chronological election order.
	const reasons: GainsLossesReasonItem[] = [];
	for (const el of barElections) {
		const stoodCount = stoodCountByElection.get(el.slug) ?? 0;
		for (const item of reasonAcc.values()) {
			if (item.slug !== el.slug) continue;
			const isShared = stoodCount > 1 && item.partyLabels.length >= stoodCount;
			reasons.push({
				key: item.key,
				year: item.year,
				partyLabels: item.partyLabels,
				isShared,
				reason: item.reason,
				reasonSegments: termTracker ? annotateTextWithTerms(item.reason, termTracker) : undefined,
			});
		}
	}

	return {
		hasAnyComparison: true,
		hasVotesComparison: hasAnyVotes,
		noComparisonReason: null,
		defaultYearKey: resolvedDefaultSlug,
		fieldsMeta,
		pointsFields,
		votesFields,
		reasons,
	};
}

/** Build the Gains & Losses model for /verlauf/<kind>/. */
export function buildHistoryGainsLossesModel(params: {
	readonly history: History;
	readonly activeContest: PartySeries["contest"];
	readonly selectedElectionSlug?: string;
	readonly catalogue: Catalogue;
	readonly detailsBySlug: ReadonlyMap<string, ElectionDetail> | undefined;
	readonly locale: Locale;
	readonly termTracker?: PageTermTracker;
}): GainsLossesModel {
	const unfoldedSeries = params.history.series.filter((s) => s.contest === params.activeContest && !s.folded);
	const timeline = params.history.turnout.points.map((pt) => ({
		slug: pt.election,
		date: pt.date,
		year: isoYear(pt.date),
	}));
	return buildGainsLossesModel({
		unfoldedSeries,
		timeline,
		activeContest: params.activeContest,
		selectedElectionSlug: params.selectedElectionSlug,
		detailsBySlug: params.detailsBySlug,
		parties: params.catalogue.parties,
		locale: params.locale,
		termTracker: params.termTracker,
	});
}

/** Build the Gains & Losses model for /ort/<slug>/. */
export function buildPlaceGainsLossesModel(params: {
	readonly placeDetail: PlaceDetail;
	readonly activeKind: ElectionKind;
	readonly activeContest: PartySeries["contest"];
	readonly catalogue: Catalogue;
	readonly detailsBySlug: ReadonlyMap<string, ElectionDetail> | undefined;
	readonly locale: Locale;
	readonly termTracker?: PageTermTracker;
}): GainsLossesModel | null {
	const kindEntry = params.placeDetail.kinds.find((k) => k.kind === params.activeKind) ?? params.placeDetail.kinds[0];
	if (!kindEntry) return null;
	const unfoldedSeries = kindEntry.series.filter((s) => s.contest === params.activeContest && !s.folded);
	const timeline = kindEntry.turnout.points.map((pt) => ({
		slug: pt.election,
		date: pt.date,
		year: isoYear(pt.date),
	}));
	return buildGainsLossesModel({
		unfoldedSeries,
		timeline,
		activeContest: params.activeContest,
		detailsBySlug: params.detailsBySlug,
		placeSlug: params.placeDetail.slug,
		parties: params.catalogue.parties,
		locale: params.locale,
		termTracker: params.termTracker,
	});
}
