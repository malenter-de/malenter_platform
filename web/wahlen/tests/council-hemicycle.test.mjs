// Unit tests for hemicycle geometry, council view models, coming-elections view
// models, and optional council/coming API loaders.

import assert from "node:assert/strict";
import { cp, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { getOptionalComingElections, getOptionalCouncil } from "../src/lib/api/client.ts";
import { buildComingViewModel } from "../src/lib/coming-models.ts";
import { buildCouncilViewModel } from "../src/lib/council-models.ts";
import { computeHemicycleLayout, groupShapeAt } from "../src/lib/hemicycle-geometry.ts";
import { formatSourceLinkLabel, isArchiveHost } from "../src/lib/source-links.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApi = path.join(pkgRoot, "tests/fixture/api");
const FIXTURE_ARS = "039990001001";

async function withEnv(overrides, fn) {
	const prev = {};
	for (const [k, v] of Object.entries(overrides)) {
		prev[k] = process.env[k];
		if (v === undefined) delete process.env[k];
		else process.env[k] = v;
	}
	try {
		return await fn();
	} finally {
		for (const [k, v] of Object.entries(prev)) {
			if (v === undefined) delete process.env[k];
			else process.env[k] = v;
		}
	}
}

test("computeHemicycleLayout places one non-overlapping mark per seat, distinct group shapes, and majority from API", async () => {
	const council = JSON.parse(await readFile(path.join(fixtureApi, `v1/elections/${FIXTURE_ARS}/council.json`), "utf8"));
	const layout = computeHemicycleLayout(council.seats);

	assert.equal(layout.total, 19);
	assert.equal(layout.majority, 10);
	assert.equal(layout.seats.length, 19);
	assert.equal(layout.groups.length, 6);

	// Distinct shapes for all 6 groups so neutral local groups are told apart without colour.
	const shapes = layout.groups.map((g) => g.shape);
	assert.equal(new Set(shapes).size, 6, `Expected 6 distinct shapes, got ${JSON.stringify(shapes)}`);

	// No two seat marks may overlap.
	for (let i = 0; i < layout.seats.length; i++) {
		for (let j = i + 1; j < layout.seats.length; j++) {
			const a = layout.seats[i];
			const b = layout.seats[j];
			const dist = Math.hypot(a.x - b.x, a.y - b.y);
			assert.ok(
				dist > layout.markRadius * 2,
				`Seats ${i} and ${j} overlap (dist=${dist}, 2r=${layout.markRadius * 2})`,
			);
		}
	}

	// Labels on each side must not overlap vertically.
	for (const anchor of ["end", "start"]) {
		const side = layout.groups.filter((g) => g.labelAnchor === anchor).sort((a, b) => a.labelY - b.labelY);
		for (let i = 1; i < side.length; i++) {
			assert.ok(side[i].labelY - side[i - 1].labelY >= 18, `Labels collide on ${anchor} side`);
		}
	}

	// Majority marker respects the exact number supplied by the API (not hardcoded to 50%).
	const custom = computeHemicycleLayout({
		...council.seats,
		majority: 15,
	});
	assert.equal(custom.majorityMarker.majority, 15);
	assert.notEqual(
		custom.majorityMarker.angle,
		layout.majorityMarker.angle,
		"Majority marker angle must move when seats.majority changes",
	);
});

function makeSeatsPayload(groupSizes) {
	const total = groupSizes.reduce((acc, n) => acc + n, 0);
	return {
		total,
		majority: Math.floor(total / 2) + 1,
		groups: groupSizes.map((seats, idx) => ({
			name: `G${idx + 1}`,
			party_key: null,
			seats,
			direct_seats: null,
		})),
	};
}

function assertHemicycleContiguousAndOuterMatched(layout, label) {
	const EPS = 1e-9;
	const maxRadius = Math.max(...layout.seats.map((s) => s.radius));

	// Adjacent arcs must be strictly descending and never overlap.
	for (let i = 1; i < layout.groups.length; i++) {
		assert.ok(
			layout.groups[i - 1].endAngle >= layout.groups[i].startAngle - EPS,
			`${label}: arcs overlap between group ${i - 1} and ${i}`,
		);
	}

	// Neighbouring groups must not split across angle order: every seat of group i
	// has angle >= every seat of group i+1.
	for (let i = 1; i < layout.groups.length; i++) {
		const prevSeats = layout.seats.filter((s) => s.groupIndex === i - 1);
		const currSeats = layout.seats.filter((s) => s.groupIndex === i);
		const prevMin = Math.min(...prevSeats.map((s) => s.angle));
		const currMax = Math.max(...currSeats.map((s) => s.angle));
		assert.ok(
			prevMin >= currMax - EPS,
			`${label}: group ${i - 1} (min=${prevMin}) splits past group ${i} (max=${currMax})`,
		);
	}

	// Outermost seat at left foot belongs to first group; at right foot to last group.
	const leftFootOuter = layout.seats
		.filter((s) => Math.abs(s.angle - Math.PI) < EPS)
		.sort((a, b) => b.radius - a.radius)[0];
	if (leftFootOuter) {
		assert.equal(leftFootOuter.groupIndex, 0, `${label}: outermost seat at left foot must belong to first group`);
	}
	const rightFootOuter = layout.seats.filter((s) => Math.abs(s.angle) < EPS).sort((a, b) => b.radius - a.radius)[0];
	if (rightFootOuter) {
		assert.equal(
			rightFootOuter.groupIndex,
			layout.groups.length - 1,
			`${label}: outermost seat at right foot must belong to last group`,
		);
	}

	// For every group, the outermost seat below its arc belongs to that group, and
	// no outer-ring seat below its arc belongs to another group.
	for (const grp of layout.groups) {
		const belowArc = layout.seats.filter((s) => s.angle <= grp.startAngle + EPS && s.angle >= grp.endAngle - EPS);
		assert.ok(belowArc.length > 0, `${label}: group ${grp.groupName} has no seat below its arc`);
		const outermostBelow = belowArc.reduce((best, s) =>
			s.radius > best.radius + EPS ||
			(Math.abs(s.radius - best.radius) <= EPS &&
				Math.abs(s.angle - grp.midAngle) < Math.abs(best.angle - grp.midAngle))
				? s
				: best,
		);
		assert.equal(
			outermostBelow.groupIndex,
			grp.groupIndex,
			`${label}: outermost seat below ${grp.groupName}'s arc belongs to group ${outermostBelow.groupIndex}`,
		);

		const outerRingBelow = belowArc.filter((s) => Math.abs(s.radius - maxRadius) <= EPS);
		for (const seat of outerRingBelow) {
			assert.equal(
				seat.groupIndex,
				grp.groupIndex,
				`${label}: outer-ring seat under ${grp.groupName}'s arc belongs to group ${seat.groupIndex}`,
			);
		}
	}
}

test("hemicycle keeps groups contiguous and outer-ring seats under their own arcs for (11,6,3,3,2), 1-seat groups, and all 5..60 neighbour pairs", () => {
	// 1. Real council composition (11, 6, 3, 3, 2) and its mirror (2, 3, 3, 6, 11).
	const realLayout = computeHemicycleLayout(makeSeatsPayload([11, 6, 3, 3, 2]));
	assertHemicycleContiguousAndOuterMatched(realLayout, "real (11,6,3,3,2)");
	const rightFootSeats = realLayout.seats.filter((s) => Math.abs(s.angle) < 1e-9).sort((a, b) => b.radius - a.radius);
	assert.equal(rightFootSeats[0].groupIndex, 4, "outermost seat at right foot must belong to 5th group (2 seats)");
	assert.equal(rightFootSeats[1].groupIndex, 4, "middle seat at right foot must belong to 5th group (2 seats)");
	assert.equal(rightFootSeats[2].groupIndex, 3, "inner seat at right foot belongs to 4th group");

	assertHemicycleContiguousAndOuterMatched(
		computeHemicycleLayout(makeSeatsPayload([2, 3, 3, 6, 11])),
		"mirror (2,3,3,6,11)",
	);

	// 2. Groups of one seat at either foot and in the fixture composition.
	assertHemicycleContiguousAndOuterMatched(computeHemicycleLayout(makeSeatsPayload([1, 10, 6, 6, 2])), "1-seat first");
	assertHemicycleContiguousAndOuterMatched(computeHemicycleLayout(makeSeatsPayload([11, 6, 3, 4, 1])), "1-seat last");
	assertHemicycleContiguousAndOuterMatched(
		computeHemicycleLayout(makeSeatsPayload([6, 5, 3, 2, 2, 1])),
		"fixture (6,5,3,2,2,1)",
	);

	// 3. Every pair of neighbours (k, total - k) for totals from 5 to 60.
	for (let total = 5; total <= 60; total++) {
		for (let k = 1; k < total; k++) {
			const layout = computeHemicycleLayout(makeSeatsPayload([k, total - k]));
			assertHemicycleContiguousAndOuterMatched(layout, `pair (${k}, ${total - k}) of ${total}`);
		}
	}
});

test("buildCouncilViewModel keeps null since/profile/direct_seats truthful and maps local groups to neutral with distinct shapes", async () => {
	const catalogue = JSON.parse(await readFile(path.join(fixtureApi, `v1/elections/${FIXTURE_ARS}.json`), "utf8"));
	const council = JSON.parse(await readFile(path.join(fixtureApi, `v1/elections/${FIXTURE_ARS}/council.json`), "utf8"));

	const vmDe = buildCouncilViewModel(council, catalogue, "de");
	const vmEn = buildCouncilViewModel(council, catalogue, "en");

	assert.equal(vmDe.seatsTotal, 19);
	assert.equal(vmDe.seatsMajority, 10);
	assert.equal(vmDe.hasDirectSeats, true);
	assert.equal(vmDe.electionHref, "/wahl/gemeindewahl-2023/");
	assert.equal(vmEn.electionHref, "/en/election/gemeindewahl-2023/");

	// Local group without party_key and local voter_group both use party-neutral, but carry distinct shapes.
	const bfRow = vmDe.seatRows.find((r) => r.name === "Bürgerforum Erlenhagen");
	const ubeRow = vmDe.seatRows.find((r) => r.name === "UBE");
	assert.ok(bfRow && ubeRow);
	assert.equal(bfRow.colourClass, "party-neutral");
	assert.equal(ubeRow.colourClass, "party-neutral");
	assert.notEqual(bfRow.shape, ubeRow.shape);
	assert.equal(bfRow.shape, groupShapeAt(2));
	assert.equal(ubeRow.shape, groupShapeAt(3));

	// Member without `since` stays null (never substituted with election date).
	const noSince = vmDe.members.find((m) => m.name === "Svenja Brandt");
	assert.ok(noSince);
	assert.equal(noSince.sinceIso, null);
	assert.equal(noSince.sinceFormatted, null);
	assert.equal(noSince.sinceUrl, null);

	// Member without `profile_url` stays null.
	const noProfile = vmDe.members.find((m) => m.name === "Dirk Engel");
	assert.ok(noProfile);
	assert.equal(noProfile.profileUrl, null);

	// Note-only change keeps date/sourceUrl null and carries localised note.
	const noteOnly = vmDe.changes.find((c) => c.sourceUrl === null);
	assert.ok(noteOnly);
	assert.equal(noteOnly.dateIso, null);
	assert.match(noteOnly.note ?? "", /Bekanntmachung/);

	// Four elsewhere levels in API order.
	assert.deepEqual(
		vmEn.elsewhere.map((e) => e.level),
		["district", "state", "federal", "european"],
	);
});

test("buildComingViewModel preserves order, explains all four certainty kinds, and never renders a span as a single day", async () => {
	const coming = JSON.parse(await readFile(path.join(fixtureApi, `v1/elections/${FIXTURE_ARS}/coming.json`), "utf8"));
	const vmDe = buildComingViewModel(coming, "de", "https://wahlen.erlenhagen.example");
	const vmEn = buildComingViewModel(coming, "en", "https://wahlen.erlenhagen.example");

	assert.equal(vmDe.entries.length, 4);
	assert.equal(vmDe.fixedCount, 1);
	assert.equal(vmDe.icsHref, "/termine/wahlen.ics");
	assert.equal(vmDe.icsSubscribeUrl, "https://wahlen.erlenhagen.example/termine/wahlen.ics");
	assert.equal(vmEn.icsHref, "/en/dates/elections.ics");
	assert.equal(vmEn.icsSubscribeUrl, "https://wahlen.erlenhagen.example/en/dates/elections.ics");

	assert.deepEqual(
		vmDe.entries.map((e) => e.certainty),
		["fixed", "calculated", "announced", "window"],
	);

	// Fixed has fixedIsoDate and no spanText; window & calculated have spanText and no fixedIsoDate; announced has neither.
	assert.equal(vmDe.entries[0].fixedIsoDate, "2027-04-18");
	assert.equal(vmDe.entries[0].spanText, null);

	assert.equal(vmDe.entries[1].fixedIsoDate, null);
	assert.match(vmDe.entries[1].spanText ?? "", /1\. November 2027 bis 30\. April 2028/);
	assert.match(vmDe.entries[1].certaintyLabel, /nicht amtlich/i);
	assert.match(vmEn.entries[1].certaintyLabel, /not official/i);

	assert.equal(vmDe.entries[2].fixedIsoDate, null);
	assert.equal(vmDe.entries[2].spanText, null);

	assert.equal(vmDe.entries[3].fixedIsoDate, null);
	assert.match(vmDe.entries[3].spanText ?? "", /26\. Januar 2029 bis 25\. März 2029/);
});

test("getOptionalCouncil and getOptionalComingElections return null when absent and fail loudly when invalid", async () => {
	const tmpDir = await mkdtemp(path.join(os.tmpdir(), "wahlen-optional-client-"));
	try {
		await cp(fixtureApi, tmpDir, { recursive: true });
		await rm(path.join(tmpDir, `v1/elections/${FIXTURE_ARS}/council.json`));
		await rm(path.join(tmpDir, `v1/elections/${FIXTURE_ARS}/coming.json`));

		await withEnv({ WAHLEN_API_DIR: tmpDir, WAHLEN_ARS: undefined }, async () => {
			assert.equal(await getOptionalCouncil(FIXTURE_ARS, "2026-03-01.1"), null);
			assert.equal(await getOptionalComingElections(FIXTURE_ARS, "2026-03-01.1"), null);
		});

		await writeFile(path.join(tmpDir, `v1/elections/${FIXTURE_ARS}/council.json`), '{"bad":true}', "utf8");
		await withEnv({ WAHLEN_API_DIR: tmpDir, WAHLEN_ARS: undefined }, async () => {
			await assert.rejects(
				() => getOptionalCouncil(FIXTURE_ARS, "2026-03-01.1"),
				(err) => err instanceof Error && err.message.includes("council.json"),
			);
		});
	} finally {
		await rm(tmpDir, { recursive: true, force: true });
	}
});

test("formatSourceLinkLabel labels web.archive.org as archived official page in DE and EN", () => {
	const archivedUrl = "https://web.archive.org/web/20191122003241/https://erlenhagen.example/docs/gw2013.pdf";
	const officialUrl = "https://erlenhagen.example/wahlen/gw-2018.pdf";

	assert.equal(isArchiveHost(archivedUrl), true);
	assert.equal(isArchiveHost("web.archive.org"), true);
	assert.equal(isArchiveHost(officialUrl), false);

	assert.equal(
		formatSourceLinkLabel(archivedUrl, "de", "Amtliche Quelle 2013 auf web.archive.org öffnen"),
		"Archivierte amtliche Seite (web.archive.org)",
	);
	assert.equal(
		formatSourceLinkLabel(archivedUrl, "en", "Open official source 2013 on web.archive.org"),
		"Archived official page (web.archive.org)",
	);
	assert.equal(
		formatSourceLinkLabel(officialUrl, "de", "Amtliche Quelle 2018 auf erlenhagen.example öffnen"),
		"Amtliche Quelle 2018 auf erlenhagen.example öffnen",
	);
});
