// Pure SVG geometry engine for "Gewinne und Verluste von Wahl zu Wahl"
// (diverging bar small multiples sharing one symmetric scale across all party
// fields). Computes positions, bar paths, and labels only — never reads raw
// vote/share API fields or imports api/client.ts.

import { thinPositionedTicks } from "./chart-layout.ts";

export type GainsLossesSlotStatus = "value" | "new" | "returned" | "not_stated" | "absent";

export interface GainsLossesBarInput {
	readonly key: string;
	readonly date: string;
	readonly year: string;
	readonly value: number | null;
	readonly valueText: string;
	readonly status: GainsLossesSlotStatus;
	readonly ariaLabel: string;
}

export interface GainsLossesFieldInput {
	readonly id: string;
	readonly partyKey: string;
	readonly label: string;
	readonly colourClass: string;
	readonly bars: readonly GainsLossesBarInput[];
}

export interface GainsLossesLayoutOptions {
	readonly width: number;
	readonly height: number;
	readonly padLeft: number;
	readonly padRight: number;
	readonly padTop: number;
	readonly padBottom: number;
	readonly scaleMode: "points" | "count";
	readonly minTickGap: number;
	readonly formatTick: (value: number) => string;
}

export interface LayoutGainsLossesBar {
	readonly key: string;
	readonly date: string;
	readonly year: string;
	readonly cx: number;
	readonly labelX: number;
	readonly hitX: number;
	readonly hitWidth: number;
	readonly status: GainsLossesSlotStatus;
	readonly value: number | null;
	readonly valueText: string;
	readonly path: string;
	readonly isZeroValue: boolean;
	readonly labelY: number;
	readonly alwaysShowLabel: boolean;
	readonly isExtreme: boolean;
	readonly ariaLabel: string;
}

export interface LayoutGainsLossesField {
	readonly id: string;
	readonly partyKey: string;
	readonly label: string;
	readonly colourClass: string;
	readonly bars: readonly LayoutGainsLossesBar[];
	readonly xTicks: readonly { readonly key: string; readonly year: string; readonly x: number }[];
}

export interface GainsLossesLayout {
	readonly width: number;
	readonly height: number;
	readonly plotLeft: number;
	readonly plotRight: number;
	readonly plotTop: number;
	readonly plotBottom: number;
	readonly zeroY: number;
	readonly yTickLabelX: number;
	readonly yUnitY: number;
	readonly xTickLabelY: number;
	readonly missingLine1Y: number;
	readonly missingLine2Y: number;
	readonly yMax: number;
	readonly showYAxis: boolean;
	readonly yTicks: readonly { readonly value: number; readonly y: number; readonly label: string }[];
	readonly isDense: boolean;
	readonly compactMissingWords: boolean;
	readonly slotWidth: number;
	readonly fields: readonly LayoutGainsLossesField[];
}

const FULL_LABELS_MAX_BARS = 8;

function round1(n: number): number {
	return Math.round(n * 10) / 10;
}

function chooseSymmetricPointsMax(maxAbs: number): number {
	const target = Math.max(maxAbs, 1);
	if (target <= 2) return 2;
	if (target <= 4) return 4;
	if (target <= 5) return 5;
	if (target <= 8) return 8;
	if (target <= 10) return 10;
	if (target <= 12) return 12;
	if (target <= 15) return 15;
	if (target <= 20) return 20;
	if (target <= 25) return 25;
	if (target <= 30) return 30;
	if (target <= 40) return 40;
	return Math.ceil(target / 10) * 10;
}

function chooseSymmetricCountMax(maxAbs: number): number {
	const target = Math.max(maxAbs, 5);
	const mag = 10 ** Math.floor(Math.log10(target));
	const norm = target / mag;
	const mult =
		norm <= 1
			? 1
			: norm <= 1.2
				? 1.2
				: norm <= 1.5
					? 1.5
					: norm <= 2
						? 2
						: norm <= 2.5
							? 2.5
							: norm <= 3
								? 3
								: norm <= 4
									? 4
									: norm <= 5
										? 5
										: norm <= 6
											? 6
											: norm <= 8
												? 8
												: 10;
	return Math.max(5, Math.round(mult * mag));
}

function buildRoundedBarPath(cx: number, zeroY: number, height: number, width: number, positive: boolean): string {
	const x0 = round1(cx - width / 2);
	const x1 = round1(cx + width / 2);
	const r = round1(Math.min(3.5, height, width / 2));
	if (positive) {
		const top = round1(zeroY - height);
		return `M${x0} ${zeroY}V${round1(top + r)}Q${x0} ${top} ${round1(x0 + r)} ${top}H${round1(x1 - r)}Q${x1} ${top} ${x1} ${round1(top + r)}V${zeroY}Z`;
	}
	const bottom = round1(zeroY + height);
	return `M${x0} ${zeroY}V${round1(bottom - r)}Q${x0} ${bottom} ${round1(x0 + r)} ${bottom}H${round1(x1 - r)}Q${x1} ${bottom} ${x1} ${round1(bottom - r)}V${zeroY}Z`;
}

/** Compute shared-scale SVG layout for all party fields in GainsLossesChart. */
export function computeGainsLossesLayout(
	fieldsInput: readonly GainsLossesFieldInput[],
	options: GainsLossesLayoutOptions,
): GainsLossesLayout {
	let maxAbs = 0;
	let maxValueChars = 4;
	let maxBars = 0;

	for (const field of fieldsInput) {
		if (field.bars.length > maxBars) maxBars = field.bars.length;
		for (const bar of field.bars) {
			if (bar.status === "value" && bar.value !== null) {
				const abs = Math.abs(bar.value);
				if (abs > maxAbs) maxAbs = abs;
				if (bar.valueText.length > maxValueChars) maxValueChars = bar.valueText.length;
			}
		}
	}

	const yMax = options.scaleMode === "points" ? chooseSymmetricPointsMax(maxAbs) : chooseSymmetricCountMax(maxAbs);
	// Values wider than their slot cannot all be printed, however few elections there are.
	const fullSlotWidth = (options.width - 12) / Math.max(1, maxBars);
	const isDense = maxBars > FULL_LABELS_MAX_BARS || maxValueChars * 7.6 > fullSlotWidth;
	const showYAxis = isDense;

	const tickLabels = [options.formatTick(yMax), options.formatTick(0), options.formatTick(-yMax)];
	const maxTickChars = Math.max(...tickLabels.map((s) => s.length));
	const padLeft = showYAxis ? Math.max(options.padLeft, Math.ceil(maxTickChars * 8.6 + 14)) : 6;
	const padRight = showYAxis ? options.padRight : 6;
	const plotLeft = padLeft;
	const plotRight = options.width - padRight;
	const plotWidth = Math.max(20, plotRight - plotLeft);
	const slotWidth = plotWidth / Math.max(1, maxBars);
	const compactMissingWords = !isDense && slotWidth < 50;
	const neededLabelWidth = maxValueChars * 9.2 + 10;

	const padTop = isDense ? Math.max(options.padTop, 56) : Math.max(options.padTop, 26);
	const padBottom = isDense ? Math.max(options.padBottom, 58) : Math.max(options.padBottom, 36);
	const finalHeight = Math.max(options.height, padTop + (isDense ? 92 : 98) + padBottom);
	const plotTop = padTop;
	const plotBottom = round1(finalHeight - padBottom);
	const zeroY = round1((plotTop + plotBottom) / 2);
	const halfPlot = Math.max(10, (plotBottom - plotTop) / 2);
	const xTickLabelY = round1(finalHeight - 6);
	const yUnitY = 13;

	const yTicks = showYAxis
		? [
				{ value: yMax, y: plotTop, label: tickLabels[0] },
				{ value: 0, y: zeroY, label: tickLabels[1] },
				{ value: -yMax, y: plotBottom, label: tickLabels[2] },
			]
		: [];

	const fields: LayoutGainsLossesField[] = fieldsInput.map((field) => {
		const n = field.bars.length;
		const localSlot = plotWidth / Math.max(1, n);
		const localBarW = round1(Math.max(4, Math.min(24, localSlot * 0.56)));

		let maxGainIdx = -1;
		let maxGainVal = 0;
		let maxLossIdx = -1;
		let maxLossVal = 0;
		for (let i = 0; i < n; i++) {
			const b = field.bars[i];
			if (b.status !== "value" || b.value === null) continue;
			if (b.value > maxGainVal) {
				maxGainVal = b.value;
				maxGainIdx = i;
			}
			if (b.value < maxLossVal) {
				maxLossVal = b.value;
				maxLossIdx = i;
			}
		}

		const cxs = field.bars.map((_, i) => round1(plotLeft + localSlot * (i + 0.5)));
		const clampLabelX = (cx: number, valueText: string): number => {
			if (!isDense) return cx;
			const halfW = valueText.length * 4.7 + 3;
			return round1(Math.max(plotLeft + halfW + 2, Math.min(options.width - halfW - 2, cx)));
		};
		const baseLabelY = (bar: GainsLossesBarInput): number => {
			if (bar.status !== "value" || bar.value === null || bar.value === 0) {
				return round1(zeroY - 7);
			}
			const h = Math.max(2, round1((Math.abs(bar.value) / yMax) * halfPlot));
			return bar.value > 0 ? round1(zeroY - h - 6) : round1(zeroY + h + 15);
		};

		const maxGainBaseY = maxGainIdx >= 0 ? baseLabelY(field.bars[maxGainIdx]) : plotTop;
		const maxLossBaseY = maxLossIdx >= 0 ? baseLabelY(field.bars[maxLossIdx]) : plotBottom;
		const maxGainLabelX = maxGainIdx >= 0 ? clampLabelX(cxs[maxGainIdx], field.bars[maxGainIdx].valueText) : 0;
		const maxLossLabelX = maxLossIdx >= 0 ? clampLabelX(cxs[maxLossIdx], field.bars[maxLossIdx].valueText) : 0;

		const bars: LayoutGainsLossesBar[] = field.bars.map((bar, i) => {
			const cx = cxs[i];
			const hitX = round1(plotLeft + i * localSlot);
			const nextEdge = round1(plotLeft + (i + 1) * localSlot);
			const hitWidth = round1(Math.max(1, nextEdge - hitX));
			const isMaxGain = i === maxGainIdx;
			const isMaxLoss = i === maxLossIdx;
			const isExtreme = isMaxGain || isMaxLoss;
			const alwaysShowLabel = bar.status === "value" && (!isDense || isExtreme);

			if (bar.status !== "value" || bar.value === null) {
				return {
					key: bar.key,
					date: bar.date,
					year: bar.year,
					cx,
					labelX: cx,
					hitX,
					hitWidth,
					status: bar.status,
					value: null,
					valueText: bar.valueText,
					path: "",
					isZeroValue: false,
					labelY: round1(zeroY - 7),
					alwaysShowLabel: false,
					isExtreme: false,
					ariaLabel: bar.ariaLabel,
				};
			}

			const isZeroValue = bar.value === 0;
			const positive = bar.value >= 0;
			const h = isZeroValue ? 0 : Math.max(2, round1((Math.abs(bar.value) / yMax) * halfPlot));
			const path = isZeroValue ? "" : buildRoundedBarPath(cx, zeroY, h, localBarW, positive);
			const labelX = clampLabelX(cx, bar.valueText);
			let labelY = baseLabelY(bar);

			// In dense mode, keep any chosen-year label clear of BOTH visible extreme labels,
			// the Y-axis unit above (yUnitY=13), and the X-axis year ticks below.
			if (isDense && !isExtreme) {
				const minVerticalSep = 22;
				const hitsMaxGain =
					maxGainIdx >= 0 &&
					Math.abs(labelX - maxGainLabelX) < neededLabelWidth &&
					Math.abs(labelY - maxGainBaseY) < minVerticalSep;
				const hitsMaxLoss =
					maxLossIdx >= 0 &&
					Math.abs(labelX - maxLossLabelX) < neededLabelWidth &&
					Math.abs(labelY - maxLossBaseY) < minVerticalSep;

				if (hitsMaxGain) {
					const aboveY = round1(Math.min(labelY, maxGainBaseY) - minVerticalSep);
					if (aboveY >= yUnitY + 20) {
						labelY = aboveY;
					} else {
						labelY = round1(Math.min(xTickLabelY - 20, zeroY + 20));
					}
				}
				if (hitsMaxLoss) {
					const belowY = round1(Math.max(labelY, maxLossBaseY) + minVerticalSep);
					if (belowY <= xTickLabelY - 20) {
						labelY = belowY;
					} else {
						labelY = round1(Math.max(yUnitY + 20, zeroY - 12));
					}
				}
			}

			return {
				key: bar.key,
				date: bar.date,
				year: bar.year,
				cx,
				labelX,
				hitX,
				hitWidth,
				status: bar.status,
				value: bar.value,
				valueText: bar.valueText,
				path,
				isZeroValue,
				labelY,
				alwaysShowLabel,
				isExtreme,
				ariaLabel: bar.ariaLabel,
			};
		});

		const xTicks = isDense
			? thinPositionedTicks(
					bars.map((b) => ({ key: b.key, year: b.year, x: b.cx })),
					options.minTickGap,
				)
			: bars.map((b) => ({ key: b.key, year: b.year, x: b.cx }));

		return {
			id: field.id,
			partyKey: field.partyKey,
			label: field.label,
			colourClass: field.colourClass,
			bars,
			xTicks,
		};
	});

	return {
		width: options.width,
		height: finalHeight,
		plotLeft,
		plotRight,
		plotTop,
		plotBottom,
		zeroY,
		yTickLabelX: round1(plotLeft - 6),
		yUnitY,
		xTickLabelY,
		missingLine1Y: round1(zeroY - 26),
		missingLine2Y: round1(zeroY - 6),
		yMax,
		showYAxis,
		yTicks,
		isDense,
		compactMissingWords,
		slotWidth: round1(slotWidth),
		fields,
	};
}
