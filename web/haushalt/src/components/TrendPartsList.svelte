<script lang="ts">
// List of child parts (areas or groups) on a trend page (requirement 8):
// shows each part's newest actual result, newest planned figure, a build-time
// sparkline over at most the ten newest years with a text alternative, and a
// link to the part's own trend page. Imports no catalogue or formatter.

type ChartSlot = "1" | "2" | "3" | "4" | "5" | "6" | "7" | "8" | "other" | "unassigned" | "neutral";

export interface TrendPartSparkPoint {
	fiscalYear: number;
	role: string;
	isActual: boolean;
	x: number;
	y: number;
}

export interface TrendPartItem {
	id: string;
	label: string;
	labelLang?: string;
	printedLabel?: string;
	printedLabelLang?: string;
	href: string;
	colorSlot?: ChartSlot;
	actualLabel: string | null;
	actualYear?: number | null;
	actualAmountEur?: number | null;
	actualIsProvisional?: boolean;
	actualShort: string | null;
	actualExact: string | null;
	actualHeldBack: boolean;
	plannedLabel: string | null;
	plannedYear?: number | null;
	plannedAmountEur?: number | null;
	plannedShort: string | null;
	plannedExact: string | null;
	plannedHeldBack: boolean;
	notReportedLabel?: string;
	heldBackShortAlt: string;
	sparkPaths: readonly string[];
	sparkPoints: readonly TrendPartSparkPoint[];
	sparkAlt: string;
}

interface Props {
	idPrefix: string;
	parts: readonly TrendPartItem[];
}

const { idPrefix, parts }: Props = $props();

const SPARK_W = 96;
const SPARK_H = 28;
</script>

<ul class="trend-parts" data-trend-parts>
	{#each parts as part (part.id)}
		<li
			class={`trend-part-item arbo-surface slot-${part.colorSlot ?? "neutral"}`}
			data-trend-part={part.id}
			data-slot={part.colorSlot ?? "neutral"}
		>
			<div class="part-main">
				<span class="part-title">
					<a class="part-link" href={part.href} lang={part.labelLang}>{part.label}</a>
					{#if part.printedLabel}
						{" "}
						<span class="part-printed">(<span lang={part.printedLabelLang}>{part.printedLabel}</span>)</span>
					{/if}
				</span>
				<div class="part-figures tnum">
					{#if part.actualLabel && part.actualShort && part.actualExact}
						<span class="part-fig">
							<span class="part-fig-lbl">{part.actualLabel}:</span>{" "}
							<span class="part-fig-amt" title={part.actualExact}
								><span aria-hidden="true">{part.actualShort}</span><span class="sr-only">{part.actualExact}</span></span
							>{#if part.actualHeldBack}
								<span class="held-back-mark" data-held-back-mark
									>{" "}<span aria-hidden="true">⚠</span><span class="sr-only"> {part.heldBackShortAlt}</span></span
								>
							{/if}{#if part.plannedShort}
								<span class="part-sep" aria-hidden="true">{"\u00A0·"}</span>
							{/if}
						</span>
					{/if}
					{#if part.actualShort && part.plannedShort}
						{" "}
					{/if}
					{#if part.plannedLabel && part.plannedShort && part.plannedExact}
						<span class="part-fig">
							<span class="part-fig-lbl">{part.plannedLabel}:</span>{" "}
							<span class="part-fig-amt" title={part.plannedExact}>
								<span aria-hidden="true">{part.plannedShort}</span>
								<span class="sr-only">{part.plannedExact}</span>
							</span>
							{#if part.plannedHeldBack}
								<span class="held-back-mark" data-held-back-mark>
									{" "}
									<span aria-hidden="true">⚠</span>
									<span class="sr-only"> {part.heldBackShortAlt}</span>
								</span>
							{/if}
						</span>
					{/if}
					{#if !part.actualShort && !part.plannedShort && part.notReportedLabel}
						<span class="part-missing">{part.notReportedLabel}</span>
					{/if}
				</div>
			</div>

			{#if part.sparkPoints.length > 0}
				<svg
					class={`trend-spark slot-${part.colorSlot ?? "neutral"}`}
					viewBox={`0 0 ${SPARK_W} ${SPARK_H}`}
					role="img"
					aria-labelledby={`${idPrefix}-spark-${part.id}`}
					data-trend-spark={part.id}
				>
					<title id={`${idPrefix}-spark-${part.id}`}>{part.sparkAlt}</title>
					{#each part.sparkPaths as d, pIdx (pIdx)}
						<path class="spark-line" {d} fill="none" />
					{/each}
					{#each part.sparkPoints as pt (pt.fiscalYear)}
						<circle
							class={pt.isActual ? "spark-pt is-actual" : "spark-pt is-plan"}
							data-point-year={pt.fiscalYear}
							cx={pt.x}
							cy={pt.y}
							r="3.2"
						/>
					{/each}
				</svg>
			{/if}
		</li>
	{/each}
</ul>

<style>
.trend-parts {
	list-style: none;
	margin: 0;
	padding: 0;
	display: grid;
	gap: 0.75rem;
}

.trend-part-item {
	padding: 0.85rem 1.1rem;
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	justify-content: space-between;
	gap: 0.5rem 1.25rem;
}

.part-main {
	display: grid;
	gap: 0.2rem;
	min-width: 0;
	flex: 1 1 16rem;
}

.part-link {
	display: inline-flex;
	align-items: center;
	min-height: var(--arbo-target);
	width: fit-content;
	color: var(--blue);
	font-weight: 620;
	font-size: 1rem;
	text-decoration-line: underline;
	text-underline-offset: 0.2em;
}

.part-link:hover {
	color: var(--blue-hover);
}

.part-title {
	display: inline-flex;
	flex-wrap: wrap;
	align-items: baseline;
	gap: 0.25rem;
}

.part-printed {
	font-size: 0.9rem;
	font-weight: 450;
	color: var(--muted);
}

.part-figures {
	font-size: 0.9rem;
	color: var(--muted);
}

.part-fig-amt {
	color: var(--ink);
	font-weight: 600;
}

.part-sep,
.part-missing {
	color: var(--muted);
}

.part-missing {
	font-style: italic;
}

.held-back-mark {
	color: var(--hh-held-back);
	font-weight: 600;
}

.trend-spark {
	flex: none;
	width: 6.5rem;
	height: auto;
	overflow: visible;
}

.spark-line {
	stroke: var(--hh-color);
	stroke-width: 1.75;
	stroke-linecap: round;
	stroke-linejoin: round;
}

.spark-pt {
	stroke: var(--hh-color);
	stroke-width: 1.75;
}

.spark-pt.is-actual {
	fill: var(--hh-color);
}

.spark-pt.is-plan {
	fill: var(--surface);
}
</style>
