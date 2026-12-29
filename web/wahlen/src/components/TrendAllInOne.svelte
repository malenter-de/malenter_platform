<script lang="ts">
// Third view ("All in one picture", Concept 3.4) for municipality History only.
// Draws all panel parties in one shared SVG with zero-overlap end labels,
// distinct marker shapes (telling neutral grey groups apart by shape as well
// as name), break badges, and party focus chips (tap a name to bring one line
// forward while the others stay visible and pale). No year stepper here.

import { copy } from "../copy/index.ts";
import { computeLineChartLayout } from "../lib/chart-layout.ts";
import type { TrendPanelsModel } from "../lib/trend-panels-types.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import LineChartSvg from "./LineChartSvg.svelte";
import PartyShapeMark from "./PartyShapeMark.svelte";

interface Props {
	model: TrendPanelsModel;
	municipalityName: string;
	locale: Locale;
	dataLang?: string;
}

const { model, municipalityName, locale, dataLang }: Props = $props();
const t = $derived(copy[locale]);
const tr = $derived(t.findings.trends);

const ariaLabel = $derived(
	fill(tr.allInOneAria, {
		kind: t.kinds[model.kind],
		municipality: municipalityName,
	}),
);

const wideLayout = $derived(
	computeLineChartLayout(model.allInOneSeries, {
		width: 680,
		height: 290,
		padLeft: 34,
		padRight: 180,
		fitPadRight: true,
		endLabelCharWidth: 10.0,
		minPadRight: 86,
		maxPadRight: 230,
		padTop: 28,
		padBottom: 32,
		minLabelGap: 20,
		wrapExtraY: 20,
		minTickGap: 42,
		maxLabelChars: 18,
		maxLabelSecondLineChars: 16,
		wrapLabels: true,
		yMaxFloor: 20,
		timelineDates: model.allInOneTimelineDates,
	}),
);

const narrowLayout = $derived(
	computeLineChartLayout(model.allInOneSeries, {
		width: 280,
		height: 260,
		padLeft: 26,
		padRight: 96,
		fitPadRight: true,
		compactEndLabelGap: true,
		endLabelCharWidth: 7.8,
		yTickCharWidth: 6.8,
		minPadRight: 52,
		maxPadRight: 110,
		padTop: 28,
		padBottom: 32,
		minLabelGap: 18,
		wrapExtraY: 16,
		minTickGap: 48,
		maxLabelChars: 10,
		maxLabelSecondLineChars: 9,
		wrapLabels: true,
		hideEndLabelValues: true,
		yMaxFloor: 20,
		forceYMax: wideLayout.yMax,
		timelineDates: model.allInOneTimelineDates,
		canonicalBreaks: wideLayout.breaks,
	}),
);

const breaksId = $derived(`trend-all-breaks-${model.kind}-${model.contest}`);
</script>

<div class="tp-all-in-one line-chart-block" data-trend-all-in-one>
	{#if model.allInOneChips.length > 1}
		<fieldset
			class="party-chips tp-focus-chips"
			data-chart-control
			data-trend-focus-chips
			data-announce-clear={tr.allInOneAnnounceCleared}
		>
			<legend class="sr-only">{tr.allInOneFocusLabel}</legend>
			{#each model.allInOneChips as chip (chip.key)}
				<button
					type="button"
					class={`party-chip ${chip.colourClass}`}
					data-trend-focus-btn={chip.key}
					data-announce-select={fill(tr.allInOneAnnounceSelected, { party: chip.label })}
					aria-pressed="false"
					title={chip.fullName !== chip.label ? chip.fullName : undefined}
				>
					<PartyShapeMark shape={chip.markerShape} colourClass={chip.colourClass} size={11} />
					<span lang={dataLang}>{chip.label}</span>
				</button>
			{/each}
		</fieldset>
	{/if}

	<LineChartSvg
		layout={wideLayout}
		cssClass="chart-svg-wide"
		markerR={3.8}
		endMarkerR={3.1}
		yUnit="%"
		{ariaLabel}
		describedBy={wideLayout.breaks.length > 0 ? breaksId : undefined}
		{dataLang}
	/>
	<LineChartSvg
		layout={narrowLayout}
		cssClass="chart-svg-narrow"
		markerR={3.3}
		endMarkerR={2.7}
		yUnit="%"
		{ariaLabel}
		describedBy={wideLayout.breaks.length > 0 ? breaksId : undefined}
		{dataLang}
	/>

	{#if wideLayout.breaks.length > 0}
		<div class="breaks-panel" id={breaksId} data-chart-breaks>
			<p class="breaks-heading">{tr.breaksLead}</p>
			<ol class="breaks-list">
				{#each wideLayout.breaks as brk (brk.number)}
					<li class="break-item">
						<span class="break-num mono" aria-hidden="true">{brk.number}</span>
						<span class="break-text">
							{#if !brk.isShared && brk.seriesLabels.length > 0}
								<strong class="tnum"
									>{brk.fromYear === brk.toYear ? brk.fromYear : `${brk.fromYear}–${brk.toYear}`}</strong
								>
								{" "}
								<span lang={dataLang}>({brk.seriesLabels.join(", ")}):</span>
							{:else}
								<strong class="tnum">
									{`${brk.fromYear === brk.toYear ? brk.fromYear : `${brk.fromYear}–${brk.toYear}`}:`}
								</strong>
							{/if}
							{" "}
							{brk.reason}
						</span>
					</li>
				{/each}
			</ol>
		</div>
	{/if}
</div>
