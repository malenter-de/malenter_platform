<script lang="ts">
// Single row of a ranked budget list (concept rule 3): label (link when given an address),
// short euro amount with the exact euro amount as accessible text, share in percent, and
// a build-time SVG bar proportional to the share. Uses only arbo_design custom properties.
import { scaleLinear } from "d3-scale";
import { formatEuroExact, formatEuroShort, formatShare } from "../lib/format.ts";

interface Props {
	label: string;
	amount: number;
	/** Fraction of the whole in [0, 1], e.g. 0.5 for 50 %. */
	share: number;
	/** Optional target URL; when present the label renders as a link. */
	href?: string;
}

const { label, amount, share, href }: Props = $props();

const widthScale = scaleLinear().domain([0, 1]).range([0, 100]).clamp(true);

const shortAmount = $derived(formatEuroShort(amount));
const exactAmount = $derived(formatEuroExact(amount));
const shareText = $derived(formatShare(share));
const barWidth = $derived(Math.round(widthScale(share) * 100) / 100);
</script>

<div class="bar-row" data-bar-row>
	<div class="bar-head">
		<div class="bar-label">
			{#if href}
				<a class="bar-link" {href}>{label}</a>
			{:else}
				<span class="bar-name">{label}</span>
			{/if}
		</div>
		<div class="bar-values tnum">
			<span class="bar-amount" title={exactAmount}>
				<span aria-hidden="true">{shortAmount}</span>
				<span class="sr-only">{exactAmount}</span>
			</span>
			<span class="bar-share">{shareText}</span>
		</div>
	</div>
	<div class="bar-track-wrap">
		<svg class="bar-svg" viewBox="0 0 100 10" preserveAspectRatio="none" aria-hidden="true" focusable="false">
			<rect class="bar-track" x="0" y="0" width="100" height="10" />
			{#if barWidth > 0}
				<rect class="bar-fill" x="0" y="0" width={barWidth} height="10" />
			{/if}
		</svg>
	</div>
</div>

<style>
.bar-row {
	display: grid;
	gap: 0.45rem;
	padding-block: 0.85rem;
	border-bottom: 1px solid var(--arbo-hairline);
}

.bar-head {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	justify-content: space-between;
	gap: 0.35rem 1rem;
}

.bar-label {
	min-width: 0;
	flex: 1 1 12rem;
}

.bar-link {
	display: inline-flex;
	align-items: center;
	min-height: var(--arbo-target);
	color: var(--blue);
	font-weight: 560;
	text-decoration: underline;
	text-underline-offset: 0.2em;
}

.bar-link:hover {
	color: var(--blue-hover);
}

.bar-name {
	color: var(--ink);
	font-weight: 560;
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

.bar-share {
	color: var(--muted);
	font-size: 0.92rem;
	min-width: 3.6rem;
	text-align: right;
}

.bar-track-wrap {
	width: 100%;
	height: 0.625rem;
	border-radius: 999px;
	overflow: hidden;
	background: var(--surface-2);
}

.bar-svg {
	display: block;
	width: 100%;
	height: 100%;
}

.bar-track {
	fill: var(--surface-2);
}

.bar-fill {
	fill: var(--arbo-chart-1);
}
</style>
