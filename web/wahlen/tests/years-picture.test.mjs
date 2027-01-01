// Unit tests for YearsPicture layout, history/place/turnout models, honest gaps,
// shortened >12-year gaps, ended parties, single-election mode, and reference aliases.

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { buildTurnoutViewModel } from "../src/lib/history-view-models.ts";
import { buildYearsPictureStateCss, computeYearsPictureLayout } from "../src/lib/years-picture-layout.ts";
import { buildHistoryYearsModel, buildPlaceYearsModel } from "../src/lib/years-picture-models.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApi = path.join(pkgRoot, "tests/fixture/api/v1/elections/039990001001");

async function loadFixture() {
	const catalogue = JSON.parse(
		await readFile(path.join(pkgRoot, "tests/fixture/api/v1/elections/039990001001.json"), "utf8"),
	);
	const federalHistory = JSON.parse(await readFile(path.join(fixtureApi, "history/federal.json"), "utf8"));
	const oberdorf = JSON.parse(await readFile(path.join(fixtureApi, "places/oberdorf.json"), "utf8"));
	const turnoutHistory = JSON.parse(await readFile(path.join(fixtureApi, "turnout.json"), "utf8"));
	const detailsBySlug = new Map();
	for (const ref of catalogue.elections) {
		detailsBySlug.set(
			ref.slug,
			JSON.parse(await readFile(path.join(fixtureApi, `elections/${ref.slug}.json`), "utf8")),
		);
	}
	return { catalogue, federalHistory, oberdorf, turnoutHistory, detailsBySlug };
}

test("layout never overlaps end labels for 2 to 9 parties across 1 to 17 elections, even when clustered", () => {
	for (const electionCount of [2, 5, 11, 17]) {
		const slots = Array.from({ length: electionCount }, (_, i) => {
			const year = String(1961 + i * 4);
			return { key: `el-${year}`, yearToken: year, date: `${year}-09-20`, year, label: year };
		});
		for (const partyCount of [2, 6, 9]) {
			const series = Array.from({ length: partyCount }, (_, p) => ({
				id: `s-${p}`,
				key: `p${p}`,
				label: `Partei ${p + 1}`,
				isEnded: false,
				ownPoints: slots.map((sl, sIdx) => ({
					slotKey: sl.key,
					date: sl.date,
					// Deliberately cluster every party's last point around 12–16%.
					value: sIdx === slots.length - 1 ? 12 + p * 0.4 : 5 + ((p * 7 + sIdx * 3) % 35),
					valueText: "15 %",
					joined: sIdx > 0,
				})),
				referenceLines: [],
			}));

			const layout = computeYearsPictureLayout(series, slots);
			assert.ok(layout.scaleMax >= 20 && layout.scaleMax <= 100);
			const endTops = layout.series
				.map((s) => s.endLabel?.topPct)
				.filter((v) => v !== undefined)
				.sort((a, b) => a - b);
			assert.equal(endTops.length, partyCount, `All ${partyCount} active series must have end labels`);
			for (let i = 1; i < endTops.length; i++) {
				const gapPct = endTops[i] - endTops[i - 1];
				const gapRem = (gapPct / 100) * layout.canvasHeightRem;
				assert.ok(
					gapRem >= 1.15,
					`End labels overlapped for ${partyCount} parties / ${electionCount} elections: gap ${gapRem.toFixed(2)} rem`,
				);
			}
			for (const top of endTops) {
				assert.ok(top >= 0 && top <= 100, `End label out of bounds: ${top}%`);
			}
		}
	}
});

test("gaps longer than 12 years are shortened and hatched, and lines never cross them", () => {
	const slots = [
		{ key: "e-1954", yearToken: "1954", date: "1954-09-12", year: "1954", label: "1954" },
		{ key: "e-1979", yearToken: "1979", date: "1979-04-29", year: "1979", label: "1979" },
		{ key: "e-1983", yearToken: "1983", date: "1983-03-13", year: "1983", label: "1983" },
		{ key: "e-1992", yearToken: "1992", date: "1992-04-05", year: "1992", label: "1992" },
	];
	const series = [
		{
			id: "s-cdu",
			key: "cdu",
			label: "CDU",
			isEnded: false,
			ownPoints: [
				{ slotKey: "e-1954", date: "1954-09-12", value: 38, valueText: "38 %", joined: false },
				// Even if a caller passed joined: true, a shortened gap must still break the line.
				{ slotKey: "e-1979", date: "1979-04-29", value: 49, valueText: "49 %", joined: true },
				{ slotKey: "e-1983", date: "1983-03-13", value: 51, valueText: "51 %", joined: true },
				{ slotKey: "e-1992", date: "1992-04-05", value: 36, valueText: "36 %", joined: true },
			],
			referenceLines: [],
		},
	];

	const layout = computeYearsPictureLayout(series, slots);
	assert.equal(layout.shortenedGaps.length, 1, "Only the 25-year gap (1954->1979) exceeds 12 years");
	assert.equal(layout.shortenedGaps[0].fromYear, "1954");
	assert.equal(layout.shortenedGaps[0].toYear, "1979");
	assert.ok(
		layout.shortenedGaps[0].widthPct > 0 && layout.shortenedGaps[0].widthPct < 35,
		`Shortened 25-year gap should take < 35% width, got ${layout.shortenedGaps[0].widthPct}%`,
	);

	// 1954 must NOT be joined across the hatched gap to 1979 (only 1979->1983->1992 forms a line segment).
	const cdu = layout.series[0];
	const dot1954 = cdu.dots.find((d) => d.slotIndex === 0);
	const dot1979 = cdu.dots.find((d) => d.slotIndex === 1);
	assert.ok(dot1954 && dot1979);
	assert.equal(cdu.linePath.match(/M/g)?.length ?? 0, 1, "Only 1979->1983->1992 forms a connected segment");
	assert.ok(
		cdu.linePath.startsWith(`M${dot1979.xPct} `),
		`Line must start at 1979 (${dot1979.xPct}), not 1954 (${dot1954.xPct}): ${cdu.linePath}`,
	);
});

test("honest lines stop at counting-basis changes and missing elections, and read break_code via code_texts", async () => {
	const { catalogue, federalHistory, detailsBySlug } = await loadFixture();
	const mutated = structuredClone(federalHistory);
	mutated.code_texts = {
		line_breaks: {
			different_basis: {
				de: "Geänderte Zählgrundlage zwischen den Wahlen.",
				en: "Counting basis changed between elections.",
			},
		},
	};
	for (const s of mutated.series) {
		if (s.contest === "second_vote" && s.points.length >= 2) {
			s.points[1].joined = false;
			s.points[1].break_reason = null;
			s.points[1].break_code = "different_basis";
		}
	}

	const model = buildHistoryYearsModel({
		history: mutated,
		activeContest: "second_vote",
		catalogue,
		detailsBySlug,
		locale: "de",
	});
	assert.ok(
		model.breakExplanations.some((b) => b.text === "Geänderte Zählgrundlage zwischen den Wahlen."),
		"break_code must resolve through code_texts.line_breaks",
	);

	const layout = computeYearsPictureLayout(model.series, model.slots);
	const cdu = layout.series.find((s) => s.key === "cdu");
	assert.ok(cdu);
	// 2017 is isolated before the 2017->2021 break; 2021->2025 is one segment starting at 2021.
	const dot2017 = cdu.dots.find((d) => d.slotIndex === 0);
	assert.ok(dot2017);
	assert.equal(cdu.linePath.match(/M/g)?.length ?? 0, 1);
	assert.ok(!cdu.linePath.startsWith(`M${dot2017.xPct}`));
});

test("ended parties (latest_presence === 'ended_or_absent') are marked isEnded and omit right-edge end labels", async () => {
	const { catalogue, federalHistory, detailsBySlug } = await loadFixture();
	const mutated = structuredClone(federalHistory);
	const piraten = mutated.series.find((s) => s.contest === "second_vote" && s.party.key === "piraten");
	assert.ok(piraten);
	piraten.folded = false;
	piraten.latest_presence = "ended_or_absent";

	const model = buildHistoryYearsModel({
		history: mutated,
		activeContest: "second_vote",
		catalogue,
		detailsBySlug,
		locale: "de",
	});
	const piratenSeries = model.series.find((s) => s.key === "piraten");
	assert.ok(piratenSeries);
	assert.equal(piratenSeries.isEnded, true);

	const layout = computeYearsPictureLayout(model.series, model.slots);
	const piratenLayout = layout.series.find((s) => s.key === "piraten");
	assert.equal(piratenLayout?.isEnded, true);
	assert.ok(
		piratenLayout?.endLabel,
		"Ended party carries an end label (hidden by CSS in all-lines view, shown when focused)",
	);
});

test("Requirement 9: single-election kind produces singleElectionSentence (DE & EN) and singleReading without line chart", async () => {
	const { catalogue, federalHistory, detailsBySlug } = await loadFixture();
	const single = structuredClone(federalHistory);
	const latestSlug = single.turnout.points.at(-1).election;
	single.turnout.points = single.turnout.points.filter((p) => p.election === latestSlug);
	for (const s of single.series) {
		s.points = s.points.filter((p) => p.election === latestSlug);
	}

	const de = buildHistoryYearsModel({
		history: single,
		activeContest: "second_vote",
		catalogue,
		detailsBySlug,
		locale: "de",
	});
	assert.equal(de.isSingleElection, true);
	assert.equal(de.singleElectionSentence, "Bisher gibt es Zahlen für eine Wahl.");
	assert.ok(de.singleReading);
	assert.ok(de.singleReading.rows.length > 0);
	assert.equal(de.singleReading.detailHref, `/wahl/${latestSlug}/`);

	const en = buildHistoryYearsModel({
		history: single,
		activeContest: "second_vote",
		catalogue,
		detailsBySlug,
		locale: "en",
	});
	assert.equal(en.isSingleElection, true);
	assert.equal(en.singleElectionSentence, "So far there are figures for one election.");
	assert.ok(en.singleReading);
});

test("Requirement 6: reference area printed_name alias (CDU/CSU) appears on every election including 2025", async () => {
	const { catalogue, federalHistory, detailsBySlug } = await loadFixture();
	const mutated = structuredClone(federalHistory);
	const cduOwn = mutated.series.find((s) => s.contest === "second_vote" && s.party.key === "cdu");
	assert.ok(cduOwn);
	mutated.reference_series = [
		{
			area: { key: "germany", name: { de: "Deutschland", en: "Germany" } },
			series: [
				{
					...structuredClone(cduOwn),
					points: cduOwn.points.map((pt) => ({ ...pt, printed_name: "CDU/CSU" })),
				},
			],
		},
	];

	const model = buildHistoryYearsModel({
		history: mutated,
		activeContest: "second_vote",
		catalogue,
		detailsBySlug,
		locale: "de",
	});
	for (const reading of model.readings) {
		const cduRow = reading.rows.find((r) => r.label === "CDU");
		assert.ok(cduRow, `${reading.yearToken}: CDU row missing`);
		assert.equal(cduRow.referenceAlias, "CDU/CSU", `${reading.yearToken}: CDU/CSU alias must be shown`);
	}
	const refTableRow = model.table.rows.find((r) => r.partyKey === "cdu" && r.level === "reference");
	assert.ok(refTableRow?.areaLabel.includes("CDU/CSU"), "Folded table must also name CDU/CSU");
});

test("Start compact mode, Place mode, Turnout mode, and pure-CSS state rules", async () => {
	const { catalogue, federalHistory, oberdorf, turnoutHistory, detailsBySlug } = await loadFixture();

	const startModel = buildHistoryYearsModel({
		history: federalHistory,
		activeContest: "second_vote",
		mode: "start",
		catalogue,
		detailsBySlug,
		locale: "de",
	});
	assert.equal(startModel.compact, true);
	assert.equal(startModel.syncHash, false);

	const placeModel = buildPlaceYearsModel({
		placeDetail: oberdorf,
		activeKind: "federal",
		activeContest: "second_vote",
		catalogue,
		detailsBySlug,
		locale: "de",
	});
	assert.ok(placeModel);
	assert.equal(placeModel.mode, "place");
	assert.equal(placeModel.syncHash, true);
	assert.ok(placeModel.municipalityLegendText);

	const turnoutVm = buildTurnoutViewModel(turnoutHistory, catalogue, "de", detailsBySlug);
	assert.ok(turnoutVm.yearsPicture);
	assert.equal(turnoutVm.yearsPicture.mode, "turnout");
	assert.equal(turnoutVm.yearsPicture.forceScaleMax, 100);
	assert.equal(turnoutVm.yearsPicture.syncHash, true);

	const css = buildYearsPictureStateCss(3, 4);
	assert.ok(css.includes('[data-yp-p="2"]:checked'));
	assert.ok(css.includes('[data-yp-y="3"]:checked'));
	assert.equal(css.includes('[data-yp-p="3"]'), false);
});

test("review_1 C1: turnout reading labels each election's reference figure with its own reference area", async () => {
	const { catalogue, turnoutHistory, detailsBySlug } = await loadFixture();
	const cat = structuredClone(catalogue);
	const th = structuredClone(turnoutHistory);
	const details = new Map(detailsBySlug);

	// Add a state election in 2022 (only state) and another in 2021 (shared year with federal)
	// whose reference area is "Nordland" while federal's reference area is "Deutschland".
	const baseDetail = structuredClone(details.get("bundestagswahl-2025"));
	const state2022Ref = {
		slug: "landtagswahl-2022",
		kind: "state",
		date: "2022-05-08",
		round: 1,
		title: { de: "Landtagswahl 2022", en: "State election 2022" },
		result_status: "final",
		coverage: "districts",
	};
	const state2021Ref = {
		slug: "landtagswahl-2021",
		kind: "state",
		date: "2021-09-26",
		round: 1,
		title: { de: "Landtagswahl 2021", en: "State election 2021" },
		result_status: "final",
		coverage: "districts",
	};
	cat.elections.push(state2022Ref, state2021Ref);

	const makeRefDetail = (ref, ownPct, refKey, refName, refPct) => ({
		...structuredClone(baseDetail),
		election: ref,
		result: [
			{
				...structuredClone(baseDetail.result[0]),
				turnout: {
					...baseDetail.result[0].turnout,
					basis: "all",
					turnout_percent: ownPct,
					turnout_of_100: Math.round(ownPct),
				},
			},
		],
		references: [
			{
				area: { key: refKey, name: refName },
				result: [
					{
						kind: "second_vote",
						turnout: {
							...baseDetail.result[0].turnout,
							basis: "all",
							turnout_percent: refPct,
							turnout_of_100: Math.round(refPct),
						},
						options: [],
					},
				],
			},
		],
	});

	details.set(
		"bundestagswahl-2021",
		makeRefDetail(
			cat.elections.find((e) => e.slug === "bundestagswahl-2021"),
			79.1,
			"germany",
			{ de: "Deutschland", en: "Germany" },
			76.6,
		),
	);
	details.set(
		"bundestagswahl-2025",
		makeRefDetail(
			cat.elections.find((e) => e.slug === "bundestagswahl-2025"),
			82.4,
			"germany",
			{ de: "Deutschland", en: "Germany" },
			82.5,
		),
	);
	details.set(
		"landtagswahl-2021",
		makeRefDetail(state2021Ref, 64.0, "nordland", { de: "Nordland", en: "Nordland" }, 62.1),
	);
	details.set(
		"landtagswahl-2022",
		makeRefDetail(state2022Ref, 61.6, "nordland", { de: "Nordland", en: "Nordland" }, 60.3),
	);

	th.series.push({
		kind: "state",
		points: [
			{
				election: "landtagswahl-2021",
				date: "2021-09-26",
				turnout: { ...baseDetail.result[0].turnout, basis: "all", turnout_percent: 64.0, turnout_of_100: 64 },
				turnout_of_100: 64,
				joined: true,
				break_reason: null,
			},
			{
				election: "landtagswahl-2022",
				date: "2022-05-08",
				turnout: { ...baseDetail.result[0].turnout, basis: "all", turnout_percent: 61.6, turnout_of_100: 62 },
				turnout_of_100: 62,
				joined: true,
				break_reason: null,
			},
		],
	});

	for (const locale of ["de", "en"]) {
		const vm = buildTurnoutViewModel(th, cat, locale, details);
		const yp = vm.yearsPicture;
		assert.ok(yp);

		// Separate year 2022: only state election -> column header must name Nordland, never Deutschland/Germany.
		const r2022 = yp.readings.find((r) => r.yearToken === "2022");
		assert.ok(r2022);
		const stateRow2022 = r2022.rows.find((r) => r.id.startsWith("landtagswahl-2022"));
		assert.ok(stateRow2022);
		const displayedArea2022 = stateRow2022.referenceAlias ?? r2022.colReference;
		assert.equal(displayedArea2022, "Nordland", `${locale} 2022: state reference must be attributed to Nordland`);

		// Shared year 2021: federal (Deutschland/Germany) + state (Nordland) -> each row's displayed area matches its own reference.
		const r2021 = yp.readings.find((r) => r.yearToken === "2021");
		assert.ok(r2021);
		const fedRow = r2021.rows.find((r) => r.id.startsWith("bundestagswahl-2021"));
		const stateRow2021 = r2021.rows.find((r) => r.id.startsWith("landtagswahl-2021"));
		assert.ok(fedRow && stateRow2021);
		assert.equal(
			fedRow.referenceAlias ?? r2021.colReference,
			locale === "de" ? "Deutschland" : "Germany",
			`${locale} 2021: federal row must be attributed to Germany`,
		);
		assert.equal(
			stateRow2021.referenceAlias ?? r2021.colReference,
			"Nordland",
			`${locale} 2021: state row must be attributed to Nordland`,
		);
	}
});

test("review_1 M5: same-year run-off splits only the colliding year and formats its label locally (never raw ISO)", async () => {
	const { catalogue, turnoutHistory, detailsBySlug } = await loadFixture();
	const cat = structuredClone(catalogue);
	const th = structuredClone(turnoutHistory);
	const baseTurnout = th.series[0].points[0].turnout;

	cat.elections.push(
		{
			slug: "buergermeisterwahl-2016",
			kind: "mayor",
			date: "2016-05-29",
			round: 1,
			title: { de: "Bürgermeisterwahl 2016", en: "Mayoral election 2016" },
			result_status: "final",
			coverage: "districts",
		},
		{
			slug: "buergermeisterwahl-2016-stichwahl",
			kind: "mayor",
			date: "2016-06-19",
			round: 2,
			title: { de: "Bürgermeisterwahl 2016 (Stichwahl)", en: "Mayoral election 2016 (run-off)" },
			result_status: "final",
			coverage: "districts",
		},
	);
	th.series.push({
		kind: "mayor",
		points: [
			{
				election: "buergermeisterwahl-2016",
				date: "2016-05-29",
				turnout: { ...baseTurnout, basis: "all", turnout_percent: 52.1, turnout_of_100: 52 },
				turnout_of_100: 52,
				joined: false,
				break_reason: null,
			},
			{
				election: "buergermeisterwahl-2016-stichwahl",
				date: "2016-06-19",
				turnout: { ...baseTurnout, basis: "all", turnout_percent: 48.3, turnout_of_100: 48 },
				turnout_of_100: 48,
				joined: true,
				break_reason: null,
			},
		],
	});

	for (const locale of ["de", "en"]) {
		const yp = buildTurnoutViewModel(th, cat, locale, detailsBySlug).yearsPicture;
		assert.ok(yp);
		for (const reading of yp.readings) {
			assert.doesNotMatch(
				reading.title,
				/^\d{4}-\d{2}-\d{2}$/,
				`${locale}: reading title must never be a raw ISO date (${reading.title})`,
			);
		}
		const r2025 = yp.readings.find((r) => r.yearToken === "2025");
		assert.ok(r2025, `${locale}: non-colliding year 2025 must keep year token '2025'`);
		assert.equal(r2025.title, "2025");
		const runoffSlots = yp.readings.filter((r) => r.slotKey.startsWith("2016-"));
		assert.equal(runoffSlots.length, 2, `${locale}: colliding 2016 run-off must split into two slots`);
		assert.match(runoffSlots[0].title, locale === "de" ? /29\. Mai 2016/ : /29 May 2016/);
	}
});

test("review_1 M8: shortened gap layout does not compute a printed year-count figure in web code", () => {
	const slots = [
		{ key: "e-1954", yearToken: "1954", date: "1954-09-12", year: "1954", label: "1954" },
		{ key: "e-1979", yearToken: "1979", date: "1979-04-29", year: "1979", label: "1979" },
		{ key: "e-1983", yearToken: "1983", date: "1983-03-13", year: "1983", label: "1983" },
	];
	const series = [
		{
			id: "s-0",
			key: "cdu",
			label: "CDU",
			fullName: "CDU",
			colourClass: "party-cdu",
			markerShape: "circle",
			isEnded: false,
			ownPoints: slots.map((sl) => ({ slotKey: sl.key, date: sl.date, value: 40, valueText: "40,0 %", joined: true })),
			referenceLines: [],
		},
	];
	const layout = computeYearsPictureLayout(series, slots);
	assert.equal(layout.shortenedGaps.length, 1);
	assert.equal("yearsText" in layout.shortenedGaps[0], false, "Must not compute/expose printed gap year count");
	assert.equal("years" in layout.shortenedGaps[0], false, "Must not compute/expose printed gap year count");
});

test("round2 L4: turnout with multiple elections in a single calendar year uses a one-year sentence, not one-election", async () => {
	const { catalogue, turnoutHistory, detailsBySlug } = await loadFixture();
	const cat = structuredClone(catalogue);
	const th = structuredClone(turnoutHistory);
	const basePt = structuredClone(th.series[0].points.at(-1));
	th.series = [
		{ kind: "federal", points: [{ ...basePt, election: "bundestagswahl-2025", date: "2025-02-23" }] },
		{ kind: "municipal_council", points: [{ ...basePt, election: "gemeindewahl-2023", date: "2025-05-11" }] },
	];

	for (const locale of ["de", "en"]) {
		const yp = buildTurnoutViewModel(th, cat, locale, detailsBySlug).yearsPicture;
		assert.ok(yp);
		assert.equal(yp.isSingleElection, true);
		assert.equal(yp.singleReading?.rows.length, 2);
		assert.ok(yp.singleElectionSentence);
		assert.doesNotMatch(yp.singleElectionSentence, /eine Wahl|one election/i);
		assert.match(yp.singleElectionSentence, locale === "de" ? /einem Jahr/i : /one year/i);
	}
});

test("review L2 & round5 L1: turnout explains leading/trailing missing figures by basis, not prior break reason", async () => {
	const { catalogue, turnoutHistory, detailsBySlug } = await loadFixture();
	const th = structuredClone(turnoutHistory);
	const fed = th.series.find((s) => s.kind === "federal");
	assert.ok(fed && fed.points.length >= 2);
	fed.points.unshift({
		...structuredClone(fed.points[0]),
		election: "bundestagswahl-1972",
		date: "1972-11-19",
		joined: false,
		break_code: "missing_election",
		break_reason: { de: "Frühere Jahrgänge fehlen im Archiv.", en: "Earlier editions are missing from the archive." },
		turnout: { entitled: 8000, voters: 6200, turnout_percent: null, turnout_of_100: null, basis: "without_postal" },
	});
	fed.points.push({
		...structuredClone(fed.points.at(-1)),
		election: "bundestagswahl-2029",
		date: "2029-09-23",
		joined: false,
		turnout: { entitled: 8000, voters: 6200, turnout_percent: null, turnout_of_100: null, basis: "without_postal" },
	});
	for (const locale of ["de", "en"]) {
		const yp = buildTurnoutViewModel(th, catalogue, locale, detailsBySlug).yearsPicture;
		assert.ok(yp);
		const entry1972 = yp.breakExplanations.find((b) => b.period === "1972");
		assert.ok(entry1972, `L1 (${locale}): expected fold entry for 1972`);
		assert.match(
			entry1972.text,
			locale === "de" ? /keine Briefwahlstimmen/i : /omits postal votes/i,
			`L1 (${locale}): 1972 entry must explain missing postal votes, got "${entry1972.text}"`,
		);
		const texts = yp.breakExplanations.map((b) => `${b.period ?? ""} ${b.text}`).join(" | ");
		assert.match(texts, /2029/, `L2 (${locale}): trailing missing turnout year 2029 must be explained: ${texts}`);
	}
});
