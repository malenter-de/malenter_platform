// Unit tests for src/lib/calendar-logic.ts, src/lib/format.ts and the Seedorf fixture
// (Requirements 5, 6, 7, 10, 13, 14, 15, 16).

import assert from "node:assert/strict";
import { test } from "node:test";
import {
	addDaysToDateKey,
	addMonthsToMonthKey,
	countUpcomingByFeed,
	filterDates,
	filterPreparedDates,
	findSmallestCoveringFeed,
	getBerlinDateKey,
	getBerlinTimeHHMM,
	getDisplayDay,
	getEffectiveEndOn,
	getIsoWeekday,
	getMonthGrid,
	getTodayAndTomorrow,
	getWeekendRange,
	googleCalendarUrl,
	groupDatesByDay,
	groupPreparedDatesLimited,
	normalizeSearchText,
	outlookCalendarUrl,
	parseFilterStateFromUrl,
	prepareDateIndex,
	safeHttpUrl,
	serializeFilterStateToUrl,
	toWebcalUrl,
} from "../src/lib/calendar-logic.ts";
import { describeChange, formatDateTimeRange } from "../src/lib/format.ts";
import { FIXTURE_NOW, generateFixture, TITLE_150_CHARS } from "./helpers/fixture.mjs";

test("Europe/Berlin date & time stay exact across visitor timezones, both DST transitions and turn of year", () => {
	// Turn of year: 23:30 UTC on 31 Dec 2026 is ALREADY 00:30 on 1 Jan 2027 in Europe/Berlin (CET +01:00).
	assert.equal(getBerlinDateKey("2026-12-31T23:30:00Z"), "2027-01-01");
	assert.equal(getBerlinTimeHHMM("2026-12-31T23:30:00Z"), "00:30");

	// Visitor in Pacific/Auckland (+13) at 2026-12-31T22:30:00Z is still 31 Dec in Berlin.
	assert.equal(getBerlinDateKey("2026-12-31T22:30:00Z"), "2026-12-31");
	assert.equal(getBerlinTimeHHMM("2026-12-31T22:30:00Z"), "23:30");

	// Spring-forward DST (2026-03-29): 00:30 UTC is 01:30 CET; 01:30 UTC is 03:30 CEST.
	assert.equal(getBerlinDateKey("2026-03-29T00:30:00Z"), "2026-03-29");
	assert.equal(getBerlinTimeHHMM("2026-03-29T00:30:00Z"), "01:30");
	assert.equal(getBerlinTimeHHMM("2026-03-29T01:30:00Z"), "03:30");
	assert.equal(addDaysToDateKey("2026-03-29", 1), "2026-03-30");

	// Fall-back DST (2026-10-25): 00:30 UTC is 02:30 CEST; 01:30 UTC is 02:30 CET; 02:30 UTC is 03:30 CET.
	assert.equal(getBerlinTimeHHMM("2026-10-25T00:30:00Z"), "02:30");
	assert.equal(getBerlinTimeHHMM("2026-10-25T01:30:00Z"), "02:30");
	assert.equal(getBerlinTimeHHMM("2026-10-25T02:30:00Z"), "03:30");
	assert.equal(addDaysToDateKey("2026-10-25", 1), "2026-10-26");

	// Turn of year & leap day civil arithmetic.
	assert.deepEqual(getTodayAndTomorrow("2026-12-31T22:00:00Z"), {
		todayKey: "2026-12-31",
		tomorrowKey: "2027-01-01",
	});
	assert.equal(addDaysToDateKey("2028-02-28", 1), "2028-02-29");
	assert.equal(addMonthsToMonthKey("2026-12", 1), "2027-01");
	assert.equal(addMonthsToMonthKey("2027-01", -1), "2026-12");
});

test("Weekend range and Monday-first month grid handle month and year boundaries", () => {
	// Friday 2026-05-15 -> Saturday 2026-05-16 .. Sunday 2026-05-17.
	assert.deepEqual(getWeekendRange("2026-05-15"), { startKey: "2026-05-16", endKey: "2026-05-17" });
	// Sunday 2026-05-17 -> Sunday alone.
	assert.deepEqual(getWeekendRange("2026-05-17"), { startKey: "2026-05-17", endKey: "2026-05-17" });
	// Weekend crossing month end (Oct 2026: Sat 31 Oct .. Sun 1 Nov).
	assert.deepEqual(getWeekendRange("2026-10-28"), { startKey: "2026-10-31", endKey: "2026-11-01" });
	// Weekend crossing year end (Wed 2026-12-30 -> Sat 2027-01-02 .. Sun 2027-01-03).
	assert.deepEqual(getWeekendRange("2026-12-30"), { startKey: "2027-01-02", endKey: "2027-01-03" });
	// Saturday 2027-01-02 -> 2027-01-02..2027-01-03.
	assert.deepEqual(getWeekendRange("2027-01-02"), { startKey: "2027-01-02", endKey: "2027-01-03" });

	// Month grid starts on Monday and ends on Sunday.
	const may2026 = getMonthGrid("2026-05");
	assert.equal(may2026.length, 5);
	for (const week of may2026) {
		assert.equal(week.length, 7);
		assert.equal(getIsoWeekday(week[0].dateKey), 1);
		assert.equal(getIsoWeekday(week[6].dateKey), 7);
	}
	// 2026-05-01 is Friday -> index 4 of first week.
	assert.equal(may2026[0][4].dateKey, "2026-05-01");
	assert.equal(may2026[0][4].inCurrentMonth, true);
	assert.equal(may2026[0][0].dateKey, "2026-04-27");
	assert.equal(may2026[0][0].inCurrentMonth, false);
});

test("Multi-day dates stand once (at first day or today once begun), past days are omitted, untimed never shows midnight", () => {
	const fixture = generateFixture(FIXTURE_NOW);
	const todayKey = getBerlinDateKey(FIXTURE_NOW);

	const ongoing = fixture.dates.dates.find((d) => d.title.includes("Frühlingsmarkt"));
	assert.ok(ongoing);
	assert.equal(ongoing.starts_on, "2026-05-14");
	assert.equal(ongoing.ends_on, "2026-05-17");
	assert.equal(getDisplayDay(ongoing, todayKey), todayKey);

	const futureMulti = fixture.dates.dates.find((d) => d.title.includes("Kunsttage"));
	assert.ok(futureMulti);
	assert.equal(getDisplayDay(futureMulti, todayKey), futureMulti.starts_on);

	const past = fixture.dates.dates.find((d) => d.title.includes("Vergangene Sitzung"));
	assert.ok(past);
	assert.equal(getDisplayDay(past, todayKey), null);

	const grouped = groupDatesByDay(fixture.dates.dates, todayKey);
	assert.equal(grouped[0].dayKey, todayKey);
	assert.equal(grouped[0].isToday, true);
	assert.equal(grouped[1].dayKey, "2026-05-16");
	assert.equal(grouped[1].isTomorrow, true);
	// Ongoing multi-day event stands exactly once in the grouped list (at today).
	const marketOccurrences = grouped.flatMap((g) => g.dates).filter((d) => d.event === ongoing.event);
	assert.equal(marketOccurrences.length, 1);
	// Untimed date says "ohne Uhrzeit" / "no time given", never "00:00".
	const untimed = fixture.dates.dates.find((d) => d.starts_at === null && !d.ends_on);
	assert.ok(untimed);
	assert.equal(formatDateTimeRange(untimed, "de"), "ohne Uhrzeit");
	assert.equal(formatDateTimeRange(untimed, "en"), "no time given");
	assert.equal(getEffectiveEndOn(untimed), untimed.starts_on);
});

test("Search normalises case and German umlauts (ä=ae, ö=oe, ü=ue, ß=ss) and filters work together", () => {
	assert.equal(normalizeSearchText("Küstenputztag in Küstenblick"), "kuestenputztag in kuestenblick");
	assert.equal(normalizeSearchText("Bürgerhaus Seestraße"), "buergerhaus seestrasse");
	assert.equal(normalizeSearchText("Öffentliche Ämter"), "oeffentliche aemter");

	const fixture = generateFixture(FIXTURE_NOW);
	const todayKey = getBerlinDateKey(FIXTURE_NOW);
	const villageLabels = Object.fromEntries(
		fixture.feeds.feeds.filter((f) => f.group === "village").map((f) => [f.slug, f.title.de]),
	);

	// Umlaut-equivalent query matches "Küstenblick".
	const byAe = filterDates(
		fixture.dates.dates,
		{ q: "kuestenblick", zeit: "all", ort: "", art: "", quelle: "" },
		todayKey,
		{ villageLabels },
	);
	assert.ok(byAe.length >= 4);

	// Combined filter: today + village + category.
	const todaySeedorf = filterDates(
		fixture.dates.dates,
		{ q: "", zeit: "heute", ort: "seedorf", art: "rathaus", quelle: "" },
		todayKey,
		{ villageLabels },
	);
	assert.equal(todaySeedorf.length, 1);
	assert.match(todaySeedorf[0].title, /Hauptausschuss/);
});

test("Smallest covering feed uses d.feeds strictly and reports when a feed holds more", () => {
	const fixture = generateFixture(FIXTURE_NOW);
	const todayKey = getBerlinDateKey(FIXTURE_NOW);
	const upcoming = filterDates(fixture.dates.dates, { q: "", zeit: "all", ort: "", art: "", quelle: "" }, todayKey);

	// Selecting only Kreistag dates -> exact match on "kreistag" feed.
	const kreistagOnly = upcoming.filter((d) => d.category === "kreistag");
	const exact = findSmallestCoveringFeed(kreistagOnly, upcoming, fixture.feeds.feeds);
	assert.ok(exact);
	assert.equal(exact.feed.slug, "kreistag");
	assert.equal(exact.holdsMore, false);

	// Selecting only one village + one category (narrower than any single feed) -> picks smallest superset with holdsMore=true.
	const narrow = upcoming.filter((d) => d.place?.village === "waldhausen" && d.category === "rathaus");
	assert.equal(narrow.length, 1);
	const superset = findSmallestCoveringFeed(narrow, upcoming, fixture.feeds.feeds);
	assert.ok(superset);
	assert.equal(superset.holdsMore, true);
	assert.ok(superset.feedUpcomingCount > narrow.length);

	// Mixing municipality + kreistag dates -> no single feed covers both!
	const mixed = findSmallestCoveringFeed(upcoming, upcoming, fixture.feeds.feeds);
	assert.equal(mixed, null);
});

test("URL safety rejects javascript:/data: and allows only http:/https:, and URL state round-trips", () => {
	assert.equal(safeHttpUrl("https://example.invalid/a?b=1"), "https://example.invalid/a?b=1");
	assert.equal(safeHttpUrl("http://example.invalid/"), "http://example.invalid/");
	assert.equal(safeHttpUrl("javascript:alert(1)"), null);
	assert.equal(safeHttpUrl("  JAVASCRIPT:alert(1) "), null);
	assert.equal(safeHttpUrl("data:text/html,<script>alert(1)</script>"), null);
	assert.equal(safeHttpUrl("mailto:test@example.invalid"), null);
	assert.equal(safeHttpUrl("not a url"), null);

	assert.equal(
		toWebcalUrl("https://kalender.seedorf.invalid/abo/alles.ics"),
		"webcal://kalender.seedorf.invalid/abo/alles.ics",
	);
	assert.equal(toWebcalUrl("javascript:alert(1)"), null);
	assert.match(
		googleCalendarUrl("https://kalender.seedorf.invalid/abo/alles.ics") ?? "",
		/^https:\/\/calendar\.google\.com\//,
	);
	assert.match(
		outlookCalendarUrl("https://kalender.seedorf.invalid/abo/alles.ics", "Alles") ?? "",
		/^https:\/\/outlook\.live\.com\//,
	);

	const qs = serializeFilterStateToUrl(
		{
			q: "kino",
			zeit: "wochenende",
			ort: "seedorf",
			art: "veranstaltungen",
			quelle: "kultur",
			ansicht: "liste",
			monat: "2026-05",
			tag: "",
		},
		"2026-05",
	);
	const parsed = parseFilterStateFromUrl(qs, "2026-05");
	assert.equal(parsed.q, "kino");
	assert.equal(parsed.zeit, "wochenende");
	assert.equal(parsed.ort, "seedorf");
	assert.equal(parsed.art, "veranstaltungen");
	assert.equal(parsed.quelle, "kultur");
	assert.equal(parsed.ansicht, "liste");

	const monthParsed = parseFilterStateFromUrl("?ansicht=monat&monat=2026-07&tag=2026-07-10", "2026-05");
	assert.equal(monthParsed.ansicht, "monat");
	assert.equal(monthParsed.monat, "2026-07");
	assert.equal(monthParsed.tag, "2026-07-10");
});

test("Requirement 16 fixture contains every required scenario relative to fixed now", () => {
	const fixture = generateFixture(FIXTURE_NOW);
	const dates = fixture.dates.dates;
	const sources = fixture.sources.sources;
	const villages = new Set(dates.map((d) => d.place?.village).filter(Boolean));

	assert.equal(villages.size, 4, "4 villages");
	assert.equal(sources.length, 6, "6 sources");
	assert.ok(dates.length >= 40 && dates.length <= 45, `about 40 dates (got ${dates.length})`);

	// Series (multiple dates sharing one event UUID)
	const byEvent = new Map();
	for (const d of dates) byEvent.set(d.event, (byEvent.get(d.event) ?? 0) + 1);
	assert.ok(
		[...byEvent.values()].some((c) => c >= 3),
		"has a series",
	);

	// Multi-day, no-time, cancelled, withdrawn, changed
	assert.ok(
		dates.some((d) => d.ends_on && d.ends_on > d.starts_on),
		"has multi-day date",
	);
	assert.ok(
		dates.some((d) => d.starts_at === null),
		"has date without time",
	);
	assert.ok(
		dates.some((d) => d.status === "cancelled"),
		"has cancelled date",
	);
	assert.ok(
		dates.some((d) => d.status === "withdrawn"),
		"has withdrawn date",
	);
	const changed = dates.find((d) => d.change !== null);
	assert.ok(changed?.change, "has changed date");
	assert.ok(describeChange(changed, changed.change, "de").length >= 2, "change describes time & place");

	// Two on one day in one place
	const dayPlaceCounts = new Map();
	for (const d of dates) {
		if (!d.place) continue;
		const key = `${d.starts_on}|${d.place.name}`;
		dayPlaceCounts.set(key, (dayPlaceCounts.get(key) ?? 0) + 1);
	}
	assert.ok(
		[...dayPlaceCounts.values()].some((c) => c >= 2),
		"two dates on one day in one place",
	);

	// 150-character title
	assert.equal(TITLE_150_CHARS.length, 150, `TITLE_150_CHARS must be 150 chars, got ${TITLE_150_CHARS.length}`);
	assert.ok(
		dates.some((d) => d.title.length === 150),
		"has 150-character title",
	);

	// Stale source, empty month (July 2026), own-licence source
	assert.ok(
		sources.some((s) => s.stale === true),
		"has stale source",
	);
	assert.equal(dates.filter((d) => d.starts_on.startsWith("2026-07-")).length, 0, "July 2026 is an empty month");
	assert.ok(
		sources.some((s) => s.licence !== null),
		"has source with own licence",
	);
});

test("prepareDateIndex + filterPreparedDates + groupPreparedDatesLimited match canonical filter/group output", () => {
	const fixture = generateFixture(FIXTURE_NOW);
	const today = getBerlinDateKey(FIXTURE_NOW);
	const villageLabels = Object.fromEntries(
		fixture.feeds.feeds.filter((f) => f.group === "village").map((f) => [f.slug, f.title]),
	);
	const prepared = prepareDateIndex(fixture.dates.dates, today, villageLabels);
	const upcoming = prepared.filter((e) => e.displayDay !== null).map((e) => e.date);
	const counts = countUpcomingByFeed(upcoming);

	const queries = [
		{ q: "", zeit: "all", ort: "", art: "", quelle: "" },
		{ q: "k", zeit: "all", ort: "", art: "", quelle: "" },
		{ q: "Seedorf", zeit: "30tage", ort: "", art: "", quelle: "" },
		{ q: "", zeit: "wochenende", ort: "", art: "", quelle: "" },
		{ q: "", zeit: "all", ort: "buchholz", art: "sport", quelle: "" },
	];

	for (const filters of queries) {
		const expected = filterDates(fixture.dates.dates, filters, today, villageLabels, false);
		const actualPrepared = filterPreparedDates(prepared, filters, today, false);
		const expectedGroups = groupDatesByDay(expected, today);
		const actualGroups = groupPreparedDatesLimited(actualPrepared, today, 1000);
		assert.deepEqual(
			actualGroups.map((g) => [g.dayKey, g.dates.map((d) => d.id)]),
			expectedGroups.map((g) => [g.dayKey, g.dates.map((d) => d.id)]),
			`grouped IDs must match for ${JSON.stringify(filters)}`,
		);

		const coverFast = findSmallestCoveringFeed(
			actualPrepared.map((e) => e.date),
			upcoming,
			fixture.feeds.feeds,
			counts,
		);
		const coverRef = findSmallestCoveringFeed(expected, upcoming, fixture.feeds.feeds);
		assert.deepEqual(coverFast, coverRef);
	}

	// Verify pagination limit stops after exactly N items across day groups.
	const limited = groupPreparedDatesLimited(filterPreparedDates(prepared, queries[0], today, false), today, 5);
	const limitedCount = limited.reduce((acc, g) => acc + g.dates.length, 0);
	assert.equal(limitedCount, 5);
});
