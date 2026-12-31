// Unit tests for wa-ux-places (P4):
// - PlacesByParty layout & view model (3, 9, and 30 places; strongest-down order
//   from API without sorting; municipality & reference on same basis; alliance
//   alias CDU/CSU; place without figures in missingPlaces; two places on
//   different bases; unknown basis).
// - PartyRows "Another place" comparison (same-basis filtering, unknown refusal,
//   place without figures omitted, side-by-side shares without computed
//   difference, pure-CSS :has() rules).
// - PlaceView split & file line-count invariant (< 600 lines).

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { buildPartyRowsOtherPlaceCss, computePartyRowsLayout } from "../src/lib/party-rows-layout.ts";
import { buildPartyRowsModel } from "../src/lib/party-rows-models.ts";
import { collectComparableOtherPlaces } from "../src/lib/place-latest-result.ts";
import {
	buildPlacesByPartyStateCss,
	choosePlacesBarScaleMax,
	computePlacesByPartyLayout,
} from "../src/lib/places-by-party-layout.ts";
import { buildPlacesByPartyModel } from "../src/lib/places-by-party-models.ts";
import { buildPlacesTable } from "../src/lib/view-models.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureRoot = path.join(pkgRoot, "tests/fixture/api/v1/elections/039990001001");

async function loadFixtureJson(rel) {
	return JSON.parse(await readFile(path.join(fixtureRoot, rel), "utf8"));
}

test("PlacesByParty layout computes shared 40/50/75/100 scale, ticks, and pure-CSS :has() state rules", () => {
	assert.equal(choosePlacesBarScaleMax(32.3), 40);
	assert.equal(choosePlacesBarScaleMax(45.0), 50);
	assert.equal(choosePlacesBarScaleMax(64.2), 75);
	assert.equal(choosePlacesBarScaleMax(88.1), 100);

	const layout = computePlacesByPartyLayout([
		{ id: "p0", municipalityValue: 28.8, referenceValues: [25.7], placeValues: [32.3, 28.8, 23.1] },
		{ id: "p1", municipalityValue: 17.5, referenceValues: [15.8], placeValues: [20.0, 16.0, 14.0] },
	]);
	assert.equal(layout.barScaleMax, 40);
	assert.equal(layout.panels[0].municipalityBarPct, 72);
	assert.equal(layout.panels[0].municipalityTickPct, 72);
	assert.deepEqual(layout.panels[0].referenceBarPcts, [64.3]);
	assert.deepEqual(layout.panels[0].placeBarPcts, [80.7, 72, 57.8]);
	assert.equal(layout.panels[1].municipalityBarPct, 43.8);

	assert.equal(buildPlacesByPartyStateCss(1), "");
	const css = buildPlacesByPartyStateCss(3);
	assert.match(css, /\[data-pbp-radio="0"\]:checked/);
	assert.match(css, /\[data-pbp-radio="2"\]:checked/);
});

test("PlacesByParty model preserves API strongest-down order for 3, 9, and 30 places with links, municipality, and alliance reference", async () => {
	const catalogue = await loadFixtureJson("../039990001001.json");
	const btw25 = structuredClone(await loadFixtureJson("elections/bundestagswahl-2025.json"));
	const activeContest = btw25.result[0];

	// Add an invented country reference with CDU/CSU alliance on the same ballot_box basis.
	const allianceReason = {
		de: "CDU und CSU treten nie im selben Bundesland an.",
		en: "CDU and CSU never stand in the same state.",
	};
	btw25.references = [
		{
			area: { level: "country", key: "000000000000", name: { de: "Republik", en: "Republic" } },
			result: [],
			ballot_box_result: [],
			reason: allianceReason,
			source_id: "src-ref",
		},
	];
	btw25.places_findings[0].parties[0].ranking_references = [
		{ area_key: "000000000000", name: "CDU/CSU", share_percent: 25.7, votes: 120000 },
	];
	btw25.places_findings[0].parties[0].ranking_references_reason = null;

	// 3 places from fixture
	const linked = new Set(btw25.places.map((p) => p.slug));
	const m3 = buildPlacesByPartyModel({
		detail: btw25,
		activeContest,
		catalogue,
		locale: "de",
		linkedPlaceSlugs: linked,
	});
	assert.ok(m3);
	assert.equal(m3.heading, "So haben die Orte gewählt");
	assert.equal(m3.keepTableOpen, false);
	assert.equal(m3.panels[0].places.length, 3);
	assert.equal(m3.panels[0].municipality?.label, "Ganz Erlenhagen");
	assert.equal(m3.panels[0].references[0]?.label, "Republik (CDU/CSU)");
	assert.equal(m3.panels[0].places[0].href, `/ort/${m3.panels[0].places[0].slug}/`);
	// Shares stay in exact API order (strongest down).
	const shares3 = m3.panels[0].places.map((p) => p.value);
	assert.ok(shares3[0] >= shares3[1] && shares3[1] >= shares3[2]);

	// 9 and 30 places
	for (const count of [9, 30]) {
		const synth = structuredClone(btw25);
		const places = [];
		const pfPlaces = [];
		const spreadPlaces = [];
		for (let i = 0; i < count; i++) {
			const slug = `ort-${String(i + 1).padStart(2, "0")}`;
			const name = i === 0 ? "Langer-Ortsname-Mit-Dreissig-Zeichen" : `Ort ${i + 1}`;
			const share = Number((40 - i * 0.8).toFixed(1));
			places.push({ ...btw25.places[0], slug, name });
			pfPlaces.push({ slug, name, basis: "ballot_box", comparable: true, reason: null });
			spreadPlaces.push({ slug, name, share_percent: share, votes: 100 - i });
		}
		synth.places = places;
		synth.places_findings[0].places = pfPlaces;
		synth.places_findings[0].places_count = count;
		synth.places_findings[0].parties[0].places = spreadPlaces;

		const model = buildPlacesByPartyModel({
			detail: synth,
			activeContest: synth.result[0],
			catalogue,
			locale: "en",
			linkedPlaceSlugs: new Set(places.map((p) => p.slug)),
		});
		assert.ok(model);
		assert.equal(model.heading, "How the villages voted");
		assert.equal(model.panels[0].places.length, count);
		assert.equal(model.panels[0].places[0].name, "Langer-Ortsname-Mit-Dreissig-Zeichen");
		assert.equal(model.panels[0].places[0].href, "/en/place/ort-01/");
		assert.equal(model.panels[0].references[0]?.label, "Republic (CDU/CSU)");
	}
});

test("PlacesByParty lists a place without figures in missingPlaces (never as 0%) and refuses two places on different bases", async () => {
	const catalogue = await loadFixtureJson("../039990001001.json");
	const btw25 = structuredClone(await loadFixtureJson("elections/bundestagswahl-2025.json"));

	// 1. Place without figures: Seefeld has no figure for CDU, stays in missing_places with reason.
	const withMissing = structuredClone(btw25);
	const missingReason = {
		de: "Für diesen Ort liegen zu dieser Wahl keine Zahlen vor.",
		en: "No figures are on file for this place in this election.",
	};
	withMissing.places_findings[0].parties[0].places = withMissing.places_findings[0].parties[0].places.filter(
		(p) => p.slug !== "seefeld",
	);
	withMissing.places_findings[0].parties[0].missing_places = [
		{ slug: "seefeld", name: "Seefeld", reason: missingReason },
	];
	const missingModel = buildPlacesByPartyModel({
		detail: withMissing,
		activeContest: withMissing.result[0],
		catalogue,
		locale: "de",
		linkedPlaceSlugs: new Set(["oberdorf", "erlenhagen-mitte", "seefeld"]),
	});
	assert.ok(missingModel);
	assert.equal(missingModel.panels[0].places.length, 2);
	assert.equal(
		missingModel.panels[0].places.some((p) => p.slug === "seefeld"),
		false,
	);
	assert.equal(missingModel.panels[0].missingPlaces.length, 1);
	assert.equal(missingModel.panels[0].missingPlaces[0].slug, "seefeld");
	assert.equal(missingModel.panels[0].missingPlaces[0].reason, missingReason.de);

	// 2. Two places on different bases: comparable=false, shared_basis="mixed", places=[] -> keepTableOpen=true.
	const mixed = structuredClone(btw25);
	const mixedReason = {
		de: "Die Orte wurden auf unterschiedlichen Zählgrundlagen gezählt.",
		en: "Places were counted on different counting bases.",
	};
	mixed.places = [
		{ ...btw25.places[0], basis: "ballot_box" },
		{
			...btw25.places[1],
			basis: "all",
			contests: btw25.places[1].contests.map((c) => ({ ...c, turnout: { ...c.turnout, basis: "all" } })),
		},
	];
	mixed.places_findings[0] = {
		...btw25.places_findings[0],
		basis: "unknown",
		shared_basis: "mixed",
		comparable: false,
		comparison_reason: mixedReason,
		places: [
			{
				slug: mixed.places[0].slug,
				name: mixed.places[0].name,
				basis: "ballot_box",
				comparable: false,
				reason: mixedReason,
			},
			{ slug: mixed.places[1].slug, name: mixed.places[1].name, basis: "all", comparable: false, reason: mixedReason },
		],
		parties: btw25.places_findings[0].parties.map((sp) => ({
			...sp,
			places: [],
			missing_places: mixed.places.map((p) => ({ slug: p.slug, name: p.name, reason: mixedReason })),
			ranking_municipality: null,
			ranking_municipality_reason: mixedReason,
			ranking_references: [],
			ranking_references_reason: mixedReason,
		})),
	};
	const mixedModel = buildPlacesByPartyModel({
		detail: mixed,
		activeContest: mixed.result[0],
		catalogue,
		locale: "de",
	});
	assert.ok(mixedModel);
	assert.equal(mixedModel.panels.length, 0, "Cross-basis places must produce zero ranked panels");
	assert.equal(mixedModel.keepTableOpen, true, "Table opens directly when no comparable ranking exists");
	assert.equal(mixedModel.comparisonReason, mixedReason.de);
	assert.equal(mixedModel.countingBasis.kind, "mixed");
});

test("collectComparableOtherPlaces and PartyRows other_place mode: same basis only, no computed difference, excludes missing & unknown", async () => {
	const catalogue = await loadFixtureJson("../039990001001.json");
	const btw25 = structuredClone(await loadFixtureJson("elections/bundestagswahl-2025.json"));
	const oberdorf = btw25.places.find((p) => p.slug === "oberdorf");
	assert.ok(oberdorf);

	// 1. All 3 places share ballot_box -> 2 other places offered on Oberdorf.
	const sameBasis = collectComparableOtherPlaces({
		detail: btw25,
		currentPlaceSlug: "oberdorf",
		placeContest: oberdorf.contests[0],
	});
	assert.equal(sameBasis.length, 2);
	assert.deepEqual(
		sameBasis.map((p) => p.slug),
		["seefeld", "erlenhagen-mitte"],
	);

	// PartyRows attaches other_place mode last, showing shares side by side without any difference.
	const prModel = buildPartyRowsModel({
		contest: oberdorf.contests[0],
		areaName: btw25.area.name,
		areaArs: btw25.area.ars,
		references: btw25.references,
		parties: catalogue.parties,
		elections: catalogue.elections,
		currentDate: btw25.election.date,
		locale: "de",
		isPlaceResult: true,
		otherPlaces: sameBasis,
		detail: btw25,
	});
	assert.equal(prModel.comparisonModes.at(-1)?.kind, "other_place");
	assert.equal(prModel.comparisonModes.at(-1)?.radioLabel, "Anderer Ort");
	assert.equal(prModel.otherPlaces.length, 2);
	const row0 = prModel.visibleRows[0];
	assert.equal(row0.otherPlaceCells.length, 2);
	assert.equal(row0.otherPlaceCells[0].status, "value");
	assert.doesNotMatch(
		row0.otherPlaceCells[0].primaryText,
		/^[+-]/,
		"Must show share side by side, never a computed difference",
	);
	assert.equal(row0.otherPlaceCells[0].secondaryText, "Seefeld");

	// Pure CSS rule generator & layout scale include other-place ticks.
	assert.equal(buildPartyRowsOtherPlaceCss(1), "");
	const css = buildPartyRowsOtherPlaceCss(3);
	assert.match(css, /\[data-other-opt="2"\]:checked/);
	const geom = computePartyRowsLayout([{ id: "r0", value: 25, tickValues: [20], otherPlaceTickValues: [62] }], []);
	assert.equal(geom.barScaleMax, 75);
	assert.equal(geom.rows[0].otherPlaceTickXPcts[0], 82.7);

	// 2. Place without figures is omitted from comparable other places.
	const withNoFigures = structuredClone(btw25);
	const seefeld = withNoFigures.places.find((p) => p.slug === "seefeld");
	for (const opt of seefeld.contests[0].options) opt.share_percent = null;
	const withoutEmpty = collectComparableOtherPlaces({
		detail: withNoFigures,
		currentPlaceSlug: "oberdorf",
		placeContest: oberdorf.contests[0],
	});
	assert.deepEqual(
		withoutEmpty.map((p) => p.slug),
		["erlenhagen-mitte"],
	);

	// 3. Two places on different bases -> zero comparable other places.
	const diffBasis = structuredClone(btw25);
	diffBasis.places = [
		oberdorf,
		{
			...btw25.places[0],
			basis: "all",
			contests: btw25.places[0].contests.map((c) => ({ ...c, turnout: { ...c.turnout, basis: "all" } })),
		},
	];
	diffBasis.places_findings = [];
	assert.deepEqual(
		collectComparableOtherPlaces({
			detail: diffBasis,
			currentPlaceSlug: "oberdorf",
			placeContest: oberdorf.contests[0],
		}),
		[],
	);

	// 4. Unknown counting basis -> never compared, even with another unknown place.
	const unknownDetail = structuredClone(btw25);
	for (const pl of unknownDetail.places) {
		pl.basis = "unknown";
		for (const c of pl.contests) c.turnout.basis = "unknown";
	}
	unknownDetail.places_findings = [];
	assert.deepEqual(
		collectComparableOtherPlaces({
			detail: unknownDetail,
			currentPlaceSlug: "oberdorf",
			placeContest: unknownDetail.places.find((p) => p.slug === "oberdorf").contests[0],
		}),
		[],
	);
});

test("PlacesByParty with 2 ballot_box + 1 all place states the ranking's own basis in DE and EN (M2)", async () => {
	const catalogue = await loadFixtureJson("../039990001001.json");
	const btw25 = structuredClone(await loadFixtureJson("elections/bundestagswahl-2025.json"));
	const mixedReason = {
		de: "Die Orte wurden auf unterschiedlichen Zählgrundlagen gezählt.",
		en: "Places were counted on different counting bases.",
	};
	const thirdPlace = btw25.places[2];
	thirdPlace.basis = "all";
	for (const c of thirdPlace.contests) c.turnout.basis = "all";
	const pf = btw25.places_findings[0];
	pf.basis = "unknown";
	pf.shared_basis = "mixed";
	pf.comparable = false;
	pf.comparison_reason = mixedReason;
	pf.places = [
		{ slug: btw25.places[0].slug, name: btw25.places[0].name, basis: "ballot_box", comparable: true, reason: null },
		{ slug: btw25.places[1].slug, name: btw25.places[1].name, basis: "ballot_box", comparable: true, reason: null },
		{ slug: thirdPlace.slug, name: thirdPlace.name, basis: "all", comparable: false, reason: mixedReason },
	];
	for (const sp of pf.parties) {
		sp.places = sp.places.filter((p) => p.slug !== thirdPlace.slug);
		sp.missing_places = [{ slug: thirdPlace.slug, name: thirdPlace.name, reason: mixedReason }];
	}

	const deModel = buildPlacesByPartyModel({ detail: btw25, activeContest: btw25.result[0], catalogue, locale: "de" });
	const enModel = buildPlacesByPartyModel({ detail: btw25, activeContest: btw25.result[0], catalogue, locale: "en" });
	assert.ok(deModel && enModel);
	assert.equal(deModel.countingBasis.kind, "mixed");
	assert.equal(deModel.keepTableOpen, false);
	assert.equal(deModel.panels[0].places.length, 2);
	assert.equal(deModel.panels[0].missingPlaces.length, 1);
	assert.match(deModel.rankingBasisNote ?? "", /Wahllokal/);
	assert.match(deModel.countingBasis.extraNotes.map((n) => n.text).join(" "), /29,2.*31,0|31,0.*29,2/);
	assert.match(enModel.rankingBasisNote ?? "", /polling-station/i);
	assert.match(enModel.countingBasis.extraNotes.map((n) => n.text).join(" "), /29\.2.*31\.0|31\.0.*29\.2/);
});

test("A place without any figure is not counted differently: no mixed basis, no note, in card and table", async () => {
	const catalogue = await loadFixtureJson("../039990001001.json");
	const btw25 = structuredClone(await loadFixtureJson("elections/bundestagswahl-2025.json"));
	const missingReason = {
		de: "Für diesen Ort liegen zu dieser Wahl keine Zahlen vor.",
		en: "No figures are on file for this place in this election.",
	};
	const empty = btw25.places[2];
	empty.basis = "unknown";
	for (const c of empty.contests) {
		c.turnout.basis = "unknown";
		for (const o of c.options) Object.assign(o, { votes: null, share_percent: null });
	}
	const pf = btw25.places_findings[0];
	pf.places = pf.places.map((p) =>
		p.slug === empty.slug ? { ...p, basis: "unknown", comparable: false, reason: missingReason } : p,
	);
	for (const sp of pf.parties) {
		sp.places = sp.places.filter((p) => p.slug !== empty.slug);
		sp.missing_places = [{ slug: empty.slug, name: empty.name, reason: missingReason }];
	}

	for (const findings of [btw25.places_findings, []]) {
		const detail = { ...btw25, places_findings: findings };
		const model = buildPlacesByPartyModel({ detail, activeContest: detail.result[0], catalogue, locale: "de" });
		assert.equal(model.countingBasis.kind, "ballot_box");
		assert.equal(model.rankingBasisNote, null);
	}
	const table = buildPlacesTable(btw25, btw25.result[0], catalogue.parties, "de");
	assert.equal(table.hasMixedBases, false);
});

test("A place the findings refuse is not offered for comparison, even on the same counting basis", async () => {
	const btw25 = structuredClone(await loadFixtureJson("elections/bundestagswahl-2025.json"));
	const oberdorf = btw25.places.find((p) => p.slug === "oberdorf");
	const offered = () =>
		collectComparableOtherPlaces({
			detail: btw25,
			currentPlaceSlug: "oberdorf",
			placeContest: oberdorf.contests[0],
		}).map((p) => p.slug);
	const entries = btw25.places_findings[0].places;
	const reason = { de: "Nicht vergleichbar.", en: "Not comparable." };

	Object.assign(
		entries.find((e) => e.slug === "seefeld"),
		{ comparable: false, reason },
	);
	assert.deepEqual(offered(), ["erlenhagen-mitte"]);

	Object.assign(
		entries.find((e) => e.slug === "oberdorf"),
		{ comparable: false, reason },
	);
	assert.deepEqual(offered(), [], "A refused place compares with none");
});

test("PlaceView split and new files stay well below 600 lines", async () => {
	const filesToCheck = [
		"src/views/PlaceView.astro",
		"src/components/place/PlaceHeader.astro",
		"src/components/place/PlaceLatestCard.astro",
		"src/components/place/PlaceYearsCard.astro",
		"src/components/place/PlaceElectionsFold.astro",
		"src/components/PlacesByParty.svelte",
		"src/lib/places-by-party-models.ts",
		"src/lib/places-by-party-layout.ts",
		"src/lib/touch-drag.ts",
		"src/styles/places-by-party.css",
	];
	for (const rel of filesToCheck) {
		const lines = (await readFile(path.join(pkgRoot, rel), "utf8")).split("\n").length;
		assert.ok(lines < 600, `${rel} has ${lines} lines (must stay below 600)`);
	}
});
