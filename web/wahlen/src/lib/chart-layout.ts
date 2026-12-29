// Pure SVG geometry and label-placement engine for LineChart.svelte.
// Permitted by scripts/check-no-arithmetic.mjs solely to compute visual
// positions: proportional date-to-X coordinates, Y-axis scale and ticks,
// straight polyline segments (never smoothed), deduplicated break markers,
// non-overlapping end-label lanes, and interactive year hit targets.
// Never computes sums, shares, changes, or vote counts.

import type {
	ChartLayout,
	ChartLayoutOptions,
	ChartSeriesInput,
	ChartYearTargetInput,
	LayoutBreak,
	LayoutEndLabel,
	LayoutPoint,
	LayoutSeries,
	LayoutYearTarget,
	MarkerShape,
} from "./chart-types.ts";

export type * from "./chart-types.ts";

const REFERENCE_DASH_PATTERN = "6 4";
const MARKER_SHAPES: readonly MarkerShape[] = [
	"circle",
	"square",
	"diamond",
	"triangle-up",
	"hollow-circle",
	"triangle-down",
	"hollow-square",
	"hollow-diamond",
	"hollow-triangle-up",
	"hollow-triangle-down",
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

function weightedTextUnits(text: string): number {
	let units = 0;
	for (const ch of text) {
		units +=
			ch === "W" || ch === "M" || ch === "%"
				? 1.5
				: /[A-ZÄÖÜ]/.test(ch)
					? 1.24
					: /[ilIjtfr.,:;()\-\s]/.test(ch)
						? 0.58
						: /[mw]/.test(ch)
							? 1.3
							: 1.0;
	}
	return units;
}

function wrapLabelName(text: string, maxChars?: number, wrap?: boolean, secondLineMax?: number): readonly string[] {
	const singleLimit =
		wrap && secondLineMax !== undefined ? Math.min(maxChars ?? secondLineMax, secondLineMax) : maxChars;
	if (!singleLimit || text.length <= singleLimit) return [text];
	if (!wrap) return [clipLabel(text, maxChars)];
	const line1Max = maxChars ?? singleLimit;
	const line2Max = secondLineMax ?? line1Max;
	const tokens = text.match(/[^-\s]+-?/g) ?? [text];
	if (tokens.length <= 1) return [clipLabel(text, line2Max)];
	const joinTokens = (items: readonly string[]) => {
		let out = items[0] ?? "";
		for (let i = 1; i < items.length; i++) out += out.endsWith("-") ? items[i] : ` ${items[i]}`;
		return out;
	};
	const lines: string[][] = [[tokens[0]]];
	for (let i = 1; i < tokens.length; i++) {
		const cur = lines[lines.length - 1];
		const cand = joinTokens([...cur, tokens[i]]);
		if (cand.length <= line1Max || lines.length >= 3) cur.push(tokens[i]);
		else lines.push([tokens[i]]);
	}
	while (
		lines.length < 3 &&
		lines[lines.length - 1].length > 1 &&
		joinTokens(lines[lines.length - 1]).length > line2Max
	) {
		const tail = lines[lines.length - 1].pop();
		if (tail) lines.push([tail]);
	}
	return lines.map((items, idx) => clipLabel(joinTokens(items), idx === lines.length - 1 ? line2Max : line1Max));
}

function chooseNiceCountScale(maxVal: number): { yMax: number; step: number } {
	const ceiling = Math.max(maxVal, 4);
	const rawStep = ceiling / 4;
	const mag = 10 ** Math.floor(Math.log10(rawStep));
	const norm = rawStep / mag;
	const stepMult = norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 2.5 ? 2.5 : norm <= 5 ? 5 : 10;
	const step = Math.max(1, Math.round(stepMult * mag));
	const yMax = Math.max(step, Math.ceil(ceiling / step) * step);
	return { yMax, step };
}

function chooseYScale(
	maxVal: number,
	floor: number,
	scaleMode: "percent" | "count",
	forceYMax?: number,
): { yMax: number; step: number } {
	if (scaleMode === "count") {
		if (forceYMax !== undefined) {
			const { step } = chooseNiceCountScale(forceYMax);
			return { yMax: forceYMax, step };
		}
		return chooseNiceCountScale(maxVal);
	}
	let yMax: number;
	if (forceYMax !== undefined) yMax = forceYMax;
	else if (maxVal <= 0) yMax = floor;
	else if (maxVal <= 10 && floor <= 10) yMax = Math.max(floor, Math.ceil(maxVal / 2) * 2);
	else yMax = Math.min(100, Math.max(floor, Math.ceil((maxVal + 2) / 10) * 10));
	const step = yMax <= 12 ? 2 : yMax <= 25 ? 5 : yMax <= 60 ? 10 : 20;
	return { yMax, step };
}

function buildYTicks(
	yMax: number,
	step: number,
	plotTop: number,
	plotBottom: number,
	formatYTick?: (value: number) => string,
) {
	const fmt = formatYTick ?? ((v: number) => `${v}`);
	const plotHeight = plotBottom - plotTop;
	const ticks: { value: number; y: number; label: string }[] = [];
	for (let v = 0; v <= yMax; v += step)
		ticks.push({ value: v, y: round1(plotBottom - (v / yMax) * plotHeight), label: fmt(v) });
	if (ticks[ticks.length - 1]?.value !== yMax) ticks.push({ value: yMax, y: round1(plotTop), label: fmt(yMax) });
	return ticks;
}

/** Shared year-tick thinning rule: keep first & last, greedily pick intermediate ticks >= minTickGap apart. */
export function thinPositionedTicks<T extends { readonly x: number; readonly year: string }>(
	candidates: readonly T[],
	minTickGap: number,
): T[] {
	if (candidates.length === 0) return [];
	if (candidates.length <= 2) {
		return candidates.length === 2 && Math.abs(candidates[1].x - candidates[0].x) < minTickGap
			? [candidates[1]]
			: [...candidates];
	}
	const last = candidates[candidates.length - 1];
	const kept: T[] = [candidates[0]];
	for (let i = 1; i < candidates.length - 1; i++) {
		const cand = candidates[i];
		const prev = kept[kept.length - 1];
		if (cand.year === prev.year && cand.x - prev.x < minTickGap * 1.4) continue;
		if (cand.x - prev.x >= minTickGap && last.x - cand.x >= minTickGap) kept.push(cand);
	}
	const tail = kept[kept.length - 1];
	if (last.x - tail.x >= minTickGap * 0.65 && (last.year !== tail.year || last.x - tail.x >= minTickGap)) {
		kept.push(last);
	}
	return kept;
}

function buildXTicks(sortedDates: readonly string[], xForTime: (t: number) => number, minTickGap: number) {
	return thinPositionedTicks(
		sortedDates.map((date) => ({ date, year: date.slice(0, 4), x: round1(xForTime(parseIsoDateUtc(date))) })),
		minTickGap,
	);
}

function buildYearTargets(
	inputs: readonly ChartYearTargetInput[] | undefined,
	xForTime: (t: number) => number,
	plotLeft: number,
	plotRight: number,
	svgWidth: number,
	minHitWidth: number,
): LayoutYearTarget[] {
	if (!inputs || inputs.length === 0) return [];
	const ordered = [...inputs]
		.map((item) => ({ ...item, time: parseIsoDateUtc(item.date), x: round1(xForTime(parseIsoDateUtc(item.date))) }))
		.sort((a, b) => a.time - b.time || a.key.localeCompare(b.key));

	const boundaries = Array.from({ length: ordered.length + 1 }, (_, i) =>
		i === 0
			? round1(Math.max(0, Math.min(plotLeft - 14, ordered[0].x - minHitWidth / 2)))
			: i === ordered.length
				? round1(Math.min(svgWidth, Math.max(plotRight + 14, ordered[i - 1].x + minHitWidth / 2)))
				: round1((ordered[i - 1].x + ordered[i].x) / 2),
	);

	return ordered.map((item, i) => ({
		key: item.key,
		date: item.date,
		year: item.year,
		x: item.x,
		hitX: boundaries[i],
		hitWidth: round1(Math.max(1, boundaries[i + 1] - boundaries[i])),
		ariaLabel: item.ariaLabel,
	}));
}

interface PendingLabel {
	seriesIndex: number;
	name: string;
	nameLines: readonly string[];
	valueText: string;
	yearSuffix: string | null;
	yearOnNewLine: boolean;
	anchorX: number;
	anchorY: number;
	y: number;
}

function resolveEndLabels(
	pending: PendingLabel[],
	plotTop: number,
	plotBottom: number,
	plotRight: number,
	minGap: number,
	wrapExtraY: number,
	compactGap: boolean,
): Map<number, LayoutEndLabel> {
	const result = new Map<number, LayoutEndLabel>();
	if (pending.length === 0) return result;

	const sorted = [...pending].sort((a, b) => a.anchorY - b.anchorY || a.seriesIndex - b.seriesIndex);
	const extraLines = (item: PendingLabel) => item.nameLines.length - 1 + (item.yearOnNewLine ? 1 : 0);
	const gapAfter = (item: PendingLabel) => minGap + extraLines(item) * wrapExtraY;
	const bottomCap = (item: PendingLabel) => plotBottom - extraLines(item) * wrapExtraY;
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
	const swatchX = round1(plotRight + (compactGap ? 6 : 10));
	const labelX = round1(plotRight + (compactGap ? 11 : 18));
	const elbowX = round1(plotRight + (compactGap ? 2 : 3));
	const leaderEndX = round1(swatchX - (compactGap ? 3 : 4));
	for (const item of sorted) {
		const resolvedY = round1(item.y);
		const needsLeader = Math.abs(resolvedY - item.anchorY) > 1.5 || plotRight - item.anchorX > 3;
		const leaderPath = needsLeader
			? `M ${item.anchorX} ${item.anchorY} L ${elbowX} ${item.anchorY} L ${elbowX} ${resolvedY} L ${leaderEndX} ${resolvedY}`
			: "";
		result.set(item.seriesIndex, {
			name: item.name,
			nameLines: item.nameLines,
			valueText: item.valueText,
			yearSuffix: item.yearSuffix,
			yearOnNewLine: item.yearOnNewLine,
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
	if (shape === "diamond" || shape === "hollow-diamond")
		return `${round1(x)},${round1(y - r * 1.25)} ${round1(x + r * 1.25)},${round1(y)} ${round1(x)},${round1(y + r * 1.25)} ${round1(x - r * 1.25)},${round1(y)}`;
	if (shape === "triangle-up" || shape === "hollow-triangle-up")
		return `${round1(x)},${round1(y - r * 1.25)} ${round1(x + r * 1.2)},${round1(y + r * 0.95)} ${round1(x - r * 1.2)},${round1(y + r * 0.95)}`;
	if (shape === "triangle-down" || shape === "hollow-triangle-down")
		return `${round1(x - r * 1.2)},${round1(y - r * 0.95)} ${round1(x + r * 1.2)},${round1(y - r * 0.95)} ${round1(x)},${round1(y + r * 1.25)}`;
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

	// Pre-compute wrapped end-label lines so plot height and dynamic padRight fit cleanly without clipping or overlap.
	const wrapExtraY = options.wrapExtraY ?? 18;
	const preWrapped = seriesInput.map((s) => {
		const lastPt = [...s.points].reverse().find((p) => p.value !== null) ?? null;
		if (!lastPt) return null;
		const valueText = options.hideEndLabelValues ? "" : lastPt.valueText;
		const yearSuffix = latestDate && lastPt.date !== latestDate ? `(${lastPt.date.slice(0, 4)})` : null;
		const shrink = yearSuffix && !options.wrapLabels ? 3 : 0;
		const maxForLabel = options.maxLabelChars !== undefined ? Math.max(6, options.maxLabelChars - shrink) : undefined;
		const secondLineMax =
			options.maxLabelSecondLineChars !== undefined ? Math.max(6, options.maxLabelSecondLineChars - shrink) : undefined;
		const nameLines = wrapLabelName(s.label, maxForLabel, options.wrapLabels, secondLineMax);
		const lastLine = nameLines[nameLines.length - 1] ?? "";
		const lastLineLen = lastLine.length;
		const inlineExtra = (valueText ? 1 + valueText.length : 0) + (yearSuffix ? 1 + yearSuffix.length : 0);
		const yearOnNewLine = Boolean(
			yearSuffix &&
				options.wrapLabels &&
				maxForLabel !== undefined &&
				lastLineLen + inlineExtra > (options.hideEndLabelValues ? maxForLabel - 1 : maxForLabel + 1),
		);
		const fullLastLine = [lastLine, valueText, !yearOnNewLine ? (yearSuffix ?? "") : ""].filter(Boolean).join(" ");
		const maxLineUnits = Math.max(
			...nameLines.slice(0, -1).map((l) => weightedTextUnits(l)),
			weightedTextUnits(fullLastLine),
			yearSuffix && yearOnNewLine ? weightedTextUnits(yearSuffix) : 0,
		);
		return { nameLines, valueText, yearSuffix, yearOnNewLine, maxLineUnits };
	});

	let extraWrappedLines = 0;
	let longestLabelUnits = 0;
	for (const w of preWrapped) {
		if (!w) continue;
		extraWrappedLines += w.nameLines.length - 1 + (w.yearOnNewLine ? 1 : 0);
		if (w.maxLineUnits > longestLabelUnits) longestLabelUnits = w.maxLineUnits;
	}

	const minPlotHeightForLabels =
		seriesWithPoints > 1 ? (seriesWithPoints - 1) * options.minLabelGap + extraWrappedLines * wrapExtraY + 18 : 60;
	const basePlotHeight = options.height - options.padTop - options.padBottom;
	const plotHeight = Math.max(basePlotHeight, minPlotHeightForLabels);
	const finalHeight = round1(options.padTop + plotHeight + options.padBottom);

	const scaleMode = options.yScaleMode ?? "percent";
	const { yMax, step } = chooseYScale(maxVal, options.yMaxFloor ?? 20, scaleMode, options.forceYMax);

	const plotTop = options.padTop;
	const plotBottom = round1(plotTop + plotHeight);
	const yTicks = buildYTicks(yMax, step, plotTop, plotBottom, options.formatYTick);

	const compactGap = Boolean(options.compactEndLabelGap);
	const maxTickUnits = yTicks.reduce((m, tk) => Math.max(m, weightedTextUnits(tk.label)), 0);
	const yTickGap = compactGap ? 4 : 6;
	const padLeft = Math.max(options.padLeft, Math.ceil(maxTickUnits * (options.yTickCharWidth ?? 8.2) + yTickGap + 2));
	const rightMargin = compactGap ? 15 : 28;
	const rawPadRight = Math.ceil(longestLabelUnits * (options.endLabelCharWidth ?? 8.6) + rightMargin);
	const resolvedPadRight = options.fitPadRight
		? Math.min(options.maxPadRight ?? options.padRight, Math.max(options.minPadRight ?? 60, rawPadRight))
		: options.padRight;
	const plotLeft = padLeft;
	const plotRight = options.width - resolvedPadRight;
	const plotWidth = Math.max(10, plotRight - plotLeft);

	const xForTime = (t: number): number => {
		if (maxTime === minTime) return round1(plotLeft + plotWidth / 2);
		return round1(plotLeft + ((t - minTime) / (maxTime - minTime)) * plotWidth);
	};
	const yForValue = (v: number): number => round1(plotBottom - (Math.max(0, Math.min(yMax, v)) / yMax) * plotHeight);

	const xTicks = buildXTicks(sortedDates, xForTime, options.minTickGap);
	const yearTargets = buildYearTargets(
		options.yearTargets,
		xForTime,
		plotLeft,
		plotRight,
		options.width,
		options.minHitWidth ?? 26,
	);

	const breakAccumulator = new Map<
		string,
		{ x: number; fromDate: string; toDate: string; reason: string; labels: string[] }
	>();
	const pendingLabels: PendingLabel[] = [];
	const preliminarySeries: Array<Omit<LayoutSeries, "endLabel">> = [];

	const recordBreak = (fromDate: string, toDate: string, midX: number, reason: string, label: string) => {
		const breakKey = `${fromDate}|${toDate}|${reason}`;
		const existing = breakAccumulator.get(breakKey);
		if (existing) {
			if (!existing.labels.includes(label)) existing.labels.push(label);
		} else {
			breakAccumulator.set(breakKey, { x: midX, fromDate, toDate, reason, labels: [label] });
		}
	};

	for (let sIdx = 0; sIdx < seriesInput.length; sIdx++) {
		const s = seriesInput[sIdx];
		const styleIdx = (s.styleIndex ?? sIdx + (options.styleOffset ?? 0)) % MARKER_SHAPES.length;
		// Lines are drawn solid; dashes stay only for the municipality beside a place.
		const dashArray = s.dashed ? REFERENCE_DASH_PATTERN : null;
		const markerShape = MARKER_SHAPES[styleIdx] ?? "circle";

		const layoutPoints: LayoutPoint[] = [];
		const segments: string[] = [];
		let currentSeg: string[] = [];
		let prevPlaced: LayoutPoint | null = null;
		let pendingBreakReason: string | null = null;
		let pendingBreakDate: string | null = null;

		for (const pt of s.points) {
			if (pt.value === null) {
				if (currentSeg.length >= 2) segments.push(currentSeg.join(" "));
				currentSeg = [];
				if (prevPlaced !== null && pt.breakReason) {
					pendingBreakReason ??= pt.breakReason;
					pendingBreakDate ??= pt.date;
				}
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
				if (reason) recordBreak(prevPlaced.date, pt.date, round1((prevPlaced.x + x) / 2), reason, s.label);
			} else if (currentSeg.length === 0) {
				currentSeg = [`M ${x} ${y}`];
			} else {
				currentSeg.push(`L ${x} ${y}`);
			}
			pendingBreakReason = null;
			pendingBreakDate = null;
			prevPlaced = placed;
		}
		if (currentSeg.length >= 2) segments.push(currentSeg.join(" "));
		if (prevPlaced !== null && pendingBreakReason !== null && pendingBreakDate !== null) {
			const tailX = xForTime(parseIsoDateUtc(pendingBreakDate));
			recordBreak(prevPlaced.date, pendingBreakDate, round1((prevPlaced.x + tailX) / 2), pendingBreakReason, s.label);
		}

		const lastPoint = layoutPoints[layoutPoints.length - 1] ?? null;
		const wrapped = preWrapped[sIdx];
		if (lastPoint && wrapped) {
			pendingLabels.push({
				seriesIndex: sIdx,
				name: wrapped.nameLines.join(" "),
				nameLines: wrapped.nameLines,
				valueText: wrapped.valueText,
				yearSuffix: wrapped.yearSuffix,
				yearOnNewLine: wrapped.yearOnNewLine,
				anchorX: lastPoint.x,
				anchorY: lastPoint.y,
				y: lastPoint.y,
			});
		}

		preliminarySeries.push({
			id: s.id,
			partyKey: s.partyKey ?? null,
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

	const endLabels = resolveEndLabels(
		pendingLabels,
		plotTop,
		plotBottom,
		plotRight,
		options.minLabelGap,
		wrapExtraY,
		compactGap,
	);
	const series: LayoutSeries[] = preliminarySeries.map((s, idx) => ({
		...s,
		endLabel: endLabels.get(idx) ?? null,
	}));

	const rawBreaks = [...breakAccumulator.values()].sort(
		(a, b) => a.x - b.x || a.fromDate.localeCompare(b.fromDate) || a.reason.localeCompare(b.reason),
	);
	const canonicalNum = new Map(
		(options.canonicalBreaks ?? []).map((b) => [`${b.fromDate}|${b.toDate}|${b.reason}`, b.number]),
	);
	const minBadgeGap = 18;
	const minBadgeX = plotLeft + 8;
	const maxBadgeX = Math.max(minBadgeX, plotRight - 8);
	const badgeXs = rawBreaks.map((b) => Math.max(minBadgeX, Math.min(maxBadgeX, b.x)));
	for (let i = 1; i < badgeXs.length; i++) {
		if (badgeXs[i] < badgeXs[i - 1] + minBadgeGap) badgeXs[i] = badgeXs[i - 1] + minBadgeGap;
	}
	const lastBadgeIdx = badgeXs.length - 1;
	if (lastBadgeIdx >= 0 && badgeXs[lastBadgeIdx] > maxBadgeX) {
		badgeXs[lastBadgeIdx] = maxBadgeX;
		for (let i = lastBadgeIdx - 1; i >= 0; i--) {
			if (badgeXs[i] > badgeXs[i + 1] - minBadgeGap) badgeXs[i] = badgeXs[i + 1] - minBadgeGap;
		}
	}
	if (badgeXs.length > 1 && badgeXs[0] < minBadgeX) {
		const stepX = (maxBadgeX - minBadgeX) / (badgeXs.length - 1);
		for (let i = 0; i < badgeXs.length; i++) badgeXs[i] = minBadgeX + i * stepX;
	}
	const breaks: LayoutBreak[] = rawBreaks.map((b, i) => {
		const badgeX = round1(badgeXs[i]);
		return {
			number: canonicalNum.get(`${b.fromDate}|${b.toDate}|${b.reason}`) ?? i + 1,
			x: b.x,
			badgeX,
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
		};
	});

	return {
		width: options.width,
		height: finalHeight,
		plotLeft,
		plotRight,
		plotTop,
		plotBottom,
		yTickLabelX: round1(plotLeft - yTickGap),
		xTickLabelY: round1(plotBottom + 22),
		yUnitY: round1(plotTop - 13),
		yMax,
		yTicks,
		xTicks,
		yearTargets,
		series,
		breaks,
	};
}
