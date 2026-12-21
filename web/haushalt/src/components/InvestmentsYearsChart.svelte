<script lang="ts">
// Build-time multi-year investments and loans chart for the root trend page
// (/verlauf/aufgabe/ and /en/trend/task/): two cleanly labelled panels over the
// shared chronological year axis — Investments (payments in --hh-income,
// payments out --hh-whole) and Loans (borrowing --hh-income, repayment
// --hh-whole) — using only .is-actual, .is-plan, and .is-planning textures,
// zero new hues. Navigable years link to /{year}/investitionen/ (/en/{year}/investments/);
// planning years stand as plain text without links. Imports no catalogue or formatter.

import { scaleBand, scaleLinear } from "d3-scale";
import type { TrendInvestmentsChartSlot } from "../lib/investments.ts";

interface Props {
	idPrefix: string;
	captionTitle: string;
	altSentence: string;
	investmentsPanelLabel: string;
	loansPanelLabel: string;
	legendIn: string;
	legendOut: string;
	legendActual: string;
	legendPlanned: string;
	legendPlanning: string;
	hasAnyPlanning: boolean;
	slots: readonly TrendInvestmentsChartSlot[];
}

const {
	idPrefix,
	captionTitle,
	altSentence,
	investmentsPanelLabel,
	loansPanelLabel,
	legendIn,
	legendOut,
	legendActual,
	legendPlanned,
	legendPlanning,
	hasAnyPlanning,
	slots,
}: Props = $props();

const PAD_X = 20;
const PANEL1_TOP = 26;
const PANEL1_H = 110;
const PANEL_GAP = 34;
const PANEL2_TOP = PANEL1_TOP + PANEL1_H + PANEL_GAP;
const PANEL2_H = 100;
const PAD_BOTTOM = 34;
const HEIGHT = PANEL2_TOP + PANEL2_H + PAD_BOTTOM;

const layout = $derived.by(() => {
	const slotCount = Math.max(1, slots.length);
	const minSlotWidth = slotCount > 12 ? 36 : 56;
	const width = Math.max(560, PAD_X * 2 + slotCount * minSlotWidth);

	const invValues = [0];
	const loanValues = [0];
	for (const s of slots) {
		if (s.investingIn !== null) invValues.push(Math.abs(s.investingIn));
		if (s.investingOut !== null) invValues.push(Math.abs(s.investingOut));
		if (s.borrowing !== null) loanValues.push(Math.abs(s.borrowing));
		if (s.repayment !== null) loanValues.push(Math.abs(s.repayment));
	}

	const invZeroY = PANEL1_TOP + PANEL1_H;
	const loanZeroY = PANEL2_TOP + PANEL2_H;

	const yInv = scaleLinear()
		.domain([0, Math.max(1, ...invValues)])
		.range([invZeroY, PANEL1_TOP + 12])
		.nice();
	const yLoan = scaleLinear()
		.domain([0, Math.max(1, ...loanValues)])
		.range([loanZeroY, PANEL2_TOP + 12])
		.nice();

	const xScale = scaleBand<number>()
		.domain(slots.map((s) => s.year))
		.range([PAD_X, width - PAD_X])
		.paddingInner(0.24)
		.paddingOuter(0.08);

	const bandW = xScale.bandwidth();
	const pairGap = 3;
	const bw = Math.min(18, Math.max(7, (bandW - pairGap) / 2));

	const makeBar = (val: number | null, x: number, scale: typeof yInv, zeroY: number) => {
		if (val === null) return null;
		const abs = Math.abs(val);
		const yVal = scale(abs);
		const barH = Math.max(abs === 0 ? 2 : 4, zeroY - yVal);
		return {
			x: Math.round(x * 10) / 10,
			y: Math.round((zeroY - barH) * 10) / 10,
			width: Math.round(bw * 10) / 10,
			height: Math.round(barH * 10) / 10,
		};
	};

	const items = slots.map((slot) => {
		const gx = xScale(slot.year) ?? PAD_X;
		const centerX = Math.round((gx + bandW / 2) * 10) / 10;
		const startX = gx + (bandW - (bw * 2 + pairGap)) / 2;
		const textureClass: "is-actual" | "is-plan" | "is-planning" =
			slot.status === "actual" ? "is-actual" : slot.status === "plan" ? "is-plan" : "is-planning";

		return {
			slot,
			centerX,
			hitX: Math.round(Math.max(2, gx - 2) * 10) / 10,
			hitWidth: Math.round(Math.min(width - Math.max(2, gx - 2) - 2, bandW + 4) * 10) / 10,
			textureClass,
			invInBar: makeBar(slot.investingIn, startX, yInv, invZeroY),
			invOutBar: makeBar(slot.investingOut, startX + bw + pairGap, yInv, invZeroY),
			borBar: makeBar(slot.borrowing, startX, yLoan, loanZeroY),
			repBar: makeBar(slot.repayment, startX + bw + pairGap, yLoan, loanZeroY),
		};
	});

	return { width, height: HEIGHT, invZeroY, loanZeroY, items };
});

const hasLinks = $derived(slots.some((s) => Boolean(s.href)));
const capId = $derived(`${idPrefix}-cap`);
const titleId = $derived(`${idPrefix}-title`);
const descId = $derived(`${idPrefix}-desc`);
</script>

{#snippet yearMarks(item: (typeof layout.items)[number])}
	{#if item.invInBar}
		<rect
			class={`iy-bar bar-in ${item.textureClass}`}
			data-series="investing_in"
			x={item.invInBar.x}
			y={item.invInBar.y}
			width={item.invInBar.width}
			height={item.invInBar.height}
			rx="2"
		/>
	{/if}
	{#if item.invOutBar}
		<rect
			class={`iy-bar bar-out ${item.textureClass}`}
			data-series="investing_out"
			x={item.invOutBar.x}
			y={item.invOutBar.y}
			width={item.invOutBar.width}
			height={item.invOutBar.height}
			rx="2"
		/>
	{/if}
	{#if item.borBar}
		<rect
			class={`iy-bar bar-in ${item.textureClass}`}
			data-series="borrowing"
			x={item.borBar.x}
			y={item.borBar.y}
			width={item.borBar.width}
			height={item.borBar.height}
			rx="2"
		/>
	{/if}
	{#if item.repBar}
		<rect
			class={`iy-bar bar-out ${item.textureClass}`}
			data-series="repayment"
			x={item.repBar.x}
			y={item.repBar.y}
			width={item.repBar.width}
			height={item.repBar.height}
			rx="2"
		/>
	{/if}
	<text class="year-tick tnum" x={item.centerX} y={layout.height - 12} text-anchor="middle">
		{item.slot.year}
	</text>
{/snippet}

<figure class="inv-years-chart arbo-surface" data-investments-years-chart>
	<figcaption id={capId}>
		<strong class="cap-title">{captionTitle}</strong>
		<span class="chart-legend" data-investments-years-legend>
			<span class="leg-item"><span class="leg-swatch leg-in is-actual" aria-hidden="true"></span>{legendIn}</span>
			<span class="leg-item"><span class="leg-swatch leg-out is-actual" aria-hidden="true"></span>{legendOut}</span>
			<span class="leg-item"
				><span class="leg-swatch leg-texture is-actual" aria-hidden="true"></span>{legendActual}</span
			>
			<span class="leg-item"
				><span class="leg-swatch leg-texture is-plan" aria-hidden="true"></span>{legendPlanned}</span
			>
			{#if hasAnyPlanning}
				<span class="leg-item"
					><span class="leg-swatch leg-texture is-planning" aria-hidden="true"></span>{legendPlanning}</span
				>
			{/if}
		</span>
	</figcaption>

	<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
	<!-- biome-ignore lint/a11y/noNoninteractiveTabindex: keyboard-focusable scroll container for wide year series (WCAG 2.1.1) -->
	<section class="chart-scroll" tabindex="0" aria-labelledby={capId}>
		<svg
			viewBox={`0 0 ${layout.width} ${layout.height}`}
			data-years-svg={hasLinks ? "interactive" : undefined}
			role={hasLinks ? undefined : "img"}
			aria-labelledby={`${titleId} ${descId}`}
		>
			<title id={titleId}>{captionTitle}</title>
			<desc id={descId}>{altSentence}</desc>

			<text class="panel-heading" x={PAD_X} y={16}>{investmentsPanelLabel}</text>
			<line x1={PAD_X - 8} x2={layout.width - PAD_X + 8} y1={layout.invZeroY} y2={layout.invZeroY} class="chart-axis" />

			<text class="panel-heading" x={PAD_X} y={PANEL2_TOP - 8}>{loansPanelLabel}</text>
			<line
				x1={PAD_X - 8}
				x2={layout.width - PAD_X + 8}
				y1={layout.loanZeroY}
				y2={layout.loanZeroY}
				class="chart-axis"
			/>

			{#each layout.items as item (item.slot.year)}
				<g class="year-slot" data-inv-year-slot={item.slot.year} data-inv-year-status={item.slot.status}>
					{#if item.slot.href}
						<a
							class="year-col-link"
							href={item.slot.href}
							aria-label={item.slot.markAlt}
							data-inv-year-link={item.slot.year}
						>
							<title>{item.slot.markAlt}</title>
							<rect class="year-hit" x={item.hitX} y="20" width={item.hitWidth} height={layout.height - 24} rx="4" />
							{@render yearMarks(item)}
						</a>
					{:else}
						<title>{item.slot.markAlt}</title>
						{@render yearMarks(item)}
					{/if}
				</g>
			{/each}
		</svg>
	</section>
</figure>

<style>
.inv-years-chart {
	margin: 0;
	padding: 1rem 1.15rem;
	max-width: 58rem;
}

.inv-years-chart figcaption {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	justify-content: space-between;
	gap: 0.45rem 1.25rem;
	margin-bottom: 0.75rem;
	font-size: 0.92rem;
	color: var(--ink);
}

.cap-title {
	font-weight: 600;
}

.chart-legend {
	display: flex;
	flex-wrap: wrap;
	gap: 0.35rem 0.95rem;
	font-size: 0.82rem;
	color: var(--muted);
}

.leg-item {
	display: inline-flex;
	align-items: center;
	gap: 0.32rem;
}

.leg-swatch {
	display: inline-block;
	width: 0.82rem;
	height: 0.82rem;
	border-radius: 2px;
}

.leg-in {
	--hh-color: var(--hh-income);
}

.leg-out {
	--hh-color: var(--hh-whole);
}

.leg-texture {
	--hh-color: var(--ink);
}

.chart-scroll {
	max-width: 100%;
	overflow-x: auto;
}

.inv-years-chart svg {
	display: block;
	width: 100%;
	height: auto;
}

.panel-heading {
	fill: var(--ink);
	font-size: 12px;
	font-weight: 640;
	font-family: var(--body);
}

.chart-axis {
	stroke: var(--arbo-border-strong);
	stroke-width: 1.5;
}

.bar-in {
	--hh-color: var(--hh-income);
}

.bar-out {
	--hh-color: var(--hh-whole);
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
	fill: transparent;
	stroke: var(--arbo-border-strong);
}

.year-col-link:focus-visible {
	outline: var(--arbo-focus-width) solid var(--focus);
	outline-offset: 2px;
}

.year-col-link:focus-visible .year-hit {
	fill: transparent;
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
}

.year-tick {
	fill: var(--muted);
	font-size: 12px;
	font-weight: 540;
	font-family: var(--body);
}

@media (max-width: 47.99rem) {
	.inv-years-chart {
		padding: 0.8rem;
	}
}
</style>
