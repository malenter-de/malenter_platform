<script lang="ts">
// Single row of a ranked budget list (concept rule 3): optional colour mark
// matching its ring segment, label (link when given an address), pre-formatted
// short and exact amounts, pre-formatted share, and a build-time SVG bar
// proportional to the numeric share. Imports no catalogue and knows no language.
import { scaleLinear } from "d3-scale";

type ChartSlot = "1" | "2" | "3" | "4" | "5" | "6" | "7" | "8" | "other";

interface Props {
	label: string;
	/** Optional language tag for the label (e.g. "de" for official German names on English pages). */
	labelLang?: string;
	/** Pre-formatted short euro amount shown visually, e.g. "10,0 Mio. €" or "€10.0 million". */
	amountShort: string;
	/** Pre-formatted exact euro amount for screen readers and tooltip. */
	amountExact: string;
	/** Pre-formatted share text, e.g. "50,0 %" or "50.0%". */
	shareLabel: string;
	/** Numeric fraction of the whole in [0, 1], used only to size the SVG bar. */
	share: number;
	/** Optional target URL; when present the label renders as a link. */
	href?: string;
	/** Optional chart colour slot ("1".."8" or "other") matching a ring segment. */
	colorSlot?: ChartSlot;
	/** Optional secondary note below the bar (e.g. share of the whole budget). */
	subLabel?: string;
	/** Whether the node has a reported result-plan figure; when false, no bar is drawn. */
	reported?: boolean;
}

const {
	label,
	labelLang,
	amountShort,
	amountExact,
	shareLabel,
	share,
	href,
	colorSlot,
	subLabel,
	reported = true,
}: Props = $props();

const widthScale = scaleLinear().domain([0, 1]).range([0, 100]).clamp(true);
const barWidth = $derived(Math.round(widthScale(share) * 100) / 100);
const slotClass = $derived(colorSlot ? `slot-${colorSlot}` : "slot-1");
</script>

<div class={`bar-row ${slotClass}`} data-bar-row data-slot={colorSlot}>
	<div class="bar-head">
		<div class="bar-label">
			{#if colorSlot}
				<span class="bar-mark" aria-hidden="true"></span>
			{/if}
			{#if href}
				<a class="bar-link" {href} lang={labelLang}>{label}</a>
			{:else}
				<span class="bar-name" lang={labelLang}>{label}</span>
			{/if}
		</div>
		<div class="bar-values tnum">
			{#if reported}
				<span class="bar-amount" title={amountExact}>
					<span aria-hidden="true">{amountShort}</span>
					<span class="sr-only">{amountExact}</span>
				</span>
				<span class="bar-share">{shareLabel}</span>
			{:else}
				<span class="bar-amount bar-amount-missing">{amountShort}</span>
			{/if}
		</div>
	</div>
	{#if reported}
		<div class="bar-track-wrap">
			<svg class="bar-svg" viewBox="0 0 100 10" preserveAspectRatio="none" aria-hidden="true" focusable="false">
				<rect class="bar-track" x="0" y="0" width="100" height="10" />
				{#if barWidth > 0}
					<rect class="bar-fill" x="0" y="0" width={barWidth} height="10" />
				{/if}
			</svg>
		</div>
	{/if}
	{#if subLabel}
		<p class="bar-sub tnum">{subLabel}</p>
	{/if}
</div>

<style>
.bar-row {
	display: grid;
	gap: 0.4rem;
	padding-block: 0.75rem;
	padding-inline: 0.35rem;
	border-bottom: 1px solid var(--arbo-hairline);
}

.bar-head {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	justify-content: space-between;
	gap: 0.35rem 1rem;
}

.bar-label {
	min-width: 0;
	flex: 1 1 12rem;
	display: flex;
	align-items: center;
	gap: 0.6rem;
}

.bar-mark {
	flex: none;
	width: 0.85rem;
	height: 0.85rem;
	border-radius: 3px;
	background: var(--arbo-chart-1);
}

.bar-link {
	display: inline-flex;
	align-items: center;
	min-height: var(--arbo-target);
	color: var(--blue);
	font-weight: 560;
	text-decoration: underline;
	text-underline-offset: 0.2em;
	overflow-wrap: anywhere;
}

.bar-link:hover {
	color: var(--blue-hover);
}

.bar-name {
	color: var(--ink);
	font-weight: 560;
	overflow-wrap: anywhere;
}

.bar-values {
	display: inline-flex;
	align-items: baseline;
	gap: 0.85rem;
	margin-inline-start: auto;
	white-space: nowrap;
}

.bar-amount {
	color: var(--ink);
	font-weight: 600;
}

.bar-amount-missing {
	color: var(--muted);
	font-weight: 500;
	font-style: italic;
}

.bar-share {
	color: var(--muted);
	font-size: 0.92rem;
	min-width: 3.6rem;
	text-align: right;
}

.bar-track-wrap {
	width: 100%;
	height: 0.65rem;
	border-radius: 999px;
	overflow: hidden;
	background: var(--surface);
	border: 1px solid var(--arbo-cat-slate);
}

.bar-svg {
	display: block;
	width: 100%;
	height: 100%;
}

.bar-track {
	fill: var(--surface);
}

.bar-fill {
	fill: var(--arbo-chart-1);
}

.slot-1 .bar-mark {
	background: var(--arbo-chart-1);
}
.slot-1 .bar-fill {
	fill: var(--arbo-chart-1);
}
.slot-2 .bar-mark {
	background: var(--arbo-chart-2);
}
.slot-2 .bar-fill {
	fill: var(--arbo-chart-2);
}
.slot-3 .bar-mark {
	background: var(--arbo-chart-3);
}
.slot-3 .bar-fill {
	fill: var(--arbo-chart-3);
}
.slot-4 .bar-mark {
	background: var(--arbo-chart-4);
}
.slot-4 .bar-fill {
	fill: var(--arbo-chart-4);
}
.slot-5 .bar-mark {
	background: var(--arbo-chart-5);
}
.slot-5 .bar-fill {
	fill: var(--arbo-chart-5);
}
.slot-6 .bar-mark {
	background: var(--arbo-chart-6);
}
.slot-6 .bar-fill {
	fill: var(--arbo-chart-6);
}
.slot-7 .bar-mark {
	background: var(--arbo-chart-7);
}
.slot-7 .bar-fill {
	fill: var(--arbo-chart-7);
}
.slot-8 .bar-mark {
	background: var(--arbo-chart-8);
}
.slot-8 .bar-fill {
	fill: var(--arbo-chart-8);
}
.slot-other .bar-mark {
	background: var(--arbo-chart-other);
}
.slot-other .bar-fill {
	fill: var(--arbo-chart-other);
}

.bar-sub {
	margin: 0;
	font-size: 0.84rem;
	color: var(--muted);
}
</style>
