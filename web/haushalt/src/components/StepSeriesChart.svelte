<script lang="ts">
// Build-time step chart for municipal tax assessment rates (Hebesätze) across
// fiscal years. Renders SVG with D3 scales and curveStepAfter; missing years
// AND documented breaks interrupt the step path cleanly (never plotted as zero
// and never bridging across a break). Marks source switches (e.g. statistics ->
// budget bylaws) with a vertical line and label, and prints verbatim break
// sentences directly below the chart. Uses only portal colour tokens
// (--hh-color via slot-* and shade-*) and .is-actual markers.
// Imports no catalogue or formatter.

import { scaleLinear } from "d3-scale";
import { curveStepAfter, line } from "d3-shape";
import type {
	BreakNoteEntry,
	ChartYTick,
	ResolvedSeriesBreak,
	StepChartSeries,
	StepSeriesPoint,
	TaxRatesSourceTransition,
} from "../lib/finance-stats.ts";

interface Props {
	idPrefix: string;
	captionTitle: string;
	description: string;
	altSentence: string;
	years: readonly number[];
	yTicks: readonly ChartYTick[];
	series: readonly StepChartSeries[];
	breaks?: readonly ResolvedSeriesBreak[];
	breakNotes?: readonly BreakNoteEntry[];
	breakLegendLabel?: string;
	/** When set, a break note whose verbatim text equals this string is omitted below the chart (already shown above). */
	omitLeadBreakText?: string | null;
	/** Hide the prose source-transition paragraph below the chart (e.g. when moved into the folded table). */
	hideSourceNote?: boolean;
	sourceTransition?: TaxRatesSourceTransition | null;
	/** Optional fixed geometry overrides so multiple stacked charts share exact year alignment. */
	fixedPadLeft?: number;
	fixedPadRight?: number;
	fixedWidth?: number;
}

const {
	idPrefix,
	captionTitle,
	description,
	altSentence,
	years,
	yTicks,
	series,
	breaks = [],
	breakNotes = [],
	breakLegendLabel,
	omitLeadBreakText = null,
	hideSourceNote = false,
	sourceTransition = null,
	fixedPadLeft,
	fixedPadRight,
	fixedWidth,
}: Props = $props();

const PAD_TOP = $derived(breaks.length > 0 || sourceTransition ? 40 : 24);
const PAD_BOTTOM = 44;
const PAD_LEFT = $derived(fixedPadLeft ?? 80);
const PAD_RIGHT = $derived(fixedPadRight ?? 32);
const HEIGHT = 244;

/** Split a series's points into contiguous segments interrupted at null values AND at any break year. */
function splitStepSegments(points: readonly StepSeriesPoint[], breakYears: ReadonlySet<number>): StepSeriesPoint[][] {
	const segments: StepSeriesPoint[][] = [];
	let current: StepSeriesPoint[] = [];
	for (const pt of points) {
		if (pt.value === null) {
			if (current.length > 0) {
				segments.push(current);
				current = [];
			}
			continue;
		}
		if (breakYears.has(pt.year) && current.length > 0) {
			segments.push(current);
			current = [pt];
		} else {
			current.push(pt);
		}
	}
	if (current.length > 0) segments.push(current);
	return segments;
}

const layout = $derived.by(() => {
	const count = Math.max(1, years.length);
	const width = fixedWidth ?? Math.min(620, Math.max(480, PAD_LEFT + PAD_RIGHT + count * 22));
	const minYear = years[0] ?? 0;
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
	const minTickGapPx = 48;
	const lastYearTick = years[years.length - 1];
	const lastTickX = lastYearTick !== undefined ? Math.round(xScale(lastYearTick) * 10) / 10 : 0;
	const xTicks: { year: number; x: number }[] = [];
	for (let idx = 0; idx < years.length; idx++) {
		const year = years[idx];
		const x = Math.round(xScale(year) * 10) / 10;
		const isFirst = idx === 0;
		const isLast = idx === years.length - 1;
		if (isFirst || isLast) {
			if (isLast && xTicks.length > 0 && x - xTicks[xTicks.length - 1].x < minTickGapPx) {
				if (xTicks.length > 1) xTicks.pop();
			}
			if (xTicks.length === 0 || xTicks[xTicks.length - 1].year !== year) {
				xTicks.push({ year, x });
			}
			continue;
		}
		if (sparseTicks && year % 5 !== 0) continue;
		const prevX = xTicks[xTicks.length - 1]?.x ?? -Infinity;
		if (x - prevX >= minTickGapPx && lastTickX - x >= minTickGapPx) {
			xTicks.push({ year, x });
		}
	}
	const midTickIdx = xTicks.length >= 3 ? Math.floor(xTicks.length / 2) : -1;
	const xTicksStyled = xTicks.map((t, i) => ({
		...t,
		phoneKeep: i === 0 || i === xTicks.length - 1 || i === midTickIdx,
	}));

	const gridTicks = yTicks.map((yt) => ({
		value: yt.value,
		label: yt.label,
		y: Math.round(yScale(yt.value) * 10) / 10,
	}));

	const renderedSeries = series.map((s) => {
		const breakSet = new Set(s.breakYears ?? []);
		const segs = splitStepSegments(s.points, breakSet);
		const segmentPaths = segs.map((seg) => (seg.length >= 2 ? (stepLine(seg) ?? "") : "")).filter((d) => d.length > 0);
		return {
			...s,
			segmentPaths,
			plottedPoints: s.points
				.filter((p): p is StepSeriesPoint & { value: number } => p.value !== null)
				.map((p) => ({
					...p,
					x: Math.round(xScale(p.year) * 10) / 10,
					y: Math.round(yScale(p.value) * 10) / 10,
				})),
		};
	});

	const sourceYear =
		sourceTransition && sourceTransition.year > minYear && sourceTransition.year <= maxYear
			? sourceTransition.year
			: null;

	const visibleBreakNotes = breakNotes
		.filter((n) => !omitLeadBreakText || n.text.trim() !== omitLeadBreakText.trim())
		.map((n, idx) => ({ num: idx + 1, year: n.year, text: n.text }));
	const visibleNumByYear = new Map<number, number>();
	for (const n of visibleBreakNotes) {
		if (!visibleNumByYear.has(n.year)) visibleNumByYear.set(n.year, n.num);
	}

	const breakLines = breaks
		.filter((b) => b.year > minYear && b.year <= maxYear)
		.map((b) => {
			const x = Math.round(((xScale(b.year - 1) + xScale(b.year)) / 2) * 10) / 10;
			const anchor = x > width - PAD_RIGHT - 64 ? "end" : "middle";
			const labelX = anchor === "end" ? Math.min(x + 4, width - PAD_RIGHT) : x;
			const num = visibleNumByYear.get(b.year) ?? null;
			return { year: b.year, num, label: b.label, x, labelX, anchor };
		});

	const sourceLine =
		sourceYear !== null && sourceTransition && !breakLines.some((b) => b.year === sourceYear)
			? (() => {
					const x = Math.round(((xScale(sourceYear - 1) + xScale(sourceYear)) / 2) * 10) / 10;
					const anchor = x > width - PAD_RIGHT - 54 ? "end" : "middle";
					const labelX = anchor === "end" ? Math.min(x + 4, width - PAD_RIGHT) : x;
					return { year: sourceYear, label: sourceTransition.label, x, labelX, anchor };
				})()
			: null;

	return {
		width,
		height: HEIGHT,
		xTicks: xTicksStyled,
		gridTicks,
		renderedSeries,
		breakLines,
		visibleBreakNotes,
		sourceLine,
	};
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
			{#if layout.breakLines.length > 0 && breakLegendLabel}
				<span class="leg-item" data-step-break-legend>
					<span class="leg-break-rule" aria-hidden="true"></span>
					{breakLegendLabel}
				</span>
			{/if}
			{#if layout.sourceLine && sourceTransition}
				<span class="leg-item" data-step-source-legend>
					<span class="leg-source-rule" aria-hidden="true"></span>
					{sourceTransition.label} ({sourceTransition.year})
				</span>
			{/if}
			{#if sourceTransition}
				<span class="leg-item" data-step-bylaw-legend>
					<span class="leg-hollow" aria-hidden="true"></span>
					{sourceTransition.markerLegend}
				</span>
			{/if}
		</span>
	</figcaption>
	{#if description.trim().length > 0}
		<p class="chart-desc">{description}</p>
	{/if}

	<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
	<!-- biome-ignore lint/a11y/noNoninteractiveTabindex: keyboard-focusable scroll container for wide year series (WCAG 2.1.1) -->
	<section class="chart-scroll" tabindex="0" aria-labelledby={capId}>
		<svg
			viewBox={`0 0 ${layout.width} ${layout.height}`}
			role="img"
			aria-labelledby={`${titleId} ${descId}`}
			data-aligned-year-svg
		>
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

			{#each layout.breakLines as brk (brk.year)}
				<g class="step-break-marker" data-series-break-line={brk.year}>
					<line x1={brk.x} x2={brk.x} y1={PAD_TOP - 8} y2={HEIGHT - PAD_BOTTOM + 4} class="step-break-line" />
					{#if brk.num !== null}
						<text
							class="step-break-label tnum"
							x={brk.labelX}
							y={22}
							text-anchor={brk.anchor}
							data-break-badge={brk.num}
						>
							{brk.num}
						</text>
					{:else}
						<text class="step-break-label" x={brk.labelX} y={22} text-anchor={brk.anchor} data-decision-mark={brk.year}>
							{brk.label}
						</text>
					{/if}
				</g>
			{/each}

			{#if layout.sourceLine}
				<g class="step-source-marker" data-source-transition-line={layout.sourceLine.year}>
					<line
						x1={layout.sourceLine.x}
						x2={layout.sourceLine.x}
						y1={PAD_TOP - 8}
						y2={HEIGHT - PAD_BOTTOM + 4}
						class="step-source-line"
					/>
					<text class="step-source-label" x={layout.sourceLine.labelX} y={14} text-anchor={layout.sourceLine.anchor}>
						{layout.sourceLine.label}
					</text>
				</g>
			{/if}

			{#each layout.renderedSeries as s (s.code)}
				<g
					class={`step-series slot-${s.colorSlot} shade-${s.colorShade}`}
					data-step-series={s.code}
					data-slot={s.colorSlot}
				>
					{#each s.segmentPaths as pathD, segIdx (`${s.code}-seg-${segIdx}`)}
						<path class={`step-path is-${s.lineStyle}`} d={pathD} fill="none" />
					{/each}
					{#each s.plottedPoints as pt (pt.year)}
						<g data-step-point={pt.year} data-point-source={pt.sourceKind ?? undefined}>
							<title>{pt.markAlt}</title>
							{#if s.markerShape === "square"}
								<rect
									class={`step-marker ${pt.sourceKind === "bylaw" ? "is-bylaw" : "is-actual"}`}
									x={pt.x - 3}
									y={pt.y - 3}
									width="6"
									height="6"
								/>
							{:else if s.markerShape === "diamond"}
								<polygon
									class={`step-marker ${pt.sourceKind === "bylaw" ? "is-bylaw" : "is-actual"}`}
									points={`${pt.x},${pt.y - 4.2} ${pt.x + 4.2},${pt.y} ${pt.x},${pt.y + 4.2} ${pt.x - 4.2},${pt.y}`}
								/>
							{:else}
								<circle
									class={`step-marker ${pt.sourceKind === "bylaw" ? "is-bylaw" : "is-actual"}`}
									cx={pt.x}
									cy={pt.y}
									r="3.2"
								/>
							{/if}
						</g>
					{/each}
				</g>
			{/each}

			{#each layout.xTicks as xt (xt.year)}
				<text
					class={xt.phoneKeep ? "year-tick tnum" : "year-tick year-tick-desktop-only tnum"}
					x={xt.x}
					y={HEIGHT - 14}
					text-anchor="middle"
					data-axis-year={xt.year}
				>
					{xt.year}
				</text>
			{/each}
		</svg>
	</section>

	{#if layout.visibleBreakNotes.length > 0}
		<ol class="step-break-notes" data-chart-break-notes>
			{#each layout.visibleBreakNotes as note (`${note.num}-${note.year}-${note.text}`)}
				<li data-break-note-num={note.num} data-break-note-year={note.year}>
					<span class="break-num-badge tnum" aria-hidden="true">{note.num}</span>
					<strong class="tnum">{note.year}:</strong>{" "}{note.text}
				</li>
			{/each}
		</ol>
	{/if}

	{#if sourceTransition && !hideSourceNote}
		<p class="step-source-note" data-source-transition-note>
			{sourceTransition.note}
		</p>
	{/if}
</figure>

<style>
.step-chart {
	margin: 0;
	padding: 1.15rem 1.25rem;
	max-width: 58rem;
	min-width: 0;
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

.leg-line.is-dotted {
	border-top-style: dotted;
}

.leg-break-rule {
	display: inline-block;
	width: 0;
	height: 0.9rem;
	border-left: 1.5px dashed var(--muted);
}

.leg-hollow {
	display: inline-block;
	width: 0.6rem;
	height: 0.6rem;
	border: 2px solid var(--ink);
	border-radius: 50%;
}

.leg-source-rule {
	display: inline-block;
	width: 0;
	height: 0.9rem;
	border-left: 1.5px dotted var(--ink);
}

.chart-scroll {
	max-width: 100%;
	overflow-x: auto;
}

.step-chart :global(svg) {
	display: block;
	width: 100%;
	min-width: 0;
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

.step-chart :global(.step-break-line) {
	stroke: var(--muted);
	stroke-width: 1.25;
	stroke-dasharray: 4 3;
}

.step-chart :global(.step-source-line) {
	stroke: var(--ink);
	stroke-width: 1.25;
	stroke-dasharray: 2 3;
}

.step-chart :global(.step-break-label),
.step-chart :global(.step-source-label) {
	fill: var(--muted);
	font-size: 11.5px;
	font-weight: 560;
	font-family: var(--body);
}

.step-chart :global(.step-path) {
	stroke: var(--hh-color);
	stroke-width: 2.25;
	stroke-linejoin: miter;
}

.step-chart :global(.step-path.is-dashed) {
	stroke-dasharray: 6 3;
}

.step-chart :global(.step-path.is-dotted) {
	stroke-dasharray: 2 3;
}

.step-chart :global(.step-marker) {
	fill: var(--hh-color);
	stroke: var(--hh-color);
	stroke-width: 1.5;
}

.step-chart :global(.step-marker.is-bylaw) {
	fill: var(--surface);
	stroke: var(--hh-color);
	stroke-width: 2;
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

.step-break-notes {
	margin: 0.65rem 0 0;
	padding-inline-start: 0;
	list-style: none;
	display: grid;
	gap: 0.25rem;
	font-size: 0.84rem;
	line-height: 1.45;
	color: var(--muted);
	max-width: 72ch;
}

.break-num-badge {
	display: inline-flex;
	align-items: center;
	justify-content: center;
	min-width: 1.25em;
	height: 1.25em;
	margin-inline-end: 0.35rem;
	padding: 0 0.25em;
	border: 1px solid var(--arbo-border-strong);
	border-radius: 999px;
	font-size: 0.78em;
	font-weight: 650;
	color: var(--ink);
}

.step-break-notes strong {
	color: var(--ink);
	font-weight: 620;
}

.step-source-note {
	margin: 0.55rem 0 0;
	font-size: 0.84rem;
	line-height: 1.45;
	color: var(--muted);
	max-width: 72ch;
}

@media (max-width: 47.99rem) {
	.step-chart {
		padding: 0.7rem 0.55rem;
	}

	.chart-legend {
		flex-direction: column;
		align-items: flex-start;
		gap: 0.25rem;
	}

	.leg-item {
		white-space: nowrap;
	}
}

@media (max-width: 32rem) {
	.step-chart :global(.year-tick-desktop-only) {
		display: none;
	}

	.step-chart :global(.y-tick),
	.step-chart :global(.year-tick),
	.step-chart :global(.step-break-label),
	.step-chart :global(.step-source-label) {
		font-size: 24px;
	}
}
</style>
