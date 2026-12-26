<script lang="ts">
import { copy } from "../copy/index.ts";
import { PAGE_BY_KEY } from "../i18n/pages.ts";
import type { CalendarDate, Feed } from "../lib/api/types.ts";
import {
	findSmallestCoveringFeed,
	googleCalendarUrl,
	outlookCalendarUrl,
	safeHttpUrl,
	toWebcalUrl,
} from "../lib/calendar-logic.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";

interface Props {
	selectedDates: readonly CalendarDate[];
	allUpcomingDates: readonly CalendarDate[];
	feeds: readonly Feed[];
	feedCounts?: ReadonlyMap<string, number>;
	locale: Locale;
}

const { selectedDates, allUpcomingDates, feeds, feedCounts, locale }: Props = $props();

const t = $derived(copy[locale]);
const match = $derived(findSmallestCoveringFeed(selectedDates, allUpcomingDates, feeds, feedCounts));
const subscribeHref = $derived(PAGE_BY_KEY.subscribe.paths[locale]);

let copiedSlug = $state<string | null>(null);
let copyFailed = $state(false);

async function copyAddress(url: string, slug: string) {
	copyFailed = false;
	try {
		if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
			await navigator.clipboard.writeText(url);
			copiedSlug = slug;
			return;
		}
		copyFailed = true;
	} catch {
		copyFailed = true;
	}
}
</script>

<section class="arbo-surface cal-box" aria-labelledby="subscribe-selection-heading" data-subscribe-box>
	<h2 id="subscribe-selection-heading" class="display-md">{t.subscribe.selectionHeading}</h2>

	{#if match}
		{@const feed = match.feed}
		{@const safeIcs = safeHttpUrl(feed.ics)}
		{@const webcal = toWebcalUrl(feed.ics)}
		{@const google = googleCalendarUrl(feed.ics)}
		{@const outlook = outlookCalendarUrl(feed.ics, feed.title[locale])}

		{#if match.holdsMore}
			<p data-subscribe-holds-more>
				{fill(t.subscribe.selectionHoldsMore, {
					feed: feed.title[locale],
					feedCount: match.feedUpcomingCount,
					selectedCount: match.selectedCount,
				})}
			</p>
		{:else}
			<p data-subscribe-exact>
				{fill(t.subscribe.selectionExact, {
					feed: feed.title[locale],
					count: match.selectedCount,
				})}
			</p>
		{/if}

		{#if safeIcs}
			<div class="cal-btn-row">
				{#if webcal}
					<a class="cal-btn cal-btn-primary" href={webcal}>{t.subscribe.appleButton}</a>
				{/if}
				{#if google}
					<a class="cal-btn" href={google} rel="noopener noreferrer external">{t.subscribe.googleButton}</a>
				{/if}
				{#if outlook}
					<a class="cal-btn" href={outlook} rel="noopener noreferrer external">{t.subscribe.outlookButton}</a>
				{/if}
			</div>

			<div class="cal-copy-row">
				<code class="cal-copy-url">{safeIcs}</code>
				<button type="button" class="cal-btn" onclick={() => copyAddress(safeIcs, feed.slug)}>
					{copiedSlug === feed.slug ? t.subscribe.copiedFeedback : t.subscribe.copyButton}
				</button>
			</div>
			{#if copyFailed}
				<p class="cal-meta-line" role="status">{t.subscribe.copyFailedFeedback}</p>
			{/if}
		{/if}
	{:else if selectedDates.length > 0}
		<p data-subscribe-no-single>{t.subscribe.selectionNoSingleFeed}</p>
	{/if}

	<p class="cal-meta-line">{t.subscribe.honestNotice}</p>
	<p>
		<a class="cal-source-link" href={subscribeHref}>{t.subscribe.allFeedsLink}</a>
	</p>
</section>
