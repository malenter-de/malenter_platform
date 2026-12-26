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

const NARROW_WIDTH = 360;

function wrapSvgHeading(text: string, maxChars: number): string[] {
	const words = text.trim().split(/\s+/).filter(Boolean);
	if (words.length <= 1 || text.length <= maxChars) return [text.trim()];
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

function buildInvLayout(isNarrow: boolean) {
	const padX = isNarrow ? 14 : 20;
	const invHeadingLines = isNarrow ? wrapSvgHeading(investmentsPanelLabel, 28) : [investmentsPanelLabel];
	const loansHeadingLines = isNarrow ? wrapSvgHeading(loansPanelLabel, 28) : [loansPanelLabel];
	const invHeadExtra = (invHeadingLines.length - 1) * 16;
	const loansHeadExtra = (loansHeadingLines.length - 1) * 16;
	const panel1Top = (isNarrow ? 28 : 26) + invHeadExtra;
	const panel1H = isNarrow ? 96 : 110;
	const panelGap = (isNarrow ? 38 : 34) + loansHeadExtra;
	const panel2Top = panel1Top + panel1H + panelGap;
	const panel2H = isNarrow ? 88 : 100;
	const padBottom = isNarrow ? 34 : 36;
	const height = panel2Top + panel2H + padBottom;

	const slotCount = Math.max(1, slots.length);
	const minSlotWidth = slotCount > 12 ? 36 : 56;
	const width = isNarrow ? NARROW_WIDTH : Math.max(560, padX * 2 + slotCount * minSlotWidth);

	const invValues = [0];
	const loanValues = [0];
	for (const s of slots) {
		if (s.investingIn !== null) invValues.push(Math.abs(s.investingIn));
		if (s.investingOut !== null) invValues.push(Math.abs(s.investingOut));
		if (s.borrowing !== null) loanValues.push(Math.abs(s.borrowing));
		if (s.repayment !== null) loanValues.push(Math.abs(s.repayment));
	}

	const invZeroY = panel1Top + panel1H;
	const loanZeroY = panel2Top + panel2H;

	const yInv = scaleLinear()
		.domain([0, Math.max(1, ...invValues)])
		.range([invZeroY, panel1Top + 12])
		.nice();
	const yLoan = scaleLinear()
		.domain([0, Math.max(1, ...loanValues)])
		.range([loanZeroY, panel2Top + 12])
		.nice();

	const xScale = scaleBand<number>()
		.domain(slots.map((s) => s.year))
		.range([padX, width - padX])
		.paddingInner(isNarrow ? 0.2 : 0.24)
		.paddingOuter(isNarrow ? 0.06 : 0.08);

	const bandW = xScale.bandwidth();
	const pairGap = isNarrow ? 2 : 3;
	const bw = Math.min(isNarrow ? 14 : 18, Math.max(isNarrow ? 4 : 7, (bandW - pairGap) / 2));

	const minTickGap = isNarrow ? 43 : 40;
	const tickCenters = slots.map((s) => Math.round(((xScale(s.year) ?? padX) + bandW / 2) * 10) / 10);
	const shownTickIndices = new Set<number>();
	if (slots.length > 0) {
		let allFit = true;
		for (let i = 1; i < slots.length; i += 1) {
			if (tickCenters[i] - tickCenters[i - 1] < minTickGap) {
				allFit = false;
				break;
			}
		}
		if (allFit) {
			for (let i = 0; i < slots.length; i += 1) shownTickIndices.add(i);
		} else {
			const lastX = tickCenters[slots.length - 1] ?? 0;
			for (let step = 2; step < slots.length; step += 1) {
				const idxs = [0];
				for (let i = step; i < slots.length - 1; i += step) {
					const prevX = tickCenters[idxs[idxs.length - 1]] ?? 0;
					if (tickCenters[i] - prevX >= minTickGap && lastX - tickCenters[i] >= minTickGap) {
						idxs.push(i);
					}
				}
				idxs.push(slots.length - 1);
				if (idxs.every((v, k) => k === 0 || tickCenters[v] - tickCenters[idxs[k - 1]] >= minTickGap)) {
					for (const i of idxs) shownTickIndices.add(i);
					break;
				}
			}
			if (shownTickIndices.size === 0) {
				shownTickIndices.add(0);
				if (slots.length > 1) shownTickIndices.add(slots.length - 1);
			}
		}
	}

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

	const items = slots.map((slot, idx) => {
		const gx = xScale(slot.year) ?? padX;
		const centerX = tickCenters[idx];
		const startX = gx + (bandW - (bw * 2 + pairGap)) / 2;
		const textureClass: "is-actual" | "is-plan" | "is-planning" =
			slot.status === "actual" ? "is-actual" : slot.status === "plan" ? "is-plan" : "is-planning";
		let tickX = centerX;
		let tickAnchor: "start" | "middle" | "end" = "middle";
		if (isNarrow) {
			if (centerX < 22) {
				tickAnchor = "start";
				tickX = Math.max(2, Math.round((centerX - 16) * 10) / 10);
			} else if (centerX > width - 22) {
				tickAnchor = "end";
				tickX = Math.min(width - 2, Math.round((centerX + 16) * 10) / 10);
			}
		}

		return {
			slot,
			centerX,
			tickX,
			tickAnchor,
			showTick: shownTickIndices.has(idx),
			hitX: Math.round(Math.max(2, gx - 2) * 10) / 10,
			hitWidth: Math.round(Math.min(width - Math.max(2, gx - 2) - 2, bandW + 4) * 10) / 10,
			textureClass,
			invInBar: makeBar(slot.investingIn, startX, yInv, invZeroY),
			invOutBar: makeBar(slot.investingOut, startX + bw + pairGap, yInv, invZeroY),
			borBar: makeBar(slot.borrowing, startX, yLoan, loanZeroY),
			repBar: makeBar(slot.repayment, startX + bw + pairGap, yLoan, loanZeroY),
		};
	});

	return {
		width,
		height,
		padX,
		panel2Top,
		invZeroY,
		loanZeroY,
		invHeadingLines,
		loansHeadingLines,
		loansHeadExtra,
		items,
	};
}

const layout = $derived.by(() => buildInvLayout(false));
const narrowLayout = $derived.by(() => buildInvLayout(true));

const hasLinks = $derived(slots.some((s) => Boolean(s.href)));
const capId = $derived(`${idPrefix}-cap`);
const titleId = $derived(`${idPrefix}-title`);
const descId = $derived(`${idPrefix}-desc`);
const narrowTitleId = $derived(`${idPrefix}-narrow-title`);
const narrowDescId = $derived(`${idPrefix}-narrow-desc`);
</script>

{#snippet yearMarks(item: (typeof layout.items)[number], chartLayout: typeof layout, patPrefix: string)}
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
		<rect
			class="iy-bar-hatch"
			data-income-pattern
			x={item.invInBar.x}
			y={item.invInBar.y}
			width={item.invInBar.width}
			height={item.invInBar.height}
			rx="2"
			fill={`url(#${patPrefix}-in-${item.textureClass === "is-actual" ? "actual" : "outline"})`}
			pointer-events="none"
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
		<rect
			class="iy-bar-hatch"
			data-income-pattern
			x={item.borBar.x}
			y={item.borBar.y}
			width={item.borBar.width}
			height={item.borBar.height}
			rx="2"
			fill={`url(#${patPrefix}-in-${item.textureClass === "is-actual" ? "actual" : "outline"})`}
			pointer-events="none"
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
	{#if item.showTick}
		<text class="year-tick tnum" x={item.tickX} y={chartLayout.height - 12} text-anchor={item.tickAnchor}>
			{item.slot.year}
		</text>
	{/if}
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
			class="inv-svg-desktop"
			viewBox={`0 0 ${layout.width} ${layout.height}`}
			data-years-svg={hasLinks ? "interactive" : undefined}
			role={hasLinks ? undefined : "img"}
			aria-labelledby={`${titleId} ${descId}`}
		>
			<title id={titleId}>{captionTitle}</title>
			<desc id={descId}>{altSentence}</desc>
			<defs>
				<pattern
					id={`${idPrefix}-in-actual`}
					width="6"
					height="6"
					patternUnits="userSpaceOnUse"
					patternTransform="rotate(45)"
				>
					<line x1="0" y1="0" x2="0" y2="6" class="in-hatch-actual" />
				</pattern>
				<pattern
					id={`${idPrefix}-in-outline`}
					width="6"
					height="6"
					patternUnits="userSpaceOnUse"
					patternTransform="rotate(45)"
				>
					<line x1="0" y1="0" x2="0" y2="6" class="in-hatch-outline" />
				</pattern>
			</defs>

			<text class="panel-heading" x={layout.padX} y={18}>{investmentsPanelLabel}</text>
			<line
				x1={layout.padX - 8}
				x2={layout.width - layout.padX + 8}
				y1={layout.invZeroY}
				y2={layout.invZeroY}
				class="chart-axis"
			/>

			<text class="panel-heading" x={layout.padX} y={layout.panel2Top - 8}>{loansPanelLabel}</text>
			<line
				x1={layout.padX - 8}
				x2={layout.width - layout.padX + 8}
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
							{@render yearMarks(item, layout, idPrefix)}
						</a>
					{:else}
						<title>{item.slot.markAlt}</title>
						{@render yearMarks(item, layout, idPrefix)}
					{/if}
				</g>
			{/each}
		</svg>

		<svg
			class="inv-svg-narrow"
			viewBox={`0 0 ${narrowLayout.width} ${narrowLayout.height}`}
			data-years-svg={hasLinks ? "interactive-narrow" : undefined}
			role={hasLinks ? undefined : "img"}
			aria-labelledby={`${narrowTitleId} ${narrowDescId}`}
		>
			<title id={narrowTitleId}>{captionTitle}</title>
			<desc id={narrowDescId}>{altSentence}</desc>
			<defs>
				<pattern
					id={`${idPrefix}-n-in-actual`}
					width="5"
					height="5"
					patternUnits="userSpaceOnUse"
					patternTransform="rotate(45)"
				>
					<line x1="0" y1="0" x2="0" y2="5" class="in-hatch-actual" />
				</pattern>
				<pattern
					id={`${idPrefix}-n-in-outline`}
					width="5"
					height="5"
					patternUnits="userSpaceOnUse"
					patternTransform="rotate(45)"
				>
					<line x1="0" y1="0" x2="0" y2="5" class="in-hatch-outline" />
				</pattern>
			</defs>

			<text class="panel-heading" x={narrowLayout.padX} y={20}>
				{#each narrowLayout.invHeadingLines as line, idx (idx)}
					<tspan x={narrowLayout.padX} dy={idx === 0 ? "0" : "18"}>{line}</tspan>
				{/each}
			</text>
			<line
				x1={narrowLayout.padX - 6}
				x2={narrowLayout.width - narrowLayout.padX + 6}
				y1={narrowLayout.invZeroY}
				y2={narrowLayout.invZeroY}
				class="chart-axis"
			/>

			<text class="panel-heading" x={narrowLayout.padX} y={narrowLayout.panel2Top - 10 - narrowLayout.loansHeadExtra}>
				{#each narrowLayout.loansHeadingLines as line, idx (idx)}
					<tspan x={narrowLayout.padX} dy={idx === 0 ? "0" : "16"}>{line}</tspan>
				{/each}
			</text>
			<line
				x1={narrowLayout.padX - 6}
				x2={narrowLayout.width - narrowLayout.padX + 6}
				y1={narrowLayout.loanZeroY}
				y2={narrowLayout.loanZeroY}
				class="chart-axis"
			/>

			{#each narrowLayout.items as item (item.slot.year)}
				<g class="year-slot" data-narrow-inv-year-slot={item.slot.year}>
					{#if item.slot.href}
						<a
							class="narrow-year-link"
							href={item.slot.href}
							aria-label={item.slot.markAlt}
							data-inv-year-link={item.slot.year}
						>
							<title>{item.slot.markAlt}</title>
							<rect
								class="year-hit"
								x={item.hitX}
								y="20"
								width={item.hitWidth}
								height={narrowLayout.height - 24}
								rx="4"
							/>
							{@render yearMarks(item, narrowLayout, `${idPrefix}-n`)}
						</a>
					{:else}
						<title>{item.slot.markAlt}</title>
						{@render yearMarks(item, narrowLayout, `${idPrefix}-n`)}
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
	background-image: repeating-linear-gradient(-45deg, transparent 0 2.5px, var(--surface) 2.5px 4px);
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

.inv-svg-desktop {
	display: block;
	width: 100%;
	height: auto;
}

.inv-svg-narrow {
	display: none;
	width: 100%;
	height: auto;
}

.in-hatch-actual {
	stroke: var(--surface);
	stroke-width: 1.4;
}

.in-hatch-outline {
	stroke: var(--hh-income);
	stroke-width: 1.3;
}

.panel-heading {
	fill: var(--ink);
	font-size: 12.5px;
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

.year-col-link,
.narrow-year-link {
	cursor: pointer;
}

.year-hit {
	fill: transparent;
	stroke: transparent;
	stroke-width: 2;
}

.year-col-link:hover .year-hit,
.narrow-year-link:hover .year-hit {
	fill: transparent;
	stroke: var(--arbo-border-strong);
}

.year-col-link:focus-visible,
.narrow-year-link:focus-visible {
	outline: var(--arbo-focus-width) solid var(--focus);
	outline-offset: 2px;
}

.year-col-link:focus-visible .year-hit,
.narrow-year-link:focus-visible .year-hit {
	fill: transparent;
	stroke: var(--focus);
	stroke-width: 2.5;
}

.year-col-link .year-tick,
.narrow-year-link .year-tick {
	fill: var(--blue);
	text-decoration-line: underline;
	text-underline-offset: 2px;
}

.year-col-link:hover .year-tick,
.year-col-link:focus-visible .year-tick,
.narrow-year-link:hover .year-tick,
.narrow-year-link:focus-visible .year-tick {
	fill: var(--blue-hover);
}

.year-tick {
	fill: var(--muted);
	font-size: 12.5px;
	font-weight: 540;
	font-family: var(--body);
}

@media (min-width: 43.75rem) and (max-width: 47.99rem) {
	.panel-heading,
	.year-tick {
		font-size: 14px;
	}
}

@media (max-width: 43.74rem) {
	.inv-years-chart {
		padding: 0.65rem 0.6rem;
	}

	.inv-svg-desktop {
		display: none;
	}

	.inv-svg-narrow {
		display: block;
	}

	.inv-svg-narrow .panel-heading,
	.inv-svg-narrow .year-tick {
		font-size: 10px;
	}
}

@media (max-width: 34.99rem) {
	.inv-svg-narrow .panel-heading,
	.inv-svg-narrow .year-tick {
		font-size: 13px;
	}
}

@media (max-width: 25.99rem) {
	.inv-svg-narrow .panel-heading,
	.inv-svg-narrow .year-tick {
		font-size: 17.5px;
	}
}
</style>
