<script lang="ts">
// Seat distribution picture, seats in words, and folded table for elections
// with seats (e.g. municipal council). Uses each party's unified MarkerShape
// from trend-marker-shapes.ts so neutral (grey) voter groups are told apart
// inside the seat bar by shape as well as text. Zero arithmetic.

import { copy } from "../copy/index.ts";
import type { History, Party, Seats } from "../lib/api/client.ts";
import type { MarkerShape } from "../lib/chart-types.ts";
import { formatSeatGroupWords, resolveSeatGroupMarkers } from "../lib/council-models.ts";
import { computeSeatStripLayouts } from "../lib/hemicycle-geometry.ts";
import { indexParties, resolvePartyColourClass } from "../lib/party-colours.ts";
import type { TermTextSegment } from "../lib/terms.ts";
import type { Locale } from "../shared/locales.ts";
import PartyShapeMark from "./PartyShapeMark.svelte";
import TermText from "./TermText.svelte";

interface Props {
	seats: Seats;
	parties: readonly Party[];
	locale: Locale;
	municipalHistory?: History;
	releasePartyMarkers?: ReadonlyMap<string, MarkerShape>;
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
	locale,
	municipalHistory,
	releasePartyMarkers,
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
const partyMap = $derived(indexParties(parties));
const hasDirectSeats = $derived(seats.groups.some((g) => g.direct_seats !== null));

const shapes = $derived(
	resolveSeatGroupMarkers({
		groups: seats.groups,
		partyMap,
		municipalHistory,
		releasePartyMarkers,
		extraCanonicalActive: seats.groups.map((g) => g.party_key ?? `unmapped:${g.name}`),
	}),
);

const stripLayout = $derived(
	computeSeatStripLayouts([
		{
			id: "election-seats",
			total: seats.total,
			majority: seats.majority,
			segments: seats.groups.map((g) => ({
				key: g.party_key ?? `unmapped:${g.name}`,
				seats: g.seats,
				isNeutral: resolvePartyColourClass(g.party_key, partyMap) === "party-neutral",
			})),
		},
	])[0],
);

const groupItems = $derived(
	seats.groups.map((group, idx) => {
		const colourClass = resolvePartyColourClass(group.party_key, partyMap);
		const shape = shapes[idx] ?? "circle";
		const seg = stripLayout?.segments[idx];
		return {
			group,
			colourClass,
			isNeutral: colourClass === "party-neutral",
			shape,
			showIcon: seg?.showIcon ?? false,
			showCount: seg?.showCount ?? true,
			words: formatSeatGroupWords(group, locale),
		};
	}),
);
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
			{#each groupItems as item (item.group.name)}
				<span
					class={`seat-segment ${item.colourClass}`}
					class:is-neutral={item.isNeutral}
					data-seat-bar-shape={item.shape}
					style={`flex: ${item.group.seats} 1 0`}
				>
					{#if item.showIcon}
						<PartyShapeMark
							shape={item.shape}
							colourClass={item.colourClass}
							size={item.showCount ? 11 : 9}
							inverted={true}
						/>
					{/if}
					{#if item.showCount}
						<span class="seat-seg-count tnum">{item.group.seats}</span>
					{/if}
				</span>
			{/each}
			{#if stripLayout}
				<span class="seat-bar-majority" style={`left:${stripLayout.majorityLeftPct}%`}></span>
			{/if}
		</div>
	</div>

	<ul class="seats-words-list tnum" data-seats-words>
		{#each groupItems as item (item.group.name)}
			<li class="seats-words-item" data-seat-words-group={item.group.name}>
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
							{#if hasDirectSeats}
								<th scope="col" class="col-num">{colDirectSeats}</th>
							{/if}
						</tr>
					</thead>
					<tbody>
						{#each groupItems as item (item.group.name)}
							<tr>
								<th scope="row" class="cell-group">
									<PartyShapeMark shape={item.shape} colourClass={item.colourClass} size={13} />
									<span lang={dataLang}>{item.group.name}</span>
								</th>
								<td class="cell-num cell-seats">{item.group.seats}</td>
								{#if hasDirectSeats}
									<td class="cell-num">{item.group.direct_seats ?? "–"}</td>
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
	display: inline-flex;
	align-items: center;
	justify-content: center;
	gap: 0.22rem;
	min-width: 0;
	background: var(--wa-party-color);
	color: var(--surface);
	font-weight: 680;
	font-size: 0.82rem;
	border-radius: 3px;
	overflow: hidden;
	print-color-adjust: exact;
	-webkit-print-color-adjust: exact;
}

.seat-segment.is-neutral {
	min-width: 11px;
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
