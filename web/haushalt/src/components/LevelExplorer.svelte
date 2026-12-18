<script lang="ts">
// The ring with optional whole-budget outer context ring and its ranked BarRow
// list (concept rule 3). Renders pure build-time SVG with d3-shape arcs;
// contains no radios, selects, or JavaScript; imports no catalogue, locale
// module, or formatter.
import { arc as d3Arc, pie as d3Pie } from "d3-shape";
import BarRow from "./BarRow.svelte";

type ChartSlot = "1" | "2" | "3" | "4" | "5" | "6" | "7" | "8" | "other" | "neutral";
type ShadeStep = 1 | 2 | 3 | 4 | 5;

export interface ExplorerRow {
	id: string;
	label: string;
	labelLang?: string;
	amountShort: string;
	amountExact: string;
	shareLabel: string;
	share: number;
	colorSlot?: ChartSlot;
	colorShade?: ShadeStep;
	segmentKey: string;
	href?: string;
	subLabel?: string;
	reported?: boolean;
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
	colorShade?: ShadeStep;
	href?: string;
}

export interface OuterRingSliceProps {
	startAngle: number;
	endAngle: number;
	title?: string;
	titleLang?: string;
}

export interface OuterRingProps {
	slices: OuterRingSliceProps[];
	highlight: OuterRingSliceProps;
	colorSlot: ChartSlot;
	nodeName: string;
	nodeNameLang?: string;
	shareNoteAfter: string;
}

interface Props {
	centreAmountShort: string;
	centreAmountExact: string;
	centreLabel: string;
	centreLabelLang?: string;
	sumSummaryPrefix: string;
	sumSummaryAmount: string;
	sumSummaryDetail: string;
	rows: ExplorerRow[];
	segments: ExplorerSegment[];
	outerRing?: OuterRingProps | null;
	/** Optional visible note naming the combined "Other" segment when > 7 children exist. */
	otherNote?: string;
	/** Optional disclosure summary and note explaining that ring and shares exclude internal charges. */
	expensesBasisSummary?: string;
	expensesBasisNote?: string;
	/** Optional plain-language lens explanation and glossary link shown in the closed fold below the list. */
	lensExplainer?: string;
	lensGlossaryHref?: string;
	lensGlossaryLabel?: string;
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
	outerRing = null,
	otherNote,
	expensesBasisSummary,
	expensesBasisNote,
	lensExplainer,
	lensGlossaryHref,
	lensGlossaryLabel,
}: Props = $props();

const RING_SIZE = 400;
const RING_CX = RING_SIZE / 2;
const RING_CY = RING_SIZE / 2;
const MIN_LABEL_ANGLE = 0.35; // ~5.6% share so direct labels never overlap or clip

const innerRadius = $derived(outerRing ? 98 : 104);
const outerRadius = $derived(outerRing ? 130 : 144);
const labelRadius = $derived(outerRing ? 172 : 170);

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
	const mutedGen = d3Arc<{ startAngle: number; endAngle: number }>().innerRadius(138).outerRadius(144).padAngle(0.01);
	const hlGen = d3Arc<{ startAngle: number; endAngle: number }>().innerRadius(136).outerRadius(148);
	return {
		muted: outerRing.slices.map((s) => ({
			path: mutedGen(s) ?? "",
			title: s.title,
			titleLang: s.titleLang,
		})),
		highlight: hlGen(outerRing.highlight) ?? "",
		highlightTitle: outerRing.highlight.title,
		highlightTitleLang: outerRing.highlight.titleLang,
		colorSlot: outerRing.colorSlot,
	};
});
</script>

<div class="level-explorer" data-level-explorer>
	<div class="explorer-grid">
		<div class="pics">
			<div class="pic-ring">
				<div class={`ring-box${outerRing ? " ring-box-outer" : ""}`}>
					<svg class="ring-svg" viewBox={`0 0 ${RING_SIZE} ${RING_SIZE}`} aria-hidden="true" focusable="false">
						<g transform={`translate(${RING_CX}, ${RING_CY})`}>
							{#if outerPaths}
								{#each outerPaths.muted as slice, idx (idx)}
									<g class="ring-rest-slice">
										{#if slice.title}
											<title lang={slice.titleLang}>{slice.title}</title>
										{/if}
										<path class="ring-rest" d={slice.path} />
									</g>
								{/each}
								<g class="ring-hl-slice">
									{#if outerPaths.highlightTitle}
										<title lang={outerPaths.highlightTitleLang}>{outerPaths.highlightTitle}</title>
									{/if}
									<path class={`ring-hl slot-${outerPaths.colorSlot}`} d={outerPaths.highlight} />
								</g>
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
										<title lang={item.segment.labelLang}>
											{item.segment.label}: {item.segment.amountExact} ({item.segment.shareLabel})
										</title>
										<path
											class={`ring-seg slot-${item.segment.colorSlot}${item.segment.colorShade ? ` shade-${item.segment.colorShade}` : ""}`}
											d={item.path}
										/>
									</a>
								{:else}
									<g data-ring-segment={item.segment.key} data-seg={item.segment.key}>
										<title lang={item.segment.labelLang}>
											{item.segment.label}: {item.segment.amountExact} ({item.segment.shareLabel})
										</title>
										<path
											class={`ring-seg slot-${item.segment.colorSlot}${item.segment.colorShade ? ` shade-${item.segment.colorShade}` : ""}`}
											d={item.path}
										/>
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
							colorShade={row.colorShade}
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
			{#if expensesBasisSummary && (expensesBasisNote || lensExplainer)}
				<details class="ring-basis-details" data-ring-basis-details>
					<summary class="ring-basis-summary">{expensesBasisSummary}</summary>
					{#if expensesBasisNote}
						<p class="ring-basis-note" data-ring-basis-note>{expensesBasisNote}</p>
					{/if}
					{#if lensExplainer}
						<p class="ring-basis-note" data-lens-explainer>
							{lensExplainer}{#if lensGlossaryHref && lensGlossaryLabel}
								{" "}<a class="ring-basis-link" href={lensGlossaryHref}>{lensGlossaryLabel}</a>
							{/if}
						</p>
					{/if}
				</details>
			{/if}
		</div>
	</div>
</div>

<style>
.level-explorer {
	display: grid;
	gap: 1.25rem;
}

.explorer-grid {
	display: grid;
	grid-template-columns: minmax(0, 1fr);
	gap: 1.75rem;
	align-items: start;
}

@media (min-width: 900px) {
	.explorer-grid {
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
	fill: var(--hh-color);
	stroke: var(--ground);
	stroke-width: 2;
}

.ring-rest {
	fill: var(--arbo-cat-slate);
	stroke: var(--ground);
	stroke-width: 1.5;
}

.ring-hl {
	fill: var(--hh-color);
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
	inset: 33% 32%;
	display: flex;
	flex-direction: column;
	align-items: center;
	justify-content: center;
	text-align: center;
	gap: 0.15rem;
	pointer-events: none;
}

.ring-box-outer .ring-centre {
	inset: 34% 33%;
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
	background: var(--hh-other);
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

.ring-basis-details {
	margin-top: 0.75rem;
	max-width: 68ch;
}

.ring-basis-summary {
	display: inline-flex;
	align-items: center;
	min-height: var(--arbo-target);
	font-size: 0.88rem;
	font-weight: 560;
	color: var(--blue);
	cursor: pointer;
}

.ring-basis-summary:hover {
	color: var(--blue-hover);
}

.ring-basis-note {
	margin: 0.25rem 0 0;
	font-size: 0.86rem;
	line-height: 1.48;
	color: var(--muted);
	max-width: 64ch;
}

.ring-basis-note + .ring-basis-note {
	margin-top: 0.45rem;
}

.ring-basis-link {
	color: var(--blue);
	text-decoration: underline;
	text-underline-offset: 2px;
}

.ring-basis-link:hover {
	color: var(--blue-hover);
}
</style>
