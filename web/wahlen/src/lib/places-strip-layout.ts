// Pure SVG geometry engine for PlacesStripChart ("So verschieden haben die Orte gewählt",
// Concept 3.5 & 3.9). Computes a shared horizontal percent scale across all party
// rows, countable beeswarm dot coordinates for coinciding values, municipality
// tick positions, and larger reference-area mark positions above the strip.
// Never reads raw vote/share API fields or imports api/client.ts.

import type { ReferenceMarkShape } from "./party-rows-layout.ts";

export interface StripDotInput {
	readonly placeSlug: string;
	readonly placeName: string;
	readonly value: number;
	readonly shareText: string;
	readonly votesText: string;
	readonly hasVotes: boolean;
	readonly ariaLabel: string;
}

export interface StripReferenceMarkInput {
	readonly areaKey: string;
	readonly areaName: string;
	readonly shape: ReferenceMarkShape;
	readonly value: number;
	readonly label: string;
}

export interface StripRowInput {
	readonly id: string;
	readonly shortName: string;
	readonly fullName: string;
	readonly colourClass: string;
	readonly municipalityValue: number | null;
	readonly municipalityShareText: string | null;
	readonly referenceMarks: readonly StripReferenceMarkInput[];
	readonly lowestText: string | null;
	readonly highestText: string | null;
	readonly headerRightText: string | null;
	readonly dots: readonly StripDotInput[];
}

export interface PlacesStripLayoutOptions {
	readonly width: number;
	readonly defaultPlaceSlug?: string;
}

export interface LayoutStripDot {
	readonly placeSlug: string;
	readonly placeName: string;
	readonly value: number;
	readonly shareText: string;
	readonly cx: number;
	readonly cy: number;
	readonly isInitialTabStop: boolean;
	readonly ariaLabel: string;
}

export interface LayoutStripReferenceMark {
	readonly areaKey: string;
	readonly shape: ReferenceMarkShape;
	readonly x: number;
	readonly y: number;
	readonly points: string;
}

export interface LayoutStripRow {
	readonly id: string;
	readonly shortName: string;
	readonly fullName: string;
	readonly colourClass: string;
	readonly height: number;
	readonly centerY: number;
	readonly rangeX1: number;
	readonly rangeX2: number;
	readonly hasRange: boolean;
	readonly municipalityX: number | null;
	readonly strokeTop: number;
	readonly strokeBottom: number;
	readonly referenceMarks: readonly LayoutStripReferenceMark[];
	readonly dots: readonly LayoutStripDot[];
}

export interface LayoutStripTick {
	readonly value: number;
	readonly x: number;
	readonly xPct: number;
	readonly label: string;
}

export interface PlacesStripLayout {
	readonly width: number;
	readonly plotLeft: number;
	readonly plotRight: number;
	readonly dotR: number;
	readonly selectedR: number;
	readonly focusR: number;
	readonly xMax: number;
	readonly ticks: readonly LayoutStripTick[];
	readonly rows: readonly LayoutStripRow[];
}

function round1(n: number): number {
	return Math.round(n * 10) / 10;
}

function round2(n: number): number {
	return Math.round(n * 100) / 100;
}

function choosePercentScale(maxVal: number): { xMax: number; step: number } {
	if (maxVal <= 10) return { xMax: 10, step: 5 };
	if (maxVal <= 20) return { xMax: 20, step: 5 };
	if (maxVal <= 30) return { xMax: 30, step: 10 };
	if (maxVal <= 40) return { xMax: 40, step: 10 };
	if (maxVal <= 50) return { xMax: 50, step: 10 };
	if (maxVal <= 60) return { xMax: 60, step: 20 };
	if (maxVal <= 80) return { xMax: 80, step: 20 };
	return { xMax: 100, step: 20 };
}

function refMarkPolygon(shape: ReferenceMarkShape, x: number, y: number): string {
	if (shape === "triangle") {
		return `${round1(x - 5)},${round1(y - 7)} ${round1(x + 5)},${round1(y - 7)} ${round1(x)},${round1(y)}`;
	}
	return `${round1(x)},${round1(y - 8)} ${round1(x + 4.5)},${round1(y - 4)} ${round1(x)},${round1(y)} ${round1(x - 4.5)},${round1(y - 4)}`;
}

/** Compute shared-scale per-party dot strip geometry with countable beeswarm stacking. */
export function computePlacesStripLayout(
	rowsInput: readonly StripRowInput[],
	options: PlacesStripLayoutOptions,
): PlacesStripLayout {
	let maxVal = 0;
	let anyRefMarks = false;
	for (const row of rowsInput) {
		if (row.municipalityValue !== null && row.municipalityValue > maxVal) maxVal = row.municipalityValue;
		for (const ref of row.referenceMarks) {
			anyRefMarks = true;
			if (ref.value > maxVal) maxVal = ref.value;
		}
		for (const dot of row.dots) {
			if (dot.value > maxVal) maxVal = dot.value;
		}
	}

	const { xMax, step } = choosePercentScale(maxVal);
	const padX = 10;
	const plotLeft = padX;
	const plotRight = round1(options.width - padX);
	const plotWidth = Math.max(60, plotRight - plotLeft);
	const xForValue = (v: number): number => round1(plotLeft + (Math.max(0, Math.min(xMax, v)) / xMax) * plotWidth);

	const isNarrow = options.width <= 420;
	const dotR = isNarrow ? 5.2 : 5.6;
	const selectedR = round1(dotR * 1.45);
	const focusR = round1(dotR * 2.15);
	const minSep = dotR * 2.15;
	const slotStep = dotR * 0.62;
	const topHeadroom = anyRefMarks ? 11 : 4;
	const bottomPad = 4;
	const minHeight = isNarrow ? 54 : 58;

	const defaultSlug = options.defaultPlaceSlug ?? "";

	const rows: LayoutStripRow[] = rowsInput.map((row) => {
		const ordered = [...row.dots]
			.map((d) => ({ ...d, cx: xForValue(d.value) }))
			.sort((a, b) => a.cx - b.cx || a.placeSlug.localeCompare(b.placeSlug));

		const placed: Array<{ dot: (typeof ordered)[number]; dy: number }> = [];
		let maxAbsDy = 0;

		const fitsAt = (cx: number, dy: number): boolean => {
			for (const other of placed) {
				if (Math.hypot(cx - other.dot.cx, dy - other.dy) < minSep) return false;
			}
			return true;
		};

		for (const dot of ordered) {
			let finalDy = 0;
			if (!fitsAt(dot.cx, 0)) {
				for (let level = 1; ; level++) {
					const offset = round1(level * slotStep);
					if (fitsAt(dot.cx, -offset)) {
						finalDy = -offset;
						break;
					}
					if (fitsAt(dot.cx, offset)) {
						finalDy = offset;
						break;
					}
				}
			}
			if (Math.abs(finalDy) > maxAbsDy) maxAbsDy = Math.abs(finalDy);
			placed.push({ dot, dy: finalDy });
		}

		const halfBody = round1(Math.max(12, maxAbsDy + selectedR + 1));
		const naturalHeight = round1(topHeadroom + halfBody * 2 + bottomPad);
		const height = round1(Math.max(minHeight, naturalHeight));
		const extraY = round1((height - naturalHeight) / 2);
		const centerY = round1(topHeadroom + halfBody + extraY);
		const strokeHalf = round1(Math.max(12, maxAbsDy + dotR + 2));
		const strokeTop = round1(centerY - strokeHalf);
		const strokeBottom = round1(centerY + strokeHalf);

		let minX = Number.POSITIVE_INFINITY;
		let maxX = Number.NEGATIVE_INFINITY;
		const hasDefaultInRow = Boolean(defaultSlug && placed.some((p) => p.dot.placeSlug === defaultSlug));
		const layoutDots: LayoutStripDot[] = placed.map(({ dot, dy }, dotIdx) => {
			const cy = round1(centerY + dy);
			if (dot.cx < minX) minX = dot.cx;
			if (dot.cx > maxX) maxX = dot.cx;
			const isInitialTabStop = hasDefaultInRow ? dot.placeSlug === defaultSlug : dotIdx === 0;
			return {
				placeSlug: dot.placeSlug,
				placeName: dot.placeName,
				value: dot.value,
				shareText: dot.shareText,
				cx: dot.cx,
				cy,
				isInitialTabStop,
				ariaLabel: dot.ariaLabel,
			};
		});

		const hasRange = layoutDots.length >= 2 && maxX > minX;
		const municipalityX = row.municipalityValue !== null ? xForValue(row.municipalityValue) : null;
		const markBaseY = round1(Math.max(9, strokeTop - 1));
		const referenceMarks: LayoutStripReferenceMark[] = row.referenceMarks.map((ref) => {
			const rx = xForValue(ref.value);
			return {
				areaKey: ref.areaKey,
				shape: ref.shape,
				x: rx,
				y: markBaseY,
				points: refMarkPolygon(ref.shape, rx, markBaseY),
			};
		});

		return {
			id: row.id,
			shortName: row.shortName,
			fullName: row.fullName,
			colourClass: row.colourClass,
			height,
			centerY,
			rangeX1: hasRange ? minX : 0,
			rangeX2: hasRange ? maxX : 0,
			hasRange,
			municipalityX,
			strokeTop,
			strokeBottom,
			referenceMarks,
			dots: layoutDots,
		};
	});

	const ticks: LayoutStripTick[] = [];
	for (let v = 0; v <= xMax; v += step) {
		const isLast = v === xMax;
		ticks.push({
			value: v,
			x: xForValue(v),
			xPct: round2((v / xMax) * 100),
			label: isLast ? `${v} %` : `${v}`,
		});
	}
	if (ticks[ticks.length - 1]?.value !== xMax) {
		ticks.push({
			value: xMax,
			x: xForValue(xMax),
			xPct: 100,
			label: `${xMax} %`,
		});
	}

	return {
		width: options.width,
		plotLeft,
		plotRight,
		dotR,
		selectedR,
		focusR,
		xMax,
		ticks,
		rows,
	};
}
