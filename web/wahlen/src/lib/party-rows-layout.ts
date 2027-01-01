// Pure bar-and-tick geometry for PartyRows (P2 & P4).
// Permitted by scripts/check-no-arithmetic.mjs solely to compute proportional
// 0..scaleMax bar widths, comparison tick positions, and pure-CSS :has()
// rules for switching other-place comparison slots without JavaScript; never
// imports api/client or schema, and never reads API figure fields directly.

export type BarScaleMax = 50 | 75 | 100;

export interface PartyRowGeometryInput {
	readonly id: string;
	readonly value: number | null;
	readonly tickValues: readonly (number | null)[];
	readonly otherPlaceTickValues?: readonly (number | null)[];
}

export interface LayoutPartyRow {
	readonly id: string;
	readonly barWidthPct: number;
	readonly tickXPcts: readonly (number | null)[];
	readonly otherPlaceTickXPcts: readonly (number | null)[];
}

export interface PartyRowsLayout {
	readonly barScaleMax: BarScaleMax;
	readonly rows: readonly LayoutPartyRow[];
	readonly foldedRows: readonly LayoutPartyRow[];
}

function round1(n: number): number {
	return Math.round(n * 10) / 10;
}

function toBarPct(value: number, max: number): number {
	const clamped = Math.max(0, Math.min(max, value));
	return round1((clamped / max) * 100);
}

/** Pick a shared bar maximum (50, 75, or 100%) covering every bar and comparison tick. */
export function chooseBarScaleMax(maxValue: number): BarScaleMax {
	if (maxValue <= 50) return 50;
	if (maxValue <= 75) return 75;
	return 100;
}

/** Compute shared bar widths and comparison tick positions across visible and folded rows. */
export function computePartyRowsLayout(
	visibleRows: readonly PartyRowGeometryInput[],
	foldedRows: readonly PartyRowGeometryInput[],
): PartyRowsLayout {
	let maxVal = 0;
	const scan = (row: PartyRowGeometryInput) => {
		if (row.value !== null && row.value > maxVal) maxVal = row.value;
		for (const tv of row.tickValues) {
			if (tv !== null && tv > maxVal) maxVal = tv;
		}
		for (const tv of row.otherPlaceTickValues ?? []) {
			if (tv !== null && tv > maxVal) maxVal = tv;
		}
	};
	for (const r of visibleRows) scan(r);
	for (const r of foldedRows) scan(r);

	const barScaleMax = chooseBarScaleMax(maxVal);

	const layoutRow = (row: PartyRowGeometryInput): LayoutPartyRow => ({
		id: row.id,
		barWidthPct: row.value !== null ? toBarPct(row.value, barScaleMax) : 0,
		tickXPcts: row.tickValues.map((tv) => (tv !== null ? toBarPct(tv, barScaleMax) : null)),
		otherPlaceTickXPcts: (row.otherPlaceTickValues ?? []).map((tv) => (tv !== null ? toBarPct(tv, barScaleMax) : null)),
	});

	return {
		barScaleMax,
		rows: visibleRows.map(layoutRow),
		foldedRows: foldedRows.map(layoutRow),
	};
}

/** Generate exact pure-CSS :has() rules switching other-place comparison slots without JavaScript. */
export function buildPartyRowsOtherPlaceCss(otherPlaceCount: number): string {
	if (otherPlaceCount <= 1) return "";
	const rules: string[] = [];
	for (let i = 0; i < otherPlaceCount; i++) {
		rules.push(
			`.pr-res:has([data-other-opt="${i}"]:checked) [data-other-slot]:not([data-other-slot="${i}"]){display:none}`,
		);
	}
	return rules.join("\n");
}
