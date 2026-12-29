<script lang="ts">
// Accessible table of election results by place.
// - Yardstick row (municipality ballot box when postal votes are pooled, else total)
// - Multi-district places expand inline via zero-JS checkbox + CSS :has()
// - Pooled postal districts stand below the places, one row each (no summing)
// - On phones (< 48rem), one party is shown at a time via zero-JS radio buttons
// - Every share cell also shows its vote count; CSV link downloads the exact table.

import type { TermTextSegment } from "../lib/terms.ts";
import type { PlacesTableModel } from "../lib/view-models.ts";
import TermText from "./TermText.svelte";

interface Props {
	model: PlacesTableModel;
	heading: string;
	colPlace: string;
	yardstickBadge: string;
	refBadge?: string;
	districtsToggleTemplate: string;
	districtsToggleAriaTemplate: string;
	phonePartyLegend: string;
	csvLabel: string;
	csvMeta: string;
	csvIncludesFoldedNote?: string;
	missingYardstickSegments?: readonly TermTextSegment[];
	embedded?: boolean;
	dataLang?: string;
}

const {
	model,
	heading,
	colPlace,
	yardstickBadge,
	refBadge,
	districtsToggleTemplate,
	districtsToggleAriaTemplate,
	phonePartyLegend,
	csvLabel,
	csvMeta,
	csvIncludesFoldedNote,
	missingYardstickSegments,
	embedded = false,
	dataLang,
}: Props = $props();

const firstPostalId = $derived(model.rows.find((r) => r.kind === "postal")?.id ?? null);

interface RowGroup {
	id: string;
	isPlaceGroup: boolean;
	rows: typeof model.rows;
}

const rowGroups = $derived.by((): RowGroup[] => {
	const groups: RowGroup[] = [];
	const postalRows: typeof model.rows = [];
	let currentPlaceGroup: RowGroup | null = null;

	for (const row of model.rows) {
		if (row.kind === "yardstick") {
			groups.push({ id: "group-yardstick", isPlaceGroup: false, rows: [row] });
			currentPlaceGroup = null;
		} else if (row.kind === "reference") {
			groups.push({ id: `group-${row.id}`, isPlaceGroup: false, rows: [row] });
			currentPlaceGroup = null;
		} else if (row.kind === "place") {
			currentPlaceGroup = { id: `group-${row.id}`, isPlaceGroup: true, rows: [row] };
			groups.push(currentPlaceGroup);
		} else if (row.kind === "district" && currentPlaceGroup) {
			currentPlaceGroup.rows.push(row);
		} else if (row.kind === "postal") {
			postalRows.push(row);
			currentPlaceGroup = null;
		}
	}
	if (postalRows.length > 0) {
		groups.push({ id: "group-postal", isPlaceGroup: false, rows: postalRows });
	}
	return groups;
});

function fillCount(tpl: string, count: number): string {
	return tpl.replace("{count}", String(count));
}

function fillPlace(tpl: string, place: string): string {
	return tpl.replace("{place}", place);
}
</script>

<div class="places-block" data-places-table>
	{#if !embedded}
		<div class="places-head">
			<h2 class="display-md">{heading}</h2>
			<span class="badge" data-places-basis>{model.basisLabel}</span>
		</div>
	{/if}

	{#if model.missingYardstickNote}
		<p class="places-note" data-missing-yardstick>
			{#if missingYardstickSegments}
				<TermText segments={missingYardstickSegments} />
			{:else}
				{model.missingYardstickNote}
			{/if}
		</p>
	{/if}

	{#if model.parties.length === 1}
		<input type="radio" name="places-party" id="pp-0" class="sr-only party-radio" checked>
	{:else if model.parties.length > 1}
		<fieldset class="party-picker" data-party-picker>
			<legend class="party-picker-legend">{phonePartyLegend}</legend>
			<div class="party-picker-list">
				{#each model.parties as party, idx (party.key)}
					<input type="radio" name="places-party" id={`pp-${idx}`} class="sr-only party-radio" checked={idx === 0}>
					<label for={`pp-${idx}`} class={`party-pill ${party.colourClass}`}>
						<span class={`pill-dot ${party.colourClass}`} aria-hidden="true"></span>
						<span lang={dataLang}>{party.shortName}</span>
					</label>
				{/each}
			</div>
		</fieldset>
	{/if}

	<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
	<!-- biome-ignore lint/a11y/noNoninteractiveTabindex: keyboard-scrollable table region (WCAG 2.1.1) -->
	<section class="places-wrap" tabindex="0" aria-label={heading}>
		<table class="places-table tnum">
			<caption class="sr-only">
				{heading} ({model.basisLabel})
			</caption>
			<thead>
				<tr>
					<th scope="col" class="col-place">{colPlace}</th>
					{#each model.parties as party, idx (party.key)}
						<th scope="col" class="col-num" data-party-col={idx} title={party.fullName}>
							<span class="th-party">
								<span class={`th-swatch ${party.colourClass}`} aria-hidden="true"></span>
								<span lang={dataLang}>{party.shortName}</span>
							</span>
						</th>
					{/each}
					<th scope="col" class="col-num col-turnout">{model.primaryTurnoutHeader}</th>
					{#if model.hasSecondaryTurnout}
						<th scope="col" class="col-num col-secondary">{model.secondaryTurnoutHeader}</th>
					{/if}
				</tr>
			</thead>
			{#each rowGroups as group (group.id)}
				<tbody class:place-group={group.isPlaceGroup}>
					{#each group.rows as row (row.id)}
						<tr
							class:is-yardstick={row.kind === "yardstick"}
							class:is-reference={row.kind === "reference"}
							class:is-district={row.kind === "district"}
							class:is-postal={row.kind === "postal"}
							class:is-postal-first={row.id === firstPostalId}
							data-row-kind={row.kind}
							data-parent-place={row.parentToggleIndex}
						>
							<th scope="row" class="cell-place">
								<span class="place-name-wrap">
									{#if row.href}
										<a
											class="place-row-link"
											href={row.href}
											lang={row.kind === "yardstick" || row.kind === "reference" ? undefined : dataLang}
										>
											{row.label}
										</a>
									{:else}
										<span lang={row.kind === "yardstick" || row.kind === "reference" ? undefined : dataLang}
											>{row.label}</span
										>
									{/if}
									{#if row.kind === "yardstick"}
										<span class="yardstick-tag">{yardstickBadge}</span>
									{/if}
									{#if row.kind === "reference" && refBadge}
										<span class="reference-tag">{refBadge}</span>
									{/if}
									{#if row.basisBadge}
										<span class="row-basis-tag">{row.basisBadge}</span>
									{/if}
								</span>
								{#if row.postalVotersText}
									<span class="postal-voters-meta">{row.postalVotersText}</span>
								{/if}
								{#if row.secondaryInlineText}
									<span class="place-secondary-phone tnum" data-phone-secondary>{row.secondaryInlineText}</span>
								{/if}
								{#if row.toggleIndex !== undefined && row.districtCount !== undefined}
									<span class="district-toggle-wrap" data-district-toggle>
										<input
											type="checkbox"
											id={`pd-${row.toggleIndex}`}
											class="sr-only district-checkbox"
											aria-label={fillPlace(districtsToggleAriaTemplate, row.label)}
										>
										<label for={`pd-${row.toggleIndex}`} class="district-toggle-label">
											{fillCount(districtsToggleTemplate, row.districtCount)}
										</label>
									</span>
								{/if}
							</th>
							{#each row.cells as cell, idx (idx)}
								<td class="cell-num" data-party-col={idx}>
									<span class="cell-share">{cell.shareText}</span>
									<span class="cell-votes">{cell.votesText}</span>
									{#if cell.subLabel}
										<span class="cell-sublabel">{cell.subLabel}</span>
									{/if}
								</td>
							{/each}
							<td class="cell-num cell-turnout">
								{#if row.primaryTurnoutText}
									<span class="cell-share">{row.primaryTurnoutText}</span>
								{/if}
								{#if row.primaryVotersText}
									<span class="cell-votes">{row.primaryVotersText}</span>
								{/if}
							</td>
							{#if model.hasSecondaryTurnout}
								<td class="cell-num cell-secondary">
									<span class="cell-share">{row.secondaryTurnoutText}</span>
									<span class="cell-votes">{row.secondaryCountText}</span>
								</td>
							{/if}
						</tr>
					{/each}
				</tbody>
			{/each}
		</table>
	</section>

	<p class="csv-bar">
		<a class="text-link" href={model.csvHref} download={model.csvFileName} data-csv-download>{csvLabel}</a>
		<span class="csv-meta">{csvMeta}</span>
	</p>
	{#if model.csvIncludesFolded && csvIncludesFoldedNote}
		<p class="places-note" data-csv-folded-note>{csvIncludesFoldedNote}</p>
	{/if}
</div>
