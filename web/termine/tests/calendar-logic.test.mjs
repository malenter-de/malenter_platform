// Unit tests for src/lib/calendar-logic.ts, src/lib/url-safety.ts, src/lib/format.ts
// and the Seedorf fixture (Requirements 5, 6, 7, 10, 13, 14, 15, 16; F3, F4, F10, F12).

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import * as calendarLogic from "../src/lib/calendar-logic.ts";
import {
	addDaysToDateKey,
	addMonthsToMonthKey,
	countUpcomingByFeed,
	filterPreparedDates,
	findSmallestCoveringFeed,
	getBerlinDateKey,
	getDisplayDay,
	getEffectiveEndOn,
	getIsoWeekday,
	getMonthGrid,
	getWeekendRange,
	groupPreparedDatesLimited,
	isMultiDayDate,
	normalizeSearchText,
	prepareDateIndex,
} from "../src/lib/calendar-logic.ts";
import { describeChange, formatDateTimeRange, formatMultiDayUntil } from "../src/lib/format.ts";
import { FIXTURE_NOW, generateFixture, TITLE_150_CHARS } from "./helpers/fixture.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const logicModuleUrl = new URL("../src/lib/calendar-logic.ts", import.meta.url).href;

function makeDate(overrides) {
	return {
		event: "10000000-0000-4000-8000-000000000001",
		title: "Standardtermin",
		summary: null,
		starts_on: "2026-05-15",
		starts_at: "2026-05-15T18:00:00+02:00",
		ends_at: null,
		ends_on: null,
		series: false,
		status: "confirmed",
		place: {
			name: "Bürgerhaus",
			address: "Hauptstraße 1",
			village: "seedorf",
			outside: false,
			lat: null,
			lon: null,
		},
		category: "vereine",
		organiser: "Ortsverein",
		feeds: ["alles", "vereine", "seedorf"],
		source: {
			id: "gemeinde",
			name: "Gemeinde Seedorf",
			url: "https://quellen.seedorf.invalid/t/1",
		},
		further_sources: [],
		change: null,
		corrected: [],
		read_by_model: false,
		licence: null,
		council_meeting: null,
		updated_at: "2026-05-15T08:00:00+02:00",
		...overrides,
	};
}

test("F4: unused legacy helpers (filterDates, groupDatesByDay) are removed from calendar-logic.ts", () => {
	assert.equal("filterDates" in calendarLogic, false, "unused filterDates must be removed");
	assert.equal("groupDatesByDay" in calendarLogic, false, "unused groupDatesByDay must be removed");
});

test("F10 + Req 13: Europe/Berlin calculations stay identical under Pacific/Auckland and America/Los_Angeles TZ across both DST switches and year turn", () => {
	const script = `
		import assert from "node:assert/strict";
		import {
			addDaysToDateKey,
			addMonthsToMonthKey,
			filterPreparedDates,
			getBerlinDateKey,
			getBerlinTimeHHMM,
			getWeekendRange,
			prepareDateIndex,
		} from ${JSON.stringify(logicModuleUrl)};

		// Turn of year: 23:30 UTC on 31 Dec 2026 is 00:30 on 1 Jan 2027 in Europe/Berlin.
		assert.equal(getBerlinDateKey("2026-12-31T23:30:00Z"), "2027-01-01");
		assert.equal(getBerlinTimeHHMM("2026-12-31T23:30:00Z"), "00:30");
		assert.equal(getBerlinDateKey("2026-12-31T22:30:00Z"), "2026-12-31");
		assert.equal(getBerlinTimeHHMM("2026-12-31T22:30:00Z"), "23:30");

		// Spring-forward DST (Sun 2026-03-29): 00:30Z=01:30 CET, 01:30Z=03:30 CEST.
		assert.equal(getBerlinDateKey("2026-03-29T00:30:00Z"), "2026-03-29");
		assert.equal(getBerlinTimeHHMM("2026-03-29T00:30:00Z"), "01:30");
		assert.equal(getBerlinTimeHHMM("2026-03-29T01:30:00Z"), "03:30");
		assert.equal(addDaysToDateKey("2026-03-29", 1), "2026-03-30");
		assert.deepEqual(getWeekendRange("2026-03-27"), { startKey: "2026-03-28", endKey: "2026-03-29" });

		// Fall-back DST (Sun 2026-10-25): 00:30Z=02:30 CEST, 01:30Z=02:30 CET, 02:30Z=03:30 CET.
		assert.equal(getBerlinTimeHHMM("2026-10-25T00:30:00Z"), "02:30");
		assert.equal(getBerlinTimeHHMM("2026-10-25T01:30:00Z"), "02:30");
		assert.equal(getBerlinTimeHHMM("2026-10-25T02:30:00Z"), "03:30");
		assert.equal(addDaysToDateKey("2026-10-25", 1), "2026-10-26");
		assert.deepEqual(getWeekendRange("2026-10-23"), { startKey: "2026-10-24", endKey: "2026-10-25" });

		// Filter over spring-forward weekend & month boundary.
		const sample = [
			{ event: "sat", title: "Samstag", summary: null, starts_on: "2026-03-28", starts_at: "2026-03-28T10:00:00+01:00", ends_at: null, ends_on: null, series: false, status: "confirmed", place: null, category: "vereine", organiser: null, feeds: ["alles"], source: { id: "s1", name: "S1", url: "https://e.invalid" }, further_sources: [], change: null, corrected: [], read_by_model: false, licence: null, council_meeting: null, updated_at: "2026-03-25T08:00:00+01:00" },
			{ event: "sun", title: "Sonntag DST", summary: null, starts_on: "2026-03-29", starts_at: "2026-03-29T01:30:00Z", ends_at: null, ends_on: null, series: false, status: "confirmed", place: null, category: "vereine", organiser: null, feeds: ["alles"], source: { id: "s1", name: "S1", url: "https://e.invalid" }, further_sources: [], change: null, corrected: [], read_by_model: false, licence: null, council_meeting: null, updated_at: "2026-03-25T08:00:00+01:00" },
			{ event: "apr", title: "April", summary: null, starts_on: "2026-04-01", starts_at: "2026-04-01T10:00:00+02:00", ends_at: null, ends_on: null, series: false, status: "confirmed", place: null, category: "vereine", organiser: null, feeds: ["alles"], source: { id: "s1", name: "S1", url: "https://e.invalid" }, further_sources: [], change: null, corrected: [], read_by_model: false, licence: null, council_meeting: null, updated_at: "2026-03-25T08:00:00+01:00" },
		];
		const idx = prepareDateIndex(sample, "2026-03-27", {});
		assert.deepEqual(
			filterPreparedDates(idx, { q: "", zeit: "wochenende", ort: "", art: "", quelle: "" }, "2026-03-27").map((e) => e.date.event),
			["sat", "sun"],
		);
		assert.deepEqual(
			filterPreparedDates(idx, { q: "", zeit: "monat", ort: "", art: "", quelle: "" }, "2026-03-27").map((e) => e.date.event),
			["sat", "sun"],
		);
		assert.equal(addMonthsToMonthKey("2026-12", 1), "2027-01");
		assert.equal(addMonthsToMonthKey("2027-01", -1), "2026-12");
	`;

	for (const tz of ["Pacific/Auckland", "America/Los_Angeles", "UTC", "Europe/Berlin"]) {
		const res = spawnSync(process.execPath, ["--input-type=module", "-e", script], {
			cwd: here,
			env: { ...process.env, TZ: tz },
			encoding: "utf8",
		});
		assert.equal(res.status, 0, `TZ=${tz} failed:\n${res.stdout}\n${res.stderr}`);
	}
});

test("Weekend range and Monday-first month grid handle month and year boundaries", () => {
	assert.deepEqual(getWeekendRange("2026-05-15"), { startKey: "2026-05-16", endKey: "2026-05-17" });
	assert.deepEqual(getWeekendRange("2026-05-17"), { startKey: "2026-05-17", endKey: "2026-05-17" });
	assert.deepEqual(getWeekendRange("2026-10-28"), { startKey: "2026-10-31", endKey: "2026-11-01" });
	assert.deepEqual(getWeekendRange("2026-12-30"), { startKey: "2027-01-02", endKey: "2027-01-03" });
	assert.deepEqual(getWeekendRange("2027-01-02"), { startKey: "2027-01-02", endKey: "2027-01-03" });
	assert.equal(addDaysToDateKey("2028-02-28", 1), "2028-02-29");
	assert.equal(addMonthsToMonthKey("2026-12", 1), "2027-01");
	assert.equal(addMonthsToMonthKey("2027-01", -1), "2026-12");

	const may2026 = getMonthGrid("2026-05");
	assert.equal(may2026.length, 5);
	for (const week of may2026) {
		assert.equal(week.length, 7);
		assert.equal(getIsoWeekday(week[0].dateKey), 1);
		assert.equal(getIsoWeekday(week[6].dateKey), 7);
	}
	assert.equal(may2026[0][4].dateKey, "2026-05-01");
	assert.equal(may2026[0][4].inCurrentMonth, true);
	assert.equal(may2026[0][0].dateKey, "2026-04-27");
	assert.equal(may2026[0][0].inCurrentMonth, false);
});

test("F12: a date ending at midnight 00:00 counts as one day and is past the next morning", () => {
	const midnightEnd = makeDate({
		event: "mid-1",
		title: "Abendkonzert bis Mitternacht",
		starts_on: "2026-05-15",
		starts_at: "2026-05-15T20:00:00+02:00",
		ends_at: "2026-05-16T00:00:00+02:00",
		ends_on: null,
	});
	assert.equal(getEffectiveEndOn(midnightEnd), "2026-05-15");
	assert.equal(isMultiDayDate(midnightEnd), false);
	assert.equal(getDisplayDay(midnightEnd, "2026-05-15"), "2026-05-15");
	assert.equal(getDisplayDay(midnightEnd, "2026-05-16"), null);
	assert.equal(formatMultiDayUntil(midnightEnd, "de", 2026), null);
	assert.equal(formatDateTimeRange(midnightEnd, "de"), "20:00–00:00");

	// A date continuing past midnight (01:30) still spans into the next day.
	const afterMidnight = makeDate({
		event: "mid-2",
		starts_on: "2026-05-15",
		starts_at: "2026-05-15T20:00:00+02:00",
		ends_at: "2026-05-16T01:30:00+02:00",
		ends_on: null,
	});
	assert.equal(getEffectiveEndOn(afterMidnight), "2026-05-16");
	assert.equal(isMultiDayDate(afterMidnight), true);
	assert.equal(getDisplayDay(afterMidnight, "2026-05-16"), "2026-05-16");
});

test("F4: prepareDateIndex, filterPreparedDates and groupPreparedDatesLimited return exact ordered event IDs for every filter and sort rule", () => {
	const today = "2026-05-15"; // Friday
	const villageLabels = { seedorf: "Seedorf", kuestenblick: "Küstenblick", waldhausen: "Waldhausen" };
	const dataset = [
		// Past date (must be omitted when includePast=false)
		makeDate({ event: "e-past", title: "Gestern", starts_on: "2026-05-14", starts_at: "2026-05-14T18:00:00+02:00" }),
		// Today: intentionally unsorted input to verify untimed -> time asc -> German title asc -> event asc
		makeDate({
			event: "e-t-late",
			title: "Zentrumstreff",
			starts_on: "2026-05-15",
			starts_at: "2026-05-15T19:00:00+02:00",
			source: { id: "verein", name: "Heimatverein", url: "https://e.invalid/1" },
			category: "vereine",
			place: { name: "Dorfkrug", address: null, village: "seedorf", outside: false, lat: null, lon: null },
		}),
		makeDate({
			event: "e-t-early-b",
			title: "Bürgerdialog",
			starts_on: "2026-05-15",
			starts_at: "2026-05-15T14:00:00+02:00",
			source: { id: "gemeinde", name: "Gemeinde Seedorf", url: "https://e.invalid/2" },
			category: "rathaus",
			place: { name: "Rathaus", address: null, village: "seedorf", outside: false, lat: null, lon: null },
		}),
		makeDate({
			event: "e-t-early-a",
			title: "Ärger mit Straßenbau",
			starts_on: "2026-05-15",
			starts_at: "2026-05-15T14:00:00+02:00",
			source: { id: "gemeinde", name: "Gemeinde Seedorf", url: "https://e.invalid/3" },
			category: "rathaus",
			place: { name: "Rathaus", address: null, village: "seedorf", outside: false, lat: null, lon: null },
		}),
		makeDate({
			event: "e-t-untimed",
			title: "Ganztagsmarkt",
			starts_on: "2026-05-14",
			starts_at: null,
			ends_on: "2026-05-17",
			source: { id: "kultur", name: "Kulturkreis", url: "https://e.invalid/4" },
			category: "veranstaltungen",
			place: { name: "Marktplatz", address: null, village: "kuestenblick", outside: false, lat: null, lon: null },
		}),
		// Saturday (tomorrow & weekend)
		makeDate({
			event: "e-sat",
			title: "Küstenputztag",
			starts_on: "2026-05-16",
			starts_at: "2026-05-16T10:00:00+02:00",
			source: { id: "sport", name: "SV Waldhausen", url: "https://e.invalid/5" },
			category: "sport",
			organiser: "Förderkreis Küste",
			place: {
				name: "Strandpromenade",
				address: "Seestraße 4",
				village: "kuestenblick",
				outside: false,
				lat: null,
				lon: null,
			},
		}),
		// Later in May (in current month, not weekend)
		makeDate({
			event: "e-may",
			title: "Maiabend",
			starts_on: "2026-05-26",
			starts_at: "2026-05-26T18:30:00+02:00",
			source: { id: "kultur", name: "Kulturkreis", url: "https://e.invalid/6" },
			category: "veranstaltungen",
			place: { name: "Scheune", address: null, village: "waldhausen", outside: false, lat: null, lon: null },
		}),
		// Next month (June)
		makeDate({
			event: "e-jun",
			title: "Sommerfest",
			starts_on: "2026-06-05",
			starts_at: "2026-06-05T15:00:00+02:00",
			source: { id: "verein", name: "Heimatverein", url: "https://e.invalid/7" },
			category: "vereine",
			place: { name: "Festwiese", address: null, village: "waldhausen", outside: false, lat: null, lon: null },
		}),
	];

	const prepared = prepareDateIndex(dataset, today, villageLabels);
	const ids = (filters) => filterPreparedDates(prepared, filters, today, false).map((e) => e.date.event);

	// All upcoming in exact sort order (day asc, untimed first, time asc, de collator title asc).
	assert.deepEqual(ids({ q: "", zeit: "all", ort: "", art: "", quelle: "" }), [
		"e-t-untimed",
		"e-t-early-a",
		"e-t-early-b",
		"e-t-late",
		"e-sat",
		"e-may",
		"e-jun",
	]);

	// Time filters: heute, wochenende, monat.
	assert.deepEqual(ids({ q: "", zeit: "heute", ort: "", art: "", quelle: "" }), [
		"e-t-untimed",
		"e-t-early-a",
		"e-t-early-b",
		"e-t-late",
	]);
	assert.deepEqual(ids({ q: "", zeit: "wochenende", ort: "", art: "", quelle: "" }), ["e-t-untimed", "e-sat"]);
	assert.deepEqual(ids({ q: "", zeit: "monat", ort: "", art: "", quelle: "" }), [
		"e-t-untimed",
		"e-t-early-a",
		"e-t-early-b",
		"e-t-late",
		"e-sat",
		"e-may",
	]);

	// Village, category, source, umlaut search & combined filters.
	assert.deepEqual(ids({ q: "", zeit: "all", ort: "kuestenblick", art: "", quelle: "" }), ["e-t-untimed", "e-sat"]);
	assert.deepEqual(ids({ q: "", zeit: "all", ort: "", art: "rathaus", quelle: "" }), ["e-t-early-a", "e-t-early-b"]);
	assert.deepEqual(ids({ q: "", zeit: "all", ort: "", art: "", quelle: "verein" }), ["e-t-late", "e-jun"]);
	assert.deepEqual(ids({ q: "kuesten seestrasse", zeit: "all", ort: "", art: "", quelle: "" }), ["e-sat"]);
	assert.deepEqual(
		ids({ q: "aerger strassenbau", zeit: "heute", ort: "seedorf", art: "rathaus", quelle: "gemeinde" }),
		["e-t-early-a"],
	);

	// Grouping preserves exact order, today/tomorrow flags, and pagination limit.
	const allFiltered = filterPreparedDates(prepared, { q: "", zeit: "all", ort: "", art: "", quelle: "" }, today, false);
	const groups = groupPreparedDatesLimited(allFiltered, today, 5);
	assert.deepEqual(
		groups.map((g) => ({
			dayKey: g.dayKey,
			isToday: g.isToday,
			isTomorrow: g.isTomorrow,
			events: g.dates.map((d) => d.event),
		})),
		[
			{
				dayKey: "2026-05-15",
				isToday: true,
				isTomorrow: false,
				events: ["e-t-untimed", "e-t-early-a", "e-t-early-b", "e-t-late"],
			},
			{ dayKey: "2026-05-16", isToday: false, isTomorrow: true, events: ["e-sat"] },
		],
	);

	// Normalization & untimed formatting.
	assert.equal(normalizeSearchText("Küstenputztag in Küstenblick"), "kuestenputztag in kuestenblick");
	assert.equal(normalizeSearchText("Bürgerhaus Seestraße"), "buergerhaus seestrasse");
	assert.equal(formatDateTimeRange(dataset[4], "de"), "ohne Uhrzeit");
	assert.equal(formatDateTimeRange(dataset[4], "en"), "no time given");
});

test("Smallest covering feed uses d.feeds strictly and reports when a feed holds more", () => {
	const fixture = generateFixture(FIXTURE_NOW);
	const todayKey = getBerlinDateKey(FIXTURE_NOW);
	const prepared = prepareDateIndex(fixture.dates.dates, todayKey, {});
	const upcoming = prepared.filter((e) => e.displayDay !== null).map((e) => e.date);
	const counts = countUpcomingByFeed(upcoming);

	const kreistagOnly = upcoming.filter((d) => d.category === "kreistag");
	const exact = findSmallestCoveringFeed(kreistagOnly, upcoming, fixture.feeds.feeds, counts);
	assert.ok(exact);
	assert.equal(exact.feed.slug, "kreistag");
	assert.equal(exact.holdsMore, false);

	const narrow = upcoming.filter((d) => d.place?.village === "waldhausen" && d.category === "rathaus");
	assert.equal(narrow.length, 1);
	const superset = findSmallestCoveringFeed(narrow, upcoming, fixture.feeds.feeds, counts);
	assert.ok(superset);
	assert.equal(superset.holdsMore, true);
	assert.ok(superset.feedUpcomingCount > narrow.length);

	assert.equal(findSmallestCoveringFeed(upcoming, upcoming, fixture.feeds.feeds, counts), null);
});

test("Requirement 16 fixture contains every required scenario relative to fixed now", () => {
	const fixture = generateFixture(FIXTURE_NOW);
	const dates = fixture.dates.dates;
	const sources = fixture.sources.sources;
	const villages = new Set(dates.map((d) => d.place?.village).filter(Boolean));

	assert.equal(villages.size, 4, "4 villages");
	assert.equal(sources.length, 6, "6 sources");
	assert.ok(dates.length >= 40 && dates.length <= 45, `about 40 dates (got ${dates.length})`);

	const byEvent = new Map();
	for (const d of dates) byEvent.set(d.event, (byEvent.get(d.event) ?? 0) + 1);
	assert.ok(
		[...byEvent.values()].some((c) => c >= 3),
		"has a series",
	);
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
	assert.ok(changed?.change && describeChange(changed, changed.change, "de").length >= 2);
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
	assert.equal(TITLE_150_CHARS.length, 150);
	assert.ok(
		dates.some((d) => d.title.length === 150),
		"has 150-character title",
	);
	assert.ok(
		sources.some((s) => s.stale === true),
		"has stale source",
	);
	assert.equal(dates.filter((d) => d.starts_on.startsWith("2026-07-")).length, 0, "July 2026 is empty");
	assert.ok(
		sources.some((s) => s.licence !== null),
		"has source with own licence",
	);
});

test("L1: decomposed NFD umlauts match NFC and ASCII umlaut queries", () => {
	const nfdTitle = "Märchenstunde".normalize("NFD");
	assert.notEqual(nfdTitle, "Märchenstunde");
	assert.equal(normalizeSearchText(nfdTitle), "maerchenstunde");

	const idx = prepareDateIndex([makeDate({ event: "nfd-1", title: nfdTitle })], "2026-05-15", {});
	for (const q of ["Märchen", "maerchen", "Märchen".normalize("NFD")]) {
		const hits = filterPreparedDates(idx, { q, zeit: "all", ort: "", art: "", quelle: "" }, "2026-05-15");
		assert.deepEqual(
			hits.map((e) => e.date.event),
			["nfd-1"],
			`query ${JSON.stringify(q)} must match NFD title`,
		);
	}
});

test("L5: buildMonthDayMap places multi-day events into every spanned cell of the month grid", () => {
	assert.equal(typeof calendarLogic.buildMonthDayMap, "function", "buildMonthDayMap must live in calendar-logic.ts");
	assert.equal(typeof calendarLogic.monthHasDates, "function", "monthHasDates must live in calendar-logic.ts");

	const fixture = generateFixture(FIXTURE_NOW);
	const market = fixture.dates.dates.find((d) => d.title.includes("Frühlingsmarkt"));
	assert.ok(market);
	assert.equal(market.starts_on, "2026-05-14");
	assert.equal(market.ends_on, "2026-05-17");

	const weeks = getMonthGrid("2026-05");
	const byDay = calendarLogic.buildMonthDayMap(fixture.dates.dates, weeks);
	for (const dayKey of ["2026-05-14", "2026-05-15", "2026-05-16", "2026-05-17"]) {
		const cellEvents = (byDay.get(dayKey) ?? []).map((d) => d.event);
		assert.ok(cellEvents.includes(market.event), `multi-day market must appear in cell ${dayKey}`);
	}
	assert.equal(
		(byDay.get("2026-05-13") ?? []).some((d) => d.event === market.event),
		false,
	);
	assert.equal(
		(byDay.get("2026-05-18") ?? []).some((d) => d.event === market.event),
		false,
	);

	assert.equal(calendarLogic.monthHasDates(fixture.dates.dates, "2026-05"), true);
	assert.equal(calendarLogic.monthHasDates(fixture.dates.dates, "2026-07"), false);
});

test("a card's key names its date, not its object, and tells two dates in one slot apart", () => {
	const slot = { event: "a", starts_on: "2026-05-20", starts_at: "2026-05-20T17:00:00+02:00" };
	const untimed = { event: "a", starts_on: "2026-05-20", starts_at: null };
	const keys = (dates) => calendarLogic.keyedDates(dates).map((entry) => entry.key);
	const first = keys([slot, { ...slot }, untimed]);
	assert.equal(new Set(first).size, 3);
	assert.deepEqual(keys(structuredClone([slot, slot, untimed])), first);
});
