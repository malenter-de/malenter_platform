<script module lang="ts">
// Pure build-time width estimation and responsive wrapping/shortening for text
// inside the ring's centre. Calibrated with ~10 % horizontal margin above Geist
// advance widths so labels never clip or overflow across browsers with different
// font rendering or without automatic hyphenation dictionaries (such as Linux Chrome).

export type CentreCompactMode = "full" | "compact-xs" | "compact-sm" | "compact-always";

export interface CentreTextFit {
	mode: CentreCompactMode;
	compactText: string;
}

const CENTRE_FONT_MARGIN = 1.1;

export function estimateCentreTextPx(text: string, fontPx: number, weightFactor = 1): number {
	let units = 0;
	for (const ch of text) {
		if (ch === " " || ch === "\u00A0") {
			units += 0.28;
		} else if (/[iljtfrI1.,:;!|'()[\]]/.test(ch)) {
			units += 0.36;
		} else if (/[MWmwÄÖÜG%–—…€↑]/.test(ch)) {
			units += 0.8;
		} else if (/[A-ZÄÖÜ]/.test(ch)) {
			units += 0.68;
		} else {
			units += 0.56;
		}
	}
	return units * fontPx * weightFactor * CENTRE_FONT_MARGIN;
}

function splitCentreWrapTokens(text: string): string[] {
	const tokens: string[] = [];
	for (const word of text.trim().split(/\s+/)) {
		if (!word) continue;
		const parts = word.split(/(?<=-)/).filter(Boolean);
		if (parts.length > 1) {
			for (let i = 0; i < parts.length; i += 1) {
				tokens.push(i === 0 ? parts[i] : `\u200B${parts[i]}`);
			}
		} else {
			tokens.push(word);
		}
	}
	return tokens;
}

export function fitsCentreLines(
	text: string,
	maxLinePx: number,
	{
		maxLines = 2,
		fontPx = 12,
		weightFactor = 1,
		prefix = "",
	}: { maxLines?: number; fontPx?: number; weightFactor?: number; prefix?: string } = {},
): boolean {
	const trimmed = text.trim();
	if (!trimmed) return true;
	const tokens = splitCentreWrapTokens(trimmed);
	const lines: string[] = [];
	let current = prefix;

	for (const rawToken of tokens) {
		const isHyphenCont = rawToken.startsWith("\u200B");
		const token = isHyphenCont ? rawToken.slice(1) : rawToken;
		const sep = current === prefix || isHyphenCont ? "" : " ";
		const candidate = `${current}${sep}${token}`;

		if (estimateCentreTextPx(candidate, fontPx, weightFactor) <= maxLinePx) {
			current = candidate;
			continue;
		}

		if (current !== prefix) {
			lines.push(current);
			if (lines.length >= maxLines) return false;
			current = token;
			if (estimateCentreTextPx(current, fontPx, weightFactor) > maxLinePx) {
				return false;
			}
		} else {
			return false;
		}
	}

	if (current.length > 0) lines.push(current);
	return lines.length <= maxLines;
}

export function shortenCentreText(
	text: string,
	maxLinePx: number,
	{
		maxLines = 2,
		fontPx = 12,
		weightFactor = 1,
		prefix = "",
	}: { maxLines?: number; fontPx?: number; weightFactor?: number; prefix?: string } = {},
): string {
	const trimmed = text.trim();
	if (!trimmed) return trimmed;
	const opts = { maxLines, fontPx, weightFactor, prefix };
	if (fitsCentreLines(trimmed, maxLinePx, opts)) return trimmed;

	const words = trimmed.split(/\s+/);
	for (let count = words.length - 1; count >= 1; count -= 1) {
		const candidate = `${words
			.slice(0, count)
			.join(" ")
			.replace(/[,;:\-–—]+$/, "")}…`;
		if (fitsCentreLines(candidate, maxLinePx, opts)) {
			return candidate;
		}
	}

	const firstWord = words[0];
	const chars = [...firstWord];
	for (let len = chars.length - 1; len >= 2; len -= 1) {
		const candidate = `${chars
			.slice(0, len)
			.join("")
			.replace(/[,;:\-–—]+$/, "")}…`;
		if (estimateCentreTextPx(`${prefix}${candidate}`, fontPx, weightFactor) <= maxLinePx) {
			return candidate;
		}
	}

	return `${chars.slice(0, 2).join("")}…`;
}

export function planCentreTextFit(
	text: string,
	{
		availAt288,
		availAt328,
		availAt448,
		maxLines = 2,
		weightFactor = 1,
		prefix = "",
	}: {
		availAt288: number;
		availAt328: number;
		availAt448: number;
		maxLines?: number;
		weightFactor?: number;
		prefix?: string;
	},
): CentreTextFit {
	const trimmed = text.trim();
	if (!trimmed) return { mode: "full", compactText: trimmed };

	if (fitsCentreLines(trimmed, availAt288, { maxLines, fontPx: 12, weightFactor, prefix })) {
		return { mode: "full", compactText: trimmed };
	}

	const compactText = shortenCentreText(trimmed, availAt288, {
		maxLines,
		fontPx: 12,
		weightFactor,
		prefix,
	});

	if (fitsCentreLines(trimmed, availAt328, { maxLines, fontPx: 12, weightFactor, prefix })) {
		return { mode: "compact-xs", compactText };
	}
	if (fitsCentreLines(trimmed, availAt448, { maxLines, fontPx: 12.8, weightFactor, prefix })) {
		return { mode: "compact-sm", compactText };
	}
	return { mode: "compact-always", compactText };
}
</script>

<script lang="ts">
// Unified picture block for the start page, every level page, and unit expense
// kinds (concept rule 3): ring with optional whole-budget outer context ring
// and ranked BarRow list, switchable to full-width scaled bars without
// JavaScript via a CSS :has() radio group. Renders pure build-time SVG with
// d3-shape arcs; imports no catalogue, locale module, or formatter.
import { arc as d3Arc, pie as d3Pie } from "d3-shape";
import BarRow from "./BarRow.svelte";

type ChartSlot = "1" | "2" | "3" | "4" | "5" | "6" | "7" | "8" | "other" | "unassigned" | "neutral";
type ShadeStep = 1 | 2 | 3 | 4 | 5;

export interface ExplorerRow {
	id: string;
	/** Optional HTML anchor id for jumping directly to this row (e.g. from a flow band). */
	anchorId?: string;
	label: string;
	ariaLabel?: string;
	labelLang?: string;
	printedLabel?: string;
	printedLabelLang?: string;
	amountShort: string;
	amountExact: string;
	shareLabel: string;
	share: number;
	maxShare?: number;
	colorSlot?: ChartSlot;
	colorShade?: ShadeStep;
	segmentKey: string;
	href?: string;
	subLabel?: string;
	ringSubLabel?: string;
	subLabelLang?: string;
	note?: string;
	reported?: boolean;
}

export interface ExplorerSegment {
	key: string;
	label: string;
	shortLabel?: string;
	/** When true, show the ranked number key on the ring instead of a long truncated text label. */
	preferNumberKey?: boolean;
	labelLang?: string;
	isOther: boolean;
	amountShort: string;
	amountExact: string;
	shareLabel: string;
	shareDirectLabel: string;
	share: number;
	value: number;
	colorSlot: ChartSlot;
	colorShade?: ShadeStep;
	href?: string;
}

export interface ExplorerOtherSliceGroup {
	values: readonly number[];
	shareDenom: number;
	count: number;
	label: string;
	shortLabel: string;
	href?: string;
	formatShort: (val: number) => string;
	formatExact: (val: number) => string;
	formatPct: (frac: number) => string;
	formatRounded: (frac: number) => string;
	formatNote: (shareLabel: string) => string;
}

export interface OuterRingSliceProps {
	startAngle: number;
	endAngle: number;
	title?: string;
	titleLang?: string;
	href?: string;
}

export interface OuterRingProps {
	slices: OuterRingSliceProps[];
	highlight: OuterRingSliceProps;
	colorSlot: ChartSlot;
	nodeName: string;
	nodeNameLang?: string;
	shareNoteAfter: string;
}

export interface RingCentreSecondary {
	label: string;
	amountShort: string;
	amountExact: string;
}

interface Props {
	/** Anchor id placed on the picture block so drill-down links land directly here. */
	blockId?: string;
	/** Unique radio group name for the ring/bars switch. */
	radioName?: string;
	/** Render the built-in picture switch inside LevelExplorer (false when hosted in ControlBar). */
	showPictureSwitch?: boolean;
	pictureSwitchLegend: string;
	pictureRingLabel: string;
	pictureBarsLabel: string;
	centreAmountShort: string;
	centreAmountExact: string;
	centreLabel: string;
	centreLabelLang?: string;
	/** Optional maximum SVG viewBox width; wide side labels demote to number keys so the ring centre stays readable. */
	maxSvgWidth?: number;
	/** Optional second total shown in the ring centre when split and totals come from different bases (M9). */
	centreSecondary?: RingCentreSecondary | null;
	/** Optional link in the ring's centre back up to the parent level ("↑ {parent}"). */
	parentHref?: string;
	parentLabel?: string;
	parentLabelLang?: string;
	sumSummaryPrefix: string;
	sumSummaryAmount: string;
	sumSummaryDetail: string;
	rows: readonly ExplorerRow[];
	segments: readonly ExplorerSegment[];
	/** Optional visual tail-slice group folded into a single striped "other" ring wedge. */
	otherSliceGroup?: ExplorerOtherSliceGroup | null;
	outerRing?: OuterRingProps | null;
	/** Optional visible note naming the combined "Other" segment when > 7 children exist. */
	otherNote?: string;
	/** Optional ring-only note shown inside .pics (e.g. negative expense kinds omitted from ring), hidden in bars mode. */
	ringNote?: string;
	/** Optional disclosure summary and note explaining that shares exclude internal charges. */
	expensesBasisSummary?: string;
	expensesBasisNote?: string;
	/** Optional plain-language lens explanation and glossary link shown in the closed fold below the list. */
	lensExplainer?: string;
	lensGlossaryHref?: string;
	lensGlossaryLabel?: string;
}

const {
	blockId = "bild",
	radioName = "picture-mode",
	showPictureSwitch = true,
	pictureSwitchLegend,
	pictureRingLabel,
	pictureBarsLabel,
	centreAmountShort,
	centreAmountExact,
	centreLabel,
	centreLabelLang,
	maxSvgWidth,
	centreSecondary = null,
	parentHref,
	parentLabel,
	parentLabelLang,
	sumSummaryPrefix,
	sumSummaryAmount,
	sumSummaryDetail,
	rows,
	segments,
	otherSliceGroup = null,
	outerRing = null,
	otherNote,
	ringNote,
	expensesBasisSummary,
	expensesBasisNote,
	lensExplainer,
	lensGlossaryHref,
	lensGlossaryLabel,
}: Props = $props();

const RING_WIDTH = 540;
const RING_HEIGHT = 460;
const RING_CX = RING_WIDTH / 2;
// 5.6 % share (~0.3519 rad): segments at or above this carry short name + percentage; smaller ones carry a number.
const MIN_LABEL_SHARE = 0.056;
const MIN_LABEL_ANGLE = MIN_LABEL_SHARE * Math.PI * 2;

/** Split a single paragraph into balanced word-boundary lines, gluing standalone "…" to the preceding word so no line is ever just "…". */
function wrapRingParagraph(text: string, maxLineChars: number, maxLines: number): string[] {
	const rawWords = text.trim().split(/\s+/).filter(Boolean);
	if (rawWords.length === 0) return [];
	const words: string[] = [];
	for (const w of rawWords) {
		if (w === "…" && words.length > 0) {
			words[words.length - 1] = `${words[words.length - 1]} …`;
		} else {
			words.push(w);
		}
	}
	const joined = words.join(" ");
	if (joined.length <= maxLineChars || words.length === 1) return [joined];
	let bestSplit = 1;
	let bestScore = Number.POSITIVE_INFINITY;
	for (let i = 1; i < words.length; i++) {
		const first = words.slice(0, i).join(" ");
		const second = words.slice(i).join(" ");
		const score = Math.max(first.length, second.length) * 2 + Math.abs(first.length - second.length);
		if (score < bestScore) {
			bestScore = score;
			bestSplit = i;
		}
	}
	const two = [words.slice(0, bestSplit).join(" "), words.slice(bestSplit).join(" ")];
	if (Math.max(two[0].length, two[1].length) <= maxLineChars + 2 || words.length < 3 || maxLines <= 2) {
		return two;
	}
	const lines: string[] = [];
	let current = "";
	for (const word of words) {
		if (!current) {
			current = word;
		} else if (current.length + 1 + word.length <= maxLineChars || lines.length >= maxLines - 1) {
			current = `${current} ${word}`;
		} else {
			lines.push(current);
			current = word;
		}
	}
	if (current) lines.push(current);
	return lines;
}

/** Split a short ring label into balanced word-boundary lines (supporting explicit line breaks for bilingual area labels). */
function wrapRingLabel(text: string, maxLineChars = 12): string[] {
	const trimmed = text.trim();
	if (!trimmed) return [];
	if (trimmed.includes("\n")) {
		const paragraphs = trimmed
			.split("\n")
			.map((p) => p.trim())
			.filter(Boolean);
		return paragraphs.flatMap((p) => wrapRingParagraph(p, maxLineChars, 2));
	}
	return wrapRingParagraph(trimmed, maxLineChars, 3);
}

/** Estimate proportional SVG text width in user units so narrow letters don't waste width and wide letters never clip. */
function estimateTextWidth(text: string, fontPx: number): number {
	let units = 0;
	for (const ch of text) {
		if (/[iljtfrI1.,:;!|\s]/.test(ch)) {
			units += 0.4;
		} else if (/[MWmwÄÖÜG%–—…]/.test(ch)) {
			units += 0.84;
		} else if (/[A-ZÄÖÜ]/.test(ch)) {
			units += 0.7;
		} else {
			units += 0.6;
		}
	}
	// Include stroke-width halo (3.5px paint-order stroke) so labels never overhang the SVG box.
	return units * fontPx + 6;
}

const innerRadius = $derived(outerRing ? 138 : 144);
const outerRadius = $derived(outerRing ? 160 : 164);

const pieLayout = d3Pie<ExplorerSegment>()
	.sort(null)
	.value((d) => Math.max(0, d.value));

const foldedOther = $derived.by(() => {
	if (!otherSliceGroup || otherSliceGroup.values.length === 0 || segments.some((s) => s.isOther)) {
		return { segment: null as ExplorerSegment | null, note: undefined as string | undefined };
	}
	let tailAmt = 0;
	for (const v of otherSliceGroup.values) tailAmt += v;
	const tailShare = otherSliceGroup.shareDenom > 0 ? tailAmt / otherSliceGroup.shareDenom : 0;
	const shareLabel = otherSliceGroup.formatPct(tailShare);
	const segment: ExplorerSegment = {
		key: "other",
		label: otherSliceGroup.label,
		shortLabel: otherSliceGroup.shortLabel,
		labelLang: undefined,
		isOther: true,
		amountShort: otherSliceGroup.formatShort(tailAmt),
		amountExact: otherSliceGroup.formatExact(tailAmt),
		shareLabel,
		shareDirectLabel: otherSliceGroup.formatRounded(tailShare),
		share: tailShare,
		value: tailAmt,
		colorSlot: "other",
		href: otherSliceGroup.href ?? "#rest",
	};
	return {
		segment,
		note: otherSliceGroup.count > 0 ? otherSliceGroup.formatNote(shareLabel) : undefined,
	};
});

const effectiveSegments = $derived(foldedOther.segment ? [...segments, foldedOther.segment] : segments);
const effectiveOtherNote = $derived(otherNote ?? foldedOther.note);

const ringData = $derived.by(() => {
	const arcGen = d3Arc<ReturnType<typeof pieLayout>[number]>()
		.innerRadius(innerRadius)
		.outerRadius(outerRadius)
		.padAngle(0.014);

	const edgeR = 164;
	const ringClearR = edgeR + 6;
	const padY = 8;
	const gapY = 6;
	const rowPositionBySegKey = new Map<string, number>();
	for (let i = 0; i < rows.length; i += 1) {
		const key = rows[i].segmentKey;
		if (!rowPositionBySegKey.has(key)) {
			rowPositionBySegKey.set(key, i + 1);
		}
	}
	const smallNumberBySegKey = new Map<string, number>();

	interface ArcLabelItem {
		segment: ExplorerSegment;
		path: string;
		midAngle: number;
		sin: number;
		cos: number;
		side: "right" | "left";
		showFullLabel: boolean;
		smallNumber: number | undefined;
		nameLines: string[];
		boxH: number;
		textAnchor: "start" | "end";
		labelX: number;
		labelY: number;
		leaderPoints: string;
	}

	const arcs: ArcLabelItem[] = pieLayout([...effectiveSegments]).map((datum, segIdx) => {
		const midAngle = (datum.startAngle + datum.endAngle) / 2;
		const span = datum.endAngle - datum.startAngle;
		const showFullLabel =
			!datum.data.preferNumberKey && (datum.data.share >= MIN_LABEL_SHARE - 1e-9 || span >= MIN_LABEL_ANGLE - 1e-9);
		const sin = Math.sin(midAngle);
		const cos = Math.cos(midAngle);
		const side: "right" | "left" = sin >= -1e-6 ? "right" : "left";

		let smallNumber: number | undefined;
		let nameLines: string[] = [];
		let boxH: number;
		if (showFullLabel) {
			nameLines = datum.data.shortLabel ? wrapRingLabel(datum.data.shortLabel) : [];
			boxH = nameLines.length > 0 ? nameLines.length * 23 + 26 : 23;
		} else {
			smallNumber = rowPositionBySegKey.get(datum.data.key) ?? segIdx + 1;
			smallNumberBySegKey.set(datum.data.key, smallNumber);
			boxH = 23;
		}

		return {
			segment: datum.data,
			path: arcGen(datum) ?? "",
			midAngle,
			sin,
			cos,
			side,
			showFullLabel,
			smallNumber,
			nameLines,
			boxH,
			textAnchor: side === "right" ? "start" : "end",
			labelX: RING_CX,
			labelY: RING_HEIGHT / 2 - cos * (edgeR + 16),
			leaderPoints: "",
		};
	});

	const layoutArcs = () => {
		const sideTotalHeight = (side: "right" | "left") => {
			const list = arcs.filter((a) => a.side === side);
			if (list.length === 0) return 0;
			return list.reduce((sum, a) => sum + a.boxH, 0) + (list.length - 1) * gapY + 2 * padY;
		};
		const height = Math.max(RING_HEIGHT, Math.ceil(Math.max(sideTotalHeight("right"), sideTotalHeight("left"))));
		const cy = height / 2;

		// Relax label Y coordinates per side (two-pass top-down + bottom-up) to guarantee zero pairwise overlap.
		for (const side of ["right", "left"] as const) {
			const list = arcs.filter((a) => a.side === side);
			for (const item of list) {
				item.labelY = cy - item.cos * (edgeR + 54);
				// On a sparse side (<= 3 labels), nudge wide equatorial labels toward the top/bottom arc
				// so they hug the ring's curve instead of widening the viewBox.
				if (list.length <= 3 && item.showFullLabel && Math.abs(item.cos) < 0.48) {
					const dir = item.cos >= 0 ? -1 : 1;
					item.labelY = cy + dir * Math.max(Math.abs(item.labelY - cy), edgeR * 0.72);
				}
			}
			list.sort((a, b) => a.labelY - b.labelY);
			for (let i = 0; i < list.length; i++) {
				const curr = list[i];
				const minTop = padY + curr.boxH / 2;
				if (i === 0) {
					if (curr.labelY < minTop) curr.labelY = minTop;
				} else {
					const prev = list[i - 1];
					const minY = prev.labelY + prev.boxH / 2 + curr.boxH / 2 + gapY;
					if (curr.labelY < minY) curr.labelY = minY;
				}
			}
			for (let i = list.length - 1; i >= 0; i--) {
				const curr = list[i];
				const maxBottom = height - padY - curr.boxH / 2;
				if (i === list.length - 1) {
					if (curr.labelY > maxBottom) curr.labelY = maxBottom;
				} else {
					const next = list[i + 1];
					const maxY = next.labelY - next.boxH / 2 - curr.boxH / 2 - gapY;
					if (curr.labelY > maxY) curr.labelY = maxY;
				}
			}
		}

		// Place X outside the ring's horizontal contour across each label's full vertical span,
		// keeping right labels >= RING_CX + 8 and left labels <= RING_CX - 8 so sides never cross.
		let padLeft = 0;
		let padRight = 0;
		const overhangs = new Map<ArcLabelItem, number>();
		for (const item of arcs) {
			const top = item.labelY - item.boxH / 2;
			const bottom = item.labelY + item.boxH / 2;
			const closestDy = cy >= top && cy <= bottom ? 0 : Math.min(Math.abs(top - cy), Math.abs(bottom - cy));
			const ringX = closestDy < ringClearR ? Math.sqrt(ringClearR * ringClearR - closestDy * closestDy) : 0;
			const offset = Math.max(8, ringX + 5);
			item.labelX = item.side === "right" ? RING_CX + offset : RING_CX - offset;

			const estW = item.showFullLabel
				? Math.max(
						...item.nameLines.map((l) => estimateTextWidth(l, 20.0)),
						estimateTextWidth(item.segment.shareDirectLabel, 20.4),
					)
				: estimateTextWidth(String(item.smallNumber ?? ""), 20.4);
			const overhang = item.side === "right" ? item.labelX + estW + 4 - RING_WIDTH : 4 - (item.labelX - estW);
			overhangs.set(item, Math.max(0, overhang));
			if (item.side === "right") {
				padRight = Math.max(padRight, overhang);
			} else {
				padLeft = Math.max(padLeft, overhang);
			}
		}

		const extraLeft = Math.ceil(Math.max(0, padLeft));
		const extraRight = Math.ceil(Math.max(0, padRight));
		return {
			svgHeight: height,
			ringCy: cy,
			extraLeft,
			svgWidth: RING_WIDTH + extraLeft + extraRight,
			overhangs,
		};
	};

	// Outer-ring mode uses 104x90 (hypot 137.53 <= innerRadius 138) so narrow 320 px rings
	// keep enough horizontal room for complete centre and parent labels without ellipses.
	const centreHalfW = outerRing ? 104 : 101;
	const centreHalfH = outerRing ? 90 : 101;
	const centreLabelFitsAt = (w: number) =>
		fitsCentreLines(centreLabel, (2 * centreHalfW * 288) / w - 2, {
			maxLines: 2,
			fontPx: 12,
			weightFactor: 1,
		});
	const baseCentreLabelFits = centreLabelFitsAt(RING_WIDTH);

	let layout = layoutArcs();
	if (maxSvgWidth !== undefined) {
		while (layout.svgWidth > maxSvgWidth || (baseCentreLabelFits && !centreLabelFitsAt(layout.svgWidth))) {
			let worst: ArcLabelItem | null = null;
			let worstOverhang = 0;
			for (const item of arcs) {
				if (!item.showFullLabel || item.segment.isOther) continue;
				const ov = layout.overhangs.get(item) ?? 0;
				if (ov > worstOverhang) {
					worstOverhang = ov;
					worst = item;
				}
			}
			if (!worst) break;
			worst.showFullLabel = false;
			worst.nameLines = [];
			worst.boxH = 23;
			const num = rowPositionBySegKey.get(worst.segment.key) ?? arcs.indexOf(worst) + 1;
			worst.smallNumber = num;
			smallNumberBySegKey.set(worst.segment.key, num);
			layout = layoutArcs();
		}
	}

	const { svgHeight, ringCy, extraLeft, svgWidth } = layout;
	const ringCx = RING_CX + extraLeft;

	for (const item of arcs) {
		item.labelX = Math.round((item.labelX + extraLeft) * 10) / 10;
		item.labelY = Math.round(item.labelY * 10) / 10;
		const p0x = Math.round((ringCx + item.sin * (edgeR + 1.5)) * 10) / 10;
		const p0y = Math.round((ringCy - item.cos * (edgeR + 1.5)) * 10) / 10;
		const p1x = Math.round((ringCx + item.sin * (edgeR + 5.5)) * 10) / 10;
		const p1y = Math.round((ringCy - item.cos * (edgeR + 5.5)) * 10) / 10;
		const endX = Math.round((item.side === "right" ? item.labelX - 3 : item.labelX + 3) * 10) / 10;
		const useElbow = item.side === "right" ? p1x <= endX : p1x >= endX;
		item.leaderPoints = useElbow
			? `${p0x},${p0y} ${p1x},${p1y} ${endX},${item.labelY}`
			: `${p0x},${p0y} ${endX},${item.labelY}`;
	}

	// Compute dynamic centre box style only when viewBox grew past its base dimensions.
	const centreStyle =
		svgWidth !== RING_WIDTH || svgHeight !== RING_HEIGHT
			? `top:${(((ringCy - centreHalfH) / svgHeight) * 100).toFixed(2)}%;bottom:${(((svgHeight - ringCy - centreHalfH) / svgHeight) * 100).toFixed(2)}%;left:${(((ringCx - centreHalfW) / svgWidth) * 100).toFixed(2)}%;right:${(((svgWidth - ringCx - centreHalfW) / svgWidth) * 100).toFixed(2)}%`
			: undefined;

	// Plan responsive wrapping/shortening for ring-centre labels against the exact
	// inner-box widths at 320 px viewport (288 px box) and @container breakpoints
	// (20.5 rem = 328 px, 28 rem = 448 px), with a built-in cross-browser font margin.
	const centreWidthAt = (boxPx: number) => (2 * centreHalfW * boxPx) / svgWidth;
	const labelFit = planCentreTextFit(centreLabel, {
		availAt288: centreWidthAt(288) - 2,
		availAt328: centreWidthAt(328) - 2,
		availAt448: centreWidthAt(448) - 2,
		maxLines: 2,
		weightFactor: 1,
	});
	const parentFit = parentLabel
		? planCentreTextFit(parentLabel, {
				availAt288: centreWidthAt(288) * 0.96 - 4,
				availAt328: centreWidthAt(328) * 0.96 - 4,
				availAt448: centreWidthAt(448) * 0.96 - 6,
				maxLines: 2,
				weightFactor: 1.04,
				prefix: "↑ ",
			})
		: { mode: "full" as const, compactText: "" };
	const amtCompact = estimateCentreTextPx(centreAmountShort, 12, 1.04) > centreWidthAt(288) - 4;

	return {
		arcs,
		smallNumberBySegKey,
		svgWidth,
		svgHeight,
		ringCx,
		ringCy,
		centreStyle,
		labelFit,
		parentFit,
		amtCompact,
	};
});

const outerPaths = $derived.by(() => {
	if (!outerRing) return null;
	const mutedGen = d3Arc<{ startAngle: number; endAngle: number }>().innerRadius(162).outerRadius(165).padAngle(0.01);
	const hlGen = d3Arc<{ startAngle: number; endAngle: number }>().innerRadius(161).outerRadius(166);
	return {
		muted: outerRing.slices.map((s) => ({
			path: mutedGen(s) ?? "",
			title: s.title,
			titleLang: s.titleLang,
			href: s.href,
		})),
		highlight: hlGen(outerRing.highlight) ?? "",
		highlightTitle: outerRing.highlight.title,
		highlightTitleLang: outerRing.highlight.titleLang,
		colorSlot: outerRing.colorSlot,
	};
});

const firstOtherRowId = $derived(rows.find((r) => r.segmentKey === "other")?.id ?? null);
const fallbackMaxShare = $derived(rows.reduce((max, r) => (r.reported !== false ? Math.max(max, r.share) : max), 0));
</script>

<div id={blockId} class="level-explorer" data-level-explorer>
	{#if showPictureSwitch}
		<fieldset class="pic-switch" data-picture-switch data-control-group="form" data-control-kind="radios">
			<legend class="pic-switch-legend">{pictureSwitchLegend}</legend>
			<div class="pic-switch-options">
				<label class="pic-option">
					<input type="radio" name={radioName} value="ring" checked data-picture-choice>
					<span>{pictureRingLabel}</span>
				</label>
				<label class="pic-option">
					<input type="radio" name={radioName} value="bars" data-picture-choice>
					<span>{pictureBarsLabel}</span>
				</label>
			</div>
		</fieldset>
	{/if}

	<div class="explorer-grid">
		<div class="pics">
			<div class="pic-ring">
				<div class={`ring-box${outerRing ? " ring-box-outer" : ""}`}>
					<svg
						class="ring-svg"
						viewBox={`0 0 ${ringData.svgWidth} ${ringData.svgHeight}`}
						data-inner-r={innerRadius}
						aria-hidden="true"
						focusable="false"
					>
						<defs>
							<pattern id={`${blockId}-unassigned-dots`} width="7" height="7" patternUnits="userSpaceOnUse">
								<rect width="7" height="7" class="unassigned-dot-bg" />
								<circle cx="3.5" cy="3.5" r="1.8" class="unassigned-dot" />
							</pattern>
							<pattern
								id={`${blockId}-other-stripes`}
								width="6"
								height="6"
								patternUnits="userSpaceOnUse"
								patternTransform="rotate(45)"
							>
								<rect width="6" height="6" class="other-stripe-bg" />
								<line x1="0" y1="0" x2="0" y2="6" class="other-stripe-line" />
							</pattern>
						</defs>
						<g transform={`translate(${ringData.ringCx}, ${ringData.ringCy})`}>
							{#if outerPaths}
								{#each outerPaths.muted as slice, idx (idx)}
									{#if slice.href}
										<!-- biome-ignore lint/a11y/useAnchorContent: pointer-only outer-ring sibling link; keyboard and screen-reader navigation uses the trail and ranked list -->
										<a class="ring-rest-slice" href={slice.href} tabindex="-1" aria-hidden="true" data-outer-slice>
											{#if slice.title}
												<title lang={slice.titleLang}>{slice.title}</title>
											{/if}
											<path class="ring-rest" d={slice.path} />
										</a>
									{:else}
										<g class="ring-rest-slice" data-outer-slice>
											{#if slice.title}
												<title lang={slice.titleLang}>{slice.title}</title>
											{/if}
											<path class="ring-rest" d={slice.path} />
										</g>
									{/if}
								{/each}
								<g class="ring-hl-slice">
									{#if outerPaths.highlightTitle}
										<title lang={outerPaths.highlightTitleLang}>{outerPaths.highlightTitle}</title>
									{/if}
									<path
										class={`ring-hl slot-${outerPaths.colorSlot}`}
										d={outerPaths.highlight}
										fill={outerPaths.colorSlot === "unassigned" ? `url(#${blockId}-unassigned-dots)` : undefined}
										data-unassigned-pattern={outerPaths.colorSlot === "unassigned" ? "" : undefined}
									/>
								</g>
							{/if}

							{#each ringData.arcs as item (item.segment.key)}
								{@const segHref = item.segment.href ?? (item.segment.isOther ? "#rest" : undefined)}
								{@const isUnassignedPattern = item.segment.colorSlot === "unassigned" && !item.segment.colorShade}
								{@const isOtherPattern = item.segment.colorSlot === "other" && !item.segment.colorShade}
								{@const segFill = isUnassignedPattern
									? `url(#${blockId}-unassigned-dots)`
									: isOtherPattern
										? `url(#${blockId}-other-stripes)`
										: undefined}
								{#if segHref}
									<!-- biome-ignore lint/a11y/useAnchorContent: pointer-only ring segment link; keyboard and screen-reader navigation uses the ranked BarRow list -->
									<a
										href={segHref}
										tabindex="-1"
										aria-hidden="true"
										data-ring-segment={item.segment.key}
										data-seg={item.segment.key}
									>
										<title lang={item.segment.labelLang}>
											{item.segment.label}: {item.segment.amountExact} ({item.segment.shareLabel})
										</title>
										<path
											class={`ring-seg slot-${item.segment.colorSlot}${item.segment.colorShade ? ` shade-${item.segment.colorShade}` : ""}`}
											d={item.path}
											fill={segFill}
											data-unassigned-pattern={isUnassignedPattern ? "" : undefined}
											data-other-pattern={isOtherPattern ? "" : undefined}
										/>
									</a>
								{:else}
									<g data-ring-segment={item.segment.key} data-seg={item.segment.key}>
										<title lang={item.segment.labelLang}>
											{item.segment.label}: {item.segment.amountExact} ({item.segment.shareLabel})
										</title>
										<path
											class={`ring-seg slot-${item.segment.colorSlot}${item.segment.colorShade ? ` shade-${item.segment.colorShade}` : ""}`}
											d={item.path}
											fill={segFill}
											data-unassigned-pattern={isUnassignedPattern ? "" : undefined}
											data-other-pattern={isOtherPattern ? "" : undefined}
										/>
									</g>
								{/if}
							{/each}
						</g>

						{#each ringData.arcs as item (item.segment.key)}
							<polyline class="ring-leader" points={item.leaderPoints} />
							{#if item.showFullLabel}
								<text
									class="ring-label ring-label-full tnum"
									x={item.labelX}
									y={item.labelY}
									text-anchor={item.textAnchor}
									dominant-baseline="middle"
									data-ring-label="full"
								>
									{#if item.nameLines.length > 0}
										{#each item.nameLines as line, lineIdx (lineIdx)}
											<tspan
												class="ring-label-name"
												x={item.labelX}
												dy={lineIdx === 0 ? `${-(item.nameLines.length * 0.55).toFixed(2)}em` : "1.12em"}
												lang={item.segment.labelLang}
											>
												{line}
											</tspan>
										{/each}
										<tspan class="ring-label-pct" x={item.labelX} dy="1.15em">
											{item.segment.shareDirectLabel}
										</tspan>
									{:else}
										{item.segment.shareDirectLabel}
									{/if}
								</text>
							{:else if item.smallNumber !== undefined}
								<text
									class="ring-label ring-label-num tnum"
									x={item.labelX}
									y={item.labelY}
									text-anchor={item.textAnchor}
									dominant-baseline="middle"
									data-ring-label="number"
								>
									{item.smallNumber}
								</text>
							{/if}
						{/each}
					</svg>

					<div class="ring-centre" style={ringData.centreStyle}>
						<span class={`rc-amt tnum${ringData.amtCompact ? " rc-amt-compact" : ""}`} title={centreAmountExact}>
							<span aria-hidden="true">{centreAmountShort}</span>
							<span class="sr-only">{centreAmountExact}</span>
						</span>
						{#if ringData.labelFit.mode === "full"}
							<span class="rc-lbl" lang={centreLabelLang}>{centreLabel}</span>
						{:else}
							<span class={`rc-lbl rc-${ringData.labelFit.mode}`} title={centreLabel}>
								<span class="rc-full" aria-hidden="true" lang={centreLabelLang}>{centreLabel}</span>
								<span class="rc-short" aria-hidden="true" lang={centreLabelLang}>{ringData.labelFit.compactText}</span>
								<span class="sr-only" lang={centreLabelLang}>{centreLabel}</span>
							</span>
						{/if}
						{#if centreSecondary}
							<span class="rc-secondary tnum" title={centreSecondary.amountExact} data-ring-centre-secondary>
								<span class="rc-secondary-lbl">{centreSecondary.label}</span>{" "}
								<span aria-hidden="true">{centreSecondary.amountShort}</span>
								<span class="sr-only">{centreSecondary.amountExact}</span>
							</span>
						{/if}
						{#if parentHref && parentLabel}
							{#if ringData.parentFit.mode === "full"}
								<a class="rc-parent" href={parentHref} data-ring-parent>
									<span class="rc-parent-text">↑ <span lang={parentLabelLang}>{parentLabel}</span></span>
								</a>
							{:else}
								<a
									class={`rc-parent rc-${ringData.parentFit.mode}`}
									href={parentHref}
									title={`↑ ${parentLabel}`}
									data-ring-parent
								>
									<span class="rc-parent-text" aria-hidden="true">
										<span class="rc-full">↑ <span lang={parentLabelLang}>{parentLabel}</span></span>
										<span class="rc-short">↑ <span lang={parentLabelLang}>{ringData.parentFit.compactText}</span></span>
									</span>
									<span class="sr-only">↑ <span lang={parentLabelLang}>{parentLabel}</span></span>
								</a>
							{/if}
						{/if}
					</div>
				</div>

				{#if outerRing}
					<p class="ring-whole-note">
						<strong lang={outerRing.nodeNameLang}>{outerRing.nodeName}</strong>{outerRing.shareNoteAfter}
					</p>
				{/if}
				{#if effectiveOtherNote}
					<p class="ring-other-note" data-other-note>
						<span class="other-swatch slot-other" aria-hidden="true"></span>
						<span>{effectiveOtherNote}</span>
					</p>
				{/if}
				{#if ringNote}
					<p class="ring-only-note" data-ring-only>{ringNote}</p>
				{/if}
			</div>
		</div>

		<div class="explorer-list">
			<ol class="ranked-list">
				{#each rows as row (row.id)}
					{@const isRestRow = row.id === firstOtherRowId}
					<li id={isRestRow ? "rest" : row.anchorId} data-seg={row.segmentKey}>
						{#if isRestRow && row.anchorId}
							<div id={row.anchorId} class="row-anchor-target">
								<BarRow
									label={row.label}
									ariaLabel={row.ariaLabel}
									labelLang={row.labelLang}
									printedLabel={row.printedLabel}
									printedLabelLang={row.printedLabelLang}
									amountShort={row.amountShort}
									amountExact={row.amountExact}
									shareLabel={row.shareLabel}
									share={row.share}
									maxShare={row.maxShare ?? fallbackMaxShare}
									href={row.href}
									colorSlot={row.colorSlot}
									colorShade={row.colorShade}
									foldedInOther={row.segmentKey === "other" && row.colorSlot !== "other"}
									segmentNumber={ringData.smallNumberBySegKey.get(row.segmentKey)}
									subLabel={row.subLabel}
									ringSubLabel={row.ringSubLabel}
									subLabelLang={row.subLabelLang}
									note={row.note}
									reported={row.reported}
								/>
							</div>
						{:else}
							<BarRow
								label={row.label}
								ariaLabel={row.ariaLabel}
								labelLang={row.labelLang}
								printedLabel={row.printedLabel}
								printedLabelLang={row.printedLabelLang}
								amountShort={row.amountShort}
								amountExact={row.amountExact}
								shareLabel={row.shareLabel}
								share={row.share}
								maxShare={row.maxShare ?? fallbackMaxShare}
								href={row.href}
								colorSlot={row.colorSlot}
								colorShade={row.colorShade}
								foldedInOther={row.segmentKey === "other" && row.colorSlot !== "other"}
								segmentNumber={ringData.smallNumberBySegKey.get(row.segmentKey)}
								subLabel={row.subLabel}
								ringSubLabel={row.ringSubLabel}
								subLabelLang={row.subLabelLang}
								note={row.note}
								reported={row.reported}
							/>
						{/if}
					</li>
				{/each}
			</ol>
			<p class="rank-sum tnum">
				<strong>{sumSummaryPrefix} {sumSummaryAmount}</strong>
				<span class="rank-sum-detail">{sumSummaryDetail}</span>
			</p>
			{#if expensesBasisSummary && (expensesBasisNote || lensExplainer)}
				<details class="ring-basis-details" data-ring-basis-details data-print-expand>
					<summary class="ring-basis-summary">{expensesBasisSummary}</summary>
					{#if expensesBasisNote}
						<p class="ring-basis-note" data-ring-basis-note>{expensesBasisNote}</p>
					{/if}
					{#if lensExplainer}
						<p class="ring-basis-note" data-lens-explainer>
							{lensExplainer}{#if lensGlossaryHref && lensGlossaryLabel}
								{" "}<a class="ring-basis-link" href={lensGlossaryHref}>{lensGlossaryLabel}</a>
							{/if}
						</p>
					{/if}
				</details>
			{:else if expensesBasisNote}
				<p class="ring-basis-note" data-ring-basis-note>{expensesBasisNote}</p>
			{/if}
		</div>
	</div>
</div>

<style>
.level-explorer {
	display: grid;
	gap: 1.1rem;
	scroll-margin-top: 5.5rem;
}

.pic-switch {
	margin: 0;
	min-inline-size: 0;
	width: fit-content;
	max-width: 100%;
	display: flex;
	flex-direction: column;
	gap: 0.2rem;
	padding: 0.25rem 0.45rem 0.3rem;
	border: 1px solid var(--arbo-hairline);
	border-radius: var(--radius);
	background: var(--surface);
}

.pic-switch-legend {
	float: left;
	width: 100%;
	padding: 0 0.15rem;
	font-size: 0.75rem;
	font-weight: 620;
	line-height: 1.15;
	letter-spacing: 0.01em;
	color: var(--muted);
}

.pic-switch-options {
	display: inline-flex;
	flex-wrap: wrap;
	align-items: stretch;
	gap: 0.2rem;
	padding: 0.12rem;
	border-radius: calc(var(--radius) - 2px);
	background: var(--surface-2);
}

.pic-option {
	position: relative;
	display: inline-flex;
	align-items: center;
	justify-content: center;
	min-height: var(--arbo-target);
	padding: 0.2rem 0.75rem;
	border-radius: calc(var(--radius) - 3px);
	border: 1px solid transparent;
	background: transparent;
	color: var(--ink);
	font-size: 0.88rem;
	font-weight: 540;
	line-height: 1.2;
	cursor: pointer;
}

.pic-option:hover {
	background: var(--surface);
	border-color: var(--arbo-hairline);
}

.pic-option input {
	position: absolute;
	opacity: 0;
	width: 1px;
	height: 1px;
	margin: 0;
}

.pic-option:has(input:checked),
:global(html[data-picture="bars"]) .pic-option:has(input[value="bars"]) {
	background: var(--surface);
	border-color: var(--arbo-border-strong);
	color: var(--ink);
	font-weight: 650;
}

.pic-option:has(input:checked) span::before,
:global(html[data-picture="bars"]) .pic-option:has(input[value="bars"]) span::before {
	content: "✓ ";
	white-space: pre;
	color: var(--area-text);
}

:global(html[data-picture="bars"]) .pic-option:has(input[value="ring"]) {
	background: transparent;
	border-color: transparent;
	color: var(--ink);
	font-weight: 540;
}

:global(html[data-picture="bars"]) .pic-option:has(input[value="ring"]) span::before {
	content: none;
}

.pic-option:has(input:focus-visible) {
	outline: var(--arbo-focus-width) solid var(--focus);
	outline-offset: 2px;
}

.explorer-grid {
	display: grid;
	grid-template-columns: minmax(0, 1fr);
	gap: 1.75rem;
	align-items: start;
}

@media (min-width: 900px) {
	.explorer-grid {
		grid-template-columns: minmax(22rem, 31rem) minmax(0, 1fr);
		column-gap: 2.5rem;
	}

	.pics {
		position: sticky;
		top: 5.5rem;
	}
}

/* Bars mode (no JavaScript via :has() either inside LevelExplorer or from ControlBar in <main>,
   plus pre-paint persisted html[data-picture="bars"]): remove the ring, span the list full width,
   thicken bars to 1.25 rem, scale to the largest value, and place the amount at the bar's end. */
.level-explorer:has(input[value="bars"]:checked) .pics,
:global(main:has(input[type="radio"][data-picture-choice][value="bars"]:checked)) .level-explorer .pics,
:global(html[data-picture="bars"]) .level-explorer .pics {
	display: none;
}

.level-explorer:has(input[value="bars"]:checked) .explorer-grid,
:global(main:has(input[type="radio"][data-picture-choice][value="bars"]:checked)) .level-explorer .explorer-grid,
:global(html[data-picture="bars"]) .level-explorer .explorer-grid {
	grid-template-columns: minmax(0, 1fr);
}

.level-explorer:has(input[value="bars"]:checked) :global(.bar-row:not(.is-unreported)),
:global(main:has(input[type="radio"][data-picture-choice][value="bars"]:checked))
	.level-explorer
	:global(.bar-row:not(.is-unreported)),
:global(html[data-picture="bars"]) .level-explorer :global(.bar-row:not(.is-unreported)) {
	display: grid;
	grid-template-columns: minmax(0, 1fr) 13.5rem;
	grid-template-areas:
		"label label"
		"track values"
		"sub sub"
		"note note";
	gap: 0.35rem 0.75rem;
}

.level-explorer:has(input[value="bars"]:checked) :global(.bar-row:not(.is-unreported) .bar-values),
:global(main:has(input[type="radio"][data-picture-choice][value="bars"]:checked))
	.level-explorer
	:global(.bar-row:not(.is-unreported) .bar-values),
:global(html[data-picture="bars"]) .level-explorer :global(.bar-row:not(.is-unreported) .bar-values) {
	justify-self: end;
}

@media (max-width: 34rem) {
	.level-explorer:has(input[value="bars"]:checked) :global(.bar-row:not(.is-unreported)),
	:global(main:has(input[type="radio"][data-picture-choice][value="bars"]:checked))
		.level-explorer
		:global(.bar-row:not(.is-unreported)),
	:global(html[data-picture="bars"]) .level-explorer :global(.bar-row:not(.is-unreported)) {
		grid-template-columns: minmax(0, 1fr) clamp(9.5rem, 48vw, 11.5rem);
		grid-template-areas:
			"label label"
			"track values"
			"sub sub"
			"note note";
		gap: 0.25rem 0.5rem;
	}

	.level-explorer:has(input[value="bars"]:checked) :global(.bar-row:not(.is-unreported) .bar-values),
	:global(main:has(input[type="radio"][data-picture-choice][value="bars"]:checked))
		.level-explorer
		:global(.bar-row:not(.is-unreported) .bar-values),
	:global(html[data-picture="bars"]) .level-explorer :global(.bar-row:not(.is-unreported) .bar-values) {
		justify-self: end;
		justify-content: flex-end;
		flex-wrap: wrap;
		white-space: normal;
		gap: 0.1rem 0.45rem;
	}
}

.level-explorer:has(input[value="bars"]:checked) :global(.bar-track-wrap),
:global(main:has(input[type="radio"][data-picture-choice][value="bars"]:checked))
	.level-explorer
	:global(.bar-track-wrap),
:global(html[data-picture="bars"]) .level-explorer :global(.bar-track-wrap) {
	height: 1.25rem;
	border-radius: var(--radius);
}

.level-explorer:has(input[value="bars"]:checked) :global(.bar-fill-share),
:global(main:has(input[type="radio"][data-picture-choice][value="bars"]:checked))
	.level-explorer
	:global(.bar-fill-share),
:global(html[data-picture="bars"]) .level-explorer :global(.bar-fill-share) {
	display: none;
}

.level-explorer:has(input[value="bars"]:checked) :global(.bar-fill-scaled),
:global(main:has(input[type="radio"][data-picture-choice][value="bars"]:checked))
	.level-explorer
	:global(.bar-fill-scaled),
:global(html[data-picture="bars"]) .level-explorer :global(.bar-fill-scaled) {
	display: block;
}

/* In bar mode, hide ring-only cross-reference numbers, the folded-in-ring indicator
   and ring-only notes while keeping each row's .bar-mark segment swatch beside its name. */
.level-explorer:has(input[value="bars"]:checked) :global(.bar-num),
.level-explorer:has(input[value="bars"]:checked) :global(.folded-other-ring),
.level-explorer:has(input[value="bars"]:checked) :global(.bar-sub-ring),
.level-explorer:has(input[value="bars"]:checked) :global(.bar-sub-ring-only),
:global(main:has(input[type="radio"][data-picture-choice][value="bars"]:checked)) .level-explorer :global(.bar-num),
:global(main:has(input[type="radio"][data-picture-choice][value="bars"]:checked))
	.level-explorer
	:global(.folded-other-ring),
:global(main:has(input[type="radio"][data-picture-choice][value="bars"]:checked))
	.level-explorer
	:global(.bar-sub-ring),
:global(main:has(input[type="radio"][data-picture-choice][value="bars"]:checked))
	.level-explorer
	:global(.bar-sub-ring-only),
:global(html[data-picture="bars"]) .level-explorer :global(.bar-num),
:global(html[data-picture="bars"]) .level-explorer :global(.folded-other-ring),
:global(html[data-picture="bars"]) .level-explorer :global(.bar-sub-ring),
:global(html[data-picture="bars"]) .level-explorer :global(.bar-sub-ring-only) {
	display: none;
}

.pics {
	min-width: 0;
}

.ring-box {
	position: relative;
	container-type: inline-size;
	width: min(100%, 500px);
	margin-inline: auto;
}

.ring-svg {
	display: block;
	width: 100%;
	height: auto;
}

.unassigned-dot-bg {
	fill: var(--surface);
}

.unassigned-dot {
	fill: var(--hh-unassigned);
}

.other-stripe-bg {
	fill: var(--hh-other);
}

.other-stripe-line {
	stroke: var(--hh-other-stripe);
	stroke-width: 2.4;
}

.ring-seg:not([data-unassigned-pattern]):not([data-other-pattern]) {
	fill: var(--hh-color);
}

.ring-seg {
	stroke: var(--ground);
	stroke-width: 2;
}

.ring-seg[data-unassigned-pattern] {
	stroke: var(--hh-unassigned);
	stroke-width: 1.5;
}

.ring-seg[data-other-pattern] {
	stroke: var(--hh-other-stripe);
	stroke-width: 1.5;
}

.ring-rest {
	fill: var(--arbo-cat-slate);
	stroke: var(--ground);
	stroke-width: 1.5;
}

a.ring-rest-slice {
	cursor: pointer;
}

a.ring-rest-slice:hover .ring-rest {
	fill: var(--blue);
}

.ring-hl:not([data-unassigned-pattern]) {
	fill: var(--hh-color);
}

.ring-hl {
	stroke: var(--ground);
	stroke-width: 1.5;
}

.ring-hl[data-unassigned-pattern] {
	stroke: var(--hh-unassigned);
	stroke-width: 1.5;
}

.ring-leader {
	fill: none;
	stroke: var(--arbo-border-strong);
	stroke-width: 1.25;
	stroke-linecap: round;
	stroke-linejoin: round;
}

.ring-label {
	fill: var(--ink);
	font-size: 20px;
	font-weight: 600;
	font-family: var(--body);
	paint-order: stroke;
	stroke: var(--ground);
	stroke-width: 3.5px;
	stroke-linejoin: round;
}

.ring-label-name {
	font-size: 20px;
	font-weight: 560;
}

.ring-label-pct {
	font-size: 20.4px;
	font-weight: 650;
}

.ring-label-num {
	font-size: 20.4px;
	font-weight: 700;
}

.ring-centre {
	position: absolute;
	inset: 28.1% 31.2%;
	display: flex;
	flex-direction: column;
	align-items: center;
	justify-content: center;
	text-align: center;
	gap: 0.02rem;
	pointer-events: none;
}

.ring-box-outer .ring-centre {
	inset: 30.5% 30.7%;
}

.rc-amt {
	font-size: clamp(0.75rem, 3.1cqi, 1.02rem);
	font-weight: 650;
	line-height: 1.2;
	letter-spacing: -0.02em;
	color: var(--ink);
	max-width: 100%;
	white-space: nowrap;
}

.rc-amt-compact {
	font-size: clamp(0.65rem, 2.55cqi, 0.92rem);
	letter-spacing: -0.03em;
}

.rc-lbl {
	font-size: clamp(0.75rem, 2.95cqi, 0.8rem);
	line-height: 1.22;
	color: var(--muted);
	max-width: 100%;
	overflow-wrap: break-word;
	hyphens: auto;
}

.rc-secondary {
	margin-top: 0.1rem;
	padding-top: 0.1rem;
	border-top: 1px solid var(--arbo-hairline);
	font-size: clamp(0.75rem, 2.7cqi, 0.78rem);
	font-weight: 600;
	line-height: 1.2;
	color: var(--ink);
	max-width: 100%;
}

.rc-secondary-lbl {
	font-weight: 500;
	color: var(--muted);
}

.rc-parent {
	pointer-events: auto;
	display: inline-flex;
	align-items: center;
	justify-content: center;
	min-width: var(--arbo-target);
	min-height: var(--arbo-target);
	padding: 0.1rem 0.15rem;
	margin-top: -0.45rem;
	font-size: clamp(0.75rem, 2.95cqi, 0.8rem);
	line-height: 1.22;
	font-weight: 600;
	color: var(--blue);
	text-decoration: underline;
	text-underline-offset: 0.12em;
	max-width: 96%;
	overflow-wrap: break-word;
	hyphens: auto;
}

.rc-parent-text {
	min-width: 0;
	max-width: 100%;
}

.rc-short {
	display: none;
}

.rc-compact-always .rc-full {
	display: none;
}

.rc-compact-always .rc-short {
	display: inline;
}

@container (max-width: 28rem) {
	.rc-compact-sm .rc-full {
		display: none;
	}

	.rc-compact-sm .rc-short {
		display: inline;
	}
}

@container (max-width: 21rem) {
	.rc-parent {
		max-width: 96%;
		padding: 0 0.05rem;
		margin-top: -0.5rem;
		line-height: 1.12;
	}
}

@container (max-width: 20.5rem) {
	.rc-compact-xs .rc-full {
		display: none;
	}

	.rc-compact-xs .rc-short {
		display: inline;
	}
}

.rc-parent:hover {
	color: var(--blue-hover);
}

.ring-whole-note {
	margin: 0.6rem auto 0;
	text-align: center;
	font-size: 0.88rem;
	color: var(--muted);
	max-width: 34ch;
}

.ring-whole-note strong {
	color: var(--ink);
}

.ring-other-note {
	margin: 0.55rem auto 0;
	display: flex;
	align-items: center;
	justify-content: center;
	gap: 0.45rem;
	font-size: 0.84rem;
	color: var(--muted);
	max-width: 36ch;
}

.ring-only-note {
	margin: 0.55rem auto 0;
	text-align: center;
	font-size: 0.84rem;
	line-height: 1.45;
	color: var(--muted);
	max-width: 38ch;
}

.other-swatch {
	flex: none;
	width: 0.75rem;
	height: 0.75rem;
	border-radius: 3px;
}

.explorer-list {
	min-width: 0;
}

.ranked-list {
	list-style: none;
	margin: 0;
	padding: 0;
	border-top: 1px solid var(--arbo-hairline);
}

.ranked-list li[id],
.row-anchor-target {
	scroll-margin-top: 5.5rem;
}

.rank-sum {
	margin: 0.9rem 0 0;
	font-size: 0.9rem;
	color: var(--muted);
	display: flex;
	flex-wrap: wrap;
	gap: 0.25rem 0.5rem;
}

.rank-sum strong {
	color: var(--ink);
}

.ring-basis-details {
	margin-top: 0.75rem;
	max-width: 68ch;
}

.ring-basis-summary {
	display: inline-flex;
	align-items: center;
	min-height: var(--arbo-target);
	font-size: 0.88rem;
	font-weight: 560;
	color: var(--blue);
	cursor: pointer;
}

.ring-basis-summary:hover {
	color: var(--blue-hover);
}

.ring-basis-note {
	margin: 0.25rem 0 0;
	font-size: 0.86rem;
	line-height: 1.48;
	color: var(--muted);
	max-width: 64ch;
}

.ring-basis-note + .ring-basis-note {
	margin-top: 0.45rem;
}

.ring-basis-link {
	display: inline-flex;
	align-items: center;
	min-height: 1.5rem;
	padding-block: 0.15rem;
	color: var(--blue);
	text-decoration: underline;
	text-underline-offset: 2px;
}

.ring-basis-link:hover {
	color: var(--blue-hover);
}
</style>
