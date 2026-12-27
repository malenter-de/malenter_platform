<script lang="ts">
// Unified build-time SVG line chart for `/verlauf/` and `/en/trend/`.
// Supports one or two stacked zero-baseline panels on a year axis whose
// frame geometry (`fixedWidth`, `fixedPadLeft`, `fixedPadRight`) matches
// `StepSeriesChart.svelte`, so charts sharing the same year span align
// vertically while each chart ends where its own data end. Interrupts lines at every documented break and gap,
// labels gaps with a word (never 0), renders distinct shapes/dashes per series
// and source (never joining two sources or connecting planned values to
// results), and prints verbatim break sentences directly below the chart.
// Uses only portal colour tokens (--hh-color via slot-* and shade-*).
// Imports no catalogue or formatter.

import { scaleLinear } from "d3-scale";
import { line } from "d3-shape";
import { assignBreakLabelRows, buildGapLabelGroups, SHARED_NARROW_PAD_LEFT } from "../lib/label-rows.ts";
import type { HistoryChartModel, HistoryPoint } from "../lib/statement.ts";

interface Props {
	idPrefix: string;
	model: HistoryChartModel;
	fixedWidth: number;
	fixedPadLeft: number;
	fixedPadRight: number;
	breakLegendLabel: string;
	planLegendLabel: string;
	accountsLegendLabel: string;
	accountsPlanLegendLabel?: string;
	accountsShortLabel?: string;
	planShortLabel?: string;
	missingGapWord: string;
}

const {
	idPrefix,
	model,
	fixedWidth,
	fixedPadLeft,
	fixedPadRight,
	breakLegendLabel,
	planLegendLabel,
	accountsLegendLabel,
	accountsPlanLegendLabel,
	accountsShortLabel,
	planShortLabel,
	missingGapWord,
}: Props = $props();

const PANEL_HEIGHT_SINGLE = 248;
const PANEL_HEIGHT_STACKED = 212;
const NARROW_WIDTH = 492;
const NARROW_PAD_RIGHT = 36;
const NARROW_PANEL_STACKED = 204;
const PANEL_GAP = 28;
const NARROW_PANEL_GAP = 20;
const PAD_BOTTOM = 44;
const NARROW_PAD_BOTTOM = 48;

/** Split a panel title into word-boundary lines so long titles (e.g. "Je Einwohnerin und Einwohner") never clip at 320 px. */
function wrapPanelTitle(text: string | undefined, maxChars: number): string[] {
	if (!text) return [];
	const trimmed = text.trim();
	if (!trimmed) return [];
	if (trimmed.length <= maxChars) return [trimmed];
	const words = trimmed.split(/\s+/).filter(Boolean);
	if (words.length <= 1) return [trimmed];
	const lines: string[] = [];
	let cur = "";
	for (const word of words) {
		if (!cur) cur = word;
		else if (cur.length + 1 + word.length <= maxChars) cur = `${cur} ${word}`;
		else {
			lines.push(cur);
			cur = word;
		}
	}
	if (cur) lines.push(cur);
	return lines;
}

/** Split a series's points into contiguous segments interrupted at null values AND at any break year. */
function splitLineSegments(points: readonly HistoryPoint[], breakYears: ReadonlySet<number>): HistoryPoint[][] {
	const segments: HistoryPoint[][] = [];
	let current: HistoryPoint[] = [];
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

function buildHistoryLayout(isNarrow: boolean) {
	const width = isNarrow ? NARROW_WIDTH : fixedWidth;
	const padLeft = isNarrow ? SHARED_NARROW_PAD_LEFT : fixedPadLeft;
	const padRight = isNarrow ? NARROW_PAD_RIGHT : fixedPadRight;
	const years = model.years;
	const minYear = years[0] ?? 0;
	const maxYear = years[years.length - 1] ?? minYear + 1;
	const xScale = scaleLinear()
		.domain([minYear, maxYear === minYear ? minYear + 1 : maxYear])
		.range([padLeft, width - padRight]);

	const sparseTicks = years.length > 12;
	const minTickGapPx = isNarrow ? 50 : 48;
	const lastYearTick = years[years.length - 1];
	const lastTickX = lastYearTick !== undefined ? Math.round(xScale(lastYearTick) * 10) / 10 : 0;
	const rawXTicks: { year: number; x: number }[] = [];
	for (let idx = 0; idx < years.length; idx++) {
		const year = years[idx];
		const x = Math.round(xScale(year) * 10) / 10;
		const isFirst = idx === 0;
		const isLast = idx === years.length - 1;
		if (isFirst || isLast) {
			if (isLast && rawXTicks.length > 0 && x - rawXTicks[rawXTicks.length - 1].x < minTickGapPx) {
				if (rawXTicks.length > 1) rawXTicks.pop();
			}
			if (rawXTicks.length === 0 || rawXTicks[rawXTicks.length - 1].year !== year) {
				rawXTicks.push({ year, x });
			}
			continue;
		}
		if (sparseTicks && year % 5 !== 0) continue;
		const prevX = rawXTicks[rawXTicks.length - 1]?.x ?? -Infinity;
		if (x - prevX >= minTickGapPx && lastTickX - x >= minTickGapPx) {
			rawXTicks.push({ year, x });
		}
	}

	const xTicks = rawXTicks;

	const multiPanel = model.panels.length > 1;
	const basePanelHeight = multiPanel ? (isNarrow ? NARROW_PANEL_STACKED : PANEL_HEIGHT_STACKED) : PANEL_HEIGHT_SINGLE;
	const panelGap = isNarrow ? NARROW_PANEL_GAP : PANEL_GAP;
	const padBottom = isNarrow ? NARROW_PAD_BOTTOM : PAD_BOTTOM;

	// Assign chronological 1-based numbers to every unique break year shown on this chart (Director 5).
	const numberedBreakNotes: { num: number; year: number; kind: string; text: string }[] = [];
	const breakNumByYear = new Map<number, number>();
	for (const bn of model.breakNotes) {
		if (breakNumByYear.has(bn.year)) continue;
		const num = numberedBreakNotes.length + 1;
		breakNumByYear.set(bn.year, num);
		numberedBreakNotes.push({ num, year: bn.year, kind: bn.kind, text: bn.text });
	}
	const shownBadgeYears = new Set<number>();

	let cursorY = 0;
	const breakCharW = isNarrow ? 14 : 8.5;
	const breakMinGap = isNarrow ? 4 : 3;
	const breakRowStep = isNarrow ? 20 : 14;
	const panels = model.panels.map((panel, pIdx) => {
		const isLast = pIdx === model.panels.length - 1;
		const titleLines = wrapPanelTitle(panel.title, isNarrow ? 16 : 48);
		const titleExtraH = Math.max(0, titleLines.length - 1) * (isNarrow ? 26 : 18);
		const titleOffset = titleLines.length > 0 ? (isNarrow ? 34 : 26) + titleExtraH : 6;

		// Precompute break horizontal positions so colliding neighbouring numbers stagger onto two heights (S1).
		const rawBreakItems = panel.breaks.map((b) => {
			const x = Math.round(((xScale(b.year - 1) + xScale(b.year)) / 2) * 10) / 10;
			const num = breakNumByYear.get(b.year) ?? null;
			const showBadge = num !== null && !shownBadgeYears.has(b.year);
			if (showBadge) shownBadgeYears.add(b.year);
			return {
				id: b.year,
				year: b.year,
				num,
				showBadge,
				x,
				text: num !== null ? String(num) : "",
			};
		});
		const breakRowLayout = assignBreakLabelRows(
			rawBreakItems.filter((item) => item.num !== null),
			breakCharW,
			breakMinGap,
		);
		const breakRowByYear = new Map(breakRowLayout.items.map((item) => [item.year, item.row]));
		const extraBreakHeight = breakRowLayout.rowCount > 1 ? (breakRowLayout.rowCount - 1) * breakRowStep : 0;

		const breakOffset = (panel.breaks.length > 0 || panel.gapRange ? (isNarrow ? 38 : 32) : 14) + extraBreakHeight;
		const padTop = cursorY + titleOffset + breakOffset;
		const panelBottom = cursorY + basePanelHeight + titleExtraH + extraBreakHeight - (isLast ? padBottom : 14);

		const minTick = panel.yTicks.length > 0 ? Math.min(0, ...panel.yTicks.map((t) => t.value)) : 0;
		const maxTick = panel.yTicks.length > 0 ? Math.max(0, ...panel.yTicks.map((t) => t.value)) : 100;
		const yScale = scaleLinear()
			.domain([minTick, maxTick <= minTick ? minTick + 100 : maxTick])
			.range([panelBottom, padTop]);
		const zeroY = Math.round(yScale(0) * 10) / 10;

		const lineGen = line<HistoryPoint>()
			.defined((d) => d.value !== null)
			.x((d) => Math.round(xScale(d.year) * 10) / 10)
			.y((d) => Math.round(yScale(d.value ?? 0) * 10) / 10);

		const gridTicks = panel.yTicks.map((yt) => ({
			value: yt.value,
			label: yt.label,
			y: Math.round(yScale(yt.value) * 10) / 10,
		}));

		const breakLines = rawBreakItems.map((item) => {
			const row = breakRowByYear.get(item.year) ?? 0;
			return {
				year: item.year,
				num: item.num,
				showBadge: item.showBadge,
				x: item.x,
				labelY: padTop - 10 - row * breakRowStep,
			};
		});

		// Group missing years so "fehlt" labels never collide at any width and no missing year is ever dropped silently,
		// while keeping a tick on every missing year and a shared connector when adjacent runs share one label.
		const sortedGapYears = [...panel.gapYears].sort((a, b) => a - b);
		const gapTicks = sortedGapYears.map((yr) => ({
			year: yr,
			x: Math.round(xScale(yr) * 10) / 10,
		}));
		const gapCharW = isNarrow ? 15 : 8;
		const gapHalfW = Math.ceil((missingGapWord.length * gapCharW) / 2) + 4;
		const gapLabelMinX = padLeft + gapHalfW;
		const gapLabelMaxX = width - padRight - gapHalfW;
		const gapLabels = buildGapLabelGroups(sortedGapYears, (yr) => xScale(yr), gapHalfW, gapLabelMinX, gapLabelMaxX);

		const gapRangeMark = panel.gapRange
			? (() => {
					const x1 = Math.round(xScale(panel.gapRange.fromYear) * 10) / 10;
					const x2 = Math.round(xScale(panel.gapRange.toYear) * 10) / 10;
					const midX = Math.round(((x1 + x2) / 2) * 10) / 10;
					const charW = isNarrow ? 15.5 : 8;
					const halfW = Math.ceil((panel.gapRange.label.length * charW) / 2) + 6;
					const labelX = Math.round(Math.max(padLeft + halfW + 10, Math.min(width - padRight - halfW, midX)) * 10) / 10;
					return {
						id: `${panel.gapRange.fromYear}-${panel.gapRange.toYear}`,
						label: panel.gapRange.label,
						x1,
						x2,
						midX,
						labelX,
					};
				})()
			: null;

		const renderedSeries = panel.series.map((s) => {
			const breakSet = new Set(s.breakYears);
			const segmentPaths = s.connectLine
				? splitLineSegments(s.points, breakSet)
						.map((seg) => (seg.length >= 2 ? (lineGen(seg) ?? "") : ""))
						.filter((d) => d.length > 0)
				: [];
			const plottedPoints = s.points
				.filter((p): p is HistoryPoint & { value: number } => p.value !== null)
				.map((p) => ({
					...p,
					x: Math.round(xScale(p.year) * 10) / 10,
					y: Math.round(yScale(p.value) * 10) / 10,
				}));
			return {
				...s,
				segmentPaths,
				plottedPoints,
			};
		});

		// Stagger colliding standalone plan markers in the same year horizontally so glyphs never merge (F5).
		const planByYear = new Map<number, { pt: { x: number; y: number } }[]>();
		for (const s of renderedSeries) {
			for (const pt of s.plottedPoints) {
				if (!pt.isPlan) continue;
				const bucket = planByYear.get(pt.year) ?? [];
				bucket.push({ pt });
				planByYear.set(pt.year, bucket);
			}
		}
		for (const entries of planByYear.values()) {
			entries.sort((a, b) => a.pt.y - b.pt.y);
			let cluster: { pt: { x: number; y: number } }[] = [];
			const flushCluster = () => {
				if (cluster.length >= 2) {
					const step = isNarrow ? 10 : 14;
					const start = -((cluster.length - 1) * step) / 2;
					cluster.forEach((item, idx) => {
						item.pt.x = Math.round((item.pt.x + start + idx * step) * 10) / 10;
					});
				}
				cluster = [];
			};
			for (const entry of entries) {
				const prev = cluster[cluster.length - 1];
				if (prev && Math.abs(entry.pt.y - prev.pt.y) < 16) {
					cluster.push(entry);
				} else {
					flushCluster();
					cluster.push(entry);
				}
			}
			flushCluster();
		}

		const titleY = cursorY + (isNarrow ? 24 : 20);
		cursorY += basePanelHeight + titleExtraH + extraBreakHeight + (isLast ? 0 : panelGap);
		return {
			id: panel.id,
			title: panel.title,
			titleLines,
			titleY,
			padTop,
			panelBottom,
			zeroY,
			gridTicks,
			breakLines,
			gapTicks,
			gapLabels,
			gapRangeMark,
			renderedSeries,
		};
	});

	const totalHeight = Math.max(PANEL_HEIGHT_SINGLE, cursorY);

	// Deduplicated legend items for the figure caption.
	// Director 4: where a panel draws only one series, its title names it and the legend leaves it out.
	const legendSeries: {
		id: string;
		label: string;
		colorSlot: HistoryChartModel["panels"][number]["series"][number]["colorSlot"];
		colorShade: number;
		lineStyle: string;
		markerShape: string;
		seriesKind: string;
	}[] = [];
	const seenLegend = new Set<string>();
	for (const panel of model.panels) {
		const nonPlanLabels = new Set(panel.series.filter((s) => s.seriesKind !== "plan").map((s) => s.label));
		if (nonPlanLabels.size <= 1) continue;
		for (const s of panel.series) {
			if (s.seriesKind === "plan") continue;
			if (s.seriesKind === "accounts" && model.hasAccountsSeries) continue;
			if (seenLegend.has(s.label)) continue;
			seenLegend.add(s.label);
			legendSeries.push({
				id: s.id,
				label: s.label,
				colorSlot: s.colorSlot,
				colorShade: s.colorShade,
				lineStyle: s.lineStyle,
				markerShape: s.markerShape,
				seriesKind: s.seriesKind,
			});
		}
	}

	const hasAnyBreakLines = panels.some((p) => p.breakLines.length > 0);
	const combineAccountsPlan =
		model.hasAccountsSeries &&
		model.hasPlanMarkers &&
		Boolean(accountsPlanLegendLabel) &&
		legendSeries.length + 2 + (hasAnyBreakLines ? 1 : 0) > 5;
	return {
		width,
		height: totalHeight,
		padLeft,
		padRight,
		xTicks,
		panels,
		legendSeries,
		hasAnyBreakLines,
		combineAccountsPlan,
		numberedBreakNotes,
	};
}

const layout = $derived.by(() => buildHistoryLayout(false));
const narrowLayout = $derived.by(() => buildHistoryLayout(true));

const capId = $derived(`${idPrefix}-cap`);
const titleId = $derived(`${idPrefix}-title`);
const descId = $derived(`${idPrefix}-desc`);
</script>

<figure class="history-chart arbo-surface" data-history-chart={idPrefix}>
	<figcaption id={capId}>
		<strong class="cap-title">{model.captionTitle}</strong>
		<span class="chart-legend" data-history-chart-legend>
			{#each layout.legendSeries as s (s.id)}
				<span class={`leg-item slot-${s.colorSlot} shade-${s.colorShade}`} data-history-legend={s.id}>
					<svg class="leg-swatch" viewBox="0 0 24 12" width="24" height="12" aria-hidden="true">
						<line x1="1" x2="23" y1="6" y2="6" class={`leg-svg-line is-${s.lineStyle}`} />
						{#if s.markerShape === "square"}
							<rect class={`history-marker is-${s.seriesKind}`} x="9" y="3" width="6" height="6" />
						{:else if s.markerShape === "diamond"}
							<polygon class={`history-marker is-${s.seriesKind}`} points="12,1.8 16.2,6 12,10.2 7.8,6" />
						{:else if s.markerShape === "triangle"}
							<polygon class={`history-marker is-${s.seriesKind}`} points="12,1.8 16,9.4 8,9.4" />
						{:else}
							<circle class={`history-marker is-${s.seriesKind}`} cx="12" cy="6" r="3.2" />
						{/if}
					</svg>
					{s.label}
				</span>
			{/each}
			{#if layout.combineAccountsPlan}
				<span class="leg-item" data-history-accounts-plan-legend data-history-accounts-legend data-history-plan-legend>
					<span class="leg-accounts-dot" aria-hidden="true"></span>
					<span>{accountsShortLabel ?? accountsLegendLabel}</span>
					<span aria-hidden="true">/</span>
					<span class="leg-plan-dot" aria-hidden="true"></span>
					<span>{planShortLabel ?? planLegendLabel}</span>
				</span>
			{:else}
				{#if model.hasAccountsSeries}
					<span class="leg-item" data-history-accounts-legend>
						<span class="leg-accounts-dot" aria-hidden="true"></span>
						{accountsLegendLabel}
					</span>
				{/if}
				{#if model.hasPlanMarkers}
					<span class="leg-item" data-history-plan-legend>
						<span class="leg-plan-dot" aria-hidden="true"></span>
						{planLegendLabel}
					</span>
				{/if}
			{/if}
			{#if layout.hasAnyBreakLines}
				<span class="leg-item" data-history-break-legend>
					<span class="leg-break-rule" aria-hidden="true"></span>
					{breakLegendLabel}
				</span>
			{/if}
		</span>
	</figcaption>

	<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
	<!-- biome-ignore lint/a11y/noNoninteractiveTabindex: keyboard-focusable scroll container for narrow viewports (WCAG 2.1.1) -->
	<section class="chart-scroll" tabindex="0" aria-labelledby={capId}>
		<svg
			class="history-svg-desktop"
			viewBox={`0 0 ${layout.width} ${layout.height}`}
			role="img"
			aria-labelledby={`${titleId} ${descId}`}
			data-aligned-year-svg
		>
			<title id={titleId}>{model.captionTitle}</title>
			<desc id={descId}>{model.altSentence}</desc>

			{#each layout.panels as panel (panel.id)}
				<g class="history-panel" data-history-panel={panel.id}>
					{#if panel.titleLines.length > 0}
						<text class="panel-title" x={layout.padLeft} y={panel.titleY}>
							{#each panel.titleLines as line, lIdx (lIdx)}
								<tspan x={layout.padLeft} dy={lIdx === 0 ? 0 : "1.18em"}>
									{line}{lIdx < panel.titleLines.length - 1 ? " " : ""}
								</tspan>
							{/each}
						</text>
					{/if}

					{#each panel.gridTicks as gt (gt.value)}
						<line x1={layout.padLeft} x2={layout.width - layout.padRight} y1={gt.y} y2={gt.y} class="chart-grid" />
						<text class="y-tick tnum" x={layout.padLeft - 8} y={gt.y + 4} text-anchor="end">{gt.label}</text>
					{/each}

					<line
						x1={layout.padLeft}
						x2={layout.width - layout.padRight}
						y1={panel.zeroY}
						y2={panel.zeroY}
						class="chart-axis"
					/>

					{#each panel.breakLines as brk (brk.year)}
						<g class="history-break-marker" data-series-break-line={brk.year}>
							<line x1={brk.x} x2={brk.x} y1={panel.padTop - 4} y2={panel.panelBottom + 4} class="history-break-line" />
							{#if brk.num !== null}
								<text
									class="history-break-label tnum"
									x={brk.x}
									y={brk.labelY}
									text-anchor="middle"
									data-break-badge={brk.showBadge ? brk.num : undefined}
								>
									{brk.num}
								</text>
							{/if}
						</g>
					{/each}

					{#each panel.gapTicks as gap (gap.year)}
						<g class="history-gap-marker" data-series-gap-year={gap.year}>
							<line x1={gap.x} x2={gap.x} y1={panel.panelBottom - 16} y2={panel.panelBottom} class="history-gap-tick" />
						</g>
					{/each}
					{#each panel.gapLabels as gap (gap.id)}
						{#if gap.isMultiTick}
							<line
								x1={gap.spanLeft}
								x2={gap.spanRight}
								y1={panel.panelBottom - 16}
								y2={panel.panelBottom - 16}
								class="history-gap-tick"
							/>
						{/if}
						<text
							class="history-gap-label"
							x={gap.x}
							y={panel.panelBottom - 20}
							text-anchor="middle"
							data-gap-years={gap.id}
						>
							{missingGapWord}
						</text>
					{/each}

					<!-- At the top, where no line of these years runs. -->
					{#if panel.gapRangeMark}
						<g class="history-gap-marker" data-series-gap-range={panel.gapRangeMark.id}>
							<line
								x1={panel.gapRangeMark.x1}
								x2={panel.gapRangeMark.x2}
								y1={panel.padTop + 22}
								y2={panel.padTop + 22}
								class="history-gap-tick"
							/>
							<line
								x1={panel.gapRangeMark.x1}
								x2={panel.gapRangeMark.x1}
								y1={panel.padTop + 22}
								y2={panel.padTop + 32}
								class="history-gap-tick"
							/>
							<line
								x1={panel.gapRangeMark.x2}
								x2={panel.gapRangeMark.x2}
								y1={panel.padTop + 22}
								y2={panel.padTop + 32}
								class="history-gap-tick"
							/>
							<text class="history-gap-label" x={panel.gapRangeMark.midX} y={panel.padTop + 14} text-anchor="middle">
								{panel.gapRangeMark.label}
							</text>
						</g>
					{/if}

					{#each panel.renderedSeries as s (s.id)}
						<g
							class={`history-series slot-${s.colorSlot} shade-${s.colorShade}`}
							data-history-series={s.id}
							data-series-kind={s.seriesKind}
							data-slot={s.colorSlot}
						>
							{#each s.segmentPaths as pathD, segIdx (`${s.id}-seg-${segIdx}`)}
								<path class={`history-path is-${s.lineStyle} is-${s.seriesKind}`} d={pathD} fill="none" />
							{/each}

							{#each s.plottedPoints as pt (pt.year)}
								<g data-history-point={pt.year} data-point-kind={s.seriesKind}>
									<title>{pt.markAlt}</title>
									{#if s.markerShape === "square"}
										<rect
											class={`history-marker is-${s.seriesKind}`}
											x={pt.x - 3.2}
											y={pt.y - 3.2}
											width="6.4"
											height="6.4"
										/>
									{:else if s.markerShape === "diamond"}
										<polygon
											class={`history-marker is-${s.seriesKind}`}
											points={`${pt.x},${pt.y - 4.4} ${pt.x + 4.4},${pt.y} ${pt.x},${pt.y + 4.4} ${pt.x - 4.4},${pt.y}`}
										/>
									{:else if s.markerShape === "triangle"}
										<polygon
											class={`history-marker is-${s.seriesKind}`}
											points={`${pt.x},${pt.y - 4.4} ${pt.x + 4.2},${pt.y + 3.4} ${pt.x - 4.2},${pt.y + 3.4}`}
										/>
									{:else}
										<circle class={`history-marker is-${s.seriesKind}`} cx={pt.x} cy={pt.y} r="3.4" />
									{/if}
									{#if pt.isPlan}
										<circle class="history-plan-halo" cx={pt.x} cy={pt.y} r="6.2" fill="none" />
									{/if}
								</g>
							{/each}
						</g>
					{/each}
				</g>
			{/each}

			{#each layout.xTicks as xt (xt.year)}
				<text class="year-tick tnum" x={xt.x} y={layout.height - 12} text-anchor="middle" data-axis-year={xt.year}>
					{xt.year}
				</text>
			{/each}
		</svg>

		<svg
			class="history-svg-narrow"
			viewBox={`0 0 ${narrowLayout.width} ${narrowLayout.height}`}
			role="img"
			aria-labelledby={`${titleId} ${descId}`}
			data-aligned-year-svg
		>
			<title>{model.captionTitle}</title>
			{#each narrowLayout.panels as panel (panel.id)}
				<g class="history-panel">
					{#if panel.titleLines.length > 0}
						<text class="panel-title" x={narrowLayout.padLeft} y={panel.titleY}>
							{#each panel.titleLines as line, lIdx (lIdx)}
								<tspan x={narrowLayout.padLeft} dy={lIdx === 0 ? 0 : "1.18em"}>
									{line}{lIdx < panel.titleLines.length - 1 ? " " : ""}
								</tspan>
							{/each}
						</text>
					{/if}

					{#each panel.gridTicks as gt (gt.value)}
						<line
							x1={narrowLayout.padLeft}
							x2={narrowLayout.width - narrowLayout.padRight}
							y1={gt.y}
							y2={gt.y}
							class="chart-grid"
						/>
						<text class="y-tick tnum" x={narrowLayout.padLeft - 6} y={gt.y + 4} text-anchor="end">{gt.label}</text>
					{/each}

					<line
						x1={narrowLayout.padLeft}
						x2={narrowLayout.width - narrowLayout.padRight}
						y1={panel.zeroY}
						y2={panel.zeroY}
						class="chart-axis"
					/>

					{#each panel.breakLines as brk (brk.year)}
						<line x1={brk.x} x2={brk.x} y1={panel.padTop - 4} y2={panel.panelBottom + 4} class="history-break-line" />
						{#if brk.num !== null}
							<text class="history-break-label tnum" x={brk.x} y={brk.labelY} text-anchor="middle">
								{brk.num}
							</text>
						{/if}
					{/each}

					{#each panel.gapTicks as gap (gap.year)}
						<line
							x1={gap.x}
							x2={gap.x}
							y1={panel.panelBottom - 14}
							y2={panel.panelBottom}
							class="history-gap-tick"
							data-series-gap-year={gap.year}
						/>
					{/each}
					{#each panel.gapLabels as gap (gap.id)}
						{#if gap.isMultiTick}
							<line
								x1={gap.spanLeft}
								x2={gap.spanRight}
								y1={panel.panelBottom - 14}
								y2={panel.panelBottom - 14}
								class="history-gap-tick"
							/>
						{/if}
						<text
							class="history-gap-label"
							x={gap.x}
							y={panel.panelBottom - 18}
							text-anchor="middle"
							data-gap-years={gap.id}
						>
							{missingGapWord}
						</text>
					{/each}

					{#if panel.gapRangeMark}
						<line
							x1={panel.gapRangeMark.x1}
							x2={panel.gapRangeMark.x2}
							y1={panel.padTop - 8}
							y2={panel.padTop - 8}
							class="history-gap-tick"
						/>
						<line
							x1={panel.gapRangeMark.x1}
							x2={panel.gapRangeMark.x1}
							y1={panel.padTop - 8}
							y2={panel.padTop - 2}
							class="history-gap-tick"
						/>
						<line
							x1={panel.gapRangeMark.x2}
							x2={panel.gapRangeMark.x2}
							y1={panel.padTop - 8}
							y2={panel.padTop - 2}
							class="history-gap-tick"
						/>
						<text class="history-gap-label" x={panel.gapRangeMark.labelX} y={panel.padTop - 15} text-anchor="middle">
							{panel.gapRangeMark.label}
						</text>
					{/if}

					{#each panel.renderedSeries as s (s.id)}
						<g class={`history-series slot-${s.colorSlot} shade-${s.colorShade}`}>
							{#each s.segmentPaths as pathD, segIdx (`${s.id}-n-seg-${segIdx}`)}
								<path class={`history-path is-${s.lineStyle} is-${s.seriesKind}`} d={pathD} fill="none" />
							{/each}

							{#each s.plottedPoints as pt (pt.year)}
								<g data-history-point={pt.year}>
									<title>{pt.markAlt}</title>
									{#if s.markerShape === "square"}
										<rect
											class={`history-marker is-${s.seriesKind}`}
											x={pt.x - 2.6}
											y={pt.y - 2.6}
											width="5.2"
											height="5.2"
										/>
									{:else if s.markerShape === "diamond"}
										<polygon
											class={`history-marker is-${s.seriesKind}`}
											points={`${pt.x},${pt.y - 3.6} ${pt.x + 3.6},${pt.y} ${pt.x},${pt.y + 3.6} ${pt.x - 3.6},${pt.y}`}
										/>
									{:else if s.markerShape === "triangle"}
										<polygon
											class={`history-marker is-${s.seriesKind}`}
											points={`${pt.x},${pt.y - 3.6} ${pt.x + 3.5},${pt.y + 2.8} ${pt.x - 3.5},${pt.y + 2.8}`}
										/>
									{:else}
										<circle class={`history-marker is-${s.seriesKind}`} cx={pt.x} cy={pt.y} r="2.8" />
									{/if}
									{#if pt.isPlan}
										<circle class="history-plan-halo" cx={pt.x} cy={pt.y} r="5.2" fill="none" />
									{/if}
								</g>
							{/each}
						</g>
					{/each}
				</g>
			{/each}

			{#each narrowLayout.xTicks as xt (xt.year)}
				<text class="year-tick tnum" x={xt.x} y={narrowLayout.height - 8} text-anchor="middle" data-axis-year={xt.year}>
					{xt.year}
				</text>
			{/each}
		</svg>
	</section>

	{#if model.gapNote}
		<p class="history-gap-note" data-chart-gap-note>{model.gapNote}</p>
	{/if}

	{#if layout.numberedBreakNotes.length > 0}
		<ol class="history-break-notes" data-chart-break-notes>
			{#each layout.numberedBreakNotes as note (`${note.num}-${note.year}`)}
				<li id={`${idPrefix}-break-${note.num}`} data-break-note-num={note.num} data-break-note-year={note.year}>
					<span class="break-num-badge tnum" aria-hidden="true">{note.num}</span>
					<strong class="tnum">{note.year}:</strong> {note.text}
				</li>
			{/each}
		</ol>
	{/if}
</figure>

<style>
.history-chart {
	margin: 0;
	padding: 1.15rem 1.25rem;
	max-width: 58rem;
	min-width: 0;
}

.history-chart figcaption {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	justify-content: space-between;
	gap: 0.45rem 1.25rem;
	margin-bottom: 0.65rem;
	font-size: 0.92rem;
	color: var(--ink);
}

.cap-title {
	font-weight: 600;
}

.chart-legend {
	display: flex;
	flex-wrap: wrap;
	gap: 0.35rem 1rem;
	font-size: 0.82rem;
	color: var(--muted);
}

.leg-item {
	display: inline-flex;
	align-items: center;
	gap: 0.38rem;
}

.leg-swatch {
	display: inline-block;
	width: 1.5rem;
	height: 0.75rem;
	flex: none;
	overflow: visible;
}

.leg-svg-line {
	stroke: var(--hh-color);
	stroke-width: 2.25;
}

.leg-svg-line.is-dashed {
	stroke-dasharray: 5 3;
}

.leg-svg-line.is-dotted {
	stroke-dasharray: 2 3;
}

.leg-accounts-dot {
	display: inline-block;
	width: 0.65rem;
	height: 0.65rem;
	border-radius: 50%;
	background: var(--surface);
	border: 2px solid var(--hh-whole);
}

.leg-plan-dot {
	display: inline-block;
	width: 0.72rem;
	height: 0.72rem;
	border-radius: 50%;
	background: var(--surface);
	border: 1.5px dashed var(--ink);
}

.leg-break-rule {
	display: inline-block;
	width: 0;
	height: 0.9rem;
	border-left: 1.5px dashed var(--muted);
}

.chart-scroll {
	max-width: 100%;
	overflow-x: auto;
}

.history-chart :global(.history-svg-desktop) {
	display: block;
	width: 100%;
	min-width: 0;
	height: auto;
}

.history-chart :global(.history-svg-narrow) {
	display: none;
	width: 100%;
	min-width: 0;
	height: auto;
}

.history-chart :global(.panel-title) {
	fill: var(--ink);
	font-size: 12px;
	font-weight: 620;
	font-family: var(--body);
}

.history-chart :global(.chart-grid) {
	stroke: var(--arbo-hairline);
	stroke-width: 1;
}

.history-chart :global(.chart-axis) {
	stroke: var(--arbo-border-strong);
	stroke-width: 1.5;
}

.history-chart :global(.history-break-line) {
	stroke: var(--muted);
	stroke-width: 1.25;
	stroke-dasharray: 4 3;
}

.history-chart :global(.history-break-label) {
	fill: var(--muted);
	font-size: 11.5px;
	font-weight: 560;
	font-family: var(--body);
}

.history-chart :global(.history-gap-tick) {
	stroke: var(--muted);
	stroke-width: 1.25;
	stroke-dasharray: 2 2;
}

.history-chart :global(.history-gap-label) {
	fill: var(--muted);
	font-size: 11.5px;
	font-weight: 600;
	font-family: var(--body);
}

.history-chart :global(.history-path) {
	stroke: var(--hh-color);
	stroke-width: 2.25;
	stroke-linejoin: round;
	stroke-linecap: round;
}

.history-chart :global(.history-path.is-dashed) {
	stroke-dasharray: 6 3.5;
}

.history-chart :global(.history-path.is-dotted) {
	stroke-dasharray: 2 3.5;
}

.history-chart :global(.history-marker) {
	fill: var(--hh-color);
	stroke: var(--hh-color);
	stroke-width: 1.5;
}

.history-chart :global(.history-marker.is-accounts),
.history-chart :global(.history-marker.is-stat-alt) {
	fill: var(--surface);
	stroke: var(--hh-color);
	stroke-width: 2;
}

.history-chart :global(.history-marker.is-plan) {
	fill: var(--surface);
	stroke: var(--hh-color);
	stroke-width: 2;
}

.history-chart :global(.history-plan-halo) {
	stroke: var(--ink);
	stroke-width: 1.25;
	stroke-dasharray: 2.5 2;
}

.history-chart :global(.y-tick),
.history-chart :global(.year-tick) {
	fill: var(--muted);
	font-size: 11.5px;
	font-family: var(--body);
}

.history-chart :global(.year-tick) {
	font-size: 12px;
	font-weight: 540;
}

.history-gap-note {
	margin: 0.55rem 0 0;
	font-size: 0.84rem;
	line-height: 1.45;
	color: var(--muted);
	max-width: 72ch;
}

.history-break-notes {
	margin: 0.65rem 0 0;
	padding-inline-start: 0;
	list-style: none;
	display: grid;
	gap: 0.3rem;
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

.history-break-notes strong {
	color: var(--ink);
	font-weight: 620;
}

@media (max-width: 47.99rem) {
	.history-chart {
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
	.history-chart :global(.history-svg-desktop text) {
		font-size: 12.5px;
	}
}

@media (max-width: 43.74rem) {
	.history-chart :global(.history-svg-desktop) {
		display: none;
	}

	.history-chart :global(.history-svg-narrow) {
		display: block;
	}

	.history-chart :global(.history-svg-narrow text) {
		font-size: 12px;
	}
}

@media (max-width: 34.99rem) {
	.history-chart :global(.history-svg-narrow text) {
		font-size: 16px;
	}
}

@media (max-width: 25.99rem) {
	.history-chart :global(.history-svg-narrow text) {
		font-size: 19px;
	}
}

@media (max-width: 22.49rem) {
	.history-chart :global(.history-svg-narrow text) {
		font-size: 22px;
	}
}
</style>
