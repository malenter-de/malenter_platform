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
import {
	buildBarItems,
	buildOverallResultsCsv,
	buildPlacesTable,
	buildSeatsCsv,
	formatHomeTurnoutLine,
	gapMissingLabel,
	pickContest,
	pickLeadingContest,
} from "../src/lib/view-models.ts";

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
		assert.ok(
			cfg.seatsMunicipalNote?.de && cfg.seatsMunicipalNote?.en,
			"Expected instance municipal note in real config",
		);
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
	assert.ok(
		csvLine.startsWith(`${mixedPlace.name},,Urne und Brief,`),
		`Expected CSV row basis 'Urne und Brief', got: ${csvLine}`,
	);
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

test("M4: missing ballot_box_result omits yardstick row on screen and CSV instead of using total", async () => {
	const { catalogue, detail } = await withFixtureApi(async () => ({
		catalogue: await getElections(FIXTURE_ARS),
		detail: structuredClone(await getElection(FIXTURE_ARS, "bundestagswahl-2025")),
	}));

	// Remove first_vote from ballot_box_result while keeping ballot_box places.
	detail.ballot_box_result = detail.ballot_box_result.filter((c) => c.kind !== "first_vote");
	const firstVote = pickContest(detail, "first_vote");
	assert.ok(firstVote);

	const table = buildPlacesTable(detail, firstVote, catalogue.parties, "de");
	assert.ok(table);
	assert.equal(
		table.rows.some((r) => r.kind === "yardstick"),
		false,
		"Must not emit a yardstick row when ballot_box_result lacks the active contest",
	);
	assert.ok(
		table.missingYardstickNote && table.missingYardstickNote.length > 0,
		"Must explain in one sentence that the ballot-box comparison value is missing",
	);
	const csvText = decodeURIComponent(table.csvHref.slice("data:text/csv;charset=utf-8,".length));
	assert.doesNotMatch(csvText, /Erlenhagen, Urne/, "CSV must not contain a fabricated yardstick row");
});

test("L5: places table shows all unfolded options (>12) and CSV includes folded options too", async () => {
	const { catalogue, detail } = await withFixtureApi(async () => ({
		catalogue: await getElections(FIXTURE_ARS),
		detail: structuredClone(await getElection(FIXTURE_ARS, "bundestagswahl-2025")),
	}));

	// 1. Default fixture: CSV must carry every option including the 4 folded ones under Übrige.
	const leading = pickLeadingContest(detail);
	assert.ok(leading);
	const defaultTable = buildPlacesTable(detail, leading, catalogue.parties, "de");
	assert.ok(defaultTable);
	assert.equal(defaultTable.csvIncludesFolded, true, "Expected csvIncludesFolded=true when folded options exist");
	const defaultCsv = decodeURIComponent(defaultTable.csvHref.slice("data:text/csv;charset=utf-8,".length));
	for (const foldedOpt of leading.options.filter((o) => o.folded)) {
		const shortName = foldedOpt.printed_short ?? foldedOpt.printed_name;
		assert.ok(defaultCsv.includes(`${shortName} (%)`), `CSV must include folded option "${shortName}"`);
	}

	// 2. 14 unfolded options: places table must keep all 14 party columns (no limit of 12).
	const manyDetail = structuredClone(detail);
	const manyContest = pickLeadingContest(manyDetail);
	assert.ok(manyContest);
	for (const opt of manyContest.options) opt.folded = false;
	let extraIdx = 1;
	while (manyContest.options.length < 14) {
		manyContest.options.push({
			...structuredClone(manyContest.options[manyContest.options.length - 1]),
			party_key: null,
			printed_name: `Liste Extra ${extraIdx}`,
			printed_short: `LE${extraIdx}`,
			folded: false,
		});
		extraIdx++;
	}
	const manyTable = buildPlacesTable(manyDetail, manyContest, catalogue.parties, "de");
	assert.ok(manyTable);
	assert.equal(manyTable.parties.length, 14, "Places table must not cap unfolded options at 12");
});

test("L1: two options sharing one party_key keep distinct figures in buildPlacesTable", async () => {
	const { catalogue, detail } = await withFixtureApi(async () => ({
		catalogue: await getElections(FIXTURE_ARS),
		detail: structuredClone(await getElection(FIXTURE_ARS, "bundestagswahl-2025")),
	}));

	const firstVote = pickContest(detail, "first_vote");
	assert.ok(firstVote);
	// Give candidate 1 (Martin Voss) the same party_key "cdu" as candidate 0 (Klara Brandt).
	firstVote.options[1].party_key = "cdu";
	for (const place of detail.places) {
		const pc = place.contests.find((c) => c.kind === "first_vote");
		if (pc) pc.options[1].party_key = "cdu";
	}
	for (const bb of detail.ballot_box_result) {
		if (bb.kind === "first_vote") bb.options[1].party_key = "cdu";
	}

	const table = buildPlacesTable(detail, firstVote, catalogue.parties, "de");
	assert.ok(table);
	const oberdorf = table.rows.find((r) => r.id === "place-oberdorf");
	assert.ok(oberdorf, "Expected Oberdorf row");
	assert.equal(oberdorf.cells[0].rawVotes, 212, "Candidate 0 must keep 212 votes");
	assert.equal(oberdorf.cells[1].rawVotes, 145, "Candidate 1 must keep 145 votes");
});

test("L2: null vote count emits no trailing Stimmen/votes unit in buildBarItems", async () => {
	const { catalogue, detail } = await withFixtureApi(async () => ({
		catalogue: await getElections(FIXTURE_ARS),
		detail: structuredClone(await getElection(FIXTURE_ARS, "europawahl-2024")),
	}));
	const contest = pickLeadingContest(detail);
	assert.ok(contest);
	contest.options[0].votes = null;

	const deBars = buildBarItems(contest, catalogue.parties, "de", new Map(), false);
	assert.equal(deBars[0].votesText, "keine Angabe");
	assert.equal(deBars[0].votesUnit, "", "Null vote count must have empty votesUnit in DE");

	const enBars = buildBarItems(contest, catalogue.parties, "en", new Map(), false);
	assert.equal(enBars[0].votesText, "not stated");
	assert.equal(enBars[0].votesUnit, "", "Null vote count must have empty votesUnit in EN");
});

test("L6: German CSVs use localised headers and basis labels without raw English tokens", async () => {
	const { catalogue, btw, eu, gem } = await withFixtureApi(async () => ({
		catalogue: await getElections(FIXTURE_ARS),
		btw: await getElection(FIXTURE_ARS, "bundestagswahl-2025"),
		eu: await getElection(FIXTURE_ARS, "europawahl-2024"),
		gem: await getElection(FIXTURE_ARS, "gemeindewahl-2023"),
	}));

	const btwTable = buildPlacesTable(btw, pickLeadingContest(btw), catalogue.parties, "de");
	assert.ok(btwTable);
	const placesCsv = decodeURIComponent(btwTable.csvHref.slice("data:text/csv;charset=utf-8,".length));
	const [placesHeader, ...placesBody] = placesCsv.split("\r\n");
	assert.doesNotMatch(placesHeader, /\bbasis\b/, `German places CSV header must not say "basis": ${placesHeader}`);
	assert.match(placesHeader, /Zählgrundlage/, "German places CSV header must say Zählgrundlage");
	assert.doesNotMatch(
		placesBody.join("\n"),
		/,ballot_box,|,postal,|,all,|,without_postal,/,
		"German places CSV rows must not contain raw English basis enum values",
	);

	const overall = buildOverallResultsCsv(eu, pickLeadingContest(eu), "de");
	const overallHeader = decodeURIComponent(overall.csvHref.slice("data:text/csv;charset=utf-8,".length)).split(
		"\r\n",
	)[0];
	assert.doesNotMatch(
		overallHeader,
		/party_key|points_change|votes_change/,
		`German overall CSV header must not contain raw field names: ${overallHeader}`,
	);

	const seats = buildSeatsCsv(gem, "de");
	assert.ok(seats);
	const seatsHeader = decodeURIComponent(seats.csvHref.slice("data:text/csv;charset=utf-8,".length)).split("\r\n")[0];
	assert.doesNotMatch(seatsHeader, /party_key/, `German seats CSV header must not contain party_key: ${seatsHeader}`);
});

test("districts read without leading zeros, one postal district is just the postal votes, the CSV keeps the number", async () => {
	const { catalogue, btw } = await withFixtureApi(async () => ({
		catalogue: await getElections(FIXTURE_ARS),
		btw: structuredClone(await getElection(FIXTURE_ARS, "bundestagswahl-2025")),
	}));
	const label = (rows, kind) => rows.filter((r) => r.kind === kind).map((r) => r.label);
	const csvOf = (table) => decodeURIComponent(table.csvHref.slice("data:text/csv;charset=utf-8,".length));
	const build = (locale) => buildPlacesTable(btw, pickLeadingContest(btw), catalogue.parties, locale);

	const merged = btw.places.find((p) => p.unit_numbers.length > 1);
	merged.unit_numbers = merged.unit_numbers.map((n) => n.padStart(6, "0"));
	const postals = btw.units.filter((u) => u.basis === "postal");
	for (const unit of btw.units) {
		unit.number = unit.basis === "postal" ? `00000${postals.indexOf(unit) + 1}` : unit.number.padStart(6, "0");
		unit.printed_name = null;
	}

	const two = build("de");
	assert.deepEqual(label(two.rows, "postal"), ["Briefwahlbezirk 1", "Briefwahlbezirk 2"]);
	assert.deepEqual(label(two.rows, "district"), ["Wahlbezirk 3", "Wahlbezirk 4"]);
	assert.match(csvOf(two), /Briefwahlbezirk 1,000001,/, "the download keeps the number as published");
	assert.match(csvOf(two), /Wahlbezirk 3,000003,/);

	btw.units = btw.units.filter((u) => u !== postals[1]);
	assert.deepEqual(label(build("de").rows, "postal"), ["Briefwahl"]);
	assert.equal(label(build("en").rows, "postal").length, 1);
	assert.doesNotMatch(label(build("en").rows, "postal")[0], /0/);
});

test("only a council's gap says that its seats are known", () => {
	assert.equal(gapMissingLabel("municipal_council", "votes", "de"), "Nur Sitze, keine Stimmen");
	assert.equal(gapMissingLabel("mayor", "votes", "de"), "Keine Stimmenzahlen");
	assert.equal(gapMissingLabel("mayor", "votes", "en"), "No vote counts");
	assert.equal(gapMissingLabel("mayor", "everything", "de"), "Keine amtlichen Zahlen vorliegend");
});

test("0.0 share with positive votes displays '< 0,1 %' on bars and places table while CSV keeps raw 0", async () => {
	const { catalogue, detail } = await withFixtureApi(async () => ({
		catalogue: await getElections(FIXTURE_ARS),
		detail: structuredClone(await getElection(FIXTURE_ARS, "bundestagswahl-2025")),
	}));
	const contest = pickLeadingContest(detail);
	assert.ok(contest);
	const opt = contest.options.find((o) => !o.folded);
	assert.ok(opt);
	opt.share_percent = 0;
	opt.votes = 2;
	const placeContest = detail.places[0].contests.find((c) => c.kind === contest.kind);
	assert.ok(placeContest);
	const placeOpt = placeContest.options.find((o) => o.party_key === opt.party_key);
	assert.ok(placeOpt);
	placeOpt.share_percent = 0;
	placeOpt.votes = 1;

	const bars = buildBarItems(contest, catalogue.parties, "de", new Map(), false);
	const hitBar = bars.find((b) => b.fullName === opt.printed_name);
	assert.equal(hitBar?.shareText, "<\u00A00,1\u00A0%");

	const table = buildPlacesTable(detail, contest, catalogue.parties, "de");
	assert.ok(table);
	const colIdx = table.parties.findIndex((p) => p.fullName === opt.printed_name);
	const row = table.rows.find((r) => r.id === `place-${detail.places[0].slug}`);
	assert.equal(row?.cells[colIdx].shareText, "<\u00A00,1\u00A0%");
	assert.equal(row?.cells[colIdx].rawShare, 0);
	const csv = decodeURIComponent(table.csvHref.slice("data:text/csv;charset=utf-8,".length));
	assert.ok(csv.includes(",0,1,"), "Places CSV must keep raw 0 share figure");
});

test("L5: removed bar comparison line leaves no dead comparison exports or fields", async () => {
	const viewModels = await import("../src/lib/view-models.ts");
	const termAnnotations = await import("../src/lib/term-annotations.ts");
	assert.equal("resolveComparisonBanner" in viewModels, false, "resolveComparisonBanner must be removed");
	assert.equal("annotateBarItems" in termAnnotations, false, "annotateBarItems must be removed");

	const { catalogue, detail } = await withFixtureApi(async () => ({
		catalogue: await getElections(FIXTURE_ARS),
		detail: await getElection(FIXTURE_ARS, "bundestagswahl-2025"),
	}));
	const contest = pickLeadingContest(detail);
	assert.ok(contest);
	const bars = buildBarItems(contest, catalogue.parties, "de");
	assert.equal("comparisonText" in bars[0], false, "BarItem must not carry comparisonText");
	assert.equal("comparisonReason" in bars[0], false, "BarItem must not carry comparisonReason");
});

test("M2 & L3: formatHomeTurnoutLine with basis=unknown and null turnout_percent reports voters and unstated postal basis", () => {
	const contest = {
		kind: "single",
		leads: true,
		question: null,
		votes_per_voter: 1,
		turnout: {
			basis: "unknown",
			entitled: 9260,
			voters: 5523,
			turnout_percent: null,
			ballot_box_percent: null,
			with_card: null,
			with_card_percent: null,
			valid: 5398,
			invalid: 125,
		},
		options: [],
	};
	const deLine = formatHomeTurnoutLine(contest, "de");
	assert.doesNotMatch(deLine, /laut amtlicher Datei nicht ausgewiesen/);
	assert.match(deLine, /5\.523/);
	assert.match(deLine, /Briefwahl/);

	const enLine = formatHomeTurnoutLine(contest, "en");
	assert.doesNotMatch(enLine, /not stated in the official source/i);
	assert.match(enLine, /5,523/);
	assert.match(enLine, /postal votes/i);
});
