// Pure zero-arithmetic view-model builders for YearsPicture across History,
// Place, and Start (compact form). Every share, change, counting basis,
// latest_presence, break reason, and reference alias comes directly from the
// validated read-API answers (spec 0.3.5).

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type {
	Catalogue,
	CodeTexts,
	ElectionDetail,
	ElectionKind,
	History,
	OptionResult,
	PartySeries,
	PlaceDetail,
	ReferenceSeries,
	SeriesContestFindings,
	SeriesPoint,
	Text,
	TurnoutSeries,
} from "./api/client.ts";
import type { MarkerShape } from "./chart-types.ts";
import { formatSharePercent, formatSignedDecimal, isoYear } from "./format.ts";
import { indexParties, resolvePartyColourClass } from "./party-colours.ts";
import { referenceAreaPeriodNotes } from "./reference-area-periods.ts";
import { electionPath, historyYearToken, pointsWithContest, seriesContestNotes } from "./routes.ts";
import { joinList } from "./sentence-format.ts";
import { buildSeriesFindingsSentences } from "./series-finding-sentences.ts";
import { type TimelineElectionInfo, timelineColumnLabels } from "./series-tables.ts";
import { annotateTextWithTerms, type PageTermTracker } from "./terms.ts";
import { assignStablePartyMarkers, markerShapeInfo } from "./trend-marker-shapes.ts";
import { buildFallbackOptionIndex, buildTrendTableModel, orderSeriesByLatestContest } from "./trend-table-models.ts";
import {
	buildFoldedReadingRows,
	collectYearsBreaks,
	formatReadingSubtitle,
	toYearsPoints,
} from "./years-picture-helpers.ts";
import type {
	YearsPictureMode,
	YearsPictureModel,
	YearsReadingModel,
	YearsReadingRow,
	YearsReferenceLineInput,
	YearsSeriesModel,
	YearsSlotInput,
} from "./years-picture-types.ts";

export type * from "./years-picture-types.ts";

function buildCoreYearsModel(params: {
	readonly mode: YearsPictureMode;
	readonly kind: ElectionKind;
	readonly contest: PartySeries["contest"];
	readonly isLeadingContest: boolean;
	readonly ownAreaName: string;
	readonly municipalityName: string;
	readonly contestSeries: readonly PartySeries[];
	readonly allSeries: readonly PartySeries[];
	readonly municipalitySeries: readonly PartySeries[];
	readonly referenceSeries: readonly ReferenceSeries[];
	readonly turnoutPoints: TurnoutSeries["points"];
	readonly findings: SeriesContestFindings | undefined;
	readonly codeTexts?: CodeTexts;
	readonly notes?: readonly Text[];
	readonly placeSlug?: string;
	readonly kindExtraKeys?: readonly string[];
	readonly releasePartyMarkers?: ReadonlyMap<string, MarkerShape>;
	readonly catalogue: Catalogue;
	readonly detailsBySlug?: ReadonlyMap<string, ElectionDetail>;
	readonly locale: Locale;
	readonly termTracker?: PageTermTracker;
	readonly omitLedBasisPhrase?: boolean;
}): YearsPictureModel {
	const {
		mode,
		kind,
		contest,
		isLeadingContest,
		ownAreaName,
		municipalityName,
		contestSeries,
		allSeries,
		municipalitySeries,
		referenceSeries,
		turnoutPoints,
		findings,
		codeTexts,
		notes,
		placeSlug,
		kindExtraKeys,
		releasePartyMarkers,
		catalogue,
		detailsBySlug,
		locale,
		termTracker,
		omitLedBasisPhrase = false,
	} = params;

	const t = copy[locale];
	const tr = t.findings.trends;
	const partyMap = indexParties(catalogue.parties);
	const electionBySlug = new Map(catalogue.elections.map((e) => [e.slug, e]));
	const turnoutBySlug = new Map(turnoutPoints.map((pt) => [pt.election, pt]));

	const rawTimeline = turnoutPoints.map((pt) => ({
		slug: pt.election,
		date: pt.date,
		year: isoYear(pt.date),
		basis: pt.turnout.basis,
	}));
	const colLabels = timelineColumnLabels(rawTimeline, locale);
	const timelineInfo: TimelineElectionInfo[] = rawTimeline.map((item, idx) => ({ ...item, label: colLabels[idx] }));
	const slots: YearsSlotInput[] = timelineInfo.map((el) => ({
		key: el.slug,
		yearToken: historyYearToken(turnoutPoints, el.slug),
		date: el.date,
		year: el.year,
		label: el.label,
	}));

	const firstYear = timelineInfo[0]?.year ?? null;
	const lastYear = timelineInfo.at(-1)?.year ?? null;
	const latestSlug = timelineInfo.at(-1)?.slug ?? "";

	const latestDetail = latestSlug ? detailsBySlug?.get(latestSlug) : undefined;
	const latestContest = placeSlug
		? latestDetail?.places.find((p) => p.slug === placeSlug)?.contests.find((c) => c.kind === contest)
		: latestDetail?.result.find((c) => c.kind === contest);

	const orderedAll = orderSeriesByLatestContest(contestSeries, latestContest);
	const unfoldedOrdered = orderedAll.filter((s) => !s.folded);
	const foldedSeries = orderedAll.filter((s) => s.folded);

	const isEndedSeries = (s: PartySeries): boolean => s.latest_presence === "ended_or_absent";
	const activeUnfolded = unfoldedOrdered.filter((s) => !isEndedSeries(s));
	const endedUnfolded = unfoldedOrdered.filter(isEndedSeries);
	const chartSeriesSource = [...activeUnfolded, ...endedUnfolded];

	const canonicalSource = municipalitySeries.length > 0 ? municipalitySeries : contestSeries;
	const canonicalUnfolded = canonicalSource.filter((s) => !s.folded);
	const canonicalActiveKeys = canonicalUnfolded.filter((s) => !isEndedSeries(s)).map((s) => s.party.key);
	const canonicalEndedKeys = canonicalUnfolded.filter(isEndedSeries).map((s) => s.party.key);
	const neutralKeys = new Set(
		[
			...canonicalUnfolded.map((s) => s.party.key),
			...chartSeriesSource.map((s) => s.party.key),
			...(kindExtraKeys ?? []),
		].filter((key) => resolvePartyColourClass(key, partyMap) === "party-neutral"),
	);
	const chartKeys = chartSeriesSource.map((s) => s.party.key);
	const fallbackShapes = assignStablePartyMarkers({
		panelKeys: chartKeys,
		canonicalActiveKeys,
		canonicalEndedKeys,
		kindExtraKeys,
		neutralKeys,
	});
	const shapeByPartyKey = new Map<string, MarkerShape>();
	for (const [idx, key] of chartKeys.entries()) {
		const shape =
			releasePartyMarkers?.get(key) ?? fallbackShapes[idx]?.markerShape ?? markerShapeInfo("circle").markerShape;
		shapeByPartyKey.set(key, shape);
	}

	const muniByPartyKey = new Map(municipalitySeries.map((s) => [s.party.key, s]));
	const hasMunicipalityLine =
		mode === "place" &&
		chartSeriesSource.some((s) => muniByPartyKey.get(s.party.key)?.points.some((p) => p.share_percent !== null));

	const maxRefLines = hasMunicipalityLine ? 1 : 2;
	const activeRefAreas: {
		readonly areaKey: string;
		readonly areaName: string;
		readonly style: "dotted" | "dotted-wide";
		readonly byParty: ReadonlyMap<string, PartySeries>;
	}[] = [];
	for (const rs of referenceSeries) {
		if (activeRefAreas.length >= maxRefLines) break;
		const byParty = new Map(rs.series.filter((s) => s.contest === contest).map((s) => [s.party.key, s]));
		if (!chartSeriesSource.some((ps) => byParty.get(ps.party.key)?.points.some((pt) => pt.share_percent !== null))) {
			continue;
		}
		activeRefAreas.push({
			areaKey: rs.area.key,
			areaName: rs.area.name[locale],
			style: activeRefAreas.length === 0 ? "dotted" : "dotted-wide",
			byParty,
		});
	}

	const breakInputs: { label: string; points: readonly SeriesPoint[] }[] = [];
	const series: YearsSeriesModel[] = chartSeriesSource.map((ps) => {
		const colourClass = resolvePartyColourClass(ps.party.key, partyMap);
		const markerShape = shapeByPartyKey.get(ps.party.key) ?? "circle";
		const muniSeries = hasMunicipalityLine ? muniByPartyKey.get(ps.party.key) : undefined;

		breakInputs.push({ label: ps.party.short_name, points: ps.points });
		if (muniSeries) breakInputs.push({ label: ps.party.short_name, points: muniSeries.points });

		const refLines: YearsReferenceLineInput[] = [];
		for (const refArea of activeRefAreas) {
			const rs = refArea.byParty.get(ps.party.key);
			if (!rs?.points.some((p) => p.share_percent !== null)) continue;
			refLines.push({
				areaKey: refArea.areaKey,
				areaName: refArea.areaName,
				style: refArea.style,
				points: toYearsPoints(rs.points, locale),
			});
			breakInputs.push({ label: ps.party.short_name, points: rs.points });
		}

		return {
			id: `yp-${ps.party.key}`,
			key: ps.party.key,
			label: ps.party.short_name,
			fullName: ps.party.name,
			colourClass,
			markerShape,
			isEnded: isEndedSeries(ps),
			ownPoints: toYearsPoints(ps.points, locale),
			municipalityPoints: muniSeries ? toYearsPoints(muniSeries.points, locale) : undefined,
			referenceLines: refLines,
		};
	});

	const fallbackOptionBySlug = buildFallbackOptionIndex(timelineInfo, contest, detailsBySlug, placeSlug);
	const primaryRef = activeRefAreas[0] ?? null;
	const seriesByPartyKey = new Map(chartSeriesSource.map((s) => [s.party.key, s]));
	const pointMapsByParty = new Map(
		chartSeriesSource.map((s) => [s.party.key, new Map(s.points.map((pt) => [pt.election, pt]))]),
	);
	const foldedPointMapsByParty = new Map(
		foldedSeries.map((s) => [s.party.key, new Map(s.points.map((pt) => [pt.election, pt]))]),
	);
	const muniPointMapsByParty = new Map(
		municipalitySeries.map((s) => [s.party.key, new Map(s.points.map((pt) => [pt.election, pt]))]),
	);
	const refPointMapsByParty = primaryRef
		? new Map([...primaryRef.byParty.entries()].map(([k, s]) => [k, new Map(s.points.map((pt) => [pt.election, pt]))]))
		: null;

	const readings: YearsReadingModel[] = slots.map((slot) => {
		const elRef = electionBySlug.get(slot.key);
		const elDetail = detailsBySlug?.get(slot.key);
		const elContest = placeSlug
			? elDetail?.places.find((p) => p.slug === placeSlug)?.contests.find((c) => c.kind === contest)
			: elDetail?.result.find((c) => c.kind === contest);

		// Order parties in this election by the election's own printed result order (zero .sort()).
		const orderedKeysForEl: string[] = [];
		const seenElKeys = new Set<string>();
		for (const opt of elContest?.options ?? []) {
			if (!opt.party_key || seenElKeys.has(opt.party_key) || !seriesByPartyKey.has(opt.party_key)) continue;
			seenElKeys.add(opt.party_key);
			orderedKeysForEl.push(opt.party_key);
		}
		for (const ps of chartSeriesSource) {
			if (!seenElKeys.has(ps.party.key)) {
				seenElKeys.add(ps.party.key);
				orderedKeysForEl.push(ps.party.key);
			}
		}

		let comparedWithYear: string | null = null;
		const rows: YearsReadingRow[] = [];

		for (const partyKey of orderedKeysForEl) {
			const ps = seriesByPartyKey.get(partyKey);
			if (!ps) continue;
			const ownPt = pointMapsByParty.get(partyKey)?.get(slot.key);
			if (!ownPt || (ownPt.share_percent === null && ownPt.votes === null)) continue;

			const comp = ownPt.comparison ?? fallbackOptionBySlug.get(slot.key)?.get(partyKey)?.comparison;
			if (!comparedWithYear && comp?.points !== null && comp?.with) {
				const withRef = electionBySlug.get(comp.with);
				comparedWithYear = withRef ? isoYear(withRef.date) : null;
			}
			const changeText = comp && comp.points !== null ? formatSignedDecimal(comp.points, locale) : "–";

			const muniPt = hasMunicipalityLine ? muniPointMapsByParty.get(partyKey)?.get(slot.key) : undefined;
			const secondaryText =
				hasMunicipalityLine && muniPt && muniPt.share_percent !== null
					? formatSharePercent(muniPt.share_percent, muniPt.votes, locale)
					: hasMunicipalityLine
						? "–"
						: null;

			const refPt = refPointMapsByParty?.get(partyKey)?.get(slot.key);
			const referenceText = primaryRef
				? refPt && refPt.share_percent !== null
					? formatSharePercent(refPt.share_percent, refPt.votes, locale)
					: "–"
				: null;
			const referenceAlias =
				primaryRef &&
				refPt &&
				refPt.share_percent !== null &&
				refPt.printed_name &&
				refPt.printed_name !== ps.party.short_name
					? refPt.printed_name
					: null;

			rows.push({
				id: `${slot.key}:${partyKey}`,
				label: ps.party.short_name,
				fullName: ps.party.name,
				colourClass: resolvePartyColourClass(partyKey, partyMap),
				markerShape: shapeByPartyKey.get(partyKey) ?? "circle",
				shareText: formatSharePercent(ownPt.share_percent, ownPt.votes, locale),
				changeText,
				secondaryText,
				referenceText,
				referenceAlias,
				rawShare: ownPt.share_percent,
			});
		}

		// Fallback when a kind has no party series (e.g. candidate-only mayoral election): show unfolded options from ElectionDetail.
		if (rows.length === 0 && elContest) {
			const fallbackOpts: OptionResult[] = elContest.options.filter((o) => !o.folded && o.kind !== "group");
			for (const [idx, opt] of fallbackOpts.entries()) {
				const optLabel = opt.printed_short ?? opt.printed_name;
				rows.push({
					id: `${slot.key}:opt-${idx}`,
					label: optLabel,
					fullName: opt.printed_name,
					colourClass: resolvePartyColourClass(opt.party_key, partyMap),
					markerShape: "circle",
					shareText: formatSharePercent(opt.share_percent, opt.votes, locale),
					changeText: opt.comparison.points !== null ? formatSignedDecimal(opt.comparison.points, locale) : "–",
					secondaryText: null,
					referenceText: null,
					referenceAlias: null,
					rawShare: opt.share_percent,
				});
			}
		}

		const title = elRef ? elRef.title[locale] : `${t.kinds[kind]} ${slot.year}`;
		const subtitle = formatReadingSubtitle(slot.date, turnoutBySlug.get(slot.key), locale, omitLedBasisPhrase);
		const summaryParts = rows.slice(0, 5).map((r) => `${r.label} ${r.shareText}`);
		const ariaLabel = summaryParts.length > 0 ? `${slot.label}: ${summaryParts.join(", ")}` : `${slot.label}: ${title}`;
		const shownPartyKeys = new Set(orderedKeysForEl);
		const foldedRows = buildFoldedReadingRows({
			slotKey: slot.key,
			foldedSeries,
			foldedPointMaps: foldedPointMapsByParty,
			elOptions: elContest?.options ?? [],
			shownPartyKeys,
			hasMunicipalityLine,
			muniPointMaps: muniPointMapsByParty,
			hasPrimaryRef: primaryRef !== null,
			refPointMaps: refPointMapsByParty,
			fallbackOptions: fallbackOptionBySlug.get(slot.key),
			partyMap,
			locale,
		});

		return {
			slotKey: slot.key,
			yearToken: slot.yearToken,
			yearLabel: slot.label,
			title,
			subtitle,
			colOwn: ownAreaName,
			colChange: comparedWithYear ? fill(tr.colSinceYear, { year: comparedWithYear }) : tr.colChange,
			colSecondary: hasMunicipalityLine ? municipalityName : null,
			colReference: primaryRef ? primaryRef.areaName : null,
			rows,
			foldedRows: foldedRows.length > 0 ? foldedRows : undefined,
			detailHref: elRef ? electionPath(locale, elRef.slug, contest, isLeadingContest) : null,
			detailLabel: elRef ? fill(tr.fullResultYear, { year: slot.year }) : null,
			ariaLabel,
		};
	});

	const isSingleElection = slots.length === 1;
	const singleElectionSentence = isSingleElection ? tr.singleElectionSentence : null;
	const singleReading = isSingleElection ? (readings[0] ?? null) : null;

	const findingsSentences =
		!isSingleElection && findings
			? buildSeriesFindingsSentences({
					findings,
					referenceSeries,
					contest,
					orderedSlugs: timelineInfo.map((e) => e.slug),
					basis: findings.basis,
					locale,
					termTracker,
					omitBasisPhrase: omitLedBasisPhrase,
					areaKey: placeSlug ?? catalogue.area.ars,
					kind,
				})
			: { led: null, snapshots: null, referenceDifferences: [] };

	const breakExplanations = collectYearsBreaks(breakInputs, codeTexts, locale, termTracker);
	const rawNotes = seriesContestNotes(notes, allSeries, contest);
	const contestNotes = [
		...rawNotes.map((note) => note[locale]),
		...(mode === "start" ? [] : referenceAreaPeriodNotes(activeRefAreas, rawTimeline, detailsBySlug, locale)),
	].map((text) => ({ text, segments: termTracker ? annotateTextWithTerms(text, termTracker) : undefined }));

	const hintAreas = [...(hasMunicipalityLine ? [municipalityName] : []), ...activeRefAreas.map((a) => a.areaName)];
	const hintAllText =
		hintAreas.length === 1
			? fill(tr.hintTapPartyOneArea, { area: hintAreas[0] })
			: hintAreas.length > 1
				? fill(tr.hintTapPartyManyAreas, { areas: joinList(hintAreas, locale) })
				: tr.hintTapPartyOnly;

	const table = buildTrendTableModel({
		isPlace: mode === "place",
		kind,
		contest,
		ownAreaName,
		municipalityName,
		placeSlug,
		orderedSeries: orderedAll,
		municipalitySeries,
		referenceSeries,
		timelineInfo,
		catalogue,
		locale,
	});

	const compact = mode === "start";
	const lastSlot = slots.at(-1);
	const defaultSlotIndex = lastSlot ? slots.indexOf(lastSlot) : 0;

	return {
		idPrefix: placeSlug ? `yp-${placeSlug}-${kind}-${contest}` : `yp-${mode}-${kind}-${contest}`,
		mode,
		compact,
		syncHash: mode === "history" || mode === "place",
		kind,
		contest,
		firstYear,
		lastYear,
		isSingleElection,
		singleElectionSentence,
		singleReading,
		chipsLegend: tr.highlightPartyLegend,
		allLabel: tr.allPartiesLabel,
		allHashToken: locale === "de" ? "alle" : "all",
		plotLegend:
			mode === "start"
				? firstYear
					? fill(tr.compactPlotLabel, { kind: t.kinds[kind], area: ownAreaName, year: firstYear })
					: fill(tr.compactPlotLabelPlain, { kind: t.kinds[kind], area: ownAreaName })
				: fill(tr.selectElectionLegend, { kind: t.kinds[kind] }),
		slots,
		defaultSlotIndex,
		series,
		readings,
		ownLegendText: ownAreaName,
		municipalityLegendText: hasMunicipalityLine
			? fill(tr.legendMunicipality, { municipality: municipalityName })
			: null,
		referenceLegendItems: activeRefAreas.map((a) => ({ areaKey: a.areaKey, areaName: a.areaName, style: a.style })),
		hintAllText,
		breakExplanations,
		contestNotes,
		findingsLed: findingsSentences.led,
		table,
	};
}

/** Build YearsPictureModel for History (/verlauf/<kind>/) or Start (compact form). */
export function buildHistoryYearsModel(params: {
	readonly history: History;
	readonly activeContest: PartySeries["contest"];
	readonly isLeadingContest?: boolean;
	readonly mode?: "history" | "start";
	readonly releasePartyMarkers?: ReadonlyMap<string, MarkerShape>;
	readonly catalogue: Catalogue;
	readonly detailsBySlug?: ReadonlyMap<string, ElectionDetail>;
	readonly locale: Locale;
	readonly termTracker?: PageTermTracker;
	readonly omitLedBasisPhrase?: boolean;
}): YearsPictureModel {
	const {
		history,
		activeContest,
		isLeadingContest = true,
		mode = "history",
		releasePartyMarkers,
		catalogue,
		detailsBySlug,
		locale,
		termTracker,
		omitLedBasisPhrase = false,
	} = params;
	return buildCoreYearsModel({
		mode,
		kind: history.kind,
		contest: activeContest,
		isLeadingContest,
		ownAreaName: catalogue.area.name,
		municipalityName: catalogue.area.name,
		contestSeries: history.series.filter((s) => s.contest === activeContest),
		allSeries: history.series,
		municipalitySeries: [],
		referenceSeries: history.reference_series,
		turnoutPoints: pointsWithContest(history.turnout.points, history.series, activeContest),
		findings: history.findings?.find((f) => f.contest === activeContest),
		codeTexts: history.code_texts,
		notes: history.notes,
		releasePartyMarkers,
		catalogue,
		detailsBySlug,
		locale,
		termTracker,
		omitLedBasisPhrase,
	});
}

/** Build YearsPictureModel for One Place (/ort/<slug>/). */
export function buildPlaceYearsModel(params: {
	readonly placeDetail: PlaceDetail;
	readonly activeKind: ElectionKind;
	readonly activeContest: PartySeries["contest"];
	readonly isLeadingContest?: boolean;
	readonly kindExtraKeys?: readonly string[];
	readonly releasePartyMarkers?: ReadonlyMap<string, MarkerShape>;
	readonly catalogue: Catalogue;
	readonly detailsBySlug?: ReadonlyMap<string, ElectionDetail>;
	readonly locale: Locale;
	readonly termTracker?: PageTermTracker;
	readonly omitLedBasisPhrase?: boolean;
}): YearsPictureModel | null {
	const {
		placeDetail,
		activeKind,
		activeContest,
		isLeadingContest = true,
		kindExtraKeys,
		releasePartyMarkers,
		catalogue,
		detailsBySlug,
		locale,
		termTracker,
		omitLedBasisPhrase = false,
	} = params;
	const kindEntry = placeDetail.kinds.find((k) => k.kind === activeKind) ?? placeDetail.kinds[0];
	if (!kindEntry) return null;
	return buildCoreYearsModel({
		mode: "place",
		kind: kindEntry.kind,
		contest: activeContest,
		isLeadingContest,
		ownAreaName: placeDetail.name,
		municipalityName: placeDetail.area.name,
		contestSeries: kindEntry.series.filter((s) => s.contest === activeContest),
		allSeries: kindEntry.series,
		municipalitySeries: kindEntry.municipality_series.filter((s) => s.contest === activeContest),
		referenceSeries: kindEntry.reference_series,
		turnoutPoints: pointsWithContest(kindEntry.turnout.points, kindEntry.series, activeContest),
		findings: kindEntry.findings?.find((f) => f.contest === activeContest),
		codeTexts: placeDetail.code_texts,
		notes: kindEntry.notes,
		placeSlug: placeDetail.slug,
		kindExtraKeys,
		releasePartyMarkers,
		catalogue,
		detailsBySlug,
		locale,
		termTracker,
		omitLedBasisPhrase,
	});
}
