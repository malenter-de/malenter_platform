<script lang="ts">
// Small decorative SVG swatch pairing a series' or seat group's non-colour
// MarkerShape with its party colour token, ensuring two neutral (grey) groups
// are always told apart by shape as well as text across panels, focus chips,
// line charts, the council half circle, seat strips, and election seat bars.

import type { MarkerShape } from "../lib/chart-types.ts";

interface Props {
	shape: MarkerShape;
	colourClass: string;
	size?: number;
	inverted?: boolean;
}

const { shape, colourClass, size = 12, inverted = false }: Props = $props();
const hollow = $derived(shape.startsWith("hollow-"));
</script>

<svg
	class={`party-shape-mark ${colourClass}`}
	class:is-inverted={inverted}
	data-marker-shape={shape}
	viewBox="0 0 14 14"
	width={size}
	height={size}
	aria-hidden="true"
	focusable="false"
>
	{#if shape === "square" || shape === "hollow-square"}
		<rect x="2.2" y="2.2" width="9.6" height="9.6" rx="1.2" class="psm-mark" class:is-hollow={hollow} />
	{:else if shape === "diamond" || shape === "hollow-diamond"}
		<polygon points="7,1.2 12.8,7 7,12.8 1.2,7" class="psm-mark" class:is-hollow={hollow} />
	{:else if shape === "triangle-up" || shape === "hollow-triangle-up"}
		<polygon points="7,1.5 12.8,12.2 1.2,12.2" class="psm-mark" class:is-hollow={hollow} />
	{:else if shape === "triangle-down" || shape === "hollow-triangle-down"}
		<polygon points="1.2,1.8 12.8,1.8 7,12.5" class="psm-mark" class:is-hollow={hollow} />
	{:else}
		<circle cx="7" cy="7" r="4.9" class="psm-mark" class:is-hollow={hollow} />
	{/if}
</svg>

<style>
.party-shape-mark {
	flex: none;
	display: inline-block;
	vertical-align: middle;
	overflow: visible;
}

.psm-mark {
	fill: var(--wa-party-color);
	stroke: none;
}

.psm-mark.is-hollow {
	fill: var(--surface);
	stroke: var(--wa-party-color);
	stroke-width: 2.3;
}

.party-shape-mark.is-inverted .psm-mark {
	fill: var(--surface);
	stroke: none;
}

.party-shape-mark.is-inverted .psm-mark.is-hollow {
	fill: none;
	stroke: var(--surface);
	stroke-width: 2.3;
}

@media (forced-colors: active) {
	.psm-mark {
		fill: CanvasText;
		forced-color-adjust: none;
	}

	.psm-mark.is-hollow {
		fill: Canvas;
		stroke: CanvasText;
	}

	.party-shape-mark.is-inverted .psm-mark {
		fill: Canvas;
	}

	.party-shape-mark.is-inverted .psm-mark.is-hollow {
		fill: none;
		stroke: Canvas;
	}
}
</style>
