<script lang="ts">
// Multi-year per-item course (individual taxes, grants, levies, or income-kind
// accounts across released fiscal years): renders one scannable sparkline card
// per item (showing earliest, latest actual and newest plan figures + SVG trend
// with filled actual / outlined plan / dashed planning markers) and a closed
// exact multi-year table with CSV download. Works without JavaScript.
// Pure presentation component: imports no copy catalogue or formatter.
import type { PreparedItemsCourse } from "../lib/items-course.ts";

interface Props {
	idPrefix: string;
	model: PreparedItemsCourse;
}

const { idPrefix, model }: Props = $props();

const SPARK_W = 108;
const SPARK_H = 30;
</script>

<div class="items-course" data-items-course>
	<p class="items-course-lead">{model.lead}</p>

	{#if model.droppedYearsNote}
		<p class="items-course-dropped-note" data-items-course-dropped-note>{model.droppedYearsNote}</p>
	{/if}

	<div class="items-course-legend" data-items-course-legend>
		<span class="leg-item"><span class="leg-dot is-actual" aria-hidden="true"></span>{model.legendActual}</span>
		{#if model.hasAnyPlan}
			<span class="leg-item"><span class="leg-dot is-plan" aria-hidden="true"></span>{model.legendPlan}</span>
		{/if}
		{#if model.hasAnyPlanning}
			<span class="leg-item"><span class="leg-dot is-planning" aria-hidden="true"></span>{model.legendPlanning}</span>
		{/if}
	</div>

	<ul class="items-spark-list" data-items-spark-list>
		{#each model.items as item (item.id)}
			<li
				class={`items-spark-card arbo-surface slot-${item.colorSlot}${item.colorShade ? ` shade-${item.colorShade}` : ""}`}
				data-items-course-item={item.id}
				data-slot={item.colorSlot}
			>
				<div class="item-main">
					<div class="item-head">
						<span class="item-swatch" aria-hidden="true"></span>
						<span class="item-name" lang={item.labelLang}>{item.label}</span>
						{#if item.itemCode}
							<span class="item-code mono">{item.itemCode}</span>
						{/if}
					</div>
					<div class="item-summary tnum">
						{#each item.summaryEntries as entry, idx (entry.year)}
							{#if idx > 0}
								<span class="item-sep" aria-hidden="true"> · </span>
							{/if}
							<span
								class={`item-fig${entry.isOriginal ? " is-original" : ""}`}
								data-original-before-supplement={entry.isOriginal ? "true" : undefined}
							>
								<span class="item-fig-lbl">{entry.label}:</span>{" "}
								<span class="item-fig-amt" title={entry.amountExact}>
									<span aria-hidden="true">{entry.amountShort}</span>
									<span class="sr-only">{entry.amountExact}</span>
								</span>
							</span>
						{/each}
					</div>
				</div>

				{#if item.sparkPoints.length > 0}
					<svg
						class={`item-spark slot-${item.colorSlot}${item.colorShade ? ` shade-${item.colorShade}` : ""}`}
						viewBox={`0 0 ${SPARK_W} ${SPARK_H}`}
						role="img"
						aria-labelledby={`${idPrefix}-spark-${item.id}`}
						data-item-spark={item.id}
					>
						<title id={`${idPrefix}-spark-${item.id}`}>{item.sparkAlt}</title>
						{#each item.sparkPaths as d, pIdx (pIdx)}
							<path class="spark-line" {d} fill="none" />
						{/each}
						{#each item.sparkPoints as pt (pt.fiscalYear)}
							<circle
								class={`spark-pt is-${pt.basis}`}
								data-point-year={pt.fiscalYear}
								data-point-basis={pt.basis}
								cx={pt.x}
								cy={pt.y}
								r="3.2"
							/>
						{/each}
					</svg>
				{/if}
			</li>
		{/each}
	</ul>

	<details class="items-table-details" data-items-course-details>
		<summary class="items-table-summary">{model.tableSummary}</summary>
		<div class="items-table-panel">
			<p class="items-table-caption" aria-hidden="true">{model.tableCaption}</p>
			<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
			<!-- biome-ignore lint/a11y/noNoninteractiveTabindex: keyboard-focusable scroll region for narrow viewports (WCAG 2.1.1) -->
			<section class="items-table-scroll" aria-label={model.tableRegionLabel} tabindex="0">
				<table class="items-table tnum" data-items-course-table>
					<caption class="sr-only">
						{model.tableCaption}
					</caption>
					<thead>
						<tr>
							<th scope="col" class="col-pos">{model.colPosition}</th>
							{#if model.showAccountCol}
								<th scope="col" class="col-acc">{model.colAccount}</th>
							{/if}
							{#each model.years as yr (`${yr.year}-${yr.basis}`)}
								<th
									scope="col"
									class={`col-num${yr.isCurrentYear ? " is-current-year" : ""}${yr.basis === "original" ? " is-original" : ""}`}
									data-year-col={yr.year}
									data-year-basis={yr.basis}
									data-original-before-supplement={yr.basis === "original" ? "true" : undefined}
									data-year-rounded={yr.isRounded ? "true" : undefined}
									aria-label={yr.basisShort !== yr.basisLabel || yr.isRounded
										? `${yr.year} (${yr.basisLabel}${yr.isRounded && yr.roundedShort ? `, ${yr.roundedShort}` : ""})`
										: undefined}
								>
									<span class="yr-num">{yr.year}</span>{" "}
									<span class={`yr-basis is-${yr.basis}`}>{yr.basisShort}</span>
									{#if yr.isRounded && yr.roundedShort}
										{" "}<span class="yr-rounded">({yr.roundedShort})</span>
									{/if}
								</th>
							{/each}
						</tr>
					</thead>
					<tbody>
						{#each model.items as item (item.id)}
							<tr data-items-table-row={item.id}>
								<th scope="row" class="pos-cell">
									<span lang={item.labelLang}>{item.label}</span>
								</th>
								{#if model.showAccountCol}
									<td class="acc-cell mono">{item.itemCode ?? "—"}</td>
								{/if}
								{#each item.cells as cell (`${cell.year}-${cell.basis}`)}
									<td
										class={`num-cell${cell.basis !== "original" && cell.year === model.years.find((y) => y.isCurrentYear)?.year ? " is-current-year" : ""}${cell.basis === "original" ? " is-original" : ""}`}
										data-original-before-supplement={cell.basis === "original" ? "true" : undefined}
										title={cell.amountExact ?? undefined}
									>
										{#if cell.amountExact}
											{cell.amountExact}
										{:else}
											—
										{/if}
									</td>
								{/each}
							</tr>
						{/each}
					</tbody>
				</table>
			</section>
			<p class="items-csv-row">
				<a class="items-csv-link" href={model.csvHref} download={model.csvFileName} data-items-course-csv>
					{model.csvLabel}
				</a>{" "}
				<span class="items-csv-meta">{model.csvMeta}</span>
			</p>
		</div>
	</details>

	{#if model.truncatedLabelNote}
		<p class="items-course-truncated-note" data-truncated-label-note>{model.truncatedLabelNote}</p>
	{/if}
</div>

<style>
.items-course {
	display: grid;
	gap: 0.9rem;
	min-width: 0;
}

.items-course-lead,
.items-course-truncated-note {
	margin: 0;
	font-size: 0.94rem;
	color: var(--muted);
	max-width: 72ch;
}

.items-course-dropped-note {
	margin: 0;
	padding: 0.55rem 0.85rem;
	border: 1px solid var(--arbo-hairline);
	border-inline-start: 3px solid var(--arbo-info);
	border-radius: var(--radius);
	background: var(--surface);
	font-size: 0.88rem;
	line-height: 1.45;
	color: var(--muted);
	max-width: 72ch;
}

.item-fig.is-original .item-fig-amt,
.num-cell.is-original {
	color: var(--muted);
	font-style: italic;
}

.items-course-legend {
	display: flex;
	flex-wrap: wrap;
	gap: 0.4rem 1.15rem;
	font-size: 0.84rem;
	color: var(--muted);
}

.leg-item {
	display: inline-flex;
	align-items: center;
	gap: 0.35rem;
}

.leg-dot {
	display: inline-block;
	width: 0.65rem;
	height: 0.65rem;
	border-radius: 50%;
	border: 1.75px solid var(--ink);
}

.leg-dot.is-actual {
	background: var(--ink);
}

.leg-dot.is-plan {
	background: var(--surface);
}

.leg-dot.is-planning {
	background: var(--surface);
	border-style: dashed;
}

.items-spark-list {
	list-style: none;
	margin: 0;
	padding: 0;
	display: grid;
	gap: 0.65rem;
}

.items-spark-card {
	padding: 0.75rem 1rem;
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	justify-content: space-between;
	gap: 0.5rem 1.15rem;
	min-width: 0;
}

.item-main {
	display: grid;
	gap: 0.25rem;
	min-width: 0;
	flex: 1 1 16rem;
}

.item-head {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	gap: 0.35rem 0.5rem;
	min-width: 0;
}

.item-swatch {
	flex: none;
	display: inline-block;
	width: 0.72rem;
	height: 0.72rem;
	border-radius: 2px;
	background: var(--hh-color, var(--hh-whole));
	align-self: center;
}

.item-name {
	font-weight: 620;
	color: var(--ink);
	overflow-wrap: break-word;
}

.item-code {
	font-size: 0.78rem;
	color: var(--muted);
}

.item-summary {
	font-size: 0.88rem;
	color: var(--muted);
	overflow-wrap: break-word;
}

.item-fig-amt {
	color: var(--ink);
	font-weight: 600;
}

.item-sep {
	color: var(--muted);
}

.item-spark {
	flex: none;
	width: 7rem;
	height: auto;
	overflow: visible;
}

.spark-line {
	stroke: var(--hh-color, var(--hh-whole));
	stroke-width: 1.75;
	stroke-linecap: round;
	stroke-linejoin: round;
}

.spark-pt {
	stroke: var(--hh-color, var(--hh-whole));
	stroke-width: 1.75;
}

.spark-pt.is-actual {
	fill: var(--hh-color, var(--hh-whole));
}

.spark-pt.is-plan {
	fill: var(--surface);
}

.spark-pt.is-planning {
	fill: var(--surface);
	stroke-dasharray: 2 1.5;
}

.items-table-details {
	border: 1px solid var(--arbo-hairline-strong);
	border-radius: var(--radius);
	background: var(--surface);
	padding: 0.25rem 0.9rem;
}

.items-table-summary {
	display: flex;
	align-items: center;
	min-height: var(--arbo-target);
	font-weight: 600;
	color: var(--ink);
	cursor: pointer;
}

.items-table-panel {
	display: grid;
	gap: 0.75rem;
	padding-bottom: 0.85rem;
}

.items-table-caption {
	margin: 0;
	font-size: 0.88rem;
	color: var(--muted);
}

.items-table-scroll {
	overflow-x: auto;
	-webkit-overflow-scrolling: touch;
	max-width: 100%;
}

.items-table {
	width: 100%;
	border-collapse: collapse;
	font-size: 0.88rem;
}

.items-table th,
.items-table td {
	padding: 0.45rem 0.6rem;
	border-bottom: 1px solid var(--arbo-hairline);
	text-align: left;
	vertical-align: baseline;
}

.items-table thead th {
	border-bottom: 2px solid var(--arbo-hairline-strong);
	color: var(--muted);
	font-weight: 620;
	white-space: nowrap;
}

.items-table thead th.col-num,
.items-table td.num-cell {
	text-align: right;
	white-space: nowrap;
}

.yr-num {
	display: block;
	color: var(--ink);
}

.yr-rounded {
	display: block;
	font-size: 0.72rem;
	font-weight: 500;
	color: var(--muted);
}

.yr-basis {
	display: block;
	font-size: 0.74rem;
	font-weight: 500;
	color: var(--muted);
}

.is-current-year {
	background: var(--surface-2);
}

.pos-cell {
	font-weight: 560;
	color: var(--ink);
	min-width: 11rem;
}

.acc-cell {
	font-size: 0.82rem;
	color: var(--muted);
	white-space: nowrap;
}

.items-csv-row {
	margin: 0;
	font-size: 0.86rem;
	color: var(--muted);
}

.items-csv-link {
	display: inline-flex;
	align-items: center;
	min-height: var(--arbo-target);
	color: var(--blue);
	font-weight: 560;
}
</style>
