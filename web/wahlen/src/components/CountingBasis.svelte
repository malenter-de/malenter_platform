<script lang="ts">
// Unified counting-basis line placed directly above every result picture and
// places strip (Concept 3.8 & 3.9). Native <details> works without JavaScript
// and opens automatically in print via global.css.

import type { CountingBasisModel } from "../lib/counting-basis.ts";
import TermText from "./TermText.svelte";

interface Props {
	model: CountingBasisModel;
}

const { model }: Props = $props();
</script>

<details class="wa-basis" data-counting-basis={model.kind} data-raw-basis={model.basis}>
	<summary class="wa-basis-summary">
		<span>{model.prefix} <strong>{model.shortLabel}</strong></span>
		<span class="wa-basis-toggle">{model.toggleLabel}</span>
	</summary>
	<div class="wa-basis-body">
		<p>
			{#if model.explanationSegments}
				<TermText segments={model.explanationSegments} />
			{:else}
				{model.explanation}
			{/if}
		</p>
		{#each model.extraNotes as note, idx (idx)}
			<p data-basis-alliance-note>
				{#if note.segments}
					<TermText segments={note.segments} />
				{:else}
					{note.text}
				{/if}
			</p>
		{/each}
	</div>
</details>

<style>
.wa-basis {
	font-size: 0.86rem;
	color: var(--muted);
	line-height: 1.5;
}

.wa-basis-summary {
	display: inline-flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 0.15rem 0.45rem;
	min-height: var(--arbo-target);
	cursor: pointer;
	list-style: none;
}

.wa-basis-summary::-webkit-details-marker {
	display: none;
}

.wa-basis-summary strong {
	color: var(--ink);
	font-weight: 600;
}

.wa-basis-toggle {
	color: var(--blue);
	text-decoration: underline;
	text-underline-offset: 0.2em;
	font-weight: 560;
}

.wa-basis-summary:hover .wa-basis-toggle {
	color: var(--blue-hover);
}

.wa-basis-body {
	display: grid;
	gap: 0.35rem;
	max-width: 64ch;
	padding-block: 0.1rem 0.45rem;
}

.wa-basis-body p {
	margin: 0;
}

@media print {
	.wa-basis-summary {
		min-height: 0;
	}

	.wa-basis-toggle {
		display: none;
	}
}
</style>
