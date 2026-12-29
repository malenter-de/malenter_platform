<script lang="ts">
// Small-multiples trend component (Concept 3.2, 3.3, 3.4, 3.9):
// one small picture per party reaching >= 5% once (2 columns phone, 3 desktop),
// true years on the x axis, one shared y scale from 0, latest-result order,
// up to three lines per panel (own solid with marker shapes, optional municipality
// dashed on place pages, optional reference area dotted grey), one view switch,
// and one year stepper moving the marker and captions (including reference values)
// through every panel. Server draws every state; client script only shows/hides.

import { copy } from "../copy/index.ts";
import { markerPolygonPoints, markerSquareBox } from "../lib/chart-layout.ts";
import type { MarkerShape } from "../lib/chart-types.ts";
import { computeTrendShareLayout } from "../lib/trend-panels-layout.ts";
import type { TrendPanelsModel } from "../lib/trend-panels-types.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import PartyShapeMark from "./PartyShapeMark.svelte";
import TermText from "./TermText.svelte";
import TrendAllInOne from "./TrendAllInOne.svelte";
import TrendChangePanels from "./TrendChangePanels.svelte";

interface Props {
	model: TrendPanelsModel;
	municipalityName: string;
	locale: Locale;
	dataLang?: string;
}

const { model, municipalityName, locale, dataLang }: Props = $props();
const tr = $derived(copy[locale].findings.trends);

const shareLayout = $derived(
	computeTrendShareLayout(
		model.panels.map((p) => p.shareGeometry),
		model.timeline,
		{ percentSuffix: locale === "de" ? "\u00A0%" : "%", forceScaleMax: model.forceScaleMax },
	),
);
const shareById = $derived(new Map(shareLayout.panels.map((p) => [p.id, p])));

const showViewSwitch = $derived(model.showControls && (model.hasChangeView || model.hasAllInOneView));
const isFirstStep = $derived(model.steps.length <= 1 || model.steps[0]?.key === model.defaultKey);
const isLastStep = $derived(model.steps.length <= 1 || model.steps.at(-1)?.key === model.defaultKey);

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

{#snippet renderPointMarker(shape: MarkerShape, x: number, y: number, r: number, colourClass: string)}
	{#if isPolygon(shape)}
		<polygon
			class={`tp-marker ${colourClass}`}
			class:is-hollow={isHollow(shape)}
			points={markerPolygonPoints(shape, x, y, r)}
		/>
	{:else if isSquare(shape)}
		{@const box = markerSquareBox(x, y, r)}
		<rect
			class={`tp-marker ${colourClass}`}
			class:is-hollow={isHollow(shape)}
			x={box.x}
			y={box.y}
			width={box.size}
			height={box.size}
		/>
	{:else}
		<circle class={`tp-marker ${colourClass}`} class:is-hollow={isHollow(shape)} cx={x} cy={y} {r} />
	{/if}
{/snippet}

<div
	class="trend-panels-block"
	class:tp-many={shareLayout.isMany}
	data-trend-scope={model.showControls ? model.mode : undefined}
	data-trend-panels
	data-trend-default={model.defaultKey}
	data-trend-scale-max={shareLayout.scaleMax}
>
	{#if model.showControls}
		<div class="tp-controls-bar" data-chart-control>
			{#if showViewSwitch}
				<fieldset class="seg-switch tp-view-switch" data-trend-view-switch>
					<legend class="sr-only">{tr.viewGroupLabel}</legend>
					<button
						type="button"
						class="seg-btn"
						data-trend-view-btn="share"
						data-announce={fill(tr.announceView, { view: tr.viewShare })}
						aria-pressed="true"
					>
						{tr.viewShare}
					</button>
					{#if model.hasChangeView}
						<button
							type="button"
							class="seg-btn"
							data-trend-view-btn="change"
							data-announce={fill(tr.announceView, { view: tr.viewChange })}
							aria-pressed="false"
						>
							{tr.viewChange}
						</button>
					{/if}
					{#if model.hasAllInOneView}
						<button
							type="button"
							class="seg-btn"
							data-trend-view-btn="all"
							data-announce={fill(tr.announceView, { view: tr.viewAll })}
							aria-pressed="false"
						>
							{tr.viewAll}
						</button>
					{/if}
				</fieldset>
			{/if}

			{#if model.steps.length > 1}
				<div class="tp-stepper" data-trend-stepper>
					<button
						type="button"
						class="step-btn"
						data-trend-step="prev"
						aria-label={tr.stepPrevAria}
						disabled={isFirstStep}
					>
						<span aria-hidden="true">‹</span>
					</button>
					<select class="tp-year-select tnum" data-trend-select autocomplete="off" aria-label={tr.stepSelectAria}>
						{#each model.steps as step (step.key)}
							<option
								value={step.key}
								selected={step.key === model.defaultKey}
								data-announce-share={step.announceShare}
								data-announce-change={step.announceChange}
							>
								{step.label}
							</option>
						{/each}
					</select>
					<button
						type="button"
						class="step-btn"
						data-trend-step="next"
						aria-label={tr.stepNextAria}
						disabled={isLastStep}
					>
						<span aria-hidden="true">›</span>
					</button>
				</div>
			{/if}
		</div>
		{#if model.steps.length > 0}
			<p class="tp-chosen-year tnum" data-trend-chosen-year>
				{#each model.steps as step (step.key)}
					<span data-trend-year={step.key} hidden={step.key !== model.defaultKey}>
						{step.key === "latest"
							? copy[locale].turnout.chosenLatestLabel
							: fill(
									model.mode === "turnout" || model.mode === "postal"
										? copy[locale].turnout.chosenYearLabel
										: tr.chosenYearLabel,
									{ year: step.label },
								)}
					</span>
				{/each}
			</p>
		{/if}
		<p class="sr-only" aria-live="polite" aria-atomic="true" data-trend-live></p>
	{/if}

	<div class="tp-view" data-trend-view="share">
		<ul class="tp-grid">
			{#each model.panels as panel (panel.id)}
				{@const geom = shareById.get(panel.id)}
				{@const hasAnyRefCaption = model.mode !== "start" && panel.captions.some((c) => c.refs.length > 0)}
				<li class={`tp-panel ${panel.colourClass}`} data-trend-panel={panel.partyKey}>
					<div class="tp-head">
						<span class="tp-name-wrap">
							<PartyShapeMark shape={panel.markerShape} colourClass={panel.colourClass} />
							<span
								class="tp-name"
								lang={dataLang}
								title={panel.fullName !== panel.shortName ? panel.fullName : undefined}
							>
								{panel.shortName}
							</span>
						</span>
						<span class="tp-val-wrap tnum">
							{#each panel.captions as cap (cap.key)}
								{#if model.showControls || cap.key === model.defaultKey}
									<span
										class="tp-val"
										class:is-word={cap.isAbsent}
										data-trend-year={cap.key}
										hidden={cap.key !== model.defaultKey}
									>
										{cap.shareText}
									</span>
								{/if}
							{/each}
						</span>
					</div>

					{#if hasAnyRefCaption}
						<div class="tp-refs tnum" data-trend-ref-caption>
							{#each panel.captions as cap (cap.key)}
								{#if model.showControls || cap.key === model.defaultKey}
									<span class="tp-ref-row" data-trend-year={cap.key} hidden={cap.key !== model.defaultKey}>
										{#each cap.refs as refItem, rIdx (rIdx)}
											<span class={`tp-ref-item is-${refItem.kind}`}>{refItem.text}</span>
										{/each}
									</span>
								{/if}
							{/each}
						</div>
					{/if}

					{#if geom}
						<div
							class="tp-plot tp-plot-share"
							class:has-value-above={geom.gridLabels.some(
								(gl) => gl.value === shareLayout.scaleMax && gl.topPct === null,
							)}
							aria-hidden="true"
						>
							<svg
								class="tp-share-svg"
								viewBox={`0 0 ${shareLayout.viewBoxWidth} ${shareLayout.viewBoxHeight}`}
								aria-hidden="true"
								focusable="false"
							>
								{#each shareLayout.gridYs as grid (grid.y)}
									<line
										class={grid.isBase ? "tp-grid-base" : "tp-grid-line"}
										x1={shareLayout.plotLeft}
										x2={shareLayout.plotRight}
										y1={grid.y}
										y2={grid.y}
									/>
								{/each}

								{#each shareLayout.cursors as cur (cur.key)}
									{#if model.showControls || cur.key === model.defaultKey}
										<line
											class="tp-cursor"
											class:is-selected-year={cur.key === model.defaultKey}
											data-trend-svg-year={cur.key}
											x1={cur.x}
											x2={cur.x}
											y1={shareLayout.plotTop}
											y2={shareLayout.plotBottom}
										/>
									{/if}
								{/each}

								{#each geom.references as refLine (refLine.areaKey)}
									{#each refLine.segments as seg, sIdx (sIdx)}
										<path class={`tp-line-ref is-${refLine.style}`} d={seg} />
									{/each}
									{#each refLine.isolatedPoints as pt (pt.key)}
										<circle class="tp-dot-ref" cx={pt.x} cy={pt.y} r={shareLayout.isMany ? 1.8 : 2.3} />
									{/each}
								{/each}

								{#if geom.municipality}
									{#each geom.municipality.segments as seg, sIdx (sIdx)}
										<path class="tp-line-muni" d={seg} />
									{/each}
									{#each geom.municipality.points as pt (pt.key)}
										<circle class="tp-dot-muni" cx={pt.x} cy={pt.y} r={shareLayout.isMany ? 1.5 : 2.1} />
									{/each}
								{/if}

								{#each geom.own.segments as seg, sIdx (sIdx)}
									<path class={`tp-line-own ${panel.colourClass}`} d={seg} />
								{/each}

								{#each geom.own.points as pt (pt.key)}
									{#if model.showControls ||
										pt.key === model.defaultKey ||
										(model.defaultKey === "latest" && pt.key === panel.latestPointKey)}
										<circle
											class={`tp-sel-ring ${panel.colourClass}`}
											class:is-selected-year={pt.key === model.defaultKey ||
												(model.defaultKey === "latest" && pt.key === panel.latestPointKey)}
											data-trend-svg-year={pt.key}
											data-trend-svg-latest={pt.key === panel.latestPointKey ? "true" : undefined}
											cx={pt.x}
											cy={pt.y}
											r={shareLayout.selectedRingR}
										/>
									{/if}
									{@render renderPointMarker(panel.markerShape, pt.x, pt.y, shareLayout.markerR, panel.colourClass)}
								{/each}
							</svg>

							{#if geom.firstLabel}
								<span
									class={`tp-first-lb is-${geom.firstLabel.align} tnum`}
									style={geom.firstLabel.topPct !== null
										? `left:${geom.firstLabel.xPct}%;top:${geom.firstLabel.topPct}%`
										: `left:${geom.firstLabel.xPct}%;bottom:${geom.firstLabel.bottomPct}%`}
								>
									{geom.firstLabel.text}
								</span>
							{/if}

							{#each geom.gridLabels as gl (gl.value)}
								<span
									class={`tp-gy-lb is-${gl.side} tnum`}
									class:is-desktop-only={gl.desktopOnly}
									style={gl.topPct !== null
										? `left:${gl.xPct}%;top:${gl.topPct}%`
										: `left:${gl.xPct}%;bottom:${gl.bottomPct}%`}
								>
									{gl.text}
								</span>
							{/each}
						</div>
					{/if}

					<div class="tp-xax tnum" aria-hidden="true">
						{#each shareLayout.xTicks as tick (tick.label)}
							<span style={`left:${tick.xPct}%`}>{tick.label}</span>
						{/each}
					</div>
				</li>
			{/each}
		</ul>

		<p class="tp-legend" data-trend-legend>
			<span class="tp-legend-item" data-trend-legend-own>
				<svg class="tp-legend-svg" viewBox="0 0 24 6" width="24" height="6" aria-hidden="true" focusable="false">
					<line class="tp-legend-own" x1="1" y1="3" x2="23" y2="3" />
				</svg>
				<span>{model.ownLegendText}</span>
			</span>
			{#if model.municipalityLegendText}
				<span class="tp-legend-item" data-trend-legend-muni>
					<svg class="tp-legend-svg" viewBox="0 0 24 6" width="24" height="6" aria-hidden="true" focusable="false">
						<line class="tp-legend-muni" x1="1" y1="3" x2="23" y2="3" />
					</svg>
					<span>{model.municipalityLegendText}</span>
				</span>
			{/if}
			{#each model.referenceLegendItems as refLeg (refLeg.areaKey)}
				<span class="tp-legend-item" data-trend-legend-ref={refLeg.areaKey}>
					<svg class="tp-legend-svg" viewBox="0 0 24 6" width="24" height="6" aria-hidden="true" focusable="false">
						<line class={`tp-legend-ref is-${refLeg.style}`} x1="1" y1="3" x2="23" y2="3" />
					</svg>
					<span>{refLeg.text}</span>
				</span>
			{/each}
			<span class="tp-legend-scale">
				{fill(tr.scaleRange, { max: shareLayout.scaleMax })}
				{#if shareLayout.panels.some((p) => p.firstLabel !== null)}
					{" "}
					{tr.firstValueNote}
				{/if}
			</span>
		</p>

		{#if model.breakReasons.length > 0}
			<div class="breaks-panel tp-breaks-box" data-trend-breaks data-chart-breaks>
				<p class="breaks-heading">
					{#if model.breaksLeadSegments}
						<TermText segments={model.breaksLeadSegments} />
					{:else}
						{tr.breaksLead}
					{/if}
				</p>
				<ul class="breaks-list">
					{#each model.breakReasons as brk (brk.key)}
						<li class="break-item">
							<span class="break-text">
								{#if !brk.isShared && brk.labels.length > 0}
									<strong class="tnum">{brk.period}</strong>
									{" "}
									<span lang={dataLang}>({brk.labels.join(", ")}):</span>
								{:else}
									<strong class="tnum">{`${brk.period}:`}</strong>
								{/if}
								{" "}
								{#if brk.reasonSegments}
									<TermText segments={brk.reasonSegments} />
								{:else}
									{brk.reason}
								{/if}
							</span>
						</li>
					{/each}
				</ul>
			</div>
		{/if}
	</div>

	{#if model.hasChangeView}
		<div class="tp-view" data-trend-view="change" hidden>
			<TrendChangePanels {model} {locale} {dataLang} />
		</div>
	{/if}

	{#if model.hasAllInOneView}
		<div class="tp-view" data-trend-view="all" hidden>
			<TrendAllInOne {model} {municipalityName} {locale} {dataLang} />
		</div>
	{/if}

	{#if model.tableNote && model.mode !== "start"}
		<p class="tp-table-note" data-trend-table-note>{model.tableNote}</p>
	{/if}
</div>
