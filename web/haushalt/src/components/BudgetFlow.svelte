<script lang="ts">
// Year-root money flow picture and its two-part table ("Where does the money
// come from, and where does it go?", hh-web-flow rules 1–10).
// Renders two build-time static SVGs: horizontal (left -> middle -> right) for
// wide screens (>= 48 rem) and vertical (top -> middle -> bottom with number
// keys) for phones (< 48 rem). Complete without JavaScript; optionally enhanced
// by BudgetFlowScript.astro for hover/focus raising, info box, and touch tap.
// Imports no catalogue, locale module, or formatter.

export type FlowBandKind = "income" | "shortfall" | "expense" | "surplus";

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
	href?: string;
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
}

export type FlowModel =
	| {
			available: false;
			sectionId: string;
			heading: string;
			heldBackShortAlt: string;
			heldBackDetail: string | null;
			unavailableSentence: string;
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
			legendShortfall: string | null;
			legendSurplus: string | null;
			heldBackShortAlt: string;
			heldBackDetail: string | null;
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
			footnote: FlowFootnoteModel;
	  };

interface Props {
	model: FlowModel;
}

const { model }: Props = $props();

const r1 = (n: number) => Math.round(n * 10) / 10;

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
	if (lines.length <= 2) return lines;
	return [lines[0], lines.slice(1).join(" ")];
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

function relaxHorizontalKeys(desiredXs: number[], minX: number, maxX: number, minStep: number): number[] {
	if (desiredXs.length === 0) return [];
	const xs = [...desiredXs];
	for (let i = 0; i < xs.length; i++) {
		if (i === 0) {
			xs[i] = Math.max(minX, xs[i]);
		} else {
			xs[i] = Math.max(xs[i], xs[i - 1] + minStep);
		}
	}
	const lastIdx = xs.length - 1;
	if (xs[lastIdx] > maxX) {
		xs[lastIdx] = maxX;
		for (let i = lastIdx - 1; i >= 0; i--) {
			xs[i] = Math.min(xs[i], xs[i + 1] - minStep);
		}
	}
	if (xs[0] < minX) {
		const span = maxX - minX;
		const step = xs.length > 1 ? span / (xs.length - 1) : 0;
		for (let i = 0; i < xs.length; i++) {
			xs[i] = minX + i * step;
		}
	}
	return xs;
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

// Mobile vertical flow geometry (viewBox 260px wide = 1:1 CSS px on a 320px phone,
// top -> middle -> bottom; wide bars carry direct labels, narrow bars carry number keys).
const MOB_W = 260;
const MOB_PAD_X = 8;
const MOB_GAP = 4;
const MOB_BAR_H = 12;
const MOB_TOP_BAR_Y = 60;
const MOB_MID_Y = 144;
const MOB_MID_H = 48;
const MOB_MID_BAR_H = 6;
const MOB_BOT_BAR_Y = 264;
const MOB_H = 338;
const MOB_CHAR_W = 6.4;

function fitMobileLabel(text: string, barW: number): string[] | null {
	const clean = text.trim().replace(/\s+/g, " ");
	const usableW = barW - 4;
	if (usableW < 40) return null;
	const words = clean.split(" ");
	const lines: string[] = [];
	let cur = "";
	for (const word of words) {
		if (word.length * MOB_CHAR_W > usableW) return null;
		if (!cur) {
			cur = word;
		} else if ((cur.length + 1 + word.length) * MOB_CHAR_W <= usableW) {
			cur = `${cur} ${word}`;
		} else {
			lines.push(cur);
			cur = word;
		}
	}
	if (cur) lines.push(cur);
	return lines.length <= 2 ? lines : null;
}

function layoutMobileRowAnnotations<T extends { barX: number; barW: number; centerX: number; band: FlowBandView }>(
	raw: T[],
) {
	const items = raw.map((item) => ({
		...item,
		labelLines: fitMobileLabel(item.band.label, item.barW),
		keyX: r1(item.centerX),
	}));
	let i = 0;
	while (i < items.length) {
		if (items[i].labelLines !== null) {
			i += 1;
			continue;
		}
		const runStart = i;
		while (i < items.length && items[i].labelLines === null) i += 1;
		const runEnd = i - 1;
		const minX = runStart === 0 ? 10 : items[runStart - 1].barX + items[runStart - 1].barW + 8;
		const maxX = runEnd === items.length - 1 ? MOB_W - 10 : items[runEnd + 1].barX - 8;
		const desired = items.slice(runStart, runEnd + 1).map((it) => it.centerX);
		const placed = relaxHorizontalKeys(desired, minX, Math.max(minX, maxX), 16);
		for (let k = runStart; k <= runEnd; k++) {
			items[k].keyX = r1(placed[k - runStart]);
		}
	}
	return items;
}

const mob = $derived.by(() => {
	if (!model.available) return null;
	const maxGaps = Math.max(model.leftBands.length - 1, model.rightBands.length - 1, 0);
	const availBarW = MOB_W - MOB_PAD_X * 2 - maxGaps * MOB_GAP;
	const scale = availBarW / model.sideTotal;
	const midX = (MOB_W - availBarW) / 2;

	const topTotalW = availBarW + Math.max(0, model.leftBands.length - 1) * MOB_GAP;
	let topCursor = (MOB_W - topTotalW) / 2;
	let midTopCursor = midX;
	const rawTop = model.leftBands.map((band) => {
		const w = band.amount * scale;
		const x1 = topCursor;
		const x2 = x1 + w;
		const mx1 = midTopCursor;
		const mx2 = mx1 + w;
		topCursor = x2 + MOB_GAP;
		midTopCursor = mx2;
		const y1 = MOB_TOP_BAR_Y + MOB_BAR_H;
		const y2 = MOB_MID_Y;
		const cy = (y1 + y2) / 2;
		const path = `M${r1(x1)},${r1(y1)} C${r1(x1)},${r1(cy)} ${r1(mx1)},${r1(cy)} ${r1(mx1)},${r1(y2)} L${r1(mx2)},${r1(y2)} C${r1(mx2)},${r1(cy)} ${r1(x2)},${r1(cy)} ${r1(x2)},${r1(y1)} Z`;
		return { band, barX: r1(x1), barW: r1(w), centerX: x1 + w / 2, path };
	});
	const topItems = layoutMobileRowAnnotations(rawTop);

	const botTotalW = availBarW + Math.max(0, model.rightBands.length - 1) * MOB_GAP;
	let botCursor = (MOB_W - botTotalW) / 2;
	let midBotCursor = midX;
	const rawBot = model.rightBands.map((band) => {
		const w = band.amount * scale;
		const x1 = botCursor;
		const x2 = x1 + w;
		const mx1 = midBotCursor;
		const mx2 = mx1 + w;
		botCursor = x2 + MOB_GAP;
		midBotCursor = mx2;
		const y1 = MOB_MID_Y + MOB_MID_H;
		const y2 = MOB_BOT_BAR_Y;
		const cy = (y1 + y2) / 2;
		const path = `M${r1(mx1)},${r1(y1)} C${r1(mx1)},${r1(cy)} ${r1(x1)},${r1(cy)} ${r1(x1)},${r1(y2)} L${r1(x2)},${r1(y2)} C${r1(x2)},${r1(cy)} ${r1(mx2)},${r1(cy)} ${r1(mx2)},${r1(y1)} Z`;
		return { band, barX: r1(x1), barW: r1(w), centerX: x1 + w / 2, path };
	});
	const botItems = layoutMobileRowAnnotations(rawBot);

	const midExpensesW = model.middle.amount * scale;
	const midSurplusW = Math.max(0, availBarW - midExpensesW);

	return {
		width: MOB_W,
		height: MOB_H,
		midX: r1(midX),
		midY: MOB_MID_Y,
		midW: r1(availBarW),
		midH: MOB_MID_H,
		midBarY: MOB_MID_Y + MOB_MID_H - MOB_MID_BAR_H,
		midBarH: MOB_MID_BAR_H,
		midExpensesW: r1(midExpensesW),
		midSurplusX: r1(midX + midExpensesW),
		midSurplusW: r1(midSurplusW),
		topItems,
		botItems,
	};
});

const deskIds = $derived(
	model.available
		? {
				title: `${model.idPrefix}-desk-title`,
				desc: `${model.idPrefix}-desk-desc`,
				shortfallPat: `${model.idPrefix}-desk-flow-hatch-shortfall`,
				surplusPat: `${model.idPrefix}-desk-flow-hatch-surplus`,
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
{:else if desk && mob && deskIds && mobIds}
	<div class="flow-wrap" data-flow-wrap>
		<figure class="flow-figure arbo-surface" data-flow-figure>
			<figcaption class="flow-legend">
				<span class="leg-item"><span class="leg-swatch leg-income" aria-hidden="true"></span>{model.legendIncome}</span>
				<span class="leg-item"
					><span class="leg-swatch leg-expense" aria-hidden="true"></span>{model.legendExpenses}</span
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
					</defs>

					<text class="col-hdr" x={DESK_LEFT_LABEL_X} y="24" text-anchor="end">{model.sideFromLabel}</text>
					<text class="col-hdr" x={DESK_RIGHT_LABEL_X} y="24" text-anchor="start">{model.sideToLabel}</text>

					<!-- Tab order 1: Left bands (income kinds in row order, plus optional shortfall) -->
					{#each desk.leftItems as item (item.band.id)}
						<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
						<g
							class={`flow-band flow-band-${item.band.kind}`}
							tabindex="0"
							aria-label={item.band.title}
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
									<tspan x={DESK_LEFT_LABEL_X} dy={lIdx === 0 ? "0" : "17"}>{line}</tspan>
								{/each}
								<tspan class="flow-lbl-amt tnum" x={DESK_LEFT_LABEL_X} dy="17">{item.band.amountShort}</tspan>
							</text>
						</g>
					{/each}

					<!-- Tab order 2: Middle node (ordinary expenses bar on the picture's single scale) -->
					<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
					<g
						class="flow-node flow-node-middle"
						tabindex="0"
						aria-label={model.middle.title}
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
						{#if item.band.href}
							<a
								class={`flow-band flow-band-${item.band.kind}`}
								href={item.band.href}
								tabindex="0"
								aria-label={item.band.title}
								data-flow-band
								data-flow-side="right"
								data-flow-id={item.band.id}
								data-flow-detail={item.band.detailText}
								data-flow-link="true"
							>
								<title lang={item.band.labelLang}>{item.band.title}</title>
								<path class={`flow-ribbon ribbon-${item.band.kind}`} d={item.path} />
								<rect
									class={`flow-bar bar-${item.band.kind}`}
									x={DESK_RIGHT_X}
									y={item.barY}
									width={DESK_BAR_W}
									height={item.barH}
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
										<tspan x={DESK_RIGHT_LABEL_X} dy={lIdx === 0 ? "0" : "17"}>{line}</tspan>
									{/each}
									<tspan class="flow-lbl-amt tnum" x={DESK_RIGHT_LABEL_X} dy="17">{item.band.amountShort}</tspan>
								</text>
							</a>
						{:else}
							<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
							<g
								class={`flow-band flow-band-${item.band.kind}`}
								tabindex="0"
								aria-label={item.band.title}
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
									class={`flow-ribbon ribbon-${item.band.kind}`}
									d={item.path}
									fill={item.band.kind === "surplus" ? `url(#${deskIds.surplusPat})` : undefined}
								/>
								<rect
									class={`flow-bar bar-${item.band.kind}`}
									x={DESK_RIGHT_X}
									y={item.barY}
									width={DESK_BAR_W}
									height={item.barH}
									fill={item.band.kind === "surplus" ? `url(#${deskIds.surplusPat})` : undefined}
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
										<tspan x={DESK_RIGHT_LABEL_X} dy={lIdx === 0 ? "0" : "17"}>{line}</tspan>
									{/each}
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
					</defs>

					<text class="mob-side-hdr" x={MOB_W / 2} y="14" text-anchor="middle">{model.sideFromLabel}</text>

					{#each mob.topItems as item (item.band.id)}
						<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
						<g
							class={`flow-band flow-band-${item.band.kind}`}
							tabindex="0"
							aria-label={item.band.title}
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
								x={item.barX}
								y={MOB_TOP_BAR_Y}
								width={item.barW}
								height={MOB_BAR_H}
								fill={item.band.kind === "shortfall" ? `url(#${mobIds.shortfallPat})` : undefined}
							/>
							{#if item.labelLines}
								<text
									class={`mob-lbl${item.band.kind === "shortfall" ? " is-warn" : ""}`}
									x={r1(item.centerX)}
									y={item.labelLines.length === 2 ? "36" : "48"}
									text-anchor="middle"
									lang={item.band.labelLang}
								>
									{#each item.labelLines as line, lIdx (lIdx)}
										<tspan x={r1(item.centerX)} dy={lIdx === 0 ? "0" : "14"}>{line}</tspan>
									{/each}
								</text>
							{:else}
								<line class="flow-leader" x1={r1(item.centerX)} y1={MOB_TOP_BAR_Y - 1} x2={item.keyX} y2="49" />
								<text
									class={`mob-key tnum${item.band.kind === "shortfall" ? " is-warn" : ""}`}
									x={item.keyX}
									y="44"
									text-anchor="middle"
								>
									{item.band.key}
								</text>
							{/if}
						</g>
					{/each}

					<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
					<g
						class="flow-node flow-node-middle"
						tabindex="0"
						aria-label={model.middle.title}
						data-flow-node="middle"
						data-flow-id="middle"
						data-flow-detail={model.middle.detailText}
					>
						<title>{model.middle.title}</title>
						<rect class="flow-middle-box" x={mob.midX} y={mob.midY} width={mob.midW} height={mob.midH} rx="4" />
						<rect class="flow-middle-bar" x={mob.midX} y={mob.midBarY} width={mob.midExpensesW} height={mob.midBarH} />
						<text class="mob-mid-lbl" x={MOB_W / 2} y={mob.midY + 17} text-anchor="middle">{model.middle.label}</text>
						<text class="mob-mid-amt tnum" x={MOB_W / 2} y={mob.midY + 34} text-anchor="middle">
							{model.middle.amountShort}
						</text>
					</g>

					{#each mob.botItems as item (item.band.id)}
						{#if item.band.href}
							<a
								class={`flow-band flow-band-${item.band.kind}`}
								href={item.band.href}
								tabindex="0"
								aria-label={item.band.title}
								data-flow-band
								data-flow-side="right"
								data-flow-id={item.band.id}
								data-flow-detail={item.band.detailText}
								data-flow-link="true"
							>
								<title lang={item.band.labelLang}>{item.band.title}</title>
								<path class={`flow-ribbon ribbon-${item.band.kind}`} d={item.path} />
								<rect
									class={`flow-bar bar-${item.band.kind}`}
									x={item.barX}
									y={MOB_BOT_BAR_Y}
									width={item.barW}
									height={MOB_BAR_H}
								/>
								{#if item.labelLines}
									<text
										class="mob-lbl mob-lbl-link"
										x={r1(item.centerX)}
										y="292"
										text-anchor="middle"
										lang={item.band.labelLang}
									>
										{#each item.labelLines as line, lIdx (lIdx)}
											<tspan x={r1(item.centerX)} dy={lIdx === 0 ? "0" : "14"}>{line}</tspan>
										{/each}
									</text>
								{:else}
									<line
										class="flow-leader"
										x1={r1(item.centerX)}
										y1={MOB_BOT_BAR_Y + MOB_BAR_H + 1}
										x2={item.keyX}
										y2="285"
									/>
									<text class="mob-key tnum" x={item.keyX} y="299" text-anchor="middle">{item.band.key}</text>
								{/if}
							</a>
						{:else}
							<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
							<g
								class={`flow-band flow-band-${item.band.kind}`}
								tabindex="0"
								aria-label={item.band.title}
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
									class={`flow-ribbon ribbon-${item.band.kind}`}
									d={item.path}
									fill={item.band.kind === "surplus" ? `url(#${mobIds.surplusPat})` : undefined}
								/>
								<rect
									class={`flow-bar bar-${item.band.kind}`}
									x={item.barX}
									y={MOB_BOT_BAR_Y}
									width={item.barW}
									height={MOB_BAR_H}
									fill={item.band.kind === "surplus" ? `url(#${mobIds.surplusPat})` : undefined}
								/>
								{#if item.labelLines}
									<text class="mob-lbl" x={r1(item.centerX)} y="292" text-anchor="middle" lang={item.band.labelLang}>
										{#each item.labelLines as line, lIdx (lIdx)}
											<tspan x={r1(item.centerX)} dy={lIdx === 0 ? "0" : "14"}>{line}</tspan>
										{/each}
									</text>
								{:else}
									<line
										class="flow-leader"
										x1={r1(item.centerX)}
										y1={MOB_BOT_BAR_Y + MOB_BAR_H + 1}
										x2={item.keyX}
										y2="285"
									/>
									<text class="mob-key tnum" x={item.keyX} y="299" text-anchor="middle">{item.band.key}</text>
								{/if}
							</g>
						{/if}
					{/each}

					<text class="mob-side-hdr" x={MOB_W / 2} y="328" text-anchor="middle">{model.sideToLabel}</text>
				</svg>

				<div class="flow-tip arbo-surface" data-flow-tip role="status" aria-live="polite" hidden></div>
			</div>
		</figure>

		<p class="flow-footnote tnum" data-flow-footnote>
			{model.footnote.beforeResult}{#if model.footnote.resultShort && model.footnote.resultExact}
				<span class="flow-result-amt" title={model.footnote.resultExact}
					><span aria-hidden="true">{model.footnote.resultShort}</span
					><span class="sr-only">{model.footnote.resultExact}</span></span
				>
			{/if}{model.footnote.afterResult}
		</p>

		<div class="flow-tables" data-flow-tables>
			<div class="flow-table-wrap arbo-surface">
				<table class="flow-table tnum" data-flow-table="from">
					<caption>
						{model.tableFromCaption}
					</caption>
					<thead>
						<tr>
							<th scope="col">{model.tableColItem}</th>
							<th scope="col" class="num">{model.tableColAmount}</th>
							<th scope="col" class="num">{model.tableColShare}</th>
						</tr>
					</thead>
					<tbody>
						{#each model.leftBands as row (row.id)}
							<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
							<tr
								class={`flow-row flow-row-${row.kind}`}
								tabindex="0"
								data-flow-id={row.id}
								data-flow-detail={row.detailText}
							>
								<th scope="row">
									<span class={`flow-key${row.kind === "shortfall" ? " is-warn" : ""}`} aria-hidden="true"
										>{row.key}</span
									>
									{#if row.kind === "shortfall"}
										<span class="row-cue-shortfall" aria-hidden="true">⚠</span>
									{/if}
									<span lang={row.labelLang}>{row.label}</span>
								</th>
								<td class="num">
									<span class="flow-amt" title={row.amountExact}>
										<span aria-hidden="true">{row.amountShort}</span>
										<span class="sr-only">{row.amountExact}</span>
									</span>
								</td>
								<td class="num flow-share">{row.shareLabel}</td>
							</tr>
						{/each}
						{#each model.zeroIncomeRows as zRow, idx (idx)}
							<tr class="flow-row-zero" data-flow-zero="true">
								<th scope="row">
									<span lang={zRow.labelLang}>{zRow.label}</span>
									<span class="flow-zero-note"> ({model.zeroRowNote})</span>
								</th>
								<td class="num">
									<span class="flow-amt" title={zRow.amountExact}>
										<span aria-hidden="true">{zRow.amountShort}</span>
										<span class="sr-only">{zRow.amountExact}</span>
									</span>
								</td>
								<td class="num flow-share">{zRow.shareLabel}</td>
							</tr>
						{/each}
						{#each model.unreportedIncomeRows as uRow, idx (idx)}
							<tr class="flow-row-zero" data-flow-unreported="true">
								<th scope="row">
									<span lang={uRow.labelLang}>{uRow.label}</span>
								</th>
								<td class="num flow-zero-note">{uRow.missingLabel}</td>
								<td class="num flow-share">{uRow.shareLabel}</td>
							</tr>
						{/each}
					</tbody>
					<tfoot>
						<tr>
							<th scope="row">{model.tableTotalLabel}</th>
							<td class="num">
								<span class="flow-amt" title={model.sideTotalExact}>
									<span aria-hidden="true">{model.sideTotalShort}</span>
									<span class="sr-only">{model.sideTotalExact}</span>
								</span>
							</td>
							<td class="num flow-share">{model.totalShareLabel}</td>
						</tr>
					</tfoot>
				</table>
			</div>

			<div class="flow-table-wrap arbo-surface">
				<table class="flow-table tnum" data-flow-table="to">
					<caption>
						{model.tableToCaption}
					</caption>
					<thead>
						<tr>
							<th scope="col">{model.tableColArea}</th>
							<th scope="col" class="num">{model.tableColAmount}</th>
							<th scope="col" class="num">{model.tableColShare}</th>
						</tr>
					</thead>
					<tbody>
						{#each model.rightBands as row (row.id)}
							<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
							<tr
								class={`flow-row flow-row-${row.kind}`}
								tabindex={row.href ? undefined : 0}
								data-flow-id={row.id}
								data-flow-detail={row.detailText}
							>
								<th scope="row">
									<span class="flow-key" aria-hidden="true">{row.key}</span>
									{#if row.href}
										<a class="flow-row-link" href={row.href} lang={row.labelLang}>{row.label}</a>
									{:else}
										<span lang={row.labelLang}>{row.label}</span>
									{/if}
								</th>
								<td class="num">
									<span class="flow-amt" title={row.amountExact}>
										<span aria-hidden="true">{row.amountShort}</span>
										<span class="sr-only">{row.amountExact}</span>
									</span>
								</td>
								<td class="num flow-share">{row.shareLabel}</td>
							</tr>
						{/each}
						{#each model.zeroAreaRows as zRow, idx (idx)}
							<tr class="flow-row-zero" data-flow-zero="true">
								<th scope="row">
									<span lang={zRow.labelLang}>{zRow.label}</span>
									<span class="flow-zero-note"> ({model.zeroRowNote})</span>
								</th>
								<td class="num">
									<span class="flow-amt" title={zRow.amountExact}>
										<span aria-hidden="true">{zRow.amountShort}</span>
										<span class="sr-only">{zRow.amountExact}</span>
									</span>
								</td>
								<td class="num flow-share">{zRow.shareLabel}</td>
							</tr>
						{/each}
						{#each model.unreportedAreaRows as uRow, idx (idx)}
							<tr class="flow-row-zero" data-flow-unreported="true">
								<th scope="row">
									<span lang={uRow.labelLang}>{uRow.label}</span>
								</th>
								<td class="num flow-zero-note">{uRow.missingLabel}</td>
								<td class="num flow-share">{uRow.shareLabel}</td>
							</tr>
						{/each}
					</tbody>
					<tfoot>
						<tr>
							<th scope="row">{model.tableTotalLabel}</th>
							<td class="num">
								<span class="flow-amt" title={model.sideTotalExact}>
									<span aria-hidden="true">{model.sideTotalShort}</span>
									<span class="sr-only">{model.sideTotalExact}</span>
								</span>
							</td>
							<td class="num flow-share">{model.totalShareLabel}</td>
						</tr>
					</tfoot>
				</table>
			</div>
		</div>
	</div>
{/if}

<style>
.flow-held-back {
	margin: 0;
	font-size: 0.9rem;
	font-weight: 600;
	color: var(--arbo-warning-text);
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
	background: var(--arbo-chart-1);
}

.leg-expense {
	background: var(--arbo-chart-2);
}

.leg-shortfall {
	border: 1.5px solid var(--arbo-warning-text);
	background: repeating-linear-gradient(-45deg, var(--arbo-warning-text) 0 4px, var(--arbo-warning-soft) 4px 5.5px);
}

.leg-surplus {
	border: 1.5px solid var(--arbo-info-text);
	background: repeating-linear-gradient(45deg, var(--arbo-info-text) 0 4px, var(--surface) 4px 5.5px);
}

.flow-stage {
	position: relative;
	min-width: 0;
}

.flow-svg {
	display: block;
	width: 100%;
	max-width: 100%;
	height: auto;
}

.flow-svg-desktop {
	max-width: 60rem;
	margin-inline: auto;
}

.flow-svg-mobile {
	display: none;
}

.col-hdr {
	fill: var(--muted);
	font-family: var(--body);
	font-size: 14px;
	font-weight: 650;
	letter-spacing: 0.03em;
	text-transform: uppercase;
}

.mob-side-hdr {
	fill: var(--muted);
	font-family: var(--body);
	font-size: 12px;
	font-weight: 650;
	letter-spacing: 0.03em;
	text-transform: uppercase;
}

.mid-lbl {
	fill: var(--ink);
	font-family: var(--body);
	font-size: 14.5px;
	font-weight: 620;
}

.mob-mid-lbl {
	fill: var(--ink);
	font-family: var(--body);
	font-size: 12.5px;
	font-weight: 620;
}

.mid-amt {
	fill: var(--ink);
	font-family: var(--body);
	font-size: 15.5px;
	font-weight: 700;
}

.mob-mid-amt {
	fill: var(--ink);
	font-family: var(--body);
	font-size: 13.5px;
	font-weight: 700;
}

.flow-middle-bar {
	fill: var(--arbo-cat-slate);
	stroke: var(--surface);
	stroke-width: 1;
}

.flow-middle-box {
	fill: var(--surface-2);
	stroke: var(--arbo-cat-slate);
	stroke-width: 2;
}

.pat-shortfall-bg {
	fill: var(--arbo-warning-text);
}

.pat-shortfall-line {
	stroke: var(--arbo-warning-soft);
	stroke-width: 2;
}

.pat-surplus-bg {
	fill: var(--arbo-info-text);
}

.pat-surplus-line {
	stroke: var(--surface);
	stroke-width: 2;
}

.flow-ribbon {
	stroke: var(--surface);
	stroke-width: 1.5;
}

.ribbon-income,
.bar-income {
	fill: var(--arbo-chart-1);
}

.ribbon-expense,
.bar-expense {
	fill: var(--arbo-chart-2);
}

.ribbon-shortfall,
.bar-shortfall {
	stroke: var(--arbo-warning-text);
	stroke-width: 1.5;
}

.ribbon-surplus,
.bar-surplus {
	stroke: var(--arbo-info-text);
	stroke-width: 1.5;
}

.flow-bar {
	stroke: var(--surface);
	stroke-width: 1;
}

.bar-shortfall {
	stroke: var(--arbo-warning-text);
	stroke-width: 1.5;
}

.bar-surplus {
	stroke: var(--arbo-info-text);
	stroke-width: 1.5;
}

.flow-leader {
	stroke: var(--arbo-border-strong);
	stroke-width: 1;
}

.flow-lbl {
	fill: var(--ink);
	font-family: var(--body);
	font-size: 14px;
	font-weight: 540;
}

.flow-lbl.is-warn {
	fill: var(--arbo-warning-text);
	font-weight: 650;
}

.flow-lbl-link {
	fill: var(--blue);
	font-weight: 600;
}

.flow-lbl-amt {
	fill: var(--muted);
	font-size: 14px;
	font-weight: 500;
}

.mob-lbl {
	fill: var(--ink);
	font-family: var(--body);
	font-size: 12px;
	font-weight: 560;
}

.mob-lbl.is-warn {
	fill: var(--arbo-warning-text);
	font-weight: 660;
}

.mob-lbl-link {
	fill: var(--blue);
	font-weight: 600;
}

.mob-key {
	fill: var(--ink);
	font-family: var(--body);
	font-size: 12.5px;
	font-weight: 680;
}

.mob-key.is-warn {
	fill: var(--arbo-warning-text);
}

.flow-band,
.flow-node {
	cursor: pointer;
	transition: opacity 120ms ease;
}

.flow-band:focus-visible,
.flow-node:focus-visible {
	outline: var(--arbo-focus-width) solid var(--focus);
	outline-offset: 2px;
}

:global(.flow-wrap.has-active) .flow-band:not(:global(.is-active)) {
	opacity: 0.22;
}

:global(.flow-wrap.has-active) .flow-band:global(.is-active) {
	opacity: 1;
}

.flow-band:global(.is-active) .flow-ribbon,
.flow-band:global(.is-active) .flow-bar,
.flow-node:global(.is-active) .flow-middle-bar,
.flow-node:global(.is-active) .flow-middle-box {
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
	pointer-events: none;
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

.flow-tables {
	display: grid;
	grid-template-columns: repeat(2, minmax(0, 1fr));
	gap: 1.15rem;
	align-items: start;
	min-width: 0;
}

.flow-table-wrap {
	min-width: 0;
	overflow-x: auto;
}

.flow-table {
	width: 100%;
	border-collapse: collapse;
	font-size: 0.9rem;
}

.flow-table caption {
	text-align: left;
	padding: 0.8rem 0.95rem 0.6rem;
	font-size: 0.86rem;
	color: var(--muted);
	border-bottom: 1px solid var(--arbo-hairline);
}

.flow-table th,
.flow-table td {
	padding: 0.5rem 0.75rem;
	border-top: 1px solid var(--arbo-hairline);
	text-align: left;
	vertical-align: middle;
}

.flow-table thead th {
	border-top: 0;
	font-size: 0.8rem;
	font-weight: 620;
	color: var(--muted);
	background: var(--surface-2);
}

.flow-table tbody th {
	font-weight: 540;
	color: var(--ink);
	overflow-wrap: anywhere;
}

.flow-table tfoot th,
.flow-table tfoot td {
	font-weight: 660;
	color: var(--ink);
	border-top: 2px solid var(--arbo-border-strong);
	background: var(--surface-2);
}

.flow-table .num {
	text-align: right;
	white-space: nowrap;
}

.flow-amt {
	font-weight: 600;
	color: var(--ink);
}

.flow-share,
.flow-zero-note {
	color: var(--muted);
}

.flow-row-shortfall th,
.row-cue-shortfall {
	color: var(--arbo-warning-text);
	font-weight: 640;
}

.flow-row-zero th {
	color: var(--muted);
}

.flow-row {
	transition: background-color 120ms ease;
}

.flow-row:focus-visible {
	outline: var(--arbo-focus-width) solid var(--focus);
	outline-offset: -2px;
}

.flow-row:global(.is-active) {
	background: var(--arbo-primary-soft);
}

.flow-row-shortfall:global(.is-active) {
	background: var(--arbo-warning-soft);
}

.flow-row-link {
	display: inline-flex;
	align-items: center;
	min-height: var(--arbo-target);
	color: var(--blue);
	font-weight: 600;
	text-decoration-line: underline;
	text-underline-offset: 0.2em;
}

.flow-row-link:hover {
	color: var(--blue-hover);
}

.flow-key {
	display: none;
	align-items: center;
	justify-content: center;
	min-width: 1.35rem;
	height: 1.35rem;
	margin-right: 0.45rem;
	padding: 0 0.25rem;
	border-radius: 999px;
	border: 1px solid var(--arbo-border-strong);
	background: var(--surface-2);
	color: var(--ink);
	font-size: 0.76rem;
	font-weight: 680;
	vertical-align: middle;
}

.flow-key.is-warn {
	border-color: var(--arbo-warning-text);
	color: var(--arbo-warning-text);
}

/* Rule 7: below 48 rem, turn flow picture vertically, show number keys in table, stack tables, zero horizontal overflow. */
@media (max-width: 47.99rem) {
	.flow-figure {
		padding: 0.85rem;
	}

	.flow-svg-desktop {
		display: none;
	}

	.flow-svg-mobile {
		display: block;
		max-width: 28rem;
		margin-inline: auto;
	}

	.flow-key {
		display: inline-flex;
	}

	.flow-tables {
		grid-template-columns: minmax(0, 1fr);
	}

	.flow-table th,
	.flow-table td {
		padding: 0.45rem 0.55rem;
		font-size: 0.86rem;
	}
}
</style>
