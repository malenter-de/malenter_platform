// Unit tests for src/lib/places-view-models.ts (Requirements 1 & 2).

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import {
	buildMunicipalityPostalContext,
	buildPlaceElectionRows,
	buildPlaceMembershipRows,
	buildPlaceSeriesModel,
	buildPlacesOverview,
} from "../src/lib/places-view-models.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApi = path.join(pkgRoot, "tests/fixture/api/v1/elections/039990001001");

async function loadFixture() {
	const catalogue = JSON.parse(
		await readFile(path.join(pkgRoot, "tests/fixture/api/v1/elections/039990001001.json"), "utf8"),
	);
	const placeList = JSON.parse(await readFile(path.join(fixtureApi, "places.json"), "utf8"));
	const turnoutHistory = JSON.parse(await readFile(path.join(fixtureApi, "turnout.json"), "utf8"));
	const detailsBySlug = new Map();
	for (const ref of catalogue.elections) {
		detailsBySlug.set(
			ref.slug,
			JSON.parse(await readFile(path.join(fixtureApi, `elections/${ref.slug}.json`), "utf8")),
		);
	}
	const oberdorf = JSON.parse(await readFile(path.join(fixtureApi, "places/oberdorf.json"), "utf8"));
	const seefeld = JSON.parse(await readFile(path.join(fixtureApi, "places/seefeld.json"), "utf8"));
	return { catalogue, placeList, turnoutHistory, detailsBySlug, oberdorf, seefeld };
}

test("buildPlacesOverview preserves API order, entitled count, and readable district numbers", async () => {
	const { catalogue, placeList } = await loadFixture();
	const overview = buildPlacesOverview(placeList, catalogue, "de");
	assert.deepEqual(
		overview.places.map((p) => p.slug),
		["oberdorf", "seefeld", "erlenhagen-mitte"],
	);
	assert.equal(overview.places[0].entitledText, "1.000");
	assert.equal(overview.places[0].districtsText, "Wahlbezirk\u00A01");
	assert.equal(overview.places[0].hasBreak, true);
	assert.equal(overview.places[2].districtsText, "Wahlbezirke\u00A03, 4");
	assert.equal(overview.places[2].hasBreak, false);
	const overviewEn = buildPlacesOverview(placeList, catalogue, "en");
	assert.equal(overviewEn.places[0].districtsText, "Polling district\u00A01");
	assert.equal(overviewEn.places[2].districtsText, "Polling districts\u00A03, 4");
});

test("buildPlaceSeriesModel splits unfolded/folded parties, pairs municipality on same basis, and preserves breaks", async () => {
	const { catalogue, oberdorf, turnoutHistory } = await loadFixture();
	const model = buildPlaceSeriesModel(oberdorf, "federal", "second_vote", catalogue.parties, "de");
	assert.ok(model);
	assert.equal(model.usesBallotBox, true);
	assert.ok(model.unfoldedSeries.length >= 5);
	assert.ok(model.foldedSeries.length >= 5);
	// Every unfolded party gets a paired comparison with place + municipality (2 lines).
	assert.equal(model.pairedComparisons.length, model.unfoldedSeries.length);
	assert.equal(model.pairedComparisons[0].series.length, 2);
	assert.equal(model.pairedComparisons[0].series[0].label, "Oberdorf");
	assert.equal(model.pairedComparisons[0].series[1].label, "Erlenhagen");
	// Boundary break in 2021 is preserved on Oberdorf's series points.
	const cdu = model.unfoldedSeries.find((s) => s.label === "CDU");
	assert.ok(cdu);
	const pt2021 = cdu.points.find((pt) => pt.election === "bundestagswahl-2021");
	assert.equal(pt2021?.joined, false);
	assert.match(pt2021?.breakReason ?? "", /Seefeld/);

	const postalCtx = buildMunicipalityPostalContext(turnoutHistory, "federal", "de");
	assert.match(postalCtx ?? "", /2017:.*18,0/);
	assert.match(postalCtx ?? "", /2025:.*24,0/);
});

test("buildPlaceElectionRows and buildPlaceMembershipRows include ballot box, polling card, strongest three, and evidence", async () => {
	const { catalogue, detailsBySlug, oberdorf, seefeld } = await loadFixture();
	const rows = buildPlaceElectionRows(oberdorf, catalogue, detailsBySlug, "de");
	assert.equal(rows.length, 4); // 2025, 2023, 2021, 2017 (excludes europawahl-2024 without places)
	assert.equal(rows[0].slug, "bundestagswahl-2025");
	assert.equal(rows[0].strongest.length, 3);
	assert.equal(rows[0].primaryPercentText, "60,0\u00A0%");
	assert.equal(rows[0].withCardPercentText, "22,0\u00A0%");

	// Seefeld begins later (2021), so it has 3 election rows (not 2017).
	const seefeldRows = buildPlaceElectionRows(seefeld, catalogue, detailsBySlug, "de");
	assert.equal(seefeldRows.length, 3);

	const membership = buildPlaceMembershipRows(oberdorf, catalogue, "de");
	assert.equal(membership.length, 4);
	const mem2021 = membership.find((m) => m.electionSlug === "bundestagswahl-2021");
	assert.equal(mem2021?.comparable, false);
	assert.match(mem2021?.breakReason ?? "", /Seefeld/);
	assert.ok((mem2021?.evidence.length ?? 0) > 10);
});

test("Decision 3: buildPlaceMembershipRows collapses consecutive identical comparable runs and never spans a break", async () => {
	const { catalogue, oberdorf } = await loadFixture();
	const synthetic = structuredClone(oberdorf);
	synthetic.membership = [
		{
			election: "bundestagswahl-2017",
			unit_numbers: ["000008"],
			comparable: true,
			break_reason: null,
			evidence: {
				de: "Bezeichnung des Wahlbezirks entspricht dem Ort.",
				en: "Polling-district name matches the place.",
			},
		},
		{
			election: "bundestagswahl-2021",
			unit_numbers: ["08"],
			comparable: false,
			break_reason: { de: "Zuschnitt geändert", en: "Boundary changed" },
			evidence: {
				de: "Bezeichnung des Wahlbezirks entspricht dem Ort.",
				en: "Polling-district name matches the place.",
			},
		},
		{
			election: "gemeindewahl-2023",
			unit_numbers: ["007"],
			comparable: true,
			break_reason: null,
			evidence: {
				de: "Bezeichnung des Wahlbezirks entspricht dem Ort.",
				en: "Polling-district name matches the place.",
			},
		},
		{
			election: "bundestagswahl-2025",
			unit_numbers: ["000007"],
			comparable: true,
			break_reason: null,
			evidence: {
				de: "Bezeichnung des Wahlbezirks entspricht dem Ort.",
				en: "Polling-district name matches the place.",
			},
		},
	];

	const rows = buildPlaceMembershipRows(synthetic, catalogue, "de");
	assert.equal(rows.length, 3, "2023+2025 collapse (despite zero-padding), while 2021 break stays its own row");

	// Newest run first: gemeindewahl-2023 .. bundestagswahl-2025
	assert.equal(rows[0].electionSlug, "gemeindewahl-2023");
	assert.equal(rows[0].lastElectionSlug, "bundestagswahl-2025");
	assert.equal(rows[0].electionTitle, "Gemeindewahl 2023");
	assert.equal(rows[0].lastElectionTitle, "Bundestagswahl 2025");
	assert.equal(rows[0].comparable, true);

	// Break row stays isolated (never merges with 2017 before or 2023 after).
	assert.equal(rows[1].electionSlug, "bundestagswahl-2021");
	assert.equal(rows[1].lastElectionSlug, null);
	assert.equal(rows[1].comparable, false);
	assert.equal(rows[1].breakReason, "Zuschnitt geändert");

	// Earlier single row before break.
	assert.equal(rows[2].electionSlug, "bundestagswahl-2017");
	assert.equal(rows[2].lastElectionSlug, null);
	assert.equal(rows[2].comparable, true);
});

test("F3: buildPlaceSeriesModel exposes municipality share and votes per election in comparison table and CSV", async () => {
	const { catalogue, oberdorf } = await loadFixture();
	const model = buildPlaceSeriesModel(oberdorf, "federal", "second_vote", catalogue.parties, "de");
	assert.ok(model);

	assert.ok(Array.isArray(model.compareTableRows), "Expected compareTableRows on PlaceSeriesModel");
	const cduMuniRow = model.compareTableRows.find((r) => r.partyKey === "cdu" && r.level === "municipality");
	assert.ok(cduMuniRow, "Expected municipality comparison row for CDU");
	assert.deepEqual(
		cduMuniRow.cells.map((c) => [c.shareText, c.votesText]),
		[
			["35,1\u00A0%", "1.002"],
			["26,0\u00A0%", "637"],
			["29,2\u00A0%", "840"],
		],
	);

	assert.ok(typeof model.compareCsvHref === "string", "Expected compareCsvHref on PlaceSeriesModel");
	const csv = decodeURIComponent(model.compareCsvHref.slice("data:text/csv;charset=utf-8,".length));
	assert.match(csv, /Christlich Demokratische Union Deutschlands,cdu,Erlenhagen,35\.1,1002,26,637,29\.2,840/);
});

test("R2-F5: folded parties get municipality rows in comparison table and CSV while paired charts omit them", async () => {
	const { catalogue, oberdorf } = await loadFixture();
	const model = buildPlaceSeriesModel(oberdorf, "federal", "second_vote", catalogue.parties, "de");
	assert.ok(model);

	assert.equal(
		model.pairedComparisons.some((p) => p.partyKey === "bsw"),
		false,
		"Paired charts must keep folded party BSW out of the small-multiple charts",
	);
	const bswPlaceRow = model.compareTableRows.find((r) => r.partyKey === "bsw" && r.level === "place");
	const bswMuniRow = model.compareTableRows.find((r) => r.partyKey === "bsw" && r.level === "municipality");
	assert.ok(bswPlaceRow, "Comparison table must include folded party BSW place row");
	assert.ok(bswMuniRow, "Comparison table must include folded party BSW municipality row");
	assert.equal(bswMuniRow.folded, true, "Folded comparison row must mark folded=true");

	const csv = decodeURIComponent(model.compareCsvHref.slice("data:text/csv;charset=utf-8,".length));
	assert.match(
		csv,
		/Bündnis Sahra Wagenknecht,bsw,Erlenhagen,/,
		"Comparison CSV must include municipality row for folded party",
	);
});

test("R2-F8: place and comparison CSVs always include a basis column and mixed-basis tables/CSVs label every election", async () => {
	const { catalogue, oberdorf } = await loadFixture();
	const single = buildPlaceSeriesModel(oberdorf, "federal", "second_vote", catalogue.parties, "de");
	assert.ok(single);
	const singlePlaceCsv = decodeURIComponent(single.csvHref.slice("data:text/csv;charset=utf-8,".length));
	const singleCompareCsv = decodeURIComponent(single.compareCsvHref.slice("data:text/csv;charset=utf-8,".length));
	assert.match(singlePlaceCsv.split("\r\n")[0], /Zählgrundlage/, "Place CSV must always include a basis column");
	assert.match(singleCompareCsv.split("\r\n")[0], /Zählgrundlage/, "Comparison CSV must always include a basis column");

	const mixed = structuredClone(oberdorf);
	const fed = mixed.kinds.find((k) => k.kind === "federal");
	fed.turnout.points[0].turnout.basis = "all";
	for (const list of [fed.series, fed.municipality_series]) {
		for (const s of list) {
			for (const pt of s.points) {
				if (pt.election === "bundestagswahl-2017") pt.basis = "all";
			}
		}
	}
	const mixedModel = buildPlaceSeriesModel(mixed, "federal", "second_vote", catalogue.parties, "de");
	assert.ok(mixedModel);
	assert.equal(mixedModel.hasMixedBases, true);
	assert.deepEqual(mixedModel.foldedTableColumnBases, ["Urne und Brief", "an der Urne gezählt", "an der Urne gezählt"]);
	assert.deepEqual(mixedModel.compareTableColumnBases, [
		"Urne und Brief",
		"an der Urne gezählt",
		"an der Urne gezählt",
	]);
	const mixedPlaceCsv = decodeURIComponent(mixedModel.csvHref.slice("data:text/csv;charset=utf-8,".length));
	const mixedCompareCsv = decodeURIComponent(mixedModel.compareCsvHref.slice("data:text/csv;charset=utf-8,".length));
	assert.match(mixedPlaceCsv.split("\r\n")[0], /2017 \(Zählgrundlage\)/);
	assert.match(mixedCompareCsv.split("\r\n")[0], /2017 \(Zählgrundlage\)/);
});

test("L4: singular place election counts use '1 Wahl' / '1 election' and unresolved elections map cleanly", async () => {
	const { catalogue, placeList } = await loadFixture();
	const synthetic = structuredClone(placeList);
	synthetic.places[0].membership = [synthetic.places[0].membership[0]];
	synthetic.unresolved = [
		{
			election: "europawahl-2024",
			reason: { de: "Kein Bezirksplan veröffentlicht.", en: "No district map published." },
		},
	];
	const de = buildPlacesOverview(synthetic, catalogue, "de");
	const en = buildPlacesOverview(synthetic, catalogue, "en");
	assert.equal(de.places[0].electionsCountText, "1 Wahl");
	assert.equal(en.places[0].electionsCountText, "1 election");
	assert.equal(de.unresolved.length, 1);
	assert.equal(de.unresolved[0].reason, "Kein Bezirksplan veröffentlicht.");
	assert.equal(en.unresolved[0].reason, "No district map published.");
});

test("L6: two same-year elections on a place page get distinct table columns and CSV headers", async () => {
	const { catalogue, oberdorf } = await loadFixture();
	const runoff = structuredClone(oberdorf);
	const fed = runoff.kinds.find((k) => k.kind === "federal");
	fed.turnout.points = [
		{ ...fed.turnout.points[0], election: "bm-2020-1", date: "2020-05-10" },
		{ ...fed.turnout.points[1], election: "bm-2020-2", date: "2020-05-24" },
	];
	for (const list of [fed.series, fed.municipality_series]) {
		for (const s of list) {
			s.points = [
				{ ...s.points[0], election: "bm-2020-1", date: "2020-05-10" },
				{ ...s.points[1], election: "bm-2020-2", date: "2020-05-24" },
			];
		}
	}
	const model = buildPlaceSeriesModel(runoff, "federal", "second_vote", catalogue.parties, "de");
	assert.ok(model);
	assert.equal(new Set(model.compareTableColumns).size, 2, "Compare table columns must be unique");
	assert.equal(new Set(model.foldedTableColumns).size, 2, "Folded table columns must be unique");
	const csvHeaders = decodeURIComponent(model.csvHref.slice("data:text/csv;charset=utf-8,".length))
		.split("\r\n")[0]
		.split(",");
	assert.equal(new Set(csvHeaders).size, csvHeaders.length, `Duplicate place CSV headers: ${csvHeaders.join(", ")}`);
});

test("Places M1: paired comparison second line carries municipality figures, not the village's", async () => {
	const { catalogue, oberdorf } = await loadFixture();
	const model = buildPlaceSeriesModel(oberdorf, "federal", "second_vote", catalogue.parties, "de");
	assert.ok(model);
	const federal = oberdorf.kinds.find((k) => k.kind === "federal");
	assert.ok(federal);
	let differedCount = 0;
	for (const pair of model.pairedComparisons) {
		const placeSrc = federal.series.find((s) => s.contest === model.contest && s.party.key === pair.partyKey);
		const muniSrc = federal.municipality_series.find(
			(s) => s.contest === model.contest && s.party.key === pair.partyKey,
		);
		assert.ok(placeSrc && muniSrc, `Missing source series for ${pair.partyKey}`);
		const placeVals = pair.series[0].points.map((p) => p.value);
		const muniVals = pair.series[1].points.map((p) => p.value);
		assert.deepEqual(
			placeVals,
			placeSrc.points.map((p) => p.share_percent),
			`${pair.partyKey}: first line must carry place shares`,
		);
		assert.deepEqual(
			muniVals,
			muniSrc.points.map((p) => p.share_percent),
			`${pair.partyKey}: second line must carry municipality shares`,
		);
		if (JSON.stringify(placeVals) !== JSON.stringify(muniVals)) differedCount++;
	}
	assert.ok(differedCount > 0, "Fixture must have differing place vs municipality figures to distinguish lines");
});
