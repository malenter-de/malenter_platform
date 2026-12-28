// Unit tests for topic tag filtering, URL state, bilingual tag search, and live-data guard.

import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { copy } from "../src/copy/index.ts";
import {
	filterPreparedDates,
	isValidLiveDateList,
	parseFilterStateFromUrl,
	prepareDateIndex,
	selectInitialSsrWindow,
	serializeFilterStateToUrl,
} from "../src/lib/calendar-logic.ts";
import { buildTagMap, formatCorrectedFields, formatTagLabel, tagFilterRoute } from "../src/lib/format.ts";
import { FIXTURE_NOW, generateFixture } from "./helpers/fixture.mjs";

const TODAY = "2026-05-15";
const DEFAULT_MONTH = "2026-05";

test("URL state round-trips multi-select thema (comma and repeated params)", () => {
	const parsedComma = parseFilterStateFromUrl("?thema=musik,kinder&ort=seedorf", DEFAULT_MONTH);
	assert.deepEqual(parsedComma.thema, ["musik", "kinder"]);
	assert.equal(parsedComma.ort, "seedorf");

	const parsedRepeated = parseFilterStateFromUrl("?thema=musik&thema=kinder&thema=musik", DEFAULT_MONTH);
	assert.deepEqual(parsedRepeated.thema, ["musik", "kinder"]);

	const qs = serializeFilterStateToUrl(parsedComma, DEFAULT_MONTH);
	assert.equal(qs, "?ort=seedorf&thema=musik%2Ckinder");
	assert.deepEqual(parseFilterStateFromUrl(qs, DEFAULT_MONTH).thema, ["musik", "kinder"]);

	const emptyQs = serializeFilterStateToUrl(
		{ q: "", zeit: "all", ort: "", art: "", quelle: "", thema: [], ansicht: "liste", monat: DEFAULT_MONTH, tag: "" },
		DEFAULT_MONTH,
	);
	assert.equal(emptyQs, "");
});

test("filterPreparedDates matches ANY selected tag (OR) and combines with other filters (AND)", () => {
	const fx = generateFixture(FIXTURE_NOW);
	const prepared = prepareDateIndex(fx.dates.dates, TODAY, {}, fx.dates.texts, fx.dates.tags);

	const musikOnly = filterPreparedDates(
		prepared,
		{ q: "", zeit: "all", ort: "", art: "", quelle: "", thema: ["musik"] },
		TODAY,
	);
	const kinoOnly = filterPreparedDates(
		prepared,
		{ q: "", zeit: "all", ort: "", art: "", quelle: "", thema: ["kino"] },
		TODAY,
	);
	const both = filterPreparedDates(
		prepared,
		{ q: "", zeit: "all", ort: "", art: "", quelle: "", thema: ["musik", "kino"] },
		TODAY,
	);

	assert.ok(musikOnly.length > 0);
	assert.ok(kinoOnly.length > 0);
	const expectedIds = new Set([...musikOnly.map((e) => e.date.event), ...kinoOnly.map((e) => e.date.event)]);
	const gotIds = new Set(both.map((e) => e.date.event));
	assert.deepEqual(gotIds, expectedIds);

	// Empty tag selection on a tag with zero upcoming dates yields zero hits.
	const emptyTag = filterPreparedDates(
		prepared,
		{ q: "", zeit: "all", ort: "", art: "", quelle: "", thema: ["ausstellungen"] },
		TODAY,
	);
	assert.equal(emptyTag.length, 0);
});

test("Search finds tagged events by tag name in both German and English (umlauts folded)", () => {
	const tags = [
		{ slug: "musik", name: { de: "Musik", en: "Music" } },
		{ slug: "fuehrungen-natur", name: { de: "Führungen und Natur", en: "Guided tours and nature" } },
	];
	const base = generateFixture(FIXTURE_NOW).dates.dates[1];
	const dates = [
		{ ...base, event: "20000000-0000-4000-8000-000000000001", title: "Abend im Kurpark", tags: ["musik"] },
		{ ...base, event: "20000000-0000-4000-8000-000000000002", title: "Spaziergang am See", tags: ["fuehrungen-natur"] },
	];
	const prepared = prepareDateIndex(dates, TODAY, {}, [], tags);

	for (const query of ["Musik", "music", "MUSIK"]) {
		const hits = filterPreparedDates(prepared, { q: query, zeit: "all", ort: "", art: "", quelle: "" }, TODAY);
		assert.deepEqual(
			hits.map((h) => h.date.event),
			["20000000-0000-4000-8000-000000000001"],
			`search for ${JSON.stringify(query)} must find event tagged musik`,
		);
	}
	for (const query of ["Führungen", "Fuehrungen", "Guided tours", "nature"]) {
		const hits = filterPreparedDates(prepared, { q: query, zeit: "all", ort: "", art: "", quelle: "" }, TODAY);
		assert.deepEqual(
			hits.map((h) => h.date.event),
			["20000000-0000-4000-8000-000000000002"],
			`search for ${JSON.stringify(query)} must find event tagged fuehrungen-natur`,
		);
	}
});

test("isValidLiveDateList accepts dates.json with or without optional tags and rejects malformed tags", () => {
	const fx = generateFixture(FIXTURE_NOW);
	assert.equal(isValidLiveDateList(fx.dates), true);

	const withoutTags = structuredClone(fx.dates);
	delete withoutTags.tags;
	for (const d of withoutTags.dates) delete d.tags;
	assert.equal(isValidLiveDateList(withoutTags), true);

	const badTopTag = structuredClone(fx.dates);
	badTopTag.tags = [{ slug: "", name: { de: "Musik", en: "Music" } }];
	assert.equal(isValidLiveDateList(badTopTag), false);

	const badDateTag = structuredClone(fx.dates);
	badDateTag.dates[0].tags = [123];
	assert.equal(isValidLiveDateList(badDateTag), false);
});

test("selectInitialSsrWindow collects fullUpcomingTagSlugs and excludes past-only tags", () => {
	const fx = generateFixture(FIXTURE_NOW);
	// Add a past-only date carrying "ausstellungen": must NOT appear in fullUpcomingTagSlugs.
	const past = structuredClone(fx.dates.dates[0]);
	past.starts_on = "2026-05-01";
	past.starts_at = "2026-05-01T18:00:00+02:00";
	past.ends_on = null;
	past.ends_at = null;
	past.tags = ["ausstellungen"];
	fx.dates.dates.push(past);

	const win = selectInitialSsrWindow(fx.dates.dates, TODAY);
	assert.equal(win.fullUpcomingTagSlugs.includes("ausstellungen"), false);
	assert.equal(win.fullUpcomingTagSlugs.includes("kino"), true);
	assert.equal(win.fullUpcomingTagSlugs.includes("politik"), true);
});

test("tag formatting and filter routes work cleanly in DE and EN", () => {
	const map = buildTagMap([{ slug: "essen-maerkte", name: { de: "Essen und Märkte", en: "Food and markets" } }]);
	assert.equal(formatTagLabel("essen-maerkte", "de", map), "Essen und Märkte");
	assert.equal(formatTagLabel("essen-maerkte", "en", map), "Food and markets");
	assert.equal(formatTagLabel("unknown-slug", "de", map), "Unknown Slug");
	assert.equal(tagFilterRoute("de", "musik"), "/?thema=musik");
	assert.equal(tagFilterRoute("en", "musik"), "/en/?thema=musik");
	assert.equal(formatCorrectedFields(["tags"], "de"), "Themen");
	assert.equal(formatCorrectedFields(["tags"], "en"), "topics");
});

test("L4: every tag/topic copy key in de.ts and en.ts is used in web/termine/src", () => {
	const srcRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../src");
	const chunks = [];
	const walk = (dir) => {
		for (const entry of readdirSync(dir, { withFileTypes: true })) {
			const full = path.join(dir, entry.name);
			if (entry.isDirectory()) {
				if (entry.name !== "copy") walk(full);
			} else {
				chunks.push(readFileSync(full, "utf8"));
			}
		}
	};
	walk(srcRoot);
	const allSrc = chunks.join("\n");

	for (const locale of ["de", "en"]) {
		for (const [section, obj] of Object.entries(copy[locale])) {
			if (typeof obj !== "object" || obj === null) continue;
			for (const key of Object.keys(obj)) {
				if (!/tag|topic/i.test(key)) continue;
				assert.ok(
					allSrc.includes(`.${key}`),
					`Unused copy key copy.${locale}.${section}.${key} must be used or removed`,
				);
			}
		}
	}
});
