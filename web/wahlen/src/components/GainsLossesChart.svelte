<script lang="ts">
// "Gewinne und Verluste von Wahl zu Wahl" small-multiples diverging-bar chart.
// Renders one small field per unfolded party on one shared symmetric scale,
// with server-rendered SVGs for percentage points and votes.
// Syncs chosen party and chosen year with LineChart inside [data-chart-scope].

import { copy } from "../copy/index.ts";
import { formatSignedCount, formatSignedDecimal } from "../lib/format.ts";
import {
	computeGainsLossesLayout,
	type GainsLossesLayout,
	type LayoutGainsLossesField,
} from "../lib/gains-losses-layout.ts";
import type { GainsLossesModel } from "../lib/gains-losses-models.ts";
import type { TermTextSegment } from "../lib/terms.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import TermText from "./TermText.svelte";

interface Props {
	model: GainsLossesModel;
	locale: Locale;
	dataLang?: string;
	leadSegments?: readonly TermTextSegment[];
	noteSegments?: readonly TermTextSegment[];
}

const { model, locale, dataLang, leadSegments, noteSegments }: Props = $props();
const ct = $derived(copy[locale].charts);

const ppLayout = $derived(
	model.hasAnyComparison
		? computeGainsLossesLayout(model.pointsFields, {
				width: 330,
				height: 164,
				padLeft: 42,
				padRight: 10,
				padTop: 30,
				padBottom: 34,
				scaleMode: "points",
				minTickGap: 46,
				formatTick: (v) => (v === 0 ? "0" : formatSignedDecimal(v, locale)),
			})
		: null,
);

const votesLayout = $derived(
	model.hasAnyComparison && model.hasVotesComparison
		? computeGainsLossesLayout(model.votesFields, {
				width: 330,
				height: 164,
				padLeft: 48,
				padRight: 10,
				padTop: 30,
				padBottom: 34,
				scaleMode: "count",
				minTickGap: 46,
				formatTick: (v) => (v === 0 ? "0" : formatSignedCount(v, locale)),
			})
		: null,
);

const notStatedLines = $derived(locale === "de" ? (["keine", "Angabe"] as const) : (["not", "stated"] as const));
const notStatedShort = $derived(locale === "de" ? "k. A." : "n/a");
</script>

{#snippet renderFieldSvg(layout: GainsLossesLayout, field: LayoutGainsLossesField, unitLabel: string)}
	{@const descId = `${field.id.replace(/[^a-zA-Z0-9_-]/g, "-")}-desc`}
	{@const barsSummary = field.bars.map((b) => b.ariaLabel).join("; ")}
	<svg
		class="gl-svg"
		class:is-dense={layout.isDense}
		viewBox={`0 0 ${layout.width} ${layout.height}`}
		role="img"
		aria-label={fill(ct.glFieldAria, { party: field.label, unit: unitLabel })}
		aria-describedby={descId}
	>
		<desc id={descId}>{barsSummary}</desc>
		<g class="gl-grid" aria-hidden="true">
			{#each layout.yTicks as tick (tick.value)}
				<line
					class="gl-grid-line"
					class:gl-zero-line={tick.value === 0}
					x1={layout.plotLeft}
					x2={layout.plotRight}
					y1={tick.y}
					y2={tick.y}
				/>
				<text class="gl-axis-y tnum" x={layout.yTickLabelX} y={tick.y} dy="0.34em" text-anchor="end">
					{tick.label}
				</text>
			{/each}
			<text class="gl-axis-unit" x={layout.plotLeft} y={layout.yUnitY} text-anchor="start">{unitLabel}</text>

			{#each layout.fields.find((f) => f.id === field.id)?.xTicks ?? [] as tick (tick.key)}
				<text
					class="gl-axis-x tnum"
					class:is-chosen-year={tick.key === model.defaultYearKey}
					data-gl-xtick={tick.key}
					x={tick.x}
					y={layout.xTickLabelY}
					text-anchor="middle"
				>
					{tick.year}
				</text>
			{/each}
		</g>

		<g class="gl-bars">
			{#each field.bars as bar (bar.key)}
				{@const isChosen = bar.key === model.defaultYearKey}
				<g class="gl-bar-group" class:is-chosen-year={isChosen} data-gl-bar-year={bar.key}>
					{#if bar.status === "value"}
						{#if bar.isZeroValue}
							<line class="gl-zero-tick" x1={bar.cx} x2={bar.cx} y1={layout.zeroY} y2={layout.zeroY} />
						{:else}
							<path class="gl-bar" d={bar.path} />
						{/if}
						<text
							class="gl-val tnum"
							class:is-always={bar.alwaysShowLabel}
							class:is-extreme={bar.isExtreme}
							x={bar.cx}
							y={bar.labelY}
							text-anchor="middle"
						>
							{bar.valueText}
						</text>
					{:else if bar.status === "new"}
						<text class="gl-missing-word" x={bar.cx} y={layout.zeroY} dy="-0.45em" text-anchor="middle">
							{ct.glSlotNew}
						</text>
					{:else if bar.status === "not_stated"}
						{#if layout.compactMissingWords}
							<text class="gl-missing-word" x={bar.cx} y={layout.zeroY} dy="-0.45em" text-anchor="middle">
								{notStatedShort}
							</text>
						{:else}
							<text class="gl-missing-word" x={bar.cx} y={layout.missingLine1Y} text-anchor="middle">
								{notStatedLines[0]}
							</text>
							<text class="gl-missing-word" x={bar.cx} y={layout.missingLine2Y} text-anchor="middle">
								{notStatedLines[1]}
							</text>
						{/if}
					{:else}
						<text
							class="gl-absent-dot"
							x={bar.cx}
							y={layout.zeroY}
							dy="-0.45em"
							text-anchor="middle"
							aria-hidden="true"
						>
							·
						</text>
					{/if}
				</g>
			{/each}
		</g>

		<g class="gl-year-hits" data-chart-year-layer aria-hidden="true">
			{#each field.bars as bar (bar.key)}
				<g class="gl-year-hit" data-gl-year-target={bar.key}>
					<rect
						class="gl-year-hit-rect"
						x={bar.hitX}
						y={0}
						width={bar.hitWidth}
						height={layout.height}
						fill="transparent"
					/>
				</g>
			{/each}
		</g>
	</svg>
{/snippet}

<article class="chart-card arbo-surface gl-card" data-gains-losses>
	<div class="section-head-block">
		<h2 class="display-md">{ct.glHeading}</h2>
		{#if model.hasAnyComparison}
			<p class="lead">
				{#if leadSegments}
					<TermText segments={leadSegments} />
				{:else}
					{ct.glLead}
				{/if}
			</p>
		{/if}
	</div>

	{#if !model.hasAnyComparison}
		<p class="lead gl-empty-reason" data-gl-empty>
			{#if model.noComparisonReasonSegments}
				<TermText segments={model.noComparisonReasonSegments} />
			{:else}
				{model.noComparisonReason}
			{/if}
		</p>
	{:else if ppLayout}
		{#if model.hasVotesComparison}
			<div class="chart-toolbar" data-chart-control>
				<fieldset class="seg-switch" data-gl-unit-switch>
					<legend class="sr-only">{ct.glUnitGroupLabel}</legend>
					<button
						type="button"
						class="seg-btn"
						data-gl-unit-btn="pp"
						data-announce={fill(ct.announceUnit, { unit: ct.unitPoints })}
						aria-pressed="true"
					>
						{ct.unitPoints}
					</button>
					<button
						type="button"
						class="seg-btn"
						data-gl-unit-btn="votes"
						data-announce={fill(ct.announceUnit, { unit: ct.unitVotes })}
						aria-pressed="false"
					>
						{ct.unitVotes}
					</button>
				</fieldset>
			</div>
		{/if}

		<div class="gl-grid" data-gl-grid>
			{#each model.fieldsMeta as meta, idx (meta.partyKey)}
				{@const ppField = ppLayout.fields[idx]}
				{@const votesField = votesLayout?.fields[idx]}
				<figure class={`gl-field ${meta.colourClass}`} data-gl-party={meta.partyKey}>
					<figcaption class="gl-caption">
						<span class="gl-swatch" aria-hidden="true"></span>
						<span class="gl-name" lang={dataLang} title={meta.fullName !== meta.shortName ? meta.fullName : undefined}>
							{meta.shortName}
						</span>
						<span class="gl-latest tnum" data-gl-unit-el="pp">{meta.latestShareText}</span>
						{#if model.hasVotesComparison}
							<span class="gl-latest tnum" data-gl-unit-el="votes" hidden>{meta.latestVotesText}</span>
						{/if}
					</figcaption>

					{#if ppField}
						<div data-gl-unit-panel="pp">
							{@render renderFieldSvg(ppLayout, ppField, ct.glAxisPointsUnit)}
						</div>
					{/if}
					{#if votesLayout && votesField}
						<div data-gl-unit-panel="votes" hidden>
							{@render renderFieldSvg(votesLayout, votesField, ct.glAxisVotesUnit)}
						</div>
					{/if}
				</figure>
			{/each}
		</div>

		{#if model.reasons.length > 0}
			<div class="breaks-panel gl-reasons" data-gl-reasons>
				<p class="breaks-heading">{ct.glReasonsHeading}</p>
				<ul class="breaks-list">
					{#each model.reasons as item (item.key)}
						<li class="break-item">
							<span class="break-text">
								{#if !item.isShared && item.partyLabels.length > 0}
									<strong class="tnum">{item.year}</strong>
									<span lang={dataLang}>({item.partyLabels.join(", ")}):</span>
								{:else}
									<strong class="tnum">{`${item.year}:`}</strong>
								{/if}
								{#if item.reasonSegments}
									<TermText segments={item.reasonSegments} />
								{:else}
									{item.reason}
								{/if}
							</span>
						</li>
					{/each}
				</ul>
			</div>
		{/if}

		<p class="gl-footnote" data-gl-note>
			{#if noteSegments}
				<TermText segments={noteSegments} />
			{:else}
				{ct.glDroppedAndTransitionsNote}
			{/if}
		</p>
	{/if}
</article>
