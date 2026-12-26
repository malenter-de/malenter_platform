<script lang="ts">
import { onMount } from "svelte";
import { copy } from "../copy/index.ts";
import { monthArchiveRoute } from "../i18n/pages.ts";
import type { CalendarDate, Feed, Source } from "../lib/api/types.ts";
import {
	countUpcomingByFeed,
	fetchValidDateList,
	filterPreparedDates,
	getBerlinDateKey,
	groupPreparedDatesLimited,
	parseFilterStateFromUrl,
	prepareDateIndex,
	serializeFilterStateToUrl,
	type TimeFilter,
	type ViewMode,
} from "../lib/calendar-logic.ts";
import {
	buildVillageLabelMap,
	formatCategoryLabel,
	formatDateTimeBerlin,
	formatDayHeading,
	formatMonthHeading,
	formatVillageLabel,
} from "../lib/format.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import DateCard from "./DateCard.svelte";
import MonthGrid from "./MonthGrid.svelte";
import SubscribeBox from "./SubscribeBox.svelte";

const PAGE_BATCH_SIZE = 60;
const LIVE_FETCH_TIMEOUT_MS = 2500;

interface Props {
	locale: Locale;
	municipality: string;
	initialDates: readonly CalendarDate[];
	initialWrittenAt: string;
	initialTodayKey: string;
	fixedNowIso: string | null;
	builtDatesUrl: string;
	totalUpcomingCount: number;
	remainingUpcomingCount: number;
	initialFeedCounts: Readonly<Record<string, number>>;
	feeds: readonly Feed[];
	sources: readonly Source[];
	builtEventIds: readonly string[];
	moreMonths: readonly string[];
}

const {
	locale,
	municipality,
	initialDates,
	initialWrittenAt,
	initialTodayKey,
	fixedNowIso,
	builtDatesUrl,
	totalUpcomingCount,
	remainingUpcomingCount,
	initialFeedCounts,
	feeds,
	sources,
	builtEventIds,
	moreMonths,
}: Props = $props();

const t = $derived(copy[locale]);
const villageLabels = $derived(buildVillageLabelMap(feeds, locale));
const sourceMap = $derived(Object.fromEntries(sources.map((s) => [s.id, s])) as Readonly<Record<string, Source>>);
const builtEventSet = $derived(new Set(builtEventIds));

// svelte-ignore state_referenced_locally
let allDates = $state<readonly CalendarDate[]>(initialDates);
// svelte-ignore state_referenced_locally
let writtenAt = $state<string>(initialWrittenAt);
// svelte-ignore state_referenced_locally
let todayKey = $state<string>(initialTodayKey);
let fullDatasetLoaded = $state(false);
let loadingFullData = $state(false);
let isWideScreen = $state(false);
let userToggledFilters = $state<boolean | null>(null);

let query = $state("");
let zeit = $state<TimeFilter>("all");
let ort = $state("");
let art = $state("");
let quelle = $state("");
let ansicht = $state<ViewMode>("liste");
// svelte-ignore state_referenced_locally
let monat = $state<string>(initialTodayKey.slice(0, 7));
let tag = $state<string>("");
// Render every date in the SSR window without hiding any behind script-only pagination (F1).
// svelte-ignore state_referenced_locally
let visibleLimit = $state(Math.max(PAGE_BATCH_SIZE, initialDates.length));

const defaultMonth = $derived(todayKey.slice(0, 7));
const referenceYear = $derived(Number.parseInt(todayKey.slice(0, 4), 10));

// Precompute search haystacks, Berlin end-dates and canonical sort order once per dataset load.
const preparedIndex = $derived(prepareDateIndex(allDates, todayKey, villageLabels));

const allUpcomingDates = $derived(preparedIndex.filter((e) => e.displayDay !== null).map((e) => e.date));

// Use whole-file feed counts before full data loads so SSR SubscribeBox never claims exact match on a cut window (M3).
const upcomingFeedCounts = $derived(
	fullDatasetLoaded
		? countUpcomingByFeed(allUpcomingDates)
		: new Map<string, number>(Object.entries(initialFeedCounts)),
);

const villageOptions = $derived.by(() => {
	const slugs = new Set<string>();
	for (const f of feeds) {
		if (f.group === "village") slugs.add(f.slug);
	}
	for (const d of allUpcomingDates) {
		if (d.place?.village) slugs.add(d.place.village);
	}
	return [...slugs]
		.map((slug) => ({ slug, label: formatVillageLabel(slug, villageLabels) }))
		.sort((a, b) => a.label.localeCompare(b.label, locale));
});

const categoryOptions = $derived.by(() => {
	const slugs = new Set<string>();
	for (const d of allUpcomingDates) {
		slugs.add(d.category);
	}
	return [...slugs]
		.map((slug) => ({ slug, label: formatCategoryLabel(slug, locale, feeds) }))
		.sort((a, b) => a.label.localeCompare(b.label, locale));
});

const sourceOptions = $derived.by(() => {
	const map = new Map<string, string>();
	for (const s of sources) map.set(s.id, s.name);
	for (const d of allUpcomingDates) {
		if (!map.has(d.source.id)) map.set(d.source.id, d.source.name);
	}
	return [...map.entries()].map(([id, name]) => ({ id, name })).sort((a, b) => a.name.localeCompare(b.name, locale));
});

const filteredPrepared = $derived(
	filterPreparedDates(
		preparedIndex,
		{
			q: query,
			zeit: ansicht === "monat" ? "all" : zeit,
			ort,
			art,
			quelle,
		},
		todayKey,
		false,
	),
);

const filteredDates = $derived(filteredPrepared.map((e) => e.date));

const monthFilteredDates = $derived(
	ansicht === "monat"
		? filterPreparedDates(preparedIndex, { q: query, zeit: "all", ort, art, quelle }, todayKey, true).map((e) => e.date)
		: [],
);

const visibleDays = $derived(
	ansicht === "liste" ? groupPreparedDatesLimited(filteredPrepared, todayKey, visibleLimit) : [],
);

const remainingCount = $derived(Math.max(0, filteredPrepared.length - visibleLimit));

const hasActiveFilter = $derived(query.trim() !== "" || zeit !== "all" || ort !== "" || art !== "" || quelle !== "");

const activeSelectCount = $derived((ort ? 1 : 0) + (art ? 1 : 0) + (quelle ? 1 : 0));

const filterDetailsOpen = $derived(isWideScreen || activeSelectCount > 0 || userToggledFilters === true);

const filterSummaryText = $derived(
	activeSelectCount > 0 ? fill(t.home.filtersSummaryActive, { count: activeSelectCount }) : t.home.filtersSummary,
);

const showLoadingState = $derived(
	loadingFullData && !fullDatasetLoaded && (filteredDates.length === 0 || ansicht === "monat"),
);

const hitCountText = $derived.by(() => {
	const numLocale = locale === "de" ? "de-DE" : "en-GB";
	if (showLoadingState) return t.home.loadingDates;
	if (!fullDatasetLoaded && !hasActiveFilter && remainingUpcomingCount > 0) {
		return fill(t.home.hitCountWindow, {
			shown: filteredDates.length.toLocaleString(numLocale),
			total: totalUpcomingCount.toLocaleString(numLocale),
		});
	}
	if (filteredDates.length === 0) return t.home.hitCountZero;
	if (filteredDates.length === 1) return t.home.hitCountOne;
	return fill(t.home.hitCountMany, { count: filteredDates.length.toLocaleString(numLocale) });
});

function syncUrl(push = false) {
	if (typeof window === "undefined") return;
	const nextQs = serializeFilterStateToUrl({ q: query, zeit, ort, art, quelle, ansicht, monat, tag }, defaultMonth);
	const nextUrl = `${window.location.pathname}${nextQs}${window.location.hash}`;
	if (nextUrl === `${window.location.pathname}${window.location.search}${window.location.hash}`) return;
	if (push) {
		window.history.pushState(null, "", nextUrl);
	} else {
		window.history.replaceState(null, "", nextUrl);
	}
}

function applyFromUrl() {
	if (typeof window === "undefined") return;
	const state = parseFilterStateFromUrl(window.location.search, defaultMonth);
	query = state.q;
	zeit = state.zeit;
	ort = state.ort;
	art = state.art;
	quelle = state.quelle;
	ansicht = state.ansicht;
	monat = state.monat;
	tag = state.tag;
	visibleLimit = PAGE_BATCH_SIZE;
}

function resetFilters() {
	query = "";
	zeit = "all";
	ort = "";
	art = "";
	quelle = "";
	userToggledFilters = null;
	visibleLimit = PAGE_BATCH_SIZE;
	syncUrl(false);
}

function setTimeFilter(next: TimeFilter) {
	zeit = next;
	ansicht = "liste";
	visibleLimit = PAGE_BATCH_SIZE;
	syncUrl(false);
}

function setViewMode(next: ViewMode) {
	ansicht = next;
	if (next === "monat" && !monat) {
		monat = defaultMonth;
	}
	syncUrl(true);
}

onMount(() => {
	// Resolve browser "now" strictly in Europe/Berlin (with optional test-clock override).
	const runtimeOverride = (globalThis as { __TERMINE_NOW__?: unknown }).__TERMINE_NOW__;
	const activeNow =
		typeof runtimeOverride === "string" && runtimeOverride.trim()
			? runtimeOverride.trim()
			: (fixedNowIso ?? new Date().toISOString());
	todayKey = getBerlinDateKey(activeNow);
	monat = todayKey.slice(0, 7);

	applyFromUrl();

	const mq = window.matchMedia("(min-width: 640px)");
	isWideScreen = mq.matches;
	const onMqChange = (e: MediaQueryListEvent) => {
		isWideScreen = e.matches;
	};
	mq.addEventListener("change", onMqChange);

	const onPopState = () => applyFromUrl();
	window.addEventListener("popstate", onPopState);

	// Progressive enhancement (Req 8, F2, F3, L3): load newest /api/v1/dates.json with a bounded timeout;
	// if unavailable, hanging, or invalid, fall back to the build's hashed static copy.
	const controller = new AbortController();
	loadingFullData = true;
	void (async () => {
		try {
			const live = await fetchValidDateList("/api/v1/dates.json", controller.signal, LIVE_FETCH_TIMEOUT_MS);
			if (live) {
				allDates = live.dates;
				writtenAt = live.written_at;
				fullDatasetLoaded = true;
				return;
			}
			if (!controller.signal.aborted && builtDatesUrl) {
				const built = await fetchValidDateList(builtDatesUrl, controller.signal);
				if (built) {
					allDates = built.dates;
					writtenAt = built.written_at;
					fullDatasetLoaded = true;
				}
			}
		} finally {
			if (!controller.signal.aborted) {
				loadingFullData = false;
			}
		}
	})();

	return () => {
		mq.removeEventListener("change", onMqChange);
		window.removeEventListener("popstate", onPopState);
		controller.abort();
	};
});
</script>

<div class="cal-hero">
	<h1 class="display-lg">{fill(t.home.heading, { municipality })}</h1>
	<p class="lead">{t.home.lead}</p>
	<p class="cal-meta-line" data-last-updated>
		{fill(t.home.lastUpdated, { time: formatDateTimeBerlin(writtenAt, locale) })}
	</p>
</div>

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
				oninput={(e) => {
					query = e.currentTarget.value;
					visibleLimit = PAGE_BATCH_SIZE;
					syncUrl(false);
				}}
			>
		</div>

		<fieldset class="cal-segmented">
			<legend class="sr-only">{t.home.viewGroupLabel}</legend>
			<button
				type="button"
				class="cal-seg-btn"
				aria-pressed={ansicht === "liste"}
				onclick={() => setViewMode("liste")}
				data-view-list
			>
				{t.home.viewList}
			</button>
			<button
				type="button"
				class="cal-seg-btn"
				aria-pressed={ansicht === "monat"}
				onclick={() => setViewMode("monat")}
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
				onclick={() => setTimeFilter("all")}
				data-time-filter="all"
			>
				{t.home.timeAll}
			</button>
			<button
				type="button"
				class="cal-seg-btn"
				aria-pressed={zeit === "heute"}
				onclick={() => setTimeFilter("heute")}
				data-time-filter="heute"
			>
				{t.home.timeToday}
			</button>
			<button
				type="button"
				class="cal-seg-btn"
				aria-pressed={zeit === "wochenende"}
				onclick={() => setTimeFilter("wochenende")}
				data-time-filter="wochenende"
			>
				{t.home.timeWeekend}
			</button>
			<button
				type="button"
				class="cal-seg-btn"
				aria-pressed={zeit === "monat"}
				onclick={() => setTimeFilter("monat")}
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
				userToggledFilters = e.currentTarget.open;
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
					onchange={(e) => {
						ort = e.currentTarget.value;
						visibleLimit = PAGE_BATCH_SIZE;
						syncUrl(false);
					}}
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
					onchange={(e) => {
						art = e.currentTarget.value;
						visibleLimit = PAGE_BATCH_SIZE;
						syncUrl(false);
					}}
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
					onchange={(e) => {
						quelle = e.currentTarget.value;
						visibleLimit = PAGE_BATCH_SIZE;
						syncUrl(false);
					}}
				>
					<option value="">{t.home.sourceAll}</option>
					{#each sourceOptions as opt}
						<option value={opt.id}>{opt.name}</option>
					{/each}
				</select>
			</div>
		</div>
	</details>

	<div class="cal-status-bar">
		<p class="cal-hit-count" role="status" aria-live="polite" aria-atomic="true" data-hit-count>
			{hitCountText}
		</p>
		{#if hasActiveFilter}
			<button type="button" class="cal-reset-btn" onclick={resetFilters} data-reset-filters>
				{t.home.resetFilters}
			</button>
		{/if}
	</div>
</section>

{#if ansicht === "monat"}
	<MonthGrid
		monthKey={monat}
		selectedDay={tag}
		{todayKey}
		dates={monthFilteredDates}
		loading={loadingFullData && !fullDatasetLoaded}
		{locale}
		{feeds}
		{sourceMap}
		{villageLabels}
		{builtEventSet}
		onChangeMonth={(next) => {
			monat = next;
			tag = "";
			syncUrl(true);
		}}
		onSelectDay={(nextDay) => {
			tag = nextDay;
			syncUrl(false);
		}}
	/>
{:else if showLoadingState}
	<section class="arbo-surface cal-empty" data-loading-dates>
		<p>{t.home.loadingDates}</p>
	</section>
{:else if visibleDays.length === 0 && !hasActiveFilter && !fullDatasetLoaded && remainingUpcomingCount > 0}
	<p class="cal-notice" data-later-dates-only>{t.home.laterDatesOnlyNote}</p>
{:else if visibleDays.length === 0}
	<section class="arbo-surface cal-empty" data-no-hits>
		<h2 class="display-md">{t.home.noHitsHeading}</h2>
		<p>{t.home.noHitsBody}</p>
		{#if hasActiveFilter}
			<button type="button" class="cal-btn cal-btn-primary" onclick={resetFilters}>
				{t.home.resetFilters}
			</button>
		{/if}
	</section>
{:else}
	<div class="cal-days" data-day-list>
		{#each visibleDays as group (group.dayKey)}
			<section class="cal-day-section" class:is-today={group.isToday} data-day={group.dayKey}>
				<h2 class="cal-day-heading">
					{#if group.isToday}
						<span class="cal-day-tag is-today">{t.home.today}</span>
					{:else if group.isTomorrow}
						<span class="cal-day-tag is-tomorrow">{t.home.tomorrow}</span>
					{/if}
					<span>{formatDayHeading(group.dayKey, locale, referenceYear)}</span>
				</h2>

				<ul class="cal-date-list">
					{#each group.dates as d (d)}
						<DateCard
							date={d}
							{locale}
							{feeds}
							{sourceMap}
							{villageLabels}
							{builtEventSet}
							{referenceYear}
							{todayKey}
						/>
					{/each}
				</ul>
			</section>
		{/each}

		{#if remainingCount > 0}
			<div class="cal-more-wrap">
				<button
					type="button"
					class="cal-btn"
					onclick={() => {
						visibleLimit += PAGE_BATCH_SIZE;
					}}
					data-show-more
				>
					{fill(t.home.showMore, { remaining: remainingCount })}
				</button>
			</div>
		{/if}
	</div>
{/if}

<SubscribeBox selectedDates={filteredDates} {allUpcomingDates} {feeds} feedCounts={upcomingFeedCounts} {locale} />

{#if moreMonths.length > 0 && !fullDatasetLoaded}
	<nav class="arbo-surface cal-box" aria-label={t.home.moreMonthsNavLabel} data-more-months>
		<h2 class="display-md">{t.home.moreMonthsHeading}</h2>
		<p class="cal-meta-line">{fill(t.home.moreMonthsIntro, { remaining: remainingUpcomingCount })}</p>
		<div class="cal-month-links">
			{#each moreMonths as monthKey}
				<a href={monthArchiveRoute(locale, monthKey)}>{formatMonthHeading(monthKey, locale)}</a>
			{/each}
		</div>
	</nav>
{/if}
