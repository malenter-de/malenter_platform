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
	readonly defaultPlaceSlug?: string;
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
	readonly hitPath: string;
	readonly isInitialTabStop: boolean;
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
	readonly focusR: number;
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

type Pt = readonly [number, number];

/** Clip a convex polygon to an axis-aligned rectangle [x0, x1] x [y0, y1]. */
function clipPolyToRect(poly: readonly Pt[], x0: number, x1: number, y0: number, y1: number): Pt[] {
	const clipEdge = (pts: readonly Pt[], inside: (p: Pt) => boolean, intersect: (a: Pt, b: Pt) => Pt): Pt[] => {
		if (pts.length === 0) return [];
		const out: Pt[] = [];
		for (let i = 0; i < pts.length; i++) {
			const cur = pts[i];
			const prev = pts[(i + pts.length - 1) % pts.length];
			const curIn = inside(cur);
			const prevIn = inside(prev);
			if (curIn) {
				if (!prevIn) out.push(intersect(prev, cur));
				out.push(cur);
			} else if (prevIn) {
				out.push(intersect(prev, cur));
			}
		}
		return out;
	};

	const lerpX = (a: Pt, b: Pt, x: number): Pt => {
		const t = b[0] === a[0] ? 0 : (x - a[0]) / (b[0] - a[0]);
		return [x, a[1] + t * (b[1] - a[1])];
	};
	const lerpY = (a: Pt, b: Pt, y: number): Pt => {
		const t = b[1] === a[1] ? 0 : (y - a[1]) / (b[1] - a[1]);
		return [a[0] + t * (b[0] - a[0]), y];
	};

	let cur = [...poly];
	cur = clipEdge(
		cur,
		(p) => p[0] >= x0,
		(a, b) => lerpX(a, b, x0),
	);
	cur = clipEdge(
		cur,
		(p) => p[0] <= x1,
		(a, b) => lerpX(a, b, x1),
	);
	cur = clipEdge(
		cur,
		(p) => p[1] >= y0,
		(a, b) => lerpY(a, b, y0),
	);
	cur = clipEdge(
		cur,
		(p) => p[1] <= y1,
		(a, b) => lerpY(a, b, y1),
	);
	return cur;
}

function buildDiscPolygon(cx: number, cy: number, r: number, sides = 12): Pt[] {
	const pts: Pt[] = [];
	for (let i = 0; i < sides; i++) {
		const a = (2 * Math.PI * i) / sides;
		pts.push([cx + r * Math.cos(a), cy + r * Math.sin(a)]);
	}
	return pts;
}

/**
 * Build an even-odd hit path covering the row's full height (>= 44 px rendered)
 * and >= 24 px rendered width around (cx, cy), with pairwise-disjoint circular
 * cutouts over every earlier dot's visible disc so tapping any visible dot
 * centre always selects that exact place.
 */
function buildDotHitPath(
	cx: number,
	hitHalfW: number,
	bandTop: number,
	bandBottom: number,
	holeR: number,
	earlierDots: readonly { cx: number; cy: number }[],
): string {
	let x0 = round1(cx - hitHalfW);
	const x1 = round1(cx + hitHalfW);
	// Avoid placing an earlier dot centre on the exact left boundary of this hit box.
	while (earlierDots.some((d) => Math.abs(d.cx - x0) <= 1)) {
		x0 = round1(x0 - 2);
	}
	const parts: string[] = [`M${x0} ${bandTop}H${x1}V${bandBottom}H${x0}Z`];

	for (const prev of earlierDots) {
		if (prev.cx + holeR <= x0 || prev.cx - holeR >= x1) continue;
		if (prev.cy + holeR <= bandTop || prev.cy - holeR >= bandBottom) continue;
		const clipped = clipPolyToRect(buildDiscPolygon(prev.cx, prev.cy, holeR), x0, x1, bandTop, bandBottom);
		if (clipped.length < 3) continue;
		const seg = clipped.map((p, idx) => `${idx === 0 ? "M" : "L"}${round1(p[0])} ${round1(p[1])}`).join("");
		parts.push(`${seg}Z`);
	}
	return parts.join("");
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
	const focusR = round1(selectedR + 4);
	const hitR = 16;
	const minSep = dotR * 2.15;
	const holeR = dotR + 0.2;
	const slotStep = dotR * 0.55;
	const nameLineStep = isWide ? 18 : 18;
	const labelBand = isWide ? 18 : 20;
	const rowGap = isWide ? 7 : 8;
	const plotTop = 4;
	let cursorY = plotTop;

	let tabStopRowId: string | null = null;
	let tabStopPlaceSlug: string | null = null;
	if (options.defaultPlaceSlug) {
		for (const row of rowsInput) {
			if (row.dots.some((d) => d.placeSlug === options.defaultPlaceSlug)) {
				tabStopRowId = row.id;
				tabStopPlaceSlug = options.defaultPlaceSlug;
				break;
			}
		}
	}
	if (!tabStopRowId) {
		for (const row of rowsInput) {
			if (row.dots.length > 0) {
				tabStopRowId = row.id;
				break;
			}
		}
	}

	const overlayAcc = new Map<string, LayoutStripOverlayPoint[]>(placeOrder.map((slug) => [slug, []]));

	const rows: LayoutStripRow[] = rowsInput.map((row, idx) => {
		const nameLines = wrappedNames[idx];
		const ordered = [...row.dots]
			.map((d) => ({ ...d, cx: xForValue(d.value) }))
			.sort((a, b) => a.cx - b.cx || a.placeSlug.localeCompare(b.placeSlug));

		const placed: Array<{ dot: (typeof ordered)[number]; dy: number }> = [];
		let maxAbsDy = 0;

		const fitsAt = (cx: number, dy: number): boolean => {
			for (const other of placed) {
				if (Math.hypot(cx - other.dot.cx, dy - other.dy) < minSep) return false;
			}
			return true;
		};

		for (const dot of ordered) {
			let finalDy = 0;
			if (!fitsAt(dot.cx, 0)) {
				for (let level = 1; ; level++) {
					const offset = round1(level * slotStep);
					if (fitsAt(dot.cx, -offset)) {
						finalDy = -offset;
						break;
					}
					if (fitsAt(dot.cx, offset)) {
						finalDy = offset;
						break;
					}
				}
			}
			if (Math.abs(finalDy) > maxAbsDy) maxAbsDy = Math.abs(finalDy);
			placed.push({ dot, dy: finalDy });
		}

		const rowBandTop = cursorY;
		const strokeHalf = round1(Math.max(14, maxAbsDy + dotR + 2));
		const minNameHalf = nameLines.length > 1 ? 19 : 14;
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
		const rowBandBottom = round1(rowCenterY + halfBody + rowGap);
		cursorY = rowBandBottom;

		let minX = Number.POSITIVE_INFINITY;
		let maxX = Number.NEGATIVE_INFINITY;
		const earlierPoints: Array<{ cx: number; cy: number }> = [];
		const layoutDots: LayoutStripDot[] = placed.map(({ dot, dy }, dotIdx) => {
			const cy = round1(rowCenterY + dy);
			if (dot.cx < minX) minX = dot.cx;
			if (dot.cx > maxX) maxX = dot.cx;
			const halfLabelW = Math.ceil((weightedUnits(dot.shareText) * (isWide ? 7.6 : 7.8)) / 2) + 3;
			const labelX = round1(Math.max(plotLeft + halfLabelW, Math.min(options.width - halfLabelW - 2, dot.cx)));
			const hitPath = buildDotHitPath(dot.cx, hitR, rowBandTop, rowBandBottom, holeR, earlierPoints);
			earlierPoints.push({ cx: dot.cx, cy });
			const isInitialTabStop =
				row.id === tabStopRowId && (tabStopPlaceSlug !== null ? dot.placeSlug === tabStopPlaceSlug : dotIdx === 0);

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
				hitPath,
				isInitialTabStop,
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
		focusR,
		hitR,
		xMax,
		ticks,
		rows,
		overlays,
	};
}
