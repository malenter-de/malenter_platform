<script lang="ts">
// Single reusable line-chart component for all time-series views of the
// elections portal (places, place vs. municipality comparison, municipality
// history, turnout, postal-card share, and Start's compact turnout preview).
// - Straight segments only (M/L), never smoothed
// - One point per election placed at its date, never equal steps
// - Solid lines with distinct marker shapes (dashes only for municipality beside a place)
// - Optional interactive year readout, party focus chips, and share/votes switch
//   (all states server-rendered; client script only toggles hidden/aria/classes)
// - Complete without script and in print.

import { copy } from "../copy/index.ts";
import { chartBreakSignature } from "../lib/chart-breaks.ts";
import { type ChartSeriesInput, computeLineChartLayout } from "../lib/chart-layout.ts";
import type { InteractiveChartModel } from "../lib/chart-readout-models.ts";
import { formatCount } from "../lib/format.ts";
import type { LineChartBreakAnnotations } from "../lib/term-annotations.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import LineChartReadout from "./LineChartReadout.svelte";
import LineChartSvg from "./LineChartSvg.svelte";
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
	interactive?: InteractiveChartModel | null;
	locale?: Locale;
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
	interactive = null,
	locale = "de",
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

const ct = $derived(copy[locale].charts);
const isInteractive = $derived(Boolean(interactive && !compact && !paired));
const yearTargets = $derived(isInteractive && interactive ? interactive.targets : undefined);
const defaultYearKey = $derived(isInteractive && interactive ? interactive.defaultKey : undefined);
const targetMode = $derived(isInteractive && interactive ? interactive.targetMode : "election");

const WIDE_OPTS = $derived({
	width: compact ? 340 : paired ? 480 : isInteractive ? 620 : 680,
	height: compact ? 186 : paired ? 190 : isInteractive ? 276 : 284,
	padLeft: compact ? 30 : 34,
	padRight: compact ? 168 : paired ? 204 : isInteractive ? 140 : 224,
	fitPadRight: isInteractive,
	endLabelCharWidth: 8.6,
	minPadRight: 86,
	maxPadRight: 208,
	padTop: 28,
	padBottom: 32,
	minLabelGap: paired ? 21 : isInteractive ? 22 : 18,
	wrapExtraY: isInteractive ? 22 : 18,
	minTickGap: compact ? 42 : 40,
	maxLabelChars: compact ? 18 : isInteractive ? 16 : 24,
	maxLabelSecondLineChars: compact ? 16 : paired ? 20 : isInteractive ? 14 : 22,
	wrapLabels: true,
	yMaxFloor: 20,
	forceYMax,
	timelineDates,
	yearTargets,
	minHitWidth: 32,
});

const NARROW_LIMIT = 6;
const narrowPrimarySeries = $derived(series.length > NARROW_LIMIT && !paired ? series.slice(0, NARROW_LIMIT) : series);
const narrowExtraSeries = $derived(series.length > NARROW_LIMIT && !paired ? series.slice(NARROW_LIMIT) : []);

const NARROW_OPTS = $derived({
	width: isInteractive ? 300 : 266,
	height: compact ? 196 : paired ? 192 : 244,
	padLeft: isInteractive ? 24 : 28,
	padRight: paired ? 152 : isInteractive ? 84 : 154,
	fitPadRight: isInteractive,
	endLabelCharWidth: 7.8,
	minPadRight: 60,
	maxPadRight: interactive?.isTurnout ? 104 : 88,
	padTop: 28,
	padBottom: 32,
	minLabelGap: paired ? 20 : isInteractive ? 20 : 18,
	wrapExtraY: 18,
	minTickGap: 48,
	maxLabelChars: paired ? 17 : isInteractive ? (interactive?.isTurnout ? 13 : 10) : 16,
	maxLabelSecondLineChars: isInteractive ? (interactive?.isTurnout ? 11 : 10) : 12,
	wrapLabels: true,
	hideEndLabelValues: isInteractive,
	yMaxFloor: 20,
	forceYMax,
	timelineDates,
	yearTargets,
	minHitWidth: 36,
});

const wideLayout = $derived(computeLineChartLayout(series, WIDE_OPTS));
const narrowLayout = $derived(
	computeLineChartLayout(narrowPrimarySeries, {
		...NARROW_OPTS,
		forceYMax: forceYMax ?? wideLayout.yMax,
		canonicalBreaks: wideLayout.breaks,
	}),
);

const votesSeries = $derived(isInteractive && interactive ? interactive.votesSeries : null);
const narrowPrimaryVotes = $derived(
	votesSeries
		? votesSeries.length > NARROW_LIMIT && !paired
			? votesSeries.slice(0, NARROW_LIMIT)
			: votesSeries
		: null,
);
const narrowExtraVotes = $derived(
	votesSeries && votesSeries.length > NARROW_LIMIT && !paired ? votesSeries.slice(NARROW_LIMIT) : [],
);
const formatCountTick = $derived((v: number) => formatCount(v, locale));
const wideVotesLayout = $derived(
	votesSeries
		? computeLineChartLayout(votesSeries, {
				...WIDE_OPTS,
				padLeft: 44,
				yScaleMode: "count",
				formatYTick: formatCountTick,
				forceYMax: undefined,
			})
		: null,
);
const narrowVotesLayout = $derived(
	narrowPrimaryVotes && wideVotesLayout
		? computeLineChartLayout(narrowPrimaryVotes, {
				...NARROW_OPTS,
				padLeft: 38,
				yScaleMode: "count",
				formatYTick: formatCountTick,
				forceYMax: wideVotesLayout.yMax,
				canonicalBreaks: wideVotesLayout.breaks,
			})
		: null,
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

const NARROW_EXTRA_BASE = $derived({
	...NARROW_OPTS,
	width: isInteractive ? 300 : 242,
	height: 196,
	padLeft: 24,
	padRight: isInteractive ? 78 : 144,
	maxLabelChars: isInteractive ? 10 : 16,
	maxLabelSecondLineChars: isInteractive ? 10 : 11,
	styleOffset: NARROW_LIMIT,
});

const narrowExtraLayout = $derived(
	narrowExtraSeries.length > 0
		? computeLineChartLayout(narrowExtraSeries, {
				...NARROW_EXTRA_BASE,
				forceYMax: forceYMax ?? wideLayout.yMax,
				canonicalBreaks: wideLayout.breaks,
			})
		: null,
);

const narrowExtraVotesLayout = $derived(
	narrowExtraVotes.length > 0 && wideVotesLayout
		? computeLineChartLayout(narrowExtraVotes, {
				...NARROW_EXTRA_BASE,
				padLeft: 38,
				yScaleMode: "count",
				formatYTick: formatCountTick,
				forceYMax: wideVotesLayout.yMax,
				canonicalBreaks: wideVotesLayout.breaks,
			})
		: null,
);

function formatBreakPeriod(fromYear: string, toYear: string): string {
	return fromYear === toYear ? fromYear : `${fromYear}–${toYear}`;
}
</script>

{#snippet renderNarrowExtra(extraLayout: ReturnType<typeof computeLineChartLayout>, unit: string)}
	{#if narrowMoreToggleLabel}
		<details class="narrow-extra-box" data-narrow-extra-series>
			<summary class="folded-summary"><span>{narrowMoreToggleLabel}</span></summary>
			<div class="folded-inner">
				<LineChartSvg
					layout={extraLayout}
					cssClass="chart-svg-narrow-extra"
					markerR={3.2}
					endMarkerR={2.7}
					yUnit={unit}
					ariaLabel={narrowMoreToggleLabel}
					describedBy={activeBreaksId}
					{dataLang}
					defaultYearKey={isInteractive ? defaultYearKey : undefined}
					targetMode={isInteractive ? targetMode : undefined}
				/>
			</div>
		</details>
	{/if}
{/snippet}

<div
	class="line-chart-block"
	class:is-compact={compact}
	class:is-paired={paired}
	class:is-interactive={isInteractive}
	data-line-chart
	data-line-chart-interactive={isInteractive ? "true" : undefined}
>
	{#if isInteractive && interactive}
		<p class="chart-hint" data-chart-control>
			{interactive.chips.length > 1 ? (interactive.isTurnout ? ct.hintKinds : ct.hintLines) : ct.hintYearsOnly}
		</p>

		{#if interactive.hasVotesSwitch || interactive.chips.length > 1}
			<div class="chart-toolbar" data-chart-control>
				{#if interactive.hasVotesSwitch}
					<fieldset class="seg-switch" data-chart-unit-switch>
						<legend class="sr-only">{ct.unitGroupLabel}</legend>
						<button
							type="button"
							class="seg-btn"
							data-chart-unit-btn="share"
							data-announce={fill(ct.announceUnit, { unit: ct.unitShare })}
							aria-pressed="true"
						>
							{ct.unitShare}
						</button>
						<button
							type="button"
							class="seg-btn"
							data-chart-unit-btn="votes"
							data-announce={fill(ct.announceUnit, { unit: ct.unitVotes })}
							aria-pressed="false"
						>
							{ct.unitVotes}
						</button>
					</fieldset>
				{/if}

				{#if interactive.chips.length > 1}
					<fieldset class="party-chips" data-announce-clear={ct.announceAllParties} data-chart-party-chips>
						<legend class="sr-only">{interactive.chipFilterLabel}</legend>
						{#each interactive.chips as chip (chip.key)}
							<button
								type="button"
								class={`party-chip ${chip.colourClass}`}
								data-chart-party-btn={chip.key}
								data-announce-select={fill(ct.announcePartySelected, { party: chip.label })}
								aria-pressed="false"
								title={chip.fullName !== chip.label ? chip.fullName : undefined}
							>
								<span class="chip-bar" aria-hidden="true"></span>
								<span lang={interactive.isTurnout ? undefined : dataLang}>{chip.label}</span>
							</button>
						{/each}
					</fieldset>
				{/if}
			</div>
		{/if}

		<div class="chart-interactive-grid">
			<div class="chart-plot-col">
				<div class="chart-unit-panel" data-chart-unit-panel="share">
					<LineChartSvg
						layout={wideLayout}
						cssClass="chart-svg-wide"
						markerR={3.8}
						endMarkerR={3.1}
						{yUnit}
						{ariaLabel}
						describedBy={activeBreaksId}
						{dataLang}
						{defaultYearKey}
						{targetMode}
					/>
					<LineChartSvg
						layout={narrowLayout}
						cssClass="chart-svg-narrow"
						markerR={3.4}
						endMarkerR={2.7}
						{yUnit}
						{ariaLabel}
						describedBy={activeBreaksId}
						{dataLang}
						{defaultYearKey}
						{targetMode}
					/>
					{#if narrowExtraLayout}
						{@render renderNarrowExtra(narrowExtraLayout, yUnit)}
					{/if}
				</div>

				{#if wideVotesLayout && narrowVotesLayout}
					<div class="chart-unit-panel" data-chart-unit-panel="votes" hidden>
						<LineChartSvg
							layout={wideVotesLayout}
							cssClass="chart-svg-wide"
							markerR={3.8}
							endMarkerR={3.1}
							yUnit={ct.unitVotes}
							{ariaLabel}
							describedBy={activeBreaksId}
							{dataLang}
							{defaultYearKey}
							{targetMode}
						/>
						<LineChartSvg
							layout={narrowVotesLayout}
							cssClass="chart-svg-narrow"
							markerR={3.4}
							endMarkerR={2.7}
							yUnit={ct.unitVotes}
							{ariaLabel}
							describedBy={activeBreaksId}
							{dataLang}
							{defaultYearKey}
							{targetMode}
						/>
						{#if narrowExtraVotesLayout}
							{@render renderNarrowExtra(narrowExtraVotesLayout, ct.unitVotes)}
						{/if}
					</div>
				{/if}
			</div>

			<LineChartReadout model={interactive} {locale} {dataLang} />
		</div>
	{:else}
		<LineChartSvg
			layout={wideLayout}
			cssClass="chart-svg-wide"
			markerR={paired ? 3.5 : 3.6}
			endMarkerR={3.1}
			{yUnit}
			{ariaLabel}
			describedBy={activeBreaksId}
			{dataLang}
		/>
		<LineChartSvg
			layout={narrowLayout}
			cssClass="chart-svg-narrow"
			markerR={3.2}
			endMarkerR={2.7}
			{yUnit}
			{ariaLabel}
			describedBy={activeBreaksId}
			{dataLang}
		/>
	{/if}

	{#if !isInteractive && narrowExtraLayout}
		{@render renderNarrowExtra(narrowExtraLayout, yUnit)}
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
