<script lang="ts">
// The ring with its ranked BarRow list, and the change on the year before as
// a table, behind a CSS-only (:has) radio switch (concept rule 3). Renders pure build-time SVG with
// d3-shape arcs and d3-scale; imports no catalogue or formatter.
import { arc as d3Arc, pie as d3Pie } from "d3-shape";
import BarRow from "./BarRow.svelte";

type ChartSlot = "1" | "2" | "3" | "4" | "5" | "6" | "7" | "8" | "other";
type ColumnRole = "actual" | "previous_plan" | "plan" | "planning" | "commitment";

export interface ExplorerRow {
	id: string;
	label: string;
	labelLang?: string;
	amountShort: string;
	amountExact: string;
	shareLabel: string;
	share: number;
	colorSlot: ChartSlot;
	segmentKey: string;
	href?: string;
	subLabel?: string;
}

export interface YearValue {
	fiscalYear: number;
	role: ColumnRole;
	value: number | null;
}

export interface ExplorerSegment {
	key: string;
	label: string;
	labelLang?: string;
	isOther: boolean;
	amountShort: string;
	amountExact: string;
	shareLabel: string;
	shareDirectLabel: string;
	share: number;
	value: number;
	colorSlot: ChartSlot;
	href?: string;
	yearValues: YearValue[];
	deltaLabel?: string;
	/** The change picture: the year before, the plan year, and what lies between. */
	prevAmountShort?: string;
	planAmountShort: string;
	changeShort?: string;
	changeExact?: string;
	change: number | null;
}

export interface OuterRingProps {
	slices: { startAngle: number; endAngle: number }[];
	highlight: { startAngle: number; endAngle: number };
	colorSlot: ChartSlot;
	nodeName: string;
	nodeNameLang?: string;
	shareNoteAfter: string;
}

interface Props {
	idPrefix: string;
	switchLegend: string;
	labelRing: string;
	labelYears: string;
	centreAmountShort: string;
	centreAmountExact: string;
	centreLabel: string;
	centreLabelLang?: string;
	yearsLegend: string;
	changeHeadName: string;
	changeHeadPrev: string;
	changeHeadPlan: string;
	changeHeadDelta: string;
	changeNone: string;
	sumSummaryPrefix: string;
	sumSummaryAmount: string;
	sumSummaryDetail: string;
	rows: ExplorerRow[];
	segments: ExplorerSegment[];
	outerRing?: OuterRingProps | null;
	/** Optional visible note naming the combined "Other" segment when > 7 children exist. */
	otherNote?: string;
}

const {
	idPrefix,
	switchLegend,
	labelRing,
	labelYears,
	centreAmountShort,
	centreAmountExact,
	centreLabel,
	centreLabelLang,
	yearsLegend,
	changeHeadName,
	changeHeadPrev,
	changeHeadPlan,
	changeHeadDelta,
	changeNone,
	sumSummaryPrefix,
	sumSummaryAmount,
	sumSummaryDetail,
	rows,
	segments,
	outerRing = null,
	otherNote,
}: Props = $props();

const RING_SIZE = 380;
const RING_CX = RING_SIZE / 2;
const RING_CY = RING_SIZE / 2;
const MIN_LABEL_ANGLE = 0.35; // ~5.6% share so direct labels never overlap or clip

const innerRadius = $derived(outerRing ? 74 : 86);
const outerRadius = $derived(outerRing ? 112 : 132);
const labelRadius = $derived(outerRing ? 156 : 154);

const pieLayout = d3Pie<ExplorerSegment>()
	.sort(null)
	.value((d) => Math.max(0, d.value));

const ringArcs = $derived.by(() => {
	const arcGen = d3Arc<ReturnType<typeof pieLayout>[number]>()
		.innerRadius(innerRadius)
		.outerRadius(outerRadius)
		.padAngle(0.014);

	return pieLayout(segments).map((datum) => {
		const midAngle = (datum.startAngle + datum.endAngle) / 2;
		const span = datum.endAngle - datum.startAngle;
		const labelX = RING_CX + Math.sin(midAngle) * labelRadius;
		const labelY = RING_CY - Math.cos(midAngle) * labelRadius;
		return {
			segment: datum.data,
			path: arcGen(datum) ?? "",
			showLabel: span >= MIN_LABEL_ANGLE,
			labelX: Math.round(labelX * 10) / 10,
			labelY: Math.round(labelY * 10) / 10,
		};
	});
});

const outerPaths = $derived.by(() => {
	if (!outerRing) return null;
	const mutedGen = d3Arc<{ startAngle: number; endAngle: number }>().innerRadius(122).outerRadius(128).padAngle(0.01);
	const hlGen = d3Arc<{ startAngle: number; endAngle: number }>().innerRadius(119).outerRadius(133);
	return {
		muted: outerRing.slices.map((s) => mutedGen(s) ?? ""),
		highlight: hlGen(outerRing.highlight) ?? "",
		colorSlot: outerRing.colorSlot,
	};
});

// The change picture: one bar per entry, from a middle line to the right for
// more than the year before and to the left for less, all on one scale.
const CHG_W = 200;
const CHG_MID = CHG_W / 2;
const CHG_REACH = 94;

const changeLayout = $derived.by(() => {
	const largest = Math.max(1, ...segments.map((seg) => Math.abs(seg.change ?? 0)));
	return segments.map((seg) => {
		const width = seg.change === null ? 0 : Math.round((Math.abs(seg.change) / largest) * CHG_REACH * 10) / 10;
		return {
			segment: seg,
			width,
			x: seg.change !== null && seg.change < 0 ? CHG_MID - width : CHG_MID,
		};
	});
});

const radioName = $derived(`${idPrefix}-picture`);
</script>

<div class="level-explorer" data-level-explorer>
	<fieldset class="pic-switch">
		<legend class="ctl-label">{switchLegend}</legend>
		<div class="seg">
			<input
				type="radio"
				class="sr-only"
				name={radioName}
				id={`${idPrefix}-ring`}
				value="ring"
				data-pic-choice="ring"
				checked
			>
			<label for={`${idPrefix}-ring`}>{labelRing}</label>

			<input
				type="radio"
				class="sr-only"
				name={radioName}
				id={`${idPrefix}-years`}
				value="years"
				data-pic-choice="years"
			>
			<label for={`${idPrefix}-years`}>{labelYears}</label>
		</div>
	</fieldset>

	<div class="explorer-grid">
		<div class="pics">
			<div class="pic pic-ring" data-pic="ring">
				<div class="ring-box">
					<svg class="ring-svg" viewBox={`0 0 ${RING_SIZE} ${RING_SIZE}`} aria-hidden="true" focusable="false">
						<g transform={`translate(${RING_CX}, ${RING_CY})`}>
							{#if outerPaths}
								{#each outerPaths.muted as d, idx (idx)}
									<path class="ring-rest" {d} />
								{/each}
								<path class={`ring-hl slot-${outerPaths.colorSlot}`} d={outerPaths.highlight} />
							{/if}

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
										<path class={`ring-seg slot-${item.segment.colorSlot}`} d={item.path} />
									</a>
								{:else}
									<g data-ring-segment={item.segment.key} data-seg={item.segment.key}>
										<title>{item.segment.label}: {item.segment.shareLabel}</title>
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

				{#if outerRing}
					<p class="ring-whole-note">
						<strong lang={outerRing.nodeNameLang}>{outerRing.nodeName}</strong>{outerRing.shareNoteAfter}
					</p>
				{/if}
				{#if otherNote}
					<p class="ring-other-note" data-other-note>
						<span class="other-swatch" aria-hidden="true"></span>
						<span>{otherNote}</span>
					</p>
				{/if}
			</div>

			<div class="pic pic-years" data-pic="years">
				<p class="years-legend">{yearsLegend}</p>
				<div class="chg-wrap">
					<table class="chg-table tnum">
						<thead>
							<tr>
								<th scope="col">{changeHeadName}</th>
								<th scope="col" class="chg-num">{changeHeadPrev}</th>
								<th scope="col" class="chg-num">{changeHeadPlan}</th>
								<th scope="col" class="chg-num" colspan="2">{changeHeadDelta}</th>
							</tr>
						</thead>
						<tbody>
							{#each changeLayout as item (item.segment.key)}
								<tr
									class={`slot-${item.segment.colorSlot}`}
									data-seg={item.segment.key}
									data-change-row={item.segment.key}
								>
									<th scope="row">
										<span class="chg-name">
											<span class="pb-mark" aria-hidden="true"></span>
											{#if item.segment.href}
												<a href={item.segment.href} lang={item.segment.labelLang}>{item.segment.label}</a>
											{:else}
												<span lang={item.segment.labelLang}>{item.segment.label}</span>
											{/if}
										</span>
									</th>
									<td class="chg-num">{item.segment.prevAmountShort ?? "–"}</td>
									<td class="chg-num chg-plan">{item.segment.planAmountShort}</td>
									{#if item.segment.changeShort}
										<td class="chg-num chg-delta" title={item.segment.changeExact}>
											<strong>{item.segment.changeShort}</strong>
											{#if item.segment.deltaLabel}
												<span class="chg-pct">{item.segment.deltaLabel}</span>
											{/if}
										</td>
									{:else}
										<td class="chg-num chg-none">{changeNone}</td>
									{/if}
									<td class="chg-bar">
										<svg viewBox={`0 0 ${CHG_W} 14`} preserveAspectRatio="none" aria-hidden="true" focusable="false">
											<line class="chg-axis" x1={CHG_MID} x2={CHG_MID} y1="0" y2="14" />
											{#if item.width > 0}
												<rect class="chg-fill" x={item.x} y="2" width={item.width} height="10" rx="2" />
											{/if}
										</svg>
									</td>
								</tr>
							{/each}
						</tbody>
					</table>
				</div>
			</div>
		</div>

		<div class="explorer-list">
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
</div>

<style>
.level-explorer {
	display: grid;
	gap: 1.25rem;
}

.pic-switch {
	border: 0;
	margin: 0;
	padding: 0;
	min-width: 0;
}

.ctl-label {
	display: block;
	padding: 0;
	margin-bottom: 0.45rem;
	font-size: 0.78rem;
	font-weight: 600;
	text-transform: uppercase;
	letter-spacing: 0.05em;
	color: var(--muted);
}

.seg {
	display: flex;
	flex-wrap: wrap;
	gap: 0.35rem;
}

.pic-switch label {
	display: inline-flex;
	align-items: center;
	justify-content: center;
	min-height: var(--arbo-target);
	padding: 0 1rem;
	border-radius: 999px;
	border: 1px solid var(--arbo-border-strong);
	background: var(--surface);
	color: var(--ink);
	font-size: 0.92rem;
	font-weight: 560;
	cursor: pointer;
}

.pic-switch label:hover {
	background: var(--surface-2);
}

.pic-switch input:checked + label {
	background: var(--blue);
	border-color: var(--blue);
	color: var(--on-blue);
}

.pic-switch input:checked + label::before {
	content: "✓ ";
	white-space: pre;
}

.pic-switch input:focus-visible + label {
	outline: var(--arbo-focus-width) solid var(--focus);
	outline-offset: 2px;
}

.explorer-grid {
	display: grid;
	grid-template-columns: minmax(0, 1fr);
	gap: 1.75rem;
	align-items: start;
}

@media (min-width: 900px) {
	.explorer-grid {
		/* The picture is the first thing a reader looks at: it gets the
		   larger share of a wide page. */
		grid-template-columns: minmax(22rem, 31rem) minmax(0, 1fr);
		column-gap: 2.5rem;
	}

	.pics {
		position: sticky;
		top: 5.5rem;
	}
}

.pics {
	min-width: 0;
}

.pic {
	display: none;
}

.level-explorer:has(input[data-pic-choice="ring"]:checked) .pic-ring,
.level-explorer:has(input[data-pic-choice="years"]:checked) .pic-years {
	display: block;
}

/* The change table names every entry and leads on by its own links: it takes
   the whole width, and the ranked list beside the ring steps aside. */
.level-explorer:has(input[data-pic-choice="years"]:checked) .explorer-grid {
	grid-template-columns: minmax(0, 1fr);
}

/* The table shows the largest entries, with "Übrige" for the rest: the
   ranked list stays below it, so every entry keeps its name and its link. */

.level-explorer:has(input[data-pic-choice="years"]:checked) .pics {
	position: static;
}

.ring-box {
	position: relative;
	width: min(100%, 380px);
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

.ring-rest {
	fill: var(--arbo-chart-other);
	stroke: var(--ground);
	stroke-width: 1.5;
	opacity: 0.45;
}

.ring-hl {
	stroke: var(--ground);
	stroke-width: 1.5;
}

.ring-label {
	fill: var(--ink);
	font-size: 14px;
	font-weight: 600;
	font-family: var(--body);
}

.ring-centre {
	position: absolute;
	inset: 31%;
	display: flex;
	flex-direction: column;
	align-items: center;
	justify-content: center;
	text-align: center;
	gap: 0.2rem;
	pointer-events: none;
}

.rc-amt {
	font-size: clamp(0.95rem, 4.5vw, 1.25rem);
	font-weight: 650;
	letter-spacing: -0.02em;
	color: var(--ink);
}

.rc-lbl {
	font-size: 0.8rem;
	line-height: 1.25;
	color: var(--muted);
	overflow-wrap: anywhere;
}

.ring-whole-note {
	margin: 0.6rem auto 0;
	text-align: center;
	font-size: 0.88rem;
	color: var(--muted);
	max-width: 34ch;
}

.ring-whole-note strong {
	color: var(--ink);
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

.pb-mark {
	flex: none;
	width: 0.75rem;
	height: 0.75rem;
	border-radius: 3px;
}

.years-legend {
	margin: 0 0 1rem;
	max-width: 62ch;
	color: var(--muted);
	font-size: 0.95rem;
}

.chg-wrap {
	max-width: 100%;
	overflow-x: auto;
}

.chg-table {
	width: 100%;
	border-collapse: collapse;
	font-size: 0.98rem;
}

.chg-table th,
.chg-table td {
	padding: 0.7rem 0.75rem;
	border-bottom: 1px solid var(--arbo-border);
	text-align: left;
	vertical-align: middle;
}

.chg-table thead th {
	font-size: 0.78rem;
	font-weight: 600;
	text-transform: uppercase;
	letter-spacing: 0.05em;
	color: var(--muted);
	white-space: nowrap;
}

.chg-table .chg-num {
	text-align: right;
	white-space: nowrap;
}

.chg-table tbody th {
	font-weight: 560;
}

.chg-name a {
	color: var(--blue);
	text-decoration: underline;
	text-underline-offset: 0.2em;
}

.chg-name {
	display: flex;
	align-items: center;
	gap: 0.6rem;
	min-height: var(--arbo-target);
}

.chg-plan {
	font-weight: 600;
}

.chg-pct {
	display: block;
	color: var(--muted);
	font-size: 0.86rem;
}

.chg-none {
	color: var(--muted);
	font-size: 0.86rem;
}

.chg-bar {
	width: 34%;
	min-width: 9rem;
}

.chg-bar svg {
	display: block;
	width: 100%;
	height: 0.9rem;
}

.chg-axis {
	stroke: var(--arbo-border-strong);
	stroke-width: 1;
	vector-effect: non-scaling-stroke;
}

.chg-fill {
	fill: var(--blue);
}

.ring-seg.slot-1,
.ring-hl.slot-1,
.slot-1 .pb-fill,
.slot-1 .yr-actual {
	fill: var(--arbo-chart-1);
}
.slot-1 .pb-mark {
	background: var(--arbo-chart-1);
}
.hatch-line.slot-1,
.slot-1 .yr-prev,
.slot-1 .yr-plan,
.slot-1 .yr-planning {
	stroke: var(--arbo-chart-1);
}

.ring-seg.slot-2,
.ring-hl.slot-2,
.slot-2 .pb-fill,
.slot-2 .yr-actual {
	fill: var(--arbo-chart-2);
}
.slot-2 .pb-mark {
	background: var(--arbo-chart-2);
}
.hatch-line.slot-2,
.slot-2 .yr-prev,
.slot-2 .yr-plan,
.slot-2 .yr-planning {
	stroke: var(--arbo-chart-2);
}

.ring-seg.slot-3,
.ring-hl.slot-3,
.slot-3 .pb-fill,
.slot-3 .yr-actual {
	fill: var(--arbo-chart-3);
}
.slot-3 .pb-mark {
	background: var(--arbo-chart-3);
}
.hatch-line.slot-3,
.slot-3 .yr-prev,
.slot-3 .yr-plan,
.slot-3 .yr-planning {
	stroke: var(--arbo-chart-3);
}

.ring-seg.slot-4,
.ring-hl.slot-4,
.slot-4 .pb-fill,
.slot-4 .yr-actual {
	fill: var(--arbo-chart-4);
}
.slot-4 .pb-mark {
	background: var(--arbo-chart-4);
}
.hatch-line.slot-4,
.slot-4 .yr-prev,
.slot-4 .yr-plan,
.slot-4 .yr-planning {
	stroke: var(--arbo-chart-4);
}

.ring-seg.slot-5,
.ring-hl.slot-5,
.slot-5 .pb-fill,
.slot-5 .yr-actual {
	fill: var(--arbo-chart-5);
}
.slot-5 .pb-mark {
	background: var(--arbo-chart-5);
}
.hatch-line.slot-5,
.slot-5 .yr-prev,
.slot-5 .yr-plan,
.slot-5 .yr-planning {
	stroke: var(--arbo-chart-5);
}

.ring-seg.slot-6,
.ring-hl.slot-6,
.slot-6 .pb-fill,
.slot-6 .yr-actual {
	fill: var(--arbo-chart-6);
}
.slot-6 .pb-mark {
	background: var(--arbo-chart-6);
}
.hatch-line.slot-6,
.slot-6 .yr-prev,
.slot-6 .yr-plan,
.slot-6 .yr-planning {
	stroke: var(--arbo-chart-6);
}

.ring-seg.slot-7,
.ring-hl.slot-7,
.slot-7 .pb-fill,
.slot-7 .yr-actual {
	fill: var(--arbo-chart-7);
}
.slot-7 .pb-mark {
	background: var(--arbo-chart-7);
}
.hatch-line.slot-7,
.slot-7 .yr-prev,
.slot-7 .yr-plan,
.slot-7 .yr-planning {
	stroke: var(--arbo-chart-7);
}

.ring-seg.slot-8,
.ring-hl.slot-8,
.slot-8 .pb-fill,
.slot-8 .yr-actual {
	fill: var(--arbo-chart-8);
}
.slot-8 .pb-mark {
	background: var(--arbo-chart-8);
}
.hatch-line.slot-8,
.slot-8 .yr-prev,
.slot-8 .yr-plan,
.slot-8 .yr-planning {
	stroke: var(--arbo-chart-8);
}

.ring-seg.slot-other,
.ring-hl.slot-other,
.slot-other .pb-fill,
.slot-other .yr-actual {
	fill: var(--arbo-chart-other);
}
.slot-other .pb-mark {
	background: var(--arbo-chart-other);
}
.hatch-line.slot-other,
.slot-other .yr-prev,
.slot-other .yr-plan,
.slot-other .yr-planning {
	stroke: var(--arbo-chart-other);
}

.explorer-list {
	min-width: 0;
}

.ranked-list {
	list-style: none;
	margin: 0;
	padding: 0;
	border-top: 1px solid var(--arbo-hairline);
}

.rank-sum {
	margin: 0.85rem 0 0;
	font-size: 0.9rem;
	color: var(--ink);
	display: flex;
	flex-wrap: wrap;
	gap: 0.25rem 0.5rem;
}

.rank-sum-detail {
	color: var(--muted);
}

/* Linked hover/focus highlighting between list rows and chart marks (pure CSS). */
.level-explorer:has(li[data-seg="0"]:is(:hover, :focus-within)) .pics [data-seg="0"] :is(path, rect),
.level-explorer:has(.pics [data-seg="0"]:hover) .pics [data-seg="0"] :is(path, rect),
.level-explorer:has(li[data-seg="1"]:is(:hover, :focus-within)) .pics [data-seg="1"] :is(path, rect),
.level-explorer:has(.pics [data-seg="1"]:hover) .pics [data-seg="1"] :is(path, rect),
.level-explorer:has(li[data-seg="2"]:is(:hover, :focus-within)) .pics [data-seg="2"] :is(path, rect),
.level-explorer:has(.pics [data-seg="2"]:hover) .pics [data-seg="2"] :is(path, rect),
.level-explorer:has(li[data-seg="3"]:is(:hover, :focus-within)) .pics [data-seg="3"] :is(path, rect),
.level-explorer:has(.pics [data-seg="3"]:hover) .pics [data-seg="3"] :is(path, rect),
.level-explorer:has(li[data-seg="4"]:is(:hover, :focus-within)) .pics [data-seg="4"] :is(path, rect),
.level-explorer:has(.pics [data-seg="4"]:hover) .pics [data-seg="4"] :is(path, rect),
.level-explorer:has(li[data-seg="5"]:is(:hover, :focus-within)) .pics [data-seg="5"] :is(path, rect),
.level-explorer:has(.pics [data-seg="5"]:hover) .pics [data-seg="5"] :is(path, rect),
.level-explorer:has(li[data-seg="6"]:is(:hover, :focus-within)) .pics [data-seg="6"] :is(path, rect),
.level-explorer:has(.pics [data-seg="6"]:hover) .pics [data-seg="6"] :is(path, rect),
.level-explorer:has(li[data-seg="other"]:is(:hover, :focus-within)) .pics [data-seg="other"] :is(path, rect),
.level-explorer:has(.pics [data-seg="other"]:hover) .pics [data-seg="other"] :is(path, rect) {
	stroke: var(--ink);
	stroke-width: 2.5;
}

.level-explorer:has(.pics [data-seg="0"]:hover) li[data-seg="0"],
.level-explorer:has(.pics [data-seg="1"]:hover) li[data-seg="1"],
.level-explorer:has(.pics [data-seg="2"]:hover) li[data-seg="2"],
.level-explorer:has(.pics [data-seg="3"]:hover) li[data-seg="3"],
.level-explorer:has(.pics [data-seg="4"]:hover) li[data-seg="4"],
.level-explorer:has(.pics [data-seg="5"]:hover) li[data-seg="5"],
.level-explorer:has(.pics [data-seg="6"]:hover) li[data-seg="6"],
.level-explorer:has(.pics [data-seg="other"]:hover) li[data-seg="other"] {
	box-shadow: inset 3px 0 0 var(--ink);
}

/* A phone: the change table keeps the entry, the plan year and the change;
   the year before and the bar would push the change off the screen. */
@media (max-width: 39.99rem) {
	.chg-table thead th:nth-child(2),
	.chg-table tbody td:nth-of-type(1),
	.chg-table .chg-bar {
		display: none;
	}

	.chg-table th,
	.chg-table td {
		padding: 0.6rem 0.4rem;
	}

	.chg-table {
		font-size: 0.92rem;
	}
}
</style>
