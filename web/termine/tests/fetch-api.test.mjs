// Unit tests for web/termine/scripts/fetch-api.mjs (Requirement 3):
// - Fetches /api/v1/{dates,feeds,sources}.json from the portal's own address
// - Accepts --from-dir <folder> for a first start without network
// - Validates all three against spec/api/termine.openapi.yaml
// - Refuses missing, broken, invalid, or empty-after-non-empty responses without writing output.

import assert from "node:assert/strict";
import { cp, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import http from "node:http";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import {
	fetchAndValidateCalendarApi,
	parsePreviousCountsFromHtml,
	readTermineSiteFromInstance,
} from "../scripts/fetch-api.mjs";
import { FIXTURE_NOW, generateFixture } from "./helpers/fixture.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const fixtureApiDir = path.join(here, "fixture/api");
const fixtureInstance = path.join(here, "fixture/instance.toml");

async function startMockApiServer(handler) {
	const srv = http.createServer(handler);
	await new Promise((r) => srv.listen(0, "127.0.0.1", r));
	const origin = `http://127.0.0.1:${srv.address().port}`;
	return {
		origin,
		close: () => new Promise((r) => srv.close(r)),
	};
}

test("fetch-api reads and validates all three /api/v1/ files from portal address and writes DATA_TIME", async () => {
	const fx = generateFixture(FIXTURE_NOW);
	const srv = await startMockApiServer((req, res) => {
		if (req.url === "/api/v1/dates.json") {
			res.writeHead(200, { "content-type": "application/json" }).end(JSON.stringify(fx.dates));
		} else if (req.url === "/api/v1/feeds.json") {
			res.writeHead(200, { "content-type": "application/json" }).end(JSON.stringify(fx.feeds));
		} else if (req.url === "/api/v1/sources.json") {
			res.writeHead(200, { "content-type": "application/json" }).end(JSON.stringify(fx.sources));
		} else if (req.url === "/") {
			res
				.writeHead(200, { "content-type": "text/html; charset=utf-8" })
				.end('<meta name="data-counts" content="dates=40,feeds=11,sources=6">');
		} else {
			res.writeHead(404).end();
		}
	});
	const work = await mkdtemp(path.join(tmpdir(), "termine-fetch-ok-"));
	try {
		const outDir = path.join(work, "api");
		const ghEnv = path.join(work, "github.env");
		const summary = await fetchAndValidateCalendarApi({
			outDir,
			site: srv.origin,
			githubEnv: ghEnv,
			retryPauseMs: 5,
		});
		assert.equal(summary.dataTime, fx.dates.written_at);
		assert.equal(summary.dates, fx.dates.dates.length);
		assert.equal(summary.feeds, fx.feeds.feeds.length);
		assert.equal(summary.sources, fx.sources.sources.length);

		const envText = await readFile(ghEnv, "utf8");
		assert.equal(envText, `DATA_TIME=${fx.dates.written_at}\n`);
		assert.deepEqual(JSON.parse(await readFile(path.join(outDir, "dates.json"), "utf8")), fx.dates);
		assert.deepEqual(JSON.parse(await readFile(path.join(outDir, "feeds.json"), "utf8")), fx.feeds);
		assert.deepEqual(JSON.parse(await readFile(path.join(outDir, "sources.json"), "utf8")), fx.sources);
	} finally {
		await srv.close();
		await rm(work, { recursive: true, force: true });
	}
});

test("fetch-api accepts --from-dir for a first start and reads [portals.termine].site from instance.toml", async () => {
	assert.equal(readTermineSiteFromInstance(fixtureInstance), "https://kalender.seedorf.invalid");
	assert.deepEqual(parsePreviousCountsFromHtml('<meta name="data-counts" content="dates=12,feeds=5,sources=3">'), {
		dates: 12,
		feeds: 5,
		sources: 3,
	});
	assert.equal(parsePreviousCountsFromHtml("<html><body>placeholder</body></html>"), null);

	const work = await mkdtemp(path.join(tmpdir(), "termine-fetch-dir-"));
	try {
		const outDir = path.join(work, "out");
		const summary = await fetchAndValidateCalendarApi({ outDir, fromDir: fixtureApiDir });
		assert.ok(summary.dates >= 40);
		assert.ok(summary.feeds >= 10);
		assert.equal(summary.sources, 6);
	} finally {
		await rm(work, { recursive: true, force: true });
	}
});

test("fetch-api fails without writing output on missing, broken, invalid, or empty-after-non-empty files", async () => {
	const fx = generateFixture(FIXTURE_NOW);
	const mode = {
		missingFile: "",
		badJsonFile: "",
		invalidSchemaFile: "",
		emptyKey: "",
		prevStatus: 200,
		prevCounts: "dates=42,feeds=11,sources=6",
	};

	const srv = await startMockApiServer((req, res) => {
		if (req.url === "/") {
			if (mode.prevStatus === 404 || mode.prevStatus === 403) {
				return res.writeHead(mode.prevStatus).end(mode.prevStatus === 403 ? "Forbidden" : "Not found");
			}
			return res
				.writeHead(200, { "content-type": "text/html" })
				.end(mode.prevCounts ? `<meta name="data-counts" content="${mode.prevCounts}">` : "<html></html>");
		}
		const map = {
			"/api/v1/dates.json": ["dates.json", structuredClone(fx.dates), "dates"],
			"/api/v1/feeds.json": ["feeds.json", structuredClone(fx.feeds), "feeds"],
			"/api/v1/sources.json": ["sources.json", structuredClone(fx.sources), "sources"],
		};
		const entry = map[req.url];
		if (!entry) return res.writeHead(404).end();
		const [file, payload, key] = entry;
		if (mode.missingFile === file) return res.writeHead(404).end("missing");
		if (mode.badJsonFile === file) return res.writeHead(200).end("{broken");
		if (mode.invalidSchemaFile === file) {
			payload.unexpected_field = true;
		}
		if (mode.emptyKey === key) {
			payload[key] = [];
		}
		res.writeHead(200, { "content-type": "application/json" }).end(JSON.stringify(payload));
	});

	const work = await mkdtemp(path.join(tmpdir(), "termine-fetch-fail-"));
	try {
		const resetMode = () => {
			mode.missingFile = "";
			mode.badJsonFile = "";
			mode.invalidSchemaFile = "";
			mode.emptyKey = "";
			mode.prevStatus = 200;
			mode.prevCounts = "dates=42,feeds=11,sources=6";
		};

		const failCases = [
			["missing feeds.json", () => (mode.missingFile = "feeds.json"), /feeds\.json/],
			["malformed JSON in sources.json", () => (mode.badJsonFile = "sources.json"), /sources\.json/],
			["OpenAPI violation in dates.json", () => (mode.invalidSchemaFile = "dates.json"), /dates\.json/],
			["empty dates.json where last build had 42", () => (mode.emptyKey = "dates"), /dates\.json.*empty/i],
			["empty feeds.json where last build had 11", () => (mode.emptyKey = "feeds"), /feeds\.json.*empty/i],
			["empty sources.json where last build had 6", () => (mode.emptyKey = "sources"), /sources\.json.*empty/i],
		];

		for (const [label, setup, errPattern] of failCases) {
			resetMode();
			setup();
			const outDir = path.join(work, `out-${label.replace(/\W+/g, "_")}`);
			await assert.rejects(
				() => fetchAndValidateCalendarApi({ outDir, site: srv.origin, retryPauseMs: 5, maxAttempts: 1 }),
				errPattern,
				`${label} must fail matching ${errPattern}`,
			);
			await assert.rejects(() => readFile(path.join(outDir, "dates.json"), "utf8"), `${label} must not write output`);
		}

		// First start (live / returns 404 or 403 without index.htm): valid API files succeed with previousCounts=null.
		for (const firstStatus of [404, 403]) {
			resetMode();
			mode.prevStatus = firstStatus;
			mode.emptyKey = firstStatus === 404 ? "dates" : "";
			const firstOut = path.join(work, `out-first-start-${firstStatus}`);
			const firstSummary = await fetchAndValidateCalendarApi({ outDir: firstOut, site: srv.origin, retryPauseMs: 5 });
			assert.equal(firstSummary.dates, firstStatus === 404 ? 0 : fx.dates.dates.length);
			assert.equal(firstSummary.previousCounts, null);
		}

		// --from-dir with --previous-dir also blocks empty where previous had dates.
		const prevDir = path.join(work, "prev");
		const nextDir = path.join(work, "next");
		await cp(fixtureApiDir, prevDir, { recursive: true });
		await cp(fixtureApiDir, nextDir, { recursive: true });
		const emptyDates = structuredClone(fx.dates);
		emptyDates.dates = [];
		await writeFile(path.join(nextDir, "dates.json"), JSON.stringify(emptyDates), "utf8");
		await assert.rejects(
			() =>
				fetchAndValidateCalendarApi({
					outDir: path.join(work, "out-dir-empty"),
					fromDir: nextDir,
					previousDir: prevDir,
				}),
			/dates\.json.*empty/i,
		);
	} finally {
		await srv.close();
		await rm(work, { recursive: true, force: true });
	}
});
