<script lang="ts">
// "Gewinne und Verluste gegenüber <year>" horizontal diverging bar chart on
// /wahl/<slug>/, right below the ranked result bars.
// Server-rendered static SVG (wide and narrow), zero arithmetic, complete
// without JavaScript and in print, with folded "Übrige" changes in <details>.

import { copy } from "../copy/index.ts";
import { computeElectionChangesLayout, type ElectionChangesLayout } from "../lib/election-changes-layout.ts";
import type { ElectionChangesModel } from "../lib/election-changes-models.ts";
import { formatSignedCount, formatSignedDecimal } from "../lib/format.ts";
import type { Locale } from "../shared/locales.ts";
import TermText from "./TermText.svelte";

interface Props {
	model: ElectionChangesModel;
	locale: Locale;
	dataLang?: string;
}

const { model, locale, dataLang }: Props = $props();
const ct = $derived(copy[locale].charts);

const formatTick = $derived(
	model.scaleMode === "points"
		? (v: number) => (v === 0 ? "0" : formatSignedDecimal(v, locale))
		: (v: number) => (v === 0 ? "0" : formatSignedCount(v, locale)),
);
const unitLabel = $derived(model.scaleMode === "points" ? ct.glAxisPointsUnit : ct.glAxisVotesUnit);

const wideLayout = $derived(
	model.hasComparison && model.hasChartBars
		? computeElectionChangesLayout(model.rows, {
				mode: "wide",
				width: 780,
				scaleMode: model.scaleMode,
				unitLabel,
				formatTick,
			})
		: null,
);

const narrowLayout = $derived(
	model.hasComparison && model.hasChartBars
		? computeElectionChangesLayout(model.rows, {
				mode: "narrow",
				width: 320,
				scaleMode: model.scaleMode,
				unitLabel,
				formatTick,
			})
		: null,
);
</script>

{#snippet renderDivergingSvg(layout: ElectionChangesLayout, cssClass: string, descId: string)}
	{@const summaryText = layout.rows.map((r) => r.ariaLabel).join("; ")}
	<svg
		class={`ec-svg ${cssClass}`}
		viewBox={`0 0 ${layout.width} ${layout.height}`}
		role="img"
		aria-label={model.chartAriaLabel}
		aria-describedby={descId}
	>
		<desc id={descId}>{summaryText}</desc>

		<g class="ec-grid" aria-hidden="true">
			{#each layout.ticks as tick (tick.value)}
				<line
					class="ec-grid-line"
					class:ec-zero-line={tick.value === 0}
					x1={tick.x}
					x2={tick.x}
					y1={layout.plotTop}
					y2={layout.plotBottom}
				/>
				<text class="ec-axis-tick tnum" x={tick.x} y={layout.axisTickY} text-anchor={tick.anchor}>{tick.label}</text>
			{/each}
			<text class="ec-axis-dir" x={layout.dirLostX} y={layout.dirLabelY} text-anchor="end">{ct.ecDirectionLost}</text>
			<text class="ec-axis-dir" x={layout.dirGainedX} y={layout.dirLabelY} text-anchor="start">
				{ct.ecDirectionGained}
			</text>
		</g>

		<g class="ec-rows">
			{#each layout.rows as row (row.id)}
				<g class={`ec-row ${row.colourClass}`} data-ec-row={row.id}>
					{#each row.nameLines as line, lineIdx (lineIdx)}
						<text class="ec-name" lang={dataLang} x={row.nameX} y={row.nameLineYs[lineIdx]} text-anchor="start">
							<title>{row.fullName}</title>
							{line}
						</text>
					{/each}

					{#if row.status === "value"}
						{#if row.isZeroValue}
							<rect
								class="ec-bar ec-zero-pill"
								x={layout.zeroBarX}
								y={row.barTop}
								width={layout.zeroBarW}
								height={row.barHeight}
								rx="1.5"
							/>
						{:else}
							<path class="ec-bar" d={row.barPath} />
						{/if}

						{#if layout.mode === "wide"}
							{#if row.stackedValue && row.secondaryText}
								<text class="ec-val-primary tnum" x={row.valueX} y={row.valueY} text-anchor={row.valueAnchor}>
									{row.primaryText}
								</text>
								<text class="ec-val-secondary tnum" x={row.secondaryX} y={row.secondaryY} text-anchor={row.valueAnchor}>
									{row.secondaryText}
								</text>
							{:else}
								<text class="ec-val-primary tnum" x={row.valueX} y={row.valueY} text-anchor={row.valueAnchor}>
									{row.primaryText}{#if row.secondaryText}
										<tspan class="ec-val-secondary" dx="6">{row.secondaryText}</tspan>
									{/if}
								</text>
							{/if}
						{:else}
							<text class="ec-val-primary tnum" x={row.valueX} y={row.valueY} text-anchor={row.valueAnchor}>
								{row.primaryText}{#if row.secondaryText}
									<tspan class="ec-val-secondary" dx="5">{row.secondaryText}</tspan>
								{/if}
							</text>
						{/if}
					{:else if layout.mode === "wide"}
						<rect
							class="ec-status-pill"
							x={row.statusPillX}
							y={row.statusPillY}
							width={row.statusPillW}
							height={row.statusPillH}
							rx="4"
						/>
						<text
							class="ec-status-word"
							class:tnum={row.status === "votes_only"}
							x={row.valueX}
							y={row.valueY}
							text-anchor="middle"
						>
							{row.statusWord}
						</text>
					{:else}
						<text
							class="ec-status-word"
							class:tnum={row.status === "votes_only"}
							x={row.valueX}
							y={row.valueY}
							text-anchor={row.valueAnchor}
						>
							{row.statusWord}
						</text>
					{/if}
				</g>
			{/each}
		</g>
	</svg>
{/snippet}

<article class="ec-card arbo-surface" data-election-changes>
	<div class="ec-head">
		<h2 class="display-md">{model.heading}</h2>
		{#if model.hasComparison && model.leadText}
			<p class="ec-lead">
				{#if model.leadSegments}
					<TermText segments={model.leadSegments} />
				{:else}
					{model.leadText}
				{/if}
			</p>
		{/if}
	</div>

	{#if !model.hasComparison}
		<p class="ec-empty-reason" data-election-changes-empty>
			{#if model.noComparisonReasonSegments}
				<TermText segments={model.noComparisonReasonSegments} />
			{:else}
				{model.noComparisonReason}
			{/if}
		</p>
	{:else}
		{#if wideLayout && narrowLayout}
			<div class="ec-chart-wrap" data-election-changes-chart>
				{@render renderDivergingSvg(wideLayout, "ec-svg-wide", "ec-wide-desc")}
				{@render renderDivergingSvg(narrowLayout, "ec-svg-narrow", "ec-narrow-desc")}
			</div>
		{/if}

		{#if model.reasons.length > 0}
			<div class="breaks-panel ec-reasons" data-election-changes-reasons>
				<p class="breaks-heading">{ct.ecReasonsHeading}</p>
				<ul class="breaks-list">
					{#each model.reasons as item (item.key)}
						<li class="break-item">
							<span class="break-text">
								{#if !item.isShared && item.partyLabels.length > 0}
									<strong lang={dataLang}>{`${item.partyLabels.join(", ")}:`}</strong>{" "}
								{/if}
								{#if item.reasonSegments}
									<TermText segments={item.reasonSegments} />
								{:else}
									{item.reason}
								{/if}
							</span>
						</li>
					{/each}
				</ul>
			</div>
		{/if}

		{#if model.foldedRows.length > 0 && model.foldedToggleLabel}
			<details class="folded-box ec-folded" data-election-changes-folded>
				<summary class="folded-summary">
					<span class="folded-swatch" aria-hidden="true"></span>
					<span>{model.foldedToggleLabel}</span>
				</summary>
				<div class="ec-folded-body">
					<p class="ec-folded-lead">
						{#if model.foldedLeadSegments}
							<TermText segments={model.foldedLeadSegments} />
						{:else}
							{ct.ecFoldedLead}
						{/if}
					</p>
					<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
					<!-- biome-ignore lint/a11y/noNoninteractiveTabindex: keyboard-scrollable table region (WCAG 2.1.1) -->
					<section class="table-wrap" tabindex="0" aria-label={ct.ecFoldedAria}>
						<table class="data-table tnum">
							<thead>
								<tr>
									<th scope="col">{ct.ecColParty}</th>
									<th scope="col" class="col-num">{ct.ecColPoints}</th>
									<th scope="col" class="col-num">{ct.ecColVotes}</th>
									<th scope="col">{ct.ecColNote}</th>
								</tr>
							</thead>
							<tbody>
								{#each model.foldedRows as row (row.id)}
									<tr data-ec-folded-row>
										<th scope="row" title={row.fullName !== row.shortName ? row.fullName : undefined}>
											<span class="party-cell">
												<span class={`party-dot ${row.colourClass}`} aria-hidden="true"></span>
												<span lang={dataLang}>{row.shortName}</span>
											</span>
										</th>
										<td class="cell-num">{row.pointsText}</td>
										<td class="cell-num">{row.votesText}</td>
										<td class="ec-folded-note">
											{#if row.reasonSegments}
												<TermText segments={row.reasonSegments} />
											{:else if row.reason}
												{row.reason}
											{:else}
												{ct.readoutNoChange}
											{/if}
										</td>
									</tr>
								{/each}
							</tbody>
						</table>
					</section>
				</div>
			</details>
		{/if}
	{/if}
</article>
