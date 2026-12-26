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

function round2(n: number): number {
	return Math.round(n * 100) / 100;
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

function wrapLabelLines(name: string, seats: number): string[] {
	const full = `${name} · ${seats}`;
	if (full.length <= 18) return [full];
	const words = name.split(/\s+/).filter(Boolean);
	if (words.length <= 1) return [name, `${seats}`];
	const mid = Math.ceil(words.length / 2);
	const first = words.slice(0, mid).join(" ");
	const second = `${words.slice(mid).join(" ")} · ${seats}`;
	return [first, second];
}

function arcSvgPath(radius: number, startAngle: number, endAngle: number): string {
	const x1 = round2(CX + radius * Math.cos(startAngle));
	const y1 = round2(CY - radius * Math.sin(startAngle));
	const x2 = round2(CX + radius * Math.cos(endAngle));
	const y2 = round2(CY - radius * Math.sin(endAngle));
	const span = Math.abs(startAngle - endAngle);
	const largeArc = span > Math.PI ? 1 : 0;
	return `M${x1} ${y1} A${radius} ${radius} 0 ${largeArc} 1 ${x2} ${y2}`;
}

interface PendingLabel {
	idx: number;
	idealY: number;
	y: number;
	height: number;
}

/** Resolve vertical label collisions on one side of the hemicycle (top-down then bottom-up). */
function relaxLabelColumn(items: PendingLabel[]): void {
	if (items.length === 0) return;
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

	const slots: RawSlot[] = [];
	for (let rIdx = 0; rIdx < radii.length; rIdx++) {
		const radius = radii[rIdx];
		const count = rowCounts[rIdx];
		for (let i = 0; i < count; i++) {
			const angle = count === 1 ? Math.PI / 2 : Math.PI - (i / (count - 1)) * Math.PI;
			slots.push({
				radius,
				angle,
				x: round2(CX + radius * Math.cos(angle)),
				y: round2(CY - radius * Math.sin(angle)),
			});
		}
	}

	// Sort left-to-right (descending angle from PI to 0). At equal angles
	// (such as both feet at PI and 0), order symmetrically outward: outer ring
	// first on the left half and inner ring first on the right half (so the
	// outer ring is first from the right end for the last group). Every group's
	// seats stay contiguous and the outermost seat below each arc belongs to it.
	const ANGLE_EPS = 1e-9;
	slots.sort((a, b) => {
		if (Math.abs(b.angle - a.angle) > ANGLE_EPS) return b.angle - a.angle;
		return a.angle >= Math.PI / 2 - ANGLE_EPS ? b.radius - a.radius : a.radius - b.radius;
	});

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
	const outerRadius = radii[radii.length - 1];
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
		let outerMaxAngle = -Infinity;
		let outerMinAngle = Infinity;

		for (let k = 0; k < group.seats && cursor < slots.length; k++) {
			const slot = slots[cursor];
			if (slot.angle > allMaxAngle) allMaxAngle = slot.angle;
			if (slot.angle < allMinAngle) allMinAngle = slot.angle;
			if (Math.abs(slot.radius - outerRadius) <= ANGLE_EPS) {
				if (slot.angle > outerMaxAngle) outerMaxAngle = slot.angle;
				if (slot.angle < outerMinAngle) outerMinAngle = slot.angle;
			}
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
			const hasOuter = outerMaxAngle >= outerMinAngle;
			groupAngles.push({
				groupIndex: gIdx,
				groupName: group.name,
				partyKey: group.party_key,
				seats: group.seats,
				shape,
				maxAngle: hasOuter ? outerMaxAngle : allMaxAngle,
				minAngle: hasOuter ? outerMinAngle : allMinAngle,
			});
		}
	}

	// Build non-overlapping outer arcs anchored to each group's outermost seats.
	const ARC_GAP = 0.015;
	const SINGLE_PAD = 0.04;
	const rawArcs = groupAngles.map((g, i) => {
		const prev = i > 0 ? groupAngles[i - 1] : null;
		const next = i < groupAngles.length - 1 ? groupAngles[i + 1] : null;
		const boundStart = prev ? (prev.minAngle + g.maxAngle) / 2 : Math.min(Math.PI, g.maxAngle + SINGLE_PAD);
		const boundEnd = next ? (g.minAngle + next.maxAngle) / 2 : Math.max(0, g.minAngle - SINGLE_PAD);
		const halfSpan = Math.max(0, (boundStart - boundEnd) / 2);
		const gapStart = prev ? Math.min(ARC_GAP, halfSpan * 0.35) : 0;
		const gapEnd = next ? Math.min(ARC_GAP, halfSpan * 0.35) : 0;

		let startAngle = boundStart - gapStart;
		let endAngle = boundEnd + gapEnd;
		if (startAngle < endAngle) {
			const center = (g.maxAngle + g.minAngle) / 2;
			startAngle = Math.min(Math.PI, center + 0.025);
			endAngle = Math.max(0, center - 0.025);
		}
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
	relaxLabelColumn(leftPending);
	relaxLabelColumn(rightPending);

	const resolvedY = new Map<number, number>();
	for (const p of [...leftPending, ...rightPending]) resolvedY.set(p.idx, round2(p.y));

	const groups: HemicycleGroupArc[] = rawArcs.map((a, i) => {
		const ly = resolvedY.get(i) ?? round2(CY - (ARC_RADIUS + 14) * Math.sin(a.midAngle));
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
			labelY: ly,
			labelAnchor: isLeft ? "end" : "start",
			labelLines: a.lines,
		};
	});

	// Majority marker positioned strictly at the number `seats.majority` from the API.
	const clampedMaj = Math.min(Math.max(seats.majority, 1), Math.max(total, 1));
	let majAngle = Math.PI / 2;
	if (assignedSeats.length >= 2) {
		const idx = clampedMaj - 1;
		if (2 * (clampedMaj - 1) === total && idx > 0) {
			majAngle = (assignedSeats[idx - 1].angle + assignedSeats[idx].angle) / 2;
		} else {
			majAngle = assignedSeats[idx].angle;
		}
	}

	const innerMost = radii[0] - 18;
	const outerTip = ARC_RADIUS + 16;
	const labelDist = ARC_RADIUS + 36;
	const majLabelX = round2(CX + labelDist * Math.cos(majAngle));
	const majLabelY = round2(CY - labelDist * Math.sin(majAngle));
	const majAnchor: "start" | "middle" | "end" =
		Math.abs(majAngle - Math.PI / 2) < 0.18 ? "middle" : majAngle > Math.PI / 2 ? "end" : "start";

	const majorityMarker: HemicycleMajorityMarker = {
		majority: seats.majority,
		angle: majAngle,
		x1: round2(CX + innerMost * Math.cos(majAngle)),
		y1: round2(CY - innerMost * Math.sin(majAngle)),
		x2: round2(CX + outerTip * Math.cos(majAngle)),
		y2: round2(CY - outerTip * Math.sin(majAngle)),
		labelX: majLabelX,
		labelY: majLabelY,
		labelAnchor: majAnchor,
	};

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
	};
}
