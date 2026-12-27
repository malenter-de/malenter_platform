// Unit tests for "So verschieden haben die Orte gewählt" strip-chart layout
// (beeswarm stacking for coinciding dots, shared scale, clamped labels) and
// view-model builder (same counting basis as places, never substituting total
// for missing ballot-box result, and latest election lookup on /ort/<place>/).

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { computePlacesStripLayout } from "../src/lib/places-strip-layout.ts";
import { buildPlacesStripModel, pickLatestPlaceStripElection } from "../src/lib/places-strip-models.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureRoot = path.join(pkgRoot, "tests/fixture/api/v1/elections/039990001001");

async function loadFixtureJson(rel) {
	return JSON.parse(await readFile(path.join(fixtureRoot, rel), "utf8"));
}

test("buildPlacesStripModel compares ballot-box places strictly against ballot_box_result and omits stroke when missing", async () => {
	const catalogue = await loadFixtureJson("../039990001001.json");
	const btw25 = await loadFixtureJson("elections/bundestagswahl-2025.json");
	const contest = btw25.result[0];

	const model = buildPlacesStripModel({
		detail: btw25,
		activeContest: contest,
		activeContestIndex: 0,
		catalogue,
		locale: "de",
		showPostalBelowNote: true,
	});
	assert.ok(model);
	assert.equal(model.hasMunicipalityStroke, true);
	assert.equal(model.places.length, btw25.places.length);
	assert.equal(model.defaultPlaceSlug, "");
	assert.match(model.leadText, /Urne/);
	assert.ok(model.postalBelowNote, "Pooled postal units note shown when postal districts exist");
	assert.ok(model.foldedOmittedNote, "Folded parties omission stated in one sentence");

	// Verify municipality stroke uses ballot_box_result, NOT total contest result!
	const cduBallotBox = btw25.ballot_box_result[0].options[0].share_percent;
	const cduTotal = contest.options[0].share_percent;
	assert.notEqual(cduBallotBox, cduTotal, "Fixture CDU ballot-box share differs from total");
	assert.equal(model.rows[0].municipalityValue, cduBallotBox);

	// Missing ballot_box_result -> never substitute municipality total!
	const withoutBb = { ...structuredClone(btw25), ballot_box_result: [] };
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
	assert.match(noStrokeModel.leadText, /Urnen-Gesamtergebnis.*nicht vor/);

	// Elections without places return null.
	const eu24 = await loadFixtureJson("elections/europawahl-2024.json");
	assert.equal(buildPlacesStripModel({ detail: eu24, activeContest: eu24.result[0], catalogue, locale: "de" }), null);
});

test("computePlacesStripLayout keeps coinciding dots distinct vertically while preserving exact X and clamping edge labels", () => {
	const rows = [
		{
			id: "r-tie",
			shortName: "Die Linke",
			fullName: "Die Linke",
			colourClass: "party-die-linke",
			municipalityValue: 7.1,
			municipalityShareText: "7,1\u00A0%",
			dots: [
				{ placeSlug: "a", placeName: "A-Dorf", value: 7.8, shareText: "7,8\u00A0%", ariaLabel: "A" },
				{ placeSlug: "b", placeName: "B-Dorf", value: 7.8, shareText: "7,8\u00A0%", ariaLabel: "B" },
				{ placeSlug: "c", placeName: "C-Dorf", value: 7.8, shareText: "7,8\u00A0%", ariaLabel: "C" },
				{ placeSlug: "d", placeName: "D-Dorf", value: 0.0, shareText: "0,0\u00A0%", ariaLabel: "D" },
				{ placeSlug: "e", placeName: "E-Dorf", value: 20.0, shareText: "20,0\u00A0%", ariaLabel: "E" },
			],
		},
	];

	for (const mode of ["wide", "narrow"]) {
		const layout = computePlacesStripLayout(rows, ["a", "b", "c", "d", "e"], {
			mode,
			width: mode === "wide" ? 780 : 320,
		});
		const row = layout.rows[0];
		const tied = row.dots.filter((d) => d.value === 7.8);
		assert.equal(tied.length, 3);
		// Exact X preserved for all three coinciding dots.
		assert.equal(tied[0].cx, tied[1].cx);
		assert.equal(tied[1].cx, tied[2].cx);
		// Distinct Y coordinates keep all three dots countable!
		const uniqueYs = new Set(tied.map((d) => d.cy));
		assert.equal(uniqueYs.size, 3, `Expected 3 distinct cy positions for 3 coinciding dots in ${mode}`);
		for (let i = 0; i < tied.length; i++) {
			for (let j = i + 1; j < tied.length; j++) {
				assert.ok(
					Math.abs(tied[i].cy - tied[j].cy) >= layout.dotR * 1.5,
					`Coinciding dots must separate vertically by >= 1.5*r in ${mode}`,
				);
			}
		}

		// Selected label sits strictly above the municipality stroke and all dots, and clamped inside plot bounds.
		for (const dot of row.dots) {
			assert.ok(dot.labelY < row.strokeTop, `Label Y ${dot.labelY} must sit above strokeTop ${row.strokeTop}`);
			assert.ok(dot.labelX > layout.plotLeft, `Label X ${dot.labelX} must stay right of plotLeft ${layout.plotLeft}`);
			assert.ok(dot.labelX < layout.width, `Label X ${dot.labelX} must stay inside SVG width ${layout.width}`);
		}
	}
});

test("pickLatestPlaceStripElection finds latest election of the active kind/contest containing the place", async () => {
	const placeDetail = await loadFixtureJson("places/oberdorf.json");
	const btw25 = await loadFixtureJson("elections/bundestagswahl-2025.json");
	const btw21 = await loadFixtureJson("elections/bundestagswahl-2021.json");
	const gem23 = await loadFixtureJson("elections/gemeindewahl-2023.json");
	const details = new Map([
		[btw25.election.slug, btw25],
		[btw21.election.slug, btw21],
		[gem23.election.slug, gem23],
	]);

	const fed = pickLatestPlaceStripElection(placeDetail, "federal", "second_vote", details);
	assert.equal(fed?.detail.election.slug, "bundestagswahl-2025");
	assert.equal(fed?.contest.kind, "second_vote");

	const fedFirst = pickLatestPlaceStripElection(placeDetail, "federal", "first_vote", details);
	assert.equal(fedFirst?.detail.election.slug, "bundestagswahl-2025");
	assert.equal(fedFirst?.contest.kind, "first_vote");

	const muni = pickLatestPlaceStripElection(placeDetail, "municipal_council", "single", details);
	assert.equal(muni?.detail.election.slug, "gemeindewahl-2023");
});

test("M1: pickLatestPlaceStripElection picks the chronologically latest election across all kinds, not kinds[0]", async () => {
	const placeDetail = await loadFixtureJson("places/oberdorf.json");
	const btw21 = await loadFixtureJson("elections/bundestagswahl-2021.json");
	const gem23 = await loadFixtureJson("elections/gemeindewahl-2023.json");
	const details = new Map([
		[btw21.election.slug, btw21],
		[gem23.election.slug, gem23],
	]);

	// federal is kinds[0], but gemeindewahl-2023 (2023-05-14) is newer than bundestagswahl-2021 (2021-09-26).
	const latest = pickLatestPlaceStripElection(placeDetail, undefined, undefined, details);
	assert.equal(latest?.detail.election.slug, "gemeindewahl-2023");
	assert.equal(latest?.contest.kind, "single");
});

test("M3: computePlacesStripLayout keeps 10, 16, and 30 coinciding dots separated and countable without row collision", () => {
	for (const count of [10, 16, 30]) {
		const slugs = Array.from({ length: count }, (_, i) => `ort-${String(i).padStart(2, "0")}`);
		const makeRow = (id, shortName) => ({
			id,
			shortName,
			fullName: shortName,
			colourClass: "party-cdu",
			municipalityValue: 25,
			municipalityShareText: "25,0\u00A0%",
			dots: slugs.map((slug, i) => ({
				placeSlug: slug,
				placeName: `Ort ${i + 1}`,
				value: 25,
				shareText: "25,0\u00A0%",
				ariaLabel: `Ort ${i + 1}: ${shortName} 25,0 %`,
			})),
		});

		for (const mode of ["wide", "narrow"]) {
			const layout = computePlacesStripLayout([makeRow("r1", "Partei A"), makeRow("r2", "Partei B")], slugs, {
				mode,
				width: mode === "wide" ? 780 : 320,
			});
			const [row1, row2] = layout.rows;
			const uniqueYs = new Set(row1.dots.map((d) => d.cy));
			assert.equal(
				uniqueYs.size,
				count,
				`${mode} count=${count}: expected ${count} distinct cy values, got ${uniqueYs.size}`,
			);
			for (let i = 0; i < row1.dots.length; i++) {
				for (let j = i + 1; j < row1.dots.length; j++) {
					const dist = Math.hypot(row1.dots[i].cx - row1.dots[j].cx, row1.dots[i].cy - row1.dots[j].cy);
					assert.ok(
						dist >= layout.dotR * 2,
						`${mode} count=${count}: dots ${i} and ${j} overlap (dist=${dist.toFixed(2)} < ${layout.dotR * 2})`,
					);
				}
			}
			const row1MaxY = Math.max(...row1.dots.map((d) => d.cy)) + layout.dotR;
			const row2LabelY = row2.dots[0].labelY;
			assert.ok(
				row1MaxY < row2LabelY,
				`${mode} count=${count}: row 1 bottom ${row1MaxY} reaches row 2 label ${row2LabelY}`,
			);
		}
	}
});

test("L2: computePlacesStripLayout assigns a valid tab stop even when the default place is absent from row 0", () => {
	const rows = [
		{
			id: "strip-row-0",
			shortName: "Partei A",
			fullName: "Partei A",
			colourClass: "party-cdu",
			municipalityValue: 30,
			municipalityShareText: "30,0\u00A0%",
			dots: [{ placeSlug: "ort-a", placeName: "Ort A", value: 30, shareText: "30,0\u00A0%", ariaLabel: "Ort A" }],
		},
		{
			id: "strip-row-1",
			shortName: "Partei B",
			fullName: "Partei B",
			colourClass: "party-spd",
			municipalityValue: 20,
			municipalityShareText: "20,0\u00A0%",
			dots: [
				{ placeSlug: "ort-a", placeName: "Ort A", value: 18, shareText: "18,0\u00A0%", ariaLabel: "Ort A" },
				{ placeSlug: "ort-b", placeName: "Ort B", value: 22, shareText: "22,0\u00A0%", ariaLabel: "Ort B" },
			],
		},
	];
	const layout = computePlacesStripLayout(rows, ["ort-a", "ort-b"], {
		mode: "wide",
		width: 780,
		defaultPlaceSlug: "ort-b",
	});
	const tabStops = layout.rows.flatMap((r) => r.dots.filter((d) => d.isInitialTabStop));
	assert.equal(tabStops.length, 1, "Must assign exactly one initial tab stop");
	assert.equal(tabStops[0].placeSlug, "ort-b");
});

test("M2: buildPlacesStripModel omits municipality stroke on mixed bases and includes a folded all-places table on place pages", async () => {
	const catalogue = await loadFixtureJson("../039990001001.json");
	const btw25 = structuredClone(await loadFixtureJson("elections/bundestagswahl-2025.json"));
	btw25.places[0].basis = "ballot_box";
	btw25.places[1].basis = "all";

	const electionModel = buildPlacesStripModel({
		detail: btw25,
		activeContest: btw25.result[0],
		activeContestIndex: 0,
		catalogue,
		locale: "de",
		showElectionContext: false,
	});
	assert.ok(electionModel);
	assert.equal(electionModel.hasMunicipalityStroke, false, "Mixed bases must omit single municipality stroke");
	assert.equal(electionModel.rows[0].municipalityValue, null);
	assert.equal(electionModel.placesTableFold, null, "Election page already has PlacesTable below");

	const placeModel = buildPlacesStripModel({
		detail: btw25,
		activeContest: btw25.result[0],
		activeContestIndex: 0,
		catalogue,
		locale: "de",
		defaultPlaceSlug: btw25.places[0].slug,
		showElectionContext: true,
	});
	assert.ok(placeModel);
	assert.equal(placeModel.hasMunicipalityStroke, false);
	assert.ok(placeModel.placesTableFold, "Place page must carry a folded all-places table for no-JS and print");
	assert.equal(placeModel.placesTableFold.showBasisColumn, true, "Mixed-basis fold must state each place's basis");
	assert.equal(placeModel.placesTableFold.rows.length, btw25.places.length);
	assert.match(placeModel.leadText, /aufklappbaren Tabelle/);
});
