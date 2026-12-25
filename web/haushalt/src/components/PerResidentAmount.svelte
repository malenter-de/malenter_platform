<script lang="ts">
// One shared component for the per-resident amount line standing small below
// every large main amount across the portal (Decision 9, Kyell 2026-12-24).
// Pure build-time SSR component usable from both Astro and Svelte views;
// imports no catalogue, locale module, or formatter.
interface Props {
	roundedLabel: string;
	exactLabel: string;
	tag?: "dd" | "p" | "span";
	class?: string;
}

const { roundedLabel, exactLabel, tag = "dd", class: className = "" }: Props = $props();
const fullClass = $derived([className, "per-resident-amount", "tnum"].filter(Boolean).join(" "));
</script>

{#if tag === "dd"}
	<dd class={fullClass} title={exactLabel} data-per-capita data-per-resident-component>
		{roundedLabel}
	</dd>
{:else if tag === "p"}
	<p class={fullClass} title={exactLabel} data-per-capita data-per-resident-component>
		{roundedLabel}
	</p>
{:else}
	<span class={fullClass} title={exactLabel} data-per-capita data-per-resident-component>
		{roundedLabel}
	</span>
{/if}

<style>
:global(.per-resident-amount) {
	margin: 0;
	font-size: 0.78rem;
	font-weight: 500;
	line-height: 1.2;
	letter-spacing: 0;
	color: var(--muted);
}
</style>
