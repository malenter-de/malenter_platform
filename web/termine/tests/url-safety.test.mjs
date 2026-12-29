// Unit tests for src/lib/url-safety.ts: URL safety, subscription URLs, URL query parsing,
// and strict runtime validation of live /api/v1/dates.json payloads (F3, Req 15).

import assert from "node:assert/strict";
import { once } from "node:events";
import { createServer } from "node:http";
import { test } from "node:test";
import {
	fetchValidDateList,
	googleCalendarUrl,
	isValidLiveDateList,
	outlookCalendarUrl,
	parseFilterStateFromUrl,
	safeHttpUrl,
	serializeFilterStateToUrl,
	toWebcalUrl,
} from "../src/lib/url-safety.ts";
import { FIXTURE_NOW, generateFixture } from "./helpers/fixture.mjs";

test("F3: isValidLiveDateList checks every field the page reads and rejects any malformed date", () => {
	const fixture = generateFixture(FIXTURE_NOW);
	assert.equal(isValidLiveDateList(fixture.dates), true);

	const clone = () => structuredClone(fixture.dates);
	const badCases = [
		["null payload", () => null],
		["bad written_at", () => ({ ...clone(), written_at: "not-a-date" })],
		["non-string licence", () => ({ ...clone(), licence: null })],
		[
			"missing further_sources",
			() => {
				const c = clone();
				delete c.dates[0].further_sources;
				return c;
			},
		],
		[
			"bad further_sources entry",
			() => {
				const c = clone();
				c.dates[0].further_sources = [{ id: "x", name: "X" }];
				return c;
			},
		],
		[
			"bad status enum",
			() => {
				const c = clone();
				c.dates[0].status = "bogus";
				return c;
			},
		],
		[
			"missing source.name",
			() => {
				const c = clone();
				delete c.dates[0].source.name;
				return c;
			},
		],
		[
			"missing source.url",
			() => {
				const c = clone();
				delete c.dates[0].source.url;
				return c;
			},
		],
		[
			"bad place.outside",
			() => {
				const c = clone();
				c.dates[1].place.outside = "no";
				return c;
			},
		],
		[
			"non-string feeds item",
			() => {
				const c = clone();
				c.dates[0].feeds = [123];
				return c;
			},
		],
		[
			"missing corrected",
			() => {
				const c = clone();
				delete c.dates[0].corrected;
				return c;
			},
		],
		[
			"non-string category",
			() => {
				const c = clone();
				c.dates[0].category = 42;
				return c;
			},
		],
		[
			"bad starts_at",
			() => {
				const c = clone();
				c.dates[0].starts_at = "invalid-iso";
				return c;
			},
		],
		[
			"bad ends_on",
			() => {
				const c = clone();
				c.dates[0].ends_on = "2026-13-99";
				return c;
			},
		],
		[
			"bad change.at",
			() => {
				const c = clone();
				c.dates[0].change = { at: "nope", starts_on: null, starts_at: null, place: null };
				return c;
			},
		],
		[
			"non-boolean read_by_model",
			() => {
				const c = clone();
				c.dates[0].read_by_model = "yes";
				return c;
			},
		],
	];
	for (const [label, makeBad] of badCases) {
		assert.equal(isValidLiveDateList(makeBad()), false, `must reject ${label}`);
	}

	// L2: Contract-valid empty strings (allowed by termine.openapi.yaml) must be accepted so
	// a build-valid file is never refused by the browser guard.
	const withEmptyStrings = clone();
	withEmptyStrings.licence = "";
	withEmptyStrings.dates[0].title = "";
	withEmptyStrings.dates[0].category = "";
	withEmptyStrings.dates[0].source.name = "";
	const withPlace = withEmptyStrings.dates.find((d) => d.place !== null);
	assert.ok(withPlace);
	withPlace.place.name = "";
	assert.equal(isValidLiveDateList(withEmptyStrings), true, "L2: contract-valid empty strings must pass guard");
});

test("URL safety rejects javascript:/data:, URL state round-trips, and invalid month/day params fall back", () => {
	assert.equal(safeHttpUrl("https://example.invalid/a?b=1"), "https://example.invalid/a?b=1");
	assert.equal(safeHttpUrl("http://example.invalid/"), "http://example.invalid/");
	assert.equal(safeHttpUrl("javascript:alert(1)"), null);
	assert.equal(safeHttpUrl("  JAVASCRIPT:alert(1) "), null);
	assert.equal(safeHttpUrl("data:text/html,<script>alert(1)</script>"), null);
	assert.equal(safeHttpUrl("mailto:test@example.invalid"), null);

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
			thema: [],
			quelle: "kultur",
			ansicht: "liste",
			monat: "2026-05",
			tag: "",
		},
		"2026-05",
	);
	assert.deepEqual(parseFilterStateFromUrl(qs, "2026-05"), {
		q: "kino",
		zeit: "wochenende",
		ort: "seedorf",
		art: "veranstaltungen",
		thema: [],
		quelle: "kultur",
		ansicht: "liste",
		monat: "2026-05",
		tag: "",
		regelmaessig: false,
	});

	// Invalid month 2026-13 and impossible day 2026-02-30 must fall back safely.
	const badUrl = parseFilterStateFromUrl("?ansicht=monat&monat=2026-13&tag=2026-02-30", "2026-05");
	assert.equal(badUrl.monat, "2026-05");
	assert.equal(badUrl.tag, "");
});

test("fetchValidDateList: the time limit covers the wait for an answer, not a slow download", async () => {
	const body = JSON.stringify(generateFixture(FIXTURE_NOW).dates);
	const server = createServer((req, res) => {
		if (req.url === "/silent") return; // Accepts the request and never answers.
		res.writeHead(200, { "content-type": "application/json" });
		res.write(body.slice(0, 100));
		setTimeout(() => res.end(body.slice(100)), 900);
	});
	server.listen(0, "127.0.0.1");
	await once(server, "listening");
	const origin = `http://127.0.0.1:${server.address().port}`;
	try {
		const { signal } = new AbortController();
		assert.ok(await fetchValidDateList(`${origin}/slow`, signal, 300), "a slow download must be read to its end");
		assert.equal(await fetchValidDateList(`${origin}/silent`, signal, 300), null);
	} finally {
		server.closeAllConnections();
		server.close();
	}
});
