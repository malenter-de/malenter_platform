// Unit tests for event description text formatting, linkification safety, search ranking,
// JSON-LD description, licences and backward-compatible DateList validation.

import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { resolveFlexibleLicence as resolveCalendarLicence } from "web-shared/licences";
import {
	filterPreparedDates,
	groupPreparedDatesLimited,
	isValidLiveDateList,
	prepareDateIndex,
} from "../src/lib/calendar-logic.ts";
import { buildEventJsonLd } from "../src/lib/format.ts";
import {
	buildEventTextMap,
	buildTextPreview,
	findEventText,
	linkifyPlainText,
	mayExcerptEventText,
} from "../src/lib/text-format.ts";
import { FIXTURE_NOW, generateFixture } from "./helpers/fixture.mjs";

describe("Event description plain-text linkifier and preview", () => {
	it("keeps paragraphs and line breaks, linkifying only safe http(s) URLs", () => {
		const input = [
			"Erster Absatz mit https://kultur.seedorf.invalid/info?a=1&b=2.",
			"Zweite Zeile (siehe http://vereine.seedorf.invalid/pfad).",
			"",
			"Keine Links: javascript:alert(1), data:text/html,<h1>x</h1>, mailto:a@b.invalid, tel:+491234, www.seedorf.invalid.",
			"Kein HTML: <script>alert(1)</script> <img src=x onerror=alert(1)> &#60;script&#62; <scr<script>ipt>.",
		].join("\n");

		const paragraphs = linkifyPlainText(input);
		assert.equal(paragraphs.length, 2);
		assert.equal(paragraphs[0].lines.length, 2);
		assert.equal(paragraphs[1].lines.length, 2);

		const allLinks = paragraphs.flatMap((p) => p.lines.flat()).filter((s) => s.kind === "link");
		assert.deepEqual(
			allLinks.map((s) => s.href),
			["https://kultur.seedorf.invalid/info?a=1&b=2", "http://vereine.seedorf.invalid/pfad"],
		);
		// Trailing period and closing paren stay ordinary text, not inside href.
		assert.equal(paragraphs[0].lines[0].at(-1)?.kind, "text");
		assert.equal(paragraphs[0].lines[0].at(-1)?.value, ".");
		assert.equal(paragraphs[0].lines[1].at(-1)?.value, ").");

		// Second paragraph has zero links — all dangerous schemes and markup remain literal text.
		const p2Links = paragraphs[1].lines.flat().filter((s) => s.kind === "link");
		assert.equal(p2Links.length, 0);
	});

	it("flattens and cuts long text previews cleanly at word boundaries", () => {
		assert.equal(buildTextPreview("Kurz.\n\nZweiter Absatz."), "Kurz. Zweiter Absatz.");
		const longText = "Wort ".repeat(120).trim();
		const preview = buildTextPreview(longText, 120);
		assert.ok(preview.length <= 120);
		assert.ok(preview.endsWith("…"));
	});

	it("builds text lookup maps and resolves case-insensitive event ids", () => {
		const texts = [
			{
				event: "10000000-0000-4000-8000-000000000004",
				text: "Beschreibungstext.",
				source: { id: "kultur", name: "Kulturverein", url: "https://kultur.seedorf.invalid/" },
				licence: "CC-BY-SA-4.0",
			},
		];
		const map = buildEventTextMap(texts);
		assert.equal(map.get("10000000-0000-4000-8000-000000000004")?.text, "Beschreibungstext.");
		assert.equal(findEventText(texts, "10000000-0000-4000-8000-000000000004")?.licence, "CC-BY-SA-4.0");
		assert.equal(
			findEventText(texts, "10000000-0000-4000-8000-000000000004".toUpperCase())?.text,
			"Beschreibungstext.",
		);
		assert.equal(findEventText(undefined, "10000000-0000-4000-8000-000000000004"), null);
	});
});

describe("Search over event texts and title-first ranking", () => {
	const mkDate = (event, title, startsOn) => ({
		event,
		title,
		summary: null,
		starts_on: startsOn,
		starts_at: `${startsOn}T18:00:00+02:00`,
		ends_at: null,
		ends_on: null,
		series: false,
		status: "confirmed",
		place: { name: "Bürgerhaus", address: null, village: "seedorf", outside: false },
		category: "veranstaltungen",
		organiser: "Kulturverein",
		feeds: ["alles", "veranstaltungen"],
		source: { id: "kultur", name: "Kulturverein", url: "https://kultur.seedorf.invalid/1" },
		further_sources: [],
		change: null,
		corrected: [],
		read_by_model: false,
		licence: null,
		council_meeting: null,
		updated_at: FIXTURE_NOW,
	});

	it("finds words in description text and ranks title hits strictly before text-only hits", () => {
		const dates = [
			mkDate("e-text-day1", "Sommerabend am See", "2026-05-16"),
			mkDate("e-title-day1", "Laternenlauf für Kinder", "2026-05-16"),
			mkDate("e-title-day2", "Großer Laternenlauf durch den Wald", "2026-05-18"),
			mkDate("e-text-day1b", "Dorffest am Hafen", "2026-05-16"),
		];
		const texts = [
			{
				event: "e-text-day1",
				text: "Zum Abschluss gibt es einen Laternenlauf rund um den Steg.",
				source: dates[0].source,
				licence: null,
			},
			{
				event: "e-text-day1b",
				text: "Mit Fackeln, Musik und kleinem Laternenlauf ab 20 Uhr.",
				source: dates[3].source,
				licence: null,
			},
		];

		const index = prepareDateIndex(dates, "2026-05-15", {}, texts);
		const hits = filterPreparedDates(
			index,
			{ q: "Laternenlauf", zeit: "all", ort: "", art: "", quelle: "" },
			"2026-05-15",
		);
		assert.deepEqual(
			hits.map((h) => h.date.event),
			["e-title-day1", "e-title-day2", "e-text-day1b", "e-text-day1"],
		);

		// Day grouping assigns distinct groupKeys even when 2026-05-16 appears before and after 2026-05-18.
		const groups = groupPreparedDatesLimited(hits, "2026-05-15", 60);
		assert.equal(groups.length, 3);
		assert.equal(new Set(groups.map((g) => g.groupKey)).size, 3);
	});

	it("supports umlaut/ASCII search in texts and multi-word queries spanning title and text", () => {
		const dates = [mkDate("e-1", "Konzert im Park", "2026-05-16")];
		const texts = [
			{
				event: "e-1",
				text: "Es spielen Streicherinnen und Streicher aus Lübeck.",
				source: dates[0].source,
				licence: null,
			},
		];
		const index = prepareDateIndex(dates, "2026-05-15", {}, texts);
		const hits = filterPreparedDates(
			index,
			{ q: "konzert luebeck", zeit: "all", ort: "", art: "", quelle: "" },
			"2026-05-15",
		);
		assert.equal(hits.length, 1);
		assert.equal(hits[0].date.event, "e-1");
	});
});

describe("Backward compatibility, JSON-LD and licences", () => {
	it("accepts old DateList without texts and rejects malformed texts entries", () => {
		const bundle = generateFixture(FIXTURE_NOW);
		assert.equal(isValidLiveDateList(bundle.dates), true);

		const withoutTexts = { ...bundle.dates };
		delete withoutTexts.texts;
		assert.equal(isValidLiveDateList(withoutTexts), true);

		assert.equal(isValidLiveDateList({ ...bundle.dates, texts: "bad" }), false);
		assert.equal(
			isValidLiveDateList({
				...bundle.dates,
				texts: [{ event: "e-1", text: "   ", source: bundle.dates.dates[0].source, licence: null }],
			}),
			false,
		);
	});

	it("places event text into schema.org/Event description and resolves -ND licences", () => {
		const bundle = generateFixture(FIXTURE_NOW);
		const kinoText = bundle.dates.texts[0];
		const occ = bundle.dates.dates.find((d) => d.event === kinoText.event);
		assert.ok(occ);
		const ld = buildEventJsonLd([occ], "https://kalender.seedorf.invalid/termin/1/", undefined, kinoText);
		assert.equal(ld.description, kinoText.text);

		const nd = resolveCalendarLicence("CC-BY-NC-ND-4.0");
		assert.equal(nd.url, "https://creativecommons.org/licenses/by-nc-nd/4.0/");
	});

	it("L3: links every known Creative Commons version/jurisdiction and DL-DE-ZERO-2.0", () => {
		const expected = [
			["CC-BY-4.0", "https://creativecommons.org/licenses/by/4.0/"],
			["CC-BY-SA-4.0", "https://creativecommons.org/licenses/by-sa/4.0/"],
			["CC-BY-NC-ND-4.0", "https://creativecommons.org/licenses/by-nc-nd/4.0/"],
			["CC-BY-NC-SA-4.0", "https://creativecommons.org/licenses/by-nc-sa/4.0/"],
			["CC-BY-NC-4.0", "https://creativecommons.org/licenses/by-nc/4.0/"],
			["CC-BY-ND-4.0", "https://creativecommons.org/licenses/by-nd/4.0/"],
			["CC-BY-SA-3.0-DE", "https://creativecommons.org/licenses/by-sa/3.0/de/"],
			["CC-BY-NC-ND-3.0-DE", "https://creativecommons.org/licenses/by-nc-nd/3.0/de/"],
			["CC BY-SA 3.0 DE", "https://creativecommons.org/licenses/by-sa/3.0/de/"],
			["CC-BY-3.0", "https://creativecommons.org/licenses/by/3.0/"],
			["CC BY-NC-ND 4.0 International", "https://creativecommons.org/licenses/by-nc-nd/4.0/"],
			["CC-BY-2.0-DE", "https://creativecommons.org/licenses/by/2.0/de/"],
			["CC0-1.0", "https://creativecommons.org/publicdomain/zero/1.0/"],
			["CC-PDM-1.0", "https://creativecommons.org/publicdomain/mark/1.0/"],
			["DL-DE-BY-2.0", "https://www.govdata.de/dl-de/by-2-0"],
			["DL-DE-ZERO-2.0", "https://www.govdata.de/dl-de/zero-2-0"],
			["ODbL-1.0", "https://opendatacommons.org/licenses/odbl/1-0/"],
		];
		for (const [id, url] of expected) {
			const resolved = resolveCalendarLicence(id);
			assert.equal(resolved.url, url, `expected link for ${id}`);
		}
		assert.equal(resolveCalendarLicence("CC BY 4.0 ND").url, null);
		assert.equal(resolveCalendarLicence("Custom Club Licence").url, null);
	});

	it("M3: omits list excerpt when may_excerpt is false or omitted on a licensed text", () => {
		const src = { id: "tour", name: "Tourismus", url: "https://tour.seedorf.invalid/" };
		assert.equal(
			mayExcerptEventText({ event: "e-1", text: "Text", source: src, licence: "CC-BY-NC-ND-4.0", may_excerpt: false }),
			false,
		);
		assert.equal(
			mayExcerptEventText({ event: "e-2", text: "Text", source: src, licence: "CC-BY-SA-4.0", may_excerpt: true }),
			true,
		);
		// Fail closed when may_excerpt is absent on a text carrying any licence (e.g. hand-built -ND fixture).
		assert.equal(mayExcerptEventText({ event: "e-3", text: "Text", source: src, licence: "CC-BY-NC-ND-4.0" }), false);
		assert.equal(mayExcerptEventText({ event: "e-4", text: "Text", source: src, licence: null }), true);
		assert.equal(mayExcerptEventText(null), false);
	});
});
