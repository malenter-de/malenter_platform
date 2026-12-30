<script lang="ts">
// Unified interactive years picture used across History (/verlauf/<kind>/),
// Place (/ort/<slug>/), Turnout (/verlauf/wahlbeteiligung/), and Start (compact
// form without the year reading). Server renders every SVG path, dot, end label,
// year zone, gap band, and reading table; native radios + CSS :has() work
// without JavaScript, while chart-controls.ts adds drag, ‹ ›, and URL hash state.

import { copy } from "../copy/index.ts";
import { buildYearsPictureStateCss, computeYearsPictureLayout } from "../lib/years-picture-layout.ts";
import type { YearsPictureModel, YearsReadingModel } from "../lib/years-picture-types.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import PartyShapeMark from "./PartyShapeMark.svelte";
import TermText from "./TermText.svelte";

interface Props {
	model: YearsPictureModel;
	locale: Locale;
	dataLang?: string;
}

const { model, locale, dataLang }: Props = $props();
const t = $derived(copy[locale]);
const tr = $derived(t.findings.trends);

const layout = $derived(
	computeYearsPictureLayout(model.series, model.slots, {
		forceScaleMax: model.forceScaleMax,
		compact: model.compact,
		percentSuffix: locale === "de" ? "\u00A0%" : "%",
	}),
);

const layoutSeriesById = $derived(new Map(layout.series.map((s) => [s.id, s])));
const hasGapFold = $derived(
	layout.shortenedGaps.length > 0 || model.breakExplanations.length > 0 || model.contestNotes.length > 0,
);
const canvasStyle = $derived(`--yp-h:${layout.canvasHeightRem}rem;--yp-h-desktop:${layout.desktopHeightRem}rem`);
const partyGroupName = $derived(`${model.idPrefix}-party`);
const yearGroupName = $derived(`${model.idPrefix}-year`);
const partyColHeader = $derived(model.mode === "turnout" ? t.turnout.colKind : t.history.colParty);
const stateCss = $derived(
	!model.compact && !model.isSingleElection ? buildYearsPictureStateCss(layout.series, model.slots.length) : "",
);
</script>

{#snippet renderReadingTable(ro: YearsReadingModel)}
	<div class="yp-ro-head">
		<h3>{ro.title}</h3>
		<p class="yp-sub">{ro.subtitle}</p>
	</div>
	{#if ro.rows.length > 0}
		<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
		<!-- biome-ignore lint/a11y/noNoninteractiveTabindex: keyboard-scrollable reading table region (WCAG 2.1.1) -->
		<section class="yp-ro-wrap" tabindex="0" aria-label={ro.title}>
			<table class="yp-ro-table tnum">
				<thead>
					<tr>
						<th scope="col" class="yp-col-party">
							<span class="sr-only">{partyColHeader}</span>
						</th>
						<th scope="col">
							<span>{ro.colOwn}</span>
							{#if ro.colSecondary && ro.colChange}
								<span class="yp-col-sub">{ro.colChange}</span>
							{/if}
						</th>
						{#if ro.colChange && !ro.colSecondary}
							<th scope="col">{ro.colChange}</th>
						{/if}
						{#if ro.colSecondary}
							<th scope="col">{ro.colSecondary}</th>
						{/if}
						{#if ro.colReference}
							<th scope="col">{ro.colReference}</th>
						{/if}
					</tr>
				</thead>
				<tbody>
					{#each ro.rows as row (row.id)}
						<tr data-yp-reading-row={row.id}>
							<th scope="row" title={row.fullName !== row.label ? row.fullName : undefined}>
								<span class="yp-ro-name">
									<PartyShapeMark shape={row.markerShape} colourClass={row.colourClass} size={11} />
									{#if row.href}
										<a class="inline-link" href={row.href} lang={model.mode === "turnout" ? undefined : dataLang}>
											{row.label}
										</a>
									{:else}
										<span lang={model.mode === "turnout" ? undefined : dataLang}>{row.label}</span>
									{/if}
								</span>
							</th>
							<td class="yp-ro-own">
								<strong>{row.shareText}</strong>
								{#if ro.colSecondary && ro.colChange && row.changeText && row.changeText !== "–"}
									<span class="yp-ro-chg">{row.changeText}</span>
								{/if}
							</td>
							{#if ro.colChange && !ro.colSecondary}
								<td>{row.changeText ?? "–"}</td>
							{/if}
							{#if ro.colSecondary}
								<td>{row.secondaryText ?? "–"}</td>
							{/if}
							{#if ro.colReference}
								<td class="yp-ro-ref">
									<span>{row.referenceText ?? "–"}</span>
									{#if row.referenceAlias}
										<span class="yp-ref-alias" lang={dataLang}>{row.referenceAlias}</span>
									{/if}
								</td>
							{/if}
						</tr>
					{/each}
				</tbody>
			</table>
		</section>
	{/if}
	{#if ro.detailHref && ro.detailLabel}
		<a class="text-link yp-ro-more" href={ro.detailHref} data-yp-detail-link>
			{ro.detailLabel}&#x2060;<span aria-hidden="true">›</span>
		</a>
	{/if}
{/snippet}

{#if model.isSingleElection}
	<div class="yp-single" data-yp-single>
		{#if model.singleElectionSentence}
			<p class="yp-single-sentence" data-yp-single-sentence>{model.singleElectionSentence}</p>
		{/if}
		{#if model.singleReading}
			<div class="yp-single-reading" data-yp-reading={model.singleReading.slotKey}>
				{@render renderReadingTable(model.singleReading)}
			</div>
		{/if}
	</div>
{:else if model.series.length > 0}
	<div
		class="yp-root"
		class:is-compact={model.compact}
		data-years-picture={model.mode}
		data-yp-sync-hash={model.syncHash ? "true" : undefined}
		data-yp-all-token={model.allHashToken}
		style={canvasStyle}
	>
		{#if stateCss}
			<svelte:element this={"style"}>{stateCss}</svelte:element>
		{/if}
		{#if !model.compact}
			<fieldset class="yp-chips" data-yp-party-chips>
				<legend class="yp-legend">{model.chipsLegend}</legend>
				<label class="yp-opt">
					<input
						type="radio"
						class="yp-p sr-only"
						data-yp-p="all"
						data-yp-party-key={model.allHashToken}
						data-yp-announce={tr.announceAllParties}
						name={partyGroupName}
						checked
						autocomplete="off"
					>
					<span>{model.allLabel}</span>
				</label>
				{#each model.series as s, sIdx (s.id)}
					<label class="yp-opt" class:is-ended={s.isEnded} data-yp-ended={s.isEnded ? "true" : undefined}>
						<input
							type="radio"
							class="yp-p sr-only"
							data-yp-p={sIdx}
							data-yp-party-key={s.key}
							data-yp-announce={fill(tr.announcePartySelected, {
								party: model.mode === "turnout" ? s.fullName : s.label,
							})}
							name={partyGroupName}
							autocomplete="off"
						>
						<span title={s.fullName !== s.label ? s.fullName : undefined}>
							<PartyShapeMark shape={s.markerShape} colourClass={s.colourClass} size={11} />
							<span lang={model.mode === "turnout" ? undefined : dataLang}>
								{model.mode === "turnout" ? s.fullName : s.label}
							</span>
						</span>
					</label>
				{/each}
			</fieldset>
		{/if}

		<div class="yp-grid">
			<div class="yp-fig">
				{#if model.compact}
					<div class="yp-plot" role="img" aria-label={model.plotLegend}>
						<div class="yp-canvas" data-yp-canvas>
							{#each layout.gridLines as g (g.value)}
								<i class="yp-g" style={`top:${g.topPct}%`} aria-hidden="true">
									<em>{g.label}</em>
								</i>
							{/each}

							{#each layout.shortenedGaps as gap (gap.key)}
								<i
									class="yp-gap"
									data-yp-shortened-gap={gap.key}
									style={`left:${gap.leftPct}%;width:${gap.widthPct}%`}
									aria-hidden="true"
								></i>
							{/each}

							<svg class="yp-svg" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true" focusable="false">
								{#each model.series as s, sIdx (s.id)}
									{@const geom = layoutSeriesById.get(s.id)}
									{#if geom}
										<g
											class={`yp-s ${s.colourClass}`}
											class:is-ended={s.isEnded}
											data-yp-s={sIdx}
											data-yp-series-key={s.key}
										>
											{#if geom.areaPath}
												<path class="yp-ar" d={geom.areaPath} />
											{/if}
											{#if geom.municipalityPath}
												<path class="yp-mu" d={geom.municipalityPath} />
											{/if}
											{#each geom.referencePaths as ref (ref.areaKey)}
												{#if ref.path}
													<path class={ref.style === "dotted-wide" ? "yp-rf is-wide" : "yp-rf"} d={ref.path} />
												{/if}
											{/each}
											{#if geom.linePath}
												<path class="yp-ln" d={geom.linePath} />
											{/if}
										</g>
									{/if}
								{/each}
							</svg>

							<div class="yp-overlay" aria-hidden="true">
								{#each model.series as s, sIdx (s.id)}
									{@const geom = layoutSeriesById.get(s.id)}
									{#if geom}
										{#each geom.municipalityIsolated as iso, isoIdx (`m-${isoIdx}`)}
											<i
												class="yp-iso-dot is-mu"
												class:is-ended={s.isEnded}
												data-yp-s={sIdx}
												style={`left:${iso.xPct}%;top:${iso.yPct}%`}
											></i>
										{/each}
										{#each geom.referencePaths as ref (ref.areaKey)}
											{#each ref.isolated as iso, isoIdx (`r-${ref.areaKey}-${isoIdx}`)}
												<i
													class="yp-iso-dot is-rf"
													class:is-ended={s.isEnded}
													data-yp-s={sIdx}
													style={`left:${iso.xPct}%;top:${iso.yPct}%`}
												></i>
											{/each}
										{/each}
										{#each geom.dots as dot (dot.slotKey)}
											<i
												class={`yp-dot ${s.colourClass}`}
												class:is-ended={s.isEnded}
												data-yp-s={sIdx}
												data-yp-y={dot.slotIndex}
												data-yp-dot-party={s.key}
												data-yp-dot-slot={dot.slotKey}
												data-yp-dot-value={dot.valueText}
												style={`left:${dot.xPct}%;top:${dot.yPct}%`}
											></i>
										{/each}
									{/if}
								{/each}
							</div>

							{#each layout.xTicks as xt (xt.label)}
								<span
									class="yp-ax"
									class:is-start={xt.align === "start"}
									class:is-end={xt.align === "end"}
									style={`left:${xt.xPct}%`}
									aria-hidden="true"
								>
									{xt.label}
								</span>
							{/each}
						</div>

						<div class="yp-ends" aria-hidden="true">
							{#each model.series as s, sIdx (s.id)}
								{@const geom = layoutSeriesById.get(s.id)}
								{#if geom?.endLabel}
									<span
										class={`yp-end ${s.colourClass}`}
										class:is-shaped={model.mode === "turnout"}
										class:is-ended={s.isEnded}
										data-yp-s={sIdx}
										data-yp-end-label={s.key}
										style={`top:${geom.endLabel.topPct}%`}
										title={s.fullName !== s.label ? s.fullName : undefined}
										lang={model.mode === "turnout" ? undefined : dataLang}
									>
										{#if model.mode === "turnout"}
											<span class="yp-end-mk"
												><PartyShapeMark shape={s.markerShape} colourClass={s.colourClass} size={9} /></span
											>
										{/if}{s.label}
									</span>
								{/if}
							{/each}
						</div>
					</div>
				{:else}
					<fieldset class="yp-plot">
						<legend class="sr-only">{model.plotLegend}</legend>
						<div class="yp-canvas" data-yp-canvas>
							{#each layout.gridLines as g (g.value)}
								<i class="yp-g" style={`top:${g.topPct}%`} aria-hidden="true">
									<em>{g.label}</em>
								</i>
							{/each}

							{#each layout.shortenedGaps as gap (gap.key)}
								<i
									class="yp-gap"
									data-yp-shortened-gap={gap.key}
									style={`left:${gap.leftPct}%;width:${gap.widthPct}%`}
									aria-hidden="true"
								></i>
							{/each}

							<svg class="yp-svg" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true" focusable="false">
								{#each model.series as s, sIdx (s.id)}
									{@const geom = layoutSeriesById.get(s.id)}
									{#if geom}
										<g
											class={`yp-s ${s.colourClass}`}
											class:is-ended={s.isEnded}
											data-yp-s={sIdx}
											data-yp-series-key={s.key}
										>
											{#if geom.areaPath}
												<path class="yp-ar" d={geom.areaPath} />
											{/if}
											{#if geom.municipalityPath}
												<path class="yp-mu" d={geom.municipalityPath} />
											{/if}
											{#each geom.referencePaths as ref (ref.areaKey)}
												{#if ref.path}
													<path class={ref.style === "dotted-wide" ? "yp-rf is-wide" : "yp-rf"} d={ref.path} />
												{/if}
											{/each}
											{#if geom.linePath}
												<path class="yp-ln" d={geom.linePath} />
											{/if}
										</g>
									{/if}
								{/each}
							</svg>

							<div class="yp-overlay" aria-hidden="true">
								{#each layout.zones as zone (zone.slotKey)}
									<i class="yp-cur" data-yp-y={zone.slotIndex} style={`left:${zone.xPct}%`}></i>
									<b
										class="yp-yl tnum"
										class:is-left={zone.yearPillAlign === "left"}
										class:is-right={zone.yearPillAlign === "right"}
										data-yp-y={zone.slotIndex}
										style={`left:${zone.xPct}%`}
									>
										{model.slots[zone.slotIndex].year}
									</b>
								{/each}

								{#each model.series as s, sIdx (s.id)}
									{@const geom = layoutSeriesById.get(s.id)}
									{#if geom}
										{#each geom.municipalityIsolated as iso, isoIdx (`m-${isoIdx}`)}
											<i
												class="yp-iso-dot is-mu"
												class:is-ended={s.isEnded}
												data-yp-s={sIdx}
												style={`left:${iso.xPct}%;top:${iso.yPct}%`}
											></i>
										{/each}
										{#each geom.referencePaths as ref (ref.areaKey)}
											{#each ref.isolated as iso, isoIdx (`r-${ref.areaKey}-${isoIdx}`)}
												<i
													class="yp-iso-dot is-rf"
													class:is-ended={s.isEnded}
													data-yp-s={sIdx}
													style={`left:${iso.xPct}%;top:${iso.yPct}%`}
												></i>
											{/each}
										{/each}
										{#each geom.dots as dot (dot.slotKey)}
											<i
												class={`yp-dot ${s.colourClass}`}
												class:is-ended={s.isEnded}
												data-yp-s={sIdx}
												data-yp-y={dot.slotIndex}
												data-yp-dot-party={s.key}
												data-yp-dot-slot={dot.slotKey}
												data-yp-dot-value={dot.valueText}
												style={`left:${dot.xPct}%;top:${dot.yPct}%`}
											></i>
											<b
												class={`yp-val tnum ${s.colourClass}`}
												class:is-ended={s.isEnded}
												class:is-left={dot.valAlign === "left"}
												class:is-right={dot.valAlign === "right"}
												class:is-below={dot.valBelow}
												data-yp-s={sIdx}
												data-yp-y={dot.slotIndex}
												style={`left:${dot.xPct}%;top:${dot.yPct}%`}
											>
												{dot.valueText}
											</b>
										{/each}
									{/if}
								{/each}
							</div>

							{#each layout.zones as zone (zone.slotKey)}
								{@const slot = model.slots[zone.slotIndex]}
								{@const ro = model.readings[zone.slotIndex]}
								<label class="yp-z" data-yp-zone style={`left:${zone.leftPct}%;width:${zone.widthPct}%`}>
									<input
										type="radio"
										class="yp-y sr-only"
										data-yp-y={zone.slotIndex}
										data-yp-slot={slot.key}
										data-yp-year-token={slot.yearToken}
										data-yp-announce={ro.ariaLabel}
										name={yearGroupName}
										checked={zone.slotIndex === model.defaultSlotIndex}
										autocomplete="off"
									>
									<span class="sr-only">{ro.ariaLabel}</span>
								</label>
							{/each}

							{#each layout.xTicks as xt (xt.label)}
								<span
									class="yp-ax"
									class:is-start={xt.align === "start"}
									class:is-end={xt.align === "end"}
									style={`left:${xt.xPct}%`}
									aria-hidden="true"
								>
									{xt.label}
								</span>
							{/each}
						</div>

						<div class="yp-ends" aria-hidden="true">
							{#each model.series as s, sIdx (s.id)}
								{@const geom = layoutSeriesById.get(s.id)}
								{#if geom?.endLabel}
									<span
										class={`yp-end ${s.colourClass}`}
										class:is-shaped={model.mode === "turnout"}
										class:is-ended={s.isEnded}
										data-yp-s={sIdx}
										data-yp-end-label={s.key}
										style={`top:${geom.endLabel.topPct}%`}
										title={s.fullName !== s.label ? s.fullName : undefined}
										lang={model.mode === "turnout" ? undefined : dataLang}
									>
										{#if model.mode === "turnout"}
											<span class="yp-end-mk"
												><PartyShapeMark shape={s.markerShape} colourClass={s.colourClass} size={9} /></span
											>
										{/if}{s.label}
									</span>
								{/if}
							{/each}
						</div>
					</fieldset>
				{/if}

				{#if !model.compact}
					<p class="yp-leg" data-yp-legend>
						<span class="yp-leg-one" data-yp-leg-own>
							<i class="yp-k is-own" aria-hidden="true"></i>
							<span lang={dataLang}>{model.ownLegendText}</span>
						</span>
						{#if model.municipalityLegendText}
							<span class="yp-leg-one" data-yp-leg-mu>
								<i class="yp-k is-mu" aria-hidden="true"></i>
								<span lang={dataLang}>{model.municipalityLegendText}</span>
							</span>
						{/if}
						{#each model.referenceLegendItems as ref (ref.areaKey)}
							<span class="yp-leg-one" data-yp-leg-ref={ref.areaKey}>
								<i class={ref.style === "dotted-wide" ? "yp-k is-rf-wide" : "yp-k is-rf"} aria-hidden="true"></i>
								<span>{ref.areaName}</span>
							</span>
						{/each}
						{#if model.hintAllText}
							<span class="yp-hint-all">{model.hintAllText}</span>
						{/if}
					</p>
				{/if}

				{#if hasGapFold}
					<details class="wa-fold yp-gaps-fold" data-yp-gaps-fold>
						<summary class="wa-fold-summary">{tr.gapsFoldSummary}</summary>
						<div class="wa-fold-body yp-gaps-body">
							<p class="yp-gaps-lead">{tr.gapsFoldLead}</p>
							{#each layout.shortenedGaps as gap (gap.key)}
								<p class="yp-gap-item" data-yp-shortened-gap-note>
									<strong>{fill(tr.periodRange, { from: gap.fromYear, to: gap.toYear })}:</strong>{" "}
									{tr.shortenedGapNote}
								</p>
							{/each}
							{#each model.breakExplanations as item (item.key)}
								<p class="yp-gap-item" data-yp-break-note>
									{#if item.period}
										<strong>
											{item.isShared || item.labels.length === 0
												? `${item.period}:`
												: `${item.period} (${item.labels.join(", ")}):`}
										</strong>{" "}
									{/if}
									{#if item.segments}
										<TermText segments={item.segments} />
									{:else}
										{item.text}
									{/if}
								</p>
							{/each}
							{#each model.contestNotes as note, idx (`note-${idx}`)}
								<p class="yp-gap-item" data-yp-contest-note>
									{#if note.segments}
										<TermText segments={note.segments} />
									{:else}
										{note.text}
									{/if}
								</p>
							{/each}
						</div>
					</details>
				{/if}
			</div>

			{#if !model.compact}
				<div class="yp-read" data-yp-reading-col>
					<div class="yp-step" data-chart-control data-yp-step-bar>
						<button type="button" class="yp-step-btn" data-yp-step="prev" aria-label={tr.stepPrevAria}>‹</button>
						<span class="yp-step-hint" aria-hidden="true">{tr.stepHint}</span>
						<button type="button" class="yp-step-btn" data-yp-step="next" aria-label={tr.stepNextAria}>›</button>
					</div>
					<p class="sr-only" aria-live="polite" aria-atomic="true" data-yp-live></p>
					<div class="yp-ros">
						{#each model.readings as ro, rIdx (ro.slotKey)}
							<div class="yp-ro" data-yp-y={rIdx} data-yp-reading={ro.slotKey} data-yp-reading-year={ro.yearToken}>
								{@render renderReadingTable(ro)}
							</div>
						{/each}
					</div>
				</div>
			{/if}
		</div>
	</div>
{:else if model.readings.some((r) => r.rows.length > 0)}
	<div class="yp-candidates" data-yp-candidates>
		{#each [...model.readings].reverse() as ro (ro.slotKey)}
			{#if ro.rows.length > 0}
				<div class="yp-single-reading" data-yp-reading={ro.slotKey}>
					{@render renderReadingTable(ro)}
				</div>
			{/if}
		{/each}
	</div>
{/if}
