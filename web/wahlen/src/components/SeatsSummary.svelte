<script lang="ts">
// Seat distribution bar and table for elections with seats (e.g. municipal council).
// Proportional widths use CSS flex-grow from group.seats: zero arithmetic.

import type { Party, Seats } from "../lib/api/client.ts";
import { indexParties, resolvePartyColourClass } from "../lib/party-colours.ts";
import type { TermTextSegment } from "../lib/terms.ts";
import TermText from "./TermText.svelte";

interface Props {
	seats: Seats;
	parties: readonly Party[];
	heading: string;
	summaryLine: string;
	municipalNote?: string | null;
	municipalNoteSegments?: readonly TermTextSegment[];
	colGroup: string;
	colSeats: string;
	colDirectSeats: string;
	subHeading?: boolean;
	csvHref?: string | null;
	csvFileName?: string | null;
	csvLabel?: string | null;
	csvMeta?: string | null;
	dataLang?: string;
}

const {
	seats,
	parties,
	heading,
	summaryLine,
	municipalNote = null,
	municipalNoteSegments,
	colGroup,
	colSeats,
	colDirectSeats,
	subHeading = false,
	csvHref = null,
	csvFileName = null,
	csvLabel = null,
	csvMeta = null,
	dataLang,
}: Props = $props();

const partyMap = $derived(indexParties(parties));
const hasDirectSeats = $derived(seats.groups.some((g) => g.direct_seats !== null));
</script>

<div class="seats-block" data-seats-summary>
	<div class="seats-head">
		{#if subHeading}
			<h3 class="display-md">{heading}</h3>
		{:else}
			<h2 class="display-md">{heading}</h2>
		{/if}
		<p class="seats-meta tnum">{summaryLine}</p>
	</div>

	<div class="seat-bar" role="presentation" aria-hidden="true">
		{#each seats.groups as group (group.name)}
			<span
				class={`seat-segment ${resolvePartyColourClass(group.party_key, partyMap)}`}
				style={`flex-grow: ${group.seats}`}
				title={`${group.name}: ${group.seats}`}
			></span>
		{/each}
	</div>

	<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
	<!-- biome-ignore lint/a11y/noNoninteractiveTabindex: keyboard-scrollable table region (WCAG 2.1.1) -->
	<section class="table-wrap" tabindex="0" aria-label={heading}>
		<table class="seats-table tnum">
			<caption class="sr-only">
				{heading} – {summaryLine}
			</caption>
			<thead>
				<tr>
					<th scope="col" class="col-group">{colGroup}</th>
					<th scope="col" class="col-num">{colSeats}</th>
					{#if hasDirectSeats}
						<th scope="col" class="col-num">{colDirectSeats}</th>
					{/if}
				</tr>
			</thead>
			<tbody>
				{#each seats.groups as group (group.name)}
					{@const colourClass = resolvePartyColourClass(group.party_key, partyMap)}
					<tr>
						<th scope="row" class="cell-group">
							<span class={`seat-swatch ${colourClass}`} aria-hidden="true"></span>
							<span lang={dataLang}>{group.name}</span>
						</th>
						<td class="cell-num cell-seats">{group.seats}</td>
						{#if hasDirectSeats}
							<td class="cell-num">{group.direct_seats ?? "–"}</td>
						{/if}
					</tr>
				{/each}
			</tbody>
		</table>
	</section>

	{#if municipalNote}
		<p class="seats-note">
			{#if municipalNoteSegments}
				<TermText segments={municipalNoteSegments} />
			{:else}
				{municipalNote}
			{/if}
		</p>
	{/if}

	{#if csvHref && csvFileName && csvLabel}
		<p class="csv-bar">
			<a class="text-link" href={csvHref} download={csvFileName} data-csv-download>{csvLabel}</a>
			{#if csvMeta}
				<span class="csv-meta">{csvMeta}</span>
			{/if}
		</p>
	{/if}
</div>

<style>
.seats-block {
	display: grid;
	gap: 0.85rem;
}

.seats-head {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	justify-content: space-between;
	gap: 0.25rem 0.75rem;
}

.seats-meta {
	margin: 0;
	font-size: 0.9rem;
	font-weight: 560;
	color: var(--muted);
}

.seat-bar {
	display: flex;
	gap: 2px;
	width: 100%;
	height: 1.25rem;
	border-radius: 6px;
	overflow: hidden;
	background: var(--surface-2);
	border: 1px solid var(--arbo-border-strong);
}

.seat-segment {
	min-width: 4px;
	background: var(--wa-party-color);
}

.table-wrap {
	border: 1px solid var(--arbo-border);
	border-radius: var(--radius);
	background: var(--surface);
	overflow-x: auto;
}

.seats-table {
	border-collapse: collapse;
	width: 100%;
	font-size: 0.875rem;
}

.seats-table th,
.seats-table td {
	padding: 0.5rem 0.7rem;
	border-top: 1px solid var(--arbo-hairline);
}

.seats-table thead th {
	border-top: 0;
	border-bottom: 1px solid var(--arbo-border-strong);
	font-weight: 620;
	color: var(--ink);
}

.col-group,
.cell-group {
	text-align: left;
}

.cell-group {
	display: flex;
	align-items: center;
	gap: 0.5rem;
	font-weight: 560;
	color: var(--ink);
}

.seat-swatch {
	flex: none;
	width: 0.8rem;
	height: 0.8rem;
	border-radius: 3px;
	background: var(--wa-party-color);
}

.col-num,
.cell-num {
	text-align: right;
	white-space: nowrap;
}

.cell-seats {
	font-weight: 650;
	color: var(--ink);
}

.seats-note {
	margin: 0;
	font-size: 0.88rem;
	color: var(--muted);
	max-width: 68ch;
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
</style>
