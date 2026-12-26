// Pure SVG geometry and label-placement engine for LineChart.svelte.
// This is the SOLE file under web/wahlen/src/ permitted by
// scripts/check-no-arithmetic.mjs to compute positions: proportional date-to-X
// coordinates, Y-axis scale and ticks, straight polyline segments (never
// smoothed), deduplicated break markers, and non-overlapping end-label lanes.
// It never receives or computes election shares, sums, changes, or vote counts.

export type MarkerShape =
	| "circle"
	| "square"
	| "diamond"
	| "triangle-up"
	| "hollow-circle"
	| "triangle-down"
	| "hollow-square"
	| "hollow-diamond";

export interface ChartPointInput {
	readonly election: string;
	readonly date: string;
	readonly value: number | null;
	readonly valueText: string;
	readonly joined: boolean;
	readonly breakReason: string | null;
}

export interface ChartSeriesInput {
	readonly id: string;
	readonly label: string;
	readonly fullName?: string;
	readonly colourClass: string;
	readonly styleIndex?: number;
	readonly points: readonly ChartPointInput[];
}

export interface ChartLayoutOptions {
	readonly width: number;
	readonly height: number;
	readonly padLeft: number;
	readonly padRight: number;
	readonly padTop: number;
	readonly padBottom: number;
	readonly minLabelGap: number;
	readonly minTickGap: number;
	readonly maxLabelChars?: number;
	readonly maxLabelSecondLineChars?: number;
	readonly wrapLabels?: boolean;
	readonly yMaxFloor?: number;
	readonly forceYMax?: number;
	readonly timelineDates?: readonly string[];
	readonly styleOffset?: number;
	readonly canonicalBreaks?: readonly LayoutBreak[];
}

export interface LayoutPoint {
	readonly election: string;
	readonly date: string;
	readonly year: string;
	readonly x: number;
	readonly y: number;
	readonly value: number;
	readonly valueText: string;
	readonly joined: boolean;
	readonly breakReason: string | null;
}

export interface LayoutEndLabel {
	readonly name: string;
	readonly nameLines: readonly string[];
	readonly valueText: string;
	readonly yearSuffix: string | null;
	readonly anchorX: number;
	readonly anchorY: number;
	readonly swatchX: number;
	readonly labelX: number;
	readonly labelY: number;
	readonly needsLeader: boolean;
	readonly leaderPath: string;
}

export interface LayoutSeries {
	readonly id: string;
	readonly label: string;
	readonly fullName: string;
	readonly colourClass: string;
	readonly styleIndex: number;
	readonly dashArray: string | null;
	readonly markerShape: MarkerShape;
	readonly segments: readonly string[];
	readonly points: readonly LayoutPoint[];
	readonly endLabel: LayoutEndLabel | null;
}

export interface ChartLayout {
	readonly width: number;
	readonly height: number;
	readonly plotLeft: number;
	readonly plotRight: number;
	readonly plotTop: number;
	readonly plotBottom: number;
	readonly yTickLabelX: number;
	readonly xTickLabelY: number;
	readonly yUnitY: number;
	readonly yMax: number;
	readonly yTicks: readonly { readonly value: number; readonly y: number; readonly label: string }[];
	readonly xTicks: readonly { readonly date: string; readonly year: string; readonly x: number }[];
	readonly series: readonly LayoutSeries[];
	readonly breaks: readonly LayoutBreak[];
}

export interface LayoutBreak {
	readonly number: number;
	readonly x: number;
	readonly badgeX: number;
	readonly badgeRectX: number;
	readonly badgeRectY: number;
	readonly badgeTextY: number;
	readonly fromDate: string;
	readonly toDate: string;
	readonly fromYear: string;
	readonly toYear: string;
	readonly reason: string;
	readonly seriesLabels: readonly string[];
	readonly isShared: boolean;
}

const DASH_PATTERNS: readonly (string | null)[] = [
	null,
	"8 4",
	"4 3",
	"8 3 2 3",
	"2 3",
	"10 3 2 2 2 3",
	"6 3.5",
	"5 2 1.5 2",
];
const MARKER_SHAPES: readonly MarkerShape[] = [
	"circle",
	"square",
	"diamond",
	"triangle-up",
	"hollow-circle",
	"triangle-down",
	"hollow-square",
	"hollow-diamond",
];

function round1(n: number): number {
	return Math.round(n * 10) / 10;
}

/** Parse ISO YYYY-MM-DD to UTC epoch milliseconds for proportional date scaling. */
export function parseIsoDateUtc(isoDate: string): number {
	const [y, m, d] = isoDate.split("-").map((p) => Number.parseInt(p, 10));
	if (Number.isNaN(y) || Number.isNaN(m) || Number.isNaN(d)) {
		throw new Error(`Invalid ISO date for chart position: "${isoDate}"`);
	}
	return Date.UTC(y, m - 1, d);
}

function clipLabel(text: string, maxChars?: number): string {
	if (!maxChars || text.length <= maxChars) return text;
	return `${text.slice(0, Math.max(1, maxChars - 1)).trimEnd()}…`;
}

function wrapLabelName(text: string, maxChars?: number, wrap?: boolean, secondLineMax?: number): readonly string[] {
	const singleLimit =
		wrap && secondLineMax !== undefined ? Math.min(maxChars ?? secondLineMax, secondLineMax) : maxChars;
	if (!singleLimit || text.length <= singleLimit) return [text];
	if (!wrap) return [clipLabel(text, maxChars)];
	const line1Max = maxChars ?? singleLimit;
	const line2Max = secondLineMax ?? line1Max;
	const breaks: { end1: number; start2: number }[] = [];
	for (let i = 1; i < text.length - 1; i++) {
		if (text[i] === " ") breaks.push({ end1: i, start2: i + 1 });
		else if (text[i] === "-") breaks.push({ end1: i + 1, start2: i + 1 });
	}
	if (breaks.length === 0) return [clipLabel(text, line2Max)];
	let chosen = breaks[0];
	for (const b of breaks) {
		if (b.end1 <= line1Max) chosen = b;
	}
	return [
		clipLabel(text.slice(0, chosen.end1).trimEnd(), line1Max),
		clipLabel(text.slice(chosen.start2).trimStart(), line2Max),
	];
}

function chooseYMax(maxVal: number, floor: number, forceYMax?: number): number {
	if (forceYMax !== undefined) return forceYMax;
	if (maxVal <= 0) return floor;
	if (maxVal <= 10 && floor <= 10) return Math.max(floor, Math.ceil(maxVal / 2) * 2);
	return Math.min(100, Math.max(floor, Math.ceil((maxVal + 2) / 10) * 10));
}

function buildYTicks(yMax: number, plotTop: number, plotBottom: number) {
	const step = yMax <= 12 ? 2 : yMax <= 25 ? 5 : yMax <= 60 ? 10 : 20;
	const plotHeight = plotBottom - plotTop;
	const ticks: { value: number; y: number; label: string }[] = [];
	for (let v = 0; v <= yMax; v += step)
		ticks.push({ value: v, y: round1(plotBottom - (v / yMax) * plotHeight), label: `${v}` });
	if (ticks[ticks.length - 1]?.value !== yMax) ticks.push({ value: yMax, y: round1(plotTop), label: `${yMax}` });
	return ticks;
}

function buildXTicks(sortedDates: readonly string[], xForTime: (t: number) => number, minTickGap: number) {
	if (sortedDates.length === 0) return [];
	const candidates = sortedDates.map((date) => ({
		date,
		year: date.slice(0, 4),
		x: round1(xForTime(parseIsoDateUtc(date))),
	}));
	if (candidates.length <= 2) {
		return candidates.length === 2 && Math.abs(candidates[1].x - candidates[0].x) < minTickGap
			? [candidates[1]]
			: candidates;
	}
	const last = candidates[candidates.length - 1];
	const kept = [candidates[0]];
	for (let i = 1; i < candidates.length - 1; i++) {
		const cand = candidates[i];
		const prev = kept[kept.length - 1];
		if (cand.x - prev.x >= minTickGap && last.x - cand.x >= minTickGap) kept.push(cand);
	}
	if (last.x - kept[kept.length - 1].x >= minTickGap * 0.65) kept.push(last);
	return kept;
}

interface PendingLabel {
	seriesIndex: number;
	name: string;
	nameLines: readonly string[];
	valueText: string;
	yearSuffix: string | null;
	anchorX: number;
	anchorY: number;
	y: number;
}

const WRAP_EXTRA_Y = 15;

function resolveEndLabels(
	pending: PendingLabel[],
	plotTop: number,
	plotBottom: number,
	plotRight: number,
	minGap: number,
): Map<number, LayoutEndLabel> {
	const result = new Map<number, LayoutEndLabel>();
	if (pending.length === 0) return result;

	const sorted = [...pending].sort((a, b) => a.anchorY - b.anchorY || a.seriesIndex - b.seriesIndex);
	const gapAfter = (item: PendingLabel) => minGap + (item.nameLines.length > 1 ? WRAP_EXTRA_Y : 0);
	const bottomCap = (item: PendingLabel) => plotBottom - (item.nameLines.length > 1 ? WRAP_EXTRA_Y : 0);
	for (const item of sorted) {
		item.y = Math.min(bottomCap(item), Math.max(plotTop, item.anchorY));
	}

	for (let i = 1; i < sorted.length; i++) {
		const minAllowed = sorted[i - 1].y + gapAfter(sorted[i - 1]);
		if (sorted[i].y < minAllowed) sorted[i].y = minAllowed;
	}

	const lastIdx = sorted.length - 1;
	if (sorted[lastIdx].y > bottomCap(sorted[lastIdx])) {
		sorted[lastIdx].y = bottomCap(sorted[lastIdx]);
		for (let i = lastIdx - 1; i >= 0; i--) {
			const maxAllowed = sorted[i + 1].y - gapAfter(sorted[i]);
			if (sorted[i].y > maxAllowed) sorted[i].y = maxAllowed;
		}
	}

	if (sorted[0].y < plotTop) {
		const span = Math.max(0, bottomCap(sorted[lastIdx]) - plotTop);
		const step = sorted.length > 1 ? Math.min(minGap, span / (sorted.length - 1)) : 0;
		for (let i = 0; i < sorted.length; i++) sorted[i].y = plotTop + i * step;
	}

	const swatchX = round1(plotRight + 10);
	const labelX = round1(plotRight + 18);
	for (const item of sorted) {
		const resolvedY = round1(item.y);
		const displacedY = Math.abs(resolvedY - item.anchorY) > 1.5;
		const endedEarly = plotRight - item.anchorX > 3;
		const needsLeader = displacedY || endedEarly;
		const elbowX = round1(plotRight + 3);
		const leaderEndX = round1(swatchX - 4);
		const leaderPath = needsLeader
			? `M ${item.anchorX} ${item.anchorY} L ${elbowX} ${item.anchorY} L ${elbowX} ${resolvedY} L ${leaderEndX} ${resolvedY}`
			: "";
		result.set(item.seriesIndex, {
			name: item.name,
			nameLines: item.nameLines,
			valueText: item.valueText,
			yearSuffix: item.yearSuffix,
			anchorX: item.anchorX,
			anchorY: item.anchorY,
			swatchX,
			labelX,
			labelY: resolvedY,
			needsLeader,
			leaderPath,
		});
	}
	return result;
}

/** Build SVG polygon points string for a marker centered at (x, y) with radius r. */
export function markerPolygonPoints(shape: MarkerShape, x: number, y: number, r: number): string {
	if (shape === "diamond" || shape === "hollow-diamond") {
		return `${round1(x)},${round1(y - r * 1.25)} ${round1(x + r * 1.25)},${round1(y)} ${round1(x)},${round1(y + r * 1.25)} ${round1(x - r * 1.25)},${round1(y)}`;
	}
	if (shape === "triangle-up") {
		return `${round1(x)},${round1(y - r * 1.25)} ${round1(x + r * 1.2)},${round1(y + r * 0.95)} ${round1(x - r * 1.2)},${round1(y + r * 0.95)}`;
	}
	if (shape === "triangle-down") {
		return `${round1(x - r * 1.2)},${round1(y - r * 0.95)} ${round1(x + r * 1.2)},${round1(y - r * 0.95)} ${round1(x)},${round1(y + r * 1.25)}`;
	}
	return "";
}

/** Compute square top-left coordinates and side length for square markers. */
export function markerSquareBox(x: number, y: number, r: number): { x: number; y: number; size: number } {
	const size = round1(r * 1.85);
	const half = size / 2;
	return { x: round1(x - half), y: round1(y - half), size };
}

/** Compute complete SVG layout for a line chart with zero overlap and straight segments. */
export function computeLineChartLayout(
	seriesInput: readonly ChartSeriesInput[],
	options: ChartLayoutOptions,
): ChartLayout {
	const dateSet = new Set<string>(options.timelineDates ?? []);
	let maxVal = 0;
	let seriesWithPoints = 0;
	for (const s of seriesInput) {
		let hasPoint = false;
		for (const pt of s.points) {
			dateSet.add(pt.date);
			if (pt.value !== null) {
				hasPoint = true;
				if (pt.value > maxVal) maxVal = pt.value;
			}
		}
		if (hasPoint) seriesWithPoints++;
	}

	const sortedDates = [...dateSet].sort((a, b) => parseIsoDateUtc(a) - parseIsoDateUtc(b));
	const times = sortedDates.map(parseIsoDateUtc);
	const minTime = times[0] ?? 0;
	const maxTime = times[times.length - 1] ?? minTime;
	const latestDate = sortedDates[sortedDates.length - 1] ?? null;

	// Ensure plot height accommodates all end labels without vertical collision.
	const minPlotHeightForLabels = seriesWithPoints > 1 ? (seriesWithPoints - 1) * options.minLabelGap + 18 : 60;
	const basePlotHeight = options.height - options.padTop - options.padBottom;
	const plotHeight = Math.max(basePlotHeight, minPlotHeightForLabels);
	const finalHeight = round1(options.padTop + plotHeight + options.padBottom);

	const plotLeft = options.padLeft;
	const plotRight = options.width - options.padRight;
	const plotTop = options.padTop;
	const plotBottom = round1(plotTop + plotHeight);
	const plotWidth = Math.max(10, plotRight - plotLeft);

	const xForTime = (t: number): number => {
		if (maxTime === minTime) return round1(plotLeft + plotWidth / 2);
		return round1(plotLeft + ((t - minTime) / (maxTime - minTime)) * plotWidth);
	};

	const yMax = chooseYMax(maxVal, options.yMaxFloor ?? 20, options.forceYMax);
	const yForValue = (v: number): number => round1(plotBottom - (Math.max(0, Math.min(yMax, v)) / yMax) * plotHeight);

	const yTicks = buildYTicks(yMax, plotTop, plotBottom);
	const xTicks = buildXTicks(sortedDates, xForTime, options.minTickGap);

	const breakAccumulator = new Map<
		string,
		{ x: number; fromDate: string; toDate: string; reason: string; labels: string[] }
	>();
	const pendingLabels: PendingLabel[] = [];
	const preliminarySeries: Array<Omit<LayoutSeries, "endLabel">> = [];

	for (let sIdx = 0; sIdx < seriesInput.length; sIdx++) {
		const s = seriesInput[sIdx];
		const styleIdx = (s.styleIndex ?? sIdx + (options.styleOffset ?? 0)) % DASH_PATTERNS.length;
		const dashArray = DASH_PATTERNS[styleIdx] ?? null;
		const markerShape = MARKER_SHAPES[styleIdx % MARKER_SHAPES.length] ?? "circle";

		const layoutPoints: LayoutPoint[] = [];
		const segments: string[] = [];
		let currentSeg: string[] = [];
		let prevPlaced: LayoutPoint | null = null;
		let pendingBreakReason: string | null = null;

		for (const pt of s.points) {
			if (pt.value === null) {
				if (currentSeg.length >= 2) segments.push(currentSeg.join(" "));
				currentSeg = [];
				if (prevPlaced !== null && pt.breakReason) pendingBreakReason ??= pt.breakReason;
				continue;
			}
			const x = xForTime(parseIsoDateUtc(pt.date));
			const y = yForValue(pt.value);
			const placed: LayoutPoint = {
				election: pt.election,
				date: pt.date,
				year: pt.date.slice(0, 4),
				x,
				y,
				value: pt.value,
				valueText: pt.valueText,
				joined: pt.joined && pendingBreakReason === null,
				breakReason: pt.breakReason ?? pendingBreakReason,
			};
			layoutPoints.push(placed);

			if (prevPlaced !== null && (!pt.joined || pendingBreakReason !== null)) {
				if (currentSeg.length >= 2) segments.push(currentSeg.join(" "));
				currentSeg = [`M ${x} ${y}`];
				const reason = pt.breakReason ?? pendingBreakReason;
				if (reason) {
					const breakKey = `${prevPlaced.date}|${pt.date}|${reason}`;
					const midX = round1((prevPlaced.x + x) / 2);
					const existing = breakAccumulator.get(breakKey);
					if (existing) {
						if (!existing.labels.includes(s.label)) existing.labels.push(s.label);
					} else {
						breakAccumulator.set(breakKey, {
							x: midX,
							fromDate: prevPlaced.date,
							toDate: pt.date,
							reason,
							labels: [s.label],
						});
					}
				}
			} else if (currentSeg.length === 0) {
				currentSeg = [`M ${x} ${y}`];
			} else {
				currentSeg.push(`L ${x} ${y}`);
			}
			pendingBreakReason = null;
			prevPlaced = placed;
		}
		if (currentSeg.length >= 2) {
			segments.push(currentSeg.join(" "));
		}

		const lastPoint = layoutPoints[layoutPoints.length - 1] ?? null;
		if (lastPoint) {
			const yearSuffix = latestDate && lastPoint.date !== latestDate ? `(${lastPoint.year})` : null;
			const maxForLabel =
				options.maxLabelChars !== undefined && yearSuffix
					? Math.max(6, options.maxLabelChars - 3)
					: options.maxLabelChars;
			const secondLineMax =
				options.maxLabelSecondLineChars !== undefined && yearSuffix
					? Math.max(6, options.maxLabelSecondLineChars - 3)
					: options.maxLabelSecondLineChars;
			const nameLines = wrapLabelName(s.label, maxForLabel, options.wrapLabels, secondLineMax);
			pendingLabels.push({
				seriesIndex: sIdx,
				name: nameLines.join(" "),
				nameLines,
				valueText: lastPoint.valueText,
				yearSuffix,
				anchorX: lastPoint.x,
				anchorY: lastPoint.y,
				y: lastPoint.y,
			});
		}

		preliminarySeries.push({
			id: s.id,
			label: s.label,
			fullName: s.fullName ?? s.label,
			colourClass: s.colourClass,
			styleIndex: styleIdx,
			dashArray,
			markerShape,
			segments,
			points: layoutPoints,
		});
	}

	const endLabels = resolveEndLabels(pendingLabels, plotTop, plotBottom, plotRight, options.minLabelGap);
	const series: LayoutSeries[] = preliminarySeries.map((s, idx) => ({
		...s,
		endLabel: endLabels.get(idx) ?? null,
	}));

	// Order breaks chronologically by X and separate any colliding badge X coordinates.
	const rawBreaks = [...breakAccumulator.values()].sort(
		(a, b) => a.x - b.x || a.fromDate.localeCompare(b.fromDate) || a.reason.localeCompare(b.reason),
	);
	const canonicalNum = new Map(
		(options.canonicalBreaks ?? []).map((b) => [`${b.fromDate}|${b.toDate}|${b.reason}`, b.number]),
	);
	const breaks: LayoutBreak[] = [];
	const minBadgeGap = 18;
	for (let i = 0; i < rawBreaks.length; i++) {
		const b = rawBreaks[i];
		let badgeX = b.x;
		const prevBadgeX = breaks[i - 1]?.badgeX;
		if (prevBadgeX !== undefined && badgeX - prevBadgeX < minBadgeGap) {
			badgeX = Math.min(plotRight - 8, prevBadgeX + minBadgeGap);
		}
		breaks.push({
			number: canonicalNum.get(`${b.fromDate}|${b.toDate}|${b.reason}`) ?? i + 1,
			x: b.x,
			badgeX: round1(badgeX),
			badgeRectX: round1(badgeX - 8),
			badgeRectY: round1(plotTop - 2),
			badgeTextY: round1(plotTop + 9),
			fromDate: b.fromDate,
			toDate: b.toDate,
			fromYear: b.fromDate.slice(0, 4),
			toYear: b.toDate.slice(0, 4),
			reason: b.reason,
			seriesLabels: b.labels,
			isShared: seriesWithPoints > 1 && b.labels.length >= seriesWithPoints,
		});
	}

	return {
		width: options.width,
		height: finalHeight,
		plotLeft,
		plotRight,
		plotTop,
		plotBottom,
		yTickLabelX: round1(plotLeft - 6),
		xTickLabelY: round1(plotBottom + 22),
		yUnitY: round1(plotTop - 13),
		yMax,
		yTicks,
		xTicks,
		series,
		breaks,
	};
}

/** Deterministic key for a chart's ordered break list (used to match a shared panel). */
export function chartBreakSignature(breaks: readonly LayoutBreak[]): string {
	return breaks.map((b) => `${b.number}|${b.fromDate}|${b.toDate}|${b.reason}`).join("||");
}

/** Find a non-empty break list shared identically by at least two charts in a group. */
export function findSharedChartBreaks(
	seriesLists: readonly (readonly ChartSeriesInput[])[],
	timelineDates?: readonly string[],
): { readonly breaks: readonly LayoutBreak[]; readonly signature: string } {
	if (seriesLists.length < 2) return { breaks: [], signature: "" };
	const opts: ChartLayoutOptions = {
		width: 460,
		height: 190,
		padLeft: 34,
		padRight: 172,
		padTop: 24,
		padBottom: 28,
		minLabelGap: 17,
		minTickGap: 36,
		timelineDates,
	};
	const counts = new Map<string, { breaks: readonly LayoutBreak[]; count: number }>();
	for (const list of seriesLists) {
		const breaks = computeLineChartLayout(list, opts).breaks;
		if (breaks.length === 0) continue;
		const sig = chartBreakSignature(breaks);
		const hit = counts.get(sig);
		if (hit) hit.count++;
		else counts.set(sig, { breaks, count: 1 });
	}
	let bestSig = "";
	let best: { breaks: readonly LayoutBreak[]; count: number } | null = null;
	for (const [sig, entry] of counts) {
		if (entry.count >= 2 && (!best || entry.count > best.count)) {
			bestSig = sig;
			best = entry;
		}
	}
	return best ? { breaks: best.breaks, signature: bestSig } : { breaks: [], signature: "" };
}
