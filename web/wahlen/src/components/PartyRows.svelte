<script lang="ts">
// Party rows with one chosen comparison (P2):
// - Native radio group ("Vergleichen mit" / "Compare with") switched purely by
//   CSS `:has(:checked)` so the default and switching work without JavaScript.
// - Pure HTML/CSS share bars with crisp rounded ends at every viewport width.
// - One vertical tick on the bar and one comparison figure beside it per row.
// - Folded smaller parties share the exact same scale and active comparison.
// Zero arithmetic.

import { copy } from "../copy/index.ts";
import type { PartyRowItem, PartyRowsModel } from "../lib/party-rows-models.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import CountingBasis from "./CountingBasis.svelte";
import SentenceText from "./SentenceText.svelte";
import TermText from "./TermText.svelte";

interface Props {
	model: PartyRowsModel;
	locale: Locale;
	showCountingBasis?: boolean;
}

const { model, locale, showCountingBasis = true }: Props = $props();

const fr = $derived(copy[locale].findings.rows);
const dataLang = $derived(locale === "de" ? undefined : "de");
const layout = $derived(model.layout);
const modes = $derived(model.comparisonModes);
const hasComparison = $derived(modes.length > 0);
const hasMultipleModes = $derived(modes.length > 1);
const visibleLayoutById = $derived(new Map(layout.rows.map((r) => [r.id, r])));
const foldedLayoutById = $derived(new Map(layout.foldedRows.map((r) => [r.id, r])));
const hasAllianceOutsideBasis = $derived(!showCountingBasis || !model.countingBasis.visible);
const scaleCaption = $derived(fill(fr.cmpCapScale, { max: String(model.barScaleMax) }));
</script>

{#snippet renderRow(row: PartyRowItem, isFolded: boolean)}
	{@const geom = isFolded ? foldedLayoutById.get(row.id) : visibleLayoutById.get(row.id)}
	<li class="pr-row" data-bar-row data-party-row={row.shortName} data-folded-row={isFolded ? "true" : undefined}>
		<div class="pr-row-name">
			<span class={`pr-swatch ${row.colourClass}`} aria-hidden="true"></span>
			<span class="pr-name" lang={dataLang} title={row.isAbbreviated ? row.fullName : undefined}>
				{row.shortName}
			</span>
		</div>

		<div class="pr-bar-col">
			<span class="pr-bar" aria-hidden="true">
				{#if geom && row.shareValue !== null}
					<i class={`pr-fill ${row.colourClass}`} style={`width: ${geom.barWidthPct}%`}></i>
				{/if}
				{#if geom && hasComparison}
					{#each geom.tickXPcts as tickX, slotIdx (slotIdx)}
						{#if tickX !== null}
							<i class="pr-tick" data-cmp-slot={slotIdx} data-cmp-tick style={`left: ${tickX}%`}></i>
						{/if}
					{/each}
				{/if}
			</span>
		</div>

		<div class="pr-val tnum">
			<span class="pr-share">{row.shareText}</span>
			<span class="pr-votes">{row.votesText}</span>
		</div>

		{#if hasComparison}
			<div class="pr-cmpv tnum">
				{#each row.comparisons as cell, slotIdx (slotIdx)}
					<span class="pr-cmp-entry" data-cmp-slot={slotIdx} data-cmp-status={cell.status} data-cmp-cell>
						<span class="sr-only">{cell.srText}</span>
						<span class="pr-cmp-main" aria-hidden="true">{cell.primaryText}</span>
						{#if cell.secondaryText}
							<span class="pr-cmp-sub" aria-hidden="true">{cell.secondaryText}</span>
						{/if}
					</span>
				{/each}
			</div>
		{/if}
	</li>
{/snippet}

<div
	class={`pr-res ${hasComparison ? "pr-has-cmp" : "pr-no-cmp"}`}
	data-party-rows
	data-bar-scale-max={model.barScaleMax}
	data-comparison-count={modes.length}
>
	{#if showCountingBasis}
		<CountingBasis model={model.countingBasis} />
	{/if}

	{#if model.votesPerVoterNote}
		<p class="pr-note">
			{#if model.votesPerVoterSegments}
				<TermText segments={model.votesPerVoterSegments} />
			{:else}
				{model.votesPerVoterNote}
			{/if}
		</p>
	{/if}

	{#if hasMultipleModes}
		<fieldset class="pr-cmp-bar" data-cmp-group>
			<legend class="pr-cmp-legend">{fr.cmpLegend}</legend>
			<div class="pr-cmp-radios">
				{#each modes as mode, idx (mode.id)}
					<input
						class="pr-cmp-input"
						type="radio"
						name={`cmp-${model.idPrefix}`}
						id={`cmp-${model.idPrefix}-${idx}`}
						checked={idx === 0}
						autocomplete="off"
						data-cmp-radio={idx}
						data-cmp-kind={mode.kind}
					>
					<label class="pr-cmp-label" for={`cmp-${model.idPrefix}-${idx}`}>
						{mode.radioLabel}
					</label>
				{/each}
			</div>
		</fieldset>
	{:else if modes.length === 1}
		<p class="pr-cmp-single" data-cmp-single>
			<span class="pr-cmp-single-label">{fr.cmpSinglePrefix}</span>{" "}
			<strong data-cmp-kind={modes[0].kind}>{modes[0].radioLabel}</strong>
		</p>
	{/if}

	{#if hasComparison}
		<div class="pr-head" data-cmp-header>
			<span class="pr-head-share">{fr.cmpColShare}</span>
			<span class="pr-head-cmp">
				{#each modes as mode, idx (mode.id)}
					<span class="pr-head-mode" data-cmp-slot={idx} data-cmp-col-label>
						{#if mode.columnLabelSegments}
							<TermText segments={mode.columnLabelSegments} />
						{:else}
							{mode.columnLabel}
						{/if}
					</span>
				{/each}
			</span>
		</div>
	{/if}

	<ul class="pr-list">
		{#each model.visibleRows as row (row.id)}
			{@render renderRow(row, false)}
		{/each}
	</ul>

	{#if model.foldedRows.length > 0 && model.foldedSummary}
		<details class="pr-fold" data-folded-options>
			<summary class="pr-fold-sum">
				<span class="pr-fold-chevron" aria-hidden="true">▸</span>
				<span>{model.foldedSummary}</span>
			</summary>
			<div class="pr-fold-body">
				<ul class="pr-list pr-list-folded" aria-label={fr.foldedAriaLabel}>
					{#each model.foldedRows as row (row.id)}
						{@render renderRow(row, true)}
					{/each}
				</ul>
				{#if model.foldedUncomparedReasons.length > 0}
					<div class="pr-reasons" data-folded-uncompared-reasons>
						<p class="pr-reasons-head">{fr.reasonsHeading}</p>
						<ul>
							{#each model.foldedUncomparedReasons as item (item.optionName)}
								<li>
									<strong lang={dataLang}>{item.optionName}:</strong>{" "}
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

	<p class="pr-cap" data-party-rows-caption>
		{#if hasComparison}
			<span class="pr-cap-tick" aria-hidden="true"></span>
			{#each modes as mode, idx (mode.id)}
				<span class="pr-cap-mode" data-cmp-slot={idx}>{mode.captionText}</span>
			{/each}
			{" "}
		{/if}
		<span>{scaleCaption}</span>
	</p>

	{#if hasAllianceOutsideBasis}
		{#each modes as mode, idx (mode.id)}
			{#if mode.allianceNote}
				<p class="pr-note" data-cmp-slot={idx} data-basis-alliance-note>
					{#if mode.allianceNoteSegments}
						<TermText segments={mode.allianceNoteSegments} />
					{:else}
						{mode.allianceNote}
					{/if}
				</p>
			{/if}
		{/each}
	{/if}

	{#if model.vanishedSentence}
		<p class="pr-note" data-vanished-parties>
			<SentenceText sentence={model.vanishedSentence} />
		</p>
	{/if}

	{#if model.noComparisonReason}
		<p class="pr-note" data-no-comparison-reason>
			<strong>{fr.noComparisonPrefix}</strong>{" "}
			{#if model.noComparisonSegments}
				<TermText segments={model.noComparisonSegments} />
			{:else}
				{model.noComparisonReason}
			{/if}
		</p>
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

	{#if model.uncomparedReasons.length > 0}
		<div class="pr-reasons" data-uncompared-reasons>
			<p class="pr-reasons-head">{fr.reasonsHeading}</p>
			<ul>
				{#each model.uncomparedReasons as item (item.optionName)}
					<li>
						<strong lang={dataLang}>{item.optionName}:</strong>{" "}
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

	{#if model.showPpFold}
		<details class="pr-pp-fold" data-pp-fold>
			<summary class="pr-pp-sum">{fr.ppFoldSummary}</summary>
			<p class="pr-pp-text">
				{#if model.ppFoldSegments}
					<TermText segments={model.ppFoldSegments} />
				{:else}
					{fr.ppFoldText}
				{/if}
			</p>
		</details>
	{/if}
</div>
