<script lang="ts">
// Build-time rendered single-year investments and loans summary:
// one sentence explaining result plan vs financial plan with glossary link,
// a compact horizontal bar chart using only --hh-income (payments in & borrowing)
// and --hh-whole (payments out & repayment) with shared .is-actual/.is-plan
// textures, the investing balance directly below, a closed <details> holding
// the exact 5-row table + CSV download, and an optional link to the dedicated
// /{year}/investitionen/ (/en/{year}/investments/) page.
// Ships no JavaScript and imports no catalogue or formatter.

import { scaleLinear } from "d3-scale";
import type { InvestmentsSummaryModel } from "../lib/investments.ts";
import type { TermTextSegment } from "../lib/terms.ts";
import PerResidentAmount from "./PerResidentAmount.svelte";
import Term from "./Term.svelte";

interface Props {
	idPrefix: string;
	model: InvestmentsSummaryModel;
	captionSegments?: TermTextSegment[];
	supplementTagSegments?: TermTextSegment[];
	belowPicturePerResident?: { roundedLabel: string; exactLabel: string } | null;
}

const { idPrefix, model, captionSegments, supplementTagSegments, belowPicturePerResident = null }: Props = $props();

const INLINE_SEP_GLUE = "\u00A0·";
const appendSepToSegments = (segments: readonly TermTextSegment[]): TermTextSegment[] => {
	if (segments.length === 0) return [];
	const last = segments[segments.length - 1];
	const nextLast: TermTextSegment =
		last.kind === "term"
			? { kind: "term", term: { ...last.term, trailingPunct: `${last.term.trailingPunct ?? ""}${INLINE_SEP_GLUE}` } }
			: { kind: "text", value: `${last.value}${INLINE_SEP_GLUE}` };
	return [...segments.slice(0, -1), nextLast];
};

const WIDTH = 560;
const LABEL_X = 8;
const BAR_X = 132;
const BAR_MAX_W = 310;
const VALUE_X = BAR_X + BAR_MAX_W + 10;
const ROW_H = 26;
const BAR_H = 16;
const GROUP_GAP = 14;
const PAD_TOP = 10;
const PAD_BOTTOM = 10;

const layout = $derived.by(() => {
	const vals = model.bars.map((b) => (b.amount !== null ? Math.abs(b.amount) : 0));
	const maxVal = Math.max(1, ...vals);
	const xScale = scaleLinear().domain([0, maxVal]).range([0, BAR_MAX_W]);

	const invBars = model.bars.filter((b) => b.group === "investments");
	const loanBars = model.bars.filter((b) => b.group === "loans");

	let y = PAD_TOP;
	const invHeadingY = y + 12;
	y += 20;
	const invItems = invBars.map((bar) => {
		const rowY = y;
		y += ROW_H;
		const barW =
			bar.amount === null ? 0 : Math.max(bar.amount === 0 ? 2 : 5, Math.round(xScale(Math.abs(bar.amount)) * 10) / 10);
		return { bar, rowY, barY: rowY + (ROW_H - BAR_H) / 2, barW, textY: rowY + ROW_H / 2 + 4 };
	});

	y += GROUP_GAP;
	const loanHeadingY = y + 12;
	y += 20;
	const loanItems = loanBars.map((bar) => {
		const rowY = y;
		y += ROW_H;
		const barW =
			bar.amount === null ? 0 : Math.max(bar.amount === 0 ? 2 : 5, Math.round(xScale(Math.abs(bar.amount)) * 10) / 10);
		return { bar, rowY, barY: rowY + (ROW_H - BAR_H) / 2, barW, textY: rowY + ROW_H / 2 + 4 };
	});

	const height = y + PAD_BOTTOM;
	return { height, invHeadingY, loanHeadingY, invItems, loanItems };
});

const capId = $derived(`${idPrefix}-cap`);
const titleId = $derived(`${idPrefix}-title`);
const descId = $derived(`${idPrefix}-desc`);
</script>

<div class="inv-summary" data-investments-summary>
	{#if model.accountsHeldBackNote}
		<p class="inv-held-back-note" data-investments-accounts-held-back>
			{model.accountsHeldBackNote}
			{#if model.accountsHeldBackPlanHref && model.accountsHeldBackPlanLabel}
				{" "}
				<a class="inv-inline-link" href={model.accountsHeldBackPlanHref}>{model.accountsHeldBackPlanLabel}</a>
			{/if}
		</p>
	{/if}

	<figure class="inv-chart arbo-surface" data-investments-chart>
		<figcaption id={capId}>
			<strong class="cap-title">
				{#if captionSegments}
					{#each model.supplementTag ? appendSepToSegments(captionSegments) : captionSegments as seg, cIdx (cIdx)}
						{#if seg.kind === "text"}
							{seg.value}
						{:else}
							<Term data={seg.term} />
						{/if}
					{/each}
				{:else}
					{model.chartCaption}{#if model.supplementTag}
						<span class="inline-sep" aria-hidden="true">{INLINE_SEP_GLUE}</span>
					{/if}
				{/if}
				{#if model.supplementTag}
					{" "}
					<span class="inv-supp-tag" data-supplement-tag>
						{#if supplementTagSegments}
							{#each supplementTagSegments as seg, sIdx (sIdx)}
								{#if seg.kind === "text"}
									{seg.value}
								{:else}
									<Term data={seg.term} />
								{/if}
							{/each}
						{:else}
							{model.supplementTag}
						{/if}
					</span>
				{/if}
			</strong>
			<span class="chart-legend" aria-hidden="true">
				<span class="leg-item"
					><span class={`leg-swatch leg-in ${model.textureClass}`}></span>{model.chartLegendIn}</span
				>
				<span class="leg-item"
					><span class={`leg-swatch leg-out ${model.textureClass}`}></span>{model.chartLegendOut}</span
				>
				<span class="leg-item"
					><span class={`leg-swatch leg-texture ${model.textureClass}`}></span>{model.textureLegend}</span
				>
			</span>
		</figcaption>

		<svg viewBox={`0 0 ${WIDTH} ${layout.height}`} role="img" aria-labelledby={`${titleId} ${descId}`}>
			<title id={titleId}>{model.chartCaption}</title>
			<desc id={descId}>{model.chartAlt}</desc>

			<text class="group-heading" x={LABEL_X} y={layout.invHeadingY}>{model.groupInvestmentsLabel}</text>
			{#each layout.invItems as item (item.bar.key)}
				<g data-inv-bar={item.bar.key}>
					<text class="bar-label" x={LABEL_X} y={item.textY}>{item.bar.label}</text>
					<line
						class="bar-track"
						x1={BAR_X}
						x2={BAR_X + BAR_MAX_W}
						y1={item.rowY + ROW_H / 2}
						y2={item.rowY + ROW_H / 2}
					/>
					{#if item.bar.amount !== null}
						<rect
							class={`inv-bar ${item.bar.colorKind === "in" ? "bar-in" : "bar-out"} ${model.textureClass}`}
							data-bar-color={item.bar.colorKind}
							x={BAR_X}
							y={item.barY}
							width={item.barW}
							height={BAR_H}
							rx="2"
						/>
						<text class="bar-val tnum" x={VALUE_X} y={item.textY}>{item.bar.amountShort}</text>
					{:else}
						<text class="bar-missing" x={BAR_X + 2} y={item.textY}>{item.bar.missingLabel}</text>
					{/if}
				</g>
			{/each}

			<text class="group-heading" x={LABEL_X} y={layout.loanHeadingY}>{model.groupLoansLabel}</text>
			{#each layout.loanItems as item (item.bar.key)}
				<g data-inv-bar={item.bar.key}>
					<text class="bar-label" x={LABEL_X} y={item.textY}>{item.bar.label}</text>
					<line
						class="bar-track"
						x1={BAR_X}
						x2={BAR_X + BAR_MAX_W}
						y1={item.rowY + ROW_H / 2}
						y2={item.rowY + ROW_H / 2}
					/>
					{#if item.bar.amount !== null}
						<rect
							class={`inv-bar ${item.bar.colorKind === "in" ? "bar-in" : "bar-out"} ${model.textureClass}`}
							data-bar-color={item.bar.colorKind}
							x={BAR_X}
							y={item.barY}
							width={item.barW}
							height={BAR_H}
							rx="2"
						/>
						<text class="bar-val tnum" x={VALUE_X} y={item.textY}>{item.bar.amountShort}</text>
					{:else}
						<text class="bar-missing" x={BAR_X + 2} y={item.textY}>{item.bar.missingLabel}</text>
					{/if}
				</g>
			{/each}
		</svg>

		<p class="inv-balance-line tnum" data-investments-balance>
			<span class="inv-balance-label">{model.balanceLabel}:</span>{" "}
			{#if model.balanceShort && model.balanceExact}
				<strong title={model.balanceExact}>
					<span aria-hidden="true">{model.balanceShort}</span>
					<span class="sr-only">{model.balanceExact}</span>
				</strong>
			{:else}
				<span class="inv-missing">{model.missingLabel}</span>
			{/if}
			{#if model.balanceOriginalLabel}
				{" "}
				<span class="inv-original-inline" data-supplement-original>({model.balanceOriginalLabel})</span>
			{/if}
		</p>
		{#if model.bars.some((b) => Boolean(b.originalLabel))}
			<ul class="inv-originals-list tnum" data-investments-originals>
				{#each model.bars.filter((b) => Boolean(b.originalLabel)) as bar (bar.key)}
					<li>
						<span>{bar.fullLabel}:</span>{" "}
						<strong title={bar.amountExact ?? undefined}>{bar.amountShort}</strong>{" "}
						<span class="inv-original-inline" data-supplement-original>({bar.originalLabel})</span>
					</li>
				{/each}
			</ul>
		{/if}
	</figure>

	{#if belowPicturePerResident}
		<PerResidentAmount
			tag="p"
			class="inv-per-resident"
			roundedLabel={belowPicturePerResident.roundedLabel}
			exactLabel={belowPicturePerResident.exactLabel}
		/>
	{/if}

	<details class="inv-table-details arbo-surface" data-investments-table-details>
		<summary class="inv-table-summary">{model.tableSummary}</summary>
		<div class="inv-table-body">
			<p class="inv-table-caption" data-table-caption aria-hidden="true">{model.tableCaption}</p>
			<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
			<!-- biome-ignore lint/a11y/noNoninteractiveTabindex: keyboard-focusable scroll region for narrow viewports (WCAG 2.1.1) -->
			<section class="inv-table-wrap" tabindex="0" aria-label={model.tableRegionLabel}>
				<table class="inv-table tnum" data-investments-table>
					<caption class="sr-only">
						{model.tableCaption}
					</caption>
					<thead>
						<tr>
							<th scope="col">{model.tableColItem}</th>
							<th scope="col" class="num">{model.tableColAmount}</th>
						</tr>
					</thead>
					<tbody>
						{#each model.rows as row (row.key)}
							<tr class:is-balance={row.isBalance} data-inv-row={row.key}>
								<th scope="row">{row.label}</th>
								<td class="num">
									{#if row.amountExact !== null}
										<span>{row.amountExact}</span>
										{#if row.originalLabel}
											<span class="inv-table-original" data-supplement-original> ({row.originalLabel})</span>
										{/if}
									{:else}
										<span class="inv-missing">{row.missingLabel}</span>
									{/if}
								</td>
							</tr>
						{/each}
					</tbody>
				</table>
			</section>
			<p class="inv-csv-row">
				<a class="inv-csv-link" href={model.csvHref} download={model.csvFileName}>{model.csvLabel}</a>
				<span class="inv-csv-meta">{model.csvMeta}</span>
			</p>
		</div>
	</details>

	{#if model.pageHref && model.pageLinkLabel}
		<p class="inv-page-link-row">
			<a class="inv-page-link" href={model.pageHref}>
				{model.pageLinkLabel}<span aria-hidden="true"> →</span>
			</a>
		</p>
	{/if}
</div>

<style>
.inv-summary {
	display: grid;
	gap: 0.75rem;
	min-width: 0;
}

.inv-summary :global(.inv-per-resident) {
	margin: 0;
	font-size: 0.88rem;
	line-height: 1.35;
}

.inv-held-back-note {
	margin: 0;
	font-size: 0.92rem;
	line-height: 1.5;
	color: var(--muted);
	max-width: 68ch;
}

.inv-inline-link {
	display: inline-flex;
	align-items: center;
	min-height: 1.5rem;
	padding-block: 0.15rem;
	color: var(--blue);
	text-decoration-line: underline;
	text-underline-offset: 0.2em;
}

.inv-inline-link:hover {
	color: var(--blue-hover);
}

.inv-chart {
	margin: 0;
	padding: 0.9rem 1.05rem;
	max-width: 44rem;
	display: grid;
	gap: 0.55rem;
}

.inv-chart figcaption {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	justify-content: space-between;
	gap: 0.35rem 1rem;
	font-size: 0.9rem;
	color: var(--ink);
}

.cap-title {
	font-weight: 600;
}

.chart-legend {
	display: flex;
	flex-wrap: wrap;
	gap: 0.35rem 0.85rem;
	font-size: 0.8rem;
	color: var(--muted);
}

.leg-item {
	display: inline-flex;
	align-items: center;
	gap: 0.3rem;
}

.leg-swatch {
	display: inline-block;
	width: 0.8rem;
	height: 0.8rem;
	border-radius: 2px;
}

.leg-in {
	--hh-color: var(--hh-income);
}

.leg-out {
	--hh-color: var(--hh-whole);
}

.leg-texture {
	--hh-color: var(--ink);
}

.inv-chart svg {
	display: block;
	width: 100%;
	height: auto;
}

.group-heading {
	fill: var(--ink);
	font-size: 12px;
	font-weight: 650;
	font-family: var(--body);
}

.bar-label {
	fill: var(--muted);
	font-size: 12px;
	font-family: var(--body);
}

.bar-track {
	stroke: var(--arbo-hairline);
	stroke-width: 1;
}

.bar-in {
	--hh-color: var(--hh-income);
}

.bar-out {
	--hh-color: var(--hh-whole);
}

.bar-val {
	fill: var(--ink);
	font-size: 12px;
	font-weight: 620;
	font-family: var(--body);
}

.bar-missing {
	fill: var(--muted);
	font-size: 11px;
	font-style: italic;
	font-family: var(--body);
}

.inv-balance-line {
	margin: 0;
	padding-top: 0.45rem;
	border-top: 1px solid var(--arbo-hairline);
	font-size: 0.92rem;
	color: var(--ink);
}

.inv-balance-label {
	color: var(--muted);
}

.inv-supp-tag {
	font-weight: 560;
	color: var(--ink);
}

.inv-original-inline,
.inv-table-original {
	font-size: 0.82rem;
	font-weight: 450;
	color: var(--muted);
}

.inv-originals-list {
	list-style: none;
	margin: 0;
	padding: 0;
	display: grid;
	gap: 0.15rem;
	font-size: 0.84rem;
	color: var(--muted);
}

.inv-originals-list strong {
	color: var(--ink);
}

.inv-missing {
	color: var(--muted);
}

.inv-table-details {
	max-width: 44rem;
}

.inv-table-summary {
	display: flex;
	align-items: center;
	gap: 0.45rem;
	min-height: var(--arbo-target);
	padding: 0.35rem 0.9rem;
	font-size: 0.92rem;
	font-weight: 600;
	color: var(--ink);
	cursor: pointer;
}

.inv-table-body {
	padding: 0 0.9rem 0.9rem;
	display: grid;
	gap: 0.65rem;
}

.inv-table-wrap {
	position: relative;
	max-width: 100%;
	overflow-x: auto;
	border: 1px solid var(--arbo-hairline);
	border-radius: var(--radius);
}

.inv-table {
	width: 100%;
	border-collapse: collapse;
	font-size: 0.9rem;
}

.inv-table-caption {
	margin: 0;
	font-size: 0.84rem;
	color: var(--muted);
	max-width: 68ch;
}

.inv-table th,
.inv-table td {
	padding: 0.5rem 0.75rem;
	border-top: 1px solid var(--arbo-hairline);
	text-align: left;
}

.inv-table thead th {
	border-top: 0;
	font-size: 0.82rem;
	font-weight: 620;
	color: var(--muted);
	background: var(--surface-2);
}

.inv-table .num {
	text-align: right;
	white-space: nowrap;
}

.inv-table tr.is-balance th,
.inv-table tr.is-balance td {
	background: var(--surface-2);
	font-weight: 640;
	border-top: 1px solid var(--arbo-border-strong);
}

.inv-csv-row {
	margin: 0;
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	gap: 0.25rem 0.6rem;
	font-size: 0.86rem;
}

.inv-csv-link,
.inv-page-link {
	display: inline-flex;
	align-items: center;
	min-height: var(--arbo-target);
	color: var(--blue);
	font-weight: 600;
	text-decoration-line: underline;
	text-underline-offset: 0.2em;
}

.inv-csv-link:hover,
.inv-page-link:hover {
	color: var(--blue-hover);
}

.inv-csv-meta {
	color: var(--muted);
	font-size: 0.82rem;
}

.inv-page-link-row {
	margin: 0;
}

@media (max-width: 47.99rem) {
	.inv-chart {
		padding: 0.7rem 0.8rem;
	}
}
</style>
