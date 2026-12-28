<script lang="ts">
// "So verschieden haben die Orte gewählt" horizontal dot strip per party with
// municipality stroke on the same counting basis and server-rendered per-place
// selection overlays. The client script only toggles hidden, aria-*, select
// value, and polite live-region announcements.

import { copy } from "../copy/index.ts";
import { computePlacesStripLayout, type PlacesStripLayout } from "../lib/places-strip-layout.ts";
import type { PlacesStripModel } from "../lib/places-strip-models.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import TermText from "./TermText.svelte";

interface Props {
	model: PlacesStripModel;
	locale: Locale;
	dataLang?: string;
}

const { model, locale, dataLang }: Props = $props();
const ct = $derived(copy[locale].charts);
const placeOrder = $derived(model.places.map((p) => p.slug));
const selectId = $derived(`${model.idPrefix}-select`);

const wideLayout = $derived(
	computePlacesStripLayout(model.rows, placeOrder, {
		mode: "wide",
		width: 780,
		defaultPlaceSlug: model.defaultPlaceSlug,
	}),
);
const narrowLayout = $derived(
	computePlacesStripLayout(model.rows, placeOrder, {
		mode: "narrow",
		width: 320,
		defaultPlaceSlug: model.defaultPlaceSlug,
	}),
);
</script>

{#snippet renderStripSvg(layout: PlacesStripLayout, cssClass: string, descId: string)}
	{@const descSummary = model.rows
		.map((r) => `${r.shortName}: ${r.dots.map((d) => `${d.placeName} ${d.shareText}`).join(", ")}`)
		.join("; ")}
	<!-- biome-ignore lint/a11y/useSemanticElements: interactive SVG chart cannot be replaced by <fieldset> -->
	<svg
		class={`strip-svg ${cssClass}`}
		viewBox={`0 0 ${layout.width} ${layout.height}`}
		role="group"
		aria-label={model.chartAriaLabel}
		aria-describedby={descId}
	>
		<desc id={descId}>{descSummary}</desc>
		<!-- A tap anywhere in here chooses the nearest dot; see chart-controls.ts. -->
		<rect class="strip-tap-area" x="0" y="0" width={layout.width} height={layout.height} aria-hidden="true" />

		<g class="strip-grid" aria-hidden="true">
			{#each layout.ticks as tick (tick.value)}
				<line
					class="strip-grid-line"
					class:strip-grid-zero={tick.value === 0}
					x1={tick.x}
					x2={tick.x}
					y1={layout.plotTop}
					y2={layout.plotBottom}
				/>
				<text class="strip-axis-tick tnum" x={tick.x} y={layout.axisTickY} text-anchor="middle">{tick.label}</text>
			{/each}
		</g>

		<g class="strip-rows">
			{#each layout.rows as row (row.id)}
				<g class={`strip-row ${row.colourClass}`} data-strip-row={row.id}>
					{#each row.nameLines as line, lineIdx (lineIdx)}
						<text class="strip-name" lang={dataLang} x="0" y={row.nameLineYs[lineIdx]} text-anchor="start">
							<title>{row.fullName}</title>
							{line}
						</text>
					{/each}

					{#if row.hasRange}
						<line
							class="strip-range-line"
							x1={row.rangeX1}
							x2={row.rangeX2}
							y1={row.rowCenterY}
							y2={row.rowCenterY}
							aria-hidden="true"
						/>
					{/if}

					{#if row.municipalityX !== null}
						<line
							class="strip-muni-halo"
							x1={row.municipalityX}
							x2={row.municipalityX}
							y1={row.strokeTop}
							y2={row.strokeBottom}
							aria-hidden="true"
						/>
						<line
							class="strip-muni-stroke"
							x1={row.municipalityX}
							x2={row.municipalityX}
							y1={row.strokeTop}
							y2={row.strokeBottom}
							aria-hidden="true"
						/>
					{/if}

					{#each row.dots as dot (dot.placeSlug)}
						<circle class="strip-dot" cx={dot.cx} cy={dot.cy} r={layout.dotR}>
							<title>{`${dot.placeName}: ${dot.shareText}`}</title>
						</circle>
					{/each}
				</g>
			{/each}
		</g>

		<g class="strip-overlays" aria-hidden="true">
			{#each layout.overlays as overlay (overlay.placeSlug)}
				{@const isDefault = overlay.placeSlug === model.defaultPlaceSlug}
				<g class="strip-place-overlay" class:is-selected={isDefault} data-strip-overlay={overlay.placeSlug}>
					{#each overlay.points as pt (pt.rowId)}
						<g class={pt.colourClass}>
							<circle class="strip-dot-ring" cx={pt.cx} cy={pt.cy} r={layout.selectedR} />
							<text class="strip-val tnum" x={pt.labelX} y={pt.labelY} text-anchor="middle">{pt.shareText}</text>
						</g>
					{/each}
				</g>
			{/each}
		</g>

		<g class="strip-hit-layer" data-strip-hit-layer>
			{#each layout.rows as row (row.id)}
				{#each row.dots as dot (dot.placeSlug)}
					{@const isDefault = dot.placeSlug === model.defaultPlaceSlug}
					<!-- biome-ignore lint/a11y/useSemanticElements: SVG dot hit target inside <svg> cannot be an HTML <button> -->
					<g
						class="strip-dot-hit"
						role="button"
						tabindex={dot.isInitialTabStop ? 0 : -1}
						aria-pressed={isDefault ? "true" : "false"}
						aria-label={dot.ariaLabel}
						data-strip-dot={dot.placeSlug}
						data-strip-row={row.id}
					>
						<circle class="strip-hit-focus" cx={dot.cx} cy={dot.cy} r={layout.focusR} aria-hidden="true" />
						<title>{dot.ariaLabel}</title>
					</g>
				{/each}
			{/each}
		</g>
	</svg>
{/snippet}

<article
	class="strip-card arbo-surface"
	data-places-strip
	data-strip-default={model.defaultPlaceSlug}
	data-announce-clear={ct.stripAnnounceClear}
>
	<div class="strip-head">
		<div class="strip-head-row">
			<h2 class="display-md">{model.heading}</h2>
			<span class="badge" data-strip-basis>{model.basisLabel}</span>
		</div>
		{#if model.subHeading}
			<p class="strip-sub-election">
				<strong>
					{#if model.subHeadingSegments}
						<TermText segments={model.subHeadingSegments} />
					{:else}
						{model.subHeading}
					{/if}
				</strong>
				{#if model.electionHref}
					{" · "}
					<a class="inline-link" href={model.electionHref}>
						{ct.stripElectionLink}&#x00A0;<span aria-hidden="true">›</span>
					</a>
				{/if}
			</p>
		{/if}
		<p class="strip-lead">
			{#if model.leadSegments}
				<TermText segments={model.leadSegments} />
			{:else}
				{model.leadText}
			{/if}
		</p>
	</div>

	<div class="strip-toolbar" data-chart-control>
		<label class="strip-select-label" for={selectId}>{ct.stripSelectLabel}</label>
		<select id={selectId} class="strip-select" data-strip-select>
			<option value="" selected={model.defaultPlaceSlug === ""}>{ct.stripSelectNone}</option>
			{#each model.places as place (place.slug)}
				<option value={place.slug} selected={place.slug === model.defaultPlaceSlug} lang={dataLang}>
					{place.name}
				</option>
			{/each}
		</select>
	</div>

	<div class="strip-chart-wrap" data-strip-chart>
		{@render renderStripSvg(wideLayout, "strip-svg-wide", `${model.idPrefix}-wide-desc`)}
		{@render renderStripSvg(narrowLayout, "strip-svg-narrow", `${model.idPrefix}-narrow-desc`)}
	</div>

	<div class="strip-legend">
		<span class="strip-legend-item">
			<span class="strip-legend-dot" aria-hidden="true"></span>
			<span>{ct.stripLegendDot}</span>
		</span>
		{#if model.hasMunicipalityStroke && model.legendStrokeText}
			<span class="strip-legend-item">
				<span class="strip-legend-stroke" aria-hidden="true"></span>
				<span>
					{#if model.legendStrokeSegments}
						<TermText segments={model.legendStrokeSegments} />
					{:else}
						{model.legendStrokeText}
					{/if}
				</span>
			</span>
		{/if}
	</div>

	<div class="strip-summaries">
		{#each model.places as place (place.slug)}
			{@const isDefault = place.slug === model.defaultPlaceSlug}
			<p
				class="strip-summary tnum"
				data-strip-summary={place.slug}
				data-announce={place.announceText}
				hidden={!isDefault}
			>
				<strong class="strip-summary-place" lang={dataLang}>
					{fill(ct.stripSummaryPrefix, { place: place.name })}
				</strong>
				{#each place.summaryItems as item (item.rowId)}
					<span class="strip-summary-chip">
						<span class={`strip-summary-dot ${item.colourClass}`} aria-hidden="true"></span>
						<span lang={dataLang}>{item.shortName}</span>
						<strong>{item.shareText}</strong>
						{#if item.hasVotes}
							<span class="strip-summary-votes">{`(${item.votesText})`}</span>
						{/if}
					</span>
				{/each}
			</p>
		{/each}
	</div>

	{#if model.foldedOmittedNote || model.postalBelowNote}
		<p class="strip-footnote" data-strip-footnote>
			{#if model.foldedOmittedNote}
				{#if model.foldedOmittedSegments}
					<TermText segments={model.foldedOmittedSegments} />
				{:else}
					{model.foldedOmittedNote}
				{/if}
			{/if}
			{#if model.foldedOmittedNote && model.postalBelowNote}
				{" "}
			{/if}
			{#if model.postalBelowNote}
				{#if model.postalBelowSegments}
					<TermText segments={model.postalBelowSegments} />
				{:else}
					{model.postalBelowNote}
				{/if}
			{/if}
		</p>
	{/if}

	{#if model.placesTableFold}
		{@const fold = model.placesTableFold}
		<details class="folded-box strip-places-fold" data-strip-places-table>
			<summary class="folded-summary">
				<span>{fold.toggleLabel}</span>
			</summary>
			<div class="strip-places-fold-body">
				<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
				<!-- biome-ignore lint/a11y/noNoninteractiveTabindex: keyboard-scrollable table region (WCAG 2.1.1) -->
				<section class="table-wrap" tabindex="0" aria-label={fold.ariaLabel}>
					<table class="data-table tnum">
						<thead>
							<tr>
								<th scope="col">{ct.stripPlacesColPlace}</th>
								{#if fold.showBasisColumn}
									<th scope="col">{ct.stripPlacesColBasis}</th>
								{/if}
								{#each fold.columns as col (col.id)}
									<th scope="col" class="col-num" title={col.fullName !== col.shortName ? col.fullName : undefined}>
										<span class="strip-table-party">
											<span class={`strip-summary-dot ${col.colourClass}`} aria-hidden="true"></span>
											<span lang={dataLang}>{col.shortName}</span>
										</span>
									</th>
								{/each}
							</tr>
						</thead>
						<tbody>
							{#if fold.yardstickRow}
								<tr class="strip-table-yardstick">
									<th scope="row">
										{#if fold.yardstickRow.nameSegments}
											<TermText segments={fold.yardstickRow.nameSegments} />
										{:else}
											{fold.yardstickRow.name}
										{/if}
									</th>
									{#if fold.showBasisColumn}
										<td>
											{#if fold.yardstickRow.basisSegments}
												<TermText segments={fold.yardstickRow.basisSegments} />
											{:else}
												{fold.yardstickRow.basisLabel}
											{/if}
										</td>
									{/if}
									{#each fold.yardstickRow.cells as cell (cell.rowId)}
										<td class="cell-num">{cell.shareText}</td>
									{/each}
								</tr>
							{/if}
							{#each fold.rows as row (row.slug)}
								<tr class:strip-table-current={row.isCurrentPlace}>
									<th scope="row" lang={dataLang}>{row.name}</th>
									{#if fold.showBasisColumn}
										<td>
											{#if row.basisSegments}
												<TermText segments={row.basisSegments} />
											{:else}
												{row.basisLabel}
											{/if}
										</td>
									{/if}
									{#each row.cells as cell (cell.rowId)}
										<td class="cell-num">{cell.shareText}</td>
									{/each}
								</tr>
							{/each}
						</tbody>
					</table>
				</section>
			</div>
		</details>
	{/if}

	<p class="sr-only" aria-live="polite" aria-atomic="true" data-strip-live></p>
</article>
