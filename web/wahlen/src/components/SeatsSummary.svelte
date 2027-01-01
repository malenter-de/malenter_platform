<script lang="ts">
// Seat distribution picture, seats in words, and folded table for elections
// with seats (e.g. municipal council). Uses each party's unified MarkerShape
// from trend-marker-shapes.ts so neutral (grey) voter groups are told apart
// inside the seat bar by shape as well as text. Zero arithmetic.

import type { Locale } from "web-shared/locales";
import { copy } from "../copy/index.ts";
import type { SeatsSummaryModel } from "../lib/seats-models.ts";
import type { TermTextSegment } from "../lib/terms.ts";
import PartyShapeMark from "./PartyShapeMark.svelte";
import TermText from "./TermText.svelte";

interface Props {
	model: SeatsSummaryModel;
	locale: Locale;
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
	model,
	locale,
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

const te = $derived(copy[locale].election);
</script>

<section class="seats-card arbo-surface" data-seats-summary>
	<div class="seats-head">
		{#if subHeading}
			<h3 class="display-md">{heading}</h3>
		{:else}
			<h2 class="display-md">{heading}</h2>
		{/if}
		<p class="seats-meta tnum">{summaryLine}</p>
	</div>

	<div class="seat-bar-wrap" aria-hidden="true">
		<div class="seat-bar" role="presentation">
			{#each model.groups as item (item.name)}
				<span
					class={`seat-segment ${item.colourClass}`}
					class:is-neutral={item.isNeutral}
					data-seat-bar-shape={item.shape}
					style={`flex: ${item.seats} 1 0`}
				>
					<span class="seat-seg-icon" aria-hidden="true">
						<PartyShapeMark shape={item.shape} colourClass={item.colourClass} size={10} inverted={true} />
					</span>
					<span class="seat-seg-count tnum">{item.seats}</span>
				</span>
			{/each}
			{#if model.majorityLeftPct !== null}
				<span class="seat-bar-majority" style={`left:${model.majorityLeftPct}%`}></span>
			{/if}
		</div>
	</div>

	<ul class="seats-words-list tnum" data-seats-words>
		{#each model.groups as item (item.name)}
			<li class="seats-words-item" data-seat-words-group={item.name}>
				<PartyShapeMark shape={item.shape} colourClass={item.colourClass} size={13} />
				<span lang={dataLang}>{item.words}</span>
			</li>
		{/each}
	</ul>

	{#if municipalNote}
		<p class="seats-note">
			{#if municipalNoteSegments}
				<TermText segments={municipalNoteSegments} />
			{:else}
				{municipalNote}
			{/if}
		</p>
	{/if}

	<details class="wa-fold seats-table-fold" data-seats-table-fold>
		<summary class="wa-fold-summary">{te.seatsTableFoldSummary}</summary>
		<div class="wa-fold-body seats-fold-body">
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
							{#if model.hasDirectSeats}
								<th scope="col" class="col-num">{colDirectSeats}</th>
							{/if}
						</tr>
					</thead>
					<tbody>
						{#each model.groups as item (item.name)}
							<tr>
								<th scope="row" class="cell-group">
									<PartyShapeMark shape={item.shape} colourClass={item.colourClass} size={13} />
									<span lang={dataLang}>{item.name}</span>
								</th>
								<td class="cell-num cell-seats">{item.seats}</td>
								{#if model.hasDirectSeats}
									<td class="cell-num">{item.directSeatsText}</td>
								{/if}
							</tr>
						{/each}
					</tbody>
				</table>
			</section>

			{#if csvHref && csvFileName && csvLabel}
				<p class="csv-bar">
					<a class="text-link" href={csvHref} download={csvFileName} data-csv-download>{csvLabel}</a>
					{#if csvMeta}
						<span class="csv-meta">{csvMeta}</span>
					{/if}
				</p>
			{/if}
		</div>
	</details>
</section>

<style>
.seats-card {
	padding: clamp(0.75rem, 2vw, 1.3rem);
	display: grid;
	gap: 0.7rem;
	min-width: 0;
}

.seats-head {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	justify-content: space-between;
	gap: 0.2rem 0.75rem;
}

.seats-meta {
	margin: 0;
	font-size: 0.88rem;
	font-weight: 560;
	color: var(--muted);
}

.seat-bar-wrap {
	padding-block: 5px;
}

.seat-bar {
	position: relative;
	display: flex;
	gap: 2px;
	width: 100%;
	height: 1.7rem;
}

.seat-segment {
	container-type: inline-size;
	display: inline-flex;
	align-items: center;
	justify-content: center;
	gap: 0.2rem;
	min-width: 14px;
	background: var(--wa-party-color);
	color: var(--surface);
	font-weight: 680;
	font-size: 0.82rem;
	border-radius: 3px;
	overflow: hidden;
	print-color-adjust: exact;
	-webkit-print-color-adjust: exact;
}

.seat-seg-icon {
	display: none;
	flex: none;
	align-items: center;
}

/* A mark and one digit need 21 px; two digits only ever stand in far wider segments. */
@container (min-width: 22px) {
	.seat-seg-icon {
		display: inline-flex;
	}
}

.seat-seg-count {
	line-height: 1;
}

.seat-bar-majority {
	position: absolute;
	top: -5px;
	bottom: -5px;
	width: 3px;
	margin-left: -1.5px;
	background: linear-gradient(var(--ink) 0 5px, transparent 5px calc(100% - 5px), var(--ink) calc(100% - 5px));
	pointer-events: none;
}

.seats-words-list {
	margin: 0;
	padding: 0;
	list-style: none;
	display: flex;
	flex-wrap: wrap;
	gap: 0.3rem 1.1rem;
	font-size: 0.9rem;
	color: var(--ink);
}

.seats-words-item {
	display: inline-flex;
	align-items: center;
	gap: 0.35rem;
}

.seats-note {
	margin: 0;
	font-size: 0.84rem;
	color: var(--muted);
	max-width: 68ch;
}

.seats-fold-body {
	display: grid;
	gap: 0.55rem;
	padding-top: 0.55rem;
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
	padding: 0.45rem 0.65rem;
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
	gap: 0.45rem;
	font-weight: 560;
	color: var(--ink);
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

.csv-bar {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	gap: 0.25rem 0.65rem;
	margin: 0;
	font-size: 0.88rem;
}

.csv-meta {
	font-size: 0.8rem;
	color: var(--muted);
}

@media (forced-colors: active) {
	.seat-segment {
		background: CanvasText;
		color: Canvas;
		forced-color-adjust: none;
	}

	.seat-bar-majority {
		background: CanvasText;
	}
}
</style>
