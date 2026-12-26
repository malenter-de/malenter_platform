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
	districtsToggleTemplate: string;
	districtsToggleAriaTemplate: string;
	phonePartyLegend: string;
	csvLabel: string;
	csvMeta: string;
	csvIncludesFoldedNote?: string;
	missingYardstickSegments?: readonly TermTextSegment[];
	dataLang?: string;
}

const {
	model,
	heading,
	colPlace,
	yardstickBadge,
	districtsToggleTemplate,
	districtsToggleAriaTemplate,
	phonePartyLegend,
	csvLabel,
	csvMeta,
	csvIncludesFoldedNote,
	missingYardstickSegments,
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
	<div class="places-head">
		<h2 class="display-md">{heading}</h2>
		<span class="badge" data-places-basis>{model.basisLabel}</span>
	</div>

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
							class:is-district={row.kind === "district"}
							class:is-postal={row.kind === "postal"}
							class:is-postal-first={row.id === firstPostalId}
							data-row-kind={row.kind}
							data-parent-place={row.parentToggleIndex}
						>
							<th scope="row" class="cell-place">
								<span class="place-name-wrap">
									{#if row.href}
										<a class="place-row-link" href={row.href} lang={row.kind === "yardstick" ? undefined : dataLang}>
											{row.label}
										</a>
									{:else}
										<span lang={row.kind === "yardstick" ? undefined : dataLang}>{row.label}</span>
									{/if}
									{#if row.kind === "yardstick"}
										<span class="yardstick-tag">{yardstickBadge}</span>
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

<style>
.places-block {
	display: grid;
	gap: 0.9rem;
	min-width: 0;
}

.places-head {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	justify-content: space-between;
	gap: 0.4rem 0.85rem;
}

.places-note {
	margin: 0;
	font-size: 0.86rem;
	color: var(--muted);
	max-width: 72ch;
}

.party-picker {
	display: none;
	margin: 0;
	padding: 0;
	border: 0;
}

.party-picker-legend {
	font-size: 0.84rem;
	font-weight: 600;
	color: var(--muted);
	margin-bottom: 0.45rem;
}

.party-picker-list {
	display: flex;
	flex-wrap: wrap;
	gap: 0.35rem;
}

.party-pill {
	display: inline-flex;
	align-items: center;
	gap: 0.4rem;
	min-height: var(--arbo-target);
	padding: 0 0.7rem;
	border: 1px solid var(--arbo-border-strong);
	border-radius: 999px;
	background: var(--surface);
	color: var(--ink);
	font-size: 0.86rem;
	font-weight: 560;
	cursor: pointer;
}

.party-radio:focus-visible + .party-pill {
	outline: var(--arbo-focus-width) solid var(--focus);
	outline-offset: 2px;
}

.party-radio:checked + .party-pill {
	background: var(--area-soft);
	color: var(--area-text);
	border-color: var(--area-text);
	font-weight: 650;
}

.pill-dot,
.th-swatch {
	flex: none;
	width: 0.7rem;
	height: 0.7rem;
	border-radius: 2px;
	background: var(--wa-party-color);
}

.places-wrap {
	position: relative;
	max-width: 100%;
	overflow-x: auto;
	border: 1px solid var(--arbo-border);
	border-radius: var(--radius);
	background: var(--surface);
}

.places-table {
	border-collapse: separate;
	border-spacing: 0;
	width: 100%;
	font-size: 0.875rem;
	line-height: 1.35;
}

.places-table th,
.places-table td {
	padding: 0.48rem 0.6rem;
	border-top: 1px solid var(--arbo-hairline);
	vertical-align: top;
	background: var(--surface);
}

.places-table thead th {
	vertical-align: bottom;
	padding-block: 0.6rem;
	font-weight: 620;
	color: var(--ink);
	border-top: 0;
	border-bottom: 1px solid var(--arbo-border-strong);
	white-space: nowrap;
}

.col-place,
.cell-place {
	text-align: left;
	min-width: 10rem;
}

.col-num,
.cell-num {
	text-align: right;
	white-space: nowrap;
}

.th-party {
	display: inline-flex;
	align-items: center;
	justify-content: flex-end;
	gap: 0.35rem;
}

.place-name-wrap {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 0.25rem 0.45rem;
}

.place-row-link {
	color: var(--blue);
	font-weight: 600;
	text-decoration-line: underline;
	text-underline-offset: 0.18em;
}

.place-row-link:hover {
	color: var(--blue-hover);
}

.yardstick-tag {
	font-size: 0.74rem;
	font-weight: 600;
	color: var(--area-text);
	background: var(--area-soft);
	padding: 0.06rem 0.42rem;
	border-radius: 999px;
}

.row-basis-tag {
	font-size: 0.72rem;
	font-weight: 560;
	color: var(--muted);
	background: var(--surface-2);
	border: 1px solid var(--arbo-hairline-strong);
	padding: 0.04rem 0.38rem;
	border-radius: 999px;
}

.postal-voters-meta {
	display: block;
	margin-block-start: 0.14rem;
	font-size: 0.76rem;
	font-weight: 460;
	color: var(--muted);
}

.place-secondary-phone {
	display: none;
	margin-block-start: 0.14rem;
	font-size: 0.76rem;
	font-weight: 460;
	color: var(--muted);
}

.cell-share {
	display: block;
	font-weight: 600;
	color: var(--ink);
}

.cell-votes {
	display: block;
	font-size: 0.76rem;
	color: var(--muted);
}

tr.is-yardstick th,
tr.is-yardstick td {
	background: var(--surface-2);
	font-weight: 640;
	border-bottom: 1px solid var(--arbo-border-strong);
}

tr.is-postal-first th,
tr.is-postal-first td {
	border-top: 2px solid var(--arbo-border-strong);
}

tr.is-postal th,
tr.is-postal td {
	background: var(--surface-2);
}

tr.is-district th {
	padding-inline-start: 1.5rem;
	font-weight: 480;
	color: var(--muted);
}

tr.is-district {
	display: none;
}

tbody.place-group:has(.district-checkbox:checked) tr.is-district {
	display: table-row;
}

.district-toggle-wrap {
	display: block;
	margin-top: 0.2rem;
}

.district-toggle-label {
	display: inline-flex;
	align-items: center;
	gap: 0.3rem;
	min-height: 2rem;
	font-size: 0.8rem;
	font-weight: 580;
	color: var(--blue);
	text-decoration: underline;
	text-underline-offset: 0.18em;
	cursor: pointer;
}

.district-toggle-label::before {
	content: "▸";
	font-size: 0.85em;
}

.district-checkbox:checked + .district-toggle-label::before {
	content: "▾";
}

.district-checkbox:focus-visible + .district-toggle-label {
	outline: var(--arbo-focus-width) solid var(--focus);
	outline-offset: 2px;
	border-radius: 3px;
}

.places-table tbody tr:hover > * {
	background: var(--area-soft);
}

.csv-bar {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	gap: 0.25rem 0.65rem;
	margin: 0;
	font-size: 0.9rem;
}

.csv-meta {
	font-size: 0.82rem;
	color: var(--muted);
}

/* Phone (< 48rem): show one party column at a time chosen by radio buttons without JS. */
@media (max-width: 47.99rem) {
	.party-picker {
		display: block;
	}

	.col-place,
	.cell-place {
		min-width: 7.5rem;
	}

	.col-secondary,
	.cell-secondary {
		display: none;
	}

	.place-secondary-phone {
		display: block;
	}

	.places-table [data-party-col] {
		display: none;
	}

	.places-block:has(#pp-0:checked) .places-table [data-party-col="0"],
	.places-block:has(#pp-1:checked) .places-table [data-party-col="1"],
	.places-block:has(#pp-2:checked) .places-table [data-party-col="2"],
	.places-block:has(#pp-3:checked) .places-table [data-party-col="3"],
	.places-block:has(#pp-4:checked) .places-table [data-party-col="4"],
	.places-block:has(#pp-5:checked) .places-table [data-party-col="5"],
	.places-block:has(#pp-6:checked) .places-table [data-party-col="6"],
	.places-block:has(#pp-7:checked) .places-table [data-party-col="7"],
	.places-block:has(#pp-8:checked) .places-table [data-party-col="8"],
	.places-block:has(#pp-9:checked) .places-table [data-party-col="9"],
	.places-block:has(#pp-10:checked) .places-table [data-party-col="10"],
	.places-block:has(#pp-11:checked) .places-table [data-party-col="11"],
	.places-block:has(#pp-12:checked) .places-table [data-party-col="12"],
	.places-block:has(#pp-13:checked) .places-table [data-party-col="13"],
	.places-block:has(#pp-14:checked) .places-table [data-party-col="14"],
	.places-block:has(#pp-15:checked) .places-table [data-party-col="15"],
	.places-block:has(#pp-16:checked) .places-table [data-party-col="16"],
	.places-block:has(#pp-17:checked) .places-table [data-party-col="17"],
	.places-block:has(#pp-18:checked) .places-table [data-party-col="18"],
	.places-block:has(#pp-19:checked) .places-table [data-party-col="19"],
	.places-block:has(#pp-20:checked) .places-table [data-party-col="20"],
	.places-block:has(#pp-21:checked) .places-table [data-party-col="21"],
	.places-block:has(#pp-22:checked) .places-table [data-party-col="22"],
	.places-block:has(#pp-23:checked) .places-table [data-party-col="23"],
	.places-block:has(#pp-24:checked) .places-table [data-party-col="24"],
	.places-block:has(#pp-25:checked) .places-table [data-party-col="25"],
	.places-block:has(#pp-26:checked) .places-table [data-party-col="26"],
	.places-block:has(#pp-27:checked) .places-table [data-party-col="27"],
	.places-block:has(#pp-28:checked) .places-table [data-party-col="28"],
	.places-block:has(#pp-29:checked) .places-table [data-party-col="29"],
	.places-block:has(#pp-30:checked) .places-table [data-party-col="30"],
	.places-block:has(#pp-31:checked) .places-table [data-party-col="31"],
	.places-block:has(#pp-32:checked) .places-table [data-party-col="32"],
	.places-block:has(#pp-33:checked) .places-table [data-party-col="33"],
	.places-block:has(#pp-34:checked) .places-table [data-party-col="34"],
	.places-block:has(#pp-35:checked) .places-table [data-party-col="35"] {
		display: table-cell;
	}
}

@media print {
	.party-picker,
	.district-toggle-wrap,
	.csv-bar,
	.place-secondary-phone {
		display: none;
	}

	.places-table [data-party-col],
	.col-secondary,
	.cell-secondary {
		display: table-cell;
	}

	tr.is-district {
		display: table-row;
	}
}
</style>
