// Pure SVG/CSS geometry engine for YearsPicture.svelte.
// Permitted by scripts/check-no-arithmetic.mjs solely to compute visual
// coordinates: proportional date-to-X positions with > 12-year gaps shortened
// and hatched, 0-based Y-axis scale and grid ticks, honest line/area paths
// that never cross a break or missing point, year hit zones, value badge
// anchors, and strictly non-overlapping right-edge end labels for 2 to 9+
// series at 320, 390, and 1280 px (and 200% text scaling).
// Never reads raw API figure fields (votes, share_percent, ...) or imports api/client.ts.

import type { YearsPointInput, YearsReferenceLineInput, YearsSlotInput } from "./years-picture-types.ts";

const MS_PER_YEAR = 365.2425 * 86_400 * 1000;
const SHORTEN_THRESHOLD_YEARS = 12;
const SHORTENED_VISUAL_YEARS = 5;
const PAD_LEFT_PCT = 2;
const PAD_RIGHT_PCT = 98;
const PLOT_SPAN_PCT = PAD_RIGHT_PCT - PAD_LEFT_PCT;
const LABEL_MIN_TOP_PCT = 3;
const LABEL_MAX_TOP_PCT = 97;
const MIN_LABEL_GAP_REM = 1.45;

export interface YearsLayoutSeriesInput {
	readonly id: string;
	readonly key: string;
	readonly label: string;
	readonly isEnded: boolean;
	readonly ownPoints: readonly YearsPointInput[];
	readonly municipalityPoints?: readonly YearsPointInput[];
	readonly referenceLines: readonly YearsReferenceLineInput[];
}

export interface YearsLayoutGridLine {
	readonly value: number;
	readonly topPct: number;
	readonly label: string;
}

export interface YearsLayoutShortenedGap {
	readonly key: string;
	readonly leftPct: number;
	readonly widthPct: number;
	readonly fromYear: string;
	readonly toYear: string;
}

export interface YearsLayoutDot {
	readonly slotIndex: number;
	readonly slotKey: string;
	readonly xPct: number;
	readonly yPct: number;
	readonly valueText: string;
	readonly valAlign: "left" | "center" | "right";
	readonly valBelow: boolean;
}

export interface YearsLayoutIsolatedDot {
	readonly xPct: number;
	readonly yPct: number;
}

export interface YearsLayoutSeries {
	readonly id: string;
	readonly key: string;
	readonly label: string;
	readonly isEnded: boolean;
	readonly linePath: string;
	readonly areaPath: string;
	readonly municipalityPath: string;
	readonly municipalityIsolated: readonly YearsLayoutIsolatedDot[];
	readonly referencePaths: readonly {
		readonly areaKey: string;
		readonly style: "dotted" | "dotted-wide";
		readonly path: string;
		readonly isolated: readonly YearsLayoutIsolatedDot[];
	}[];
	readonly dots: readonly YearsLayoutDot[];
	readonly endLabel: {
		readonly anchorYPct: number;
		readonly topPct: number;
	} | null;
}

export interface YearsLayoutZone {
	readonly slotIndex: number;
	readonly slotKey: string;
	readonly xPct: number;
	readonly leftPct: number;
	readonly widthPct: number;
	readonly yearPillAlign: "left" | "center" | "right";
}

export interface YearsLayoutXTick {
	readonly label: string;
	readonly xPct: number;
	readonly align: "start" | "center" | "end";
}

export interface YearsPictureLayout {
	readonly scaleMax: number;
	readonly canvasHeightRem: number;
	readonly desktopHeightRem: number;
	readonly gridLines: readonly YearsLayoutGridLine[];
	readonly shortenedGaps: readonly YearsLayoutShortenedGap[];
	readonly zones: readonly YearsLayoutZone[];
	readonly xTicks: readonly YearsLayoutXTick[];
	readonly series: readonly YearsLayoutSeries[];
}

export interface YearsLayoutOptions {
	readonly forceScaleMax?: number;
	readonly compact?: boolean;
	readonly percentSuffix?: string;
}

function round2(n: number): number {
	return Math.round(n * 100) / 100;
}

/** Parse ISO YYYY-MM-DD to UTC epoch milliseconds for proportional date scaling. */
export function parseIsoDateUtc(isoDate: string): number {
	const [y, m, d] = isoDate.split("-").map((p) => Number.parseInt(p, 10));
	if (Number.isNaN(y) || Number.isNaN(m) || Number.isNaN(d)) {
		throw new Error(`Invalid ISO date for chart position: "${isoDate}"`);
	}
	return Date.UTC(y, m - 1, d);
}

/** Order ISO dates chronologically for visual X-axis placement (zero arithmetic in callers). */
export function sortDatesChronologically(dates: readonly string[]): string[] {
	return [...new Set(dates)].sort((a, b) => parseIsoDateUtc(a) - parseIsoDateUtc(b));
}

function chooseScaleMax(maxVal: number, forceScaleMax?: number): { scaleMax: number; step: number } {
	if (forceScaleMax !== undefined) {
		const step = forceScaleMax === 100 ? 20 : forceScaleMax <= 40 ? 10 : 20;
		return { scaleMax: forceScaleMax, step };
	}
	if (maxVal <= 20) return { scaleMax: 20, step: 10 };
	if (maxVal <= 40) return { scaleMax: 40, step: 10 };
	if (maxVal <= 60) return { scaleMax: 60, step: 20 };
	if (maxVal <= 80) return { scaleMax: 80, step: 20 };
	return { scaleMax: 100, step: 20 };
}

function buildHonestPaths(
	points: readonly YearsPointInput[],
	slotIndexByKey: ReadonlyMap<string, number>,
	xForSlot: (idx: number) => number,
	yForVal: (v: number) => number,
	buildArea: boolean,
	shortenedAfterSlots: ReadonlySet<number>,
): {
	linePath: string;
	areaPath: string;
	placed: { slotIndex: number; slotKey: string; xPct: number; yPct: number; valueText: string }[];
	isolated: YearsLayoutIsolatedDot[];
} {
	const lineParts: string[] = [];
	const areaParts: string[] = [];
	const placed: { slotIndex: number; slotKey: string; xPct: number; yPct: number; valueText: string }[] = [];
	const inSegment = new Set<number>();
	let run: { idx: number; x: number; y: number }[] = [];

	const crossesShortenedGap = (fromIdx: number, toIdx: number): boolean => {
		for (let i = fromIdx; i < toIdx; i++) {
			if (shortenedAfterSlots.has(i)) return true;
		}
		return false;
	};

	const flushRun = () => {
		if (run.length >= 2) {
			lineParts.push(
				`M${run[0].x} ${run[0].y}${run
					.slice(1)
					.map((p) => `L${p.x} ${p.y}`)
					.join("")}`,
			);
			if (buildArea) {
				const first = run[0];
				const last = run[run.length - 1];
				areaParts.push(
					`M${first.x} ${first.y}${run
						.slice(1)
						.map((p) => `L${p.x} ${p.y}`)
						.join("")}L${last.x} 100L${first.x} 100Z`,
				);
			}
			for (const p of run) inSegment.add(p.idx);
		}
		run = [];
	};

	for (const pt of points) {
		if (pt.value === null) {
			flushRun();
			continue;
		}
		const slotIndex = slotIndexByKey.get(pt.slotKey);
		if (slotIndex === undefined) {
			flushRun();
			continue;
		}
		const x = xForSlot(slotIndex);
		const y = yForVal(pt.value);
		placed.push({ slotIndex, slotKey: pt.slotKey, xPct: x, yPct: y, valueText: pt.valueText });
		const prev = run.length > 0 ? run[run.length - 1] : null;
		if (!prev || !pt.joined || crossesShortenedGap(prev.idx, slotIndex)) {
			flushRun();
			run = [{ idx: slotIndex, x, y }];
		} else {
			run.push({ idx: slotIndex, x, y });
		}
	}
	flushRun();

	const isolated: YearsLayoutIsolatedDot[] = placed
		.filter((p) => !inSegment.has(p.slotIndex))
		.map((p) => ({ xPct: p.xPct, yPct: p.yPct }));

	return {
		linePath: lineParts.join(""),
		areaPath: areaParts.join(""),
		placed,
		isolated,
	};
}

interface PendingEndLabel {
	readonly seriesIndex: number;
	readonly anchorYPct: number;
	readonly halfHeightPct: number;
	yPct: number;
}

/** Estimate conservative wrapped line count for a right-edge end label at narrowest 320px/200% zoom. */
function estimateEndLabelHeightRem(label: string): number {
	const budget = 6.8;
	const words = label.trim().split(/\s+/).filter(Boolean);
	const charWeight = (ch: string): number => {
		if (/[iljtfrI1.,:;'\-()]/.test(ch)) return 0.58;
		if (/[A-ZÄÖÜMW]/.test(ch)) return 1.15;
		return 0.85;
	};
	const wordWeight = (w: string): number => {
		let sum = 0;
		for (const ch of w) sum += charWeight(ch);
		return sum;
	};

	let lines = 1;
	// First line includes the leading colour swatch or marker shape (~1.7 weighted chars).
	let used = 1.7;
	for (const w of words) {
		const ww = wordWeight(w);
		const sep = used > 0 ? 0.45 : 0;
		if (used + sep + ww <= budget) {
			used += sep + ww;
		} else {
			if (used > 0) lines += 1;
			if (ww > budget) {
				const extra = Math.ceil(ww / budget);
				lines += extra - 1;
				used = ww - (extra - 1) * budget;
			} else {
				used = ww;
			}
		}
	}
	return round2(lines * 1.02 + 0.55);
}

function resolveEndLabelsPct(pending: PendingEndLabel[]): Map<number, number> {
	const out = new Map<number, number>();
	if (pending.length === 0) return out;

	const sorted = [...pending].sort((a, b) => a.anchorYPct - b.anchorYPct || a.seriesIndex - b.seriesIndex);
	const minTop = Math.max(LABEL_MIN_TOP_PCT, sorted[0].halfHeightPct);
	const maxBot = Math.min(LABEL_MAX_TOP_PCT, 100 - sorted[sorted.length - 1].halfHeightPct);

	for (const item of sorted) {
		const lo = Math.max(LABEL_MIN_TOP_PCT, item.halfHeightPct);
		const hi = Math.min(LABEL_MAX_TOP_PCT, 100 - item.halfHeightPct);
		item.yPct = Math.min(hi, Math.max(lo, item.anchorYPct));
	}
	for (let i = 1; i < sorted.length; i++) {
		const minAllowed = sorted[i - 1].yPct + sorted[i - 1].halfHeightPct + sorted[i].halfHeightPct;
		if (sorted[i].yPct < minAllowed) sorted[i].yPct = minAllowed;
	}
	const lastIdx = sorted.length - 1;
	if (sorted[lastIdx].yPct > maxBot) {
		sorted[lastIdx].yPct = maxBot;
		for (let i = lastIdx - 1; i >= 0; i--) {
			const maxAllowed = sorted[i + 1].yPct - sorted[i + 1].halfHeightPct - sorted[i].halfHeightPct;
			if (sorted[i].yPct > maxAllowed) sorted[i].yPct = maxAllowed;
		}
	}
	if (sorted[0].yPct < minTop) {
		// Distribute proportionally by each label's height so multi-line labels never collide.
		const totalSpan = Math.max(0, maxBot - minTop);
		let totalPairs = 0;
		for (let i = 1; i < sorted.length; i++) {
			totalPairs += sorted[i - 1].halfHeightPct + sorted[i].halfHeightPct;
		}
		const scale = totalPairs > 0 ? totalSpan / totalPairs : 0;
		sorted[0].yPct = minTop;
		for (let i = 1; i < sorted.length; i++) {
			sorted[i].yPct = sorted[i - 1].yPct + (sorted[i - 1].halfHeightPct + sorted[i].halfHeightPct) * scale;
		}
	}
	for (const item of sorted) {
		out.set(item.seriesIndex, round2(item.yPct));
	}
	return out;
}

/** Compute complete visual layout for YearsPicture (zero overlap, shortened > 12-year gaps, honest breaks). */
export function computeYearsPictureLayout(
	seriesInput: readonly YearsLayoutSeriesInput[],
	slots: readonly YearsSlotInput[],
	options: YearsLayoutOptions = {},
): YearsPictureLayout {
	const percentSuffix = options.percentSuffix ?? "\u00A0%";
	const compact = Boolean(options.compact);

	let maxVal = 0;
	let activeCount = 0;
	for (const s of seriesInput) {
		if (!s.isEnded && s.ownPoints.some((p) => p.value !== null)) activeCount++;
		for (const p of s.ownPoints) {
			if (p.value !== null && p.value > maxVal) maxVal = p.value;
		}
		for (const p of s.municipalityPoints ?? []) {
			if (p.value !== null && p.value > maxVal) maxVal = p.value;
		}
		for (const ref of s.referenceLines) {
			for (const p of ref.points) {
				if (p.value !== null && p.value > maxVal) maxVal = p.value;
			}
		}
	}

	const { scaleMax, step } = chooseScaleMax(maxVal, options.forceScaleMax);
	const yForVal = (v: number): number => round2(100 - (Math.max(0, Math.min(scaleMax, v)) / scaleMax) * 100);

	const gridLines: YearsLayoutGridLine[] = [];
	for (let v = 0; v <= scaleMax; v += step) {
		gridLines.push({
			value: v,
			topPct: yForVal(v),
			label: v === scaleMax ? `${v}${percentSuffix}` : `${v}`,
		});
	}

	// Build visual X positions, compressing gaps > 12 years and recording hatched regions.
	const times = slots.map((s) => parseIsoDateUtc(s.date));
	const visualPos: number[] = [];
	const rawShortened: { prevIdx: number; nextIdx: number; fromYear: string; toYear: string }[] = [];

	for (let i = 0; i < slots.length; i++) {
		if (i === 0) {
			visualPos.push(0);
			continue;
		}
		const diffYears = (times[i] - times[i - 1]) / MS_PER_YEAR;
		if (diffYears > SHORTEN_THRESHOLD_YEARS) {
			visualPos.push(visualPos[i - 1] + SHORTENED_VISUAL_YEARS);
			rawShortened.push({
				prevIdx: i - 1,
				nextIdx: i,
				fromYear: slots[i - 1].year,
				toYear: slots[i].year,
			});
		} else {
			visualPos.push(visualPos[i - 1] + Math.max(0.25, diffYears));
		}
	}

	const totalVisual = visualPos.length > 0 ? visualPos[visualPos.length - 1] : 0;
	const slotXPcts: number[] = slots.map((_, idx) => {
		if (slots.length <= 1 || totalVisual <= 0) return 50;
		return round2(PAD_LEFT_PCT + (visualPos[idx] / totalVisual) * PLOT_SPAN_PCT);
	});
	const xForSlot = (idx: number): number => slotXPcts[idx] ?? 50;
	const slotIndexByKey = new Map(slots.map((s, idx) => [s.key, idx]));

	const shortenedGaps: YearsLayoutShortenedGap[] = rawShortened.map((g) => {
		const x0 = xForSlot(g.prevIdx);
		const x1 = xForSlot(g.nextIdx);
		const inset = Math.min(1.0, (x1 - x0) * 0.15);
		const leftPct = round2(x0 + inset);
		const widthPct = round2(Math.max(1, x1 - x0 - inset * 2));
		return {
			key: `${g.fromYear}-${g.toYear}`,
			leftPct,
			widthPct,
			fromYear: g.fromYear,
			toYear: g.toYear,
		};
	});

	const zones: YearsLayoutZone[] = slots.map((slot, idx) => {
		const xPct = slotXPcts[idx];
		const leftPct = idx === 0 ? 0 : round2((slotXPcts[idx - 1] + xPct) / 2);
		const rightPct = idx === slots.length - 1 ? 100 : round2((xPct + slotXPcts[idx + 1]) / 2);
		const widthPct = round2(Math.max(0.5, rightPct - leftPct));
		const yearPillAlign: "left" | "center" | "right" = xPct <= 14 ? "right" : xPct >= 86 ? "left" : "center";
		return { slotIndex: idx, slotKey: slot.key, xPct, leftPct, widthPct, yearPillAlign };
	});

	const xTicks: YearsLayoutXTick[] = [];
	if (slots.length === 1) {
		xTicks.push({ label: slots[0].year, xPct: slotXPcts[0], align: "center" });
	} else if (slots.length >= 2) {
		xTicks.push({ label: slots[0].year, xPct: slotXPcts[0], align: "start" });
		const lastIdx = slots.length - 1;
		if (slots[lastIdx].year !== slots[0].year) {
			xTicks.push({ label: slots[lastIdx].year, xPct: slotXPcts[lastIdx], align: "end" });
		}
	}

	const baseRem = compact ? 17.5 : 20;
	let totalLabelHeightRem = 0;
	const labelHeightBySeries = new Map<number, number>();
	for (let sIdx = 0; sIdx < seriesInput.length; sIdx++) {
		const s = seriesInput[sIdx];
		if (s.isEnded || !s.ownPoints.some((p) => p.value !== null)) continue;
		const hRem = Math.max(MIN_LABEL_GAP_REM, estimateEndLabelHeightRem(s.label));
		labelHeightBySeries.set(sIdx, hRem);
		totalLabelHeightRem += hRem;
	}
	const minRequiredRem = activeCount > 1 ? round2(totalLabelHeightRem + 2.0) : baseRem;
	const canvasHeightRem = Math.max(baseRem, minRequiredRem);
	const desktopHeightRem = compact ? canvasHeightRem : Math.max(22.5, canvasHeightRem);

	const shortenedAfterSlots = new Set(rawShortened.map((g) => g.prevIdx));

	const pendingEnds: PendingEndLabel[] = [];
	const preliminary = seriesInput.map((s, sIdx) => {
		const own = buildHonestPaths(s.ownPoints, slotIndexByKey, xForSlot, yForVal, true, shortenedAfterSlots);
		const muni = s.municipalityPoints
			? buildHonestPaths(s.municipalityPoints, slotIndexByKey, xForSlot, yForVal, false, shortenedAfterSlots)
			: null;
		const referencePaths = s.referenceLines.map((ref) => {
			const built = buildHonestPaths(ref.points, slotIndexByKey, xForSlot, yForVal, false, shortenedAfterSlots);
			return {
				areaKey: ref.areaKey,
				style: ref.style,
				path: built.linePath,
				isolated: built.isolated,
			};
		});

		const dots: YearsLayoutDot[] = own.placed.map((p) => ({
			slotIndex: p.slotIndex,
			slotKey: p.slotKey,
			xPct: p.xPct,
			yPct: p.yPct,
			valueText: p.valueText,
			valAlign: p.xPct <= 14 ? "right" : p.xPct >= 86 ? "left" : "center",
			valBelow: p.yPct <= 16,
		}));

		const lastDot = dots[dots.length - 1] ?? null;
		if (!s.isEnded && lastDot) {
			const hRem = labelHeightBySeries.get(sIdx) ?? MIN_LABEL_GAP_REM;
			const halfHeightPct = round2((hRem / 2 / canvasHeightRem) * 100);
			pendingEnds.push({ seriesIndex: sIdx, anchorYPct: lastDot.yPct, halfHeightPct, yPct: lastDot.yPct });
		}

		return {
			id: s.id,
			key: s.key,
			label: s.label,
			isEnded: s.isEnded,
			linePath: own.linePath,
			areaPath: own.areaPath,
			municipalityPath: muni?.linePath ?? "",
			municipalityIsolated: muni?.isolated ?? [],
			referencePaths,
			dots,
			anchorYPct: lastDot ? lastDot.yPct : null,
		};
	});

	const resolvedEnds = resolveEndLabelsPct(pendingEnds);

	const series: YearsLayoutSeries[] = preliminary.map((item, sIdx) => {
		const resolvedTop = resolvedEnds.get(sIdx);
		const endedTop =
			item.isEnded && item.anchorYPct !== null
				? round2(Math.min(LABEL_MAX_TOP_PCT, Math.max(LABEL_MIN_TOP_PCT, item.anchorYPct)))
				: undefined;
		const topPct = resolvedTop ?? endedTop;
		return {
			id: item.id,
			key: item.key,
			label: item.label,
			isEnded: item.isEnded,
			linePath: item.linePath,
			areaPath: item.areaPath,
			municipalityPath: item.municipalityPath,
			municipalityIsolated: item.municipalityIsolated,
			referencePaths: item.referencePaths,
			dots: item.dots,
			endLabel: topPct !== undefined && item.anchorYPct !== null ? { anchorYPct: item.anchorYPct, topPct } : null,
		};
	});

	return {
		scaleMax,
		canvasHeightRem,
		desktopHeightRem,
		gridLines,
		shortenedGaps,
		zones,
		xTicks,
		series,
	};
}

/** Generate exact pure-CSS :has() rules for the active series and slot counts (zero JS required). */
export function buildYearsPictureStateCss(
	seriesCountOrLayout: number | readonly YearsLayoutSeries[],
	slotCount: number,
): string {
	const seriesList = typeof seriesCountOrLayout === "number" ? null : seriesCountOrLayout;
	const seriesCount = typeof seriesCountOrLayout === "number" ? seriesCountOrLayout : seriesCountOrLayout.length;
	const rules: string[] = [];
	for (let i = 0; i < seriesCount; i++) {
		rules.push(
			`.yp-root:has([data-yp-p="${i}"]:checked) .yp-s:not([data-yp-s="${i}"]){--wa-party-color:var(--arbo-border-strong);opacity:.38}`,
			`.yp-root:has([data-yp-p="${i}"]:checked) :is(.yp-s,.yp-dot,.yp-iso-dot)[data-yp-s="${i}"]{display:block}`,
			`.yp-root:has([data-yp-p="${i}"]:checked) .yp-s[data-yp-s="${i}"] :is(.yp-rf,.yp-mu,.yp-ar){display:block}`,
			`.yp-root:has([data-yp-p="${i}"]:checked) .yp-s[data-yp-s="${i}"] .yp-ln{stroke-width:3.4}`,
			`.yp-root:has([data-yp-p="${i}"]:checked) .yp-val[data-yp-s="${i}"]{visibility:visible}`,
			`.yp-root:has([data-yp-p="${i}"]:checked) .yp-end[data-yp-s="${i}"]{display:block;color:var(--ink);font-weight:700}`,
			`.yp-root:has([data-yp-p="${i}"]:checked) .yp-end:not([data-yp-s="${i}"]){display:none}`,
			`.yp-root:has([data-yp-p="${i}"]:checked) [data-yp-leg-own]{display:inline-flex}`,
		);
		const s = seriesList?.[i];
		if (!s || s.municipalityPath || s.municipalityIsolated.length > 0) {
			rules.push(`.yp-root:has([data-yp-p="${i}"]:checked) [data-yp-leg-mu]{display:inline-flex}`);
		}
		if (s) {
			for (const ref of s.referencePaths) {
				if (ref.path || ref.isolated.length > 0) {
					rules.push(
						`.yp-root:has([data-yp-p="${i}"]:checked) [data-yp-leg-ref="${ref.areaKey}"]{display:inline-flex}`,
					);
				}
			}
		}
	}
	for (let j = 0; j < slotCount; j++) {
		rules.push(
			`.yp-root:has(.yp-y[data-yp-y="${j}"]:checked) :is(.yp-cur,.yp-val,.yp-yl,.yp-ro)[data-yp-y="${j}"]{display:block}`,
			`.yp-root:has(.yp-y[data-yp-y="${j}"]:checked) .yp-dot[data-yp-y="${j}"]{width:13px;height:13px;margin:-6.5px;border:2px solid var(--surface);z-index:2}`,
		);
	}
	return rules.join("\n");
}
