// Pure SVG and CSS track geometry engine for TrendPanels (Concept 3.2 & 3.3).
// Permitted by scripts/check-no-arithmetic.mjs solely to compute visual
// coordinates: proportional date-to-X positions, shared Y scales (0-50/75/100%
// for shares and symmetric scale for changes), straight polyline segments that
// stop at every break, non-clipping first-value label anchors, and diverging
// change bar geometry without CSS calc() arithmetic.
// Never reads raw API figure fields (votes, share_percent, ...) or imports api/client.ts.

import { parseIsoDateUtc } from "./chart-layout.ts";
import type { MarkerShape } from "./chart-types.ts";

export const TREND_MARKER_SHAPES: readonly MarkerShape[] = [
	"circle",
	"square",
	"diamond",
	"triangle-up",
	"hollow-circle",
	"triangle-down",
	"hollow-square",
	"hollow-diamond",
];

/** Cycle deterministically through the 8 distinct marker shapes by visual series index. */
export function trendMarkerShapeAt(index: number): { readonly markerShape: MarkerShape; readonly styleIndex: number } {
	const styleIndex = ((index % TREND_MARKER_SHAPES.length) + TREND_MARKER_SHAPES.length) % TREND_MARKER_SHAPES.length;
	return { markerShape: TREND_MARKER_SHAPES[styleIndex] ?? "circle", styleIndex };
}

export interface TrendPointGeometryInput {
	readonly key: string;
	readonly date: string;
	readonly value: number | null;
	readonly valueText: string;
	readonly joined: boolean;
}

export interface TrendRefLineGeometryInput {
	readonly areaKey: string;
	readonly style: "dotted" | "dashdot";
	readonly points: readonly TrendPointGeometryInput[];
}

export interface TrendSharePanelGeometryInput {
	readonly id: string;
	readonly markerShape: MarkerShape;
	readonly ownPoints: readonly TrendPointGeometryInput[];
	readonly municipalityPoints?: readonly TrendPointGeometryInput[];
	readonly referenceLines: readonly TrendRefLineGeometryInput[];
}

export type TrendChangeStatus = "value" | "new" | "returned" | "not_stated" | "absent";

export interface TrendChangeBarGeometryInput {
	readonly key: string;
	readonly date: string;
	readonly value: number | null;
	readonly valueText: string;
	readonly status: TrendChangeStatus;
}

export interface TrendChangePanelGeometryInput {
	readonly id: string;
	readonly bars: readonly TrendChangeBarGeometryInput[];
}

export interface TrendTimelineSlotInput {
	readonly key: string;
	readonly date: string;
	readonly year: string;
}

export interface LayoutTrendPoint {
	readonly key: string;
	readonly x: number;
	readonly y: number;
}

export interface LayoutTrendLine {
	readonly segments: readonly string[];
	readonly points: readonly LayoutTrendPoint[];
}

export interface LayoutTrendFirstLabel {
	readonly text: string;
	readonly xPct: number;
	readonly topPct: number | null;
	readonly bottomPct: number | null;
	readonly align: "start" | "center" | "end";
}

export interface LayoutTrendSharePanel {
	readonly id: string;
	readonly markerShape: MarkerShape;
	readonly own: LayoutTrendLine;
	readonly municipality: LayoutTrendLine | null;
	readonly references: readonly {
		readonly areaKey: string;
		readonly style: "dotted" | "dashdot";
		readonly segments: readonly string[];
	}[];
	readonly firstLabel: LayoutTrendFirstLabel | null;
}

export interface LayoutTrendCursor {
	readonly key: string;
	readonly x: number;
	readonly xPct: number;
}

export interface LayoutTrendXTick {
	readonly label: string;
	readonly xPct: number;
}

export interface TrendShareLayout {
	readonly viewBoxWidth: number;
	readonly viewBoxHeight: number;
	readonly plotLeft: number;
	readonly plotRight: number;
	readonly plotTop: number;
	readonly plotBottom: number;
	readonly gridYs: readonly { readonly y: number; readonly isBase: boolean }[];
	readonly scaleMax: 50 | 75 | 100;
	readonly isMany: boolean;
	readonly markerR: number;
	readonly selectedRingR: number;
	readonly cursors: readonly LayoutTrendCursor[];
	readonly xTicks: readonly LayoutTrendXTick[];
	readonly panels: readonly LayoutTrendSharePanel[];
}

export interface LayoutTrendChangeBar {
	readonly key: string;
	readonly status: TrendChangeStatus;
	readonly direction: "up" | "down" | "zero" | "none";
	readonly leftPct: number;
	readonly widthPct: number;
	readonly topPct: number;
	readonly heightPct: number;
	readonly xCenterPct: number;
	readonly valueText: string;
	readonly labelTopPct: number | null;
	readonly labelBottomPct: number | null;
}

export interface LayoutTrendChangePanel {
	readonly id: string;
	readonly bars: readonly LayoutTrendChangeBar[];
}

export interface TrendChangeLayout {
	readonly scaleMax: number;
	readonly showDesktopBarLabels: boolean;
	readonly cursors: readonly { readonly key: string; readonly xPct: number }[];
	readonly xTicks: readonly LayoutTrendXTick[];
	readonly panels: readonly LayoutTrendChangePanel[];
}

const SHARE_W = 240;
const SHARE_H = 78;
const SHARE_PAD_X = 10;
const SHARE_PAD_TOP = 10;
const SHARE_PAD_BOTTOM = 7;

function round1(n: number): number {
	return Math.round(n * 10) / 10;
}

function round2(n: number): number {
	return Math.round(n * 100) / 100;
}

function chooseShareScaleMax(maxVal: number): 50 | 75 | 100 {
	if (maxVal <= 50) return 50;
	if (maxVal <= 75) return 75;
	return 100;
}

function chooseSymmetricScale(maxAbs: number): number {
	if (maxAbs <= 5) return 5;
	if (maxAbs <= 10) return 10;
	if (maxAbs <= 15) return 15;
	if (maxAbs <= 20) return 20;
	if (maxAbs <= 25) return 25;
	if (maxAbs <= 30) return 30;
	if (maxAbs <= 40) return 40;
	if (maxAbs <= 50) return 50;
	return Math.min(100, Math.ceil(maxAbs / 10) * 10);
}

function buildLineSegments(
	points: readonly TrendPointGeometryInput[],
	xForDate: (date: string) => number,
	yForValue: (v: number) => number,
): LayoutTrendLine {
	const segments: string[] = [];
	const placed: LayoutTrendPoint[] = [];
	let current: string[] = [];

	for (const pt of points) {
		if (pt.value === null) {
			if (current.length >= 2) segments.push(current.join(" "));
			current = [];
			continue;
		}
		const x = xForDate(pt.date);
		const y = yForValue(pt.value);
		placed.push({ key: pt.key, x, y });
		if (current.length === 0 || !pt.joined) {
			if (current.length >= 2) segments.push(current.join(" "));
			current = [`M ${x} ${y}`];
		} else {
			current.push(`L ${x} ${y}`);
		}
	}
	if (current.length >= 2) segments.push(current.join(" "));
	return { segments, points: placed };
}

function buildEndpointXTicks(timeline: readonly TrendTimelineSlotInput[]): LayoutTrendXTick[] {
	if (timeline.length === 0) return [];
	const first = timeline[0];
	const last = timeline[timeline.length - 1];
	if (first.year === last.year) {
		return [{ label: first.year, xPct: 0 }];
	}
	return [
		{ label: first.year, xPct: 0 },
		{ label: last.year, xPct: 100 },
	];
}

/** Compute shared-scale SVG layout for all share small-multiple panels. */
export function computeTrendShareLayout(
	panelsInput: readonly TrendSharePanelGeometryInput[],
	timeline: readonly TrendTimelineSlotInput[],
): TrendShareLayout {
	let maxVal = 0;
	for (const panel of panelsInput) {
		for (const pt of panel.ownPoints) {
			if (pt.value !== null && pt.value > maxVal) maxVal = pt.value;
		}
		for (const pt of panel.municipalityPoints ?? []) {
			if (pt.value !== null && pt.value > maxVal) maxVal = pt.value;
		}
		for (const ref of panel.referenceLines) {
			for (const pt of ref.points) {
				if (pt.value !== null && pt.value > maxVal) maxVal = pt.value;
			}
		}
	}

	const scaleMax = chooseShareScaleMax(maxVal);
	const plotLeft = SHARE_PAD_X;
	const plotRight = SHARE_W - SHARE_PAD_X;
	const plotWidth = plotRight - plotLeft;
	const plotTop = SHARE_PAD_TOP;
	const plotBottom = SHARE_H - SHARE_PAD_BOTTOM;
	const plotHeight = plotBottom - plotTop;

	const times = timeline.map((slot) => parseIsoDateUtc(slot.date));
	const minTime = times.length > 0 ? Math.min(...times) : 0;
	const maxTime = times.length > 0 ? Math.max(...times) : minTime;

	const xForDate = (date: string): number => {
		if (maxTime === minTime) return round1(plotLeft + plotWidth / 2);
		const t = parseIsoDateUtc(date);
		return round1(plotLeft + ((t - minTime) / (maxTime - minTime)) * plotWidth);
	};
	const yForValue = (v: number): number =>
		round1(plotBottom - (Math.max(0, Math.min(scaleMax, v)) / scaleMax) * plotHeight);

	const isMany = timeline.length > 10;
	const markerR = isMany ? 2.4 : 3.5;
	const selectedRingR = isMany ? 5.0 : 6.2;

	const cursors: LayoutTrendCursor[] = timeline.map((slot) => {
		const x = xForDate(slot.date);
		return { key: slot.key, x, xPct: round2((x / SHARE_W) * 100) };
	});

	const panels: LayoutTrendSharePanel[] = panelsInput.map((panel) => {
		const own = buildLineSegments(panel.ownPoints, xForDate, yForValue);
		const municipality = panel.municipalityPoints
			? buildLineSegments(panel.municipalityPoints, xForDate, yForValue)
			: null;
		const references = panel.referenceLines.map((ref) => ({
			areaKey: ref.areaKey,
			style: ref.style,
			segments: buildLineSegments(ref.points, xForDate, yForValue).segments,
		}));

		let firstLabel: LayoutTrendFirstLabel | null = null;
		const firstOwnPt = panel.ownPoints.find((pt) => pt.value !== null);
		if (firstOwnPt && firstOwnPt.value !== null && own.points.length > 0) {
			const firstPlaced = own.points[0];
			const xPct = round2((firstPlaced.x / SHARE_W) * 100);
			const align: "start" | "center" | "end" = xPct <= 18 ? "start" : xPct >= 82 ? "end" : "center";
			// Place below the first dot when the dot sits in the upper 45% of the plot so the
			// label never protrudes above .tp-plot into the reference caption (.tp-refs).
			const placeBelow = firstPlaced.y < plotTop + plotHeight * 0.45;
			const topPct = placeBelow ? round2(Math.min(62, (firstPlaced.y / SHARE_H) * 100 + 9)) : null;
			const bottomPct = placeBelow
				? null
				: round2(Math.max(14, Math.min(62, ((SHARE_H - firstPlaced.y) / SHARE_H) * 100 + 10)));
			firstLabel = {
				text: firstOwnPt.valueText,
				xPct: align === "start" ? 0 : align === "end" ? 100 : xPct,
				topPct,
				bottomPct,
				align,
			};
		}

		return {
			id: panel.id,
			markerShape: panel.markerShape,
			own,
			municipality,
			references,
			firstLabel,
		};
	});

	const midY = round1(plotTop + plotHeight / 2);
	return {
		viewBoxWidth: SHARE_W,
		viewBoxHeight: SHARE_H,
		plotLeft,
		plotRight,
		plotTop,
		plotBottom,
		gridYs: [
			{ y: plotBottom, isBase: true },
			{ y: midY, isBase: false },
			{ y: plotTop, isBase: false },
		],
		scaleMax,
		isMany,
		markerR,
		selectedRingR,
		cursors,
		xTicks: buildEndpointXTicks(timeline),
		panels,
	};
}

/** Compute shared symmetric diverging-bar layout for all change small-multiple panels. */
export function computeTrendChangeLayout(
	panelsInput: readonly TrendChangePanelGeometryInput[],
	timeline: readonly TrendTimelineSlotInput[],
): TrendChangeLayout {
	let maxAbs = 0;
	for (const panel of panelsInput) {
		for (const bar of panel.bars) {
			if (bar.status === "value" && bar.value !== null) {
				const abs = Math.abs(bar.value);
				if (abs > maxAbs) maxAbs = abs;
			}
		}
	}

	const scaleMax = chooseSymmetricScale(maxAbs);
	const showDesktopBarLabels = timeline.length <= 8;

	const times = timeline.map((slot) => parseIsoDateUtc(slot.date));
	const minTime = times.length > 0 ? Math.min(...times) : 0;
	const maxTime = times.length > 0 ? Math.max(...times) : minTime;
	const span = maxTime - minTime;

	// Compute minimum adjacent gap in normalized [0..100] space so bars never touch or overlap.
	let minGapNorm = 100;
	if (times.length > 1 && span > 0) {
		const sorted = [...times].sort((a, b) => a - b);
		for (let i = 1; i < sorted.length; i++) {
			const gap = ((sorted[i] - sorted[i - 1]) / span) * 90;
			if (gap > 0 && gap < minGapNorm) minGapNorm = gap;
		}
	}
	const barWidthPct = round2(Math.max(2.0, Math.min(8.5, minGapNorm * 0.62)));
	const halfBar = barWidthPct / 2;
	const leftBound = halfBar + 1;
	const rightBound = 99 - halfBar;
	const trackSpan = Math.max(10, rightBound - leftBound);

	const xCenterForDate = (date: string): number => {
		if (span === 0) return 50;
		const t = parseIsoDateUtc(date);
		return round2(leftBound + ((t - minTime) / span) * trackSpan);
	};

	const cursors = timeline.map((slot) => ({
		key: slot.key,
		xPct: xCenterForDate(slot.date),
	}));

	// Reserve 16% top and 16% bottom headroom when desktop bar labels are shown,
	// or 6% otherwise, so tall bars and their labels never touch the caption, x-axis, or zero line.
	const maxBarHalfPct = showDesktopBarLabels ? 33 : 42;
	const labelGapPct = 3;

	const panels: LayoutTrendChangePanel[] = panelsInput.map((panel) => ({
		id: panel.id,
		bars: panel.bars.map((bar) => {
			const xCenterPct = xCenterForDate(bar.date);
			const leftPct = round2(xCenterPct - halfBar);

			if (bar.status !== "value" || bar.value === null) {
				return {
					key: bar.key,
					status: bar.status,
					direction: "none",
					leftPct,
					widthPct: barWidthPct,
					topPct: 50,
					heightPct: 0,
					xCenterPct,
					valueText: bar.valueText,
					labelTopPct: null,
					labelBottomPct: null,
				};
			}

			if (bar.value === 0) {
				return {
					key: bar.key,
					status: "value",
					direction: "zero",
					leftPct,
					widthPct: barWidthPct,
					topPct: 49.0,
					heightPct: 2.0,
					xCenterPct,
					valueText: bar.valueText,
					labelTopPct: null,
					labelBottomPct: round2(50 + 2 + labelGapPct),
				};
			}

			const heightPct = round2(Math.max(2.0, (Math.min(scaleMax, Math.abs(bar.value)) / scaleMax) * maxBarHalfPct));
			if (bar.value > 0) {
				return {
					key: bar.key,
					status: "value",
					direction: "up",
					leftPct,
					widthPct: barWidthPct,
					topPct: round2(50 - heightPct),
					heightPct,
					xCenterPct,
					valueText: bar.valueText,
					labelTopPct: null,
					labelBottomPct: round2(50 + heightPct + labelGapPct),
				};
			}

			return {
				key: bar.key,
				status: "value",
				direction: "down",
				leftPct,
				widthPct: barWidthPct,
				topPct: 50,
				heightPct,
				xCenterPct,
				valueText: bar.valueText,
				labelTopPct: round2(50 + heightPct + labelGapPct),
				labelBottomPct: null,
			};
		}),
	}));

	return {
		scaleMax,
		showDesktopBarLabels,
		cursors,
		xTicks: buildEndpointXTicks(timeline),
		panels,
	};
}
