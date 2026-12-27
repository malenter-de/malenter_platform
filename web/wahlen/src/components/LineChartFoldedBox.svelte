<script lang="ts">
// Folded "Übrige" small-parties disclosure under LineChart: renders either
// share and (when interactive votes exist) votes line charts controlled by
// [data-chart-unit-panel], or a keyboard-scrollable table when more than 8
// folded parties exist.

import { computeLineChartLayout } from "../lib/chart-layout.ts";
import type { ChartSeriesInput, FoldedTableRow } from "../lib/chart-types.ts";
import type { LineChartBreakAnnotations } from "../lib/term-annotations.ts";
import LineChartSvg from "./LineChartSvg.svelte";
import TermText from "./TermText.svelte";

interface Props {
	foldedSeries: readonly ChartSeriesInput[];
	foldedVotesSeries?: readonly ChartSeriesInput[] | null;
	foldedTableColumns?: readonly string[];
	foldedTableColumnBases?: readonly string[];
	foldedTableRows?: readonly FoldedTableRow[];
	isInteractive: boolean;
	yUnit: string;
	votesUnit: string;
	formatCountTick: (value: number) => string;
	timelineDates?: readonly string[];
	foldedToggleLabel: string;
	foldedAriaLabel?: string;
	foldedBreaksId: string;
	breakAnnotations?: LineChartBreakAnnotations;
	foldedPartyHeader?: string;
	dataLang?: string;
}

const {
	foldedSeries,
	foldedVotesSeries = null,
	foldedTableColumns = [],
	foldedTableColumnBases = [],
	foldedTableRows = [],
	isInteractive,
	yUnit,
	votesUnit,
	formatCountTick,
	timelineDates,
	foldedToggleLabel,
	foldedAriaLabel = "",
	foldedBreaksId,
	breakAnnotations,
	foldedPartyHeader = "",
	dataLang,
}: Props = $props();

const showFoldedChart = $derived(foldedSeries.length > 0 && foldedSeries.length <= 8);

const FOLDED_WIDE_BASE = $derived({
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
});

const FOLDED_NARROW_BASE = $derived({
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
});

const foldedWideLayout = $derived(showFoldedChart ? computeLineChartLayout(foldedSeries, FOLDED_WIDE_BASE) : null);
const foldedNarrowLayout = $derived(
	showFoldedChart
		? computeLineChartLayout(foldedSeries, {
				...FOLDED_NARROW_BASE,
				canonicalBreaks: foldedWideLayout?.breaks,
			})
		: null,
);

const hasFoldedVotes = $derived(
	Boolean(isInteractive && showFoldedChart && foldedVotesSeries && foldedVotesSeries.length > 0),
);

const foldedWideVotesLayout = $derived(
	hasFoldedVotes && foldedVotesSeries
		? computeLineChartLayout(foldedVotesSeries, {
				...FOLDED_WIDE_BASE,
				padLeft: 44,
				yScaleMode: "count",
				formatYTick: formatCountTick,
			})
		: null,
);

const foldedNarrowVotesLayout = $derived(
	hasFoldedVotes && foldedVotesSeries && foldedWideVotesLayout
		? computeLineChartLayout(foldedVotesSeries, {
				...FOLDED_NARROW_BASE,
				padLeft: 36,
				yScaleMode: "count",
				formatYTick: formatCountTick,
				forceYMax: foldedWideVotesLayout.yMax,
				canonicalBreaks: foldedWideVotesLayout.breaks,
			})
		: null,
);

function formatBreakPeriod(fromYear: string, toYear: string): string {
	return fromYear === toYear ? fromYear : `${fromYear}–${toYear}`;
}
</script>

<details class="folded-box" data-folded-series>
	<summary class="folded-summary">
		<span class="folded-swatch" aria-hidden="true"></span>
		<span>{foldedToggleLabel}</span>
	</summary>
	<div class="folded-inner">
		{#if showFoldedChart && foldedWideLayout && foldedNarrowLayout}
			{#if foldedWideVotesLayout && foldedNarrowVotesLayout}
				<div class="chart-unit-panel" data-chart-unit-panel="share">
					<LineChartSvg
						layout={foldedWideLayout}
						cssClass="chart-svg-wide"
						markerR={3.2}
						endMarkerR={2.8}
						{yUnit}
						ariaLabel={foldedAriaLabel || foldedToggleLabel}
						describedBy={foldedWideLayout.breaks.length > 0 ? foldedBreaksId : undefined}
						{dataLang}
					/>
					<LineChartSvg
						layout={foldedNarrowLayout}
						cssClass="chart-svg-narrow"
						markerR={3.0}
						endMarkerR={2.6}
						{yUnit}
						ariaLabel={foldedAriaLabel || foldedToggleLabel}
						describedBy={foldedWideLayout.breaks.length > 0 ? foldedBreaksId : undefined}
						{dataLang}
					/>
				</div>
				<div class="chart-unit-panel" data-chart-unit-panel="votes" hidden>
					<LineChartSvg
						layout={foldedWideVotesLayout}
						cssClass="chart-svg-wide"
						markerR={3.2}
						endMarkerR={2.8}
						yUnit={votesUnit}
						ariaLabel={foldedAriaLabel || foldedToggleLabel}
						describedBy={foldedWideLayout.breaks.length > 0 ? foldedBreaksId : undefined}
						{dataLang}
					/>
					<LineChartSvg
						layout={foldedNarrowVotesLayout}
						cssClass="chart-svg-narrow"
						markerR={3.0}
						endMarkerR={2.6}
						yUnit={votesUnit}
						ariaLabel={foldedAriaLabel || foldedToggleLabel}
						describedBy={foldedWideLayout.breaks.length > 0 ? foldedBreaksId : undefined}
						{dataLang}
					/>
				</div>
			{:else}
				<LineChartSvg
					layout={foldedWideLayout}
					cssClass="chart-svg-wide"
					markerR={3.2}
					endMarkerR={2.8}
					{yUnit}
					ariaLabel={foldedAriaLabel || foldedToggleLabel}
					describedBy={foldedWideLayout.breaks.length > 0 ? foldedBreaksId : undefined}
					{dataLang}
				/>
				<LineChartSvg
					layout={foldedNarrowLayout}
					cssClass="chart-svg-narrow"
					markerR={3.0}
					endMarkerR={2.6}
					{yUnit}
					ariaLabel={foldedAriaLabel || foldedToggleLabel}
					describedBy={foldedWideLayout.breaks.length > 0 ? foldedBreaksId : undefined}
					{dataLang}
				/>
			{/if}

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
