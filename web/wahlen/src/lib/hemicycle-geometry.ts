// Polar-to-Cartesian geometry for the municipal council half-circle diagram
// and proportional seat-strip layouts for earlier councils and election seats.
// Permitted in scripts/check-no-arithmetic.mjs solely for visual coordinates:
// seat mark positions, group arcs, majority marker, and proportional strip
// widths using seats.total, seats.majority, and group.seats from the read API.

import type { Seats } from "./api/client.ts";
import type { MarkerShape } from "./chart-types.ts";
import { assignStablePartyMarkers } from "./trend-marker-shapes.ts";

export type { MarkerShape };

export interface HemicycleSeat {
	readonly index: number;
	readonly groupIndex: number;
	readonly groupName: string;
	readonly partyKey: string | null;
	readonly shape: MarkerShape;
	readonly isHollow: boolean;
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
	readonly shape: MarkerShape;
	readonly startAngle: number;
	readonly endAngle: number;
	readonly midAngle: number;
	readonly arcPath: string;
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
	readonly viewBox: string;
	readonly cx: number;
	readonly cy: number;
	readonly total: number;
	readonly majority: number;
	readonly markRadius: number;
	readonly seats: readonly HemicycleSeat[];
	readonly groups: readonly HemicycleGroupArc[];
	readonly majorityMarker: HemicycleMajorityMarker;
}

export interface SeatStripInput {
	readonly id: string;
	readonly total: number;
	readonly majority: number;
	readonly segments: readonly { readonly key: string; readonly seats: number; readonly isNeutral?: boolean }[];
}

export interface SeatStripSegmentLayout {
	readonly key: string;
	readonly seats: number;
	readonly widthPct: number;
	readonly showIcon: boolean;
	readonly showCount: boolean;
}

export interface SeatStripLayout {
	readonly id: string;
	readonly widthPct: number;
	readonly majorityLeftPct: number;
	readonly segments: readonly SeatStripSegmentLayout[];
}

const CX = 360;
const CY = 248;
const COMPACT_VIEWBOX = "168 18 384 252";
const ARC_RADIUS = 160;

function round2(n: number): number {
	return Math.round(n * 100) / 100;
}

function polar(radius: number, angle: number): [number, number] {
	return [round2(CX + radius * Math.cos(angle)), round2(CY - radius * Math.sin(angle))];
}

function isHollowShape(shape: MarkerShape): boolean {
	return shape.startsWith("hollow-");
}

function chooseRowRadii(total: number): number[] {
	if (total <= 10) return [130];
	if (total <= 22) return [100, 146];
	if (total <= 45) return [84, 116, 148];
	if (total <= 75) return [74, 100, 126, 152];
	return [68, 90, 112, 134, 156];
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

function buildSeatMarkPath(shape: MarkerShape, x: number, y: number, r: number): string {
	const rx = round2(x);
	const ry = round2(y);
	switch (shape) {
		case "square":
		case "hollow-square": {
			const h = round2(r * 0.86);
			const x0 = round2(rx - h);
			const y0 = round2(ry - h);
			const s = round2(h * 2);
			return `M${x0} ${y0}h${s}v${s}h-${s}Z`;
		}
		case "diamond":
		case "hollow-diamond": {
			const d = round2(r * 1.12);
			return `M${rx} ${round2(ry - d)}L${round2(rx + d)} ${ry}L${rx} ${round2(ry + d)}L${round2(rx - d)} ${ry}Z`;
		}
		case "triangle-up":
		case "hollow-triangle-up": {
			const h = round2(r * 1.15);
			const w = round2(r * 1.08);
			const base = round2(ry + r * 0.85);
			return `M${rx} ${round2(ry - h)}L${round2(rx + w)} ${base}L${round2(rx - w)} ${base}Z`;
		}
		case "triangle-down":
		case "hollow-triangle-down": {
			const h = round2(r * 1.15);
			const w = round2(r * 1.08);
			const top = round2(ry - r * 0.85);
			return `M${round2(rx - w)} ${top}L${round2(rx + w)} ${top}L${rx} ${round2(ry + h)}Z`;
		}
		default:
			return "";
	}
}

function arcSvgPath(radius: number, startAngle: number, endAngle: number): string {
	const [x1, y1] = polar(radius, startAngle);
	const [x2, y2] = polar(radius, endAngle);
	return `M${x1} ${y1} A${radius} ${radius} 0 ${Math.abs(startAngle - endAngle) > Math.PI ? 1 : 0} 1 ${x2} ${y2}`;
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
	const outerTip = ARC_RADIUS + 14;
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

	const [labelX, labelY] = polar(ARC_RADIUS + 28, outerAngle);
	const labelAnchor: "start" | "middle" | "end" =
		Math.abs(outerAngle - Math.PI / 2) < 0.28 ? "middle" : outerAngle > Math.PI / 2 ? "end" : "start";
	return { majority, angle: outerAngle, path, x1, y1, x2, y2, labelX, labelY, labelAnchor };
}

/**
 * Compute all SVG coordinates for the council half-circle diagram from `seats`.
 * Preserves API group order, uses the unified `MarkerShape` per group from
 * `trend-marker-shapes.ts`, and marks the majority threshold at `seats.majority`.
 */
export function computeHemicycleLayout(seats: Seats, groupShapes?: readonly MarkerShape[]): HemicycleLayout {
	const total = seats.total;
	const radii = chooseRowRadii(total);
	const rowCounts = allocateRowCounts(total, radii);

	const fallbackKeys = seats.groups.map((g) => g.party_key ?? `unmapped:${g.name}`);
	const resolvedShapes: readonly MarkerShape[] =
		groupShapes && groupShapes.length === seats.groups.length
			? groupShapes
			: assignStablePartyMarkers({
					panelKeys: fallbackKeys,
					canonicalActiveKeys: fallbackKeys,
					canonicalEndedKeys: [],
					neutralKeys: new Set(fallbackKeys.filter((_, i) => !seats.groups[i]?.party_key)),
				}).map((s) => s.markerShape);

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

	slots.sort((a, b) => b.angle - a.angle || b.radius - a.radius);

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

	const assignedSeats: HemicycleSeat[] = [];
	const groupAngles: Array<{
		groupIndex: number;
		groupName: string;
		partyKey: string | null;
		seats: number;
		shape: MarkerShape;
		maxAngle: number;
		minAngle: number;
	}> = [];

	let cursor = 0;
	for (let gIdx = 0; gIdx < seats.groups.length; gIdx++) {
		const group = seats.groups[gIdx];
		const shape = resolvedShapes[gIdx] ?? "circle";
		const hollow = isHollowShape(shape);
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
				isHollow: hollow,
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

	const ARC_GAP = 0.015;
	const SINGLE_PAD = 0.04;
	const groups: HemicycleGroupArc[] = groupAngles.map((g, i) => {
		const prev = i > 0 ? groupAngles[i - 1] : null;
		const next = i < groupAngles.length - 1 ? groupAngles[i + 1] : null;
		const boundStart = prev ? (prev.minAngle + g.maxAngle) / 2 : Math.min(Math.PI, g.maxAngle + SINGLE_PAD);
		const boundEnd = next ? (g.minAngle + next.maxAngle) / 2 : Math.max(0, g.minAngle - SINGLE_PAD);
		const gapStart = prev ? Math.min(ARC_GAP, Math.max(0, (boundStart - g.maxAngle) * 0.5)) : 0;
		const gapEnd = next ? Math.min(ARC_GAP, Math.max(0, (g.minAngle - boundEnd) * 0.5)) : 0;

		const startAngle = boundStart - gapStart;
		const endAngle = boundEnd + gapEnd;
		const midAngle = (startAngle + endAngle) / 2;
		return {
			groupIndex: g.groupIndex,
			groupName: g.groupName,
			partyKey: g.partyKey,
			seats: g.seats,
			shape: g.shape,
			startAngle,
			endAngle,
			midAngle,
			arcPath: arcSvgPath(ARC_RADIUS, startAngle, endAngle),
		};
	});

	const majorityMarker = buildMajorityMarker(assignedSeats, radii, markRadius, seats.majority, total);

	return {
		viewBox: COMPACT_VIEWBOX,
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

/**
 * Compute proportional seat-strip geometry across one or more councils:
 * each strip's width is `total / maxTotal * 100%` so councils of different
 * sizes (e.g. 23, 25, 28, 30 seats) show their true relative length, with the
 * majority notch placed at `majority / total * 100%`.
 */
export function computeSeatStripLayouts(councils: readonly SeatStripInput[]): SeatStripLayout[] {
	let maxTotal = 1;
	for (const c of councils) {
		if (c.total > maxTotal) maxTotal = c.total;
	}
	return councils.map((c) => {
		const safeTotal = Math.max(1, c.total);
		const widthPct = round2((c.total / maxTotal) * 100);
		const majorityLeftPct = round2((Math.min(c.majority, safeTotal) / safeTotal) * 100);
		const segments: SeatStripSegmentLayout[] = c.segments.map((seg) => {
			const segPct = round2((seg.seats / safeTotal) * 100);
			const isNeutral = Boolean(seg.isNeutral);
			return {
				key: seg.key,
				seats: seg.seats,
				widthPct: segPct,
				showIcon: isNeutral || segPct >= 10.5,
				showCount: isNeutral ? segPct >= 11.5 : segPct >= 5.5,
			};
		});
		return { id: c.id, widthPct, majorityLeftPct, segments };
	});
}
