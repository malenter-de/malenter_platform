<script lang="ts">
// Accessible HTML budget table for one partial plan table of a unit (requirement 8).
// Scrolls inside its own container on small screens, keeps null cells blank, marks
// total rows visually and for screen readers, marks printed German row labels and
// account groups with lang="de" on English pages, and pairs with check verdict and CSV link.
// Imports no catalogue or formatter.

export interface TableColumnHeader {
	roleLabel: string;
	yearLabel: string | null;
	isPlan: boolean;
}

export interface TableRowData {
	row: number;
	item: string | null;
	isTotal: boolean;
	groups: string[];
	label: string;
	labelLang?: string;
	amounts: (string | null)[];
}

interface Props {
	id: string;
	captionTitle: string;
	captionExplainer: string;
	captionMeta: string;
	glossaryHref?: string;
	glossaryLinkLabel?: string;
	rowHeader: string;
	groupsHeader: string;
	labelHeader: string;
	columns: TableColumnHeader[];
	rows: TableRowData[];
	totalSrPrefix: string;
	checkVerdict: string;
	checkKind: "exact" | "rounding";
	csvHref: string;
	csvFileName: string;
	csvLabel: string;
	csvMeta: string;
}

const {
	id,
	captionTitle,
	captionExplainer,
	captionMeta,
	glossaryHref,
	glossaryLinkLabel,
	rowHeader,
	groupsHeader,
	labelHeader,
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

const hasGroups = $derived(rows.some((r) => r.groups.length > 0));
</script>

<div class="table-block" {id} data-budget-table>
	<div class="table-wrap">
		<table class="budget-table tnum">
			<caption>
				<span class="cap-head">
					<span class="cap-title">{captionTitle}</span>
					<span class="cap-meta">{captionMeta}</span>
				</span>
				<span class="cap-explainer">
					{captionExplainer}
					{#if glossaryHref && glossaryLinkLabel}
						{" "}
						<a href={glossaryHref}>{glossaryLinkLabel}</a>
					{/if}
				</span>
			</caption>
			<thead>
				<tr>
					<th scope="col" class="col-row">{rowHeader}</th>
					{#if hasGroups}
						<th scope="col" class="col-groups">{groupsHeader}</th>
					{/if}
					<th scope="col" class="col-label">{labelHeader}</th>
					{#each columns as col, idx (idx)}
						<th scope="col" class="col-amount" class:is-plan={col.isPlan}>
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
					<tr class:is-total={row.isTotal} class:is-item={row.item !== null}>
						<td class="cell-row mono">{row.item !== null ? row.item : row.row}</td>
						{#if hasGroups}
							<td class="cell-groups mono" lang={row.groups.length > 0 ? row.labelLang : undefined}>
								{row.groups.join(", ")}
							</td>
						{/if}
						<th scope="row" class="cell-label">
							{#if row.isTotal}
								<span class="sr-only">{totalSrPrefix}: </span>
							{/if}
							<span lang={row.labelLang}>{row.label}</span>
						</th>
						{#each row.amounts as amount, colIdx (colIdx)}
							<td class="cell-amount" class:is-plan={columns[colIdx]?.isPlan}>{amount ?? ""}</td>
						{/each}
					</tr>
				{/each}
			</tbody>
		</table>
	</div>

	<div class="table-foot">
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

.table-wrap {
	max-width: 100%;
	overflow-x: auto;
	border: 1px solid var(--arbo-border);
	border-radius: var(--radius);
	background: var(--surface);
}

.budget-table {
	border-collapse: collapse;
	width: 100%;
	font-size: 0.9rem;
}

.budget-table caption {
	text-align: left;
	padding: 0.85rem 0.95rem 0.7rem;
	color: var(--ink);
	border-bottom: 1px solid var(--arbo-hairline);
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
	color: var(--blue);
	text-decoration-line: underline;
	text-underline-offset: 0.2em;
}

.budget-table th,
.budget-table td {
	padding: 0.5rem 0.65rem;
	border-top: 1px solid var(--arbo-hairline);
	vertical-align: baseline;
}

.budget-table thead th {
	border-top: 0;
	vertical-align: bottom;
	font-weight: 620;
	color: var(--ink);
	background: var(--surface);
}

.col-row,
.col-groups,
.col-label {
	text-align: left;
}

.col-amount,
.cell-amount {
	text-align: right;
	white-space: nowrap;
}

.th-year {
	display: block;
	font-weight: 650;
}

.th-role {
	display: block;
	font-size: 0.78rem;
	font-weight: 450;
	color: var(--muted);
	white-space: normal;
}

.is-plan {
	background: var(--surface-2);
}

thead th.is-plan .th-role {
	color: var(--ink);
}

.cell-row,
.cell-groups {
	font-size: 0.82rem;
	color: var(--muted);
	white-space: nowrap;
}

.cell-label {
	text-align: left;
	font-weight: 450;
	color: var(--ink);
	min-width: 12rem;
}

tr.is-item .cell-label {
	padding-inline-start: 1.75rem;
	color: var(--muted);
}

tr.is-item .cell-row {
	padding-inline-start: 1.25rem;
}

tr.is-total th,
tr.is-total td {
	font-weight: 680;
	border-top: 2px solid var(--arbo-border-strong);
	color: var(--ink);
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
</style>
