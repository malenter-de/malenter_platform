<script lang="ts">
// Server-rendered election readout beside (or below on phone) an interactive
// LineChart. All year panels stack in the same CSS Grid cell so switching
// years never changes the readout height or shifts content below.

import { copy } from "../copy/index.ts";
import type { InteractiveChartModel } from "../lib/chart-readout-models.ts";
import type { Locale } from "../shared/locales.ts";
import TermText from "./TermText.svelte";

interface Props {
	model: InteractiveChartModel;
	locale: Locale;
	dataLang?: string;
}

const { model, locale, dataLang }: Props = $props();
const t = $derived(copy[locale].charts);
const canStep = $derived(model.targets.length > 1);
const isAtFirst = $derived(model.targets[0]?.key === model.defaultKey);
const isAtLast = $derived(model.targets.at(-1)?.key === model.defaultKey);
</script>

<div class="chart-readout" data-chart-readout-box>
	<div class="readout-stack">
		{#each model.panels as panel (panel.key)}
			{@const isActive = panel.key === model.defaultKey}
			<div
				class="readout-panel"
				class:is-active={isActive}
				data-chart-readout={panel.key}
				data-announce-share={panel.announceShare}
				data-announce-votes={panel.announceVotes}
				aria-hidden={isActive ? undefined : "true"}
				inert={isActive ? undefined : true}
			>
				<h3 class="readout-title">{panel.title}</h3>
				{#if panel.metaText}
					<p class="readout-meta tnum">
						{#if panel.metaSegments}
							<TermText segments={panel.metaSegments} />
						{:else}
							{panel.metaText}
						{/if}
					</p>
				{/if}
				<ol class="readout-list tnum" class:is-turnout-list={model.isTurnout}>
					{#each panel.rows as row (row.key)}
						<li class={`readout-row ${row.colourClass}`} data-readout-party={row.key}>
							<span class="readout-swatch" aria-hidden="true"></span>
							<span
								class="readout-name"
								lang={model.isTurnout ? undefined : dataLang}
								title={row.fullName !== row.label ? row.fullName : undefined}
							>
								{#if row.href}
									<a class="inline-link" href={row.href}>{row.label}</a>
								{:else if row.labelSegments}
									<TermText segments={row.labelSegments} />
								{:else}
									{row.label}
								{/if}
							</span>
							<strong class="readout-val" data-chart-unit-el="share">{row.shareText}</strong>
							{#if model.hasVotesSwitch}
								<strong class="readout-val" data-chart-unit-el="votes" hidden>{row.votesText}</strong>
							{/if}
							{#if !model.isTurnout}
								<span class="readout-diff" data-chart-unit-el="share">
									{#if row.pointsDiffSegments}
										<TermText segments={row.pointsDiffSegments} />
									{:else}
										{row.pointsDiffText}
									{/if}
								</span>
								{#if model.hasVotesSwitch}
									<span class="readout-diff" data-chart-unit-el="votes" hidden>{row.votesDiffText}</span>
								{/if}
							{:else if row.subText}
								<span class="readout-sub">{row.subText}</span>
							{/if}
						</li>
					{/each}
				</ol>
				{#if panel.omitsParties}
					<p class="readout-omitted" data-readout-omitted>{t.readoutOmitted}</p>
				{/if}
				{#if panel.href}
					<p class="readout-link-wrap">
						<a class="text-link readout-link" href={panel.href} aria-label={`${t.readoutFullResult}: ${panel.title}`}>
							{t.readoutFullResult}&#x2060;<span aria-hidden="true">›</span>
						</a>
					</p>
				{/if}
			</div>
		{/each}
	</div>

	{#if canStep}
		<div class="readout-stepper" data-chart-control>
			<button type="button" class="step-btn" data-chart-step="prev" aria-label={t.prevElection} disabled={isAtFirst}>
				<span aria-hidden="true">‹</span>
			</button>
			<button type="button" class="step-btn" data-chart-step="next" aria-label={t.nextElection} disabled={isAtLast}>
				<span aria-hidden="true">›</span>
			</button>
		</div>
	{/if}

	<p class="sr-only" aria-live="polite" aria-atomic="true" data-chart-live></p>
</div>
