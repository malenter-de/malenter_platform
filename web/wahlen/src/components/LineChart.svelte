<script lang="ts">
// Shared line-chart component for Turnout (/wahlbeteiligung/) and Start's
// compact turnout preview:
// - Straight segments only (M/L), never smoothed
// - One point per election placed at its date, never equal steps
// - Solid lines with distinct marker shapes
// - Optional interactive year readout and election-kind focus chips
//   (all states server-rendered; client script only toggles hidden/aria/classes)
// - Complete without script and in print.

import { copy } from "../copy/index.ts";
import { type ChartSeriesInput, computeLineChartLayout } from "../lib/chart-layout.ts";
import type { InteractiveChartModel } from "../lib/chart-readout-models.ts";
import type { LineChartBreakAnnotations } from "../lib/term-annotations.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import LineChartReadout from "./LineChartReadout.svelte";
import LineChartSvg from "./LineChartSvg.svelte";
import TermText from "./TermText.svelte";

interface Props {
	series: readonly ChartSeriesInput[];
	interactive?: InteractiveChartModel | null;
	locale?: Locale;
	ariaLabel: string;
	yUnit?: string;
	compact?: boolean;
	breaksId?: string;
	forceYMax?: number;
	timelineDates?: readonly string[];
	breaksHeading?: string;
	breakAnnotations?: LineChartBreakAnnotations;
	dataLang?: string;
}

const {
	series,
	interactive = null,
	locale = "de",
	ariaLabel,
	yUnit = "%",
	compact = false,
	breaksId,
	forceYMax,
	timelineDates,
	breaksHeading = "",
	breakAnnotations,
	dataLang,
}: Props = $props();

const ct = $derived(copy[locale].charts);
const isInteractive = $derived(Boolean(interactive && !compact));
const yearTargets = $derived(isInteractive && interactive ? interactive.targets : undefined);
const defaultYearKey = $derived(isInteractive && interactive ? interactive.defaultKey : undefined);
const targetMode = $derived(isInteractive && interactive ? interactive.targetMode : "election");

const WIDE_OPTS = $derived({
	width: compact ? 340 : isInteractive ? 620 : 680,
	height: compact ? 186 : isInteractive ? 276 : 284,
	padLeft: compact ? 30 : 34,
	padRight: compact ? 168 : isInteractive ? 140 : 224,
	fitPadRight: isInteractive,
	endLabelCharWidth: 10.2,
	minPadRight: 86,
	maxPadRight: 244,
	padTop: 28,
	padBottom: 32,
	minLabelGap: isInteractive ? 22 : 18,
	wrapExtraY: isInteractive ? 22 : 18,
	minTickGap: compact ? 42 : 40,
	maxLabelChars: compact ? 18 : isInteractive ? 16 : 24,
	maxLabelSecondLineChars: compact ? 16 : isInteractive ? 14 : 22,
	wrapLabels: true,
	yMaxFloor: 20,
	forceYMax,
	timelineDates,
	yearTargets,
	minHitWidth: 32,
});

const NARROW_OPTS = $derived({
	width: isInteractive ? 300 : 266,
	height: compact ? 196 : 244,
	padLeft: 28,
	padRight: isInteractive ? 63 : 154,
	fitPadRight: isInteractive,
	endLabelCharWidth: 8.0,
	yTickCharWidth: isInteractive ? 7.6 : 8.2,
	minPadRight: 60,
	maxPadRight: 104,
	padTop: 28,
	padBottom: 32,
	minLabelGap: isInteractive ? 20 : 18,
	wrapExtraY: 18,
	minTickGap: 48,
	maxLabelChars: isInteractive ? 13 : 16,
	maxLabelSecondLineChars: isInteractive ? 11 : 12,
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
	computeLineChartLayout(series, {
		...NARROW_OPTS,
		forceYMax: forceYMax ?? wideLayout.yMax,
		canonicalBreaks: wideLayout.breaks,
	}),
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
const activeBreaksId = $derived(wideLayout.breaks.length > 0 ? ownBreaksId : undefined);

function formatBreakPeriod(fromYear: string, toYear: string): string {
	return fromYear === toYear ? fromYear : `${fromYear}–${toYear}`;
}
</script>

<div
	class="line-chart-block"
	class:is-compact={compact}
	class:is-interactive={isInteractive}
	data-line-chart
	data-line-chart-interactive={isInteractive ? "true" : undefined}
>
	{#if isInteractive && interactive}
		<p class="chart-hint" data-chart-control>
			{interactive.chips.length > 1 ? ct.hintKinds : ct.hintYearsOnly}
		</p>

		{#if interactive.chips.length > 1}
			<div class="chart-toolbar" data-chart-control>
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
							<span class={`party-chip-dot ${chip.colourClass}`} aria-hidden="true"></span>
							{chip.label}
						</button>
					{/each}
				</fieldset>
			</div>
		{/if}

		<div class="chart-interactive-grid">
			<div class="chart-plot-col">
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
			</div>

			<LineChartReadout model={interactive} {locale} />
		</div>
	{:else}
		<LineChartSvg
			layout={wideLayout}
			cssClass="chart-svg-wide"
			markerR={3.6}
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

	{#if wideLayout.breaks.length > 0}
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
</div>
