<script lang="ts">
// Single row of a ranked budget list (concept rule 3): colour mark matching
// its ring segment, optional small-segment cross-reference number, label
// (stretched link covering the whole row when given an address), pre-formatted
// short and exact amounts, small-print share (readable by screen readers),
// deeper-link arrow when linked, and a build-time SVG bar shown ONLY in bars
// mode (scaled to the largest value via pure CSS). Imports no catalogue and
// knows no language.
import { scaleLinear } from "d3-scale";
import type { TermTextSegment } from "../lib/terms.ts";
import Term from "./Term.svelte";

type ChartSlot = "1" | "2" | "3" | "4" | "5" | "6" | "7" | "8" | "other" | "unassigned" | "neutral";
type ShadeStep = 1 | 2 | 3 | 4 | 5;

interface Props {
	label: string;
	/** Optional disambiguated accessible name for the link (e.g. when sibling rows share a label). */
	ariaLabel?: string;
	/** Optional language tag for the label (e.g. "de" for official German names on English pages). */
	labelLang?: string;
	/** Optional official printed label shown in brackets beside an everyday kind name. */
	printedLabel?: string;
	/** Optional language tag for `printedLabel`. */
	printedLabelLang?: string;
	/** Pre-formatted short euro amount shown visually, e.g. "10,0 Mio. €" or "€10.0 million". */
	amountShort: string;
	/** Pre-formatted exact euro amount for screen readers and tooltip. */
	amountExact: string;
	/** Pre-formatted share text, e.g. "50 %" or "50%". */
	shareLabel: string;
	/** Numeric fraction of the whole in [0, 1]. */
	share: number;
	/** Largest share among reported rows in the list, used to scale the bar-mode SVG bar. */
	maxShare?: number;
	/** Optional target URL; when present the label renders as a stretched link over the whole row. */
	href?: string;
	/** Optional chart colour slot ("1".."8", "other", "unassigned", or "neutral") matching a ring segment. */
	colorSlot?: ChartSlot;
	/** Optional shade step (1..5) for children of an area or neutral department entries. */
	colorShade?: ShadeStep;
	/** True when a top-level area with its own colour is folded into the grey "Übrige" ring segment. */
	foldedInOther?: boolean;
	/** Optional visual number linking demoted ring segments to their list rows (M7 / S2). */
	segmentNumber?: number;
	/** Optional visual number shown only below 960 px where narrow ring uses outside number keys (< 5.6 %). */
	narrowSegmentNumber?: number;
	/** Optional print-only list number pairing truncated desktop ring labels to their list rows (Review 4 L5). */
	printSegmentNumber?: number;
	/** Optional secondary note below the row (e.g. share of the whole budget). */
	subLabel?: string;
	/** Optional annotated segments for `subLabel` (e.g. first provisional result term popover, Review 4 L1). */
	subLabelSegments?: readonly TermTextSegment[];
	/** Optional ring-only note below the row (e.g. "grouped under Other in the chart"), hidden in bars mode. */
	ringSubLabel?: string;
	/** Optional language tag for `subLabel`. */
	subLabelLang?: string;
	/** Optional cash-effect / internal-charge note shown on its own line below `subLabel`. */
	note?: string;
	/** Whether the node has a reported result-plan figure; when false, no bar is drawn. */
	reported?: boolean;
}

const {
	label,
	ariaLabel,
	labelLang,
	printedLabel,
	printedLabelLang,
	amountShort,
	amountExact,
	shareLabel,
	share,
	maxShare,
	href,
	colorSlot,
	colorShade,
	foldedInOther = false,
	segmentNumber,
	narrowSegmentNumber,
	printSegmentNumber,
	subLabel,
	subLabelSegments,
	ringSubLabel,
	subLabelLang,
	note,
	reported = true,
}: Props = $props();

const INLINE_SEP_GLUE = "\u00A0·";
const glueInlineMiddots = (text: string) => text.replace(/[ \t\r\n]+·[ \t\r\n]+/g, "\u00A0· ");
const appendSepToSegments = (segments: readonly TermTextSegment[]): TermTextSegment[] => {
	if (segments.length === 0) return [];
	const last = segments[segments.length - 1];
	const nextLast: TermTextSegment =
		last.kind === "term"
			? { kind: "term", term: { ...last.term, trailingPunct: `${last.term.trailingPunct ?? ""}${INLINE_SEP_GLUE}` } }
			: { kind: "text", value: `${last.value}${INLINE_SEP_GLUE}` };
	return [...segments.slice(0, -1), nextLast];
};

const widthScale = scaleLinear().domain([0, 1]).range([0, 100]).clamp(true);
const barWidth = $derived(Math.round(widthScale(share) * 100) / 100);
const barMaxWidth = $derived(
	maxShare !== undefined && maxShare > 0 ? Math.round(widthScale(share / maxShare) * 100) / 100 : barWidth,
);
const colourClasses = $derived(
	`${colorSlot ? `slot-${colorSlot}` : "slot-neutral"}${colorShade ? ` shade-${colorShade}` : ""}`,
);
const isUnassignedPattern = $derived(colorSlot === "unassigned" && !colorShade);
const isOtherPattern = $derived(colorSlot === "other" && !colorShade);
</script>

<div
	class={`bar-row ${colourClasses}${href ? " has-link" : ""}${reported ? "" : " is-unreported"}`}
	data-bar-row
	data-slot={colorSlot}
	data-shade={colorShade}
>
	<div class="bar-label">
		{#if colorSlot}
			{#if foldedInOther}
				<span class="folded-swatch" data-folded-swatch aria-hidden="true">
					<span class={`bar-mark ${colourClasses}`}></span>
					<span class="folded-other-ring"></span>
				</span>
			{:else}
				<span class={`bar-mark ${colourClasses}`} aria-hidden="true"></span>
			{/if}
		{/if}
		{#if segmentNumber !== undefined}
			<span class="bar-num tnum" data-bar-num aria-hidden="true">{segmentNumber}</span>
		{:else if narrowSegmentNumber !== undefined && printSegmentNumber !== undefined}
			<span class="bar-num bar-num-narrow-and-print tnum" data-bar-num data-bar-num-print aria-hidden="true"
				>{narrowSegmentNumber}</span
			>
		{:else if narrowSegmentNumber !== undefined}
			<span class="bar-num bar-num-narrow-only tnum" data-bar-num aria-hidden="true">{narrowSegmentNumber}</span>
		{:else if printSegmentNumber !== undefined}
			<span class="bar-num bar-num-print-only tnum" data-bar-num-print aria-hidden="true">{printSegmentNumber}</span>
		{/if}
		<span class="bar-title">
			{#if href}
				<a class="bar-link" {href} lang={labelLang} aria-label={ariaLabel}>{label}</a>
			{:else}
				<span class="bar-name" lang={labelLang}>{label}</span>
			{/if}
			{#if printedLabel}
				{" "}
				<span class="bar-printed">(<span lang={printedLabelLang}>{printedLabel}</span>)</span>
			{/if}
		</span>
	</div>
	<div class="bar-values tnum">
		<span class="bar-values-nums">
			{#if reported}
				<span class="bar-amount" title={amountExact}>
					<span aria-hidden="true">{amountShort}</span>
					<span class="sr-only">{amountExact}</span>
				</span>
				<span class="bar-share">{shareLabel}</span>
			{:else}
				<span class="bar-amount bar-amount-missing">{amountShort}</span>
			{/if}
		</span>
		{#if href}
			<span class="bar-arrow" aria-hidden="true">›</span>
		{/if}
	</div>
	{#if reported}
		<div class="bar-track-wrap">
			<svg class="bar-svg" viewBox="0 0 100 10" preserveAspectRatio="none" aria-hidden="true" focusable="false">
				<rect class="bar-track" x="0" y="0" width="100" height="10" />
				{#if barMaxWidth > 0}
					<rect
						class={`bar-fill bar-fill-scaled ${colourClasses}`}
						x="0"
						y="0"
						width={barMaxWidth}
						height="10"
						data-unassigned-pattern={isUnassignedPattern ? "" : undefined}
						data-other-pattern={isOtherPattern ? "" : undefined}
					/>
				{/if}
			</svg>
			{#if isUnassignedPattern && barMaxWidth > 0}
				<span
					class={`bar-dots bar-fill-scaled ${colourClasses}`}
					style={`width: ${barMaxWidth}%`}
					aria-hidden="true"
				></span>
			{:else if isOtherPattern && barMaxWidth > 0}
				<span
					class={`bar-stripes bar-fill-scaled ${colourClasses}`}
					style={`width: ${barMaxWidth}%`}
					aria-hidden="true"
				></span>
			{/if}
		</div>
	{/if}
	{#if subLabel || subLabelSegments || ringSubLabel}
		<p class={`bar-sub tnum${subLabel || subLabelSegments ? "" : " bar-sub-ring-only"}`} lang={subLabelLang}>
			{#if subLabelSegments}
				{#each ringSubLabel ? appendSepToSegments(subLabelSegments) : subLabelSegments as seg, idx (idx)}
					{#if seg.kind === "term"}
						<Term data={seg.term} />
					{:else}
						{glueInlineMiddots(seg.value)}
					{/if}
				{/each}
			{:else if subLabel}
				{glueInlineMiddots(subLabel)}{#if ringSubLabel}
					<span class="bar-sub-ring inline-sep" data-ring-only aria-hidden="true">{INLINE_SEP_GLUE}</span>
				{/if}
			{/if}{#if ringSubLabel}
				<span class="bar-sub-ring" data-ring-only
					>{#if subLabel || subLabelSegments}
						{" "}
					{/if}{ringSubLabel}</span
				>
			{/if}
		</p>
	{/if}
	{#if note}
		<p class="bar-note" data-cash-effect-note>{note}</p>
	{/if}
</div>

<style>
.bar-row {
	position: relative;
	display: grid;
	grid-template-columns: minmax(0, 1fr) auto;
	grid-template-areas:
		"label values"
		"sub sub"
		"note note";
	align-items: center;
	gap: 0.28rem 0.85rem;
	padding-block: 0.65rem;
	padding-inline: 0.45rem;
	border-bottom: 1px solid var(--arbo-hairline);
}

.bar-row.has-link:hover {
	background: var(--surface-2);
}

.bar-row.has-link:has(.bar-link:focus-visible) {
	outline: var(--arbo-focus-width) solid var(--focus);
	outline-offset: -2px;
	border-radius: var(--radius);
}

.bar-label {
	grid-area: label;
	min-width: 0;
	display: flex;
	align-items: center;
	gap: 0.55rem;
}

.bar-title {
	min-width: 0;
	overflow-wrap: break-word;
}

.bar-mark {
	flex: none;
	width: 0.85rem;
	height: 0.85rem;
	border-radius: 3px;
	background: var(--hh-color);
}

.folded-swatch {
	flex: none;
	display: inline-flex;
	align-items: center;
	gap: 0.22rem;
}

.folded-other-ring {
	flex: none;
	width: 0.72rem;
	height: 0.72rem;
	border-radius: 999px;
	border: 2.5px solid var(--hh-other-stripe);
	background: transparent;
}

.bar-num {
	flex: none;
	display: inline-flex;
	align-items: center;
	justify-content: center;
	min-width: 1.35rem;
	height: 1.35rem;
	padding-inline: 0.25rem;
	border-radius: 999px;
	border: 1px solid var(--arbo-border-strong);
	background: var(--surface);
	color: var(--ink);
	font-size: 0.78rem;
	font-weight: 650;
	line-height: 1;
}

.bar-link {
	display: inline-flex;
	align-items: center;
	min-height: var(--arbo-target);
	color: var(--blue);
	font-weight: 560;
	text-decoration: underline;
	text-underline-offset: 0.2em;
	overflow-wrap: break-word;
}

/* Stretched click target over the full row while keeping one tab stop per row. */
.bar-link::after {
	content: "";
	position: absolute;
	inset: 0;
}

.bar-link:hover {
	color: var(--blue-hover);
}

.bar-name {
	color: var(--ink);
	font-weight: 560;
	overflow-wrap: break-word;
}

.bar-printed {
	color: var(--muted);
	font-weight: 420;
	font-size: 0.9rem;
}

.bar-values {
	grid-area: values;
	display: inline-flex;
	align-items: center;
	gap: 0.55rem;
	justify-self: end;
}

.bar-values-nums {
	display: inline-flex;
	align-items: baseline;
	gap: 0.55rem;
	white-space: nowrap;
}

.bar-amount {
	color: var(--ink);
	font-size: 1rem;
	font-weight: 620;
}

.bar-amount-missing {
	color: var(--muted);
	font-weight: 500;
	font-style: italic;
}

.bar-share {
	color: var(--muted);
	font-size: 0.84rem;
	font-weight: 500;
	min-width: 2.8rem;
	text-align: right;
}

.bar-arrow {
	flex: none;
	color: var(--blue);
	font-size: 1.3rem;
	font-weight: 500;
	line-height: 1;
}

@media (max-width: 34rem) {
	.bar-row {
		gap: 0.22rem 0.55rem;
		padding-block: 0.55rem;
	}

	.bar-values-nums {
		flex-direction: column;
		align-items: flex-end;
		gap: 0.05rem;
		white-space: nowrap;
	}

	.bar-amount {
		font-size: 0.96rem;
		line-height: 1.2;
	}

	.bar-share {
		font-size: 0.8rem;
		line-height: 1.2;
		min-width: 0;
	}
}

/* Bars are hidden in ring form (hh-ui-ring Req 2); LevelExplorer reveals them in bars mode. */
.bar-track-wrap {
	display: none;
	position: relative;
	grid-area: track;
	width: 100%;
	height: 1.25rem;
	border-radius: var(--radius);
	overflow: hidden;
	background: var(--surface);
	border: 1px solid var(--arbo-cat-slate);
}

.bar-svg {
	display: block;
	width: 100%;
	height: 100%;
}

.bar-track {
	fill: var(--surface);
}

.bar-fill {
	fill: var(--hh-color);
}

.bar-fill[data-unassigned-pattern] {
	fill: var(--surface);
}

.bar-fill[data-other-pattern] {
	fill: var(--hh-other);
}

.bar-dots {
	position: absolute;
	inset-block: 0;
	left: 0;
	background-color: var(--surface);
	background-image: radial-gradient(var(--hh-color) 1.35px, transparent 1.35px);
	background-size: 4.5px 4.5px;
	box-shadow: inset 0 0 0 1.5px var(--hh-color);
	pointer-events: none;
}

.bar-stripes {
	position: absolute;
	inset-block: 0;
	left: 0;
	background-color: var(--hh-other);
	background-image: repeating-linear-gradient(-45deg, var(--hh-other-stripe) 0 2px, transparent 2px 5px);
	box-shadow: inset 0 0 0 1px var(--hh-other-stripe);
	pointer-events: none;
}

.bar-sub {
	grid-area: sub;
	margin: 0;
	font-size: 0.84rem;
	color: var(--muted);
}

.bar-sub :global(.term-trigger) {
	position: relative;
	z-index: 2;
}

.bar-num-narrow-only,
.bar-num-narrow-and-print {
	display: none;
}

@media screen and (max-width: 959px) {
	.bar-num-narrow-only,
	.bar-num-narrow-and-print {
		display: inline-flex;
	}
}

@media screen {
	.bar-num-print-only {
		display: none;
	}
}

@media print {
	.bar-num-print-only,
	.bar-num-narrow-and-print {
		display: inline-flex;
	}
}

.bar-note {
	grid-area: note;
	margin: 0;
	font-size: 0.84rem;
	font-weight: 540;
	color: var(--ink);
}
</style>
