// Regression tests reproducing Review 1 M4 (small neutral seat segments) and
// L1 (council comparison table combined/unmapped groups).

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { buildCouncilViewModel } from "../src/lib/council-models.ts";
import { computeSeatStripLayouts } from "../src/lib/hemicycle-geometry.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApi = path.join(pkgRoot, "tests/fixture/api/v1/elections/039990001001");

async function loadFixture() {
	const catalogue = JSON.parse(await readFile(path.join(fixtureApi, "../039990001001.json"), "utf8"));
	const council = JSON.parse(await readFile(path.join(fixtureApi, "council.json"), "utf8"));
	return { catalogue, council };
}

test("M4: small neutral seat segments (e.g. 2/27 and 1/27) always get showIcon = true", async () => {
	const layouts = computeSeatStripLayouts([
		{
			id: "muni-2008",
			total: 27,
			majority: 14,
			segments: [
				{ key: "cdu", seats: 12, isNeutral: false },
				{ key: "spd", seats: 7, isNeutral: false },
				{ key: "fdp", seats: 3, isNeutral: false },
				{ key: "fwm", seats: 2, isNeutral: true },
				{ key: "gruene", seats: 2, isNeutral: false },
				{ key: "umb", seats: 1, isNeutral: true },
			],
		},
	]);
	const segs = layouts[0].segments;
	const fwm = segs.find((s) => s.key === "fwm");
	const umb = segs.find((s) => s.key === "umb");
	assert.ok(fwm && umb);
	assert.equal(fwm.showIcon, true, "2/27 neutral segment must show its marker icon");
	assert.equal(umb.showIcon, true, "1/27 neutral segment must show its marker icon");

	// Also verify buildCouncilViewModel wires isNeutral into strip layouts.
	const { catalogue, council } = await loadFixture();
	const mutated = structuredClone(council);
	mutated.earlier.push({
		election: "gemeindewahl-2008",
		date: "2008-05-25",
		source_url: null,
		seats: {
			total: 27,
			majority: 14,
			groups: [
				{ name: "CDU", party_key: "cdu", seats: 12, direct_seats: null },
				{ name: "SPD", party_key: "spd", seats: 7, direct_seats: null },
				{ name: "FDP", party_key: "fdp", seats: 3, direct_seats: null },
				{ name: "FWM", party_key: "fwm", seats: 2, direct_seats: null },
				{ name: "GRÜNE", party_key: "gruene", seats: 2, direct_seats: null },
				{ name: "UMB", party_key: "umb", seats: 1, direct_seats: null },
			],
		},
	});
	const vm = buildCouncilViewModel(mutated, catalogue, "de");
	const strip2008 = vm.strips.find((s) => s.year === "2008");
	assert.ok(strip2008);
	for (const grp of strip2008.groups.filter((g) => g.isNeutral)) {
		assert.equal(grp.showIcon, true, `Council 2008 neutral group ${grp.name} must show its marker icon`);
	}
});

test("L1: combined earlier group (party_key: null) is shown as not stated ('–'), never 'kein Sitz' / 'no seat'", async () => {
	const { catalogue, council } = await loadFixture();
	const mutated = structuredClone(council);
	mutated.earlier = [
		{
			election: "gemeindewahl-2003",
			date: "2003-03-02",
			source_url: null,
			seats: {
				total: 25,
				majority: 13,
				groups: [
					{ name: "CDU", party_key: "cdu", seats: 13, direct_seats: null },
					{ name: "SPD", party_key: "spd", seats: 8, direct_seats: null },
					{ name: "Wählergruppen", party_key: null, seats: 2, direct_seats: null },
					{ name: "FDP", party_key: "fdp", seats: 2, direct_seats: null },
				],
			},
		},
	];

	for (const [locale, forbidden] of [
		["de", "kein Sitz"],
		["en", "no seat"],
	]) {
		const vm = buildCouncilViewModel(mutated, catalogue, locale);
		const row = vm.compareTable.rows.find((r) => r.name === "Wählergruppen");
		assert.ok(row, `${locale}: missing Wählergruppen row`);
		assert.notEqual(row.currentLabel, forbidden, `${locale}: combined earlier group must not claim '${forbidden}'`);
		assert.equal(row.currentSeats, null, `${locale}: combined earlier group must have null currentSeats`);
		assert.equal(row.currentIsNotStated, true, `${locale}: combined earlier group must set currentIsNotStated`);
	}
});

test("L1: unmapped group (party_key: null) with the same name in both councils is listed once, not twice", async () => {
	const { catalogue, council } = await loadFixture();
	const mutated = structuredClone(council);
	const sameGroup = { name: "Ortsliste", party_key: null, seats: 1, direct_seats: null };
	mutated.seats.groups.push({ ...sameGroup });
	mutated.earlier[0].seats.groups.push({ ...sameGroup, seats: 2 });

	const vm = buildCouncilViewModel(mutated, catalogue, "de");
	const rows = vm.compareTable.rows.filter((r) => r.name === "Ortsliste");
	assert.equal(rows.length, 1, `Expected 1 row for Ortsliste, got ${rows.length}`);
	assert.equal(rows[0].currentLabel, "1");
	assert.equal(rows[0].previousLabel, "2");
	assert.equal(rows[0].previousIsNotStated, false);
});
