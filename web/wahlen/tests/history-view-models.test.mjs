// Unit tests for src/lib/history-view-models.ts (Requirements 3, 4 & 6).

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import {
	buildHistoryViewModel,
	buildHomeTurnoutSummary,
	buildTurnoutViewModel,
} from "../src/lib/history-view-models.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApi = path.join(pkgRoot, "tests/fixture/api/v1/elections/039990001001");

async function loadFixture() {
	const catalogue = JSON.parse(
		await readFile(path.join(pkgRoot, "tests/fixture/api/v1/elections/039990001001.json"), "utf8"),
	);
	const federalHistory = JSON.parse(await readFile(path.join(fixtureApi, "history/federal.json"), "utf8"));
	const municipalHistory = JSON.parse(await readFile(path.join(fixtureApi, "history/municipal_council.json"), "utf8"));
	const turnoutHistory = JSON.parse(await readFile(path.join(fixtureApi, "turnout.json"), "utf8"));
	return { catalogue, federalHistory, municipalHistory, turnoutHistory };
}

test("buildHistoryViewModel builds lines, full party/election table, and CSV with null preserved as empty", async () => {
	const { catalogue, federalHistory, municipalHistory } = await loadFixture();
	const model = buildHistoryViewModel(federalHistory, "second_vote", catalogue, "de");

	assert.equal(model.columns.length, 3);
	assert.deepEqual(
		model.columns.map((c) => c.year),
		["2017", "2021", "2025"],
	);
	// Every party across 2017-2025 (including BSW, PIRATEN, ÖDP) is in the table.
	assert.ok(model.rows.length >= 13);
	assert.ok(model.unfoldedSeries.length >= 5);
	assert.ok(model.foldedSeries.length >= 6);

	// Party that comes (BSW) has dashes in 2017 & 2021 and exact values in 2025.
	const bswRow = model.rows.find((r) => r.partyKey === "bsw");
	assert.ok(bswRow);
	assert.equal(bswRow.cells[0].shareText, "–");
	assert.equal(bswRow.cells[1].shareText, "–");
	assert.equal(bswRow.cells[2].shareText, "4,2\u00A0%");

	// Party that comes, leaves, and returns (ÖDP) keeps its break reason in folded series.
	const oedpSeries = model.foldedSeries.find((s) => s.label === "ÖDP");
	assert.ok(oedpSeries);
	assert.equal(oedpSeries.points[1].joined, false);
	assert.ok(oedpSeries.points[1].breakReason);

	// CSV decodes cleanly with party names, shares, and votes.
	const csv = decodeURIComponent(model.csvHref.slice("data:text/csv;charset=utf-8,".length));
	assert.match(csv, /Christlich Demokratische Union Deutschlands,cdu/);
	assert.match(csv, /Bündnis Sahra Wagenknecht,bsw,,,,,4\.2,170/);

	// Municipal history includes its named gap.
	const munModel = buildHistoryViewModel(municipalHistory, undefined, catalogue, "de");
	assert.equal(munModel.gaps.length, 1);
	assert.match(munModel.gaps[0].note, /2013 bis 2018/);
});

test("history and election share displays render '< 0,1 %' / '< 0.1 %' for 0.0 with votes > 0 while CSV keeps raw 0", async () => {
	const { catalogue, federalHistory } = await loadFixture();
	const mutated = structuredClone(federalHistory);
	const folded = mutated.series.find((s) => s.contest === "second_vote" && s.folded);
	assert.ok(folded);
	folded.points[0].share_percent = 0;
	folded.points[0].votes = 2;

	const deModel = buildHistoryViewModel(mutated, "second_vote", catalogue, "de");
	const colIdx = deModel.columns.findIndex((c) => c.slug === folded.points[0].election);
	assert.ok(colIdx >= 0);
	const deRow = deModel.rows.find((r) => r.partyKey === folded.party.key);
	assert.equal(deRow?.cells[colIdx].shareText, "<\u00A00,1\u00A0%");
	assert.equal(deRow?.cells[colIdx].rawShare, 0);
	const deFoldedRow = deModel.foldedTableRows.find((r) => r.id === `${folded.contest}:${folded.party.key}`);
	assert.equal(deFoldedRow?.cells[colIdx].shareText, "<\u00A00,1\u00A0%");
	const deChartPt = deModel.foldedSeries.find((s) => s.id === `${folded.contest}:${folded.party.key}`)?.points[0];
	assert.equal(deChartPt?.valueText, "<\u00A00,1\u00A0%");
	const csv = decodeURIComponent(deModel.csvHref.slice("data:text/csv;charset=utf-8,".length));
	assert.ok(csv.includes(",0,2"), "CSV must keep raw 0 share figure");

	const enModel = buildHistoryViewModel(mutated, "second_vote", catalogue, "en");
	const enRow = enModel.rows.find((r) => r.partyKey === folded.party.key);
	assert.equal(enRow?.cells[colIdx].shareText, "<\u00A00.1\u00A0%");
});

test("buildTurnoutViewModel separates kinds without overall turnout, builds postal chart, table and CSV", async () => {
	const { catalogue, turnoutHistory } = await loadFixture();
	const model = buildTurnoutViewModel(turnoutHistory, catalogue, "de");

	// Federal & municipal_council have turnout_percent; european (without_postal) is omitted from chart and named.
	assert.equal(model.turnoutSeries.length, 2);
	assert.deepEqual(model.kindsWithoutOverallLabels, ["Europawahl"]);
	assert.equal(model.postalSeries.length, 2);
	assert.equal(model.rows.length, 5);
	assert.equal(model.rows[0].slug, "bundestagswahl-2025");
	assert.equal(model.rows[0].turnoutPercentText, "82,0\u00A0%");
	assert.equal(model.rows[0].withCardPercentText, "24,0\u00A0%");

	const euRow = model.rows.find((r) => r.slug === "europawahl-2024");
	assert.equal(euRow?.turnoutPercentText, "–");
	assert.equal(euRow?.withCardPercentText, "–");

	const csv = decodeURIComponent(model.csvHref.slice("data:text/csv;charset=utf-8,".length));
	assert.match(csv, /Bundestagswahl 2025,2025-02-23/);
	assert.match(csv, /Europawahl 2024,2024-06-09/);
});

test("buildHomeTurnoutSummary finds earliest year and formats last values for every kind", async () => {
	const { turnoutHistory } = await loadFixture();
	const summary = buildHomeTurnoutSummary(turnoutHistory, "de");
	assert.equal(summary.earliestYear, "2017");
	assert.equal(summary.series.length, 2);
	assert.equal(summary.lastValues.length, 3);
	assert.match(summary.lastValues[0].text, /82,0/);
	assert.match(summary.lastValues[1].text, /ohne Briefwahl/);
});

test("R2-F4: omitted turnout note blames missing postal votes only when basis is without_postal", async () => {
	const { catalogue, turnoutHistory } = await loadFixture();
	const mutated = structuredClone(turnoutHistory);
	const mun = mutated.series.find((s) => s.kind === "municipal_council");
	assert.ok(mun);
	for (const pt of mun.points) {
		pt.turnout.basis = "all";
		pt.turnout.entitled = null;
		pt.turnout.turnout_percent = null;
	}

	const deModel = buildTurnoutViewModel(mutated, catalogue, "de");
	assert.ok(Array.isArray(deModel.omittedTurnoutNotes), "Expected omittedTurnoutNotes on TurnoutViewModel");
	const munNoteDe = deModel.omittedTurnoutNotes.find((n) => n.includes("Gemeindewahl"));
	assert.ok(munNoteDe, "Expected omitted turnout note for Gemeindewahl");
	assert.doesNotMatch(
		munNoteDe,
		/Briefwahl/i,
		`Basis 'all' with null entitled must not blame postal votes: ${munNoteDe}`,
	);
	const euNoteDe = deModel.omittedTurnoutNotes.find((n) => n.includes("Europawahl"));
	assert.ok(euNoteDe && /Briefwahl/i.test(euNoteDe), "Basis 'without_postal' keeps postal-votes explanation");

	const enModel = buildTurnoutViewModel(mutated, catalogue, "en");
	const munNoteEn = enModel.omittedTurnoutNotes.find((n) => n.includes("Municipal council election"));
	assert.ok(munNoteEn, "Expected EN omitted turnout note for municipal council");
	assert.doesNotMatch(munNoteEn, /postal/i, `EN basis 'all' must not blame postal votes: ${munNoteEn}`);
});

test("a kind whose elections lack turnout for two different reasons names both, never 'the source states none'", async () => {
	const { catalogue, turnoutHistory } = await loadFixture();
	const mutated = structuredClone(turnoutHistory);
	const european = mutated.series.find((s) => s.kind === "european");
	assert.ok(european);
	assert.equal(european.points[0].turnout.basis, "without_postal");
	const unstated = structuredClone(european.points[0]);
	unstated.election = "europawahl-2019";
	unstated.date = "2019-05-26";
	unstated.turnout.basis = "unknown";
	european.points.unshift(unstated);

	for (const [locale, kind, omitted, notStated, never] of [
		["de", "Europawahl", /fehlt die Briefwahl/, /gibt die Quelle nicht an/, /keine Wahlbeteiligung/],
		["en", "European election", /omits postal votes/, /does not state whether/, /states no turnout/],
	]) {
		const notes = buildTurnoutViewModel(mutated, catalogue, locale).omittedTurnoutNotes;
		assert.equal(notes.length, 1, notes.join(" | "));
		assert.match(notes[0], omitted);
		assert.match(notes[0], notStated);
		assert.ok(notes[0].includes(kind), notes[0]);
		assert.doesNotMatch(notes[0], never);
	}
});

test("R2-F8: history CSV always has a basis column and mixed-basis folded table/CSV label every election", async () => {
	const { catalogue, federalHistory } = await loadFixture();
	const single = buildHistoryViewModel(federalHistory, "second_vote", catalogue, "de");
	const singleCsv = decodeURIComponent(single.csvHref.slice("data:text/csv;charset=utf-8,".length));
	assert.match(singleCsv.split("\r\n")[0], /Zählgrundlage/, "Single-basis history CSV must carry a basis column");
	assert.match(singleCsv, /Urne und Brief/);

	const mixed = structuredClone(federalHistory);
	mixed.turnout.points[0].turnout.basis = "ballot_box";
	for (const s of mixed.series) {
		for (const pt of s.points) {
			if (pt.election === "bundestagswahl-2017") pt.basis = "ballot_box";
		}
	}
	const mixedModel = buildHistoryViewModel(mixed, "second_vote", catalogue, "de");
	assert.equal(mixedModel.hasMixedBases, true);
	assert.deepEqual(mixedModel.foldedTableColumnBases, ["an der Urne gezählt", "Urne und Brief", "Urne und Brief"]);
	const mixedCsv = decodeURIComponent(mixedModel.csvHref.slice("data:text/csv;charset=utf-8,".length));
	assert.match(mixedCsv.split("\r\n")[0], /2017 \(Zählgrundlage\)/);
	assert.match(mixedCsv.split("\r\n")[0], /2025 \(Zählgrundlage\)/);
	assert.match(mixedCsv, /an der Urne gezählt/);
});

test("L6: two elections of the same kind in one year get distinct table columns and CSV headers", async () => {
	const { catalogue, federalHistory } = await loadFixture();
	const runoff = structuredClone(federalHistory);
	runoff.turnout.points = [
		{ ...runoff.turnout.points[0], election: "bm-2020-1", date: "2020-05-10" },
		{ ...runoff.turnout.points[1], election: "bm-2020-2", date: "2020-05-24" },
	];
	for (const s of runoff.series) {
		s.points = [
			{ ...s.points[0], election: "bm-2020-1", date: "2020-05-10" },
			{ ...s.points[1], election: "bm-2020-2", date: "2020-05-24" },
		];
	}
	const de = buildHistoryViewModel(runoff, "second_vote", catalogue, "de");
	assert.equal(new Set(de.columns.map((c) => c.label)).size, 2, "History column labels must be unique within a year");
	assert.equal(new Set(de.foldedTableColumns).size, 2, "Folded table columns must be unique within a year");
	const headerCols = decodeURIComponent(de.csvHref.slice("data:text/csv;charset=utf-8,".length))
		.split("\r\n")[0]
		.split(",");
	assert.equal(new Set(headerCols).size, headerCols.length, `Duplicate CSV headers: ${headerCols.join(", ")}`);
});

test("Places M1: postalSeries carries with_card_percent values and turnoutSeries carries turnout_percent values", async () => {
	const { catalogue, turnoutHistory } = await loadFixture();
	const model = buildTurnoutViewModel(turnoutHistory, catalogue, "de");

	for (const apiSeries of turnoutHistory.series) {
		const expectedTurnout = apiSeries.points.map((pt) => pt.turnout.turnout_percent);
		const expectedPostal = apiSeries.points.map((pt) => pt.turnout.with_card_percent);
		if (expectedTurnout.some((v) => v !== null)) {
			const built = model.turnoutSeries.find((s) => s.id === `turnout:${apiSeries.kind}`);
			assert.ok(built, `Missing turnoutSeries for ${apiSeries.kind}`);
			assert.deepEqual(
				built.points.map((p) => p.value),
				expectedTurnout,
				`${apiSeries.kind}: turnoutSeries values must match turnout_percent`,
			);
		}
		if (expectedPostal.some((v) => v !== null)) {
			const built = model.postalSeries.find((s) => s.id === `postal:${apiSeries.kind}`);
			assert.ok(built, `Missing postalSeries for ${apiSeries.kind}`);
			assert.deepEqual(
				built.points.map((p) => p.value),
				expectedPostal,
				`${apiSeries.kind}: postalSeries values must match with_card_percent`,
			);
		}
	}
});

test("Places M1: buildTurnoutViewModel preserves breaks (joined: false and break_reason) in turnout and postal series", async () => {
	const { catalogue, turnoutHistory } = await loadFixture();
	const mutated = structuredClone(turnoutHistory);
	const fed = mutated.series.find((s) => s.kind === "federal");
	assert.ok(fed && fed.points.length >= 2);
	fed.points[1].joined = false;
	fed.points[1].break_reason = {
		de: "Wahlrechtsänderung zwischen 2017 und 2021.",
		en: "Electoral law change between 2017 and 2021.",
	};

	const deModel = buildTurnoutViewModel(mutated, catalogue, "de");
	const turnoutFed = deModel.turnoutSeries.find((s) => s.id === "turnout:federal");
	const postalFed = deModel.postalSeries.find((s) => s.id === "postal:federal");
	assert.ok(turnoutFed && postalFed);
	assert.equal(turnoutFed.points[1].joined, false, "turnoutSeries must preserve joined: false across breaks");
	assert.equal(turnoutFed.points[1].breakReason, "Wahlrechtsänderung zwischen 2017 und 2021.");
	assert.equal(postalFed.points[1].joined, false, "postalSeries must preserve joined: false across breaks");
	assert.equal(postalFed.points[1].breakReason, "Wahlrechtsänderung zwischen 2017 und 2021.");
});

test("M2: unknown-basis turnout series states portal withholds overall turnout because postal basis is unstated", async () => {
	const { catalogue, turnoutHistory } = await loadFixture();
	const mutated = structuredClone(turnoutHistory);
	mutated.series.push({
		kind: "mayor",
		points: [
			{
				election: "buergermeisterwahl-2022",
				date: "2022-05-08",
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
				joined: false,
				break_reason: null,
			},
		],
	});

	const deModel = buildTurnoutViewModel(mutated, catalogue, "de");
	const deNote = deModel.omittedTurnoutNotes.join(" ");
	assert.doesNotMatch(deNote, /weist die Quelle keine Wahlbeteiligung aus/);
	assert.match(deNote, /Briefwahl.*Bürgermeisterwahl|Bürgermeisterwahl/);
	assert.match(deNote, /Quelle.*nicht an.*Briefwahl|offen/i);

	const enModel = buildTurnoutViewModel(mutated, catalogue, "en");
	const enNote = enModel.omittedTurnoutNotes.join(" ");
	assert.doesNotMatch(enNote, /The source states no turnout figure/i);
	assert.match(enNote, /does not state whether postal votes/i);
	assert.match(enNote, /Mayoral election/);
});
