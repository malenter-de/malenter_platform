// Unit tests for PlacesStripChart layout (shared scale, beeswarm stacking,
// municipality tick, reference marks) and view-model builder (same basis,
// lowest/highest in text, larger reference areas, and mixed bases).

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { computePlacesStripLayout } from "../src/lib/places-strip-layout.ts";
import { buildPlacesStripModel } from "../src/lib/places-strip-models.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureRoot = path.join(pkgRoot, "tests/fixture/api/v1/elections/039990001001");

async function loadFixtureJson(rel) {
	return JSON.parse(await readFile(path.join(fixtureRoot, rel), "utf8"));
}

test("buildPlacesStripModel compares ballot-box places strictly against ballot_box_result, prints lowest/highest in text, and omits stroke when missing", async () => {
	const catalogue = await loadFixtureJson("../039990001001.json");
	const btw25 = await loadFixtureJson("elections/bundestagswahl-2025.json");
	const contest = btw25.result[0];

	const model = buildPlacesStripModel({
		detail: btw25,
		activeContest: contest,
		activeContestIndex: 0,
		catalogue,
		locale: "de",
		hasMultiDistrictPlace: true,
	});
	assert.ok(model);
	assert.equal(model.hasMunicipalityStroke, true);
	assert.equal(model.places.length, btw25.places.length);
	assert.equal("defaultPlaceSlug" in model, false, "L2: dead defaultPlaceSlug must be removed from PlacesStripModel");
	assert.equal("summaryItems" in model.places[0], false, "L2: dead summaryItems must be removed from StripPlaceOption");
	assert.equal(model.countingBasis.kind, "ballot_box");
	assert.ok(model.sentence, "Headline leader sentence comes from places_findings");
	assert.doesNotMatch(
		model.sentence.plainText,
		/an der Urne|im Wahllokal/,
		"CountingBasis box above strip governs the sentence, so sentence drops ballot-box phrase",
	);
	assert.ok(model.rows[0].lowestText?.startsWith("niedrigster:"));
	assert.ok(model.rows[0].highestText?.startsWith("höchster:"));
	assert.equal(model.tableFoldLabel, "Alle Orte als Tabelle, mit Wahlbezirken");
	assert.ok(model.foldedOmittedNote, "Folded parties omission stated in one sentence");

	// Municipality stroke uses ballot_box_result, NOT total contest result.
	const cduBallotBox = btw25.ballot_box_result[0].options[0].share_percent;
	const cduTotal = contest.options[0].share_percent;
	assert.notEqual(cduBallotBox, cduTotal, "Fixture CDU ballot-box share differs from total");
	assert.equal(model.rows[0].municipalityValue, cduBallotBox);

	// Missing ballot_box_result -> never substitute municipality total!
	const withoutBb = { ...structuredClone(btw25), ballot_box_result: [] };
	if (withoutBb.places_findings?.[0]) {
		for (const p of withoutBb.places_findings[0].parties) p.municipality = null;
	}
	const noStrokeModel = buildPlacesStripModel({
		detail: withoutBb,
		activeContest: withoutBb.result[0],
		activeContestIndex: 0,
		catalogue,
		locale: "de",
	});
	assert.ok(noStrokeModel);
	assert.equal(noStrokeModel.hasMunicipalityStroke, false);
	assert.equal(noStrokeModel.rows[0].municipalityValue, null);

	// Elections without places return null.
	const eu24 = await loadFixtureJson("elections/europawahl-2024.json");
	assert.equal(buildPlacesStripModel({ detail: eu24, activeContest: eu24.result[0], catalogue, locale: "de" }), null);
});

test("buildPlacesStripModel renders 1 or 2 larger reference areas by answer name and notes alliance reason in CountingBasis", async () => {
	const catalogue = await loadFixtureJson("../039990001001.json");
	const btw25 = structuredClone(await loadFixtureJson("elections/bundestagswahl-2025.json"));
	btw25.references = [
		{
			area: { level: "state", key: "030000000000", name: { de: "Niedersachsen", en: "Lower Saxony" } },
			result: [],
			ballot_box_result: [],
			reason: null,
			source_id: "src-1",
		},
		{
			area: { level: "country", key: "000000000000", name: { de: "Bundesgebiet", en: "Federal territory" } },
			result: [],
			ballot_box_result: [],
			reason: {
				de: "CDU und CSU treten nie im selben Bundesland an; im übergeordneten Vergleich werden ihre Stimmen zusammen als CDU/CSU gezählt.",
				en: "CDU and CSU never stand in the same state; their votes are counted together as CDU/CSU.",
			},
			source_id: "src-2",
		},
	];
	btw25.places_findings[0].parties[0].references = [
		{ area_key: "030000000000", name: "CDU", share_percent: 29.5, votes: 1200000 },
		{ area_key: "000000000000", name: "CDU/CSU", share_percent: 25.7, votes: 8017289 },
	];

	const modelDe = buildPlacesStripModel({
		detail: btw25,
		activeContest: btw25.result[0],
		activeContestIndex: 0,
		catalogue,
		locale: "de",
	});
	assert.ok(modelDe);
	assert.equal(modelDe.referenceAreas.length, 2);
	assert.deepEqual(
		modelDe.referenceAreas.map((a) => [a.name, a.shape]),
		[
			["Niedersachsen", "triangle"],
			["Bundesgebiet", "diamond"],
		],
	);
	assert.match(modelDe.rows[0].headerRightText ?? "", /Niedersachsen 29,5/);
	assert.match(modelDe.rows[0].headerRightText ?? "", /Bundesgebiet CDU\/CSU 25,7/);
	assert.match(modelDe.countingBasis.explanation, /Niedersachsen und Bundesgebiet/);
	assert.equal(modelDe.countingBasis.extraNotes.length, 1);
	assert.match(modelDe.countingBasis.extraNotes[0].text, /CDU\/CSU/);

	const modelEn = buildPlacesStripModel({
		detail: btw25,
		activeContest: btw25.result[0],
		activeContestIndex: 0,
		catalogue,
		locale: "en",
	});
	assert.ok(modelEn);
	assert.match(modelEn.countingBasis.explanation, /Lower Saxony and Federal territory/);
	assert.match(modelEn.rows[0].headerRightText ?? "", /Federal territory CDU\/CSU 25\.7%/);
});

test("computePlacesStripLayout keeps coinciding dots distinct vertically and places reference marks above the strip", () => {
	const rows = [
		{
			id: "r-tie",
			shortName: "Die Linke",
			fullName: "Die Linke",
			colourClass: "party-die-linke",
			municipalityValue: 7.1,
			municipalityShareText: "7,1\u00A0%",
			referenceMarks: [
				{ areaKey: "000", areaName: "Bund", shape: "triangle", value: 9.4, label: "Bund 9,4 %" },
				{ areaKey: "030", areaName: "Land", shape: "diamond", value: 8.2, label: "Land 8,2 %" },
			],
			lowestText: "niedrigster: D-Dorf 0,0 %",
			highestText: "höchster: E-Dorf 20,0 %",
			headerRightText: "Ort 7,1 % · Bund 9,4 %",
			dots: [
				{
					placeSlug: "a",
					placeName: "A-Dorf",
					value: 7.8,
					shareText: "7,8\u00A0%",
					votesText: "10 Stimmen",
					hasVotes: true,
					ariaLabel: "A",
				},
				{
					placeSlug: "b",
					placeName: "B-Dorf",
					value: 7.8,
					shareText: "7,8\u00A0%",
					votesText: "10 Stimmen",
					hasVotes: true,
					ariaLabel: "B",
				},
				{
					placeSlug: "c",
					placeName: "C-Dorf",
					value: 7.8,
					shareText: "7,8\u00A0%",
					votesText: "10 Stimmen",
					hasVotes: true,
					ariaLabel: "C",
				},
				{
					placeSlug: "d",
					placeName: "D-Dorf",
					value: 0.0,
					shareText: "0,0\u00A0%",
					votesText: "0 Stimmen",
					hasVotes: true,
					ariaLabel: "D",
				},
				{
					placeSlug: "e",
					placeName: "E-Dorf",
					value: 20.0,
					shareText: "20,0\u00A0%",
					votesText: "25 Stimmen",
					hasVotes: true,
					ariaLabel: "E",
				},
			],
		},
	];

	const layout = computePlacesStripLayout(rows, { width: 640 });
	const row = layout.rows[0];
	const tied = row.dots.filter((d) => d.value === 7.8);
	assert.equal(tied.length, 3);
	assert.equal(tied[0].cx, tied[1].cx);
	assert.equal(tied[1].cx, tied[2].cx);
	assert.equal(new Set(tied.map((d) => d.cy)).size, 3, "3 coinciding dots need 3 distinct cy positions");
	assert.equal(row.referenceMarks.length, 2);
	for (const ref of row.referenceMarks) {
		assert.ok(ref.x >= layout.plotLeft && ref.x <= layout.plotRight);
		assert.ok(ref.y <= row.strokeTop, "Reference mark sits at or above strokeTop");
	}
});

test("computePlacesStripLayout keeps 10, 16, and 30 coinciding dots separated and countable", () => {
	for (const count of [10, 16, 30]) {
		const slugs = Array.from({ length: count }, (_, i) => `ort-${String(i).padStart(2, "0")}`);
		const rowInput = {
			id: "r1",
			shortName: "Partei A",
			fullName: "Partei A",
			colourClass: "party-cdu",
			municipalityValue: 25,
			municipalityShareText: "25,0\u00A0%",
			referenceMarks: [],
			lowestText: null,
			highestText: null,
			headerRightText: null,
			dots: slugs.map((slug, i) => ({
				placeSlug: slug,
				placeName: `Ort ${i + 1}`,
				value: 25,
				shareText: "25,0\u00A0%",
				votesText: "25 Stimmen",
				hasVotes: true,
				ariaLabel: `Ort ${i + 1}`,
			})),
		};

		const layout = computePlacesStripLayout([rowInput], { width: 640 });
		const [row1] = layout.rows;
		assert.equal(new Set(row1.dots.map((d) => d.cy)).size, count);
		for (let i = 0; i < row1.dots.length; i++) {
			for (let j = i + 1; j < row1.dots.length; j++) {
				const dist = Math.hypot(row1.dots[i].cx - row1.dots[j].cx, row1.dots[i].cy - row1.dots[j].cy);
				assert.ok(dist >= layout.dotR * 2, `count=${count}: dots ${i} and ${j} overlap`);
			}
		}
	}
});

test("buildPlacesStripModel omits municipality stroke on mixed bases", async () => {
	const catalogue = await loadFixtureJson("../039990001001.json");
	const btw25 = structuredClone(await loadFixtureJson("elections/bundestagswahl-2025.json"));
	btw25.places[0].basis = "ballot_box";
	btw25.places[1].basis = "all";
	for (const p of btw25.places_findings[0].parties) p.municipality = null;

	const model = buildPlacesStripModel({
		detail: btw25,
		activeContest: btw25.result[0],
		activeContestIndex: 0,
		catalogue,
		locale: "de",
	});
	assert.ok(model);
	assert.equal(model.hasMunicipalityStroke, false);
	assert.equal(model.countingBasis.kind, "mixed");
});

test("Review 3 L2: every PlacesStripModel and StripPlaceOption property is read by PlacesStripChart.svelte", async () => {
	const catalogue = await loadFixtureJson("../039990001001.json");
	const btw25 = await loadFixtureJson("elections/bundestagswahl-2025.json");
	const model = buildPlacesStripModel({
		detail: btw25,
		activeContest: btw25.result[0],
		activeContestIndex: 0,
		catalogue,
		locale: "de",
	});
	assert.ok(model);

	const stripComments = (text) =>
		text
			.replace(/\/\*[\s\S]*?\*\//g, "")
			.replace(/<!--[\s\S]*?-->/g, "")
			.replace(/(^|[^:])\/\/.*$/gm, "$1");
	const consumer = stripComments(await readFile(path.join(pkgRoot, "src/components/PlacesStripChart.svelte"), "utf8"));

	const unusedModelProps = Object.keys(model).filter((key) => !new RegExp(`\\.${key}\\b`).test(consumer));
	assert.deepEqual(unusedModelProps, [], `Unused PlacesStripModel properties: ${unusedModelProps.join(", ")}`);

	const unusedPlaceProps = Object.keys(model.places[0]).filter((key) => !new RegExp(`\\.${key}\\b`).test(consumer));
	assert.deepEqual(unusedPlaceProps, [], `Unused StripPlaceOption properties: ${unusedPlaceProps.join(", ")}`);
});
