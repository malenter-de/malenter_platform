// Regression tests reproducing every code finding of review_1.md (round 3):
// M1 (council combined/re-keyed lostAllSeats), M2 (Start seat bar shapes/counts),
// M3 (without_postal exception stated once per page), L1 (no unverified
// ballot-box difference claim), L2 (no publisher guessing from election kind),
// and L4 (model-derived findingKey for fewElectionReasons).

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { before, test } from "node:test";
import { buildCouncilViewModel } from "../src/lib/council-models.ts";
import { buildCountingBasisModel, buildHoistedContestBasis } from "../src/lib/counting-basis.ts";
import { resolveSourcePublisher } from "../src/lib/source-publishers.ts";
import { buildHistoryTrendModel } from "../src/lib/trend-panels-models.ts";
import { ensureFixtureDist, fixtureApiDir, pkgRoot } from "./helpers/build.mjs";

const ARS = "039990001001";
const apiBase = path.join(fixtureApiDir, `v1/elections/${ARS}`);
let distDir = "";

async function readApiJson(rel) {
	return JSON.parse(await readFile(path.join(apiBase, rel), "utf8"));
}

before(() => {
	distDir = ensureFixtureDist();
});

test("M1: council lostAllSeats skips combined Wählergruppen and re-keyed same-name groups, keeps vanished named unkeyed groups", async () => {
	const catalogue = await readApiJson(`../${ARS}.json`);
	const council = await readApiJson("council.json");

	const withCombined = structuredClone(council);
	withCombined.earlier[0].seats.groups.push({
		name: "Wählergruppen",
		party_key: null,
		seats: 2,
		direct_seats: null,
		seat_change: null,
	});
	const vmCombinedDe = buildCouncilViewModel(withCombined, catalogue, "de");
	const vmCombinedEn = buildCouncilViewModel(withCombined, catalogue, "en");
	assert.equal(
		vmCombinedDe.lostAllSeats.some((g) => g.name === "Wählergruppen"),
		false,
		`DE: combined 'Wählergruppen' must not be claimed as lost: ${JSON.stringify(vmCombinedDe.lostAllSeats.map((g) => g.name))}`,
	);
	assert.equal(
		vmCombinedEn.lostAllSeats.some((g) => g.name === "Wählergruppen"),
		false,
		`EN: combined 'Wählergruppen' must not be claimed as lost: ${JSON.stringify(vmCombinedEn.lostAllSeats.map((g) => g.name))}`,
	);

	const withRekeyed = structuredClone(council);
	withRekeyed.earlier[0].seats.groups.push({
		name: "Bürgerforum Erlenhagen",
		party_key: "buergerforum",
		seats: 2,
		direct_seats: null,
		seat_change: null,
	});
	const vmRekeyed = buildCouncilViewModel(withRekeyed, catalogue, "de");
	assert.equal(
		vmRekeyed.lostAllSeats.some((g) => g.name === "Bürgerforum Erlenhagen"),
		false,
		`Re-keyed group still sitting under same name must not be claimed as lost: ${JSON.stringify(vmRekeyed.lostAllSeats.map((g) => g.name))}`,
	);

	const withVanishedLocal = structuredClone(council);
	withVanishedLocal.earlier[0].seats.groups.push({
		name: "Wählergruppe Nord",
		party_key: null,
		seats: 2,
		direct_seats: null,
		seat_change: null,
	});
	const vmVanished = buildCouncilViewModel(withVanishedLocal, catalogue, "de");
	assert.equal(
		vmVanished.lostAllSeats.some((g) => g.name === "Wählergruppe Nord"),
		true,
		"Named unkeyed local group absent from current council must still appear in lostAllSeats",
	);
});

test("M2: Start page council seat bar tells every party apart by shape and seat count, not colour alone", async () => {
	for (const rel of ["index.html", "en/index.html"]) {
		const html = await readFile(path.join(distDir, rel), "utf8");
		const trackMatch = html.match(/class="hc-bar-track"[\s\S]*?<\/div>/);
		assert.ok(trackMatch, `${rel}: missing .hc-bar-track`);
		const segs = [...trackMatch[0].matchAll(/<span class="hc-seg ([^" ]+)[^>]*?(\/?>)([\s\S]*?)<\/span>/g)];
		assert.ok(segs.length >= 4, `${rel}: expected >= 4 seat segments, got ${segs.length}`);
		const neutralShapes = new Set();
		for (const m of segs) {
			const colourClass = m[1];
			const inner = m[3].trim();
			assert.ok(inner !== "", `${rel}: .hc-seg (${colourClass}) must carry shape mark and count, not colour alone`);
			const shapeMatch = inner.match(/data-marker-shape="([^"]+)"/);
			assert.ok(shapeMatch?.[1], `${rel}: .hc-seg (${colourClass}) missing PartyShapeMark`);
			assert.match(inner, /\b\d+\b/, `${rel}: .hc-seg (${colourClass}) missing seat count`);
			if (colourClass === "party-neutral") neutralShapes.add(shapeMatch[1]);
		}
		assert.ok(
			neutralShapes.size >= 2,
			`${rel}: adjacent neutral groups in Start council bar must carry distinct shapes, got ${JSON.stringify([...neutralShapes])}`,
		);
	}
});

test("M3: without_postal pages state that exception at most once (DE and EN, election and history)", async () => {
	const postalExceptionRe = /ohne Briefwahl|keine Briefwahlstimmen|without postal|omits postal/i;
	for (const rel of [
		"wahl/europawahl-2024/index.html",
		"en/election/europawahl-2024/index.html",
		"verlauf/europa/index.html",
		"en/history/european/index.html",
	]) {
		const html = await readFile(path.join(distDir, rel), "utf8");
		const main = (html.match(/<main[\s\S]*?<\/main>/)?.[0] ?? "")
			.replace(/<(table|style|script)\b[\s\S]*?<\/\1>/g, "")
			.replace(/<aside[^>]*data-source-notice[\s\S]*?<\/aside>/g, "")
			.replace(/<span[^>]*class="wa-term-pop"[\s\S]*?<\/span>/g, "");
		const blocks = main
			.replace(/<\/(p|li|summary|div|dd|dt|h\d)>/g, "\n")
			.replace(/<[^>]+>/g, "")
			.split("\n")
			.map((s) => s.replace(/\s+/g, " ").trim())
			.filter((s) => postalExceptionRe.test(s));
		assert.ok(
			blocks.length <= 1,
			`${rel}: expected <= 1 statement of without_postal exception, got ${blocks.length}: ${JSON.stringify(blocks)}`,
		);
	}
});

test("L1: ballot_box explanation never asserts an unverified difference when shares are equal or ballot-box data is absent", async () => {
	const detail = structuredClone(await readApiJson("elections/bundestagswahl-2025.json"));
	const contest = structuredClone(detail.ballot_box_result[0]);
	const strongestKey = detail.result[0].options[0].party_key;
	const bbOpt = detail.ballot_box_result[0].options.find((o) => o.party_key === strongestKey);
	assert.ok(bbOpt);
	detail.result[0].options[0].share_percent = bbOpt.share_percent;

	const deHoisted = buildHoistedContestBasis({ contest, detail, locale: "de" });
	const enHoisted = buildHoistedContestBasis({ contest, detail, locale: "en" });
	assert.ok(deHoisted && enHoisted);
	assert.doesNotMatch(deHoisted.explanation, /sieht das Gesamtergebnis anders aus/, deHoisted.explanation);
	assert.doesNotMatch(enHoisted.explanation, /changes the overall result/i, enHoisted.explanation);

	const deNoPair = buildCountingBasisModel({ basis: "ballot_box", municipalityName: "Erlenhagen", locale: "de" });
	const enNoPair = buildCountingBasisModel({ basis: "ballot_box", municipalityName: "Erlenhagen", locale: "en" });
	assert.doesNotMatch(deNoPair.explanation, /sieht das Gesamtergebnis anders aus/, deNoPair.explanation);
	assert.doesNotMatch(enNoPair.explanation, /changes the overall result/i, enNoPair.explanation);
});

test("L2: resolveSourcePublisher never guesses a publisher from the election kind or attributes unknown earlier council URLs to the municipality", async () => {
	const countyOnMuni = resolveSourcePublisher({
		url: "https://www.kreis-beispiel.example/termine",
		municipality: "Erlenhagen",
		locale: "de",
		kind: "municipal_council",
	});
	assert.notEqual(countyOnMuni, "Gemeinde Erlenhagen", `Unknown county URL wrongly attributed to: ${countyOnMuni}`);

	const unknownOnFedDe = resolveSourcePublisher({
		url: "https://www.unbekannt-beispiel.example/wahl",
		municipality: "Erlenhagen",
		locale: "de",
		kind: "federal",
	});
	assert.notEqual(unknownOnFedDe, "Bundeswahlleitung", `Unknown URL wrongly guessed as: ${unknownOnFedDe}`);

	const unknownOnStateEn = resolveSourcePublisher({
		url: "https://www.unbekannt-beispiel.example/state",
		municipality: "Erlenhagen",
		locale: "en",
		kind: "state",
	});
	assert.notEqual(unknownOnStateEn, "State Returning Officer", `Unknown URL wrongly guessed as: ${unknownOnStateEn}`);

	// Earlier council source on an unrecorded external domain must not be attributed to the municipality.
	const catalogue = await readApiJson(`../${ARS}.json`);
	const council = structuredClone(await readApiJson("council.json"));
	council.earlier = [
		{
			...council.earlier[0],
			source_url: "https://www.kreis-beispiel.example/wahl/2018.htm",
		},
	];
	const vm = buildCouncilViewModel(council, catalogue, "de");
	assert.ok(
		vm.sourcePublishers.length >= 2,
		`External earlier council source should not collapse into municipality publisher: ${JSON.stringify(vm.sourcePublishers)}`,
	);
});

test("L4: fewElectionReasons carry model-derived findingKey and views never construct few_reason loop-index keys", async () => {
	const catalogue = await readApiJson(`../${ARS}.json`);
	const eu = structuredClone(await readApiJson("history/european.json"));
	eu.turnout.points[0].break_reason = {
		de: "Abweichende Wahlbezirke im ersten Jahr.",
		en: "Different polling districts in the first year.",
	};
	const model = buildHistoryTrendModel({ history: eu, activeContest: "single", catalogue, locale: "de" });
	assert.equal(model.isFewElections, true);
	assert.ok(model.fewElectionReasons.length >= 1, "Expected at least one fewElectionReason");
	for (const item of model.fewElectionReasons) {
		assert.ok(
			typeof item.findingKey === "string" && item.findingKey.startsWith("finding:"),
			`TrendFewElectionReason must carry model-derived findingKey, got: ${JSON.stringify(item)}`,
		);
		assert.doesNotMatch(
			item.findingKey,
			/:few_reason:\d+$/,
			`findingKey must not end with list index: ${item.findingKey}`,
		);
	}

	for (const rel of [
		"src/views/PlaceView.astro",
		"src/views/HistoryView.astro",
		"src/components/home/HomeTrendCard.astro",
	]) {
		const src = await readFile(path.join(pkgRoot, rel), "utf8");
		assert.doesNotMatch(src, /few_reason:\$\{idx\}/, `${rel}: must use model-derived item.findingKey, not loop index`);
	}
});
