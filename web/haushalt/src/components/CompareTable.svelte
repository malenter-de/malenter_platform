<script lang="ts">
// Parts comparison section and table on a level page (requirements 4, 5, 6, 7).
// Shows per part: the page's figure, the same year's other basis (when the year
// has both), and the year before. Every rounded amount carries its exact euro
// value in `title` and `.sr-only`; held-back figures and differences carry the
// warning mark (and no percent on affected diffs); corrected comparison tables
// carry a calm notice directly above the table (never a '*' mark at a number).
// Below 48 rem, rows and cells switch to `display: block`, and no rule sets a
// width above 20 rem. Imports no catalogue or formatter.

import type { CompactCorrectionNotice } from "../lib/corrections.ts";
import type { SupplementNoticeData } from "../lib/supplements.ts";

export type CompareCell =
	| {
			comparable: true;
			amountShort: string;
			amountExact: string;
			amountHeldBack: boolean;
			amountCorrected?: boolean;
			/** True when the comparison amount comes from a budget plan's preliminary result column. */
			isProvisional?: boolean;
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
	ariaLabel?: string;
	labelLang?: string;
	printedLabel?: string;
	printedLabelLang?: string;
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
	correctedNotices?: readonly CompactCorrectionNotice[];
	supplementNotice?: SupplementNoticeData | null;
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
	correctedNotices = [],
	supplementNotice = null,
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
			<p class="compare-table-caption" data-table-caption aria-hidden={heldBackNotes.length === 0 ? "true" : undefined}>
				{#if heldBackNotes.length === 0}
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
			</p>
			{#if supplementNotice}
				<div
					class="compare-supplement-notice"
					role="note"
					data-supplement-notice
					data-supplement-scope="lens-compare"
					data-supplement-year={String(supplementNotice.planYear)}
					data-supplement-number={String(supplementNotice.supplementNumber)}
				>
					<p class="compare-supplement-lead" data-supplement-lead>
						{supplementNotice.lead}{#if supplementNotice.originallySummary}
							{" "}<span class="compare-supplement-originally tnum" data-supplement-originally
								>{supplementNotice.originallySummary}</span
							>
						{/if}
					</p>
					{#if supplementNotice.topChanges.length > 0 && !supplementNotice.originallySummary}
						<ul class="compare-supplement-changes tnum" data-supplement-changes>
							{#each supplementNotice.topChanges as item, idx (idx)}
								<li
									class="compare-supplement-change-item"
									data-supplement-derived-item={item.isDerived ? "true" : undefined}
								>
									{#if item.labelLang}
										<span lang={item.labelLang}>{item.formattedLine}</span>
									{:else}
										{item.formattedLine}
									{/if}
								</li>
							{/each}
						</ul>
					{/if}
					{#if supplementNotice.allChanges.length > 0 && supplementNotice.allChangesSummary}
						<details class="compare-supplement-all-details" data-supplement-all-changes data-print-expand>
							<summary class="compare-supplement-all-summary">{supplementNotice.allChangesSummary}</summary>
							<ul class="compare-supplement-changes compare-supplement-all-list tnum">
								{#each supplementNotice.allChanges as item, idx (idx)}
									<li
										class="compare-supplement-change-item"
										data-supplement-derived-item={item.isDerived ? "true" : undefined}
									>
										{#if item.labelLang}
											<span lang={item.labelLang}>{item.formattedLine}</span>
										{:else}
											{item.formattedLine}
										{/if}
									</li>
								{/each}
							</ul>
						</details>
					{/if}
					{#if supplementNotice.derivedNote}
						<p class="compare-supplement-derived" data-supplement-derived>{supplementNotice.derivedNote}</p>
					{/if}
					{#if supplementNotice.links.length > 0}
						<p class="compare-supplement-links" data-supplement-links>
							{#each supplementNotice.links as link (link.kind + link.href)}
								{#if link.external}
									<a
										class="compare-supplement-link"
										href={link.href}
										rel="noopener noreferrer external"
										data-supplement-link={link.kind}
										>{link.label}</a
									>
								{:else}
									<a class="compare-supplement-link" href={link.href} data-supplement-link={link.kind}>{link.label}</a>
								{/if}
							{/each}
						</p>
					{/if}
				</div>
			{/if}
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
										<a class="part-link" href={row.href} lang={row.labelLang} aria-label={row.ariaLabel}>{row.label}</a>
									{:else}
										<span lang={row.labelLang}>{row.label}</span>
									{/if}
									{#if row.printedLabel}
										{" "}
										<span class="part-printed">(<span lang={row.printedLabelLang}>{row.printedLabel}</span>)</span>
									{/if}
								</th>

								<td
									class="num"
									data-label={colCurrent}
									data-compare-cell="current"
									data-corrected={row.currentCorrected ? "true" : undefined}
								>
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
									<td
										class="num"
										data-label={colOtherBasis}
										data-compare-cell="other-basis"
										data-corrected={row.otherBasis.comparable &&
										(row.otherBasis.amountCorrected || row.otherBasis.diffCorrected)
											? "true"
											: undefined}
									>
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
											{#if row.otherBasis.diffPct}
												<span class="cmp-pct" data-compare-diff title={row.otherBasis.diffExact ?? undefined}>
													{" "}({row.otherBasis.diffPct})
												</span>
											{:else if row.otherBasis.diffShort && row.otherBasis.diffExact === null}
												<span class="cmp-pct" data-compare-diff> ({row.otherBasis.diffShort})</span>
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

								<td
									class="num"
									data-label={colPrevYear}
									data-compare-cell="prev-year"
									data-corrected={row.prevYear.comparable &&
									(row.prevYear.amountCorrected || row.prevYear.diffCorrected)
										? "true"
										: undefined}
								>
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
										{#if row.prevYear.diffPct}
											<span class="cmp-pct" data-compare-diff title={row.prevYear.diffExact ?? undefined}>
												{" "}({row.prevYear.diffPct})
											</span>
										{:else if row.prevYear.diffShort && row.prevYear.diffExact === null}
											<span class="cmp-pct" data-compare-diff> ({row.prevYear.diffShort})</span>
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

			{#if correctedNotices.length > 0}
				<details
					class="compare-correction-disclosure"
					data-correction-disclosure
					data-correction-compact
					data-correction-scope="compare-table"
					data-print-expand
				>
					<summary class="compare-correction-summary">
						{correctedNotices[0].prefix.replace(/:$/, "")}
					</summary>
					<div class="compare-correction-notice">
						{#if correctedNotices.length === 1}
							<p class="compare-correction-line">
								<strong class="tnum">{correctedNotices[0].prefix}</strong>{#if correctedNotices[0].changes.length > 0}
									{" "}{#each correctedNotices[0].changes as ch, idx (idx)}
										{#if idx > 0}
											;
										{/if}{#if ch.label}
											<span lang={ch.labelLang}>{ch.label}</span>:
										{/if}{ch.text}
									{/each}{#if correctedNotices[0].moreText}
										; {correctedNotices[0].moreText}
									{/if}
								{/if}{" · "}<a
									class="compare-correction-link"
									href={correctedNotices[0].dataHref}
									aria-label={correctedNotices[0].dataLinkAriaLabel}
									data-correction-data-link
									>{correctedNotices[0].dataLinkLabel}</a
								>
							</p>
						{:else}
							<ul class="compare-correction-list">
								{#each correctedNotices as notice (notice.dataHref + notice.prefix)}
									<li class="compare-correction-line">
										<strong class="tnum">{notice.prefix}</strong>{#if notice.changes.length > 0}
											{" "}{#each notice.changes as ch, idx (idx)}
												{#if idx > 0}
													;
												{/if}{#if ch.label}
													<span lang={ch.labelLang}>{ch.label}</span>:
												{/if}{ch.text}
											{/each}{#if notice.moreText}
												; {notice.moreText}
											{/if}
										{/if}{" · "}<a
											class="compare-correction-link"
											href={notice.dataHref}
											aria-label={notice.dataLinkAriaLabel}
											data-correction-data-link
											>{notice.dataLinkLabel}</a
										>
									</li>
								{/each}
							</ul>
						{/if}
					</div>
				</details>
			{/if}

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

.compare-correction-notice,
.compare-supplement-notice {
	min-width: 0;
	max-width: 100%;
	box-sizing: border-box;
	padding: 0.65rem 0.9rem;
	display: grid;
	grid-template-columns: minmax(0, 1fr);
	gap: 0.35rem;
	background: var(--surface);
	border: 1px solid var(--arbo-hairline);
	border-inline-start: 3px solid var(--arbo-info);
	border-radius: var(--radius);
	font-size: 0.86rem;
	line-height: 1.48;
	color: var(--muted);
	overflow-wrap: break-word;
	hyphens: auto;
}

.compare-correction-list,
.compare-supplement-changes {
	margin: 0;
	padding-inline-start: 1.15rem;
	display: grid;
	grid-template-columns: minmax(0, 1fr);
	gap: 0.3rem;
}

.compare-correction-line,
.compare-supplement-lead,
.compare-supplement-derived,
.compare-supplement-links {
	margin: 0;
	min-width: 0;
}

.compare-supplement-lead {
	color: var(--ink);
}

.compare-supplement-originally {
	color: var(--muted);
	font-weight: 450;
}

.compare-supplement-change-item {
	min-width: 0;
	overflow-wrap: anywhere;
}

.compare-supplement-all-details {
	min-width: 0;
}

.compare-supplement-all-summary {
	display: inline-flex;
	align-items: center;
	min-height: 2rem;
	padding-block: 0.2rem;
	font-size: 0.85rem;
	font-weight: 600;
	color: var(--blue);
	cursor: pointer;
	text-decoration-line: underline;
	text-underline-offset: 0.2em;
}

.compare-supplement-all-list {
	margin-top: 0.35rem;
}

.compare-supplement-derived {
	font-size: 0.82rem;
	color: var(--muted);
}

.compare-supplement-links {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 0.15rem 1rem;
}

.compare-correction-disclosure {
	margin-top: 0.65rem;
	background: var(--surface);
	border: 1px solid var(--arbo-hairline);
	border-inline-start: 3px solid var(--arbo-info);
	border-radius: var(--radius);
	font-size: 0.86rem;
}

.compare-correction-summary {
	display: flex;
	align-items: center;
	gap: 0.4rem;
	min-height: 2.75rem;
	padding: 0.4rem 0.85rem;
	cursor: pointer;
	font-weight: 560;
	color: var(--ink);
	list-style: none;
}

.compare-correction-summary::-webkit-details-marker {
	display: none;
}

.compare-correction-summary::before {
	content: "▸";
	color: var(--muted);
}

.compare-correction-disclosure[open] > .compare-correction-summary::before {
	content: "▾";
}

.compare-correction-line strong {
	color: var(--ink);
	font-weight: 600;
}

.compare-correction-link,
.compare-supplement-link {
	padding-block: 0.2rem;
	color: var(--blue);
	font-weight: 600;
	text-decoration-line: underline;
	text-underline-offset: 0.2em;
}

.compare-supplement-link {
	display: inline-block;
	min-height: 1.5rem;
	padding-block: 0.25rem;
}

.compare-correction-link:hover,
.compare-supplement-link:hover,
.compare-supplement-all-summary:hover {
	color: var(--blue-hover);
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

.part-printed {
	font-weight: 450;
	color: var(--muted);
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
