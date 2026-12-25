<script lang="ts">
// Year-root money flow picture and its two-part table ("Where does the money
// come from, and where does it go?", hh-web-flow rules 1–10).
// Renders two build-time static SVGs: horizontal (left -> middle -> right) for
// wide screens (>= 48 rem) and vertical (top -> middle -> bottom with number
// keys) for phones (< 48 rem). Complete without JavaScript; optionally enhanced
// by BudgetFlowScript.astro for hover/focus raising, info box, and touch tap.
// Imports no catalogue, locale module, or formatter.

import type { PreparedAccountsKinds } from "../lib/accounts-kinds.ts";
import AccountsKinds from "./AccountsKinds.svelte";

export type FlowBandKind = "income" | "shortfall" | "expense" | "surplus";
type ChartSlot = "1" | "2" | "3" | "4" | "5" | "6" | "7" | "8" | "other" | "unassigned" | "neutral";

export interface FlowBandView {
	id: string;
	key: string;
	kind: FlowBandKind;
	label: string;
	labelLang?: string;
	amount: number;
	amountShort: string;
	amountExact: string;
	share: number;
	shareLabel: string;
	title: string;
	detailText: string;
	fundingNote?: string;
	href?: string;
	colorSlot?: ChartSlot;
}

export interface FlowZeroRowView {
	label: string;
	labelLang?: string;
	amountShort: string;
	amountExact: string;
	shareLabel: string;
}

export interface FlowUnreportedRowView {
	label: string;
	labelLang?: string;
	missingLabel: string;
	shareLabel: string;
}

export interface FlowMiddleView {
	id: "middle";
	label: string;
	amount: number;
	amountShort: string;
	amountExact: string;
	title: string;
	detailText: string;
}

export interface FlowFootnoteModel {
	beforeResult: string;
	resultShort: string | null;
	resultExact: string | null;
	afterResult: string;
	bridgeHref: string | null;
	bridgeLinkLabel: string;
}

export type FlowModel =
	| {
			available: false;
			sectionId: string;
			heading: string;
			heldBackShortAlt: string;
			heldBackDetail: string | null;
			unavailableSentence: string;
			tableSummary?: string;
			statementTable?: PreparedAccountsKinds | null;
	  }
	| {
			available: true;
			sectionId: string;
			heading: string;
			idPrefix: string;
			svgTitle: string;
			svgDesc: string;
			sideFromLabel: string;
			sideToLabel: string;
			legendIncome: string;
			legendExpenses: string;
			expensesAreTasks?: boolean;
			legendShortfall: string | null;
			legendSurplus: string | null;
			heldBackShortAlt: string;
			heldBackDetail: string | null;
			accountsNote?: string | null;
			roundingSummary?: string;
			roundingNote?: string | null;
			sideTotal: number;
			sideTotalShort: string;
			sideTotalExact: string;
			totalShareLabel: string;
			middle: FlowMiddleView;
			leftBands: FlowBandView[];
			rightBands: FlowBandView[];
			zeroIncomeRows: FlowZeroRowView[];
			unreportedIncomeRows: FlowUnreportedRowView[];
			zeroAreaRows: FlowZeroRowView[];
			unreportedAreaRows: FlowUnreportedRowView[];
			zeroRowNote: string;
			tableFromCaption: string;
			tableToCaption: string;
			tableColItem: string;
			tableColArea: string;
			tableColAmount: string;
			tableColShare: string;
			tableTotalLabel: string;
			tableSummary?: string;
			statementTable?: PreparedAccountsKinds | null;
			footnote: FlowFootnoteModel;
	  };

interface Props {
	model: FlowModel;
}

const { model }: Props = $props();

const r1 = (n: number) => Math.round(n * 10) / 10;

/**
 * Accessible name for a linked SVG flow band that always starts with its
 * visible label and short amount (WCAG 2.5.3 Label in Name) while preserving
 * the exact euro figure and share for screen readers.
 */
function bandAriaLabel(band: FlowBandView, showKeyPrefix = false): string {
	const shortMatchesExact = band.amountShort === band.amountExact;
	const base = shortMatchesExact
		? `${band.label}: ${band.amountExact} (${band.shareLabel})`
		: `${band.label}: ${band.amountShort} (${band.amountExact}, ${band.shareLabel})`;
	return showKeyPrefix ? `${band.key}: ${base}` : base;
}

function wrapLines(text: string, maxChars: number): string[] {
	if (text.length <= maxChars) return [text];
	const words = text.split(/\s+/);
	const lines: string[] = [];
	let current = "";
	for (const word of words) {
		if (!current) {
			current = word;
		} else if (current.length + 1 + word.length <= maxChars) {
			current = `${current} ${word}`;
		} else {
			lines.push(current);
			current = word;
		}
	}
	if (current) lines.push(current);
	if (lines.length <= 3) return lines;
	return [lines[0], lines[1], lines.slice(2).join(" ")];
}

function relaxVerticalLabels(items: { desiredY: number; height: number }[], minTop: number): number[] {
	const ys = items.map((item) => item.desiredY);
	const gap = 5;
	for (let i = 0; i < items.length; i++) {
		const half = items[i].height / 2;
		if (i === 0) {
			if (ys[i] - half < minTop) ys[i] = minTop + half;
		} else {
			const prevBottom = ys[i - 1] + items[i - 1].height / 2;
			if (ys[i] - half < prevBottom + gap) {
				ys[i] = prevBottom + gap + half;
			}
		}
	}
	return ys;
}

// Desktop horizontal flow geometry (single proportional scale for all bands and the middle expenses bar;
// viewBox 800 units wide so 14px labels still render >= 12px right at the 48rem breakpoint).
const DESK_W = 800;
const DESK_TOP = 72;
const DESK_FLOW_H = 320;
const DESK_GAP = 12;
const DESK_LEFT_X = 240;
const DESK_BAR_W = 14;
const DESK_MID_X = 392;
const DESK_MID_W = 16;
const DESK_RIGHT_X = 546;
const DESK_LEFT_LABEL_X = 230;
const DESK_RIGHT_LABEL_X = 570;

const desk = $derived.by(() => {
	if (!model.available) return null;
	const scale = DESK_FLOW_H / model.sideTotal;
	const leftGapTotal = Math.max(0, model.leftBands.length - 1) * DESK_GAP;
	const rightGapTotal = Math.max(0, model.rightBands.length - 1) * DESK_GAP;
	const leftStackH = DESK_FLOW_H + leftGapTotal;
	const rightStackH = DESK_FLOW_H + rightGapTotal;
	const maxStackH = Math.max(leftStackH, rightStackH, DESK_FLOW_H);

	const midY = DESK_TOP + (maxStackH - DESK_FLOW_H) / 2;
	const midExpensesH = model.middle.amount * scale;
	const midSurplusH = Math.max(0, DESK_FLOW_H - midExpensesH);
	let leftCursor = DESK_TOP + (maxStackH - leftStackH) / 2;
	let midLeftCursor = midY;

	const rawLeft = model.leftBands.map((band) => {
		const h = band.amount * scale;
		const y1 = leftCursor;
		const y2 = y1 + h;
		const my1 = midLeftCursor;
		const my2 = my1 + h;
		leftCursor = y2 + DESK_GAP;
		midLeftCursor = my2;
		const x1 = DESK_LEFT_X + DESK_BAR_W;
		const x2 = DESK_MID_X;
		const cx = (x1 + x2) / 2;
		const path = `M${r1(x1)},${r1(y1)} C${r1(cx)},${r1(y1)} ${r1(cx)},${r1(my1)} ${r1(x2)},${r1(my1)} L${r1(x2)},${r1(my2)} C${r1(cx)},${r1(my2)} ${r1(cx)},${r1(y2)} ${r1(x1)},${r1(y2)} Z`;
		const nameLines = wrapLines(band.label, 28);
		const blockH = (nameLines.length + 1) * 17 + 4;
		return {
			band,
			barY: r1(y1),
			barH: r1(h),
			centerY: y1 + h / 2,
			path,
			nameLines,
			blockH,
		};
	});

	const leftLabelYs = relaxVerticalLabels(
		rawLeft.map((item) => ({ desiredY: item.centerY, height: item.blockH })),
		DESK_TOP - 4,
	);
	const leftItems = rawLeft.map((item, idx) => {
		const labelCenterY = leftLabelYs[idx];
		const firstLineY = labelCenterY - (item.nameLines.length * 17) / 2;
		return {
			...item,
			labelCenterY: r1(labelCenterY),
			firstLineY: r1(firstLineY),
			needsLeader: Math.abs(labelCenterY - item.centerY) > 4,
			bottomY: labelCenterY + item.blockH / 2,
		};
	});

	let rightCursor = DESK_TOP + (maxStackH - rightStackH) / 2;
	let midRightCursor = midY;
	const rawRight = model.rightBands.map((band) => {
		const h = band.amount * scale;
		const y1 = rightCursor;
		const y2 = y1 + h;
		const my1 = midRightCursor;
		const my2 = my1 + h;
		rightCursor = y2 + DESK_GAP;
		midRightCursor = my2;
		const x1 = DESK_MID_X + DESK_MID_W;
		const x2 = DESK_RIGHT_X;
		const cx = (x1 + x2) / 2;
		const path = `M${r1(x1)},${r1(my1)} C${r1(cx)},${r1(my1)} ${r1(cx)},${r1(y1)} ${r1(x2)},${r1(y1)} L${r1(x2)},${r1(y2)} C${r1(cx)},${r1(y2)} ${r1(cx)},${r1(my2)} ${r1(x1)},${r1(my2)} Z`;
		const nameLines = wrapLines(band.label, 28);
		const blockH = (nameLines.length + 1) * 17 + 4;
		return {
			band,
			barY: r1(y1),
			barH: r1(h),
			centerY: y1 + h / 2,
			path,
			nameLines,
			blockH,
		};
	});

	const rightLabelYs = relaxVerticalLabels(
		rawRight.map((item) => ({ desiredY: item.centerY, height: item.blockH })),
		DESK_TOP - 4,
	);
	const rightItems = rawRight.map((item, idx) => {
		const labelCenterY = rightLabelYs[idx];
		const firstLineY = labelCenterY - (item.nameLines.length * 17) / 2;
		return {
			...item,
			labelCenterY: r1(labelCenterY),
			firstLineY: r1(firstLineY),
			needsLeader: Math.abs(labelCenterY - item.centerY) > 4,
			bottomY: labelCenterY + item.blockH / 2,
		};
	});

	const maxBottom = Math.max(
		DESK_TOP + maxStackH + 20,
		...leftItems.map((i) => i.bottomY + 16),
		...rightItems.map((i) => i.bottomY + 16),
	);

	return {
		width: DESK_W,
		height: Math.ceil(maxBottom),
		midX: DESK_MID_X,
		midY: r1(midY),
		midW: DESK_MID_W,
		midExpensesH: r1(midExpensesH),
		midSurplusY: r1(midY + midExpensesH),
		midSurplusH: r1(midSurplusH),
		midCenterX: DESK_MID_X + DESK_MID_W / 2,
		leftItems,
		rightItems,
	};
});

// Mobile vertical flow geometry (viewBox 260px wide = 1:1 CSS px on a 320px phone; scales cleanly at 390px+).
// Nested concentric quarter-ellipse ribbons flow downwards on the left into/out of the middle node on one
// proportional scale, while vertical bars sit beside a full-width right-hand label column (1–3 lines, >= 12px).
// Bands >= 5% of their side (and always the largest on each side) carry full names; thinner bands fall back to keys.
const MOB_W = 260;
const MOB_RIBBON_X = 4;
const MOB_RIBBON_W = 84;
const MOB_BAR_X = 96;
const MOB_BAR_W = 10;
const MOB_LABEL_X = 114;
const MOB_LABEL_MAX_W = MOB_W - MOB_LABEL_X - 2;
const MOB_GAP = 7;
const MOB_TOP_Y = 30;
const MOB_MID_H = 48;
const MOB_MID_BAR_H = 6;
const MOB_CHAR_W = 6.2;
const MOB_LINE_H = 14;
const MOB_MIN_LABEL_SHARE = 0.05;
const MOB_ARC_K = 0.5523;

function wrapMobileLines(text: string, maxW: number, maxLines = 3): string[] | null {
	const clean = text.trim().replace(/\s+/g, " ");
	const maxChars = Math.floor(maxW / MOB_CHAR_W);
	if (maxChars < 8) return null;
	const tokens: { text: string; joinTightAfter: boolean }[] = [];
	for (const word of clean.split(" ")) {
		if (word.length <= maxChars) {
			tokens.push({ text: word, joinTightAfter: false });
		} else if (word.includes("-")) {
			const parts = word.split("-");
			for (let i = 0; i < parts.length; i++) {
				const piece = i < parts.length - 1 ? `${parts[i]}-` : parts[i];
				if (piece.length > maxChars) return null;
				tokens.push({ text: piece, joinTightAfter: i < parts.length - 1 });
			}
		} else {
			return null;
		}
	}
	const lines: string[] = [];
	let cur = "";
	let prevJoinTight = false;
	for (const tok of tokens) {
		if (!cur) {
			cur = tok.text;
		} else {
			const sep = prevJoinTight ? "" : " ";
			if (cur.length + sep.length + tok.text.length <= maxChars) {
				cur = `${cur}${sep}${tok.text}`;
			} else {
				lines.push(cur);
				cur = tok.text;
			}
		}
		prevJoinTight = tok.joinTightAfter;
	}
	if (cur) lines.push(cur);
	return lines.length <= maxLines ? lines : null;
}

function layoutMobileSideSlots(bands: FlowBandView[], scale: number, startY: number) {
	let largestIdx = 0;
	for (let i = 1; i < bands.length; i++) {
		if (bands[i].amount > bands[largestIdx].amount) largestIdx = i;
	}
	let cursor = startY;
	return bands.map((band, idx) => {
		const h = band.amount * scale;
		const wantsLabel = band.share >= MOB_MIN_LABEL_SHARE || idx === largestIdx;
		const labelLines = wantsLabel ? wrapMobileLines(band.label, MOB_LABEL_MAX_W, 3) : null;
		const blockH = labelLines ? (labelLines.length + 1) * MOB_LINE_H + 4 : 16;
		const slotH = Math.max(h, blockH);
		const centerY = cursor + slotH / 2;
		const y1 = centerY - h / 2;
		const y2 = centerY + h / 2;
		const bottomY = cursor + slotH;
		cursor = bottomY + MOB_GAP;
		const firstLineY = labelLines ? centerY - (labelLines.length * MOB_LINE_H) / 2 : centerY;
		return {
			band,
			y1,
			y2,
			barY: r1(y1),
			barH: r1(h),
			centerY,
			labelLines,
			labelCenterY: r1(centerY),
			firstLineY: r1(firstLineY),
			bottomY,
		};
	});
}

const mob = $derived.by(() => {
	if (!model.available) return null;
	const scale = MOB_RIBBON_W / model.sideTotal;

	// 1. Top stack (income kinds + optional shortfall): each bar sits vertically centered beside its own label/key slot.
	const topSlots = layoutMobileSideSlots(model.leftBands, scale, MOB_TOP_Y);
	const topBottom = topSlots.length > 0 ? topSlots[topSlots.length - 1].bottomY : MOB_TOP_Y;

	// 2. Middle node positioned strictly below the top stack so ribbons curve cleanly downwards.
	const midY = Math.ceil(topBottom + 16);
	const midBot = midY + MOB_MID_H;

	// Top concentric quarter-ellipse ribbons: topmost bar -> leftmost slot on middle top (zero crossings).
	let midTopCursor = MOB_RIBBON_X;
	const topItems = topSlots.map((item) => {
		const h = item.y2 - item.y1;
		const mx1 = midTopCursor;
		const mx2 = mx1 + h;
		midTopCursor = mx2;
		const dxOut = MOB_BAR_X - mx1;
		const dyOut = midY - item.y1;
		const dxIn = MOB_BAR_X - mx2;
		const dyIn = midY - item.y2;
		const path = `M${r1(MOB_BAR_X)},${r1(item.y1)} C${r1(MOB_BAR_X - MOB_ARC_K * dxOut)},${r1(item.y1)} ${r1(mx1)},${r1(midY - MOB_ARC_K * dyOut)} ${r1(mx1)},${r1(midY)} L${r1(mx2)},${r1(midY)} C${r1(mx2)},${r1(midY - MOB_ARC_K * dyIn)} ${r1(MOB_BAR_X - MOB_ARC_K * dxIn)},${r1(item.y2)} ${r1(MOB_BAR_X)},${r1(item.y2)} Z`;
		return { ...item, path };
	});

	// 3. Bottom stack (task areas + optional surplus): each bar sits vertically centered beside its own label/key slot.
	const botStartY = midBot + 16;
	const botSlots = layoutMobileSideSlots(model.rightBands, scale, botStartY);
	const botBottom = botSlots.length > 0 ? botSlots[botSlots.length - 1].bottomY : botStartY;

	// Bottom concentric quarter-ellipse ribbons: topmost area -> rightmost slot on middle bottom (zero crossings);
	// surplus (if present, last item) lands on the leftmost slot [MOB_RIBBON_X, MOB_RIBBON_X + midSurplusW].
	let midBotRight = MOB_RIBBON_X + MOB_RIBBON_W;
	const botItems = botSlots.map((item) => {
		const h = item.y2 - item.y1;
		const mx2 = midBotRight;
		const mx1 = mx2 - h;
		midBotRight = mx1;
		const dxIn = MOB_BAR_X - mx2;
		const dyIn = item.y1 - midBot;
		const dxOut = MOB_BAR_X - mx1;
		const dyOut = item.y2 - midBot;
		const path = `M${r1(mx2)},${r1(midBot)} C${r1(mx2)},${r1(midBot + MOB_ARC_K * dyIn)} ${r1(MOB_BAR_X - MOB_ARC_K * dxIn)},${r1(item.y1)} ${r1(MOB_BAR_X)},${r1(item.y1)} L${r1(MOB_BAR_X)},${r1(item.y2)} C${r1(MOB_BAR_X - MOB_ARC_K * dxOut)},${r1(item.y2)} ${r1(mx1)},${r1(midBot + MOB_ARC_K * dyOut)} ${r1(mx1)},${r1(midBot)} Z`;
		return { ...item, path };
	});

	const midExpensesW = model.middle.amount * scale;
	const midSurplusW = Math.max(0, MOB_RIBBON_W - midExpensesW);
	const svgHeight = Math.ceil(botBottom + 28);
	const keyItems = [
		...topItems.filter((item) => !item.labelLines).map((item) => item.band),
		...botItems.filter((item) => !item.labelLines).map((item) => item.band),
	];

	return {
		width: MOB_W,
		height: svgHeight,
		midBoxX: MOB_RIBBON_X,
		midBoxW: MOB_W - MOB_RIBBON_X * 2,
		midY,
		midH: MOB_MID_H,
		midBarY: midY + MOB_MID_H - MOB_MID_BAR_H,
		midBarH: MOB_MID_BAR_H,
		midBarX: r1(MOB_RIBBON_X + midSurplusW),
		midExpensesW: r1(midExpensesW),
		midSurplusX: MOB_RIBBON_X,
		midSurplusW: r1(midSurplusW),
		topItems,
		botItems,
		keyItems,
	};
});

const deskIds = $derived(
	model.available
		? {
				title: `${model.idPrefix}-desk-title`,
				desc: `${model.idPrefix}-desk-desc`,
				shortfallPat: `${model.idPrefix}-desk-flow-hatch-shortfall`,
				surplusPat: `${model.idPrefix}-desk-flow-hatch-surplus`,
				unassignedPat: `${model.idPrefix}-desk-unassigned-dots`,
			}
		: null,
);

const mobIds = $derived(
	model.available
		? {
				title: `${model.idPrefix}-mob-title`,
				desc: `${model.idPrefix}-mob-desc`,
				shortfallPat: `${model.idPrefix}-mob-flow-hatch-shortfall`,
				surplusPat: `${model.idPrefix}-mob-flow-hatch-surplus`,
				unassignedPat: `${model.idPrefix}-mob-unassigned-dots`,
			}
		: null,
);
</script>

{#if model.heldBackDetail}
	<p class="flow-held-back" data-held-back-mark>
		<span aria-hidden="true">⚠</span>
		<span class="sr-only"> {model.heldBackShortAlt}:</span>
		{" "}{model.heldBackDetail}
	</p>
{/if}

{#if !model.available}
	<p class="flow-unavailable" data-flow-unavailable>{model.unavailableSentence}</p>
	{#if model.statementTable && model.tableSummary}
		<details class="flow-table-details" data-flow-table-details data-print-expand>
			<summary class="flow-table-summary">{model.tableSummary}</summary>
			<div class="flow-table-panel">
				<AccountsKinds model={model.statementTable} />
			</div>
		</details>
	{/if}
{:else if desk && mob && deskIds && mobIds}
	{#if model.accountsNote}
		<p class="flow-accounts-note" data-flow-accounts-note>{model.accountsNote}</p>
	{/if}
	<div class="flow-wrap" data-flow-wrap>
		<figure class="flow-figure arbo-surface" data-flow-figure>
			<figcaption class="flow-legend">
				<span class="leg-item"><span class="leg-swatch leg-income" aria-hidden="true"></span>{model.legendIncome}</span>
				<span class="leg-item"
					><span
						class={model.expensesAreTasks ? "leg-swatch leg-expense-tasks" : "leg-swatch leg-expense"}
						aria-hidden="true"
					></span>{model.legendExpenses}</span
				>
				{#if model.legendShortfall}
					<span class="leg-item">
						<span class="leg-swatch leg-shortfall" aria-hidden="true"></span>{model.legendShortfall}
					</span>
				{/if}
				{#if model.legendSurplus}
					<span class="leg-item">
						<span class="leg-swatch leg-surplus" aria-hidden="true"></span>{model.legendSurplus}
					</span>
				{/if}
			</figcaption>

			<div class="flow-stage" data-flow-stage>
				<!-- Desktop horizontal flow (>= 48 rem) -->
				<svg
					class="flow-svg flow-svg-desktop"
					data-flow-svg="desktop"
					viewBox={`0 0 ${desk.width} ${desk.height}`}
					aria-labelledby={`${deskIds.title} ${deskIds.desc}`}
				>
					<title id={deskIds.title}>{model.svgTitle}</title>
					<desc id={deskIds.desc}>{model.svgDesc}</desc>
					<defs>
						<pattern
							id={deskIds.shortfallPat}
							width="10"
							height="10"
							patternUnits="userSpaceOnUse"
							patternTransform="rotate(45)"
						>
							<rect width="10" height="10" class="pat-shortfall-bg" />
							<line x1="0" y1="0" x2="0" y2="10" class="pat-shortfall-line" />
						</pattern>
						<pattern
							id={deskIds.surplusPat}
							width="10"
							height="10"
							patternUnits="userSpaceOnUse"
							patternTransform="rotate(-45)"
						>
							<rect width="10" height="10" class="pat-surplus-bg" />
							<line x1="0" y1="0" x2="0" y2="10" class="pat-surplus-line" />
						</pattern>
						<pattern id={deskIds.unassignedPat} width="6" height="6" patternUnits="userSpaceOnUse">
							<rect width="6" height="6" class="pat-unassigned-bg" />
							<circle cx="3" cy="3" r="1.5" class="pat-unassigned-dot" />
						</pattern>
					</defs>

					<text class="col-hdr" x={DESK_LEFT_LABEL_X} y="24" text-anchor="end">{model.sideFromLabel}</text>
					<text class="col-hdr" x={DESK_RIGHT_LABEL_X} y="24" text-anchor="start">{model.sideToLabel}</text>

					<!-- Tab order 1: Left bands (income kinds sorted by amount with sonstige last, plus optional shortfall) -->
					{#each desk.leftItems as item (item.band.id)}
						{#if item.band.href}
							<a
								class={`flow-band flow-band-${item.band.kind}`}
								href={item.band.href}
								tabindex="0"
								aria-label={bandAriaLabel(item.band)}
								data-flow-band
								data-flow-side="left"
								data-flow-id={item.band.id}
								data-flow-detail={item.band.detailText}
								data-flow-link="true"
							>
								<title lang={item.band.labelLang}>{item.band.title}</title>
								<path class={`flow-ribbon ribbon-${item.band.kind}`} d={item.path} />
								<rect
									class={`flow-bar bar-${item.band.kind}`}
									x={DESK_LEFT_X}
									y={item.barY}
									width={DESK_BAR_W}
									height={item.barH}
								/>
								{#if item.needsLeader}
									<line
										class="flow-leader"
										x1={DESK_LEFT_X - 2}
										y1={r1(item.centerY)}
										x2={DESK_LEFT_LABEL_X + 4}
										y2={item.labelCenterY}
									/>
								{/if}
								<text
									class="flow-lbl flow-lbl-link"
									x={DESK_LEFT_LABEL_X}
									y={item.firstLineY}
									text-anchor="end"
									dominant-baseline="middle"
									lang={item.band.labelLang}
								>
									{#each item.nameLines as line, lIdx (lIdx)}
										{#if lIdx > 0}
											{" "}
										{/if}
										<tspan x={DESK_LEFT_LABEL_X} dy={lIdx === 0 ? "0" : "17"}>{line}</tspan>
									{/each}
									{" "}
									<tspan class="flow-lbl-amt tnum" x={DESK_LEFT_LABEL_X} dy="17">{item.band.amountShort}</tspan>
								</text>
							</a>
						{:else}
							<g
								class={`flow-band flow-band-${item.band.kind}`}
								data-flow-band
								data-flow-side="left"
								data-flow-id={item.band.id}
								data-flow-detail={item.band.detailText}
							>
								<title lang={item.band.labelLang}>{item.band.title}</title>
								<path
									class={`flow-ribbon ribbon-${item.band.kind}`}
									d={item.path}
									fill={item.band.kind === "shortfall" ? `url(#${deskIds.shortfallPat})` : undefined}
								/>
								<rect
									class={`flow-bar bar-${item.band.kind}`}
									x={DESK_LEFT_X}
									y={item.barY}
									width={DESK_BAR_W}
									height={item.barH}
									fill={item.band.kind === "shortfall" ? `url(#${deskIds.shortfallPat})` : undefined}
								/>
								{#if item.needsLeader}
									<line
										class="flow-leader"
										x1={DESK_LEFT_X - 2}
										y1={r1(item.centerY)}
										x2={DESK_LEFT_LABEL_X + 4}
										y2={item.labelCenterY}
									/>
								{/if}
								<text
									class={`flow-lbl${item.band.kind === "shortfall" ? " is-warn" : ""}`}
									x={DESK_LEFT_LABEL_X}
									y={item.firstLineY}
									text-anchor="end"
									dominant-baseline="middle"
									lang={item.band.labelLang}
								>
									{#each item.nameLines as line, lIdx (lIdx)}
										{#if lIdx > 0}
											{" "}
										{/if}
										<tspan x={DESK_LEFT_LABEL_X} dy={lIdx === 0 ? "0" : "17"}>{line}</tspan>
									{/each}
									{" "}
									<tspan class="flow-lbl-amt tnum" x={DESK_LEFT_LABEL_X} dy="17">{item.band.amountShort}</tspan>
								</text>
							</g>
						{/if}
					{/each}

					<!-- Tab order 2: Middle node (ordinary expenses bar on the picture's single scale) -->
					<g
						class="flow-node flow-node-middle"
						data-flow-node="middle"
						data-flow-id="middle"
						data-flow-detail={model.middle.detailText}
					>
						<title>{model.middle.title}</title>
						<text class="mid-lbl" x={desk.midCenterX} y="24" text-anchor="middle">{model.middle.label}</text>
						<text class="mid-amt tnum" x={desk.midCenterX} y="44" text-anchor="middle">{model.middle.amountShort}</text>
						<rect
							class="flow-middle-bar"
							x={desk.midX}
							y={desk.midY}
							width={desk.midW}
							height={desk.midExpensesH}
							rx="2"
						/>
					</g>

					<!-- Tab order 3: Right bands (task areas largest first, plus optional surplus) -->
					{#each desk.rightItems as item (item.band.id)}
						{@const isUnassignedPat = item.band.colorSlot === "unassigned"}
						{#if item.band.href}
							<a
								class={`flow-band flow-band-${item.band.kind}${item.band.colorSlot ? ` slot-${item.band.colorSlot}` : ""}`}
								href={item.band.href}
								tabindex="0"
								aria-label={bandAriaLabel(item.band)}
								data-flow-band
								data-flow-side="right"
								data-flow-id={item.band.id}
								data-flow-detail={item.band.detailText}
								data-flow-link="true"
							>
								<title lang={item.band.labelLang}>{item.band.title}</title>
								<path
									class={`flow-ribbon ribbon-${item.band.kind}${item.band.colorSlot ? ` slot-${item.band.colorSlot}` : ""}`}
									d={item.path}
									fill={isUnassignedPat ? `url(#${deskIds.unassignedPat})` : undefined}
									data-unassigned-pattern={isUnassignedPat ? "" : undefined}
								/>
								<rect
									class={`flow-bar bar-${item.band.kind}${item.band.colorSlot ? ` slot-${item.band.colorSlot}` : ""}`}
									x={DESK_RIGHT_X}
									y={item.barY}
									width={DESK_BAR_W}
									height={item.barH}
									fill={isUnassignedPat ? `url(#${deskIds.unassignedPat})` : undefined}
									data-unassigned-pattern={isUnassignedPat ? "" : undefined}
								/>
								{#if item.needsLeader}
									<line
										class="flow-leader"
										x1={DESK_RIGHT_X + DESK_BAR_W + 2}
										y1={r1(item.centerY)}
										x2={DESK_RIGHT_LABEL_X - 4}
										y2={item.labelCenterY}
									/>
								{/if}
								<text
									class="flow-lbl flow-lbl-link"
									x={DESK_RIGHT_LABEL_X}
									y={item.firstLineY}
									text-anchor="start"
									dominant-baseline="middle"
									lang={item.band.labelLang}
								>
									{#each item.nameLines as line, lIdx (lIdx)}
										{#if lIdx > 0}
											{" "}
										{/if}
										<tspan x={DESK_RIGHT_LABEL_X} dy={lIdx === 0 ? "0" : "17"}>{line}</tspan>
									{/each}
									{" "}
									<tspan class="flow-lbl-amt tnum" x={DESK_RIGHT_LABEL_X} dy="17">{item.band.amountShort}</tspan>
								</text>
							</a>
						{:else}
							<g
								class={`flow-band flow-band-${item.band.kind}${item.band.colorSlot ? ` slot-${item.band.colorSlot}` : ""}`}
								data-flow-band
								data-flow-side="right"
								data-flow-id={item.band.id}
								data-flow-detail={item.band.detailText}
							>
								<title lang={item.band.labelLang}>{item.band.title}</title>
								{#if item.band.kind === "surplus" && desk.midSurplusH > 0}
									<rect
										class="flow-middle-surplus bar-surplus"
										x={desk.midX}
										y={desk.midSurplusY}
										width={desk.midW}
										height={desk.midSurplusH}
										fill={`url(#${deskIds.surplusPat})`}
									/>
								{/if}
								<path
									class={`flow-ribbon ribbon-${item.band.kind}${item.band.colorSlot ? ` slot-${item.band.colorSlot}` : ""}`}
									d={item.path}
									fill={item.band.kind === "surplus"
										? `url(#${deskIds.surplusPat})`
										: isUnassignedPat
											? `url(#${deskIds.unassignedPat})`
											: undefined}
									data-unassigned-pattern={isUnassignedPat ? "" : undefined}
								/>
								<rect
									class={`flow-bar bar-${item.band.kind}${item.band.colorSlot ? ` slot-${item.band.colorSlot}` : ""}`}
									x={DESK_RIGHT_X}
									y={item.barY}
									width={DESK_BAR_W}
									height={item.barH}
									fill={item.band.kind === "surplus"
										? `url(#${deskIds.surplusPat})`
										: isUnassignedPat
											? `url(#${deskIds.unassignedPat})`
											: undefined}
									data-unassigned-pattern={isUnassignedPat ? "" : undefined}
								/>
								{#if item.needsLeader}
									<line
										class="flow-leader"
										x1={DESK_RIGHT_X + DESK_BAR_W + 2}
										y1={r1(item.centerY)}
										x2={DESK_RIGHT_LABEL_X - 4}
										y2={item.labelCenterY}
									/>
								{/if}
								<text
									class="flow-lbl"
									x={DESK_RIGHT_LABEL_X}
									y={item.firstLineY}
									text-anchor="start"
									dominant-baseline="middle"
									lang={item.band.labelLang}
								>
									{#each item.nameLines as line, lIdx (lIdx)}
										{#if lIdx > 0}
											{" "}
										{/if}
										<tspan x={DESK_RIGHT_LABEL_X} dy={lIdx === 0 ? "0" : "17"}>{line}</tspan>
									{/each}
									{" "}
									<tspan class="flow-lbl-amt tnum" x={DESK_RIGHT_LABEL_X} dy="17">{item.band.amountShort}</tspan>
								</text>
							</g>
						{/if}
					{/each}
				</svg>

				<!-- Mobile vertical flow (< 48 rem): income on top, middle node, areas below, number keys matching table -->
				<svg
					class="flow-svg flow-svg-mobile"
					data-flow-svg="mobile"
					viewBox={`0 0 ${mob.width} ${mob.height}`}
					aria-labelledby={`${mobIds.title} ${mobIds.desc}`}
				>
					<title id={mobIds.title}>{model.svgTitle}</title>
					<desc id={mobIds.desc}>{model.svgDesc}</desc>
					<defs>
						<pattern
							id={mobIds.shortfallPat}
							width="10"
							height="10"
							patternUnits="userSpaceOnUse"
							patternTransform="rotate(45)"
						>
							<rect width="10" height="10" class="pat-shortfall-bg" />
							<line x1="0" y1="0" x2="0" y2="10" class="pat-shortfall-line" />
						</pattern>
						<pattern
							id={mobIds.surplusPat}
							width="10"
							height="10"
							patternUnits="userSpaceOnUse"
							patternTransform="rotate(-45)"
						>
							<rect width="10" height="10" class="pat-surplus-bg" />
							<line x1="0" y1="0" x2="0" y2="10" class="pat-surplus-line" />
						</pattern>
						<pattern id={mobIds.unassignedPat} width="6" height="6" patternUnits="userSpaceOnUse">
							<rect width="6" height="6" class="pat-unassigned-bg" />
							<circle cx="3" cy="3" r="1.5" class="pat-unassigned-dot" />
						</pattern>
					</defs>

					<text class="mob-side-hdr" x={MOB_LABEL_X} y="14" text-anchor="start">{model.sideFromLabel}</text>

					{#each mob.topItems as item (item.band.id)}
						{#if item.band.href}
							<a
								class={`flow-band flow-band-${item.band.kind}`}
								href={item.band.href}
								tabindex="0"
								aria-label={bandAriaLabel(item.band, !item.labelLines)}
								data-flow-band
								data-flow-side="left"
								data-flow-id={item.band.id}
								data-flow-detail={item.band.detailText}
								data-flow-link="true"
							>
								<title lang={item.band.labelLang}>{item.band.title}</title>
								<path class={`flow-ribbon ribbon-${item.band.kind}`} d={item.path} />
								<rect
									class={`flow-bar bar-${item.band.kind}`}
									x={MOB_BAR_X}
									y={item.barY}
									width={MOB_BAR_W}
									height={item.barH}
								/>
								{#if item.labelLines}
									<text
										class="mob-lbl mob-lbl-link"
										x={MOB_LABEL_X}
										y={item.firstLineY}
										text-anchor="start"
										dominant-baseline="middle"
										lang={item.band.labelLang}
									>
										{#each item.labelLines as line, lIdx (lIdx)}
											{#if lIdx > 0}
												{" "}
											{/if}
											<tspan x={MOB_LABEL_X} dy={lIdx === 0 ? "0" : "14"}>{line}</tspan>
										{/each}
										{" "}
										<tspan class="mob-lbl-amt tnum" x={MOB_LABEL_X} dy="14">{item.band.amountShort}</tspan>
									</text>
								{:else}
									<text
										class="mob-key mob-key-link tnum"
										x={MOB_LABEL_X}
										y={item.labelCenterY}
										text-anchor="start"
										dominant-baseline="middle"
									>
										{item.band.key}
										<tspan class="mob-key-arrow" aria-hidden="true">→</tspan>
									</text>
								{/if}
							</a>
						{:else}
							<g
								class={`flow-band flow-band-${item.band.kind}`}
								data-flow-band
								data-flow-side="left"
								data-flow-id={item.band.id}
								data-flow-detail={item.band.detailText}
							>
								<title lang={item.band.labelLang}>{item.band.title}</title>
								<path
									class={`flow-ribbon ribbon-${item.band.kind}`}
									d={item.path}
									fill={item.band.kind === "shortfall" ? `url(#${mobIds.shortfallPat})` : undefined}
								/>
								<rect
									class={`flow-bar bar-${item.band.kind}`}
									x={MOB_BAR_X}
									y={item.barY}
									width={MOB_BAR_W}
									height={item.barH}
									fill={item.band.kind === "shortfall" ? `url(#${mobIds.shortfallPat})` : undefined}
								/>
								{#if item.labelLines}
									<text
										class={`mob-lbl${item.band.kind === "shortfall" ? " is-warn" : ""}`}
										x={MOB_LABEL_X}
										y={item.firstLineY}
										text-anchor="start"
										dominant-baseline="middle"
										lang={item.band.labelLang}
									>
										{#each item.labelLines as line, lIdx (lIdx)}
											{#if lIdx > 0}
												{" "}
											{/if}
											<tspan x={MOB_LABEL_X} dy={lIdx === 0 ? "0" : "14"}>{line}</tspan>
										{/each}
										{" "}
										<tspan class="mob-lbl-amt tnum" x={MOB_LABEL_X} dy="14">{item.band.amountShort}</tspan>
									</text>
								{:else}
									<text
										class={`mob-key tnum${item.band.kind === "shortfall" ? " is-warn" : ""}`}
										x={MOB_LABEL_X}
										y={item.labelCenterY}
										text-anchor="start"
										dominant-baseline="middle"
									>
										{item.band.key}
									</text>
								{/if}
							</g>
						{/if}
					{/each}

					<g
						class="flow-node flow-node-middle"
						data-flow-node="middle"
						data-flow-id="middle"
						data-flow-detail={model.middle.detailText}
					>
						<title>{model.middle.title}</title>
						<rect class="flow-middle-box" x={mob.midBoxX} y={mob.midY} width={mob.midBoxW} height={mob.midH} rx="4" />
						<rect
							class="flow-middle-bar"
							x={mob.midBarX}
							y={mob.midBarY}
							width={mob.midExpensesW}
							height={mob.midBarH}
						/>
						<text class="mob-mid-lbl" x={MOB_W / 2} y={mob.midY + 17} text-anchor="middle">{model.middle.label}</text>
						<text class="mob-mid-amt tnum" x={MOB_W / 2} y={mob.midY + 34} text-anchor="middle">
							{model.middle.amountShort}
						</text>
					</g>

					{#each mob.botItems as item (item.band.id)}
						{@const isUnassignedPat = item.band.colorSlot === "unassigned"}
						{#if item.band.href}
							<a
								class={`flow-band flow-band-${item.band.kind}${item.band.colorSlot ? ` slot-${item.band.colorSlot}` : ""}`}
								href={item.band.href}
								tabindex="0"
								aria-label={bandAriaLabel(item.band, !item.labelLines)}
								data-flow-band
								data-flow-side="right"
								data-flow-id={item.band.id}
								data-flow-detail={item.band.detailText}
								data-flow-link="true"
							>
								<title lang={item.band.labelLang}>{item.band.title}</title>
								<path
									class={`flow-ribbon ribbon-${item.band.kind}${item.band.colorSlot ? ` slot-${item.band.colorSlot}` : ""}`}
									d={item.path}
									fill={isUnassignedPat ? `url(#${mobIds.unassignedPat})` : undefined}
									data-unassigned-pattern={isUnassignedPat ? "" : undefined}
								/>
								<rect
									class={`flow-bar bar-${item.band.kind}${item.band.colorSlot ? ` slot-${item.band.colorSlot}` : ""}`}
									x={MOB_BAR_X}
									y={item.barY}
									width={MOB_BAR_W}
									height={item.barH}
									fill={isUnassignedPat ? `url(#${mobIds.unassignedPat})` : undefined}
									data-unassigned-pattern={isUnassignedPat ? "" : undefined}
								/>
								{#if item.labelLines}
									<text
										class="mob-lbl mob-lbl-link"
										x={MOB_LABEL_X}
										y={item.firstLineY}
										text-anchor="start"
										dominant-baseline="middle"
										lang={item.band.labelLang}
									>
										{#each item.labelLines as line, lIdx (lIdx)}
											{#if lIdx > 0}
												{" "}
											{/if}
											<tspan x={MOB_LABEL_X} dy={lIdx === 0 ? "0" : "14"}>{line}</tspan>
										{/each}
										{" "}
										<tspan class="mob-lbl-amt tnum" x={MOB_LABEL_X} dy="14">{item.band.amountShort}</tspan>
									</text>
								{:else}
									<text
										class="mob-key mob-key-link tnum"
										x={MOB_LABEL_X}
										y={item.labelCenterY}
										text-anchor="start"
										dominant-baseline="middle"
									>
										{item.band.key}
										<tspan class="mob-key-arrow" aria-hidden="true">→</tspan>
									</text>
								{/if}
							</a>
						{:else}
							<g
								class={`flow-band flow-band-${item.band.kind}${item.band.colorSlot ? ` slot-${item.band.colorSlot}` : ""}`}
								data-flow-band
								data-flow-side="right"
								data-flow-id={item.band.id}
								data-flow-detail={item.band.detailText}
							>
								<title lang={item.band.labelLang}>{item.band.title}</title>
								{#if item.band.kind === "surplus" && mob.midSurplusW > 0}
									<rect
										class="flow-middle-surplus bar-surplus"
										x={mob.midSurplusX}
										y={mob.midBarY}
										width={mob.midSurplusW}
										height={mob.midBarH}
										fill={`url(#${mobIds.surplusPat})`}
									/>
								{/if}
								<path
									class={`flow-ribbon ribbon-${item.band.kind}${item.band.colorSlot ? ` slot-${item.band.colorSlot}` : ""}`}
									d={item.path}
									fill={item.band.kind === "surplus"
										? `url(#${mobIds.surplusPat})`
										: isUnassignedPat
											? `url(#${mobIds.unassignedPat})`
											: undefined}
									data-unassigned-pattern={isUnassignedPat ? "" : undefined}
								/>
								<rect
									class={`flow-bar bar-${item.band.kind}${item.band.colorSlot ? ` slot-${item.band.colorSlot}` : ""}`}
									x={MOB_BAR_X}
									y={item.barY}
									width={MOB_BAR_W}
									height={item.barH}
									fill={item.band.kind === "surplus"
										? `url(#${mobIds.surplusPat})`
										: isUnassignedPat
											? `url(#${mobIds.unassignedPat})`
											: undefined}
									data-unassigned-pattern={isUnassignedPat ? "" : undefined}
								/>
								{#if item.labelLines}
									<text
										class="mob-lbl"
										x={MOB_LABEL_X}
										y={item.firstLineY}
										text-anchor="start"
										dominant-baseline="middle"
										lang={item.band.labelLang}
									>
										{#each item.labelLines as line, lIdx (lIdx)}
											{#if lIdx > 0}
												{" "}
											{/if}
											<tspan x={MOB_LABEL_X} dy={lIdx === 0 ? "0" : "14"}>{line}</tspan>
										{/each}
										{" "}
										<tspan class="mob-lbl-amt tnum" x={MOB_LABEL_X} dy="14">{item.band.amountShort}</tspan>
									</text>
								{:else}
									<text
										class="mob-key tnum"
										x={MOB_LABEL_X}
										y={item.labelCenterY}
										text-anchor="start"
										dominant-baseline="middle"
									>
										{item.band.key}
									</text>
								{/if}
							</g>
						{/if}
					{/each}

					<text class="mob-side-hdr" x={MOB_LABEL_X} y={mob.height - 8} text-anchor="start">{model.sideToLabel}</text>
				</svg>

				<div class="flow-tip arbo-surface" data-flow-tip role="status" aria-live="polite" hidden></div>
			</div>
			{#if mob.keyItems.length > 0}
				<ol class="flow-mobile-legend" data-flow-mobile-legend>
					{#each mob.keyItems as band (band.id)}
						{@const isUnassignedPat = band.colorSlot === "unassigned"}
						<li class="flow-mobile-legend-item" data-flow-legend-key={band.key}>
							<span class="flow-mobile-legend-key tnum" aria-hidden="true">{band.key}</span>
							<span
								class={`leg-swatch leg-${band.kind}${band.colorSlot ? ` slot-${band.colorSlot}` : ""}${isUnassignedPat ? " leg-unassigned" : ""}`}
								aria-hidden="true"
							></span>
							<span class="flow-mobile-legend-text">
								{#if band.href}
									<a class="flow-mobile-legend-link" href={band.href} lang={band.labelLang}>{band.label}</a>
								{:else}
									<span class="flow-mobile-legend-name" lang={band.labelLang}>{band.label}</span>
								{/if}
								<span class="flow-mobile-legend-amt tnum" title={band.amountExact}>
									<span aria-hidden="true">{band.amountShort}</span>
									<span class="sr-only">{band.amountExact}</span>
								</span>
							</span>
						</li>
					{/each}
				</ol>
			{/if}
		</figure>

		<p class="flow-footnote tnum" data-flow-footnote>
			{model.footnote.beforeResult}{#if model.footnote.resultShort && model.footnote.resultExact}
				<span class="flow-result-amt" title={model.footnote.resultExact}
					><span aria-hidden="true">{model.footnote.resultShort}</span
					><span class="sr-only">{model.footnote.resultExact}</span></span
				>
			{/if}{model.footnote.afterResult}{#if model.footnote.bridgeHref}
				{" "}<a class="flow-bridge-link" href={model.footnote.bridgeHref} data-flow-bridge-link
					>{model.footnote.bridgeLinkLabel}<span aria-hidden="true"> →</span></a
				>
			{/if}
		</p>

		{#if model.statementTable && model.tableSummary}
			<details class="flow-table-details" data-flow-table-details data-print-expand>
				<summary class="flow-table-summary">{model.tableSummary}</summary>
				<div class="flow-table-panel">
					<AccountsKinds model={model.statementTable} />
					{#if model.roundingNote && !model.statementTable.roundingNote}
						<p class="flow-rounding-note" data-flow-rounding-note>{model.roundingNote}</p>
					{/if}
				</div>
			</details>
		{:else if model.roundingNote}
			<details class="flow-table-details" data-flow-rounding-note data-print-expand>
				<summary class="flow-table-summary">{model.roundingSummary ?? model.roundingNote}</summary>
				<div class="flow-table-panel">
					<p class="flow-rounding-note">{model.roundingNote}</p>
				</div>
			</details>
		{/if}
	</div>
{/if}

<style>
.flow-held-back {
	margin: 0;
	font-size: 0.9rem;
	font-weight: 600;
	color: var(--hh-held-back);
}

.flow-accounts-note,
.flow-rounding-note {
	margin: 0;
	font-size: 0.92rem;
	color: var(--muted);
	max-width: 68ch;
}

.flow-rounding-note {
	margin-top: 0.45rem;
	font-size: 0.84rem;
}

.flow-unavailable {
	margin: 0;
	font-size: 0.96rem;
	color: var(--muted);
	max-width: 68ch;
}

.flow-wrap {
	display: grid;
	gap: 1.25rem;
	min-width: 0;
}

.flow-figure {
	margin: 0;
	padding: 1.15rem 1.25rem;
	min-width: 0;
}

.flow-legend {
	display: flex;
	flex-wrap: wrap;
	gap: 0.45rem 1.15rem;
	margin-bottom: 0.85rem;
	font-size: 0.86rem;
	color: var(--muted);
}

.leg-item {
	display: inline-flex;
	align-items: center;
	gap: 0.4rem;
}

.leg-swatch {
	display: inline-block;
	width: 0.9rem;
	height: 0.9rem;
	border-radius: 2px;
	flex: none;
}

.leg-income {
	background: var(--hh-income);
}

.leg-expense {
	background: var(--hh-whole);
}

.leg-expense[class*="slot-"] {
	background: var(--hh-color);
}

.leg-unassigned {
	background-color: var(--surface);
	background-image: radial-gradient(var(--hh-unassigned) 1.35px, transparent 1.35px);
	background-size: 4px 4px;
	box-shadow: inset 0 0 0 1.5px var(--hh-unassigned);
}

.leg-shortfall {
	border: 1.5px solid var(--hh-shortfall);
	background: repeating-linear-gradient(-45deg, var(--hh-shortfall) 0 4px, var(--surface) 4px 5.5px);
}

.leg-surplus {
	border: 1.5px solid var(--arbo-info-text);
	background: repeating-linear-gradient(45deg, var(--arbo-info-text) 0 4px, var(--surface) 4px 5.5px);
}

.flow-stage {
	position: relative;
	min-width: 0;
}

.flow-wrap :global(.flow-svg) {
	display: block;
	width: 100%;
	max-width: 100%;
	height: auto;
}

.flow-wrap :global(.flow-svg-desktop) {
	max-width: 60rem;
	margin-inline: auto;
}

.flow-wrap :global(.flow-svg-mobile) {
	display: none;
}

.flow-wrap :global(.flow-mobile-legend) {
	display: none;
	list-style: none;
	margin: 0.75rem 0 0;
	padding: 0.65rem 0 0;
	border-top: 1px solid var(--arbo-hairline);
	gap: 0.25rem;
	font-size: 0.86rem;
}

.flow-wrap :global(.flow-mobile-legend-item) {
	display: grid;
	grid-template-columns: auto auto minmax(0, 1fr);
	align-items: center;
	gap: 0.45rem;
}

.flow-wrap :global(.flow-mobile-legend-key) {
	min-width: 1.5rem;
	font-weight: 700;
	color: var(--ink);
	text-align: end;
}

.flow-wrap :global(.flow-mobile-legend-text) {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	justify-content: space-between;
	gap: 0.15rem 0.55rem;
	min-width: 0;
}

.flow-wrap :global(.flow-mobile-legend-link) {
	display: inline-flex;
	align-items: center;
	min-height: 2rem;
	color: var(--blue);
	font-weight: 600;
	text-decoration-line: underline;
	text-underline-offset: 0.2em;
	overflow-wrap: break-word;
}

.flow-wrap :global(.flow-mobile-legend-link:hover) {
	color: var(--blue-hover);
}

.flow-wrap :global(.flow-mobile-legend-name) {
	color: var(--ink);
	font-weight: 560;
	overflow-wrap: break-word;
}

.flow-wrap :global(.flow-mobile-legend-amt) {
	color: var(--muted);
	font-weight: 520;
	white-space: nowrap;
}

.flow-wrap :global(.col-hdr) {
	fill: var(--muted);
	font-family: var(--body);
	font-size: 14px;
	font-weight: 650;
	letter-spacing: 0.03em;
	text-transform: uppercase;
}

.flow-wrap :global(.mob-side-hdr) {
	fill: var(--muted);
	font-family: var(--body);
	font-size: 12px;
	font-weight: 650;
	letter-spacing: 0.03em;
	text-transform: uppercase;
}

.flow-wrap :global(.mid-lbl) {
	fill: var(--ink);
	font-family: var(--body);
	font-size: 14.5px;
	font-weight: 620;
}

.flow-wrap :global(.mob-mid-lbl) {
	fill: var(--ink);
	font-family: var(--body);
	font-size: 12.5px;
	font-weight: 620;
}

.flow-wrap :global(.mid-amt) {
	fill: var(--ink);
	font-family: var(--body);
	font-size: 15.5px;
	font-weight: 700;
}

.flow-wrap :global(.mob-mid-amt) {
	fill: var(--ink);
	font-family: var(--body);
	font-size: 13.5px;
	font-weight: 700;
}

.flow-wrap :global(.flow-middle-bar) {
	fill: var(--hh-whole);
	stroke: var(--surface);
	stroke-width: 1;
}

.flow-wrap :global(.flow-middle-box) {
	fill: var(--surface-2);
	stroke: var(--hh-whole);
	stroke-width: 2;
}

.flow-wrap :global(.pat-shortfall-bg) {
	fill: var(--hh-shortfall);
}

.flow-wrap :global(.pat-shortfall-line) {
	stroke: var(--surface);
	stroke-width: 2;
}

.flow-wrap :global(.pat-surplus-bg) {
	fill: var(--arbo-info-text);
}

.flow-wrap :global(.pat-surplus-line) {
	stroke: var(--surface);
	stroke-width: 2;
}

.flow-wrap :global(.pat-unassigned-bg) {
	fill: var(--surface);
}

.flow-wrap :global(.pat-unassigned-dot) {
	fill: var(--hh-unassigned);
}

.flow-wrap :global(.flow-ribbon) {
	stroke: var(--surface);
	stroke-width: 1.5;
}

.flow-wrap :global(.ribbon-income),
.flow-wrap :global(.bar-income) {
	fill: var(--hh-income);
}

.flow-wrap :global(.ribbon-expense:not([data-unassigned-pattern])),
.flow-wrap :global(.bar-expense:not([data-unassigned-pattern])) {
	fill: var(--hh-color);
}

.flow-wrap :global(.ribbon-expense[data-unassigned-pattern]),
.flow-wrap :global(.bar-expense[data-unassigned-pattern]) {
	stroke: var(--hh-unassigned);
	stroke-width: 1.5;
}

.flow-wrap :global(.ribbon-shortfall),
.flow-wrap :global(.bar-shortfall) {
	stroke: var(--hh-shortfall);
	stroke-width: 1.5;
}

.flow-wrap :global(.ribbon-surplus),
.flow-wrap :global(.bar-surplus) {
	stroke: var(--arbo-info-text);
	stroke-width: 1.5;
}

.flow-wrap :global(.flow-bar) {
	stroke: var(--surface);
	stroke-width: 1;
}

.flow-wrap :global(.bar-shortfall) {
	stroke: var(--hh-shortfall);
	stroke-width: 1.5;
}

.flow-wrap :global(.bar-surplus) {
	stroke: var(--arbo-info-text);
	stroke-width: 1.5;
}

.flow-wrap :global(.flow-leader) {
	stroke: var(--arbo-border-strong);
	stroke-width: 1;
}

.flow-wrap :global(.flow-lbl) {
	fill: var(--ink);
	font-family: var(--body);
	font-size: 14px;
	font-weight: 540;
}

.flow-wrap :global(.flow-lbl.is-warn) {
	fill: var(--hh-shortfall);
	font-weight: 650;
}

.flow-lbl-link {
	fill: var(--blue);
	font-weight: 600;
	text-decoration: underline;
	text-underline-offset: 2px;
}

.flow-wrap :global(.flow-lbl-amt) {
	fill: var(--muted);
	font-size: 14px;
	font-weight: 500;
}

.flow-wrap :global(.mob-lbl) {
	fill: var(--ink);
	font-family: var(--body);
	font-size: 12px;
	font-weight: 560;
}

.flow-wrap :global(.mob-lbl.is-warn) {
	fill: var(--hh-shortfall);
	font-weight: 660;
}

.mob-lbl-link {
	fill: var(--blue);
	font-weight: 600;
	text-decoration: underline;
	text-underline-offset: 2px;
}

.flow-wrap :global(.mob-lbl-amt) {
	fill: var(--muted);
	font-size: 12px;
	font-weight: 500;
}

.flow-wrap :global(.mob-key) {
	fill: var(--ink);
	font-family: var(--body);
	font-size: 12.5px;
	font-weight: 680;
}

.mob-key-link {
	fill: var(--blue);
	text-decoration: underline;
	text-underline-offset: 2px;
}

.flow-wrap :global(.mob-key.is-warn) {
	fill: var(--hh-shortfall);
}

.flow-wrap :global(.flow-ribbon),
.flow-wrap :global(.flow-bar),
.flow-wrap :global(.flow-middle-surplus),
.flow-wrap :global(.flow-node) {
	transition: opacity 120ms ease;
}

.flow-wrap :global(.flow-band[data-flow-link]) {
	cursor: pointer;
}

.flow-wrap :global(.flow-band:focus-visible) {
	outline: var(--arbo-focus-width) solid var(--focus);
	outline-offset: 2px;
}

:global(.flow-wrap.has-active .flow-band:not(.is-active) .flow-ribbon),
:global(.flow-wrap.has-active .flow-band:not(.is-active) .flow-bar),
:global(.flow-wrap.has-active .flow-band:not(.is-active) .flow-middle-surplus) {
	opacity: 0.22;
}

:global(.flow-wrap.has-active .flow-band.is-active .flow-ribbon),
:global(.flow-wrap.has-active .flow-band.is-active .flow-bar),
:global(.flow-wrap.has-active .flow-band.is-active .flow-middle-surplus) {
	opacity: 1;
}

.flow-wrap :global(.flow-band.is-active .flow-ribbon),
.flow-wrap :global(.flow-band.is-active .flow-bar),
.flow-wrap :global(.flow-node.is-active .flow-middle-bar),
.flow-wrap :global(.flow-node.is-active .flow-middle-box) {
	stroke: var(--ink);
	stroke-width: 2;
}

.flow-tip {
	position: absolute;
	z-index: 20;
	max-width: min(22rem, calc(100% - 1rem));
	padding: 0.6rem 0.85rem;
	font-size: 0.88rem;
	line-height: 1.45;
	color: var(--ink);
	pointer-events: auto;
}

.flow-tip[hidden] {
	display: none;
}

.flow-footnote {
	margin: 0;
	font-size: 0.94rem;
	color: var(--muted);
	max-width: 72ch;
}

.flow-result-amt {
	font-weight: 620;
	color: var(--ink);
}

.flow-bridge-link {
	display: inline-flex;
	align-items: center;
	min-height: var(--arbo-target);
	color: var(--blue);
	font-weight: 600;
	text-decoration-line: underline;
	text-underline-offset: 0.2em;
}

.flow-bridge-link:hover {
	color: var(--blue-hover);
}

.flow-table-details {
	border: 1px solid var(--arbo-hairline);
	border-radius: var(--radius);
	background: var(--surface-2);
	padding: 0.2rem 1rem;
	min-width: 0;
}

.flow-table-details[open] {
	padding-bottom: 1rem;
}

.flow-table-summary {
	display: flex;
	align-items: center;
	gap: 0.45rem;
	min-height: var(--arbo-target);
	font-size: 0.94rem;
	font-weight: 600;
	color: var(--blue);
	cursor: pointer;
}

.flow-table-summary:hover {
	color: var(--blue-hover);
}

.flow-table-panel {
	margin-top: 0.65rem;
	min-width: 0;
}

/* Rule 7: below 48 rem, turn flow picture vertically, zero horizontal overflow. */
@media (max-width: 47.99rem) {
	.flow-figure {
		padding: 0.85rem;
	}

	.flow-wrap :global(.flow-svg-desktop) {
		display: none;
	}

	.flow-wrap :global(.flow-svg-mobile) {
		display: block;
		max-width: 28rem;
		margin-inline: auto;
	}

	.flow-wrap :global(.flow-mobile-legend) {
		display: grid;
	}
}
</style>
