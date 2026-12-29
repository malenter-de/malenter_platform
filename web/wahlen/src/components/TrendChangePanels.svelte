<script lang="ts">
// Election-to-election change small multiples (Concept 3.3):
// shared symmetric scale around a zero line, chosen year strong, others pale,
// desktop bar labels when <= 8 elections (otherwise caption only), hollow zero-line
// marker for uncompared elections (null is never drawn as zero), and official
// refusal reasons listed below.

import { copy } from "../copy/index.ts";
import { computeTrendChangeLayout } from "../lib/trend-panels-layout.ts";
import type { TrendPanelsModel } from "../lib/trend-panels-types.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import PartyShapeMark from "./PartyShapeMark.svelte";
import TermText from "./TermText.svelte";

interface Props {
	model: TrendPanelsModel;
	locale: Locale;
	dataLang?: string;
}

const { model, locale, dataLang }: Props = $props();
const tr = $derived(copy[locale].findings.trends);
const layout = $derived(
	computeTrendChangeLayout(
		model.panels.map((p) => p.changeGeometry),
		model.timeline,
	),
);
const layoutById = $derived(new Map(layout.panels.map((p) => [p.id, p])));
const hasAlwaysHollowDot = $derived(
	layout.panels.some((p) =>
		p.bars.some(
			(b) =>
				b.status === "returned" || b.status === "not_stated" || (b.status === "new" && !layout.showDesktopBarLabels),
		),
	),
);
const hasMobileOnlyHollowDot = $derived(
	!hasAlwaysHollowDot && layout.panels.some((p) => p.bars.some((b) => b.status === "new")),
);
</script>

<div class="tp-change-view" data-trend-change-scale={layout.scaleMax}>
	<ul class="tp-grid">
		{#each model.panels as panel (panel.id)}
			{@const geom = layoutById.get(panel.id)}
			<li
				class={`tp-panel ${panel.colourClass}`}
				class:tp-few={layout.showDesktopBarLabels}
				data-trend-change-panel={panel.partyKey}
			>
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
							<span
								class="tp-val"
								class:is-word={cap.changeIsWord}
								data-trend-year={cap.key}
								hidden={cap.key !== model.defaultKey}
							>
								{cap.changeText}{#if cap.changeHasSrUnit}
									<span class="sr-only">{` ${tr.pointsUnitSr}`}</span>
								{/if}
							</span>
						{/each}
					</span>
				</div>

				{#if geom}
					<div class="tp-plot tp-plot-change" aria-hidden="true">
						<svg
							class="tp-change-svg"
							viewBox="0 0 100 100"
							preserveAspectRatio="none"
							aria-hidden="true"
							focusable="false"
						>
							{#each layout.gridYs as grid (grid.yPct)}
								<path class={grid.isBase ? "tp-grid-base" : "tp-grid-line"} d={`M0 ${grid.yPct}H100`} />
							{/each}
							{#each layout.cursors as cur (cur.key)}
								<path
									class="tp-cursor"
									class:is-selected-year={cur.key === model.defaultKey}
									data-trend-svg-year={cur.key}
									d={`M${cur.xPct} 0V100`}
								/>
							{/each}
						</svg>

						{#each geom.bars as bar (bar.key)}
							{#if bar.status === "value"}
								<span
									class="tp-cbar"
									class:is-selected-year={bar.key === model.defaultKey}
									data-trend-bar-year={bar.key}
									style={`left:${bar.leftPct}%;width:${bar.widthPct}%;top:${bar.topPct}%;height:${bar.heightPct}%`}
								></span>
								{#if layout.showDesktopBarLabels && bar.valueText}
									{#if bar.labelBottomPct !== null}
										<span
											class={`tp-clabel is-${bar.labelAlign} tnum`}
											class:is-selected-year={bar.key === model.defaultKey}
											data-trend-bar-year={bar.key}
											style={`left:${bar.labelXPct}%;bottom:${bar.labelBottomPct}%`}
										>
											{bar.valueText}
										</span>
									{:else if bar.labelTopPct !== null}
										<span
											class={`tp-clabel is-${bar.labelAlign} tnum`}
											class:is-selected-year={bar.key === model.defaultKey}
											data-trend-bar-year={bar.key}
											style={`left:${bar.labelXPct}%;top:${bar.labelTopPct}%`}
										>
											{bar.valueText}
										</span>
									{/if}
								{/if}
							{:else if bar.status === "new" && layout.showDesktopBarLabels}
								<span
									class="tp-cword"
									class:is-selected-year={bar.key === model.defaultKey}
									data-trend-bar-year={bar.key}
									style={`left:${bar.xCenterPct}%`}
								>
									{tr.statusNew}
								</span>
								<span
									class="tp-cmissing is-new-slot"
									class:is-selected-year={bar.key === model.defaultKey}
									data-trend-bar-year={bar.key}
									style={`left:${bar.xCenterPct}%`}
								></span>
							{:else if bar.status === "new" || bar.status === "returned" || bar.status === "not_stated"}
								<span
									class="tp-cmissing"
									class:is-selected-year={bar.key === model.defaultKey}
									data-trend-bar-year={bar.key}
									style={`left:${bar.xCenterPct}%`}
								></span>
							{/if}
						{/each}

						{#each geom.gridLabels as gl (gl.value)}
							<span
								class={`tp-cgy-lb is-${gl.side} tnum`}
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
					{#each layout.xTicks as tick (tick.label)}
						<span style={`left:${tick.xPct}%`}>{tick.label}</span>
					{/each}
				</div>
			</li>
		{/each}
	</ul>

	<p class="tp-legend-note" data-trend-change-key>
		{#if model.changeKeyLineSegments}
			<TermText segments={model.changeKeyLineSegments} />
		{:else}
			{fill(tr.changeKeyLine, { max: layout.scaleMax })}
		{/if}
		{#if hasAlwaysHollowDot || hasMobileOnlyHollowDot}
			{" "}
			<span class="tp-key-hollow" class:is-mobile-only={hasMobileOnlyHollowDot}>
				<span class="tp-key-dot" aria-hidden="true"></span>
				<span>{tr.changeNoBarNote}</span>
			</span>
		{/if}
	</p>

	{#if model.changeReasons.length > 0}
		<div class="breaks-panel tp-reasons-box" data-trend-change-reasons>
			<p class="breaks-heading">{tr.changeReasonsHeading}</p>
			<ul class="breaks-list">
				{#each model.changeReasons as item (item.key)}
					<li class="break-item">
						<span class="break-text">
							{#if !item.isShared && item.partyLabels.length > 0}
								<strong class="tnum">{item.year}</strong>
								{" "}
								<span lang={dataLang}>({item.partyLabels.join(", ")}):</span>
							{:else}
								<strong class="tnum">{`${item.year}:`}</strong>
							{/if}
							{" "}
							{#if item.reasonSegments}
								<TermText segments={item.reasonSegments} />
							{:else}
								{item.reason}
							{/if}
						</span>
					</li>
				{/each}
			</ul>
		</div>
	{/if}
</div>
