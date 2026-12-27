<script lang="ts">
// Build-time accessible SVG line chart for the year-end cash balance
// ("Kassenbestand") on `/verlauf/` (`/en/trend/`).
// Supports positive and negative balances with an explicit 0 € baseline,
// keeps annual accounts, in-force plan, and `original_plan` stretches strictly
// disconnected, interrupts at every API-flagged break, renders distinct marker
// shapes and line dashes, works without JavaScript and in forced colours.
// Imports no catalogue or formatter.

import { scaleLinear } from "d3-scale";
import { line } from "d3-shape";
import { assignBreakLabelRows, SHARED_NARROW_PAD_LEFT } from "../lib/label-rows.ts";
import type { CashChartModel, CashPoint } from "../lib/statement.ts";

interface Props {
	idPrefix: string;
	model: CashChartModel;
	fixedWidth?: number;
	fixedPadLeft?: number;
	fixedPadRight?: number;
}

const { idPrefix, model, fixedWidth = 760, fixedPadLeft = 84, fixedPadRight = 32 }: Props = $props();

const DESKTOP_HEIGHT = 256;
const NARROW_WIDTH = 492;
const NARROW_HEIGHT = 264;
const NARROW_PAD_RIGHT = 36;

function splitSegments(points: readonly CashPoint[], breakYears: ReadonlySet<number>): CashPoint[][] {
	const segments: CashPoint[][] = [];
	let current: CashPoint[] = [];
	for (const pt of points) {
		const prev = current[current.length - 1];
		const yearGap = prev !== undefined && pt.year - prev.year > 1;
		if ((pt.breakBefore || breakYears.has(pt.year) || yearGap) && current.length > 0) {
			segments.push(current);
			current = [pt];
		} else {
			current.push(pt);
		}
	}
	if (current.length > 0) segments.push(current);
	return segments;
}

function buildLayout(isNarrow: boolean) {
	const width = isNarrow ? NARROW_WIDTH : fixedWidth;
	const baseHeight = isNarrow ? NARROW_HEIGHT : DESKTOP_HEIGHT;
	const padLeft = isNarrow ? SHARED_NARROW_PAD_LEFT : fixedPadLeft;
	const padRight = isNarrow ? NARROW_PAD_RIGHT : fixedPadRight;
	const basePadTop = isNarrow ? 32 : 26;
	const padBottom = isNarrow ? 48 : 40;

	const years = model.years;
	const minYear = years[0] ?? 0;
	const maxYear = years[years.length - 1] ?? minYear + 1;
	const xDomainMax = maxYear === minYear ? minYear + 1 : maxYear;
	const xScale = scaleLinear()
		.domain([minYear, xDomainMax])
		.range([padLeft + (years.length === 1 ? (width - padLeft - padRight) / 2 : 0), width - padRight]);

	const breakRowStep = isNarrow ? 18 : 14;
	const rawBreaks = (model.breaks ?? [])
		.filter((brk) => years.includes(brk.toYear))
		.map((brk) => {
			const xTo = xScale(brk.toYear);
			const xFrom = years.includes(brk.fromYear) ? xScale(brk.fromYear) : xTo - 24;
			const x = Math.round(((xFrom + xTo) / 2) * 10) / 10;
			return { ...brk, id: brk.number, x, text: String(brk.number) };
		});
	const breakRowLayout = assignBreakLabelRows(rawBreaks, isNarrow ? 14 : 9, isNarrow ? 4 : 3);
	const extraBreakHeight = breakRowLayout.rowCount > 1 ? (breakRowLayout.rowCount - 1) * breakRowStep : 0;
	const padTop = basePadTop + extraBreakHeight;
	const height = baseHeight + extraBreakHeight;

	const yScale = scaleLinear()
		.domain([model.yMin, model.yMax])
		.range([height - padBottom, padTop]);
	const zeroY = Math.round(yScale(0) * 10) / 10;

	const gridTicks = model.yTicks.map((yt) => ({
		value: yt.value,
		label: yt.label,
		y: Math.round(yScale(yt.value) * 10) / 10,
		isZero: yt.value === 0,
	}));

	const minTickGapPx = isNarrow ? 76 : 52;
	const xTicks: { year: number; x: number }[] = [];
	const lastYear = years[years.length - 1];
	const lastX = lastYear !== undefined ? Math.round(xScale(lastYear) * 10) / 10 : 0;
	for (let i = 0; i < years.length; i++) {
		const year = years[i];
		const x = Math.round(xScale(year) * 10) / 10;
		if (i === 0 || i === years.length - 1) {
			if (i === years.length - 1 && xTicks.length > 1 && x - xTicks[xTicks.length - 1].x < minTickGapPx) {
				xTicks.pop();
			}
			if (xTicks.length === 0 || xTicks[xTicks.length - 1].year !== year) {
				xTicks.push({ year, x });
			}
			continue;
		}
		const prevX = xTicks[xTicks.length - 1]?.x ?? -Infinity;
		if (x - prevX >= minTickGapPx && lastX - x >= minTickGapPx) {
			xTicks.push({ year, x });
		}
	}

	const breakSet = new Set(model.breakYears);
	const lineGen = line<CashPoint>()
		.x((d) => Math.round(xScale(d.year) * 10) / 10)
		.y((d) => Math.round(yScale(d.value) * 10) / 10);

	const renderedSeries = model.series.map((s) => {
		const segmentPaths = splitSegments(s.points, breakSet)
			.map((seg) => (seg.length >= 2 ? (lineGen(seg) ?? "") : ""))
			.filter((d) => d.length > 0);
		const plottedPoints = s.points.map((pt) => ({
			...pt,
			x: Math.round(xScale(pt.year) * 10) / 10,
			y: Math.round(yScale(pt.value) * 10) / 10,
		}));
		return { ...s, segmentPaths, plottedPoints };
	});

	const renderedBreaks = breakRowLayout.items.map((brk) => ({
		...brk,
		labelY: padTop - 8 - brk.row * breakRowStep,
	}));

	return {
		width,
		height,
		padLeft,
		padRight,
		padTop,
		plotBottom: height - padBottom,
		zeroY,
		gridTicks,
		xTicks,
		renderedSeries,
		renderedBreaks,
	};
}

const layout = $derived.by(() => buildLayout(false));
const narrowLayout = $derived.by(() => buildLayout(true));

const capId = $derived(`${idPrefix}-cap`);
const titleId = $derived(`${idPrefix}-title`);
const descId = $derived(`${idPrefix}-desc`);
</script>

<figure class="cash-chart arbo-surface" data-cash-figure={idPrefix}>
	<figcaption id={capId}>
		<strong class="cap-title">{model.captionTitle}</strong>
		<span class="chart-legend" data-cash-chart-legend>
			{#each model.series as s (s.id)}
				<span class={`leg-item is-${s.id}`} data-cash-legend={s.id}>
					<svg class="leg-swatch" viewBox="0 0 24 12" width="24" height="12" aria-hidden="true">
						<line x1="1" x2="23" y1="6" y2="6" class={`leg-line is-${s.id}`} />
						{#if s.id === "original_plan"}
							<polygon class="cash-marker is-original_plan" points="12,1.8 16.2,6 12,10.2 7.8,6" />
						{:else if s.id === "provisional"}
							<rect class="cash-marker is-provisional" x="8.6" y="2.6" width="6.8" height="6.8" />
						{:else if s.id === "plan"}
							<circle class="cash-marker is-plan" cx="12" cy="6" r="3.4" />
						{:else}
							<circle class="cash-marker is-accounts" cx="12" cy="6" r="3.4" />
						{/if}
					</svg>
					{s.label}
				</span>
			{/each}
			{#if model.hasNegativeValues}
				<span class="leg-item is-zero-line">
					<span class="leg-zero-rule" aria-hidden="true"></span>
					{model.legendZeroLine}
				</span>
			{/if}
		</span>
	</figcaption>

	<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
	<!-- biome-ignore lint/a11y/noNoninteractiveTabindex: keyboard-focusable scroll container for narrow viewports (WCAG 2.1.1) -->
	<section class="chart-scroll" tabindex="0" aria-labelledby={capId}>
		<svg
			class="cash-svg-desktop"
			viewBox={`0 0 ${layout.width} ${layout.height}`}
			role="img"
			aria-labelledby={`${titleId} ${descId}`}
			data-cash-chart
		>
			<title id={titleId}>{model.captionTitle}</title>
			<desc id={descId}>{model.altSentence}</desc>

			{#if model.hasNegativeValues}
				<rect
					x={layout.padLeft}
					y={layout.zeroY}
					width={layout.width - layout.padLeft - layout.padRight}
					height={Math.max(0, layout.plotBottom - layout.zeroY)}
					class="cash-negative-band"
				/>
			{/if}

			{#each layout.gridTicks as gt (gt.value)}
				<line
					x1={layout.padLeft}
					x2={layout.width - layout.padRight}
					y1={gt.y}
					y2={gt.y}
					class={gt.isZero ? "chart-zero-axis" : "chart-grid"}
				/>
				<text class="y-tick tnum" x={layout.padLeft - 8} y={gt.y + 4} text-anchor="end">{gt.label}</text>
			{/each}

			{#each layout.renderedBreaks as brk (brk.number)}
				<g class="cash-break" data-cash-break-line={brk.number}>
					<title>{brk.text}</title>
					<line x1={brk.x} x2={brk.x} y1={layout.padTop} y2={layout.plotBottom} class="cash-break-line" />
					<text class="break-num tnum" x={brk.x} y={brk.labelY} text-anchor="middle">
						{brk.number}
					</text>
				</g>
			{/each}

			{#each layout.renderedSeries as s (s.id)}
				<g class={`cash-series is-${s.id}`} data-cash-series={s.id}>
					{#each s.segmentPaths as d, segIdx (`${s.id}-seg-${segIdx}`)}
						<path class={`cash-path is-${s.id}`} {d} fill="none" />
					{/each}
					{#each s.plottedPoints as pt (pt.year)}
						<g data-cash-year={pt.year} data-cash-source={pt.seriesKind} data-cash-point-doc={pt.docSha256}>
							<title>{pt.markAlt}</title>
							{#if s.id === "original_plan"}
								<polygon
									class="cash-marker is-original_plan"
									points={`${pt.x},${pt.y - 5} ${pt.x + 5},${pt.y} ${pt.x},${pt.y + 5} ${pt.x - 5},${pt.y}`}
								/>
							{:else if s.id === "provisional"}
								<rect class="cash-marker is-provisional" x={pt.x - 4} y={pt.y - 4} width="8" height="8" />
							{:else if s.id === "plan"}
								<circle class="cash-marker is-plan" cx={pt.x} cy={pt.y} r="4.2" />
								<circle class="cash-plan-halo" cx={pt.x} cy={pt.y} r="7.2" fill="none" />
							{:else}
								<circle class="cash-marker is-accounts" cx={pt.x} cy={pt.y} r="4.2" />
							{/if}
						</g>
					{/each}
				</g>
			{/each}

			{#each layout.xTicks as xt (xt.year)}
				<text class="year-tick tnum" x={xt.x} y={layout.height - 10} text-anchor="middle" data-axis-year={xt.year}>
					{xt.year}
				</text>
			{/each}
		</svg>

		<svg
			class="cash-svg-narrow"
			viewBox={`0 0 ${narrowLayout.width} ${narrowLayout.height}`}
			role="img"
			aria-labelledby={`${titleId} ${descId}`}
		>
			<title>{model.captionTitle}</title>
			{#if model.hasNegativeValues}
				<rect
					x={narrowLayout.padLeft}
					y={narrowLayout.zeroY}
					width={narrowLayout.width - narrowLayout.padLeft - narrowLayout.padRight}
					height={Math.max(0, narrowLayout.plotBottom - narrowLayout.zeroY)}
					class="cash-negative-band"
				/>
			{/if}

			{#each narrowLayout.gridTicks as gt (gt.value)}
				<line
					x1={narrowLayout.padLeft}
					x2={narrowLayout.width - narrowLayout.padRight}
					y1={gt.y}
					y2={gt.y}
					class={gt.isZero ? "chart-zero-axis" : "chart-grid"}
				/>
				<text class="y-tick tnum" x={narrowLayout.padLeft - 6} y={gt.y + 4} text-anchor="end">{gt.label}</text>
			{/each}

			{#each narrowLayout.renderedBreaks as brk (brk.number)}
				<g class="cash-break">
					<title>{brk.text}</title>
					<line x1={brk.x} x2={brk.x} y1={narrowLayout.padTop} y2={narrowLayout.plotBottom} class="cash-break-line" />
					<text class="break-num tnum" x={brk.x} y={brk.labelY} text-anchor="middle">
						{brk.number}
					</text>
				</g>
			{/each}

			{#each narrowLayout.renderedSeries as s (s.id)}
				<g class={`cash-series is-${s.id}`}>
					{#each s.segmentPaths as d, segIdx (`${s.id}-n-seg-${segIdx}`)}
						<path class={`cash-path is-${s.id}`} {d} fill="none" />
					{/each}
					{#each s.plottedPoints as pt (pt.year)}
						<g>
							<title>{pt.markAlt}</title>
							{#if s.id === "original_plan"}
								<polygon
									class="cash-marker is-original_plan"
									points={`${pt.x},${pt.y - 4.4} ${pt.x + 4.4},${pt.y} ${pt.x},${pt.y + 4.4} ${pt.x - 4.4},${pt.y}`}
								/>
							{:else if s.id === "provisional"}
								<rect class="cash-marker is-provisional" x={pt.x - 3.6} y={pt.y - 3.6} width="7.2" height="7.2" />
							{:else if s.id === "plan"}
								<circle class="cash-marker is-plan" cx={pt.x} cy={pt.y} r="3.6" />
								<circle class="cash-plan-halo" cx={pt.x} cy={pt.y} r="6.4" fill="none" />
							{:else}
								<circle class="cash-marker is-accounts" cx={pt.x} cy={pt.y} r="3.6" />
							{/if}
						</g>
					{/each}
				</g>
			{/each}

			{#each narrowLayout.xTicks as xt (xt.year)}
				<text class="year-tick tnum" x={xt.x} y={narrowLayout.height - 8} text-anchor="middle">
					{xt.year}
				</text>
			{/each}
		</svg>
	</section>
</figure>

<style>
.cash-chart {
	margin: 0;
	padding: 1.15rem 1.25rem;
	max-width: 58rem;
	min-width: 0;
}

.cash-chart figcaption {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	justify-content: space-between;
	gap: 0.45rem 1.25rem;
	margin-bottom: 0.65rem;
	font-size: 0.92rem;
	color: var(--ink);
}

.cap-title {
	font-weight: 600;
}

.chart-legend {
	display: flex;
	flex-wrap: wrap;
	gap: 0.35rem 1rem;
	font-size: 0.82rem;
	color: var(--muted);
}

.leg-item {
	display: inline-flex;
	align-items: center;
	gap: 0.38rem;
}

.leg-swatch {
	display: inline-block;
	width: 1.5rem;
	height: 0.75rem;
	flex: none;
	overflow: visible;
}

.leg-line {
	stroke: var(--hh-whole);
	stroke-width: 2.25;
}

.leg-line.is-provisional {
	stroke-dasharray: 4 2.5;
}

.leg-line.is-plan {
	stroke-dasharray: 5 3;
}

.leg-line.is-original_plan {
	stroke: var(--muted);
	stroke-dasharray: 2 3;
}

.leg-zero-rule {
	display: inline-block;
	width: 1.1rem;
	height: 0;
	border-top: 2px solid var(--ink);
}

.chart-scroll {
	max-width: 100%;
	overflow-x: auto;
}

.cash-svg-desktop,
.cash-svg-narrow {
	display: block;
	width: 100%;
	height: auto;
}

.cash-svg-narrow {
	display: none;
}

.cash-negative-band {
	fill: var(--surface-2);
	opacity: 0.65;
}

.chart-grid {
	stroke: var(--arbo-hairline);
	stroke-width: 1;
}

.chart-zero-axis {
	stroke: var(--ink);
	stroke-width: 1.5;
}

.y-tick,
.year-tick {
	fill: var(--muted);
	font-size: 12px;
}

.cash-path {
	stroke: var(--hh-whole);
	stroke-width: 2.4;
	stroke-linecap: round;
	stroke-linejoin: round;
}

.cash-path.is-provisional {
	stroke-dasharray: 4 3;
}

.cash-path.is-plan {
	stroke-dasharray: 6 4;
}

.cash-path.is-original_plan {
	stroke: var(--muted);
	stroke-dasharray: 2.5 3.5;
}

.cash-marker.is-accounts {
	fill: var(--hh-whole);
	stroke: var(--surface);
	stroke-width: 1.5;
}

.cash-marker.is-provisional {
	fill: var(--surface);
	stroke: var(--hh-whole);
	stroke-width: 2;
}

.cash-marker.is-plan {
	fill: var(--surface);
	stroke: var(--hh-whole);
	stroke-width: 2.2;
}

.cash-plan-halo {
	stroke: var(--hh-whole);
	stroke-width: 1.1;
	stroke-dasharray: 2.5 2;
}

.cash-marker.is-original_plan {
	fill: var(--surface);
	stroke: var(--muted);
	stroke-width: 2;
}

.cash-break-line {
	stroke: var(--muted);
	stroke-width: 1.4;
	stroke-dasharray: 4 3;
}

.break-num {
	fill: var(--muted);
	font-size: 11px;
	font-weight: 700;
}

@media (max-width: 47.99rem) {
	.cash-chart {
		padding: 0.7rem 0.55rem;
	}

	.chart-legend {
		flex-direction: column;
		align-items: flex-start;
		gap: 0.25rem;
	}
}

@media (max-width: 43.74rem) {
	.cash-svg-desktop {
		display: none;
	}
	.cash-svg-narrow {
		display: block;
	}
	.cash-svg-narrow text {
		font-size: 12px;
	}
}

@media (max-width: 34.99rem) {
	.cash-svg-narrow text {
		font-size: 16px;
	}
}

@media (max-width: 25.99rem) {
	.cash-svg-narrow text {
		font-size: 20px;
	}
}

@media (max-width: 22.49rem) {
	.cash-svg-narrow text {
		font-size: 23px;
	}
}
</style>
