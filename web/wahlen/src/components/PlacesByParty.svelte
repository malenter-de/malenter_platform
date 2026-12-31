<script lang="ts">
// "So haben die Orte gewählt" (P4):
// Native radio group choosing a party, showing municipality, larger reference
// area(s) on the same counting basis, and all comparable places ranked from
// strongest down with wrapped linked names and pure CSS bars. Works without
// JavaScript via CSS :has(:checked); full PlacesTable stays folded inside.

import { copy } from "../copy/index.ts";
import { buildPlacesByPartyStateCss } from "../lib/places-by-party-layout.ts";
import type { PlacesByPartyModel } from "../lib/places-by-party-models.ts";
import type { TermTextSegment } from "../lib/terms.ts";
import type { PlacesTableModel } from "../lib/view-models.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import CountingBasis from "./CountingBasis.svelte";
import PlacesTable from "./PlacesTable.svelte";
import SentenceText from "./SentenceText.svelte";
import TermText from "./TermText.svelte";

export interface PlacesByPartyEmbeddedTableProps {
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
	model: PlacesByPartyModel;
	locale: Locale;
	tableProps?: PlacesByPartyEmbeddedTableProps;
	showBasis?: boolean;
	dataLang?: string;
}

const { model, locale, tableProps, showBasis = true, dataLang }: Props = $props();
const ct = $derived(copy[locale].charts);
const fr = $derived(copy[locale].findings.rows);
const layoutById = $derived(new Map(model.layout.panels.map((p) => [p.id, p])));
const stateCss = $derived(buildPlacesByPartyStateCss(model.panels.length));
const scaleCaption = $derived(fill(fr.cmpCapScale, { max: String(model.barScaleMax) }));
const radioName = $derived(`${model.idPrefix}-party`);
</script>

<article class="pbp-card arbo-surface" id="orte" data-places-by-party data-bar-scale-max={model.barScaleMax}>
	<div class="pbp-head">
		<h2 class="display-md">{model.heading}</h2>
		{#if showBasis}
			<CountingBasis model={model.countingBasis} />
		{/if}
		{#if model.sentence}
			<p class="wa-finding pbp-finding" data-places-finding data-finding-key={model.sentence.findingKey}>
				<SentenceText sentence={model.sentence} />
			</p>
		{/if}
	</div>

	{#if model.rankingBasisNote}
		<p class="pbp-note" data-pbp-ranking-basis>
			{#if model.rankingBasisNoteSegments}
				<TermText segments={model.rankingBasisNoteSegments} />
			{:else}
				{model.rankingBasisNote}
			{/if}
		</p>
	{/if}

	{#if model.comparisonReason}
		<p class="pbp-note" data-pbp-comparison-reason>
			{#if model.comparisonReasonSegments}
				<TermText segments={model.comparisonReasonSegments} />
			{:else}
				{model.comparisonReason}
			{/if}
		</p>
	{/if}

	{#if model.panels.length > 0}
		<div class="pbp-root" data-pbp-root>
			{#if stateCss}
				<svelte:element this={"style"}>{stateCss}</svelte:element>
			{/if}

			{#if model.panels.length > 1}
				<fieldset class="pbp-chips" data-pbp-party-group>
					<legend class="pbp-legend">{model.radioLegend}</legend>
					<div class="pbp-radios">
						{#each model.panels as panel, pIdx (panel.id)}
							<label class="pbp-opt">
								<input
									class="pbp-radio sr-only"
									type="radio"
									name={radioName}
									checked={pIdx === 0}
									autocomplete="off"
									data-pbp-radio={pIdx}
									data-pbp-party-key={panel.hashKey}
									data-pbp-announce={panel.announceText}
								>
								<span class="pbp-pill" title={panel.fullName !== panel.shortName ? panel.fullName : undefined}>
									<span class={`pbp-swatch ${panel.colourClass}`} aria-hidden="true"></span>
									<span class="pbp-pill-name" lang={dataLang}>{panel.shortName}</span>
								</span>
							</label>
						{/each}
					</div>
				</fieldset>
			{/if}

			{#each model.panels as panel, pIdx (panel.id)}
				{@const geom = layoutById.get(panel.id)}
				{@const panelTitleId = `${model.idPrefix}-${panel.id}-title`}
				{#if geom}
					<div class="pbp-panel" data-pbp-panel={pIdx} data-pbp-party-key={panel.hashKey}>
						<h3
							class={model.panels.length > 1 ? "pbp-panel-title pbp-panel-title-print" : "pbp-panel-title"}
							id={panelTitleId}
							data-pbp-panel-title
						>
							<span class={`pbp-swatch ${panel.colourClass}`} aria-hidden="true"></span>
							<span lang={dataLang} title={panel.fullName !== panel.shortName ? panel.fullName : undefined}>
								{panel.shortName}
							</span>
						</h3>
						<ol class={`pbp-list ${panel.colourClass}`} aria-labelledby={panelTitleId} data-pbp-list>
							{#if panel.municipality && geom.municipalityBarPct !== null}
								<li class="pbp-row pbp-row-muni" data-pbp-muni-row>
									<span class="pbp-name" lang={dataLang}>{panel.municipality.label}</span>
									<span class="pbp-share tnum">
										{panel.municipality.shareText}
										{#if panel.municipality.votesText}
											<span class="sr-only">{` (${panel.municipality.votesText})`}</span>
										{/if}
									</span>
									<span class="pbp-bar" aria-hidden="true">
										<i class="pbp-fill pbp-fill-muni" style={`width: ${geom.municipalityBarPct}%`}></i>
									</span>
								</li>
							{/if}

							{#each panel.references as ref, rIdx (ref.areaKey)}
								<li class="pbp-row pbp-row-ref" data-pbp-ref-row={ref.areaKey}>
									<span class="pbp-name">{ref.label}</span>
									<span class="pbp-share tnum">
										{ref.shareText}
										{#if ref.votesText}
											<span class="sr-only">{` (${ref.votesText})`}</span>
										{/if}
									</span>
									<span class="pbp-bar" aria-hidden="true">
										<i class="pbp-fill pbp-fill-ref" style={`width: ${geom.referenceBarPcts[rIdx] ?? 0}%`}></i>
									</span>
								</li>
							{/each}

							{#each panel.places as place, plIdx (place.slug)}
								<li class="pbp-row pbp-row-place" data-pbp-place-row={place.slug}>
									{#if place.href}
										<a class="pbp-name pbp-place-link" href={place.href} lang={dataLang} data-keep-party>
											{place.name}
										</a>
									{:else}
										<span class="pbp-name" lang={dataLang}>{place.name}</span>
									{/if}
									<span class="pbp-share tnum">
										{place.shareText}
										{#if place.votesText}
											<span class="sr-only">{` (${place.votesText})`}</span>
										{/if}
									</span>
									<span class="pbp-bar" aria-hidden="true">
										<i class="pbp-fill pbp-fill-party" style={`width: ${geom.placeBarPcts[plIdx] ?? 0}%`}></i>
										{#if geom.municipalityTickPct !== null}
											<i class="pbp-tick" data-pbp-muni-tick style={`left: ${geom.municipalityTickPct}%`}></i>
										{/if}
									</span>
								</li>
							{/each}
						</ol>

						{#if panel.municipalityReason}
							<p class="pbp-note" data-pbp-muni-reason>
								{#if panel.municipalityReasonSegments}
									<TermText segments={panel.municipalityReasonSegments} />
								{:else}
									{panel.municipalityReason}
								{/if}
							</p>
						{/if}

						{#if panel.referencesReason}
							<p class="pbp-note" data-pbp-ref-reason>
								{#if panel.referencesReasonSegments}
									<TermText segments={panel.referencesReasonSegments} />
								{:else}
									{panel.referencesReason}
								{/if}
							</p>
						{/if}

						{#each panel.allianceNotes as note, nIdx (`${panel.id}-an-${nIdx}`)}
							<p class="pbp-note" data-basis-alliance-note>
								{#if note.segments}
									<TermText segments={note.segments} />
								{:else}
									{note.text}
								{/if}
							</p>
						{/each}

						{#if panel.missingPlaces.length > 0}
							<div class="pbp-missing" data-pbp-missing-places>
								<p class="pbp-missing-head">{ct.placesMissingHeading}</p>
								<ul class="pbp-missing-list">
									{#each panel.missingPlaces as mp (mp.slug)}
										<li data-pbp-missing-place={mp.slug}>
											{#if mp.href}
												<a class="pbp-place-link" href={mp.href} lang={dataLang}>{mp.name}</a>
											{:else}
												<strong lang={dataLang}>{mp.name}</strong>
											{/if}:{" "}
											{#if mp.reasonSegments}
												<TermText segments={mp.reasonSegments} />
											{:else}
												{mp.reason}
											{/if}
										</li>
									{/each}
								</ul>
							</div>
						{/if}
					</div>
				{/if}
			{/each}

			<p class="pbp-cap" data-pbp-caption>
				{#if model.municipalityTickCaption}
					<span class="pbp-cap-tick" aria-hidden="true"></span>
					<span>{model.municipalityTickCaption}</span>{" "}
				{/if}
				<span>{scaleCaption}</span>
			</p>
		</div>
	{/if}

	{#if model.foldedOmittedNote}
		<p class="pbp-note" data-pbp-footnote>
			{#if model.foldedOmittedSegments}
				<TermText segments={model.foldedOmittedSegments} />
			{:else}
				{model.foldedOmittedNote}
			{/if}
		</p>
	{/if}

	{#if tableProps}
		{#if model.keepTableOpen}
			<div class="pbp-table-direct" data-places-table-direct>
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
					<p class="pbp-note" data-csv-folded-note>
						<TermText segments={tableProps.csvIncludesFoldedSegments} />
					</p>
				{/if}
			</div>
		{:else}
			<details class="wa-fold pbp-table-fold" data-places-table-fold>
				<summary class="wa-fold-summary">
					<span>{model.tableFoldLabel}</span>
				</summary>
				<div class="wa-fold-body pbp-table-fold-body">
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
						<p class="pbp-note" data-csv-folded-note>
							<TermText segments={tableProps.csvIncludesFoldedSegments} />
						</p>
					{/if}
				</div>
			</details>
		{/if}
	{/if}

	<p class="sr-only" aria-live="polite" aria-atomic="true" data-pbp-live></p>
</article>
