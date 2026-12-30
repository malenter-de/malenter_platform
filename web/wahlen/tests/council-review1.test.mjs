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
	const strip2008 = vm.earlierStrips.find((s) => s.year === "2008");
	assert.ok(strip2008);
	const vmFwm = strip2008.groups.find((g) => g.name === "FWM");
	const vmUmb = strip2008.groups.find((g) => g.name === "UMB");
	assert.ok(vmFwm && vmUmb);
	assert.notEqual(vmFwm.shape, vmUmb.shape, "Two neutral groups in 2008 strip carry distinct shapes");
});

test("M1 & L2: combined Wählergruppen row is never claimed lost, while a vanished named unkeyed group is listed", async () => {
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
					{ name: "SPD", party_key: "spd", seats: 6, direct_seats: null },
					{ name: "Wählergruppen", party_key: null, seats: 2, direct_seats: null },
					{ name: "Wählergruppe Nord", party_key: null, seats: 2, direct_seats: null },
					{ name: "FDP", party_key: "fdp", seats: 2, direct_seats: null },
				],
			},
		},
	];

	for (const locale of ["de", "en"]) {
		const vm = buildCouncilViewModel(mutated, catalogue, locale);
		assert.equal(
			vm.lostAllSeats.some((r) => r.name === "Wählergruppen"),
			false,
			`${locale}: combined 'Wählergruppen' row must never be claimed as lost`,
		);
		assert.equal(
			vm.lostAllSeats.some((r) => r.name === "Wählergruppe Nord"),
			true,
			`${locale}: vanished named unkeyed group must still appear in lostAllSeats`,
		);
		const strip2003 = vm.earlierStrips.find((s) => s.year === "2003");
		assert.ok(strip2003?.groups.some((g) => g.name === "Wählergruppen" && g.seats === 2));
	}
});

test("Review 2 L6: groups without a party_key are NEVER matched across councils by name", async () => {
	const { catalogue, council } = await loadFixture();
	const mutated = structuredClone(council);
	mutated.seats.groups.push({ name: "Wählergruppen", party_key: null, seats: 3, direct_seats: null });
	mutated.earlier[0].seats.groups.push({ name: "Wählergruppen", party_key: null, seats: 2, direct_seats: null });

	const vm = buildCouncilViewModel(mutated, catalogue, "de");
	const currentRow = vm.seatRows.find((r) => r.name === "Wählergruppen");
	assert.ok(currentRow);
	assert.equal(currentRow.seats, 3);
	assert.equal(currentRow.changeText, null, "Unmapped group without API seat_change must not fabricate a change");
	assert.equal(
		vm.lostAllSeats.some((r) => r.name === "Wählergruppen"),
		false,
		"Unmapped earlier group must never be marked as lost all seats",
	);
});
