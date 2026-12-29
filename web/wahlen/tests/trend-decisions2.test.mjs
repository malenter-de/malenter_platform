// Unit tests for Decisions 2 (2026-12-29):
// - Item 8: One party, one mark — deterministic across Start, History, and Place regardless of rank or language
// - Item 9: Share and Change panels carry middle/top and symmetric scale grid values without colliding
// - Item 10: First-value label stands strictly nearer to own first point than any reference/municipality first point

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { computeTrendChangeLayout, computeTrendShareLayout } from "../src/lib/trend-panels-layout.ts";
import { buildHistoryTrendModel, buildPlaceTrendModel } from "../src/lib/trend-panels-models.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApi = path.join(pkgRoot, "tests/fixture/api/v1/elections/039990001001");

const TIMELINE = [
	{ key: "bw-1980", date: "1980-10-05", year: "1980" },
	{ key: "bw-1987", date: "1987-01-25", year: "1987" },
	{ key: "bw-2005", date: "2005-09-18", year: "2005" },
	{ key: "bw-2025", date: "2025-02-23", year: "2025" },
];

function mkPts(vals) {
	return TIMELINE.map((slot, i) => ({
		key: slot.key,
		date: slot.date,
		value: vals[i],
		valueText: vals[i] !== null ? vals[i].toFixed(1).replace(".", ",") : "",
		joined: i > 0,
	}));
}

test("Decisions2 #8: same party gets identical marker shape on Start, History, and Place despite rank swap or extra local party", async () => {
	const catalogue = JSON.parse(
		await readFile(path.join(pkgRoot, "tests/fixture/api/v1/elections/039990001001.json"), "utf8"),
	);
	const fed = JSON.parse(await readFile(path.join(fixtureApi, "history/federal.json"), "utf8"));
	const place = JSON.parse(await readFile(path.join(fixtureApi, "places/oberdorf.json"), "utf8"));
	const detailsBySlug = new Map();
	for (const ref of catalogue.elections) {
		detailsBySlug.set(
			ref.slug,
			JSON.parse(await readFile(path.join(fixtureApi, `elections/${ref.slug}.json`), "utf8")),
		);
	}

	// Reverse the rank order in Oberdorf's latest federal contest AND add a local-only party
	// so rank-based assignment would swap SPD/GRÜNE/CDU marks.
	const placeClone = structuredClone(place);
	const fedKind = placeClone.kinds.find((k) => k.kind === "federal");
	assert.ok(fedKind);
	const secondSeries = fedKind.series.filter((s) => s.contest === "second_vote");
	const extraLocal = structuredClone(secondSeries[0]);
	extraLocal.party = { key: "local-extra", name: "Ortsliste Extra", short_name: "Extra" };
	extraLocal.folded = false;
	fedKind.series.push(extraLocal);

	const swappedDetails = new Map();
	for (const [slug, det] of detailsBySlug.entries()) {
		const copy = structuredClone(det);
		const pl = copy.places.find((p) => p.slug === "oberdorf");
		const c = pl?.contests.find((x) => x.kind === "second_vote");
		if (c) c.options.reverse();
		swappedDetails.set(slug, copy);
	}

	const startModel = buildHistoryTrendModel({
		history: fed,
		activeContest: "second_vote",
		mode: "start",
		catalogue,
		detailsBySlug,
		locale: "de",
	});
	const historyDe = buildHistoryTrendModel({
		history: fed,
		activeContest: "second_vote",
		mode: "history",
		catalogue,
		detailsBySlug,
		locale: "de",
	});
	const historyEn = buildHistoryTrendModel({
		history: fed,
		activeContest: "second_vote",
		mode: "history",
		catalogue,
		detailsBySlug,
		locale: "en",
	});
	const placeModel = buildPlaceTrendModel({
		placeDetail: placeClone,
		activeKind: "federal",
		activeContest: "second_vote",
		catalogue,
		detailsBySlug: swappedDetails,
		locale: "de",
	});
	assert.ok(placeModel);

	// Verify ranks genuinely differ between history and swapped place.
	assert.notEqual(historyDe.panels[0].partyKey, placeModel.panels[0].partyKey, "Fixture must swap panel rank");

	const byKey = (m) => new Map(m.panels.map((p) => [p.partyKey, p.markerShape]));
	const startShapes = byKey(startModel);
	const histDeShapes = byKey(historyDe);
	const histEnShapes = byKey(historyEn);
	const placeShapes = byKey(placeModel);

	// Every picture has strictly distinct marker shapes across all its panels.
	for (const [label, map] of [
		["start", startShapes],
		["historyDe", histDeShapes],
		["place", placeShapes],
	]) {
		assert.equal(new Set(map.values()).size, map.size, `${label} must give distinct marks to all panels`);
	}

	// Same party gets the exact same mark across Start, History DE, History EN, and swapped Place.
	for (const [partyKey, shape] of histDeShapes.entries()) {
		assert.equal(startShapes.get(partyKey), shape, `Start mark for ${partyKey} must match History`);
		assert.equal(histEnShapes.get(partyKey), shape, `EN mark for ${partyKey} must match DE`);
		if (placeShapes.has(partyKey)) {
			assert.equal(placeShapes.get(partyKey), shape, `Place mark for ${partyKey} must match History despite rank swap`);
		}
	}
});

test("Decisions2 #9: share panels carry middle & top grid value labels and change panels carry symmetric scale labels", () => {
	const shareLayout = computeTrendShareLayout(
		[
			{
				id: "p1",
				markerShape: "circle",
				ownPoints: mkPts([52.0, 44.0, 36.0, 29.0]),
				referenceLines: [],
			},
			{
				id: "p2",
				markerShape: "diamond",
				ownPoints: mkPts([8.0, 10.0, 11.0, 12.0]),
				referenceLines: [],
			},
		],
		TIMELINE,
		{ percentSuffix: "\u00A0%" },
	);
	assert.equal(shareLayout.scaleMax, 60);
	const p2Labels = shareLayout.panels[1].gridLabels;
	assert.ok(
		Array.isArray(p2Labels) && p2Labels.length >= 2,
		`Expected middle & top gridLabels, got ${JSON.stringify(p2Labels)}`,
	);
	assert.ok(
		p2Labels.some((g) => g.text === "30"),
		`Expected middle grid label "30", got ${JSON.stringify(p2Labels)}`,
	);
	assert.ok(
		p2Labels.some((g) => g.text === "60\u00A0%"),
		`Expected top grid label "60 %", got ${JSON.stringify(p2Labels)}`,
	);

	const changeLayout = computeTrendChangeLayout(
		[
			{
				id: "p1",
				bars: TIMELINE.map((slot, i) => ({
					key: slot.key,
					date: slot.date,
					value: i === 0 ? null : i === 1 ? 8.4 : i === 2 ? -5.1 : 3.2,
					valueText: i === 0 ? "" : i === 1 ? "+8,4" : i === 2 ? "−5,1" : "+3,2",
					status: i === 0 ? "first" : "value",
				})),
			},
		],
		TIMELINE,
	);
	assert.equal(changeLayout.scaleMax, 10);
	assert.ok(
		Array.isArray(changeLayout.gridYs) && changeLayout.gridYs.length >= 2,
		"Change layout must include top/bottom gridYs",
	);
	const cLabels = changeLayout.panels[0].gridLabels;
	assert.ok(
		Array.isArray(cLabels) && cLabels.length >= 1,
		`Expected change gridLabels, got ${JSON.stringify(cLabels)}`,
	);
	assert.ok(
		cLabels.some((g) => g.text === "+10"),
		`Expected +10 grid label on change panel, got ${JSON.stringify(cLabels)}`,
	);
});

test("Decisions2 #10: first-value label stands strictly nearer to own first point than to any reference first point", () => {
	// Exact SPD Bundestag history scenario: own 38.2, Germany dotted 42.9 above it on 0-60 scale.
	// Must NOT jump above Germany (42.9); must sit below own 38.2 dot.
	const spdLayout = computeTrendShareLayout(
		[
			{
				id: "scale",
				markerShape: "circle",
				ownPoints: mkPts([52.0, 45.0, 40.0, 30.0]),
				referenceLines: [],
			},
			{
				id: "spd",
				markerShape: "square",
				ownPoints: mkPts([38.2, 37.0, 35.0, 15.8]),
				referenceLines: [
					{
						areaKey: "germany",
						style: "dotted",
						points: mkPts([42.9, 41.0, 38.0, 16.4]),
					},
				],
			},
		],
		TIMELINE,
	);
	const spdLabel = spdLayout.panels[1].firstLabel;
	assert.ok(spdLabel, "SPD has free space below its 38.2 dot -> should render firstLabel below");
	assert.ok(
		spdLabel.topPct !== null && spdLabel.bottomPct === null,
		`SPD firstLabel must sit BELOW own 38.2 dot (nearer to own than Germany 42.9), got ${JSON.stringify(spdLabel)}`,
	);

	// Sandwiched scenario: own 30.0 with one reference starting at 34.0 above and another at 26.0 below.
	// Any box clearing both would sit closer to a reference start than to own -> must be omitted (null).
	const boxedLayout = computeTrendShareLayout(
		[
			{
				id: "scale",
				markerShape: "circle",
				ownPoints: mkPts([52.0, 45.0, 40.0, 30.0]),
				referenceLines: [],
			},
			{
				id: "sandwiched",
				markerShape: "diamond",
				ownPoints: mkPts([30.0, 29.0, 28.0, 20.0]),
				municipalityPoints: mkPts([34.5, 33.0, 31.0, 22.0]),
				referenceLines: [
					{
						areaKey: "germany",
						style: "dotted",
						points: mkPts([25.5, 25.0, 24.0, 18.0]),
					},
				],
			},
		],
		TIMELINE,
	);
	assert.equal(
		boxedLayout.panels[1].firstLabel,
		null,
		`Sandwiched firstLabel must be omitted when neither side is nearer to own dot, got ${JSON.stringify(boxedLayout.panels[1].firstLabel)}`,
	);
});
