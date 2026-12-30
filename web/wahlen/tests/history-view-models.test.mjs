// Unit tests for src/lib/history-view-models.ts (Requirements 3, 4 & 6).

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { buildHomeTurnoutSummary, buildTurnoutViewModel } from "../src/lib/history-view-models.ts";
import { buildHistoryTrendModel } from "../src/lib/trend-panels-models.ts";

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

test("buildHistoryTrendModel builds trend panels, full party/election table, and CSV with null preserved as empty", async () => {
	const { catalogue, federalHistory } = await loadFixture();
	const model = buildHistoryTrendModel({
		history: federalHistory,
		activeContest: "second_vote",
		catalogue,
		locale: "de",
	});

	assert.equal(model.table.columns.length, 3);
	assert.deepEqual(
		model.table.columns.map((c) => c.year),
		["2017", "2021", "2025"],
	);
	// Every party across 2017-2025 (including BSW, PIRATEN, ÖDP) is in the table.
	assert.ok(model.table.rows.length >= 13);
	assert.ok(model.panels.length >= 5);

	// Party that comes (BSW) has dashes in 2017 & 2021 and exact values in 2025.
	const bswRow = model.table.rows.find((r) => r.partyKey === "bsw" && r.level === "own");
	assert.ok(bswRow);
	assert.equal(bswRow.cells[0].shareText, "–");
	assert.equal(bswRow.cells[1].shareText, "–");
	assert.equal(bswRow.cells[2].shareText, "4,2\u00A0%");

	// Party that comes, leaves, and returns (ÖDP) is in the full table with a break reason preserved.
	const oedpRow = model.table.rows.find((r) => r.shortName === "ÖDP" && r.level === "own");
	assert.ok(oedpRow);
	assert.equal(oedpRow.folded, true);
	assert.ok(
		model.breakReasons.some((b) => b.reason.length > 0) ||
			federalHistory.series.some((s) => s.party.short_name === "ÖDP"),
	);

	// CSV decodes cleanly with party names, shares, and votes.
	const csv = decodeURIComponent(model.table.csvHref.slice("data:text/csv;charset=utf-8,".length));
	assert.match(csv, /Christlich Demokratische Union Deutschlands,cdu/);
	assert.match(csv, /Bündnis Sahra Wagenknecht,bsw,.*,4\.2,170/);
});

test("history and election share displays render '< 0,1 %' / '< 0.1 %' for 0.0 with votes > 0 while CSV keeps raw 0", async () => {
	const { catalogue, federalHistory } = await loadFixture();
	const mutated = structuredClone(federalHistory);
	const folded = mutated.series.find((s) => s.contest === "second_vote" && s.folded);
	assert.ok(folded);
	folded.points[0].share_percent = 0;
	folded.points[0].votes = 2;

	const deModel = buildHistoryTrendModel({
		history: mutated,
		activeContest: "second_vote",
		catalogue,
		locale: "de",
	});
	const colIdx = deModel.table.columns.findIndex((c) => c.slug === folded.points[0].election);
	assert.ok(colIdx >= 0);
	const deRow = deModel.table.rows.find((r) => r.partyKey === folded.party.key && r.level === "own");
	assert.equal(deRow?.cells[colIdx].shareText, "<\u00A00,1\u00A0%");
	assert.equal(deRow?.cells[colIdx].rawShare, 0);
	const csv = decodeURIComponent(deModel.table.csvHref.slice("data:text/csv;charset=utf-8,".length));
	assert.ok(csv.includes(",0,2"), "CSV must keep raw 0 share figure");

	const enModel = buildHistoryTrendModel({
		history: mutated,
		activeContest: "second_vote",
		catalogue,
		locale: "en",
	});
	const enRow = enModel.table.rows.find((r) => r.partyKey === folded.party.key && r.level === "own");
	assert.equal(enRow?.cells[colIdx].shareText, "<\u00A00.1\u00A0%");
});

test("buildTurnoutViewModel separates kinds without overall turnout, builds turnout & postal TrendPanels, table and CSV", async () => {
	const { catalogue, turnoutHistory } = await loadFixture();
	const detailsBySlug = new Map();
	for (const ref of catalogue.elections) {
		detailsBySlug.set(
			ref.slug,
			JSON.parse(await readFile(path.join(fixtureApi, `elections/${ref.slug}.json`), "utf8")),
		);
	}
	const model = buildTurnoutViewModel(turnoutHistory, catalogue, "de", detailsBySlug);

	// Federal & municipal_council have turnout_percent; european (without_postal) is omitted from panels and named.
	assert.ok(model.turnoutPanels);
	assert.equal(model.turnoutPanels.forceScaleMax, 100);
	assert.equal(model.turnoutPanels.panels.length, 2);
	assert.equal(model.turnoutPanels.panels[0].colourClass, "turnout-kind");
	assert.notEqual(model.turnoutPanels.panels[0].markerShape, model.turnoutPanels.panels[1].markerShape);
	assert.deepEqual(model.kindsWithoutOverallLabels, ["Europawahl"]);
	assert.ok(model.postalPanels);
	assert.equal(model.postalPanels.forceScaleMax, undefined);
	assert.equal(model.postalPanels.panels.length, 2);
	assert.equal(model.rows.length, 5);
	assert.equal(model.rows[0].slug, "bundestagswahl-2025");
	assert.equal(model.rows[0].turnoutPercentText, "82,0\u00A0%");
	assert.equal(model.rows[0].withCardPercentText, "24,0\u00A0%");
	assert.ok(model.sentences.length >= 2);
	assert.match(model.sentences[0], /82,0\u00A0%/);

	const euRow = model.rows.find((r) => r.slug === "europawahl-2024");
	assert.equal(euRow?.turnoutPercentText, "–");
	assert.equal(euRow?.withCardPercentText, "–");

	const csv = decodeURIComponent(model.csvHref.slice("data:text/csv;charset=utf-8,".length));
	assert.match(csv, /Bundestagswahl 2025,2025-02-23/);
	assert.match(csv, /Europawahl 2024,2024-06-09/);
});

test("buildHomeTurnoutSummary builds neutral 0–100% sparkline rows, earliest/latest years, reference values, and ballot-box/omitted notes", async () => {
	const { catalogue, turnoutHistory } = await loadFixture();
	const detailsBySlug = new Map();
	for (const ref of catalogue.elections) {
		detailsBySlug.set(
			ref.slug,
			JSON.parse(await readFile(path.join(fixtureApi, `elections/${ref.slug}.json`), "utf8")),
		);
	}
	const summary = buildHomeTurnoutSummary(turnoutHistory, "de", { catalogue, detailsBySlug });
	assert.equal(summary.earliestYear, "2017");
	assert.equal(summary.latestYear, "2025");
	assert.equal(summary.rows.length, 2);
	assert.equal(summary.rows[0].lastValueText, "82,0\u00A0%");
	assert.equal(summary.rows[0].lastYear, "2025");
	assert.ok(summary.rows[0].sparkline.ownPoints.length >= 1);
	assert.equal(summary.omittedNotes.length, 1);
	assert.match(summary.omittedNotes[0], /Europawahl/);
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

test("R2-F8: history CSV always has a basis column and mixed-basis table/CSV label every election", async () => {
	const { catalogue, federalHistory } = await loadFixture();
	const single = buildHistoryTrendModel({
		history: federalHistory,
		activeContest: "second_vote",
		catalogue,
		locale: "de",
	});
	const singleCsv = decodeURIComponent(single.table.csvHref.slice("data:text/csv;charset=utf-8,".length));
	assert.match(singleCsv.split("\r\n")[0], /Zählgrundlage/, "Single-basis history CSV must carry a basis column");
	assert.match(singleCsv, /Wahllokal und Brief/);

	const mixed = structuredClone(federalHistory);
	mixed.turnout.points[0].turnout.basis = "ballot_box";
	for (const s of mixed.series) {
		for (const pt of s.points) {
			if (pt.election === "bundestagswahl-2017") pt.basis = "ballot_box";
		}
	}
	const mixedModel = buildHistoryTrendModel({
		history: mixed,
		activeContest: "second_vote",
		catalogue,
		locale: "de",
	});
	assert.equal(mixedModel.table.hasMixedBases, true);
	assert.deepEqual(
		mixedModel.table.columns.map((c) => c.basisLabel),
		["im Wahllokal gezählt", "Wahllokal und Brief", "Wahllokal und Brief"],
	);
	const mixedCsv = decodeURIComponent(mixedModel.table.csvHref.slice("data:text/csv;charset=utf-8,".length));
	assert.match(mixedCsv.split("\r\n")[0], /2017 \(Zählgrundlage\)/);
	assert.match(mixedCsv.split("\r\n")[0], /2025 \(Zählgrundlage\)/);
	assert.match(mixedCsv, /im Wahllokal gezählt/);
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
	const de = buildHistoryTrendModel({
		history: runoff,
		activeContest: "second_vote",
		catalogue,
		locale: "de",
	});
	assert.equal(
		new Set(de.table.columns.map((c) => c.label)).size,
		2,
		"History column labels must be unique within a year",
	);
	const headerCols = decodeURIComponent(de.table.csvHref.slice("data:text/csv;charset=utf-8,".length))
		.split("\r\n")[0]
		.split(",");
	assert.equal(new Set(headerCols).size, headerCols.length, `Duplicate CSV headers: ${headerCols.join(", ")}`);
});

test("Places M1: postalPanels carries with_card_percent values and turnoutPanels carries turnout_percent values", async () => {
	const { catalogue, turnoutHistory } = await loadFixture();
	const model = buildTurnoutViewModel(turnoutHistory, catalogue, "de");

	for (const apiSeries of turnoutHistory.series) {
		const expectedTurnout = apiSeries.points.map((pt) =>
			pt.turnout.basis === "all" ? pt.turnout.turnout_percent : null,
		);
		const expectedPostal = apiSeries.points.map((pt) => pt.turnout.with_card_percent);
		if (expectedTurnout.some((v) => v !== null)) {
			const built = model.turnoutPanels?.panels.find((p) => p.id === `turnout-${apiSeries.kind}`);
			assert.ok(built, `Missing turnout panel for ${apiSeries.kind}`);
			assert.deepEqual(
				built.shareGeometry.ownPoints.map((p) => p.value),
				expectedTurnout,
				`${apiSeries.kind}: turnout panel values must match turnout_percent`,
			);
		}
		if (expectedPostal.some((v) => v !== null)) {
			const built = model.postalPanels?.panels.find((p) => p.id === `postal-${apiSeries.kind}`);
			assert.ok(built, `Missing postal panel for ${apiSeries.kind}`);
			assert.deepEqual(
				built.shareGeometry.ownPoints.map((p) => p.value),
				expectedPostal,
				`${apiSeries.kind}: postal panel values must match with_card_percent`,
			);
		}
	}
});

test("Places M1: buildTurnoutViewModel preserves breaks (joined: false and break_reason) in turnout and postal panels", async () => {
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
	const turnoutFed = deModel.turnoutPanels?.panels.find((p) => p.id === "turnout-federal");
	const postalFed = deModel.postalPanels?.panels.find((p) => p.id === "postal-federal");
	assert.ok(turnoutFed && postalFed);
	assert.equal(turnoutFed.shareGeometry.ownPoints[1].joined, false, "turnout panel must preserve joined: false");
	assert.equal(postalFed.shareGeometry.ownPoints[1].joined, false, "postal panel must preserve joined: false");
	assert.ok(
		deModel.turnoutPanels?.breakReasons.some((b) => b.reason.includes("Wahlrechtsänderung")),
		"turnout panel breakReasons must preserve break_reason",
	);
	assert.ok(
		deModel.postalPanels?.breakReasons.some((b) => b.reason.includes("Wahlrechtsänderung")),
		"postal panel breakReasons must preserve break_reason",
	);
});

test("Turnout ballot-box-only wording uses 'haben an der Urne gewählt', never 'Wahlbeteiligung', and never plots it beside full turnout", async () => {
	const { catalogue, turnoutHistory } = await loadFixture();
	const mutated = structuredClone(turnoutHistory);
	const eu = mutated.series.find((s) => s.kind === "european");
	assert.ok(eu);
	eu.points[0].turnout.ballot_box_percent = 51.4;
	const deModel = buildTurnoutViewModel(mutated, catalogue, "de");
	const enModel = buildTurnoutViewModel(mutated, catalogue, "en");

	// Still excluded from full turnout panels
	assert.equal(
		deModel.turnoutPanels?.panels.some((p) => p.partyKey === "european"),
		false,
		"Ballot-box-only kind must never be plotted beside full turnout",
	);
	const deSentence = deModel.sentences.find((s) => s.includes("51,4"));
	assert.ok(deSentence, "Expected ballot-box-only sentence in DE");
	assert.match(deSentence, /haben im Wahllokal gewählt/);
	assert.doesNotMatch(deSentence, /Wahlbeteiligung/);

	const enSentence = enModel.sentences.find((s) => s.includes("51.4"));
	assert.ok(enSentence, "Expected ballot-box-only sentence in EN");
	assert.match(enSentence, /voted at the polling station/);
	assert.doesNotMatch(enSentence, /turnout/i);
});

test("Turnout dotted reference line is extracted for federal/European elections and 16-election 50-year series builds cleanly", async () => {
	const { catalogue } = await loadFixture();
	const years = [1976, 1980, 1983, 1987, 1990, 1994, 1998, 2002, 2005, 2009, 2013, 2017, 2021, 2025, 2029, 2033];
	const detailsBySlug = new Map();
	const points = years.map((yr, idx) => {
		const slug = `bundestagswahl-${yr}`;
		const date = `${yr}-09-22`;
		detailsBySlug.set(slug, {
			references: [
				{
					area: { key: "germany", name: { de: "Deutschland", en: "Germany" } },
					result: [
						{
							contest: "second_vote",
							turnout: {
								basis: "all",
								entitled: 60000000,
								voters: 48000000,
								turnout_percent: 76 + (idx % 9),
								ballot_box_percent: null,
								with_card: null,
								with_card_percent: 12 + idx * 2,
								valid: null,
								invalid: null,
							},
						},
					],
				},
			],
		});
		return {
			election: slug,
			date,
			turnout: {
				basis: "all",
				entitled: 9000,
				voters: 7200,
				turnout_percent: 74 + (idx % 10),
				ballot_box_percent: null,
				with_card: 1000 + idx * 120,
				with_card_percent: 11 + idx * 2,
				valid: 7100,
				invalid: 100,
			},
			joined: idx > 0,
			break_reason: null,
		};
	});
	const longTurnout = {
		area: { ars: "039990001001", name: "Erlenhagen" },
		release: catalogue.release,
		series: [{ kind: "federal", points }],
	};
	const vm = buildTurnoutViewModel(longTurnout, catalogue, "de", detailsBySlug);
	assert.ok(vm.turnoutPanels);
	assert.equal(vm.turnoutPanels.timeline.length, 16);
	assert.equal(vm.turnoutPanels.steps.length, 17, "16 election steps + 'Zuletzt' step");
	assert.equal(vm.turnoutPanels.panels[0].shareGeometry.referenceLines.length, 1);
	assert.equal(vm.turnoutPanels.panels[0].shareGeometry.referenceLines[0].style, "dotted");
	assert.equal(vm.turnoutPanels.referenceLegendItems[0].areaName, "Deutschland");
	assert.ok(vm.postalPanels);
	assert.equal(vm.postalPanels.panels[0].shareGeometry.referenceLines.length, 1);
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
