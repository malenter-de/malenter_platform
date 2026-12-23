<script lang="ts">
// Pure table component for the annual accounts overall result statement by kind
// (Requirement 4). Receives pre-formatted strings and CSV data URI from
// src/lib/accounts-kinds.ts; imports no catalogue or formatter.

import type { PreparedAccountsKinds } from "../lib/accounts-kinds.ts";

interface Props {
	model: PreparedAccountsKinds;
}

const { model }: Props = $props();
</script>

<div class="ak-stack" data-accounts-kinds>
	<p class="ak-intro">
		{model.intro}{#if model.sourcePrefix && model.sourceLinkHref && model.sourceLinkLabel}
			{" "}
			<span class="ak-source">
				{model.sourcePrefix}{" "}
				<a class="ak-source-link" href={model.sourceLinkHref}>{model.sourceLinkLabel}</a>
			</span>
		{/if}
	</p>

	<p class="ak-table-caption" data-table-caption aria-hidden="true">{model.caption}</p>
	<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
	<!-- biome-ignore lint/a11y/noNoninteractiveTabindex: keyboard-focusable scroll region for narrow viewports (WCAG 2.1.1) -->
	<section class="ak-table-wrap arbo-surface" tabindex="0" aria-label={model.regionLabel}>
		<table class="ak-table tnum">
			<caption class="sr-only">
				{model.caption}
			</caption>
			<thead>
				<tr>
					<th scope="col" class="col-row">{model.colRow}</th>
					<th scope="col">{model.colLabel}</th>
					<th scope="col" class="num">{model.colAmount}</th>
				</tr>
			</thead>
			<tbody>
				{#each model.groups as group (group.id)}
					<tr class="ak-group-row" data-accounts-group={group.id}>
						<th scope="colgroup" colspan="3">{group.heading}</th>
					</tr>
					{#each group.rows as row (`${group.id}-${row.row}`)}
						<tr>
							<td class="col-row mono">{row.row}</td>
							{#if row.href}
								<th scope="row" lang={row.labelLang}>
									<a class="ak-kind-link" href={row.href}>{row.label}</a>
								</th>
							{:else}
								<th scope="row" lang={row.labelLang}>{row.label}</th>
							{/if}
							<td class="num">
								{#if row.amountPlain !== null && row.amountExact !== null}
									<span title={row.amountExact}>
										<span aria-hidden="true">{row.amountPlain}</span>
										<span class="sr-only">{row.amountExact}</span>
									</span>
								{:else}
									<span class="dash" aria-hidden="true">–</span>
									<span class="sr-only">{row.notReportedLabel}</span>
								{/if}
							</td>
						</tr>
					{/each}
					<tr class="ak-subtotal-row">
						<td class="col-row" aria-hidden="true"></td>
						<th scope="row">{group.totalLabel}</th>
						<td class="num">
							{#if group.totalPlain !== null && group.totalExact !== null}
								<span title={group.totalExact}>
									<span aria-hidden="true">{group.totalPlain}</span>
									<span class="sr-only">{group.totalExact}</span>
								</span>
							{:else}
								<span class="dash" aria-hidden="true">–</span>
								<span class="sr-only">{group.notReportedLabel}</span>
							{/if}
						</td>
					</tr>
				{/each}
				<tr class="ak-result-row">
					<td class="col-row" aria-hidden="true"></td>
					<th scope="row">{model.resultLabel}</th>
					<td class="num">
						{#if model.resultPlain !== null && model.resultExact !== null}
							<span title={model.resultExact}>
								<span aria-hidden="true">{model.resultPlain}</span>
								<span class="sr-only">{model.resultExact}</span>
							</span>
						{:else}
							<span class="dash" aria-hidden="true">–</span>
							<span class="sr-only">{model.notReportedLabel}</span>
						{/if}
					</td>
				</tr>
			</tbody>
		</table>
	</section>

	{#if model.roundingNote}
		<p class="ak-rounding-note" data-rounding-diff-note>{model.roundingNote}</p>
	{/if}

	<p class="ak-csv-row">
		<a class="ak-csv-link" href={model.csvHref} download={model.csvFileName}>{model.csvLabel}</a>
		<span class="ak-csv-meta">{model.csvMeta}</span>
	</p>
</div>

<style>
.ak-stack {
	display: grid;
	gap: 0.9rem;
}

.ak-intro,
.ak-rounding-note {
	margin: 0;
	color: var(--muted);
	max-width: 68ch;
	font-size: 0.9rem;
}

.ak-intro {
	font-size: 0.94rem;
}

.ak-source-link,
.ak-kind-link,
.ak-csv-link {
	display: inline-flex;
	align-items: center;
	min-height: 1.5rem;
	padding-block: 0.15rem;
	color: var(--blue);
	font-weight: 600;
	text-decoration-line: underline;
	text-underline-offset: 0.2em;
}

.ak-source-link:hover,
.ak-kind-link:hover,
.ak-csv-link:hover {
	color: var(--blue-hover);
}

.ak-table-wrap {
	position: relative;
	max-width: 100%;
	overflow-x: auto;
}

.ak-table {
	width: 100%;
	border-collapse: collapse;
	font-size: 0.92rem;
}

.ak-table-caption {
	margin: 0;
	font-size: 0.88rem;
	color: var(--muted);
	max-width: 68ch;
}

.ak-table th,
.ak-table td {
	padding: 0.52rem 0.9rem;
	border-top: 1px solid var(--arbo-hairline);
	text-align: left;
	vertical-align: middle;
}

.ak-table thead th {
	border-top: 0;
	font-size: 0.82rem;
	font-weight: 620;
	color: var(--muted);
	background: var(--surface-2);
	white-space: nowrap;
}

.ak-table tbody th {
	font-weight: 460;
	color: var(--ink);
}

.ak-group-row th {
	background: var(--surface-2);
	font-size: 0.84rem;
	font-weight: 640;
	color: var(--ink);
}

.ak-subtotal-row th,
.ak-subtotal-row td {
	font-weight: 620;
	background: var(--surface-2);
}

.ak-result-row th,
.ak-result-row td {
	font-weight: 680;
	border-top: 2px solid var(--arbo-hairline);
	color: var(--ink);
}

.col-row {
	width: 3.5rem;
	color: var(--muted);
	white-space: nowrap;
}

.num {
	text-align: right;
	white-space: nowrap;
}

.dash {
	color: var(--muted);
}

.ak-csv-row {
	margin: 0;
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 0.35rem 0.65rem;
	font-size: 0.86rem;
	color: var(--muted);
}

.ak-csv-link {
	display: inline-flex;
	align-items: center;
	min-height: var(--arbo-target);
}
</style>
