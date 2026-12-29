<script lang="ts">
// Renders a structured finding sentence built by finding-sentences.ts with
// semantic <strong> highlights and optional inline glossary Term popovers.

import type { SentenceModel } from "../lib/finding-sentences.ts";
import TermText from "./TermText.svelte";

interface Props {
	sentence: SentenceModel;
}

const { sentence }: Props = $props();
</script>

{#each sentence.runs as run, idx (idx)}
	{#if run.strong}
		<strong lang={run.lang}>{run.text}</strong>
	{:else if run.segments}
		<TermText segments={run.segments} />
	{:else if run.lang}
		<span lang={run.lang}>{run.text}</span>
	{:else}
		{run.text}
	{/if}
{/each}
