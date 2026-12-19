<script lang="ts">
// Build-time rendered explanation section ("Was steckt dahinter?" /
// "What is behind this figure?"): expense composition, coverage, year-on-year
// change with kind and child contributions, and the result bridge as a compact
// horizontal step chart (Treppenbild) with its six-row table in a closed
// <details> disclosure. Inline glossary terms use native Term popovers.
// Ships no JavaScript and imports no catalogue, locale module, or formatter.

import { scaleLinear } from "d3-scale";
import type { ChartSlot } from "../lib/colours.ts";
import type { TermPopoverData, TermTextSegment } from "../lib/terms.ts";
import Term from "./Term.svelte";

export interface ExplainAmount {
	short: string;
	exact: string;
}

export type InlineSegment =
	| { kind: "text"; value: string }
	| { kind: "amount"; short: string; exact: string }
	| { kind: "term"; term: TermPopoverData };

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
	everydaySegments?: TermTextSegment[];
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

export interface ExplainBridgeSubRow {
	kind: "interest_received" | "interest_paid";
	label: string;
	amount: ExplainAmount;
}

export interface ExplainBridgeRow {
	kind: string;
	label: string;
	labelSegments?: TermTextSegment[];
	noteSegments: InlineSegment[];
	amount: ExplainAmount;
	isSubtotal: boolean;
	isTotal: boolean;
	subRows?: ExplainBridgeSubRow[];
}

export interface ExplainBridgeChartStep {
	kind: "ordinary_income" | "ordinary_expenses" | "financial_result" | "internal_charges" | "result";
	label: string;
	amount: number;
	amountShort: string;
	amountExact: string;
	start: number;
	end: number;
	isTotal: boolean;
}

export interface ExplainBridgeChart {
	idPrefix: string;
	caption: string;
	altSentence: string;
	legendPositive: string;
	legendNegative: string;
	textureClass: "is-actual" | "is-plan";
	textureLegend: string;
	expensesColorSlot: ChartSlot;
	steps: ExplainBridgeChartStep[];
}

export interface ExplainChange {
	heading: string;
	available: boolean;
	unavailableNote: string | null;
	unavailableSegments?: TermTextSegment[] | null;
	summarySegments: InlineSegment[];
	kindsLead: string;
	kindMovers: ExplainKindMover[];
	childrenLead: string;
	childMovers: ExplainChildMover[];
	shiftsLead: string;
	childShifts: ExplainChildShift[];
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
		roundingDiffNote?: string | null;
	} | null;
	coverage: {
		heading: string;
		summarySegments: InlineSegment[];
		items: ExplainCoverageItem[];
	} | null;
	change: ExplainChange | null;
	bridge: {
		sectionId: string;
		heading: string;
		regionLabel: string;
		caption: string;
		tableSummary: string;
		colStep: string;
		colAmount: string;
		totalSrPrefix: string;
		chart: ExplainBridgeChart;
		rows: ExplainBridgeRow[];
		roundingDiffNote?: string | null;
		internalNote?: string;
		internalNoteSegments?: TermTextSegment[];
		internalGlossaryHref?: string;
		internalGlossaryLabel?: string;
		investmentsNote?: string;
		investmentsNoteSegments?: TermTextSegment[];
		investmentsHref?: string;
		investmentsLinkLabel?: string;
	};
	footnoteText: string;
	footnoteSegments?: TermTextSegment[];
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
	footnoteSegments,
	footnoteLink,
	methodHref,
}: ExplainProps = $props();

// Horizontal step chart geometry (desktop 560 units wide; mobile 280 units wide with
// stacked label+amount headers above full-width bars so text stays >= 12 px on 375 px phones).
const WIDTH = 560;
const LABEL_X = 8;
const CHART_X = 142;
const CHART_W = 296;
const VALUE_X = CHART_X + CHART_W + 12;
const ROW_H = 30;
const BAR_H = 16;
const RESULT_GAP = 10;
const PAD_TOP = 20;
const PAD_BOTTOM = 10;

const MOB_WIDTH = 280;
const MOB_CHART_X = 6;
const MOB_CHART_W = 268;
const MOB_ROW_H = 44;
const MOB_BAR_H = 14;
const MOB_RESULT_GAP = 12;
const MOB_PAD_TOP = 18;
const MOB_PAD_BOTTOM = 8;

const r1 = (n: number) => Math.round(n * 10) / 10;

const bridgeLayout = $derived.by(() => {
	const steps = bridge.chart.steps;
	let minVal = 0;
	let maxVal = 0;
	for (const step of steps) {
		if (step.start < minVal) minVal = step.start;
		if (step.end < minVal) minVal = step.end;
		if (step.start > maxVal) maxVal = step.start;
		if (step.end > maxVal) maxVal = step.end;
	}
	if (minVal === maxVal) {
		maxVal = 1;
	}
	const xScale = scaleLinear()
		.domain([minVal, maxVal])
		.range([CHART_X, CHART_X + CHART_W]);
	const xZero = r1(xScale(0));

	let y = PAD_TOP;
	let dividerY: number | null = null;
	const items = steps.map((step) => {
		if (step.isTotal) {
			dividerY = y + RESULT_GAP / 2;
			y += RESULT_GAP;
		}
		const rowY = y;
		const barY = rowY + (ROW_H - BAR_H) / 2;
		const textY = rowY + ROW_H / 2 + 4;
		y += ROW_H;

		const xStart = xScale(step.start);
		const xEnd = xScale(step.end);
		const rawW = Math.abs(xEnd - xStart);
		const isZero = step.amount === 0;
		const barW = isZero ? 0 : Math.max(3, rawW);
		let barX: number;
		if (isZero) {
			barX = xStart;
		} else if (xEnd >= xStart) {
			barX = xStart;
		} else {
			barX = xStart - barW;
		}
		return {
			step,
			rowY,
			barY: r1(barY),
			barBottom: r1(barY + BAR_H),
			textY: r1(textY),
			xStart: r1(xStart),
			xEnd: r1(xEnd),
			barX: r1(barX),
			barW: r1(barW),
			isZero,
		};
	});

	const connectors: { x: number; y1: number; y2: number }[] = [];
	for (let i = 0; i < items.length - 1; i++) {
		const cur = items[i];
		const next = items[i + 1];
		// Connect running balance of step i to step i+1 (for the total result bar, connect to its end value).
		const targetX = next.step.isTotal ? next.xEnd : next.xStart;
		if (Math.abs(cur.xEnd - targetX) <= 1.5) {
			connectors.push({ x: cur.xEnd, y1: cur.barBottom, y2: next.barY });
		}
	}

	const height = y + PAD_BOTTOM;

	// Mobile layout: label (left) + amount (right) on line 1, full-width waterfall bar on line 2.
	const mobScale = scaleLinear()
		.domain([minVal, maxVal])
		.range([MOB_CHART_X, MOB_CHART_X + MOB_CHART_W]);
	const mobXZero = r1(mobScale(0));
	let mobY = MOB_PAD_TOP;
	let mobDividerY: number | null = null;
	const mobItems = steps.map((step) => {
		if (step.isTotal) {
			mobDividerY = mobY + MOB_RESULT_GAP / 2;
			mobY += MOB_RESULT_GAP;
		}
		const rowY = mobY;
		const textY = rowY + 13;
		const barY = rowY + 20;
		mobY += MOB_ROW_H;

		const xStart = mobScale(step.start);
		const xEnd = mobScale(step.end);
		const rawW = Math.abs(xEnd - xStart);
		const isZero = step.amount === 0;
		const barW = isZero ? 0 : Math.max(3, rawW);
		const barX = isZero ? xStart : xEnd >= xStart ? xStart : xStart - barW;
		return {
			step,
			rowY,
			textY: r1(textY),
			barY: r1(barY),
			barBottom: r1(barY + MOB_BAR_H),
			xStart: r1(xStart),
			xEnd: r1(xEnd),
			barX: r1(barX),
			barW: r1(barW),
			isZero,
		};
	});
	const mobConnectors: { x: number; y1: number; y2: number }[] = [];
	for (let i = 0; i < mobItems.length - 1; i++) {
		const cur = mobItems[i];
		const next = mobItems[i + 1];
		const targetX = next.step.isTotal ? next.xEnd : next.xStart;
		if (Math.abs(cur.xEnd - targetX) <= 1.5) {
			mobConnectors.push({ x: cur.xEnd, y1: cur.barBottom, y2: next.barY });
		}
	}
	const mobHeight = mobY + MOB_PAD_BOTTOM;

	return { height, xZero, dividerY, items, connectors, mobHeight, mobXZero, mobDividerY, mobItems, mobConnectors };
});

const bridgeChartTitleId = $derived(`${bridge.chart.idPrefix}-title`);
const bridgeChartDescId = $derived(`${bridge.chart.idPrefix}-desc`);
</script>

{#snippet amountSpan(amt: ExplainAmount)}
	<span class="amt tnum" title={amt.exact}
		><span aria-hidden="true">{amt.short}</span><span class="sr-only">{amt.exact}</span></span
	>
{/snippet}

{#snippet termSegments(segments: readonly TermTextSegment[])}
	{#each segments as seg, idx (idx)}
		{#if seg.kind === "text"}
			{seg.value}
		{:else}
			<Term data={seg.term} />
		{/if}
	{/each}
{/snippet}

{#snippet inlineSegments(segments: readonly InlineSegment[])}
	{#each segments as seg, idx (idx)}
		{#if seg.kind === "text"}
			{seg.value}
		{:else if seg.kind === "term"}
			<Term data={seg.term} />
		{:else}
			{@render amountSpan(seg)}
		{/if}
	{/each}
{/snippet}

<section class="explain" aria-labelledby={headingId} data-explain>
	<h2 id={headingId} class="display-md">{heading}</h2>

	<div class="explain-parts">
		{#if composition}
			<div class="explain-part arbo-surface" data-explain-part="composition">
				<h3 class="explain-part-heading">{composition.heading}</h3>
				{#if composition.introSegments}
					<p class="explain-sentence">{@render inlineSegments(composition.introSegments)}</p>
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
										<span class="kind-printed">(<span lang={item.printedLabelLang}>{item.printedLabel}</span>)</span>
									{/if}
								</span>
								<span class="explain-row-val tnum">
									{@render amountSpan(item.amount)}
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
				{#if composition.roundingDiffNote}
					<p class="explain-note" data-rounding-diff-note>{composition.roundingDiffNote}</p>
				{/if}
			</div>
		{/if}

		{#if coverage}
			<div class="explain-part arbo-surface" data-explain-part="coverage">
				<h3 class="explain-part-heading">{coverage.heading}</h3>
				<p class="explain-sentence" data-explain-coverage-summary>{@render inlineSegments(coverage.summarySegments)}</p>
				{#if coverage.items.length > 0}
					<ul class="explain-list" data-explain-coverage>
						{#each coverage.items as item, idx (idx)}
							<li class="explain-row" class:is-general-funds={item.isGeneralFunds}>
								<span class="explain-row-label">
									<span class="kind-name" lang={item.everydayLang}>
										{#if item.everydaySegments}
											{@render termSegments(item.everydaySegments)}
										{:else}
											{item.everydayName}
										{/if}
									</span>
									{#if item.printedLabel}
										{" "}
										<span class="kind-printed">(<span lang={item.printedLabelLang}>{item.printedLabel}</span>)</span>
									{/if}
								</span>
								<span class="explain-row-val tnum">{@render amountSpan(item.amount)}</span>
							</li>
						{/each}
					</ul>
				{/if}
			</div>
		{/if}

		{#if change}
			<div class="explain-part arbo-surface" data-explain-part="change">
				<h3 class="explain-part-heading">{change.heading}</h3>
				{#if !change.available && change.unavailableNote}
					<p class="explain-sentence" data-explain-change-unavailable>
						{#if change.unavailableSegments}
							{@render termSegments(change.unavailableSegments)}
						{:else}
							{change.unavailableNote}
						{/if}
					</p>
				{:else}
					<p class="explain-sentence" data-explain-change-summary>{@render inlineSegments(change.summarySegments)}</p>

					{#if change.kindMovers.length > 0}
						<div class="explain-subblock">
							<p class="explain-subhead">{change.kindsLead}</p>
							<ul class="explain-list" data-explain-kind-movers>
								{#each change.kindMovers as item, idx (idx)}
									<li
										class="explain-row"
										class:is-other={item.isOther}
										data-kind-mover={item.isOther ? "other" : "kind"}
									>
										<span class="explain-row-label">
											<span class="kind-name" lang={item.everydayLang}>{item.everydayName}</span>
											{#if item.printedLabel}
												{" "}
												<span class="kind-printed"
													>(<span lang={item.printedLabelLang}>{item.printedLabel}</span>)</span
												>
											{/if}
										</span>
										<span class="explain-row-val tnum">{@render amountSpan(item.amount)}</span>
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
										<span class="explain-row-val tnum">{@render amountSpan(child.amount)}</span>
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
										<span class="explain-shift-detail">{@render inlineSegments(shift.detailSegments)}</span>
									</li>
								{/each}
							</ul>
						</div>
					{/if}
				{/if}
			</div>
		{/if}

		<div id={bridge.sectionId} class="explain-part arbo-surface explain-bridge-part" data-explain-part="bridge">
			<h3 class="explain-part-heading">{bridge.heading}</h3>

			<figure class={`bridge-chart slot-${bridge.chart.expensesColorSlot}`} data-bridge-chart>
				<figcaption class="bridge-chart-cap">
					<span class="bridge-cap-title">{bridge.chart.caption}</span>
					<span class="bridge-legend" aria-hidden="true">
						<span class="leg-item"
							><span class={`leg-swatch bridge-leg-pos ${bridge.chart.textureClass}`}></span>{bridge.chart
								.legendPositive}</span
						>
						<span class="leg-item"
							><span class={`leg-swatch bridge-leg-neg ${bridge.chart.textureClass}`}></span>{bridge.chart
								.legendNegative}</span
						>
						<span class="leg-item"
							><span class={`leg-swatch bridge-leg-tex ${bridge.chart.textureClass}`}></span>{bridge.chart
								.textureLegend}</span
						>
					</span>
				</figcaption>

				<svg
					class="bridge-svg bridge-svg-desktop"
					viewBox={`0 0 ${WIDTH} ${bridgeLayout.height}`}
					role="img"
					aria-labelledby={`${bridgeChartTitleId} ${bridgeChartDescId}`}
					data-bridge-svg="desktop"
				>
					<title id={bridgeChartTitleId}>{bridge.chart.caption}</title>
					<desc id={bridgeChartDescId}>{bridge.chart.altSentence}</desc>

					<text class="bridge-zero-lbl tnum" x={bridgeLayout.xZero} y="12" text-anchor="middle">0</text>
					<line
						class="bridge-zero-axis"
						x1={bridgeLayout.xZero}
						x2={bridgeLayout.xZero}
						y1={PAD_TOP - 3}
						y2={bridgeLayout.height - PAD_BOTTOM + 2}
					/>

					{#if bridgeLayout.dividerY !== null}
						<line
							class="bridge-divider"
							x1={LABEL_X}
							x2={WIDTH - 8}
							y1={bridgeLayout.dividerY}
							y2={bridgeLayout.dividerY}
						/>
					{/if}

					{#each bridgeLayout.connectors as conn, cIdx (cIdx)}
						<line class="bridge-connector" x1={conn.x} x2={conn.x} y1={conn.y1} y2={conn.y2} />
					{/each}

					{#each bridgeLayout.items as item (item.step.kind)}
						<g class:is-total-step={item.step.isTotal} data-bridge-step={item.step.kind}>
							<title>{item.step.label}: {item.step.amountExact}</title>
							<text class="bridge-step-lbl" x={LABEL_X} y={item.textY}>{item.step.label}</text>
							<line
								class="bridge-track"
								x1={CHART_X}
								x2={CHART_X + CHART_W}
								y1={item.rowY + ROW_H / 2}
								y2={item.rowY + ROW_H / 2}
							/>
							{#if item.isZero}
								<line
									class="bridge-zero-tick"
									x1={item.xStart}
									x2={item.xStart}
									y1={item.barY + 2}
									y2={item.barBottom - 2}
								/>
							{:else}
								<rect
									class={`bridge-bar ${item.step.amount >= 0 ? "bridge-bar-pos" : "bridge-bar-neg"} ${bridge.chart.textureClass}`}
									x={item.barX}
									y={item.barY}
									width={item.barW}
									height={BAR_H}
									rx="2"
								/>
							{/if}
							<text class="bridge-step-val tnum" x={VALUE_X} y={item.textY}>{item.step.amountShort}</text>
						</g>
					{/each}
				</svg>

				<svg
					class="bridge-svg bridge-svg-mobile"
					viewBox={`0 0 ${MOB_WIDTH} ${bridgeLayout.mobHeight}`}
					role="img"
					aria-labelledby={`${bridgeChartTitleId}-mob ${bridgeChartDescId}-mob`}
					data-bridge-svg="mobile"
				>
					<title id={`${bridgeChartTitleId}-mob`}>{bridge.chart.caption}</title>
					<desc id={`${bridgeChartDescId}-mob`}>{bridge.chart.altSentence}</desc>

					<text class="bridge-zero-lbl tnum" x={bridgeLayout.mobXZero} y="11" text-anchor="middle">0</text>
					<line
						class="bridge-zero-axis"
						x1={bridgeLayout.mobXZero}
						x2={bridgeLayout.mobXZero}
						y1={MOB_PAD_TOP - 3}
						y2={bridgeLayout.mobHeight - MOB_PAD_BOTTOM + 2}
					/>

					{#if bridgeLayout.mobDividerY !== null}
						<line
							class="bridge-divider"
							x1={MOB_CHART_X}
							x2={MOB_CHART_X + MOB_CHART_W}
							y1={bridgeLayout.mobDividerY}
							y2={bridgeLayout.mobDividerY}
						/>
					{/if}

					{#each bridgeLayout.mobConnectors as conn, cIdx (cIdx)}
						<line class="bridge-connector" x1={conn.x} x2={conn.x} y1={conn.y1} y2={conn.y2} />
					{/each}

					{#each bridgeLayout.mobItems as item (item.step.kind)}
						<g class:is-total-step={item.step.isTotal} data-bridge-step={item.step.kind}>
							<title>{item.step.label}: {item.step.amountExact}</title>
							<text class="bridge-step-lbl" x={MOB_CHART_X} y={item.textY}>{item.step.label}</text>
							<text class="bridge-step-val tnum" x={MOB_CHART_X + MOB_CHART_W} y={item.textY} text-anchor="end">
								{item.step.amountShort}
							</text>
							<line
								class="bridge-track"
								x1={MOB_CHART_X}
								x2={MOB_CHART_X + MOB_CHART_W}
								y1={item.barY + MOB_BAR_H / 2}
								y2={item.barY + MOB_BAR_H / 2}
							/>
							{#if item.isZero}
								<line
									class="bridge-zero-tick"
									x1={item.xStart}
									x2={item.xStart}
									y1={item.barY + 2}
									y2={item.barBottom - 2}
								/>
							{:else}
								<rect
									class={`bridge-bar ${item.step.amount >= 0 ? "bridge-bar-pos" : "bridge-bar-neg"} ${bridge.chart.textureClass}`}
									x={item.barX}
									y={item.barY}
									width={item.barW}
									height={MOB_BAR_H}
									rx="2"
								/>
							{/if}
						</g>
					{/each}
				</svg>
			</figure>

			<details class="bridge-table-details" data-bridge-table-details>
				<summary class="bridge-table-summary">{bridge.tableSummary}</summary>
				<div class="bridge-table-panel">
					<p class="bridge-table-caption" aria-hidden="true">{bridge.caption}</p>
					<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
					<!-- biome-ignore lint/a11y/noNoninteractiveTabindex: keyboard-focusable scroll region so narrow viewports can scroll the table without a pointer -->
					<section class="explain-table-wrap" tabindex="0" aria-label={bridge.regionLabel}>
						<table class="explain-table tnum" data-explain-bridge>
							<caption class="sr-only">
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
											<span class="bridge-label">
												{#if row.labelSegments}
													{@render termSegments(row.labelSegments)}
												{:else}
													{row.label}
												{/if}
											</span>
											<span class="bridge-note">{@render inlineSegments(row.noteSegments)}</span>
										</th>
										<td class="col-num cell-num">{@render amountSpan(row.amount)}</td>
									</tr>
									{#if row.subRows}
										{#each row.subRows as sub (sub.kind)}
											<tr class="is-subrow" data-bridge-subrow={sub.kind}>
												<th scope="row" class="cell-step cell-substep">
													<span class="bridge-sublabel">{sub.label}</span>
												</th>
												<td class="col-num cell-num cell-subnum">{@render amountSpan(sub.amount)}</td>
											</tr>
										{/each}
									{/if}
								{/each}
							</tbody>
						</table>
					</section>
				</div>
			</details>

			{#if bridge.roundingDiffNote}
				<p class="explain-note" data-rounding-diff-note>{bridge.roundingDiffNote}</p>
			{/if}

			{#if bridge.internalNote}
				<p class="explain-note" data-bridge-internal-note>
					{#if bridge.internalNoteSegments}
						{@render termSegments(bridge.internalNoteSegments)}
					{:else}
						{bridge.internalNote}
					{/if}{#if bridge.internalGlossaryHref && bridge.internalGlossaryLabel}
						{" "}<a class="explain-inline-link" href={bridge.internalGlossaryHref}>{bridge.internalGlossaryLabel}</a>
					{/if}
				</p>
			{/if}
			{#if bridge.investmentsNote && bridge.investmentsHref && bridge.investmentsLinkLabel}
				<p class="explain-note" data-bridge-investments-note>
					{#if bridge.investmentsNoteSegments}
						{@render termSegments(bridge.investmentsNoteSegments)}
					{:else}
						{bridge.investmentsNote}
					{/if}{" "}
					<a class="explain-inline-link" href={bridge.investmentsHref}>{bridge.investmentsLinkLabel}</a>
				</p>
			{/if}
		</div>
	</div>

	<p class="explain-footnote" data-explain-footnote>
		{#if footnoteSegments}
			{@render termSegments(footnoteSegments)}
		{:else}
			{footnoteText}
		{/if}{" "}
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

.explain-bridge-part {
	scroll-margin-top: 5.5rem;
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

.explain-inline-link {
	display: inline-flex;
	align-items: center;
	min-height: 1.5rem;
	padding-block: 0.15rem;
	color: var(--blue);
	text-decoration-line: underline;
	text-underline-offset: 0.2em;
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

/* Bridge step chart (Treppenbild) */
.bridge-chart {
	margin: 0;
	padding: 0.85rem 1rem;
	border: 1px solid var(--arbo-border);
	border-radius: var(--radius);
	background: var(--surface);
	max-width: 44rem;
	display: grid;
	gap: 0.5rem;
	min-width: 0;
}

.bridge-chart-cap {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	justify-content: space-between;
	gap: 0.3rem 0.85rem;
	font-size: 0.88rem;
	color: var(--ink);
}

.bridge-cap-title {
	font-weight: 600;
}

.bridge-legend {
	display: flex;
	flex-wrap: wrap;
	gap: 0.3rem 0.8rem;
	font-size: 0.78rem;
	color: var(--muted);
}

.leg-item {
	display: inline-flex;
	align-items: center;
	gap: 0.3rem;
}

.leg-swatch {
	display: inline-block;
	width: 0.78rem;
	height: 0.78rem;
	border-radius: 2px;
	flex: none;
}

.bridge-leg-pos {
	--hh-color: var(--hh-income);
}

.bridge-leg-tex {
	--hh-color: var(--ink);
}

.explain :global(.bridge-svg) {
	display: block;
	width: 100%;
	max-width: 100%;
	height: auto;
}

.explain :global(.bridge-svg-mobile) {
	display: none;
}

@media (max-width: 47.99rem) {
	.explain :global(.bridge-svg-desktop) {
		display: none;
	}

	.explain :global(.bridge-svg-mobile) {
		display: block;
	}

	.explain-part {
		padding: 0.85rem 0.9rem;
	}

	.bridge-chart {
		padding: 0.65rem 0.65rem;
	}
}

.explain :global(.bridge-zero-lbl) {
	fill: var(--muted);
	font-family: var(--body);
	font-size: 11px;
}

.explain :global(.bridge-zero-axis) {
	stroke: var(--arbo-border-strong);
	stroke-width: 1.25;
}

.explain :global(.bridge-divider) {
	stroke: var(--arbo-hairline);
	stroke-width: 1;
}

.explain :global(.bridge-connector) {
	stroke: var(--arbo-border-strong);
	stroke-width: 1;
	stroke-dasharray: 3 2;
}

.explain :global(.bridge-track) {
	stroke: var(--arbo-hairline);
	stroke-width: 1;
}

.explain :global(.bridge-zero-tick) {
	stroke: var(--arbo-border-strong);
	stroke-width: 2.5;
	stroke-linecap: round;
}

.explain :global(.bridge-bar-pos) {
	--hh-color: var(--hh-income);
}

.explain :global(.bridge-step-lbl) {
	fill: var(--muted);
	font-family: var(--body);
	font-size: 12px;
	font-weight: 500;
}

.explain :global(.bridge-step-val) {
	fill: var(--ink);
	font-family: var(--body);
	font-size: 12px;
	font-weight: 600;
}

.explain :global(.is-total-step .bridge-step-lbl) {
	fill: var(--ink);
	font-weight: 660;
}

.explain :global(.is-total-step .bridge-step-val) {
	font-weight: 700;
}

.bridge-table-details {
	border: 1px solid var(--arbo-hairline);
	border-radius: var(--radius);
	background: var(--surface-2);
	padding: 0.15rem 0.9rem;
	min-width: 0;
}

.bridge-table-details[open] {
	padding-bottom: 0.9rem;
}

.bridge-table-summary {
	display: flex;
	align-items: center;
	gap: 0.45rem;
	min-height: var(--arbo-target);
	font-size: 0.92rem;
	font-weight: 600;
	color: var(--blue);
	cursor: pointer;
}

.bridge-table-summary:hover {
	color: var(--blue-hover);
}

.bridge-table-panel {
	margin-top: 0.55rem;
	display: grid;
	gap: 0.5rem;
	min-width: 0;
}

.bridge-table-caption {
	margin: 0;
	font-size: 0.88rem;
	line-height: 1.45;
	color: var(--muted);
	max-width: 68ch;
}

.explain-table-wrap {
	position: relative;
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

.explain-table tr.is-subrow th,
.explain-table tr.is-subrow td {
	padding-top: 0.3rem;
	padding-bottom: 0.3rem;
	border-top: 0;
	font-size: 0.86rem;
	color: var(--muted);
}

.cell-substep {
	padding-left: 1.6rem;
}

.bridge-sublabel {
	font-weight: 460;
}

.cell-subnum {
	font-weight: 500;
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

@media (max-width: 47.99rem) {
	.bridge-chart {
		padding: 0.7rem 0.75rem;
	}
}
</style>
