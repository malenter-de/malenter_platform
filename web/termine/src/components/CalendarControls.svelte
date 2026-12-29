<script lang="ts">
import { copy } from "../copy/index.ts";
import type { TimeFilter, ViewMode } from "../lib/calendar-logic.ts";
import type { HitCountParts } from "../lib/regular-events.ts";
import type { Locale } from "../shared/locales.ts";

interface SlugOption {
	readonly slug: string;
	readonly label: string;
}

interface SourceOption {
	readonly id: string;
	readonly name: string;
}

interface Props {
	locale: Locale;
	query: string;
	ansicht: ViewMode;
	zeit: TimeFilter;
	ort: string;
	art: string;
	quelle: string;
	thema: readonly string[];
	villageOptions: readonly SlugOption[];
	categoryOptions: readonly SlugOption[];
	sourceOptions: readonly SourceOption[];
	tagOptions: readonly SlugOption[];
	filterDetailsOpen: boolean;
	filterSummaryText: string;
	isWideScreen: boolean;
	hitCount: HitCountParts;
	hasActiveFilter: boolean;
	hasRegularEvents?: boolean;
	showRegularIndividually?: boolean;
	onQueryInput: (next: string) => void;
	onViewMode: (next: ViewMode) => void;
	onTimeFilter: (next: TimeFilter) => void;
	onVillageChange: (next: string) => void;
	onCategoryChange: (next: string) => void;
	onSourceChange: (next: string) => void;
	onToggleTopic: (slug: string) => void;
	onToggleShowRegular?: (next: boolean) => void;
	onToggleMobileFilters: (open: boolean) => void;
	onResetFilters: () => void;
}

const {
	locale,
	query,
	ansicht,
	zeit,
	ort,
	art,
	quelle,
	thema,
	villageOptions,
	categoryOptions,
	sourceOptions,
	tagOptions,
	filterDetailsOpen,
	filterSummaryText,
	isWideScreen,
	hitCount,
	hasActiveFilter,
	hasRegularEvents = false,
	showRegularIndividually = false,
	onQueryInput,
	onViewMode,
	onTimeFilter,
	onVillageChange,
	onCategoryChange,
	onSourceChange,
	onToggleTopic,
	onToggleShowRegular,
	onToggleMobileFilters,
	onResetFilters,
}: Props = $props();

const t = $derived(copy[locale]);
</script>

<section class="arbo-surface cal-controls" aria-label={t.home.searchLabel} data-calendar-controls>
	<div class="cal-top-row">
		<div class="cal-search-wrap">
			<label class="sr-only" for="cal-search">{t.home.searchLabel}</label>
			<input
				id="cal-search"
				type="search"
				class="cal-search-input"
				placeholder={t.home.searchPlaceholder}
				value={query}
				oninput={(e) => onQueryInput(e.currentTarget.value)}
			>
		</div>

		<fieldset class="cal-segmented">
			<legend class="sr-only">{t.home.viewGroupLabel}</legend>
			<button
				type="button"
				class="cal-seg-btn"
				aria-pressed={ansicht === "liste"}
				onclick={() => onViewMode("liste")}
				data-view-list
			>
				{t.home.viewList}
			</button>
			<button
				type="button"
				class="cal-seg-btn"
				aria-pressed={ansicht === "monat"}
				onclick={() => onViewMode("monat")}
				data-view-month
			>
				{t.home.viewMonth}
			</button>
		</fieldset>
	</div>

	{#if ansicht === "liste"}
		<fieldset class="cal-segmented">
			<legend class="sr-only">{t.home.timeGroupLabel}</legend>
			<button
				type="button"
				class="cal-seg-btn"
				aria-pressed={zeit === "all"}
				onclick={() => onTimeFilter("all")}
				data-time-filter="all"
			>
				{t.home.timeAll}
			</button>
			<button
				type="button"
				class="cal-seg-btn"
				aria-pressed={zeit === "heute"}
				onclick={() => onTimeFilter("heute")}
				data-time-filter="heute"
			>
				{t.home.timeToday}
			</button>
			<button
				type="button"
				class="cal-seg-btn"
				aria-pressed={zeit === "wochenende"}
				onclick={() => onTimeFilter("wochenende")}
				data-time-filter="wochenende"
			>
				{t.home.timeWeekend}
			</button>
			<button
				type="button"
				class="cal-seg-btn"
				aria-pressed={zeit === "monat"}
				onclick={() => onTimeFilter("monat")}
				data-time-filter="monat"
			>
				{t.home.timeMonth}
			</button>
		</fieldset>
	{/if}

	<details
		class="cal-filter-details"
		open={filterDetailsOpen}
		ontoggle={(e) => {
			if (!isWideScreen) {
				onToggleMobileFilters(e.currentTarget.open);
			}
		}}
		data-mobile-filters
	>
		<summary class="cal-filter-summary">{filterSummaryText}</summary>
		<div class="cal-filter-row">
			<div class="cal-select-group">
				<label for="cal-filter-village">{t.home.villageLabel}</label>
				<select
					id="cal-filter-village"
					class="cal-select"
					value={ort}
					onchange={(e) => onVillageChange(e.currentTarget.value)}
				>
					<option value="">{t.home.villageAll}</option>
					{#each villageOptions as opt}
						<option value={opt.slug}>{opt.label}</option>
					{/each}
				</select>
			</div>

			<div class="cal-select-group">
				<label for="cal-filter-category">{t.home.categoryLabel}</label>
				<select
					id="cal-filter-category"
					class="cal-select"
					value={art}
					onchange={(e) => onCategoryChange(e.currentTarget.value)}
				>
					<option value="">{t.home.categoryAll}</option>
					{#each categoryOptions as opt}
						<option value={opt.slug}>{opt.label}</option>
					{/each}
				</select>
			</div>

			<div class="cal-select-group">
				<label for="cal-filter-source">{t.home.sourceLabel}</label>
				<select
					id="cal-filter-source"
					class="cal-select"
					value={quelle}
					onchange={(e) => onSourceChange(e.currentTarget.value)}
				>
					<option value="">{t.home.sourceAll}</option>
					{#each sourceOptions as opt}
						<option value={opt.id}>{opt.name}</option>
					{/each}
				</select>
			</div>
		</div>

		{#if tagOptions.length > 0}
			<fieldset class="cal-topic-filter" data-topic-filters>
				<legend>{t.home.topicLabel}</legend>
				<div class="cal-topic-list">
					{#each tagOptions as opt (opt.slug)}
						<button
							type="button"
							class="cal-topic-btn"
							aria-pressed={thema.includes(opt.slug)}
							data-topic-filter={opt.slug}
							onclick={() => onToggleTopic(opt.slug)}
						>
							{opt.label}
						</button>
					{/each}
				</div>
			</fieldset>
		{/if}
	</details>

	{#if ansicht === "liste" && hasRegularEvents}
		<label class="cal-regular-switch">
			<input
				type="checkbox"
				checked={showRegularIndividually}
				onchange={(e) => onToggleShowRegular?.(e.currentTarget.checked)}
				data-toggle-regular
			>
			<span>{t.regular.showIndividually}</span>
		</label>
	{/if}

	<div class="cal-status-bar">
		<p class="cal-hit-count" role="status" aria-live="polite" aria-atomic="true" tabindex="-1" data-hit-count>
			{hitCount.main}{#if hitCount.rest}
				{" "}<span class="cal-hit-rest">{hitCount.rest}</span>
			{/if}
		</p>
		{#if hasActiveFilter}
			<button type="button" class="cal-reset-btn" onclick={onResetFilters} data-reset-filters>
				{t.home.resetFilters}
			</button>
		{/if}
	</div>
</section>
