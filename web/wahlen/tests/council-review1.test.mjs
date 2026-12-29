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

test("Decisions #6 / Review 2 L1: computeSeatStripLayouts computes exact seat proportions for responsive container-query marks", async () => {
	const layouts = computeSeatStripLayouts([
		{
			id: "muni-2008",
			total: 27,
			majority: 14,
			segments: [
				{ key: "cdu", seats: 12 },
				{ key: "spd", seats: 7 },
				{ key: "fdp", seats: 3 },
				{ key: "fwm", seats: 2 },
				{ key: "gruene", seats: 2 },
				{ key: "umb", seats: 1 },
			],
		},
	]);
	const segs = layouts[0].segments;
	assert.deepEqual(
		segs.map((s) => s.seats),
		[12, 7, 3, 2, 2, 1],
	);
	assert.equal(segs[0].widthPct, 44.44);
	assert.equal(segs[5].widthPct, 3.7);

	// Also verify buildCouncilViewModel assigns distinct shapes to the two neutral groups in the 2008 strip.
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
	const vmFwm = strip2008.groups.find((g) => g.name === "FWM");
	const vmUmb = strip2008.groups.find((g) => g.name === "UMB");
	assert.ok(vmFwm && vmUmb);
	assert.notEqual(vmFwm.shape, vmUmb.shape, "Two neutral groups in 2008 strip carry distinct shapes");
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

test("Review 2 L6: groups without a party_key are NEVER matched across councils by name", async () => {
	const { catalogue, council } = await loadFixture();
	const mutated = structuredClone(council);
	mutated.seats.groups.push({ name: "Wählergruppen", party_key: null, seats: 3, direct_seats: null });
	mutated.earlier[0].seats.groups.push({ name: "Wählergruppen", party_key: null, seats: 2, direct_seats: null });

	const vm = buildCouncilViewModel(mutated, catalogue, "de");
	const rows = vm.compareTable.rows.filter((r) => r.name === "Wählergruppen");
	assert.equal(rows.length, 2, `Unmapped groups in both councils must stay separate, got ${JSON.stringify(rows)}`);
	assert.equal(rows[0].currentLabel, "3");
	assert.equal(rows[0].previousLabel, "–");
	assert.equal(rows[0].previousSeats, null);
	assert.equal(rows[0].previousIsNotStated, true);
	assert.equal(rows[1].currentLabel, "–");
	assert.equal(rows[1].currentSeats, null);
	assert.equal(rows[1].currentIsNotStated, true);
	assert.equal(rows[1].previousLabel, "2");
});
