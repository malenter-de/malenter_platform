<script lang="ts">
import { onMount, tick } from "svelte";
import { copy } from "../copy/index.ts";
import { monthArchiveRoute } from "../i18n/pages.ts";
import type { CalendarDate, EventText, Feed, Source, Tag } from "../lib/api/types.ts";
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
import { buildCalendarFilterOptions } from "../lib/filter-options.ts";
import { buildTagMap, buildVillageLabelMap, formatDateTimeBerlin, formatMonthHeading } from "../lib/format.ts";
import {
	buildRegularEventSummaries,
	countCompactViewItems,
	groupUpcomingByEventId,
	isRegularDate,
	isRegularException,
	type RegularEventSummary,
	regularHitCountParts,
} from "../lib/regular-events.ts";
import { buildEventTextMap } from "../lib/text-format.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import CalendarControls from "./CalendarControls.svelte";
import CalendarDayList from "./CalendarDayList.svelte";
import MonthGrid from "./MonthGrid.svelte";
import RegularEventsBlock from "./RegularEventsBlock.svelte";
import SubscribeBox from "./SubscribeBox.svelte";

const PAGE_BATCH_SIZE = 60;
const LIVE_FETCH_TIMEOUT_MS = 2500;

interface Props {
	locale: Locale;
	municipality: string;
	initialDates: readonly CalendarDate[];
	initialRegularSummaries?: readonly RegularEventSummary[];
	initialTexts?: readonly EventText[];
	initialTags?: readonly Tag[];
	initialUpcomingTagSlugs?: readonly string[];
	initialWrittenAt: string;
	initialTodayKey: string;
	fixedNowIso: string | null;
	builtDatesUrl: string;
	totalUpcomingCount: number;
	totalRegularEventCount?: number;
	remainingUpcomingCount: number;
	totalDateCount: number;
	laterDateCount: number;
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
	initialRegularSummaries = [],
	initialTexts = [],
	initialTags = [],
	initialUpcomingTagSlugs = [],
	initialWrittenAt,
	initialTodayKey,
	fixedNowIso,
	builtDatesUrl,
	totalUpcomingCount,
	totalRegularEventCount = 0,
	remainingUpcomingCount,
	totalDateCount,
	laterDateCount,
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
let allDates = $state.raw<readonly CalendarDate[]>(initialDates);
// svelte-ignore state_referenced_locally
let allTexts = $state.raw<readonly EventText[]>(initialTexts);
// svelte-ignore state_referenced_locally
let allTags = $state.raw<readonly Tag[]>(initialTags);
// svelte-ignore state_referenced_locally
let writtenAt = $state<string>(initialWrittenAt);
// svelte-ignore state_referenced_locally
let todayKey = $state<string>(initialTodayKey);
let fullDatasetLoaded = $state(false);
let loadingFullData = $state(false);
let jsEnabled = $state(false);
let isWideScreen = $state(false);
let userToggledFilters = $state<boolean | null>(null);

let query = $state("");
let zeit = $state<TimeFilter>("all");
let ort = $state("");
let art = $state("");
let quelle = $state("");
let thema = $state<string[]>([]);
let regelmaessig = $state(false);
let ansicht = $state<ViewMode>("liste");
// svelte-ignore state_referenced_locally
let monat = $state<string>(initialTodayKey.slice(0, 7));
let tag = $state<string>("");
// Render every date in the SSR window without hiding any behind script-only pagination (F1).
// svelte-ignore state_referenced_locally
let visibleLimit = $state(Math.max(PAGE_BATCH_SIZE, initialDates.length));

const defaultMonth = $derived(todayKey.slice(0, 7));
const referenceYear = $derived(Number.parseInt(todayKey.slice(0, 4), 10));

const textMap = $derived(buildEventTextMap(allTexts));
const tagMap = $derived(buildTagMap(allTags));

// Precompute search haystacks, Europe/Berlin end-dates and canonical sort order once per dataset load.
const preparedIndex = $derived(prepareDateIndex(allDates, todayKey, villageLabels, allTexts, allTags));

const allUpcomingDates = $derived(preparedIndex.filter((e) => e.displayDay !== null).map((e) => e.date));

// Use whole-file feed counts before full data loads so SSR SubscribeBox never claims exact match on a cut window (M3).
const upcomingFeedCounts = $derived(
	fullDatasetLoaded
		? countUpcomingByFeed(allUpcomingDates)
		: new Map<string, number>(Object.entries(initialFeedCounts)),
);

const filterOptions = $derived(
	buildCalendarFilterOptions({
		locale,
		feeds,
		sources,
		allTags,
		allUpcomingDates,
		villageLabels,
		fullDatasetLoaded,
		initialUpcomingTagSlugs,
		initialRegularSummaries,
	}),
);
const villageOptions = $derived(filterOptions.villageOptions);
const categoryOptions = $derived(filterOptions.categoryOptions);
const sourceOptions = $derived(filterOptions.sourceOptions);
const tagOptions = $derived(filterOptions.tagOptions);

const filteredPrepared = $derived(
	filterPreparedDates(
		preparedIndex,
		{
			q: query,
			zeit: ansicht === "monat" ? "all" : zeit,
			ort,
			art,
			quelle,
			thema,
		},
		todayKey,
		false,
	),
);

const filteredDates = $derived(filteredPrepared.map((e) => e.date));

const allRegularByEvent = $derived(groupUpcomingByEventId(allUpcomingDates));

const hasRegularEvents = $derived(fullDatasetLoaded ? allRegularByEvent.size > 0 : totalRegularEventCount > 0);

const showRegularBlock = $derived(ansicht === "liste" && !regelmaessig && (zeit === "all" || zeit === "monat"));

const compactRegularMode = $derived(
	ansicht === "liste" && !regelmaessig && (zeit === "heute" || zeit === "wochenende"),
);

const searchActive = $derived(query.trim() !== "");

const hasNarrowingFilter = $derived(
	query.trim() !== "" || zeit !== "all" || ort !== "" || art !== "" || quelle !== "" || thema.length > 0,
);

const hasActiveFilter = $derived(hasNarrowingFilter || regelmaessig);

const filteredRegularDates = $derived(filteredDates.filter(isRegularDate));

const regularSummaries = $derived.by(() => {
	if (!showRegularBlock) return [];
	if (!fullDatasetLoaded && !hasActiveFilter) return initialRegularSummaries;
	return buildRegularEventSummaries(filteredRegularDates, allRegularByEvent, todayKey);
});

const activeRegularIds = $derived(new Set(regularSummaries.map((s) => s.event)));

const listPrepared = $derived.by(() => {
	if (ansicht !== "liste") return [];
	if (!showRegularBlock) return filteredPrepared;
	return filteredPrepared.filter(
		(e) => !isRegularDate(e.date) || isRegularException(e.date, todayKey) || !activeRegularIds.has(e.date.event),
	);
});

const compactCounts = $derived(
	compactRegularMode ? countCompactViewItems(filteredDates, todayKey) : { cards: 0, regularEvents: 0 },
);

const subscribeSelectedDates = $derived.by(() => {
	if (!fullDatasetLoaded && !hasActiveFilter && initialRegularSummaries.length > 0) {
		const seen = new Set(filteredDates.map((d) => `${d.event}|${d.starts_on}|${d.starts_at ?? ""}`));
		const extra = initialRegularSummaries
			.map((s) => s.nextDate)
			.filter((d) => !seen.has(`${d.event}|${d.starts_on}|${d.starts_at ?? ""}`));
		return extra.length > 0 ? [...filteredDates, ...extra] : filteredDates;
	}
	return filteredDates;
});

const monthFilteredDates = $derived(
	ansicht === "monat"
		? filterPreparedDates(preparedIndex, { q: query, zeit: "all", ort, art, quelle, thema }, todayKey, true).map(
				(e) => e.date,
			)
		: [],
);

const visibleDays = $derived(
	ansicht === "liste" ? groupPreparedDatesLimited(listPrepared, todayKey, visibleLimit) : [],
);

const remainingCount = $derived(Math.max(0, listPrepared.length - visibleLimit));

const activeSelectCount = $derived((ort ? 1 : 0) + (art ? 1 : 0) + (quelle ? 1 : 0) + thema.length);

const filterDetailsOpen = $derived(isWideScreen || activeSelectCount > 0 || userToggledFilters === true);

const filterSummaryText = $derived(
	activeSelectCount > 0 ? fill(t.home.filtersSummaryActive, { count: activeSelectCount }) : t.home.filtersSummary,
);

const showLoadingState = $derived(
	loadingFullData &&
		!fullDatasetLoaded &&
		((listPrepared.length === 0 && regularSummaries.length === 0) || ansicht === "monat"),
);

const hitCount = $derived.by(() => {
	if (showLoadingState) return { main: t.home.loadingDates, rest: "" };
	const grouped = showRegularBlock || compactRegularMode;
	const cards = showRegularBlock ? listPrepared.length : compactCounts.cards;
	const otherCount = grouped ? cards : filteredDates.length;
	const regularEventCount = showRegularBlock ? regularSummaries.length : compactCounts.regularEvents;
	// Until the data file is there, only the build's window of dates is: never count it as all.
	const cut = grouped ? remainingUpcomingCount > 0 : initialDates.length < totalDateCount;
	const total = grouped ? totalUpcomingCount : totalDateCount;
	const windowed = cut && !fullDatasetLoaded && !hasNarrowingFilter ? { shown: otherCount, total } : null;
	return regularHitCountParts({ locale, otherCount, regularEventCount, windowed });
});

function syncUrl(push = false) {
	if (typeof window === "undefined") return;
	const nextQs = serializeFilterStateToUrl(
		{ q: query, zeit, ort, art, quelle, thema, ansicht, monat, tag, regelmaessig },
		defaultMonth,
	);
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
	thema = [...state.thema];
	regelmaessig = Boolean(state.regelmaessig);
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
	thema = [];
	regelmaessig = false;
	userToggledFilters = null;
	visibleLimit = PAGE_BATCH_SIZE;
	syncUrl(false);
}

function toggleTopic(slug: string) {
	if (thema.includes(slug)) {
		thema = thema.filter((s) => s !== slug);
	} else {
		thema = [...thema, slug];
	}
	visibleLimit = PAGE_BATCH_SIZE;
	syncUrl(false);
}

function selectSingleTag(slug: string) {
	query = "";
	zeit = "all";
	ort = "";
	art = "";
	quelle = "";
	thema = [slug];
	ansicht = "liste";
	tag = "";
	visibleLimit = PAGE_BATCH_SIZE;
	syncUrl(true);
	if (typeof document !== "undefined") {
		void tick().then(() => {
			const target =
				document.querySelector<HTMLElement>("[data-hit-count]") ??
				document.querySelector<HTMLElement>("[data-day-list], [data-no-hits]");
			if (target) {
				target.scrollIntoView({ block: "start", behavior: "instant" });
				target.focus({ preventScroll: true });
			} else if (typeof window !== "undefined") {
				window.scrollTo({ top: 0 });
			}
		});
	}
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
	jsEnabled = true;
	// Resolve browser "now" strictly in Europe/Berlin (with optional test-clock override).
	const runtimeOverride = (globalThis as { __TERMINE_NOW__?: unknown }).__TERMINE_NOW__;
	const activeNow =
		typeof runtimeOverride === "string" && runtimeOverride.trim()
			? runtimeOverride.trim()
			: (fixedNowIso ?? new Date().toISOString());
	todayKey = getBerlinDateKey(activeNow);
	monat = todayKey.slice(0, 7);

	applyFromUrl();
	delete document.documentElement.dataset.calNoRegularBlock;
	delete document.documentElement.dataset.calMonthView;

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
				allTexts = live.texts ?? [];
				allTags = live.tags ?? [];
				writtenAt = live.written_at;
				fullDatasetLoaded = true;
				return;
			}
			if (!controller.signal.aborted && builtDatesUrl) {
				const built = await fetchValidDateList(builtDatesUrl, controller.signal);
				if (built) {
					allDates = built.dates;
					allTexts = built.texts ?? [];
					allTags = built.tags ?? [];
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

<CalendarControls
	{locale}
	{query}
	{ansicht}
	{zeit}
	{ort}
	{art}
	{quelle}
	{thema}
	{villageOptions}
	{categoryOptions}
	{sourceOptions}
	{tagOptions}
	{filterDetailsOpen}
	{filterSummaryText}
	{isWideScreen}
	{hitCount}
	{hasActiveFilter}
	{hasRegularEvents}
	showRegularIndividually={regelmaessig}
	onQueryInput={(next) => {
		query = next;
		visibleLimit = PAGE_BATCH_SIZE;
		syncUrl(false);
	}}
	onViewMode={setViewMode}
	onTimeFilter={setTimeFilter}
	onVillageChange={(next) => {
		ort = next;
		visibleLimit = PAGE_BATCH_SIZE;
		syncUrl(false);
	}}
	onCategoryChange={(next) => {
		art = next;
		visibleLimit = PAGE_BATCH_SIZE;
		syncUrl(false);
	}}
	onSourceChange={(next) => {
		quelle = next;
		visibleLimit = PAGE_BATCH_SIZE;
		syncUrl(false);
	}}
	onToggleTopic={toggleTopic}
	onToggleShowRegular={(next) => {
		regelmaessig = next;
		visibleLimit = PAGE_BATCH_SIZE;
		syncUrl(false);
	}}
	onToggleMobileFilters={(open) => {
		userToggledFilters = open;
	}}
	onResetFilters={resetFilters}
/>

{#if ansicht === "monat"}
	<MonthGrid
		monthKey={monat}
		selectedDay={tag}
		{todayKey}
		dates={monthFilteredDates}
		{textMap}
		loading={loadingFullData && !fullDatasetLoaded}
		{locale}
		{feeds}
		{sourceMap}
		{villageLabels}
		{tagMap}
		{jsEnabled}
		onSelectTag={selectSingleTag}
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
{:else}
	{#if showRegularBlock && regularSummaries.length > 0}
		<RegularEventsBlock
			{locale}
			{municipality}
			summaries={regularSummaries}
			{searchActive}
			{villageLabels}
			{tagMap}
			{jsEnabled}
			onSelectTag={selectSingleTag}
			{builtEventSet}
			{referenceYear}
		/>
	{/if}
	<CalendarDayList
		{locale}
		{visibleDays}
		{remainingCount}
		{showLoadingState}
		{hasActiveFilter}
		{fullDatasetLoaded}
		{remainingUpcomingCount}
		{compactRegularMode}
		regularBlockCount={regularSummaries.length}
		{textMap}
		{feeds}
		{sourceMap}
		{villageLabels}
		{tagMap}
		{jsEnabled}
		onSelectTag={selectSingleTag}
		{builtEventSet}
		{referenceYear}
		{todayKey}
		onResetFilters={resetFilters}
		onShowMore={() => {
			visibleLimit += PAGE_BATCH_SIZE;
		}}
	/>
{/if}

<SubscribeBox
	selectedDates={subscribeSelectedDates}
	{allUpcomingDates}
	{feeds}
	feedCounts={upcomingFeedCounts}
	{locale}
/>

{#if moreMonths.length > 0 && !fullDatasetLoaded}
	<nav class="arbo-surface cal-box" aria-label={t.home.moreMonthsNavLabel} data-more-months>
		<h2 class="display-md">{t.home.moreMonthsHeading}</h2>
		<p class="cal-meta-line">{fill(t.home.moreMonthsIntro, { remaining: laterDateCount })}</p>
		<div class="cal-month-links">
			{#each moreMonths as monthKey}
				<a href={monthArchiveRoute(locale, monthKey)}>{formatMonthHeading(monthKey, locale)}</a>
			{/each}
		</div>
	</nav>
{/if}
