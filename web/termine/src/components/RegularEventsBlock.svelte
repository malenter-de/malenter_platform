<script lang="ts">
import { copy } from "../copy/index.ts";
import { eventRoute } from "../i18n/pages.ts";
import type { Tag } from "../lib/api/types.ts";
import { formatShortDay, formatTagLabel, formatVillageLabel, tagFilterRoute } from "../lib/format.ts";
import type { RegularEventSummary } from "../lib/regular-events.ts";
import { formatNextShortDate } from "../lib/regular-rhythm.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";

interface Props {
	locale: Locale;
	municipality: string;
	summaries: readonly RegularEventSummary[];
	searchActive: boolean;
	villageLabels: Readonly<Record<string, string>>;
	tagMap: ReadonlyMap<string, Tag>;
	jsEnabled: boolean;
	onSelectTag: (slug: string) => void;
	builtEventSet: ReadonlySet<string>;
	referenceYear: number;
}

const {
	locale,
	municipality,
	summaries,
	searchActive,
	villageLabels,
	tagMap,
	jsEnabled,
	onSelectTag,
	builtEventSet,
	referenceYear,
}: Props = $props();

const t = $derived(copy[locale]);

function formatItemTags(slugs: readonly string[]) {
	return slugs
		.filter((slug) => tagMap.has(slug))
		.map((slug) => ({
			slug,
			label: formatTagLabel(slug, locale, tagMap),
			href: tagFilterRoute(locale, slug),
		}));
}

function formatDateSummary(item: RegularEventSummary): string {
	if (searchActive) {
		if (item.nextThreeDates.length === 1) {
			return fill(t.regular.nextDate, {
				date: formatShortDay(item.nextThreeDates[0].starts_on, locale, referenceYear),
			});
		}
		const joined = item.nextThreeDates.map((d) => formatShortDay(d.starts_on, locale, referenceYear)).join(" · ");
		return fill(t.regular.nextDates, { dates: joined });
	}
	return fill(t.regular.nextDate, {
		date: formatNextShortDate(item.nextDate.starts_on, locale),
	});
}
</script>

{#if summaries.length > 0}
	<section class="arbo-surface cal-regular-block" aria-labelledby="regular-events-heading" data-regular-block>
		<h2 id="regular-events-heading" class="cal-regular-heading">
			{fill(t.regular.heading, { municipality })}
		</h2>

		<ul class="cal-regular-list">
			{#each summaries as item (item.event)}
				{@const isBuilt = builtEventSet.has(item.event)}
				{@const villageLabel = formatVillageLabel(item.place?.village, villageLabels)}
				{@const itemTags = formatItemTags(item.tags)}
				<li class="cal-regular-item" data-regular-event={item.event}>
					<div class="cal-regular-main">
						<h3 class="cal-regular-title">
							{#if isBuilt}
								<a href={eventRoute(locale, item.event)}>{item.title}</a>
							{:else}
								{item.title}
							{/if}
						</h3>
						{#if item.rhythm[locale]}
							<span class="cal-regular-rhythm" data-regular-rhythm>{item.rhythm[locale]}</span>
						{/if}
					</div>

					<p class="cal-regular-meta">
						{#if item.place}
							<span data-regular-place>
								{item.place.name}{#if villageLabel}
									· {villageLabel}
								{:else if item.place.outside}
									· {t.home.outsideMunicipality}
								{/if}
							</span>
							<span aria-hidden="true">·</span>
						{/if}
						<span class="cal-regular-next" data-regular-next>{formatDateSummary(item)}</span>
					</p>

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
				</li>
			{/each}
		</ul>
	</section>
{/if}
