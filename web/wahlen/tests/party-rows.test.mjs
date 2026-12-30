// Unit tests for PartyRows (Requirement 1, 2, 4, 7):
// Covers every required state with fixture data:
// with change; new; no comparison at all; uncompared option with reason;
// vanished parties; municipality mark; reference mark (1 area, 2 areas, none,
// alliance CDU/CSU note in CountingBasis); both marks; without either;
// folded rest with count and share; and shared bar/change scales starting at 0.

import assert from "node:assert/strict";
import { readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { findingsDe } from "../src/copy/findings-de.ts";
import { buildCountingBasisModel } from "../src/lib/counting-basis.ts";
import { computePartyRowsLayout } from "../src/lib/party-rows-layout.ts";
import { buildPartyRowsModel } from "../src/lib/party-rows-models.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureRoot = path.join(pkgRoot, "tests/fixture/api/v1/elections/039990001001");

async function loadFixtureJson(rel) {
	return JSON.parse(await readFile(path.join(fixtureRoot, rel), "utf8"));
}

test("PartyRows states: with change, new, uncompared reason, vanished parties, and folded rest with count & share", async () => {
	const catalogue = await loadFixtureJson("../039990001001.json");
	const btw25 = structuredClone(await loadFixtureJson("elections/bundestagswahl-2025.json"));
	const contest = btw25.result[0];

	// Inject a plain new party, a new party with extra context, an uncompared party with official reason, and a vanished party.
	contest.options[2].comparison = {
		with: null,
		points: null,
		votes: null,
		reason: { de: "Trat bei der vorherigen Wahl nicht an.", en: "Did not stand in the previous election." },
	};
	contest.options[3].comparison = {
		with: null,
		points: null,
		votes: null,
		reason: { de: "Zählgrundlage der Vorwahl unklar.", en: "Previous election basis unclear." },
	};
	contest.options[4].comparison = {
		with: null,
		points: null,
		votes: null,
		reason: {
			de: "Trat bei der vorherigen Wahl nicht an; neu gegründet aus Abspaltung.",
			en: "Did not stand in the previous election; newly formed after a split.",
		},
	};
	// Force folded row 0 to be uncompared with its own official reason (M1).
	const firstFolded = contest.options.find((o) => o.folded);
	assert.ok(firstFolded);
	firstFolded.comparison = {
		against: "bundestagswahl-2021",
		points: null,
		votes: null,
		reason: {
			de: "Bei der vorherigen Wahl keine Stimmen im Ort oder nicht angetreten.",
			en: "No votes in the previous election or did not stand.",
		},
	};
	contest.findings.gone = [
		{ party_key: "piraten", printed_name: "PIRATEN", printed_short: "PIRATEN", votes: 210, share_percent: 5.4 },
	];

	const model = buildPartyRowsModel({
		contest,
		areaName: btw25.area.name,
		areaArs: btw25.area.ars,
		references: btw25.references,
		referencesReason: btw25.references_reason,
		parties: catalogue.parties,
		elections: catalogue.elections,
		currentDate: btw25.election.date,
		locale: "de",
		showPpFold: true,
	});

	assert.equal(model.hasComparison, true);
	assert.equal(model.heading, "Ergebnis und Veränderung seit 2021");
	assert.equal(model.visibleRows[0].changeStatus, "value");
	assert.equal(model.visibleRows[2].changeStatus, "new");
	assert.equal(model.visibleRows[2].changePrimary, "neu");
	assert.equal(model.visibleRows[2].changeSecondary, "trat 2021 nicht an");
	assert.equal(model.visibleRows[3].changeStatus, "not_stated");
	assert.equal(model.visibleRows[3].changePrimary, "keine Angabe");
	assert.equal(model.visibleRows[4].changeStatus, "new");
	// M1 & Round-3 #10: visible not_stated rows and new-party rows whose reason adds more than the row
	// itself carry their official reason below the rows; plain "did not stand" is not repeated.
	assert.ok(
		model.uncomparedReasons.some((r) => r.reason === "Zählgrundlage der Vorwahl unklar."),
		"visible not_stated reason must be recorded",
	);
	assert.equal(
		model.uncomparedReasons.some((r) => r.reason === "Trat bei der vorherigen Wahl nicht an."),
		false,
		"plain new-party reason already stated by the row must not be repeated beneath the rows",
	);
	assert.ok(
		model.uncomparedReasons.some((r) => r.reason.includes("neu gegründet aus Abspaltung")),
		"new-party reason carrying extra information must still be printed beneath the rows",
	);
	assert.ok(
		(model.foldedUncomparedReasons ?? []).some((r) =>
			r.reason.includes("Bei der vorherigen Wahl keine Stimmen im Ort oder nicht angetreten."),
		),
		"folded uncompared row must carry the answer's own reason inside the fold",
	);
	assert.equal(model.vanishedSentence?.plainText, "2021 standen auch zur Wahl: PIRATEN (5,4\u00A0%).");
	assert.match(model.foldedSummary, /Übrige: 6 weitere unter 5 % \(7,4\u00A0%\)/);
	assert.equal(model.showPpFold, true);
	assert.equal(model.hasMunicipalityMark, false);
	assert.equal(model.referenceAreas.length, 0);
	assert.ok(model.referencesReason, "Zero reference areas surfaces references_reason");
});

test("PartyRows state: no comparison at all renders single column with official reason", async () => {
	const catalogue = await loadFixtureJson("../039990001001.json");
	const btw17 = await loadFixtureJson("elections/bundestagswahl-2017.json");
	const contest = btw17.result[0];

	const model = buildPartyRowsModel({
		contest,
		areaName: btw17.area.name,
		areaArs: btw17.area.ars,
		references: btw17.references,
		referencesReason: btw17.references_reason,
		parties: catalogue.parties,
		elections: catalogue.elections,
		currentDate: btw17.election.date,
		locale: "de",
		showPpFold: true,
	});

	assert.equal(model.hasComparison, false);
	assert.equal(model.heading, "Ergebnis");
	assert.equal(model.showPpFold, false);
	assert.ok(model.noComparisonReason && model.noComparisonReason.length > 0);
	for (const row of model.visibleRows) {
		assert.equal(row.changeStatus, "none");
		assert.equal(row.changeValue, null);
	}
});

test("PartyRows states: municipality mark only, reference mark only, both marks, two reference areas, and alliance note in CountingBasis", async () => {
	const catalogue = await loadFixtureJson("../039990001001.json");
	const btw25 = structuredClone(await loadFixtureJson("elections/bundestagswahl-2025.json"));
	const placeContest = structuredClone(btw25.places[0].contests[0]);
	// Populate municipality against entry (the checked-in fixture leaves against empty).
	placeContest.options[0].against = [
		{
			area_key: btw25.area.ars,
			name: placeContest.options[0].printed_short ?? placeContest.options[0].printed_name,
			share_percent: 31.2,
			points: 1.5,
			reason: null,
		},
	];

	// 1. Municipality mark only (place result, no larger reference areas)
	const muniOnly = buildPartyRowsModel({
		contest: placeContest,
		areaName: btw25.area.name,
		areaArs: btw25.area.ars,
		references: [],
		parties: catalogue.parties,
		elections: catalogue.elections,
		currentDate: btw25.election.date,
		locale: "de",
		isPlaceResult: true,
	});
	assert.equal(muniOnly.hasMunicipalityMark, true);
	assert.equal(muniOnly.referenceAreas.length, 0);
	assert.ok(muniOnly.visibleRows[0].municipalityValue !== null);
	assert.match(muniOnly.visibleRows[0].municipalityText ?? "", /Erlenhagen/);
	assert.equal(muniOnly.countingBasis.kind, "ballot_box");
	assert.equal(muniOnly.countingBasis.extraNotes.length, 0);

	// 2. Reference mark only (municipality result with 1 reference area + alliance CDU/CSU)
	const allianceReason = {
		de: "CDU und CSU treten nie im selben Bundesland an; im übergeordneten Vergleich werden ihre Stimmen zusammen als CDU/CSU gezählt.",
		en: "CDU and CSU never stand in the same state; their votes are counted together as CDU/CSU.",
	};
	const refs = [
		{
			area: { level: "state", key: "030000000000", name: { de: "Niedersachsen", en: "Lower Saxony" } },
			result: [],
			ballot_box_result: [],
			reason: null,
			source_id: "s-state",
		},
		{
			area: { level: "country", key: "000000000000", name: { de: "Bundesgebiet", en: "Federal territory" } },
			result: [],
			ballot_box_result: [],
			reason: allianceReason,
			source_id: "s-country",
		},
	];
	const muniContest = structuredClone(btw25.result[0]);
	muniContest.options[0].against = [
		{ area_key: "000000000000", name: "CDU/CSU", share_percent: 28.5, points: 2.2, reason: allianceReason },
	];
	const refOnly = buildPartyRowsModel({
		contest: muniContest,
		areaName: btw25.area.name,
		areaArs: btw25.area.ars,
		references: [refs[1]],
		parties: catalogue.parties,
		elections: catalogue.elections,
		currentDate: btw25.election.date,
		locale: "de",
		isPlaceResult: false,
	});
	assert.equal(refOnly.hasMunicipalityMark, false);
	assert.equal(refOnly.referenceAreas.length, 1);
	assert.equal(refOnly.referenceAreas[0].name, "Bundesgebiet");
	assert.equal(refOnly.referenceAreas[0].shape, "triangle");
	assert.equal(refOnly.visibleRows[0].referenceItems[0].label, "Bundesgebiet CDU/CSU 28,5\u00A0%");
	assert.equal(refOnly.countingBasis.extraNotes.length, 1);
	assert.match(refOnly.countingBasis.extraNotes[0].text, /CDU\/CSU/);

	// 3. Both municipality mark AND two larger reference areas on a ballot-box place result
	placeContest.options[0].against = [
		...(placeContest.options[0].against ?? []),
		{ area_key: "030000000000", name: "CDU", share_percent: 29.0, points: 1.5, reason: null },
		{ area_key: "000000000000", name: "CDU/CSU", share_percent: 25.7, points: 4.8, reason: allianceReason },
	];
	const bothMarks = buildPartyRowsModel({
		contest: placeContest,
		areaName: btw25.area.name,
		areaArs: btw25.area.ars,
		references: refs,
		parties: catalogue.parties,
		elections: catalogue.elections,
		currentDate: btw25.election.date,
		locale: "de",
		isPlaceResult: true,
	});
	assert.equal(bothMarks.hasMunicipalityMark, true);
	assert.equal(bothMarks.referenceAreas.length, 2);
	assert.deepEqual(
		bothMarks.referenceAreas.map((a) => [a.name, a.shape]),
		[
			["Niedersachsen", "triangle"],
			["Bundesgebiet", "diamond"],
		],
	);
	assert.match(
		bothMarks.countingBasis.explanation,
		/Erlenhagen und für Niedersachsen und Bundesgebiet nur die Ergebnisse aus dem Wahllokal/,
	);
	assert.equal(bothMarks.countingBasis.extraNotes.length, 1);
});

test("computePartyRowsLayout: shared scale (0-50, 0-75, 0-100%), bars start at 0, symmetric diverging change scale", () => {
	const makeRow = (id, value, changeValue, refVal = null) => ({
		id,
		value,
		municipalityValue: null,
		referenceMarks: refVal !== null ? [{ areaKey: "r", shape: "triangle", value: refVal }] : [],
		changeValue,
	});

	const l50 = computePartyRowsLayout([makeRow("a", 30.7, 5.0, 28.5), makeRow("b", 18.1, -10.3, 20.8)], [], {
		changeMode: "points",
	});
	assert.equal(l50.barScaleMax, 50);
	assert.equal(l50.barTicks[0].value, 0);
	assert.equal(l50.barTicks[0].xPct, 0);
	assert.equal(l50.rows[0].barWidthPct, 61.4);
	assert.equal(l50.rows[0].referenceMarks[0].xPct, 57);
	assert.equal(l50.changeScaleMax, 15);
	assert.equal(l50.rows[0].changeDirection, "up");
	assert.equal(l50.rows[0].changeRectX, 50);
	assert.equal(l50.rows[1].changeDirection, "down");
	assert.ok(l50.rows[1].changeRectX < 50);

	// Reference mark pushing scale from 50 to 75
	const l75 = computePartyRowsLayout([makeRow("a", 48.0, 0, 54.0)], [], { changeMode: "points" });
	assert.equal(l75.barScaleMax, 75);
	assert.equal(l75.rows[0].changeDirection, "zero");

	// High value pushing scale to 100
	const l100 = computePartyRowsLayout([makeRow("a", 82.0, null)], [], { changeMode: "points" });
	assert.equal(l100.barScaleMax, 100);
	assert.equal(l100.rows[0].barWidthPct, 82);
});

test("CountingBasis covers all three fixed texts in DE and EN", () => {
	for (const locale of ["de", "en"]) {
		const bAll = buildCountingBasisModel({ basis: "all", municipalityName: "Erlenhagen", locale });
		const bBox = buildCountingBasisModel({
			basis: "ballot_box",
			municipalityName: "Erlenhagen",
			referenceAreaNames: [locale === "de" ? "Deutschland" : "Germany"],
			locale,
		});
		const bUnk = buildCountingBasisModel({ basis: "unknown", municipalityName: "Erlenhagen", locale });
		assert.equal(bAll.kind, "all");
		assert.equal(bBox.kind, "ballot_box");
		assert.equal(bUnk.kind, "unknown");
		assert.ok(bBox.explanation.includes("Erlenhagen"));
		assert.ok(bBox.explanation.includes(locale === "de" ? "Deutschland" : "Germany"));
	}
});

test("M2: PartyRows surfaces sparkline reference-area legend entries including alliance aliases", async () => {
	const catalogue = await loadFixtureJson("../039990001001.json");
	const btw25 = await loadFixtureJson("elections/bundestagswahl-2025.json");
	const history = structuredClone(await loadFixtureJson("history/federal.json"));
	const cduSeries = history.series.find((s) => s.contest === "second_vote" && s.party.key === "cdu");
	assert.ok(cduSeries);

	history.reference_series = [
		{
			area: { level: "country", key: "000000000000", name: { de: "Republik", en: "Republic" } },
			series: [
				{
					...structuredClone(cduSeries),
					points: cduSeries.points.map((pt) => ({
						...pt,
						share_percent: pt.share_percent !== null ? Number((pt.share_percent - 2.0).toFixed(1)) : null,
						printed_name: "CDU/CSU",
					})),
				},
			],
		},
	];

	const modelDe = buildPartyRowsModel({
		contest: btw25.result[0],
		areaName: btw25.area.name,
		areaArs: btw25.area.ars,
		references: btw25.references,
		parties: catalogue.parties,
		elections: catalogue.elections,
		currentDate: btw25.election.date,
		locale: "de",
		history,
	});
	assert.equal(modelDe.hasSparklines, true);
	assert.equal(modelDe.sparklineReferenceAreas?.length, 1);
	assert.equal(modelDe.sparklineReferenceAreas?.[0]?.areaKey, "000000000000");
	assert.match(modelDe.sparklineReferenceAreas?.[0]?.legendText ?? "", /Republik/);
	assert.match(modelDe.sparklineReferenceAreas?.[0]?.legendText ?? "", /CDU\/CSU/);

	const modelEn = buildPartyRowsModel({
		contest: btw25.result[0],
		areaName: btw25.area.name,
		areaArs: btw25.area.ars,
		references: btw25.references,
		parties: catalogue.parties,
		elections: catalogue.elections,
		currentDate: btw25.election.date,
		locale: "en",
		history,
	});
	assert.equal(modelEn.sparklineReferenceAreas?.length, 1);
	assert.match(modelEn.sparklineReferenceAreas?.[0]?.legendText ?? "", /Republic/);
	assert.match(modelEn.sparklineReferenceAreas?.[0]?.legendText ?? "", /CDU\/CSU/);

	// A ballot that prints the alliance's own name needs no "CDU/CSU against CDU/CSU".
	const older = structuredClone(btw25.result[0]);
	const olderCdu = older.options.find((o) => o.party_key === "cdu");
	olderCdu.printed_name = "CDU/CSU";
	olderCdu.printed_short = "CDU/CSU";
	const modelOlder = buildPartyRowsModel({
		contest: older,
		areaName: btw25.area.name,
		areaArs: btw25.area.ars,
		references: btw25.references,
		parties: catalogue.parties,
		elections: catalogue.elections,
		currentDate: btw25.election.date,
		locale: "de",
		history,
	});
	assert.doesNotMatch(modelOlder.sparklineReferenceAreas?.[0]?.legendText ?? "", /gegen/);
});

test("L3 & Review 3 L2: every findings copy key has a dot-access outside comments, and no dead bar CSS or PlacesTable prop remains", async () => {
	async function collectSrc(dir, out = []) {
		for (const entry of await readdir(dir, { withFileTypes: true })) {
			const full = path.join(dir, entry.name);
			if (entry.isDirectory()) await collectSrc(full, out);
			else if (/\.(ts|svelte|astro)$/.test(entry.name)) out.push(full);
		}
		return out;
	}
	const stripComments = (text) =>
		text
			.replace(/\/\*[\s\S]*?\*\//g, "")
			.replace(/<!--[\s\S]*?-->/g, "")
			.replace(/(^|[^:])\/\/.*$/gm, "$1");
	const srcFiles = await collectSrc(path.join(pkgRoot, "src"));
	const consumerContents = (
		await Promise.all(
			srcFiles
				.filter((f) => !f.includes(`${path.sep}copy${path.sep}findings-`))
				.map(async (f) => stripComments(await readFile(f, "utf8"))),
		)
	).join("\n");

	const dynamicKeys = new Set();
	const unusedKeys = [];
	for (const group of ["basis", "sentences", "rows"]) {
		for (const key of Object.keys(findingsDe[group])) {
			if (dynamicKeys.has(`${group}.${key}`)) continue;
			if (!new RegExp(`\\.${key}\\b`).test(consumerContents)) unusedKeys.push(`${group}.${key}`);
		}
	}
	assert.deepEqual(unusedKeys, [], `Unused findings copy keys (no .key access): ${unusedKeys.join(", ")}`);

	const globalCss = await readFile(path.join(pkgRoot, "src/styles/global.css"), "utf8");
	assert.doesNotMatch(
		globalCss,
		/\.bar-(?:mark|fill|track-wrap)\b/,
		"global.css still styles deleted ResultBars classes",
	);

	const placesTable = await readFile(path.join(pkgRoot, "src/components/PlacesTable.svelte"), "utf8");
	assert.doesNotMatch(
		placesTable,
		/\bcsvIncludesFoldedNote\b/,
		"PlacesTable still carries unused csvIncludesFoldedNote prop",
	);
});

test("L3: PartyRows renders votes_only change when points is null and votes is non-null, with its official reason", async () => {
	const catalogue = await loadFixtureJson("../039990001001.json");
	const btw25 = structuredClone(await loadFixtureJson("elections/bundestagswahl-2025.json"));
	const contest = btw25.result[0];
	contest.options[1].comparison = {
		with: "bundestagswahl-2021",
		points: null,
		votes: 142,
		reason: {
			de: "Anteil der Vorwahl nicht ausgewiesen; nur Stimmenänderung bekannt.",
			en: "Previous share not reported; only vote change is known.",
		},
	};

	const modelDe = buildPartyRowsModel({
		contest,
		areaName: btw25.area.name,
		areaArs: btw25.area.ars,
		references: btw25.references,
		parties: catalogue.parties,
		elections: catalogue.elections,
		currentDate: btw25.election.date,
		locale: "de",
	});
	assert.equal(modelDe.changeMode, "points");
	assert.equal(modelDe.visibleRows[1].changeStatus, "votes_only");
	assert.equal(modelDe.visibleRows[1].changePrimary, "+142\u00A0Stimmen");
	assert.equal(modelDe.visibleRows[1].changeValue, null);
	assert.ok(
		modelDe.uncomparedReasons.some((r) => r.reason.includes("nur Stimmenänderung bekannt")),
		"votes_only row must carry its official reason",
	);

	const modelEn = buildPartyRowsModel({
		contest,
		areaName: btw25.area.name,
		areaArs: btw25.area.ars,
		references: btw25.references,
		parties: catalogue.parties,
		elections: catalogue.elections,
		currentDate: btw25.election.date,
		locale: "en",
	});
	assert.equal(modelEn.visibleRows[1].changeStatus, "votes_only");
	assert.equal(modelEn.visibleRows[1].changePrimary, "+142\u00A0votes");
	assert.ok(modelEn.uncomparedReasons.some((r) => r.reason.includes("only vote change is known")));
});

test("one scale per card: the lines beside the bars use the bars' own maximum", () => {
	const dates = ["2005-02-20", "2009-09-27", "2022-05-08"];
	const points = [52.3, 34.1, 46.4].map((value, i) => ({ date: dates[i], value, joined: i > 0 }));
	const row = {
		id: "a",
		value: 34.1,
		municipalityValue: null,
		referenceMarks: [],
		changeValue: null,
		sparkline: { points },
	};
	const options = { changeMode: "points", timelineDates: dates };
	const layout = computePartyRowsLayout([row], [], options);
	assert.equal(layout.sparkScaleMax, layout.barScaleMax);
	assert.equal(layout.barScaleMax, 75);
	// Without a drawn line the history does not stretch the bars.
	assert.equal(computePartyRowsLayout([row], [], { ...options, timelineDates: dates.slice(1) }).barScaleMax, 50);
});
