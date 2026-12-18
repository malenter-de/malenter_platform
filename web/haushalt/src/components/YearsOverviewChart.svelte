<script lang="ts">
// Build-time overview chart across all fiscal years of status actual or plan
// (requirements 3 & 5, M3). Places every integer year from min..max on the
// x-axis so missing years leave an empty slot; maps result marks to fill and
// plan marks to outline; draws both where a year has both; links every present
// year's column to the year's page or the level in that year when `href` is
// given, with a visible focus indicator. Imports no catalogue or formatter.
import { scaleBand, scaleLinear } from "d3-scale";

type ChartSlot = "1" | "2" | "3" | "4" | "5" | "6" | "7" | "8" | "other" | "neutral";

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
	hasHeldBack: boolean;
	heldBackText: string | null;
	hasCorrected?: boolean;
	correctedText?: string | null;
	markAlt: string;
}

interface Props {
	idPrefix: string;
	captionTitle: string;
	altSentence: string;
	legendActual: string;
	legendPlanned: string;
	legendPlanning?: string;
	hasAnyPlanning?: boolean;
	legendHeldBack: string;
	hasAnyHeldBack: boolean;
	legendCorrected?: string;
	hasAnyCorrected?: boolean;
	/** Colour slot for the chart's bars and legend ("neutral" for root, area slot below). */
	colorSlot?: ChartSlot;
	slots: readonly OverviewChartSlotInput[];
}

const {
	idPrefix,
	captionTitle,
	altSentence,
	legendActual,
	legendPlanned,
	legendPlanning,
	hasAnyPlanning = false,
	legendHeldBack,
	hasAnyHeldBack,
	legendCorrected,
	hasAnyCorrected = false,
	colorSlot = "neutral",
	slots,
}: Props = $props();

const PAD_TOP = 32;
const PAD_BOTTOM = 42;
const PAD_X = 20;
const HEIGHT = 230;

const layout = $derived.by(() => {
	const values: number[] = [0];
	for (const slot of slots) {
		if (slot.actualExpenses !== null) values.push(slot.actualExpenses);
		if (slot.plannedExpenses !== null) values.push(slot.plannedExpenses);
		if (slot.planningExpenses != null) values.push(slot.planningExpenses);
	}
	const maxVal = Math.max(1, ...values);
	const slotCount = Math.max(1, slots.length);
	const minSlotWidth = slotCount > 12 ? 32 : 58;
	const width = Math.max(560, PAD_X * 2 + slotCount * minSlotWidth);

	const yScale = scaleLinear()
		.domain([0, maxVal])
		.range([HEIGHT - PAD_BOTTOM, PAD_TOP])
		.nice();
	const zeroY = Math.round(yScale(0) * 10) / 10;

	const xScale = scaleBand<number>()
		.domain(slots.map((s) => s.year))
		.range([PAD_X, width - PAD_X])
		.paddingInner(0.24)
		.paddingOuter(0.1);

	const bandW = xScale.bandwidth();
	const maxSingleW = 28;
	const maxPairBarW = 18;
	const pairGap = 3;
	const sparseTicks = slots.length > 12;

	const items = slots.map((slot, idx) => {
		const gx = xScale(slot.year) ?? PAD_X;
		const centerX = Math.round((gx + bandW / 2) * 10) / 10;
		const hasActual = slot.present && slot.actualExpenses !== null;
		const hasPlanned = slot.present && slot.plannedExpenses !== null;
		const hasPlanning = slot.present && slot.planningExpenses != null;
		const hasBoth = hasActual && hasPlanned;

		const makeBar = (val: number, x: number, w: number) => {
			const yVal = yScale(Math.max(0, val));
			const barH = Math.max(val === 0 ? 2 : 4, zeroY - yVal);
			const top = zeroY - barH;
			return {
				x: Math.round(x * 10) / 10,
				y: Math.round(top * 10) / 10,
				width: Math.round(w * 10) / 10,
				height: Math.round(barH * 10) / 10,
			};
		};

		let actualBar: { x: number; y: number; width: number; height: number } | null = null;
		let plannedBar: { x: number; y: number; width: number; height: number } | null = null;
		let planningBar: { x: number; y: number; width: number; height: number } | null = null;

		if (hasBoth && slot.actualExpenses !== null && slot.plannedExpenses !== null) {
			const bw = Math.min(maxPairBarW, Math.max(8, (bandW - pairGap) / 2));
			const startX = gx + (bandW - (bw * 2 + pairGap)) / 2;
			actualBar = makeBar(slot.actualExpenses, startX, bw);
			plannedBar = makeBar(slot.plannedExpenses, startX + bw + pairGap, bw);
		} else if (hasActual && slot.actualExpenses !== null) {
			const bw = Math.min(maxSingleW, Math.max(10, bandW * 0.65));
			actualBar = makeBar(slot.actualExpenses, gx + (bandW - bw) / 2, bw);
		} else if (hasPlanned && slot.plannedExpenses !== null) {
			const bw = Math.min(maxSingleW, Math.max(10, bandW * 0.65));
			plannedBar = makeBar(slot.plannedExpenses, gx + (bandW - bw) / 2, bw);
		} else if (hasPlanning && slot.planningExpenses != null) {
			const bw = Math.min(maxSingleW, Math.max(10, bandW * 0.65));
			planningBar = makeBar(slot.planningExpenses, gx + (bandW - bw) / 2, bw);
		}

		const topY = Math.min(actualBar?.y ?? zeroY, plannedBar?.y ?? zeroY, planningBar?.y ?? zeroY);
		const warnY = Math.round(Math.max(14, topY - 7) * 10) / 10;
		const showTick = !sparseTicks || idx === 0 || idx === slots.length - 1 || slot.year % 5 === 0;
		const hitX = Math.round(Math.max(2, gx - 2) * 10) / 10;
		const hitWidth = Math.round(Math.min(width - hitX - 2, bandW + 4) * 10) / 10;

		return {
			slot,
			centerX,
			hitX,
			hitWidth,
			actualBar,
			plannedBar,
			planningBar,
			warnY,
			showTick,
		};
	});

	return { width, height: HEIGHT, zeroY, items };
});

const hasLinks = $derived(slots.some((s) => s.present && Boolean(s.href)));
const showPlanningLegend = $derived(
	Boolean(legendPlanning) && (hasAnyPlanning || slots.some((s) => s.present && s.planningExpenses != null)),
);
const capId = $derived(`${idPrefix}-cap`);
const titleId = $derived(`${idPrefix}-title`);
const descId = $derived(`${idPrefix}-desc`);
</script>

{#snippet slotMarks(item: (typeof layout.items)[number])}
	{#if item.actualBar}
		<rect
			class="year-bar is-actual"
			data-bar-kind="actual"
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
	{#if item.slot.hasHeldBack && item.slot.heldBackText}
		<g data-held-back-mark>
			<title>{item.slot.heldBackText}</title>
			<text
				class="year-warn"
				x={item.slot.hasCorrected && item.slot.correctedText ? item.centerX - 7 : item.centerX}
				y={item.warnY}
				text-anchor="middle"
			>
				⚠
			</text>
		</g>
	{/if}
	{#if item.slot.hasCorrected && item.slot.correctedText}
		<g data-corrected-mark>
			<title>{item.slot.correctedText}</title>
			<text
				class="year-corrected"
				x={item.slot.hasHeldBack && item.slot.heldBackText ? item.centerX + 8 : item.centerX}
				y={item.warnY}
				text-anchor="middle"
			>
				*
			</text>
		</g>
	{/if}
	{#if item.showTick}
		<text class="year-tick tnum" x={item.centerX} y={layout.height - 16} text-anchor="middle">
			{item.slot.year}
		</text>
	{/if}
{/snippet}

<figure class={`years-chart slot-${colorSlot}`} data-years-chart data-slot={colorSlot}>
	<figcaption id={capId}>
		<strong class="cap-title">{captionTitle}</strong>
		<span class="chart-legend" data-years-legend>
			<span class="leg-item"><span class="leg-swatch is-actual" aria-hidden="true"></span>{legendActual}</span>
			<span class="leg-item"><span class="leg-swatch is-plan" aria-hidden="true"></span>{legendPlanned}</span>
			{#if showPlanningLegend && legendPlanning}
				<span class="leg-item"><span class="leg-swatch is-planning" aria-hidden="true"></span>{legendPlanning}</span>
			{/if}
			{#if hasAnyHeldBack}
				<span class="leg-item"><span class="leg-warn" aria-hidden="true">⚠</span>{legendHeldBack}</span>
			{/if}
			{#if hasAnyCorrected && legendCorrected}
				<span class="leg-item"><span class="leg-corrected" aria-hidden="true">*</span>{legendCorrected}</span>
			{/if}
		</span>
	</figcaption>

	<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
	<!-- biome-ignore lint/a11y/noNoninteractiveTabindex: keyboard-focusable scroll container for wide year series (WCAG 2.1.1) -->
	<section class="chart-scroll" tabindex="0" aria-labelledby={capId}>
		<svg
			viewBox={`0 0 ${layout.width} ${layout.height}`}
			role={hasLinks ? undefined : "img"}
			data-years-svg={hasLinks ? idPrefix : undefined}
			aria-labelledby={`${titleId} ${descId}`}
		>
			<title id={titleId}>{captionTitle}</title>
			<desc id={descId}>{altSentence}</desc>

			<line x1={PAD_X - 8} x2={layout.width - PAD_X + 8} y1={layout.zeroY} y2={layout.zeroY} class="chart-axis" />

			{#each layout.items as item (item.slot.year)}
				<g
					class="year-slot"
					data-year-slot={item.slot.year}
					data-year-present={item.slot.present ? "true" : "false"}
					data-held-back={item.slot.hasHeldBack ? "true" : undefined}
					data-corrected={item.slot.hasCorrected ? "true" : undefined}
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
							{@render slotMarks(item)}
						</a>
					{:else}
						{#if item.slot.present}
							<title>{item.slot.markAlt}</title>
						{/if}
						{@render slotMarks(item)}
					{/if}
				</g>
			{/each}
		</svg>
	</section>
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

.leg-corrected {
	color: var(--hh-corrected);
	font-weight: 700;
}

.chart-scroll {
	max-width: 100%;
	overflow-x: auto;
}

.years-chart svg {
	display: block;
	width: 100%;
	height: auto;
}

.chart-axis {
	stroke: var(--arbo-border-strong);
	stroke-width: 1.5;
}

.year-col-link {
	cursor: pointer;
}

.year-hit {
	fill: transparent;
	stroke: transparent;
	stroke-width: 2;
}

.year-col-link:hover .year-hit {
	fill: var(--area-soft);
}

.year-col-link:focus-visible {
	outline: var(--arbo-focus-width) solid var(--focus);
	outline-offset: 2px;
}

.year-col-link:focus-visible .year-hit {
	fill: var(--area-soft);
	stroke: var(--focus);
	stroke-width: 2.5;
}

.year-col-link .year-tick {
	fill: var(--blue);
	text-decoration-line: underline;
	text-underline-offset: 2px;
}

.year-col-link:hover .year-tick,
.year-col-link:focus-visible .year-tick {
	fill: var(--blue-hover);
	text-decoration-line: underline;
}
.year-warn {
	fill: var(--hh-held-back);
	font-size: 13px;
	font-weight: 700;
	font-family: var(--body);
}

.year-corrected {
	fill: var(--hh-corrected);
	font-size: 15px;
	font-weight: 700;
	font-family: var(--body);
}

.year-tick {
	fill: var(--muted);
	font-size: 12px;
	font-weight: 540;
	font-family: var(--body);
}

@media (max-width: 47.99rem) {
	.years-chart {
		padding: 0.85rem;
	}
}
</style>
