<script lang="ts">
// Neutral pattern-differentiated bars for direct votes (referendums).
// Never uses party colours, green, or red: options are told apart strictly by
// words and visual pattern (solid, diagonal hatch, vertical stripes, horizontal
// stripes). A share never stands without its vote count. Zero arithmetic.

import type { DirectVoteOptionBarItem } from "../lib/direct-votes-models.ts";

interface Props {
	options: readonly DirectVoteOptionBarItem[];
}

const { options }: Props = $props();
</script>

<ol class="dv-bars" data-direct-vote-bars>
	{#each options as opt (opt.name)}
		<li class="dv-bar-row" data-dv-pattern={opt.pattern}>
			<div class="dv-bar-head">
				<span class="dv-option-name">
					<span class={`dv-swatch dv-pattern-${opt.pattern}`} aria-hidden="true"></span>
					<span>{opt.name}</span>
				</span>
				<span class="dv-bar-figures tnum">
					<strong class="dv-share">{opt.shareText}</strong>
					<span aria-hidden="true">·</span>
					<span class="dv-votes">{opt.votesText}</span>
					{#if opt.ofEntitledText}
						<span class="dv-entitled">({opt.ofEntitledText})</span>
					{/if}
				</span>
			</div>
			<div class="dv-bar-track" aria-hidden="true">
				{#if opt.sharePercent !== null}
					<span class={`dv-bar-fill dv-pattern-${opt.pattern}`} style={`width: ${opt.sharePercent}%`}></span>
				{/if}
			</div>
		</li>
	{/each}
</ol>

<style>
.dv-bars {
	margin: 0;
	padding: 0;
	list-style: none;
	display: grid;
	gap: 0.75rem;
}

.dv-bar-row {
	display: grid;
	gap: 0.3rem;
}

.dv-bar-head {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	justify-content: space-between;
	gap: 0.25rem 0.75rem;
}

.dv-option-name {
	display: inline-flex;
	align-items: center;
	gap: 0.45rem;
	font-weight: 600;
	font-size: 0.94rem;
	color: var(--ink);
}

.dv-swatch {
	flex: none;
	width: 0.9rem;
	height: 0.9rem;
	border-radius: 3px;
	border: 1.5px solid var(--wa-dv-bar);
	-webkit-print-color-adjust: exact;
	print-color-adjust: exact;
}

.dv-bar-figures {
	display: inline-flex;
	flex-wrap: wrap;
	align-items: baseline;
	gap: 0.3rem;
	font-size: 0.88rem;
	color: var(--muted);
}

.dv-share {
	color: var(--ink);
	font-weight: 660;
}

.dv-votes {
	color: var(--ink);
}

.dv-entitled {
	font-size: 0.82rem;
	color: var(--muted);
}

.dv-bar-track {
	height: 0.78rem;
	width: 100%;
	border-radius: 4px;
	background: var(--surface-2);
	border: 1px solid var(--arbo-hairline-strong);
	overflow: hidden;
}

.dv-bar-fill {
	display: block;
	height: 100%;
	min-width: 2px;
	border-right: 1.5px solid var(--wa-dv-bar);
	-webkit-print-color-adjust: exact;
	print-color-adjust: exact;
}

/* Four strictly neutral (achromatic slate) patterns: no party colour, no green, no red. */
.dv-pattern-0 {
	background: var(--wa-dv-bar);
}

.dv-pattern-1 {
	background-color: var(--wa-dv-bar-stripe);
	background-image: repeating-linear-gradient(-45deg, var(--wa-dv-bar) 0 3px, transparent 3px 7px);
}

.dv-pattern-2 {
	background-color: var(--wa-dv-bar-stripe);
	background-image: repeating-linear-gradient(90deg, var(--wa-dv-bar) 0 2.5px, transparent 2.5px 6.5px);
}

.dv-pattern-3 {
	background-color: var(--wa-dv-bar-stripe);
	background-image: repeating-linear-gradient(0deg, var(--wa-dv-bar) 0 2.5px, transparent 2.5px 6px);
}

@media (forced-colors: active) {
	.dv-swatch,
	.dv-bar-fill {
		forced-color-adjust: none;
		border-color: CanvasText;
	}

	.dv-pattern-0 {
		background: CanvasText;
	}

	.dv-pattern-1 {
		background-color: Canvas;
		background-image: repeating-linear-gradient(-45deg, CanvasText 0 3px, Canvas 3px 7px);
	}

	.dv-pattern-2 {
		background-color: Canvas;
		background-image: repeating-linear-gradient(90deg, CanvasText 0 2.5px, Canvas 2.5px 6.5px);
	}

	.dv-pattern-3 {
		background-color: Canvas;
		background-image: repeating-linear-gradient(0deg, CanvasText 0 2.5px, Canvas 2.5px 6px);
	}
}
</style>
