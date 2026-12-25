// Unit tests reproducing and verifying Review 1 findings H1, M2, and L2:
// - H1: loading a real repository instance.toml must resolve the elections
//       portal's own origin and feedback link, never the budget portal's.
// - M2: buildPlacesTable must honour each place's own counting basis rather
//       than applying places[0].basis to every place.
// - L2: postal district rows must leave the ballot-box column empty instead of
//       printing postal voters under "Urne".

import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { parse as parseToml } from "smol-toml";
import { getElection, getElections } from "../src/lib/api/client.ts";
import { loadWahlenPortalConfigSync } from "../src/lib/portal-config.ts";
import { buildPlacesTable, pickLeadingContest } from "../src/lib/view-models.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApiDir = path.join(pkgRoot, "tests/fixture/api");
const repoInstancesDir = path.resolve(pkgRoot, "../../instances");
const FIXTURE_ARS = "039990001001";

async function withFixtureApi(fn) {
	const prev = process.env.WAHLEN_API_DIR;
	process.env.WAHLEN_API_DIR = fixtureApiDir;
	try {
		return await fn();
	} finally {
		if (prev === undefined) delete process.env.WAHLEN_API_DIR;
		else process.env.WAHLEN_API_DIR = prev;
	}
}

function findFirstRealInstanceFile() {
	for (const ent of readdirSync(repoInstancesDir, { withFileTypes: true })) {
		if (!ent.isDirectory()) continue;
		const candidate = path.join(repoInstancesDir, ent.name, "instance.toml");
		return candidate;
	}
	throw new Error(`No instance.toml found under ${repoInstancesDir}`);
}

test("H1: real instance.toml resolves elections portal origin and feedback, not the budget portal's", () => {
	const instFile = findFirstRealInstanceFile();
	const parsed = parseToml(readFileSync(instFile, "utf8"));
	const budgetSite = String(parsed.portal?.site ?? "").replace(/\/+$/, "");
	assert.ok(budgetSite.startsWith("https://"), "Expected [portal].site in real instance.toml");

	const prevInst = process.env.WAHLEN_INSTANCE_FILE;
	const prevApi = process.env.WAHLEN_API_DIR;
	const prevArs = process.env.WAHLEN_ARS;
	try {
		process.env.WAHLEN_INSTANCE_FILE = instFile;
		delete process.env.WAHLEN_API_DIR;
		delete process.env.WAHLEN_ARS;

		const cfg = loadWahlenPortalConfigSync();
		assert.notEqual(cfg.site, budgetSite, `Elections portal must not inherit budget portal site (${budgetSite})`);
		assert.doesNotMatch(cfg.feedback.de, /#haushalt$/, "DE feedback link must not point to #haushalt");
		assert.doesNotMatch(cfg.feedback.en, /#budget$/, "EN feedback link must not point to #budget");
	} finally {
		if (prevInst === undefined) delete process.env.WAHLEN_INSTANCE_FILE;
		else process.env.WAHLEN_INSTANCE_FILE = prevInst;
		if (prevApi === undefined) delete process.env.WAHLEN_API_DIR;
		else process.env.WAHLEN_API_DIR = prevApi;
		if (prevArs === undefined) delete process.env.WAHLEN_ARS;
		else process.env.WAHLEN_ARS = prevArs;
	}
});

test("M2: buildPlacesTable honours each place's own counting basis and turnout in rows and CSV", async () => {
	const { catalogue, detail } = await withFixtureApi(async () => ({
		catalogue: await getElections(FIXTURE_ARS),
		detail: structuredClone(await getElection(FIXTURE_ARS, "bundestagswahl-2025")),
	}));

	// Place 0 (Oberdorf) stays ballot_box; mutate place 1 (Seefeld) to basis "all" with its own turnout_percent.
	assert.equal(detail.places[0].basis, "ballot_box");
	const mixedPlace = detail.places[1];
	mixedPlace.basis = "all";
	for (const contest of mixedPlace.contests) {
		contest.turnout.basis = "all";
		contest.turnout.turnout_percent = 81.5;
		contest.turnout.ballot_box_percent = null;
	}

	const activeContest = pickLeadingContest(detail);
	assert.ok(activeContest);
	const table = buildPlacesTable(detail, activeContest, catalogue.parties, "de");
	assert.ok(table);

	const mixedRow = table.rows.find((r) => r.id === `place-${mixedPlace.slug}`);
	assert.ok(mixedRow, `Expected row for ${mixedPlace.name}`);
	assert.equal(mixedRow.basis, "all", "Place row must carry its own basis ('all'), not places[0].basis");
	assert.equal(
		mixedRow.primaryTurnoutText,
		"81,5\u00A0%",
		"Mixed-basis 'all' place must render turnout_percent (81,5 %), not '–'",
	);

	const csvText = decodeURIComponent(table.csvHref.slice("data:text/csv;charset=utf-8,".length));
	const csvLine = csvText.split("\r\n").find((line) => line.startsWith(`${mixedPlace.name},`));
	assert.ok(csvLine, `Expected CSV row for ${mixedPlace.name}`);
	assert.ok(csvLine.startsWith(`${mixedPlace.name},all,`), `Expected CSV row basis 'all', got: ${csvLine}`);
	assert.ok(csvLine.includes(",81.5,"), `Expected CSV row to carry turnout 81.5, got: ${csvLine}`);
});

test("L2: postal rows leave the ballot-box column empty and keep postal voter counts separately", async () => {
	const { catalogue, detail } = await withFixtureApi(async () => ({
		catalogue: await getElections(FIXTURE_ARS),
		detail: await getElection(FIXTURE_ARS, "bundestagswahl-2025"),
	}));
	const activeContest = pickLeadingContest(detail);
	assert.ok(activeContest);

	const table = buildPlacesTable(detail, activeContest, catalogue.parties, "de");
	assert.ok(table);

	const postalRows = table.rows.filter((r) => r.kind === "postal");
	assert.equal(postalRows.length, 2, "Expected 2 pooled postal district rows");
	for (const row of postalRows) {
		assert.equal(row.primaryTurnoutText, "", `${row.label}: ballot-box turnout text must be empty`);
		assert.equal(row.primaryVotersText, "", `${row.label}: ballot-box voters text must be empty`);
		assert.ok(
			row.postalVotersText && row.postalVotersText.length > 0,
			`${row.label}: postal voter count must still be surfaced outside the ballot-box column`,
		);
	}
});
