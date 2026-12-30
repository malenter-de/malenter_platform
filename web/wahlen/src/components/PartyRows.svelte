<script lang="ts">
// Unified party-row component (Concept 3.1, 3.8, 3.9) replacing ResultBars and
// ElectionChangesChart. Renders every party once with share, votes, change,
// municipality mark, larger reference area mark(s), shared scale axis,
// vanished parties, and folded "Übrige" with count and share.
// Zero arithmetic: every visual coordinate comes from party-rows-layout.ts.

import { copy } from "../copy/index.ts";
import { formatSignedCount, formatSignedDecimal } from "../lib/format.ts";
import { computePartyRowsLayout, type LayoutPartyRow, type ReferenceMarkShape } from "../lib/party-rows-layout.ts";
import type { PartyRowItem, PartyRowsModel } from "../lib/party-rows-models.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import CountingBasis from "./CountingBasis.svelte";
import SentenceText from "./SentenceText.svelte";
import TermText from "./TermText.svelte";

interface Props {
	model: PartyRowsModel;
	locale: Locale;
	showBasis?: boolean;
	showBasisBox?: boolean;
	dataLang?: string;
}

const { model, locale, showBasis = true, showBasisBox = true, dataLang }: Props = $props();
const fr = $derived(copy[locale].findings.rows);

const formatBarTick = $derived((v: number, isLast: boolean) =>
	isLast ? (locale === "de" ? `${v}\u00A0%` : `${v}%`) : `${v}`,
);
const formatChangeTick = $derived((v: number) =>
	v === 0 ? "0" : model.changeMode === "points" ? formatSignedDecimal(v, locale) : formatSignedCount(v, locale),
);

const layout = $derived(
	computePartyRowsLayout(
		model.visibleRows.map((r) => r.geometry),
		model.foldedRows.map((r) => r.geometry),
		{
			changeMode: model.changeMode,
			timelineDates: model.timelineDates,
			formatBarTick,
			formatChangeTick,
		},
	),
);

const visibleLayoutById = $derived(new Map(layout.rows.map((r) => [r.id, r])));
const foldedLayoutById = $derived(new Map(layout.foldedRows.map((r) => [r.id, r])));
const sparkRefStyleByKey = $derived(new Map(model.sparklineReferenceAreas.map((a) => [a.areaKey, a.style])));
const hasBarLegend = $derived(model.hasMunicipalityMark || model.referenceAreas.length > 0);
const hasSparkLegend = $derived(model.hasSparklines && model.sparklineReferenceAreas.length > 0);
const hasLegend = $derived(hasBarLegend || hasSparkLegend);
</script>

{#snippet renderRefMarkSvg(shape: ReferenceMarkShape, cssClass: string)}
	{#if shape === "triangle"}
		<svg class={cssClass} viewBox="0 0 12 9" width="12" height="9" aria-hidden="true" focusable="false">
			<polygon class="pr-ref-shape" points="1,1 11,1 6,8" />
		</svg>
	{:else}
		<svg class={cssClass} viewBox="0 0 12 10" width="12" height="10" aria-hidden="true" focusable="false">
			<polygon class="pr-ref-shape" points="6,1 11,5 6,9 1,5" />
		</svg>
	{/if}
{/snippet}

{#snippet renderRow(item: PartyRowItem, geom: LayoutPartyRow, isFolded: boolean)}
	<li
		class={`pr-row ${item.colourClass}`}
		data-party-row
		data-bar-row
		data-folded-row={isFolded ? "" : undefined}
		data-change-status={item.changeStatus}
	>
		<div class="pr-pn">
			<span class="pr-name-wrap">
				<span class={`pr-swatch ${item.colourClass}`} aria-hidden="true"></span>
				<span class="pr-name" lang={dataLang} title={item.fullName !== item.shortName ? item.fullName : undefined}>
					{item.shortName}
				</span>
			</span>
			<span class="pr-share tnum">{item.shareText}</span>
		</div>

		{#if model.hasComparison}
			<div class="pr-chg tnum" class:pr-chg-word={item.changeStatus === "new" || item.changeStatus === "not_stated"}>
				{item.changePrimary}{#if item.changeSrUnit && item.changeStatus === "value"}
					<span class="sr-only">{` ${item.changeSrUnit}`}</span>
				{/if}
			</div>
		{/if}

		<div class="pr-bar-track" class:has-ref-headroom={layout.hasAnyReferenceMarks} aria-hidden="true">
			<div class="pr-bar-rail">
				<svg class="pr-bar-svg" viewBox="0 0 100 10" preserveAspectRatio="none" aria-hidden="true" focusable="false">
					{#if geom.hasBar}
						<rect class={`pr-bar-fill ${item.colourClass}`} x="0" y="0" width={geom.barWidthPct} height="10" rx="1.5" />
					{/if}
				</svg>
				{#if geom.municipalityXPct !== null}
					<span class="pr-muni-tick" data-muni-mark style={`left:${geom.municipalityXPct}%`}></span>
				{/if}
			</div>
			{#each geom.referenceMarks as mark (mark.areaKey)}
				<span class="pr-ref-mark" data-ref-mark={mark.areaKey} data-ref-shape={mark.shape} style={`left:${mark.xPct}%`}>
					{@render renderRefMarkSvg(mark.shape, "pr-ref-svg")}
				</span>
			{/each}
		</div>

		{#if model.hasComparison}
			<div class="pr-div-track" class:has-ref-headroom={layout.hasAnyReferenceMarks} aria-hidden="true">
				<svg class="pr-div-svg" viewBox="0 0 100 10" preserveAspectRatio="none" aria-hidden="true" focusable="false">
					<line class="pr-zero-line" x1="50" x2="50" y1="0" y2="10" />
					{#if geom.changeDirection !== "none"}
						<rect
							class={`pr-div-fill ${item.colourClass}`}
							x={geom.changeRectX}
							y="1"
							width={geom.changeRectWidth}
							height="8"
							rx="1.2"
						/>
					{/if}
				</svg>
			</div>
		{/if}

		<div class="pr-meta tnum">
			<span class="pr-votes">{item.votesLine}</span>
			{#if item.municipalityText || item.referenceItems.length > 0}
				<span class="pr-cmpl">
					{#if item.municipalityText}
						<span class="pr-cmpl-item" data-muni-text>
							<span class="pr-key-tick" aria-hidden="true"></span>
							<span>{item.municipalityText}</span>
						</span>
					{/if}
					{#each item.referenceItems as refItem (refItem.areaKey)}
						<span class="pr-cmpl-item" data-ref-text={refItem.areaKey}>
							{@render renderRefMarkSvg(refItem.shape, "pr-key-ref-svg")}
							<span>{refItem.label}</span>
						</span>
					{/each}
				</span>
			{/if}
		</div>

		{#if model.hasComparison}
			<div class="pr-sub-chg tnum">
				{item.changeSecondary}
			</div>
		{/if}

		{#if model.hasSparklines}
			<div class="pr-spark" aria-hidden="true">
				{#if !isFolded && geom.sparkline}
					<svg
						class="pr-spark-svg"
						viewBox="0 0 100 100"
						preserveAspectRatio="none"
						aria-hidden="true"
						focusable="false"
					>
						<path class="pr-spark-grid-0" d="M0 100H100" />
						<path class="pr-spark-grid" d="M0 50H100" />
						{#each geom.sparkline.refSegments as refSeg (refSeg.areaKey)}
							{#each refSeg.segments as seg, sIdx (sIdx)}
								<path class={`pr-spark-ref is-${sparkRefStyleByKey.get(refSeg.areaKey) ?? "dotted"}`} d={seg} />
							{/each}
						{/each}
						{#each geom.sparkline.segments as seg, sIdx (sIdx)}
							<path class={`pr-spark-line ${item.colourClass}`} d={seg} />
						{/each}
						{#each geom.sparkline.dots as dot, dIdx (dIdx)}
							<path class={`pr-spark-dot ${item.colourClass}`} d={`M${dot.x} ${dot.y}h0.01`} />
						{/each}
					</svg>
				{/if}
			</div>
		{/if}
	</li>
{/snippet}

<div
	class="party-rows-block"
	data-party-rows
	data-has-comparison={model.hasComparison ? "true" : "false"}
	data-bar-scale-max={layout.barScaleMax}
	data-spark-scale-max={model.hasSparklines ? layout.sparkScaleMax : undefined}
>
	{#if showBasis}
		<CountingBasis model={showBasisBox ? model.countingBasis : { ...model.countingBasis, visible: false }} />
	{/if}

	<div class="pr-grid-wrap" class:is-single={!model.hasComparison} class:has-spark={model.hasSparklines}>
		<div class="pr-col-heads">
			<span>
				{#if model.colShareSegments}
					<TermText segments={model.colShareSegments} />
				{:else}
					{model.colShareLabel}
				{/if}
			</span>
			{#if model.hasComparison}
				<span class="pr-col-right">{model.colChangeLabel}</span>
			{/if}
			{#if model.hasSparklines && model.colSparklineLabel}
				<span class="pr-col-spark">{model.colSparklineLabel}</span>
			{/if}
		</div>

		<ul class="pr-list">
			{#each model.visibleRows as item (item.id)}
				{@const geom = visibleLayoutById.get(item.id)}
				{#if geom}
					{@render renderRow(item, geom, false)}
				{/if}
			{/each}
		</ul>

		<div class="pr-axis-row" aria-hidden="true">
			<div class="pr-axis-track tnum">
				{#each layout.barTicks as tick (tick.value)}
					<span style={`left:${tick.xPct}%`}>{tick.label}</span>
				{/each}
			</div>
			{#if model.hasComparison && layout.hasAnyChangeBars}
				<div class="pr-axis-track tnum">
					{#each layout.changeTicks as tick (tick.value)}
						<span style={`left:${tick.xPct}%`}>{tick.label}</span>
					{/each}
				</div>
			{/if}
			{#if model.hasSparklines}
				<div class="pr-axis-spark tnum" data-spark-scale>
					{fill(fr.sparkScaleAxis, { max: layout.sparkScaleMax })}
				</div>
			{/if}
		</div>
	</div>

	{#if hasLegend}
		<p class="pr-key" class:pr-key-spark-only={!hasBarLegend && hasSparkLegend} data-party-rows-legend>
			{#if model.hasMunicipalityMark && model.municipalityLegendLabel}
				<span class="pr-key-item">
					<span class="pr-key-tick" aria-hidden="true"></span>
					<span>{model.municipalityLegendLabel}</span>
				</span>
			{/if}
			{#each model.referenceAreas as area (area.areaKey)}
				<span class="pr-key-item" data-legend-ref={area.areaKey}>
					{@render renderRefMarkSvg(area.shape, "pr-key-ref-svg")}
					<span>{fill(fr.legendReference, { area: area.name })}</span>
				</span>
			{/each}
			{#if hasSparkLegend}
				{#each model.sparklineReferenceAreas as sparkArea (sparkArea.areaKey)}
					<span class="pr-key-item pr-key-spark-ref" data-legend-spark-ref={sparkArea.areaKey}>
						<svg class="pr-key-line-svg" viewBox="0 0 22 6" width="22" height="6" aria-hidden="true" focusable="false">
							<line class={`pr-key-line is-${sparkArea.style}`} x1="1" y1="3" x2="21" y2="3" />
						</svg>
						<span>{sparkArea.legendText}</span>
					</span>
				{/each}
			{/if}
		</p>
	{/if}

	{#if model.votesPerVoterNote}
		<p class="pr-note" data-votes-per-voter>
			{#if model.votesPerVoterSegments}
				<TermText segments={model.votesPerVoterSegments} />
			{:else}
				{model.votesPerVoterNote}
			{/if}
		</p>
	{/if}

	{#if model.vanishedSentence}
		<p class="pr-note" data-vanished-parties>
			<SentenceText sentence={model.vanishedSentence} />
		</p>
	{/if}

	{#if !model.hasComparison && model.noComparisonReason}
		<p class="pr-note" data-no-comparison-reason>
			{#if model.noComparisonReasonSegments}
				<TermText segments={model.noComparisonReasonSegments} />
			{:else}
				{`${fr.noComparisonPrefix} ${model.noComparisonReason}`}
			{/if}
		</p>
	{/if}

	{#if model.uncomparedReasons.length > 0}
		<div class="pr-reasons" data-uncompared-reasons>
			<ul class="pr-reasons-list" aria-label={fr.reasonsHeading}>
				{#each model.uncomparedReasons as item (item.key)}
					<li class="pr-reason-item">
						{#if !item.isShared && item.partyLabels.length > 0}
							<strong lang={dataLang}>{`${item.partyLabels.join(", ")}:`}</strong>{" "}
						{/if}
						{#if item.reasonSegments}
							<TermText segments={item.reasonSegments} />
						{:else}
							{item.reason}
						{/if}
					</li>
				{/each}
			</ul>
		</div>
	{/if}

	{#if model.referencesReason}
		<p class="pr-note" data-references-reason>
			{#if model.referencesReasonSegments}
				<TermText segments={model.referencesReasonSegments} />
			{:else}
				{model.referencesReason}
			{/if}
		</p>
	{/if}

	{#if model.foldedRows.length > 0}
		<details class="wa-fold pr-folded-wrap" data-folded-options>
			<summary class="wa-fold-summary">
				<span class="pr-folded-swatch" aria-hidden="true"></span>
				<span>{model.foldedSummary}</span>
			</summary>
			<div class="wa-fold-body">
				<div class="pr-grid-wrap" class:is-single={!model.hasComparison} class:has-spark={model.hasSparklines}>
					<ul class="pr-list" aria-label={model.foldedAriaLabel}>
						{#each model.foldedRows as item (item.id)}
							{@const geom = foldedLayoutById.get(item.id)}
							{#if geom}
								{@render renderRow(item, geom, true)}
							{/if}
						{/each}
					</ul>
				</div>
				{#if model.foldedUncomparedReasons.length > 0}
					<div class="pr-reasons pr-reasons-folded" data-folded-uncompared-reasons>
						<ul class="pr-reasons-list" aria-label={fr.reasonsHeading}>
							{#each model.foldedUncomparedReasons as item (item.key)}
								<li class="pr-reason-item">
									{#if !item.isShared && item.partyLabels.length > 0}
										<strong lang={dataLang}>{`${item.partyLabels.join(", ")}:`}</strong>{" "}
									{/if}
									{#if item.reasonSegments}
										<TermText segments={item.reasonSegments} />
									{:else}
										{item.reason}
									{/if}
								</li>
							{/each}
						</ul>
					</div>
				{/if}
			</div>
		</details>
	{/if}

	{#if model.showPpFold}
		<details class="wa-fold" data-pp-fold>
			<summary class="wa-fold-summary">
				<span>{fr.ppFoldSummary}</span>
			</summary>
			<div class="wa-fold-body">
				<p class="pr-note">
					{#if model.ppFoldSegments}
						<TermText segments={model.ppFoldSegments} />
					{:else}
						{fr.ppFoldText}
					{/if}
				</p>
			</div>
		</details>
	{/if}
</div>
