// Pure SVG geometry engine for TrendPanels (Concept 3.2).
// Permitted by scripts/check-no-arithmetic.mjs solely to compute visual
// coordinates: proportional date-to-X positions, shared Y scales (next full
// ten >= 20), straight polyline segments that stop at every break, non-clipping
// first-value and grid-value label anchors, and deterministic party marker shapes.
// Never reads raw API figure fields (votes, share_percent, ...) or imports api/client.ts.

import { parseIsoDateUtc } from "./chart-layout.ts";
import type { MarkerShape } from "./chart-types.ts";
import { buildEndpointXTicks, type LayoutTrendXTick, type TrendTimelineSlotInput } from "./trend-change-layout.ts";

export {
	buildEndpointXTicks,
	computeTrendChangeLayout,
	type LayoutTrendChangeBar,
	type LayoutTrendChangeGridLabel,
	type LayoutTrendChangeGridLine,
	type LayoutTrendChangePanel,
	type LayoutTrendXTick,
	type TrendChangeBarGeometryInput,
	type TrendChangeLayout,
	type TrendChangePanelGeometryInput,
	type TrendChangeStatus,
	type TrendTimelineSlotInput,
} from "./trend-change-layout.ts";

export { assignStablePartyMarkers, TREND_MARKER_SHAPES, trendMarkerShapeAt } from "./trend-marker-shapes.ts";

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

export interface LayoutTrendGridLabel {
	readonly value: number;
	readonly text: string;
	readonly side: "left" | "center" | "right";
	readonly xPct: number;
	readonly topPct: number | null;
	readonly bottomPct: number | null;
	readonly desktopOnly: boolean;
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
	readonly gridLabels: readonly LayoutTrendGridLabel[];
}

export interface LayoutTrendCursor {
	readonly key: string;
	readonly x: number;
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

export interface TrendShareLayoutOptions {
	readonly percentSuffix?: string;
	readonly forceScaleMax?: number;
}

export interface TurnoutSparklineRowInput {
	readonly id: string;
	readonly ownPoints: readonly TrendPointGeometryInput[];
	readonly referencePoints?: readonly TrendPointGeometryInput[];
}

export interface LayoutTurnoutSparkline {
	readonly id: string;
	readonly viewBox: string;
	readonly gridYs: readonly number[];
	readonly ownSegments: readonly string[];
	readonly ownPoints: readonly LayoutTrendPoint[];
	readonly refSegments: readonly string[];
	readonly refIsolatedPoints: readonly LayoutTrendPoint[];
}

/** Order ISO dates chronologically for visual X-axis placement (zero arithmetic in callers). */
export function sortDatesChronologically(dates: readonly string[]): string[] {
	return [...new Set(dates)].sort((a, b) => parseIsoDateUtc(a) - parseIsoDateUtc(b));
}

// Tall plot viewBox (240 x 178, aspect ~0.742) guarantees >= 88 px height on
// phones (320/390 px) and >= 150 px from 768 px on across Start, History, and Place.
const SHARE_W = 240;
const SHARE_H = 178;
const SHARE_PAD_X = 10;
const SHARE_PAD_TOP = 14;
/** How far the top grid value may stand above the plot box (its CSS margin). */
const GRID_TOP_OVERHANG = -10;
const SHARE_PAD_BOTTOM = 12;

type SvgBox = readonly [number, number, number, number];

function round1(n: number): number {
	return Math.round(n * 10) / 10;
}

function round2(n: number): number {
	return Math.round(n * 100) / 100;
}

function boxesOverlap(a: SvgBox, b: SvgBox): boolean {
	return a[0] < b[2] && a[2] > b[0] && a[1] < b[3] && a[3] > b[1];
}

function distBoxToPoint(box: SvgBox, px: number, py: number): number {
	const dx = px < box[0] ? box[0] - px : px > box[2] ? px - box[2] : 0;
	const dy = py < box[1] ? box[1] - py : py > box[3] ? py - box[3] : 0;
	return Math.hypot(dx, dy);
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

/** Compute shared-scale SVG layout for all share small-multiple panels. */
export function computeTrendShareLayout(
	panelsInput: readonly TrendSharePanelGeometryInput[],
	timeline: readonly TrendTimelineSlotInput[],
	options?: TrendShareLayoutOptions,
): TrendShareLayout {
	const percentSuffix = options?.percentSuffix ?? "\u00A0%";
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

	const scaleMax = options?.forceScaleMax ?? chooseShareScaleMax(maxVal);
	const plotLeft = SHARE_PAD_X;
	const plotRight = SHARE_W - SHARE_PAD_X;
	const plotWidth = plotRight - plotLeft;
	const plotTop = SHARE_PAD_TOP;
	const plotBottom = SHARE_H - SHARE_PAD_BOTTOM;
	const plotHeight = plotBottom - plotTop;
	const midY = round1(plotTop + plotHeight / 2);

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

	const phoneScale = 0.6;
	const desktopScale = 1.0;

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

		const allPoints: { x: number; y: number; r: number }[] = [
			...own.points.map((pt) => ({ x: pt.x, y: pt.y, r: selectedRingR })),
			...(municipality?.points.map((pt) => ({ x: pt.x, y: pt.y, r: isMany ? 1.8 : 2.3 })) ?? []),
			...builtRefs.flatMap((ref) => ref.line.points.map((pt) => ({ x: pt.x, y: pt.y, r: 2.2 }))),
		];
		const allSegments: (readonly [number, number, number, number])[] = [
			...own.segmentCoords,
			...(municipality?.segmentCoords ?? []),
			...builtRefs.flatMap((ref) => ref.line.segmentCoords),
		];

		const isBoxClearOfGeometry = (box: SvgBox, minTop = 2): boolean => {
			const [bx1, by1, bx2, by2] = box;
			if (bx1 < 0 || bx2 > SHARE_W || by1 < minTop || by2 > SHARE_H - 2) return false;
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

		// Decisions 8 & 2/#10: place first-value label only where clear of all geometry AND
		// strictly nearer to own first point than to any reference/municipality first point.
		let firstLabel: LayoutTrendFirstLabel | null = null;
		let firstBoxPhone: SvgBox | null = null;
		let firstBoxDesktop: SvgBox | null = null;
		const firstOwnPt = panel.ownPoints.find((pt) => pt.value !== null);
		if (firstOwnPt && firstOwnPt.value !== null && own.points.length > 0) {
			const firstPlaced = own.points[0];
			const xPct = round2((firstPlaced.x / SHARE_W) * 100);
			const align: "start" | "center" | "end" = xPct <= 18 ? "start" : xPct >= 82 ? "end" : "center";

			const otherStartPoints: LayoutTrendPoint[] = [];
			if (municipality && municipality.points.length > 0) {
				otherStartPoints.push(municipality.points[0]);
				for (const pt of municipality.points) {
					if (pt !== municipality.points[0] && Math.abs(pt.x - firstPlaced.x) <= 18) otherStartPoints.push(pt);
				}
			}
			for (const ref of builtRefs) {
				if (ref.line.points.length > 0) {
					otherStartPoints.push(ref.line.points[0]);
					for (const pt of ref.line.points) {
						if (pt !== ref.line.points[0] && Math.abs(pt.x - firstPlaced.x) <= 18) otherStartPoints.push(pt);
					}
				}
			}

			const makeFirstBox = (placeBelow: boolean, gap: number, scale: number): SvgBox => {
				const w = (firstOwnPt.valueText.length * 7.2 + 5) / scale;
				const h = 13.5 / scale;
				const bx1 = align === "start" ? 0 : align === "end" ? SHARE_W - w : Math.max(0, firstPlaced.x - w / 2);
				const bx2 = align === "start" ? w : align === "end" ? SHARE_W : Math.min(SHARE_W, firstPlaced.x + w / 2);
				const by1 = placeBelow ? firstPlaced.y + gap : firstPlaced.y - gap - h;
				const by2 = placeBelow ? firstPlaced.y + gap + h : firstPlaced.y - gap;
				return [bx1, by1, bx2, by2];
			};

			const isNearerToOwn = (box: SvgBox): boolean => {
				const ownDist = distBoxToPoint(box, firstPlaced.x, firstPlaced.y);
				for (const other of otherStartPoints) {
					if (distBoxToPoint(box, other.x, other.y) <= ownDist + 1.5) return false;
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
				const pBox = makeFirstBox(cand.placeBelow, cand.gap, phoneScale);
				const dBox = makeFirstBox(cand.placeBelow, cand.gap, desktopScale);
				if (!isBoxClearOfGeometry(pBox) || !isNearerToOwn(pBox) || !isNearerToOwn(dBox)) continue;
				firstLabel = {
					text: firstOwnPt.valueText,
					xPct: align === "start" ? 0 : align === "end" ? 100 : xPct,
					topPct: cand.placeBelow ? round2((pBox[1] / SHARE_H) * 100) : null,
					bottomPct: cand.placeBelow ? null : round2(((SHARE_H - pBox[3]) / SHARE_H) * 100),
					align,
				};
				firstBoxPhone = pBox;
				firstBoxDesktop = dBox;
				break;
			}
		}

		// Decisions 2/#9: place top and middle grid values cleanly without touching lines,
		// markers, or firstLabel; if phone panel has no room for middle, mark desktopOnly.
		const gridLabels: LayoutTrendGridLabel[] = [];
		const placedGridPhone: SvgBox[] = firstBoxPhone ? [firstBoxPhone] : [];
		const placedGridDesktop: SvgBox[] = firstBoxDesktop ? [firstBoxDesktop] : [];

		const makeGridBox = (
			side: "left" | "center" | "right",
			xPct: number,
			anchorY: number,
			belowLine: boolean,
			text: string,
			scale: number,
		): SvgBox => {
			const w = (text.length * 7.0 + 5) / scale;
			const h = 13.0 / scale;
			const anchorX = (xPct / 100) * SHARE_W;
			const bx1 = side === "left" ? anchorX : side === "right" ? anchorX - w : anchorX - w / 2;
			const bx2 = side === "left" ? anchorX + w : side === "right" ? anchorX : anchorX + w / 2;
			const by1 = belowLine ? anchorY + 2 : anchorY - 2 - h;
			const by2 = belowLine ? anchorY + 2 + h : anchorY - 2;
			return [bx1, by1, bx2, by2];
		};

		const rightGridXPct = round2(((plotRight - 4) / SHARE_W) * 100);
		const gridSpecs: readonly {
			readonly value: number;
			readonly text: string;
			readonly anchorY: number;
			readonly candidates: readonly {
				readonly side: "left" | "center" | "right";
				readonly xPct: number;
				readonly belowLine: boolean;
			}[];
		}[] = [
			{
				value: scaleMax,
				text: `${scaleMax}${percentSuffix}`,
				anchorY: plotTop,
				candidates: [
					{ side: "right", xPct: rightGridXPct, belowLine: true },
					{ side: "left", xPct: 0, belowLine: true },
					{ side: "center", xPct: 50, belowLine: true },
					// A series right under the scale maximum blocks every place below the
					// line; above it only the margin of the plot is used.
					{ side: "right", xPct: rightGridXPct, belowLine: false },
					{ side: "left", xPct: 0, belowLine: false },
					{ side: "center", xPct: 50, belowLine: false },
				],
			},
			{
				value: scaleMax / 2,
				text: `${scaleMax / 2}`,
				anchorY: midY,
				candidates: [
					{ side: "right", xPct: rightGridXPct, belowLine: false },
					{ side: "right", xPct: rightGridXPct, belowLine: true },
					{ side: "left", xPct: 0, belowLine: false },
					{ side: "left", xPct: 0, belowLine: true },
					{ side: "center", xPct: 50, belowLine: false },
					{ side: "center", xPct: 50, belowLine: true },
				],
			},
		];

		for (const spec of gridSpecs) {
			const minTop = spec.value === scaleMax ? GRID_TOP_OVERHANG : 2;
			let picked: LayoutTrendGridLabel | null = null;
			let pickedPhone: SvgBox | null = null;
			let pickedDesktop: SvgBox | null = null;

			for (const cand of spec.candidates) {
				const pBox = makeGridBox(cand.side, cand.xPct, spec.anchorY, cand.belowLine, spec.text, phoneScale);
				const dBox = makeGridBox(cand.side, cand.xPct, spec.anchorY, cand.belowLine, spec.text, desktopScale);
				const pClear =
					isBoxClearOfGeometry(pBox, minTop) && !placedGridPhone.some((other) => boxesOverlap(pBox, other));
				const dClear =
					isBoxClearOfGeometry(dBox, minTop) && !placedGridDesktop.some((other) => boxesOverlap(dBox, other));
				if (pClear && dClear) {
					picked = {
						value: spec.value,
						text: spec.text,
						side: cand.side,
						xPct: cand.xPct,
						topPct: cand.belowLine ? round2(((spec.anchorY + 2) / SHARE_H) * 100) : null,
						bottomPct: cand.belowLine ? null : round2(((SHARE_H - (spec.anchorY - 2)) / SHARE_H) * 100),
						desktopOnly: false,
					};
					pickedPhone = pBox;
					pickedDesktop = dBox;
					break;
				}
			}

			if (!picked) {
				for (const cand of spec.candidates) {
					const dBox = makeGridBox(cand.side, cand.xPct, spec.anchorY, cand.belowLine, spec.text, desktopScale);
					const dClear =
						isBoxClearOfGeometry(dBox, minTop) && !placedGridDesktop.some((other) => boxesOverlap(dBox, other));
					if (dClear) {
						picked = {
							value: spec.value,
							text: spec.text,
							side: cand.side,
							xPct: cand.xPct,
							topPct: cand.belowLine ? round2(((spec.anchorY + 2) / SHARE_H) * 100) : null,
							bottomPct: cand.belowLine ? null : round2(((SHARE_H - (spec.anchorY - 2)) / SHARE_H) * 100),
							desktopOnly: true,
						};
						pickedDesktop = dBox;
						break;
					}
				}
			}

			if (picked) {
				gridLabels.push(picked);
				if (pickedPhone) placedGridPhone.push(pickedPhone);
				if (pickedDesktop) placedGridDesktop.push(pickedDesktop);
			}
		}

		return {
			id: panel.id,
			markerShape: panel.markerShape,
			own,
			municipality,
			references,
			firstLabel,
			gridLabels,
		};
	});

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
