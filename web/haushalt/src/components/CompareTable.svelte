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
			amountCorrected?: boolean;
			/** Basis word shown when year-before has only the other basis (rule 2, no diff). */
			basisWord: string | null;
			diffShort: string | null;
			diffExact: string | null;
			diffPct: string | null;
			diffHeldBack: boolean;
			diffCorrected?: boolean;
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
	currentCorrected?: boolean;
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
	correctedAlt?: string;
	correctedNotes?: readonly string[];
	rows: readonly CompareRow[];
	csvHref?: string;
	csvFileName?: string;
	csvLabel?: string;
	csvMeta?: string;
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
	correctedAlt = "",
	correctedNotes = [],
	rows,
	csvHref,
	csvFileName,
	csvLabel,
	csvMeta,
}: Props = $props();
</script>

<div id={sectionId} class="compare-section" data-compare-section>
	<details class="compare-details" data-compare-details>
		<summary class="compare-summary">{heading}</summary>
		<div class="compare-body">
			<p
				class="compare-table-caption"
				data-table-caption
				aria-hidden={heldBackNotes.length === 0 && correctedNotes.length === 0 ? "true" : undefined}
			>
				{#if heldBackNotes.length === 0 && correctedNotes.length === 0}
					{caption}
				{:else}
					<span aria-hidden="true">{caption}</span>
				{/if}
				{#if heldBackNotes.length > 0}
					<span class="cap-held-back" data-held-back-mark>
						{" "}
						<span aria-hidden="true">⚠</span>
						<span class="sr-only"> {heldBackShortAlt}:</span> {heldBackNotes.join("; ")}
					</span>
				{/if}
				{#if correctedNotes.length > 0}
					<span class="cap-corrected" data-corrected-mark>
						{" "}
						<span aria-hidden="true">*</span>
						<span class="sr-only"> {correctedAlt}:</span> {correctedNotes.join("; ")}
					</span>
				{/if}
			</p>
			<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
			<!-- biome-ignore lint/a11y/noNoninteractiveTabindex: keyboard-focusable table container (WCAG 2.1.1) -->
			<section class="compare-table-wrap arbo-surface" tabindex="0" aria-label={regionLabel}>
				<table class="compare-table tnum" data-compare-table>
					<caption class="sr-only">
						{caption}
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
										{#if row.currentCorrected}
											<span class="corrected-mark" data-corrected-mark>
												{" "}
												<span aria-hidden="true">*</span>
												<span class="sr-only"> {correctedAlt}</span>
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
											{#if row.otherBasis.amountCorrected}
												<span class="corrected-mark" data-corrected-mark>
													{" "}
													<span aria-hidden="true">*</span>
													<span class="sr-only"> {correctedAlt}</span>
												</span>
											{/if}
											{#if row.otherBasis.diffPct}
												<span class="cmp-pct" data-compare-diff title={row.otherBasis.diffExact ?? undefined}>
													{" "}({row.otherBasis.diffPct})
												</span>
												{#if row.otherBasis.diffCorrected && !row.otherBasis.amountCorrected}
													<span class="corrected-mark" data-corrected-mark>
														{" "}
														<span aria-hidden="true">*</span>
														<span class="sr-only"> {correctedAlt}</span>
													</span>
												{/if}
											{:else if row.otherBasis.diffShort && row.otherBasis.diffExact === null}
												<span class="cmp-pct" data-compare-diff> ({row.otherBasis.diffShort})</span>
												{#if row.otherBasis.diffCorrected && !row.otherBasis.amountCorrected}
													<span class="corrected-mark" data-corrected-mark>
														{" "}
														<span aria-hidden="true">*</span>
														<span class="sr-only"> {correctedAlt}</span>
													</span>
												{/if}
											{:else if row.otherBasis.diffHeldBack}
												<span class="held-back-mark" data-held-back-mark>
													{" "}
													<span aria-hidden="true">⚠</span>
													<span class="sr-only"> {heldBackDiffAlt}</span>
												</span>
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
										{#if row.prevYear.amountCorrected}
											<span class="corrected-mark" data-corrected-mark>
												{" "}
												<span aria-hidden="true">*</span>
												<span class="sr-only"> {correctedAlt}</span>
											</span>
										{/if}
										{#if row.prevYear.diffPct}
											<span class="cmp-pct" data-compare-diff title={row.prevYear.diffExact ?? undefined}>
												{" "}({row.prevYear.diffPct})
											</span>
											{#if row.prevYear.diffCorrected && !row.prevYear.amountCorrected}
												<span class="corrected-mark" data-corrected-mark>
													{" "}
													<span aria-hidden="true">*</span>
													<span class="sr-only"> {correctedAlt}</span>
												</span>
											{/if}
										{:else if row.prevYear.diffShort && row.prevYear.diffExact === null}
											<span class="cmp-pct" data-compare-diff> ({row.prevYear.diffShort})</span>
											{#if row.prevYear.diffCorrected && !row.prevYear.amountCorrected}
												<span class="corrected-mark" data-corrected-mark>
													{" "}
													<span aria-hidden="true">*</span>
													<span class="sr-only"> {correctedAlt}</span>
												</span>
											{/if}
										{:else if row.prevYear.diffHeldBack}
											<span class="held-back-mark" data-held-back-mark>
												{" "}
												<span aria-hidden="true">⚠</span>
												<span class="sr-only"> {heldBackDiffAlt}</span>
											</span>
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

			{#if csvHref && csvFileName && csvLabel}
				<p class="cmp-csv-row">
					<a class="cmp-csv-link" href={csvHref} download={csvFileName} data-compare-csv>{csvLabel}</a>
					{#if csvMeta}
						<span class="cmp-csv-meta">{csvMeta}</span>
					{/if}
				</p>
			{/if}
		</div>
	</details>
</div>

<style>
.compare-section {
	display: grid;
	gap: 0.75rem;
	min-width: 0;
}

.compare-details {
	border: 1px solid var(--arbo-hairline);
	border-radius: var(--radius);
	background: var(--surface-2);
	padding: 0.2rem 1rem;
	min-width: 0;
}

.compare-details[open] {
	padding-bottom: 1rem;
}

.compare-summary {
	display: flex;
	align-items: center;
	gap: 0.45rem;
	min-height: var(--arbo-target);
	font-size: 0.94rem;
	font-weight: 600;
	color: var(--blue);
	cursor: pointer;
}

.compare-summary:hover {
	color: var(--blue-hover);
}

.compare-body {
	display: grid;
	gap: 0.75rem;
	margin-top: 0.5rem;
	min-width: 0;
}

.cmp-csv-row {
	margin: 0;
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 0.35rem 0.65rem;
	font-size: 0.86rem;
	color: var(--muted);
}

.cmp-csv-link {
	display: inline-flex;
	align-items: center;
	min-height: var(--arbo-target);
	color: var(--blue);
	font-weight: 600;
	text-decoration-line: underline;
	text-underline-offset: 0.2em;
}

.cmp-csv-link:hover {
	color: var(--blue-hover);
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

.compare-table-caption {
	margin: 0;
	font-size: 0.88rem;
	color: var(--muted);
}

.cap-held-back {
	color: var(--hh-held-back);
	font-weight: 600;
}

.cap-corrected,
.corrected-mark {
	color: var(--hh-corrected);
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
	color: var(--hh-held-back);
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
