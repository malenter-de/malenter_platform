// Unit tests for interactive line-chart extensions, Gains & Losses layout and
// view models, comparison-reason classification, and folded history changes
// table/CSV. Uses the invented fixture data (never real-municipality names).

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { computeLineChartLayout, thinPositionedTicks } from "../src/lib/chart-layout.ts";
import {
	buildHistoryInteractiveModel,
	buildPlaceInteractiveModel,
	buildTurnoutInteractiveModel,
} from "../src/lib/chart-readout-models.ts";
import { computeGainsLossesLayout } from "../src/lib/gains-losses-layout.ts";
import {
	buildGainsLossesModel,
	buildHistoryGainsLossesModel,
	buildPlaceGainsLossesModel,
} from "../src/lib/gains-losses-models.ts";
import { buildHistoryChangesTableModel, isNewPartyReason } from "../src/lib/series-tables.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const fixtureRoot = path.join(__dirname, "fixture/api/v1/elections");
const fixtureArea = path.join(fixtureRoot, "039990001001");

const GL_BASE_OPTS = {
	width: 330,
	height: 164,
	padLeft: 36,
	padRight: 10,
	padTop: 28,
	padBottom: 32,
	scaleMode: "points",
	minTickGap: 38,
	formatTick: (v) => (v === 0 ? "0" : v > 0 ? `+${v}` : `${v}`),
};

async function readJson(filePath) {
	return JSON.parse(await readFile(filePath, "utf8"));
}

async function loadFixtureDetails(slugs) {
	const map = new Map();
	for (const slug of slugs) {
		map.set(slug, await readJson(path.join(fixtureArea, `elections/${slug}.json`)));
	}
	return map;
}

test("line charts draw solid lines by default and dash only when dashed: true", () => {
	const pts = [
		{ election: "e-2021", date: "2021-09-26", value: 30, valueText: "30 %", joined: false, breakReason: null },
		{ election: "e-2025", date: "2025-02-23", value: 32, valueText: "32 %", joined: true, breakReason: null },
	];
	const layout = computeLineChartLayout(
		[
			{ id: "p1", label: "P1", colourClass: "party-cdu", points: pts },
			{ id: "p2", label: "P2", colourClass: "party-spd", points: pts },
			{ id: "muni", label: "Gemeinde", colourClass: "compare-municipality", dashed: true, points: pts },
		],
		{ width: 680, height: 280, padLeft: 34, padRight: 180, padTop: 24, padBottom: 28, minLabelGap: 18, minTickGap: 36 },
	);
	assert.equal(layout.series[0].dashArray, null, "Regular series must be solid");
	assert.equal(layout.series[1].dashArray, null, "Second regular series must be solid");
	assert.ok(layout.series[2].dashArray !== null, "Municipality reference line with dashed: true must be dashed");
	assert.notEqual(layout.series[0].markerShape, layout.series[1].markerShape, "Series keep distinct marker shapes");
});

test("votes Y-axis uses nice round counts and expands padLeft without clipping", () => {
	const layout = computeLineChartLayout(
		[
			{
				id: "p1",
				label: "P1",
				colourClass: "party-cdu",
				points: [
					{ election: "e-2021", date: "2021-09-26", value: 1850, valueText: "1.850", joined: false, breakReason: null },
					{ election: "e-2025", date: "2025-02-23", value: 2420, valueText: "2.420", joined: true, breakReason: null },
				],
			},
		],
		{
			width: 680,
			height: 280,
			padLeft: 34,
			padRight: 160,
			padTop: 24,
			padBottom: 28,
			minLabelGap: 18,
			minTickGap: 36,
			yScaleMode: "count",
			formatYTick: (v) => String(v),
		},
	);
	assert.equal(layout.yTicks[0].value, 0);
	assert.ok(layout.yTicks.at(-1).value >= 2500, "Top Y tick covers max vote count");
	assert.ok(layout.plotLeft > 34, "padLeft widens for multi-digit vote counts");
});

test("GainsLosses layout shares one symmetric scale across fields and keeps null distinct from zero", () => {
	const layout = computeGainsLossesLayout(
		[
			{
				id: "gl:a",
				partyKey: "a",
				label: "A",
				colourClass: "party-cdu",
				bars: [
					{ key: "e1", date: "2017-09-24", year: "2017", value: 0, valueText: "0,0", status: "value", ariaLabel: "0" },
					{
						key: "e2",
						date: "2021-09-26",
						year: "2021",
						value: -11.4,
						valueText: "−11,4",
						status: "value",
						ariaLabel: "-11.4",
					},
					{ key: "e3", date: "2025-02-23", year: "2025", value: null, valueText: "", status: "new", ariaLabel: "new" },
				],
			},
			{
				id: "gl:b",
				partyKey: "b",
				label: "B",
				colourClass: "party-spd",
				bars: [
					{
						key: "e1",
						date: "2017-09-24",
						year: "2017",
						value: 4.2,
						valueText: "+4,2",
						status: "value",
						ariaLabel: "+4.2",
					},
					{
						key: "e2",
						date: "2021-09-26",
						year: "2021",
						value: null,
						valueText: "",
						status: "not_stated",
						ariaLabel: "ns",
					},
					{
						key: "e3",
						date: "2025-02-23",
						year: "2025",
						value: null,
						valueText: "",
						status: "absent",
						ariaLabel: "abs",
					},
				],
			},
		],
		GL_BASE_OPTS,
	);

	assert.equal(layout.showYAxis, false, "H1: <= 8 bars omit Y-axis numbers/lines/unit");
	assert.equal(layout.yTicks.length, 0);
	assert.ok(layout.yMax >= 11.4, "Shared scale covers the largest magnitude across all fields");

	const zeroBar = layout.fields[0].bars[0];
	assert.equal(zeroBar.isZeroValue, true);
	assert.equal(zeroBar.path, "");

	const negBar = layout.fields[0].bars[1];
	assert.equal(negBar.isZeroValue, false);
	assert.ok(negBar.path.startsWith("M"), "Non-zero value draws a bar path");

	const nullBar = layout.fields[0].bars[2];
	assert.equal(nullBar.isZeroValue, false, "Null must never be drawn as zero");
	assert.equal(nullBar.path, "");
	assert.equal(nullBar.status, "new");

	const absentBar = layout.fields[1].bars[2];
	assert.equal(absentBar.status, "absent");
	assert.equal(absentBar.path, "");
});

test("16-election 50-year layout thins ticks cleanly, marks extremes in dense mode, and keeps >= 24px targets", () => {
	const years = Array.from({ length: 16 }, (_, i) => 1975 + i * 3 + (i > 10 ? 1 : 0));
	const bars = years.map((yr, i) => ({
		key: `e-${yr}`,
		date: `${yr}-09-20`,
		year: String(yr),
		value: i === 5 ? 9.5 : i === 6 ? 8.8 : i === 11 ? -10.2 : i === 12 ? -9.1 : ((i % 5) - 2) * 1.4,
		valueText: `${i === 5 ? "+9,5" : i === 11 ? "−10,2" : "+1,4"}`,
		status: "value",
		ariaLabel: String(yr),
	}));
	const gl = computeGainsLossesLayout(
		[{ id: "gl:p", partyKey: "p", label: "P", colourClass: "party-cdu", bars }],
		GL_BASE_OPTS,
	);
	assert.equal(gl.isDense, true, "16 elections in 330px card enters dense label mode");
	assert.equal(gl.showYAxis, true, "H1: > 8 bars print the shared symmetric Y scale");
	assert.equal(gl.yTicks.length, 3);
	assert.equal(gl.yTicks[0].value, -gl.yTicks[2].value, "Dense Y scale is symmetric around zero");
	const alwaysVisible = gl.fields[0].bars.filter((b) => b.alwaysShowLabel);
	assert.equal(alwaysVisible.length, 2, "Dense mode keeps only largest gain and largest loss always visible");
	assert.equal(alwaysVisible[0].key, `e-${years[5]}`);
	assert.equal(alwaysVisible[1].key, `e-${years[11]}`);
	// Neighbouring bar next to maxGain must have non-overlapping labelY when chosen.
	assert.ok(
		Math.abs(gl.fields[0].bars[6].labelY - gl.fields[0].bars[5].labelY) >= 12,
		"Adjacent chosen positive bar must not collide with maxGain label",
	);
	assert.ok(
		Math.abs(gl.fields[0].bars[12].labelY - gl.fields[0].bars[11].labelY) >= 12,
		"Adjacent chosen negative bar must not collide with maxLoss label",
	);
	for (const b of gl.fields[0].bars) {
		assert.ok(b.hitWidth > 0, `Expected positive Gains & Losses hitWidth, got ${b.hitWidth}`);
	}
	for (let i = 1; i < gl.fields[0].bars.length; i++) {
		const prev = gl.fields[0].bars[i - 1];
		const curr = gl.fields[0].bars[i];
		assert.ok(
			prev.hitX + prev.hitWidth <= curr.hitX + 0.1,
			`H2: Gains & Losses hit rects must not overlap (${prev.key} ends at ${prev.hitX + prev.hitWidth}, ${curr.key} starts at ${curr.hitX})`,
		);
	}
	// LineChart closely-spaced dates (e.g. June & September of same year) must also never overlap.
	const tightDates = ["2008-05-25", "2009-06-07", "2009-09-27", "2012-05-06", "2013-05-26", "2013-09-22"];
	const tightLayout = computeLineChartLayout(
		[
			{
				id: "s",
				label: "S",
				colourClass: "party-cdu",
				points: tightDates.map((d) => ({
					election: d,
					date: d,
					value: 50,
					valueText: "50 %",
					joined: true,
					breakReason: null,
				})),
			},
		],
		{
			width: 300,
			height: 244,
			padLeft: 30,
			padRight: 110,
			padTop: 28,
			padBottom: 32,
			minLabelGap: 18,
			minTickGap: 48,
			yearTargets: tightDates.map((d) => ({ key: d, date: d, year: d.slice(0, 4), ariaLabel: d })),
		},
	);
	for (let i = 1; i < tightLayout.yearTargets.length; i++) {
		const prev = tightLayout.yearTargets[i - 1];
		const curr = tightLayout.yearTargets[i];
		assert.ok(
			prev.hitX + prev.hitWidth <= curr.hitX + 0.1,
			`H2: LineChart year target rects must not overlap (${prev.key} ends at ${prev.hitX + prev.hitWidth}, ${curr.key} starts at ${curr.hitX})`,
		);
		assert.ok(prev.x >= prev.hitX - 0.1 && prev.x <= prev.hitX + prev.hitWidth + 0.1);
	}

	// Unified tick thinning keeps first and last years and respects minGap.
	const ticks = gl.fields[0].xTicks;
	assert.equal(ticks[0].year, String(years[0]));
	assert.equal(ticks.at(-1).year, String(years.at(-1)));
	for (let i = 1; i < ticks.length; i++) {
		assert.ok(ticks[i].x - ticks[i - 1].x >= 38 - 0.1, "Thinned X ticks respect minTickGap");
	}
	assert.deepEqual(
		thinPositionedTicks(
			bars.map((b, i) => ({ key: b.key, year: b.year, x: gl.fields[0].bars[i].cx })),
			38,
		),
		ticks,
	);
});

test("isNewPartyReason classifies unambiguous new-entry reasons only and never over-claims", () => {
	assert.equal(
		isNewPartyReason({
			de: "Trat bei der vorherigen Wahl nicht an.",
			en: "Did not stand in the previous election.",
		}),
		true,
	);
	// L5: "keine Stimmen ... oder nicht angetreten" is ambiguous and must NOT be labelled "neu".
	assert.equal(
		isNewPartyReason({
			de: "Bei der vorherigen Wahl keine Stimmen in Erlenhagen oder nicht angetreten.",
			en: "No votes in Erlenhagen in the previous election, or did not stand.",
		}),
		false,
	);
	assert.equal(
		isNewPartyReason({
			de: "Die Quelle dieser Wahl gibt nicht an, ob Briefwahlstimmen enthalten sind.",
			en: "This election's source does not state whether postal votes are included.",
		}),
		false,
	);
	assert.equal(
		isNewPartyReason({
			de: "Die Quelle der vorherigen Wahl gibt nicht an, ob Briefwahlstimmen enthalten sind.",
			en: "The previous election's source does not state whether postal votes are included.",
		}),
		false,
	);
	assert.equal(
		isNewPartyReason({
			de: "Unterschiedliche Zählgrundlage zwischen den Wahlen.",
			en: "Different counting basis between elections.",
		}),
		false,
	);
});

test("fixture history & place Gains & Losses models read API comparisons and handle empty kinds", async () => {
	const catalogue = await readJson(path.join(fixtureRoot, "039990001001.json"));
	const details = await loadFixtureDetails(catalogue.elections.map((e) => e.slug));

	const federalHistory = await readJson(path.join(fixtureArea, "history/federal.json"));
	const glFederal = buildHistoryGainsLossesModel({
		history: federalHistory,
		activeContest: "second_vote",
		catalogue,
		detailsBySlug: details,
		locale: "de",
	});
	assert.equal(glFederal.hasAnyComparison, true);
	assert.equal(glFederal.hasVotesComparison, true);
	assert.ok(glFederal.fieldsMeta.length >= 4);
	// 2017 is first election without comparisons, so bars cover 2021 and 2025.
	assert.deepEqual(
		glFederal.pointsFields[0].bars.map((b) => b.year),
		["2021", "2025"],
	);
	// Check CDU 2025 exact comparison value from fixture (+3.0 pp / +190 votes).
	const cduPp = glFederal.pointsFields.find((f) => f.partyKey === "cdu");
	const cduVotes = glFederal.votesFields.find((f) => f.partyKey === "cdu");
	assert.equal(cduPp?.bars.at(-1)?.value, 3);
	assert.equal(cduVotes?.bars.at(-1)?.value, 190);

	// Kind without any comparisons returns single reason and zero fields.
	const euroHistory = await readJson(path.join(fixtureArea, "history/european.json"));
	const glEuro = buildHistoryGainsLossesModel({
		history: euroHistory,
		activeContest: "single",
		catalogue,
		detailsBySlug: details,
		locale: "de",
	});
	assert.equal(glEuro.hasAnyComparison, false);
	assert.equal(glEuro.fieldsMeta.length, 0);
	assert.ok((glEuro.noComparisonReason ?? "").length > 5);

	// Place Gains & Losses reads places[].contests[] comparisons.
	const place = await readJson(path.join(fixtureArea, "places/oberdorf.json"));
	const glPlace = buildPlaceGainsLossesModel({
		placeDetail: place,
		activeKind: "federal",
		activeContest: "second_vote",
		catalogue,
		detailsBySlug: details,
		locale: "de",
	});
	assert.equal(glPlace?.hasAnyComparison, true);
	const placeCdu = glPlace?.pointsFields.find((f) => f.partyKey === "cdu");
	assert.equal(placeCdu?.bars.at(-1)?.status, "value");
	assert.equal(typeof placeCdu?.bars.at(-1)?.value, "number");
});

test("buildHistoryChangesTableModel and interactive readout models preserve order and zero arithmetic", async () => {
	const catalogue = await readJson(path.join(fixtureRoot, "039990001001.json"));
	const details = await loadFixtureDetails(catalogue.elections.map((e) => e.slug));
	const federalHistory = await readJson(path.join(fixtureArea, "history/federal.json"));

	const changesTable = buildHistoryChangesTableModel({
		history: federalHistory,
		activeContest: "second_vote",
		catalogue,
		detailsBySlug: details,
		locale: "de",
	});
	assert.ok(changesTable !== null);
	assert.deepEqual(
		changesTable.columns.map((c) => c.label),
		["2021", "2025"],
	);
	assert.ok(
		changesTable.rows.some((r) => r.folded),
		"Folded changes table includes smaller parties too",
	);
	assert.ok(changesTable.csvHref.startsWith("data:text/csv;charset=utf-8,"));

	const histInteractive = buildHistoryInteractiveModel({
		history: federalHistory,
		activeContest: "second_vote",
		catalogue,
		detailsBySlug: details,
		locale: "de",
	});
	assert.equal(histInteractive.defaultKey, "bundestagswahl-2025");
	assert.equal(histInteractive.panels[0].key, "bundestagswahl-2025", "Default visible panel comes first in DOM");
	assert.ok(histInteractive.votesSeries && histInteractive.votesSeries.length > 0);
	assert.ok(histInteractive.chips && histInteractive.chips.length >= 4);

	const place = await readJson(path.join(fixtureArea, "places/oberdorf.json"));
	const placeInteractive = buildPlaceInteractiveModel({
		placeDetail: place,
		activeKind: "federal",
		activeContest: "second_vote",
		catalogue,
		detailsBySlug: details,
		locale: "de",
	});
	assert.ok(placeInteractive !== null);
	assert.equal(placeInteractive.defaultKey, "bundestagswahl-2025");
	assert.equal(placeInteractive.panels[0].key, "bundestagswahl-2025");

	const turnout = await readJson(path.join(fixtureArea, "turnout.json"));
	const turnoutInteractive = buildTurnoutInteractiveModel({
		turnoutHistory: turnout,
		catalogue,
		mode: "turnout",
		locale: "de",
	});
	assert.equal(turnoutInteractive.targetMode, "date");
	assert.ok(turnoutInteractive.panels.length >= 3);
	assert.equal(turnoutInteractive.panels[0].key, turnoutInteractive.defaultKey);

	// Disappearing party check via buildGainsLossesModel directly.
	const syntheticGl = buildGainsLossesModel({
		unfoldedSeries: [federalHistory.series[0]],
		timeline: [{ slug: "bundestagswahl-2017", date: "2017-09-24", year: "2017" }],
		activeContest: "second_vote",
		detailsBySlug: new Map(),
		parties: catalogue.parties,
		locale: "de",
	});
	assert.equal(syntheticGl.hasAnyComparison, false);
});

test("L2: returning party after a gap gets 'returned' ('wieder dabei') and SR text never claims 'first time'", async () => {
	const catalogue = await readJson(path.join(fixtureRoot, "039990001001.json"));
	const federalHistory = await readJson(path.join(fixtureArea, "history/federal.json"));
	const d17 = await readJson(path.join(fixtureArea, "elections/bundestagswahl-2017.json"));
	const d21 = await readJson(path.join(fixtureArea, "elections/bundestagswahl-2021.json"));
	const d25 = await readJson(path.join(fixtureArea, "elections/bundestagswahl-2025.json"));

	// Party stood in 2017, missed 2021, and returned in 2025 with "Did not stand in the previous election."
	const d21Mod = structuredClone(d21);
	d21Mod.result[0].options = d21Mod.result[0].options.filter((o) => o.party_key !== "fdp");
	const d25Mod = structuredClone(d25);
	const fdp25 = d25Mod.result[0].options.find((o) => o.party_key === "fdp");
	fdp25.comparison = {
		with: null,
		points: null,
		votes: null,
		reason: { de: "Trat bei der vorherigen Wahl nicht an.", en: "Did not stand in the previous election." },
	};
	const details = new Map([
		["bundestagswahl-2017", d17],
		["bundestagswahl-2021", d21Mod],
		["bundestagswahl-2025", d25Mod],
	]);
	const glDe = buildHistoryGainsLossesModel({
		history: federalHistory,
		activeContest: "second_vote",
		catalogue,
		detailsBySlug: details,
		locale: "de",
	});
	const glEn = buildHistoryGainsLossesModel({
		history: federalHistory,
		activeContest: "second_vote",
		catalogue,
		detailsBySlug: details,
		locale: "en",
	});
	const fdpBarDe = glDe.pointsFields.find((f) => f.partyKey === "fdp")?.bars.at(-1);
	const fdpBarEn = glEn.pointsFields.find((f) => f.partyKey === "fdp")?.bars.at(-1);
	assert.equal(fdpBarDe?.status, "returned", "L2: party returning after a gap must have status 'returned', not 'new'");
	assert.equal(fdpBarEn?.status, "returned");
	assert.doesNotMatch(fdpBarDe?.ariaLabel ?? "", /neu angetreten/i, "L2: SR label must not claim 'neu angetreten'");
	assert.doesNotMatch(fdpBarEn?.ariaLabel ?? "", /first time/i, "L2: SR label must not claim 'first time'");
	assert.match(fdpBarDe?.ariaLabel ?? "", /vorherigen Wahl nicht an/i);
	assert.match(fdpBarEn?.ariaLabel ?? "", /did not stand/i);
});

test("Values wider than their slot thin out even with few elections", () => {
	const field = (valueText) => [
		{
			id: "gl:p",
			partyKey: "p",
			label: "P",
			colourClass: "party-cdu",
			bars: [2005, 2009, 2013, 2017, 2021, 2025, 2029].map((year, i) => ({
				key: `e-${year}`,
				date: `${year}-09-01`,
				year: String(year),
				value: 12300 + i,
				valueText,
				status: "value",
				ariaLabel: String(year),
			})),
		},
	];
	const wide = computeGainsLossesLayout(field("+12.300"), GL_BASE_OPTS);
	assert.equal(wide.isDense, true);
	assert.equal(wide.fields[0].bars.filter((b) => b.alwaysShowLabel).length, 1);
	assert.equal(computeGainsLossesLayout(field("+12,3"), GL_BASE_OPTS).isDense, false);
});
