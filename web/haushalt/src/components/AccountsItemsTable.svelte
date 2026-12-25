<script lang="ts">
// Pure accessible HTML table for annual-accounts single-account breakdowns
// (Reqs 1, 4, 5, 8). Receives pre-formatted strings and CSV data URI from
// src/lib/accounts-items.ts; imports no catalogue or formatter.

import type { PreparedAccountsItemsTable } from "../lib/accounts-items.ts";

interface Props {
	model: PreparedAccountsItemsTable;
}

const { model }: Props = $props();
</script>

<div class="ai-stack" data-accounts-items-table>
	<h2 class="display-md">{model.heading}</h2>

	<p class="ai-caption" data-table-caption aria-hidden="true">{model.caption}</p>

	<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
	<!-- biome-ignore lint/a11y/noNoninteractiveTabindex: keyboard-focusable scroll region for narrow viewports (WCAG 2.1.1) -->
	<section class="table-wrap arbo-surface" tabindex="0" aria-label={model.regionLabel}>
		<table class="ai-table tnum">
			<caption class="sr-only">
				{model.caption}
			</caption>
			<thead>
				<tr>
					<th scope="col" class="col-acc">{model.colAccount}</th>
					<th scope="col" class="col-lbl">{model.colLabel}</th>
					<th scope="col" class="num">{model.colActual}</th>
					{#if model.hasUpdatedPlan}
						<th scope="col" class="num">{model.colUpdatedPlan}</th>
						<th scope="col" class="num">{model.colDiff}</th>
					{/if}
					<th scope="col" class="col-page">{model.colPage}</th>
				</tr>
			</thead>
			<tbody>
				{#each model.rows as row (row.id)}
					<tr data-account-row={row.item} data-cash-effect={row.cashEffect ?? undefined}>
						<td class="col-acc mono">{row.item}</td>
						<th scope="row" class="col-lbl">
							<span class="ai-label" lang={row.labelLang}>{row.label}</span>
							{#if row.cashEffectNote}
								<span class="ai-cash-note" data-cash-effect-mark={row.cashEffect ?? undefined}>
									{row.cashEffectNote}
								</span>
							{/if}
						</th>
						<td class="num" data-col="actual">
							{#if row.actualExact !== null}
								{row.actualExact}
							{:else}
								<span class="dash" aria-hidden="true">–</span>
								<span class="sr-only">{row.notReportedLabel}</span>
							{/if}
						</td>
						{#if model.hasUpdatedPlan}
							<td class="num" data-col="updated-plan">
								{#if row.updatedPlanExact !== null}
									{row.updatedPlanExact}
								{:else}
									<span class="dash" aria-hidden="true">–</span>
									<span class="sr-only">{row.notReportedLabel}</span>
								{/if}
							</td>
							<td class="num" data-col="diff">
								{#if row.diffExact !== null}
									{row.diffExact}
								{:else}
									<span class="dash" aria-hidden="true">–</span>
									<span class="sr-only">{row.notReportedLabel}</span>
								{/if}
							</td>
						{/if}
						<td class="col-page mono" data-col="page">{row.pageText}</td>
					</tr>
				{/each}
			</tbody>
			<tfoot>
				<tr class="ai-total-row" data-accounts-items-total>
					<td class="col-acc" aria-hidden="true"></td>
					<th scope="row" class="col-lbl">{model.totalLabel}</th>
					<td class="num" data-col="actual">
						{#if model.totalActualExact !== null}
							{model.totalActualExact}
						{:else}
							<span class="dash" aria-hidden="true">–</span>
							<span class="sr-only">{model.notReportedLabel}</span>
						{/if}
					</td>
					{#if model.hasUpdatedPlan}
						<td class="num" data-col="updated-plan">
							{#if model.totalUpdatedPlanExact !== null}
								{model.totalUpdatedPlanExact}
							{:else}
								<span class="dash" aria-hidden="true">–</span>
								<span class="sr-only">{model.notReportedLabel}</span>
							{/if}
						</td>
						<td class="num" data-col="diff">
							{#if model.totalDiffExact !== null}
								{model.totalDiffExact}
							{:else}
								<span class="dash" aria-hidden="true">–</span>
								<span class="sr-only">{model.notReportedLabel}</span>
							{/if}
						</td>
					{/if}
					<td class="col-page" aria-hidden="true"></td>
				</tr>
			</tfoot>
		</table>
	</section>

	{#if model.roundingNote}
		<details class="ai-rounding-details" data-rounding-diff-note data-print-expand>
			<summary class="ai-rounding-summary">{model.roundingSummary}</summary>
			<p class="ai-rounding-note">{model.roundingNote}</p>
		</details>
	{/if}

	<p class="csv-bar ai-csv-row">
		<a class="ai-csv-link" href={model.csvHref} download={model.csvFileName}>{model.csvLabel}</a>
		<span class="ai-csv-meta">{model.csvMeta}</span>
	</p>
</div>

<style>
.ai-stack {
	display: grid;
	gap: 0.85rem;
}

.ai-caption,
.ai-rounding-note {
	margin: 0;
	font-size: 0.88rem;
	color: var(--muted);
	max-width: 70ch;
}

.ai-rounding-details {
	max-width: 70ch;
	font-size: 0.88rem;
	color: var(--muted);
}

.ai-rounding-summary {
	display: inline-flex;
	align-items: center;
	min-height: var(--arbo-target);
	font-weight: 560;
	color: var(--blue);
	cursor: pointer;
}

.ai-rounding-details > .ai-rounding-note {
	margin-top: 0.15rem;
}

.table-wrap {
	position: relative;
	max-width: 100%;
	overflow-x: auto;
}

.ai-table {
	width: 100%;
	border-collapse: collapse;
	font-size: 0.92rem;
}

.ai-table th,
.ai-table td {
	padding: 0.55rem 0.85rem;
	border-top: 1px solid var(--arbo-hairline);
	text-align: left;
	vertical-align: top;
}

.ai-table thead th {
	border-top: 0;
	font-size: 0.82rem;
	font-weight: 620;
	color: var(--muted);
	background: var(--surface-2);
	white-space: nowrap;
}

.ai-table tbody th {
	font-weight: 480;
	color: var(--ink);
}

.col-acc,
.col-page {
	white-space: nowrap;
	color: var(--muted);
	font-size: 0.84rem;
}

.col-lbl {
	min-width: 12rem;
}

.ai-label {
	display: block;
}

.ai-cash-note {
	display: block;
	margin-top: 0.2rem;
	font-size: 0.8rem;
	font-weight: 540;
	color: var(--muted);
}

.num {
	text-align: right;
	white-space: nowrap;
}

.dash {
	color: var(--muted);
}

.ai-total-row th,
.ai-total-row td {
	font-weight: 660;
	border-top: 2px solid var(--arbo-hairline);
	background: var(--surface-2);
	color: var(--ink);
}

.ai-csv-row {
	margin: 0;
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 0.35rem 0.65rem;
	font-size: 0.86rem;
	color: var(--muted);
}

.ai-csv-link {
	display: inline-flex;
	align-items: center;
	min-height: var(--arbo-target);
	color: var(--blue);
	font-weight: 600;
	text-decoration-line: underline;
	text-underline-offset: 0.2em;
}

.ai-csv-link:hover {
	color: var(--blue-hover);
}

@media print {
	.ai-csv-row {
		display: none;
	}

	.table-wrap {
		overflow: visible;
	}
}
</style>
