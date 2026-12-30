// Pure SVG geometry for the Start page compact turnout sparkline rows (0–100%).
// Permitted by scripts/check-no-arithmetic.mjs solely to compute proportional
// date-to-X and 0..100%-to-Y SVG coordinates; never reads API figure fields.

import { parseIsoDateUtc } from "./years-picture-layout.ts";

export interface TurnoutSparklinePointInput {
	readonly key: string;
	readonly date: string;
	readonly value: number | null;
	readonly joined: boolean;
}

export interface TurnoutSparklineRowInput {
	readonly id: string;
	readonly ownPoints: readonly TurnoutSparklinePointInput[];
	readonly referencePoints?: readonly TurnoutSparklinePointInput[];
}

export interface LayoutSparklinePoint {
	readonly key: string;
	readonly x: number;
	readonly y: number;
}

export interface LayoutTurnoutSparkline {
	readonly id: string;
	readonly viewBox: string;
	readonly gridYs: readonly number[];
	readonly ownSegments: readonly string[];
	readonly ownPoints: readonly LayoutSparklinePoint[];
	readonly refSegments: readonly string[];
	readonly refIsolatedPoints: readonly LayoutSparklinePoint[];
}

const SPARK_W = 140;
const SPARK_H = 34;
const PAD_X = 4;
const PAD_TOP = 4;
const PAD_BOTTOM = 4;

function round1(n: number): number {
	return Math.round(n * 10) / 10;
}

function buildSparkSegments(
	points: readonly TurnoutSparklinePointInput[],
	xForDate: (date: string) => number,
	yForValue: (v: number) => number,
): { segments: string[]; placed: LayoutSparklinePoint[]; isolated: LayoutSparklinePoint[] } {
	const segments: string[] = [];
	const placed: LayoutSparklinePoint[] = [];
	const inSeg = new Set<string>();
	let current: string[] = [];
	let prev: LayoutSparklinePoint | null = null;

	for (const pt of points) {
		if (pt.value === null) {
			if (current.length >= 2) segments.push(current.join(" "));
			current = [];
			prev = null;
			continue;
		}
		const x = xForDate(pt.date);
		const y = yForValue(pt.value);
		const cur: LayoutSparklinePoint = { key: pt.key, x, y };
		placed.push(cur);
		if (current.length === 0 || !pt.joined) {
			if (current.length >= 2) segments.push(current.join(" "));
			current = [`M ${x} ${y}`];
		} else {
			current.push(`L ${x} ${y}`);
			if (prev) {
				inSeg.add(prev.key);
				inSeg.add(cur.key);
			}
		}
		prev = cur;
	}
	if (current.length >= 2) segments.push(current.join(" "));
	const isolated = placed.filter((pt) => !inSeg.has(pt.key));
	return { segments, placed, isolated };
}

/** Compute 0..100% proportional-date sparkline geometry for Start turnout rows. */
export function computeTurnoutSparklineLayout(
	rows: readonly TurnoutSparklineRowInput[],
	timelineDates: readonly string[],
): LayoutTurnoutSparkline[] {
	const times = timelineDates.map(parseIsoDateUtc);
	const minTime = times.length > 0 ? Math.min(...times) : 0;
	const maxTime = times.length > 0 ? Math.max(...times) : minTime;
	const plotW = SPARK_W - PAD_X * 2;
	const plotH = SPARK_H - PAD_TOP - PAD_BOTTOM;
	const plotBottom = SPARK_H - PAD_BOTTOM;

	const xForDate = (date: string): number => {
		if (maxTime === minTime) return round1(PAD_X + plotW / 2);
		const t = parseIsoDateUtc(date);
		return round1(PAD_X + ((t - minTime) / (maxTime - minTime)) * plotW);
	};
	const yForValue = (v: number): number => round1(plotBottom - (Math.max(0, Math.min(100, v)) / 100) * plotH);

	const gridYs = [0, 50, 100].map(yForValue);
	const viewBox = `0 0 ${SPARK_W} ${SPARK_H}`;

	return rows.map((row) => {
		const own = buildSparkSegments(row.ownPoints, xForDate, yForValue);
		const ref = row.referencePoints
			? buildSparkSegments(row.referencePoints, xForDate, yForValue)
			: { segments: [], placed: [], isolated: [] };
		return {
			id: row.id,
			viewBox,
			gridYs,
			ownSegments: own.segments,
			ownPoints: own.placed,
			refSegments: ref.segments,
			refIsolatedPoints: ref.isolated,
		};
	});
}
