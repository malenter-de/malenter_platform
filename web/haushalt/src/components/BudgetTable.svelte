<script lang="ts">
// Accessible HTML budget table for one partial plan table of a unit (requirement 8).
// Scrolls inside its own container on small screens, keeps null cells blank, marks
// total rows visually and for screen readers, marks printed German row labels and
// account groups with lang="de" on English pages, and pairs with check verdict and CSV link.
// Imports no catalogue or formatter.

import type { TermTextSegment } from "../lib/terms.ts";
import Term from "./Term.svelte";

export interface TableColumnHeader {
	roleLabel: string;
	yearLabel: string | null;
	isActive: boolean;
}

export interface TableRowData {
	row: number | null;
	/** The number as printed when it carries a letter ("35a"). */
	rowText?: string;
	item: string | null;
	breakdown?: boolean | null;
	page?: number;
	isTotal: boolean;
	block?: string;
	groups: string[];
	label: string;
	labelLang?: string;
	amounts: (string | null)[];
}

interface Props {
	id: string;
	captionTitle: string;
	captionExplainer: string;
	captionExplainerSegments?: TermTextSegment[];
	captionMeta: string;
	glossaryHref?: string;
	glossaryLinkLabel?: string;
	rowHeader: string;
	itemHeader?: string;
	groupsHeader: string;
	labelHeader: string;
	pageHeader?: string;
	showPageColumn?: boolean;
	notSummedLabel?: string;
	showEmptyRowsTemplate?: string;
	truncatedLabelNote?: string;
	columns: TableColumnHeader[];
	rows: TableRowData[];
	totalSrPrefix: string;
	checkVerdict?: string | null;
	checkKind?: "exact" | "rounding" | "sums_only" | "unchecked" | null;
	csvHref: string;
	csvFileName: string;
	csvLabel: string;
	csvMeta: string;
}

const {
	id,
	captionTitle,
	captionExplainer,
	captionExplainerSegments,
	captionMeta,
	glossaryHref,
	glossaryLinkLabel,
	rowHeader,
	itemHeader,
	groupsHeader,
	labelHeader,
	pageHeader,
	showPageColumn = false,
	notSummedLabel,
	showEmptyRowsTemplate,
	columns,
	rows,
	totalSrPrefix,
	checkVerdict,
	checkKind,
	csvHref,
	csvFileName,
	csvLabel,
	csvMeta,
}: Props = $props();

const hasItems = $derived(Boolean(itemHeader) && rows.some((r) => r.item !== null));
const hasGroups = $derived(rows.some((r) => r.groups.length > 0));
const hasPages = $derived(Boolean(showPageColumn && pageHeader));

function isAllZeroAmounts(amounts: readonly (string | null)[]): boolean {
	// Strictly 0 in every column (review_1 F3: rows with null / not-reported cells stay visible).
	return amounts.length > 0 && amounts.every((a) => a === "0");
}

const emptyRowFlags = $derived.by(() => {
	// Never fold a parent row when any of its item breakdown rows holds a non-zero value.
	const nonZeroItemRowNumbers = new Set<number>();
	for (const r of rows) {
		if (r.row !== null && r.item !== null && !isAllZeroAmounts(r.amounts)) {
			nonZeroItemRowNumbers.add(r.row);
		}
	}
	// Closing rows (rows 23 & 24, block === "closing") fold together under the
	// empty-row rule if and only if every closing row is 0 in all columns (Req 6).
	const closingRows = rows.filter((r) => r.block === "closing");
	const allClosingEmpty = closingRows.length > 0 && closingRows.every((r) => isAllZeroAmounts(r.amounts));

	return rows.map((r) => {
		if (r.block === "closing") return allClosingEmpty;
		if (r.isTotal) return false;
		if (r.row !== null && r.item === null && nonZeroItemRowNumbers.has(r.row)) return false;
		return isAllZeroAmounts(r.amounts);
	});
});

const emptyRowCount = $derived(emptyRowFlags.filter(Boolean).length);
const showEmptyRowsLabel = $derived(
	emptyRowCount > 0 && showEmptyRowsTemplate ? showEmptyRowsTemplate.replace("{count}", String(emptyRowCount)) : null,
);
const emptyToggleId = $derived(`${id}-show-empty`);
</script>

<div class="table-block" {id} data-budget-table>
	<div class="table-caption-outside" data-table-caption>
		<span class="cap-head" aria-hidden="true">
			<span class="cap-title">{captionTitle}</span>
			<span class="cap-meta">{captionMeta}</span>
		</span>
		<span class="cap-explainer">
			{#if captionExplainerSegments}
				{#each captionExplainerSegments as seg, sIdx (sIdx)}
					{#if seg.kind === "text"}
						{seg.value}
					{:else}
						<Term data={seg.term} />
					{/if}
				{/each}
			{:else}
				{captionExplainer}
			{/if}
			{#if glossaryHref && glossaryLinkLabel}
				{" "}
				<a href={glossaryHref}>{glossaryLinkLabel}</a>
			{/if}
		</span>
	</div>

	<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
	<!-- biome-ignore lint/a11y/noNoninteractiveTabindex: a region that scrolls sideways must take keyboard focus, or a keyboard cannot scroll it (WCAG 2.1.1) -->
	<section class="table-wrap" tabindex="0" aria-label={captionTitle}>
		<table class="budget-table tnum">
			<caption class="sr-only">
				{captionTitle} ({captionMeta})
			</caption>
			<thead>
				<tr>
					<th scope="col" class="col-row">{rowHeader}</th>
					{#if hasItems}
						<th scope="col" class="col-item">{itemHeader}</th>
					{/if}
					{#if hasGroups}
						<th scope="col" class="col-groups">{groupsHeader}</th>
					{/if}
					<th scope="col" class="col-label">{labelHeader}</th>
					{#if hasPages}
						<th scope="col" class="col-page">{pageHeader}</th>
					{/if}
					{#each columns as col, idx (idx)}
						<th
							scope="col"
							class="col-amount"
							class:is-active={col.isActive}
							data-active-col={col.isActive ? "true" : undefined}
						>
							{#if col.yearLabel}
								<span class="th-year">{col.yearLabel}</span>
							{/if}
							<span class="th-role">{col.roleLabel}</span>
						</th>
					{/each}
				</tr>
			</thead>
			<tbody>
				{#each rows as row, rowIdx (rowIdx)}
					<tr
						class:is-total={row.isTotal}
						class:is-item={row.item !== null}
						class:is-non-breakdown={row.breakdown === false}
						class:is-empty-row={emptyRowFlags[rowIdx]}
						data-empty-row={emptyRowFlags[rowIdx] ? "true" : undefined}
					>
						<td class="cell-row mono">{row.rowText ?? row.row ?? ""}</td>
						{#if hasItems}
							<td class="cell-item mono">{row.item ?? ""}</td>
						{/if}
						{#if hasGroups}
							<td class="cell-groups mono" lang={row.groups.length > 0 ? row.labelLang : undefined}>
								{row.groups.join(", ")}
							</td>
						{/if}
						<th scope="row" class="cell-label">
							{#if row.isTotal}
								<span class="sr-only">{totalSrPrefix}: </span>
							{/if}
							{#if row.labelLang}
								<span lang={row.labelLang}>{row.label}</span>
							{:else}
								{row.label}
							{/if}
							{#if row.breakdown === false && notSummedLabel}
								{" "}
								<span class="row-not-summed" data-non-breakdown-tag>({notSummedLabel})</span>
							{/if}
						</th>
						{#if hasPages}
							<td class="cell-page mono">{row.page ?? ""}</td>
						{/if}
						{#each row.amounts as amount, colIdx (colIdx)}
							<td
								class="cell-amount"
								class:is-active={columns[colIdx]?.isActive}
								data-active-col={columns[colIdx]?.isActive ? "true" : undefined}
								class:is-zero={amount === "0"}
							>
								{amount ?? ""}
							</td>
						{/each}
					</tr>
				{/each}
			</tbody>
		</table>
	</section>

	{#if showEmptyRowsLabel}
		<div class="empty-rows-toggle" data-empty-rows-toggle>
			<input type="checkbox" id={emptyToggleId} class="empty-rows-input" data-empty-rows-input>
			<label for={emptyToggleId} class="empty-rows-label">{showEmptyRowsLabel}</label>
		</div>
	{/if}

	<div class="table-foot">
		{#if checkVerdict && checkKind}
			<div class={`verdict verdict-${checkKind}`} role="note">
				<svg viewBox="0 0 20 20" aria-hidden="true" focusable="false">
					<path
						d="M4 10.5l4 4 8-9"
						fill="none"
						stroke="currentColor"
						stroke-width="2.2"
						stroke-linecap="round"
						stroke-linejoin="round"
					/>
				</svg>
				<p>{checkVerdict}</p>
			</div>
		{/if}

		<p class="csv-bar">
			<a class="csv-link" href={csvHref} download={csvFileName}>{csvLabel}</a>
			<span class="csv-meta">{csvMeta}</span>
		</p>
	</div>
</div>

<style>
.table-block {
	display: grid;
	gap: 0.9rem;
	min-width: 0;
}

.truncated-note {
	margin: 0;
	font-size: 0.84rem;
	line-height: 1.45;
	color: var(--muted);
}

.table-wrap {
	position: relative;
	max-width: 100%;
	overflow-x: auto;
	border: 1px solid var(--arbo-border);
	border-radius: var(--radius);
	background: var(--surface);
}

/* Separate borders: with collapsed ones a sticky cell loses its lines
   while the table scrolls under it. */
.budget-table {
	border-collapse: separate;
	border-spacing: 0;
	width: 100%;
	font-size: 0.875rem;
	line-height: 1.4;
}

.table-caption-outside {
	display: grid;
	gap: 0.25rem;
	color: var(--ink);
}

.empty-rows-toggle {
	display: flex;
	align-items: center;
}

.empty-rows-input {
	width: 1.15rem;
	height: 1.15rem;
	margin: 0;
	accent-color: var(--blue);
	cursor: pointer;
}

.empty-rows-label {
	display: inline-flex;
	align-items: center;
	min-height: var(--arbo-target);
	padding-inline-start: 0.5rem;
	font-size: 0.9rem;
	font-weight: 580;
	color: var(--blue);
	cursor: pointer;
}

.empty-rows-label:hover {
	color: var(--blue-hover);
}

/* Fold rows that are 0 in every column until the reader checks the toggle (no JS). */
.table-block:has(.empty-rows-input) :global(tbody tr.is-empty-row) {
	display: none;
}

.table-block:has(.empty-rows-input:checked) :global(tbody tr.is-empty-row) {
	display: table-row;
}

.cap-head {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	gap: 0.2rem 0.65rem;
}

.cap-title {
	font-size: 1.05rem;
	font-weight: 650;
}

.cap-meta {
	font-size: 0.84rem;
	color: var(--muted);
}

.cap-explainer {
	display: block;
	margin-top: 0.3rem;
	font-size: 0.88rem;
	font-weight: 420;
	color: var(--muted);
	max-width: 68ch;
}

.cap-explainer a {
	display: inline-flex;
	align-items: center;
	min-height: 1.5rem;
	padding-block: 0.15rem;
	color: var(--blue);
	text-decoration-line: underline;
	text-underline-offset: 0.2em;
}

.budget-table :global(th),
.budget-table :global(td) {
	padding: 0.42rem 0.55rem;
	border-top: 1px solid var(--arbo-hairline);
	vertical-align: baseline;
	background: var(--surface);
}

.budget-table :global(thead th) {
	vertical-align: bottom;
	padding-block: 0.6rem;
	font-weight: 620;
	color: var(--ink);
	border-bottom: 1px solid var(--arbo-border-strong);
}

.budget-table :global(tbody tr:first-child > *) {
	border-top: 0;
}

.budget-table :global(.col-row),
.budget-table :global(.col-item),
.budget-table :global(.col-groups),
.budget-table :global(.col-label),
.budget-table :global(.col-page) {
	text-align: left;
}

/* Figures: right-aligned, every digit the same width, no unit in the cell
   (the caption names it), so units stand under units and thousands under
   thousands down the whole column. */
.budget-table :global(.col-amount),
.budget-table :global(.cell-amount) {
	text-align: right;
	white-space: nowrap;
	font-variant-numeric: tabular-nums lining-nums;
	font-feature-settings:
		"tnum" 1,
		"lnum" 1;
}

.budget-table :global(.cell-amount) {
	min-width: 5.6rem;
	color: var(--ink);
}

/* A nought is a figure of the plan and stays, but steps back so the
   amounts that are not nought can be found. */
.budget-table :global(.cell-amount.is-zero) {
	color: var(--muted);
	font-weight: 450;
}

.budget-table :global(.th-year) {
	display: block;
	font-weight: 650;
	font-size: 0.95rem;
}

/* A long role ("Verpflichtungsermächtigung") is hyphenated, never cut in
   the middle of a syllable. */
.budget-table :global(.th-role) {
	display: block;
	font-size: 0.76rem;
	font-weight: 450;
	line-height: 1.3;
	color: var(--muted);
	white-space: normal;
	hyphens: auto;
}

.budget-table :global(.is-active) {
	background: var(--surface-2);
}

.budget-table :global(thead th.is-active .th-role) {
	color: var(--ink);
}

.budget-table :global(tbody td.is-active) {
	font-weight: 600;
}

.budget-table :global(.cell-row),
.budget-table :global(.cell-item),
.budget-table :global(.cell-groups),
.budget-table :global(.cell-page) {
	font-size: 0.8rem;
	color: var(--muted);
	white-space: nowrap;
}

.budget-table :global(.row-not-summed) {
	font-size: 0.78rem;
	font-weight: 450;
	color: var(--muted);
}

/* The label stays in place while the figures scroll under it, so a figure
   far to the right can still be read against its row. */
.budget-table :global(.col-label),
.budget-table :global(.cell-label) {
	position: sticky;
	left: 0;
	z-index: 1;
	border-inline-end: 1px solid var(--arbo-hairline);
}

.budget-table :global(.cell-label) {
	text-align: left;
	font-weight: 450;
	color: var(--ink);
	min-width: 15rem;
	max-width: 24rem;
}

.budget-table :global(tr.is-item .cell-label) {
	padding-inline-start: 1.6rem;
	color: var(--muted);
}

.budget-table :global(tr.is-item .cell-row) {
	padding-inline-start: 1.25rem;
}

.budget-table :global(tr.is-total th),
.budget-table :global(tr.is-total td) {
	font-weight: 680;
	border-top: 1px solid var(--arbo-border-strong);
	border-bottom: 1px solid var(--arbo-border-strong);
	color: var(--ink);
}

.budget-table :global(tr.is-total + tr > *) {
	border-top: 0;
}

/* The row under the pointer is marked across its whole width. */
.budget-table :global(tbody tr:hover > *) {
	background: var(--area-soft);
}

.table-foot {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	justify-content: space-between;
	gap: 0.75rem 1.5rem;
}

.verdict {
	display: inline-flex;
	align-items: flex-start;
	gap: 0.5rem;
	padding: 0.55rem 0.85rem;
	border-radius: var(--radius);
	font-size: 0.88rem;
}

.verdict-exact {
	background: var(--arbo-success-soft);
	color: var(--arbo-success-text);
}

.verdict-rounding {
	background: var(--arbo-info-soft);
	color: var(--arbo-info-text);
}

.verdict svg {
	flex: none;
	width: 1.15rem;
	height: 1.15rem;
	margin-top: 0.15rem;
}

.verdict p {
	margin: 0;
}

.csv-bar {
	margin: 0;
	display: inline-flex;
	flex-wrap: wrap;
	align-items: baseline;
	gap: 0.35rem 0.65rem;
	font-size: 0.9rem;
}

.csv-link {
	display: inline-flex;
	align-items: center;
	min-height: var(--arbo-target);
	color: var(--blue);
	font-weight: 600;
	text-decoration-line: underline;
	text-underline-offset: 0.2em;
}

.csv-link:hover {
	color: var(--blue-hover);
}

.csv-meta {
	font-size: 0.82rem;
	color: var(--muted);
}

/* A phone: the row number and the account groups step aside and the label
   narrows, so two or three columns of figures fit beside it. */
@media (max-width: 39.99rem) {
	.budget-table :global(.col-row),
	.budget-table :global(.cell-row),
	.budget-table :global(.col-groups),
	.budget-table :global(.cell-groups) {
		display: none;
	}

	.budget-table {
		font-size: 0.82rem;
	}

	.budget-table :global(th),
	.budget-table :global(td) {
		padding: 0.4rem 0.45rem;
	}

	.budget-table :global(.cell-label) {
		min-width: 9.5rem;
		max-width: 10.5rem;
		hyphens: auto;
		overflow-wrap: break-word;
	}

	.budget-table :global(.cell-amount) {
		min-width: 5.4rem;
	}

	.budget-table :global(tr.is-item .cell-label) {
		padding-inline-start: 0.9rem;
	}
}
</style>
