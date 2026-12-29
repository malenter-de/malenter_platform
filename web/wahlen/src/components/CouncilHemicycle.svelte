<script lang="ts">
// Half-circle seat diagram for the council page and the Start page council card.
// Uses each party's deterministic MarkerShape from trend-marker-shapes.ts,
// marks the exact majority from the read API, and pairs with an inline legend
// and neutral ordering note. Performs zero arithmetic: every coordinate comes
// from hemicycle-geometry.ts.

import type { CouncilSeatRow } from "../lib/council-models.ts";
import type { HemicycleLayout } from "../lib/hemicycle-geometry.ts";
import PartyShapeMark from "./PartyShapeMark.svelte";

interface Props {
	layout: HemicycleLayout;
	seatRows: readonly CouncilSeatRow[];
	seatsWord: string;
	majorityBadgeLabel: string;
	orderNote?: string | null;
	dataLang?: string;
	maxLegendRows?: number;
	moreGroupsLabel?: string;
}

const {
	layout,
	seatRows,
	seatsWord,
	majorityBadgeLabel,
	orderNote = null,
	dataLang,
	maxLegendRows,
	moreGroupsLabel,
}: Props = $props();

const colourByGroup = $derived(new Map(seatRows.map((row) => [row.name, row.colourClass])));
const shownRows = $derived(maxLegendRows !== undefined ? seatRows.slice(0, maxLegendRows) : seatRows);
const hasMoreGroups = $derived(maxLegendRows !== undefined && seatRows.length > maxLegendRows);

function groupColour(name: string): string {
	return colourByGroup.get(name) ?? "party-neutral";
}
</script>

<div class="hemicycle-figure" data-hemicycle-figure>
	<svg class="hemicycle-svg" viewBox={layout.viewBox} role="presentation" aria-hidden="true" focusable="false">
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
			</g>
		{/each}

		{#each layout.seats as seat (seat.index)}
			<g class={groupColour(seat.groupName)} data-seat-mark={seat.shape}>
				{#if seat.shape === "circle" || seat.shape === "hollow-circle"}
					<circle
						class={seat.isHollow ? "seat-mark-hollow" : "seat-mark-fill"}
						cx={seat.x}
						cy={seat.y}
						r={seat.markRadius}
					/>
				{:else}
					<path class={seat.isHollow ? "seat-mark-hollow" : "seat-mark-fill"} d={seat.shapePath} />
				{/if}
			</g>
		{/each}

		<text class="center-total tnum" x={layout.cx} y={layout.cy} text-anchor="middle" dy="-14">
			{layout.total}
		</text>
		<text class="center-caption" x={layout.cx} y={layout.cy} text-anchor="middle" dy="5">
			{seatsWord}
		</text>
	</svg>

	<ul class="hemicycle-legend tnum" data-hemicycle-legend>
		{#each shownRows as row (row.name)}
			<li class="hemicycle-legend-item">
				<PartyShapeMark shape={row.shape} colourClass={row.colourClass} size={13} />
				<span class="legend-name" lang={dataLang}>{row.name}</span>
				<strong>{row.seats}</strong>
			</li>
		{/each}
		{#if hasMoreGroups && moreGroupsLabel}
			<li class="hemicycle-legend-more">{moreGroupsLabel}</li>
		{/if}
	</ul>

	{#if orderNote}
		<p class="hemicycle-note">{orderNote}</p>
	{/if}
</div>

<style>
.hemicycle-figure {
	display: grid;
	justify-items: center;
	gap: 0.35rem;
	min-width: 0;
}

.hemicycle-svg {
	display: block;
	width: 100%;
	max-width: 19.5rem;
	height: auto;
	overflow: visible;
}

@media (min-width: 48rem) {
	.hemicycle-svg {
		max-width: 22.5rem;
	}
}

.majority-line {
	fill: none;
	stroke: var(--ink);
	stroke-width: 1.75;
	stroke-dasharray: 4 3;
	opacity: 0.82;
}

.majority-label {
	fill: var(--ink);
	font-size: 17px;
	font-weight: 620;
	font-family: var(--body);
}

.group-arc {
	fill: none;
	stroke: var(--wa-party-color);
	stroke-width: 3;
	stroke-linecap: round;
}

.seat-mark-fill {
	fill: var(--wa-party-color);
	stroke: var(--surface);
	stroke-width: 1.4;
}

.seat-mark-hollow {
	fill: var(--surface);
	stroke: var(--wa-party-color);
	stroke-width: 2.75;
}

.center-total {
	fill: var(--ink);
	font-size: 30px;
	font-weight: 700;
	font-family: var(--body);
}

.center-caption {
	fill: var(--muted);
	font-size: 17px;
	font-weight: 540;
	font-family: var(--body);
}

.hemicycle-legend {
	display: flex;
	flex-wrap: wrap;
	justify-content: center;
	gap: 0.3rem 0.8rem;
	margin: 0;
	padding: 0;
	list-style: none;
	font-size: 0.86rem;
	color: var(--ink);
}

.hemicycle-legend-item {
	display: inline-flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 0.32rem;
	max-width: 100%;
	min-width: 0;
}

.legend-name {
	overflow-wrap: break-word;
	min-width: 0;
}

.hemicycle-legend-more {
	color: var(--muted);
}

.hemicycle-note {
	margin: 0;
	font-size: 0.8rem;
	color: var(--muted);
	text-align: center;
	max-width: 48ch;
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
	.group-arc {
		stroke: CanvasText;
		opacity: 1;
	}

	.seat-mark-fill {
		fill: CanvasText;
		stroke: Canvas;
		forced-color-adjust: none;
	}

	.seat-mark-hollow {
		fill: Canvas;
		stroke: CanvasText;
		forced-color-adjust: none;
	}

	.majority-label,
	.center-total,
	.center-caption {
		fill: CanvasText;
	}
}
</style>
