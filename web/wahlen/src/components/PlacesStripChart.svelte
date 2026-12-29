<script lang="ts">
// "So verschieden haben die Orte gewählt" (Concept 3.5, 3.8, 3.9):
// One HTML block per party with lowest & highest place in text, "Dein Ort"
// selector (without storage), countable beeswarm dot strip SVG with black
// municipality tick and hollow reference-area triangle(s), shared scale axis,
// and optional folded PlacesTable inside the same card.

import { copy } from "../copy/index.ts";
import type { ReferenceMarkShape } from "../lib/party-rows-layout.ts";
import { computePlacesStripLayout, type LayoutStripRow, type PlacesStripLayout } from "../lib/places-strip-layout.ts";
import type { PlacesStripModel } from "../lib/places-strip-models.ts";
import type { TermTextSegment } from "../lib/terms.ts";
import type { PlacesTableModel } from "../lib/view-models.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import CountingBasis from "./CountingBasis.svelte";
import PlacesTable from "./PlacesTable.svelte";
import SentenceText from "./SentenceText.svelte";
import TermText from "./TermText.svelte";

export interface StripEmbeddedTableProps {
	readonly model: PlacesTableModel;
	readonly heading: string;
	readonly colPlace: string;
	readonly yardstickBadge: string;
	readonly refBadge: string;
	readonly districtsToggleTemplate: string;
	readonly districtsToggleAriaTemplate: string;
	readonly phonePartyLegend: string;
	readonly csvLabel: string;
	readonly csvMeta: string;
	readonly csvIncludesFoldedSegments?: readonly TermTextSegment[];
	readonly missingYardstickSegments?: readonly TermTextSegment[];
}

interface Props {
	model: PlacesStripModel;
	locale: Locale;
	tableProps?: StripEmbeddedTableProps;
	dataLang?: string;
}

const { model, locale, tableProps, dataLang }: Props = $props();
const ct = $derived(copy[locale].charts);
const fr = $derived(copy[locale].findings.rows);
const selectId = $derived(`${model.idPrefix}-select`);

const wideLayout = $derived(
	computePlacesStripLayout(model.rows, {
		width: 900,
		defaultPlaceSlug: model.defaultPlaceSlug,
	}),
);
const narrowLayout = $derived(
	computePlacesStripLayout(model.rows, {
		width: 320,
		defaultPlaceSlug: model.defaultPlaceSlug,
	}),
);
const wideRowById = $derived(new Map(wideLayout.rows.map((r) => [r.id, r])));
const narrowRowById = $derived(new Map(narrowLayout.rows.map((r) => [r.id, r])));
</script>

{#snippet renderLegendShape(shape: ReferenceMarkShape)}
	{#if shape === "triangle"}
		<svg class="st-key-ref-svg" viewBox="0 0 12 9" width="12" height="9" aria-hidden="true" focusable="false">
			<polygon class="st-ref-shape" points="1,1 11,1 6,8" />
		</svg>
	{:else}
		<svg class="st-key-ref-svg" viewBox="0 0 12 10" width="12" height="10" aria-hidden="true" focusable="false">
			<polygon class="st-ref-shape" points="6,1 11,5 6,9 1,5" />
		</svg>
	{/if}
{/snippet}

{#snippet renderPartyStripSvg(
	stripLayout: PlacesStripLayout,
	geom: LayoutStripRow,
	variant: "wide" | "narrow",
	descText: string,
	descId: string,
)}
	<!-- biome-ignore lint/a11y/useSemanticElements: interactive SVG dot strip cannot be replaced by <fieldset> -->
	<svg
		class={`strip-svg strip-svg-${variant}`}
		viewBox={`0 0 ${stripLayout.width} ${geom.height}`}
		role="group"
		aria-label={`${geom.shortName}`}
		aria-describedby={descId}
	>
		<desc id={descId}>{descText}</desc>
		<rect class="strip-tap-area" x="0" y="0" width={stripLayout.width} height={geom.height} aria-hidden="true" />

		<g class="strip-grid" aria-hidden="true">
			{#each stripLayout.ticks as tick (tick.value)}
				<line
					class="strip-grid-line"
					class:strip-grid-zero={tick.value === 0}
					x1={tick.x}
					x2={tick.x}
					y1="0"
					y2={geom.height}
				/>
			{/each}
			<line
				class="strip-baseline"
				x1={stripLayout.plotLeft}
				x2={stripLayout.plotRight}
				y1={geom.centerY}
				y2={geom.centerY}
			/>
		</g>

		<g class={`strip-row ${geom.colourClass}`} data-strip-row={geom.id}>
			{#if geom.municipalityX !== null}
				<line
					class="strip-muni-halo"
					x1={geom.municipalityX}
					x2={geom.municipalityX}
					y1={geom.strokeTop}
					y2={geom.strokeBottom}
					aria-hidden="true"
				/>
				<line
					class="strip-muni-stroke"
					data-strip-muni-mark
					x1={geom.municipalityX}
					x2={geom.municipalityX}
					y1={geom.strokeTop}
					y2={geom.strokeBottom}
					aria-hidden="true"
				/>
			{/if}

			{#each geom.referenceMarks as mark (mark.areaKey)}
				<polygon
					class="strip-ref-mark"
					data-strip-ref-mark={mark.areaKey}
					data-ref-shape={mark.shape}
					points={mark.points}
					aria-hidden="true"
				/>
			{/each}

			{#each geom.dots as dot (dot.placeSlug)}
				<circle class="strip-dot" cx={dot.cx} cy={dot.cy} r={stripLayout.dotR}>
					<title>{`${dot.placeName}: ${dot.shareText}`}</title>
				</circle>
			{/each}

			{#each geom.dots as dot (dot.placeSlug)}
				{@const isDefault = dot.placeSlug === model.defaultPlaceSlug}
				<g
					class="strip-place-overlay"
					class:is-selected={isDefault}
					data-strip-overlay={dot.placeSlug}
					aria-hidden="true"
				>
					<circle class="strip-dot-ring" cx={dot.cx} cy={dot.cy} r={stripLayout.selectedR} />
				</g>
			{/each}

			<g class="strip-hit-layer" data-strip-hit-layer>
				{#each geom.dots as dot (dot.placeSlug)}
					{@const isDefault = dot.placeSlug === model.defaultPlaceSlug}
					<!-- biome-ignore lint/a11y/useSemanticElements: SVG dot hit target inside <svg> cannot be an HTML <button> -->
					<g
						class="strip-dot-hit"
						role="button"
						tabindex={dot.isInitialTabStop ? 0 : -1}
						aria-pressed={isDefault ? "true" : "false"}
						aria-label={dot.ariaLabel}
						data-strip-dot={dot.placeSlug}
						data-strip-row={geom.id}
					>
						<circle class="strip-hit-focus" cx={dot.cx} cy={dot.cy} r={stripLayout.focusR} aria-hidden="true" />
						<title>{dot.ariaLabel}</title>
					</g>
				{/each}
			</g>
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
		<h2 class="display-md">{model.heading}</h2>
		{#if model.sentence}
			<p class="wa-finding strip-finding" data-places-finding>
				<SentenceText sentence={model.sentence} />
			</p>
		{/if}
		<CountingBasis model={model.countingBasis} />
	</div>

	<div class="strip-toolbar" data-chart-control>
		<label class="strip-select-label" for={selectId}>{fr.stripSelectLabel}</label>
		<select id={selectId} class="strip-select" data-strip-select>
			<option value="" selected={model.defaultPlaceSlug === ""}>{fr.stripSelectNone}</option>
			{#each model.places as place (place.slug)}
				<option value={place.slug} selected={place.slug === model.defaultPlaceSlug} lang={dataLang}>
					{place.name}
				</option>
			{/each}
		</select>
	</div>

	<p class="strip-legend" data-strip-legend>
		<span class="strip-legend-item">
			<span class="strip-legend-dot" aria-hidden="true"></span>
			<span>{ct.stripLegendDot}</span>
		</span>
		{#if model.hasMunicipalityStroke && model.municipalityLegendLabel}
			<span class="strip-legend-item">
				<span class="strip-legend-stroke" aria-hidden="true"></span>
				<span>{model.municipalityLegendLabel}</span>
			</span>
		{/if}
		{#each model.referenceAreas as area (area.areaKey)}
			<span class="strip-legend-item" data-strip-legend-ref={area.areaKey}>
				{@render renderLegendShape(area.shape)}
				<span>{fill(fr.legendReference, { area: area.name })}</span>
			</span>
		{/each}
		{#if model.hasMunicipalityStroke || model.referenceAreas.length > 0}
			<span class="strip-legend-item">{fr.legendSameBasis}</span>
		{/if}
	</p>

	<div class="strip-rows-list" data-strip-chart>
		{#each model.rows as row (row.id)}
			{@const wideGeom = wideRowById.get(row.id)}
			{@const narrowGeom = narrowRowById.get(row.id)}
			{@const descText = `${row.shortName}: ${row.dots.map((d) => `${d.placeName} ${d.shareText}`).join(", ")}`}
			{#if wideGeom && narrowGeom}
				<div class={`st-row ${row.colourClass}`} data-strip-party-row={row.id}>
					<div class="st-hd">
						<span class="st-name-wrap">
							<span class={`st-swatch ${row.colourClass}`} aria-hidden="true"></span>
							<span class="st-name" lang={dataLang} title={row.fullName !== row.shortName ? row.fullName : undefined}>
								{row.shortName}
							</span>
						</span>
						{#if row.headerRightText}
							<span class="st-ref-summary tnum">{row.headerRightText}</span>
						{/if}
					</div>

					<div class="st-svg-wrap">
						{@render renderPartyStripSvg(wideLayout, wideGeom, "wide", descText, `${model.idPrefix}-${row.id}-w-desc`)}
						{@render renderPartyStripSvg(
							narrowLayout,
							narrowGeom,
							"narrow",
							descText,
							`${model.idPrefix}-${row.id}-n-desc`,
						)}
					</div>

					{#if row.lowestText || row.highestText}
						<div class="st-ends tnum" data-strip-ends>
							<span>{row.lowestText ?? ""}</span>
							<span>{row.highestText ?? ""}</span>
						</div>
					{/if}

					<div class="st-pick-values tnum">
						{#each row.dots as dot (dot.placeSlug)}
							{@const isDefault = dot.placeSlug === model.defaultPlaceSlug}
							<span class="st-pick-item" data-strip-row-val={dot.placeSlug} hidden={!isDefault}>
								<strong lang={dataLang}>{`${dot.placeName}: ${dot.shareText}`}</strong>
								{#if dot.hasVotes}
									<span>{` (${dot.votesText})`}</span>
								{/if}
							</span>
						{/each}
					</div>
				</div>
			{/if}
		{/each}

		<div class="st-scale tnum" aria-hidden="true">
			{#each wideLayout.ticks as tick (tick.value)}
				<span style={`left:${tick.xPct}%`}>{tick.label}</span>
			{/each}
		</div>
	</div>

	<div class="sr-only" aria-hidden="true">
		{#each model.places as place (place.slug)}
			<span data-strip-summary={place.slug} data-announce={place.announceText} hidden></span>
		{/each}
	</div>

	{#if model.foldedOmittedNote}
		<p class="strip-footnote" data-strip-footnote>
			{#if model.foldedOmittedSegments}
				<TermText segments={model.foldedOmittedSegments} />
			{:else}
				{model.foldedOmittedNote}
			{/if}
		</p>
	{/if}

	{#if tableProps}
		<details class="wa-fold strip-table-fold" data-places-table-fold>
			<summary class="wa-fold-summary">
				<span>{model.tableFoldLabel}</span>
			</summary>
			<div class="wa-fold-body strip-table-fold-body">
				<PlacesTable
					model={tableProps.model}
					heading={tableProps.heading}
					colPlace={tableProps.colPlace}
					yardstickBadge={tableProps.yardstickBadge}
					refBadge={tableProps.refBadge}
					districtsToggleTemplate={tableProps.districtsToggleTemplate}
					districtsToggleAriaTemplate={tableProps.districtsToggleAriaTemplate}
					phonePartyLegend={tableProps.phonePartyLegend}
					csvLabel={tableProps.csvLabel}
					csvMeta={tableProps.csvMeta}
					missingYardstickSegments={tableProps.missingYardstickSegments}
					embedded={true}
					{dataLang}
				/>
				{#if tableProps.csvIncludesFoldedSegments}
					<p class="strip-footnote" data-csv-folded-note>
						<TermText segments={tableProps.csvIncludesFoldedSegments} />
					</p>
				{/if}
			</div>
		</details>
	{/if}

	<p class="sr-only" aria-live="polite" aria-atomic="true" data-strip-live></p>
</article>
