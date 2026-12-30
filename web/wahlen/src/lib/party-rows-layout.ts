// Pure SVG/track geometry engine for PartyRows.svelte (Concept 3.1 & 3.9).
// Permitted by scripts/check-no-arithmetic.mjs solely to compute visual
// positions: shared bar scale (0-50, 0-75, or 0-100%), bar fill widths,
// municipality tick and reference-area mark positions, symmetric diverging
// change scale and bar rects, and optional desktop sparkline polyline paths.
// Never reads raw vote/share API fields or imports api/client.ts.

import { parseIsoDateUtc } from "./years-picture-layout.ts";

export type ReferenceMarkShape = "triangle" | "diamond";

export interface PartyRowGeometryInput {
	readonly id: string;
	readonly value: number | null;
	readonly municipalityValue: number | null;
	readonly referenceMarks: readonly {
		readonly areaKey: string;
		readonly shape: ReferenceMarkShape;
		readonly value: number;
	}[];
	readonly changeValue: number | null;
	readonly sparkline?: {
		readonly points: readonly { readonly date: string; readonly value: number | null; readonly joined: boolean }[];
		readonly refLines?: readonly {
			readonly areaKey: string;
			readonly points: readonly { readonly date: string; readonly value: number | null; readonly joined: boolean }[];
		}[];
	};
}

export interface PartyRowsLayoutOptions {
	readonly changeMode: "points" | "count";
	readonly timelineDates?: readonly string[];
	readonly formatBarTick?: (value: number, isLast: boolean) => string;
	readonly formatChangeTick?: (value: number) => string;
}

export interface LayoutAxisTick {
	readonly value: number;
	readonly xPct: number;
	readonly label: string;
}

export interface LayoutReferenceMark {
	readonly areaKey: string;
	readonly shape: ReferenceMarkShape;
	readonly xPct: number;
}

export interface LayoutSparkline {
	readonly segments: readonly string[];
	readonly dots: readonly { readonly x: number; readonly y: number }[];
	readonly refSegments: readonly { readonly areaKey: string; readonly segments: readonly string[] }[];
}

export interface LayoutPartyRow {
	readonly id: string;
	readonly barWidthPct: number;
	readonly hasBar: boolean;
	readonly municipalityXPct: number | null;
	readonly referenceMarks: readonly LayoutReferenceMark[];
	readonly changeDirection: "up" | "down" | "zero" | "none";
	readonly changeRectX: number;
	readonly changeRectWidth: number;
	readonly sparkline: LayoutSparkline | null;
}

export interface PartyRowsLayout {
	readonly barScaleMax: 50 | 75 | 100;
	readonly barTicks: readonly LayoutAxisTick[];
	readonly hasAnyReferenceMarks: boolean;
	readonly hasAnyChangeBars: boolean;
	readonly changeScaleMax: number;
	readonly changeTicks: readonly LayoutAxisTick[];
	readonly sparkScaleMax: 50 | 75 | 100;
	readonly rows: readonly LayoutPartyRow[];
	readonly foldedRows: readonly LayoutPartyRow[];
}

function round2(n: number): number {
	return Math.round(n * 100) / 100;
}

function round1(n: number): number {
	return Math.round(n * 10) / 10;
}

function chooseBarScaleMax(maxVal: number): 50 | 75 | 100 {
	if (maxVal <= 50) return 50;
	if (maxVal <= 75) return 75;
	return 100;
}

function chooseNiceSymmetricScale(maxAbs: number, mode: "points" | "count"): number {
	if (mode === "points") {
		if (maxAbs <= 5) return 5;
		if (maxAbs <= 10) return 10;
		if (maxAbs <= 15) return 15;
		if (maxAbs <= 20) return 20;
		if (maxAbs <= 30) return 30;
		if (maxAbs <= 50) return 50;
		return Math.min(100, Math.ceil(maxAbs / 10) * 10);
	}
	const ceiling = Math.max(maxAbs, 5);
	const mag = 10 ** Math.floor(Math.log10(ceiling));
	const norm = ceiling / mag;
	const mult = norm <= 1 ? 1 : norm <= 1.5 ? 1.5 : norm <= 2 ? 2 : norm <= 3 ? 3 : norm <= 5 ? 5 : 10;
	return Math.max(5, Math.round(mult * mag));
}

function buildBarTicks(
	scaleMax: 50 | 75 | 100,
	formatTick?: (value: number, isLast: boolean) => string,
): LayoutAxisTick[] {
	const values = scaleMax === 50 ? [0, 25, 50] : scaleMax === 75 ? [0, 25, 50, 75] : [0, 50, 100];
	const fmt = formatTick ?? ((v: number, isLast: boolean) => (isLast ? `${v} %` : `${v}`));
	return values.map((v, idx) => ({
		value: v,
		xPct: round2((v / scaleMax) * 100),
		label: fmt(v, idx === values.length - 1),
	}));
}

function buildChangeTicks(scaleMax: number, formatTick?: (value: number) => string): LayoutAxisTick[] {
	const fmt = formatTick ?? ((v: number) => (v === 0 ? "0" : v > 0 ? `+${v}` : `−${Math.abs(v)}`));
	return [
		{ value: -scaleMax, xPct: 0, label: fmt(-scaleMax) },
		{ value: 0, xPct: 50, label: fmt(0) },
		{ value: scaleMax, xPct: 100, label: fmt(scaleMax) },
	];
}

function buildSparkSegments(
	points: readonly { readonly date: string; readonly value: number | null; readonly joined: boolean }[],
	xForDate: (date: string) => number,
	yForVal: (v: number) => number,
): { segments: string[]; dots: { x: number; y: number }[] } {
	const segments: string[] = [];
	const dots: { x: number; y: number }[] = [];
	let current: string[] = [];
	for (const pt of points) {
		if (pt.value === null) {
			if (current.length >= 2) segments.push(current.join(" "));
			current = [];
			continue;
		}
		const x = xForDate(pt.date);
		const y = yForVal(pt.value);
		dots.push({ x, y });
		if (current.length === 0 || !pt.joined) {
			if (current.length >= 2) segments.push(current.join(" "));
			current = [`M ${x} ${y}`];
		} else {
			current.push(`L ${x} ${y}`);
		}
	}
	if (current.length >= 2) segments.push(current.join(" "));
	return { segments, dots };
}

/** Compute shared bar, mark, diverging change, and optional sparkline geometry for PartyRows. */
export function computePartyRowsLayout(
	visibleInput: readonly PartyRowGeometryInput[],
	foldedInput: readonly PartyRowGeometryInput[],
	options: PartyRowsLayoutOptions,
): PartyRowsLayout {
	const allRows = [...visibleInput, ...foldedInput];
	let maxBarVal = 0;
	let maxChangeAbs = 0;
	let hasAnyChangeBars = false;
	let hasAnyReferenceMarks = false;
	let maxSparkVal = 0;

	for (const row of allRows) {
		if (row.value !== null && row.value > maxBarVal) maxBarVal = row.value;
		if (row.municipalityValue !== null && row.municipalityValue > maxBarVal) maxBarVal = row.municipalityValue;
		for (const mark of row.referenceMarks) {
			hasAnyReferenceMarks = true;
			if (mark.value > maxBarVal) maxBarVal = mark.value;
		}
		if (row.changeValue !== null) {
			hasAnyChangeBars = true;
			const abs = Math.abs(row.changeValue);
			if (abs > maxChangeAbs) maxChangeAbs = abs;
		}
		if (row.sparkline) {
			for (const pt of row.sparkline.points) {
				if (pt.value !== null && pt.value > maxSparkVal) maxSparkVal = pt.value;
			}
			for (const rl of row.sparkline.refLines ?? []) {
				for (const pt of rl.points) {
					if (pt.value !== null && pt.value > maxSparkVal) maxSparkVal = pt.value;
				}
			}
		}
	}

	const sortedDates = [...new Set(options.timelineDates ?? [])].sort((a, b) => parseIsoDateUtc(a) - parseIsoDateUtc(b));
	const drawsSparklines = sortedDates.length >= 3;
	// One scale per card: a line beside the bars must read like the bars.
	const scaleMax = chooseBarScaleMax(drawsSparklines ? Math.max(maxBarVal, maxSparkVal) : maxBarVal);
	const barScaleMax = scaleMax;
	const changeScaleMax = chooseNiceSymmetricScale(maxChangeAbs, options.changeMode);
	const sparkScaleMax = scaleMax;

	const minTime = sortedDates.length > 0 ? parseIsoDateUtc(sortedDates[0]) : 0;
	const maxTime = sortedDates.length > 0 ? parseIsoDateUtc(sortedDates[sortedDates.length - 1]) : minTime;

	const xForDate = (date: string): number => {
		if (maxTime === minTime) return 50;
		const t = parseIsoDateUtc(date);
		return round1(4 + ((t - minTime) / (maxTime - minTime)) * 92);
	};
	const yForSpark = (v: number): number =>
		round1(100 - (Math.max(0, Math.min(sparkScaleMax, v)) / sparkScaleMax) * 100);

	const pctForBar = (v: number): number => round2((Math.max(0, Math.min(barScaleMax, v)) / barScaleMax) * 100);

	const layoutOne = (row: PartyRowGeometryInput): LayoutPartyRow => {
		const hasBar = row.value !== null && row.value > 0;
		const barWidthPct = hasBar && row.value !== null ? Math.max(0.4, pctForBar(row.value)) : 0;
		const municipalityXPct = row.municipalityValue !== null ? pctForBar(row.municipalityValue) : null;
		const referenceMarks: LayoutReferenceMark[] = row.referenceMarks.map((m) => ({
			areaKey: m.areaKey,
			shape: m.shape,
			xPct: pctForBar(m.value),
		}));

		let changeDirection: "up" | "down" | "zero" | "none" = "none";
		let changeRectX = 50;
		let changeRectWidth = 0;
		if (row.changeValue !== null) {
			if (row.changeValue === 0) {
				changeDirection = "zero";
				changeRectX = 48.8;
				changeRectWidth = 2.4;
			} else if (row.changeValue > 0) {
				changeDirection = "up";
				changeRectX = 50;
				changeRectWidth = round2(Math.max(1.5, Math.min(50, (row.changeValue / changeScaleMax) * 50)));
			} else {
				changeDirection = "down";
				changeRectWidth = round2(Math.max(1.5, Math.min(50, (Math.abs(row.changeValue) / changeScaleMax) * 50)));
				changeRectX = round2(50 - changeRectWidth);
			}
		}

		let sparkline: LayoutSparkline | null = null;
		if (row.sparkline && drawsSparklines) {
			const main = buildSparkSegments(row.sparkline.points, xForDate, yForSpark);
			const refSegments = (row.sparkline.refLines ?? []).map((rl) => ({
				areaKey: rl.areaKey,
				segments: buildSparkSegments(rl.points, xForDate, yForSpark).segments,
			}));
			sparkline = { segments: main.segments, dots: main.dots, refSegments };
		}

		return {
			id: row.id,
			barWidthPct,
			hasBar,
			municipalityXPct,
			referenceMarks,
			changeDirection,
			changeRectX,
			changeRectWidth,
			sparkline,
		};
	};

	return {
		barScaleMax,
		barTicks: buildBarTicks(barScaleMax, options.formatBarTick),
		hasAnyReferenceMarks,
		hasAnyChangeBars,
		changeScaleMax,
		changeTicks: buildChangeTicks(changeScaleMax, options.formatChangeTick),
		sparkScaleMax,
		rows: visibleInput.map(layoutOne),
		foldedRows: foldedInput.map(layoutOne),
	};
}
