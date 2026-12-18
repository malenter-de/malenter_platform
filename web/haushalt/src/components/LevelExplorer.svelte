<script lang="ts">
// Unified picture block for the start page, every level page, and unit expense
// kinds (concept rule 3): ring with optional whole-budget outer context ring
// and ranked BarRow list, switchable to full-width scaled bars without
// JavaScript via a CSS :has() radio group. Renders pure build-time SVG with
// d3-shape arcs; imports no catalogue, locale module, or formatter.
import { arc as d3Arc, pie as d3Pie } from "d3-shape";
import BarRow from "./BarRow.svelte";

type ChartSlot = "1" | "2" | "3" | "4" | "5" | "6" | "7" | "8" | "other";

export interface ExplorerRow {
	id: string;
	label: string;
	labelLang?: string;
	printedLabel?: string;
	printedLabelLang?: string;
	amountShort: string;
	amountExact: string;
	shareLabel: string;
	share: number;
	maxShare?: number;
	colorSlot?: ChartSlot;
	segmentKey: string;
	href?: string;
	subLabel?: string;
	ringSubLabel?: string;
	subLabelLang?: string;
	reported?: boolean;
}

export interface ExplorerSegment {
	key: string;
	label: string;
	shortLabel?: string;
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
}

export interface OuterRingSliceProps {
	startAngle: number;
	endAngle: number;
	title?: string;
	titleLang?: string;
	href?: string;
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
	/** Anchor id placed on the picture block so drill-down links land directly here. */
	blockId?: string;
	/** Unique radio group name for the ring/bars switch. */
	radioName?: string;
	pictureSwitchLegend: string;
	pictureRingLabel: string;
	pictureBarsLabel: string;
	centreAmountShort: string;
	centreAmountExact: string;
	centreLabel: string;
	centreLabelLang?: string;
	/** Optional link in the ring's centre back up to the parent level ("↑ {parent}"). */
	parentHref?: string;
	parentLabel?: string;
	parentLabelLang?: string;
	sumSummaryPrefix: string;
	sumSummaryAmount: string;
	sumSummaryDetail: string;
	rows: readonly ExplorerRow[];
	segments: readonly ExplorerSegment[];
	outerRing?: OuterRingProps | null;
	/** Optional visible note naming the combined "Other" segment when > 7 children exist. */
	otherNote?: string;
	/** Optional ring-only note shown inside .pics (e.g. negative expense kinds omitted from ring), hidden in bars mode. */
	ringNote?: string;
	/** Optional disclosure summary and note explaining that shares exclude internal charges. */
	expensesBasisSummary?: string;
	expensesBasisNote?: string;
	/** Optional plain-language lens explanation and glossary link shown in the closed fold below the list. */
	lensExplainer?: string;
	lensGlossaryHref?: string;
	lensGlossaryLabel?: string;
}

const {
	blockId = "bild",
	radioName = "picture-mode",
	pictureSwitchLegend,
	pictureRingLabel,
	pictureBarsLabel,
	centreAmountShort,
	centreAmountExact,
	centreLabel,
	centreLabelLang,
	parentHref,
	parentLabel,
	parentLabelLang,
	sumSummaryPrefix,
	sumSummaryAmount,
	sumSummaryDetail,
	rows,
	segments,
	outerRing = null,
	otherNote,
	ringNote,
	expensesBasisSummary,
	expensesBasisNote,
	lensExplainer,
	lensGlossaryHref,
	lensGlossaryLabel,
}: Props = $props();

const RING_SIZE = 480;
const RING_CX = RING_SIZE / 2;
const RING_CY = RING_SIZE / 2;
// 5.6 % share (~0.3519 rad): segments at or above this carry short name + percentage; smaller ones carry a number.
const MIN_LABEL_SHARE = 0.056;
const MIN_LABEL_ANGLE = MIN_LABEL_SHARE * Math.PI * 2;

/** Split a short ring label into at most two balanced word-boundary lines when wider than `maxLineChars`. */
function wrapRingLabel(text: string, maxLineChars = 15): string[] {
	const trimmed = text.trim();
	if (trimmed.length <= maxLineChars || !trimmed.includes(" ")) return [trimmed];
	const words = trimmed.split(/\s+/);
	let bestSplit = 1;
	let bestScore = Number.POSITIVE_INFINITY;
	for (let i = 1; i < words.length; i++) {
		const first = words.slice(0, i).join(" ");
		const second = words.slice(i).join(" ");
		const score = Math.max(first.length, second.length) * 2 + Math.abs(first.length - second.length);
		if (score < bestScore) {
			bestScore = score;
			bestSplit = i;
		}
	}
	return [words.slice(0, bestSplit).join(" "), words.slice(bestSplit).join(" ")];
}

const innerRadius = $derived(outerRing ? 78 : 86);
const outerRadius = $derived(outerRing ? 98 : 108);

const pieLayout = d3Pie<ExplorerSegment>()
	.sort(null)
	.value((d) => Math.max(0, d.value));

const ringData = $derived.by(() => {
	const arcGen = d3Arc<ReturnType<typeof pieLayout>[number]>()
		.innerRadius(innerRadius)
		.outerRadius(outerRadius)
		.padAngle(0.014);

	const edgeR = outerRing ? 110 : 108;
	let nextSmallNum = 1;
	const smallNumberBySegKey = new Map<string, number>();

	const arcs = pieLayout([...segments]).map((datum) => {
		const midAngle = (datum.startAngle + datum.endAngle) / 2;
		const span = datum.endAngle - datum.startAngle;
		const showFullLabel = datum.data.share >= MIN_LABEL_SHARE - 1e-9 || span >= MIN_LABEL_ANGLE - 1e-9;
		const sin = Math.sin(midAngle);
		const cos = Math.cos(midAngle);

		let textAnchor: "start" | "middle" | "end" = "middle";
		let labelX: number;
		let labelY: number;
		let smallNumber: number | undefined;

		if (showFullLabel) {
			if (sin > 0.5) {
				textAnchor = "start";
				labelX = RING_CX + sin * (edgeR + 6);
				labelY = RING_CY - cos * (edgeR + 14);
			} else if (sin < -0.5) {
				textAnchor = "end";
				labelX = RING_CX + sin * (edgeR + 6);
				labelY = RING_CY - cos * (edgeR + 14);
			} else {
				textAnchor = "middle";
				labelX = RING_CX + sin * (edgeR + 12);
				labelY = RING_CY - cos * (edgeR + 24);
			}
			const lines = datum.data.shortLabel ? wrapRingLabel(datum.data.shortLabel) : [datum.data.shareDirectLabel];
			const longestChars = Math.max(...lines.map((l) => l.length), datum.data.shareDirectLabel.length);
			const estW = longestChars * 8.4;
			const padX = 4;
			if (textAnchor === "start") {
				labelX = Math.max(padX, Math.min(labelX, RING_SIZE - padX - estW));
			} else if (textAnchor === "end") {
				labelX = Math.min(RING_SIZE - padX, Math.max(labelX, padX + estW));
			} else {
				labelX = Math.min(RING_SIZE - padX - estW / 2, Math.max(padX + estW / 2, labelX));
			}
			labelY = Math.min(RING_SIZE - 30, Math.max(30, labelY));
		} else {
			smallNumber = nextSmallNum;
			nextSmallNum += 1;
			smallNumberBySegKey.set(datum.data.key, smallNumber);
			labelX = RING_CX + sin * (edgeR + 16);
			labelY = RING_CY - cos * (edgeR + 16);
		}

		return {
			segment: datum.data,
			path: arcGen(datum) ?? "",
			midAngle,
			showFullLabel,
			smallNumber,
			textAnchor,
			labelX: Math.round(labelX * 10) / 10,
			labelY: Math.round(labelY * 10) / 10,
		};
	});

	// Separate adjacent small-segment numbers slightly if very thin slices place them closer than 17 px.
	const smallArcs = arcs.filter((a) => !a.showFullLabel);
	for (let i = 1; i < smallArcs.length; i++) {
		const prev = smallArcs[i - 1];
		const curr = smallArcs[i];
		const dx = curr.labelX - prev.labelX;
		const dy = curr.labelY - prev.labelY;
		const dist = Math.hypot(dx, dy);
		if (dist < 17) {
			const tx = Math.cos(curr.midAngle);
			const ty = Math.sin(curr.midAngle);
			const push = 17 - dist;
			curr.labelX = Math.round((curr.labelX + tx * push) * 10) / 10;
			curr.labelY = Math.round((curr.labelY + ty * push) * 10) / 10;
		}
	}

	return { arcs, smallNumberBySegKey };
});

const outerPaths = $derived.by(() => {
	if (!outerRing) return null;
	const mutedGen = d3Arc<{ startAngle: number; endAngle: number }>().innerRadius(103).outerRadius(107).padAngle(0.01);
	const hlGen = d3Arc<{ startAngle: number; endAngle: number }>().innerRadius(102).outerRadius(110);
	return {
		muted: outerRing.slices.map((s) => ({
			path: mutedGen(s) ?? "",
			title: s.title,
			titleLang: s.titleLang,
			href: s.href,
		})),
		highlight: hlGen(outerRing.highlight) ?? "",
		highlightTitle: outerRing.highlight.title,
		highlightTitleLang: outerRing.highlight.titleLang,
		colorSlot: outerRing.colorSlot,
	};
});

const firstOtherRowId = $derived(rows.find((r) => r.segmentKey === "other")?.id ?? null);
const fallbackMaxShare = $derived(rows.reduce((max, r) => (r.reported !== false ? Math.max(max, r.share) : max), 0));
</script>

<div id={blockId} class="level-explorer" data-level-explorer>
	<fieldset class="pic-switch" data-picture-switch>
		<legend class="pic-switch-legend">{pictureSwitchLegend}</legend>
		<div class="pic-switch-options">
			<label class="pic-option">
				<input type="radio" name={radioName} value="ring" checked data-picture-choice>
				<span>{pictureRingLabel}</span>
			</label>
			<label class="pic-option">
				<input type="radio" name={radioName} value="bars" data-picture-choice>
				<span>{pictureBarsLabel}</span>
			</label>
		</div>
	</fieldset>

	<div class="explorer-grid">
		<div class="pics">
			<div class="pic-ring">
				<div class={`ring-box${outerRing ? " ring-box-outer" : ""}`}>
					<svg class="ring-svg" viewBox={`0 0 ${RING_SIZE} ${RING_SIZE}`} aria-hidden="true" focusable="false">
						<g transform={`translate(${RING_CX}, ${RING_CY})`}>
							{#if outerPaths}
								{#each outerPaths.muted as slice, idx (idx)}
									{#if slice.href}
										<!-- biome-ignore lint/a11y/useAnchorContent: pointer-only outer-ring sibling link; keyboard and screen-reader navigation uses the trail and ranked list -->
										<a class="ring-rest-slice" href={slice.href} tabindex="-1" aria-hidden="true" data-outer-slice>
											{#if slice.title}
												<title lang={slice.titleLang}>{slice.title}</title>
											{/if}
											<path class="ring-rest" d={slice.path} />
										</a>
									{:else}
										<g class="ring-rest-slice" data-outer-slice>
											{#if slice.title}
												<title lang={slice.titleLang}>{slice.title}</title>
											{/if}
											<path class="ring-rest" d={slice.path} />
										</g>
									{/if}
								{/each}
								<g class="ring-hl-slice">
									{#if outerPaths.highlightTitle}
										<title lang={outerPaths.highlightTitleLang}>{outerPaths.highlightTitle}</title>
									{/if}
									<path class={`ring-hl slot-${outerPaths.colorSlot}`} d={outerPaths.highlight} />
								</g>
							{/if}

							{#each ringData.arcs as item (item.segment.key)}
								{@const segHref = item.segment.href ?? (item.segment.isOther ? "#rest" : undefined)}
								{#if segHref}
									<!-- biome-ignore lint/a11y/useAnchorContent: pointer-only ring segment link; keyboard and screen-reader navigation uses the ranked BarRow list -->
									<a
										href={segHref}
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

						{#each ringData.arcs as item (item.segment.key)}
							{#if item.showFullLabel}
								<text
									class="ring-label ring-label-full tnum"
									x={item.labelX}
									y={item.labelY}
									text-anchor={item.textAnchor}
									dominant-baseline="middle"
									data-ring-label="full"
								>
									{#if item.segment.shortLabel}
										{@const nameLines = wrapRingLabel(item.segment.shortLabel)}
										{#each nameLines as line, lineIdx (lineIdx)}
											<tspan
												class="ring-label-name"
												x={item.labelX}
												dy={lineIdx === 0 ? (nameLines.length > 1 ? "-1.05em" : "-0.55em") : "1.15em"}
												lang={item.segment.labelLang}
											>
												{line}
											</tspan>
										{/each}
										<tspan class="ring-label-pct" x={item.labelX} dy="1.2em">
											{item.segment.shareDirectLabel}
										</tspan>
									{:else}
										{item.segment.shareDirectLabel}
									{/if}
								</text>
							{:else if item.smallNumber !== undefined}
								<text
									class="ring-label ring-label-num tnum"
									x={item.labelX}
									y={item.labelY}
									text-anchor="middle"
									dominant-baseline="middle"
									data-ring-label="number"
								>
									{item.smallNumber}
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
						{#if parentHref && parentLabel}
							<a class="rc-parent" href={parentHref} data-ring-parent>
								↑ <span lang={parentLabelLang}>{parentLabel}</span>
							</a>
						{/if}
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
				{#if ringNote}
					<p class="ring-only-note" data-ring-only>{ringNote}</p>
				{/if}
			</div>
		</div>

		<div class="explorer-list">
			<ol class="ranked-list">
				{#each rows as row (row.id)}
					<li id={row.id === firstOtherRowId ? "rest" : undefined} data-seg={row.segmentKey}>
						<BarRow
							label={row.label}
							labelLang={row.labelLang}
							printedLabel={row.printedLabel}
							printedLabelLang={row.printedLabelLang}
							amountShort={row.amountShort}
							amountExact={row.amountExact}
							shareLabel={row.shareLabel}
							share={row.share}
							maxShare={row.maxShare ?? fallbackMaxShare}
							href={row.href}
							colorSlot={row.colorSlot}
							segmentNumber={ringData.smallNumberBySegKey.get(row.segmentKey)}
							subLabel={row.subLabel}
							ringSubLabel={row.ringSubLabel}
							subLabelLang={row.subLabelLang}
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
			{:else if expensesBasisNote}
				<p class="ring-basis-note" data-ring-basis-note>{expensesBasisNote}</p>
			{/if}
		</div>
	</div>
</div>

<style>
.level-explorer {
	display: grid;
	gap: 1.1rem;
	scroll-margin-top: 5.5rem;
}

.pic-switch {
	margin: 0;
	padding: 0;
	border: 0;
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 0.45rem 0.75rem;
}

.pic-switch-legend {
	float: left;
	padding: 0;
	margin-inline-end: 0.25rem;
	font-size: 0.88rem;
	font-weight: 560;
	color: var(--muted);
}

.pic-switch-options {
	display: inline-flex;
	flex-wrap: wrap;
	gap: 0.4rem;
}

.pic-option {
	position: relative;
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

.pic-option:hover {
	background: var(--surface-2);
}

.pic-option input {
	position: absolute;
	opacity: 0;
	width: 1px;
	height: 1px;
	margin: 0;
}

.pic-option:has(input:checked),
:global(html[data-picture="bars"]) .pic-option:has(input[value="bars"]) {
	background: var(--blue);
	border-color: var(--blue);
	color: var(--on-blue);
	font-weight: 620;
}

.pic-option:has(input:checked) span::before,
:global(html[data-picture="bars"]) .pic-option:has(input[value="bars"]) span::before {
	content: "✓ ";
	white-space: pre;
}

:global(html[data-picture="bars"]) .pic-option:has(input[value="ring"]) {
	background: var(--surface);
	border-color: var(--arbo-border-strong);
	color: var(--ink);
	font-weight: 560;
}

:global(html[data-picture="bars"]) .pic-option:has(input[value="ring"]) span::before {
	content: none;
}

.pic-option:has(input:focus-visible) {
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
		grid-template-columns: minmax(22rem, 31rem) minmax(0, 1fr);
		column-gap: 2.5rem;
	}

	.pics {
		position: sticky;
		top: 5.5rem;
	}
}

/* Bars mode (no JavaScript via :has(), plus pre-paint persisted html[data-picture="bars"]):
   remove the ring, span the list full width, thicken bars to 1.25 rem, scale to the
   largest value, and place the amount at the bar's end. */
.level-explorer:has(input[value="bars"]:checked) .pics,
:global(html[data-picture="bars"]) .level-explorer .pics {
	display: none;
}

.level-explorer:has(input[value="bars"]:checked) .explorer-grid,
:global(html[data-picture="bars"]) .level-explorer .explorer-grid {
	grid-template-columns: minmax(0, 1fr);
}

.level-explorer:has(input[value="bars"]:checked) :global(.bar-row:not(.is-unreported)),
:global(html[data-picture="bars"]) .level-explorer :global(.bar-row:not(.is-unreported)) {
	grid-template-areas:
		"label label"
		"track values"
		"sub sub";
	gap: 0.35rem 0.75rem;
}

.level-explorer:has(input[value="bars"]:checked) :global(.bar-track-wrap),
:global(html[data-picture="bars"]) .level-explorer :global(.bar-track-wrap) {
	height: 1.25rem;
	border-radius: var(--radius);
}

.level-explorer:has(input[value="bars"]:checked) :global(.bar-fill-share),
:global(html[data-picture="bars"]) .level-explorer :global(.bar-fill-share) {
	display: none;
}

.level-explorer:has(input[value="bars"]:checked) :global(.bar-fill-scaled),
:global(html[data-picture="bars"]) .level-explorer :global(.bar-fill-scaled) {
	display: inline;
}

.level-explorer:has(input[value="bars"]:checked) :global(.bar-num),
.level-explorer:has(input[value="bars"]:checked) :global(.bar-mark),
.level-explorer:has(input[value="bars"]:checked) :global(.bar-sub-ring),
.level-explorer:has(input[value="bars"]:checked) :global(.bar-sub-ring-only),
:global(html[data-picture="bars"]) .level-explorer :global(.bar-num),
:global(html[data-picture="bars"]) .level-explorer :global(.bar-mark),
:global(html[data-picture="bars"]) .level-explorer :global(.bar-sub-ring),
:global(html[data-picture="bars"]) .level-explorer :global(.bar-sub-ring-only) {
	display: none;
}

.pics {
	min-width: 0;
}

.ring-box {
	position: relative;
	container-type: inline-size;
	width: min(100%, 480px);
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
	fill: var(--arbo-cat-slate);
	stroke: var(--ground);
	stroke-width: 1.5;
}

a.ring-rest-slice {
	cursor: pointer;
}

a.ring-rest-slice:hover .ring-rest {
	fill: var(--blue);
}

.ring-hl {
	stroke: var(--ground);
	stroke-width: 1.5;
}

.ring-label {
	fill: var(--ink);
	font-size: 15.5px;
	font-weight: 600;
	font-family: var(--body);
	paint-order: stroke;
	stroke: var(--ground);
	stroke-width: 3.5px;
	stroke-linejoin: round;
}

.ring-label-name {
	font-size: 15px;
	font-weight: 560;
}

.ring-label-pct {
	font-size: 15.5px;
	font-weight: 650;
}

.ring-label-num {
	font-size: 15.5px;
	font-weight: 700;
}

.ring-centre {
	position: absolute;
	inset: 37.5% 37.5%;
	display: flex;
	flex-direction: column;
	align-items: center;
	justify-content: center;
	text-align: center;
	gap: 0.1rem;
	pointer-events: none;
}

.ring-box-outer .ring-centre {
	inset: 38.6% 38.6%;
}

.rc-amt {
	font-size: clamp(0.74rem, 3.5cqi, 1.04rem);
	font-weight: 650;
	line-height: 1.12;
	letter-spacing: -0.02em;
	color: var(--ink);
	max-width: 100%;
	overflow-wrap: break-word;
}

.rc-lbl {
	font-size: clamp(0.62rem, 2.5cqi, 0.76rem);
	line-height: 1.15;
	color: var(--muted);
	max-width: 100%;
	overflow-wrap: anywhere;
	hyphens: auto;
}

.rc-parent {
	pointer-events: auto;
	display: inline-flex;
	align-items: center;
	justify-content: center;
	min-height: 1.45rem;
	padding: 0.08rem 0.2rem;
	margin-top: 0.06rem;
	font-size: clamp(0.65rem, 2.5cqi, 0.78rem);
	line-height: 1.15;
	font-weight: 600;
	color: var(--blue);
	text-decoration: underline;
	text-underline-offset: 0.16em;
	max-width: 100%;
	overflow-wrap: anywhere;
}

.rc-parent:hover {
	color: var(--blue-hover);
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

.ring-only-note {
	margin: 0.55rem auto 0;
	text-align: center;
	font-size: 0.84rem;
	line-height: 1.45;
	color: var(--muted);
	max-width: 38ch;
}

.other-swatch {
	flex: none;
	width: 0.75rem;
	height: 0.75rem;
	border-radius: 3px;
	background: var(--arbo-chart-other);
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

.ranked-list li[id="rest"] {
	scroll-margin-top: 5.5rem;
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
