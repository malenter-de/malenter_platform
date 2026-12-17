<script lang="ts">
// Parts comparison section and table on a level page (requirements 4, 5, 6, 7).
// Shows per part: the page's figure, the same year's other basis (when the year
// has both), and the year before. Every rounded amount carries its exact euro
// value in `title` and `.sr-only`; held-back figures and differences carry the
// warning mark (and no percent on affected diffs). Below 48 rem, rows and cells
// switch to `display: block`, and no rule sets a width above 20 rem.
// Imports no catalogue or formatter.

export type CompareCell =
	| {
			comparable: true;
			amountShort: string;
			amountExact: string;
			amountHeldBack: boolean;
			/** Basis word shown when year-before has only the other basis (rule 2, no diff). */
			basisWord: string | null;
			diffShort: string | null;
			diffExact: string | null;
			diffPct: string | null;
			diffHeldBack: boolean;
	  }
	| {
			comparable: false;
			notComparableLabel: string;
			reasonText: string;
	  };

export interface CompareRow {
	id: string;
	label: string;
	labelLang?: string;
	href?: string;
	currentAmountShort: string | null;
	currentAmountExact: string | null;
	currentHeldBack: boolean;
	currentMissingLabel: string;
	currentMissingReason: string | null;
	otherBasis: CompareCell | null;
	prevYear: CompareCell;
}

interface Props {
	sectionId: string;
	heading: string;
	caption: string;
	regionLabel: string;
	colPart: string;
	colCurrent: string;
	colOtherBasis: string | null;
	colPrevYear: string;
	heldBackShortAlt: string;
	heldBackDiffAlt: string;
	heldBackNotes: readonly string[];
	rows: readonly CompareRow[];
}

const {
	sectionId,
	heading,
	caption,
	regionLabel,
	colPart,
	colCurrent,
	colOtherBasis,
	colPrevYear,
	heldBackShortAlt,
	heldBackDiffAlt,
	heldBackNotes,
	rows,
}: Props = $props();

const headingId = $derived(`${sectionId}-heading`);
</script>

<section id={sectionId} class="compare-section" aria-labelledby={headingId} data-compare-section>
	<h2 id={headingId} class="display-md">{heading}</h2>

	<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
	<!-- biome-ignore lint/a11y/noNoninteractiveTabindex: keyboard-focusable table container (WCAG 2.1.1) -->
	<section class="compare-table-wrap arbo-surface" tabindex="0" aria-label={regionLabel}>
		<table class="compare-table tnum" data-compare-table>
			<caption>
				{caption}
				{#if heldBackNotes.length > 0}
					<span class="cap-held-back" data-held-back-mark>
						{" "}
						<span aria-hidden="true">⚠</span>
						<span class="sr-only"> {heldBackShortAlt}:</span> {heldBackNotes.join("; ")}
					</span>
				{/if}
			</caption>
			<thead>
				<tr>
					<th scope="col">{colPart}</th>
					<th scope="col" class="num">{colCurrent}</th>
					{#if colOtherBasis !== null}
						<th scope="col" class="num">{colOtherBasis}</th>
					{/if}
					<th scope="col" class="num">{colPrevYear}</th>
				</tr>
			</thead>
			<tbody>
				{#each rows as row (row.id)}
					<tr data-compare-row={row.id}>
						<th scope="row">
							{#if row.href}
								<a class="part-link" href={row.href} lang={row.labelLang}>{row.label}</a>
							{:else}
								<span lang={row.labelLang}>{row.label}</span>
							{/if}
						</th>

						<td class="num" data-label={colCurrent} data-compare-cell="current">
							{#if row.currentAmountShort && row.currentAmountExact}
								<span class="cmp-amt" title={row.currentAmountExact}>
									<span aria-hidden="true">{row.currentAmountShort}</span>
									<span class="sr-only">{row.currentAmountExact}</span>
								</span>
								{#if row.currentHeldBack}
									<span class="held-back-mark" data-held-back-mark>
										{" "}
										<span aria-hidden="true">⚠</span>
										<span class="sr-only"> {heldBackShortAlt}</span>
									</span>
								{/if}
							{:else}
								<span class="cmp-na">{row.currentMissingLabel}</span>
								{#if row.currentMissingReason}
									<span class="cmp-reason"> ({row.currentMissingReason})</span>
								{/if}
							{/if}
						</td>

						{#if colOtherBasis !== null && row.otherBasis !== null}
							<td class="num" data-label={colOtherBasis} data-compare-cell="other-basis">
								{#if row.otherBasis.comparable}
									<span class="cmp-amt" title={row.otherBasis.amountExact}>
										<span aria-hidden="true">{row.otherBasis.amountShort}</span>
										<span class="sr-only">{row.otherBasis.amountExact}</span>
									</span>
									{#if row.otherBasis.amountHeldBack}
										<span class="held-back-mark" data-held-back-mark>
											{" "}
											<span aria-hidden="true">⚠</span>
											<span class="sr-only"> {heldBackShortAlt}</span>
										</span>
									{/if}
									{#if row.otherBasis.diffShort}
										<span class="cmp-sep" aria-hidden="true"> · </span>
										{#if row.otherBasis.diffExact}
											<span class="cmp-diff" data-compare-diff title={row.otherBasis.diffExact}>
												<span aria-hidden="true">{row.otherBasis.diffShort}</span>
												<span class="sr-only">{row.otherBasis.diffExact}</span>
											</span>
										{:else}
											<span class="cmp-diff-same" data-compare-diff>{row.otherBasis.diffShort}</span>
										{/if}
										{#if row.otherBasis.diffPct}
											<span class="cmp-pct"> ({row.otherBasis.diffPct})</span>
										{/if}
										{#if row.otherBasis.diffHeldBack}
											<span class="held-back-mark" data-held-back-mark>
												{" "}
												<span aria-hidden="true">⚠</span>
												<span class="sr-only"> {heldBackDiffAlt}</span>
											</span>
										{/if}
									{/if}
								{:else}
									<span class="cmp-na">{row.otherBasis.notComparableLabel}</span>
									<span class="cmp-reason"> ({row.otherBasis.reasonText})</span>
								{/if}
							</td>
						{/if}

						<td class="num" data-label={colPrevYear} data-compare-cell="prev-year">
							{#if row.prevYear.comparable}
								<span class="cmp-amt" title={row.prevYear.amountExact}>
									<span aria-hidden="true">{row.prevYear.amountShort}</span>
									<span class="sr-only">{row.prevYear.amountExact}</span>
								</span>
								{#if row.prevYear.basisWord}
									<span class="cmp-basis"> {row.prevYear.basisWord}</span>
								{/if}
								{#if row.prevYear.amountHeldBack}
									<span class="held-back-mark" data-held-back-mark>
										{" "}
										<span aria-hidden="true">⚠</span>
										<span class="sr-only"> {heldBackShortAlt}</span>
									</span>
								{/if}
								{#if row.prevYear.diffShort}
									<span class="cmp-sep" aria-hidden="true"> · </span>
									{#if row.prevYear.diffExact}
										<span class="cmp-diff" data-compare-diff title={row.prevYear.diffExact}>
											<span aria-hidden="true">{row.prevYear.diffShort}</span>
											<span class="sr-only">{row.prevYear.diffExact}</span>
										</span>
									{:else}
										<span class="cmp-diff-same" data-compare-diff>{row.prevYear.diffShort}</span>
									{/if}
									{#if row.prevYear.diffPct}
										<span class="cmp-pct"> ({row.prevYear.diffPct})</span>
									{/if}
									{#if row.prevYear.diffHeldBack}
										<span class="held-back-mark" data-held-back-mark>
											{" "}
											<span aria-hidden="true">⚠</span>
											<span class="sr-only"> {heldBackDiffAlt}</span>
										</span>
									{/if}
								{/if}
							{:else}
								<span class="cmp-na">{row.prevYear.notComparableLabel}</span>
								<span class="cmp-reason"> ({row.prevYear.reasonText})</span>
							{/if}
						</td>
					</tr>
				{/each}
			</tbody>
		</table>
	</section>
</section>

<style>
.compare-section {
	display: grid;
	gap: 1rem;
	min-width: 0;
}

.compare-table-wrap {
	position: relative;
	width: 100%;
	max-width: 100%;
	overflow-x: auto;
}

.compare-table {
	width: 100%;
	border-collapse: collapse;
	font-size: 0.92rem;
}

.compare-table caption {
	text-align: left;
	padding: 0.85rem 1rem 0.65rem;
	font-size: 0.88rem;
	color: var(--muted);
	border-bottom: 1px solid var(--arbo-hairline);
}

.cap-held-back {
	color: var(--arbo-warning-text);
	font-weight: 600;
}

.compare-table th,
.compare-table td {
	padding: 0.65rem 0.9rem;
	border-top: 1px solid var(--arbo-hairline);
	text-align: left;
	vertical-align: middle;
}

.compare-table thead th {
	border-top: 0;
	font-size: 0.82rem;
	font-weight: 620;
	color: var(--muted);
	background: var(--surface-2);
}

.compare-table .num {
	text-align: right;
}

.compare-table tbody th {
	font-weight: 560;
}

.part-link {
	display: inline-flex;
	align-items: center;
	min-height: var(--arbo-target);
	color: var(--blue);
	font-weight: 600;
	text-decoration-line: underline;
	text-underline-offset: 0.2em;
}

.part-link:hover {
	color: var(--blue-hover);
}

.cmp-amt {
	font-weight: 600;
	color: var(--ink);
}

.cmp-diff,
.cmp-diff-same {
	font-weight: 560;
	color: var(--ink);
}

.cmp-sep,
.cmp-pct,
.cmp-basis,
.cmp-na,
.cmp-reason {
	color: var(--muted);
}

.cmp-na {
	font-style: italic;
}

.cmp-reason {
	font-size: 0.84rem;
}

.held-back-mark {
	color: var(--arbo-warning-text);
	font-weight: 600;
}

/* Requirement 7: below 48 rem, stack table rows and cells as blocks with no width > 20 rem. */
@media (max-width: 47.99rem) {
	.compare-table thead {
		position: absolute;
		width: 1px;
		height: 1px;
		overflow: hidden;
		clip-path: inset(50%);
		white-space: nowrap;
	}

	.compare-table tbody,
	.compare-table tr,
	.compare-table th,
	.compare-table td {
		display: block;
	}

	.compare-table tr {
		padding: 0.65rem 0.9rem;
		border-top: 1px solid var(--arbo-hairline);
	}

	.compare-table tbody th,
	.compare-table td {
		padding: 0.25rem 0;
		border-top: 0;
		text-align: left;
	}

	.compare-table .num {
		text-align: left;
	}

	.compare-table td::before {
		content: attr(data-label);
		display: block;
		font-size: 0.78rem;
		font-weight: 600;
		color: var(--muted);
	}
}
</style>
