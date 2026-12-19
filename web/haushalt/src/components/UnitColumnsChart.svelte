<script lang="ts">
// Build-time grouped column chart for a unit's result plan columns (requirement 7).
// Shows income (--hh-income) and expenses (the unit's area slot) side by side
// with direct short-form labels, an axis line at zero, role words beneath each
// column, and shared filled/outline/dashed textures for actual, planned and
// planning years. Imports no catalogue or formatter.
import { scaleBand, scaleLinear } from "d3-scale";
import type { TermTextSegment } from "../lib/terms.ts";
import Term from "./Term.svelte";

type ColumnRole = "actual" | "previous_plan" | "plan" | "planning" | "commitment" | "updated_plan" | "carryover";
type ChartSlot = "1" | "2" | "3" | "4" | "5" | "6" | "7" | "8" | "other" | "unassigned" | "neutral";

export interface UnitColumnBar {
	fiscalYear: number;
	role: ColumnRole;
	roleLabel: string;
	income: number | null;
	incomeShort: string | null;
	expenses: number | null;
	expensesShort: string | null;
	isActive?: boolean;
}

interface Props {
	idPrefix: string;
	captionHeading: string;
	captionSubject?: string;
	captionSubjectLang?: string;
	captionLegend: string;
	captionLegendSegments?: TermTextSegment[];
	altSentence: string;
	incomeLegend: string;
	expensesLegend: string;
	actualLegend: string;
	plannedLegend: string;
	planningLegend?: string;
	/** Colour slot for the unit's expenses bars (its task area's slot, or "neutral"). */
	expensesColorSlot?: ChartSlot;
	columns: UnitColumnBar[];
}

const {
	idPrefix,
	captionHeading,
	captionSubject,
	captionSubjectLang,
	captionLegend,
	captionLegendSegments,
	altSentence,
	incomeLegend,
	expensesLegend,
	actualLegend,
	plannedLegend,
	planningLegend,
	expensesColorSlot = "neutral",
	columns,
}: Props = $props();

const CHAR_W = 6.8;
const LABEL_LINE_STEP = 16;
const PAD_TOP = 54;

const layout = $derived.by(() => {
	const values: number[] = [0];
	let maxLabelW = 48;
	for (const col of columns) {
		if (col.income !== null) values.push(col.income);
		if (col.expenses !== null) values.push(col.expenses);
		if (col.incomeShort) maxLabelW = Math.max(maxLabelW, col.incomeShort.length * CHAR_W);
		if (col.expensesShort) maxLabelW = Math.max(maxLabelW, col.expensesShort.length * CHAR_W);
	}
	const minVal = Math.min(0, ...values);
	const maxVal = Math.max(1, ...values);
	const padBottom = minVal < 0 ? 104 : 76;
	const height = minVal < 0 ? 326 : 302;
	const barGap = 8;
	const maxBarW = 32;
	const minGroupStep = Math.ceil(maxLabelW + maxBarW + barGap + 14);
	const padX = Math.max(24, Math.ceil(maxLabelW / 2 + 8));
	const width = Math.max(580, padX * 2 + Math.max(1, columns.length) * minGroupStep);

	const yScale = scaleLinear()
		.domain([minVal, maxVal])
		.range([height - padBottom, PAD_TOP])
		.nice();
	const zeroY = Math.round(yScale(0) * 10) / 10;

	const groupScale = scaleBand<number>()
		.domain(columns.map((_, idx) => idx))
		.range([padX, width - padX])
		.paddingInner(0.24)
		.paddingOuter(0.08);

	const groups = columns.map((col, idx) => {
		const gx = groupScale(idx) ?? 0;
		const gw = groupScale.bandwidth();
		const bw = Math.min(maxBarW, Math.max(14, (gw - barGap) / 2));
		const startX = gx + (gw - (bw * 2 + barGap)) / 2;

		function barRect(val: number | null, x: number, shortLabel: string | null) {
			if (val === null) return null;
			const yVal = yScale(val);
			const top = Math.min(zeroY, yVal);
			const barH = Math.max(val === 0 ? 1.5 : 3, Math.abs(zeroY - yVal));
			const labelY = val >= 0 ? top - 8 : top + barH + 15;
			const text = shortLabel ?? "";
			return {
				val,
				x: Math.round(x * 10) / 10,
				y: Math.round(top * 10) / 10,
				width: Math.round(bw * 10) / 10,
				height: Math.round(barH * 10) / 10,
				labelX: Math.round((x + bw / 2) * 10) / 10,
				labelY: Math.round(labelY * 10) / 10,
				labelW: text.length * CHAR_W,
				shortLabel: text,
				leader: null as { y1: number; y2: number } | null,
			};
		}

		const incomeBar = barRect(col.income, startX, col.incomeShort);
		const expensesBar = barRect(col.expenses, startX + bw + barGap, col.expensesShort);

		// Separate direct labels vertically whenever paired bars sit close enough
		// in value that their horizontal label boxes would collide.
		if (incomeBar && expensesBar) {
			const hOverlap =
				Math.abs(incomeBar.labelX - expensesBar.labelX) < (incomeBar.labelW + expensesBar.labelW) / 2 + 4;
			const vOverlap = Math.abs(incomeBar.labelY - expensesBar.labelY) < LABEL_LINE_STEP;
			if (hOverlap && vOverlap) {
				if (incomeBar.val >= 0 && expensesBar.val >= 0) {
					const upper = expensesBar.val > incomeBar.val ? expensesBar : incomeBar;
					const lower = upper === incomeBar ? expensesBar : incomeBar;
					upper.labelY = Math.round(Math.min(upper.y - 8, lower.labelY - LABEL_LINE_STEP) * 10) / 10;
					upper.leader = {
						y1: Math.round((upper.labelY + 3) * 10) / 10,
						y2: Math.round((upper.y - 2) * 10) / 10,
					};
				} else if (incomeBar.val < 0 && expensesBar.val < 0) {
					const lower = expensesBar.val < incomeBar.val ? expensesBar : incomeBar;
					const upper = lower === incomeBar ? expensesBar : incomeBar;
					lower.labelY = Math.round(Math.max(lower.y + lower.height + 15, upper.labelY + LABEL_LINE_STEP) * 10) / 10;
					lower.leader = {
						y1: Math.round((lower.y + lower.height + 2) * 10) / 10,
						y2: Math.round((lower.labelY - 11) * 10) / 10,
					};
				}
			}
		}

		return {
			col,
			groupX: Math.round((gx - 4) * 10) / 10,
			groupW: Math.round((gw + 8) * 10) / 10,
			centerX: Math.round((gx + gw / 2) * 10) / 10,
			incomeBar,
			expensesBar,
		};
	});

	return { width, height, padX, padBottom, zeroY, groups };
});

function roleTextureClass(role: ColumnRole): "is-actual" | "is-plan" | "is-planning" {
	if (role === "actual") return "is-actual";
	if (role === "plan" || role === "previous_plan" || role === "updated_plan") return "is-plan";
	return "is-planning";
}

const hasPlanning = $derived(columns.some((c) => roleTextureClass(c.role) === "is-planning"));
const capId = $derived(`${idPrefix}-cap`);
const titleId = $derived(`${idPrefix}-title`);
const descId = $derived(`${idPrefix}-desc`);
</script>

<figure class={`unit-chart slot-${expensesColorSlot}`} data-unit-chart data-slot={expensesColorSlot}>
	<figcaption id={capId}>
		<strong>
			{captionHeading}
			{#if captionSubject}
				{" ("}
				<span lang={captionSubjectLang}>{captionSubject}</span>
				{")"}
			{/if}
		</strong>
		<span class="cap-note">
			{#if captionLegendSegments}
				{#each captionLegendSegments as seg, sIdx (sIdx)}
					{#if seg.kind === "text"}
						{seg.value}
					{:else}
						<Term data={seg.term} />
					{/if}
				{/each}
			{:else}
				{captionLegend}
			{/if}
		</span>
		<span class="chart-legend" aria-hidden="true">
			<span class="leg-item"><span class="leg-swatch leg-inc"></span>{incomeLegend}</span>
			<span class="leg-item"><span class="leg-swatch leg-exp"></span>{expensesLegend}</span>
			<span class="leg-item"><span class="leg-swatch leg-texture is-actual"></span>{actualLegend}</span>
			<span class="leg-item"><span class="leg-swatch leg-texture is-plan"></span>{plannedLegend}</span>
			{#if hasPlanning && planningLegend}
				<span class="leg-item"><span class="leg-swatch leg-texture is-planning"></span>{planningLegend}</span>
			{/if}
		</span>
	</figcaption>

	<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
	<!-- biome-ignore lint/a11y/noNoninteractiveTabindex: a region that scrolls sideways must take keyboard focus, or a keyboard cannot scroll it (WCAG 2.1.1) -->
	<section class="chart-scroll" tabindex="0" aria-labelledby={capId}>
		<svg viewBox={`0 0 ${layout.width} ${layout.height}`} role="img" aria-labelledby={`${titleId} ${descId}`}>
			<title id={titleId}>{captionHeading}</title>
			<desc id={descId}>{altSentence}</desc>

			<line
				x1={Math.max(8, layout.padX - 10)}
				x2={Math.min(layout.width - 8, layout.width - layout.padX + 10)}
				y1={layout.zeroY}
				y2={layout.zeroY}
				class="chart-axis"
			/>

			{#each layout.groups as grp, idx (idx)}
				{@const textureClass = roleTextureClass(grp.col.role)}
				<g
					data-chart-col={grp.col.fiscalYear}
					data-chart-role={grp.col.role}
					data-chart-active={grp.col.isActive ? "true" : undefined}
				>
					{#if grp.col.isActive}
						<rect class="col-active-bg" x={grp.groupX} y={8} width={grp.groupW} height={layout.height - 18} rx="6" />
					{/if}
					{#if grp.incomeBar}
						<rect
							class={`bar-inc ${textureClass}`}
							x={grp.incomeBar.x}
							y={grp.incomeBar.y}
							width={grp.incomeBar.width}
							height={grp.incomeBar.height}
						/>
						{#if grp.incomeBar.leader}
							<line
								class="bar-leader"
								x1={grp.incomeBar.labelX}
								x2={grp.incomeBar.labelX}
								y1={grp.incomeBar.leader.y1}
								y2={grp.incomeBar.leader.y2}
							/>
						{/if}
						<text class="bar-val tnum" x={grp.incomeBar.labelX} y={grp.incomeBar.labelY} text-anchor="middle">
							{grp.incomeBar.shortLabel}
						</text>
					{/if}

					{#if grp.expensesBar}
						<rect
							class={`bar-exp ${textureClass}`}
							x={grp.expensesBar.x}
							y={grp.expensesBar.y}
							width={grp.expensesBar.width}
							height={grp.expensesBar.height}
						/>
						{#if grp.expensesBar.leader}
							<line
								class="bar-leader"
								x1={grp.expensesBar.labelX}
								x2={grp.expensesBar.labelX}
								y1={grp.expensesBar.leader.y1}
								y2={grp.expensesBar.leader.y2}
							/>
						{/if}
						<text class="bar-val tnum" x={grp.expensesBar.labelX} y={grp.expensesBar.labelY} text-anchor="middle">
							{grp.expensesBar.shortLabel}
						</text>
					{/if}

					<text
						class="col-year tnum"
						class:is-active={grp.col.isActive}
						x={grp.centerX}
						y={layout.height - 46}
						text-anchor="middle"
					>
						{grp.col.fiscalYear}
					</text>
					<text
						class="col-role"
						class:is-active={grp.col.isActive}
						x={grp.centerX}
						y={layout.height - 26}
						text-anchor="middle"
					>
						{grp.col.roleLabel}
					</text>
				</g>
			{/each}
		</svg>
	</section>
</figure>

<style>
.unit-chart {
	margin: 0;
	padding: 1.25rem;
	border: 1px solid var(--arbo-hairline);
	border-radius: var(--radius-box);
	background: var(--surface);
	max-width: 56rem;
}

.unit-chart figcaption {
	display: grid;
	gap: 0.45rem;
	margin-bottom: 1rem;
	font-size: 0.92rem;
	color: var(--ink);
}

.cap-note {
	color: var(--muted);
	font-size: 0.86rem;
}

.chart-legend {
	display: flex;
	flex-wrap: wrap;
	gap: 0.45rem 1.1rem;
	font-size: 0.82rem;
	color: var(--muted);
}

.leg-item {
	display: inline-flex;
	align-items: center;
	gap: 0.35rem;
}

.leg-swatch {
	display: inline-block;
	width: 0.85rem;
	height: 0.85rem;
	border-radius: 2px;
}

.leg-inc {
	background: var(--hh-income);
}

.leg-exp {
	background: var(--hh-color);
}

.leg-texture {
	--hh-color: var(--ink);
}

.unit-chart svg {
	display: block;
	width: 100%;
	height: auto;
}

/* On a narrow screen the chart keeps a width at which its labels can be
   read and scrolls inside its own frame, which a keyboard can focus. */
.chart-scroll {
	max-width: 100%;
	overflow-x: auto;
}

@media (max-width: 47.99rem) {
	.unit-chart {
		padding: 0.85rem;
	}

	.unit-chart svg {
		min-width: 36rem;
	}
}

.chart-axis {
	stroke: var(--arbo-border-strong);
	stroke-width: 1.5;
}

.bar-inc {
	--hh-color: var(--hh-income);
}

.bar-leader {
	stroke: var(--muted);
	stroke-width: 1;
	stroke-dasharray: 2 2;
}

.bar-val {
	fill: var(--ink);
	font-size: 11px;
	font-weight: 560;
	font-family: var(--body);
}

.col-active-bg {
	fill: var(--surface-2);
	stroke: var(--arbo-border);
	stroke-width: 1;
}

.col-year {
	fill: var(--ink);
	font-size: 13px;
	font-weight: 520;
	font-family: var(--body);
}

.col-year.is-active {
	font-weight: 700;
}

.col-role {
	fill: var(--muted);
	font-size: 12px;
	font-family: var(--body);
}

.col-role.is-active {
	fill: var(--ink);
	font-weight: 600;
}
</style>
