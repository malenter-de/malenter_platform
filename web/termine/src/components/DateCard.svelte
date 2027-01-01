<script lang="ts">
import { resolveFlexibleLicence as resolveCalendarLicence } from "web-shared/licences";
import type { Locale } from "web-shared/locales";
import { fill } from "web-shared/text";
import { copy } from "../copy/index.ts";
import { eventIcsRoute, eventRoute } from "../i18n/pages.ts";
import type { CalendarDate, EventText, Feed, Source, Tag } from "../lib/api/types.ts";
import { getEffectiveEndOn, safeHttpUrl, urlHost } from "../lib/calendar-logic.ts";
import {
	describeChange,
	formatCategoryLabel,
	formatDateTimeRange,
	formatLocalDateTime,
	formatMultiDayUntil,
	formatTagLabel,
	formatVillageLabel,
	tagFilterRoute,
} from "../lib/format.ts";
import { buildTextPreview, mayExcerptEventText } from "../lib/text-format.ts";

interface Props {
	date: CalendarDate;
	eventText?: EventText | null;
	locale: Locale;
	feeds: readonly Feed[];
	sourceMap: Readonly<Record<string, Source>>;
	villageLabels: Readonly<Record<string, string>>;
	tagMap?: ReadonlyMap<string, Tag>;
	jsEnabled?: boolean;
	onSelectTag?: (slug: string) => void;
	builtEventSet: ReadonlySet<string>;
	referenceYear: number;
	todayKey: string;
	quietRegular?: boolean;
}

const {
	date,
	eventText = null,
	locale,
	feeds,
	sourceMap,
	villageLabels,
	tagMap,
	jsEnabled = false,
	onSelectTag,
	builtEventSet,
	referenceYear,
	todayKey,
	quietRegular = false,
}: Props = $props();

const t = $derived(copy[locale]);
const isStruck = $derived(date.status === "cancelled" || date.status === "withdrawn");
const isBuilt = $derived(builtEventSet.has(date.event));
const isPast = $derived(todayKey !== "" && getEffectiveEndOn(date) < todayKey);
const timeLabel = $derived(formatDateTimeRange(date, locale));
const multiDayLabel = $derived(formatMultiDayUntil(date, locale, referenceYear));
const categoryLabel = $derived(formatCategoryLabel(date.category, locale, feeds));
const villageLabel = $derived(formatVillageLabel(date.place?.village, villageLabels));
const cardTags = $derived(
	(date.tags ?? [])
		.filter((slug) => tagMap?.has(slug) ?? false)
		.map((slug) => ({
			slug,
			label: formatTagLabel(slug, locale, tagMap),
			href: tagFilterRoute(locale, slug),
		})),
);
const safeSourceUrl = $derived(safeHttpUrl(date.source.url));
const sourceInfo = $derived(sourceMap[date.source.id]);
const excerpt = $derived(eventText && mayExcerptEventText(eventText) ? buildTextPreview(eventText.text) : "");
const textFromOtherSource = $derived(Boolean(excerpt && eventText && eventText.source.id !== date.source.id));
const textLicence = $derived(excerpt && eventText?.licence ? resolveCalendarLicence(eventText.licence) : null);
const safeTextSourceUrl = $derived(textFromOtherSource && eventText ? safeHttpUrl(eventText.source.url) : null);
const changeItems = $derived(date.change ? describeChange(date, date.change, locale) : []);
const statusLabel = $derived(
	date.status === "cancelled"
		? t.home.statusCancelled
		: date.status === "withdrawn"
			? t.home.statusWithdrawn
			: date.status === "tentative"
				? t.home.statusTentative
				: null,
);
const staleText = $derived(
	sourceInfo?.stale
		? sourceInfo.last_good_reading
			? fill(t.home.staleDateNote, { time: formatLocalDateTime(sourceInfo.last_good_reading, locale) })
			: t.home.staleDateUnknown
		: null,
);
</script>

<li
	class="cal-card"
	class:is-cancelled={date.status === "cancelled"}
	class:is-withdrawn={date.status === "withdrawn"}
	class:is-changed={Boolean(date.change)}
	class:is-regular={quietRegular && date.regular === true}
	data-event-id={date.event}
	data-status={date.status}
	data-regular={date.regular === true ? "true" : undefined}
>
	<div class="cal-time-col">
		<span class="cal-time" class:is-untimed={!date.starts_at}>{timeLabel}</span>
		{#if multiDayLabel}
			<span class="cal-multiday">{multiDayLabel}</span>
		{/if}
	</div>

	<div class="cal-card-body">
		<div class="cal-card-header">
			<h3 class="cal-title">
				{#if isBuilt}
					<a href={eventRoute(locale, date.event)}>
						{#if isStruck}
							<s>{date.title}</s>
						{:else}
							{date.title}
						{/if}
					</a>
				{:else if isStruck}
					<s>{date.title}</s>
				{:else}
					{date.title}
				{/if}
			</h3>

			<div class="cal-badges">
				<span class="cal-badge cal-badge-category">{categoryLabel}</span>
				{#if statusLabel}
					<span
						class="cal-badge"
						class:cal-badge-danger={isStruck}
						class:cal-badge-warning={date.status === "tentative"}
					>
						{statusLabel}
					</span>
				{/if}
				{#if date.change}
					<span class="cal-badge cal-badge-info">{t.home.changedBadge}</span>
				{/if}
			</div>
		</div>

		{#if date.place}
			<p class="cal-meta-row">
				<span>{date.place.name}</span>
				{#if villageLabel}
					<span aria-hidden="true">·</span>
					<span>{villageLabel}</span>
				{:else if date.place.outside}
					<span aria-hidden="true">·</span>
					<span>{t.home.outsideMunicipality}</span>
				{/if}
			</p>
		{/if}

		{#if excerpt}
			<p class="cal-card-excerpt" lang={locale === "en" ? "de" : undefined} data-card-excerpt>
				{excerpt}
			</p>
			{#if textFromOtherSource && eventText}
				<p class="cal-meta-row" data-card-text-attribution>
					<span>{t.event.textSourcePrefix}</span>
					{#if safeTextSourceUrl}
						<a class="cal-source-link" href={safeTextSourceUrl} rel="noopener noreferrer external">
							{eventText.source.name} ({urlHost(safeTextSourceUrl)})
						</a>
					{:else}
						<span>{eventText.source.name}</span>
					{/if}
					{#if textLicence}
						<span aria-hidden="true">·</span>
						{#if textLicence.url}
							<a class="cal-source-link" href={textLicence.url} rel="noopener noreferrer external">
								{textLicence.name[locale]} ({urlHost(textLicence.url)})
							</a>
						{:else}
							<span>{textLicence.name[locale]}</span>
						{/if}
					{/if}
				</p>
			{/if}
		{/if}

		<p class="cal-meta-row">
			<span>{t.home.sourcePrefix}</span>
			{#if safeSourceUrl}
				<a class="cal-source-link" href={safeSourceUrl} rel="noopener noreferrer external">
					{date.source.name} ({urlHost(safeSourceUrl)})
				</a>
			{:else}
				<span>{date.source.name}</span>
			{/if}
			{#if !textFromOtherSource && textLicence}
				<span aria-hidden="true">·</span>
				{#if textLicence.url}
					<a class="cal-source-link" href={textLicence.url} rel="noopener noreferrer external" data-card-text-licence>
						{textLicence.name[locale]} ({urlHost(textLicence.url)})
					</a>
				{:else}
					<span data-card-text-licence>{textLicence.name[locale]}</span>
				{/if}
			{/if}
		</p>

		{#if cardTags.length > 0}
			<div class="cal-tags" data-card-tags>
				{#each cardTags as tag (tag.slug)}
					{#if jsEnabled}
						<a
							class="cal-tag cal-tag-link"
							href={tag.href}
							data-event-tag={tag.slug}
							onclick={(e) => {
								if (!onSelectTag || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) return;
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

		{#if staleText}
			<p class="cal-stale-inline" data-stale-source>{staleText}</p>
		{/if}

		{#if !isBuilt && !isPast}
			<details class="cal-inline-details" data-new-since-build>
				<summary>{t.home.newSinceBuildDetails}</summary>
				<div class="cal-inline-details-body">
					<p>{t.home.newSinceBuildNote}</p>
					{#if date.summary}
						<p>{date.summary}</p>
					{/if}
					{#if date.place?.address}
						<p>{date.place.name}, {date.place.address}</p>
					{/if}
					{#if date.organiser}
						<p>{t.home.organiserPrefix} {date.organiser}</p>
					{/if}
					{#if changeItems.length > 0}
						{#each changeItems as item}
							<p>
								{item.label}: {t.event.changePreviously} <s>{item.oldValue}</s>, {t.event.changeNow} {item.newValue}
							</p>
						{/each}
					{/if}
					{#if safeSourceUrl}
						<p>
							<a class="cal-source-link" href={safeSourceUrl} rel="noopener noreferrer external">
								{fill(t.event.sourceLink, { name: date.source.name, host: urlHost(safeSourceUrl) })}
							</a>
						</p>
					{/if}
					<p>
						<a class="cal-source-link" href={eventIcsRoute(date.event)}>{t.home.icsDownload}</a>
					</p>
				</div>
			</details>
		{/if}
	</div>
</li>
