<script lang="ts">
// Build-time grouped column chart for a unit's result plan columns (requirement 7).
// Shows income and expenses side by side with direct short-form labels, an axis
// line at zero, role words beneath each column, and pattern/outline distinctions
// between actual, planned and planning years. Imports no catalogue or formatter.
import { scaleBand, scaleLinear } from "d3-scale";

type ColumnRole = "actual" | "previous_plan" | "plan" | "planning" | "commitment";

export interface UnitColumnBar {
	fiscalYear: number;
	role: ColumnRole;
	roleLabel: string;
	income: number | null;
	incomeShort: string | null;
	expenses: number | null;
	expensesShort: string | null;
}

interface Props {
	idPrefix: string;
	captionHeading: string;
	captionSubject?: string;
	captionSubjectLang?: string;
	captionLegend: string;
	altSentence: string;
	incomeLegend: string;
	expensesLegend: string;
	actualLegend: string;
	plannedLegend: string;
	planningLegend?: string;
	columns: UnitColumnBar[];
}

const {
	idPrefix,
	captionHeading,
	captionSubject,
	captionSubjectLang,
	captionLegend,
	altSentence,
	incomeLegend,
	expensesLegend,
	actualLegend,
	plannedLegend,
	planningLegend,
	columns,
}: Props = $props();

const W = 580;
const H = 286;
const PAD_TOP = 34;
const PAD_BOTTOM = 76;
const PAD_X = 16;

const layout = $derived.by(() => {
	const values: number[] = [0];
	for (const col of columns) {
		if (col.income !== null) values.push(col.income);
		if (col.expenses !== null) values.push(col.expenses);
	}
	const minVal = Math.min(0, ...values);
	const maxVal = Math.max(1, ...values);
	const yScale = scaleLinear()
		.domain([minVal, maxVal])
		.range([H - PAD_BOTTOM, PAD_TOP])
		.nice();
	const zeroY = Math.round(yScale(0) * 10) / 10;

	const groupScale = scaleBand<number>()
		.domain(columns.map((_, idx) => idx))
		.range([PAD_X, W - PAD_X])
		.paddingInner(0.24)
		.paddingOuter(0.1);

	const groups = columns.map((col, idx) => {
		const gx = groupScale(idx) ?? 0;
		const gw = groupScale.bandwidth();
		const gap = 6;
		const bw = Math.min(34, Math.max(12, (gw - gap) / 2));
		const startX = gx + (gw - (bw * 2 + gap)) / 2;

		function barRect(val: number | null, x: number, shortLabel: string | null) {
			if (val === null) return null;
			const yVal = yScale(val);
			const top = Math.min(zeroY, yVal);
			const height = Math.max(val === 0 ? 1.5 : 3, Math.abs(zeroY - yVal));
			const labelY = val >= 0 ? top - 8 : top + height + 15;
			return {
				x: Math.round(x * 10) / 10,
				y: Math.round(top * 10) / 10,
				width: Math.round(bw * 10) / 10,
				height: Math.round(height * 10) / 10,
				labelX: Math.round((x + bw / 2) * 10) / 10,
				labelY: Math.round(labelY * 10) / 10,
				shortLabel: shortLabel ?? "",
			};
		}

		return {
			col,
			centerX: Math.round((gx + gw / 2) * 10) / 10,
			incomeBar: barRect(col.income, startX, col.incomeShort),
			expensesBar: barRect(col.expenses, startX + bw + gap, col.expensesShort),
		};
	});

	return { zeroY, groups };
});

const hasPlanning = $derived(columns.some((c) => c.role === "planning"));
const capId = $derived(`${idPrefix}-cap`);
const titleId = $derived(`${idPrefix}-title`);
const descId = $derived(`${idPrefix}-desc`);
const hatchIncomeId = $derived(`${idPrefix}-hatch-inc`);
const hatchExpensesId = $derived(`${idPrefix}-hatch-exp`);
</script>

<figure class="unit-chart" data-unit-chart>
	<figcaption id={capId}>
		<strong>
			{captionHeading}
			{#if captionSubject}
				{" ("}
				<span lang={captionSubjectLang}>{captionSubject}</span>
				{")"}
			{/if}
		</strong>
		<span class="cap-note">{captionLegend}</span>
		<span class="chart-legend" aria-hidden="true">
			<span class="leg-item"><span class="leg-swatch leg-inc"></span>{incomeLegend}</span>
			<span class="leg-item"><span class="leg-swatch leg-exp"></span>{expensesLegend}</span>
			<span class="leg-item"><span class="leg-swatch leg-actual"></span>{actualLegend}</span>
			<span class="leg-item"><span class="leg-swatch leg-planned"></span>{plannedLegend}</span>
			{#if hasPlanning && planningLegend}
				<span class="leg-item"><span class="leg-swatch leg-planning"></span>{planningLegend}</span>
			{/if}
		</span>
	</figcaption>

	<svg viewBox={`0 0 ${W} ${H}`} role="img" aria-labelledby={`${titleId} ${descId}`}>
		<title id={titleId}>{captionHeading}</title>
		<desc id={descId}>{altSentence}</desc>
		<defs>
			<pattern id={hatchIncomeId} width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
				<line x1="0" y1="0" x2="0" y2="7" class="hatch-inc" />
			</pattern>
			<pattern id={hatchExpensesId} width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
				<line x1="0" y1="0" x2="0" y2="7" class="hatch-exp" />
			</pattern>
		</defs>

		<line x1={PAD_X - 6} x2={W - PAD_X + 6} y1={layout.zeroY} y2={layout.zeroY} class="chart-axis" />

		{#each layout.groups as grp, idx (idx)}
			<g data-chart-col={grp.col.fiscalYear}>
				{#if grp.incomeBar}
					{#if grp.col.role === "actual"}
						<rect
							class="bar-inc bar-actual"
							x={grp.incomeBar.x}
							y={grp.incomeBar.y}
							width={grp.incomeBar.width}
							height={grp.incomeBar.height}
						/>
					{:else if grp.col.role === "plan"}
						<rect
							class="bar-inc bar-plan"
							x={grp.incomeBar.x}
							y={grp.incomeBar.y}
							width={grp.incomeBar.width}
							height={grp.incomeBar.height}
							fill={`url(#${hatchIncomeId})`}
						/>
					{:else if grp.col.role === "previous_plan"}
						<rect
							class="bar-inc bar-prev"
							x={grp.incomeBar.x}
							y={grp.incomeBar.y}
							width={grp.incomeBar.width}
							height={grp.incomeBar.height}
						/>
					{:else}
						<rect
							class="bar-inc bar-planning"
							x={grp.incomeBar.x}
							y={grp.incomeBar.y}
							width={grp.incomeBar.width}
							height={grp.incomeBar.height}
						/>
					{/if}
					<text class="bar-val tnum" x={grp.incomeBar.labelX} y={grp.incomeBar.labelY} text-anchor="middle">
						{grp.incomeBar.shortLabel}
					</text>
				{/if}

				{#if grp.expensesBar}
					{#if grp.col.role === "actual"}
						<rect
							class="bar-exp bar-actual"
							x={grp.expensesBar.x}
							y={grp.expensesBar.y}
							width={grp.expensesBar.width}
							height={grp.expensesBar.height}
						/>
					{:else if grp.col.role === "plan"}
						<rect
							class="bar-exp bar-plan"
							x={grp.expensesBar.x}
							y={grp.expensesBar.y}
							width={grp.expensesBar.width}
							height={grp.expensesBar.height}
							fill={`url(#${hatchExpensesId})`}
						/>
					{:else if grp.col.role === "previous_plan"}
						<rect
							class="bar-exp bar-prev"
							x={grp.expensesBar.x}
							y={grp.expensesBar.y}
							width={grp.expensesBar.width}
							height={grp.expensesBar.height}
						/>
					{:else}
						<rect
							class="bar-exp bar-planning"
							x={grp.expensesBar.x}
							y={grp.expensesBar.y}
							width={grp.expensesBar.width}
							height={grp.expensesBar.height}
						/>
					{/if}
					<text class="bar-val tnum" x={grp.expensesBar.labelX} y={grp.expensesBar.labelY} text-anchor="middle">
						{grp.expensesBar.shortLabel}
					</text>
				{/if}

				<text
					class="col-year tnum"
					class:is-plan={grp.col.role === "plan"}
					x={grp.centerX}
					y={H - PAD_BOTTOM + 24}
					text-anchor="middle"
				>
					{grp.col.fiscalYear}
				</text>
				<text class="col-role" x={grp.centerX} y={H - PAD_BOTTOM + 44} text-anchor="middle">
					{grp.col.roleLabel}
				</text>
			</g>
		{/each}
	</svg>
</figure>

<style>
.unit-chart {
	margin: 0;
	padding: 1.25rem;
	border: 1px solid var(--arbo-hairline);
	border-radius: var(--radius-box);
	background: var(--surface);
	max-width: 44rem;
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
	background: var(--arbo-chart-1);
}

.leg-exp {
	background: var(--arbo-chart-2);
}

.leg-actual {
	background: var(--ink);
}

.leg-planned {
	border: 2px solid var(--ink);
	background: repeating-linear-gradient(-45deg, var(--ink), var(--ink) 2px, var(--surface) 2px, var(--surface) 5px);
}

.leg-planning {
	border: 2px dashed var(--ink);
	background: var(--surface);
}

.unit-chart svg {
	display: block;
	width: 100%;
	height: auto;
}

.chart-axis {
	stroke: var(--arbo-border-strong);
	stroke-width: 1.5;
}

.hatch-inc {
	stroke: var(--arbo-chart-1);
	stroke-width: 2;
}

.hatch-exp {
	stroke: var(--arbo-chart-2);
	stroke-width: 2;
}

.bar-inc.bar-actual {
	fill: var(--arbo-chart-1);
}

.bar-exp.bar-actual {
	fill: var(--arbo-chart-2);
}

.bar-inc.bar-plan {
	stroke: var(--arbo-chart-1);
	stroke-width: 2.2;
}

.bar-exp.bar-plan {
	stroke: var(--arbo-chart-2);
	stroke-width: 2.2;
}

.bar-inc.bar-prev {
	fill: none;
	stroke: var(--arbo-chart-1);
	stroke-width: 2;
}

.bar-exp.bar-prev {
	fill: none;
	stroke: var(--arbo-chart-2);
	stroke-width: 2;
}

.bar-inc.bar-planning {
	fill: none;
	stroke: var(--arbo-chart-1);
	stroke-width: 1.8;
	stroke-dasharray: 4 2;
}

.bar-exp.bar-planning {
	fill: none;
	stroke: var(--arbo-chart-2);
	stroke-width: 1.8;
	stroke-dasharray: 4 2;
}

.bar-val {
	fill: var(--ink);
	font-size: 11px;
	font-weight: 560;
	font-family: var(--body);
}

.col-year {
	fill: var(--ink);
	font-size: 13px;
	font-weight: 520;
	font-family: var(--body);
}

.col-year.is-plan {
	font-weight: 700;
}

.col-role {
	fill: var(--muted);
	font-size: 12px;
	font-family: var(--body);
}
</style>
