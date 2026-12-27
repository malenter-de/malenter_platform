<script lang="ts">
// Renders a pre-annotated TermTextSegment sequence inside Svelte components
// (ResultBars, LineChart, PlacesTable, SeatsSummary) using the exact same
// zero-JS native Popover API + fallback-link markup as Term.astro.

import type { TermTextSegment } from "../lib/terms.ts";

interface Props {
	segments: readonly TermTextSegment[];
}

const { segments }: Props = $props();
</script>

{#snippet renderTerm(seg: Extract<TermTextSegment, { kind: "term" }>)}
	{@const d = seg.term}
	<span class="wa-term" data-term={d.termId}
		><button
			type="button"
			class="wa-term-btn"
			popovertarget={d.id}
			data-term-trigger={d.termId}
			lang={d.lang}
			style={`anchor-name: --${d.id}`}
		>
			{d.label}
		</button><a
			class="wa-term-link"
			href={d.href}
			aria-label={d.fallbackAriaLabel}
			data-term-fallback={d.termId}
			lang={d.lang}
			>{d.label}</a
		><span
			class="wa-term-pop arbo-surface"
			popover="auto"
			id={d.id}
			data-term-popover={d.termId}
			style={`position-anchor: --${d.id}`}
			><strong class="wa-term-pop-title">{d.term}</strong><em class="wa-term-pop-def">{d.definition}</em
			><a class="wa-term-pop-more" href={d.href} aria-label={d.linkAriaLabel} data-term-glossary-link
				>{d.linkLabel}</a
			></span
		></span
	>
{/snippet}

{#each segments as seg, idx (idx)}
	{#if seg.kind === "text"}
		{seg.value}
	{:else if seg.nbspPrefix || seg.nbspSuffix}
		<span class="wa-term-keep">{seg.nbspPrefix ?? ""}{@render renderTerm(seg)}{seg.nbspSuffix ?? ""}</span>
	{:else}
		{@render renderTerm(seg)}
	{/if}
{/each}
