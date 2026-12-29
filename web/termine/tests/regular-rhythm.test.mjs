// Unit tests for Requirements 5, 6, 8, 10 and 15:
// rhythm in words (DE + EN), exception detection, month ordering, hit counts,
// URL persistence for regelmaessig, live schema guard, and hostile-title speed.

import assert from "node:assert/strict";
import { test } from "node:test";
import {
	parseFilterStateFromUrl,
	selectInitialSsrWindow,
	serializeFilterStateToUrl,
} from "../src/lib/calendar-logic.ts";
import {
	buildRegularEventSummaries,
	formatRegularHitCount,
	groupUpcomingByEventId,
	isRegularException,
	orderMonthDayDates,
	splitDayForCompactView,
} from "../src/lib/regular-events.ts";
import { formatNextShortDate, formatRegularRhythm } from "../src/lib/regular-rhythm.ts";
import { isValidLiveDateList } from "../src/lib/url-safety.ts";
import { FIXTURE_NOW, generateFixture } from "./helpers/fixture.mjs";

function berlinOffsetFor(startsOn) {
	// Europe/Berlin is +02:00 (CEST) from last Sunday of March (2026-03-29) to last Sunday of October (2026-10-25).
	return startsOn >= "2026-03-29" && startsOn < "2026-10-25" ? "+02:00" : "+01:00";
}

function mkDate(startsOn, startHHMM = null, endHHMM = null, extra = {}) {
	const offset = berlinOffsetFor(startsOn);
	return {
		event: extra.event ?? "10000000-0000-4000-8000-000000000001",
		title: extra.title ?? "Wochenmarkt Seedorf",
		summary: null,
		starts_on: startsOn,
		starts_at: startHHMM ? `${startsOn}T${startHHMM}:00${offset}` : null,
		ends_at: endHHMM ? `${startsOn}T${endHHMM}:00${offset}` : null,
		ends_on: null,
		series: true,
		regular: extra.regular ?? true,
		status: extra.status ?? "confirmed",
		place: extra.place ?? {
			name: "Marktplatz Seedorf",
			address: "Marktplatz 1",
			village: "seedorf",
			outside: false,
			lat: 54.17,
			lon: 10.55,
		},
		category: "veranstaltungen",
		tags: extra.tags ?? [],
		organiser: null,
		feeds: ["alles", "veranstaltungen"],
		source: { id: "kultur", name: "Kulturverein Seedorf", url: "https://quellen.seedorf.invalid/kultur" },
		further_sources: [],
		change: extra.change ?? null,
		corrected: [],
		read_by_model: false,
		licence: null,
		council_meeting: null,
		updated_at: "2026-05-15T08:00:00Z",
	};
}

test("Requirement 5: rhythm in words matches every DE and EN rule and example", () => {
	const today = "2026-05-15";

	// Single weekday with hour range: "donnerstags 8–12 Uhr" / "Thursdays 8 am–12 pm"
	const market = [mkDate("2026-05-21", "08:00", "12:00"), mkDate("2026-05-28", "08:00", "12:00")];
	assert.equal(formatRegularRhythm(market, today, "de"), "donnerstags 8–12 Uhr");
	assert.equal(formatRegularRhythm(market, today, "en"), "Thursdays 8 am–12 pm");

	// Two weekdays, same half-hour range: "mittwochs und samstags 14:30–15:30 Uhr"
	const tour = [
		mkDate("2026-05-20", "14:30", "15:30"),
		mkDate("2026-05-23", "14:30", "15:30"),
		mkDate("2026-05-27", "14:30", "15:30"),
	];
	assert.equal(formatRegularRhythm(tour, today, "de"), "mittwochs und samstags 14:30–15:30 Uhr");
	assert.equal(formatRegularRhythm(tour, today, "en"), "Wednesdays and Saturdays 2:30–3:30 pm");

	// Different times per weekday: "mittwochs 14:30 Uhr, samstags 11 Uhr"
	const diffTimes = [
		mkDate("2026-05-20", "14:30", null),
		mkDate("2026-05-23", "11:00", null),
		mkDate("2026-05-27", "14:30", null),
	];
	assert.equal(formatRegularRhythm(diffTimes, today, "de"), "mittwochs 14:30 Uhr, samstags 11 Uhr");
	assert.equal(formatRegularRhythm(diffTimes, today, "en"), "Wednesdays 2:30 pm, Saturdays 11 am");

	// Times varying within a weekday: weekdays alone.
	const varying = [
		mkDate("2026-05-20", "14:30", null),
		mkDate("2026-05-27", "16:00", null),
		mkDate("2026-05-23", "11:00", null),
	];
	assert.equal(formatRegularRhythm(varying, today, "de"), "mittwochs und samstags");
	assert.equal(formatRegularRhythm(varying, today, "en"), "Wednesdays and Saturdays");

	// Five or more weekdays: "täglich außer montags", "montags bis freitags", "täglich", else weekdays.
	// 2026-05-18 is Monday .. 2026-05-24 is Sunday.
	const all7 = [18, 19, 20, 21, 22, 23, 24].map((d) => mkDate(`2026-05-${d}`, "10:00", null));
	assert.equal(formatRegularRhythm(all7, today, "de"), "täglich 10 Uhr");
	assert.equal(formatRegularRhythm(all7, today, "en"), "daily 10 am");

	const exceptMon = [19, 20, 21, 22, 23, 24].map((d) => mkDate(`2026-05-${d}`, "09:00", "17:00"));
	assert.equal(formatRegularRhythm(exceptMon, today, "de"), "täglich außer montags 9–17 Uhr");
	assert.equal(formatRegularRhythm(exceptMon, today, "en"), "daily except Mondays 9 am–5 pm");

	const monToFri = [18, 19, 20, 21, 22].map((d) => mkDate(`2026-05-${d}`, "08:00", "16:00"));
	assert.equal(formatRegularRhythm(monToFri, today, "de"), "montags bis freitags 8–16 Uhr");
	assert.equal(formatRegularRhythm(monToFri, today, "en"), "Mondays to Fridays 8 am–4 pm");

	const tueToSat = [19, 20, 21, 22, 23].map((d) => mkDate(`2026-05-${d}`, "10:00", null));
	assert.equal(
		formatRegularRhythm(tueToSat, today, "de"),
		"dienstags, mittwochs, donnerstags, freitags und samstags 10 Uhr",
	);
	assert.equal(
		formatRegularRhythm(tueToSat, today, "en"),
		"Tuesdays, Wednesdays, Thursdays, Fridays and Saturdays 10 am",
	);

	// Next date > 14 days ahead: "ab 27. März" / "from 27 March".
	const farAhead = [mkDate("2026-03-27", "08:00", "12:00"), mkDate("2026-04-03", "08:00", "12:00")];
	assert.equal(formatRegularRhythm(farAhead, "2026-03-01", "de"), "freitags 8–12 Uhr, ab 27. März");
	assert.equal(formatRegularRhythm(farAhead, "2026-03-01", "en"), "Fridays 8 am–12 pm, from 27 March");

	// Within 14 days (exact boundary = 14 days): no "ab ..." suffix.
	const onBoundary = [mkDate("2026-03-15", "10:00", null)];
	assert.equal(formatRegularRhythm(onBoundary, "2026-03-01", "de"), "sonntags 10 Uhr");

	// Cancelled date is ignored when computing rhythm and earliest active day.
	const withCancelled = [
		mkDate("2026-05-19", "19:00", null, { status: "cancelled" }),
		mkDate("2026-05-21", "08:00", "12:00"),
	];
	assert.equal(formatRegularRhythm(withCancelled, today, "de"), "donnerstags 8–12 Uhr");

	// Short next-date format: "31.12." / "31 Dec".
	assert.equal(formatNextShortDate("2026-12-31", "de"), "31.12.");
	assert.equal(formatNextShortDate("2026-12-31", "en"), "31 Dec");
});

test("Requirements 6, 7, 8, 10: exceptions, compact split, month order, hit counts, URL state and schema guard", () => {
	const today = "2026-05-15";
	const cancelledNear = mkDate("2026-05-21", "08:00", "12:00", { status: "cancelled" });
	const withdrawnNear = mkDate("2026-05-29", "08:00", "12:00", { status: "withdrawn" }); // exact +14d
	const movedNear = mkDate("2026-05-22", "09:00", "12:00", {
		change: { at: "2026-05-14T10:00:00Z", starts_on: null, starts_at: "2026-05-22T08:00:00+02:00", place: null },
	});
	const cancelledFar = mkDate("2026-05-30", "08:00", "12:00", { status: "cancelled" }); // +15d
	const normalRegular = mkDate("2026-05-21", "08:00", "12:00");
	const nonRegular = mkDate("2026-05-21", "18:00", "20:00", { regular: false, title: "Konzert" });

	assert.equal(isRegularException(cancelledNear, today), true);
	assert.equal(isRegularException(withdrawnNear, today), true);
	assert.equal(isRegularException(movedNear, today), true);
	assert.equal(isRegularException(cancelledFar, today), false);
	assert.equal(isRegularException(normalRegular, today), false);
	assert.equal(isRegularException(nonRegular, today), false);

	// Compact split puts non-regular + 14-day exceptions in cards, normal regular in compactRegular.
	const split = splitDayForCompactView([normalRegular, nonRegular, cancelledNear], today);
	assert.equal(split.cards.length, 2);
	assert.equal(split.compactRegular.length, 1);

	// Month day ordering: non-regular dates FIRST, regular dates AFTER them.
	const ordered = orderMonthDayDates([normalRegular, nonRegular]);
	assert.equal(ordered[0].title, "Konzert");
	assert.equal(ordered[1].title, "Wochenmarkt Seedorf");

	// Hit count singular/plural forms in DE and EN.
	assert.equal(
		formatRegularHitCount({ locale: "de", otherCount: 99, regularEventCount: 3 }),
		"99 Termine und 3 regelmäßige Angebote",
	);
	assert.equal(
		formatRegularHitCount({ locale: "de", otherCount: 1, regularEventCount: 1 }),
		"1 Termin und 1 regelmäßiges Angebot",
	);
	assert.equal(formatRegularHitCount({ locale: "de", otherCount: 0, regularEventCount: 1 }), "1 regelmäßiges Angebot");
	assert.equal(formatRegularHitCount({ locale: "de", otherCount: 0, regularEventCount: 3 }), "3 regelmäßige Angebote");
	assert.equal(
		formatRegularHitCount({ locale: "en", otherCount: 99, regularEventCount: 3 }),
		"99 dates and 3 regular events",
	);
	assert.equal(
		formatRegularHitCount({ locale: "en", otherCount: 1, regularEventCount: 1 }),
		"1 date and 1 regular event",
	);
	assert.equal(formatRegularHitCount({ locale: "en", otherCount: 0, regularEventCount: 1 }), "1 regular event");
	assert.equal(formatRegularHitCount({ locale: "de", otherCount: 0, regularEventCount: 0 }), "Keine Termine");

	// Summary sorting by next date, then title; nextThreeDates capped at 3.
	const marketDates = ["2026-05-21", "2026-05-28", "2026-06-04", "2026-06-11"].map((day) =>
		mkDate(day, "08:00", "12:00", { event: "e-market", title: "Wochenmarkt" }),
	);
	const tourDates = ["2026-05-20", "2026-05-23", "2026-05-27", "2026-05-30"].map((day) =>
		mkDate(day, "14:30", "15:30", { event: "e-tour", title: "Seeführung" }),
	);
	const allReg = [...tourDates, ...marketDates];
	const summaries = buildRegularEventSummaries(allReg, groupUpcomingByEventId(allReg), today);
	assert.deepEqual(
		summaries.map((s) => s.title),
		["Seeführung", "Wochenmarkt"],
	);
	assert.equal(summaries[0].nextThreeDates.length, 3);
	assert.equal(summaries[1].nextThreeDates.length, 3);

	// URL persistence for regelmaessig=1.
	const parsed = parseFilterStateFromUrl("?regelmaessig=1&thema=musik", "2026-05");
	assert.equal(parsed.regelmaessig, true);
	assert.deepEqual(parsed.thema, ["musik"]);
	assert.equal(serializeFilterStateToUrl(parsed, "2026-05"), "?thema=musik&regelmaessig=1");
	assert.equal(serializeFilterStateToUrl({ ...parsed, regelmaessig: false }, "2026-05"), "?thema=musik");

	// Runtime DateList guard accepts omitted/boolean regular and rejects non-boolean.
	const fx = generateFixture(FIXTURE_NOW);
	assert.equal(isValidLiveDateList(fx.dates), true);
	const withBool = structuredClone(fx.dates);
	withBool.dates[0].regular = true;
	assert.equal(isValidLiveDateList(withBool), true);
	const withBad = structuredClone(fx.dates);
	withBad.dates[0].regular = "yes";
	assert.equal(isValidLiveDateList(withBad), false);

	// Linear time on hostile long title (< 2 seconds).
	const hostileTitle = "Wochenmarkt ".repeat(2000);
	const t0 = performance.now();
	const hostileDates = ["2026-05-21", "2026-05-28"].map((day) =>
		mkDate(day, "08:00", "12:00", { title: hostileTitle }),
	);
	const res = buildRegularEventSummaries(hostileDates, groupUpcomingByEventId(hostileDates), today);
	assert.equal(res.length, 1);
	assert.ok(performance.now() - t0 < 2000);
});

test("M1: withdrawn or cancelled-only regular events are omitted from the block instead of announced as next", () => {
	const today = "2026-05-15";

	// All coming dates withdrawn -> must NOT appear in block as "nächster".
	const endedMarket = ["2026-05-21", "2026-05-28", "2026-06-04"].map((day) =>
		mkDate(day, "08:00", "12:00", { event: "e-ended", title: "Beendeter Markt", status: "withdrawn" }),
	);
	assert.deepEqual(buildRegularEventSummaries(endedMarket, groupUpcomingByEventId(endedMarket), today), []);

	// "Monat" filter: only cancelled dates in the filtered window -> omitted from block even if later active dates exist.
	const activeLater = mkDate("2026-06-04", "08:00", "12:00", { event: "e-month", title: "Markt", status: "confirmed" });
	const cancelledThisMonth = mkDate("2026-05-21", "08:00", "12:00", {
		event: "e-month",
		title: "Markt",
		status: "cancelled",
	});
	assert.deepEqual(
		buildRegularEventSummaries([cancelledThisMonth], groupUpcomingByEventId([cancelledThisMonth, activeLater]), today),
		[],
	);
});

test("M3: daily and Mon–Fri shorthands are only emitted where actually true", () => {
	const today = "2026-05-15";
	const addDayKey = (start, delta) => {
		const [y, m, d] = start.split("-").map((v) => Number.parseInt(v, 10));
		return new Date(Date.UTC(y, m - 1, d + delta)).toISOString().slice(0, 10);
	};

	// Every 3, 6, or 8 days visits all 7 weekdays over weeks -> must NOT say "täglich" / "daily".
	for (const step of [3, 6, 8]) {
		const sparse = Array.from({ length: 14 }, (_, i) => mkDate(addDayKey("2026-05-18", i * step), "10:00", null));
		const de = formatRegularRhythm(sparse, today, "de");
		const en = formatRegularRhythm(sparse, today, "en");
		assert.doesNotMatch(de, /täglich/, `step=${step} must not claim täglich (got "${de}")`);
		assert.doesNotMatch(en, /daily/i, `step=${step} must not claim daily (got "${en}")`);
		assert.match(de, /montags.*sonntags.*10 Uhr/);
		assert.match(en, /Mondays.*Sundays.*10 am/);
	}

	// Weekly event rotating Monday to Friday across 5 weeks -> must NOT say "montags bis freitags" / "Mondays to Fridays".
	const rotatingMonFri = [
		mkDate("2026-05-18", "10:00", null), // Mon
		mkDate("2026-05-26", "10:00", null), // Tue (+8d)
		mkDate("2026-06-03", "10:00", null), // Wed (+8d)
		mkDate("2026-06-11", "10:00", null), // Thu (+8d)
		mkDate("2026-06-19", "10:00", null), // Fri (+8d)
	];
	assert.equal(
		formatRegularRhythm(rotatingMonFri, today, "de"),
		"montags, dienstags, mittwochs, donnerstags und freitags 10 Uhr",
	);
	assert.equal(
		formatRegularRhythm(rotatingMonFri, today, "en"),
		"Mondays, Tuesdays, Wednesdays, Thursdays and Fridays 10 am",
	);

	// Positive control: genuine daily-except-Monday over 3 weeks with 1 holiday skip still says "täglich außer montags".
	const realExceptMon = [];
	for (let i = 0; i < 21; i += 1) {
		const day = addDayKey("2026-05-18", i);
		const wd = new Date(`${day}T00:00:00Z`).getUTCDay(); // 1 = Mon
		if (wd === 1 || i === 10) continue;
		realExceptMon.push(mkDate(day, "09:00", "17:00"));
	}
	assert.equal(formatRegularRhythm(realExceptMon, today, "de"), "täglich außer montags 9–17 Uhr");
	assert.equal(formatRegularRhythm(realExceptMon, today, "en"), "daily except Mondays 9 am–5 pm");
});

test("L1: regular events sharing the same next day sort by title, not time", () => {
	const today = "2026-05-15";
	const zebra = mkDate("2026-05-21", "18:00", null, { event: "e-zebra", title: "Zebra-Treff" });
	const apfel = mkDate("2026-05-21", "20:00", null, { event: "e-apfel", title: "Apfel-Runde" });
	const sameDaySummaries = buildRegularEventSummaries([zebra, apfel], groupUpcomingByEventId([zebra, apfel]), today);
	assert.deepEqual(
		sameDaySummaries.map((s) => s.title),
		["Apfel-Runde", "Zebra-Treff"],
	);
});

test("L2: a regular date moved from inside 14 days to beyond them is still an exception", () => {
	const today = "2026-05-15";
	const movedOut = mkDate("2026-05-31", "08:00", "12:00", {
		change: { at: "2026-05-14T10:00:00Z", starts_on: "2026-05-18", starts_at: null, place: null },
	});
	assert.equal(isRegularException(movedOut, today), true);
});

function weekly(firstDay, count, startHHMM = "08:00", endHHMM = "12:00", extra = {}) {
	const [y, m, d] = firstDay.split("-").map(Number);
	return Array.from({ length: count }, (_, i) =>
		mkDate(new Date(Date.UTC(y, m - 1, d + 7 * i)).toISOString().slice(0, 10), startHHMM, endHHMM, extra),
	);
}

test("one moved date is no part of the rhythm, a second weekday is", () => {
	const today = "2026-05-15";
	// 20 Thursdays, the fourth held on the Wednesday before it.
	const market = weekly("2026-05-21", 20);
	market[3] = mkDate("2026-06-10", "08:00", "12:00");
	assert.equal(formatRegularRhythm(market, today, "de"), "donnerstags 8–12 Uhr");
	assert.equal(formatRegularRhythm(market, today, "en"), "Thursdays 8 am–12 pm");

	// The moved date's own time does not blur the usual one either.
	market[3] = mkDate("2026-06-10", "14:00", "18:00");
	assert.equal(formatRegularRhythm(market, today, "de"), "donnerstags 8–12 Uhr");

	// The far-ahead note names the next date, even if that one is the exception.
	const later = weekly("2026-07-02", 12);
	later[0] = mkDate("2026-07-01", "08:00", "12:00");
	assert.equal(formatRegularRhythm(later, today, "de"), "donnerstags 8–12 Uhr, ab 1. Juli");

	// Every second Saturday beside the weekly Wednesday is part of it.
	const tour = [
		...weekly("2026-05-20", 8, "14:30", "15:30"),
		...weekly("2026-05-23", 8, "14:30", "15:30").filter((_, i) => i % 2 === 0),
	].sort((a, b) => (a.starts_on < b.starts_on ? -1 : 1));
	assert.equal(formatRegularRhythm(tour, today, "de"), "mittwochs und samstags 14:30–15:30 Uhr");

	// One open Monday does not turn "täglich außer montags" into "täglich".
	const daily = Array.from({ length: 56 }, (_, i) =>
		mkDate(new Date(Date.UTC(2026, 4, 18 + i)).toISOString().slice(0, 10), "10:00", "17:00"),
	).filter((d) => new Date(`${d.starts_on}T00:00:00Z`).getUTCDay() !== 1 || d.starts_on === "2026-05-25");
	assert.equal(formatRegularRhythm(daily, today, "de"), "täglich außer montags 10–17 Uhr");

	// Few dates left, each weekday as common as the other: both are named.
	const last = [mkDate("2026-05-20", "08:00", "12:00"), mkDate("2026-05-28", "08:00", "12:00")];
	assert.equal(formatRegularRhythm(last, today, "de"), "mittwochs und donnerstags 8–12 Uhr");
});

test("the month links lead to every month after the window, also where only regular dates are left", () => {
	const market = weekly("2026-05-21", 40);
	const single = (day, i) =>
		mkDate(day, "19:00", null, { event: `2000000${i}-0000-4000-8000-000000000001`, regular: false });
	const others = [single("2026-05-20", 1), single("2026-06-02", 2)];

	const window = selectInitialSsrWindow([...others, ...market], "2026-05-15");
	// Window: 60 days, to 2026-07-14. The market runs to 2027-02-18.
	assert.deepEqual(window.moreMonths, [
		"2026-07",
		"2026-08",
		"2026-09",
		"2026-10",
		"2026-11",
		"2026-12",
		"2027-01",
		"2027-02",
	]);
	assert.equal(window.remainingUpcomingCount, 0);
	assert.equal(window.laterDateCount, market.filter((d) => d.starts_on > "2026-07-14").length);
	assert.equal(window.totalDateCount, 42);

	// A window cut after few days: list, regular dates and links share its last day.
	const crowded = Array.from({ length: 90 }, (_, i) =>
		single(new Date(Date.UTC(2026, 4, 16 + Math.floor(i / 5))).toISOString().slice(0, 10), i),
	);
	const cut = selectInitialSsrWindow([...crowded, ...market], "2026-05-15");
	const lastDay = "2026-05-27";
	assert.equal(cut.initialDates.filter((d) => !d.regular).at(-1).starts_on, lastDay);
	assert.deepEqual(
		cut.initialDates.filter((d) => d.regular).map((d) => d.starts_on),
		["2026-05-21"],
	);
	assert.equal(cut.moreMonths[0], "2026-05");
	assert.equal(cut.laterDateCount, 90 - 60 + 39);
});

test("typing a letter does not work the rhythm out again, a new day or new dates do", () => {
	let timesRead = 0;
	const market = weekly("2026-05-21", 20).map((d) => {
		const start = d.starts_at;
		return Object.defineProperty({ ...d }, "starts_at", {
			enumerable: true,
			get() {
				timesRead += 1;
				return start;
			},
		});
	});
	const byEvent = groupUpcomingByEventId(market);
	const rhythm = (dates, today) => buildRegularEventSummaries(dates, byEvent, today)[0].rhythm.de;

	assert.equal(rhythm(market, "2026-05-15"), "donnerstags 8–12 Uhr");
	const afterFirst = timesRead;
	assert.ok(afterFirst >= market.length, "the first time reads every date");

	assert.equal(rhythm(market.slice(3, 9), "2026-05-15"), "donnerstags 8–12 Uhr");
	assert.equal(timesRead, afterFirst, "a filter must not read the times again");

	assert.equal(rhythm(market, "2026-05-01"), "donnerstags 8–12 Uhr, ab 21. Mai");
	assert.ok(timesRead > afterFirst, "another day works it out anew");
});
