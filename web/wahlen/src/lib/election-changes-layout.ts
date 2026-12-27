// Pure SVG geometry engine for "Gewinne und Verluste gegenüber <year>"
// (horizontal diverging bars for one election on /wahl/<slug>/).
// Permitted by scripts/check-no-arithmetic.mjs solely to compute visual
// coordinates, symmetric axis ticks, bar paths, and non-overlapping labels.
// Never reads raw vote/share API fields or imports api/client.ts.

export type ElectionChangeStatus = "value" | "votes_only" | "new" | "not_stated";

export interface ElectionChangeRowInput {
	readonly id: string;
	readonly shortName: string;
	readonly fullName: string;
	readonly colourClass: string;
	readonly value: number | null;
	readonly primaryText: string;
	readonly secondaryText: string;
	readonly status: ElectionChangeStatus;
	readonly statusWord: string;
	readonly ariaLabel: string;
}

export interface ElectionChangesLayoutOptions {
	readonly mode: "wide" | "narrow";
	readonly width: number;
	readonly scaleMode: "points" | "count";
	readonly unitLabel: string;
	readonly formatTick: (value: number) => string;
}

export interface LayoutElectionChangeRow {
	readonly id: string;
	readonly shortName: string;
	readonly fullName: string;
	readonly nameLines: readonly string[];
	readonly nameLineYs: readonly number[];
	readonly colourClass: string;
	readonly status: ElectionChangeStatus;
	readonly statusWord: string;
	readonly value: number | null;
	readonly primaryText: string;
	readonly secondaryText: string;
	readonly isZeroValue: boolean;
	readonly isPositive: boolean;
	readonly barPath: string;
	readonly barCenterY: number;
	readonly barTop: number;
	readonly barHeight: number;
	readonly nameX: number;
	readonly nameY: number;
	readonly nameLineStep: number;
	readonly valueX: number;
	readonly valueY: number;
	readonly secondaryX: number;
	readonly secondaryY: number;
	readonly valueAnchor: "start" | "end" | "middle";
	readonly stackedHeader: boolean;
	readonly stackedValue: boolean;
	readonly statusPillX: number;
	readonly statusPillY: number;
	readonly statusPillW: number;
	readonly statusPillH: number;
	readonly ariaLabel: string;
}

export interface ElectionChangesLayout {
	readonly mode: "wide" | "narrow";
	readonly width: number;
	readonly height: number;
	readonly plotTop: number;
	readonly plotBottom: number;
	readonly barLeft: number;
	readonly barRight: number;
	readonly midX: number;
	readonly zeroBarX: number;
	readonly zeroBarW: number;
	readonly dirLostX: number;
	readonly dirGainedX: number;
	readonly axisTickY: number;
	readonly dirLabelY: number;
	readonly yMax: number;
	readonly ticks: readonly {
		readonly value: number;
		readonly x: number;
		readonly label: string;
		readonly anchor: "start" | "middle" | "end";
	}[];
	readonly rows: readonly LayoutElectionChangeRow[];
}

function round1(n: number): number {
	return Math.round(n * 10) / 10;
}

function weightedUnits(text: string): number {
	let units = 0;
	for (const ch of text) {
		units +=
			ch === "W" || ch === "M" || ch === "%"
				? 1.48
				: /[A-ZÄÖÜ]/.test(ch)
					? 1.22
					: /[ilIjtfr.,:;()\-\s·+]/.test(ch)
						? 0.56
						: /[mw]/.test(ch)
							? 1.28
							: 0.98;
	}
	return units;
}

function wrapText(text: string, maxChars: number): readonly string[] {
	if (text.length <= maxChars) return [text];
	const tokens = text.match(/[^-\s]+-?/g) ?? [text];
	if (tokens.length <= 1) return [text.length > maxChars ? `${text.slice(0, maxChars - 1)}…` : text];
	const join = (items: readonly string[]) => {
		let out = items[0] ?? "";
		for (let i = 1; i < items.length; i++) out += out.endsWith("-") ? items[i] : ` ${items[i]}`;
		return out;
	};
	const lines: string[][] = [[tokens[0]]];
	for (let i = 1; i < tokens.length; i++) {
		const cur = lines[lines.length - 1];
		const cand = join([...cur, tokens[i]]);
		if (cand.length <= maxChars || lines.length >= 2) cur.push(tokens[i]);
		else lines.push([tokens[i]]);
	}
	return lines.map((items) => {
		const joined = join(items);
		return joined.length > maxChars + 3 ? `${joined.slice(0, maxChars + 2).trimEnd()}…` : joined;
	});
}

function chooseSymmetricPointsScale(maxAbs: number): { maxVal: number; step: number } {
	const t = Math.max(maxAbs, 1);
	if (t <= 2) return { maxVal: 2, step: 1 };
	if (t <= 4) return { maxVal: 4, step: 2 };
	if (t <= 6) return { maxVal: 6, step: 3 };
	if (t <= 10) return { maxVal: 10, step: 5 };
	if (t <= 12) return { maxVal: 12, step: 6 };
	if (t <= 15) return { maxVal: 15, step: 5 };
	if (t <= 20) return { maxVal: 20, step: 10 };
	if (t <= 25) return { maxVal: 25, step: 5 };
	if (t <= 30) return { maxVal: 30, step: 10 };
	if (t <= 40) return { maxVal: 40, step: 20 };
	const maxVal = Math.ceil(t / 10) * 10;
	return { maxVal, step: Math.ceil(maxVal / 2 / 5) * 5 };
}

function chooseSymmetricCountScale(maxAbs: number): { maxVal: number; step: number } {
	const t = Math.max(maxAbs, 5);
	const mag = 10 ** Math.floor(Math.log10(t));
	const norm = t / mag;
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
	const maxVal = Math.max(5, Math.round(mult * mag));
	const step = maxVal / 2;
	return { maxVal, step };
}

function buildHorizontalBarPath(midX: number, top: number, barW: number, barH: number, positive: boolean): string {
	const r = round1(Math.min(4, barH / 2, barW));
	const bot = round1(top + barH);
	if (positive) {
		const right = round1(midX + barW);
		return `M${midX} ${top}H${round1(right - r)}Q${right} ${top} ${right} ${round1(top + r)}V${round1(bot - r)}Q${right} ${bot} ${round1(right - r)} ${bot}H${midX}Z`;
	}
	const left = round1(midX - barW);
	return `M${midX} ${top}H${round1(left + r)}Q${left} ${top} ${left} ${round1(top + r)}V${round1(bot - r)}Q${left} ${bot} ${round1(left + r)} ${bot}H${midX}Z`;
}

function buildAxisTicks(
	maxVal: number,
	step: number,
	midX: number,
	halfSpan: number,
	unitLabel: string,
	formatTick: (value: number) => string,
	narrow: boolean,
) {
	const rawVals: number[] = [];
	if (narrow || step <= 0) {
		rawVals.push(-maxVal, 0, maxVal);
	} else {
		const countPerSide = Math.round(maxVal / step);
		if (countPerSide <= 2) {
			for (let k = -countPerSide; k <= countPerSide; k++) rawVals.push(k * step);
		} else {
			rawVals.push(-maxVal, -Math.round(maxVal / 2), 0, Math.round(maxVal / 2), maxVal);
		}
	}
	const unique = [...new Set(rawVals)].sort((a, b) => a - b);
	return unique.map((v, idx) => {
		const x = round1(midX + (v / maxVal) * halfSpan);
		const base = formatTick(v);
		const label = idx === unique.length - 1 && unitLabel ? `${base} ${unitLabel}` : base;
		const anchor: "start" | "middle" | "end" =
			narrow && idx === 0 ? "start" : narrow && idx === unique.length - 1 ? "end" : "middle";
		return { value: v, x, label, anchor };
	});
}

/** Compute horizontal diverging-bar geometry for one election (wide or narrow). */
export function computeElectionChangesLayout(
	rowsInput: readonly ElectionChangeRowInput[],
	options: ElectionChangesLayoutOptions,
): ElectionChangesLayout {
	let maxAbs = 0;
	for (const r of rowsInput) {
		if (r.status === "value" && r.value !== null) {
			const a = Math.abs(r.value);
			if (a > maxAbs) maxAbs = a;
		}
	}

	const { maxVal, step } =
		options.scaleMode === "points" ? chooseSymmetricPointsScale(maxAbs) : chooseSymmetricCountScale(maxAbs);

	if (options.mode === "narrow") {
		return computeNarrowLayout(rowsInput, options, maxVal, step);
	}
	return computeWideLayout(rowsInput, options, maxVal, step);
}

function computeWideLayout(
	rowsInput: readonly ElectionChangeRowInput[],
	options: ElectionChangesLayoutOptions,
	maxVal: number,
	step: number,
): ElectionChangesLayout {
	const maxNameChars = 19;
	const wrappedNames = rowsInput.map((r) => wrapText(r.shortName, maxNameChars));
	let maxNameUnits = 6;
	for (const lines of wrappedNames) {
		for (const l of lines) {
			const u = weightedUnits(l);
			if (u > maxNameUnits) maxNameUnits = u;
		}
	}
	const nameColW = round1(Math.min(176, Math.max(82, Math.ceil(maxNameUnits * 8.4) + 10)));
	const gapAfterName = 14;
	const rightEdgePad = 10;
	const charW = 7.9;
	const subCharW = 7.2;

	let maxInlineSideW = 68;
	let maxStackedSideW = 64;
	for (const r of rowsInput) {
		if (r.status !== "value" || r.value === null) continue;
		const pW = Math.ceil(weightedUnits(r.primaryText) * charW);
		const sW = r.secondaryText ? Math.ceil(weightedUnits(r.secondaryText) * subCharW) : 0;
		const inlineW = pW + (sW > 0 ? 7 + sW : 0) + 12;
		const stackedW = Math.max(pW, sW) + 12;
		if (inlineW > maxInlineSideW) maxInlineSideW = inlineW;
		if (stackedW > maxStackedSideW) maxStackedSideW = stackedW;
	}

	const availZone = options.width - nameColW - gapAfterName - rightEdgePad;
	const stackedValue = availZone - 2 * maxInlineSideW < 180;
	const sidePad = stackedValue ? maxStackedSideW : maxInlineSideW;
	const barLeft = round1(nameColW + gapAfterName + sidePad);
	const barRight = round1(Math.max(barLeft + 120, options.width - rightEdgePad - sidePad));
	const midX = round1((barLeft + barRight) / 2);
	const halfSpan = Math.max(40, (barRight - barLeft) / 2);

	const plotTop = 6;
	const barH = 18;
	const nameLineStep = 18;
	let cursorY = plotTop;

	const rows: LayoutElectionChangeRow[] = rowsInput.map((r, idx) => {
		const nameLines = wrappedNames[idx];
		const rowH = Math.max(40, nameLines.length > 1 || stackedValue ? 46 : 40);
		const barCenterY = round1(cursorY + rowH / 2);
		const barTop = round1(barCenterY - barH / 2);
		cursorY += rowH;

		const nameY =
			nameLines.length === 1
				? round1(barCenterY + 5)
				: round1(barCenterY - ((nameLines.length - 1) * nameLineStep) / 2 + 5);
		const nameLineYs = nameLines.map((_, lineIdx) => round1(nameY + lineIdx * nameLineStep));

		if (r.status !== "value" || r.value === null) {
			const pillW = round1(Math.max(42, Math.ceil(weightedUnits(r.statusWord) * 7.8) + 16));
			const pillH = 22;
			return {
				id: r.id,
				shortName: r.shortName,
				fullName: r.fullName,
				nameLines,
				nameLineYs,
				colourClass: r.colourClass,
				status: r.status,
				statusWord: r.statusWord,
				value: null,
				primaryText: "",
				secondaryText: "",
				isZeroValue: false,
				isPositive: true,
				barPath: "",
				barCenterY,
				barTop,
				barHeight: barH,
				nameX: 0,
				nameY,
				nameLineStep,
				valueX: midX,
				valueY: round1(barCenterY + 4.5),
				secondaryX: midX,
				secondaryY: round1(barCenterY + 4.5),
				valueAnchor: "middle",
				stackedHeader: false,
				stackedValue: false,
				statusPillX: round1(midX - pillW / 2),
				statusPillY: round1(barCenterY - pillH / 2),
				statusPillW: pillW,
				statusPillH: pillH,
				ariaLabel: r.ariaLabel,
			};
		}

		const isZeroValue = r.value === 0;
		const isPositive = r.value >= 0;
		const barW = isZeroValue ? 0 : Math.max(3, round1((Math.abs(r.value) / maxVal) * halfSpan));
		const barPath = isZeroValue ? "" : buildHorizontalBarPath(midX, barTop, barW, barH, isPositive);
		const tipX = isZeroValue ? midX : isPositive ? round1(midX + barW) : round1(midX - barW);
		const valueX = isPositive ? round1(tipX + 8) : round1(tipX - 8);
		const valueAnchor = isPositive ? "start" : "end";
		const valueY = stackedValue && r.secondaryText ? round1(barCenterY - 2) : round1(barCenterY + 5);
		const secondaryY = round1(barCenterY + 13);

		return {
			id: r.id,
			shortName: r.shortName,
			fullName: r.fullName,
			nameLines,
			nameLineYs,
			colourClass: r.colourClass,
			status: r.status,
			statusWord: r.statusWord,
			value: r.value,
			primaryText: r.primaryText,
			secondaryText: r.secondaryText,
			isZeroValue,
			isPositive,
			barPath,
			barCenterY,
			barTop,
			barHeight: barH,
			nameX: 0,
			nameY,
			nameLineStep,
			valueX,
			valueY,
			secondaryX: valueX,
			secondaryY,
			valueAnchor,
			stackedHeader: false,
			stackedValue,
			statusPillX: 0,
			statusPillY: 0,
			statusPillW: 0,
			statusPillH: 0,
			ariaLabel: r.ariaLabel,
		};
	});

	const plotBottom = round1(cursorY + 4);
	const axisTickY = round1(plotBottom + 18);
	const dirLabelY = round1(axisTickY + 20);
	const height = round1(dirLabelY + 8);
	const ticks = buildAxisTicks(maxVal, step, midX, halfSpan, options.unitLabel, options.formatTick, false);

	return {
		mode: "wide",
		width: options.width,
		height,
		plotTop,
		plotBottom,
		barLeft,
		barRight,
		midX,
		zeroBarX: round1(midX - 1.5),
		zeroBarW: 3,
		dirLostX: round1(midX - 10),
		dirGainedX: round1(midX + 10),
		axisTickY,
		dirLabelY,
		yMax: maxVal,
		ticks,
		rows,
	};
}

function computeNarrowLayout(
	rowsInput: readonly ElectionChangeRowInput[],
	options: ElectionChangesLayoutOptions,
	maxVal: number,
	step: number,
): ElectionChangesLayout {
	const padX = 12;
	const barLeft = padX;
	const barRight = round1(options.width - padX);
	const midX = round1((barLeft + barRight) / 2);
	const halfSpan = Math.max(40, (barRight - barLeft) / 2);
	const barH = 14;
	const nameLineStep = 19;
	const plotTop = 4;
	let cursorY = plotTop;

	const rows: LayoutElectionChangeRow[] = rowsInput.map((r) => {
		const nameLines = wrapText(r.shortName, 26);
		const fullValText =
			r.status === "value" ? (r.secondaryText ? `${r.primaryText} · ${r.secondaryText}` : r.primaryText) : r.statusWord;
		const lastNameW = Math.ceil(weightedUnits(nameLines[nameLines.length - 1] ?? "") * 8.4);
		const valW = Math.ceil(weightedUnits(fullValText) * 7.8);
		const stackedHeader = nameLines.length > 1 || lastNameW + valW + 14 > options.width - 4;

		const nameY = round1(cursorY + 15);
		const nameLineYs = nameLines.map((_, lineIdx) => round1(nameY + lineIdx * nameLineStep));
		const afterNameY = nameY + (nameLines.length - 1) * nameLineStep;
		const valueY = stackedHeader ? round1(afterNameY + 17) : afterNameY;
		const valueX = stackedHeader ? 2 : round1(options.width - 2);
		const valueAnchor = stackedHeader ? "start" : "end";
		const barTop = round1(valueY + 8);
		const barCenterY = round1(barTop + barH / 2);
		cursorY = round1(barTop + barH + 14);

		if (r.status !== "value" || r.value === null) {
			const pillW = round1(Math.max(40, Math.ceil(weightedUnits(r.statusWord) * 7.6) + 14));
			const pillH = 18;
			return {
				id: r.id,
				shortName: r.shortName,
				fullName: r.fullName,
				nameLines,
				nameLineYs,
				colourClass: r.colourClass,
				status: r.status,
				statusWord: r.statusWord,
				value: null,
				primaryText: "",
				secondaryText: "",
				isZeroValue: false,
				isPositive: true,
				barPath: "",
				barCenterY,
				barTop,
				barHeight: barH,
				nameX: 2,
				nameY,
				nameLineStep,
				valueX,
				valueY,
				secondaryX: valueX,
				secondaryY: valueY,
				valueAnchor,
				stackedHeader,
				stackedValue: false,
				statusPillX: round1(midX - pillW / 2),
				statusPillY: round1(barCenterY - pillH / 2),
				statusPillW: pillW,
				statusPillH: pillH,
				ariaLabel: r.ariaLabel,
			};
		}

		const isZeroValue = r.value === 0;
		const isPositive = r.value >= 0;
		const barW = isZeroValue ? 0 : Math.max(3, round1((Math.abs(r.value) / maxVal) * halfSpan));
		const barPath = isZeroValue ? "" : buildHorizontalBarPath(midX, barTop, barW, barH, isPositive);

		return {
			id: r.id,
			shortName: r.shortName,
			fullName: r.fullName,
			nameLines,
			nameLineYs,
			colourClass: r.colourClass,
			status: r.status,
			statusWord: r.statusWord,
			value: r.value,
			primaryText: r.primaryText,
			secondaryText: r.secondaryText,
			isZeroValue,
			isPositive,
			barPath,
			barCenterY,
			barTop,
			barHeight: barH,
			nameX: 2,
			nameY,
			nameLineStep,
			valueX,
			valueY,
			secondaryX: valueX,
			secondaryY: valueY,
			valueAnchor,
			stackedHeader,
			stackedValue: false,
			statusPillX: 0,
			statusPillY: 0,
			statusPillW: 0,
			statusPillH: 0,
			ariaLabel: r.ariaLabel,
		};
	});

	const plotBottom = round1(cursorY - 2);
	const axisTickY = round1(plotBottom + 18);
	const dirLabelY = round1(axisTickY + 20);
	const height = round1(dirLabelY + 8);
	const ticks = buildAxisTicks(maxVal, step, midX, halfSpan, options.unitLabel, options.formatTick, true);

	return {
		mode: "narrow",
		width: options.width,
		height,
		plotTop,
		plotBottom,
		barLeft,
		barRight,
		midX,
		zeroBarX: round1(midX - 1.5),
		zeroBarW: 3,
		dirLostX: round1(midX - 10),
		dirGainedX: round1(midX + 10),
		axisTickY,
		dirLabelY,
		yMax: maxVal,
		ticks,
		rows,
	};
}
