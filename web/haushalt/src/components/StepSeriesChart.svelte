<script lang="ts">
// Build-time step chart for municipal tax assessment rates (Hebesätze) across
// fiscal years. Renders SVG with D3 scales and curveStepAfter; missing years
// break the step path cleanly (never plotted as zero). Uses only portal colour
// tokens (--hh-color via slot-* and shade-*) and .is-actual markers.
// Imports no catalogue or formatter.

import { scaleLinear } from "d3-scale";
import { curveStepAfter, line } from "d3-shape";
import type { ChartYTick, StepChartSeries, StepSeriesPoint } from "../lib/finance-stats.ts";

interface Props {
	idPrefix: string;
	captionTitle: string;
	description: string;
	altSentence: string;
	years: readonly number[];
	yTicks: readonly ChartYTick[];
	series: readonly StepChartSeries[];
}

const { idPrefix, captionTitle, description, altSentence, years, yTicks, series }: Props = $props();

const PAD_TOP = 20;
const PAD_BOTTOM = 38;
const PAD_LEFT = 56;
const PAD_RIGHT = 24;
const HEIGHT = 215;

const layout = $derived.by(() => {
	const count = Math.max(1, years.length);
	const width = Math.max(560, PAD_LEFT + PAD_RIGHT + count * 30);
	const minYear = years[0] ?? 2006;
	const maxYear = years[years.length - 1] ?? minYear + 1;

	const allVals: number[] = yTicks.map((t) => t.value);
	for (const s of series) {
		for (const p of s.points) {
			if (p.value !== null) allVals.push(p.value);
		}
	}
	const minVal = allVals.length > 0 ? Math.min(...allVals) : 0;
	const maxVal = allVals.length > 0 ? Math.max(...allVals) : 100;

	const xScale = scaleLinear()
		.domain([minYear, maxYear === minYear ? minYear + 1 : maxYear])
		.range([PAD_LEFT, width - PAD_RIGHT]);
	const yScale = scaleLinear()
		.domain([minVal, maxVal === minVal ? minVal + 10 : maxVal])
		.range([HEIGHT - PAD_BOTTOM, PAD_TOP]);

	const stepLine = line<StepSeriesPoint>()
		.defined((d) => d.value !== null)
		.x((d) => Math.round(xScale(d.year) * 10) / 10)
		.y((d) => Math.round(yScale(d.value ?? 0) * 10) / 10)
		.curve(curveStepAfter);

	const sparseTicks = years.length > 12;
	const xTicks = years
		.map((year, idx) => ({
			year,
			x: Math.round(xScale(year) * 10) / 10,
			show: !sparseTicks || idx === 0 || idx === years.length - 1 || year % 5 === 0,
		}))
		.filter((t) => t.show);

	const gridTicks = yTicks.map((yt) => ({
		value: yt.value,
		label: yt.label,
		y: Math.round(yScale(yt.value) * 10) / 10,
	}));

	const renderedSeries = series.map((s) => ({
		...s,
		pathD: stepLine([...s.points]) ?? "",
		plottedPoints: s.points
			.filter((p): p is StepSeriesPoint & { value: number } => p.value !== null)
			.map((p) => ({
				...p,
				x: Math.round(xScale(p.year) * 10) / 10,
				y: Math.round(yScale(p.value) * 10) / 10,
			})),
	}));

	return { width, height: HEIGHT, xTicks, gridTicks, renderedSeries };
});

const capId = $derived(`${idPrefix}-cap`);
const titleId = $derived(`${idPrefix}-title`);
const descId = $derived(`${idPrefix}-desc`);
</script>

<figure class="step-chart arbo-surface" data-step-series-chart>
	<figcaption id={capId}>
		<strong class="cap-title">{captionTitle}</strong>
		<span class="chart-legend" data-step-chart-legend>
			{#each series as s (s.code)}
				<span class={`leg-item slot-${s.colorSlot} shade-${s.colorShade}`} data-series-legend={s.code}>
					<span class={`leg-line is-${s.lineStyle} shape-${s.markerShape}`} aria-hidden="true"></span>
					{s.label}
				</span>
			{/each}
		</span>
	</figcaption>
	<p class="chart-desc">{description}</p>

	<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
	<!-- biome-ignore lint/a11y/noNoninteractiveTabindex: keyboard-focusable scroll container for wide year series (WCAG 2.1.1) -->
	<section class="chart-scroll" tabindex="0" aria-labelledby={capId}>
		<svg viewBox={`0 0 ${layout.width} ${layout.height}`} role="img" aria-labelledby={`${titleId} ${descId}`}>
			<title id={titleId}>{captionTitle}</title>
			<desc id={descId}>{altSentence}</desc>

			{#each layout.gridTicks as gt (gt.value)}
				<line x1={PAD_LEFT} x2={layout.width - PAD_RIGHT} y1={gt.y} y2={gt.y} class="chart-grid" />
				<text class="y-tick tnum" x={PAD_LEFT - 8} y={gt.y + 4} text-anchor="end">{gt.label}</text>
			{/each}

			<line
				x1={PAD_LEFT}
				x2={layout.width - PAD_RIGHT}
				y1={HEIGHT - PAD_BOTTOM}
				y2={HEIGHT - PAD_BOTTOM}
				class="chart-axis"
			/>

			{#each layout.renderedSeries as s (s.code)}
				<g
					class={`step-series slot-${s.colorSlot} shade-${s.colorShade}`}
					data-step-series={s.code}
					data-slot={s.colorSlot}
				>
					{#if s.pathD}
						<path class={`step-path is-${s.lineStyle}`} d={s.pathD} fill="none" />
					{/if}
					{#each s.plottedPoints as pt (pt.year)}
						<g data-step-point={pt.year}>
							<title>{pt.markAlt}</title>
							{#if s.markerShape === "square"}
								<rect class="step-marker is-actual" x={pt.x - 3} y={pt.y - 3} width="6" height="6" />
							{:else}
								<circle class="step-marker is-actual" cx={pt.x} cy={pt.y} r="3.2" />
							{/if}
						</g>
					{/each}
				</g>
			{/each}

			{#each layout.xTicks as xt (xt.year)}
				<text class="year-tick tnum" x={xt.x} y={HEIGHT - 14} text-anchor="middle">{xt.year}</text>
			{/each}
		</svg>
	</section>
</figure>

<style>
.step-chart {
	margin: 0;
	padding: 1.15rem 1.25rem;
	max-width: 58rem;
}

.step-chart figcaption {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	justify-content: space-between;
	gap: 0.45rem 1.25rem;
	margin-bottom: 0.55rem;
	font-size: 0.92rem;
	color: var(--ink);
}

.cap-title {
	font-weight: 600;
}

.chart-desc {
	margin: 0 0 0.75rem;
	font-size: 0.86rem;
	line-height: 1.45;
	color: var(--muted);
	max-width: 68ch;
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
	gap: 0.4rem;
}

.leg-line {
	display: inline-block;
	width: 1.25rem;
	height: 0;
	border-top: 2.5px solid var(--hh-color);
	position: relative;
}

.leg-line.is-dashed {
	border-top-style: dashed;
}

.chart-scroll {
	max-width: 100%;
	overflow-x: auto;
}

.step-chart :global(svg) {
	display: block;
	width: 100%;
	height: auto;
}

.step-chart :global(.chart-grid) {
	stroke: var(--arbo-hairline);
	stroke-width: 1;
}

.step-chart :global(.chart-axis) {
	stroke: var(--arbo-border-strong);
	stroke-width: 1.5;
}

.step-chart :global(.step-path) {
	stroke: var(--hh-color);
	stroke-width: 2.25;
	stroke-linejoin: miter;
}

.step-chart :global(.step-path.is-dashed) {
	stroke-dasharray: 6 3;
}

.step-chart :global(.step-marker) {
	fill: var(--hh-color);
	stroke: var(--hh-color);
}

.step-chart :global(.y-tick),
.step-chart :global(.year-tick) {
	fill: var(--muted);
	font-size: 11.5px;
	font-family: var(--body);
}

.step-chart :global(.year-tick) {
	font-size: 12px;
	font-weight: 540;
}

@media (max-width: 47.99rem) {
	.step-chart {
		padding: 0.85rem;
	}
}
</style>
