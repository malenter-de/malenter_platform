// Unit tests for direct votes view models, optional direct-votes/places loaders,
// and exclusion of referendum kinds from election history and turnout models (Req 4).

import assert from "node:assert/strict";
import { cp, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { getOptionalDirectVotes, getOptionalPlaces } from "../src/lib/api/client.ts";
import { buildDirectVotesViewModel } from "../src/lib/direct-votes-models.ts";
import { buildHomeTurnoutSummary, buildTurnoutViewModel } from "../src/lib/history-view-models.ts";
import { activeElectionKinds, buildPageList, isReferendumKind, publishedElectionKinds } from "../src/lib/pages.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApi = path.join(pkgRoot, "tests/fixture/api");
const FIXTURE_ARS = "039990001001";

async function withEnv(overrides, fn) {
	const prev = {};
	for (const [k, v] of Object.entries(overrides)) {
		prev[k] = process.env[k];
		if (v === undefined) delete process.env[k];
		else process.env[k] = v;
	}
	try {
		return await fn();
	} finally {
		for (const [k, v] of Object.entries(prev)) {
			if (v === undefined) delete process.env[k];
			else process.env[k] = v;
		}
	}
}

test("buildDirectVotesViewModel maps votes, gap notes, 3-option state/county results, petitions, and rules", async () => {
	const catalogue = JSON.parse(await readFile(path.join(fixtureApi, `v1/elections/${FIXTURE_ARS}.json`), "utf8"));
	const directVotes = JSON.parse(
		await readFile(path.join(fixtureApi, `v1/elections/${FIXTURE_ARS}/direct-votes.json`), "utf8"),
	);

	const vmDe = buildDirectVotesViewModel(directVotes, catalogue, "de");
	const vmEn = buildDirectVotesViewModel(directVotes, catalogue, "en");

	assert.equal(vmDe.votes.length, 3);
	assert.equal(vmDe.petitions.length, 2);
	assert.equal(vmDe.rules.length, 2);

	// Vote 0: accepted municipal referendum with municipal result.
	assert.equal(vmDe.votes[0].outcome, "accepted");
	assert.equal(vmDe.votes[0].outcomeLabel, "Angenommen");
	assert.equal(vmEn.votes[0].outcomeLabel, "Accepted");
	assert.equal(vmDe.votes[0].hasMunicipalResult, true);
	assert.equal(vmDe.votes[0].results[0].isMunicipality, true);
	assert.equal(vmDe.votes[0].results[0].nonMunicipalityNote, null);
	assert.deepEqual(
		vmDe.votes[0].results[0].options.map((o) => [o.pattern, o.shareText, o.votesText]),
		[
			[0, "60,0\u00A0%", "1.320\u00A0Stimmen"],
			[1, "40,0\u00A0%", "880\u00A0Stimmen"],
		],
	);

	// Vote 1: unknown outcome carries matching gap note in exact words.
	assert.equal(vmDe.votes[1].outcome, "unknown");
	assert.equal(vmDe.votes[1].outcomeLabel, "Amtliches Ergebnis unbekannt");
	assert.equal(vmEn.votes[1].outcomeLabel, "Official outcome unknown");
	assert.equal(
		vmDe.votes[1].gapNote,
		"Bürgerentscheid 2019 (Verkehrsberuhigung): Nur aus lokalen Berichten bekannt; ein amtliches Ergebnis ist nicht veröffentlicht.",
	);
	assert.equal(vmDe.votes[1].results.length, 0);

	// Vote 2: state referendum with 3 options and state + county results, never municipality.
	const stateVote = vmDe.votes[2];
	assert.equal(stateVote.outcome, "quorum_missed");
	assert.equal(stateVote.hasMunicipalResult, false);
	assert.ok(stateVote.gapNote?.includes("kein amtliches Gemeindeergebnis"));
	assert.equal(stateVote.ballotOptions.length, 3);
	assert.equal(stateVote.results.length, 2);
	assert.equal(stateVote.results[0].areaLevel, "state");
	assert.equal(stateVote.results[0].isMunicipality, false);
	assert.match(stateVote.results[0].nonMunicipalityNote ?? "", /Beispiel-Nord.*Land.*Erlenhagen/);
	assert.equal(stateVote.results[1].areaLevel, "county");
	assert.equal(stateVote.results[1].isMunicipality, false);
	assert.match(stateVote.results[1].nonMunicipalityNote ?? "", /Heidekreis-Beispiel.*Kreis.*Erlenhagen/);
	assert.deepEqual(
		stateVote.results[0].options.map((o) => o.pattern),
		[0, 1, 2],
	);

	// Petitions: archived host uses archive wording.
	assert.equal(vmDe.petitions[0].dateIso, "2025-06-18");
	assert.equal(vmDe.petitions[1].dateIso, null);
	assert.equal(vmDe.petitions[1].sourceOpenLabel, "Archivierte amtliche Seite (web.archive.org)");
	assert.equal(vmEn.petitions[1].sourceOpenLabel, "Archived official page (web.archive.org)");

	// Rules: ordered steps with as_of and checked_on.
	assert.equal(vmDe.rules[0].level, "municipality");
	assert.equal(vmDe.rules[0].steps.length, 3);
	assert.equal(vmDe.rules[0].asOfIso, "2025-07-01");
	assert.equal(vmDe.rules[1].level, "state");
	assert.equal(vmDe.rules[1].steps.length, 3);
});

test("L1: unknown vote keeps its own note when it differs from the gap note", async () => {
	const catalogue = JSON.parse(await readFile(path.join(fixtureApi, `v1/elections/${FIXTURE_ARS}.json`), "utf8"));
	const directVotes = JSON.parse(
		await readFile(path.join(fixtureApi, `v1/elections/${FIXTURE_ARS}/direct-votes.json`), "utf8"),
	);

	// Identical text (case-insensitive) already inside the gap note is deduplicated.
	assert.equal(buildDirectVotesViewModel(directVotes, catalogue, "de").votes[1].note, null);
	assert.equal(buildDirectVotesViewModel(directVotes, catalogue, "en").votes[1].note, null);

	// A distinct vote note adds provenance/context and must be preserved beside the gap note.
	const withDistinctNote = structuredClone(directVotes);
	withDistinctNote.votes[1].note = {
		de: "Laut Anzeiger abgestimmt.",
		en: "Voted on, says the gazette.",
	};
	const deUnknown = buildDirectVotesViewModel(withDistinctNote, catalogue, "de").votes[1];
	const enUnknown = buildDirectVotesViewModel(withDistinctNote, catalogue, "en").votes[1];
	assert.equal(deUnknown.note, "Laut Anzeiger abgestimmt.");
	assert.equal(enUnknown.note, "Voted on, says the gazette.");
	assert.ok(deUnknown.gapNote?.includes("Verkehrsberuhigung"));
});

test("Req 4: referendums are excluded from election kinds, history routes, and turnout series", async () => {
	const catalogue = JSON.parse(await readFile(path.join(fixtureApi, `v1/elections/${FIXTURE_ARS}.json`), "utf8"));
	const turnout = JSON.parse(await readFile(path.join(fixtureApi, `v1/elections/${FIXTURE_ARS}/turnout.json`), "utf8"));

	assert.equal(isReferendumKind("state_referendum"), true);
	assert.equal(isReferendumKind("municipal_referendum"), true);
	assert.equal(isReferendumKind("federal"), false);

	// Fixture catalogue carries both state_referendum and municipal_referendum gaps; neither may appear as an election kind.
	const active = activeElectionKinds(catalogue);
	assert.equal(active.includes("state_referendum"), false);
	assert.equal(active.includes("municipal_referendum"), false);

	// Even if a catalogue.elections or turnout.series entry had a referendum kind, it stays out of history & turnout.
	const withRefElection = structuredClone(catalogue);
	withRefElection.elections.push({
		slug: "buergerentscheid-2024",
		kind: "municipal_referendum",
		date: "2024-03-10",
		round: 1,
		title: { de: "Bürgerentscheid 2024", en: "Municipal referendum 2024" },
		result_status: "final",
		coverage: "municipality",
	});
	assert.equal(publishedElectionKinds(withRefElection).includes("municipal_referendum"), false);
	const pages = buildPageList(withRefElection, new Map(), {
		historiesByKind: new Map([
			[
				"municipal_referendum",
				{
					kind: "municipal_referendum",
					series: [],
					turnout: { kind: "municipal_referendum", points: [] },
					seats: [],
					gaps: [],
					sources: [],
					area: catalogue.area,
					release: catalogue.release,
				},
			],
		]),
		hasDirectVotes: true,
	});
	assert.equal(
		pages.some((p) => p.view === "history" && p.seriesKind === "municipal_referendum"),
		false,
		"Referendum must never get a /verlauf/ page",
	);
	assert.equal(
		pages.some((p) => p.view === "elections" && p.filterKind === "municipal_referendum"),
		false,
		"Referendum must never get a /wahlen/<kind>/ filter page",
	);
	assert.equal(
		pages.some(
			(p) => p.view === "directVotes" && p.paths.de === "/abstimmungen/" && p.paths.en === "/en/direct-votes/",
		),
		true,
	);

	const turnoutWithRef = structuredClone(turnout);
	turnoutWithRef.series.push({
		kind: "state_referendum",
		points: [
			{
				election: "volksentscheid-2012",
				date: "2012-09-16",
				turnout: {
					basis: "all",
					entitled: 5000,
					voters: 2000,
					turnout_percent: 40.0,
					ballot_box_percent: null,
					with_card: null,
					with_card_percent: null,
					invalid: 20,
					valid: 1980,
				},
				joined: false,
				break_reason: null,
			},
		],
	});
	const turnoutVm = buildTurnoutViewModel(turnoutWithRef, catalogue, "de");
	assert.equal(
		turnoutVm.turnoutSeries.some((s) => s.id.includes("referendum")),
		false,
		"Turnout chart must exclude referendum series",
	);
	assert.equal(
		turnoutVm.rows.some((r) => isReferendumKind(r.kind)),
		false,
		"Turnout table must exclude referendum rows",
	);
	const homeTurnout = buildHomeTurnoutSummary(turnoutWithRef, "de");
	assert.equal(
		homeTurnout.series.some((s) => s.id.includes("referendum")),
		false,
		"Start turnout summary must exclude referendum series",
	);
	assert.equal(
		homeTurnout.lastValues.some((v) => isReferendumKind(v.kind)),
		false,
		"Start turnout text must exclude referendum kinds",
	);
});

test("getOptionalDirectVotes and getOptionalPlaces return null when absent and fail loudly on invalid payloads", async () => {
	const tmpDir = await mkdtemp(path.join(os.tmpdir(), "wahlen-opt-dv-places-"));
	const dvFile = path.join(tmpDir, `v1/elections/${FIXTURE_ARS}/direct-votes.json`);
	const placesFile = path.join(tmpDir, `v1/elections/${FIXTURE_ARS}/places.json`);
	try {
		await cp(fixtureApi, tmpDir, { recursive: true });
		await rm(dvFile);
		await rm(placesFile);

		await withEnv({ WAHLEN_API_DIR: tmpDir, WAHLEN_ARS: undefined }, async () => {
			assert.equal(await getOptionalDirectVotes(FIXTURE_ARS, "2026-03-01.1"), null);
			assert.equal(await getOptionalPlaces(FIXTURE_ARS, "2026-03-01.1"), null);
		});

		await writeFile(dvFile, '{"broken":true}', "utf8");
		await writeFile(placesFile, "{not-json", "utf8");
		await withEnv({ WAHLEN_API_DIR: tmpDir, WAHLEN_ARS: undefined }, async () => {
			await assert.rejects(
				() => getOptionalDirectVotes(FIXTURE_ARS, "2026-03-01.1"),
				(err) => err instanceof Error && err.message.includes("direct-votes.json"),
			);
			await assert.rejects(
				() => getOptionalPlaces(FIXTURE_ARS, "2026-03-01.1"),
				(err) => err instanceof Error && err.message.includes("places.json"),
			);
		});
	} finally {
		await rm(tmpDir, { recursive: true, force: true });
	}
});
