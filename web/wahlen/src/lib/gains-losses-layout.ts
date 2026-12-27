// Pure SVG geometry engine for GainsLossesChart.svelte ("Gewinne und Verluste
// von Wahl zu Wahl"). Permitted by scripts/check-no-arithmetic.mjs solely to
// compute shared symmetric Y-axis scales, diverging bar paths, thinned X-axis
// year ticks, and non-overlapping bar value positions. Never reads API figure
// fields (votes, share_percent, entitled) or imports the read-API client.

import { thinPositionedTicks } from "./chart-layout.ts";

export type GainsLossesSlotStatus = "value" | "new" | "not_stated" | "absent";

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
	readonly yTicks: readonly { readonly value: number; readonly y: number; readonly label: string }[];
	readonly isDense: boolean;
	readonly compactMissingWords: boolean;
	readonly slotWidth: number;
	readonly fields: readonly LayoutGainsLossesField[];
}

function round1(n: number): number {
	return Math.round(n * 10) / 10;
}

function chooseSymmetricYMax(maxAbs: number, mode: "points" | "count"): number {
	if (mode === "points") {
		if (maxAbs <= 2) return 2;
		if (maxAbs <= 4) return 4;
		if (maxAbs <= 5) return 5;
		if (maxAbs <= 8) return 8;
		if (maxAbs <= 10) return 10;
		if (maxAbs <= 12) return 12;
		if (maxAbs <= 15) return 15;
		if (maxAbs <= 20) return 20;
		return Math.ceil(maxAbs / 5) * 5;
	}
	const ceiling = Math.max(maxAbs, 5);
	const mag = 10 ** Math.floor(Math.log10(ceiling));
	const norm = ceiling / mag;
	const mult =
		norm <= 1
			? 1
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

	const yMax = chooseSymmetricYMax(maxAbs, options.scaleMode);
	const tickLabels = [options.formatTick(yMax), options.formatTick(0), options.formatTick(-yMax)];
	let maxTickChars = 0;
	for (const lbl of tickLabels) {
		if (lbl.length > maxTickChars) maxTickChars = lbl.length;
	}

	const padLeft = Math.max(options.padLeft, Math.ceil(maxTickChars * 7.2 + 12));
	const plotLeft = padLeft;
	const plotRight = options.width - options.padRight;
	const plotWidth = Math.max(20, plotRight - plotLeft);
	const slotWidth = plotWidth / Math.max(1, maxBars);
	const neededLabelWidth = maxValueChars * 7.2 + 6;
	const isDense = maxBars > 1 && slotWidth < neededLabelWidth;
	const compactMissingWords = slotWidth < 46;

	const padTop = isDense ? Math.max(options.padTop, 36) : options.padTop;
	const padBottom = isDense ? Math.max(options.padBottom, 48) : options.padBottom;
	const finalHeight = Math.max(options.height, padTop + 96 + padBottom);
	const plotTop = padTop;
	const plotBottom = round1(finalHeight - padBottom);
	const zeroY = round1((plotTop + plotBottom) / 2);
	const halfPlot = Math.max(10, (plotBottom - plotTop) / 2);
	const xTickLabelY = round1(finalHeight - 6);
	const barWidth = round1(Math.max(4, Math.min(22, slotWidth * 0.56)));

	const yTicks = [
		{ value: yMax, y: plotTop, label: tickLabels[0] },
		{ value: 0, y: zeroY, label: tickLabels[1] },
		{ value: -yMax, y: plotBottom, label: tickLabels[2] },
	];

	const fields: LayoutGainsLossesField[] = fieldsInput.map((field) => {
		const n = field.bars.length;
		const localSlot = plotWidth / Math.max(1, n);
		const localBarW = round1(Math.max(4, Math.min(22, localSlot * 0.56)));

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
		const baseLabelY = (bar: GainsLossesBarInput): { path: string; labelY: number; isZeroValue: boolean } => {
			if (bar.status !== "value" || bar.value === null) {
				return { path: "", labelY: round1(zeroY - 6), isZeroValue: false };
			}
			if (bar.value === 0) {
				return { path: "", labelY: round1(zeroY - 6), isZeroValue: true };
			}
			const h = Math.max(2, round1((Math.abs(bar.value) / yMax) * halfPlot));
			const positive = bar.value > 0;
			const cx = 0; // replaced below
			void cx;
			return {
				path: "",
				labelY: positive ? round1(zeroY - h - 5) : round1(zeroY + h + 13),
				isZeroValue: false,
			};
		};

		const maxGainBaseY = maxGainIdx >= 0 ? baseLabelY(field.bars[maxGainIdx]).labelY : plotTop;
		const maxLossBaseY = maxLossIdx >= 0 ? baseLabelY(field.bars[maxLossIdx]).labelY : plotBottom;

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
					hitX,
					hitWidth,
					status: bar.status,
					value: null,
					valueText: bar.valueText,
					path: "",
					isZeroValue: false,
					labelY: round1(zeroY - 6),
					alwaysShowLabel: false,
					isExtreme: false,
					ariaLabel: bar.ariaLabel,
				};
			}

			const isZeroValue = bar.value === 0;
			const positive = bar.value >= 0;
			const h = isZeroValue ? 0 : Math.max(2, round1((Math.abs(bar.value) / yMax) * halfPlot));
			const path = isZeroValue ? "" : buildRoundedBarPath(cx, zeroY, h, localBarW, positive);
			let labelY = isZeroValue ? round1(zeroY - 6) : positive ? round1(zeroY - h - 5) : round1(zeroY + h + 13);

			// In dense mode, ensure a chosen-year label never collides with the visible extreme label on the same side.
			if (isDense && !isExtreme) {
				if (positive && maxGainIdx >= 0 && Math.abs(cx - cxs[maxGainIdx]) < neededLabelWidth) {
					if (Math.abs(labelY - maxGainBaseY) < 13) {
						labelY = round1(Math.max(12, Math.min(labelY, maxGainBaseY) - 13));
					}
				} else if (!positive && maxLossIdx >= 0 && Math.abs(cx - cxs[maxLossIdx]) < neededLabelWidth) {
					if (Math.abs(labelY - maxLossBaseY) < 13) {
						labelY = round1(Math.min(xTickLabelY - 12, Math.max(labelY, maxLossBaseY) + 13));
					}
				}
			}

			return {
				key: bar.key,
				date: bar.date,
				year: bar.year,
				cx,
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

		const xTicks = thinPositionedTicks(
			bars.map((b) => ({ key: b.key, year: b.year, x: b.cx })),
			options.minTickGap,
		);

		return {
			id: field.id,
			partyKey: field.partyKey,
			label: field.label,
			colourClass: field.colourClass,
			bars,
			xTicks,
		};
	});

	void barWidth;
	return {
		width: options.width,
		height: finalHeight,
		plotLeft,
		plotRight,
		plotTop,
		plotBottom,
		zeroY,
		yTickLabelX: round1(plotLeft - 6),
		yUnitY: round1(plotTop - 16),
		xTickLabelY,
		missingLine1Y: round1(zeroY - 20),
		missingLine2Y: round1(zeroY - 5),
		yMax,
		yTicks,
		isDense,
		compactMissingWords,
		slotWidth: round1(slotWidth),
		fields,
	};
}
