<script lang="ts">
// Renders one LineChart SVG (wide or narrow) with solid lines, distinct marker
// lines (dashed only for municipality reference lines beside a place), distinct
// marker shapes, non-overlapping end labels, break badges, and optional
// server-rendered active-year cursor and interactive year hit targets.

import { type ChartLayout, type MarkerShape, markerPolygonPoints, markerSquareBox } from "../lib/chart-layout.ts";

interface Props {
	layout: ChartLayout;
	cssClass: string;
	markerR: number;
	endMarkerR: number;
	yUnit: string;
	ariaLabel: string;
	describedBy?: string;
	dataLang?: string;
	defaultYearKey?: string;
	targetMode?: "election" | "date";
}

const {
	layout,
	cssClass,
	markerR,
	endMarkerR,
	yUnit,
	ariaLabel,
	describedBy,
	dataLang,
	defaultYearKey,
	targetMode = "election",
}: Props = $props();

const defaultDate = $derived(
	defaultYearKey ? layout.yearTargets.find((t) => t.key === defaultYearKey)?.date : undefined,
);

function isHollow(shape: MarkerShape): boolean {
	return shape.startsWith("hollow-");
}

function isPolygon(shape: MarkerShape): boolean {
	return (
		shape === "diamond" ||
		shape === "hollow-diamond" ||
		shape === "triangle-up" ||
		shape === "hollow-triangle-up" ||
		shape === "triangle-down" ||
		shape === "hollow-triangle-down"
	);
}

function isSquare(shape: MarkerShape): boolean {
	return shape === "square" || shape === "hollow-square";
}
</script>

{#snippet renderMarker(shape: MarkerShape, x: number, y: number, r: number, colourClass: string)}
	{#if isPolygon(shape)}
		<polygon
			class={`chart-marker ${colourClass}`}
			class:is-hollow={isHollow(shape)}
			points={markerPolygonPoints(shape, x, y, r)}
		/>
	{:else if isSquare(shape)}
		{@const box = markerSquareBox(x, y, r)}
		<rect
			class={`chart-marker ${colourClass}`}
			class:is-hollow={isHollow(shape)}
			x={box.x}
			y={box.y}
			width={box.size}
			height={box.size}
		/>
	{:else}
		<circle class={`chart-marker ${colourClass}`} class:is-hollow={isHollow(shape)} cx={x} cy={y} {r} />
	{/if}
{/snippet}

<svg
	class={`line-chart-svg ${cssClass}`}
	viewBox={`0 0 ${layout.width} ${layout.height}`}
	role={layout.yearTargets.length > 0 ? "group" : "img"}
	aria-label={ariaLabel}
	aria-describedby={describedBy}
>
	<g class="chart-grid" aria-hidden="true">
		{#each layout.yTicks as tick (tick.value)}
			<line
				class:grid-base={tick.value === 0}
				class="grid-line"
				x1={layout.plotLeft}
				x2={layout.plotRight}
				y1={tick.y}
				y2={tick.y}
			/>
			<text class="axis-label axis-y tnum" x={layout.yTickLabelX} y={tick.y} dy="0.34em" text-anchor="end">
				{tick.label}
			</text>
		{/each}
		<text
			class="axis-unit"
			x={yUnit.length > 2 ? layout.plotLeft : layout.yTickLabelX}
			y={layout.yUnitY}
			text-anchor={yUnit.length > 2 ? "start" : "end"}
		>
			{yUnit}
		</text>

		{#each layout.xTicks as tick (tick.date)}
			<line class="tick-mark" x1={tick.x} x2={tick.x} y1={layout.plotBottom} y2={layout.plotBottom} />
			<text
				class="axis-label axis-x tnum"
				class:is-selected-year={Boolean(defaultDate && tick.date === defaultDate)}
				data-chart-xtick={tick.date}
				x={tick.x}
				y={layout.xTickLabelY}
				text-anchor="middle"
			>
				{tick.year}
			</text>
		{/each}
	</g>

	{#if layout.yearTargets.length > 0}
		<g class="chart-cursor-layer" aria-hidden="true">
			{#each layout.yearTargets as target (target.key)}
				<line
					class="year-cursor"
					class:is-selected-year={target.key === defaultYearKey}
					data-chart-cursor={target.key}
					x1={target.x}
					x2={target.x}
					y1={layout.plotTop}
					y2={layout.plotBottom}
				/>
			{/each}
		</g>
	{/if}

	{#if layout.breaks.length > 0}
		<g class="chart-break-layer" aria-hidden="true">
			{#each layout.breaks as brk (brk.number)}
				<line class="break-rule" x1={brk.x} x2={brk.x} y1={layout.plotTop} y2={layout.plotBottom} />
				<rect class="break-badge-bg" x={brk.badgeRectX} y={brk.badgeRectY} width="16" height="14" rx="3" />
				<text class="break-badge-text tnum" x={brk.badgeX} y={brk.badgeTextY} text-anchor="middle">
					{brk.number}
				</text>
			{/each}
		</g>
	{/if}

	<g class="chart-series-layer">
		{#each layout.series as s (s.id)}
			<g class={`series-group ${s.colourClass}`} data-series-id={s.id} data-series-party={s.partyKey ?? undefined}>
				{#each s.segments as seg, idx (idx)}
					<path class="series-line" d={seg} stroke-dasharray={s.dashArray ?? undefined} />
				{/each}

				{#each s.points as pt (pt.election)}
					{@const ptKey = targetMode === "date" ? pt.date : pt.election}
					<g
						class="chart-pt"
						class:is-selected-year={Boolean(defaultYearKey && ptKey === defaultYearKey)}
						data-chart-pt-key={layout.yearTargets.length > 0 ? ptKey : undefined}
					>
						{@render renderMarker(s.markerShape, pt.x, pt.y, markerR, s.colourClass)}
					</g>
				{/each}

				{#if s.endLabel}
					{#if s.endLabel.needsLeader}
						<path class="end-leader" d={s.endLabel.leaderPath} />
					{/if}
					{@render renderMarker(s.markerShape, s.endLabel.swatchX, s.endLabel.labelY, endMarkerR, s.colourClass)}
					<text class="end-label tnum" x={s.endLabel.labelX} y={s.endLabel.labelY} dy="0.34em" lang={dataLang}>
						{#each s.endLabel.nameLines as line, lineIdx (lineIdx)}
							<tspan
								class="end-label-name"
								x={s.endLabel.nameLines.length > 1 ? s.endLabel.labelX : undefined}
								dy={lineIdx === 0 ? "0" : "1.2em"}
							>
								{line}
							</tspan>
						{/each}
						{#if s.endLabel.valueText}
							<tspan class="end-label-val"> {s.endLabel.valueText}</tspan>
						{/if}
						{#if s.endLabel.yearSuffix}
							{#if s.endLabel.yearOnNewLine}
								<tspan class="end-label-year" x={s.endLabel.labelX} dy="1.2em">{s.endLabel.yearSuffix}</tspan>
							{:else}
								<tspan class="end-label-year"> {s.endLabel.yearSuffix}</tspan>
							{/if}
						{/if}
					</text>
				{/if}
			</g>
		{/each}
	</g>

	{#if layout.yearTargets.length > 0}
		<g class="chart-year-hits" data-chart-year-layer>
			{#each layout.yearTargets as target (target.key)}
				<!-- biome-ignore lint/a11y/useSemanticElements: SVG year hit target inside <svg> cannot be an HTML <button> -->
				<g
					class="chart-year-hit"
					class:is-selected-year={target.key === defaultYearKey}
					data-chart-year-target={target.key}
					data-chart-year-date={target.date}
					role="button"
					tabindex={target.key === defaultYearKey ? 0 : -1}
					aria-label={target.ariaLabel}
					aria-pressed={target.key === defaultYearKey ? "true" : "false"}
				>
					<rect class="chart-year-hit-rect" x={target.hitX} y={0} width={target.hitWidth} height={layout.height} />
				</g>
			{/each}
		</g>
	{/if}
</svg>
