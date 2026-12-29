// Pure view-model shapers for Turnout (/wahlbeteiligung/, /en/turnout/) and
// Start's compact turnout rows. Reuses TrendPanelsModel so Turnout panels share
// layout, stepper, grid values, first-value rule, and styles with TrendPanels.
// Zero arithmetic: every figure, basis, break reason, and ordering comes
// straight from the validated read-API answers.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type { Basis, Catalogue, ElectionDetail, ElectionKind, TurnoutHistory, TurnoutSeries } from "./api/client.ts";
import type { MarkerShape } from "./chart-types.ts";
import { csvDataHref, serializeCsv } from "./csv.ts";
import { hasSummedValidVotes } from "./election-notes.ts";
import { formatCount, formatIsoDate, formatPercent, isoYear } from "./format.ts";
import { electionPath, isReferendumKind } from "./pages.ts";
import { TURNOUT_KIND_COLOUR_CLASS } from "./party-colours.ts";
import type { PageTermTracker } from "./terms.ts";
import { trendMarkerShapeAt } from "./trend-marker-shapes.ts";
import {
	type LayoutTurnoutSparkline,
	sortDatesChronologically,
	type TrendPointGeometryInput,
	type TurnoutSparklineRowInput,
} from "./trend-panels-layout.ts";
import type { TrendPanelsModel } from "./trend-panels-types.ts";
import {
	buildTurnoutPanelsModel,
	collectMissingTurnoutElectionNotes,
	extractReferenceTurnout,
	formatPlainDecimal,
	type RefPointInfo,
} from "./turnout-panels-builder.ts";
import { computeTurnoutSparklineLayout } from "./turnout-sparkline-layout.ts";

export interface TurnoutTableReferenceRow {
	readonly areaKey: string;
	readonly areaName: string;
	readonly turnoutPercentText: string;
	readonly withCardPercentText: string;
	readonly rawTurnoutPercent: number | null;
	readonly rawWithCardPercent: number | null;
}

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
	readonly markerShape: MarkerShape;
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
	readonly references: readonly TurnoutTableReferenceRow[];
}

export interface TurnoutViewModel {
	readonly sentences: readonly string[];
	readonly turnoutPanels: TrendPanelsModel | null;
	readonly postalPanels: TrendPanelsModel | null;
	readonly kindsWithoutOverallLabels: readonly string[];
	readonly omittedTurnoutNotes: readonly string[];
	readonly rows: readonly TurnoutTableRow[];
	readonly csvHref: string;
	readonly csvFileName: string;
}

export interface HomeTurnoutRow {
	readonly kind: ElectionKind;
	readonly label: string;
	readonly lastValueText: string;
	readonly lastYear: string;
	readonly refText: string | null;
	readonly sparkline: LayoutTurnoutSparkline;
}

export interface HomeTurnoutSummary {
	readonly headlineSentence: string | null;
	readonly earliestYear: string | null;
	readonly latestYear: string | null;
	readonly rows: readonly HomeTurnoutRow[];
	readonly referenceAreaNames: readonly string[];
	readonly ballotBoxLines: readonly string[];
	readonly omittedNotes: readonly string[];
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

/** Build the complete view model for /wahlbeteiligung/ (sentences, turnout panels, postal panels, folded table, CSV). */
export function buildTurnoutViewModel(
	turnoutHistory: TurnoutHistory,
	catalogue: Catalogue,
	locale: Locale,
	detailsBySlug?: ReadonlyMap<string, ElectionDetail>,
	termTracker?: PageTermTracker,
): TurnoutViewModel {
	const t = copy[locale];
	const electionSeries = turnoutHistory.series.filter((s) => !isReferendumKind(s.kind));
	const electionBySlug = new Map(catalogue.elections.map((e) => [e.slug, e]));

	// Assign one neutral shape per election kind across turnout panels, postal panels, and table.
	const kindShapes = new Map<ElectionKind, { readonly markerShape: MarkerShape; readonly styleIndex: number }>();
	for (const [idx, s] of electionSeries.entries()) {
		if (!kindShapes.has(s.kind)) kindShapes.set(s.kind, trendMarkerShapeAt(idx));
	}

	// Build headline sentences for the latest election of each kind.
	const sentences: string[] = [];
	const omittedKinds: { kind: ElectionKind; why: OmittedWhy }[] = [];

	for (const s of electionSeries) {
		const latestFull = [...s.points]
			.reverse()
			.find((pt) => pt.turnout.basis === "all" && pt.turnout.turnout_percent !== null);
		const latestBallotBox = [...s.points]
			.reverse()
			.find(
				(pt) =>
					(pt.turnout.basis === "ballot_box" || pt.turnout.basis === "without_postal") &&
					pt.turnout.ballot_box_percent !== null,
			);
		if (latestFull && latestFull.turnout.turnout_percent !== null) {
			const ref = electionBySlug.get(latestFull.election);
			const title = ref ? ref.title[locale] : `${t.kinds[s.kind]} ${isoYear(latestFull.date)}`;
			const pct = formatPercent(latestFull.turnout.turnout_percent, locale);
			const firstRef = extractReferenceTurnout(
				detailsBySlug?.get(latestFull.election),
				latestFull.turnout.basis,
				"turnout",
				locale,
			)[0];
			const of100 = latestFull.turnout_of_100 ?? null;
			if (of100 !== null) {
				sentences.push(
					firstRef
						? fill(t.turnout.sentenceOf100WithRef, {
								title,
								count: formatCount(of100, locale),
								percent: pct,
								area: firstRef.areaName,
								refPercent: formatPercent(firstRef.value, locale),
							})
						: fill(t.turnout.sentenceOf100, { title, count: formatCount(of100, locale), percent: pct }),
				);
			} else {
				sentences.push(
					firstRef
						? fill(t.turnout.sentencePercentWithRef, {
								title,
								percent: pct,
								area: firstRef.areaName,
								refPercent: formatPercent(firstRef.value, locale),
							})
						: fill(t.turnout.sentencePercent, { title, percent: pct }),
				);
			}
			if (
				latestBallotBox &&
				latestBallotBox.turnout.ballot_box_percent !== null &&
				latestBallotBox.date > latestFull.date
			) {
				const bbRef = electionBySlug.get(latestBallotBox.election);
				const bbTitle = bbRef ? bbRef.title[locale] : `${t.kinds[s.kind]} ${isoYear(latestBallotBox.date)}`;
				sentences.push(
					fill(t.turnout.sentenceBallotBoxOnly, {
						title: bbTitle,
						percent: formatPercent(latestBallotBox.turnout.ballot_box_percent, locale),
					}),
				);
			}
		} else {
			omittedKinds.push({ kind: s.kind, why: omittedWhy(s) });
			if (latestBallotBox && latestBallotBox.turnout.ballot_box_percent !== null) {
				const ref = electionBySlug.get(latestBallotBox.election);
				const title = ref ? ref.title[locale] : `${t.kinds[s.kind]} ${isoYear(latestBallotBox.date)}`;
				sentences.push(
					fill(t.turnout.sentenceBallotBoxOnly, {
						title,
						percent: formatPercent(latestBallotBox.turnout.ballot_box_percent, locale),
					}),
				);
			}
		}
	}

	const turnoutPanels = buildTurnoutPanelsModel({
		seriesList: electionSeries,
		mode: "turnout",
		kindShapes,
		catalogue,
		detailsBySlug,
		locale,
		termTracker,
	});
	const postalPanels = buildTurnoutPanelsModel({
		seriesList: electionSeries,
		mode: "postal",
		kindShapes,
		catalogue,
		detailsBySlug,
		locale,
		termTracker,
	});

	const pointBySlug = new Map<string, { kind: ElectionKind; point: TurnoutSeries["points"][number] }>();
	for (const s of electionSeries) {
		for (const pt of s.points) {
			pointBySlug.set(pt.election, { kind: s.kind, point: pt });
		}
	}

	const toRow = (kind: ElectionKind, pt: TurnoutSeries["points"][number]): TurnoutTableRow => {
		const ref = electionBySlug.get(pt.election);
		const detail = detailsBySlug?.get(pt.election);
		const to = pt.turnout;
		const validDerived = Boolean(detail && to.valid !== null && hasSummedValidVotes(detail));
		const shapeInfo = kindShapes.get(kind) ?? trendMarkerShapeAt(0);
		const refMap = new Map<
			string,
			{ areaKey: string; areaName: string; turnoutVal: number | null; postalVal: number | null }
		>();
		for (const r of extractReferenceTurnout(detail, to.basis, "turnout", locale)) {
			refMap.set(r.areaKey, { areaKey: r.areaKey, areaName: r.areaName, turnoutVal: r.value, postalVal: null });
		}
		for (const r of extractReferenceTurnout(detail, to.basis, "postal", locale)) {
			const existing = refMap.get(r.areaKey);
			if (existing) existing.postalVal = r.value;
			else refMap.set(r.areaKey, { areaKey: r.areaKey, areaName: r.areaName, turnoutVal: null, postalVal: r.value });
		}
		const references: TurnoutTableReferenceRow[] = [...refMap.values()].map((r) => ({
			areaKey: r.areaKey,
			areaName: r.areaName,
			turnoutPercentText: formatPercent(r.turnoutVal, locale),
			withCardPercentText: formatPercent(r.postalVal, locale),
			rawTurnoutPercent: r.turnoutVal,
			rawWithCardPercent: r.postalVal,
		}));
		return {
			slug: pt.election,
			href: ref ? electionPath(locale, ref.slug) : null,
			title: ref ? ref.title[locale] : pt.election,
			date: pt.date,
			dateLabel: formatIsoDate(pt.date, locale),
			year: isoYear(pt.date),
			kind,
			kindLabel: t.kindsShort[kind],
			colourClass: TURNOUT_KIND_COLOUR_CLASS,
			markerShape: shapeInfo.markerShape,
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
			references,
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
	const csvRows = rows.flatMap((r) => [
		[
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
		],
		...r.references.map((ref) => [
			`${r.title} (${ref.areaName})`,
			r.date,
			r.kindLabel,
			r.basisLabel,
			null,
			null,
			ref.rawTurnoutPercent,
			ref.rawWithCardPercent,
			null,
			null,
			"",
			null,
		]),
	]);

	const omittedNotesMap: Record<OmittedWhy, string> = {
		withoutPostal: t.turnout.withoutOverallNote,
		unknownBasis: t.turnout.withheldUnknownBasisNote,
		both: t.turnout.withheldMixedBasisNote,
		notStated: t.turnout.withoutTurnoutNote,
	};
	const missingElectionNotes = collectMissingTurnoutElectionNotes({
		seriesList: electionSeries,
		turnoutPanels,
		catalogue,
		locale,
	});
	const omittedTurnoutNotes = [
		...Object.entries(omittedNotesMap).flatMap(([why, note]) => {
			const labels = omittedKinds.filter((k) => k.why === why).map((k) => t.kinds[k.kind]);
			return labels.length > 0 ? [fill(note, { kinds: labels.join(", ") })] : [];
		}),
		...missingElectionNotes,
	];

	return {
		sentences,
		turnoutPanels,
		postalPanels,
		kindsWithoutOverallLabels: omittedKinds.map((k) => t.kinds[k.kind]),
		omittedTurnoutNotes,
		rows,
		csvHref: csvDataHref(serializeCsv({ headers: csvHeaders, rows: csvRows })),
		csvFileName: locale === "de" ? "wahlbeteiligung.csv" : "turnout.csv",
	};
}

/** Build the compact neutral-colour turnout rows for Start (/, Concept 3.6 & Req 4). */
export function buildHomeTurnoutSummary(
	turnoutHistory: TurnoutHistory,
	locale: Locale,
	options?: {
		readonly catalogue?: Catalogue;
		readonly detailsBySlug?: ReadonlyMap<string, ElectionDetail>;
	},
): HomeTurnoutSummary {
	const t = copy[locale];
	const catalogue = options?.catalogue;
	const detailsBySlug = options?.detailsBySlug;
	const electionSeries = turnoutHistory.series.filter((s) => !isReferendumKind(s.kind));
	const electionBySlug = new Map((catalogue?.elections ?? []).map((e) => [e.slug, e]));

	const allFullDates: string[] = [];
	const rowInputs: {
		readonly kind: ElectionKind;
		readonly lastPt: TurnoutSeries["points"][number];
		readonly refLatest: RefPointInfo | null;
		readonly sparkInput: TurnoutSparklineRowInput;
	}[] = [];
	const omittedKindLabels: string[] = [];
	const ballotBoxLines: string[] = [];
	const referenceAreaNames = new Set<string>();
	let latestOverallPt: { readonly kind: ElectionKind; readonly pt: TurnoutSeries["points"][number] } | null = null;

	for (const s of electionSeries) {
		const fullPts = s.points.filter((pt) => pt.turnout.basis === "all" && pt.turnout.turnout_percent !== null);
		const bbPt = [...s.points]
			.reverse()
			.find(
				(pt) =>
					(pt.turnout.basis === "ballot_box" || pt.turnout.basis === "without_postal") &&
					pt.turnout.ballot_box_percent !== null,
			);
		if (fullPts.length === 0) {
			omittedKindLabels.push(t.kinds[s.kind]);
			if (bbPt && bbPt.turnout.ballot_box_percent !== null) {
				ballotBoxLines.push(
					fill(t.home.turnoutBallotBoxLine, {
						kind: t.kindsShort[s.kind],
						year: isoYear(bbPt.date),
						percent: formatPercent(bbPt.turnout.ballot_box_percent, locale),
					}),
				);
			}
			continue;
		}

		const ownPoints: TrendPointGeometryInput[] = [];
		const refPoints: TrendPointGeometryInput[] = [];

		let hasReferencePoint = false;

		for (const pt of s.points) {
			const val = pt.turnout.basis === "all" ? pt.turnout.turnout_percent : null;
			let referencePoint: TrendPointGeometryInput = {
				key: pt.date,
				date: pt.date,
				value: null,
				valueText: "",
				joined: pt.joined,
			};
			ownPoints.push({
				key: pt.date,
				date: pt.date,
				value: val,
				valueText: val !== null ? formatPlainDecimal(val, locale) : "",
				joined: pt.joined,
			});
			if (val !== null) {
				allFullDates.push(pt.date);
				const firstRef = extractReferenceTurnout(
					detailsBySlug?.get(pt.election),
					pt.turnout.basis,
					"turnout",
					locale,
				)[0];
				if (firstRef) {
					referenceAreaNames.add(firstRef.areaName);
					hasReferencePoint = true;
					referencePoint = {
						...referencePoint,
						value: firstRef.value,
						valueText: formatPlainDecimal(firstRef.value, locale),
					};
				}
			}
			// An election without a figure for the area interrupts its line, as it does the own line.
			refPoints.push(referencePoint);
		}

		const lastPt = fullPts.at(-1);
		if (!lastPt) continue;
		if (bbPt && bbPt.turnout.ballot_box_percent !== null && bbPt.date > lastPt.date) {
			ballotBoxLines.push(
				fill(t.home.turnoutBallotBoxLine, {
					kind: t.kindsShort[s.kind],
					year: isoYear(bbPt.date),
					percent: formatPercent(bbPt.turnout.ballot_box_percent, locale),
				}),
			);
		}
		const refLatest =
			extractReferenceTurnout(detailsBySlug?.get(lastPt.election), lastPt.turnout.basis, "turnout", locale)[0] ?? null;
		if (!latestOverallPt || lastPt.date > latestOverallPt.pt.date) {
			latestOverallPt = { kind: s.kind, pt: lastPt };
		}

		rowInputs.push({
			kind: s.kind,
			lastPt,
			refLatest,
			sparkInput: {
				id: `home-tr-${s.kind}`,
				ownPoints,
				referencePoints: hasReferencePoint ? refPoints : undefined,
			},
		});
	}

	const sortedDates = sortDatesChronologically(allFullDates);
	const sparkLayouts = computeTurnoutSparklineLayout(
		rowInputs.map((r) => r.sparkInput),
		sortedDates,
	);
	const sparkById = new Map(sparkLayouts.map((l) => [l.id, l]));

	const rows: HomeTurnoutRow[] = rowInputs.map((item) => {
		const val = item.lastPt.turnout.turnout_percent;
		const sparkline = sparkById.get(item.sparkInput.id) ?? {
			id: item.sparkInput.id,
			viewBox: "0 0 140 34",
			gridYs: [30, 17, 4],
			ownSegments: [],
			ownPoints: [],
			refSegments: [],
			refIsolatedPoints: [],
		};
		return {
			kind: item.kind,
			label: t.kindsShort[item.kind],
			lastValueText: formatPercent(val, locale),
			lastYear: isoYear(item.lastPt.date),
			refText: item.refLatest
				? fill(t.home.turnoutRowRefValue, {
						area: item.refLatest.areaName,
						percent: formatPercent(item.refLatest.value, locale),
					})
				: null,
			sparkline,
		};
	});

	let headlineSentence: string | null = null;
	if (latestOverallPt && latestOverallPt.pt.turnout.turnout_percent !== null) {
		const ref = electionBySlug.get(latestOverallPt.pt.election);
		const title = ref ? ref.title[locale] : `${t.kinds[latestOverallPt.kind]} ${isoYear(latestOverallPt.pt.date)}`;
		const of100 = latestOverallPt.pt.turnout_of_100 ?? null;
		headlineSentence =
			of100 !== null
				? fill(t.home.turnoutSentenceLatest, { title, count: formatCount(of100, locale) })
				: fill(t.home.turnoutSentenceLatestPercent, {
						title,
						percent: formatPercent(latestOverallPt.pt.turnout.turnout_percent, locale),
					});
	}

	const omittedNotes =
		omittedKindLabels.length > 0 ? [fill(t.home.turnoutRowsOmitted, { kinds: omittedKindLabels.join(", ") })] : [];

	return {
		headlineSentence,
		earliestYear: sortedDates[0] ? isoYear(sortedDates[0]) : null,
		latestYear: sortedDates.at(-1) ? isoYear(sortedDates.at(-1) ?? sortedDates[0]) : null,
		rows,
		referenceAreaNames: [...referenceAreaNames],
		ballotBoxLines,
		omittedNotes,
	};
}
