// Pure CSS/SVG geometry engine for TrendChangePanels (Concept 3.3).
// Permitted by scripts/check-no-arithmetic.mjs solely to compute visual
// coordinates: proportional date-to-X positions, symmetric change scales,
// diverging bar rectangles, and non-overlapping scale grid value labels.
// Never reads raw API figure fields (votes, share_percent, ...) or imports api/client.ts.

import { parseIsoDateUtc } from "./chart-layout.ts";

export type TrendChangeStatus = "value" | "new" | "returned" | "not_stated" | "first" | "absent";

export interface TrendChangeBarGeometryInput {
	readonly key: string;
	readonly date: string;
	readonly value: number | null;
	readonly valueText: string;
	readonly status: TrendChangeStatus;
}

export interface TrendChangePanelGeometryInput {
	readonly id: string;
	readonly bars: readonly TrendChangeBarGeometryInput[];
}

export interface TrendTimelineSlotInput {
	readonly key: string;
	readonly date: string;
	readonly year: string;
}

export interface LayoutTrendXTick {
	readonly label: string;
	readonly xPct: number;
}

export interface LayoutTrendChangeGridLine {
	readonly value: number;
	readonly yPct: number;
	readonly isBase: boolean;
}

export interface LayoutTrendChangeGridLabel {
	readonly value: number;
	readonly text: string;
	readonly side: "left" | "center" | "right";
	readonly xPct: number;
	readonly topPct: number | null;
	readonly bottomPct: number | null;
	readonly desktopOnly: boolean;
}

export interface LayoutTrendChangeBar {
	readonly key: string;
	readonly status: TrendChangeStatus;
	readonly direction: "up" | "down" | "zero" | "none";
	readonly leftPct: number;
	readonly widthPct: number;
	readonly topPct: number;
	readonly heightPct: number;
	readonly xCenterPct: number;
	readonly valueText: string;
	readonly labelXPct: number;
	readonly labelAlign: "start" | "center" | "end";
	readonly labelTopPct: number | null;
	readonly labelBottomPct: number | null;
}

export interface LayoutTrendChangePanel {
	readonly id: string;
	readonly bars: readonly LayoutTrendChangeBar[];
	readonly gridLabels: readonly LayoutTrendChangeGridLabel[];
}

export interface TrendChangeLayout {
	readonly scaleMax: number;
	readonly showDesktopBarLabels: boolean;
	readonly gridYs: readonly LayoutTrendChangeGridLine[];
	readonly cursors: readonly { readonly key: string; readonly xPct: number }[];
	readonly xTicks: readonly LayoutTrendXTick[];
	readonly panels: readonly LayoutTrendChangePanel[];
}

type Rect = readonly [number, number, number, number];

function round2(n: number): number {
	return Math.round(n * 100) / 100;
}

function rectsHit(a: Rect, b: Rect): boolean {
	return a[0] < b[2] && a[2] > b[0] && a[1] < b[3] && a[3] > b[1];
}

function chooseSymmetricScale(maxAbs: number): number {
	if (maxAbs <= 5) return 5;
	if (maxAbs <= 10) return 10;
	if (maxAbs <= 15) return 15;
	if (maxAbs <= 20) return 20;
	if (maxAbs <= 25) return 25;
	if (maxAbs <= 30) return 30;
	if (maxAbs <= 40) return 40;
	if (maxAbs <= 50) return 50;
	return Math.min(100, Math.ceil(maxAbs / 10) * 10);
}

/** Build start and end year ticks for a trend panel x-axis. */
export function buildEndpointXTicks(timeline: readonly TrendTimelineSlotInput[]): LayoutTrendXTick[] {
	if (timeline.length === 0) return [];
	const first = timeline[0];
	const last = timeline[timeline.length - 1];
	if (first.year === last.year) {
		return [{ label: first.year, xPct: 0 }];
	}
	return [
		{ label: first.year, xPct: 0 },
		{ label: last.year, xPct: 100 },
	];
}

function buildChangeGridLabels(
	bars: readonly LayoutTrendChangeBar[],
	scaleMax: number,
	topGridPct: number,
	bottomGridPct: number,
	rightLabelXPct: number,
	showDesktopBarLabels: boolean,
): LayoutTrendChangeGridLabel[] {
	const zeroZone: Rect = [0, 46, 100, 54];
	const phoneObstacles: Rect[] = [zeroZone];
	const desktopObstacles: Rect[] = [zeroZone];

	for (const bar of bars) {
		if (bar.status === "value") {
			const barRect: Rect = [
				bar.leftPct - 1.8,
				bar.topPct - 3.0,
				bar.leftPct + bar.widthPct + 1.8,
				bar.topPct + bar.heightPct + 3.0,
			];
			phoneObstacles.push(barRect);
			desktopObstacles.push(barRect);

			if (showDesktopBarLabels && bar.valueText) {
				const lw = bar.valueText.length * 3.3 + 4.5;
				const lh = 13.5;
				const x1 =
					bar.labelAlign === "start"
						? bar.labelXPct
						: bar.labelAlign === "end"
							? bar.labelXPct - lw
							: bar.labelXPct - lw / 2;
				const x2 = x1 + lw;
				if (bar.labelBottomPct !== null) {
					const y2 = 100 - bar.labelBottomPct;
					desktopObstacles.push([x1, y2 - lh, x2, y2 + 1]);
				} else if (bar.labelTopPct !== null) {
					desktopObstacles.push([x1, bar.labelTopPct - 1, x2, bar.labelTopPct + lh]);
				}
			}
		} else if (bar.status === "new" || bar.status === "returned" || bar.status === "not_stated") {
			phoneObstacles.push([bar.xCenterPct - 5.5, 41, bar.xCenterPct + 5.5, 59]);
			const dw = bar.status === "new" && showDesktopBarLabels ? 9.5 : 4.5;
			desktopObstacles.push([bar.xCenterPct - dw, 41, bar.xCenterPct + dw, 59]);
		}
	}

	const placedPhone: Rect[] = [];
	const placedDesktop: Rect[] = [];
	const labels: LayoutTrendChangeGridLabel[] = [];

	const makeBox = (
		side: "left" | "center" | "right",
		xPct: number,
		topPct: number | null,
		bottomPct: number | null,
		w: number,
		h: number,
	): Rect => {
		const x1 = side === "left" ? xPct : side === "right" ? xPct - w : xPct - w / 2;
		const x2 = side === "left" ? xPct + w : side === "right" ? xPct : xPct + w / 2;
		const y1 = topPct !== null ? topPct : 100 - (bottomPct ?? 0) - h;
		const y2 = topPct !== null ? topPct + h : 100 - (bottomPct ?? 0);
		return [x1, y1, x2, y2];
	};

	const isFree = (box: Rect, obstacles: readonly Rect[], others: readonly Rect[]): boolean => {
		if (box[0] < 0 || box[2] > 100 || box[1] < 0 || box[3] > 100) return false;
		for (const o of obstacles) if (rectsHit(box, o)) return false;
		for (const o of others) if (rectsHit(box, o)) return false;
		return true;
	};

	const specs: readonly {
		readonly value: number;
		readonly text: string;
		readonly candidates: readonly {
			readonly side: "left" | "center" | "right";
			readonly xPct: number;
			readonly topPct: number | null;
			readonly bottomPct: number | null;
		}[];
	}[] = [
		{
			value: scaleMax,
			text: `+${scaleMax}`,
			candidates: [
				{ side: "right", xPct: rightLabelXPct, topPct: round2(topGridPct + 2), bottomPct: null },
				{ side: "left", xPct: 0, topPct: round2(topGridPct + 2), bottomPct: null },
				...(topGridPct >= 14
					? [
							{ side: "right" as const, xPct: rightLabelXPct, topPct: 0.5, bottomPct: null },
							{ side: "left" as const, xPct: 0, topPct: 0.5, bottomPct: null },
						]
					: []),
				{ side: "center", xPct: 50, topPct: round2(topGridPct + 2), bottomPct: null },
			],
		},
		{
			value: -scaleMax,
			text: `\u2212${scaleMax}`,
			candidates: [
				{ side: "right", xPct: rightLabelXPct, topPct: null, bottomPct: round2(100 - bottomGridPct + 2) },
				{ side: "left", xPct: 0, topPct: null, bottomPct: round2(100 - bottomGridPct + 2) },
				...(bottomGridPct <= 86
					? [
							{ side: "right" as const, xPct: rightLabelXPct, topPct: null, bottomPct: 0.5 },
							{ side: "left" as const, xPct: 0, topPct: null, bottomPct: 0.5 },
						]
					: []),
				{ side: "center", xPct: 50, topPct: null, bottomPct: round2(100 - bottomGridPct + 2) },
			],
		},
	];

	for (const spec of specs) {
		const wPhone = spec.text.length * 5.2 + 5;
		const hPhone = 14.5;
		const wDesk = spec.text.length * 3.1 + 3.5;
		const hDesk = 12.0;

		let picked: LayoutTrendChangeGridLabel | null = null;
		let pickedPhoneBox: Rect | null = null;
		let pickedDeskBox: Rect | null = null;

		for (const cand of spec.candidates) {
			const pBox = makeBox(cand.side, cand.xPct, cand.topPct, cand.bottomPct, wPhone, hPhone);
			const dBox = makeBox(cand.side, cand.xPct, cand.topPct, cand.bottomPct, wDesk, hDesk);
			if (isFree(pBox, phoneObstacles, placedPhone) && isFree(dBox, desktopObstacles, placedDesktop)) {
				picked = { value: spec.value, text: spec.text, ...cand, desktopOnly: false };
				pickedPhoneBox = pBox;
				pickedDeskBox = dBox;
				break;
			}
		}

		if (!picked) {
			for (const cand of spec.candidates) {
				const dBox = makeBox(cand.side, cand.xPct, cand.topPct, cand.bottomPct, wDesk, hDesk);
				if (isFree(dBox, desktopObstacles, placedDesktop)) {
					picked = { value: spec.value, text: spec.text, ...cand, desktopOnly: true };
					pickedDeskBox = dBox;
					break;
				}
			}
		}

		if (picked) {
			labels.push(picked);
			if (pickedPhoneBox) placedPhone.push(pickedPhoneBox);
			if (pickedDeskBox) placedDesktop.push(pickedDeskBox);
		}
	}

	return labels;
}

/** Compute shared symmetric diverging-bar layout for all change small-multiple panels. */
export function computeTrendChangeLayout(
	panelsInput: readonly TrendChangePanelGeometryInput[],
	timeline: readonly TrendTimelineSlotInput[],
): TrendChangeLayout {
	let maxAbs = 0;
	for (const panel of panelsInput) {
		for (const bar of panel.bars) {
			if (bar.status === "value" && bar.value !== null) {
				const abs = Math.abs(bar.value);
				if (abs > maxAbs) maxAbs = abs;
			}
		}
	}

	const scaleMax = chooseSymmetricScale(maxAbs);
	const showDesktopBarLabels = timeline.length <= 8;

	const times = timeline.map((slot) => parseIsoDateUtc(slot.date));
	const minTime = times.length > 0 ? Math.min(...times) : 0;
	const maxTime = times.length > 0 ? Math.max(...times) : minTime;
	const span = maxTime - minTime;

	let minGapNorm = 100;
	if (times.length > 1 && span > 0) {
		const sorted = [...times].sort((a, b) => a - b);
		for (let i = 1; i < sorted.length; i++) {
			const gap = ((sorted[i] - sorted[i - 1]) / span) * 90;
			if (gap > 0 && gap < minGapNorm) minGapNorm = gap;
		}
	}
	const barWidthPct = round2(Math.max(2.0, Math.min(8.5, minGapNorm * 0.62)));
	const halfBar = barWidthPct / 2;
	const leftBound = halfBar + 1;
	const rightBound = 99 - halfBar;
	const trackSpan = Math.max(10, rightBound - leftBound);

	const xCenterForDate = (date: string): number => {
		if (span === 0) return 50;
		const t = parseIsoDateUtc(date);
		return round2(leftBound + ((t - minTime) / span) * trackSpan);
	};

	const cursors = timeline.map((slot) => ({
		key: slot.key,
		xPct: xCenterForDate(slot.date),
	}));

	const maxBarHalfPct = showDesktopBarLabels ? 33 : 42;
	const topGridPct = round2(50 - maxBarHalfPct);
	const bottomGridPct = round2(50 + maxBarHalfPct);
	const labelGapPct = 3;

	const panels: LayoutTrendChangePanel[] = panelsInput.map((panel) => {
		const bars: LayoutTrendChangeBar[] = panel.bars.map((bar) => {
			const xCenterPct = xCenterForDate(bar.date);
			const leftPct = round2(xCenterPct - halfBar);
			// Clamp outermost bar value labels inside [0%, 100%] so they stay inside
			// the panel from 600 px on (container >= 15 rem) without sticking out.
			const labelAlign: "start" | "center" | "end" = xCenterPct <= 11 ? "start" : xCenterPct >= 89 ? "end" : "center";
			const labelXPct = labelAlign === "start" ? 0 : labelAlign === "end" ? 100 : xCenterPct;

			if (bar.status !== "value" || bar.value === null) {
				return {
					key: bar.key,
					status: bar.status,
					direction: "none",
					leftPct,
					widthPct: barWidthPct,
					topPct: 50,
					heightPct: 0,
					xCenterPct,
					valueText: bar.valueText,
					labelXPct,
					labelAlign,
					labelTopPct: null,
					labelBottomPct: null,
				};
			}

			if (bar.value === 0) {
				return {
					key: bar.key,
					status: "value",
					direction: "zero",
					leftPct,
					widthPct: barWidthPct,
					topPct: 49.0,
					heightPct: 2.0,
					xCenterPct,
					valueText: bar.valueText,
					labelXPct,
					labelAlign,
					labelTopPct: null,
					labelBottomPct: round2(50 + 2 + labelGapPct),
				};
			}

			const heightPct = round2(Math.max(2.0, (Math.min(scaleMax, Math.abs(bar.value)) / scaleMax) * maxBarHalfPct));
			if (bar.value > 0) {
				return {
					key: bar.key,
					status: "value",
					direction: "up",
					leftPct,
					widthPct: barWidthPct,
					topPct: round2(50 - heightPct),
					heightPct,
					xCenterPct,
					valueText: bar.valueText,
					labelXPct,
					labelAlign,
					labelTopPct: null,
					labelBottomPct: round2(50 + heightPct + labelGapPct),
				};
			}

			return {
				key: bar.key,
				status: "value",
				direction: "down",
				leftPct,
				widthPct: barWidthPct,
				topPct: 50,
				heightPct,
				xCenterPct,
				valueText: bar.valueText,
				labelXPct,
				labelAlign,
				labelTopPct: round2(50 + heightPct + labelGapPct),
				labelBottomPct: null,
			};
		});

		const rightLabelXPct = round2(Math.max(50, rightBound - halfBar - 2.5));
		const gridLabels = buildChangeGridLabels(
			bars,
			scaleMax,
			topGridPct,
			bottomGridPct,
			rightLabelXPct,
			showDesktopBarLabels,
		);
		return { id: panel.id, bars, gridLabels };
	});

	return {
		scaleMax,
		showDesktopBarLabels,
		gridYs: [
			{ value: scaleMax, yPct: topGridPct, isBase: false },
			{ value: 0, yPct: 50, isBase: true },
			{ value: -scaleMax, yPct: bottomGridPct, isBase: false },
		],
		cursors,
		xTicks: buildEndpointXTicks(timeline),
		panels,
	};
}
