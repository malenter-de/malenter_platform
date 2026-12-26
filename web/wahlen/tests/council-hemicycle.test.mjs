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
import { buildCouncilViewModel, memberSinceLinkLabel } from "../src/lib/council-models.ts";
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

	// Majority marker respects the exact number supplied by the API (not hardcoded to 50%)
	// and places strictly `majority - 1` seats to its left (higher angle) and the rest to its right.
	const assertMajoritySplit = (seatsPayload, label) => {
		const res = computeHemicycleLayout(seatsPayload);
		assert.equal(res.majorityMarker.majority, seatsPayload.majority, `${label}: majority number`);
		const left = res.seats.filter((s) => s.angle > res.majorityMarker.angle + 1e-9).length;
		const right = res.seats.filter((s) => s.angle < res.majorityMarker.angle - 1e-9).length;
		assert.equal(
			left,
			seatsPayload.majority - 1,
			`${label}: expected ${seatsPayload.majority - 1} seats strictly left of majority line, got ${left}`,
		);
		assert.equal(
			right,
			seatsPayload.total - (seatsPayload.majority - 1),
			`${label}: expected ${seatsPayload.total - (seatsPayload.majority - 1)} seats strictly right of majority line, got ${right}`,
		);
	};

	assertMajoritySplit(council.seats, "fixture (19, majority 10)");
	assertMajoritySplit({ ...council.seats, majority: 15 }, "fixture custom (19, majority 15)");
	assertMajoritySplit(makeSeatsPayload([11, 6, 3, 3, 2]), "odd 25 (majority 13)");
	assertMajoritySplit({ ...makeSeatsPayload([11, 6, 3, 3, 2]), majority: 15 }, "custom 25 (majority 15)");
	assertMajoritySplit(makeSeatsPayload([10, 6, 4, 4]), "even 24 (majority 13)");
	assertMajoritySplit(makeSeatsPayload([8, 6, 4, 2]), "even 20 (majority 11)");

	const custom = computeHemicycleLayout({
		...council.seats,
		majority: 15,
	});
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

	// Every group arc must have a strictly positive span, and adjacent arcs must never overlap.
	for (const grp of layout.groups) {
		assert.ok(
			grp.startAngle > grp.endAngle + 1e-6,
			`${label}: group ${grp.groupName} has non-positive arc span (${grp.startAngle}..${grp.endAngle})`,
		);
	}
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

	// Outermost seat at left edge belongs to first group; at right edge to last group.
	const outerRingSeats = layout.seats.filter((s) => Math.abs(s.radius - maxRadius) <= EPS);
	const leftOuter = outerRingSeats.reduce((best, s) => (s.angle > best.angle ? s : best));
	const rightOuter = outerRingSeats.reduce((best, s) => (s.angle < best.angle ? s : best));
	assert.equal(leftOuter.groupIndex, 0, `${label}: leftmost outer-ring seat must belong to first group`);
	assert.equal(
		rightOuter.groupIndex,
		layout.groups.length - 1,
		`${label}: rightmost outer-ring seat must belong to last group`,
	);

	// For every group, at least one seat sits below its arc, every seat below its arc
	// belongs to that group (no foreign seats), and the outermost seat below it belongs to it.
	for (const grp of layout.groups) {
		const belowArc = layout.seats.filter((s) => s.angle <= grp.startAngle + EPS && s.angle >= grp.endAngle - EPS);
		assert.ok(belowArc.length > 0, `${label}: group ${grp.groupName} has no seat below its arc`);
		for (const seat of belowArc) {
			assert.equal(
				seat.groupIndex,
				grp.groupIndex,
				`${label}: seat under ${grp.groupName}'s arc belongs to foreign group ${seat.groupIndex}`,
			);
		}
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
	}
}

test("hemicycle keeps groups contiguous and arcs matched for real, small middle groups, 5-group splits of 25, and 2/3-group splits", () => {
	// 1. Real council composition (11, 6, 3, 3, 2) and its mirror (2, 3, 3, 6, 11).
	const realLayout = computeHemicycleLayout(makeSeatsPayload([11, 6, 3, 3, 2]));
	assertHemicycleContiguousAndOuterMatched(realLayout, "real (11,6,3,3,2)");

	assertHemicycleContiguousAndOuterMatched(
		computeHemicycleLayout(makeSeatsPayload([2, 3, 3, 6, 11])),
		"mirror (2,3,3,6,11)",
	);

	// 2. Small groups at either foot, in the middle, and in the fixture composition.
	assertHemicycleContiguousAndOuterMatched(computeHemicycleLayout(makeSeatsPayload([1, 10, 6, 6, 2])), "1-seat first");
	assertHemicycleContiguousAndOuterMatched(computeHemicycleLayout(makeSeatsPayload([11, 6, 3, 4, 1])), "1-seat last");
	assertHemicycleContiguousAndOuterMatched(
		computeHemicycleLayout(makeSeatsPayload([8, 7, 7, 2, 1])),
		"small middle/end (8,7,7,2,1)",
	);
	assertHemicycleContiguousAndOuterMatched(
		computeHemicycleLayout(makeSeatsPayload([10, 1, 14])),
		"1-seat middle (10,1,14)",
	);
	assertHemicycleContiguousAndOuterMatched(
		computeHemicycleLayout(makeSeatsPayload([6, 5, 3, 2, 2, 1])),
		"fixture (6,5,3,2,2,1)",
	);

	// 3. Every ordered 5-group composition of a 25-seat council (all 192 non-increasing partitions & permutations checked via ordered splits with each >= 1, up to 5-part partitions of 25).
	for (let a = 1; a <= 21; a++) {
		for (let b = 1; b <= 25 - a - 3; b++) {
			for (let c = 1; c <= 25 - a - b - 2; c++) {
				for (let d = 1; d <= 25 - a - b - c - 1; d++) {
					const e = 25 - a - b - c - d;
					if (a >= b && b >= c && c >= d && d >= e) {
						const layout = computeHemicycleLayout(makeSeatsPayload([a, b, c, d, e]));
						assertHemicycleContiguousAndOuterMatched(layout, `5-group (${a},${b},${c},${d},${e})`);
					}
				}
			}
		}
	}

	// 4. Every pair of neighbours (k, total - k) for totals from 5 to 60 (1,764 pairs).
	for (let total = 5; total <= 60; total++) {
		for (let k = 1; k < total; k++) {
			const layout = computeHemicycleLayout(makeSeatsPayload([k, total - k]));
			assertHemicycleContiguousAndOuterMatched(layout, `pair (${k}, ${total - k}) of ${total}`);
		}
	}

	// 5. Every three-group split (a, b, c) across representative row-count tiers (totals 6, 10, 15, 19, 24, 25, 35, 45, 55, 60).
	for (const total of [6, 10, 15, 19, 24, 25, 35, 45, 55, 60]) {
		for (let a = 1; a <= total - 2; a++) {
			for (let b = 1; b <= total - a - 1; b++) {
				const c = total - a - b;
				const layout = computeHemicycleLayout(makeSeatsPayload([a, b, c]));
				assertHemicycleContiguousAndOuterMatched(layout, `triple (${a},${b},${c}) of ${total}`);
			}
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

	// Fixed has fixedIsoDate; non-fixed entries keep fixedIsoDate null and rely on `when` without a duplicate span line.
	assert.equal(vmDe.entries[0].fixedIsoDate, "2027-04-18");
	assert.equal("spanText" in vmDe.entries[0], false);

	assert.equal(vmDe.entries[1].fixedIsoDate, null);
	assert.equal("spanText" in vmDe.entries[1], false);
	assert.match(vmDe.entries[1].when, /November 2027 und April 2028/);
	assert.match(vmDe.entries[1].certaintyLabel, /nicht amtlich/i);
	assert.match(vmEn.entries[1].certaintyLabel, /not official/i);

	assert.equal(vmDe.entries[2].fixedIsoDate, null);
	assert.equal("spanText" in vmDe.entries[2], false);

	assert.equal(vmDe.entries[3].fixedIsoDate, null);
	assert.equal("spanText" in vmDe.entries[3], false);
	assert.match(vmDe.entries[3].when, /Ende Januar und Ende März 2029/);
});

test("getOptionalCouncil and getOptionalComingElections return null when absent and fail loudly on invalid, wrong ARS, or wrong release", async () => {
	const tmpDir = await mkdtemp(path.join(os.tmpdir(), "wahlen-optional-client-"));
	const councilFile = path.join(tmpDir, `v1/elections/${FIXTURE_ARS}/council.json`);
	const comingFile = path.join(tmpDir, `v1/elections/${FIXTURE_ARS}/coming.json`);
	const validCouncil = JSON.parse(
		await readFile(path.join(fixtureApi, `v1/elections/${FIXTURE_ARS}/council.json`), "utf8"),
	);
	const validComing = JSON.parse(
		await readFile(path.join(fixtureApi, `v1/elections/${FIXTURE_ARS}/coming.json`), "utf8"),
	);
	try {
		await cp(fixtureApi, tmpDir, { recursive: true });
		await rm(councilFile);
		await rm(comingFile);

		await withEnv({ WAHLEN_API_DIR: tmpDir, WAHLEN_ARS: undefined }, async () => {
			assert.equal(await getOptionalCouncil(FIXTURE_ARS, "2026-03-01.1"), null);
			assert.equal(await getOptionalComingElections(FIXTURE_ARS, "2026-03-01.1"), null);
		});

		// Corrupt / schema-invalid JSON fails loudly for both loaders.
		await writeFile(councilFile, '{"bad":true}', "utf8");
		await writeFile(comingFile, "{not-json", "utf8");
		await withEnv({ WAHLEN_API_DIR: tmpDir, WAHLEN_ARS: undefined }, async () => {
			await assert.rejects(
				() => getOptionalCouncil(FIXTURE_ARS, "2026-03-01.1"),
				(err) => err instanceof Error && err.message.includes("council.json"),
			);
			await assert.rejects(
				() => getOptionalComingElections(FIXTURE_ARS, "2026-03-01.1"),
				(err) => err instanceof Error && err.message.includes("coming.json"),
			);
		});

		// Mismatched area.ars fails loudly for both loaders.
		await writeFile(
			councilFile,
			JSON.stringify({ ...validCouncil, area: { ars: "999999999999", name: "Other" } }),
			"utf8",
		);
		await writeFile(
			comingFile,
			JSON.stringify({ ...validComing, area: { ars: "999999999999", name: "Other" } }),
			"utf8",
		);
		await withEnv({ WAHLEN_API_DIR: tmpDir, WAHLEN_ARS: undefined }, async () => {
			await assert.rejects(() => getOptionalCouncil(FIXTURE_ARS, "2026-03-01.1"), /area\.ars|ARS/i);
			await assert.rejects(() => getOptionalComingElections(FIXTURE_ARS, "2026-03-01.1"), /area\.ars|ARS/i);
		});

		// Mismatched release.label fails loudly for both loaders.
		await writeFile(
			councilFile,
			JSON.stringify({ ...validCouncil, release: { ...validCouncil.release, label: "2099-01-01.1" } }),
			"utf8",
		);
		await writeFile(
			comingFile,
			JSON.stringify({ ...validComing, release: { ...validComing.release, label: "2099-01-01.1" } }),
			"utf8",
		);
		await withEnv({ WAHLEN_API_DIR: tmpDir, WAHLEN_ARS: undefined }, async () => {
			await assert.rejects(() => getOptionalCouncil(FIXTURE_ARS, "2026-03-01.1"), /release/i);
			await assert.rejects(() => getOptionalComingElections(FIXTURE_ARS, "2026-03-01.1"), /release/i);
		});
	} finally {
		await rm(tmpDir, { recursive: true, force: true });
	}
});

test("formatSourceLinkLabel and memberSinceLinkLabel label web.archive.org as archived official page in DE and EN", () => {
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

	// Member `since_url` hosted on web.archive.org must announce archived official page, not official notice on archive.
	assert.equal(
		memberSinceLinkLabel("Katrin Albrecht", "14. Mai 2023", archivedUrl, "de"),
		"14. Mai 2023 – Archivierte amtliche Seite (web.archive.org) (Katrin Albrecht)",
	);
	assert.equal(
		memberSinceLinkLabel("Katrin Albrecht", "14 May 2023", archivedUrl, "en"),
		"14 May 2023 – Archived official page (web.archive.org) (Katrin Albrecht)",
	);
	assert.equal(
		memberSinceLinkLabel("Katrin Albrecht", "14. Mai 2023", "erlenhagen.example", "de"),
		"14. Mai 2023 – amtliche Bekanntmachung für Katrin Albrecht auf erlenhagen.example öffnen",
	);
});
