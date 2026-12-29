// Unit tests for Decisions 1–9 (2026-12-29):
// - Decision 7: next full ten >= 20 scale, <= 3 round grid lines, tall panel aspect ratio
// - Decision 8: first-value label avoids every point, own line, municipality line, and ref line, else omitted
// - Decision 9: break note omits party list when break holds for all spanning lines, never prints area names

import assert from "node:assert/strict";
import { readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { computeTrendShareLayout } from "../src/lib/trend-panels-layout.ts";
import { buildHistoryTrendModel } from "../src/lib/trend-panels-models.ts";
import { collectSeriesBreaks } from "../src/lib/trend-table-models.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApi = path.join(pkgRoot, "tests/fixture/api/v1/elections/039990001001");

const TIMELINE_1983 = [
	{ key: "bw-1983", date: "1983-03-06", year: "1983" },
	{ key: "bw-1987", date: "1987-01-25", year: "1987" },
	{ key: "bw-1994", date: "1994-10-16", year: "1994" },
	{ key: "bw-2025", date: "2025-02-23", year: "2025" },
];

function mkPts(vals, joinedFrom = [false, true, true, true]) {
	return TIMELINE_1983.map((slot, i) => ({
		key: slot.key,
		date: slot.date,
		value: vals[i],
		valueText: vals[i] !== null ? vals[i].toFixed(1).replace(".", ",") : "",
		joined: joinedFrom[i],
	}));
}

test("Decision 7: share scale ends at next full ten >= 20 with <= 3 round grid lines and tall plot aspect", () => {
	const cases = [
		{ max: 12.4, expected: 20 },
		{ max: 20.0, expected: 20 },
		{ max: 20.1, expected: 30 },
		{ max: 42.0, expected: 50 },
		{ max: 52.7, expected: 60 },
		{ max: 58.7, expected: 60 },
		{ max: 71.2, expected: 80 },
	];
	for (const c of cases) {
		const layout = computeTrendShareLayout(
			[
				{
					id: "p1",
					markerShape: "circle",
					ownPoints: mkPts([c.max, 10, 10, 10]),
					referenceLines: [],
				},
			],
			TIMELINE_1983,
		);
		assert.equal(layout.scaleMax, c.expected, `max=${c.max} must map to scale ${c.expected} (got ${layout.scaleMax})`);
		assert.ok(
			layout.gridYs.length <= 3 && layout.gridYs.length >= 2,
			`Expected 2..3 grid lines, got ${layout.gridYs.length}`,
		);
		for (const g of layout.gridYs) {
			assert.equal(typeof g.value, "number", "Grid line must carry its round numeric value");
			assert.equal(g.value % 5, 0, `Grid line value ${g.value} must be a round value`);
		}
		assert.ok(
			layout.viewBoxHeight / layout.viewBoxWidth >= 0.72,
			`Expected tall plot aspect >= 0.72, got ${(layout.viewBoxHeight / layout.viewBoxWidth).toFixed(2)}`,
		);
	}
});

test("Decision 8: first-value label avoids all points and lines or is omitted when boxed in", () => {
	// Case A (like Timmdorf CDU): 58.7 on 0-60 scale with municipality 52.7->46 and Germany 48.8->44.3 right underneath.
	// Neither above (outside top) nor below (collides with ref/muni lines) is free -> must omit firstLabel.
	const timmdorfCdu = computeTrendShareLayout(
		[
			{
				id: "cdu",
				markerShape: "circle",
				ownPoints: mkPts([58.7, 51.0, 47.0, 30.5]),
				municipalityPoints: mkPts([52.7, 46.2, 45.9, 28.8]),
				referenceLines: [
					{
						areaKey: "germany",
						style: "dotted",
						points: mkPts([48.8, 44.3, 41.4, 25.7]),
					},
				],
			},
		],
		TIMELINE_1983,
	);
	assert.equal(timmdorfCdu.scaleMax, 60);
	assert.equal(
		timmdorfCdu.panels[0].firstLabel,
		null,
		`Expected crowded Timmdorf CDU firstLabel to be omitted, got ${JSON.stringify(timmdorfCdu.panels[0].firstLabel)}`,
	);

	// Case B (like Timmdorf SPD): 26.9 on 0-60 scale, with Malente 35.5 and Germany 38.2 above it -> placed BELOW dot.
	const timmdorfSpd = computeTrendShareLayout(
		[
			{
				id: "cdu-scale",
				markerShape: "circle",
				ownPoints: mkPts([58.7, 51.0, 47.0, 30.5]),
				referenceLines: [],
			},
			{
				id: "spd",
				markerShape: "diamond",
				ownPoints: mkPts([26.9, 27.5, 29.0, 10.6]),
				municipalityPoints: mkPts([35.5, 34.0, 35.1, 17.5]),
				referenceLines: [
					{
						areaKey: "germany",
						style: "dotted",
						points: mkPts([38.2, 37.0, 36.4, 15.8]),
					},
				],
			},
		],
		TIMELINE_1983,
	);
	const spdLabel = timmdorfSpd.panels[1].firstLabel;
	assert.ok(spdLabel, "Timmdorf SPD has free space below the line -> firstLabel should be placed");
	assert.ok(spdLabel.topPct !== null && spdLabel.bottomPct === null, "Timmdorf SPD label must sit below the dot");
});

test("Decision 9: break note omits party list when break spans all lines and never names areas", () => {
	const breakReason = { de: "Wahlbezirke 1990 nicht zuzuordnen.", en: "1990 districts not assignable." };
	const mkSeriesPts = (vals, breakAt2) =>
		TIMELINE_1983.map((slot, i) => ({
			election: slot.key,
			date: slot.date,
			basis: "ballot_box",
			votes: vals[i] !== null ? 100 : null,
			share_percent: vals[i],
			joined: i > 0 && !(breakAt2 && i === 2),
			break_reason: breakAt2 && i === 2 ? breakReason : null,
		}));

	// All lines spanning 1987->1994 break (CDU, SPD own + muni + ref), while AfD starts only in 2025.
	const allSpanning = collectSeriesBreaks(
		[
			{ label: "CDU", points: mkSeriesPts([58.7, 51, 47, 30.5], true) },
			{ label: "CDU", points: mkSeriesPts([52.7, 46, 45, 28.8], true) },
			{ label: "CDU", points: mkSeriesPts([48.8, 44, 41, 25.7], true) },
			{ label: "SPD", points: mkSeriesPts([26.9, 27, 29, 10.6], true) },
			{ label: "SPD", points: mkSeriesPts([35.5, 34, 35, 17.5], true) },
			{ label: "AfD", points: mkSeriesPts([null, null, null, 19.9], false) },
		],
		"de",
	);
	assert.equal(allSpanning.length, 1);
	assert.equal(allSpanning[0].isShared, true, "Break spanning all lines active across 1987–1994 must be marked shared");

	// Only CDU broke (across own + muni + ref), while SPD stayed continuous across 1987->1994.
	const partial = collectSeriesBreaks(
		[
			{ label: "CDU", points: mkSeriesPts([58.7, 51, 47, 30.5], true) },
			{ label: "CDU", points: mkSeriesPts([52.7, 46, 45, 28.8], true) },
			{ label: "SPD", points: mkSeriesPts([26.9, 27, 29, 10.6], false) },
		],
		"de",
	);
	assert.equal(partial.length, 1);
	assert.equal(partial[0].isShared, false);
	assert.deepEqual(partial[0].labels, ["CDU"], "Affected parties must be listed once each without area names");

	// L2 (trends_review): two lines span 1987->1994 where A breaks on two entries and B never breaks;
	// a broken-entry-count check would falsely see 2 >= 2, whereas checking every spanning entry stays false.
	const twoLineRepro = collectSeriesBreaks(
		[
			{ label: "A", points: mkSeriesPts([40, 38, 35, 30], true) },
			{ label: "A", points: mkSeriesPts([40, 38, 35, 30], true) },
			{ label: "B", points: mkSeriesPts([20, 22, 24, 25], false) },
			{ label: "C", points: mkSeriesPts([null, 15, 16, null], true) },
		],
		"de",
	);
	assert.equal(twoLineRepro.length, 1);
	assert.equal(twoLineRepro[0].isShared, false, "L2: unbroken spanning line B must keep isShared false");
	assert.deepEqual(twoLineRepro[0].labels, ["A", "C"]);
});

test("L1 (trends_review): place-only extra party receives one consistent marker across all pages of an election kind", async () => {
	const { assignStablePartyMarkers } = await import("../src/lib/trend-marker-shapes.ts");
	// Party X only appears on Place 1 and Place 2, while Party Y only appears on Place 2 and Place 3.
	// With kindExtraKeys = ["x", "y"] decided kind-wide, X and Y get the exact same marks on every place.
	const p1Keys = ["cdu", "spd", "x"];
	const p2Keys = ["cdu", "spd", "y", "x"];
	const p3Keys = ["cdu", "y"];
	const neutral = new Set(["x", "y"]);
	const place1 = assignStablePartyMarkers({
		panelKeys: p1Keys,
		canonicalActiveKeys: ["cdu", "spd"],
		canonicalEndedKeys: [],
		kindExtraKeys: ["x", "y"],
		neutralKeys: neutral,
	});
	const place2 = assignStablePartyMarkers({
		panelKeys: p2Keys,
		canonicalActiveKeys: ["cdu", "spd"],
		canonicalEndedKeys: [],
		kindExtraKeys: ["x", "y"],
		neutralKeys: neutral,
	});
	const place3 = assignStablePartyMarkers({
		panelKeys: p3Keys,
		canonicalActiveKeys: ["cdu", "spd"],
		canonicalEndedKeys: [],
		kindExtraKeys: ["x", "y"],
		neutralKeys: neutral,
	});
	assert.equal(place1[2].markerShape, place2[3].markerShape, "X keeps one mark across places");
	assert.equal(place2[2].markerShape, place3[1].markerShape, "Y keeps one mark across places");
	assert.notEqual(place2[3].markerShape, place2[2].markerShape, "X and Y stay distinct");
});

test("Decision 2: first election of a series has status 'first' (no dot), new party has 'new'", async () => {
	const catalogue = JSON.parse(
		await readFile(path.join(pkgRoot, "tests/fixture/api/v1/elections/039990001001.json"), "utf8"),
	);
	const fed = JSON.parse(await readFile(path.join(fixtureApi, "history/federal.json"), "utf8"));
	const detailsBySlug = new Map();
	for (const ref of catalogue.elections) {
		detailsBySlug.set(
			ref.slug,
			JSON.parse(await readFile(path.join(fixtureApi, `elections/${ref.slug}.json`), "utf8")),
		);
	}
	const model = buildHistoryTrendModel({
		history: fed,
		activeContest: "second_vote",
		catalogue,
		detailsBySlug,
		locale: "de",
	});
	const cdu = model.panels.find((p) => p.partyKey === "cdu");
	assert.ok(cdu);
	assert.equal(
		cdu.changeGeometry.bars[0].status,
		"first",
		`Very first election must have status 'first' (no dot), got '${cdu.changeGeometry.bars[0].status}'`,
	);
});

test("Decision 6: second larger area uses wide-dotted style (never dashdot) and lone reference point produces isolatedPoints", async () => {
	const layout = computeTrendShareLayout(
		[
			{
				id: "cdu",
				markerShape: "circle",
				ownPoints: mkPts([42, 40, 38, 30]),
				referenceLines: [
					{ areaKey: "germany", style: "dotted", points: mkPts([40, 39, 37, 28]) },
					{ areaKey: "state", style: "dotted-wide", points: mkPts([null, null, null, 29]) },
				],
			},
		],
		TIMELINE_1983,
	);
	const refs = layout.panels[0].references;
	assert.equal(refs[0].style, "dotted");
	assert.equal(refs[1].style, "dotted-wide");
	assert.equal(refs[1].segments.length, 0, "Single reference point draws no line segment");
	assert.equal(
		refs[1].isolatedPoints?.length,
		1,
		"Reference value without a joined neighbour must emit 1 isolated point dot",
	);

	// Also verify buildHistoryTrendModel assigns "dotted-wide" to the second reference area.
	const catalogue = JSON.parse(
		await readFile(path.join(pkgRoot, "tests/fixture/api/v1/elections/039990001001.json"), "utf8"),
	);
	const fed = JSON.parse(await readFile(path.join(fixtureApi, "history/federal.json"), "utf8"));
	fed.reference_series = [
		{
			area: { key: "germany", name: { de: "Deutschland", en: "Germany" } },
			series: [
				{
					contest: "second_vote",
					party: { key: "cdu", name: "CDU", short_name: "CDU" },
					points: fed.turnout.points.map((tp, i) => ({
						election: tp.election,
						date: tp.date,
						basis: "all",
						printed_name: null,
						votes: null,
						share_percent: 30 + i,
						joined: i > 0,
						break_reason: null,
					})),
				},
			],
		},
		{
			area: { key: "nordland", name: { de: "Nordland", en: "Nordland" } },
			series: [
				{
					contest: "second_vote",
					party: { key: "cdu", name: "CDU", short_name: "CDU" },
					points: fed.turnout.points.map((tp, i) => ({
						election: tp.election,
						date: tp.date,
						basis: "all",
						printed_name: null,
						votes: null,
						share_percent: i === 2 ? 29.5 : null,
						joined: false,
						break_reason: null,
					})),
				},
			],
		},
	];
	const model = buildHistoryTrendModel({ history: fed, activeContest: "second_vote", catalogue, locale: "de" });
	assert.equal(model.referenceLegendItems.length, 2);
	assert.equal(model.referenceLegendItems[1].style, "dotted-wide", "Second larger area must use dotted-wide style");
});

test("Decision 3 (L2): zero leftover FoldedTableRow, GainsLossesChart, or dead CSS selectors in place-compact/trend-panels", async () => {
	const srcRoot = path.join(pkgRoot, "src");
	const files = [];
	async function walk(dir) {
		for (const entry of await readdir(dir, { withFileTypes: true })) {
			const full = path.join(dir, entry.name);
			if (entry.isDirectory()) await walk(full);
			else if (/\.(ts|svelte|astro|css)$/.test(entry.name)) files.push(full);
		}
	}
	await walk(srcRoot);
	const forbidden = ["FoldedTableRow", "GainsLossesChart", ".source-fold-summary"];
	const hits = [];
	let markupAndScripts = "";
	for (const file of files) {
		const txt = await readFile(file, "utf8");
		const rel = path.relative(pkgRoot, file);
		if (!file.endsWith(".css")) markupAndScripts += `\n${txt}`;
		for (const tok of forbidden) {
			if (txt.includes(tok)) hits.push(`${rel}: ${tok}`);
		}
	}
	assert.deepEqual(hits, [], `Leftover L2 tokens found:\n${hits.join("\n")}`);

	// Verify every class selector in place-compact.css and trend-panels.css occurs in markup/scripts.
	const missingClasses = [];
	for (const cssRel of ["src/styles/place-compact.css", "src/styles/trend-panels.css"]) {
		const css = (await readFile(path.join(pkgRoot, cssRel), "utf8")).replace(/\/\*[\s\S]*?\*\//g, "");
		const classes = new Set([...css.matchAll(/\.([a-zA-Z_-][a-zA-Z0-9_-]*)/g)].map((m) => m[1]));
		for (const cls of classes) {
			if (/^\d/.test(cls)) continue;
			const dynamicMatch = cls.startsWith("is-") && markupAndScripts.includes(`"${cls.slice(3)}"`);
			if (!markupAndScripts.includes(cls) && !dynamicMatch) missingClasses.push(`${cssRel}: .${cls}`);
		}
	}
	assert.deepEqual(missingClasses, [], `Unused CSS classes:\n${missingClasses.join("\n")}`);
});

test("Decision 4 (L3): 1–2 election model collects every break_reason and comparison.reason as sentences", async () => {
	const catalogue = JSON.parse(
		await readFile(path.join(pkgRoot, "tests/fixture/api/v1/elections/039990001001.json"), "utf8"),
	);
	const eu = JSON.parse(await readFile(path.join(fixtureApi, "history/european.json"), "utf8"));
	const p0 = structuredClone(eu.turnout.points[0]);
	const p1 = structuredClone(eu.turnout.points[0]);
	p0.election = "europawahl-2019";
	p0.date = "2019-05-26";
	p1.election = "europawahl-2024";
	p1.date = "2024-06-09";
	p1.joined = false;
	p1.break_reason = {
		de: "2024 andere Zählgrundlage als 2019.",
		en: "2024 used a different counting basis than 2019.",
	};
	eu.turnout.points = [p0, p1];
	for (const s of eu.series) {
		const sp0 = { ...structuredClone(s.points[0]), election: "europawahl-2019", date: "2019-05-26" };
		const sp1 = {
			...structuredClone(s.points[0]),
			election: "europawahl-2024",
			date: "2024-06-09",
			joined: false,
			break_reason: p1.break_reason,
			comparison: {
				with: "europawahl-2019",
				points: null,
				votes: null,
				reason: {
					de: "Vergleich entfällt wegen abweichender Wahlbezirke.",
					en: "Comparison omitted due to changed districts.",
				},
			},
		};
		s.points = [sp0, sp1];
	}
	const model = buildHistoryTrendModel({ history: eu, activeContest: "single", catalogue, locale: "de" });
	assert.equal(model.isFewElections, true);
	const texts = (model.fewElectionReasons ?? []).map((r) => r.text);
	assert.ok(
		texts.some((t) => t.includes("2024 andere Zählgrundlage als 2019.")),
		`Expected break_reason in fewElectionReasons, got ${JSON.stringify(texts)}`,
	);
	assert.ok(
		texts.some((t) => t.includes("Vergleich entfällt wegen abweichender Wahlbezirke.")),
		`Expected comparison.reason in fewElectionReasons, got ${JSON.stringify(texts)}`,
	);
});
