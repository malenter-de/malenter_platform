// Pure SVG geometry engine for "So verschieden haben die Orte gewählt"
// (horizontal dot strip per party with municipality reference stroke and
// per-place selected overlays).
// Permitted by scripts/check-no-arithmetic.mjs solely to compute visual
// coordinates, shared percent scale, deterministic vertical dot offsets so
// coinciding dots stay countable, and non-overlapping selected value labels.
// Never reads raw vote/share API fields or imports api/client.ts.

export interface StripDotInput {
	readonly placeSlug: string;
	readonly placeName: string;
	readonly value: number;
	readonly shareText: string;
	readonly ariaLabel: string;
}

export interface StripRowInput {
	readonly id: string;
	readonly shortName: string;
	readonly fullName: string;
	readonly colourClass: string;
	readonly municipalityValue: number | null;
	readonly municipalityShareText: string | null;
	readonly dots: readonly StripDotInput[];
}

export interface PlacesStripLayoutOptions {
	readonly mode: "wide" | "narrow";
	readonly width: number;
}

export interface LayoutStripDot {
	readonly placeSlug: string;
	readonly placeName: string;
	readonly value: number;
	readonly shareText: string;
	readonly cx: number;
	readonly cy: number;
	readonly labelX: number;
	readonly labelY: number;
	readonly ariaLabel: string;
}

export interface LayoutStripRow {
	readonly id: string;
	readonly shortName: string;
	readonly fullName: string;
	readonly nameLines: readonly string[];
	readonly nameLineYs: readonly number[];
	readonly colourClass: string;
	readonly rowCenterY: number;
	readonly nameY: number;
	readonly nameLineStep: number;
	readonly rangeX1: number;
	readonly rangeX2: number;
	readonly hasRange: boolean;
	readonly municipalityX: number | null;
	readonly strokeTop: number;
	readonly strokeBottom: number;
	readonly dots: readonly LayoutStripDot[];
}

export interface LayoutStripOverlayPoint {
	readonly rowId: string;
	readonly colourClass: string;
	readonly cx: number;
	readonly cy: number;
	readonly labelX: number;
	readonly labelY: number;
	readonly shareText: string;
}

export interface LayoutStripOverlay {
	readonly placeSlug: string;
	readonly points: readonly LayoutStripOverlayPoint[];
}

export interface PlacesStripLayout {
	readonly mode: "wide" | "narrow";
	readonly width: number;
	readonly height: number;
	readonly plotLeft: number;
	readonly plotRight: number;
	readonly plotTop: number;
	readonly plotBottom: number;
	readonly axisTickY: number;
	readonly dotR: number;
	readonly selectedR: number;
	readonly hitR: number;
	readonly xMax: number;
	readonly ticks: readonly { readonly value: number; readonly x: number; readonly label: string }[];
	readonly rows: readonly LayoutStripRow[];
	readonly overlays: readonly LayoutStripOverlay[];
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
					: /[ilIjtfr.,:;()\-\s]/.test(ch)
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
		return joined.length > maxChars + 2 ? `${joined.slice(0, maxChars + 1).trimEnd()}…` : joined;
	});
}

function choosePercentScale(maxVal: number, narrow: boolean): { xMax: number; step: number } {
	if (maxVal <= 10) return { xMax: 10, step: narrow ? 5 : 2 };
	if (maxVal <= 20) return { xMax: 20, step: narrow ? 10 : 5 };
	if (maxVal <= 30) return { xMax: 30, step: 10 };
	if (maxVal <= 40) return { xMax: 40, step: 10 };
	if (maxVal <= 50) return { xMax: 50, step: 10 };
	if (maxVal <= 60) return { xMax: 60, step: narrow ? 20 : 10 };
	if (maxVal <= 80) return { xMax: 80, step: 20 };
	return { xMax: 100, step: 20 };
}

/** Compute shared-scale dot strip geometry with countable beeswarm stacking. */
export function computePlacesStripLayout(
	rowsInput: readonly StripRowInput[],
	placeOrder: readonly string[],
	options: PlacesStripLayoutOptions,
): PlacesStripLayout {
	const isWide = options.mode === "wide";
	let maxVal = 0;
	for (const row of rowsInput) {
		if (row.municipalityValue !== null && row.municipalityValue > maxVal) maxVal = row.municipalityValue;
		for (const dot of row.dots) {
			if (dot.value > maxVal) maxVal = dot.value;
		}
	}

	const { xMax, step } = choosePercentScale(maxVal, !isWide);
	const maxNameChars = isWide ? 18 : 11;
	const wrappedNames = rowsInput.map((r) => wrapText(r.shortName, maxNameChars));
	let maxNameUnits = 5;
	for (const lines of wrappedNames) {
		for (const l of lines) {
			const u = weightedUnits(l);
			if (u > maxNameUnits) maxNameUnits = u;
		}
	}

	const nameCharW = isWide ? 8.3 : 7.8;
	const nameColW = round1(
		isWide
			? Math.min(164, Math.max(84, Math.ceil(maxNameUnits * nameCharW) + 8))
			: Math.min(96, Math.max(58, Math.ceil(maxNameUnits * nameCharW) + 6)),
	);
	const plotLeft = round1(nameColW + (isWide ? 16 : 12));
	const plotRight = round1(options.width - (isWide ? 22 : 16));
	const plotWidth = Math.max(60, plotRight - plotLeft);
	const xForValue = (v: number): number => round1(plotLeft + (Math.max(0, Math.min(xMax, v)) / xMax) * plotWidth);

	const dotR = isWide ? 6 : 5;
	const selectedR = isWide ? 8 : 6.6;
	const hitR = isWide ? 13 : 12;
	const minSep = dotR * 1.92;
	const stepY = dotR * 1.68;
	const candidateDys = [0, -stepY, stepY, -2 * stepY, 2 * stepY, -3 * stepY, 3 * stepY, -4 * stepY, 4 * stepY];
	const nameLineStep = isWide ? 18 : 18;
	const labelBand = isWide ? 18 : 20;
	const rowGap = isWide ? 7 : 8;
	const plotTop = 4;
	let cursorY = plotTop;

	const overlayAcc = new Map<string, LayoutStripOverlayPoint[]>(placeOrder.map((slug) => [slug, []]));

	const rows: LayoutStripRow[] = rowsInput.map((row, idx) => {
		const nameLines = wrappedNames[idx];
		const ordered = [...row.dots]
			.map((d) => ({ ...d, cx: xForValue(d.value) }))
			.sort((a, b) => a.cx - b.cx || a.placeSlug.localeCompare(b.placeSlug));

		const placed: Array<{ dot: (typeof ordered)[number]; dy: number }> = [];
		let maxAbsDy = 0;

		for (const dot of ordered) {
			let chosenDy = 0;
			let bestFallbackDy = 0;
			let bestFallbackMinDist = -1;
			let found = false;

			for (const dy of candidateDys) {
				let minDist = Number.POSITIVE_INFINITY;
				for (const other of placed) {
					const dist = Math.hypot(dot.cx - other.dot.cx, dy - other.dy);
					if (dist < minDist) minDist = dist;
				}
				if (minDist >= minSep) {
					chosenDy = dy;
					found = true;
					break;
				}
				if (minDist > bestFallbackMinDist) {
					bestFallbackMinDist = minDist;
					bestFallbackDy = dy;
				}
			}

			const finalDy = found ? chosenDy : bestFallbackDy;
			if (Math.abs(finalDy) > maxAbsDy) maxAbsDy = Math.abs(finalDy);
			placed.push({ dot, dy: finalDy });
		}

		const strokeHalf = round1(Math.max(isWide ? 13 : 11, maxAbsDy + dotR + 2));
		const minNameHalf = nameLines.length > 1 ? 19 : 10;
		const halfBody = Math.max(strokeHalf, minNameHalf);
		const rowCenterY = round1(cursorY + labelBand + halfBody);
		const labelY = round1(rowCenterY - strokeHalf - 6);
		const strokeTop = round1(rowCenterY - strokeHalf);
		const strokeBottom = round1(rowCenterY + strokeHalf);
		const nameY =
			nameLines.length === 1
				? round1(rowCenterY + 5)
				: round1(rowCenterY - ((nameLines.length - 1) * nameLineStep) / 2 + 5);
		const nameLineYs = nameLines.map((_, lineIdx) => round1(nameY + lineIdx * nameLineStep));
		cursorY = round1(rowCenterY + halfBody + rowGap);

		let minX = Number.POSITIVE_INFINITY;
		let maxX = Number.NEGATIVE_INFINITY;
		const layoutDots: LayoutStripDot[] = placed.map(({ dot, dy }) => {
			const cy = round1(rowCenterY + dy);
			if (dot.cx < minX) minX = dot.cx;
			if (dot.cx > maxX) maxX = dot.cx;
			const halfLabelW = Math.ceil((weightedUnits(dot.shareText) * (isWide ? 7.6 : 7.8)) / 2) + 3;
			const labelX = round1(Math.max(plotLeft + halfLabelW, Math.min(options.width - halfLabelW - 2, dot.cx)));

			const overlayList = overlayAcc.get(dot.placeSlug);
			if (overlayList) {
				overlayList.push({
					rowId: row.id,
					colourClass: row.colourClass,
					cx: dot.cx,
					cy,
					labelX,
					labelY,
					shareText: dot.shareText,
				});
			}

			return {
				placeSlug: dot.placeSlug,
				placeName: dot.placeName,
				value: dot.value,
				shareText: dot.shareText,
				cx: dot.cx,
				cy,
				labelX,
				labelY,
				ariaLabel: dot.ariaLabel,
			};
		});

		const hasRange = layoutDots.length >= 2 && maxX > minX;
		const municipalityX = row.municipalityValue !== null ? xForValue(row.municipalityValue) : null;

		return {
			id: row.id,
			shortName: row.shortName,
			fullName: row.fullName,
			nameLines,
			nameLineYs,
			colourClass: row.colourClass,
			rowCenterY,
			nameY,
			nameLineStep,
			rangeX1: hasRange ? minX : 0,
			rangeX2: hasRange ? maxX : 0,
			hasRange,
			municipalityX,
			strokeTop,
			strokeBottom,
			dots: layoutDots,
		};
	});

	const plotBottom = round1(cursorY - 2);
	const axisTickY = round1(plotBottom + 20);
	const height = round1(axisTickY + 8);

	const ticks: { value: number; x: number; label: string }[] = [];
	for (let v = 0; v <= xMax; v += step) {
		const isLast = v === xMax;
		ticks.push({ value: v, x: xForValue(v), label: isLast ? `${v} %` : `${v}` });
	}
	if (ticks[ticks.length - 1]?.value !== xMax) {
		ticks.push({ value: xMax, x: xForValue(xMax), label: `${xMax} %` });
	}

	const overlays: LayoutStripOverlay[] = placeOrder.map((slug) => ({
		placeSlug: slug,
		points: overlayAcc.get(slug) ?? [],
	}));

	return {
		mode: options.mode,
		width: options.width,
		height,
		plotLeft,
		plotRight,
		plotTop,
		plotBottom,
		axisTickY,
		dotR,
		selectedR,
		hitR,
		xMax,
		ticks,
		rows,
		overlays,
	};
}
