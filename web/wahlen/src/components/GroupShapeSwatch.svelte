<script lang="ts">
// Small decorative SVG swatch pairing a group's non-colour geometric shape with
// its party colour token, matching the seat marks in CouncilHemicycle.svelte.

import type { GroupShape } from "../lib/hemicycle-geometry.ts";

interface Props {
	shape: GroupShape;
	colourClass: string;
}

const { shape, colourClass }: Props = $props();
</script>

<svg
	class={`group-swatch ${colourClass}`}
	viewBox="0 0 16 16"
	width="14"
	height="14"
	aria-hidden="true"
	focusable="false"
>
	{#if shape === "circle"}
		<circle cx="8" cy="8" r="6" class="swatch-fill" />
	{:else if shape === "ring"}
		<circle cx="8" cy="8" r="4.8" class="swatch-ring" />
	{:else if shape === "square"}
		<rect x="2.5" y="2.5" width="11" height="11" rx="1.5" class="swatch-fill" />
	{:else if shape === "diamond"}
		<polygon points="8,1.5 14.5,8 8,14.5 1.5,8" class="swatch-fill" />
	{:else if shape === "triangle"}
		<polygon points="8,1.5 14.5,13.5 1.5,13.5" class="swatch-fill" />
	{:else if shape === "triangle-down"}
		<polygon points="1.5,2.5 14.5,2.5 8,14.5" class="swatch-fill" />
	{:else if shape === "hexagon"}
		<polygon points="8,1.5 13.6,4.75 13.6,11.25 8,14.5 2.4,11.25 2.4,4.75" class="swatch-fill" />
	{:else}
		<path d="M5.5 1.5 H10.5 V5.5 H14.5 V10.5 H10.5 V14.5 H5.5 V10.5 H1.5 V5.5 H5.5 Z" class="swatch-fill" />
	{/if}
</svg>

<style>
.group-swatch {
	flex: none;
	display: inline-block;
	vertical-align: middle;
}

.swatch-fill {
	fill: var(--wa-party-color);
}

.swatch-ring {
	fill: var(--surface);
	stroke: var(--wa-party-color);
	stroke-width: 2.6;
}

@media (forced-colors: active) {
	.swatch-fill {
		fill: CanvasText;
	}

	.swatch-ring {
		fill: Canvas;
		stroke: CanvasText;
	}
}
</style>
