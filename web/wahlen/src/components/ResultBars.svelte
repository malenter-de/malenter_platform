<script lang="ts">
// Ranked horizontal bars for one election contest.
// Rendered statically at build time, zero arithmetic: bar widths take
// sharePercent (0..100) straight from the API, colour never carries meaning
// alone, no heavy border frames the empty track, share stands as the largest
// figure, and folded options open via native <details> without JavaScript.

import type { BarItem } from "../lib/view-models.ts";

interface Props {
	items: readonly BarItem[];
	otherToggleLabel: string;
	otherAriaLabel: string;
	dataLang?: string;
}

const { items, otherToggleLabel, otherAriaLabel, dataLang }: Props = $props();

const visibleItems = $derived(items.filter((item) => !item.folded));
const foldedItems = $derived(items.filter((item) => item.folded));
</script>

{#snippet renderBarRow(item: BarItem, isFolded: boolean)}
	<li class={`bar-row ${item.colourClass}`} data-bar-row data-folded-row={isFolded ? "" : undefined}>
		<div class="bar-head">
			<span class="bar-label">
				<span class={`bar-mark ${item.colourClass}`} aria-hidden="true"></span>
				<span class="bar-name" lang={dataLang} title={item.fullName !== item.shortName ? item.fullName : undefined}>
					{item.shortName}
				</span>
			</span>
			<span class="bar-figures tnum">
				<span class="bar-share">{item.shareText}</span>
				<span class="bar-votes">{item.votesUnit ? `${item.votesText} ${item.votesUnit}` : item.votesText}</span>
			</span>
		</div>
		<div class="bar-track-wrap" aria-hidden="true">
			<svg class="bar-svg" viewBox="0 0 100 10" preserveAspectRatio="none" aria-hidden="true" focusable="false">
				{#if item.sharePercent !== null && item.sharePercent > 0}
					<rect class={`bar-fill ${item.colourClass}`} x="0" y="0" width={item.sharePercent} height="10" />
				{/if}
			</svg>
		</div>
	</li>
{/snippet}

<div class="result-bars" data-result-bars>
	<ul class="bar-list">
		{#each visibleItems as item (item.id)}
			{@render renderBarRow(item, false)}
		{/each}
	</ul>

	{#if foldedItems.length > 0}
		<details class="folded-box" data-folded-options>
			<summary class="folded-summary">
				<span class="folded-swatch" aria-hidden="true"></span>
				<span>{otherToggleLabel}</span>
			</summary>
			<ul class="bar-list bar-list-folded" aria-label={otherAriaLabel}>
				{#each foldedItems as item (item.id)}
					{@render renderBarRow(item, true)}
				{/each}
			</ul>
		</details>
	{/if}
</div>

<style>
.result-bars {
	display: grid;
	gap: 0.65rem;
}

.bar-list {
	margin: 0;
	padding: 0;
	list-style: none;
	display: grid;
}

.bar-row {
	display: grid;
	gap: 0.28rem;
	padding-block: 0.45rem;
	border-bottom: 1px solid var(--arbo-hairline);
}

.bar-row:first-child {
	padding-top: 0.1rem;
}

.bar-row:last-child {
	border-bottom: 0;
	padding-bottom: 0.15rem;
}

.bar-head {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	justify-content: space-between;
	gap: 0.12rem 0.65rem;
}

.bar-label {
	display: inline-flex;
	align-items: center;
	gap: 0.45rem;
	min-width: 0;
}

.bar-mark {
	flex: none;
	width: 0.72rem;
	height: 0.72rem;
	border-radius: 3px;
	background: var(--wa-party-color);
}

.bar-name {
	font-size: 0.94rem;
	font-weight: 600;
	line-height: 1.25;
	color: var(--ink);
	overflow-wrap: break-word;
}

.bar-figures {
	display: inline-flex;
	flex-wrap: wrap;
	align-items: baseline;
	gap: 0.12rem 0.55rem;
	justify-content: flex-end;
}

.bar-share {
	font-size: 1.18rem;
	font-weight: 700;
	line-height: 1.15;
	color: var(--ink);
}

.bar-votes {
	font-size: 0.82rem;
	font-weight: 450;
	color: var(--muted);
}

.bar-track-wrap {
	width: 100%;
	block-size: 0.6rem;
	border: 0;
	border-radius: 4px;
	background: oklch(from var(--ink) l c h / 0.065);
	overflow: hidden;
}

.bar-svg {
	display: block;
	inline-size: 100%;
	block-size: 100%;
}

.bar-fill {
	fill: var(--wa-party-color);
}

@media (max-width: 30rem) {
	.bar-row {
		gap: 0.2rem;
		padding-block: 0.34rem;
	}

	.bar-share {
		font-size: 1.12rem;
	}

	.bar-name {
		font-size: 0.9rem;
	}

	.bar-votes {
		font-size: 0.8rem;
	}

	.bar-track-wrap {
		block-size: 0.5rem;
	}
}

.folded-box {
	border: 1px solid var(--arbo-hairline-strong);
	border-radius: var(--radius);
	background: var(--surface-2);
	padding: 0.2rem 0.8rem;
}

.folded-summary {
	display: flex;
	align-items: center;
	gap: 0.5rem;
	min-height: var(--arbo-target);
	cursor: pointer;
	font-size: 0.9rem;
	font-weight: 600;
	color: var(--blue);
	list-style: none;
}

.folded-summary::-webkit-details-marker {
	display: none;
}

.folded-summary::after {
	content: "";
	margin-inline-start: auto;
	width: 0.45em;
	height: 0.45em;
	border-right: 1.8px solid currentColor;
	border-bottom: 1.8px solid currentColor;
	transform: translateY(-0.12em) rotate(45deg);
	transition: transform 140ms ease;
	flex: none;
}

.folded-box[open] > .folded-summary::after {
	transform: translateY(0.12em) rotate(-135deg);
}

.folded-swatch {
	flex: none;
	width: 0.72rem;
	height: 0.72rem;
	border-radius: 3px;
	background: var(--wa-party-neutral);
	background-image: repeating-linear-gradient(-45deg, var(--arbo-bg) 0 1.5px, transparent 1.5px 4px);
	box-shadow: inset 0 0 0 1px var(--wa-party-neutral);
}

.bar-list-folded {
	border-top: 1px solid var(--arbo-hairline);
}

@media (forced-colors: active) {
	.bar-track-wrap {
		border: 1px solid CanvasText;
	}
}
</style>
