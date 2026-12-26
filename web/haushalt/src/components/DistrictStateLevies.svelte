<script lang="ts">
// Short section on the income page ("Was an Kreis und Land geht" / "What goes
// to the district and the state"): renders the backend `getIncome` levies block
// (transfer levies with share of the year's taxes, plus loan interest).
// Pure presentation component: imports no catalogue, locale module or formatter.
import type { PreparedDistrictStateLevies } from "../lib/statement.ts";

interface Props {
	model: PreparedDistrictStateLevies;
}

const { model }: Props = $props();
</script>

<div class="levies-wrap" data-levies-block>
	<p class="levies-intro">{model.intro}</p>
	{#if model.basisNote}
		<p class="levies-basis-note" data-levies-basis-note>{model.basisNote}</p>
	{/if}

	<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
	<!-- biome-ignore lint/a11y/noNoninteractiveTabindex: keyboard-focusable scroll region for narrow viewports (WCAG 2.1.1) -->
	<section class="levies-table-scroll" aria-label={model.tableRegionLabel} tabindex="0">
		<table class="levies-table tnum">
			<thead>
				<tr>
					<th scope="col" class="col-pos">{model.colPosition}</th>
					<th scope="col" class="col-num">{model.colAmount}</th>
					<th scope="col" class="col-num">{model.colTaxShare}</th>
				</tr>
			</thead>
			{#if model.transfers}
				<tbody data-levies-group="transfers">
					<tr class="group-hdr">
						<th scope="colgroup" colspan="3">{model.transfers.heading}</th>
					</tr>
					{#each model.transfers.rows as row (row.id)}
						<tr data-levy-row={row.item || "row"}>
							<th scope="row" class="pos-cell">
								<span class="pos-name" lang={row.labelLang}>{row.label}</span>
							</th>
							<td class="num-cell" title={row.amountExact}>
								<span aria-hidden="true">{row.amountShort}</span>
								<span class="sr-only">{row.amountExact}</span>
							</td>
							<td class="num-cell share-cell">{row.taxShareLabel}</td>
						</tr>
					{/each}
					<tr class="total-row">
						<th scope="row" class="pos-cell">{model.transfers.totalLabel}</th>
						<td class="num-cell" title={model.transfers.totalExact}>
							<span aria-hidden="true">{model.transfers.totalShort}</span>
							<span class="sr-only">{model.transfers.totalExact}</span>
						</td>
						<td class="num-cell share-cell">{model.transfers.totalTaxShareLabel}</td>
					</tr>
				</tbody>
			{/if}
			{#if model.interest}
				<tbody id={model.interest.anchorId} class="levies-anchor-group" data-levies-group="interest">
					<tr class="group-hdr">
						<th scope="colgroup" colspan="3">{model.interest.heading}</th>
					</tr>
					{#each model.interest.rows as row (row.id)}
						<tr data-levy-row={row.item || "row"}>
							<th scope="row" class="pos-cell">
								<span class="pos-name" lang={row.labelLang}>{row.label}</span>
							</th>
							<td class="num-cell" title={row.amountExact}>
								<span aria-hidden="true">{row.amountShort}</span>
								<span class="sr-only">{row.amountExact}</span>
							</td>
							<td class="num-cell share-cell">{row.taxShareLabel}</td>
						</tr>
					{/each}
					{#if model.interest.rows.length > 1}
						<tr class="total-row">
							<th scope="row" class="pos-cell">{model.interest.totalLabel}</th>
							<td class="num-cell" title={model.interest.totalExact}>
								<span aria-hidden="true">{model.interest.totalShort}</span>
								<span class="sr-only">{model.interest.totalExact}</span>
							</td>
							<td class="num-cell share-cell">{model.interest.totalTaxShareLabel}</td>
						</tr>
					{/if}
				</tbody>
			{/if}
		</table>
	</section>

	{#if model.transfers?.taxOverviewNote}
		<p class="levies-note" data-tax-overview-source-note="transfers">{model.transfers.taxOverviewNote}</p>
	{/if}
	{#if model.transfers?.gapNote}
		<p class="levies-note" data-levies-gap-note="transfers">{model.transfers.gapNote}</p>
	{/if}
	{#if model.transfers?.unreportedNote}
		<p class="levies-note" data-levies-unreported-note="transfers">{model.transfers.unreportedNote}</p>
	{/if}
	{#if model.interest?.scopeNote}
		<p class="levies-note" data-levies-scope-note="interest">{model.interest.scopeNote}</p>
	{/if}
	{#if model.interest?.gapNote}
		<p class="levies-note" data-levies-gap-note="interest">{model.interest.gapNote}</p>
	{/if}
	{#if model.interest?.unreportedNote}
		<p class="levies-note" data-levies-unreported-note="interest">{model.interest.unreportedNote}</p>
	{/if}

	{#if model.sources.length > 0}
		<p class="levies-source" data-levies-source>
			<span class="levies-source-prefix">{model.sourcePrefix}</span>
			{#each model.sources as src (src.href)}
				<span class="levies-source-item">
					<a class="levies-source-link" href={src.href}>
						<span lang={src.labelLang}>{src.label}</span>
					</a>
					{#if src.pagesText}
						<span class="levies-source-pages">({src.pagesText})</span>
					{/if}
				</span>
			{/each}
		</p>
	{/if}
</div>

<style>
.levies-wrap {
	display: grid;
	gap: 0.85rem;
	min-width: 0;
}

.levies-intro {
	margin: 0;
	font-size: 0.96rem;
	color: var(--muted);
	max-width: 70ch;
}

.levies-basis-note {
	margin: 0;
	font-size: 0.9rem;
	color: var(--muted);
	max-width: 70ch;
}

.levies-table-scroll {
	overflow-x: auto;
	border: 1px solid var(--arbo-hairline);
	border-radius: var(--radius);
	background: var(--surface);
	max-width: 100%;
}

.levies-table {
	width: 100%;
	border-collapse: collapse;
	font-size: 0.94rem;
}

.levies-table th,
.levies-table td {
	padding: 0.55rem 0.75rem;
	border-bottom: 1px solid var(--arbo-hairline);
	vertical-align: baseline;
}

.levies-table thead th {
	background: var(--surface-2);
	color: var(--muted);
	font-size: 0.82rem;
	font-weight: 620;
	text-align: left;
}

.levies-table thead th.col-num,
.num-cell {
	text-align: right;
	white-space: nowrap;
}

.group-hdr th {
	background: var(--surface-2);
	color: var(--ink);
	font-size: 0.86rem;
	font-weight: 650;
	text-align: left;
	padding-block: 0.45rem;
}

.levies-anchor-group {
	scroll-margin-top: 5rem;
}

.pos-cell {
	text-align: left;
	font-weight: 520;
	color: var(--ink);
	min-width: 0;
	overflow-wrap: break-word;
}

.share-cell {
	color: var(--muted);
}

.total-row th,
.total-row td {
	font-weight: 650;
	color: var(--ink);
	background: var(--surface-2);
}

.levies-table tbody:last-child tr:last-child th,
.levies-table tbody:last-child tr:last-child td {
	border-bottom: none;
}

.levies-note {
	margin: 0;
	font-size: 0.88rem;
	color: var(--muted);
	max-width: 70ch;
}

.levies-source {
	margin: 0;
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 0.1rem 0.75rem;
	font-size: 0.88rem;
	color: var(--muted);
	max-width: 72ch;
}

.levies-source-item {
	display: inline-flex;
	flex-wrap: wrap;
	align-items: center;
	column-gap: 0.25rem;
	max-width: 100%;
}

.levies-source-link {
	display: inline-flex;
	align-items: center;
	min-height: var(--arbo-target);
	color: var(--blue);
	font-weight: 560;
	text-decoration-line: underline;
	text-underline-offset: 0.2em;
}

.levies-source-link:hover {
	color: var(--blue-hover);
}

@media (max-width: 34rem) {
	.levies-table {
		font-size: 0.86rem;
	}

	.levies-table th,
	.levies-table td {
		padding: 0.45rem 0.45rem;
	}
}
</style>
