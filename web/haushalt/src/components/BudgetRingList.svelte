<script lang="ts">
// Static ring and ranked BarRow list without any picture switch, radio inputs,
// period selects or JavaScript (for the `/` overview page, requirements 1 & 2).
// Renders pure build-time SVG with d3-shape arcs; imports no catalogue or formatter.
import { arc as d3Arc, pie as d3Pie } from "d3-shape";
import BarRow from "./BarRow.svelte";

type ChartSlot = "1" | "2" | "3" | "4" | "5" | "6" | "7" | "8" | "other";

export interface RingListRow {
	id: string;
	label: string;
	labelLang?: string;
	amountShort: string;
	amountExact: string;
	shareLabel: string;
	share: number;
	colorSlot?: ChartSlot;
	segmentKey: string;
	href?: string;
	subLabel?: string;
	reported?: boolean;
}

export interface RingListSegment {
	key: string;
	label: string;
	labelLang?: string;
	isOther: boolean;
	amountExact: string;
	shareLabel: string;
	shareDirectLabel: string;
	value: number;
	colorSlot: ChartSlot;
	href?: string;
}

interface Props {
	centreAmountShort: string;
	centreAmountExact: string;
	centreLabel: string;
	centreLabelLang?: string;
	sumSummaryPrefix: string;
	sumSummaryAmount: string;
	sumSummaryDetail: string;
	rows: readonly RingListRow[];
	segments: readonly RingListSegment[];
	otherNote?: string;
	expensesBasisNote?: string;
}

const {
	centreAmountShort,
	centreAmountExact,
	centreLabel,
	centreLabelLang,
	sumSummaryPrefix,
	sumSummaryAmount,
	sumSummaryDetail,
	rows,
	segments,
	otherNote,
	expensesBasisNote,
}: Props = $props();

const RING_SIZE = 400;
const RING_CX = RING_SIZE / 2;
const RING_CY = RING_SIZE / 2;
const MIN_LABEL_ANGLE = 0.35;

const pieLayout = d3Pie<RingListSegment>()
	.sort(null)
	.value((d) => Math.max(0, d.value));

const ringArcs = $derived.by(() => {
	const arcGen = d3Arc<ReturnType<typeof pieLayout>[number]>().innerRadius(104).outerRadius(144).padAngle(0.014);

	return pieLayout([...segments]).map((datum) => {
		const midAngle = (datum.startAngle + datum.endAngle) / 2;
		const span = datum.endAngle - datum.startAngle;
		const labelX = RING_CX + Math.sin(midAngle) * 170;
		const labelY = RING_CY - Math.cos(midAngle) * 170;
		return {
			segment: datum.data,
			path: arcGen(datum) ?? "",
			showLabel: span >= MIN_LABEL_ANGLE,
			labelX: Math.round(labelX * 10) / 10,
			labelY: Math.round(labelY * 10) / 10,
		};
	});
});
</script>

<div class="ring-list-grid" data-budget-ring-list>
	<div class="ring-col">
		<div class="ring-box">
			<svg class="ring-svg" viewBox={`0 0 ${RING_SIZE} ${RING_SIZE}`} aria-hidden="true" focusable="false">
				<g transform={`translate(${RING_CX}, ${RING_CY})`}>
					{#each ringArcs as item (item.segment.key)}
						{#if item.segment.href}
							<!-- biome-ignore lint/a11y/useAnchorContent: pointer-only ring segment link; keyboard and screen-reader navigation uses the ranked BarRow list -->
							<a
								href={item.segment.href}
								tabindex="-1"
								aria-hidden="true"
								data-ring-segment={item.segment.key}
								data-seg={item.segment.key}
							>
								<title lang={item.segment.labelLang}>
									{item.segment.label}: {item.segment.amountExact} ({item.segment.shareLabel})
								</title>
								<path class={`ring-seg slot-${item.segment.colorSlot}`} d={item.path} />
							</a>
						{:else}
							<g data-ring-segment={item.segment.key} data-seg={item.segment.key}>
								<title lang={item.segment.labelLang}>
									{item.segment.label}: {item.segment.amountExact} ({item.segment.shareLabel})
								</title>
								<path class={`ring-seg slot-${item.segment.colorSlot}`} d={item.path} />
							</g>
						{/if}
					{/each}
				</g>

				{#each ringArcs as item (item.segment.key)}
					{#if item.showLabel}
						<text
							class="ring-label tnum"
							x={item.labelX}
							y={item.labelY}
							text-anchor="middle"
							dominant-baseline="middle"
						>
							{item.segment.shareDirectLabel}
						</text>
					{/if}
				{/each}
			</svg>

			<div class="ring-centre">
				<span class="rc-amt tnum" title={centreAmountExact}>
					<span aria-hidden="true">{centreAmountShort}</span>
					<span class="sr-only">{centreAmountExact}</span>
				</span>
				<span class="rc-lbl" lang={centreLabelLang}>{centreLabel}</span>
			</div>
		</div>

		{#if otherNote}
			<p class="ring-other-note" data-other-note>
				<span class="other-swatch" aria-hidden="true"></span>
				<span>{otherNote}</span>
			</p>
		{/if}
		{#if expensesBasisNote}
			<p class="ring-basis-note" data-ring-basis-note>{expensesBasisNote}</p>
		{/if}
	</div>

	<div class="list-col">
		<ol class="ranked-list">
			{#each rows as row (row.id)}
				<li data-seg={row.segmentKey}>
					<BarRow
						label={row.label}
						labelLang={row.labelLang}
						amountShort={row.amountShort}
						amountExact={row.amountExact}
						shareLabel={row.shareLabel}
						share={row.share}
						href={row.href}
						colorSlot={row.colorSlot}
						subLabel={row.subLabel}
						reported={row.reported}
					/>
				</li>
			{/each}
		</ol>
		<p class="rank-sum tnum">
			<strong>{sumSummaryPrefix} {sumSummaryAmount}</strong>
			<span class="rank-sum-detail">{sumSummaryDetail}</span>
		</p>
	</div>
</div>

<style>
.ring-list-grid {
	display: grid;
	grid-template-columns: minmax(0, 1fr);
	gap: 1.75rem;
	align-items: start;
}

@media (min-width: 900px) {
	.ring-list-grid {
		grid-template-columns: minmax(20rem, 26rem) minmax(0, 1fr);
		column-gap: 2.5rem;
	}
}

.ring-col {
	min-width: 0;
}

.ring-box {
	position: relative;
	container-type: inline-size;
	width: min(100%, 400px);
	margin-inline: auto;
}

.ring-svg {
	display: block;
	width: 100%;
	height: auto;
}

.ring-seg {
	stroke: var(--ground);
	stroke-width: 2;
}

.ring-label {
	fill: var(--ink);
	font-size: 14px;
	font-weight: 600;
	font-family: var(--body);
}

.ring-centre {
	position: absolute;
	inset: 33% 32%;
	display: flex;
	flex-direction: column;
	align-items: center;
	justify-content: center;
	text-align: center;
	gap: 0.15rem;
	pointer-events: none;
}

.rc-amt {
	font-size: clamp(0.75rem, 4.4cqi, 1.15rem);
	font-weight: 650;
	line-height: 1.15;
	letter-spacing: -0.02em;
	color: var(--ink);
	max-width: 100%;
	overflow-wrap: break-word;
}

.rc-lbl {
	font-size: clamp(0.62rem, 3.1cqi, 0.78rem);
	line-height: 1.18;
	color: var(--muted);
	max-width: 100%;
	overflow-wrap: anywhere;
	hyphens: auto;
}

.ring-other-note {
	margin: 0.55rem auto 0;
	display: flex;
	align-items: center;
	justify-content: center;
	gap: 0.45rem;
	font-size: 0.84rem;
	color: var(--muted);
	max-width: 36ch;
}

.other-swatch {
	flex: none;
	width: 0.75rem;
	height: 0.75rem;
	border-radius: 3px;
	background: var(--arbo-chart-other);
}

.ring-basis-note {
	margin: 0.55rem auto 0;
	font-size: 0.84rem;
	line-height: 1.45;
	color: var(--muted);
	text-align: center;
	max-width: 38ch;
}

.list-col {
	min-width: 0;
}

.ranked-list {
	list-style: none;
	margin: 0;
	padding: 0;
	border-top: 1px solid var(--arbo-hairline);
}

.rank-sum {
	margin: 0.9rem 0 0;
	font-size: 0.9rem;
	color: var(--muted);
	display: flex;
	flex-wrap: wrap;
	gap: 0.25rem 0.5rem;
}

.rank-sum strong {
	color: var(--ink);
}

.slot-1 {
	fill: var(--arbo-chart-1);
}
.slot-2 {
	fill: var(--arbo-chart-2);
}
.slot-3 {
	fill: var(--arbo-chart-3);
}
.slot-4 {
	fill: var(--arbo-chart-4);
}
.slot-5 {
	fill: var(--arbo-chart-5);
}
.slot-6 {
	fill: var(--arbo-chart-6);
}
.slot-7 {
	fill: var(--arbo-chart-7);
}
.slot-8 {
	fill: var(--arbo-chart-8);
}
.slot-other {
	fill: var(--arbo-chart-other);
}
</style>
