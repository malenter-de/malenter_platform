<script lang="ts">
// Build-time step chart for municipal tax assessment rates (Hebesätze) across
// fiscal years. Renders SVG with D3 scales and curveStepAfter; missing years
// AND documented breaks interrupt the step path cleanly (never plotted as zero
// and never bridging across a break). Marks source switches (e.g. statistics ->
// budget bylaws) with a vertical line and label, and prints verbatim break
// sentences directly below the chart. Uses only portal colour tokens
// (--hh-color via slot-* and shade-*) and .is-actual markers.
// Imports no catalogue or formatter.

import { scaleLinear } from "d3-scale";
import type {
	BreakNoteEntry,
	ChartYTick,
	ResolvedSeriesBreak,
	StepChartSeries,
	StepSeriesPoint,
	TaxRatesSourceTransition,
} from "../lib/finance-stats.ts";

interface Props {
	idPrefix: string;
	captionTitle: string;
	description: string;
	altSentence: string;
	years: readonly number[];
	yTicks: readonly ChartYTick[];
	series: readonly StepChartSeries[];
	breaks?: readonly ResolvedSeriesBreak[];
	breakNotes?: readonly BreakNoteEntry[];
	breakLegendLabel?: string;
	/** When set, a break note whose verbatim text equals this string is omitted below the chart (already shown above). */
	omitLeadBreakText?: string | null;
	/** Hide the prose source-transition paragraph below the chart (e.g. when moved into the folded table). */
	hideSourceNote?: boolean;
	sourceTransition?: TaxRatesSourceTransition | null;
	/** Optional fixed geometry overrides so multiple stacked charts share exact year alignment. */
	fixedPadLeft?: number;
	fixedPadRight?: number;
	fixedWidth?: number;
}

const {
	idPrefix,
	captionTitle,
	description,
	altSentence,
	years,
	yTicks,
	series,
	breaks = [],
	breakNotes = [],
	breakLegendLabel,
	omitLeadBreakText = null,
	hideSourceNote = false,
	sourceTransition = null,
	fixedPadLeft,
	fixedPadRight,
	fixedWidth,
}: Props = $props();

const NARROW_WIDTH = 360;
const isAligned = $derived(fixedWidth !== undefined);

/** Split a series's points into contiguous segments interrupted at null values AND at any break year. */
function splitStepSegments(points: readonly StepSeriesPoint[], breakYears: ReadonlySet<number>): StepSeriesPoint[][] {
	const segments: StepSeriesPoint[][] = [];
	let current: StepSeriesPoint[] = [];
	for (const pt of points) {
		if (pt.value === null) {
			if (current.length > 0) {
				segments.push(current);
				current = [];
			}
			continue;
		}
		if (breakYears.has(pt.year) && current.length > 0) {
			segments.push(current);
			current = [pt];
		} else {
			current.push(pt);
		}
	}
	if (current.length > 0) segments.push(current);
	return segments;
}

function buildStepLayout(isNarrow: boolean) {
	const count = Math.max(1, years.length);
	const maxTickLen = yTicks.length > 0 ? Math.max(...yTicks.map((t) => t.label.length)) : 0;
	const padLeft = isNarrow ? Math.max(66, Math.ceil(maxTickLen * 11) + 14) : (fixedPadLeft ?? 80);
	const padRight = isNarrow ? 18 : (fixedPadRight ?? 32);
	const padTop = breaks.length > 0 || sourceTransition ? (isNarrow ? 48 : 40) : isNarrow ? 28 : 24;
	const padBottom = isNarrow ? 42 : isAligned ? 58 : 44;
	const height = isNarrow ? 218 : isAligned ? 258 : 244;
	const width = isNarrow ? NARROW_WIDTH : (fixedWidth ?? Math.min(620, Math.max(480, padLeft + padRight + count * 22)));
	const minYear = years[0] ?? 0;
	const maxYear = years[years.length - 1] ?? minYear + 1;

	const allVals: number[] = yTicks.map((t) => t.value);
	for (const s of series) {
		for (const p of s.points) {
			if (p.value !== null) allVals.push(p.value);
		}
	}
	const minVal = allVals.length > 0 ? Math.min(...allVals) : 0;
	const maxVal = allVals.length > 0 ? Math.max(...allVals) : 100;

	const xScale = scaleLinear()
		.domain([minYear, maxYear === minYear ? minYear + 1 : maxYear])
		.range([padLeft, width - padRight]);
	const yScale = scaleLinear()
		.domain([minVal, maxVal === minVal ? minVal + 10 : maxVal])
		.range([height - padBottom, padTop]);

	const sparseTicks = years.length > 12;
	const tickW = isNarrow ? 44 : 36;
	const tickPad = isNarrow ? 12 : 10;
	const tickBounds = (x: number, anchor: "start" | "middle" | "end") =>
		anchor === "start" ? [x, x + tickW] : anchor === "end" ? [x - tickW, x] : [x - tickW / 2, x + tickW / 2];
	const makeTick = (year: number, idx: number) => {
		const rawX = Math.round(xScale(year) * 10) / 10;
		const anchor: "start" | "middle" | "end" =
			isNarrow && idx === 0 ? "start" : isNarrow && idx === years.length - 1 ? "end" : "middle";
		const x = anchor === "start" ? padLeft : anchor === "end" ? Math.min(width - 4, rawX + 12) : rawX;
		const [left, right] = tickBounds(x, anchor);
		return { year, x, anchor, left, right };
	};
	const lastYearTick = years[years.length - 1];
	const lastTick = lastYearTick !== undefined ? makeTick(lastYearTick, years.length - 1) : null;
	const xTicks: { year: number; x: number; anchor: "start" | "middle" | "end"; left: number; right: number }[] = [];
	for (let idx = 0; idx < years.length; idx++) {
		const year = years[idx];
		const isFirst = idx === 0;
		const isLast = idx === years.length - 1;
		const cand = makeTick(year, idx);
		if (isFirst || isLast) {
			if (isLast && xTicks.length > 0 && cand.left < xTicks[xTicks.length - 1].right + tickPad) {
				if (xTicks.length > 1) xTicks.pop();
			}
			if (xTicks.length === 0 || xTicks[xTicks.length - 1].year !== year) {
				xTicks.push(cand);
			}
			continue;
		}
		if (sparseTicks && year % 5 !== 0) continue;
		const prevRight = xTicks[xTicks.length - 1]?.right ?? -Infinity;
		const lastLeft = lastTick ? lastTick.left : Infinity;
		if (cand.left >= prevRight + tickPad && cand.right + tickPad <= lastLeft) {
			xTicks.push(cand);
		}
	}
	const midTickIdx = xTicks.length >= 3 ? Math.floor(xTicks.length / 2) : -1;
	const xTicksStyled = xTicks.map((t, i) => ({
		...t,
		phoneKeep: i === 0 || i === xTicks.length - 1 || i === midTickIdx,
	}));

	const rawGridTicks = yTicks.map((yt, idx) => ({
		value: yt.value,
		label: yt.label,
		y: Math.round(yScale(yt.value) * 10) / 10,
		phoneKeep: idx === 0 || idx === yTicks.length - 1,
	}));
	let gridTicks = rawGridTicks;
	if (isNarrow && rawGridTicks.length > 2) {
		const sorted = [...rawGridTicks].sort((a, b) => b.y - a.y);
		const kept = [sorted[0]];
		const topTick = sorted[sorted.length - 1];
		for (let i = 1; i < sorted.length - 1; i += 1) {
			const prev = kept[kept.length - 1];
			if (prev.y - sorted[i].y >= 22 && sorted[i].y - topTick.y >= 22) {
				kept.push(sorted[i]);
			}
		}
		if (kept[kept.length - 1].value !== topTick.value) kept.push(topTick);
		gridTicks = kept;
	}

	const buildStepPath = (seg: readonly StepSeriesPoint[]) => {
		if (seg.length < 2) return "";
		const fmt = (n: number) => (isNarrow ? String(Math.round(n)) : String(Math.round(n * 10) / 10));
		let prevY = fmt(yScale(seg[0].value ?? 0));
		let d = `M${fmt(xScale(seg[0].year))},${prevY}`;
		for (let i = 1; i < seg.length; i += 1) {
			const x = fmt(xScale(seg[i].year));
			const y = fmt(yScale(seg[i].value ?? 0));
			if (y !== prevY) {
				d += `H${x}V${y}`;
				prevY = y;
			}
		}
		const lastX = fmt(xScale(seg[seg.length - 1].year));
		if (!d.endsWith(`H${lastX}`)) d += `H${lastX}`;
		return d;
	};

	const renderedSeries = series.map((s) => {
		const breakSet = new Set(s.breakYears ?? []);
		const segs = splitStepSegments(s.points, breakSet);
		const segmentPaths = segs.map(buildStepPath).filter((d) => d.length > 0);
		const plottedPoints = s.points
			.filter((p): p is StepSeriesPoint & { value: number } => p.value !== null)
			.map((p) => ({
				...p,
				x: Math.round(xScale(p.year) * 10) / 10,
				y: Math.round(yScale(p.value) * 10) / 10,
			}));
		const markerPath = (pts: typeof plottedPoints) =>
			pts
				.map((pt) => {
					const rx = Math.round(pt.x);
					const ry = Math.round(pt.y);
					if (s.markerShape === "square") return `M${rx - 2},${ry - 2}h5v5h-5Z`;
					if (s.markerShape === "diamond") return `M${rx},${ry - 3}l3,3l-3,3l-3,-3Z`;
					return `M${rx - 3},${ry}a3,3 0 1,0 6,0a3,3 0 1,0 -6,0`;
				})
				.join("");
		return {
			...s,
			segmentPaths,
			plottedPoints,
			actualMarkerPath: markerPath(plottedPoints.filter((p) => p.sourceKind !== "bylaw")),
			bylawMarkerPath: markerPath(plottedPoints.filter((p) => p.sourceKind === "bylaw")),
		};
	});

	const sourceYear =
		sourceTransition && sourceTransition.year > minYear && sourceTransition.year <= maxYear
			? sourceTransition.year
			: null;

	const visibleBreakNotes = breakNotes
		.filter((n) => !omitLeadBreakText || n.text.trim() !== omitLeadBreakText.trim())
		.map((n, idx) => ({ num: idx + 1, year: n.year, text: n.text }));
	const visibleNumByYear = new Map<number, number>();
	for (const n of visibleBreakNotes) {
		if (!visibleNumByYear.has(n.year)) visibleNumByYear.set(n.year, n.num);
	}

	const labelCharW = isNarrow ? 8.2 : 7.6;
	const breakLines = breaks
		.filter((b) => b.year > minYear && b.year <= maxYear)
		.map((b) => {
			const x = Math.round(((xScale(b.year - 1) + xScale(b.year)) / 2) * 10) / 10;
			const num = visibleNumByYear.get(b.year) ?? null;
			const shownText = num !== null ? String(num) : b.label;
			const halfW = Math.ceil((shownText.length * labelCharW) / 2) + 4;
			const labelX = Math.round(Math.max(halfW + 4, Math.min(width - halfW - 4, x)) * 10) / 10;
			return { year: b.year, num, label: b.label, x, labelX, anchor: "middle" as const };
		});

	const sourceLine =
		sourceYear !== null && sourceTransition && !breakLines.some((b) => b.year === sourceYear)
			? (() => {
					const x = Math.round(((xScale(sourceYear - 1) + xScale(sourceYear)) / 2) * 10) / 10;
					const halfW = Math.ceil((sourceTransition.label.length * labelCharW) / 2) + 4;
					const labelX = Math.round(Math.max(halfW + 4, Math.min(width - halfW - 4, x)) * 10) / 10;
					return { year: sourceYear, label: sourceTransition.label, x, labelX, anchor: "middle" as const };
				})()
			: null;

	const gridPath = gridTicks.map((gt) => `M${padLeft},${gt.y}H${width - padRight}`).join("");

	return {
		width,
		height,
		padLeft,
		padRight,
		padTop,
		padBottom,
		xTicks: xTicksStyled,
		gridTicks,
		gridPath,
		renderedSeries,
		breakLines,
		visibleBreakNotes,
		sourceLine,
	};
}

const layout = $derived.by(() => buildStepLayout(false));
const narrowLayout = $derived.by(() => (isAligned ? null : buildStepLayout(true)));

const capId = $derived(`${idPrefix}-cap`);
const titleId = $derived(`${idPrefix}-title`);
const descId = $derived(`${idPrefix}-desc`);
</script>

<figure class={`step-chart arbo-surface${isAligned ? " is-aligned" : ""}`} data-step-series-chart>
	<figcaption id={capId}>
		<strong class="cap-title">{captionTitle}</strong>
		<span class="chart-legend" data-step-chart-legend>
			{#each series as s (s.code)}
				<span class={`leg-item slot-${s.colorSlot} shade-${s.colorShade}`} data-series-legend={s.code}>
					<span class={`leg-line is-${s.lineStyle} shape-${s.markerShape}`} aria-hidden="true"></span>
					{s.label}
				</span>
			{/each}
			{#if layout.breakLines.length > 0 && breakLegendLabel}
				<span class="leg-item" data-step-break-legend>
					<span class="leg-break-rule" aria-hidden="true"></span>
					{breakLegendLabel}
				</span>
			{/if}
			{#if layout.sourceLine && sourceTransition}
				<span class="leg-item" data-step-source-legend>
					<span class="leg-source-rule" aria-hidden="true"></span>
					{sourceTransition.label} ({sourceTransition.year})
				</span>
			{/if}
			{#if sourceTransition}
				<span class="leg-item" data-step-bylaw-legend>
					<span class="leg-hollow" aria-hidden="true"></span>
					{sourceTransition.markerLegend}
				</span>
			{/if}
		</span>
	</figcaption>
	{#if description.trim().length > 0}
		<p class="chart-desc">{description}</p>
	{/if}

	<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
	<!-- biome-ignore lint/a11y/noNoninteractiveTabindex: keyboard-focusable scroll container for wide year series (WCAG 2.1.1) -->
	<section class="chart-scroll" tabindex="0" aria-labelledby={capId}>
		<svg
			class="step-svg-desktop"
			viewBox={`0 0 ${layout.width} ${layout.height}`}
			role="img"
			aria-labelledby={`${titleId} ${descId}`}
			data-aligned-year-svg
		>
			<title id={titleId}>{captionTitle}</title>
			<desc id={descId}>{altSentence}</desc>

			{#if layout.gridPath}
				<path d={layout.gridPath} class="chart-grid" />
			{/if}
			{#each layout.gridTicks as gt (gt.value)}
				<text
					class={gt.phoneKeep ? "y-tick tnum" : "y-tick y-tick-desktop-only tnum"}
					x={layout.padLeft - 8}
					y={gt.y + 4}
				>
					{gt.label}
				</text>
			{/each}

			<line
				x1={layout.padLeft}
				x2={layout.width - layout.padRight}
				y1={layout.height - layout.padBottom}
				y2={layout.height - layout.padBottom}
				class="chart-axis"
			/>

			{#each layout.breakLines as brk (brk.year)}
				<g class="step-break-marker" data-series-break-line={brk.year}>
					<line
						x1={brk.x}
						x2={brk.x}
						y1={layout.padTop - 8}
						y2={layout.height - layout.padBottom + 4}
						class="step-break-line"
					/>
					{#if brk.num !== null}
						<text
							class="step-break-label tnum"
							x={brk.labelX}
							y={22}
							text-anchor={brk.anchor}
							data-break-badge={brk.num}
						>
							{brk.num}
						</text>
					{:else}
						<text class="step-break-label" x={brk.labelX} y={22} text-anchor={brk.anchor} data-decision-mark={brk.year}>
							{brk.label}
						</text>
					{/if}
				</g>
			{/each}

			{#if layout.sourceLine}
				<g class="step-source-marker" data-source-transition-line={layout.sourceLine.year}>
					<line
						x1={layout.sourceLine.x}
						x2={layout.sourceLine.x}
						y1={layout.padTop - 8}
						y2={layout.height - layout.padBottom + 4}
						class="step-source-line"
					/>
					<text class="step-source-label" x={layout.sourceLine.labelX} y={16} text-anchor={layout.sourceLine.anchor}>
						{layout.sourceLine.label}
					</text>
				</g>
			{/if}

			{#each layout.renderedSeries as s (s.code)}
				<g
					class={`step-series slot-${s.colorSlot} shade-${s.colorShade}`}
					data-step-series={s.code}
					data-slot={s.colorSlot}
				>
					{#each s.segmentPaths as pathD, segIdx (`${s.code}-seg-${segIdx}`)}
						<path class={`step-path is-${s.lineStyle}`} d={pathD} fill="none" />
					{/each}
					{#each s.plottedPoints as pt (pt.year)}
						<g data-step-point={pt.year} data-point-source={pt.sourceKind ?? undefined}>
							<title>{pt.markAlt}</title>
							{#if s.markerShape === "square"}
								{#if pt.sourceKind === "bylaw"}
									<rect class="step-marker is-bylaw" x={pt.x - 3} y={pt.y - 3} width="6" height="6" />
								{:else}
									<rect class="step-marker is-actual" x={pt.x - 3} y={pt.y - 3} width="6" height="6" />
								{/if}
							{:else if s.markerShape === "diamond"}
								{#if pt.sourceKind === "bylaw"}
									<polygon
										class="step-marker is-bylaw"
										points={`${pt.x},${pt.y - 4.2} ${pt.x + 4.2},${pt.y} ${pt.x},${pt.y + 4.2} ${pt.x - 4.2},${pt.y}`}
									/>
								{:else}
									<polygon
										class="step-marker is-actual"
										points={`${pt.x},${pt.y - 4.2} ${pt.x + 4.2},${pt.y} ${pt.x},${pt.y + 4.2} ${pt.x - 4.2},${pt.y}`}
									/>
								{/if}
							{:else if pt.sourceKind === "bylaw"}
								<circle class="step-marker is-bylaw" cx={pt.x} cy={pt.y} r="3.2" />
							{:else}
								<circle class="step-marker is-actual" cx={pt.x} cy={pt.y} r="3.2" />
							{/if}
						</g>
					{/each}
				</g>
			{/each}

			{#each layout.xTicks as xt (xt.year)}
				<text
					class={xt.phoneKeep ? "year-tick tnum" : "year-tick year-tick-desktop-only tnum"}
					x={xt.x}
					y={layout.height - 10}
					text-anchor={xt.anchor}
					data-axis-year={xt.year}
				>
					{xt.year}
				</text>
			{/each}
		</svg>

		{#if narrowLayout}
			<svg
				class="step-svg-narrow"
				viewBox={`0 0 ${narrowLayout.width} ${narrowLayout.height}`}
				role="img"
				aria-labelledby={`${titleId} ${descId}`}
				data-aligned-year-svg
			>
				<title>{captionTitle}</title>
				{#if narrowLayout.gridPath}
					<path d={narrowLayout.gridPath} class="chart-grid" />
				{/if}
				{#each narrowLayout.gridTicks as gt (gt.value)}
					<text class="y-tick tnum" x={narrowLayout.padLeft - 6} y={Math.round(gt.y + 5)}>{gt.label}</text>
				{/each}

				<line
					x1={narrowLayout.padLeft}
					x2={narrowLayout.width - narrowLayout.padRight}
					y1={narrowLayout.height - narrowLayout.padBottom}
					y2={narrowLayout.height - narrowLayout.padBottom}
					class="chart-axis"
				/>

				{#each narrowLayout.breakLines as brk (brk.year)}
					<line
						x1={brk.x}
						x2={brk.x}
						y1={narrowLayout.padTop - 8}
						y2={narrowLayout.height - narrowLayout.padBottom + 4}
						class="step-break-line"
					/>
					{#if brk.num !== null}
						<text class="step-break-label tnum" x={brk.labelX} y={22} text-anchor={brk.anchor}>
							{brk.num}
						</text>
					{:else}
						<text class="step-break-label" x={brk.labelX} y={22} text-anchor={brk.anchor}>
							{brk.label}
						</text>
					{/if}
				{/each}

				{#if narrowLayout.sourceLine}
					<g class="step-source-marker">
						<line
							x1={narrowLayout.sourceLine.x}
							x2={narrowLayout.sourceLine.x}
							y1={narrowLayout.padTop - 8}
							y2={narrowLayout.height - narrowLayout.padBottom + 4}
							class="step-source-line"
						/>
						<text
							class="step-source-label"
							x={narrowLayout.sourceLine.labelX}
							y={20}
							text-anchor={narrowLayout.sourceLine.anchor}
						>
							{narrowLayout.sourceLine.label}
						</text>
					</g>
				{/if}

				{#each narrowLayout.renderedSeries as s (s.code)}
					<g class={`step-series slot-${s.colorSlot} shade-${s.colorShade}`}>
						{#each s.segmentPaths as pathD, segIdx (`${s.code}-n-seg-${segIdx}`)}
							<path class={`step-path is-${s.lineStyle}`} d={pathD} fill="none" />
						{/each}
						{#if s.actualMarkerPath}
							<path class="step-marker is-actual" d={s.actualMarkerPath} />
						{/if}
						{#if s.bylawMarkerPath}
							<path class="step-marker is-bylaw" d={s.bylawMarkerPath} />
						{/if}
					</g>
				{/each}

				{#each narrowLayout.xTicks as xt (xt.year)}
					<text class="year-tick tnum" x={xt.x} y={narrowLayout.height - 12} text-anchor={xt.anchor}>
						{xt.year}
					</text>
				{/each}
			</svg>
		{/if}
	</section>

	{#if layout.visibleBreakNotes.length > 0}
		<ol class="step-break-notes" data-chart-break-notes>
			{#each layout.visibleBreakNotes as note (`${note.num}-${note.year}-${note.text}`)}
				<li data-break-note-num={note.num} data-break-note-year={note.year}>
					<span class="break-num-badge tnum" aria-hidden="true">{note.num}</span>
					<strong class="tnum">{note.year}:</strong>{" "}{note.text}
				</li>
			{/each}
		</ol>
	{/if}

	{#if sourceTransition && !hideSourceNote}
		<p class="step-source-note" data-source-transition-note>
			{sourceTransition.note}
		</p>
	{/if}
</figure>

<style>
.step-chart {
	margin: 0;
	padding: 1.15rem 1.25rem;
	max-width: 58rem;
	min-width: 0;
}

.step-chart figcaption {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	justify-content: space-between;
	gap: 0.45rem 1.25rem;
	margin-bottom: 0.55rem;
	font-size: 0.92rem;
	color: var(--ink);
}

.cap-title {
	font-weight: 600;
}

.chart-desc {
	margin: 0 0 0.75rem;
	font-size: 0.86rem;
	line-height: 1.45;
	color: var(--muted);
	max-width: 68ch;
}

.chart-legend {
	display: flex;
	flex-wrap: wrap;
	gap: 0.4rem 1.05rem;
	font-size: 0.84rem;
	color: var(--muted);
}

.leg-item {
	display: inline-flex;
	align-items: center;
	gap: 0.4rem;
}

.leg-line {
	display: inline-block;
	width: 1.25rem;
	height: 0;
	border-top: 2.5px solid var(--hh-color);
	position: relative;
}

.leg-line.is-dashed {
	border-top-style: dashed;
}

.leg-line.is-dotted {
	border-top-style: dotted;
}

.leg-break-rule {
	display: inline-block;
	width: 0;
	height: 0.9rem;
	border-left: 1.5px dashed var(--muted);
}

.leg-hollow {
	display: inline-block;
	width: 0.6rem;
	height: 0.6rem;
	border: 2px solid var(--ink);
	border-radius: 50%;
}

.leg-source-rule {
	display: inline-block;
	width: 0;
	height: 0.9rem;
	border-left: 1.5px dotted var(--ink);
}

.chart-scroll {
	max-width: 100%;
	overflow-x: auto;
}

.step-chart :global(.step-svg-desktop) {
	display: block;
	width: 100%;
	min-width: 0;
	height: auto;
}

.step-chart :global(.step-svg-narrow) {
	display: none;
	width: 100%;
	min-width: 0;
	height: auto;
}

.step-chart :global(.chart-grid) {
	stroke: var(--arbo-hairline);
	stroke-width: 1;
}

.step-chart :global(.chart-axis) {
	stroke: var(--arbo-border-strong);
	stroke-width: 1.5;
}

.step-chart :global(.step-break-line) {
	stroke: var(--muted);
	stroke-width: 1.25;
	stroke-dasharray: 4 3;
}

.step-chart :global(.step-source-line) {
	stroke: var(--ink);
	stroke-width: 1.25;
	stroke-dasharray: 2 3;
}

.step-chart :global(.step-break-label),
.step-chart :global(.step-source-label) {
	fill: var(--muted);
	font-size: 11.5px;
	font-weight: 560;
	font-family: var(--body);
}

.step-chart :global(.step-path) {
	stroke: var(--hh-color);
	stroke-width: 2.25;
	stroke-linejoin: miter;
}

.step-chart :global(.step-path.is-dashed) {
	stroke-dasharray: 6 3;
}

.step-chart :global(.step-path.is-dotted) {
	stroke-dasharray: 2 3;
}

.step-chart :global(.step-marker) {
	fill: var(--hh-color);
	stroke: var(--hh-color);
	stroke-width: 1.5;
}

.step-chart :global(.step-marker.is-bylaw) {
	fill: var(--surface);
	stroke: var(--hh-color);
	stroke-width: 2;
}

.step-chart :global(.y-tick),
.step-chart :global(.year-tick) {
	fill: var(--muted);
	font-size: 11.5px;
	font-family: var(--body);
}

.step-chart :global(.y-tick) {
	text-anchor: end;
}

.step-chart :global(.year-tick) {
	font-size: 12px;
	font-weight: 540;
}

.step-break-notes {
	margin: 0.65rem 0 0;
	padding-inline-start: 0;
	list-style: none;
	display: grid;
	gap: 0.25rem;
	font-size: 0.84rem;
	line-height: 1.45;
	color: var(--muted);
	max-width: 72ch;
}

.break-num-badge {
	display: inline-flex;
	align-items: center;
	justify-content: center;
	min-width: 1.25em;
	height: 1.25em;
	margin-inline-end: 0.35rem;
	padding: 0 0.25em;
	border: 1px solid var(--arbo-border-strong);
	border-radius: 999px;
	font-size: 0.78em;
	font-weight: 650;
	color: var(--ink);
}

.step-break-notes strong {
	color: var(--ink);
	font-weight: 620;
}

.step-source-note {
	margin: 0.55rem 0 0;
	font-size: 0.84rem;
	line-height: 1.45;
	color: var(--muted);
	max-width: 72ch;
}

@media (max-width: 47.99rem) {
	.step-chart {
		padding: 0.7rem 0.55rem;
	}

	.chart-legend {
		flex-direction: column;
		align-items: flex-start;
		gap: 0.25rem;
	}

	.leg-item {
		white-space: nowrap;
	}
}

@media (min-width: 43.75rem) and (max-width: 47.99rem) {
	.step-chart :global(.step-svg-desktop text) {
		font-size: 12.5px;
	}
}

@media (max-width: 43.74rem) {
	.step-chart:not(.is-aligned) {
		padding: 0.65rem 0.6rem;
	}

	.step-chart:not(.is-aligned) :global(.step-svg-desktop) {
		display: none;
	}

	.step-chart:not(.is-aligned) :global(.step-svg-narrow) {
		display: block;
	}

	.step-chart :global(.step-svg-narrow text) {
		font-size: 10px;
	}

	.step-chart.is-aligned :global(.step-svg-desktop text) {
		font-size: 15.5px;
	}
}

@media (max-width: 34.99rem) {
	.step-chart :global(.step-svg-narrow text) {
		font-size: 13px;
	}

	.step-chart.is-aligned :global(.year-tick-desktop-only),
	.step-chart.is-aligned :global(.y-tick-desktop-only) {
		display: none;
	}

	.step-chart.is-aligned :global(.step-svg-desktop text) {
		font-size: 21px;
	}
}

@media (max-width: 25.99rem) {
	.step-chart :global(.step-svg-narrow text) {
		font-size: 17.5px;
	}

	.step-chart.is-aligned :global(.step-svg-desktop text) {
		font-size: 28px;
	}
}
</style>
