// Zero-arithmetic YearsPictureModel builder for Turnout (/verlauf/wahlbeteiligung/,
// /en/history/turnout/). Feeds the exact same YearsPicture.svelte component used
// by History, Place, and Start.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type {
	Basis,
	Catalogue,
	CodeTexts,
	ElectionDetail,
	ElectionKind,
	TurnoutHistory,
	TurnoutSeries,
} from "./api/client.ts";
import type { MarkerShape } from "./chart-types.ts";
import { formatCount, formatIsoDate, formatPercent, isoYear } from "./format.ts";
import { TURNOUT_KIND_COLOUR_CLASS } from "./party-colours.ts";
import { latestReferenceAreaNames, referenceAreaPeriodNotes } from "./reference-area-periods.ts";
import { electionPath, isReferendumKind, KIND_SLUGS } from "./routes.ts";
import { joinList } from "./sentence-format.ts";
import { annotateTextWithTerms, type PageTermTracker } from "./terms.ts";
import { trendMarkerShapeAt } from "./trend-marker-shapes.ts";
import { sortDatesChronologically } from "./years-picture-layout.ts";
import type {
	YearsGapExplanation,
	YearsPictureModel,
	YearsPointInput,
	YearsReadingModel,
	YearsReadingRow,
	YearsReferenceLineInput,
	YearsSeriesModel,
	YearsSlotInput,
} from "./years-picture-types.ts";

export interface TurnoutRefPointInfo {
	readonly areaKey: string;
	readonly areaName: string;
	readonly value: number;
}

/** Extract matching reference-area turnout/postal shares for one election. */
export function extractReferenceTurnout(
	detail: ElectionDetail | undefined,
	ownBasis: Basis,
	mode: "turnout" | "postal",
	locale: Locale,
): readonly TurnoutRefPointInfo[] {
	if (!detail || ownBasis !== "all" || detail.references.length === 0) return [];
	const out: TurnoutRefPointInfo[] = [];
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

function turnoutMissingReason(basis: Basis, locale: Locale): string {
	const tr = copy[locale].findings.trends;
	if (basis === "unknown") return tr.turnoutMissingUnknown;
	if (basis === "without_postal" || basis === "ballot_box") return tr.turnoutMissingWithoutPostal;
	return tr.turnoutMissingNotStated;
}

function resolveTurnoutBreakText(
	pt: TurnoutSeries["points"][number],
	codeTexts: CodeTexts | undefined,
	locale: Locale,
): string | null {
	const direct = pt.break_reason?.[locale]?.trim();
	if (direct) return direct;
	if (pt.break_code && codeTexts) {
		const fromCode = codeTexts.line_breaks[pt.break_code]?.[locale]?.trim();
		if (fromCode) return fromCode;
	}
	return null;
}

/** Build the unified YearsPictureModel for /verlauf/wahlbeteiligung/ (0–100%). */
export function buildTurnoutYearsModel(params: {
	readonly turnoutHistory: TurnoutHistory;
	readonly kindShapes: ReadonlyMap<ElectionKind, { readonly markerShape: MarkerShape; readonly styleIndex: number }>;
	readonly omittedTurnoutNotes: readonly string[];
	readonly catalogue: Catalogue;
	readonly detailsBySlug?: ReadonlyMap<string, ElectionDetail>;
	readonly locale: Locale;
	readonly termTracker?: PageTermTracker;
}): YearsPictureModel | null {
	const { turnoutHistory, kindShapes, omittedTurnoutNotes, catalogue, detailsBySlug, locale, termTracker } = params;
	const t = copy[locale];
	const tr = t.findings.trends;
	const electionBySlug = new Map(catalogue.elections.map((e) => [e.slug, e]));

	const electionSeries = turnoutHistory.series.filter((s) => !isReferendumKind(s.kind));
	const activeSeries = electionSeries.filter((s) =>
		s.points.some((pt) => pt.turnout.basis === "all" && pt.turnout.turnout_percent !== null),
	);
	if (activeSeries.length === 0) return null;

	// Determine whether any single kind has two full-turnout points in the same calendar year.
	// Collect calendar years where any single kind held multiple full-turnout elections (e.g. a run-off).
	const collidingYears = new Set<string>();
	const fullDates: string[] = [];
	for (const s of activeSeries) {
		const seenYears = new Set<string>();
		for (const pt of s.points) {
			if (pt.turnout.basis !== "all" || pt.turnout.turnout_percent === null) continue;
			fullDates.push(pt.date);
			const y = isoYear(pt.date);
			if (seenYears.has(y)) collidingYears.add(y);
			else seenYears.add(y);
		}
	}
	const sortedFullDates = sortDatesChronologically(fullDates);
	if (sortedFullDates.length === 0) return null;

	// Group slots by calendar year; split by date only in calendar years that actually collide.
	const slotKeyForDate = (date: string): string => (collidingYears.has(isoYear(date)) ? date : isoYear(date));
	const slots: YearsSlotInput[] = [];
	const seenSlotKeys = new Set<string>();
	for (const date of sortedFullDates) {
		const key = slotKeyForDate(date);
		if (seenSlotKeys.has(key)) continue;
		seenSlotKeys.add(key);
		const year = isoYear(date);
		slots.push({
			key,
			yearToken: key,
			date,
			year,
			label: collidingYears.has(year) ? formatIsoDate(date, locale) : year,
		});
	}

	const drawnElections = [...new Set(sortedFullDates)].flatMap((date) =>
		catalogue.elections.filter((e) => e.date === date),
	);
	const refAreaNames = latestReferenceAreaNames(drawnElections, detailsBySlug, locale);
	const refAreasSeen = new Map<string, { readonly areaKey: string; readonly areaName: string }>();
	type TurnoutRowWithRef = YearsReadingRow & { readonly referenceAreaName: string | null };
	const rowsBySlot = new Map<string, TurnoutRowWithRef[]>();
	for (const sl of slots) rowsBySlot.set(sl.key, []);

	const breakAcc = new Map<string, { period: string; labels: string[]; text: string }>();
	const addBreak = (fromYear: string, toYear: string, label: string, text: string) => {
		const period = fromYear === toYear ? fromYear : fill(tr.periodRange, { from: fromYear, to: toYear });
		const k = `${period}|${text}`;
		const hit = breakAcc.get(k);
		if (hit) {
			if (!hit.labels.includes(label)) hit.labels.push(label);
		} else {
			breakAcc.set(k, { period, labels: [label], text });
		}
	};

	const series: YearsSeriesModel[] = activeSeries.map((s, idx) => {
		const shape = kindShapes.get(s.kind)?.markerShape ?? trendMarkerShapeAt(idx).markerShape;
		const kindSlug = KIND_SLUGS[s.kind][locale];
		const kindShort = t.kindsShort[s.kind];
		const kindFull = t.kinds[s.kind];

		const ownPoints: YearsPointInput[] = [];
		const refPointsByArea = new Map<string, YearsPointInput[]>();

		let prevDrawnYear: string | null = null;
		let prevPtYear: string | null = null;
		let pendingSkipped: { year: string; basis: Basis }[] = [];

		for (const pt of s.points) {
			const val = pt.turnout.basis === "all" ? pt.turnout.turnout_percent : null;
			const slotKey = slotKeyForDate(pt.date);
			const ptYear = isoYear(pt.date);
			const ptBreakText = resolveTurnoutBreakText(pt, turnoutHistory.code_texts, locale);

			if (val === null) {
				if (ptBreakText && prevPtYear !== null && pt.break_code !== "different_basis") {
					addBreak(prevPtYear, ptYear, kindShort, ptBreakText);
				}
				if (prevDrawnYear !== null) {
					pendingSkipped.push({ year: ptYear, basis: pt.turnout.basis });
				} else {
					addBreak(ptYear, ptYear, kindShort, turnoutMissingReason(pt.turnout.basis, locale));
				}
				prevPtYear = ptYear;
				ownPoints.push({ slotKey, date: pt.date, value: null, valueText: "", joined: false });
				continue;
			}

			const joined = prevDrawnYear !== null && pt.joined && pendingSkipped.length === 0;
			if (prevDrawnYear !== null && !joined) {
				if (pendingSkipped.length > 0) {
					for (const skip of pendingSkipped) {
						const reason = turnoutMissingReason(skip.basis, locale);
						addBreak(prevDrawnYear, ptYear, kindShort, reason.includes(skip.year) ? reason : `${skip.year}: ${reason}`);
					}
					if (ptBreakText && pt.break_code !== "different_basis") {
						addBreak(prevDrawnYear, ptYear, kindShort, ptBreakText);
					}
				} else if (ptBreakText) {
					addBreak(prevDrawnYear, ptYear, kindShort, ptBreakText);
				}
			} else if (prevDrawnYear === null && prevPtYear !== null && ptBreakText && pt.break_code !== "different_basis") {
				addBreak(prevPtYear, ptYear, kindShort, ptBreakText);
			}
			pendingSkipped = [];
			prevDrawnYear = ptYear;
			prevPtYear = ptYear;

			const valueText = formatPercent(val, locale);
			ownPoints.push({ slotKey, date: pt.date, value: val, valueText, joined });

			const refs = extractReferenceTurnout(detailsBySlug?.get(pt.election), pt.turnout.basis, "turnout", locale);
			const firstRef = refs[0] ?? null;
			for (const r of refs) {
				if (!refAreasSeen.has(r.areaKey)) {
					refAreasSeen.set(r.areaKey, {
						areaKey: r.areaKey,
						areaName: refAreaNames.get(r.areaKey) ?? r.areaName,
					});
				}
				const list = refPointsByArea.get(r.areaKey) ?? [];
				list.push({
					slotKey,
					date: pt.date,
					value: r.value,
					valueText: formatPercent(r.value, locale),
					joined,
				});
				refPointsByArea.set(r.areaKey, list);
			}

			const elRef = electionBySlug.get(pt.election);
			const rowTitle = elRef ? elRef.title[locale] : `${kindFull} ${isoYear(pt.date)}`;
			rowsBySlot.get(slotKey)?.push({
				id: `${pt.election}:${s.kind}`,
				label: rowTitle,
				fullName: rowTitle,
				colourClass: TURNOUT_KIND_COLOUR_CLASS,
				markerShape: shape,
				href: elRef ? electionPath(locale, elRef.slug) : null,
				shareText: valueText,
				changeText: null,
				secondaryText: formatCount(pt.turnout.voters, locale),
				referenceText: firstRef ? formatPercent(firstRef.value, locale) : null,
				referenceAlias: null,
				referenceAreaName: firstRef ? firstRef.areaName : null,
				rawShare: val,
			});
		}

		for (const skip of pendingSkipped) {
			addBreak(skip.year, skip.year, kindShort, turnoutMissingReason(skip.basis, locale));
		}

		const referenceLines: YearsReferenceLineInput[] = [...refPointsByArea.entries()]
			.slice(0, 2)
			.map(([areaKey, pts], refIdx) => {
				const areaName = refAreasSeen.get(areaKey)?.areaName ?? areaKey;
				const aligned: YearsPointInput[] = ownPoints.map(
					(own) => pts.find((p) => p.slotKey === own.slotKey) ?? { ...own, value: null, valueText: "", joined: false },
				);
				return {
					areaKey,
					areaName,
					style: refIdx === 0 ? "dotted" : "dotted-wide",
					points: aligned,
				};
			});

		return {
			id: `yp-turnout-${s.kind}`,
			key: kindSlug,
			label: kindShort,
			fullName: kindFull,
			colourClass: TURNOUT_KIND_COLOUR_CLASS,
			markerShape: shape,
			isEnded: false,
			ownPoints,
			referenceLines,
		};
	});

	const readings: YearsReadingModel[] = slots.map((slot) => {
		const rows = rowsBySlot.get(slot.key) ?? [];
		const slotRefNames = [...new Set(rows.map((r) => r.referenceAreaName).filter((n): n is string => n !== null))];
		const hasAnyRefInSlot = slotRefNames.length > 0;
		const hasMultiRefInSlot = slotRefNames.length > 1;
		const colReference = hasMultiRefInSlot ? tr.colReference : (slotRefNames[0] ?? null);
		const summaryParts = rows.map((r) => `${r.label} ${r.shareText}`);
		const ariaLabel = summaryParts.length > 0 ? `${slot.label}: ${summaryParts.join(", ")}` : slot.label;
		const normalizedRows: YearsReadingRow[] = rows.map(({ referenceAreaName, ...r }) => ({
			...r,
			referenceText: hasAnyRefInSlot ? (r.referenceText ?? "–") : null,
			referenceAlias: hasMultiRefInSlot && r.referenceText !== null ? referenceAreaName : null,
		}));
		return {
			slotKey: slot.key,
			yearToken: slot.yearToken,
			yearLabel: slot.label,
			title: slot.label,
			subtitle: t.turnout.electionsInYear,
			colOwn: t.turnout.colTurnout,
			colChange: null,
			colSecondary: t.turnout.colVoters,
			colReference,
			rows: normalizedRows,
			detailHref: null,
			detailLabel: null,
			ariaLabel,
		};
	});

	const breakExplanations: YearsGapExplanation[] = [
		...[...breakAcc.entries()].map(([key, item]) => ({
			key,
			period: item.period,
			labels: item.labels,
			isShared: item.labels.length >= activeSeries.length && activeSeries.length > 1,
			text: item.text,
			segments: termTracker ? annotateTextWithTerms(item.text, termTracker) : undefined,
		})),
		...omittedTurnoutNotes.map((note, idx) => ({
			key: `omitted-${idx}`,
			period: null,
			labels: [],
			isShared: true,
			text: note,
			segments: termTracker ? annotateTextWithTerms(note, termTracker) : undefined,
		})),
	];

	const drawnRefAreas = [...refAreasSeen.values()].slice(0, 2);
	const refNames = drawnRefAreas.map((a) => a.areaName);
	const hintAllText =
		refNames.length === 1
			? fill(tr.hintTapLineOneArea, { area: refNames[0] })
			: refNames.length > 1
				? fill(tr.hintTapLineManyAreas, { areas: joinList(refNames, locale) })
				: tr.hintTapLineOnly;

	const isSingleElection = slots.length === 1;
	const singleElectionSentence = isSingleElection
		? (readings[0]?.rows.length ?? 0) > 1
			? tr.singleYearSentence
			: tr.singleElectionSentence
		: null;
	const lastSlot = slots.at(-1);
	const defaultSlotIndex = lastSlot ? slots.indexOf(lastSlot) : 0;

	return {
		idPrefix: "yp-turnout",
		mode: "turnout",
		compact: false,
		syncHash: true,
		kind: activeSeries[0].kind,
		contest: "single",
		firstYear: slots[0]?.year ?? null,
		lastYear: lastSlot?.year ?? null,
		isSingleElection,
		singleElectionSentence,
		singleReading: isSingleElection ? (readings[0] ?? null) : null,
		chipsLegend: tr.highlightLineLegend,
		allLabel: tr.allPartiesLabel,
		allHashToken: locale === "de" ? "alle" : "all",
		plotLegend: tr.selectYearLegend,
		forceScaleMax: 100,
		slots,
		defaultSlotIndex,
		series,
		readings,
		ownLegendText: catalogue.area.name,
		municipalityLegendText: null,
		referenceLegendItems: drawnRefAreas.map((a, i) => ({
			areaKey: a.areaKey,
			areaName: a.areaName,
			style: i === 0 ? "dotted" : "dotted-wide",
		})),
		hintAllText,
		breakExplanations,
		contestNotes: referenceAreaPeriodNotes(drawnRefAreas, drawnElections, detailsBySlug, locale).map((text) => ({
			text,
		})),
		findingsLed: null,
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
