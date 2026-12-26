// Rows for chart labels that stand side by side and must not run into each other.

/** Left margin of the aligned charts on a phone: holds "€15 million" at 320 px with WCAG 1.4.12 text spacing. */
export const SHARED_NARROW_PAD_LEFT = 160;

export interface LabelSpan {
	left: number;
	right: number;
}

/** Room two labels in one row keep between them, in chart units. */
const GAP = 6;

const overlap = (a: LabelSpan, b: LabelSpan) => Math.min(a.right, b.right) - Math.max(a.left, b.left) + GAP;

/** The first row where the label has room; without one, the row it covers least. The label is added to it. */
export function placeInRow(rows: LabelSpan[][], label: LabelSpan): number {
	const covered = rows.map((row) => Math.max(0, ...row.map((other) => overlap(label, other))));
	const best = covered.indexOf(Math.min(...covered));
	rows[best]?.push(label);
	return best;
}

export interface GapLabelGroup {
	id: string;
	years: number[];
	/** Horizontal position of the centered gap label ("fehlt" / "missing"). */
	x: number;
	/** Horizontal span across the group's ticks (first tick to last tick). */
	spanLeft: number;
	spanRight: number;
	/** True when multiple missing years share this label (draws a shared connector across their ticks). */
	isMultiTick: boolean;
}

/**
 * Group missing years into non-overlapping label positions so no missing year
 * is ever dropped silently. At narrow widths, separate runs whose labels would
 * collide merge into one shared label centered across their ticks.
 */
export function buildGapLabelGroups(
	sortedGapYears: readonly number[],
	xOfYear: (year: number) => number,
	labelHalfWidth: number,
	minX: number,
	maxX: number,
): GapLabelGroup[] {
	if (sortedGapYears.length === 0) return [];
	const runs: number[][] = [];
	for (const yr of sortedGapYears) {
		const last = runs[runs.length - 1];
		if (last && yr === last[last.length - 1] + 1) {
			last.push(yr);
		} else {
			runs.push([yr]);
		}
	}

	const clampX = (raw: number) => Math.round(Math.max(minX, Math.min(maxX, raw)) * 10) / 10;
	const makeGroup = (years: number[]): GapLabelGroup => {
		const x1 = Math.round(xOfYear(years[0]) * 10) / 10;
		const x2 = Math.round(xOfYear(years[years.length - 1]) * 10) / 10;
		return {
			id: years.join(","),
			years,
			x: clampX((x1 + x2) / 2),
			spanLeft: x1,
			spanRight: x2,
			isMultiTick: years.length > 1,
		};
	};

	const groups: GapLabelGroup[] = [];
	for (const run of runs) {
		const next = makeGroup(run);
		const prev = groups[groups.length - 1];
		if (prev && next.x - labelHalfWidth < prev.x + labelHalfWidth + GAP) {
			groups[groups.length - 1] = makeGroup([...prev.years, ...next.years]);
			while (groups.length >= 2) {
				const a = groups[groups.length - 2];
				const b = groups[groups.length - 1];
				if (b.x - labelHalfWidth < a.x + labelHalfWidth + GAP) {
					groups.splice(groups.length - 2, 2, makeGroup([...a.years, ...b.years]));
				} else {
					break;
				}
			}
		} else {
			groups.push(next);
		}
	}
	return groups;
}

/**
 * Split step-series points into contiguous segments interrupted at null values,
 * at any documented break year, and across any source boundary (never joining
 * two different sources into one line).
 */
export function splitStepSegments<T extends { year: number; value: number | null; sourceKind?: string }>(
	points: readonly T[],
	breakYears: ReadonlySet<number>,
	sourceTransitionYear?: number | null,
): T[][] {
	const segments: T[][] = [];
	let current: T[] = [];
	for (const pt of points) {
		if (pt.value === null) {
			if (current.length > 0) {
				segments.push(current);
				current = [];
			}
			continue;
		}
		const prev = current[current.length - 1];
		const crossesSource =
			prev !== undefined &&
			((sourceTransitionYear != null && pt.year === sourceTransitionYear) ||
				(prev.sourceKind !== undefined && pt.sourceKind !== undefined && prev.sourceKind !== pt.sourceKind));
		if ((breakYears.has(pt.year) || crossesSource) && current.length > 0) {
			segments.push(current);
			current = [pt];
		} else {
			current.push(pt);
		}
	}
	if (current.length > 0) segments.push(current);
	return segments;
}
