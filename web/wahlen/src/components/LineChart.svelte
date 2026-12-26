<script lang="ts">
// Single reusable line-chart component for all time-series views of the
// elections portal (places, place vs. municipality comparison, municipality
// history, turnout, postal-card share, and Start's compact turnout preview).
// - Straight segments only (M/L), never smoothed
// - One point per election placed at its date, never equal steps
// - Non-overlapping end labels with name + last value
// - Breaks stop the line with numbered markers and always-visible text notes
// - Folded small parties open without JavaScript via native <details>
// - Dual desktop / 320 px SVG layout without horizontal scrolling or JS
// - Lines distinguished by colour, stroke dash pattern, and point marker shape.

import {
	type ChartLayout,
	type ChartSeriesInput,
	computeLineChartLayout,
	type MarkerShape,
	markerPolygonPoints,
	markerSquareBox,
} from "../lib/chart-layout.ts";

export interface FoldedTableRow {
	readonly id: string;
	readonly label: string;
	readonly fullName: string;
	readonly colourClass: string;
	readonly cells: readonly { readonly shareText: string; readonly votesText: string }[];
}

interface Props {
	series: readonly ChartSeriesInput[];
	foldedSeries?: readonly ChartSeriesInput[];
	foldedTableColumns?: readonly string[];
	foldedTableRows?: readonly FoldedTableRow[];
	ariaLabel: string;
	yUnit?: string;
	compact?: boolean;
	paired?: boolean;
	forceYMax?: number;
	timelineDates?: readonly string[];
	foldedToggleLabel?: string;
	foldedAriaLabel?: string;
	narrowMoreToggleLabel?: string;
	breaksHeading?: string;
	foldedPartyHeader?: string;
	dataLang?: string;
}

const {
	series,
	foldedSeries = [],
	foldedTableColumns = [],
	foldedTableRows = [],
	ariaLabel,
	yUnit = "%",
	compact = false,
	paired = false,
	forceYMax,
	timelineDates,
	foldedToggleLabel = "",
	foldedAriaLabel = "",
	narrowMoreToggleLabel = "",
	breaksHeading = "",
	foldedPartyHeader = "",
	dataLang,
}: Props = $props();

const WIDE_OPTS = $derived({
	width: paired ? 460 : 680,
	height: compact ? 176 : paired ? 190 : 284,
	padLeft: 34,
	padRight: paired ? 172 : 186,
	padTop: 24,
	padBottom: 28,
	minLabelGap: paired ? 17 : 18,
	minTickGap: 36,
	maxLabelChars: paired ? 14 : 16,
	yMaxFloor: 20,
	forceYMax,
	timelineDates,
});

const NARROW_LIMIT = 5;
const narrowPrimarySeries = $derived(series.length > NARROW_LIMIT && !paired ? series.slice(0, NARROW_LIMIT) : series);
const narrowExtraSeries = $derived(series.length > NARROW_LIMIT && !paired ? series.slice(NARROW_LIMIT) : []);

const NARROW_OPTS = $derived({
	width: 320,
	height: compact ? 168 : paired ? 176 : 226,
	padLeft: 28,
	padRight: 126,
	padTop: 24,
	padBottom: 26,
	minLabelGap: 17,
	minTickGap: 34,
	maxLabelChars: 10,
	yMaxFloor: 20,
	forceYMax,
	timelineDates,
});

const wideLayout = $derived(computeLineChartLayout(series, WIDE_OPTS));
const narrowLayout = $derived(computeLineChartLayout(narrowPrimarySeries, NARROW_OPTS));

const showFoldedChart = $derived(!compact && foldedSeries.length > 0 && foldedSeries.length <= 8);
const foldedWideLayout = $derived(
	showFoldedChart
		? computeLineChartLayout(foldedSeries, {
				width: 680,
				height: 210,
				padLeft: 34,
				padRight: 176,
				padTop: 22,
				padBottom: 28,
				minLabelGap: 17,
				minTickGap: 36,
				yMaxFloor: 10,
				timelineDates,
			})
		: null,
);
const foldedNarrowLayout = $derived(
	showFoldedChart
		? computeLineChartLayout(foldedSeries, {
				width: 320,
				height: 200,
				padLeft: 28,
				padRight: 118,
				padTop: 22,
				padBottom: 26,
				minLabelGap: 17,
				minTickGap: 34,
				yMaxFloor: 10,
				timelineDates,
			})
		: null,
);

const narrowExtraLayout = $derived(
	narrowExtraSeries.length > 0
		? computeLineChartLayout(narrowExtraSeries, {
				width: 320,
				height: 176,
				padLeft: 28,
				padRight: 118,
				padTop: 22,
				padBottom: 26,
				minLabelGap: 17,
				minTickGap: 34,
				yMaxFloor: 20,
				forceYMax,
				timelineDates,
			})
		: null,
);

function isHollow(shape: MarkerShape): boolean {
	return shape === "hollow-circle" || shape === "hollow-square" || shape === "hollow-diamond";
}

function isPolygon(shape: MarkerShape): boolean {
	return shape === "diamond" || shape === "hollow-diamond" || shape === "triangle-up" || shape === "triangle-down";
}

function isSquare(shape: MarkerShape): boolean {
	return shape === "square" || shape === "hollow-square";
}

function formatBreakPeriod(fromYear: string, toYear: string): string {
	return fromYear === toYear ? fromYear : `${fromYear}–${toYear}`;
}
</script>

{#snippet renderMarker(shape: MarkerShape, x: number, y: number, r: number, colourClass: string)}
	{#if isPolygon(shape)}
		<polygon
			class={`chart-marker ${colourClass}`}
			class:is-hollow={isHollow(shape)}
			points={markerPolygonPoints(shape, x, y, r)}
		/>
	{:else if isSquare(shape)}
		{@const box = markerSquareBox(x, y, r)}
		<rect
			class={`chart-marker ${colourClass}`}
			class:is-hollow={isHollow(shape)}
			x={box.x}
			y={box.y}
			width={box.size}
			height={box.size}
		/>
	{:else}
		<circle class={`chart-marker ${colourClass}`} class:is-hollow={isHollow(shape)} cx={x} cy={y} {r} />
	{/if}
{/snippet}

{#snippet renderSvg(layout: ChartLayout, cssClass: string, markerR: number, endMarkerR: number, labelAria: string)}
	<svg
		class={`line-chart-svg ${cssClass}`}
		viewBox={`0 0 ${layout.width} ${layout.height}`}
		role="img"
		aria-label={labelAria}
	>
		<g class="chart-grid" aria-hidden="true">
			{#each layout.yTicks as tick (tick.value)}
				<line
					class:grid-base={tick.value === 0}
					class="grid-line"
					x1={layout.plotLeft}
					x2={layout.plotRight}
					y1={tick.y}
					y2={tick.y}
				/>
				<text class="axis-label axis-y tnum" x={layout.yTickLabelX} y={tick.y} dy="0.34em" text-anchor="end">
					{tick.label}
				</text>
			{/each}
			<text class="axis-unit" x={layout.yTickLabelX} y={layout.yUnitY} text-anchor="end">{yUnit}</text>

			{#each layout.xTicks as tick (tick.date)}
				<line class="tick-mark" x1={tick.x} x2={tick.x} y1={layout.plotBottom} y2={layout.plotBottom} />
				<text class="axis-label axis-x tnum" x={tick.x} y={layout.xTickLabelY} text-anchor="middle">
					{tick.year}
				</text>
			{/each}
		</g>

		{#if layout.breaks.length > 0}
			<g class="chart-break-layer" aria-hidden="true">
				{#each layout.breaks as brk (brk.number)}
					<line class="break-rule" x1={brk.x} x2={brk.x} y1={layout.plotTop} y2={layout.plotBottom} />
					<rect class="break-badge-bg" x={brk.badgeRectX} y={brk.badgeRectY} width="16" height="14" rx="3" />
					<text class="break-badge-text tnum" x={brk.badgeX} y={brk.badgeTextY} text-anchor="middle">
						{brk.number}
					</text>
				{/each}
			</g>
		{/if}

		<g class="chart-series-layer">
			{#each layout.series as s (s.id)}
				<g class={`series-group ${s.colourClass}`} data-series-id={s.id}>
					{#each s.segments as seg, idx (idx)}
						<path class="series-line" d={seg} stroke-dasharray={s.dashArray ?? undefined} />
					{/each}

					{#each s.points as pt (pt.election)}
						{@render renderMarker(s.markerShape, pt.x, pt.y, markerR, s.colourClass)}
					{/each}

					{#if s.endLabel}
						{#if s.endLabel.needsLeader}
							<path class="end-leader" d={s.endLabel.leaderPath} />
						{/if}
						{@render renderMarker(s.markerShape, s.endLabel.swatchX, s.endLabel.labelY, endMarkerR, s.colourClass)}
						<text class="end-label tnum" x={s.endLabel.labelX} y={s.endLabel.labelY} dy="0.34em" lang={dataLang}>
							<tspan class="end-label-name">{s.endLabel.name}</tspan>
							<tspan class="end-label-val"> {s.endLabel.valueText}</tspan>
							{#if s.endLabel.yearSuffix}
								<tspan class="end-label-year"> {s.endLabel.yearSuffix}</tspan>
							{/if}
						</text>
					{/if}
				</g>
			{/each}
		</g>
	</svg>
{/snippet}

<div class="line-chart-block" class:is-compact={compact} class:is-paired={paired} data-line-chart>
	{@render renderSvg(wideLayout, "chart-svg-wide", paired ? 3.5 : 3.6, 3.1, ariaLabel)}
	{@render renderSvg(narrowLayout, "chart-svg-narrow", 3.2, 2.7, ariaLabel)}

	{#if narrowExtraLayout && narrowMoreToggleLabel}
		<details class="narrow-extra-box" data-narrow-extra-series>
			<summary class="folded-summary">
				<span>{narrowMoreToggleLabel}</span>
			</summary>
			<div class="folded-inner">
				{@render renderSvg(narrowExtraLayout, "chart-svg-narrow-extra", 3.2, 2.7, narrowMoreToggleLabel)}
			</div>
		</details>
	{/if}

	{#if wideLayout.breaks.length > 0}
		<div class="breaks-panel" data-chart-breaks>
			{#if breaksHeading}
				<p class="breaks-heading">{breaksHeading}</p>
			{/if}
			<ol class="breaks-list">
				{#each wideLayout.breaks as brk (brk.number)}
					<li class="break-item">
						<span class="break-num mono" aria-hidden="true">{brk.number}</span>
						<span class="break-text">
							<strong class="tnum">{formatBreakPeriod(brk.fromYear, brk.toYear)}</strong>
							{#if !brk.isShared && brk.seriesLabels.length > 0}
								<span lang={dataLang}> ({brk.seriesLabels.join(", ")})</span>
							{/if}: {brk.reason}
						</span>
					</li>
				{/each}
			</ol>
		</div>
	{/if}

	{#if !compact && foldedSeries.length > 0 && foldedToggleLabel}
		<details class="folded-box" data-folded-series>
			<summary class="folded-summary">
				<span class="folded-swatch" aria-hidden="true"></span>
				<span>{foldedToggleLabel}</span>
			</summary>
			<div class="folded-inner">
				{#if showFoldedChart && foldedWideLayout && foldedNarrowLayout}
					{@render renderSvg(foldedWideLayout, "chart-svg-wide", 3.2, 2.8, foldedAriaLabel || foldedToggleLabel)}
					{@render renderSvg(foldedNarrowLayout, "chart-svg-narrow", 3.0, 2.6, foldedAriaLabel || foldedToggleLabel)}
					{#if foldedWideLayout.breaks.length > 0}
						<ol class="breaks-list breaks-list-folded" data-folded-breaks>
							{#each foldedWideLayout.breaks as brk (brk.number)}
								<li class="break-item">
									<span class="break-num mono" aria-hidden="true">{brk.number}</span>
									<span class="break-text">
										<strong class="tnum">{formatBreakPeriod(brk.fromYear, brk.toYear)}</strong>
										{#if !brk.isShared && brk.seriesLabels.length > 0}
											<span lang={dataLang}> ({brk.seriesLabels.join(", ")})</span>
										{/if}: {brk.reason}
									</span>
								</li>
							{/each}
						</ol>
					{/if}
				{:else if foldedTableRows.length > 0 && foldedTableColumns.length > 0}
					<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
					<!-- biome-ignore lint/a11y/noNoninteractiveTabindex: keyboard-scrollable table region (WCAG 2.1.1) -->
					<section class="folded-table-wrap" tabindex="0" aria-label={foldedAriaLabel || foldedToggleLabel}>
						<table class="folded-table tnum">
							<thead>
								<tr>
									<th scope="col" class="col-party">{foldedPartyHeader}</th>
									{#each foldedTableColumns as col (col)}
										<th scope="col" class="col-num">{col}</th>
									{/each}
								</tr>
							</thead>
							<tbody>
								{#each foldedTableRows as row (row.id)}
									<tr data-folded-series-row>
										<th scope="row" class="cell-party" title={row.fullName !== row.label ? row.fullName : undefined}>
											<span class={`row-dot ${row.colourClass}`} aria-hidden="true"></span>
											<span lang={dataLang}>{row.label}</span>
										</th>
										{#each row.cells as cell, idx (idx)}
											<td class="cell-num">
												<span class="cell-share">{cell.shareText}</span>
												<span class="cell-votes">{cell.votesText}</span>
											</td>
										{/each}
									</tr>
								{/each}
							</tbody>
						</table>
					</section>
				{/if}
			</div>
		</details>
	{/if}
</div>

<style>
.line-chart-block {
	display: grid;
	gap: 0.75rem;
	min-width: 0;
}

.line-chart-svg {
	display: block;
	width: 100%;
	height: auto;
	overflow: hidden;
}

.chart-svg-narrow,
.narrow-extra-box {
	display: none;
}

@media (max-width: 35.99rem) {
	.chart-svg-wide {
		display: none;
	}

	.chart-svg-narrow {
		display: block;
	}

	.narrow-extra-box {
		display: block;
		border: 1px solid var(--arbo-hairline-strong);
		border-radius: var(--radius);
		background: var(--surface-2);
		padding: 0.2rem 0.75rem;
	}
}

.grid-line {
	stroke: var(--arbo-hairline-strong);
	stroke-width: 1;
	stroke-dasharray: 2 3;
}

.grid-line.grid-base {
	stroke: var(--arbo-border-strong);
	stroke-dasharray: none;
}

.axis-label,
.axis-unit {
	fill: var(--muted);
	font-size: 11px;
	font-weight: 500;
}

.chart-svg-narrow .axis-label,
.chart-svg-narrow .axis-unit,
.chart-svg-narrow-extra .axis-label,
.chart-svg-narrow-extra .axis-unit {
	font-size: 10.5px;
}

.break-rule {
	stroke: var(--muted);
	stroke-width: 1.4;
	stroke-dasharray: 4 3;
}

.break-badge-bg {
	fill: var(--surface-2);
	stroke: var(--muted);
	stroke-width: 1;
}

.break-badge-text {
	fill: var(--ink);
	font-size: 10px;
	font-weight: 680;
}

.series-line {
	fill: none;
	stroke: var(--wa-party-color);
	stroke-width: 2.3;
	stroke-linecap: round;
	stroke-linejoin: round;
}

.chart-svg-narrow .series-line,
.chart-svg-narrow-extra .series-line {
	stroke-width: 2;
}

.chart-marker {
	fill: var(--wa-party-color);
	stroke: var(--surface);
	stroke-width: 1.25;
}

.chart-marker.is-hollow {
	fill: var(--surface);
	stroke: var(--wa-party-color);
	stroke-width: 1.9;
}

.end-leader {
	fill: none;
	stroke: var(--arbo-border-strong);
	stroke-width: 1;
	stroke-dasharray: 2 2;
}

.end-label {
	fill: var(--ink);
	font-size: 11.5px;
}

.chart-svg-narrow .end-label,
.chart-svg-narrow-extra .end-label {
	font-size: 10.5px;
}

.end-label-name {
	font-weight: 620;
}

.end-label-val {
	font-weight: 500;
	fill: var(--muted);
}

.end-label-year {
	font-size: 10px;
	fill: var(--muted);
}

.breaks-panel {
	display: grid;
	gap: 0.35rem;
	padding: 0.65rem 0.85rem;
	border: 1px solid var(--arbo-hairline-strong);
	border-radius: var(--radius);
	background: var(--surface-2);
}

.breaks-heading {
	margin: 0;
	font-size: 0.8rem;
	font-weight: 640;
	color: var(--ink);
}

.breaks-list {
	margin: 0;
	padding: 0;
	list-style: none;
	display: grid;
	gap: 0.35rem;
}

.breaks-list-folded {
	margin-top: 0.5rem;
}

.break-item {
	display: flex;
	align-items: baseline;
	gap: 0.5rem;
	font-size: 0.84rem;
	color: var(--muted);
	line-height: 1.4;
}

.break-num {
	flex: none;
	display: inline-flex;
	align-items: center;
	justify-content: center;
	min-width: 1.35rem;
	height: 1.35rem;
	border-radius: 4px;
	border: 1px solid var(--arbo-border-strong);
	background: var(--surface);
	color: var(--ink);
	font-size: 0.76rem;
	font-weight: 680;
}

.break-text strong {
	color: var(--ink);
}

.folded-box {
	border: 1px solid var(--arbo-hairline-strong);
	border-radius: var(--radius);
	background: var(--surface-2);
	padding: 0.25rem 0.85rem;
}

.folded-summary {
	display: flex;
	align-items: center;
	gap: 0.55rem;
	min-height: var(--arbo-target);
	cursor: pointer;
	font-size: 0.92rem;
	font-weight: 600;
	color: var(--blue);
	list-style: none;
}

.folded-summary::-webkit-details-marker {
	display: none;
}

.folded-summary::after {
	content: "";
	margin-inline-start: auto;
	width: 0.45em;
	height: 0.45em;
	border-right: 1.8px solid currentColor;
	border-bottom: 1.8px solid currentColor;
	transform: translateY(-0.12em) rotate(45deg);
	transition: transform 140ms ease;
	flex: none;
}

.folded-box[open] > .folded-summary::after,
.narrow-extra-box[open] > .folded-summary::after {
	transform: translateY(0.12em) rotate(-135deg);
}

.folded-swatch {
	flex: none;
	width: 0.85rem;
	height: 0.85rem;
	border-radius: 3px;
	background: var(--wa-party-neutral);
	background-image: repeating-linear-gradient(-45deg, var(--arbo-bg) 0 1.5px, transparent 1.5px 4px);
	box-shadow: inset 0 0 0 1px var(--wa-party-neutral);
}

.folded-inner {
	padding-top: 0.6rem;
	padding-bottom: 0.5rem;
	border-top: 1px solid var(--arbo-hairline);
}

.folded-table-wrap {
	max-width: 100%;
	overflow-x: auto;
	border: 1px solid var(--arbo-border);
	border-radius: var(--radius);
	background: var(--surface);
}

.folded-table {
	border-collapse: separate;
	border-spacing: 0;
	width: 100%;
	font-size: 0.84rem;
}

.folded-table th,
.folded-table td {
	padding: 0.4rem 0.55rem;
	border-top: 1px solid var(--arbo-hairline);
	background: var(--surface);
	white-space: nowrap;
}

.folded-table thead th {
	border-top: 0;
	border-bottom: 1px solid var(--arbo-border-strong);
	font-weight: 620;
	color: var(--ink);
	text-align: right;
}

.folded-table thead th.col-party,
.folded-table tbody th.cell-party {
	text-align: left;
}

.cell-party {
	display: flex;
	align-items: center;
	gap: 0.4rem;
	font-weight: 560;
	color: var(--ink);
}

.row-dot {
	flex: none;
	width: 0.65rem;
	height: 0.65rem;
	border-radius: 2px;
	background: var(--wa-party-color);
}

.cell-num {
	text-align: right;
}

.cell-share {
	display: block;
	font-weight: 600;
	color: var(--ink);
}

.cell-votes {
	display: block;
	font-size: 0.75rem;
	color: var(--muted);
}

@media print {
	.chart-svg-wide {
		display: block;
	}

	.chart-svg-narrow,
	.narrow-extra-box {
		display: none;
	}
}
</style>
