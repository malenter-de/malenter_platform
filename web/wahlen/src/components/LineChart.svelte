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
	chartBreakSignature,
	computeLineChartLayout,
	type MarkerShape,
	markerPolygonPoints,
	markerSquareBox,
} from "../lib/chart-layout.ts";
import type { LineChartBreakAnnotations } from "../lib/term-annotations.ts";
import TermText from "./TermText.svelte";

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
	foldedTableColumnBases?: readonly string[];
	foldedTableRows?: readonly FoldedTableRow[];
	ariaLabel: string;
	yUnit?: string;
	compact?: boolean;
	paired?: boolean;
	breaksId?: string;
	sharedBreaksId?: string;
	sharedBreakSignature?: string;
	forceYMax?: number;
	timelineDates?: readonly string[];
	foldedToggleLabel?: string;
	foldedAriaLabel?: string;
	narrowMoreToggleLabel?: string;
	breaksHeading?: string;
	breakAnnotations?: LineChartBreakAnnotations;
	foldedPartyHeader?: string;
	dataLang?: string;
}

const {
	series,
	foldedSeries = [],
	foldedTableColumns = [],
	foldedTableColumnBases = [],
	foldedTableRows = [],
	ariaLabel,
	yUnit = "%",
	compact = false,
	paired = false,
	breaksId,
	sharedBreaksId,
	sharedBreakSignature,
	forceYMax,
	timelineDates,
	foldedToggleLabel = "",
	foldedAriaLabel = "",
	narrowMoreToggleLabel = "",
	breaksHeading = "",
	breakAnnotations,
	foldedPartyHeader = "",
	dataLang,
}: Props = $props();

const WIDE_OPTS = $derived({
	width: compact ? 340 : paired ? 480 : 680,
	height: compact ? 186 : paired ? 190 : 284,
	padLeft: compact ? 30 : 34,
	padRight: compact ? 168 : paired ? 204 : 224,
	padTop: 28,
	padBottom: 32,
	minLabelGap: paired ? 21 : 18,
	minTickGap: compact ? 42 : 36,
	maxLabelChars: compact ? 18 : 24,
	maxLabelSecondLineChars: compact ? 16 : paired ? 20 : 22,
	wrapLabels: true,
	yMaxFloor: 20,
	forceYMax,
	timelineDates,
});

const NARROW_LIMIT = 6;
const narrowPrimarySeries = $derived(series.length > NARROW_LIMIT && !paired ? series.slice(0, NARROW_LIMIT) : series);
const narrowExtraSeries = $derived(series.length > NARROW_LIMIT && !paired ? series.slice(NARROW_LIMIT) : []);

const NARROW_OPTS = $derived({
	width: 266,
	height: compact ? 196 : paired ? 192 : 244,
	padLeft: 28,
	padRight: paired ? 152 : 154,
	padTop: 28,
	padBottom: 32,
	minLabelGap: paired ? 20 : 18,
	minTickGap: 48,
	maxLabelChars: paired ? 17 : 16,
	maxLabelSecondLineChars: 12,
	wrapLabels: true,
	yMaxFloor: 20,
	forceYMax,
	timelineDates,
});

const wideLayout = $derived(computeLineChartLayout(series, WIDE_OPTS));
const narrowLayout = $derived(
	computeLineChartLayout(narrowPrimarySeries, { ...NARROW_OPTS, canonicalBreaks: wideLayout.breaks }),
);

function safeIdSlug(raw: string): string {
	return (
		raw
			.toLowerCase()
			.replace(/[^a-z0-9]+/g, "-")
			.replace(/^-|-$/g, "") || "chart"
	);
}

const ownBreaksId = $derived(breaksId || `chart-breaks-${safeIdSlug(series[0]?.id ?? ariaLabel)}`);
const ownBreakSignature = $derived(chartBreakSignature(wideLayout.breaks));
const usesSharedBreaks = $derived(
	Boolean(
		sharedBreaksId &&
			sharedBreakSignature &&
			ownBreakSignature.length > 0 &&
			ownBreakSignature === sharedBreakSignature,
	),
);
const activeBreaksId = $derived(
	wideLayout.breaks.length > 0 ? (usesSharedBreaks ? sharedBreaksId : ownBreaksId) : undefined,
);
const foldedBreaksId = $derived(`${ownBreaksId}-folded`);

const showFoldedChart = $derived(!compact && foldedSeries.length > 0 && foldedSeries.length <= 8);
const foldedWideLayout = $derived(
	showFoldedChart
		? computeLineChartLayout(foldedSeries, {
				width: 680,
				height: 218,
				padLeft: 34,
				padRight: 220,
				padTop: 28,
				padBottom: 32,
				minLabelGap: 18,
				minTickGap: 36,
				maxLabelChars: 22,
				maxLabelSecondLineChars: 18,
				wrapLabels: true,
				yMaxFloor: 10,
				timelineDates,
			})
		: null,
);
const foldedNarrowLayout = $derived(
	showFoldedChart
		? computeLineChartLayout(foldedSeries, {
				width: 238,
				height: 256,
				padLeft: 24,
				padRight: 142,
				padTop: 28,
				padBottom: 32,
				minLabelGap: 18,
				minTickGap: 48,
				maxLabelChars: 16,
				maxLabelSecondLineChars: 11,
				wrapLabels: true,
				yMaxFloor: 10,
				timelineDates,
				canonicalBreaks: foldedWideLayout?.breaks,
			})
		: null,
);

const narrowExtraLayout = $derived(
	narrowExtraSeries.length > 0
		? computeLineChartLayout(narrowExtraSeries, {
				width: 242,
				height: 196,
				padLeft: 24,
				padRight: 144,
				padTop: 28,
				padBottom: 32,
				minLabelGap: 18,
				minTickGap: 48,
				maxLabelChars: 16,
				maxLabelSecondLineChars: 11,
				wrapLabels: true,
				yMaxFloor: 20,
				forceYMax,
				timelineDates,
				styleOffset: NARROW_LIMIT,
				canonicalBreaks: wideLayout.breaks,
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

{#snippet renderSvg(
	layout: ChartLayout,
	cssClass: string,
	markerR: number,
	endMarkerR: number,
	labelAria: string,
	describedBy?: string,
)}
	<svg
		class={`line-chart-svg ${cssClass}`}
		viewBox={`0 0 ${layout.width} ${layout.height}`}
		role="img"
		aria-label={labelAria}
		aria-describedby={describedBy}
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
							{#each s.endLabel.nameLines as line, lineIdx (lineIdx)}
								<tspan
									class="end-label-name"
									x={s.endLabel.nameLines.length > 1 ? s.endLabel.labelX : undefined}
									dy={lineIdx === 0 ? "0" : "1.4em"}
								>
									{line}
								</tspan>
							{/each}
							<tspan class="end-label-val"> {s.endLabel.valueText}</tspan>
							{#if s.endLabel.yearSuffix}
								{#if s.endLabel.yearOnNewLine}
									<tspan class="end-label-year" x={s.endLabel.labelX} dy="1.4em">{s.endLabel.yearSuffix}</tspan>
								{:else}
									<tspan class="end-label-year"> {s.endLabel.yearSuffix}</tspan>
								{/if}
							{/if}
						</text>
					{/if}
				</g>
			{/each}
		</g>
	</svg>
{/snippet}

<div class="line-chart-block" class:is-compact={compact} class:is-paired={paired} data-line-chart>
	{@render renderSvg(wideLayout, "chart-svg-wide", paired ? 3.5 : 3.6, 3.1, ariaLabel, activeBreaksId)}
	{@render renderSvg(narrowLayout, "chart-svg-narrow", 3.2, 2.7, ariaLabel, activeBreaksId)}

	{#if narrowExtraLayout && narrowMoreToggleLabel}
		<details class="narrow-extra-box" data-narrow-extra-series>
			<summary class="folded-summary">
				<span>{narrowMoreToggleLabel}</span>
			</summary>
			<div class="folded-inner">
				{@render renderSvg(
					narrowExtraLayout,
					"chart-svg-narrow-extra",
					3.2,
					2.7,
					narrowMoreToggleLabel,
					activeBreaksId,
				)}
			</div>
		</details>
	{/if}

	{#if !usesSharedBreaks && wideLayout.breaks.length > 0}
		<div class="breaks-panel" id={ownBreaksId} data-chart-breaks>
			{#if breaksHeading}
				<p class="breaks-heading">
					{#if breakAnnotations?.breaksHeadingSegments}
						<TermText segments={breakAnnotations.breaksHeadingSegments} />
					{:else}
						{breaksHeading}
					{/if}
				</p>
			{/if}
			<ol class="breaks-list">
				{#each wideLayout.breaks as brk (brk.number)}
					{@const reasonSegments = breakAnnotations?.ownReasonSegments[brk.number]}
					<li class="break-item">
						<span class="break-num mono" aria-hidden="true">{brk.number}</span>
						<span class="break-text">
							{#if !brk.isShared && brk.seriesLabels.length > 0}
								<strong class="tnum">{formatBreakPeriod(brk.fromYear, brk.toYear)}</strong>
								<span lang={dataLang}>({brk.seriesLabels.join(", ")}):</span>
							{:else}
								<strong class="tnum">{`${formatBreakPeriod(brk.fromYear, brk.toYear)}:`}</strong>
							{/if}
							{#if reasonSegments}
								<TermText segments={reasonSegments} />
							{:else}
								{brk.reason}
							{/if}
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
					{@render renderSvg(
						foldedWideLayout,
						"chart-svg-wide",
						3.2,
						2.8,
						foldedAriaLabel || foldedToggleLabel,
						foldedWideLayout.breaks.length > 0 ? foldedBreaksId : undefined,
					)}
					{@render renderSvg(
						foldedNarrowLayout,
						"chart-svg-narrow",
						3.0,
						2.6,
						foldedAriaLabel || foldedToggleLabel,
						foldedWideLayout.breaks.length > 0 ? foldedBreaksId : undefined,
					)}
					{#if foldedWideLayout.breaks.length > 0}
						<ol class="breaks-list breaks-list-folded" id={foldedBreaksId} data-folded-breaks>
							{#each foldedWideLayout.breaks as brk (brk.number)}
								{@const reasonSegments = breakAnnotations?.foldedReasonSegments[brk.number]}
								<li class="break-item">
									<span class="break-num mono" aria-hidden="true">{brk.number}</span>
									<span class="break-text">
										{#if !brk.isShared && brk.seriesLabels.length > 0}
											<strong class="tnum">{formatBreakPeriod(brk.fromYear, brk.toYear)}</strong>
											<span lang={dataLang}>({brk.seriesLabels.join(", ")}):</span>
										{:else}
											<strong class="tnum">{`${formatBreakPeriod(brk.fromYear, brk.toYear)}:`}</strong>
										{/if}
										{#if reasonSegments}
											<TermText segments={reasonSegments} />
										{:else}
											{brk.reason}
										{/if}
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
									{#each foldedTableColumns as col, colIdx (col)}
										<th scope="col" class="col-num">
											{col}
											{#if foldedTableColumnBases[colIdx]}
												<span class="col-basis-sub">{foldedTableColumnBases[colIdx]}</span>
											{/if}
										</th>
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
