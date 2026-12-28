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
import {
	buildTagMap,
	buildVillageLabelMap,
	formatCategoryLabel,
	formatDateTimeBerlin,
	formatDayHeading,
	formatMonthHeading,
	formatTagLabel,
	formatVillageLabel,
} from "../lib/format.ts";
import { buildEventTextMap } from "../lib/text-format.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import CalendarControls from "./CalendarControls.svelte";
import DateCard from "./DateCard.svelte";
import MonthGrid from "./MonthGrid.svelte";
import SubscribeBox from "./SubscribeBox.svelte";

const PAGE_BATCH_SIZE = 60;
const LIVE_FETCH_TIMEOUT_MS = 2500;

interface Props {
	locale: Locale;
	municipality: string;
	initialDates: readonly CalendarDate[];
	initialTexts?: readonly EventText[];
	initialTags?: readonly Tag[];
	initialUpcomingTagSlugs?: readonly string[];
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
	initialTexts = [],
	initialTags = [],
	initialUpcomingTagSlugs = [],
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
let allTexts = $state<readonly EventText[]>(initialTexts);
// svelte-ignore state_referenced_locally
let allTags = $state<readonly Tag[]>(initialTags);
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

// Precompute search haystacks, Berlin end-dates and canonical sort order once per dataset load.
const preparedIndex = $derived(prepareDateIndex(allDates, todayKey, villageLabels, allTexts, allTags));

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

const tagOptions = $derived.by(() => {
	const present = new Set<string>();
	if (fullDatasetLoaded) {
		for (const d of allUpcomingDates) {
			if (!d.tags) continue;
			for (const slug of d.tags) present.add(slug);
		}
	} else {
		for (const slug of initialUpcomingTagSlugs) present.add(slug);
		for (const d of allUpcomingDates) {
			if (!d.tags) continue;
			for (const slug of d.tags) present.add(slug);
		}
	}
	if (present.size === 0) return [];
	const out: { slug: string; label: string }[] = [];
	const emitted = new Set<string>();
	for (const meta of allTags) {
		if (!present.has(meta.slug)) continue;
		out.push({ slug: meta.slug, label: meta.name[locale] });
		emitted.add(meta.slug);
	}
	const extra = [...present].filter((slug) => !emitted.has(slug)).sort((a, b) => a.localeCompare(b, locale));
	for (const slug of extra) {
		out.push({ slug, label: formatTagLabel(slug, locale, tagMap) });
	}
	return out;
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
			thema,
		},
		todayKey,
		false,
	),
);

const filteredDates = $derived(filteredPrepared.map((e) => e.date));

const monthFilteredDates = $derived(
	ansicht === "monat"
		? filterPreparedDates(preparedIndex, { q: query, zeit: "all", ort, art, quelle, thema }, todayKey, true).map(
				(e) => e.date,
			)
		: [],
);

const visibleDays = $derived(
	ansicht === "liste" ? groupPreparedDatesLimited(filteredPrepared, todayKey, visibleLimit) : [],
);

const remainingCount = $derived(Math.max(0, filteredPrepared.length - visibleLimit));

const hasActiveFilter = $derived(
	query.trim() !== "" || zeit !== "all" || ort !== "" || art !== "" || quelle !== "" || thema.length > 0,
);

const activeSelectCount = $derived((ort ? 1 : 0) + (art ? 1 : 0) + (quelle ? 1 : 0) + thema.length);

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
	const nextQs = serializeFilterStateToUrl(
		{ q: query, zeit, ort, art, quelle, thema, ansicht, monat, tag },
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
	{hitCountText}
	{hasActiveFilter}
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
		{#each visibleDays as group (group.groupKey)}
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
							eventText={textMap.get(d.event)}
							{locale}
							{feeds}
							{sourceMap}
							{villageLabels}
							{tagMap}
							{jsEnabled}
							onSelectTag={selectSingleTag}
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
