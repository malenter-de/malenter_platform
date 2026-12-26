// Unit tests for OpenAPI contract validation and error reporting (Requirements 1 & 2).

import assert from "node:assert/strict";
import { cp, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { loadCalendarData, loadCalendarPortalConfigSync } from "../src/lib/api/frozen.ts";
import { FIXTURE_NOW } from "./helpers/fixture.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const fixtureApi = path.join(here, "fixture/api");

test("loadCalendarData validates all three fixture files against termine.openapi.yaml", async () => {
	const bundle = await loadCalendarData({ apiDir: fixtureApi, nowIso: FIXTURE_NOW, noCache: true });
	assert.ok(bundle.dates.dates.length >= 40);
	assert.ok(bundle.feeds.feeds.length >= 10);
	assert.equal(bundle.sources.sources.length, 6);
});

for (const missingFile of ["dates.json", "feeds.json", "sources.json"]) {
	test(`loadCalendarData fails naming ${missingFile} when missing`, async () => {
		const tmp = await mkdtemp(path.join(os.tmpdir(), "termine-missing-"));
		try {
			await cp(fixtureApi, tmp, { recursive: true });
			await rm(path.join(tmp, missingFile));
			await assert.rejects(
				() => loadCalendarData({ apiDir: tmp, nowIso: FIXTURE_NOW, noCache: true }),
				(err) => err instanceof Error && err.message.includes(missingFile),
			);
		} finally {
			await rm(tmp, { recursive: true, force: true });
		}
	});
}

for (const invalidCase of [
	{
		file: "dates.json",
		mutate: (obj) => {
			obj.dates[0].status = "bogus_status";
		},
	},
	{
		file: "feeds.json",
		mutate: (obj) => {
			obj.feeds[0].group = "unknown_group";
		},
	},
	{
		file: "sources.json",
		mutate: (obj) => {
			obj.sources[0].extra_unexpected_field = true;
		},
	},
]) {
	test(`loadCalendarData fails naming ${invalidCase.file} on contract violation`, async () => {
		const tmp = await mkdtemp(path.join(os.tmpdir(), "termine-invalid-"));
		try {
			await cp(fixtureApi, tmp, { recursive: true });
			const target = path.join(tmp, invalidCase.file);
			const parsed = JSON.parse(await readFile(target, "utf8"));
			invalidCase.mutate(parsed);
			await writeFile(target, JSON.stringify(parsed), "utf8");
			await assert.rejects(
				() => loadCalendarData({ apiDir: tmp, nowIso: FIXTURE_NOW, noCache: true }),
				(err) => err instanceof Error && err.message.includes(invalidCase.file),
			);
		} finally {
			await rm(tmp, { recursive: true, force: true });
		}
	});
}

test("loadCalendarData fails naming dates.json on malformed JSON", async () => {
	const tmp = await mkdtemp(path.join(os.tmpdir(), "termine-badjson-"));
	try {
		await cp(fixtureApi, tmp, { recursive: true });
		await writeFile(path.join(tmp, "dates.json"), "{not-valid-json", "utf8");
		await assert.rejects(
			() => loadCalendarData({ apiDir: tmp, nowIso: FIXTURE_NOW, noCache: true }),
			(err) => err instanceof Error && err.message.includes("dates.json"),
		);
	} finally {
		await rm(tmp, { recursive: true, force: true });
	}
});

test("F7: loadCalendarPortalConfigSync requires [portals.termine] with site and feedback (no fallback to [portal].site)", async () => {
	const malenteFile = path.resolve(here, "../../../instances/malente/instance.toml");
	const malente = loadCalendarPortalConfigSync({ instanceFile: malenteFile, noCache: true });
	assert.equal(malente.site, "https://kalender.malenter.de");
	assert.equal(malente.feedback.de, "https://malenter.de/#kalender");
	assert.equal(malente.feedback.en, "https://malenter.de/en/#calendar");

	const tmp = await mkdtemp(path.join(os.tmpdir(), "termine-portal-cfg-"));
	const prevSiteEnv = process.env.TERMINE_SITE;
	try {
		// Missing [portals.termine] must fail even when legacy [portal].calendar_site or TERMINE_SITE is set.
		const missingTable = path.join(tmp, "missing-table.toml");
		await writeFile(
			missingTable,
			`[area]
name = "Seedorf"

[portal]
languages = ["de", "en"]
site = "https://haushalt.seedorf.invalid"
calendar_site = "https://kalender.seedorf.invalid"
project_name = "Seedorf Offen"
source_code = "https://code.seedorf.invalid/platform"
[portal.project]
de = "https://seedorf.invalid/"
en = "https://seedorf.invalid/en/"
[portal.imprint]
de = "https://seedorf.invalid/impressum/"
en = "https://seedorf.invalid/en/legal-notice/"
[portal.privacy]
de = "https://seedorf.invalid/datenschutz/"
en = "https://seedorf.invalid/en/privacy/"
[portal.accessibility]
de = "https://seedorf.invalid/barrierefreiheit/"
en = "https://seedorf.invalid/en/accessibility/"
[portal.feedback]
de = "https://seedorf.invalid/#haushalt"
en = "https://seedorf.invalid/en/#budget"
`,
			"utf8",
		);
		process.env.TERMINE_SITE = "https://override.seedorf.invalid";
		assert.throws(
			() => loadCalendarPortalConfigSync({ instanceFile: missingTable, noCache: true }),
			/portals\.termine/,
		);

		// Missing [portals.termine.feedback] must also fail naming the entry.
		const missingFeedback = path.join(tmp, "missing-feedback.toml");
		await writeFile(
			missingFeedback,
			`${await readFile(missingTable, "utf8")}
[portals.termine]
site = "https://kalender.seedorf.invalid"
`,
			"utf8",
		);
		assert.throws(
			() => loadCalendarPortalConfigSync({ instanceFile: missingFeedback, noCache: true }),
			/portals\.termine\.feedback/,
		);
	} finally {
		if (prevSiteEnv === undefined) delete process.env.TERMINE_SITE;
		else process.env.TERMINE_SITE = prevSiteEnv;
		await rm(tmp, { recursive: true, force: true });
	}
});
