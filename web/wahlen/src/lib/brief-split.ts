// Bilingual aligned splitting engine for plain-text AI brief files.
// Packs blocks with identical DE/EN boundaries, repeats self-contained prefix
// lines (legend, history notes) in every split part, tracks itemKeys per part,
// and subdivides any single oversized block along heading/table/line boundaries
// so no long section ever aborts a build. Zero arithmetic.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import {
	type BilingualBlock,
	type BriefFile,
	type BriefLocaleCtx,
	briefAbsUrl,
	MAX_BRIEF_HEAD_CHARS,
	renderHeadText,
	type SplitLabelStrategy,
	type TopicMeta,
	wrapBriefFile,
} from "./brief-format.ts";
import { formatCount } from "./format.ts";
import { type BriefTopicId, briefPartRoute } from "./routes.ts";

function fitSplitDescription(
	ctx: BriefLocaleCtx,
	routePath: string,
	title: string,
	labels: readonly string[],
	formatDesc: (joined: string) => string,
	fallbackDesc: string,
): string {
	const b = copy[ctx.locale].briefs;
	const fits = (desc: string): boolean => renderHeadText(ctx, title, desc).length <= MAX_BRIEF_HEAD_CHARS;

	const full = formatDesc(labels.join(", "));
	if (fits(full)) return full;

	const kept = [...labels];
	const dropped: string[] = [];
	while (kept.length > 1) {
		const removed = kept.pop();
		if (removed !== undefined) dropped.push(removed);
		const suffix = fill(b.splitMoreSuffix, { count: formatCount(dropped.length, ctx.locale) });
		const candidate = formatDesc(`${kept.join(", ")}, ${suffix}`);
		if (fits(candidate)) return candidate;
	}

	if (fits(fallbackDesc)) return fallbackDesc;
	throw new Error(
		`Brief head for ${routePath} exceeds ${MAX_BRIEF_HEAD_CHARS} characters even with fallback description.`,
	);
}

function yearRangeLabel(subset: readonly BilingualBlock[]): string {
	const years = subset.map((blk) => blk.yearTag).filter((y): y is string => Boolean(y));
	if (years.length === 0) return "";
	const first = years[0];
	const last = years.at(-1) ?? first;
	return first === last ? first : `${first}–${last}`;
}

function collectItemKeys(subset: readonly BilingualBlock[]): readonly string[] | undefined {
	const keys: string[] = [];
	const seen = new Set<string>();
	for (const blk of subset) {
		for (const k of blk.itemKeys ?? []) {
			if (!seen.has(k)) {
				seen.add(k);
				keys.push(k);
			}
		}
	}
	return keys.length > 0 ? keys : undefined;
}

function isTableSeparator(line: string): boolean {
	return /^\|(?:-\|)+$/.test(line.trim());
}

interface PairedLineGroup {
	readonly kind: "h2" | "h3" | "thead" | "row" | "text";
	readonly de: readonly string[];
	readonly en: readonly string[];
}

interface LineGroup {
	readonly kind: PairedLineGroup["kind"];
	readonly lines: readonly string[];
}

function lineGroups(lines: readonly string[]): readonly LineGroup[] {
	const groups: LineGroup[] = [];
	for (const line of lines) {
		const last = groups.at(-1);
		if (isTableSeparator(line) && last?.kind === "row") {
			groups.pop();
			groups.push({ kind: "thead", lines: [...last.lines, line] });
		} else if (line.startsWith("## ")) {
			groups.push({ kind: "h2", lines: [line] });
		} else if (line.startsWith("### ")) {
			groups.push({ kind: "h3", lines: [line] });
		} else if (line.startsWith("|") && line.endsWith("|")) {
			groups.push({ kind: "row", lines: [line] });
		} else {
			groups.push({ kind: "text", lines: [line] });
		}
	}
	return groups;
}

/**
 * Pair the two languages' lines by what they are, not by their position: two
 * reasons may read the same in one language and be one line there.
 */
function pairBlockLineGroups(deLines: readonly string[], enLines: readonly string[]): readonly PairedLineGroup[] {
	const de = [...lineGroups(deLines)];
	const en = [...lineGroups(enLines)];
	const groups: PairedLineGroup[] = [];
	while (de.length > 0 || en.length > 0) {
		const [left] = de;
		const [right] = en;
		const together = left?.kind === right?.kind;
		const fromDe = together || left?.kind === "text" || !right;
		const fromEn = together || (!fromDe && (right?.kind === "text" || !left));
		if (!fromDe && !fromEn) {
			throw new Error(`brief-split: the languages differ in structure: ${left?.lines[0]} / ${right?.lines[0]}`);
		}
		groups.push({
			kind: (fromDe ? left : right)?.kind ?? "text",
			de: fromDe ? (de.shift()?.lines ?? []) : [],
			en: fromEn ? (en.shift()?.lines ?? []) : [],
		});
	}
	return groups;
}

function subdivideOversizedBlock(params: {
	readonly blk: BilingualBlock;
	readonly fitsBoth: (candidate: BilingualBlock) => boolean;
}): readonly BilingualBlock[] {
	const { blk, fitsBoth } = params;
	if (fitsBoth(blk)) return [blk];

	const groups = pairBlockLineGroups(blk.lines.de, blk.lines.en);
	if (groups.length <= 1) return [blk];

	const out: BilingualBlock[] = [];
	let curH2: { readonly de: string; readonly en: string } | null = null;
	let curH3: { readonly de: string; readonly en: string } | null = null;
	let curThead: { readonly de: readonly string[]; readonly en: readonly string[] } | null = null;
	let curDe: string[] = [];
	let curEn: string[] = [];
	let hasContentInCur = false;

	const makeContPrefix = (nextKind: PairedLineGroup["kind"]): { de: string[]; en: string[] } => {
		const de: string[] = [];
		const en: string[] = [];
		if (curH2 && nextKind !== "h2") {
			de.push(`${curH2.de} ${copy.de.briefs.splitContinuedSuffix}`);
			en.push(`${curH2.en} ${copy.en.briefs.splitContinuedSuffix}`);
		}
		if (curH3 && nextKind !== "h2" && nextKind !== "h3") {
			de.push(`${curH3.de} ${copy.de.briefs.splitContinuedSuffix}`);
			en.push(`${curH3.en} ${copy.en.briefs.splitContinuedSuffix}`);
		}
		if (curThead && nextKind === "row") {
			de.push(...curThead.de);
			en.push(...curThead.en);
		}
		return { de, en };
	};

	const toBlock = (de: readonly string[], en: readonly string[]): BilingualBlock => ({
		label: blk.label,
		...(blk.yearTag ? { yearTag: blk.yearTag } : {}),
		...(blk.itemKeys ? { itemKeys: blk.itemKeys } : {}),
		lines: { de: [...de, ""], en: [...en, ""] },
	});

	for (const g of groups) {
		const trialDe = [...curDe, ...g.de];
		const trialEn = [...curEn, ...g.en];
		if (hasContentInCur && !fitsBoth(toBlock(trialDe, trialEn))) {
			out.push(toBlock(curDe, curEn));
			const cont = makeContPrefix(g.kind);
			curDe = [...cont.de, ...g.de];
			curEn = [...cont.en, ...g.en];
			hasContentInCur = g.kind === "row" || g.kind === "text";
		} else {
			curDe = trialDe;
			curEn = trialEn;
			if (g.kind === "row" || g.kind === "text") hasContentInCur = true;
		}

		if (g.kind === "h2") {
			curH2 = { de: g.de[0], en: g.en[0] };
			curH3 = null;
			curThead = null;
		} else if (g.kind === "h3") {
			curH3 = { de: g.de[0], en: g.en[0] };
			curThead = null;
		} else if (g.kind === "thead") {
			curThead = { de: g.de, en: g.en };
		} else if (g.kind === "text") {
			curThead = null;
		}
	}

	if (curDe.length > 0 || curEn.length > 0) {
		out.push(toBlock(curDe, curEn));
	}
	return out.length > 0 ? out : [blk];
}

/**
 * Emit one file per language when both languages fit within `maxChars`; else
 * subdivide any oversized single block and pack blocks with identical DE/EN
 * boundaries so every split part is self-contained (with prefix lines) and
 * both languages expose the exact same parts plus a short base index file.
 */
export function buildBilingualSplittableFiles(params: {
	readonly ctxDe: BriefLocaleCtx;
	readonly ctxEn: BriefLocaleCtx;
	readonly topic: BriefTopicId;
	readonly baseParts: Readonly<Record<Locale, string>>;
	readonly metas: Readonly<Record<Locale, TopicMeta>>;
	readonly blocks: readonly BilingualBlock[];
	readonly prefixLines?: Readonly<Record<Locale, readonly string[]>>;
	readonly splitStrategy: SplitLabelStrategy;
	readonly extraIndexLines?: Readonly<Record<Locale, readonly string[]>>;
}): { readonly de: BriefFile[]; readonly en: BriefFile[] } {
	const { ctxDe, ctxEn, topic, baseParts, metas, blocks, prefixLines, splitStrategy, extraIndexLines } = params;

	const renderBody = (locale: Locale, subset: readonly BilingualBlock[]): string[] => [
		...(prefixLines ? prefixLines[locale] : []),
		...subset.flatMap((blk) => blk.lines[locale]),
	];

	const allKeys = collectItemKeys(blocks);
	const singleDe = wrapBriefFile(
		ctxDe,
		{ topic, part: baseParts.de, ...metas.de, bodyLines: renderBody("de", blocks), itemKeys: allKeys },
		false,
	);
	const singleEn = wrapBriefFile(
		ctxEn,
		{ topic, part: baseParts.en, ...metas.en, bodyLines: renderBody("en", blocks), itemKeys: allKeys },
		false,
	);
	if (singleDe.chars <= ctxDe.maxChars && singleEn.chars <= ctxEn.maxChars) {
		return { de: [singleDe], en: [singleEn] };
	}

	const renderChunkForLocale = (
		ctx: BriefLocaleCtx,
		subset: readonly BilingualBlock[],
		partNum: number,
		totalParts: number,
		enforce: boolean,
	): BriefFile => {
		const b = copy[ctx.locale].briefs;
		const meta = metas[ctx.locale];
		const part = `${baseParts[ctx.locale]}-${partNum}`;
		const title = fill(b.splitTitle, { title: meta.title, partNum: String(partNum) });
		const routePath = briefPartRoute(ctx.locale, part);
		const dedupLabels: string[] = [];
		const seenLabels = new Set<string>();
		for (const blk of subset) {
			const lbl = blk.label[ctx.locale];
			if (!seenLabels.has(lbl)) {
				seenLabels.add(lbl);
				dedupLabels.push(lbl);
			}
		}
		const labels = splitStrategy.useYearRange ? [yearRangeLabel(subset) || dedupLabels.join(", ")] : dedupLabels;
		const description = fitSplitDescription(
			ctx,
			routePath,
			title,
			labels,
			(joined) => splitStrategy.formatDescription(ctx.locale, subset, partNum, totalParts, joined),
			meta.description,
		);
		const promptLabel = splitStrategy.formatPromptLabel(ctx.locale, subset, labels.join(", "));
		return wrapBriefFile(
			ctx,
			{
				part,
				topic,
				title,
				promptLabel,
				description,
				bodyLines: renderBody(ctx.locale, subset),
				itemKeys: collectItemKeys(subset),
			},
			enforce,
		);
	};

	const fitsSingleChunk = (candidate: BilingualBlock): boolean => {
		const d = renderChunkForLocale(ctxDe, [candidate], 99, 99, false);
		const e = renderChunkForLocale(ctxEn, [candidate], 99, 99, false);
		return d.chars <= ctxDe.maxChars && e.chars <= ctxEn.maxChars;
	};

	const expandedBlocks = blocks.flatMap((blk) => subdivideOversizedBlock({ blk, fitsBoth: fitsSingleChunk }));
	if (expandedBlocks.length <= 1) {
		const offending = singleDe.chars > ctxDe.maxChars ? singleDe : singleEn;
		throw new Error(
			`Brief file ${offending.path} exceeds ${ctxDe.maxChars} characters: ${offending.chars} characters.`,
		);
	}

	const grouped: BilingualBlock[][] = [];
	const partNums: number[] = [];
	let current: BilingualBlock[] = [];
	for (const blk of expandedBlocks) {
		const candidate = [...current, blk];
		const probeNum = [...partNums, 0].length;
		const probeDe = renderChunkForLocale(ctxDe, candidate, probeNum, 99, false);
		const probeEn = renderChunkForLocale(ctxEn, candidate, probeNum, 99, false);
		if (current.length > 0 && (probeDe.chars > ctxDe.maxChars || probeEn.chars > ctxEn.maxChars)) {
			grouped.push(current);
			partNums.push(0);
			current = [blk];
		} else {
			current = candidate;
		}
	}
	if (current.length > 0) {
		grouped.push(current);
		partNums.push(0);
	}

	const totalParts = grouped.length;
	const outDe: BriefFile[] = [];
	const outEn: BriefFile[] = [];
	const emitNums: number[] = [];
	for (const subset of grouped) {
		const partNum = emitNums.push(0);
		outDe.push(renderChunkForLocale(ctxDe, subset, partNum, totalParts, true));
		outEn.push(renderChunkForLocale(ctxEn, subset, partNum, totalParts, true));
	}

	const makeSingleIndex = (ctx: BriefLocaleCtx, chunks: readonly BriefFile[], enforce: boolean): BriefFile => {
		const b = copy[ctx.locale].briefs;
		const extra = extraIndexLines?.[ctx.locale] ?? [];
		const bodyLines = [
			`## ${b.splitIndexHeading}`,
			"",
			fill(b.splitIndexIntro, {
				count: formatCount(chunks.length, ctx.locale),
				limit: formatCount(ctx.maxChars, ctx.locale),
			}),
			"",
			...chunks.map((c) => `- ${c.promptLabel}: ${briefAbsUrl(ctx.site, c.path)}`),
			...(extra.length > 0 ? ["", ...extra] : []),
		];
		return wrapBriefFile(
			ctx,
			{ topic, part: baseParts[ctx.locale], ...metas[ctx.locale], bodyLines, isIndex: true },
			enforce,
		);
	};

	const singleIdxDe = makeSingleIndex(ctxDe, outDe, false);
	const singleIdxEn = makeSingleIndex(ctxEn, outEn, false);
	if (singleIdxDe.chars <= ctxDe.maxChars && singleIdxEn.chars <= ctxEn.maxChars) {
		return {
			de: [...outDe, singleIdxDe],
			en: [...outEn, singleIdxEn],
		};
	}

	// Paginate large split indexes (e.g. 90+ places) into aligned DE/EN sub-index
	// files under a compact root index so neither the root nor any sub-index ever
	// exceeds maxChars.
	interface IndexEntry {
		readonly partNum: number;
		readonly deLine: string;
		readonly enLine: string;
	}
	const entryNums: number[] = [];
	const entries: IndexEntry[] = outDe.map((deChunk, idx) => ({
		partNum: entryNums.push(0),
		deLine: `- ${deChunk.promptLabel}: ${briefAbsUrl(ctxDe.site, deChunk.path)}`,
		enLine: `- ${outEn[idx].promptLabel}: ${briefAbsUrl(ctxEn.site, outEn[idx].path)}`,
	}));

	const buildSubIndex = (
		ctx: BriefLocaleCtx,
		slice: readonly IndexEntry[],
		subNum: number,
		enforce: boolean,
	): BriefFile => {
		const b = copy[ctx.locale].briefs;
		const meta = metas[ctx.locale];
		const part = `${baseParts[ctx.locale]}-index-${subNum}`;
		const title = fill(b.splitIndexPartTitle, { title: meta.title, partNum: String(subNum) });
		const bodyLines = [
			`## ${b.splitIndexHeading}`,
			"",
			fill(b.splitIndexIntro, {
				count: formatCount(outDe.length, ctx.locale),
				limit: formatCount(ctx.maxChars, ctx.locale),
			}),
			"",
			...slice.map((e) => (ctx.locale === "de" ? e.deLine : e.enLine)),
		];
		return wrapBriefFile(
			ctx,
			{ topic, part, title, description: meta.description, promptLabel: title, bodyLines, isIndex: true },
			enforce,
		);
	};

	const subGroups: IndexEntry[][] = [];
	const subNums: number[] = [];
	let curEntries: IndexEntry[] = [];
	for (const entry of entries) {
		const trial = [...curEntries, entry];
		const probeSub = [...subNums, 0].length;
		const pDe = buildSubIndex(ctxDe, trial, probeSub, false);
		const pEn = buildSubIndex(ctxEn, trial, probeSub, false);
		if (curEntries.length > 0 && (pDe.chars > ctxDe.maxChars || pEn.chars > ctxEn.maxChars)) {
			subGroups.push(curEntries);
			subNums.push(0);
			curEntries = [entry];
		} else {
			curEntries = trial;
		}
	}
	if (curEntries.length > 0) subGroups.push(curEntries);

	const subFilesDe: BriefFile[] = [];
	const subFilesEn: BriefFile[] = [];
	const rootLinesDe: string[] = [];
	const rootLinesEn: string[] = [];
	const emitSubNums: number[] = [];
	for (const group of subGroups) {
		const subNum = emitSubNums.push(0);
		const fDe = buildSubIndex(ctxDe, group, subNum, true);
		const fEn = buildSubIndex(ctxEn, group, subNum, true);
		subFilesDe.push(fDe);
		subFilesEn.push(fEn);
		const first = String(group[0].partNum);
		const last = String(group.at(-1)?.partNum ?? group[0].partNum);
		rootLinesDe.push(
			`- ${fill(copy.de.briefs.splitIndexPageEntry, { partNum: String(subNum), first, last })}: ${briefAbsUrl(ctxDe.site, fDe.path)}`,
		);
		rootLinesEn.push(
			`- ${fill(copy.en.briefs.splitIndexPageEntry, { partNum: String(subNum), first, last })}: ${briefAbsUrl(ctxEn.site, fEn.path)}`,
		);
	}

	const makeRootIndex = (ctx: BriefLocaleCtx, pageLines: readonly string[]): BriefFile => {
		const b = copy[ctx.locale].briefs;
		const extra = extraIndexLines?.[ctx.locale] ?? [];
		const bodyLines = [
			`## ${b.splitIndexHeading}`,
			"",
			fill(b.splitIndexIntro, {
				count: formatCount(outDe.length, ctx.locale),
				limit: formatCount(ctx.maxChars, ctx.locale),
			}),
			"",
			...pageLines,
			...(extra.length > 0 ? ["", ...extra] : []),
		];
		return wrapBriefFile(
			ctx,
			{ topic, part: baseParts[ctx.locale], ...metas[ctx.locale], bodyLines, isIndex: true },
			true,
		);
	};

	return {
		de: [...outDe, makeRootIndex(ctxDe, rootLinesDe), ...subFilesDe],
		en: [...outEn, makeRootIndex(ctxEn, rootLinesEn), ...subFilesEn],
	};
}
