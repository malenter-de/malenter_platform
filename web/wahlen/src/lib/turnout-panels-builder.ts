// Zero-arithmetic TrendPanelsModel builder for the Turnout page
// (/wahlbeteiligung/, /en/turnout/). Reuses TrendPanelsModel so turnout and
// polling-card panels share layout, stepper, grid values, first-value rule,
// and styles with History and Place views without a second implementation.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type { Basis, Catalogue, ElectionDetail, ElectionKind, TurnoutSeries } from "./api/client.ts";
import type { MarkerShape } from "./chart-types.ts";
import { buildCountingBasisModel } from "./counting-basis.ts";
import { formatPercent, isoYear } from "./format.ts";
import { TURNOUT_KIND_COLOUR_CLASS } from "./party-colours.ts";
import { timelineColumnLabels } from "./series-tables.ts";
import { annotateTextWithTerms, type PageTermTracker } from "./terms.ts";
import { trendMarkerShapeAt } from "./trend-marker-shapes.ts";
import {
	sortDatesChronologically,
	type TrendPointGeometryInput,
	type TrendRefLineGeometryInput,
	type TrendTimelineSlotInput,
} from "./trend-panels-layout.ts";
import type {
	TrendBreakReasonItem,
	TrendCaptionRefItem,
	TrendElectionStep,
	TrendLegendRef,
	TrendPanelItem,
	TrendPanelsModel,
	TrendYearCaption,
} from "./trend-panels-types.ts";

export interface RefPointInfo {
	readonly areaKey: string;
	readonly areaName: string;
	readonly value: number;
}

export function formatPlainDecimal(value: number, locale: Locale): string {
	return formatPercent(value, locale)
		.replace(/\u00A0%$/, "")
		.replace(/%$/, "");
}

/** Extract matching reference-area turnout/postal shares for one election (e.g. Germany on federal/European). */
export function extractReferenceTurnout(
	detail: ElectionDetail | undefined,
	ownBasis: Basis,
	mode: "turnout" | "postal",
	locale: Locale,
): readonly RefPointInfo[] {
	if (!detail || ownBasis !== "all" || detail.references.length === 0) return [];
	const out: RefPointInfo[] = [];
	for (const ref of detail.references) {
		const contest =
			ref.result.find((c) => {
				if (c.turnout.basis !== "all") return false;
				const v = mode === "turnout" ? c.turnout.turnout_percent : c.turnout.with_card_percent;
				return v !== null;
			}) ?? null;
		if (!contest) continue;
		const val = mode === "turnout" ? contest.turnout.turnout_percent : contest.turnout.with_card_percent;
		if (val === null) continue;
		out.push({ areaKey: ref.area.key, areaName: ref.area.name[locale], value: val });
	}
	return out;
}

function turnoutMissingReasonForBasis(basis: Basis, locale: Locale): string {
	const tr = copy[locale].findings.trends;
	if (basis === "unknown") return tr.turnoutMissingUnknown;
	if (basis === "without_postal" || basis === "ballot_box") return tr.turnoutMissingWithoutPostal;
	return tr.turnoutMissingNotStated;
}

function collectTurnoutBreaks(
	seriesList: readonly TurnoutSeries[],
	mode: "turnout" | "postal",
	locale: Locale,
	termTracker?: PageTermTracker,
): TrendBreakReasonItem[] {
	const t = copy[locale];
	const acc = new Map<
		string,
		{ fromDate: string; toDate: string; reason: string; labels: string[]; entryIndices: Set<number> }
	>();
	const record = (entryIdx: number, fromDate: string, toDate: string, reason: string, label: string) => {
		const k = `${fromDate}|${toDate}|${reason}`;
		const hit = acc.get(k);
		if (hit) {
			if (!hit.labels.includes(label)) hit.labels.push(label);
			hit.entryIndices.add(entryIdx);
		} else {
			acc.set(k, { fromDate, toDate, reason, labels: [label], entryIndices: new Set([entryIdx]) });
		}
	};

	const entryDateSpans: ({ first: string; last: string } | null)[] = [];
	for (const [entryIdx, s] of seriesList.entries()) {
		const label = t.kindsShort[s.kind];
		const validDates: string[] = [];
		let prevDate: string | null = null;
		let pendingSkipped: { date: string; basis: Basis; reason: string | null }[] = [];

		for (const pt of s.points) {
			const val =
				mode === "turnout"
					? pt.turnout.basis === "all"
						? pt.turnout.turnout_percent
						: null
					: pt.turnout.with_card_percent;
			if (val === null) {
				if (prevDate !== null) {
					pendingSkipped.push({
						date: pt.date,
						basis: pt.turnout.basis,
						reason: pt.break_reason ? pt.break_reason[locale] : null,
					});
				}
				continue;
			}
			validDates.push(pt.date);
			if (prevDate !== null && (!pt.joined || pendingSkipped.length > 0)) {
				if (pendingSkipped.length > 0) {
					for (const skip of pendingSkipped) {
						const rawReason =
							skip.reason ??
							(mode === "turnout" ? turnoutMissingReasonForBasis(skip.basis, locale) : null) ??
							(pt.break_reason ? pt.break_reason[locale] : null);
						if (!rawReason) continue;
						const skipYear = isoYear(skip.date);
						const reason = rawReason.includes(skipYear) ? rawReason : `${skipYear} – ${rawReason}`;
						record(entryIdx, prevDate, pt.date, reason, label);
					}
				} else if (pt.break_reason) {
					record(entryIdx, prevDate, pt.date, pt.break_reason[locale], label);
				}
			}
			pendingSkipped = [];
			prevDate = pt.date;
		}
		const lastValid = validDates.at(-1);
		entryDateSpans.push(validDates.length > 0 && lastValid ? { first: validDates[0], last: lastValid } : null);
	}

	return [...acc.entries()].map(([key, item]) => {
		const fromY = isoYear(item.fromDate);
		const toY = isoYear(item.toDate);
		let hasSpanning = false;
		let allSpanningBroke = true;
		for (const [idx, span] of entryDateSpans.entries()) {
			if (span !== null && span.first <= item.fromDate && span.last >= item.toDate) {
				hasSpanning = true;
				if (!item.entryIndices.has(idx)) {
					allSpanningBroke = false;
					break;
				}
			}
		}
		return {
			key,
			period: fromY === toY ? fromY : `${fromY}–${toY}`,
			labels: item.labels,
			isShared: hasSpanning && allSpanningBroke,
			reason: item.reason,
			reasonSegments: termTracker ? annotateTextWithTerms(item.reason, termTracker) : undefined,
		};
	});
}

/** Build a TrendPanelsModel for either overall turnout (0–100) or polling-card share (own scale). */
export function buildTurnoutPanelsModel(params: {
	readonly seriesList: readonly TurnoutSeries[];
	readonly mode: "turnout" | "postal";
	readonly kindShapes: ReadonlyMap<ElectionKind, { readonly markerShape: MarkerShape; readonly styleIndex: number }>;
	readonly catalogue: Catalogue;
	readonly detailsBySlug?: ReadonlyMap<string, ElectionDetail>;
	readonly locale: Locale;
	readonly termTracker?: PageTermTracker;
}): TrendPanelsModel | null {
	const { seriesList, mode, kindShapes, catalogue, detailsBySlug, locale, termTracker } = params;
	const t = copy[locale];
	const tr = t.findings.trends;

	const activeSeries = seriesList.filter((s) =>
		s.points.some((pt) => {
			if (mode === "turnout" && pt.turnout.basis !== "all") return false;
			const v = mode === "turnout" ? pt.turnout.turnout_percent : pt.turnout.with_card_percent;
			return v !== null;
		}),
	);
	if (activeSeries.length === 0) return null;

	const plottedDates: string[] = [];
	for (const s of activeSeries) {
		for (const pt of s.points) {
			const v =
				mode === "turnout"
					? pt.turnout.basis === "all"
						? pt.turnout.turnout_percent
						: null
					: pt.turnout.with_card_percent;
			if (v !== null) plottedDates.push(pt.date);
		}
	}
	const sortedPlottedDates = sortDatesChronologically(plottedDates);
	const earliestPlotted = sortedPlottedDates[0] ?? null;

	const allDates: string[] = [...sortedPlottedDates];
	for (const s of activeSeries) {
		for (const pt of s.points) {
			// Years before the first figure would only leave the pictures empty on the left; the notes name them.
			if (earliestPlotted !== null && pt.date >= earliestPlotted) {
				allDates.push(pt.date);
			}
		}
	}
	const sortedDates = sortDatesChronologically(allDates);
	if (sortedDates.length === 0) return null;

	const rawTimeline = sortedDates.map((date) => ({
		slug: date,
		date,
		year: isoYear(date),
		basis: "all" as Basis,
	}));
	const dateLabels = timelineColumnLabels(rawTimeline, locale);
	const timelineSlots: TrendTimelineSlotInput[] = rawTimeline.map((item) => ({
		key: item.date,
		date: item.date,
		year: item.year,
	}));

	const seenStepYears = new Set<string>();
	const multiStepYears = new Set<string>();
	for (const d of sortedDates) {
		const y = isoYear(d);
		if (seenStepYears.has(y)) multiStepYears.add(y);
		else seenStepYears.add(y);
	}

	const refAreasSeen = new Map<string, { readonly areaKey: string; readonly areaName: string }>();

	const panels: TrendPanelItem[] = activeSeries.map((s, sIdx) => {
		const shapeInfo = kindShapes.get(s.kind) ?? trendMarkerShapeAt(sIdx);
		const knownDates = new Set<string>();
		const knownYears = new Set<string>();
		for (const pt of s.points) {
			knownDates.add(pt.date);
			knownYears.add(isoYear(pt.date));
		}
		for (const e of catalogue.elections) {
			if (e.kind !== s.kind) continue;
			knownDates.add(e.date);
			knownYears.add(isoYear(e.date));
		}
		for (const g of catalogue.gaps) {
			if (g.kind !== s.kind) continue;
			knownDates.add(g.from);
			knownDates.add(g.to);
			knownYears.add(isoYear(g.from));
			knownYears.add(isoYear(g.to));
		}
		const byDate = new Map<
			string,
			{
				readonly pt: TurnoutSeries["points"][number];
				readonly val: number;
				readonly refs: readonly RefPointInfo[];
			}
		>();

		const ownPoints: TrendPointGeometryInput[] = [];
		const refPointsByArea = new Map<string, TrendPointGeometryInput[]>();
		let latestEntry: {
			readonly date: string;
			readonly year: string;
			readonly val: number;
			readonly refs: readonly RefPointInfo[];
		} | null = null;

		for (const pt of s.points) {
			const val =
				mode === "turnout"
					? pt.turnout.basis === "all"
						? pt.turnout.turnout_percent
						: null
					: pt.turnout.with_card_percent;
			const refs =
				val !== null ? extractReferenceTurnout(detailsBySlug?.get(pt.election), pt.turnout.basis, mode, locale) : [];
			for (const r of refs) {
				if (!refAreasSeen.has(r.areaKey)) refAreasSeen.set(r.areaKey, { areaKey: r.areaKey, areaName: r.areaName });
			}

			ownPoints.push({
				key: pt.date,
				date: pt.date,
				value: val,
				valueText: val !== null ? formatPlainDecimal(val, locale) : "",
				joined: pt.joined,
			});

			if (val !== null) {
				byDate.set(pt.date, { pt, val, refs });
				latestEntry = { date: pt.date, year: isoYear(pt.date), val, refs };
				for (const r of refs) {
					const list = refPointsByArea.get(r.areaKey) ?? [];
					list.push({
						key: pt.date,
						date: pt.date,
						value: r.value,
						valueText: formatPlainDecimal(r.value, locale),
						joined: pt.joined,
					});
					refPointsByArea.set(r.areaKey, list);
				}
			}
		}

		const referenceLines: TrendRefLineGeometryInput[] = [...refPointsByArea.entries()]
			.slice(0, 2)
			.map(([areaKey, pts], idx) => ({
				areaKey,
				style: idx === 0 ? "dotted" : "dotted-wide",
				// An election without a figure for the area interrupts its line, as it does the own line.
				points: ownPoints.map((own) => pts.find((p) => p.key === own.key) ?? { ...own, value: null, valueText: "" }),
			}));

		const captions: TrendYearCaption[] = sortedDates.map((date) => {
			const hit = byDate.get(date);
			if (!hit) {
				const stepYear = isoYear(date);
				const hadElection = knownDates.has(date) || (!multiStepYears.has(stepYear) && knownYears.has(stepYear));
				return {
					key: date,
					shareText: hadElection ? t.election.notReported : t.turnout.noElectionInYear,
					isAbsent: true,
					refs: [],
					changeText: "",
					changeIsWord: true,
					changeHasSrUnit: false,
				};
			}
			const refItems: TrendCaptionRefItem[] = hit.refs.map((r) => ({
				kind: "reference",
				text: `${r.areaName} ${formatPercent(r.value, locale)}`,
			}));
			return {
				key: date,
				shareText: formatPercent(hit.val, locale),
				isAbsent: false,
				refs: refItems,
				changeText: "",
				changeIsWord: true,
				changeHasSrUnit: false,
			};
		});

		if (sortedDates.length > 1 && latestEntry) {
			const latestRefs: TrendCaptionRefItem[] = [
				{ kind: "municipality", text: latestEntry.year },
				...latestEntry.refs.map((r) => ({
					kind: "reference" as const,
					text: `${r.areaName} ${formatPercent(r.value, locale)}`,
				})),
			];
			captions.push({
				key: "latest",
				shareText: formatPercent(latestEntry.val, locale),
				isAbsent: false,
				refs: latestRefs,
				changeText: "",
				changeIsWord: true,
				changeHasSrUnit: false,
			});
		}

		return {
			id: `${mode}-${s.kind}`,
			partyKey: s.kind,
			shortName: t.kindsShort[s.kind],
			fullName: t.kinds[s.kind],
			colourClass: TURNOUT_KIND_COLOUR_CLASS,
			markerShape: shapeInfo.markerShape,
			styleIndex: shapeInfo.styleIndex,
			latestPointKey: latestEntry?.date,
			captions,
			shareGeometry: {
				id: `${mode}-${s.kind}`,
				markerShape: shapeInfo.markerShape,
				ownPoints,
				referenceLines,
			},
			changeGeometry: { id: `${mode}-${s.kind}`, bars: [] },
		};
	});

	const steps: TrendElectionStep[] = sortedDates.map((date, idx) => {
		const label = dateLabels[idx] ?? isoYear(date);
		const presentSummary = panels
			.map((p) => {
				const cap = p.captions.find((c) => c.key === date);
				return cap && !cap.isAbsent ? `${p.shortName} ${cap.shareText}` : "";
			})
			.filter(Boolean)
			.join(", ");
		const summary =
			presentSummary ||
			panels
				.map((p) => {
					const cap = p.captions.find((c) => c.key === date);
					return cap && cap.shareText === t.election.notReported ? `${p.shortName} ${cap.shareText}` : "";
				})
				.filter(Boolean)
				.join(", ");
		const ann = fill(tr.announceYear, { year: label, summary });
		return { key: date, date, year: isoYear(date), label, announceShare: ann, announceChange: ann };
	});

	const defaultKey = sortedDates.length > 1 ? "latest" : (sortedDates[0] ?? "");
	if (sortedDates.length > 1) {
		const latestSummary = panels
			.map((p) => {
				const cap = p.captions.find((c) => c.key === "latest");
				return cap ? `${p.shortName} ${cap.shareText}` : "";
			})
			.filter(Boolean)
			.join(", ");
		const ann = fill(tr.announceYear, { year: t.turnout.latestStepLabel, summary: latestSummary });
		steps.push({
			key: "latest",
			date: sortedDates.at(-1) ?? "",
			year: t.turnout.latestStepLabel,
			label: t.turnout.latestStepLabel,
			announceShare: ann,
			announceChange: ann,
		});
	}

	const referenceLegendItems: TrendLegendRef[] = [...refAreasSeen.values()].slice(0, 2).map((refArea, idx) => ({
		areaKey: refArea.areaKey,
		areaName: refArea.areaName,
		style: idx === 0 ? "dotted" : "dotted-wide",
		text: fill(tr.legendReference, { area: refArea.areaName }),
	}));

	const breakReasons = collectTurnoutBreaks(activeSeries, mode, locale, termTracker);
	const breaksLeadSegments =
		breakReasons.length > 0 && termTracker ? annotateTextWithTerms(tr.breaksLead, termTracker) : undefined;

	return {
		mode,
		kind: activeSeries[0].kind,
		contest: "single",
		firstYear: isoYear(sortedDates[0]),
		lastYear: isoYear(sortedDates.at(-1) ?? sortedDates[0]),
		isFewElections: false,
		fewElectionsSentence: null,
		fewElectionReasons: [],
		findingsSentences: { led: null, snapshots: null, referenceDifferences: [] },
		countingBasis: buildCountingBasisModel({
			basis: "all",
			municipalityName: catalogue.area.name,
			locale,
		}),
		showControls: steps.length > 1,
		forceScaleMax: mode === "turnout" ? 100 : undefined,
		hasChangeView: false,
		hasAllInOneView: false,
		defaultKey,
		timeline: timelineSlots,
		steps,
		panels,
		ownLegendText: fill(tr.legendOwn, { area: catalogue.area.name }),
		hasMunicipalityLine: false,
		municipalityLegendText: null,
		referenceLegendItems,
		breaksLeadSegments,
		breakReasons,
		changeReasons: [],
		tableNote: null,
		allInOneSeries: [],
		allInOneChips: [],
		allInOneTimelineDates: [],
		table: {
			columns: [],
			hasMixedBases: false,
			hasMultipleAreas: false,
			rows: [],
			csvHref: "",
			csvFileName: "",
		},
	};
}

/**
 * Collect concise reasons for every unplotted election of a plotted kind that
 * shows "keine Angabe" / "not stated" and is NOT already covered by a middle
 * break note (e.g. leading/trailing elections without postal votes or known
 * catalogue gaps on a plotted step).
 */
export function collectMissingTurnoutElectionNotes(params: {
	readonly seriesList: readonly TurnoutSeries[];
	readonly turnoutPanels: TrendPanelsModel | null;
	readonly catalogue: Catalogue;
	readonly locale: Locale;
}): readonly string[] {
	const { seriesList, turnoutPanels, catalogue, locale } = params;
	if (!turnoutPanels) return [];
	const t = copy[locale];
	const electionBySlug = new Map(catalogue.elections.map((e) => [e.slug, e]));
	const seriesByKind = new Map(seriesList.map((s) => [s.kind, s]));

	const stepDates = turnoutPanels.timeline.map((slot) => slot.date);
	const seenYears = new Set<string>();
	const multiStepYears = new Set<string>();
	for (const d of stepDates) {
		const y = isoYear(d);
		if (seenYears.has(y)) multiStepYears.add(y);
		else seenYears.add(y);
	}

	const notes: string[] = [];
	const emitted = new Set<string>();
	const pushNote = (text: string) => {
		if (!emitted.has(text)) {
			emitted.add(text);
			notes.push(text);
		}
	};

	for (const panel of turnoutPanels.panels) {
		const kind = panel.partyKey as ElectionKind;
		const s = seriesByKind.get(kind);
		if (!s) continue;
		const drawnDates = s.points
			.filter((pt) => pt.turnout.basis === "all" && pt.turnout.turnout_percent !== null)
			.map((pt) => pt.date);
		const firstDrawn = drawnDates[0] ?? null;
		const lastDrawn = drawnDates.at(-1) ?? null;

		const pointByDate = new Map(s.points.map((pt) => [pt.date, pt]));
		const pointByYear = new Map(s.points.map((pt) => [isoYear(pt.date), pt]));

		// 1. Leading / trailing unplotted elections present in turnout.json (middle ones are in breakReasons).
		for (const pt of s.points) {
			const isDrawn = pt.turnout.basis === "all" && pt.turnout.turnout_percent !== null;
			if (isDrawn) continue;
			if (firstDrawn !== null && lastDrawn !== null && pt.date > firstDrawn && pt.date < lastDrawn) continue;
			const year = isoYear(pt.date);
			const ref = electionBySlug.get(pt.election);
			const title = ref ? ref.title[locale] : `${t.kinds[kind]} ${year}`;
			const reason =
				pt.turnout.basis === "all" && pt.break_reason
					? pt.break_reason[locale]
					: turnoutMissingReasonForBasis(pt.turnout.basis, locale);
			pushNote(reason.includes(year) ? reason : `${title}: ${reason}`);
		}

		// 2. Step captions showing "keine Angabe" / "not stated" from catalogue gaps or elections absent from turnout.json.
		for (const cap of panel.captions) {
			if (cap.key === "latest" || cap.shareText !== t.election.notReported) continue;
			const year = isoYear(cap.key);
			const matchedPoint = pointByDate.get(cap.key) ?? (!multiStepYears.has(year) ? pointByYear.get(year) : undefined);
			if (matchedPoint) continue;

			const matchingGaps = catalogue.gaps.filter(
				(g) =>
					g.kind === kind &&
					(g.from === cap.key ||
						g.to === cap.key ||
						(!multiStepYears.has(year) && (isoYear(g.from) === year || isoYear(g.to) === year))),
			);
			const preferredGap =
				matchingGaps.find((g) => g.missing === "votes" || g.missing === "everything") ?? matchingGaps[0];
			if (preferredGap) {
				const note = preferredGap.note[locale];
				pushNote(note.includes(year) ? note : `${t.kinds[kind]} ${year}: ${note}`);
				continue;
			}

			const matchedElection = catalogue.elections.find(
				(e) => e.kind === kind && (e.date === cap.key || (!multiStepYears.has(year) && isoYear(e.date) === year)),
			);
			const title = matchedElection ? matchedElection.title[locale] : `${t.kinds[kind]} ${year}`;
			pushNote(`${title}: ${t.findings.trends.turnoutMissingNotStated}`);
		}
	}

	return notes;
}
