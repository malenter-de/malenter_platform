// Polar-to-Cartesian geometry for the municipal council half-circle diagram.
// This is the sole file under web/wahlen/src/ permitted in
// scripts/check-no-arithmetic.mjs: it computes SVG coordinates for seat marks,
// group arcs, collision-free outer labels, and the majority line, using
// seats.total, seats.majority, and group.seats directly from the read API.

import type { Seats } from "./api/client.ts";

export const GROUP_SHAPES = [
	"circle",
	"square",
	"diamond",
	"triangle",
	"hexagon",
	"ring",
	"triangle-down",
	"cross",
] as const;

export type GroupShape = (typeof GROUP_SHAPES)[number];

export interface HemicycleSeat {
	readonly index: number;
	readonly groupIndex: number;
	readonly groupName: string;
	readonly partyKey: string | null;
	readonly shape: GroupShape;
	readonly x: number;
	readonly y: number;
	readonly angle: number;
	readonly radius: number;
	readonly markRadius: number;
	readonly shapePath: string;
}

export interface HemicycleGroupArc {
	readonly groupIndex: number;
	readonly groupName: string;
	readonly partyKey: string | null;
	readonly seats: number;
	readonly shape: GroupShape;
	readonly startAngle: number;
	readonly endAngle: number;
	readonly midAngle: number;
	readonly arcPath: string;
	readonly leaderPath: string;
	readonly labelX: number;
	readonly labelY: number;
	readonly labelAnchor: "start" | "end";
	readonly labelLines: readonly string[];
}

export interface HemicycleMajorityMarker {
	readonly majority: number;
	readonly angle: number;
	readonly path: string;
	readonly x1: number;
	readonly y1: number;
	readonly x2: number;
	readonly y2: number;
	readonly labelX: number;
	readonly labelY: number;
	readonly labelAnchor: "start" | "middle" | "end";
}

export interface HemicycleLayout {
	readonly wideViewBox: string;
	readonly compactViewBox: string;
	readonly cx: number;
	readonly cy: number;
	readonly total: number;
	readonly majority: number;
	readonly markRadius: number;
	readonly seats: readonly HemicycleSeat[];
	readonly groups: readonly HemicycleGroupArc[];
	readonly majorityMarker: HemicycleMajorityMarker;
	readonly useCompactLegend: boolean;
}

const CX = 360;
const CY = 266;
const WIDE_VIEWBOX = "0 0 720 296";
const COMPACT_VIEWBOX = "168 18 384 268";
const ARC_RADIUS = 162;
const LABEL_LEFT_X = 176;
const LABEL_RIGHT_X = 544;
const LABEL_MIN_Y = 64;
const LABEL_MAX_Y = 268;
const LABEL_LINE_HEIGHT = 15;
const LABEL_BLOCK_GAP = 14;
const LABEL_MAX_WIDTH = 152;
const LABEL_MAX_LINES = 3;

function round2(n: number): number {
	return Math.round(n * 100) / 100;
}

function polar(radius: number, angle: number): [number, number] {
	return [round2(CX + radius * Math.cos(angle)), round2(CY - radius * Math.sin(angle))];
}

/** Deterministic non-colour shape assigned to a group index. */
export function groupShapeAt(groupIndex: number): GroupShape {
	return GROUP_SHAPES[groupIndex % GROUP_SHAPES.length];
}

function chooseRowRadii(total: number): number[] {
	if (total <= 10) return [132];
	if (total <= 22) return [102, 148];
	if (total <= 45) return [86, 118, 150];
	if (total <= 75) return [76, 102, 128, 154];
	return [70, 92, 114, 136, 158];
}

/** Allocate `total` seat slots across concentric rows proportionally to row radii. */
function allocateRowCounts(total: number, radii: readonly number[]): number[] {
	if (total <= 0) return radii.map(() => 0);
	if (radii.length === 1) return [total];

	let radiusSum = 0;
	for (const r of radii) radiusSum += r;

	const raw = radii.map((r) => (total * r) / radiusSum);
	const counts = raw.map((v) => Math.max(1, Math.floor(v)));
	let allocated = 0;
	for (const c of counts) allocated += c;

	while (allocated > total) {
		let maxIdx = 0;
		for (let i = 1; i < counts.length; i++) {
			if (counts[i] > counts[maxIdx]) maxIdx = i;
		}
		if (counts[maxIdx] <= 1) break;
		counts[maxIdx]--;
		allocated--;
	}

	const remainders = raw.map((v, idx) => ({ idx, rem: v - counts[idx] }));
	remainders.sort((a, b) => b.rem - a.rem || b.idx - a.idx);
	let ptr = 0;
	while (allocated < total) {
		counts[remainders[ptr % remainders.length].idx]++;
		allocated++;
		ptr++;
	}

	return counts;
}

function buildSeatMarkPath(shape: GroupShape, x: number, y: number, r: number): string {
	const rx = round2(x);
	const ry = round2(y);
	switch (shape) {
		case "square": {
			const h = round2(r * 0.86);
			const x0 = round2(rx - h);
			const y0 = round2(ry - h);
			const s = round2(h * 2);
			return `M${x0} ${y0}h${s}v${s}h-${s}Z`;
		}
		case "diamond": {
			const d = round2(r * 1.12);
			return `M${rx} ${round2(ry - d)}L${round2(rx + d)} ${ry}L${rx} ${round2(ry + d)}L${round2(rx - d)} ${ry}Z`;
		}
		case "triangle": {
			const h = round2(r * 1.15);
			const w = round2(r * 1.08);
			const base = round2(ry + r * 0.85);
			return `M${rx} ${round2(ry - h)}L${round2(rx + w)} ${base}L${round2(rx - w)} ${base}Z`;
		}
		case "triangle-down": {
			const h = round2(r * 1.15);
			const w = round2(r * 1.08);
			const top = round2(ry - r * 0.85);
			return `M${round2(rx - w)} ${top}L${round2(rx + w)} ${top}L${rx} ${round2(ry + h)}Z`;
		}
		case "hexagon": {
			const pts: string[] = [];
			const rad = r * 1.06;
			for (let i = 0; i < 6; i++) {
				const a = (Math.PI / 3) * i - Math.PI / 6;
				pts.push(`${i === 0 ? "M" : "L"}${round2(rx + rad * Math.cos(a))} ${round2(ry + rad * Math.sin(a))}`);
			}
			return `${pts.join("")}Z`;
		}
		case "cross": {
			const arm = round2(r * 1.05);
			const t = round2(r * 0.42);
			return [
				`M${round2(rx - t)} ${round2(ry - arm)}`,
				`H${round2(rx + t)}V${round2(ry - t)}H${round2(rx + arm)}`,
				`V${round2(ry + t)}H${round2(rx + t)}V${round2(ry + arm)}`,
				`H${round2(rx - t)}V${round2(ry + t)}H${round2(rx - arm)}`,
				`V${round2(ry - t)}H${round2(rx - t)}Z`,
			].join("");
		}
		default:
			return "";
	}
}

function estimateLabelWidth(text: string): number {
	let w = 0;
	for (const ch of text) {
		if ("WMÄÖÜGOQDmw".includes(ch)) w += 10.5;
		else if (ch >= "A" && ch <= "Z") w += 8.8;
		else if ("ijlItfr1.,·- ".includes(ch)) w += 4.6;
		else if (ch === "…") w += 9.5;
		else w += 7.6;
	}
	return w;
}

function fitWithEllipsis(text: string, suffix: string): string {
	const limit = LABEL_MAX_WIDTH - estimateLabelWidth(`…${suffix}`);
	let out = "";
	for (const ch of text) {
		if (estimateLabelWidth(out + ch) > limit) break;
		out += ch;
	}
	return `${out.trimEnd()}…${suffix}`;
}

function wrapLabelLines(name: string, seats: number): string[] {
	const suffix = ` · ${seats}`;
	const full = `${name}${suffix}`;
	if (estimateLabelWidth(full) <= LABEL_MAX_WIDTH) return [full];

	const words = name.split(/\s+/).filter(Boolean);
	const lines: string[] = [];
	let wordIdx = 0;

	while (wordIdx < words.length && lines.length < LABEL_MAX_LINES) {
		const isLastLine = lines.length === LABEL_MAX_LINES - 1;
		if (isLastLine) {
			const rest = words.slice(wordIdx);
			const joined = `${rest.join(" ")}${suffix}`;
			if (estimateLabelWidth(joined) <= LABEL_MAX_WIDTH) {
				lines.push(joined);
			} else {
				const kept: string[] = [];
				for (const word of rest) {
					const cand = `${[...kept, word].join(" ")} …${suffix}`;
					if (estimateLabelWidth(cand) <= LABEL_MAX_WIDTH) kept.push(word);
					else break;
				}
				lines.push(kept.length > 0 ? `${kept.join(" ")} …${suffix}` : fitWithEllipsis(rest[0], suffix));
			}
			return lines;
		}

		let cur = words[wordIdx++];
		if (estimateLabelWidth(cur) > LABEL_MAX_WIDTH) {
			lines.push(fitWithEllipsis(cur, ""));
			continue;
		}
		while (wordIdx < words.length) {
			const next = `${cur} ${words[wordIdx]}`;
			if (estimateLabelWidth(next) <= LABEL_MAX_WIDTH) {
				cur = next;
				wordIdx++;
			} else {
				break;
			}
		}
		lines.push(cur);
	}

	const last = lines[lines.length - 1] ?? "";
	if (estimateLabelWidth(`${last}${suffix}`) <= LABEL_MAX_WIDTH) {
		lines[lines.length - 1] = `${last}${suffix}`;
	} else if (lines.length < LABEL_MAX_LINES) {
		lines.push(`${seats}`);
	} else {
		lines[lines.length - 1] = fitWithEllipsis(last, suffix);
	}
	return lines;
}

function arcSvgPath(radius: number, startAngle: number, endAngle: number): string {
	const [x1, y1] = polar(radius, startAngle);
	const [x2, y2] = polar(radius, endAngle);
	return `M${x1} ${y1} A${radius} ${radius} 0 ${Math.abs(startAngle - endAngle) > Math.PI ? 1 : 0} 1 ${x2} ${y2}`;
}

interface PendingLabel {
	idx: number;
	idealY: number;
	y: number;
	height: number;
}

/** Resolve vertical label collisions on one side; returns false when blocks still cannot fit. */
function relaxLabelColumn(items: PendingLabel[]): boolean {
	if (items.length === 0) return true;
	items.sort((a, b) => a.idealY - b.idealY);

	for (let i = 0; i < items.length; i++) {
		const cur = items[i];
		const minAllowed =
			i === 0 ? LABEL_MIN_Y : items[i - 1].y + items[i - 1].height / 2 + LABEL_BLOCK_GAP + cur.height / 2;
		cur.y = Math.max(cur.idealY, minAllowed);
	}

	const last = items[items.length - 1];
	const maxAllowedLast = LABEL_MAX_Y - last.height / 2;
	if (last.y > maxAllowedLast) {
		last.y = maxAllowedLast;
		for (let i = items.length - 2; i >= 0; i--) {
			const next = items[i + 1];
			const cur = items[i];
			const maxAllowed = next.y - next.height / 2 - LABEL_BLOCK_GAP - cur.height / 2;
			if (cur.y > maxAllowed) {
				cur.y = Math.max(LABEL_MIN_Y, maxAllowed);
			}
		}
	}

	for (let i = 1; i < items.length; i++) {
		const minGapY = items[i - 1].y + items[i - 1].height / 2 + LABEL_BLOCK_GAP + items[i].height / 2;
		if (items[i].y < minGapY - 0.5) return false;
	}
	return items[0].y >= LABEL_MIN_Y - 0.5 && last.y <= maxAllowedLast + 0.5;
}

function distPointToSegment(px: number, py: number, x1: number, y1: number, x2: number, y2: number): number {
	const dx = x2 - x1;
	const dy = y2 - y1;
	const len2 = dx * dx + dy * dy;
	if (len2 === 0) return Math.hypot(px - x1, py - y1);
	const t = Math.max(0, Math.min(1, ((px - x1) * dx + (py - y1) * dy) / len2));
	return Math.hypot(px - (x1 + t * dx), py - (y1 + t * dy));
}

function buildMajorityMarker(
	assignedSeats: readonly HemicycleSeat[],
	radii: readonly number[],
	markRadius: number,
	majority: number,
	total: number,
): HemicycleMajorityMarker {
	const innerMost = radii[0] - 18;
	const outerTip = ARC_RADIUS + 16;
	const clampedMaj = Math.min(Math.max(majority, 1), Math.max(total, 1));
	const leftSeats = assignedSeats.slice(0, clampedMaj);
	const rightSeats = assignedSeats.slice(clampedMaj);

	let straightAngle = Math.PI / 2;
	if (leftSeats.length > 0 && rightSeats.length > 0) {
		straightAngle = (leftSeats[leftSeats.length - 1].angle + rightSeats[0].angle) / 2;
	} else if (leftSeats.length > 0) {
		straightAngle = Math.max(0.01, leftSeats[leftSeats.length - 1].angle - 0.04);
	}

	const [sx1, sy1] = polar(innerMost, straightAngle);
	const [sx2, sy2] = polar(outerTip, straightAngle);
	let straightMin = Infinity;
	for (const seat of assignedSeats) {
		const d = distPointToSegment(seat.x, seat.y, sx1, sy1, sx2, sy2);
		if (d < straightMin) straightMin = d;
	}

	let path = `M${sx1} ${sy1} L${sx2} ${sy2}`;
	let [x1, y1, x2, y2, outerAngle] = [sx1, sy1, sx2, sy2, straightAngle];

	if (assignedSeats.length >= 2 && straightMin < markRadius + 1.5) {
		// Step radially through each row's own gap and along mid-radius arcs between rows.
		// leftSeats and rightSeats preserve descending angle order.
		const rowGaps = radii.map((r) => {
			const rl = leftSeats.filter((s) => s.radius === r);
			const rr = rightSeats.filter((s) => s.radius === r);
			const step = rl.length + rr.length > 0 ? Math.PI / (rl.length + rr.length) : 0.1;
			if (rl.length > 0 && rr.length > 0) return (rl[rl.length - 1].angle + rr[0].angle) / 2;
			if (rr.length === 0 && rl.length > 0) return Math.max(0.01, rl[rl.length - 1].angle - step / 2);
			return Math.min(Math.PI - 0.01, rr[0].angle + step / 2);
		});

		[x1, y1] = polar(innerMost, rowGaps[0]);
		const parts = [`M${x1} ${y1}`];
		for (let i = 0; i < radii.length; i++) {
			const nextR = i < radii.length - 1 ? (radii[i] + radii[i + 1]) / 2 : outerTip;
			const a = rowGaps[i];
			const [lx, ly] = polar(nextR, a);
			parts.push(`L${lx} ${ly}`);
			if (i < radii.length - 1 && Math.abs(rowGaps[i + 1] - a) > 1e-4) {
				const na = rowGaps[i + 1];
				const [ax, ay] = polar(nextR, na);
				parts.push(`A${round2(nextR)} ${round2(nextR)} 0 0 ${na < a ? 1 : 0} ${ax} ${ay}`);
			}
		}
		outerAngle = rowGaps[radii.length - 1];
		[x2, y2] = polar(outerTip, outerAngle);
		path = parts.join(" ");
	}

	const [labelX, labelY] = polar(ARC_RADIUS + 36, outerAngle);
	const labelAnchor: "start" | "middle" | "end" =
		Math.abs(outerAngle - Math.PI / 2) < 0.18 ? "middle" : outerAngle > Math.PI / 2 ? "end" : "start";
	return { majority, angle: outerAngle, path, x1, y1, x2, y2, labelX, labelY, labelAnchor };
}

/**
 * Compute all SVG coordinates for the council half-circle diagram from `seats`.
 * Preserves API group order, assigns one non-colour shape per group, and marks
 * the majority threshold at `seats.majority`.
 */
export function computeHemicycleLayout(seats: Seats): HemicycleLayout {
	const total = seats.total;
	const radii = chooseRowRadii(total);
	const rowCounts = allocateRowCounts(total, radii);

	interface RawSlot {
		radius: number;
		angle: number;
		x: number;
		y: number;
	}

	const nr = radii.length;
	const slots: RawSlot[] = [];
	for (let rIdx = 0; rIdx < nr; rIdx++) {
		const radius = radii[rIdx];
		const count = rowCounts[rIdx];
		// Half-step cell angles stagger concentric rows naturally; a small inner-row
		// angle offset (<= 0.72 deg, <= 0.87 px across up to five rows) eliminates
		// exact angle ties across rows while keeping the outer ring exactly symmetric
		// around PI/2.
		const rowShift = (nr - 1 - rIdx) * 0.0031;
		for (let i = 0; i < count; i++) {
			const base = Math.PI - ((i + 0.5) / count) * Math.PI;
			const angle = Math.min(Math.PI - 0.001, Math.max(0.001, base + rowShift));
			slots.push({
				radius,
				angle,
				x: round2(CX + radius * Math.cos(angle)),
				y: round2(CY - radius * Math.sin(angle)),
			});
		}
	}

	// Sort strictly left-to-right (descending angle from PI to 0).
	slots.sort((a, b) => b.angle - a.angle || b.radius - a.radius);

	// Pick mark radius from minimum pairwise seat distance so marks never collide.
	let minDist = 36;
	for (let i = 0; i < slots.length; i++) {
		for (let j = i + 1; j < slots.length; j++) {
			const dx = slots[i].x - slots[j].x;
			const dy = slots[i].y - slots[j].y;
			const dist = Math.hypot(dx, dy);
			if (dist > 0.01 && dist < minDist) minDist = dist;
		}
	}
	const markRadius = round2(Math.min(10.5, Math.max(4.2, minDist * 0.34)));

	// Assign seats to groups sequentially in API order.
	const assignedSeats: HemicycleSeat[] = [];
	const groupAngles: Array<{
		groupIndex: number;
		groupName: string;
		partyKey: string | null;
		seats: number;
		shape: GroupShape;
		maxAngle: number;
		minAngle: number;
	}> = [];

	let cursor = 0;
	for (let gIdx = 0; gIdx < seats.groups.length; gIdx++) {
		const group = seats.groups[gIdx];
		const shape = groupShapeAt(gIdx);
		let allMaxAngle = -Infinity;
		let allMinAngle = Infinity;

		for (let k = 0; k < group.seats && cursor < slots.length; k++) {
			const slot = slots[cursor];
			if (slot.angle > allMaxAngle) allMaxAngle = slot.angle;
			if (slot.angle < allMinAngle) allMinAngle = slot.angle;
			assignedSeats.push({
				index: cursor,
				groupIndex: gIdx,
				groupName: group.name,
				partyKey: group.party_key,
				shape,
				x: slot.x,
				y: slot.y,
				angle: slot.angle,
				radius: slot.radius,
				markRadius,
				shapePath: buildSeatMarkPath(shape, slot.x, slot.y, markRadius),
			});
			cursor++;
		}

		if (allMaxAngle >= allMinAngle) {
			groupAngles.push({
				groupIndex: gIdx,
				groupName: group.name,
				partyKey: group.party_key,
				seats: group.seats,
				shape,
				maxAngle: allMaxAngle,
				minAngle: allMinAngle,
			});
		}
	}

	// Build non-overlapping outer arcs strictly covering each group's seat interval.
	const ARC_GAP = 0.015;
	const SINGLE_PAD = 0.04;
	const rawArcs = groupAngles.map((g, i) => {
		const prev = i > 0 ? groupAngles[i - 1] : null;
		const next = i < groupAngles.length - 1 ? groupAngles[i + 1] : null;
		const boundStart = prev ? (prev.minAngle + g.maxAngle) / 2 : Math.min(Math.PI, g.maxAngle + SINGLE_PAD);
		const boundEnd = next ? (g.minAngle + next.maxAngle) / 2 : Math.max(0, g.minAngle - SINGLE_PAD);
		const gapStart = prev ? Math.min(ARC_GAP, Math.max(0, (boundStart - g.maxAngle) * 0.5)) : 0;
		const gapEnd = next ? Math.min(ARC_GAP, Math.max(0, (g.minAngle - boundEnd) * 0.5)) : 0;

		const startAngle = boundStart - gapStart;
		const endAngle = boundEnd + gapEnd;
		const midAngle = (startAngle + endAngle) / 2;
		const lines = wrapLabelLines(g.groupName, g.seats);
		const side: "left" | "right" = midAngle >= Math.PI / 2 ? "left" : "right";
		return {
			...g,
			startAngle,
			endAngle,
			midAngle,
			lines,
			side,
		};
	});

	// Position labels in left and right columns with vertical collision avoidance.
	const leftPending: PendingLabel[] = [];
	const rightPending: PendingLabel[] = [];
	for (let i = 0; i < rawArcs.length; i++) {
		const a = rawArcs[i];
		const idealY = CY - (ARC_RADIUS + 14) * Math.sin(a.midAngle);
		const height = a.lines.length * LABEL_LINE_HEIGHT;
		const entry: PendingLabel = { idx: i, idealY, y: idealY, height };
		if (a.side === "left") leftPending.push(entry);
		else rightPending.push(entry);
	}
	const leftFits = relaxLabelColumn(leftPending);
	const rightFits = relaxLabelColumn(rightPending);
	const useCompactLegend = !leftFits || !rightFits;

	const resolvedY = new Map<number, number>();
	for (const p of [...leftPending, ...rightPending]) resolvedY.set(p.idx, round2(p.y));

	const groups: HemicycleGroupArc[] = rawArcs.map((a, i) => {
		const ly = resolvedY.get(i) ?? round2(CY - (ARC_RADIUS + 14) * Math.sin(a.midAngle));
		const firstLineY = round2(ly - ((a.lines.length - 1) * LABEL_LINE_HEIGHT) / 2);
		const isLeft = a.side === "left";
		const labelX = isLeft ? LABEL_LEFT_X : LABEL_RIGHT_X;
		const elbowX = isLeft ? LABEL_LEFT_X + 10 : LABEL_RIGHT_X - 10;
		const ax = round2(CX + ARC_RADIUS * Math.cos(a.midAngle));
		const ay = round2(CY - ARC_RADIUS * Math.sin(a.midAngle));
		const bx = round2(CX + (ARC_RADIUS + 10) * Math.cos(a.midAngle));
		const by = round2(CY - (ARC_RADIUS + 10) * Math.sin(a.midAngle));

		return {
			groupIndex: a.groupIndex,
			groupName: a.groupName,
			partyKey: a.partyKey,
			seats: a.seats,
			shape: a.shape,
			startAngle: a.startAngle,
			endAngle: a.endAngle,
			midAngle: a.midAngle,
			arcPath: arcSvgPath(ARC_RADIUS, a.startAngle, a.endAngle),
			leaderPath: `M${ax} ${ay} L${bx} ${by} L${elbowX} ${ly}`,
			labelX,
			labelY: firstLineY,
			labelAnchor: isLeft ? "end" : "start",
			labelLines: a.lines,
		};
	});

	const majorityMarker = buildMajorityMarker(assignedSeats, radii, markRadius, seats.majority, total);

	return {
		wideViewBox: WIDE_VIEWBOX,
		compactViewBox: COMPACT_VIEWBOX,
		cx: CX,
		cy: CY,
		total,
		majority: seats.majority,
		markRadius,
		seats: assignedSeats,
		groups,
		majorityMarker,
		useCompactLegend,
	};
}
