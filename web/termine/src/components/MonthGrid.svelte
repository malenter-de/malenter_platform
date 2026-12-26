<script lang="ts">
import { copy } from "../copy/index.ts";
import type { CalendarDate, Feed, Source } from "../lib/api/types.ts";
import {
	addMonthsToMonthKey,
	compareDatesWithinDay,
	getBerlinTimeHHMM,
	getEffectiveEndOn,
	getMonthGrid,
	getMonthRange,
} from "../lib/calendar-logic.ts";
import { formatDayHeading, formatMonthHeading, getWeekdayHeaders } from "../lib/format.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import DateCard from "./DateCard.svelte";

const MAX_CELL_ITEMS = 3;

interface Props {
	monthKey: string;
	selectedDay: string;
	todayKey: string;
	dates: readonly CalendarDate[];
	loading?: boolean;
	locale: Locale;
	feeds: readonly Feed[];
	sourceMap: Readonly<Record<string, Source>>;
	villageLabels: Readonly<Record<string, string>>;
	builtEventSet: ReadonlySet<string>;
	onChangeMonth: (nextMonth: string) => void;
	onSelectDay: (dayKey: string) => void;
}

const {
	monthKey,
	selectedDay,
	todayKey,
	dates,
	loading = false,
	locale,
	feeds,
	sourceMap,
	villageLabels,
	builtEventSet,
	onChangeMonth,
	onSelectDay,
}: Props = $props();

const t = $derived(copy[locale]);
const weekdays = $derived(getWeekdayHeaders(locale));
const weeks = $derived(getMonthGrid(monthKey));
const monthHeading = $derived(formatMonthHeading(monthKey, locale));
const todayMonth = $derived(todayKey.slice(0, 7));
const referenceYear = $derived(Number.parseInt(todayKey.slice(0, 4), 10));

const byDay = $derived.by(() => {
	const map = new Map<string, CalendarDate[]>();
	if (weeks.length === 0) return map;
	const gridStart = weeks[0][0].dateKey;
	const lastWeek = weeks[weeks.length - 1];
	const gridEnd = lastWeek[lastWeek.length - 1].dateKey;
	for (const d of dates) {
		const endOn = getEffectiveEndOn(d);
		if (d.starts_on > gridEnd || endOn < gridStart) continue;
		const start = d.starts_on.localeCompare(gridStart) < 0 ? gridStart : d.starts_on;
		const stop = endOn.localeCompare(gridEnd) > 0 ? gridEnd : endOn;
		// Place date into every cell it spans inside the visible grid.
		for (const row of weeks) {
			for (const cell of row) {
				if (cell.dateKey >= start && cell.dateKey <= stop) {
					const list = map.get(cell.dateKey);
					if (list) list.push(d);
					else map.set(cell.dateKey, [d]);
				}
			}
		}
	}
	for (const list of map.values()) {
		list.sort(compareDatesWithinDay);
	}
	return map;
});

const monthHasAnyDates = $derived.by(() => {
	const { startKey, endKey } = getMonthRange(monthKey);
	for (const d of dates) {
		if (d.starts_on <= endKey && getEffectiveEndOn(d) >= startKey) return true;
	}
	return false;
});

const effectiveSelectedDay = $derived.by(() => {
	if (selectedDay?.startsWith(`${monthKey}-`)) return selectedDay;
	if (todayKey.startsWith(`${monthKey}-`)) return todayKey;
	for (const row of weeks) {
		for (const cell of row) {
			if (cell.inCurrentMonth && (byDay.get(cell.dateKey)?.length ?? 0) > 0) {
				return cell.dateKey;
			}
		}
	}
	return `${monthKey}-01`;
});

const selectedDayDates = $derived(byDay.get(effectiveSelectedDay) ?? []);

function countLabel(n: number): string {
	if (n === 0) return t.home.hitCountZero;
	if (n === 1) return t.home.hitCountOne;
	return fill(t.home.hitCountMany, { count: n });
}

function entryPrefix(d: CalendarDate): string {
	return d.starts_at ? `${getBerlinTimeHHMM(d.starts_at)} ` : "";
}
</script>

<section class="cal-days" aria-label={fill(t.month.tableCaption, { month: monthHeading })} data-month-view>
	<div class="cal-month-head">
		<h2 class="cal-month-title" data-month-heading>{monthHeading}</h2>
		<div class="cal-month-nav">
			<button
				type="button"
				class="cal-btn"
				onclick={() => onChangeMonth(addMonthsToMonthKey(monthKey, -1))}
				data-month-prev
			>
				← {t.month.prevMonth}
			</button>
			{#if monthKey !== todayMonth}
				<button
					type="button"
					class="cal-btn"
					onclick={() => {
						onChangeMonth(todayMonth);
						onSelectDay(todayKey);
					}}
				>
					{t.month.jumpToday}
				</button>
			{/if}
			<button
				type="button"
				class="cal-btn"
				onclick={() => onChangeMonth(addMonthsToMonthKey(monthKey, 1))}
				data-month-next
			>
				{t.month.nextMonth} →
			</button>
		</div>
	</div>

	{#if loading && !monthHasAnyDates}
		<p class="cal-notice" data-loading-dates>{t.home.loadingDates}</p>
	{:else if !monthHasAnyDates}
		<p class="cal-notice" data-empty-month>{t.month.emptyMonthNote}</p>
	{/if}

	<table class="cal-month-table" data-month-table>
		<caption class="sr-only">
			{fill(t.month.tableCaption, { month: monthHeading })}
		</caption>
		<thead>
			<tr>
				{#each weekdays as wd}
					<th scope="col">
						<span aria-hidden="true">{wd.short}</span>
						<span class="sr-only">{wd.full}</span>
					</th>
				{/each}
			</tr>
		</thead>
		<tbody>
			{#each weeks as week}
				<tr>
					{#each week as cell}
						{@const cellDates = byDay.get(cell.dateKey) ?? []}
						{@const extraCount = Math.max(0, cellDates.length - MAX_CELL_ITEMS)}
						{@const isSelected = effectiveSelectedDay === cell.dateKey}
						{@const isToday = cell.dateKey === todayKey}
						<td data-cell-date={cell.dateKey}>
							<button
								type="button"
								class="cal-day-btn"
								class:is-outside={!cell.inCurrentMonth}
								class:is-past={cell.dateKey < todayKey}
								class:is-today={isToday}
								class:is-selected={isSelected}
								aria-pressed={isSelected}
								onclick={() => {
									if (!cell.inCurrentMonth) onChangeMonth(cell.dateKey.slice(0, 7));
									onSelectDay(cell.dateKey);
								}}
							>
								<span class="cal-day-num-row">
									<span class="cal-day-num">{cell.dayOfMonth}</span>
									<span class="sr-only">
										{" "}({formatDayHeading(cell.dateKey, locale, referenceYear)}, {countLabel(cellDates.length)})
									</span>
									{#if cellDates.length > 0}
										<span class="cal-day-count" aria-hidden="true">{cellDates.length}</span>
									{/if}
								</span>

								{#if cellDates.length > 0}
									<ul class="cal-day-entries" aria-hidden="true">
										{#each cellDates.slice(0, MAX_CELL_ITEMS) as item}
											<li
												class="cal-day-entry"
												class:is-struck={item.status === "cancelled" || item.status === "withdrawn"}
											>
												{entryPrefix(item)}{item.title}
											</li>
										{/each}
									</ul>
									{#if extraCount > 0}
										<span class="cal-day-more" aria-hidden="true">
											{fill(t.month.moreCount, { count: extraCount })}
										</span>
									{/if}
								{/if}
							</button>
						</td>
					{/each}
				</tr>
			{/each}
		</tbody>
	</table>

	<section class="cal-selected-day" aria-labelledby="selected-day-heading" data-selected-day-panel>
		<h3 id="selected-day-heading">
			{fill(t.month.selectedDayHeading, { date: formatDayHeading(effectiveSelectedDay, locale, referenceYear) })}
		</h3>
		{#if selectedDayDates.length > 0}
			<ul class="cal-date-list">
				{#each selectedDayDates as d (`${d.event}:${d.starts_on}:${d.starts_at ?? ""}`)}
					<DateCard date={d} {locale} {feeds} {sourceMap} {villageLabels} {builtEventSet} {referenceYear} />
				{/each}
			</ul>
		{:else}
			<p class="cal-meta-line">{t.month.noDatesOnDay}</p>
		{/if}
	</section>
</section>
