<script lang="ts">
// Build-time overview chart across all fiscal years of status actual or plan
// (requirements 3 & 5, M3). Places every integer year from min..max on the
// x-axis so missing years leave an empty slot; maps result marks to fill and
// plan marks to outline; draws both where a year has both; links every present
// year's column to the year's page or the level in that year when `href` is
// given, with a visible focus indicator. Imports no catalogue or formatter.
import { scaleBand, scaleLinear } from "d3-scale";
import { type LabelSpan, placeInRow } from "../lib/label-rows.ts";

type ChartSlot = "1" | "2" | "3" | "4" | "5" | "6" | "7" | "8" | "other" | "unassigned" | "neutral";

export interface OverviewChartSlotInput {
	year: number;
	present: boolean;
	href?: string;
	actualExpenses: number | null;
	actualShort: string | null;
	plannedExpenses: number | null;
	plannedShort: string | null;
	planningExpenses?: number | null;
	planningShort?: string | null;
	bestIncome?: number | null;
	bestIncomeShort?: string | null;
	bestResult?: number | null;
	bestResultShort?: string | null;
	bestBasis?: "actual" | "plan" | "planning" | null;
	hasHeldBack: boolean;
	heldBackText: string | null;
	hasCorrected?: boolean;
	correctedText?: string | null;
	compositionChanged?: boolean;
	compositionText?: string | null;
	missingNote?: string | null;
	markAlt: string;
}

export interface OverviewChartCensusBreak {
	year: number;
	label: string;
}

export interface OverviewChartYTick {
	value: number;
	label: string;
}

export interface OverviewChartBreakNote {
	year: number;
	text: string;
}

interface Props {
	idPrefix: string;
	captionTitle: string;
	altSentence: string;
	/** Optional one-sentence description rendered below the caption. */
	description?: string;
	legendActual: string;
	/** Optional legend entry for planned bars (omitted on actual-only series). */
	legendPlanned?: string;
	legendPlanning?: string;
	hasAnyPlanning?: boolean;
	legendHeldBack?: string;
	hasAnyHeldBack?: boolean;
	legendCorrected?: string;
	hasAnyCorrected?: boolean;
	legendComposition?: string;
	hasAnyCompositionChange?: boolean;
	/** Optional plain-text summary below the SVG listing years with changed composition (e.g. Neu-M4). */
	compositionNote?: string;
	/** Optional plain-text summary below the SVG explaining empty bars for missing years (e.g. Neu-M3). */
	emptyBarsNote?: string;
	/** Optional census-break vertical dividers positioned between `year - 1` and `year`. */
	censusBreaks?: readonly OverviewChartCensusBreak[];
	legendCensusBreak?: string;
	/** Optional verbatim break sentences rendered directly below the chart. */
	breakNotes?: readonly OverviewChartBreakNote[];
	/** Optional pre-formatted y-axis reference ticks (left axis + light gridlines). */
	yTicks?: readonly OverviewChartYTick[];
	/** Shorter layout for compact multi-chart grids. */
	compact?: boolean;
	/** Colour slot for the chart's bars and legend ("neutral" for root, area slot below). */
	colorSlot?: ChartSlot;
	/** Two-panel mode on root trend page: income + expenses above, signed result below. */
	showIncomeAndResult?: boolean;
	panelIncomeExpensesLabel?: string;
	panelResultLabel?: string;
	legendIncome?: string;
	legendExpenses?: string;
	legendSurplus?: string;
	legendDeficit?: string;
	slots: readonly OverviewChartSlotInput[];
}

const {
	idPrefix,
	captionTitle,
	altSentence,
	description,
	legendActual,
	legendPlanned,
	legendPlanning,
	hasAnyPlanning = false,
	legendHeldBack,
	hasAnyHeldBack = false,
	legendComposition,
	hasAnyCompositionChange = false,
	compositionNote,
	emptyBarsNote,
	censusBreaks = [],
	legendCensusBreak,
	breakNotes = [],
	yTicks = [],
	compact = false,
	colorSlot = "neutral",
	showIncomeAndResult = false,
	panelIncomeExpensesLabel,
	panelResultLabel,
	legendIncome,
	legendExpenses,
	legendSurplus,
	legendDeficit,
	slots,
}: Props = $props();

const TOP_PANEL_HEIGHT_DESK = 148;
const PANEL_GAP_DESK = 42;
const RESULT_PANEL_HEIGHT_DESK = 104;
const NARROW_WIDTH = 390;
const TOP_PANEL_HEIGHT_NARROW = 116;
const PANEL_GAP_NARROW = 40;
const RESULT_PANEL_HEIGHT_NARROW = 82;

function selectYearTickIndices(
	slotYears: readonly number[],
	tickBoxes: readonly { left: number; right: number }[],
	minGap: number,
	preferFiveYearOnDesktop: boolean,
): Set<number> {
	const n = slotYears.length;
	if (n === 0) return new Set();
	if (n === 1) return new Set([0]);

	if (preferFiveYearOnDesktop) {
		const picked = new Set<number>([0, n - 1]);
		const lastLeft = tickBoxes[n - 1]?.left ?? 0;
		let prevRight = tickBoxes[0]?.right ?? 0;
		for (let i = 1; i < n - 1; i += 1) {
			if (slotYears[i] % 5 !== 0) continue;
			const box = tickBoxes[i];
			if (box.left - prevRight >= minGap && lastLeft - box.right >= minGap) {
				picked.add(i);
				prevRight = box.right;
			}
		}
		return picked;
	}

	// Step 1: label every year when there is room.
	let allFit = true;
	for (let i = 1; i < n; i += 1) {
		if (tickBoxes[i].left - tickBoxes[i - 1].right < minGap) {
			allFit = false;
			break;
		}
	}
	if (allFit) return new Set(Array.from({ length: n }, (_, i) => i));

	// Step 2+: try every second year, then wider steps if needed, always keeping first and last.
	for (let step = 2; step < n; step += 1) {
		const idxs = [0];
		const lastLeft = tickBoxes[n - 1]?.left ?? 0;
		for (let i = step; i < n - 1; i += step) {
			const prevRight = tickBoxes[idxs[idxs.length - 1]]?.right ?? 0;
			const box = tickBoxes[i];
			if (box.left - prevRight >= minGap && lastLeft - box.right >= minGap) {
				idxs.push(i);
			}
		}
		idxs.push(n - 1);
		let ok = true;
		for (let k = 1; k < idxs.length; k += 1) {
			if (tickBoxes[idxs[k]].left - tickBoxes[idxs[k - 1]].right < minGap) {
				ok = false;
				break;
			}
		}
		if (ok) return new Set(idxs);
	}
	return new Set([0, n - 1]);
}

function wrapPanelHeading(text: string | undefined, maxChars: number): string[] {
	if (!text) return [];
	const trimmed = text.trim();
	if (trimmed.length <= maxChars) return [trimmed];
	const words = trimmed.split(/\s+/).filter(Boolean);
	if (words.length <= 1) return [trimmed];
	const lines: string[] = [];
	let cur = "";
	for (const w of words) {
		if (!cur) cur = w;
		else if (cur.length + 1 + w.length <= maxChars) cur = `${cur} ${w}`;
		else {
			lines.push(cur);
			cur = w;
		}
	}
	if (cur) lines.push(cur);
	return lines;
}

const hasLinks = $derived(slots.some((s) => s.present && Boolean(s.href)));

function buildChartLayout(isNarrow: boolean) {
	const values: number[] = [0];
	const resultValues: number[] = [0];
	for (const slot of slots) {
		if (slot.actualExpenses !== null) values.push(slot.actualExpenses);
		if (slot.plannedExpenses !== null) values.push(slot.plannedExpenses);
		if (slot.planningExpenses != null) values.push(slot.planningExpenses);
		if (showIncomeAndResult) {
			if (slot.bestIncome != null) values.push(slot.bestIncome);
			if (slot.bestResult != null) resultValues.push(slot.bestResult);
		}
	}
	for (const yt of yTicks) {
		values.push(yt.value);
	}
	const minVal = Math.min(0, ...values);
	const maxVal = Math.max(1, ...values);
	const slotCount = Math.max(1, slots.length);

	const maxTickLen = yTicks.length > 0 ? Math.max(...yTicks.map((t) => t.label.length)) : 0;
	const padLeft =
		yTicks.length === 0
			? isNarrow
				? 18
				: 22
			: isNarrow
				? compact || slotCount > 12
					? Math.max(84, Math.ceil(maxTickLen * 14.2) + 14)
					: Math.max(64, Math.ceil(maxTickLen * 10.6) + 12)
				: Math.max(66, Math.ceil(maxTickLen * 8.4) + 14);
	const padRight = isNarrow ? (compact || slotCount > 12 ? 24 : 14) : 22;
	const minSlotWidth = compact ? (slotCount > 12 ? 22 : 42) : slotCount > 12 ? 32 : 58;
	const minWidth = compact ? 420 : 560;
	const width = isNarrow ? NARROW_WIDTH : Math.max(minWidth, padLeft + padRight + slotCount * minSlotWidth);

	const xScale = scaleBand<number>()
		.domain(slots.map((s) => s.year))
		.range([padLeft, width - padRight])
		.paddingInner(isNarrow ? 0.2 : 0.24)
		.paddingOuter(isNarrow ? 0.06 : 0.1);

	const bandW = xScale.bandwidth();

	// Place census break labels with horizontal clamping and up to three rows so three overlapping breaks never collide.
	const breakCharW = isNarrow ? 12.2 : 7.6;
	const breakRows: LabelSpan[][] = [[], [], []];
	const breakLines = censusBreaks
		.map((brk) => {
			const currX = xScale(brk.year);
			const prevX = xScale(brk.year - 1);
			if (currX === undefined || prevX === undefined) return null;
			const x = Math.round(((prevX + bandW + currX) / 2) * 10) / 10;
			const halfW = Math.ceil((brk.label.length * breakCharW) / 2) + 6;
			const labelX = Math.round(Math.max(halfW + 4, Math.min(width - halfW - 4, x)) * 10) / 10;
			const rowIdx = placeInRow(breakRows, { left: labelX - halfW, right: labelX + halfW });
			const labelY = isNarrow ? 22 + rowIdx * 26 : 16 + rowIdx * 19;
			return { year: brk.year, label: brk.label, x, labelX, labelY };
		})
		.filter(
			(entry): entry is { year: number; label: string; x: number; labelX: number; labelY: number } => entry !== null,
		);
	const usedBreakRows = breakRows.filter((row) => row.length > 0).length;
	const breakPadTop =
		usedBreakRows >= 3 ? (isNarrow ? 90 : 66) : usedBreakRows === 2 ? (isNarrow ? 64 : 48) : isNarrow ? 38 : 34;

	const topHeadingLines = isNarrow
		? wrapPanelHeading(panelIncomeExpensesLabel, 24)
		: panelIncomeExpensesLabel
			? [panelIncomeExpensesLabel]
			: [];
	const resultHeadingLines = isNarrow
		? wrapPanelHeading(panelResultLabel, 24)
		: panelResultLabel
			? [panelResultLabel]
			: [];
	const topHeadExtra = Math.max(0, topHeadingLines.length - 1) * 20;
	const resultHeadExtra = Math.max(0, resultHeadingLines.length - 1) * 20;
	const padTop = isNarrow
		? showIncomeAndResult
			? 46 + topHeadExtra
			: censusBreaks.length > 0
				? breakPadTop
				: 32
		: showIncomeAndResult
			? 44
			: censusBreaks.length > 0
				? breakPadTop
				: compact
					? 28
					: 34;
	const padBottom = isNarrow ? 38 : 42;

	const topPanelH = isNarrow ? TOP_PANEL_HEIGHT_NARROW : TOP_PANEL_HEIGHT_DESK;
	const panelGap = (isNarrow ? PANEL_GAP_NARROW : PANEL_GAP_DESK) + resultHeadExtra;
	const resPanelH = isNarrow ? RESULT_PANEL_HEIGHT_NARROW : RESULT_PANEL_HEIGHT_DESK;
	const extraBreakHeight = usedBreakRows >= 3 ? (isNarrow ? 34 : 20) : usedBreakRows === 2 ? (isNarrow ? 14 : 8) : 0;
	const height = showIncomeAndResult
		? padTop + topPanelH + panelGap + resPanelH + padBottom
		: (isNarrow ? (compact ? 196 : 204) : compact ? 210 : 234) + extraBreakHeight;

	const topBottomY = showIncomeAndResult ? padTop + topPanelH : height - padBottom;
	const yScale = scaleLinear().domain([minVal, maxVal]).range([topBottomY, padTop]).nice();
	const zeroY = Math.round(yScale(0) * 10) / 10;

	const resultPanelTop = topBottomY + panelGap;
	const resultPanelBottom = resultPanelTop + resPanelH;
	const minRes = Math.min(0, ...resultValues);
	const maxRes = Math.max(0, ...resultValues);
	const resDomainMin = minRes === 0 && maxRes === 0 ? -1 : minRes;
	const resDomainMax = minRes === 0 && maxRes === 0 ? 1 : maxRes;
	const resScale = scaleLinear().domain([resDomainMin, resDomainMax]).range([resultPanelBottom, resultPanelTop]).nice();
	const resultZeroY = Math.round(resScale(0) * 10) / 10;
	const maxSingleW = isNarrow ? 26 : compact ? 22 : 28;
	const maxPairBarW = isNarrow ? 16 : 18;
	const pairGap = isNarrow ? 2 : 3;
	const sparseTicks = slots.length > 12;

	// Compute each tick's final anchor and bounding box BEFORE selecting non-overlapping ticks so edge
	// clamping never pushes the first or last label into its neighbour.
	// On narrow multi-year charts (> 12 slots), size each four-digit year slot for the 18.5 px mobile
	// font + WCAG 1.4.12 0.12 em letter-spacing (~50 SVG units) so >= 4 labels fit cleanly without touch.
	const tickLabelW = isNarrow ? (slots.length > 12 ? 52 : 42) : 34;
	const minTickGap = isNarrow ? (slots.length > 12 ? 8 : 6) : 6;
	const tickCenters = slots.map((s) => Math.round(((xScale(s.year) ?? padLeft) + bandW / 2) * 10) / 10);
	const leftTickBound = yTicks.length > 0 ? padLeft : 4;
	const tickPlacements = tickCenters.map((cx, idx) => {
		let tickX = cx;
		let tickAnchor: "start" | "middle" | "end" = "middle";
		if (isNarrow) {
			if (idx === 0 && cx - tickLabelW / 2 < leftTickBound) {
				tickAnchor = "start";
				tickX = leftTickBound;
			} else if (idx === slots.length - 1 && cx + tickLabelW / 2 > width - 4) {
				tickAnchor = "end";
				tickX = width - 4;
			}
		}
		const left = tickAnchor === "start" ? tickX : tickAnchor === "end" ? tickX - tickLabelW : tickX - tickLabelW / 2;
		return { tickX, tickAnchor, left, right: left + tickLabelW };
	});
	const shownTickIndices = selectYearTickIndices(
		slots.map((s) => s.year),
		tickPlacements,
		minTickGap,
		!isNarrow && sparseTicks,
	);

	const placedWarns: { x: number; y: number }[] = [];

	const items = slots.map((slot, idx) => {
		const gx = xScale(slot.year) ?? padLeft;
		const centerX = tickCenters[idx];
		const hasActual = slot.present && slot.actualExpenses !== null;
		const hasPlanned = slot.present && slot.plannedExpenses !== null;
		const hasPlanning = slot.present && slot.planningExpenses != null;
		const hasBoth = hasActual && hasPlanned;

		const makeBarWithScale = (scale: (value: number) => number, axisY: number, val: number, x: number, w: number) => {
			const yVal = scale(val);
			if (val < 0) {
				const barH = Math.max(4, yVal - axisY);
				return {
					x: Math.round(x * 10) / 10,
					y: axisY,
					width: Math.round(w * 10) / 10,
					height: Math.round(barH * 10) / 10,
				};
			}
			const barH = Math.max(val === 0 ? 2 : 4, axisY - yVal);
			const top = axisY - barH;
			return {
				x: Math.round(x * 10) / 10,
				y: Math.round(top * 10) / 10,
				width: Math.round(w * 10) / 10,
				height: Math.round(barH * 10) / 10,
			};
		};
		const makeBar = (val: number, x: number, w: number) => makeBarWithScale(yScale, zeroY, val, x, w);

		let actualBar: { x: number; y: number; width: number; height: number } | null = null;
		let plannedBar: { x: number; y: number; width: number; height: number } | null = null;
		let planningBar: { x: number; y: number; width: number; height: number } | null = null;
		let incomeBar: {
			x: number;
			y: number;
			width: number;
			height: number;
			basis: "actual" | "plan" | "planning";
		} | null = null;
		let resultBar: {
			x: number;
			y: number;
			width: number;
			height: number;
			basis: "actual" | "plan" | "planning";
			isNegative: boolean;
		} | null = null;

		const singleBarW = isNarrow
			? Math.min(maxSingleW, Math.max(5, bandW * 0.72))
			: compact
				? Math.min(maxSingleW, Math.max(8, bandW * 0.68))
				: Math.min(maxSingleW, Math.max(10, bandW * 0.65));

		if (showIncomeAndResult) {
			const basis: "actual" | "plan" | "planning" =
				slot.bestBasis ?? (hasActual ? "actual" : hasPlanned ? "plan" : "planning");
			const bestExp = hasActual
				? slot.actualExpenses
				: hasPlanned
					? slot.plannedExpenses
					: hasPlanning
						? (slot.planningExpenses ?? null)
						: null;
			const bestInc = slot.present && slot.bestIncome != null ? slot.bestIncome : null;
			const bestRes = slot.present && slot.bestResult != null ? slot.bestResult : null;

			if (bestInc !== null && bestExp !== null) {
				const bw = Math.min(maxPairBarW, Math.max(isNarrow ? 4 : 7, (bandW - pairGap) / 2));
				const startX = gx + (bandW - (bw * 2 + pairGap)) / 2;
				incomeBar = { ...makeBar(bestInc, startX, bw), basis };
				const expRect = makeBar(bestExp, startX + bw + pairGap, bw);
				if (basis === "actual") actualBar = expRect;
				else if (basis === "plan") plannedBar = expRect;
				else planningBar = expRect;
			} else if (bestExp !== null) {
				const expRect = makeBar(bestExp, gx + (bandW - singleBarW) / 2, singleBarW);
				if (basis === "actual") actualBar = expRect;
				else if (basis === "plan") plannedBar = expRect;
				else planningBar = expRect;
			} else if (bestInc !== null) {
				incomeBar = { ...makeBar(bestInc, gx + (bandW - singleBarW) / 2, singleBarW), basis };
			}

			if (bestRes !== null) {
				const resW = Math.min(maxSingleW, Math.max(isNarrow ? 5 : 10, bandW * 0.62));
				resultBar = {
					...makeBarWithScale(resScale, resultZeroY, bestRes, gx + (bandW - resW) / 2, resW),
					basis,
					isNegative: bestRes < 0,
				};
			}
		} else if (hasBoth && slot.actualExpenses !== null && slot.plannedExpenses !== null) {
			const bw = Math.min(maxPairBarW, Math.max(isNarrow ? 4 : 8, (bandW - pairGap) / 2));
			const startX = gx + (bandW - (bw * 2 + pairGap)) / 2;
			actualBar = makeBar(slot.actualExpenses, startX, bw);
			plannedBar = makeBar(slot.plannedExpenses, startX + bw + pairGap, bw);
		} else if (hasActual && slot.actualExpenses !== null) {
			actualBar = makeBar(slot.actualExpenses, gx + (bandW - singleBarW) / 2, singleBarW);
		} else if (hasPlanned && slot.plannedExpenses !== null) {
			plannedBar = makeBar(slot.plannedExpenses, gx + (bandW - singleBarW) / 2, singleBarW);
		} else if (hasPlanning && slot.planningExpenses != null) {
			planningBar = makeBar(slot.planningExpenses, gx + (bandW - singleBarW) / 2, singleBarW);
		}

		const topY = Math.min(
			incomeBar?.y ?? zeroY,
			actualBar?.y ?? zeroY,
			plannedBar?.y ?? zeroY,
			planningBar?.y ?? zeroY,
		);
		let warnY = Math.round(Math.max(16, topY - 6) * 10) / 10;
		const hasMark =
			Boolean(slot.hasHeldBack && slot.heldBackText) || Boolean(slot.compositionChanged && slot.compositionText);
		if (hasMark) {
			for (const prev of placedWarns) {
				if (Math.abs(centerX - prev.x) < 16 && Math.abs(warnY - prev.y) < 16) {
					warnY = Math.max(15, prev.y - 16);
				}
			}
			placedWarns.push({ x: centerX, y: warnY });
		}
		const showTick = shownTickIndices.has(idx);
		const phoneHideTick = false;
		const { tickX, tickAnchor } = tickPlacements[idx];
		const hitX = Math.round(Math.max(2, gx - 2) * 10) / 10;
		const hitWidth = Math.round(Math.min(width - hitX - 2, bandW + 4) * 10) / 10;

		return {
			slot,
			centerX,
			tickX,
			tickAnchor,
			phoneHideTick,
			hitX,
			hitWidth,
			incomeBar,
			actualBar,
			plannedBar,
			planningBar,
			resultBar,
			warnY,
			showTick,
		};
	});

	const compositionBreakLines = slots
		.filter((s) => s.present && s.compositionChanged)
		.map((s) => {
			const currX = xScale(s.year);
			const prevX = xScale(s.year - 1);
			if (currX === undefined || prevX === undefined) return null;
			const x = Math.round(((prevX + bandW + currX) / 2) * 10) / 10;
			return { year: s.year, x };
		})
		.filter((entry): entry is { year: number; x: number } => entry !== null);

	const rawGridTicks = yTicks.map((yt) => ({
		value: yt.value,
		label: yt.label,
		y: Math.round(yScale(yt.value) * 10) / 10,
	}));
	// Filter dense y-axis ticks in narrow view so adjacent labels stay at least 20 units apart.
	let gridTicks = rawGridTicks;
	if (isNarrow && rawGridTicks.length > 2) {
		const sorted = [...rawGridTicks].sort((a, b) => b.y - a.y);
		const kept = [sorted[0]];
		const topTick = sorted[sorted.length - 1];
		for (let i = 1; i < sorted.length - 1; i += 1) {
			const prev = kept[kept.length - 1];
			if (prev.y - sorted[i].y >= 22 && sorted[i].y - topTick.y >= 22) {
				kept.push(sorted[i]);
			}
		}
		if (kept[kept.length - 1].value !== topTick.value) kept.push(topTick);
		gridTicks = kept;
	}

	const gridPath = gridTicks
		.filter((gt) => gt.value !== 0)
		.map((gt) => `M${Math.round(padLeft - 4)},${Math.round(gt.y)}H${Math.round(width - padRight + 4)}`)
		.join("");
	const breakLinesPath = breakLines
		.map((b) => `M${Math.round(b.x)},${Math.round(padTop - 6)}V${Math.round(height - padBottom + 4)}`)
		.join("");

	return {
		width,
		height,
		padLeft,
		padRight,
		padTop,
		padBottom,
		zeroY,
		resultPanelTop,
		resultZeroY,
		topHeadingLines,
		resultHeadingLines,
		resultHeadExtra,
		items,
		breakLines,
		breakLinesPath,
		compositionBreakLines,
		gridTicks,
		gridPath,
	};
}

const layout = $derived.by(() => buildChartLayout(false));
const narrowLayout = $derived.by(() => buildChartLayout(true));
const isSimpleActualOnlyNarrow = $derived(
	!hasLinks &&
		!showIncomeAndResult &&
		!hasAnyPlanning &&
		!hasAnyHeldBack &&
		!hasAnyCompositionChange &&
		!narrowLayout.items.some((i) => i.plannedBar || i.planningBar || (!i.slot.present && i.slot.missingNote)),
);

const showPlanningLegend = $derived(
	Boolean(legendPlanning) && (hasAnyPlanning || slots.some((s) => s.present && s.planningExpenses != null)),
);
const capId = $derived(`${idPrefix}-cap`);
const titleId = $derived(`${idPrefix}-title`);
const descId = $derived(`${idPrefix}-desc`);
</script>

{#snippet slotMarks(item: (typeof layout.items)[number], chartLayout: typeof layout, patPrefix: string)}
	{#if item.incomeBar}
		<rect
			class={`year-bar is-income-series is-${item.incomeBar.basis}`}
			data-bar-kind="income"
			x={item.incomeBar.x}
			y={item.incomeBar.y}
			width={item.incomeBar.width}
			height={item.incomeBar.height}
			rx="2"
		/>
		<rect
			class="year-bar-hatch"
			data-income-pattern
			x={item.incomeBar.x}
			y={item.incomeBar.y}
			width={item.incomeBar.width}
			height={item.incomeBar.height}
			rx="2"
			fill={`url(#${patPrefix}-inc-${item.incomeBar.basis === "actual" ? "actual" : "outline"})`}
			pointer-events="none"
		/>
	{/if}
	{#if item.actualBar}
		<rect
			class="year-bar is-actual"
			data-bar-kind={showIncomeAndResult ? "actual" : undefined}
			x={item.actualBar.x}
			y={item.actualBar.y}
			width={item.actualBar.width}
			height={item.actualBar.height}
			rx="2"
		/>
	{/if}
	{#if item.plannedBar}
		<rect
			class="year-bar is-plan"
			data-bar-kind="plan"
			x={item.plannedBar.x}
			y={item.plannedBar.y}
			width={item.plannedBar.width}
			height={item.plannedBar.height}
			rx="2"
		/>
	{/if}
	{#if item.planningBar}
		<rect
			class="year-bar is-planning"
			data-bar-kind="planning"
			x={item.planningBar.x}
			y={item.planningBar.y}
			width={item.planningBar.width}
			height={item.planningBar.height}
			rx="2"
		/>
	{/if}
	{#if item.resultBar}
		<rect
			class={`year-bar is-${item.resultBar.basis}${item.resultBar.isNegative ? "" : " is-income-series"}`}
			data-bar-kind="result"
			data-result-sign={item.resultBar.isNegative ? "negative" : "positive"}
			x={item.resultBar.x}
			y={item.resultBar.y}
			width={item.resultBar.width}
			height={item.resultBar.height}
			rx="2"
		/>
		{#if !item.resultBar.isNegative}
			<rect
				class="year-bar-hatch"
				data-income-pattern
				x={item.resultBar.x}
				y={item.resultBar.y}
				width={item.resultBar.width}
				height={item.resultBar.height}
				rx="2"
				fill={`url(#${patPrefix}-inc-${item.resultBar.basis === "actual" ? "actual" : "outline"})`}
				pointer-events="none"
			/>
		{/if}
	{/if}
	{#if item.slot.hasHeldBack && item.slot.heldBackText}
		<g data-held-back-mark>
			<title>{item.slot.heldBackText}</title>
			<text class="year-warn" x={item.centerX} y={item.warnY} text-anchor="middle">⚠</text>
		</g>
	{/if}
	{#if item.slot.compositionChanged && item.slot.compositionText}
		<g data-composition-mark={item.slot.year}>
			<title>{item.slot.compositionText}</title>
			<text class="year-composition" x={item.centerX} y={item.warnY} text-anchor="middle">≠</text>
		</g>
	{/if}
	{#if !item.slot.present && item.slot.missingNote}
		<g data-missing-bar={item.slot.year}>
			<title>{item.slot.markAlt}</title>
			<text class="year-missing-mark" x={item.centerX} y={chartLayout.zeroY - 6} text-anchor="middle">–</text>
		</g>
	{/if}
	{#if item.showTick}
		<text class="year-tick tnum" x={item.tickX} y={chartLayout.height - 12} text-anchor={item.tickAnchor}>
			{item.slot.year}
		</text>
	{/if}
{/snippet}

<figure class={`years-chart slot-${colorSlot}${compact ? " is-compact" : ""}`} data-years-chart data-slot={colorSlot}>
	<figcaption id={capId}>
		<strong class="cap-title">{captionTitle}</strong>
		<span class="chart-legend" data-years-legend>
			{#if showIncomeAndResult && legendIncome && legendExpenses}
				<span class="leg-item"
					><span class="leg-swatch is-actual is-income-series" aria-hidden="true"></span>{legendIncome}</span
				>
				<span class="leg-item"><span class="leg-swatch is-actual" aria-hidden="true"></span>{legendExpenses}</span>
			{/if}
			<span class="leg-item"><span class="leg-swatch is-actual" aria-hidden="true"></span>{legendActual}</span>
			{#if legendPlanned}
				<span class="leg-item"><span class="leg-swatch is-plan" aria-hidden="true"></span>{legendPlanned}</span>
			{/if}
			{#if showPlanningLegend && legendPlanning}
				<span class="leg-item"><span class="leg-swatch is-planning" aria-hidden="true"></span>{legendPlanning}</span>
			{/if}
			{#if showIncomeAndResult && legendSurplus && legendDeficit}
				<span class="leg-item"
					><span class="leg-swatch is-actual is-income-series" aria-hidden="true"></span>{legendSurplus}</span
				>
				<span class="leg-item"><span class="leg-swatch is-actual" aria-hidden="true"></span>{legendDeficit}</span>
			{/if}
			{#if hasAnyHeldBack && legendHeldBack}
				<span class="leg-item"><span class="leg-warn" aria-hidden="true">⚠</span>{legendHeldBack}</span>
			{/if}
			{#if hasAnyCompositionChange && legendComposition}
				<span class="leg-item" data-composition-legend>
					<span class="leg-composition" aria-hidden="true">≠</span>{legendComposition}
				</span>
			{/if}
			{#if layout.breakLines.length > 0 && legendCensusBreak}
				<span class="leg-item" data-census-break-legend>
					<span class="leg-census-break" aria-hidden="true"></span>{legendCensusBreak}
				</span>
			{/if}
		</span>
	</figcaption>
	{#if description}
		<p class="chart-desc">{description}</p>
	{/if}

	<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
	<!-- biome-ignore lint/a11y/noNoninteractiveTabindex: keyboard-focusable scroll container for wide year series (WCAG 2.1.1) -->
	<section class="chart-scroll" tabindex="0" aria-labelledby={capId}>
		<svg
			class="years-svg-desktop"
			viewBox={`0 0 ${layout.width} ${layout.height}`}
			role={hasLinks ? undefined : "img"}
			data-years-svg={hasLinks ? idPrefix : undefined}
			aria-labelledby={`${titleId} ${descId}`}
		>
			<title id={titleId}>{captionTitle}</title>
			<desc id={descId}>{altSentence}</desc>
			{#if showIncomeAndResult}
				<defs>
					<pattern
						id={`${idPrefix}-inc-actual`}
						width="6"
						height="6"
						patternUnits="userSpaceOnUse"
						patternTransform="rotate(45)"
					>
						<line x1="0" y1="0" x2="0" y2="6" class="inc-hatch-actual" />
					</pattern>
					<pattern
						id={`${idPrefix}-inc-outline`}
						width="6"
						height="6"
						patternUnits="userSpaceOnUse"
						patternTransform="rotate(45)"
					>
						<line x1="0" y1="0" x2="0" y2="6" class="inc-hatch-outline" />
					</pattern>
				</defs>
			{/if}

			{#if layout.gridPath}
				<path d={layout.gridPath} class="chart-grid" />
			{/if}
			{#each layout.gridTicks as gt (gt.value)}
				<text class="y-tick tnum" x={layout.padLeft - 8} y={gt.y + 4}>{gt.label}</text>
			{/each}

			{#if showIncomeAndResult && panelIncomeExpensesLabel}
				<text class="panel-heading" x={layout.padLeft} y={18}>{panelIncomeExpensesLabel}</text>
			{/if}

			<line
				x1={layout.padLeft - 8}
				x2={layout.width - layout.padRight + 8}
				y1={layout.zeroY}
				y2={layout.zeroY}
				class="chart-axis"
			/>

			{#if showIncomeAndResult}
				{#if panelResultLabel}
					<text class="panel-heading" x={layout.padLeft} y={layout.resultPanelTop - 12}>{panelResultLabel}</text>
				{/if}
				<line
					x1={layout.padLeft - 8}
					x2={layout.width - layout.padRight + 8}
					y1={layout.resultZeroY}
					y2={layout.resultZeroY}
					class="chart-axis"
					data-result-axis
				/>
			{/if}

			{#each layout.breakLines as brk (brk.year)}
				<g class="census-break-marker" data-census-break-line={brk.year}>
					<line
						x1={brk.x}
						x2={brk.x}
						y1={layout.padTop - 6}
						y2={layout.height - layout.padBottom + 4}
						class="census-break-line"
					/>
					<text class="census-break-label" x={brk.labelX} y={brk.labelY}>{brk.label}</text>
				</g>
			{/each}

			{#each layout.compositionBreakLines as cbrk (cbrk.year)}
				<line
					x1={cbrk.x}
					x2={cbrk.x}
					y1={layout.padTop - 6}
					y2={layout.zeroY}
					class="composition-break-line"
					data-composition-break-line={cbrk.year}
				/>
			{/each}

			{#each layout.items as item (item.slot.year)}
				<g
					data-year-slot={item.slot.year}
					data-year-present={item.slot.present ? "true" : "false"}
					data-held-back={item.slot.hasHeldBack ? "true" : undefined}
					data-corrected={item.slot.hasCorrected ? "true" : undefined}
					data-composition-changed={item.slot.compositionChanged ? "true" : undefined}
				>
					{#if item.slot.present && item.slot.href}
						<a
							class="year-col-link"
							href={item.slot.href}
							aria-label={item.slot.markAlt}
							data-year-link={item.slot.year}
						>
							<title>{item.slot.markAlt}</title>
							<rect class="year-hit" x={item.hitX} y="4" width={item.hitWidth} height={layout.height - 8} rx="4" />
							{@render slotMarks(item, layout, idPrefix)}
						</a>
					{:else}
						{#if item.slot.present}
							<title>{item.slot.markAlt}</title>
						{/if}
						{@render slotMarks(item, layout, idPrefix)}
					{/if}
				</g>
			{/each}
		</svg>

		<svg
			class="years-svg-narrow"
			viewBox={`0 0 ${narrowLayout.width} ${narrowLayout.height}`}
			role={hasLinks ? undefined : "img"}
			data-years-svg={hasLinks ? `${idPrefix}-narrow` : undefined}
			aria-labelledby={`${titleId} ${descId}`}
		>
			<title>{captionTitle}</title>
			{#if showIncomeAndResult}
				<defs>
					<pattern
						id={`${idPrefix}-n-inc-actual`}
						width="5"
						height="5"
						patternUnits="userSpaceOnUse"
						patternTransform="rotate(45)"
					>
						<line x1="0" y1="0" x2="0" y2="5" class="inc-hatch-actual" />
					</pattern>
					<pattern
						id={`${idPrefix}-n-inc-outline`}
						width="5"
						height="5"
						patternUnits="userSpaceOnUse"
						patternTransform="rotate(45)"
					>
						<line x1="0" y1="0" x2="0" y2="5" class="inc-hatch-outline" />
					</pattern>
				</defs>
			{/if}

			{#if narrowLayout.gridPath}
				<path d={narrowLayout.gridPath} class="chart-grid" />
			{/if}
			{#each narrowLayout.gridTicks as gt (gt.value)}
				<text class="y-tick tnum" x={narrowLayout.padLeft - 6} y={Math.round(gt.y + 5)}>{gt.label}</text>
			{/each}

			{#if showIncomeAndResult && narrowLayout.topHeadingLines.length > 0}
				<text class="panel-heading" x={narrowLayout.padLeft} y={22}>
					{#each narrowLayout.topHeadingLines as line, idx (idx)}
						<tspan x={narrowLayout.padLeft} dy={idx === 0 ? "0" : "20"}>{line}</tspan>
					{/each}
				</text>
			{/if}

			<line
				x1={narrowLayout.padLeft - 6}
				x2={narrowLayout.width - narrowLayout.padRight + 6}
				y1={narrowLayout.zeroY}
				y2={narrowLayout.zeroY}
				class="chart-axis"
			/>

			{#if showIncomeAndResult}
				{#if narrowLayout.resultHeadingLines.length > 0}
					<text
						class="panel-heading"
						x={narrowLayout.padLeft}
						y={narrowLayout.resultPanelTop - 12 - narrowLayout.resultHeadExtra}
					>
						{#each narrowLayout.resultHeadingLines as line, idx (idx)}
							<tspan x={narrowLayout.padLeft} dy={idx === 0 ? "0" : "18"}>{line}</tspan>
						{/each}
					</text>
				{/if}
				<line
					x1={narrowLayout.padLeft - 6}
					x2={narrowLayout.width - narrowLayout.padRight + 6}
					y1={narrowLayout.resultZeroY}
					y2={narrowLayout.resultZeroY}
					class="chart-axis"
				/>
			{/if}

			{#if narrowLayout.breakLinesPath}
				<path d={narrowLayout.breakLinesPath} class="census-break-line" />
			{/if}
			{#each narrowLayout.breakLines as brk (brk.year)}
				<text class="census-break-label" x={Math.round(brk.labelX)} y={brk.labelY}>
					{brk.label}
				</text>
			{/each}

			{#each narrowLayout.compositionBreakLines as cbrk (cbrk.year)}
				<line
					x1={cbrk.x}
					x2={cbrk.x}
					y1={narrowLayout.padTop - 6}
					y2={narrowLayout.zeroY}
					class="composition-break-line"
				/>
			{/each}

			{#if isSimpleActualOnlyNarrow}
				<g class="year-bar is-actual">
					{#each narrowLayout.items as item (item.slot.year)}
						{#if item.actualBar}
							<rect
								x={Math.round(item.actualBar.x)}
								y={Math.round(item.actualBar.y)}
								width={Math.round(item.actualBar.width)}
								height={Math.round(item.actualBar.height)}
							>
								<title>{item.slot.markAlt.replace(/\s*\((?:genau|exact)[^)]*\)/i, "")}</title>
							</rect>
						{/if}
					{/each}
				</g>
				{#each narrowLayout.items as item (item.slot.year)}
					{#if item.showTick}
						<text
							class="year-tick tnum"
							x={Math.round(item.tickX)}
							y={narrowLayout.height - 12}
							text-anchor={item.tickAnchor}
						>
							{item.slot.year}
						</text>
					{/if}
				{/each}
			{:else}
				{#each narrowLayout.items as item (item.slot.year)}
					{#if item.slot.present && item.slot.href}
						<g data-narrow-year-slot={item.slot.year}>
							<a
								class="narrow-year-link"
								href={item.slot.href}
								aria-label={item.slot.markAlt}
								data-year-link={item.slot.year}
							>
								<title>{item.slot.markAlt}</title>
								<rect
									class="year-hit"
									x={item.hitX}
									y="4"
									width={item.hitWidth}
									height={narrowLayout.height - 8}
									rx="4"
								/>
								{@render slotMarks(item, narrowLayout, `${idPrefix}-n`)}
							</a>
						</g>
					{:else if !showIncomeAndResult &&
						!item.plannedBar &&
						!item.planningBar &&
						!item.slot.hasHeldBack &&
						!item.slot.compositionChanged}
						{#if item.actualBar}
							<rect
								class="year-bar is-actual"
								x={Math.round(item.actualBar.x)}
								y={Math.round(item.actualBar.y)}
								width={Math.round(item.actualBar.width)}
								height={Math.round(item.actualBar.height)}
							>
								<title>{item.slot.markAlt.replace(/\s*\((?:genau|exact)[^)]*\)/i, "")}</title>
							</rect>
						{:else if !item.slot.present && item.slot.missingNote}
							<text
								class="year-missing-mark"
								x={Math.round(item.centerX)}
								y={Math.round(narrowLayout.zeroY - 6)}
								text-anchor="middle"
							>
								<title>{item.slot.markAlt}</title>
								–
							</text>
						{/if}
						{#if item.showTick}
							<text
								class="year-tick tnum"
								x={Math.round(item.tickX)}
								y={narrowLayout.height - 12}
								text-anchor={item.tickAnchor}
							>
								{item.slot.year}
							</text>
						{/if}
					{:else}
						<g data-narrow-year-slot={item.slot.year}>
							{#if item.slot.present}
								<title>{item.slot.markAlt}</title>
							{/if}
							{@render slotMarks(item, narrowLayout, `${idPrefix}-n`)}
						</g>
					{/if}
				{/each}
			{/if}
		</svg>
	</section>
	{#if compositionNote}
		<p class="chart-footnote" data-composition-note>
			<span class="leg-composition" aria-hidden="true">≠</span>{" "}
			{compositionNote}
		</p>
	{/if}
	{#if emptyBarsNote}
		<p class="chart-footnote" data-empty-bars-note>
			{emptyBarsNote}
		</p>
	{/if}
	{#if breakNotes.length > 0}
		<ul class="chart-break-notes" data-chart-break-notes>
			{#each breakNotes as note (`${note.year}-${note.text}`)}
				<li data-break-note-year={note.year}>
					<strong class="tnum">{note.year}:</strong>{" "}{note.text}
				</li>
			{/each}
		</ul>
	{/if}
</figure>

<style>
.years-chart {
	margin: 0;
	padding: 1.15rem 1.25rem;
	border: 1px solid var(--arbo-hairline);
	border-radius: var(--radius-box);
	background: var(--surface);
	max-width: 58rem;
}

.years-chart.is-compact {
	padding: 0.9rem 1rem;
	max-width: none;
}

.chart-desc {
	margin: -0.45rem 0 0.7rem;
	font-size: 0.86rem;
	line-height: 1.45;
	color: var(--muted);
	max-width: 68ch;
}

.leg-census-break {
	display: inline-block;
	width: 0;
	height: 0.9rem;
	border-left: 1.5px dashed var(--muted);
}

.years-chart :global(.chart-grid) {
	stroke: var(--arbo-hairline);
	stroke-width: 1;
}

.years-chart :global(.y-tick) {
	fill: var(--muted);
	font-family: var(--body);
	text-anchor: end;
}

.years-chart :global(.census-break-line) {
	stroke: var(--muted);
	stroke-width: 1.25;
	stroke-dasharray: 4 3;
}

.years-chart :global(.census-break-label) {
	fill: var(--muted);
	font-weight: 560;
	font-family: var(--body);
	text-anchor: middle;
}

.years-chart figcaption {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	justify-content: space-between;
	gap: 0.45rem 1.25rem;
	margin-bottom: 0.85rem;
	font-size: 0.92rem;
	color: var(--ink);
}

.cap-title {
	font-weight: 600;
}

.chart-legend {
	display: flex;
	flex-wrap: wrap;
	gap: 0.4rem 1.05rem;
	font-size: 0.84rem;
	color: var(--muted);
}

.leg-item {
	display: inline-flex;
	align-items: center;
	gap: 0.35rem;
}

.leg-swatch {
	display: inline-block;
	width: 0.85rem;
	height: 0.85rem;
	border-radius: 2px;
}

.leg-warn {
	color: var(--hh-held-back);
	font-weight: 700;
}

.leg-composition {
	color: var(--ink);
	font-weight: 700;
}

.chart-footnote {
	margin: 0.6rem 0 0;
	font-size: 0.84rem;
	line-height: 1.45;
	color: var(--muted);
	max-width: 72ch;
}

.chart-break-notes {
	margin: 0.65rem 0 0;
	padding-inline-start: 1.15rem;
	display: grid;
	gap: 0.25rem;
	font-size: 0.84rem;
	line-height: 1.45;
	color: var(--muted);
	max-width: 72ch;
}

.chart-break-notes strong {
	color: var(--ink);
	font-weight: 620;
}

.chart-scroll {
	max-width: 100%;
	overflow-x: auto;
}

.years-chart :global(.years-svg-desktop) {
	display: block;
	width: 100%;
	height: auto;
}

.years-chart :global(.years-svg-narrow) {
	display: none;
	width: 100%;
	height: auto;
}

.years-chart :global(.inc-hatch-actual) {
	stroke: var(--surface);
	stroke-width: 1.4;
}

.years-chart :global(.inc-hatch-outline) {
	stroke: var(--hh-income);
	stroke-width: 1.3;
}

.leg-swatch.is-income-series {
	background-image: repeating-linear-gradient(-45deg, transparent 0 2.5px, var(--surface) 2.5px 4px);
}

.years-chart :global(.chart-axis) {
	stroke: var(--arbo-border-strong);
	stroke-width: 1.5;
}

.years-chart :global(.year-col-link),
.years-chart :global(.narrow-year-link) {
	cursor: pointer;
}

.years-chart :global(.year-hit) {
	fill: transparent;
	stroke: transparent;
	stroke-width: 2;
}

.years-chart :global(.year-col-link:hover .year-hit),
.years-chart :global(.narrow-year-link:hover .year-hit) {
	fill: transparent;
	stroke: var(--arbo-border-strong);
}

.years-chart :global(.year-col-link:focus-visible),
.years-chart :global(.narrow-year-link:focus-visible) {
	outline: var(--arbo-focus-width) solid var(--focus);
	outline-offset: 2px;
}

.years-chart :global(.year-col-link:focus-visible .year-hit),
.years-chart :global(.narrow-year-link:focus-visible .year-hit) {
	fill: transparent;
	stroke: var(--focus);
	stroke-width: 2.5;
}

.years-chart :global(.year-col-link .year-tick),
.years-chart :global(.narrow-year-link .year-tick) {
	fill: var(--blue);
	text-decoration-line: underline;
	text-underline-offset: 2px;
}

.years-chart :global(.year-col-link:hover .year-tick),
.years-chart :global(.year-col-link:focus-visible .year-tick),
.years-chart :global(.narrow-year-link:hover .year-tick),
.years-chart :global(.narrow-year-link:focus-visible .year-tick) {
	fill: var(--blue-hover);
	text-decoration-line: underline;
}

.years-chart :global(.year-warn) {
	fill: var(--hh-held-back);
	font-weight: 700;
	font-family: var(--body);
}

.years-chart :global(.year-composition) {
	fill: var(--ink);
	font-weight: 700;
	font-family: var(--body);
}

.years-chart :global(.composition-break-line) {
	stroke: var(--muted);
	stroke-width: 1.15;
	stroke-dasharray: 3 3;
}

.years-chart :global(.year-missing-mark) {
	fill: var(--muted);
	font-weight: 600;
	font-family: var(--body);
}

.years-chart :global(.year-tick) {
	fill: var(--muted);
	font-weight: 540;
	font-family: var(--body);
}

.years-chart :global(.panel-heading) {
	fill: var(--muted);
	font-weight: 600;
	font-family: var(--body);
}

.years-chart :global(.is-income-series) {
	--hh-color: var(--hh-income);
}

.years-chart :global(.years-svg-desktop text) {
	font-size: 13px;
}

.years-chart.is-compact :global(.years-svg-desktop text) {
	font-size: 12.5px;
}

@media (min-width: 43.75rem) and (max-width: 47.99rem) {
	.years-chart :global(.years-svg-desktop text) {
		font-size: 14.5px;
	}

	.years-chart.is-compact :global(.years-svg-desktop text) {
		font-size: 12.5px;
	}
}

@media (max-width: 43.74rem) {
	.years-chart {
		padding: 0.65rem 0.6rem;
	}

	.years-chart :global(.years-svg-desktop) {
		display: none;
	}

	.years-chart :global(.years-svg-narrow) {
		display: block;
	}

	.years-chart :global(.years-svg-narrow text) {
		font-size: 10px;
	}
}

@media (max-width: 34.99rem) {
	.years-chart :global(.years-svg-narrow text) {
		font-size: 13px;
	}
}

@media (max-width: 25.99rem) {
	.years-chart :global(.years-svg-narrow text) {
		font-size: 16.5px;
	}
}

@media (max-width: 22.49rem) {
	.years-chart :global(.years-svg-narrow text) {
		font-size: 19.5px;
	}

	/* Eight years stand side by side here, and some devices round each digit up to a whole pixel. */
	.years-chart :global(.years-svg-narrow .year-tick) {
		font-size: 18.5px;
	}
}
</style>
