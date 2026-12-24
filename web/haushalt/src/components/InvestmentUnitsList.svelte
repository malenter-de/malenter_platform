<script lang="ts">
// Pure presentation component listing units with investment payments > 0
// below the totals on /{year}/investitionen/ (Req 2): sorted descending with
// area colour swatch, amount, share and unit link; units below 1 % fold into
// one closed <details>. Imports no copy catalogue or formatter.
import type { InvestmentUnitItem, PreparedInvestmentUnits } from "../lib/investments.ts";

interface Props {
	model: PreparedInvestmentUnits;
}

const { model }: Props = $props();
const hasAny = $derived(model.major.length > 0 || model.minor.length > 0);
</script>

{#snippet unitRow(item: InvestmentUnitItem)}
	<li class="inv-unit-row" data-investment-unit={item.id} data-investment-eur={item.amount}>
		<span class={`inv-unit-swatch slot-${item.colorSlot}`} aria-hidden="true"></span>
		<span class="inv-unit-name">
			{#if item.href}
				<a class="inv-unit-link" href={item.href}>
					{#if item.labelLang}
						<span lang={item.labelLang}>{item.label}</span>
					{:else}
						{item.label}
					{/if}
				</a>
			{:else if item.labelLang}
				<span lang={item.labelLang}>{item.label}</span>
			{:else}
				{item.label}
			{/if}
			{#if item.areaLabel}
				<span class="inv-unit-area" lang={item.areaLabelLang}>
					{item.areaLabel}{#if item.areaPrintedLabel}
						{" "}(<span lang={item.areaPrintedLabelLang}>{item.areaPrintedLabel}</span>)
					{/if}
				</span>
			{/if}
		</span>
		<span class="inv-unit-amount tnum" title={item.amountExact}>
			<span aria-hidden="true">{item.amountShort}</span>
			<span class="sr-only">{item.amountExact}</span>
		</span>
		<span class="inv-unit-share tnum">{item.shareLabel}</span>
	</li>
{/snippet}

<section class="inv-units-block" aria-labelledby="inv-units-heading" data-investments-units>
	<h3 id="inv-units-heading" class="inv-units-heading">{model.heading}</h3>
	<p class="inv-units-lead">{model.lead}</p>
	{#if model.diffNote}
		<p class="inv-units-note" data-investments-units-diff>{model.diffNote}</p>
	{/if}

	{#if hasAny}
		<div class="inv-units-card arbo-surface">
			<div class="inv-units-head" aria-hidden="true">
				<span>{model.colUnit}</span>
				<span class="num">{model.colAmount}</span>
				<span class="num">{model.colShare}</span>
			</div>

			{#if model.major.length > 0}
				<ul class="inv-units-list" data-investments-units-major>
					{#each model.major as item (item.id)}
						{@render unitRow(item)}
					{/each}
				</ul>
			{/if}

			{#if model.minor.length > 0 && model.minorSummary}
				<details class="inv-units-minor" data-investments-units-minor data-print-expand>
					<summary class="inv-units-minor-summary">{model.minorSummary}</summary>
					{#if model.minorNote}
						<p class="inv-units-minor-note">{model.minorNote}</p>
					{/if}
					<ul class="inv-units-list inv-units-list-minor">
						{#each model.minor as item (item.id)}
							{@render unitRow(item)}
						{/each}
					</ul>
				</details>
			{/if}

			<p
				class="inv-units-total tnum"
				data-investments-units-total
				data-investments-units-sum={model.totalAmount}
				title={model.totalExact}
			>
				<span class="inv-units-total-label">{model.totalLabel}</span>
				<span class="inv-units-total-amount">
					<span aria-hidden="true">{model.totalShort}</span>
					<span class="sr-only">{model.totalExact}</span>
				</span>
			</p>
		</div>
	{:else}
		<p class="inv-units-empty" data-investments-units-empty>{model.emptyNote}</p>
	{/if}
</section>

<style>
.inv-units-block {
	display: grid;
	gap: 0.75rem;
	max-width: 58rem;
}

.inv-units-heading {
	margin: 0;
	font-size: 1.25rem;
	font-weight: 640;
	color: var(--ink);
}

.inv-units-lead,
.inv-units-note,
.inv-units-empty {
	margin: 0;
	font-size: 0.9rem;
	line-height: 1.45;
	color: var(--muted);
	max-width: 72ch;
}

.inv-units-card {
	padding: 0.75rem 1rem;
	display: grid;
	gap: 0.25rem;
}

.inv-units-head {
	display: grid;
	grid-template-columns: minmax(0, 1fr) auto 4.5rem;
	gap: 0.75rem;
	padding-bottom: 0.45rem;
	border-bottom: 1px solid var(--arbo-border-strong);
	font-size: 0.8rem;
	font-weight: 600;
	color: var(--muted);
}

.inv-units-head .num {
	text-align: right;
}

.inv-units-list {
	margin: 0;
	padding: 0;
	list-style: none;
	display: grid;
}

.inv-unit-row {
	display: grid;
	grid-template-columns: 0.85rem minmax(0, 1fr) auto 4.5rem;
	align-items: center;
	gap: 0.15rem 0.65rem;
	min-height: var(--arbo-target);
	padding: 0.45rem 0;
	border-bottom: 1px solid var(--arbo-hairline);
}

.inv-unit-swatch {
	width: 0.85rem;
	height: 0.85rem;
	border-radius: 2px;
	background: var(--hh-color);
	flex-shrink: 0;
}

.inv-unit-name {
	display: grid;
	gap: 0.1rem;
	min-width: 0;
	font-size: 0.94rem;
	line-height: 1.3;
	color: var(--ink);
	overflow-wrap: break-word;
}

.inv-unit-link {
	display: inline-flex;
	align-items: center;
	min-height: var(--arbo-target);
	color: var(--blue);
	font-weight: 560;
	text-decoration-line: underline;
	text-underline-offset: 0.2em;
}

.inv-unit-link:hover {
	color: var(--blue-hover);
}

.inv-unit-area {
	font-size: 0.78rem;
	color: var(--muted);
}

.inv-unit-amount {
	text-align: right;
	font-weight: 600;
	color: var(--ink);
	white-space: nowrap;
}

.inv-unit-share {
	text-align: right;
	font-size: 0.86rem;
	color: var(--muted);
	white-space: nowrap;
}

.inv-units-minor {
	border-bottom: 1px solid var(--arbo-hairline);
}

.inv-units-minor-summary {
	display: flex;
	align-items: center;
	min-height: var(--arbo-target);
	cursor: pointer;
	font-size: 0.9rem;
	font-weight: 600;
	color: var(--blue);
	padding: 0.25rem 0;
}

.inv-units-minor-summary:hover {
	color: var(--blue-hover);
}

.inv-units-minor-note {
	margin: 0 0 0.35rem;
	font-size: 0.82rem;
	color: var(--muted);
}

.inv-units-list-minor .inv-unit-row:last-child {
	border-bottom: 0;
}

.inv-units-total {
	margin: 0.35rem 0 0;
	display: flex;
	align-items: baseline;
	justify-content: space-between;
	gap: 1rem;
	font-size: 0.94rem;
	font-weight: 650;
	color: var(--ink);
}

@media (max-width: 47.99rem) {
	.inv-units-card {
		padding: 0.65rem 0.75rem;
	}

	.inv-units-head {
		display: none;
	}

	.inv-unit-row {
		grid-template-columns: 0.75rem minmax(0, 1fr) auto;
		gap: 0.12rem 0.5rem;
	}

	.inv-unit-swatch {
		grid-column: 1;
		grid-row: 1;
		width: 0.75rem;
		height: 0.75rem;
	}

	.inv-unit-name {
		grid-column: 2;
		grid-row: 1 / span 2;
		font-size: 0.9rem;
	}

	.inv-unit-amount {
		grid-column: 3;
		grid-row: 1;
		font-size: 0.92rem;
	}

	.inv-unit-share {
		grid-column: 3;
		grid-row: 2;
		font-size: 0.78rem;
	}
}
</style>
