// Rows for chart labels that stand side by side and must not run into each other.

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
