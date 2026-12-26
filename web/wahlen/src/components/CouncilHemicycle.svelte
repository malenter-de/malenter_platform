<script lang="ts">
// Half-circle seat diagram + semantic seat table for the council page.
// The SVG half circle is strictly decorative (aria-hidden="true"); the table
// below carries the exact same seat numbers and direct seats for assistive tech.
// Performs zero arithmetic: every coordinate comes from hemicycle-geometry.ts.

import type { CouncilSeatRow } from "../lib/council-models.ts";
import type { HemicycleLayout } from "../lib/hemicycle-geometry.ts";
import GroupShapeSwatch from "./GroupShapeSwatch.svelte";

interface Props {
	layout: HemicycleLayout;
	seatRows: readonly CouncilSeatRow[];
	hasDirectSeats: boolean;
	heading: string;
	summaryLine: string;
	seatsWord: string;
	majorityBadgeLabel: string;
	colGroup: string;
	colSeats: string;
	colDirectSeats: string;
	notReportedLabel: string;
	csvHref: string;
	csvFileName: string;
	csvLabel: string;
	csvMeta: string;
	dataLang?: string;
}

const {
	layout,
	seatRows,
	hasDirectSeats,
	heading,
	summaryLine,
	seatsWord,
	majorityBadgeLabel,
	colGroup,
	colSeats,
	colDirectSeats,
	notReportedLabel,
	csvHref,
	csvFileName,
	csvLabel,
	csvMeta,
	dataLang,
}: Props = $props();

const colourByGroup = $derived(new Map(seatRows.map((row) => [row.name, row.colourClass])));

function groupColour(name: string): string {
	return colourByGroup.get(name) ?? "party-neutral";
}
</script>

<div class="hemicycle-block" data-council-seats>
	<div class="hemicycle-head">
		<h2 class="display-md">{heading}</h2>
		<p class="hemicycle-meta tnum">{summaryLine}</p>
	</div>

	<div
		class="hemicycle-figure"
		class:use-compact-legend={layout.useCompactLegend}
		aria-hidden="true"
		data-hemicycle-figure
	>
		<!-- Wide labelled half circle for tablet & desktop viewports -->
		<svg
			class="hemicycle-svg hemicycle-wide"
			viewBox={layout.wideViewBox}
			role="presentation"
			aria-hidden="true"
			focusable="false"
		>
			<path class="majority-line" d={layout.majorityMarker.path} />
			<text
				class="majority-label"
				x={layout.majorityMarker.labelX}
				y={layout.majorityMarker.labelY}
				text-anchor={layout.majorityMarker.labelAnchor}
			>
				{majorityBadgeLabel}
			</text>

			{#each layout.groups as grp (grp.groupIndex)}
				<g class={groupColour(grp.groupName)}>
					<path class="group-arc" d={grp.arcPath} />
					<path class="group-leader" d={grp.leaderPath} />
					<text
						class="group-label"
						x={grp.labelX}
						y={grp.labelY}
						text-anchor={grp.labelAnchor}
						dominant-baseline="middle"
					>
						{#each grp.labelLines as line, lIdx (lIdx)}
							<tspan x={grp.labelX} dy={lIdx === 0 ? "0" : "1.15em"}>{line}</tspan>
						{/each}
					</text>
				</g>
			{/each}

			{#each layout.seats as seat (seat.index)}
				<g class={groupColour(seat.groupName)} data-seat-mark={seat.shape}>
					{#if seat.shape === "circle"}
						<circle class="seat-mark-fill" cx={seat.x} cy={seat.y} r={seat.markRadius} />
					{:else if seat.shape === "ring"}
						<circle class="seat-mark-ring" cx={seat.x} cy={seat.y} r={seat.markRadius} />
					{:else}
						<path class="seat-mark-fill" d={seat.shapePath} />
					{/if}
				</g>
			{/each}

			<text class="center-total tnum" x={layout.cx} y={layout.cy} text-anchor="middle" dy="-14">
				{layout.total}
			</text>
			<text class="center-caption" x={layout.cx} y={layout.cy} text-anchor="middle" dy="4">
				{seatsWord}
			</text>
		</svg>

		<!-- Compact half circle for narrow phone viewports (paired with the table directly below) -->
		<svg
			class="hemicycle-svg hemicycle-compact"
			viewBox={layout.compactViewBox}
			role="presentation"
			aria-hidden="true"
			focusable="false"
		>
			<path class="majority-line" d={layout.majorityMarker.path} />
			<text
				class="majority-label majority-label-compact"
				x={layout.majorityMarker.labelX}
				y={layout.majorityMarker.labelY}
				text-anchor={layout.majorityMarker.labelAnchor}
			>
				{majorityBadgeLabel}
			</text>

			{#each layout.groups as grp (grp.groupIndex)}
				<g class={groupColour(grp.groupName)}>
					<path class="group-arc" d={grp.arcPath} />
				</g>
			{/each}

			{#each layout.seats as seat (seat.index)}
				<g class={groupColour(seat.groupName)}>
					{#if seat.shape === "circle"}
						<circle class="seat-mark-fill" cx={seat.x} cy={seat.y} r={seat.markRadius} />
					{:else if seat.shape === "ring"}
						<circle class="seat-mark-ring" cx={seat.x} cy={seat.y} r={seat.markRadius} />
					{:else}
						<path class="seat-mark-fill" d={seat.shapePath} />
					{/if}
				</g>
			{/each}

			<text class="center-total tnum" x={layout.cx} y={layout.cy} text-anchor="middle" dy="-14">
				{layout.total}
			</text>
			<text class="center-caption" x={layout.cx} y={layout.cy} text-anchor="middle" dy="4">
				{seatsWord}
			</text>
		</svg>

		<ul class="hemicycle-compact-legend tnum" data-hemicycle-compact-legend>
			{#each seatRows as row (row.name)}
				<li class="compact-legend-item">
					<GroupShapeSwatch shape={row.shape} colourClass={row.colourClass} />
					<span lang={dataLang}>{row.name}</span>
					<strong>{row.seats}</strong>
				</li>
			{/each}
		</ul>
	</div>

	<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
	<!-- biome-ignore lint/a11y/noNoninteractiveTabindex: keyboard-scrollable table region (WCAG 2.1.1) -->
	<section class="table-wrap" tabindex="0" aria-label={heading}>
		<table class="seats-table tnum" data-council-seats-table>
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
				{#each seatRows as row (row.name)}
					<tr data-council-seat-row={row.name}>
						<th scope="row" class="cell-group">
							<GroupShapeSwatch shape={row.shape} colourClass={row.colourClass} />
							<span lang={dataLang}>{row.name}</span>
						</th>
						<td class="cell-num cell-seats">{row.seats}</td>
						{#if hasDirectSeats}
							<td class="cell-num">
								{#if row.directSeats !== null}
									{row.directSeats}
								{:else}
									<span aria-hidden="true">–</span>
									<span class="sr-only">{notReportedLabel}</span>
								{/if}
							</td>
						{/if}
					</tr>
				{/each}
			</tbody>
		</table>
	</section>

	<p class="csv-bar">
		<a class="text-link" href={csvHref} download={csvFileName} data-csv-download>{csvLabel}</a>
		<span class="csv-meta">{csvMeta}</span>
	</p>
</div>

<style>
.hemicycle-block {
	display: grid;
	gap: 1rem;
	min-width: 0;
}

.hemicycle-block > * {
	min-width: 0;
}

.hemicycle-head {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	justify-content: space-between;
	gap: 0.25rem 0.75rem;
}

.hemicycle-meta {
	margin: 0;
	font-size: 0.9rem;
	font-weight: 560;
	color: var(--muted);
}

.hemicycle-figure {
	display: grid;
	place-items: center;
	padding: 0.75rem 0.5rem 0.25rem;
	border: 1px solid var(--arbo-border);
	border-radius: var(--radius);
	background: var(--surface);
}

.hemicycle-svg {
	display: block;
	width: 100%;
	height: auto;
}

.hemicycle-wide {
	max-width: 45rem;
}

.hemicycle-compact {
	display: none;
	max-width: 24rem;
}

.hemicycle-figure.use-compact-legend .hemicycle-wide {
	display: none;
}

.hemicycle-figure.use-compact-legend .hemicycle-compact {
	display: block;
	max-width: 28rem;
}

.hemicycle-figure.use-compact-legend .hemicycle-compact-legend {
	display: flex;
}

.hemicycle-compact-legend {
	display: none;
	flex-wrap: wrap;
	justify-content: center;
	gap: 0.35rem 0.7rem;
	margin: 0.35rem 0 0.45rem;
	padding: 0 0.25rem;
	list-style: none;
	font-size: 0.8rem;
	color: var(--ink);
}

.compact-legend-item {
	display: inline-flex;
	align-items: center;
	gap: 0.35rem;
}

.majority-line {
	fill: none;
	stroke: var(--ink);
	stroke-width: 1.5;
	stroke-dasharray: 4 3;
	opacity: 0.72;
}

.majority-label {
	fill: var(--ink);
	font-size: 13px;
	font-weight: 620;
	font-family: var(--body);
}

.majority-label-compact {
	font-size: 14px;
}

.group-arc {
	fill: none;
	stroke: var(--wa-party-color);
	stroke-width: 3.2;
	stroke-linecap: round;
}

.group-leader {
	fill: none;
	stroke: var(--arbo-border-strong);
	stroke-width: 1.1;
}

.group-label {
	fill: var(--ink);
	font-size: 13px;
	font-weight: 580;
	font-family: var(--body);
}

.seat-mark-fill {
	fill: var(--wa-party-color);
	stroke: var(--surface);
	stroke-width: 1.5;
}

.seat-mark-ring {
	fill: var(--surface);
	stroke: var(--wa-party-color);
	stroke-width: 3;
}

.center-total {
	fill: var(--ink);
	font-size: 28px;
	font-weight: 680;
	font-family: var(--body);
}

.center-caption {
	fill: var(--muted);
	font-size: 13px;
	font-weight: 540;
	font-family: var(--body);
}

.table-wrap {
	position: relative;
	min-width: 0;
	max-width: 100%;
	border: 1px solid var(--arbo-border);
	border-radius: var(--radius);
	background: var(--surface);
	overflow-x: auto;
}

.seats-table {
	border-collapse: collapse;
	width: 100%;
	font-size: 0.9rem;
}

.seats-table th,
.seats-table td {
	padding: 0.55rem 0.75rem;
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
	gap: 0.55rem;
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
	font-size: 0.9rem;
}

.csv-meta {
	font-size: 0.82rem;
	color: var(--muted);
}

@media (max-width: 43.99rem) {
	.hemicycle-wide {
		display: none;
	}

	.hemicycle-compact {
		display: block;
	}

	.hemicycle-compact-legend {
		display: flex;
	}

	.seats-table {
		font-size: 0.84rem;
	}

	.seats-table th,
	.seats-table td {
		padding: 0.45rem 0.5rem;
	}

	.seats-table thead th.col-num {
		white-space: normal;
	}
}

@media (max-width: 21.5rem) {
	.hemicycle-figure {
		display: none;
	}
}

@media print {
	.hemicycle-figure {
		display: block;
		break-inside: avoid;
		page-break-inside: avoid;
	}

	.hemicycle-svg {
		margin-inline: auto;
	}
}

@media (forced-colors: active) {
	.majority-line,
	.group-leader,
	.group-arc {
		stroke: CanvasText;
		opacity: 1;
	}

	.seat-mark-fill {
		fill: CanvasText;
		stroke: Canvas;
	}

	.seat-mark-ring {
		fill: Canvas;
		stroke: CanvasText;
	}

	.majority-label,
	.group-label,
	.center-total,
	.center-caption {
		fill: CanvasText;
	}
}
</style>
