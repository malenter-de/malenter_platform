// Pure zero-arithmetic view-model builder for TrendPanels (Concept 3.2, 3.3, 3.4, 3.9).
// Orders panels by the latest election result from ElectionDetail (zero .sort()),
// enforces the > 10 panels cap (moving ended parties to the table), caps lines
// per panel at <= 3, and assigns distinct marker shapes so two neutral voter
// groups are always told apart by more than colour.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type {
	Catalogue,
	ElectionDetail,
	ElectionKind,
	History,
	PartySeries,
	PlaceDetail,
	ReferenceSeries,
	SeriesContestFindings,
	SeriesPoint,
	TurnoutSeries,
} from "./api/client.ts";
import type { ChartSeriesInput } from "./chart-types.ts";
import { buildCountingBasisModel } from "./counting-basis.ts";
import { formatSharePercent, formatSignedDecimal, isoYear } from "./format.ts";
import { indexParties, resolvePartyColourClass } from "./party-colours.ts";
import { buildFewElectionsSentence, buildSeriesFindingsSentences } from "./series-finding-sentences.ts";
import {
	isNewPartyReason,
	isPlainNewPartyReason,
	type TimelineElectionInfo,
	timelineColumnLabels,
} from "./series-tables.ts";
import { annotateTextWithTerms, type PageTermTracker } from "./terms.ts";
import {
	assignStablePartyMarkers,
	computeTrendChangeLayout,
	type TrendChangeBarGeometryInput,
	type TrendChangeStatus,
	type TrendRefLineGeometryInput,
	type TrendTimelineSlotInput,
} from "./trend-panels-layout.ts";
import type {
	TrendAllInOneChip,
	TrendCaptionRefItem,
	TrendChangeReasonItem,
	TrendLegendRef,
	TrendMode,
	TrendPanelItem,
	TrendPanelsModel,
	TrendYearCaption,
} from "./trend-panels-types.ts";
import {
	buildFallbackOptionIndex,
	buildTrendSteps,
	buildTrendTableModel,
	buildTrendTableNote,
	collectFewElectionReasons,
	collectSeriesBreaks,
	orderSeriesByLatestContest,
	summarizeSeriesBases,
	toGeometryPoints,
} from "./trend-table-models.ts";

export type * from "./trend-panels-types.ts";

function buildCoreTrendModel(params: {
	readonly mode: TrendMode;
	readonly kind: ElectionKind;
	readonly contest: PartySeries["contest"];
	readonly ownAreaName: string;
	readonly municipalityName: string;
	readonly contestSeries: readonly PartySeries[];
	readonly municipalitySeries: readonly PartySeries[];
	readonly referenceSeries: readonly ReferenceSeries[];
	readonly turnoutPoints: TurnoutSeries["points"];
	readonly findings: SeriesContestFindings | undefined;
	readonly selectedElectionSlug?: string;
	readonly placeSlug?: string;
	readonly catalogue: Catalogue;
	readonly detailsBySlug?: ReadonlyMap<string, ElectionDetail>;
	readonly locale: Locale;
	readonly termTracker?: PageTermTracker;
}): TrendPanelsModel {
	const {
		mode,
		kind,
		contest,
		ownAreaName,
		municipalityName,
		contestSeries,
		municipalitySeries,
		referenceSeries,
		turnoutPoints,
		findings,
		selectedElectionSlug,
		placeSlug,
		catalogue,
		detailsBySlug,
		locale,
		termTracker,
	} = params;

	const tr = copy[locale].findings.trends;
	const partyMap = indexParties(catalogue.parties);

	const rawTimeline = turnoutPoints.map((pt) => ({
		slug: pt.election,
		date: pt.date,
		year: isoYear(pt.date),
		basis: pt.turnout.basis,
	}));
	const colLabels = timelineColumnLabels(rawTimeline, locale);
	const timelineInfo: TimelineElectionInfo[] = rawTimeline.map((item, idx) => ({ ...item, label: colLabels[idx] }));
	const timelineSlots: TrendTimelineSlotInput[] = timelineInfo.map((item) => ({
		key: item.slug,
		date: item.date,
		year: item.year,
	}));

	const firstYear = timelineInfo[0]?.year ?? null;
	const lastYear = timelineInfo.at(-1)?.year ?? null;
	const latestSlug = timelineInfo.at(-1)?.slug ?? "";

	const latestDetail = latestSlug ? detailsBySlug?.get(latestSlug) : undefined;
	const latestContest = placeSlug
		? latestDetail?.places.find((p) => p.slug === placeSlug)?.contests.find((c) => c.kind === contest)
		: latestDetail?.result.find((c) => c.kind === contest);
	const orderedSeries = orderSeriesByLatestContest(contestSeries, latestContest);
	const unfoldedAll = orderedSeries.filter((s) => !s.folded);
	const foldedCount = orderedSeries.filter((s) => s.folded).length;

	const hasLatestPoint = (s: PartySeries): boolean => {
		if (!latestSlug) return true;
		const pt = s.points.find((p) => p.election === latestSlug);
		return Boolean(pt && (pt.share_percent !== null || pt.votes !== null));
	};

	// Req 7: parties that ended go to the table once more than ten panels would appear.
	let panelSeries = unfoldedAll;
	let endedMovedCount = 0;
	if (unfoldedAll.length > 10) {
		const active = unfoldedAll.filter(hasLatestPoint);
		const ended = unfoldedAll.filter((s) => !hasLatestPoint(s));
		panelSeries = active.length > 0 ? active : unfoldedAll.slice(0, 10);
		endedMovedCount = active.length > 0 ? ended.length : unfoldedAll.slice(10).length;
	}

	const isFewElections = timelineInfo.length < 3;
	const fewElectionsSentence = isFewElections
		? buildFewElectionsSentence({
				areaName: ownAreaName,
				kind,
				years: timelineInfo.map((e) => e.label),
				locale,
				termTracker,
			})
		: null;

	const { basis: primaryBasis, hasMixed: hasMixedOwnBases } = summarizeSeriesBases(
		orderedSeries,
		timelineInfo.map((e) => e.basis),
	);
	const findingsSentences = buildSeriesFindingsSentences({
		findings,
		referenceSeries,
		contest,
		orderedSlugs: timelineInfo.map((e) => e.slug),
		basis: primaryBasis,
		locale,
		termTracker,
	});

	// Cap lines per panel at <= 3 (Req 2): own (1) + optional municipality (1) + up to 1 or 2 references.
	const muniByPartyKey = new Map(municipalitySeries.map((s) => [s.party.key, s]));
	const hasMunicipalityLine =
		mode === "place" &&
		panelSeries.some((s) => muniByPartyKey.get(s.party.key)?.points.some((p) => p.share_percent !== null));
	const maxRefLines = hasMunicipalityLine ? 1 : 2;
	const activeRefAreas: {
		readonly areaKey: string;
		readonly areaName: string;
		readonly style: "dotted" | "dotted-wide";
		readonly seriesByParty: ReadonlyMap<string, PartySeries>;
	}[] = [];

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
			for (const pt of refArea.seriesByParty.get(ps.party.key)?.points ?? []) {
				if (pt.share_percent !== null && pt.printed_name && pt.printed_name !== ps.party.short_name) {
					const item = fill(tr.legendAliasItem, { own: ps.party.short_name, ref: pt.printed_name });
					if (!aliases.includes(item)) aliases.push(item);
				}
			}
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

	const countingBasis = buildCountingBasisModel({
		basis: primaryBasis,
		hasMixedBases: hasMixedOwnBases,
		municipalityName,
		referenceAreaNames: activeRefAreas.map((a) => a.areaName),
		allianceNotes,
		locale,
		// Only consume glossary terms when CountingBasis is actually rendered (omitted for < 3 elections).
		termTracker: isFewElections ? undefined : termTracker,
	});

	const fallbackOptionBySlug = buildFallbackOptionIndex(timelineInfo, contest, detailsBySlug, placeSlug);
	const fewElectionReasons = isFewElections
		? collectFewElectionReasons({
				turnoutPoints,
				orderedSeries,
				municipalitySeries,
				referenceSeries,
				contest,
				fallbackOptionBySlug,
				locale,
				termTracker,
			})
		: [];

	const comparedSlugs = new Set<string>();
	for (const ps of panelSeries) {
		for (const pt of ps.points) {
			const comp = pt.comparison ?? fallbackOptionBySlug.get(pt.election)?.get(ps.party.key)?.comparison;
			if (comp && comp.points !== null) comparedSlugs.add(pt.election);
		}
	}
	const comparedCount = findings ? findings.compared_elections_count : comparedSlugs.size;
	const hasChangeView = !isFewElections && mode !== "start" && comparedCount >= 3 && comparedSlugs.size >= 3;
	const hasAllInOneView = !isFewElections && mode === "history" && panelSeries.length > 0;
	const defaultKey =
		selectedElectionSlug && timelineInfo.some((e) => e.slug === selectedElectionSlug)
			? selectedElectionSlug
			: latestSlug;

	const canonicalSource = municipalitySeries.length > 0 ? municipalitySeries : contestSeries;
	const canonicalUnfolded = canonicalSource.filter((s) => !s.folded);
	const canonicalActiveKeys = canonicalUnfolded.filter(hasLatestPoint).map((s) => s.party.key);
	const canonicalEndedKeys = canonicalUnfolded.filter((s) => !hasLatestPoint(s)).map((s) => s.party.key);
	const neutralKeys = new Set(
		[...canonicalUnfolded, ...panelSeries]
			.filter((s) => resolvePartyColourClass(s.party.key, partyMap) === "party-neutral")
			.map((s) => s.party.key),
	);
	const shapes = assignStablePartyMarkers({
		panelKeys: panelSeries.map((s) => s.party.key),
		canonicalActiveKeys,
		canonicalEndedKeys,
		neutralKeys,
	});
	const changeReasonAcc = new Map<string, { slug: string; year: string; reason: string; partyLabels: string[] }>();
	const recordChangeReason = (slug: string, year: string, partyLabel: string, reason: string) => {
		const rk = `${slug}|${reason}`;
		const hit = changeReasonAcc.get(rk);
		if (hit) {
			if (!hit.partyLabels.includes(partyLabel)) hit.partyLabels.push(partyLabel);
		} else {
			changeReasonAcc.set(rk, { slug, year, reason, partyLabels: [partyLabel] });
		}
	};

	const stoodCountBySlug = new Map<string, number>();
	for (const el of timelineInfo) {
		stoodCountBySlug.set(
			el.slug,
			panelSeries.filter((ps) => {
				const pt = ps.points.find((p) => p.election === el.slug);
				return Boolean(pt && (pt.share_percent !== null || pt.votes !== null));
			}).length,
		);
	}

	const breakInputs: { label: string; points: readonly SeriesPoint[] }[] = [];
	const panels: TrendPanelItem[] = panelSeries.map((ps, pIdx) => {
		const colourClass = resolvePartyColourClass(ps.party.key, partyMap);
		const { markerShape, styleIndex } = shapes[pIdx];
		const ptBySlug = new Map(ps.points.map((pt) => [pt.election, pt]));
		const muniSeries = hasMunicipalityLine ? muniByPartyKey.get(ps.party.key) : undefined;
		const muniBySlug = muniSeries ? new Map(muniSeries.points.map((pt) => [pt.election, pt])) : null;

		breakInputs.push({ label: ps.party.short_name, points: ps.points });
		if (muniSeries) breakInputs.push({ label: ps.party.short_name, points: muniSeries.points });

		const refLines: TrendRefLineGeometryInput[] = [];
		const refByAreaAndSlug: { areaName: string; bySlug: ReadonlyMap<string, SeriesPoint> }[] = [];
		for (const refArea of activeRefAreas) {
			const rs = refArea.seriesByParty.get(ps.party.key);
			if (!rs?.points.some((p) => p.share_percent !== null)) continue;
			refLines.push({ areaKey: refArea.areaKey, style: refArea.style, points: toGeometryPoints(rs.points, locale) });
			refByAreaAndSlug.push({ areaName: refArea.areaName, bySlug: new Map(rs.points.map((p) => [p.election, p])) });
			breakInputs.push({ label: ps.party.short_name, points: rs.points });
		}

		const firstAppearedIdx = timelineInfo.findIndex((el) => {
			const pt = ptBySlug.get(el.slug);
			return Boolean(pt && (pt.share_percent !== null || pt.votes !== null));
		});

		const captions: TrendYearCaption[] = [];
		const changeBars: TrendChangeBarGeometryInput[] = [];

		for (const [eIdx, el] of timelineInfo.entries()) {
			const ownPt = ptBySlug.get(el.slug);
			const stood = Boolean(ownPt && (ownPt.share_percent !== null || ownPt.votes !== null));
			const shareText = stood && ownPt ? formatSharePercent(ownPt.share_percent, ownPt.votes, locale) : tr.didNotStand;

			const refs: TrendCaptionRefItem[] = [];
			const mPt = muniBySlug?.get(el.slug);
			if (mPt && mPt.share_percent !== null) {
				refs.push({
					kind: "municipality",
					text: `${municipalityName} ${formatSharePercent(mPt.share_percent, mPt.votes, locale)}`,
				});
			}
			for (const refInfo of refByAreaAndSlug) {
				const rPt = refInfo.bySlug.get(el.slug);
				if (!rPt || rPt.share_percent === null) continue;
				const aliasSuffix = rPt.printed_name && rPt.printed_name !== ps.party.short_name ? ` ${rPt.printed_name}` : "";
				refs.push({
					kind: "reference",
					text: `${refInfo.areaName}${aliasSuffix} ${formatSharePercent(rPt.share_percent, rPt.votes, locale)}`,
				});
			}

			let changeStatus: TrendChangeStatus = "absent";
			let changeVal: number | null = null;
			let changeText: string = tr.didNotStand;
			let changeIsWord = true;
			let changeHasSrUnit = false;

			if (stood) {
				const comp = ownPt?.comparison ?? fallbackOptionBySlug.get(el.slug)?.get(ps.party.key)?.comparison;
				if (comp && comp.points !== null) {
					changeStatus = "value";
					changeVal = comp.points;
					changeText = formatSignedDecimal(comp.points, locale);
					changeIsWord = false;
					changeHasSrUnit = true;
				} else if (eIdx === 0) {
					changeStatus = "first";
					changeText = tr.noComparison;
				} else if (isNewPartyReason(comp?.reason)) {
					const appearedBefore = firstAppearedIdx >= 0 && firstAppearedIdx < eIdx;
					changeStatus = appearedBefore ? "returned" : "new";
					changeText = appearedBefore ? tr.statusReturned : tr.statusNew;
					if (comp?.reason && !isPlainNewPartyReason(comp.reason)) {
						recordChangeReason(el.slug, el.label, ps.party.short_name, comp.reason[locale]);
					}
				} else {
					changeStatus = "not_stated";
					changeText = eIdx === 0 ? tr.noComparison : tr.statusNotStated;
					if (comp?.reason && eIdx > 0) recordChangeReason(el.slug, el.label, ps.party.short_name, comp.reason[locale]);
				}
			}

			captions.push({ key: el.slug, shareText, isAbsent: !stood, refs, changeText, changeIsWord, changeHasSrUnit });
			changeBars.push({
				key: el.slug,
				date: el.date,
				value: changeVal,
				valueText: changeStatus === "value" ? changeText : "",
				status: changeStatus,
			});
		}

		return {
			id: `tp-${ps.party.key}`,
			partyKey: ps.party.key,
			shortName: ps.party.short_name,
			fullName: ps.party.name,
			colourClass,
			markerShape,
			styleIndex,
			captions,
			shareGeometry: {
				id: `tp-${ps.party.key}`,
				markerShape,
				ownPoints: toGeometryPoints(ps.points, locale),
				municipalityPoints: muniSeries ? toGeometryPoints(muniSeries.points, locale) : undefined,
				referenceLines: refLines,
			},
			changeGeometry: { id: `tp-${ps.party.key}`, bars: changeBars },
		};
	});

	const hasBreakWithReason = breakInputs.some((bi) => bi.points.some((pt) => !pt.joined && Boolean(pt.break_reason)));
	const breaksLeadSegments =
		hasBreakWithReason && termTracker ? annotateTextWithTerms(tr.breaksLead, termTracker) : undefined;
	const breakReasons = collectSeriesBreaks(breakInputs, locale, termTracker);
	const changeKeyLineSegments =
		hasChangeView && termTracker
			? annotateTextWithTerms(
					fill(tr.changeKeyLine, {
						max: computeTrendChangeLayout(
							panels.map((p) => p.changeGeometry),
							timelineSlots,
						).scaleMax,
					}),
					termTracker,
				)
			: undefined;
	const changeReasons: TrendChangeReasonItem[] = [];
	for (const el of timelineInfo) {
		const stoodCount = stoodCountBySlug.get(el.slug) ?? 0;
		for (const [key, item] of changeReasonAcc.entries()) {
			if (item.slug !== el.slug) continue;
			changeReasons.push({
				key,
				year: item.year,
				partyLabels: item.partyLabels,
				isShared: stoodCount > 1 && item.partyLabels.length >= stoodCount,
				reason: item.reason,
			});
		}
	}

	const steps = buildTrendSteps(timelineInfo, panels, locale);
	const tableNote = buildTrendTableNote(endedMovedCount, foldedCount, locale);

	const allInOneSeries: ChartSeriesInput[] = panelSeries.map((ps, idx) => ({
		id: `all:${ps.contest}:${ps.party.key}`,
		partyKey: ps.party.key,
		label: ps.party.short_name,
		fullName: ps.party.name,
		colourClass: resolvePartyColourClass(ps.party.key, partyMap),
		styleIndex: shapes[idx].styleIndex,
		points: ps.points.map((pt) => ({
			election: pt.election,
			date: pt.date,
			value: pt.share_percent,
			valueText: formatSharePercent(pt.share_percent, pt.votes, locale),
			joined: pt.joined,
			breakReason: pt.break_reason ? pt.break_reason[locale] : null,
		})),
	}));
	const allInOneChips: TrendAllInOneChip[] = panels.map((p) => ({
		key: p.partyKey,
		label: p.shortName,
		fullName: p.fullName,
		colourClass: p.colourClass,
		markerShape: p.markerShape,
	}));

	const table = buildTrendTableModel({
		isPlace: mode === "place",
		kind,
		contest,
		ownAreaName,
		municipalityName,
		placeSlug,
		orderedSeries,
		municipalitySeries,
		referenceSeries,
		timelineInfo,
		catalogue,
		locale,
	});

	return {
		mode,
		kind,
		contest,
		firstYear,
		lastYear,
		isFewElections,
		fewElectionsSentence,
		fewElectionReasons,
		findingsSentences,
		countingBasis,
		showControls: mode !== "start" && !isFewElections && panels.length > 0,
		hasChangeView,
		hasAllInOneView,
		defaultKey,
		timeline: timelineSlots,
		steps,
		panels,
		ownLegendText: fill(tr.legendOwn, { area: ownAreaName }),
		hasMunicipalityLine,
		municipalityLegendText: hasMunicipalityLine
			? fill(tr.legendMunicipality, { municipality: municipalityName })
			: null,
		referenceLegendItems,
		breaksLeadSegments,
		breakReasons,
		changeKeyLineSegments,
		changeReasons,
		tableNote,
		allInOneSeries,
		allInOneChips,
		allInOneTimelineDates: timelineInfo.map((e) => e.date),
		table,
	};
}

/** Build the TrendPanelsModel for History (/verlauf/<kind>/) or Start (mode: "start"). */
export function buildHistoryTrendModel(params: {
	readonly history: History;
	readonly activeContest: PartySeries["contest"];
	readonly selectedElectionSlug?: string;
	readonly mode?: "history" | "start";
	readonly catalogue: Catalogue;
	readonly detailsBySlug?: ReadonlyMap<string, ElectionDetail>;
	readonly locale: Locale;
	readonly termTracker?: PageTermTracker;
}): TrendPanelsModel {
	const {
		history,
		activeContest,
		selectedElectionSlug,
		mode = "history",
		catalogue,
		detailsBySlug,
		locale,
		termTracker,
	} = params;
	return buildCoreTrendModel({
		mode,
		kind: history.kind,
		contest: activeContest,
		ownAreaName: catalogue.area.name,
		municipalityName: catalogue.area.name,
		contestSeries: history.series.filter((s) => s.contest === activeContest),
		municipalitySeries: [],
		referenceSeries: history.reference_series,
		turnoutPoints: history.turnout.points,
		findings: history.findings?.find((f) => f.contest === activeContest),
		selectedElectionSlug,
		catalogue,
		detailsBySlug,
		locale,
		termTracker,
	});
}

/** Build the TrendPanelsModel for One Place (/ort/<slug>/). */
export function buildPlaceTrendModel(params: {
	readonly placeDetail: PlaceDetail;
	readonly activeKind: ElectionKind;
	readonly activeContest: PartySeries["contest"];
	readonly catalogue: Catalogue;
	readonly detailsBySlug?: ReadonlyMap<string, ElectionDetail>;
	readonly locale: Locale;
	readonly termTracker?: PageTermTracker;
}): TrendPanelsModel | null {
	const { placeDetail, activeKind, activeContest, catalogue, detailsBySlug, locale, termTracker } = params;
	const kindEntry = placeDetail.kinds.find((k) => k.kind === activeKind) ?? placeDetail.kinds[0];
	if (!kindEntry) return null;
	return buildCoreTrendModel({
		mode: "place",
		kind: kindEntry.kind,
		contest: activeContest,
		ownAreaName: placeDetail.name,
		municipalityName: placeDetail.area.name,
		contestSeries: kindEntry.series.filter((s) => s.contest === activeContest),
		municipalitySeries: kindEntry.municipality_series.filter((s) => s.contest === activeContest),
		referenceSeries: kindEntry.reference_series,
		turnoutPoints: kindEntry.turnout.points,
		findings: kindEntry.findings?.find((f) => f.contest === activeContest),
		placeSlug: placeDetail.slug,
		catalogue,
		detailsBySlug,
		locale,
		termTracker,
	});
}
