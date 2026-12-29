<script lang="ts">
import { copy } from "../copy/index.ts";
import { eventRoute } from "../i18n/pages.ts";
import type { EventText, Feed, Source, Tag } from "../lib/api/types.ts";
import { type DayGroup, keyedDates } from "../lib/calendar-logic.ts";
import {
	formatDateTimeRange,
	formatDayHeading,
	formatTagLabel,
	formatVillageLabel,
	tagFilterRoute,
} from "../lib/format.ts";
import { splitDayForCompactView } from "../lib/regular-events.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import DateCard from "./DateCard.svelte";

interface Props {
	locale: Locale;
	visibleDays: readonly DayGroup[];
	remainingCount: number;
	showLoadingState: boolean;
	hasActiveFilter: boolean;
	fullDatasetLoaded: boolean;
	remainingUpcomingCount: number;
	compactRegularMode?: boolean;
	regularBlockCount?: number;
	textMap: ReadonlyMap<string, EventText>;
	feeds: readonly Feed[];
	sourceMap: Readonly<Record<string, Source>>;
	villageLabels: Readonly<Record<string, string>>;
	tagMap: ReadonlyMap<string, Tag>;
	jsEnabled: boolean;
	onSelectTag: (slug: string) => void;
	builtEventSet: ReadonlySet<string>;
	referenceYear: number;
	todayKey: string;
	onResetFilters: () => void;
	onShowMore: () => void;
}

const {
	locale,
	visibleDays,
	remainingCount,
	showLoadingState,
	hasActiveFilter,
	fullDatasetLoaded,
	remainingUpcomingCount,
	compactRegularMode = false,
	regularBlockCount = 0,
	textMap,
	feeds,
	sourceMap,
	villageLabels,
	tagMap,
	jsEnabled,
	onSelectTag,
	builtEventSet,
	referenceYear,
	todayKey,
	onResetFilters,
	onShowMore,
}: Props = $props();

const t = $derived(copy[locale]);

function compactTags(slugs?: readonly string[]) {
	return (slugs ?? [])
		.filter((slug) => tagMap.has(slug))
		.map((slug) => ({
			slug,
			label: formatTagLabel(slug, locale, tagMap),
			href: tagFilterRoute(locale, slug),
		}));
}
</script>

{#if showLoadingState}
	<section class="arbo-surface cal-empty" data-loading-dates>
		<p>{t.home.loadingDates}</p>
	</section>
{:else if visibleDays.length === 0 && regularBlockCount > 0}
	<section class="arbo-surface cal-empty" data-no-other-dates>
		<p>{t.regular.noOtherDates}</p>
		{#if hasActiveFilter}
			<button type="button" class="cal-btn cal-btn-primary" onclick={onResetFilters}>
				{t.home.resetFilters}
			</button>
		{/if}
	</section>
{:else if visibleDays.length === 0 && !hasActiveFilter && !fullDatasetLoaded && remainingUpcomingCount > 0}
	<p class="cal-notice" data-later-dates-only>{t.home.laterDatesOnlyNote}</p>
{:else if visibleDays.length === 0}
	<section class="arbo-surface cal-empty" data-no-hits>
		<h2 class="display-md">{t.home.noHitsHeading}</h2>
		<p>{t.home.noHitsBody}</p>
		{#if hasActiveFilter}
			<button type="button" class="cal-btn cal-btn-primary" onclick={onResetFilters}>
				{t.home.resetFilters}
			</button>
		{/if}
	</section>
{:else}
	<div class="cal-days" data-day-list>
		{#each visibleDays as group (group.groupKey)}
			{@const split = compactRegularMode
				? splitDayForCompactView(group.dates, todayKey)
				: { cards: group.dates, compactRegular: [] }}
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
					{#each keyedDates(split.cards) as { key, date: d } (key)}
						<DateCard
							date={d}
							eventText={textMap.get(d.event)}
							{locale}
							{feeds}
							{sourceMap}
							{villageLabels}
							{tagMap}
							{jsEnabled}
							{onSelectTag}
							{builtEventSet}
							{referenceYear}
							{todayKey}
						/>
					{/each}

					{#each keyedDates(split.compactRegular) as { key, date: d } (key)}
						{@const isBuilt = builtEventSet.has(d.event)}
						{@const villageLabel = formatVillageLabel(d.place?.village, villageLabels)}
						{@const itemTags = compactTags(d.tags)}
						<li class="cal-compact-regular" data-compact-regular data-event-id={d.event}>
							<span class="cal-time" class:is-untimed={!d.starts_at}>{formatDateTimeRange(d, locale)}</span>
							<div class="cal-compact-body">
								<div class="cal-compact-line">
									<span class="cal-compact-title">
										{#if isBuilt}
											<a href={eventRoute(locale, d.event)}>{d.title}</a>
										{:else}
											{d.title}
										{/if}
									</span>
									{#if d.place}
										<span class="cal-compact-place">
											{d.place.name}{#if villageLabel}
												· {villageLabel}
											{:else if d.place.outside}
												· {t.home.outsideMunicipality}
											{/if}
										</span>
									{/if}
								</div>
								{#if itemTags.length > 0}
									<div class="cal-tags" data-card-tags>
										{#each itemTags as tag (tag.slug)}
											{#if jsEnabled}
												<a
													class="cal-tag cal-tag-link"
													href={tag.href}
													data-event-tag={tag.slug}
													onclick={(e) => {
														if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) return;
														e.preventDefault();
														onSelectTag(tag.slug);
													}}
												>
													{tag.label}
												</a>
											{:else}
												<span class="cal-tag" data-event-tag={tag.slug} data-tag-href={tag.href}>{tag.label}</span>
											{/if}
										{/each}
									</div>
								{/if}
							</div>
						</li>
					{/each}
				</ul>
			</section>
		{/each}

		{#if remainingCount > 0}
			<div class="cal-more-wrap">
				<button type="button" class="cal-btn" onclick={onShowMore} data-show-more>
					{fill(t.home.showMore, { remaining: remainingCount })}
				</button>
			</div>
		{/if}
	</div>
{/if}
