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
	readonly style: "dotted" | "dotted-wide";
	readonly points: readonly TrendPointGeometryInput[];
}

export interface TrendSharePanelGeometryInput {
	readonly id: string;
	readonly markerShape: MarkerShape;
	readonly ownPoints: readonly TrendPointGeometryInput[];
	readonly municipalityPoints?: readonly TrendPointGeometryInput[];
	readonly referenceLines: readonly TrendRefLineGeometryInput[];
}

export type TrendChangeStatus = "value" | "new" | "returned" | "not_stated" | "first" | "absent";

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
	readonly isolatedPoints: readonly LayoutTrendPoint[];
	readonly segmentCoords: readonly (readonly [number, number, number, number])[];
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
		readonly style: "dotted" | "dotted-wide";
		readonly segments: readonly string[];
		readonly isolatedPoints: readonly LayoutTrendPoint[];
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
	readonly gridYs: readonly { readonly value: number; readonly y: number; readonly isBase: boolean }[];
	readonly scaleMax: number;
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

// Tall plot viewBox (240 x 178, aspect ~0.742) guarantees >= 88 px height on
// phones (320/390 px) and >= 150 px from 768 px on across Start, History, and Place.
const SHARE_W = 240;
const SHARE_H = 178;
const SHARE_PAD_X = 10;
const SHARE_PAD_TOP = 14;
const SHARE_PAD_BOTTOM = 12;

function round1(n: number): number {
	return Math.round(n * 10) / 10;
}

function round2(n: number): number {
	return Math.round(n * 100) / 100;
}

/** Next full ten above the largest drawn value, never below 20 and capped at 100. */
function chooseShareScaleMax(maxVal: number): number {
	if (maxVal <= 20) return 20;
	return Math.min(100, Math.ceil(maxVal / 10) * 10);
}

/** Liang-Barsky exact intersection test between line segment (x1,y1)-(x2,y2) and box. */
function segmentIntersectsBox(
	x1: number,
	y1: number,
	x2: number,
	y2: number,
	left: number,
	top: number,
	right: number,
	bottom: number,
): boolean {
	if (Math.max(x1, x2) < left || Math.min(x1, x2) > right || Math.max(y1, y2) < top || Math.min(y1, y2) > bottom) {
		return false;
	}
	let t0 = 0;
	let t1 = 1;
	const dx = x2 - x1;
	const dy = y2 - y1;
	const edges: readonly (readonly [number, number])[] = [
		[-dx, x1 - left],
		[dx, right - x1],
		[-dy, y1 - top],
		[dy, bottom - y1],
	];
	for (const [p, q] of edges) {
		if (Math.abs(p) < 1e-9) {
			if (q < 0) return false;
		} else {
			const r = q / p;
			if (p < 0) {
				if (r > t1) return false;
				if (r > t0) t0 = r;
			} else {
				if (r < t0) return false;
				if (r < t1) t1 = r;
			}
		}
	}
	return t0 <= t1;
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
	const segmentCoords: [number, number, number, number][] = [];
	const inSegment = new Set<string>();
	let current: string[] = [];
	let prevPoint: LayoutTrendPoint | null = null;

	for (const pt of points) {
		if (pt.value === null) {
			if (current.length >= 2) segments.push(current.join(" "));
			current = [];
			prevPoint = null;
			continue;
		}
		const x = xForDate(pt.date);
		const y = yForValue(pt.value);
		const curPoint: LayoutTrendPoint = { key: pt.key, x, y };
		placed.push(curPoint);
		if (current.length === 0 || !pt.joined) {
			if (current.length >= 2) segments.push(current.join(" "));
			current = [`M ${x} ${y}`];
		} else {
			current.push(`L ${x} ${y}`);
			if (prevPoint) {
				segmentCoords.push([prevPoint.x, prevPoint.y, x, y]);
				inSegment.add(prevPoint.key);
				inSegment.add(curPoint.key);
			}
		}
		prevPoint = curPoint;
	}
	if (current.length >= 2) segments.push(current.join(" "));
	const isolatedPoints = placed.filter((pt) => !inSegment.has(pt.key));
	return { segments, points: placed, isolatedPoints, segmentCoords };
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
		const builtRefs = panel.referenceLines.map((ref) => ({
			areaKey: ref.areaKey,
			style: ref.style,
			line: buildLineSegments(ref.points, xForDate, yForValue),
		}));
		const references = builtRefs.map((ref) => ({
			areaKey: ref.areaKey,
			style: ref.style,
			segments: ref.line.segments,
			isolatedPoints: ref.line.isolatedPoints,
		}));

		// Decision 8: place first-value label above or below only where its worst-case
		// box (390 px and wider) stays clear of every point, own line, municipality line,
		// reference line, and plot edges; otherwise omit the label.
		let firstLabel: LayoutTrendFirstLabel | null = null;
		const firstOwnPt = panel.ownPoints.find((pt) => pt.value !== null);
		if (firstOwnPt && firstOwnPt.value !== null && own.points.length > 0) {
			const firstPlaced = own.points[0];
			const xPct = round2((firstPlaced.x / SHARE_W) * 100);
			const align: "start" | "center" | "end" = xPct <= 18 ? "start" : xPct >= 82 ? "end" : "center";
			// Conservative SVG dimensions covering >= 360 px viewports (so 390..1280 px boxes are strict subsets).
			const minScale = 0.6;
			const wSvg = (firstOwnPt.valueText.length * 7.2 + 5) / minScale;
			const hSvg = 13.5 / minScale;
			const bx1 = align === "start" ? 0 : align === "end" ? SHARE_W - wSvg : Math.max(0, firstPlaced.x - wSvg / 2);
			const bx2 = align === "start" ? wSvg : align === "end" ? SHARE_W : Math.min(SHARE_W, firstPlaced.x + wSvg / 2);

			const allPoints: { x: number; y: number; r: number }[] = [
				...own.points.map((pt, idx) => ({
					x: pt.x,
					y: pt.y,
					r: idx === own.points.length - 1 ? selectedRingR : markerR,
				})),
				...(municipality?.points.map((pt) => ({ x: pt.x, y: pt.y, r: isMany ? 1.8 : 2.3 })) ?? []),
				...builtRefs.flatMap((ref) => ref.line.points.map((pt) => ({ x: pt.x, y: pt.y, r: 2.2 }))),
			];
			const allSegments: (readonly [number, number, number, number])[] = [
				...own.segmentCoords,
				...(municipality?.segmentCoords ?? []),
				...builtRefs.flatMap((ref) => ref.line.segmentCoords),
			];

			const isBoxClear = (by1: number, by2: number): boolean => {
				if (by1 < 2 || by2 > SHARE_H - 2) return false;
				for (const pt of allPoints) {
					const pad = pt.r + 3.2;
					if (pt.x >= bx1 - pad && pt.x <= bx2 + pad && pt.y >= by1 - pad && pt.y <= by2 + pad) return false;
				}
				const segPad = 3.5;
				for (const [x1, y1, x2, y2] of allSegments) {
					if (segmentIntersectsBox(x1, y1, x2, y2, bx1 - segPad, by1 - segPad, bx2 + segPad, by2 + segPad)) {
						return false;
					}
				}
				return true;
			};

			const candidates: readonly { readonly placeBelow: boolean; readonly gap: number }[] = [
				{ placeBelow: false, gap: 9 },
				{ placeBelow: true, gap: 9 },
				{ placeBelow: false, gap: 14 },
				{ placeBelow: true, gap: 14 },
				{ placeBelow: false, gap: 19 },
				{ placeBelow: true, gap: 19 },
				{ placeBelow: false, gap: 24 },
				{ placeBelow: true, gap: 24 },
			];
			for (const cand of candidates) {
				const by1 = cand.placeBelow ? firstPlaced.y + cand.gap : firstPlaced.y - cand.gap - hSvg;
				const by2 = cand.placeBelow ? firstPlaced.y + cand.gap + hSvg : firstPlaced.y - cand.gap;
				if (!isBoxClear(by1, by2)) continue;
				firstLabel = {
					text: firstOwnPt.valueText,
					xPct: align === "start" ? 0 : align === "end" ? 100 : xPct,
					topPct: cand.placeBelow ? round2((by1 / SHARE_H) * 100) : null,
					bottomPct: cand.placeBelow ? null : round2(((SHARE_H - by2) / SHARE_H) * 100),
					align,
				};
				break;
			}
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
			{ value: 0, y: plotBottom, isBase: true },
			{ value: scaleMax / 2, y: midY, isBase: false },
			{ value: scaleMax, y: plotTop, isBase: false },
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
