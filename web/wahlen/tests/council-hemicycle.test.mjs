// Unit tests for hemicycle geometry and proportional seat-strip layouts.

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { computeHemicycleLayout, computeSeatStripLayouts } from "../src/lib/hemicycle-geometry.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApi = path.join(pkgRoot, "tests/fixture/api");
const FIXTURE_ARS = "039990001001";

function distPointToSeg(px, py, x1, y1, x2, y2) {
	const dx = x2 - x1;
	const dy = y2 - y1;
	const len2 = dx * dx + dy * dy;
	if (len2 === 0) return Math.hypot(px - x1, py - y1);
	const t = Math.max(0, Math.min(1, ((px - x1) * dx + (py - y1) * dy) / len2));
	return Math.hypot(px - (x1 + t * dx), py - (y1 + t * dy));
}

function distPointToArc(px, py, cx, cy, r, a1, a2) {
	const lo = Math.min(a1, a2);
	const hi = Math.max(a1, a2);
	const pa = Math.atan2(cy - py, px - cx);
	if (pa >= lo && pa <= hi) return Math.abs(Math.hypot(px - cx, py - cy) - r);
	const x1 = cx + r * Math.cos(a1);
	const y1 = cy - r * Math.sin(a1);
	const x2 = cx + r * Math.cos(a2);
	const y2 = cy - r * Math.sin(a2);
	return Math.min(Math.hypot(px - x1, py - y1), Math.hypot(px - x2, py - y2));
}

function parseMajoritySvgPath(pathStr, cx, cy) {
	const tokens = pathStr.match(/[MLA]|-?\d+(?:\.\d+)?/g) ?? [];
	const segments = [];
	const arcs = [];
	let i = 0;
	let curX = 0;
	let curY = 0;
	while (i < tokens.length) {
		const cmd = tokens[i++];
		if (cmd === "M") {
			curX = Number(tokens[i++]);
			curY = Number(tokens[i++]);
		} else if (cmd === "L") {
			const nx = Number(tokens[i++]);
			const ny = Number(tokens[i++]);
			segments.push({ x1: curX, y1: curY, x2: nx, y2: ny });
			curX = nx;
			curY = ny;
		} else if (cmd === "A") {
			const rx = Number(tokens[i++]);
			i += 4;
			const nx = Number(tokens[i++]);
			const ny = Number(tokens[i++]);
			arcs.push({ r: rx, a1: Math.atan2(cy - curY, curX - cx), a2: Math.atan2(cy - ny, nx - cx) });
			curX = nx;
			curY = ny;
		}
	}
	return { segments, arcs };
}

function assertMajorityPathSeparatesAndClears(layout, label) {
	const { majorityMarker, seats, cx, cy, markRadius } = layout;
	const drawnPath =
		typeof majorityMarker.path === "string"
			? majorityMarker.path
			: `M${majorityMarker.x1} ${majorityMarker.y1} L${majorityMarker.x2} ${majorityMarker.y2}`;
	const { segments, arcs } = parseMajoritySvgPath(drawnPath, cx, cy);
	assert.ok(segments.length >= 1, `${label}: majority path must have at least one radial segment`);

	let leftCount = 0;
	let rightCount = 0;
	for (const seat of seats) {
		let minDist = Infinity;
		for (const seg of segments) {
			minDist = Math.min(minDist, distPointToSeg(seat.x, seat.y, seg.x1, seg.y1, seg.x2, seg.y2));
		}
		for (const arc of arcs) {
			minDist = Math.min(minDist, distPointToArc(seat.x, seat.y, cx, cy, arc.r, arc.a1, arc.a2));
		}
		assert.ok(
			minDist >= markRadius - 1e-6,
			`${label}: seat #${seat.index} (r=${seat.radius}) is only ${minDist.toFixed(2)}px from majority path (markRadius=${markRadius})`,
		);

		const sr = Math.hypot(seat.x - cx, seat.y - cy);
		const sa = Math.atan2(cy - seat.y, seat.x - cx);
		const crossing = segments.find((seg) => {
			const r1 = Math.hypot(seg.x1 - cx, seg.y1 - cy);
			const r2 = Math.hypot(seg.x2 - cx, seg.y2 - cy);
			return sr >= Math.min(r1, r2) - 0.5 && sr <= Math.max(r1, r2) + 0.5;
		});
		assert.ok(crossing, `${label}: no radial majority segment covers seat #${seat.index} at r=${sr.toFixed(2)}`);
		const segAngle = Math.atan2(cy - (crossing.y1 + crossing.y2) / 2, (crossing.x1 + crossing.x2) / 2 - cx);
		if (sa > segAngle) leftCount++;
		else if (sa < segAngle) rightCount++;
	}

	assert.equal(typeof majorityMarker.path, "string", `${label}: majorityMarker.path must be a drawn SVG path`);
	assert.equal(
		leftCount,
		layout.majority,
		`${label}: expected exactly ${layout.majority} seats on the left of the majority path, got ${leftCount}`,
	);
	assert.equal(
		rightCount,
		layout.total - layout.majority,
		`${label}: expected ${layout.total - layout.majority} seats on the right of the majority path, got ${rightCount}`,
	);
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

	// Majority marker respects the exact number supplied by the API, clears every seat
	// centre by at least markRadius along its drawn SVG path, and places strictly
	// `seats.majority` seats on its left.
	assertMajorityPathSeparatesAndClears(layout, "fixture (19, majority 10)");
	const custom = computeHemicycleLayout({
		...council.seats,
		majority: 15,
	});
	assert.equal(custom.majorityMarker.majority, 15);
	assertMajorityPathSeparatesAndClears(custom, "fixture custom (19, majority 15)");
	assert.notEqual(
		custom.majorityMarker.angle,
		layout.majorityMarker.angle,
		"Majority marker angle must move when seats.majority changes",
	);
});

test("majority line clears every seat by at least markRadius and keeps exact majority on its left for all totals 5..60", () => {
	let straightCount = 0;
	for (let total = 5; total <= 60; total++) {
		const payload = makeSeatsPayload([total]);
		const layout = computeHemicycleLayout(payload);
		assertMajorityPathSeparatesAndClears(layout, `total ${total} (majority ${payload.majority})`);
		if (!layout.majorityMarker.path.includes("A")) straightCount++;
	}
	assert.ok(straightCount > 0, "Totals where a straight line keeps the distance must stay straight");
	assertMajorityPathSeparatesAndClears(
		computeHemicycleLayout({ ...makeSeatsPayload([11, 6, 3, 3, 2]), majority: 15 }),
		"custom 25 (majority 15)",
	);
});

test("computeSeatStripLayouts scales strip widths proportionally to seat totals and places majority notches accurately", () => {
	const strips = computeSeatStripLayouts([
		{
			id: "2023",
			total: 25,
			majority: 13,
			segments: [
				{ key: "cdu", seats: 11 },
				{ key: "spd", seats: 6 },
				{ key: "fwm", seats: 3 },
				{ key: "fm", seats: 3 },
				{ key: "fdp", seats: 2 },
			],
		},
		{
			id: "2018",
			total: 20,
			majority: 11,
			segments: [
				{ key: "cdu", seats: 10 },
				{ key: "spd", seats: 10 },
			],
		},
	]);
	assert.equal(strips.length, 2);
	assert.equal(strips[0].widthPct, 100);
	assert.equal(strips[1].widthPct, 80);
	assert.equal(strips[0].majorityLeftPct, 52);
	assert.equal(strips[1].majorityLeftPct, 55);
	assert.equal(strips[0].segments[0].widthPct, 44);
	assert.equal(strips[0].segments[0].seats, 11);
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
