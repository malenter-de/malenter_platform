// Pure bar-and-tick geometry for PlacesByParty ("So haben die Orte gewählt").
// Permitted by scripts/check-no-arithmetic.mjs solely to compute shared
// 0..scaleMax bar widths, municipality tick positions, and pure-CSS :has()
// radio-panel rules; never imports api/client or schema, and never reads
// raw API figure fields directly.

export type PlacesBarScaleMax = 40 | 50 | 75 | 100;

export interface PlacesByPartyPanelGeomInput {
	readonly id: string;
	readonly municipalityValue: number | null;
	readonly referenceValues: readonly number[];
	readonly placeValues: readonly number[];
}

export interface LayoutPlacesByPartyPanel {
	readonly id: string;
	readonly municipalityBarPct: number | null;
	readonly municipalityTickPct: number | null;
	readonly referenceBarPcts: readonly number[];
	readonly placeBarPcts: readonly number[];
}

export interface PlacesByPartyLayout {
	readonly barScaleMax: PlacesBarScaleMax;
	readonly panels: readonly LayoutPlacesByPartyPanel[];
}

function round1(n: number): number {
	return Math.round(n * 10) / 10;
}

function toBarPct(value: number, max: number): number {
	const clamped = Math.max(0, Math.min(max, value));
	return round1((clamped / max) * 100);
}

/** Pick one shared bar maximum (40, 50, 75, or 100%) covering every bar across all parties. */
export function choosePlacesBarScaleMax(maxValue: number): PlacesBarScaleMax {
	if (maxValue <= 40) return 40;
	if (maxValue <= 50) return 50;
	if (maxValue <= 75) return 75;
	return 100;
}

/** Compute shared bar widths and municipality tick positions for all party panels. */
export function computePlacesByPartyLayout(panels: readonly PlacesByPartyPanelGeomInput[]): PlacesByPartyLayout {
	let maxVal = 0;
	for (const panel of panels) {
		if (panel.municipalityValue !== null && panel.municipalityValue > maxVal) {
			maxVal = panel.municipalityValue;
		}
		for (const v of panel.referenceValues) {
			if (v > maxVal) maxVal = v;
		}
		for (const v of panel.placeValues) {
			if (v > maxVal) maxVal = v;
		}
	}

	const barScaleMax = choosePlacesBarScaleMax(maxVal);

	return {
		barScaleMax,
		panels: panels.map((panel) => {
			const muniPct = panel.municipalityValue !== null ? toBarPct(panel.municipalityValue, barScaleMax) : null;
			return {
				id: panel.id,
				municipalityBarPct: muniPct,
				municipalityTickPct: muniPct,
				referenceBarPcts: panel.referenceValues.map((v) => toBarPct(v, barScaleMax)),
				placeBarPcts: panel.placeValues.map((v) => toBarPct(v, barScaleMax)),
			};
		}),
	};
}

/** Generate exact pure-CSS :has() rules switching party panels without JavaScript. */
export function buildPlacesByPartyStateCss(panelCount: number): string {
	if (panelCount <= 1) return "";
	const rules: string[] = [];
	for (let i = 0; i < panelCount; i++) {
		rules.push(
			`.pbp-root:has([data-pbp-radio="${i}"]:checked) [data-pbp-panel]:not([data-pbp-panel="${i}"]){display:none}`,
		);
	}
	return rules.join("\n");
}
