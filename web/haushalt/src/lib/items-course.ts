// Pure builder for multi-year per-item courses (individual taxes, grants,
// levies, and income-kind accounts across all released fiscal years).
// Shared between curated item-level topic pages (`steuern`, `kreisumlage`)
// and income-kind drill-down pages (`/{year}/einnahmen/steuern/`).
// Touches no filesystem or environment.

import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import { tableCsvDataHref } from "../i18n/routes.ts";
import type { ChartSlot, ShadeStep } from "./colours.ts";
import { formatEuroExact, formatEuroShort, formatOrdinal } from "./format.ts";
import { fill } from "./text.ts";

export type ItemCourseBasis = "actual" | "plan" | "planning" | "original";

export interface RawItemCourseYear {
	year: number;
	basis: ItemCourseBasis;
	isProvisional?: boolean;
	isCurrentYear?: boolean;
	/** Supplement number that dropped single accounts when `basis === "original"`. */
	droppedSupplementNumber?: number | null;
	/** Rounding precision in euros (default 1 = exact; 1000 when from preliminary-report tax overview). */
	precisionEur?: number;
}

export interface RawItemCourseSeries {
	id: string;
	itemCode: string | null;
	label: string;
	labelLang?: string;
	/** True when the winning course label was printed cut off in the plan (marked with "…"). */
	isTruncatedInPlan?: boolean;
	isOtherGroup?: boolean;
	colorSlot: ChartSlot;
	colorShade?: ShadeStep;
	/** Exact euro amount per entry in `years`, or null when not reported in that year. */
	amountsByYear: ReadonlyMap<number, number | null>;
	/**
	 * Optional original-plan euro amounts per year when the same year appears in both
	 * an `original` column and an in-force `plan` column (e.g. partial preliminary-report rows).
	 */
	originalAmountsByYear?: ReadonlyMap<number, number | null>;
}

export interface ItemsCourseYearView {
	year: number;
	basis: ItemCourseBasis;
	basisLabel: string;
	basisShort: string;
	isCurrentYear: boolean;
	precisionEur: number;
	isRounded: boolean;
	roundedShort?: string;
}

export interface ItemsCourseSparkPoint {
	fiscalYear: number;
	basis: ItemCourseBasis;
	x: number;
	y: number;
}

export interface ItemsCourseCellView {
	year: number;
	basis: ItemCourseBasis;
	amount: number | null;
	amountShort: string | null;
	amountExact: string | null;
}

export interface ItemsCourseSummaryEntry {
	year: number;
	basis: ItemCourseBasis;
	label: string;
	amountShort: string;
	amountExact: string;
	isOriginal?: boolean;
}

export interface ItemsCourseSeriesView {
	id: string;
	itemCode: string | null;
	label: string;
	labelLang?: string;
	isOtherGroup: boolean;
	colorSlot: ChartSlot;
	colorShade?: ShadeStep;
	summaryEntries: ItemsCourseSummaryEntry[];
	cells: ItemsCourseCellView[];
	sparkPaths: string[];
	sparkPoints: ItemsCourseSparkPoint[];
	sparkAlt: string;
}

export interface PreparedItemsCourse {
	show: boolean;
	heading: string;
	lead: string;
	/** Plain-language note naming any year whose single accounts were dropped by a supplement. */
	droppedYearsNote: string | null;
	/** Plain-language note explaining trailing "…" on labels cut off in the source plan (when not already shown above). */
	truncatedLabelNote: string | null;
	tableSummary: string;
	tableCaption: string;
	tableRegionLabel: string;
	colPosition: string;
	colAccount: string;
	showAccountCol: boolean;
	legendActual: string;
	legendPlan: string;
	legendPlanning: string;
	hasAnyPlan: boolean;
	hasAnyPlanning: boolean;
	years: ItemsCourseYearView[];
	items: ItemsCourseSeriesView[];
	csvHref: string;
	csvFileName: string;
	csvLabel: string;
	csvMeta: string;
}

const SPARK_W = 108;
const SPARK_H = 30;
const SPARK_PAD_X = 6;
const SPARK_PAD_Y = 5;

function csvCell(value: string | number | null | undefined): string {
	if (value === null || value === undefined) return "";
	const str = String(value);
	if (/[",\r\n]/.test(str)) {
		return `"${str.replaceAll('"', '""')}"`;
	}
	return str;
}

function buildSparkGeometry(
	years: readonly RawItemCourseYear[],
	amountsByYear: ReadonlyMap<number, number | null>,
): { paths: string[]; points: ItemsCourseSparkPoint[] } {
	// Deduplicate x-axis slots by fiscal year (preferring an in-force column when the
	// same year appears as both `original` and `plan` for a partial overview row).
	const slotByYear = new Map<number, RawItemCourseYear>();
	for (const y of years) {
		const prev = slotByYear.get(y.year);
		if (!prev || prev.basis === "original") {
			slotByYear.set(y.year, y);
		}
	}
	const uniqueYears = [...slotByYear.values()].sort((a, b) => a.year - b.year);

	// Scale y strictly from in-force amounts, while keeping every year (including
	// supplement-dropped `original` years) on the x-axis so a dropped year leaves
	// a visible gap and breaks the line in force rather than closing over it.
	const numericValues: number[] = [];
	for (const y of uniqueYears) {
		if (y.basis === "original") continue;
		const v = amountsByYear.get(y.year);
		if (v !== null && v !== undefined) numericValues.push(v);
	}
	if (numericValues.length === 0) {
		return { paths: [], points: [] };
	}
	const minVal = Math.min(...numericValues);
	const maxVal = Math.max(...numericValues);
	const span = maxVal - minVal;
	const n = uniqueYears.length;
	const innerW = SPARK_W - SPARK_PAD_X * 2;
	const innerH = SPARK_H - SPARK_PAD_Y * 2;

	const xFor = (idx: number) => Math.round((n <= 1 ? SPARK_W / 2 : SPARK_PAD_X + (idx / (n - 1)) * innerW) * 10) / 10;
	const yFor = (val: number) => {
		if (span === 0) return Math.round((SPARK_H / 2) * 10) / 10;
		const frac = (val - minVal) / span;
		return Math.round((SPARK_PAD_Y + (1 - frac) * innerH) * 10) / 10;
	};

	const points: ItemsCourseSparkPoint[] = [];
	const paths: string[] = [];
	let currentPath: string[] = [];

	for (let i = 0; i < uniqueYears.length; i++) {
		const y = uniqueYears[i];
		const val = y.basis === "original" ? null : (amountsByYear.get(y.year) ?? null);
		if (val === null) {
			if (currentPath.length >= 2) {
				paths.push(currentPath.join(" "));
			}
			currentPath = [];
			continue;
		}
		const px = xFor(i);
		const py = yFor(val);
		points.push({ fiscalYear: y.year, basis: y.basis, x: px, y: py });
		currentPath.push(currentPath.length === 0 ? `M${px},${py}` : `L${px},${py}`);
	}
	if (currentPath.length >= 2) {
		paths.push(currentPath.join(" "));
	}
	return { paths, points };
}

/**
 * Prepare a reusable multi-year per-item course view model for
 * `ItemsYearsCourse.svelte` (sparkline cards + exact multi-year table + CSV).
 */
export function prepareItemsCourseModel(params: {
	locale: Locale;
	heading: string;
	lead: string;
	tableSummary: string;
	tableCaption: string;
	tableRegionLabel: string;
	csvLabel: string;
	csvFileName: string;
	years: readonly RawItemCourseYear[];
	series: readonly RawItemCourseSeries[];
	/** Set false when the page already renders `data-truncated-label-note` above the course section. */
	includeTruncatedLabelNote?: boolean;
}): PreparedItemsCourse {
	const {
		locale,
		heading,
		lead,
		tableSummary,
		tableCaption,
		tableRegionLabel,
		csvLabel,
		csvFileName,
		years: rawYears,
		series: rawSeries,
		includeTruncatedLabelNote = true,
	} = params;
	const t = copy[locale];
	const tp = t.topics;

	const basisLabelFor = (basis: ItemCourseBasis, isProvisional?: boolean): string =>
		basis === "actual"
			? isProvisional
				? tp.itemsBasisProvisional
				: tp.itemsBasisActual
			: basis === "plan"
				? tp.itemsBasisPlan
				: basis === "original"
					? tp.itemsBasisOriginal
					: tp.itemsBasisPlanning;
	const basisShortFor = (basis: ItemCourseBasis, isProvisional?: boolean): string =>
		basis === "actual"
			? isProvisional
				? tp.itemsBasisProvisionalShort
				: tp.itemsBasisActualShort
			: basis === "plan"
				? tp.itemsBasisPlanShort
				: basis === "original"
					? tp.itemsBasisOriginalShort
					: tp.itemsBasisPlanningShort;

	const basisSortOrder = (basis: ItemCourseBasis) => (basis === "original" ? 0 : 1);
	const sortedYears = [...rawYears].sort(
		(a, b) => a.year - b.year || basisSortOrder(a.basis) - basisSortOrder(b.basis),
	);
	const yearProvisionalByYear = new Map<number, boolean>();
	for (const y of sortedYears) {
		if (y.basis === "actual") yearProvisionalByYear.set(y.year, y.isProvisional === true);
	}
	const years: ItemsCourseYearView[] = sortedYears.map((y) => {
		const precisionEur = y.precisionEur ?? 1;
		const isRounded = precisionEur > 1;
		return {
			year: y.year,
			basis: y.basis,
			basisLabel: basisLabelFor(y.basis, y.isProvisional),
			basisShort: basisShortFor(y.basis, y.isProvisional),
			isCurrentYear: y.isCurrentYear === true,
			precisionEur,
			isRounded,
			...(isRounded ? { roundedShort: tp.itemsCourseRoundedShort } : {}),
		};
	});

	const inForceYearSet = new Set(sortedYears.filter((y) => y.basis !== "original").map((y) => y.year));
	const droppedYearNotes = sortedYears
		.filter((y) => y.basis === "original")
		.map((y) =>
			fill(inForceYearSet.has(y.year) ? tp.itemsPartialDroppedYearNote : tp.itemsDroppedYearNote, {
				year: y.year,
				ordinal: formatOrdinal(y.droppedSupplementNumber ?? 1, locale),
			}),
		);
	const droppedYearsNote = droppedYearNotes.length > 0 ? droppedYearNotes.join(" ") : null;

	const hasAnyPlan = years.some((y) => y.basis === "plan");
	const hasAnyPlanning = years.some((y) => y.basis === "planning");
	const showAccountCol = rawSeries.some((s) => Boolean(s.itemCode));

	const amountForCol = (s: RawItemCourseSeries, y: ItemsCourseYearView): number | null => {
		if (y.basis === "original" && s.originalAmountsByYear) {
			return s.originalAmountsByYear.get(y.year) ?? null;
		}
		return s.amountsByYear.get(y.year) ?? null;
	};

	const activeSeries = rawSeries.filter((s) => years.some((y) => amountForCol(s, y) != null));
	const truncatedLabelNote =
		includeTruncatedLabelNote && activeSeries.some((s) => s.isTruncatedInPlan === true)
			? t.accountsItems.truncatedInPlanNote
			: null;

	const items: ItemsCourseSeriesView[] = activeSeries.map((s) => {
		const cells: ItemsCourseCellView[] = years.map((y) => {
			const raw = amountForCol(s, y);
			return {
				year: y.year,
				basis: y.basis,
				amount: raw,
				amountShort: raw !== null ? formatEuroShort(raw, locale) : null,
				amountExact: raw !== null ? formatEuroExact(raw, locale) : null,
			};
		});

		// Build concise plain-language highlights per item: earliest reported, newest actual,
		// newest exact plan (so a pre-supplement exact plan point like 2025 stays visible beside
		// a rounded preliminary-report supplement year), newest plan (in force), plus any
		// supplement-dropped original year clearly marked as original.
		const yearRoundedByYear = new Map<number, boolean>();
		for (const y of years) {
			if (y.basis !== "original") yearRoundedByYear.set(y.year, y.isRounded);
		}
		const reportedInForceCells = cells.filter(
			(c) => c.basis !== "original" && c.amount !== null && c.amountShort !== null && c.amountExact !== null,
		);
		const reportedOriginalCells = cells.filter(
			(c) => c.basis === "original" && c.amount !== null && c.amountShort !== null && c.amountExact !== null,
		);
		const earliest = reportedInForceCells[0] ?? null;
		const latestActual = [...reportedInForceCells].reverse().find((c) => c.basis === "actual") ?? null;
		const latestExactPlan =
			[...reportedInForceCells].reverse().find((c) => c.basis === "plan" && !yearRoundedByYear.get(c.year)) ?? null;
		const latestPlan = [...reportedInForceCells].reverse().find((c) => c.basis === "plan") ?? null;
		const latestAny = reportedInForceCells[reportedInForceCells.length - 1] ?? null;

		const pickedYears = new Set<number>();
		const summaryEntries: ItemsCourseSummaryEntry[] = [];
		const pushCell = (cell: ItemsCourseCellView | null) => {
			if (!cell || pickedYears.has(cell.year) || !cell.amountShort || !cell.amountExact) return;
			pickedYears.add(cell.year);
			summaryEntries.push({
				year: cell.year,
				basis: cell.basis,
				label: `${cell.year} (${basisLabelFor(cell.basis, yearProvisionalByYear.get(cell.year))})`,
				amountShort: cell.amountShort,
				amountExact: cell.amountExact,
				...(cell.basis === "original" ? { isOriginal: true } : {}),
			});
		};
		pushCell(earliest);
		pushCell(latestActual);
		pushCell(latestExactPlan);
		pushCell(latestPlan);
		if (summaryEntries.length < 2 && latestAny) {
			pushCell(latestAny);
		}
		for (const origCell of reportedOriginalCells) {
			pushCell(origCell);
		}
		summaryEntries.sort((a, b) => a.year - b.year);

		const spark = buildSparkGeometry(sortedYears, s.amountsByYear);
		// Keep the line-in-force alt text strictly to in-force years, naming any
		// supplement-dropped original year in a separate trailing sentence.
		const inForcePointTexts = cells
			.filter((c) => c.basis !== "original")
			.map((c) => {
				if (c.amountShort === null) {
					return fill(tp.itemsPointMissing, { year: c.year });
				}
				const tpl =
					c.basis === "actual" ? tp.itemsPointActual : c.basis === "plan" ? tp.itemsPointPlan : tp.itemsPointPlanning;
				return fill(tpl, { year: c.year, amount: c.amountShort });
			});
		const originalPointTexts = cells
			.filter((c) => c.basis === "original" && c.amountShort !== null)
			.map((c) => fill(tp.itemsPointOriginal, { year: c.year, amount: c.amountShort ?? "" }));
		const baseAlt = fill(tp.itemsSparkAlt, { label: s.label, points: inForcePointTexts.join(", ") });
		const sparkAlt =
			originalPointTexts.length > 0
				? `${baseAlt} ${fill(tp.itemsSparkAltOriginalSuffix, { points: originalPointTexts.join(", ") })}`
				: baseAlt;

		return {
			id: s.id,
			itemCode: s.itemCode,
			label: s.label,
			labelLang: s.labelLang,
			isOtherGroup: s.isOtherGroup === true,
			colorSlot: s.colorSlot,
			colorShade: s.colorShade,
			summaryEntries,
			cells,
			sparkPaths: spark.paths,
			sparkPoints: spark.points,
			sparkAlt,
		};
	});

	const distinctYearCount = new Set(years.map((y) => y.year)).size;
	const show = distinctYearCount >= 2 && items.length >= 1;

	const roundedYears = years.filter((y) => y.isRounded);
	const roundingSuffix =
		roundedYears.length > 0
			? fill(tp.itemsCourseRoundedCaptionSuffix, {
					years: roundedYears.map((y) => String(y.year)).join(", "),
					precision: formatEuroExact(roundedYears[0].precisionEur, locale),
				})
			: "";
	const effectiveCaption = roundingSuffix ? `${tableCaption}${roundingSuffix}` : tableCaption;
	const effectiveCsvMeta = roundingSuffix ? `${t.compare.csvMeta}${roundingSuffix}` : t.compare.csvMeta;

	const csvHeader = [
		tp.itemsColPosition,
		...(showAccountCol ? [tp.itemsColAccount] : []),
		...years.map((y) =>
			y.isRounded
				? `${y.year} (${y.basisLabel}, EUR, ${tp.itemsCourseRoundedShort} ${formatEuroExact(y.precisionEur, locale)})`
				: `${y.year} (${y.basisLabel}, EUR)`,
		),
	];
	const csvLines = [
		csvHeader.map(csvCell).join(","),
		...items.map((item) =>
			[
				item.label,
				...(showAccountCol ? [item.itemCode ?? ""] : []),
				...item.cells.map((c) => (c.amount === null ? "" : c.amount)),
			]
				.map(csvCell)
				.join(","),
		),
	];
	const csvText = `\uFEFF${csvLines.join("\n")}\n`;

	const actualRawYears = sortedYears.filter((y) => y.basis === "actual");
	const hasAnyProvisional = actualRawYears.some((y) => y.isProvisional === true);
	const hasAnyConfirmed = actualRawYears.some((y) => y.isProvisional !== true);
	const legendActual =
		hasAnyProvisional && hasAnyConfirmed
			? t.chartTextures.actualMixed
			: hasAnyProvisional
				? t.chartTextures.provisional
				: t.chartTextures.actual;

	return {
		show,
		heading,
		lead,
		droppedYearsNote,
		truncatedLabelNote,
		tableSummary,
		tableCaption: effectiveCaption,
		tableRegionLabel,
		colPosition: tp.itemsColPosition,
		colAccount: tp.itemsColAccount,
		showAccountCol,
		legendActual,
		legendPlan: t.chartTextures.plan,
		legendPlanning: t.chartTextures.planning,
		hasAnyPlan,
		hasAnyPlanning,
		years,
		items,
		csvHref: tableCsvDataHref(csvText),
		csvFileName,
		csvLabel,
		csvMeta: effectiveCsvMeta,
	};
}
