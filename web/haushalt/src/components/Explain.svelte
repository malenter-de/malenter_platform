<script lang="ts">
// Build-time rendered explanation section ("Was steckt dahinter?" /
// "What is behind this figure?"): expense composition, coverage, year-on-year
// change with kind and child contributions, and the six-row result bridge.
// Ships no JavaScript and imports no catalogue, locale module, or formatter.

export interface ExplainAmount {
	short: string;
	exact: string;
}

export type InlineSegment = { kind: "text"; value: string } | { kind: "amount"; short: string; exact: string };

export interface ExplainCompositionItem {
	everydayName: string;
	everydayLang?: string;
	printedLabel?: string;
	printedLabelLang?: string;
	amount: ExplainAmount;
	shareLabel?: string;
}

export interface ExplainCoverageItem {
	everydayName: string;
	everydayLang?: string;
	printedLabel?: string;
	printedLabelLang?: string;
	amount: ExplainAmount;
	isGeneralFunds: boolean;
}

export interface ExplainKindMover {
	everydayName: string;
	everydayLang?: string;
	printedLabel?: string;
	printedLabelLang?: string;
	amount: ExplainAmount;
	isOther: boolean;
}

export interface ExplainChildMover {
	label: string;
	labelLang?: string;
	href?: string;
	amount: ExplainAmount;
}

export interface ExplainChildShift {
	label: string;
	labelLang?: string;
	href?: string;
	detailSegments: InlineSegment[];
}

export interface ExplainBridgeRow {
	kind: string;
	label: string;
	noteSegments: InlineSegment[];
	amount: ExplainAmount;
	isSubtotal: boolean;
	isTotal: boolean;
}

export interface ExplainProps {
	headingId: string;
	heading: string;
	composition: {
		heading: string;
		introSegments: InlineSegment[] | null;
		emptyNote: string | null;
		items: ExplainCompositionItem[];
		zeroOmittedNote: string | null;
	};
	coverage: {
		heading: string;
		summarySegments: InlineSegment[];
		items: ExplainCoverageItem[];
	};
	change: {
		heading: string;
		available: boolean;
		unavailableNote: string | null;
		summarySegments: InlineSegment[];
		kindsLead: string;
		kindMovers: ExplainKindMover[];
		childrenLead: string;
		childMovers: ExplainChildMover[];
		shiftsLead: string;
		childShifts: ExplainChildShift[];
	};
	bridge: {
		heading: string;
		regionLabel: string;
		caption: string;
		colStep: string;
		colAmount: string;
		totalSrPrefix: string;
		rows: ExplainBridgeRow[];
	};
	footnoteText: string;
	footnoteLink: string;
	methodHref: string;
}

const {
	headingId,
	heading,
	composition,
	coverage,
	change,
	bridge,
	footnoteText,
	footnoteLink,
	methodHref,
}: ExplainProps = $props();
</script>

<section class="explain" aria-labelledby={headingId} data-explain>
	<h2 id={headingId} class="display-md">{heading}</h2>

	<div class="explain-parts">
		<div class="explain-part arbo-surface" data-explain-part="composition">
			<h3 class="explain-part-heading">{composition.heading}</h3>
			{#if composition.introSegments}
				<p class="explain-sentence">
					{#each composition.introSegments as seg, idx (idx)}
						{#if seg.kind === "text"}
							{seg.value}
						{:else}
							<span class="amt tnum" title={seg.exact}>
								<span aria-hidden="true">{seg.short}</span>
								<span class="sr-only">{seg.exact}</span>
							</span>
						{/if}
					{/each}
				</p>
			{/if}
			{#if composition.emptyNote}
				<p class="explain-sentence">{composition.emptyNote}</p>
			{/if}
			{#if composition.items.length > 0}
				<ol class="explain-list" data-explain-composition>
					{#each composition.items as item, idx (idx)}
						<li class="explain-row">
							<span class="explain-row-label">
								<span class="kind-name" lang={item.everydayLang}>{item.everydayName}</span>
								{#if item.printedLabel}
									{" "}
									<span class="kind-printed"> (<span lang={item.printedLabelLang}>{item.printedLabel}</span>) </span>
								{/if}
							</span>
							<span class="explain-row-val tnum">
								<span class="amt" title={item.amount.exact}>
									<span aria-hidden="true">{item.amount.short}</span>
									<span class="sr-only">{item.amount.exact}</span>
								</span>
								{#if item.shareLabel}
									<span class="explain-share">{item.shareLabel}</span>
								{/if}
							</span>
						</li>
					{/each}
				</ol>
			{/if}
			{#if composition.zeroOmittedNote}
				<p class="explain-note" data-explain-zero-note>{composition.zeroOmittedNote}</p>
			{/if}
		</div>

		<div class="explain-part arbo-surface" data-explain-part="coverage">
			<h3 class="explain-part-heading">{coverage.heading}</h3>
			<p class="explain-sentence" data-explain-coverage-summary>
				{#each coverage.summarySegments as seg, idx (idx)}
					{#if seg.kind === "text"}
						{seg.value}
					{:else}
						<span class="amt tnum" title={seg.exact}>
							<span aria-hidden="true">{seg.short}</span>
							<span class="sr-only">{seg.exact}</span>
						</span>
					{/if}
				{/each}
			</p>
			{#if coverage.items.length > 0}
				<ul class="explain-list" data-explain-coverage>
					{#each coverage.items as item, idx (idx)}
						<li class="explain-row" class:is-general-funds={item.isGeneralFunds}>
							<span class="explain-row-label">
								<span class="kind-name" lang={item.everydayLang}>{item.everydayName}</span>
								{#if item.printedLabel}
									{" "}
									<span class="kind-printed"> (<span lang={item.printedLabelLang}>{item.printedLabel}</span>) </span>
								{/if}
							</span>
							<span class="explain-row-val tnum">
								<span class="amt" title={item.amount.exact}>
									<span aria-hidden="true">{item.amount.short}</span>
									<span class="sr-only">{item.amount.exact}</span>
								</span>
							</span>
						</li>
					{/each}
				</ul>
			{/if}
		</div>

		<div class="explain-part arbo-surface" data-explain-part="change">
			<h3 class="explain-part-heading">{change.heading}</h3>
			{#if !change.available && change.unavailableNote}
				<p class="explain-sentence" data-explain-change-unavailable>{change.unavailableNote}</p>
			{:else}
				<p class="explain-sentence" data-explain-change-summary>
					{#each change.summarySegments as seg, idx (idx)}
						{#if seg.kind === "text"}
							{seg.value}
						{:else}
							<span class="amt tnum" title={seg.exact}>
								<span aria-hidden="true">{seg.short}</span>
								<span class="sr-only">{seg.exact}</span>
							</span>
						{/if}
					{/each}
				</p>

				{#if change.kindMovers.length > 0}
					<div class="explain-subblock">
						<p class="explain-subhead">{change.kindsLead}</p>
						<ul class="explain-list" data-explain-kind-movers>
							{#each change.kindMovers as item, idx (idx)}
								<li class="explain-row" class:is-other={item.isOther} data-kind-mover={item.isOther ? "other" : "kind"}>
									<span class="explain-row-label">
										<span class="kind-name" lang={item.everydayLang}>{item.everydayName}</span>
										{#if item.printedLabel}
											{" "}
											<span class="kind-printed">
												(<span lang={item.printedLabelLang}>{item.printedLabel}</span>)
											</span>
										{/if}
									</span>
									<span class="explain-row-val tnum">
										<span class="amt" title={item.amount.exact}>
											<span aria-hidden="true">{item.amount.short}</span>
											<span class="sr-only">{item.amount.exact}</span>
										</span>
									</span>
								</li>
							{/each}
						</ul>
					</div>
				{/if}

				{#if change.childMovers.length > 0}
					<div class="explain-subblock">
						<p class="explain-subhead">{change.childrenLead}</p>
						<ul class="explain-list" data-explain-child-movers>
							{#each change.childMovers as child, idx (idx)}
								<li class="explain-row">
									<span class="explain-row-label">
										{#if child.href}
											<a class="explain-link" href={child.href} lang={child.labelLang}>{child.label}</a>
										{:else}
											<span class="kind-name" lang={child.labelLang}>{child.label}</span>
										{/if}
									</span>
									<span class="explain-row-val tnum">
										<span class="amt" title={child.amount.exact}>
											<span aria-hidden="true">{child.amount.short}</span>
											<span class="sr-only">{child.amount.exact}</span>
										</span>
									</span>
								</li>
							{/each}
						</ul>
					</div>
				{/if}

				{#if change.childShifts.length > 0}
					<div class="explain-subblock">
						<p class="explain-subhead">{change.shiftsLead}</p>
						<ul class="explain-list" data-explain-child-shifts>
							{#each change.childShifts as shift, idx (idx)}
								<li class="explain-row explain-shift-row">
									<span class="explain-row-label">
										{#if shift.href}
											<a class="explain-link" href={shift.href} lang={shift.labelLang}>{shift.label}</a>
										{:else}
											<span class="kind-name" lang={shift.labelLang}>{shift.label}</span>
										{/if}
									</span>
									<span class="explain-shift-detail">
										{#each shift.detailSegments as seg, sIdx (sIdx)}
											{#if seg.kind === "text"}
												{seg.value}
											{:else}
												<span class="amt tnum" title={seg.exact}>
													<span aria-hidden="true">{seg.short}</span>
													<span class="sr-only">{seg.exact}</span>
												</span>
											{/if}
										{/each}
									</span>
								</li>
							{/each}
						</ul>
					</div>
				{/if}
			{/if}
		</div>

		<div class="explain-part arbo-surface" data-explain-part="bridge">
			<h3 class="explain-part-heading">{bridge.heading}</h3>
			<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
			<!-- biome-ignore lint/a11y/noNoninteractiveTabindex: keyboard-focusable scroll region so narrow viewports can scroll the table without a pointer -->
			<section class="explain-table-wrap" tabindex="0" aria-label={bridge.regionLabel}>
				<table class="explain-table tnum" data-explain-bridge>
					<caption>
						{bridge.caption}
					</caption>
					<thead>
						<tr>
							<th scope="col" class="col-step">{bridge.colStep}</th>
							<th scope="col" class="col-num">{bridge.colAmount}</th>
						</tr>
					</thead>
					<tbody>
						{#each bridge.rows as row (row.kind)}
							<tr class:is-subtotal={row.isSubtotal} class:is-total={row.isTotal} data-bridge-row={row.kind}>
								<th scope="row" class="cell-step">
									{#if row.isTotal}
										<span class="sr-only">{bridge.totalSrPrefix}: </span>
									{/if}
									<span class="bridge-label">{row.label}</span>
									<span class="bridge-note">
										{#each row.noteSegments as seg, nIdx (nIdx)}
											{#if seg.kind === "text"}
												{seg.value}
											{:else}
												<span class="amt tnum" title={seg.exact}>
													<span aria-hidden="true">{seg.short}</span>
													<span class="sr-only">{seg.exact}</span>
												</span>
											{/if}
										{/each}
									</span>
								</th>
								<td class="col-num cell-num">
									<span class="amt" title={row.amount.exact}>
										<span aria-hidden="true">{row.amount.short}</span>
										<span class="sr-only">{row.amount.exact}</span>
									</span>
								</td>
							</tr>
						{/each}
					</tbody>
				</table>
			</section>
		</div>
	</div>

	<p class="explain-footnote" data-explain-footnote>
		{footnoteText}{" "}
		<a class="explain-inline-link" href={methodHref}>{footnoteLink}</a>.
	</p>
</section>

<style>
.explain {
	display: grid;
	gap: 1.25rem;
	min-width: 0;
}

.explain-parts {
	display: grid;
	gap: 1rem;
	min-width: 0;
}

.explain-part {
	padding: 1.15rem 1.25rem;
	display: grid;
	gap: 0.75rem;
	min-width: 0;
}

.explain-part-heading {
	margin: 0;
	font-size: 1.08rem;
	font-weight: 620;
	line-height: 1.3;
	color: var(--ink);
	overflow-wrap: anywhere;
}

.explain-sentence {
	margin: 0;
	font-size: 0.96rem;
	line-height: 1.55;
	color: var(--ink);
	max-width: 68ch;
	overflow-wrap: anywhere;
}

.explain-note {
	margin: 0;
	font-size: 0.88rem;
	line-height: 1.5;
	color: var(--muted);
	max-width: 68ch;
}

.explain-subblock {
	display: grid;
	gap: 0.4rem;
	min-width: 0;
}

.explain-subhead {
	margin: 0;
	font-size: 0.92rem;
	font-weight: 600;
	color: var(--muted);
	max-width: 68ch;
}

.explain-list {
	list-style: none;
	margin: 0;
	padding: 0;
	display: grid;
	min-width: 0;
}

.explain-row {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	justify-content: space-between;
	gap: 0.25rem 0.9rem;
	padding-block: 0.5rem;
	border-top: 1px solid var(--arbo-hairline);
	min-width: 0;
}

.explain-row:first-child {
	border-top: 0;
	padding-top: 0.15rem;
}

.explain-row.is-general-funds,
.explain-row.is-other {
	border-top: 1px solid var(--arbo-border-strong);
}

.explain-row-label {
	min-width: 0;
	flex: 1 1 13rem;
	font-size: 0.94rem;
	line-height: 1.45;
	color: var(--ink);
	overflow-wrap: anywhere;
}

.kind-name {
	font-weight: 560;
	color: var(--ink);
}

.kind-printed {
	color: var(--muted);
	font-weight: 420;
}

.explain-row-val {
	display: inline-flex;
	flex-wrap: wrap;
	align-items: baseline;
	justify-content: flex-end;
	gap: 0.2rem 0.75rem;
	margin-inline-start: auto;
	max-width: 100%;
	font-size: 0.94rem;
}

.amt {
	font-weight: 620;
	color: var(--ink);
}

.explain-share {
	color: var(--muted);
	font-size: 0.88rem;
	min-width: 3.4rem;
	text-align: right;
}

.explain-link {
	display: inline-flex;
	align-items: center;
	min-height: var(--arbo-target);
	color: var(--blue);
	font-weight: 580;
	text-decoration: underline;
	text-underline-offset: 0.2em;
	overflow-wrap: anywhere;
}

.explain-link:hover,
.explain-inline-link:hover {
	color: var(--blue-hover);
}

.explain-shift-row {
	align-items: center;
}

.explain-shift-detail {
	font-size: 0.9rem;
	color: var(--muted);
	overflow-wrap: anywhere;
}

.explain-table-wrap {
	max-width: 100%;
	overflow-x: auto;
	border: 1px solid var(--arbo-border);
	border-radius: var(--radius);
	background: var(--surface);
}

.explain-table {
	border-collapse: collapse;
	width: 100%;
	font-size: 0.92rem;
}

.explain-table caption {
	text-align: left;
	padding: 0.7rem 0.85rem;
	font-size: 0.88rem;
	line-height: 1.45;
	color: var(--muted);
	border-bottom: 1px solid var(--arbo-hairline);
}

.explain-table thead th {
	text-align: left;
	padding: 0.55rem 0.85rem;
	font-size: 0.86rem;
	font-weight: 620;
	color: var(--muted);
	background: var(--surface-2);
	border-bottom: 1px solid var(--arbo-hairline);
}

.explain-table th,
.explain-table td {
	padding: 0.6rem 0.85rem;
	border-top: 1px solid var(--arbo-hairline);
	vertical-align: top;
}

.explain-table tbody tr:first-child th,
.explain-table tbody tr:first-child td {
	border-top: 0;
}

.col-step,
.cell-step {
	text-align: left;
	overflow-wrap: anywhere;
}

.col-num,
.cell-num {
	text-align: right;
	font-size: 0.94rem;
}

.bridge-label {
	display: block;
	font-weight: 580;
	color: var(--ink);
}

.bridge-note {
	display: block;
	margin-top: 0.15rem;
	font-size: 0.86rem;
	font-weight: 420;
	line-height: 1.45;
	color: var(--muted);
}

.explain-table tr.is-subtotal th,
.explain-table tr.is-subtotal td {
	background: var(--surface-2);
	border-top: 1px solid var(--arbo-border-strong);
}

.explain-table tr.is-subtotal .bridge-label {
	font-weight: 640;
}

.explain-table tr.is-total th,
.explain-table tr.is-total td {
	border-top: 2px solid var(--arbo-border-strong);
	background: var(--surface-2);
}

.explain-table tr.is-total .bridge-label,
.explain-table tr.is-total .amt {
	font-weight: 680;
}

.explain-footnote {
	margin: 0;
	font-size: 0.88rem;
	line-height: 1.5;
	color: var(--muted);
	max-width: 68ch;
}

.explain-inline-link {
	color: var(--blue);
	text-decoration: underline;
	text-underline-offset: 0.2em;
}
</style>
