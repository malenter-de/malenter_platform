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
// Unified picture block for the start page, every level page, income/expense
// kinds, topics, and unit expense kinds (concept rule 3, updated 2026-12-24):
// one large centered ring (~400 px desktop, ~290 px phone, thick band, fixed
// size independent of name length or part count), answer sentence and
// "Kreis | Balken" switch directly above it (without "Form"), plain ranked
// list below it with no bars in ring form, and full-width scaled bars replacing
// the ring on selection without JavaScript (CSS :has()) plus localStorage
// persistence. Renders pure build-time SVG with d3-shape arcs; imports no
// catalogue, locale module, or formatter.
import { arc as d3Arc, pie as d3Pie } from "d3-shape";
import type { TermPopoverData, TermTextSegment } from "../lib/terms.ts";
import BarRow from "./BarRow.svelte";
import PerResidentAmount from "./PerResidentAmount.svelte";
import Term from "./Term.svelte";

type ChartSlot = "1" | "2" | "3" | "4" | "5" | "6" | "7" | "8" | "other" | "unassigned" | "neutral";
type ShadeStep = 1 | 2 | 3 | 4 | 5;

export interface RingAnswerRun {
	text: string;
	lang?: string;
	term?: TermPopoverData;
}

export interface RingAnswerSentence {
	text: string;
	runs: readonly RingAnswerRun[];
}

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
	subLabelSegments?: readonly TermTextSegment[];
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
	/** Render the built-in picture switch directly above the picture (true everywhere). */
	showPictureSwitch?: boolean;
	pictureSwitchLegend: string;
	pictureRingLabel: string;
	pictureBarsLabel: string;
	/** Factual read-off sentence directly above the ring answering its question. */
	answerSentence?: RingAnswerSentence | null;
	centreAmountShort: string;
	centreAmountExact: string;
	centreLabel: string;
	centreLabelLang?: string;
	/** Retained for caller compatibility; desktop ring width stays fixed regardless of label lengths. */
	maxSvgWidth?: number;
	/** Optional second total shown in the ring centre when split and totals come from different bases. */
	centreSecondary?: RingCentreSecondary | null;
	/** Optional link in the ring's centre back up to the parent level ("↑ {parent}"). */
	parentHref?: string;
	parentLabel?: string;
	parentLabelLang?: string;
	sumSummaryPrefix: string;
	sumSummaryAmount: string;
	sumSummaryDetail: string;
	exactSumToggleLabel?: string;
	rows: readonly ExplorerRow[];
	segments: readonly ExplorerSegment[];
	/** Optional visual tail-slice group folded into a single striped "other" ring wedge. */
	otherSliceGroup?: ExplorerOtherSliceGroup | null;
	outerRing?: OuterRingProps | null;
	/** Optional visible note naming the combined "Other" segment when > 7 children exist. */
	otherNote?: string;
	/** Optional ring-only note shown inside .pics (e.g. negative expense kinds omitted from ring), hidden in bars mode. */
	ringNote?: string;
	/** Optional per-resident line directly below the ring (above the list) on pages without a totals strip. */
	belowRingPerResident?: { roundedLabel: string; exactLabel: string } | null;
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
	answerSentence = null,
	centreAmountShort,
	centreAmountExact,
	centreLabel,
	centreLabelLang,
	centreSecondary = null,
	parentHref,
	parentLabel,
	parentLabelLang,
	sumSummaryPrefix,
	sumSummaryAmount,
	sumSummaryDetail,
	exactSumToggleLabel,
	rows,
	segments,
	otherSliceGroup = null,
	outerRing = null,
	otherNote,
	ringNote,
	belowRingPerResident = null,
	expensesBasisSummary,
	expensesBasisNote,
	lensExplainer,
	lensGlossaryHref,
	lensGlossaryLabel,
}: Props = $props();

// Fixed desktop geometry (1:1 CSS px at >= 960 px container width):
// outerRadius = 200 -> 400 px diameter; innerRadius = 132 -> 66 % hole (68 px thick band).
const DESKTOP_W = 960;
const DESKTOP_CX = DESKTOP_W / 2;
const DESKTOP_MIN_H = 456;
const DESKTOP_MAX_H = 520;
const DESKTOP_INNER_R = 132;
const DESKTOP_OUTER_R = 200;

// Fixed narrow/phone geometry (1:1 CSS px at 375 px viewport where .wrap = 343 px):
// outerRadius = 145 -> ~286-290 px diameter; innerRadius = 95 -> 65.5 % hole (50 px thick band).
// Width stays fixed at 348 so ring diameter never varies; vertical padding expands only when
// an outer context ring or outside number key needs clearance.
const NARROW_W = 348;
const NARROW_CX = NARROW_W / 2;
const NARROW_INNER_R = 95;
const NARROW_OUTER_R = 145;

// 5.6 % share (~0.3519 rad): segments at or above this carry short name + percentage; smaller ones carry a number.
const MIN_LABEL_SHARE = 0.056;
const MIN_LABEL_ANGLE = MIN_LABEL_SHARE * Math.PI * 2;

/** Split a single paragraph into balanced word-boundary lines, gluing standalone "…" to the preceding word. */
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
function wrapRingLabel(text: string, maxLineChars = 22): string[] {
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

/**
 * Wrap a ring label into balanced word-boundary lines that actually fit within `availW`
 * (using the free horizontal width and up to `maxLines` lines before shortening).
 */
function fitRingLabelLines(
	text: string,
	availW: number,
	maxLines = 3,
	fontPx = 15.5,
): { lines: string[]; fits: boolean } {
	const trimmed = text.trim();
	if (!trimmed) return { lines: [], fits: true };
	const lineFits = (lines: string[]) =>
		lines.length > 0 && lines.length <= maxLines && lines.every((l) => estimateTextWidth(l, fontPx) <= availW);

	// Try from generous to tighter line widths so labels use all available width first (2 lines preferred over 3).
	const startChars = Math.max(12, Math.floor((availW - 6) / (fontPx * 0.52)));
	for (const limit of [2, maxLines]) {
		for (let chars = startChars; chars >= 10; chars -= 2) {
			const candidate = trimmed.includes("\n")
				? trimmed
						.split("\n")
						.map((p) => p.trim())
						.filter(Boolean)
						.flatMap((p) => wrapRingParagraph(p, chars, 2))
				: wrapRingParagraph(trimmed, chars, limit);
			if (candidate.length <= limit && lineFits(candidate)) {
				return { lines: candidate, fits: true };
			}
		}
	}

	// Still too wide/long: shorten at a word boundary to fit within `availW` and up to `maxLines` lines.
	const words = trimmed.replace(/\s+/g, " ").split(" ").filter(Boolean);
	for (let count = words.length - 1; count >= 1; count -= 1) {
		const head = words
			.slice(0, count)
			.join(" ")
			.replace(/[,;:–—-]+$/, "");
		const shortened = `${head} …`;
		for (const limit of [2, maxLines]) {
			for (let chars = startChars; chars >= 10; chars -= 2) {
				const candidate = wrapRingParagraph(shortened, chars, limit);
				if (candidate.length <= limit && lineFits(candidate)) {
					return { lines: candidate, fits: true };
				}
			}
		}
	}

	return { lines: [], fits: false };
}

interface Pt2 {
	x: number;
	y: number;
}

interface Box2 {
	left: number;
	right: number;
	top: number;
	bottom: number;
}

/** True when open segments a1->a2 and b1->b2 properly intersect or cross within 1 px tolerance. */
function segmentsCross(a1: Pt2, a2: Pt2, b1: Pt2, b2: Pt2): boolean {
	const cross = (p: Pt2, q: Pt2, r: Pt2) => (q.x - p.x) * (r.y - p.y) - (q.y - p.y) * (r.x - p.x);
	const d1 = cross(a1, a2, b1);
	const d2 = cross(a1, a2, b2);
	const d3 = cross(b1, b2, a1);
	const d4 = cross(b1, b2, a2);
	if (((d1 > 0 && d2 < 0) || (d1 < 0 && d2 > 0)) && ((d3 > 0 && d4 < 0) || (d3 < 0 && d4 > 0))) {
		return true;
	}
	return false;
}

/** True when segment p1->p2 enters or touches axis-aligned box. */
function segmentHitsBox(p1: Pt2, p2: Pt2, box: Box2): boolean {
	if (Math.max(p1.x, p2.x) < box.left || Math.min(p1.x, p2.x) > box.right) return false;
	if (Math.max(p1.y, p2.y) < box.top || Math.min(p1.y, p2.y) > box.bottom) return false;
	const inside = (p: Pt2) => p.x >= box.left && p.x <= box.right && p.y >= box.top && p.y <= box.bottom;
	if (inside(p1) || inside(p2)) return true;
	const tl = { x: box.left, y: box.top };
	const tr = { x: box.right, y: box.top };
	const br = { x: box.right, y: box.bottom };
	const bl = { x: box.left, y: box.bottom };
	return (
		segmentsCross(p1, p2, tl, tr) ||
		segmentsCross(p1, p2, tr, br) ||
		segmentsCross(p1, p2, br, bl) ||
		segmentsCross(p1, p2, bl, tl)
	);
}

/** True when the interior of segment p1->p2 cuts inside circle (cx, cy, r). */
function segmentCutsCircle(p1: Pt2, p2: Pt2, cx: number, cy: number, r: number): boolean {
	const dx = p2.x - p1.x;
	const dy = p2.y - p1.y;
	const lenSq = dx * dx + dy * dy;
	if (lenSq < 1e-6) return false;
	// Clamp t to [0.08, 1] so the rim start point p0 just outside desktopEdgeR never triggers a false hit.
	const tRaw = ((cx - p1.x) * dx + (cy - p1.y) * dy) / lenSq;
	const t = Math.max(0.08, Math.min(1, tRaw));
	const px = p1.x + t * dx;
	const py = p1.y + t * dy;
	return Math.hypot(px - cx, py - cy) < r;
}

/** Estimate proportional SVG text width in user units so labels stay cleanly inside the fixed viewBox. */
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
	return units * fontPx + 6;
}

const pieLayout = d3Pie<ExplorerSegment>()
	.sort(null)
	.value((d) => Math.max(0, d.value));

const restId = $derived(blockId === "bild" ? "rest" : `${blockId}-rest`);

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
		href: otherSliceGroup.href ?? `#${restId}`,
	};
	return {
		segment,
		note: otherSliceGroup.count > 0 ? otherSliceGroup.formatNote(shareLabel) : undefined,
	};
});

const effectiveSegments = $derived(foldedOther.segment ? [...segments, foldedOther.segment] : segments);
const effectiveOtherNote = $derived(otherNote ?? foldedOther.note);

const ringData = $derived.by(() => {
	const desktopArcGen = d3Arc<ReturnType<typeof pieLayout>[number]>()
		.innerRadius(DESKTOP_INNER_R)
		.outerRadius(DESKTOP_OUTER_R)
		.padAngle(0.012);

	const narrowArcGen = d3Arc<ReturnType<typeof pieLayout>[number]>()
		.innerRadius(NARROW_INNER_R)
		.outerRadius(NARROW_OUTER_R)
		.padAngle(0.012);

	const desktopEmptyPath =
		d3Arc<{ startAngle: number; endAngle: number }>().innerRadius(DESKTOP_INNER_R).outerRadius(DESKTOP_OUTER_R)({
			startAngle: 0,
			endAngle: Math.PI * 2,
		}) ?? "";
	const narrowEmptyPath =
		d3Arc<{ startAngle: number; endAngle: number }>().innerRadius(NARROW_INNER_R).outerRadius(NARROW_OUTER_R)({
			startAngle: 0,
			endAngle: Math.PI * 2,
		}) ?? "";

	const desktopEdgeR = outerRing ? 211 : DESKTOP_OUTER_R;
	const desktopClearR = desktopEdgeR + 8;
	const padY = 10;
	const gapY = 10;

	const rowPositionBySegKey = new Map<string, number>();
	for (let i = 0; i < rows.length; i += 1) {
		const key = rows[i].segmentKey;
		if (!rowPositionBySegKey.has(key)) {
			rowPositionBySegKey.set(key, i + 1);
		}
	}
	const smallNumberBySegKey = new Map<string, number>();
	const narrowNumberBySegKey = new Map<string, number>();
	const printNumberBySegKey = new Map<string, number>();

	interface DesktopArcItem {
		segment: ExplorerSegment;
		path: string;
		narrowPath: string;
		midAngle: number;
		sin: number;
		cos: number;
		side: "right" | "left";
		rowNumber: number;
		showFullLabel: boolean;
		smallNumber: number | undefined;
		narrowNumber: number | undefined;
		printNumber: number | undefined;
		nameLines: string[];
		boxH: number;
		textAnchor: "start" | "end";
		labelX: number;
		labelY: number;
		leaderPoints: string;
		leaderSegs: [Pt2, Pt2][];
		// Narrow phone label placement (inside thick band for >= 5.6 %, outside ring for small numbers).
		narrowLabelX: number;
		narrowLabelY: number;
		narrowPillW: number;
		narrowPillH: number;
		narrowOutside: boolean;
	}

	// A part of 0 EUR keeps its row; a slice without a width would leave a number pointing at nothing.
	// The combined rest stays, because its rows name it.
	const pieArcs = pieLayout(effectiveSegments.filter((s) => s.value > 0 || s.isOther));
	const hasAnyOutsideNarrow = pieArcs.some((datum) => {
		const span = datum.endAngle - datum.startAngle;
		const fitsNarrowInside =
			!datum.data.preferNumberKey && (datum.data.share >= MIN_LABEL_SHARE - 1e-9 || span >= MIN_LABEL_ANGLE - 1e-9);
		return !fitsNarrowInside;
	});
	const narrowHeight = hasAnyOutsideNarrow ? (outerRing ? 354 : 336) : outerRing ? 316 : 300;
	const narrowCy = narrowHeight / 2;
	const arcs: DesktopArcItem[] = pieArcs.map((datum, segIdx) => {
		const midAngle = (datum.startAngle + datum.endAngle) / 2;
		const span = datum.endAngle - datum.startAngle;
		const fitsNarrowInside =
			!datum.data.preferNumberKey && (datum.data.share >= MIN_LABEL_SHARE - 1e-9 || span >= MIN_LABEL_ANGLE - 1e-9);
		// Room-first on desktop (Brief 4 / Session S2): every slice tries a full name on up to
		// three lines first and only falls back to its 1-based number when no place is free.
		const showFullLabel = !datum.data.preferNumberKey;
		const sin = Math.sin(midAngle);
		const cos = Math.cos(midAngle);
		const side: "right" | "left" = sin >= -1e-6 ? "right" : "left";

		const rowNumber = rowPositionBySegKey.get(datum.data.key) ?? segIdx + 1;
		const smallNumber: number | undefined = showFullLabel ? undefined : rowNumber;
		const narrowOutside = !fitsNarrowInside;
		const narrowNumber: number | undefined = narrowOutside ? rowNumber : undefined;
		let nameLines: string[] = [];
		let boxH: number;
		if (showFullLabel) {
			const labelSource = datum.data.shortLabel || datum.data.label;
			nameLines = labelSource ? wrapRingLabel(labelSource, 22) : [];
			boxH = nameLines.length > 0 ? 24 + nameLines.length * 19 : 24;
		} else {
			boxH = 22;
		}

		// Narrow phone band label: percentage pill inside the 50 px band when >= 5.6 %; number key outside otherwise.
		const midR = (NARROW_INNER_R + NARROW_OUTER_R) / 2;
		const narrowOutR = outerRing ? 166 : NARROW_OUTER_R + 12;
		const narrowLabelText = !narrowOutside ? datum.data.shareDirectLabel : String(narrowNumber ?? "");
		const narrowPillW = Math.ceil(estimateTextWidth(narrowLabelText, 14.5) + 4);
		const narrowPillH = 21;
		const narrowLabelX = narrowOutside
			? Math.max(9, Math.min(NARROW_W - 9, Math.round((NARROW_CX + sin * narrowOutR) * 10) / 10))
			: Math.round((NARROW_CX + sin * midR) * 10) / 10;
		const narrowLabelY = narrowOutside
			? Math.max(11, Math.min(narrowHeight - 11, Math.round((narrowCy - cos * narrowOutR) * 10) / 10))
			: Math.round((narrowCy - cos * midR) * 10) / 10;

		return {
			segment: datum.data,
			path: desktopArcGen(datum) ?? "",
			narrowPath: narrowArcGen(datum) ?? "",
			midAngle,
			sin,
			cos,
			side,
			rowNumber,
			showFullLabel,
			smallNumber,
			narrowNumber,
			printNumber: undefined,
			nameLines,
			boxH,
			textAnchor: side === "right" ? "start" : "end",
			labelX: DESKTOP_CX,
			labelY: DESKTOP_MIN_H / 2 - cos * (desktopEdgeR + 24),
			leaderPoints: "",
			leaderSegs: [],
			narrowLabelX,
			narrowLabelY,
			narrowPillW,
			narrowPillH,
			narrowOutside,
		};
	});

	// Relax narrow outside number keys so adjacent small segments never overlap each other.
	const outsideNarrow = arcs.filter((a) => a.narrowOutside).sort((a, b) => a.midAngle - b.midAngle);
	for (let pass = 0; pass < 3; pass += 1) {
		for (let i = 1; i < outsideNarrow.length; i += 1) {
			const prev = outsideNarrow[i - 1];
			const curr = outsideNarrow[i];
			const dx = curr.narrowLabelX - prev.narrowLabelX;
			const dy = curr.narrowLabelY - prev.narrowLabelY;
			const dist = Math.hypot(dx, dy);
			if (dist < 18) {
				const push = (18 - dist) / 2 + 1;
				const nx = dist > 0.1 ? dx / dist : 1;
				const ny = dist > 0.1 ? dy / dist : 0;
				prev.narrowLabelX = Math.max(
					12,
					Math.min(NARROW_W - 12, Math.round((prev.narrowLabelX - nx * push) * 10) / 10),
				);
				prev.narrowLabelY = Math.max(
					13,
					Math.min(narrowHeight - 13, Math.round((prev.narrowLabelY - ny * push) * 10) / 10),
				);
				curr.narrowLabelX = Math.max(
					12,
					Math.min(NARROW_W - 12, Math.round((curr.narrowLabelX + nx * push) * 10) / 10),
				);
				curr.narrowLabelY = Math.max(
					13,
					Math.min(narrowHeight - 13, Math.round((curr.narrowLabelY + ny * push) * 10) / 10),
				);
			}
		}
	}

	const demoteToNumber = (item: DesktopArcItem) => {
		item.showFullLabel = false;
		item.nameLines = [];
		item.boxH = 22;
		item.smallNumber = item.rowNumber;
		item.printNumber = undefined;
		item.narrowOutside = true;
		item.narrowNumber = item.rowNumber;
		const narrowOutR = outerRing ? 166 : NARROW_OUTER_R + 12;
		item.narrowLabelX = Math.max(9, Math.min(NARROW_W - 9, Math.round((NARROW_CX + item.sin * narrowOutR) * 10) / 10));
		item.narrowLabelY = Math.max(
			11,
			Math.min(narrowHeight - 11, Math.round((narrowCy - item.cos * narrowOutR) * 10) / 10),
		);
	};

	const computeLeaderFor = (item: DesktopArcItem, ringCy: number): [Pt2, Pt2][] => {
		const p0: Pt2 = {
			x: Math.round((DESKTOP_CX + item.sin * (desktopEdgeR + 2)) * 10) / 10,
			y: Math.round((ringCy - item.cos * (desktopEdgeR + 2)) * 10) / 10,
		};
		const p1: Pt2 = {
			x: Math.round((DESKTOP_CX + item.sin * (desktopEdgeR + 10)) * 10) / 10,
			y: Math.round((ringCy - item.cos * (desktopEdgeR + 10)) * 10) / 10,
		};
		const end: Pt2 = {
			x: Math.round((item.side === "right" ? item.labelX - 5 : item.labelX + 5) * 10) / 10,
			y: Math.round(item.labelY * 10) / 10,
		};
		const useElbow = item.side === "right" ? p1.x <= end.x : p1.x >= end.x;
		if (useElbow) {
			// When a label is displaced vertically along the ring curve, route via an outer
			// knee if the straight chord p1->end would graze the ring or another slice's stub.
			if (segmentCutsCircle(p1, end, DESKTOP_CX, ringCy, desktopEdgeR + 6)) {
				const knee: Pt2 = { x: end.x, y: p1.y };
				if (!segmentCutsCircle(p1, knee, DESKTOP_CX, ringCy, desktopEdgeR + 2)) {
					item.leaderPoints = `${p0.x},${p0.y} ${p1.x},${p1.y} ${knee.x},${knee.y} ${end.x},${end.y}`;
					item.leaderSegs = [
						[p0, p1],
						[p1, knee],
						[knee, end],
					];
					return item.leaderSegs;
				}
			}
			item.leaderPoints = `${p0.x},${p0.y} ${p1.x},${p1.y} ${end.x},${end.y}`;
			item.leaderSegs = [
				[p0, p1],
				[p1, end],
			];
		} else {
			item.leaderPoints = `${p0.x},${p0.y} ${end.x},${end.y}`;
			item.leaderSegs = [[p0, end]];
		}
		return item.leaderSegs;
	};

	const labelBoxFor = (item: DesktopArcItem): Box2 => {
		let maxW = 20;
		if (item.showFullLabel) {
			maxW = Math.max(
				estimateTextWidth(item.segment.shareDirectLabel, 15.5),
				...item.nameLines.map((l) => estimateTextWidth(l, 15.5)),
			);
		} else {
			maxW = estimateTextWidth(String(item.smallNumber ?? ""), 15.5);
		}
		const left = item.side === "right" ? item.labelX : item.labelX - maxW;
		const right = item.side === "right" ? item.labelX + maxW : item.labelX;
		return {
			left: left - 2,
			right: right + 2,
			top: item.labelY - item.boxH / 2 - 1,
			bottom: item.labelY + item.boxH / 2 + 1,
		};
	};

	const sideOuterAligned: Record<"right" | "left", boolean> = { right: false, left: false };
	const seenLayoutStates = new Set<string>();

	// Desktop side-label relaxation keeping svgWidth FIXED at DESKTOP_W (960) and ringCx FIXED at 480.
	const layoutDesktopArcs = () => {
		const sideTotalHeight = (side: "right" | "left") => {
			const list = arcs.filter((a) => a.side === side);
			if (list.length === 0) return 0;
			return list.reduce((sum, a) => sum + a.boxH, 0) + (list.length - 1) * gapY + 2 * padY;
		};
		const rightH = sideTotalHeight("right");
		const leftH = sideTotalHeight("left");
		const svgHeight = Math.min(DESKTOP_MAX_H, Math.max(DESKTOP_MIN_H, Math.ceil(Math.max(rightH, leftH))));
		const ringCy = svgHeight / 2;

		for (const side of ["right", "left"] as const) {
			const list = arcs.filter((a) => a.side === side);
			for (const item of list) {
				item.labelY = ringCy - item.cos * (desktopEdgeR + 36);
			}
			list.sort((a, b) => a.labelY - b.labelY);
			for (let i = 0; i < list.length; i += 1) {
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
			for (let i = list.length - 1; i >= 0; i -= 1) {
				const curr = list[i];
				const maxBottom = svgHeight - padY - curr.boxH / 2;
				if (i === list.length - 1) {
					if (curr.labelY > maxBottom) curr.labelY = maxBottom;
				} else {
					const next = list[i + 1];
					const maxY = next.labelY - next.boxH / 2 - curr.boxH / 2 - gapY;
					if (curr.labelY > maxY) curr.labelY = maxY;
				}
			}
		}

		// Snapshot pass-start state so `changed` reflects actual net changes after both fitting
		// and collision disambiguation (F1: prevents colliding pairs from skipping the S2 clearance check).
		const prevState = arcs.map((a) => ({
			showFullLabel: a.showFullLabel,
			lines: a.nameLines.join("\n"),
			boxH: a.boxH,
		}));

		// Place labelX cleanly outside the ring contour; measure actual free width beside the ring
		// (wrapping onto up to three lines first before cutting, and only demoting when no place is free).
		for (const item of arcs) {
			const top = item.labelY - item.boxH / 2;
			const bottom = item.labelY + item.boxH / 2;
			const closestDy =
				ringCy >= top && ringCy <= bottom ? 0 : Math.min(Math.abs(top - ringCy), Math.abs(bottom - ringCy));
			const ringX = closestDy < desktopClearR ? Math.sqrt(desktopClearR * desktopClearR - closestDy * closestDy) : 0;
			const offset = sideOuterAligned[item.side] ? desktopClearR + 10 : Math.max(14, ringX + 10);
			item.labelX = item.side === "right" ? DESKTOP_CX + offset : DESKTOP_CX - offset;

			const availW = item.side === "right" ? DESKTOP_W - 8 - item.labelX : item.labelX - 8;
			const labelSource = item.segment.shortLabel || item.segment.label;
			if (item.showFullLabel && labelSource) {
				const fitted = fitRingLabelLines(labelSource, availW, labelSource.includes("\n") ? 4 : 3, 15.5);
				if (fitted.fits && fitted.lines.length > 0) {
					item.nameLines = fitted.lines;
					item.boxH = 24 + fitted.lines.length * 19;
				} else if (!item.segment.isOther) {
					demoteToNumber(item);
				}
			}
		}

		// Guarantee two distinct segments on the same ring never end up shortened to the exact same text
		// or cut before the first word that distinguishes them, even after fitting into availW (H1, F2).
		const normWord = (w: string): string => w.replace(/[,;:]+$/, "").toLowerCase();
		const isPrefix = (pfx: readonly string[], full: readonly string[]): boolean =>
			pfx.length > 0 && pfx.length <= full.length && pfx.every((w, idx) => normWord(w) === normWord(full[idx]));

		const groupCollidingIndices = (
			rendered: readonly string[],
			cutPrefixes: readonly (readonly string[] | null)[],
			fullWords: readonly (readonly string[])[],
		): number[][] => {
			const parent = rendered.map((_, i) => i);
			const find = (x: number): number => {
				let cur = x;
				while (parent[cur] !== cur) {
					parent[cur] = parent[parent[cur]];
					cur = parent[cur];
				}
				return cur;
			};
			for (let i = 0; i < rendered.length; i += 1) {
				for (let j = i + 1; j < rendered.length; j += 1) {
					const sameRendered = rendered[i].toLowerCase() === rendered[j].toLowerCase();
					const cutI = cutPrefixes[i];
					const cutJ = cutPrefixes[j];
					const cutHit =
						(cutI !== null && isPrefix(cutI, fullWords[j])) || (cutJ !== null && isPrefix(cutJ, fullWords[i]));
					if (sameRendered || cutHit) {
						const ra = find(i);
						const rb = find(j);
						if (ra !== rb) parent[rb] = ra;
					}
				}
			}
			const buckets = new Map<number, number[]>();
			for (let i = 0; i < rendered.length; i += 1) {
				const root = find(i);
				const list = buckets.get(root) ?? [];
				list.push(i);
				buckets.set(root, list);
			}
			return [...buckets.values()];
		};

		const disambiguateDesktopGroup = (group: DesktopArcItem[], depth = 0): { lines: string[] }[] | null => {
			if (group.length < 2 || depth > 6) return null;
			const distinctSources = new Set(group.map((g) => (g.segment.shortLabel || g.segment.label).trim().toLowerCase()));
			if (distinctSources.size < 2) return null;
			const wordLists = group.map((g) => (g.segment.shortLabel || g.segment.label).trim().split(/\s+/).filter(Boolean));
			const minLen = Math.min(...wordLists.map((w) => w.length));
			let sharedPrefix = 0;
			while (
				sharedPrefix < minLen &&
				wordLists.every((w) => w[sharedPrefix].toLowerCase() === wordLists[0][sharedPrefix].toLowerCase())
			) {
				sharedPrefix += 1;
			}
			let sharedSuffix = 0;
			while (
				sharedPrefix + sharedSuffix < minLen &&
				wordLists.every(
					(w) =>
						w[w.length - 1 - sharedSuffix].toLowerCase() ===
						wordLists[0][wordLists[0].length - 1 - sharedSuffix].toLowerCase(),
				)
			) {
				sharedSuffix += 1;
			}
			const coreWordLists = wordLists.map((words) => {
				const diffWords = words.slice(sharedPrefix, words.length - sharedSuffix);
				return diffWords.length > 0 ? diffWords : words.slice(sharedPrefix);
			});

			// Keeps the first `keptPrefix` shared words. More than one is only worth it when
			// the name then stands uncut, so the caller steps down until it does.
			const tryFit = (keptPrefix: number): { lines: string[] }[] | null => {
				const fittedList: { lines: string[] }[] = [];
				const renderedCoreCut: (string[] | null)[] = [];
				const renderedFull: string[] = [];
				for (let k = 0; k < group.length; k += 1) {
					const item = group[k];
					const words = wordLists[k];
					const coreWords = coreWordLists[k];
					const core = coreWords.join(" ");
					const kept = words.slice(0, keptPrefix).join(" ");
					const prefixStr = sharedPrefix > 0 ? (kept ? `${kept} … ` : "… ") : "";
					const attempt = core ? `${prefixStr}${core}` : (item.segment.shortLabel || item.segment.label).trim();
					const availW = item.side === "right" ? DESKTOP_W - 8 - item.labelX : item.labelX - 8;
					const fitted = fitRingLabelLines(attempt, availW, 3, 15.5);
					if (!fitted.fits || fitted.lines.length === 0) return null;
					fittedList.push(fitted);
					const flat = fitted.lines.join(" ");
					if (keptPrefix > 1 && flat.endsWith(" …")) return null;
					renderedFull.push(flat);
					if (flat.endsWith(" …")) {
						const withoutTail = flat.slice(0, -2).trim();
						const withoutHead =
							prefixStr && withoutTail.toLowerCase().startsWith(prefixStr.trim().toLowerCase())
								? withoutTail.slice(prefixStr.trim().length).trim()
								: withoutTail;
						const keptWords = withoutHead.split(/\s+/).filter(Boolean);
						renderedCoreCut.push(keptWords.length > 0 ? keptWords : null);
					} else {
						renderedCoreCut.push(null);
					}
				}

				// Refine any proper sub-group whose fitted cores still collide or cut before their differing word (F2).
				const subGroups = groupCollidingIndices(renderedFull, renderedCoreCut, coreWordLists);
				for (const subIndices of subGroups) {
					if (subIndices.length < 2 || subIndices.length === group.length) continue;
					const subItems = subIndices.map((idx) => group[idx]);
					const refined = disambiguateDesktopGroup(subItems, depth + 1);
					if (!refined) return null;
					for (let j = 0; j < subIndices.length; j += 1) {
						fittedList[subIndices[j]] = refined[j];
					}
				}

				const finalRendered = fittedList.map((f) => f.lines.join(" ").toLowerCase());
				if (new Set(finalRendered).size !== fittedList.length) return null;
				// Verify no full-group collision remains unresolved when no proper sub-group split it.
				const unresolved = subGroups.some((sg) => sg.length === group.length);
				if (unresolved) return null;
				return fittedList;
			};

			for (let kept = sharedPrefix - 1; kept > 1; kept -= 1) {
				// Never stop on a joining word: "Unterhaltung und …" says less than "Unterhaltung …".
				if (!/^\p{Lu}/u.test(wordLists[0][kept - 1])) continue;
				const fitted = tryFit(kept);
				if (fitted) return fitted;
			}
			return tryFit(Math.min(1, sharedPrefix)) ?? tryFit(0);
		};

		const visibleArcs = arcs.filter((a) => a.showFullLabel && a.nameLines.length > 0);
		const arcRendered = visibleArcs.map((a) => a.nameLines.join(" "));
		const arcSourceWords = visibleArcs.map((a) =>
			(a.segment.shortLabel || a.segment.label).trim().split(/\s+/).filter(Boolean),
		);
		const arcCutPrefix = arcRendered.map((r) =>
			r.endsWith(" …") ? r.slice(0, -2).trim().split(/\s+/).filter(Boolean) : null,
		);
		for (const indices of groupCollidingIndices(arcRendered, arcCutPrefix, arcSourceWords)) {
			if (indices.length < 2) continue;
			const group = indices.map((idx) => visibleArcs[idx]);
			const chosen = disambiguateDesktopGroup(group);
			if (chosen) {
				for (let k = 0; k < group.length; k += 1) {
					group[k].nameLines = chosen[k].lines;
					group[k].boxH = 24 + chosen[k].lines.length * 19;
				}
			}
		}

		let changed = arcs.some(
			(a, i) =>
				a.showFullLabel !== prevState[i].showFullLabel ||
				a.nameLines.join("\n") !== prevState[i].lines ||
				Math.abs(a.boxH - prevState[i].boxH) > 0.5,
		);
		const stateSig = `${sideOuterAligned.right ? 1 : 0}${sideOuterAligned.left ? 1 : 0}:${arcs
			.map((a) => `${a.showFullLabel ? 1 : 0}:${a.nameLines.join("|")}`)
			.join(";")}`;
		if (changed && seenLayoutStates.has(stateSig)) {
			// Break 2-cycle width oscillations (e.g. 1-line disambiguated -> wider availW near pole -> 3-line full -> narrower)
			// so the S2 clearance check always runs.
			changed = false;
		}
		seenLayoutStates.add(stateSig);

		// S2 clearance check: verify every full label stays inside the picture, does not overlap another
		// label, and no leader line crosses another leader line, another label, or the ring itself.
		// When crowded, demote the smallest-share full-labelled slice to a number.
		for (const item of arcs) {
			computeLeaderFor(item, ringCy);
		}
		if (!changed) {
			const directVictims = new Set<DesktopArcItem>();
			const crowdedSides = new Set<"right" | "left">();
			const recordPairCollision = (a: DesktopArcItem, b: DesktopArcItem) => {
				const cand = [a, b].filter((x) => x.showFullLabel);
				if (cand.length > 0) {
					cand.sort((x, y) => x.segment.share - y.segment.share || y.rowNumber - x.rowNumber);
					directVictims.add(cand[0]);
				} else {
					crowdedSides.add(a.side);
					crowdedSides.add(b.side);
				}
			};

			for (const side of ["right", "left"] as const) {
				if (sideTotalHeight(side) > DESKTOP_MAX_H) {
					crowdedSides.add(side);
				}
			}

			const boxes = arcs.map((a) => labelBoxFor(a));
			for (let i = 0; i < arcs.length; i += 1) {
				const a = arcs[i];
				const ba = boxes[i];
				if (
					a.showFullLabel &&
					(ba.top < padY - 2 || ba.bottom > svgHeight - padY + 2 || ba.left < 2 || ba.right > DESKTOP_W - 2)
				) {
					directVictims.add(a);
				}
				for (const [s1, s2] of a.leaderSegs) {
					if (a.showFullLabel && segmentCutsCircle(s1, s2, DESKTOP_CX, ringCy, desktopEdgeR - 2)) {
						directVictims.add(a);
					}
				}
				for (let j = i + 1; j < arcs.length; j += 1) {
					const b = arcs[j];
					const bb = boxes[j];
					let collides = ba.left < bb.right && bb.left < ba.right && ba.top < bb.bottom && bb.top < ba.bottom;
					if (!collides) {
						for (const [a1, a2] of a.leaderSegs) {
							if (segmentHitsBox(a1, a2, bb)) {
								collides = true;
								break;
							}
							for (const [b1, b2] of b.leaderSegs) {
								if (segmentsCross(a1, a2, b1, b2)) {
									collides = true;
									break;
								}
							}
							if (collides) break;
						}
					}
					if (!collides) {
						for (const [b1, b2] of b.leaderSegs) {
							if (segmentHitsBox(b1, b2, ba)) {
								collides = true;
								break;
							}
						}
					}
					if (collides) {
						recordPairCollision(a, b);
					}
				}
			}

			const alignSides = new Set<"right" | "left">();
			for (const side of crowdedSides) {
				if (!sideOuterAligned[side]) alignSides.add(side);
			}
			for (const v of directVictims) {
				if (!sideOuterAligned[v.side]) alignSides.add(v.side);
			}
			if (alignSides.size > 0) {
				for (const side of alignSides) {
					sideOuterAligned[side] = true;
				}
				seenLayoutStates.clear();
				changed = true;
			} else {
				const candidates: DesktopArcItem[] = [...directVictims];
				if (candidates.length === 0 && crowdedSides.size > 0) {
					for (const a of arcs) {
						if (a.showFullLabel && crowdedSides.has(a.side)) {
							candidates.push(a);
						}
					}
				}
				candidates.sort((x, y) => x.segment.share - y.segment.share || y.rowNumber - x.rowNumber);
				const victim = candidates[0] ?? null;
				if (victim) {
					demoteToNumber(victim);
					seenLayoutStates.clear();
					changed = true;
				}
			}
		}

		return { svgHeight, ringCy, changed };
	};

	let desktopLayout = layoutDesktopArcs();
	for (let pass = 0; pass < arcs.length * 3 + 8 && desktopLayout.changed; pass += 1) {
		desktopLayout = layoutDesktopArcs();
	}

	const { svgHeight, ringCy } = desktopLayout;
	smallNumberBySegKey.clear();
	narrowNumberBySegKey.clear();
	printNumberBySegKey.clear();
	for (const item of arcs) {
		item.labelX = Math.round(item.labelX * 10) / 10;
		item.labelY = Math.round(item.labelY * 10) / 10;
		computeLeaderFor(item, ringCy);
		if (!item.showFullLabel && item.smallNumber !== undefined) {
			smallNumberBySegKey.set(item.segment.key, item.smallNumber);
		} else {
			if (item.narrowOutside && item.narrowNumber !== undefined) {
				narrowNumberBySegKey.set(item.segment.key, item.narrowNumber);
			}
			const renderedFlat = item.nameLines.join(" ");
			if (renderedFlat.includes("…")) {
				item.printNumber = item.rowNumber;
				printNumberBySegKey.set(item.segment.key, item.rowNumber);
			} else {
				item.printNumber = undefined;
			}
		}
	}

	// Plan responsive wrapping/shortening for ring-centre text against exact inscribed hole widths:
	// 320 px viewport (288 px narrow box -> 118 px inner width), 375 px (340 px box -> 140 px),
	// and desktop (960 px box -> 198 px).
	const labelFit = planCentreTextFit(centreLabel, {
		availAt288: 114,
		availAt328: 136,
		availAt448: 194,
		maxLines: 2,
		weightFactor: 1,
	});
	const parentFit = parentLabel
		? planCentreTextFit(parentLabel, {
				availAt288: 110,
				availAt328: 132,
				availAt448: 188,
				maxLines: 2,
				weightFactor: 1.04,
				prefix: "↑ ",
			})
		: { mode: "full" as const, compactText: "" };
	const amtCompact = estimateCentreTextPx(centreAmountShort, 15, 1.05) > 114;

	// If desktop overflow promoted a segment to an outside narrow number key on a page
	// that originally had none, re-evaluate narrow height so outside keys keep clearance.
	const finalHasOutsideNarrow = arcs.some((a) => a.narrowOutside);
	const finalNarrowHeight = finalHasOutsideNarrow ? (outerRing ? 354 : 336) : narrowHeight;
	const finalNarrowCy = finalNarrowHeight / 2;
	if (finalNarrowHeight !== narrowHeight) {
		const dy = finalNarrowCy - narrowCy;
		for (const item of arcs) {
			item.narrowLabelY = Math.round((item.narrowLabelY + dy) * 10) / 10;
		}
	}

	return {
		arcs,
		smallNumberBySegKey,
		narrowNumberBySegKey,
		printNumberBySegKey,
		desktopWidth: DESKTOP_W,
		desktopHeight: svgHeight,
		desktopCx: DESKTOP_CX,
		desktopCy: ringCy,
		narrowHeight: finalNarrowHeight,
		narrowCy: finalNarrowCy,
		desktopEmptyPath,
		narrowEmptyPath,
		labelFit,
		parentFit,
		amtCompact,
	};
});

const outerPaths = $derived.by(() => {
	if (!outerRing) return null;
	const desktopMutedGen = d3Arc<{ startAngle: number; endAngle: number }>()
		.innerRadius(205)
		.outerRadius(209)
		.padAngle(0.01);
	const desktopHlGen = d3Arc<{ startAngle: number; endAngle: number }>().innerRadius(204).outerRadius(210);
	const narrowMutedGen = d3Arc<{ startAngle: number; endAngle: number }>()
		.innerRadius(149)
		.outerRadius(152)
		.padAngle(0.01);
	const narrowHlGen = d3Arc<{ startAngle: number; endAngle: number }>().innerRadius(148).outerRadius(153);
	return {
		desktopMuted: outerRing.slices.map((s) => ({
			path: desktopMutedGen(s) ?? "",
			title: s.title,
			titleLang: s.titleLang,
			href: s.href,
		})),
		desktopHighlight: desktopHlGen(outerRing.highlight) ?? "",
		narrowMuted: outerRing.slices.map((s) => ({
			path: narrowMutedGen(s) ?? "",
			title: s.title,
			titleLang: s.titleLang,
			href: s.href,
		})),
		narrowHighlight: narrowHlGen(outerRing.highlight) ?? "",
		highlightTitle: outerRing.highlight.title,
		highlightTitleLang: outerRing.highlight.titleLang,
		colorSlot: outerRing.colorSlot,
	};
});

const firstOtherRowId = $derived(rows.find((r) => r.segmentKey === "other")?.id ?? null);
const fallbackMaxShare = $derived(rows.reduce((max, r) => (r.reported !== false ? Math.max(max, r.share) : max), 0));
</script>

<div id={blockId} class="level-explorer" data-level-explorer>
	{#if answerSentence || showPictureSwitch}
		<div class="explorer-top" data-explorer-top>
			{#if answerSentence}
				<p class="ring-answer tnum" data-ring-answer>
					{#each answerSentence.runs as run, idx (idx)}
						{#if run.term}
							<Term data={run.term} />
						{:else if run.lang}
							<span lang={run.lang}>{run.text}</span>
						{:else}
							{run.text}
						{/if}
					{/each}
				</p>
			{/if}
			{#if showPictureSwitch}
				<fieldset class="pic-switch" data-picture-switch data-control-group="form" data-control-kind="radios">
					<legend class="sr-only">{pictureSwitchLegend}</legend>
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
		</div>
	{/if}

	<div class="explorer-grid">
		<div class="pics">
			<div class="pic-ring">
				<div class={`ring-box${outerRing ? " ring-box-outer" : ""}`}>
					<!-- Desktop ring SVG: fixed 960 px viewBox, 400 px ring diameter, centered at x = 480. -->
					<svg
						class="ring-svg ring-svg-desktop"
						viewBox={`0 0 ${ringData.desktopWidth} ${ringData.desktopHeight}`}
						data-inner-r={DESKTOP_INNER_R}
						data-outer-r={DESKTOP_OUTER_R}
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
						<g transform={`translate(${ringData.desktopCx}, ${ringData.desktopCy})`}>
							{#if outerPaths}
								{#each outerPaths.desktopMuted as slice, idx (idx)}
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
										d={outerPaths.desktopHighlight}
										fill={outerPaths.colorSlot === "unassigned" ? `url(#${blockId}-unassigned-dots)` : undefined}
										data-unassigned-pattern={outerPaths.colorSlot === "unassigned" ? "" : undefined}
									/>
								</g>
							{/if}

							{#if ringData.arcs.length === 0}
								<path class="ring-empty" d={ringData.desktopEmptyPath} />
							{/if}

							{#each ringData.arcs as item (item.segment.key)}
								{@const segHref = item.segment.href ?? (item.segment.isOther ? `#${restId}` : undefined)}
								{@const isUnassignedPattern = item.segment.colorSlot === "unassigned" && !item.segment.colorShade}
								{@const isOtherPattern = item.segment.colorSlot === "other" && !item.segment.colorShade}
								{@const segFill = isUnassignedPattern
									? `url(#${blockId}-unassigned-dots)`
									: isOtherPattern
										? `url(#${blockId}-other-stripes)`
										: undefined}
								{#if segHref}
									<!-- biome-ignore lint/a11y/useAnchorContent: pointer-only ring segment link; keyboard and screen-reader navigation uses the ranked list -->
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
										<tspan
											class="ring-label-pct"
											data-ring-pct-for={item.segment.key}
											x={item.labelX}
											dy={`${-(item.nameLines.length * 0.56).toFixed(2)}em`}
										>
											{item.segment.shareDirectLabel}
										</tspan>
										{#each item.nameLines as line, lineIdx (lineIdx)}
											<tspan
												class="ring-label-name"
												x={item.labelX}
												dy={lineIdx === 0 ? "1.22em" : "1.14em"}
												lang={item.segment.labelLang}
											>
												{#if lineIdx === 0 && item.printNumber !== undefined}
													<tspan class="ring-label-print-num">{item.printNumber}.{"\u00A0"}</tspan>
												{/if}{line}
											</tspan>
										{/each}
									{:else}
										<tspan class="ring-label-pct" data-ring-pct-for={item.segment.key}>
											{item.segment.shareDirectLabel}
										</tspan>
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

					<!-- Narrow/phone ring SVG: fixed 348 px viewBox width, 286–290 px ring diameter at 375 px, centered at x = 174. -->
					<svg
						class="ring-svg ring-svg-narrow"
						viewBox={`0 0 ${NARROW_W} ${ringData.narrowHeight}`}
						data-inner-r={NARROW_INNER_R}
						data-outer-r={NARROW_OUTER_R}
						aria-hidden="true"
						focusable="false"
					>
						<defs>
							<pattern id={`${blockId}-narrow-unassigned-dots`} width="7" height="7" patternUnits="userSpaceOnUse">
								<rect width="7" height="7" class="unassigned-dot-bg" />
								<circle cx="3.5" cy="3.5" r="1.8" class="unassigned-dot" />
							</pattern>
							<pattern
								id={`${blockId}-narrow-other-stripes`}
								width="6"
								height="6"
								patternUnits="userSpaceOnUse"
								patternTransform="rotate(45)"
							>
								<rect width="6" height="6" class="other-stripe-bg" />
								<line x1="0" y1="0" x2="0" y2="6" class="other-stripe-line" />
							</pattern>
						</defs>
						<g transform={`translate(${NARROW_CX}, ${ringData.narrowCy})`}>
							{#if outerPaths}
								{#each outerPaths.narrowMuted as slice, idx (idx)}
									{#if slice.href}
										<!-- biome-ignore lint/a11y/useAnchorContent: pointer-only outer-ring sibling link -->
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
										d={outerPaths.narrowHighlight}
										fill={outerPaths.colorSlot === "unassigned" ? `url(#${blockId}-narrow-unassigned-dots)` : undefined}
										data-unassigned-pattern={outerPaths.colorSlot === "unassigned" ? "" : undefined}
									/>
								</g>
							{/if}

							{#if ringData.arcs.length === 0}
								<path class="ring-empty" d={ringData.narrowEmptyPath} />
							{/if}

							{#each ringData.arcs as item (item.segment.key)}
								{@const segHref = item.segment.href ?? (item.segment.isOther ? `#${restId}` : undefined)}
								{@const isUnassignedPattern = item.segment.colorSlot === "unassigned" && !item.segment.colorShade}
								{@const isOtherPattern = item.segment.colorSlot === "other" && !item.segment.colorShade}
								{@const segFill = isUnassignedPattern
									? `url(#${blockId}-narrow-unassigned-dots)`
									: isOtherPattern
										? `url(#${blockId}-narrow-other-stripes)`
										: undefined}
								{#if segHref}
									<!-- biome-ignore lint/a11y/useAnchorContent: pointer-only ring segment link -->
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
											d={item.narrowPath}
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
											d={item.narrowPath}
											fill={segFill}
											data-unassigned-pattern={isUnassignedPattern ? "" : undefined}
											data-other-pattern={isOtherPattern ? "" : undefined}
										/>
									</g>
								{/if}
							{/each}
						</g>

						{#each ringData.arcs as item (item.segment.key)}
							{#if !item.narrowOutside}
								<rect
									class="ring-pct-pill"
									x={Math.round((item.narrowLabelX - item.narrowPillW / 2) * 10) / 10}
									y={Math.round((item.narrowLabelY - item.narrowPillH / 2) * 10) / 10}
									width={item.narrowPillW}
									height={item.narrowPillH}
									rx="5"
								/>
								<text
									class="ring-label ring-label-narrow-pct tnum"
									x={item.narrowLabelX}
									y={item.narrowLabelY}
									text-anchor="middle"
									dominant-baseline="central"
									data-ring-label="full"
									data-ring-pct-for={item.segment.key}
								>
									{item.segment.shareDirectLabel}
								</text>
							{:else if (item.smallNumber ?? item.narrowNumber) !== undefined}
								<text
									class="ring-label ring-label-num ring-label-narrow-num tnum"
									x={item.narrowLabelX}
									y={item.narrowLabelY}
									text-anchor="middle"
									dominant-baseline="central"
									data-ring-label="number"
								>
									{item.smallNumber ?? item.narrowNumber}
								</text>
							{/if}
						{/each}
					</svg>

					<div class="ring-centre">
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

		{#if belowRingPerResident}
			<PerResidentAmount
				tag="p"
				class="ring-per-resident"
				roundedLabel={belowRingPerResident.roundedLabel}
				exactLabel={belowRingPerResident.exactLabel}
			/>
		{/if}

		<div class="explorer-list">
			<ol class="ranked-list">
				{#each rows as row (row.id)}
					{@const isRestRow = row.id === firstOtherRowId}
					<li id={isRestRow ? restId : row.anchorId} data-seg={row.segmentKey}>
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
									narrowSegmentNumber={ringData.narrowNumberBySegKey.get(row.segmentKey)}
									printSegmentNumber={ringData.printNumberBySegKey.get(row.segmentKey)}
									subLabel={row.subLabel}
									subLabelSegments={row.subLabelSegments}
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
								narrowSegmentNumber={ringData.narrowNumberBySegKey.get(row.segmentKey)}
								printSegmentNumber={ringData.printNumberBySegKey.get(row.segmentKey)}
								subLabel={row.subLabel}
								subLabelSegments={row.subLabelSegments}
								ringSubLabel={row.ringSubLabel}
								subLabelLang={row.subLabelLang}
								note={row.note}
								reported={row.reported}
							/>
						{/if}
					</li>
				{/each}
			</ol>
			{#if sumSummaryDetail}
				<details class="rank-sum-details" data-rank-sum-details data-print-expand>
					<summary class="rank-sum-summary tnum">
						<strong
							>{sumSummaryPrefix} {sumSummaryAmount}{#if exactSumToggleLabel}
								<span class="inline-sep" aria-hidden="true">{"\u00A0·"}</span>
							{/if}</strong
						>
						{#if exactSumToggleLabel}
							<span class="rank-sum-toggle"> {exactSumToggleLabel}</span>
						{/if}
					</summary>
					<p class="rank-sum-detail tnum" data-rank-sum-detail>{sumSummaryDetail}</p>
				</details>
			{:else}
				<p class="rank-sum tnum">
					<strong>{sumSummaryPrefix} {sumSummaryAmount}</strong>
				</p>
			{/if}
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
	gap: 0.7rem;
	scroll-margin-top: 5.5rem;
}

.explorer-top {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	justify-content: space-between;
	gap: 0.5rem 1.25rem;
}

.ring-answer {
	margin: 0;
	flex: 1 1 24rem;
	font-size: clamp(1rem, 1.55vw, 1.15rem);
	font-weight: 560;
	line-height: 1.38;
	color: var(--ink);
	max-width: 64ch;
}

.pic-switch {
	margin: 0;
	min-inline-size: 0;
	width: fit-content;
	max-width: 100%;
	flex: none;
	padding: 0;
	border: 0;
	background: transparent;
}

.pic-switch-options {
	display: inline-flex;
	flex-wrap: wrap;
	align-items: stretch;
	gap: 0.18rem;
	padding: 0.16rem;
	border: 1px solid var(--arbo-hairline-strong);
	border-radius: var(--radius);
	background: var(--surface-2);
}

.pic-option {
	position: relative;
	display: inline-flex;
	align-items: center;
	justify-content: center;
	min-height: var(--arbo-target);
	padding: 0.2rem 0.85rem;
	border-radius: calc(var(--radius) - 3px);
	border: 1px solid transparent;
	background: transparent;
	color: var(--ink);
	font-size: 0.9rem;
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

/* Single-column flow everywhere: large centered ring above, bar-free list below. */
.explorer-grid {
	display: grid;
	grid-template-columns: minmax(0, 1fr);
	gap: 1.15rem;
	align-items: start;
}

/* Bars mode (no JavaScript via :has() inside LevelExplorer plus pre-paint persisted html[data-picture="bars"]):
   remove the ring, span the list full width, reveal thick scaled bars (>= 1.25 rem) with aligned amounts. */
.level-explorer:has(input[value="bars"]:checked) .pics,
:global(main:has(input[type="radio"][data-picture-choice][value="bars"]:checked)) .level-explorer .pics,
:global(html[data-picture="bars"]) .level-explorer .pics {
	display: none;
}

.level-explorer:has(input[value="bars"]:checked) .explorer-list,
:global(main:has(input[type="radio"][data-picture-choice][value="bars"]:checked)) .level-explorer .explorer-list,
:global(html[data-picture="bars"]) .level-explorer .explorer-list {
	max-width: none;
}

.level-explorer:has(input[value="bars"]:checked) :global(.bar-row:not(.is-unreported)),
:global(main:has(input[type="radio"][data-picture-choice][value="bars"]:checked))
	.level-explorer
	:global(.bar-row:not(.is-unreported)),
:global(html[data-picture="bars"]) .level-explorer :global(.bar-row:not(.is-unreported)) {
	display: grid;
	grid-template-columns: minmax(0, 1fr) 14rem;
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

.level-explorer:has(input[value="bars"]:checked) :global(.bar-track-wrap),
:global(main:has(input[type="radio"][data-picture-choice][value="bars"]:checked))
	.level-explorer
	:global(.bar-track-wrap),
:global(html[data-picture="bars"]) .level-explorer :global(.bar-track-wrap) {
	display: block;
	height: 1.25rem;
	border-radius: var(--radius);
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

	.level-explorer:has(input[value="bars"]:checked) :global(.bar-row:not(.is-unreported) .bar-values-nums),
	:global(main:has(input[type="radio"][data-picture-choice][value="bars"]:checked))
		.level-explorer
		:global(.bar-row:not(.is-unreported) .bar-values-nums),
	:global(html[data-picture="bars"]) .level-explorer :global(.bar-row:not(.is-unreported) .bar-values-nums) {
		flex-direction: row;
		flex-wrap: wrap;
		justify-content: flex-end;
		align-items: baseline;
		white-space: normal;
		gap: 0.1rem 0.45rem;
	}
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

.level-explorer :global(.ring-per-resident) {
	margin: 0.15rem auto 0.25rem;
	text-align: center;
	font-size: 0.88rem;
	line-height: 1.35;
}

.level-explorer:has(input[value="bars"]:checked) :global(.ring-per-resident),
:global(html[data-picture="bars"]) .level-explorer :global(.ring-per-resident) {
	margin-inline: 0;
	text-align: left;
}

.ring-box {
	position: relative;
	container-type: inline-size;
	width: min(100%, 960px);
	margin-inline: auto;
}

.ring-svg {
	display: block;
	width: 100%;
	height: auto;
}

.ring-svg-narrow {
	display: none;
}

@media screen and (max-width: 959px) {
	.ring-box {
		width: min(100%, 420px);
	}

	.ring-svg-desktop {
		display: none;
	}

	.ring-svg-narrow {
		display: block;
	}
}

@media screen and (max-width: 699px) {
	.level-explorer {
		gap: 0.25rem;
	}

	.explorer-top {
		flex-direction: column;
		align-items: stretch;
		gap: 0.2rem;
	}

	.ring-answer {
		flex: 0 1 auto;
		font-size: 0.9rem;
		line-height: 1.26;
	}

	.pic-switch {
		align-self: center;
	}

	.ring-box {
		width: min(100%, 348px);
	}
}

@media screen {
	.ring-label-print-num {
		display: none;
	}
}

@media print {
	.ring-label-print-num {
		font-weight: 650;
	}

	.ring-box {
		width: min(100%, 720px);
	}

	.ring-svg-desktop {
		display: block;
	}

	.ring-svg-narrow {
		display: none;
	}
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

.ring-empty {
	fill: var(--surface-2);
	stroke: var(--arbo-border-strong);
	stroke-width: 1.5;
	stroke-dasharray: 5 4;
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
	font-size: 16px;
	font-weight: 600;
	font-family: var(--body);
	paint-order: stroke;
	stroke: var(--ground);
	stroke-width: 3px;
	stroke-linejoin: round;
}

.ring-label-name {
	font-size: 15.5px;
	font-weight: 560;
}

.ring-label-pct {
	font-size: 19px;
	font-weight: 700;
}

.ring-label-num {
	font-size: 17px;
	font-weight: 700;
}

.ring-pct-pill {
	fill: var(--ground);
	stroke: var(--arbo-hairline);
	stroke-width: 1;
}

.ring-label-narrow-pct {
	font-size: 14.5px;
	font-weight: 700;
	stroke: none;
}

.ring-label-narrow-num {
	font-size: 14.5px;
	font-weight: 700;
}

.ring-centre {
	position: absolute;
	top: 50%;
	left: 50%;
	transform: translate(-50%, -50%);
	width: min(204px, 21.25cqi);
	max-height: min(162px, 16.8cqi);
	display: flex;
	flex-direction: column;
	align-items: center;
	justify-content: center;
	text-align: center;
	gap: 0.1rem;
	pointer-events: none;
}

.rc-amt {
	font-size: clamp(1.2rem, 2.6cqi, 1.7rem);
	font-weight: 700;
	line-height: 1.15;
	letter-spacing: -0.025em;
	color: var(--ink);
	max-width: 100%;
	white-space: nowrap;
}

.rc-amt-compact {
	font-size: clamp(1rem, 2.2cqi, 1.45rem);
	letter-spacing: -0.03em;
}

.rc-lbl {
	font-size: 0.88rem;
	line-height: 1.24;
	color: var(--muted);
	max-width: 100%;
	overflow-wrap: break-word;
	hyphens: auto;
}

.rc-secondary {
	margin-top: 0.1rem;
	padding-top: 0.1rem;
	border-top: 1px solid var(--arbo-hairline);
	font-size: 0.82rem;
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
	padding: 0.1rem 0.2rem;
	margin-top: -0.25rem;
	font-size: 0.84rem;
	line-height: 1.2;
	font-weight: 600;
	color: var(--blue);
	text-decoration: underline;
	text-underline-offset: 0.12em;
	max-width: 98%;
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

@media screen and (max-width: 959px) {
	.ring-centre {
		width: min(162px, 39cqi);
		max-height: min(132px, 31.5cqi);
		gap: 0.04rem;
	}

	.rc-amt {
		font-size: clamp(0.88rem, 5cqi, 1.35rem);
	}

	.rc-amt-compact {
		font-size: clamp(0.78rem, 4.3cqi, 1.12rem);
	}

	.rc-lbl {
		font-size: clamp(0.75rem, 3.4cqi, 0.84rem);
		line-height: 1.18;
	}

	.rc-secondary {
		font-size: clamp(0.75rem, 3.1cqi, 0.8rem);
	}

	.rc-parent {
		margin-top: -0.35rem;
		padding: 0 0.08rem;
		font-size: clamp(0.75rem, 3.4cqi, 0.82rem);
		line-height: 1.14;
	}
}

@media screen and (max-width: 699px) {
	.ring-centre {
		width: min(140px, 41.5cqi);
		max-height: min(114px, 33.5cqi);
	}

	.rc-amt {
		font-size: clamp(0.88rem, 5.2cqi, 1.24rem);
	}

	.rc-amt-compact {
		font-size: clamp(0.78rem, 4.4cqi, 1.05rem);
	}

	.rc-lbl {
		font-size: clamp(0.75rem, 3.6cqi, 0.82rem);
	}

	.rc-secondary {
		font-size: clamp(0.75rem, 3.3cqi, 0.78rem);
	}

	.rc-parent {
		margin-top: -0.4rem;
		font-size: clamp(0.75rem, 3.6cqi, 0.8rem);
	}
}

@container (max-width: 28rem) {
	.rc-compact-sm .rc-full {
		display: none;
	}

	.rc-compact-sm .rc-short {
		display: inline;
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
	margin: 0.55rem auto 0;
	text-align: center;
	font-size: 0.88rem;
	color: var(--muted);
	max-width: 44ch;
}

.ring-whole-note strong {
	color: var(--ink);
}

.ring-other-note {
	margin: 0.5rem auto 0;
	display: flex;
	align-items: center;
	justify-content: center;
	gap: 0.45rem;
	font-size: 0.84rem;
	color: var(--muted);
	max-width: 46ch;
}

.ring-only-note {
	margin: 0.5rem auto 0;
	text-align: center;
	font-size: 0.84rem;
	line-height: 1.45;
	color: var(--muted);
	max-width: 48ch;
}

.other-swatch {
	flex: none;
	width: 0.75rem;
	height: 0.75rem;
	border-radius: 3px;
}

.explorer-list {
	min-width: 0;
	width: 100%;
	max-width: 58rem;
	margin-inline: auto;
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
	margin: 0.85rem 0 0;
	font-size: 0.9rem;
	color: var(--muted);
	display: flex;
	flex-wrap: wrap;
	gap: 0.25rem 0.5rem;
}

.rank-sum strong,
.rank-sum-summary strong {
	color: var(--ink);
}

.rank-sum-details {
	margin: 0.65rem 0 0;
	font-size: 0.9rem;
	color: var(--muted);
}

.rank-sum-summary {
	display: inline-flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 0.25rem 0.45rem;
	min-height: var(--arbo-target);
	cursor: pointer;
}

.rank-sum-toggle {
	font-size: 0.86rem;
	font-weight: 560;
	color: var(--blue);
}

.rank-sum-detail {
	margin: 0.15rem 0 0;
	font-size: 0.88rem;
	line-height: 1.45;
	color: var(--muted);
	max-width: 68ch;
}

.ring-basis-details {
	margin: 0.75rem 0 0;
	border-top: 1px solid var(--arbo-hairline);
	padding-top: 0.25rem;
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
	font-size: 0.84rem;
	line-height: 1.45;
	color: var(--muted);
	max-width: 62ch;
}

.ring-basis-link {
	display: inline-flex;
	align-items: center;
	min-height: 1.5rem;
	color: var(--blue);
	text-decoration: underline;
	text-underline-offset: 0.2em;
	font-weight: 560;
}

.ring-basis-link:hover {
	color: var(--blue-hover);
}
</style>
