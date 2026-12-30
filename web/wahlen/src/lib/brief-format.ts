// Pure formatting, head-building and bilingual aligned splitting helpers for
// the plain-text AI brief files (/wahlen-kompakt.txt, /wahlen-<part>.txt and
// English twins). Performs zero arithmetic, zero sorting and zero mutation of
// API figures; guarantees German and English emit identical parts and splits.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type {
	Catalogue,
	ComingList,
	ContestResult,
	Council,
	DirectVotes,
	ElectionDetail,
	ElectionKind,
	ElectionReference,
	History,
	OptionResult,
	PlaceDetail,
	PlaceList,
	ReferenceContestResult,
	TurnoutHistory,
} from "./api/client.ts";
import { hasSummedValidVotes } from "./election-notes.ts";
import {
	formatCount,
	formatIsoDate,
	formatPercent,
	formatPoints,
	formatSharePercent,
	formatSignedCount,
} from "./format.ts";
import { type BriefTopicId, briefPartRoute } from "./routes.ts";

/** Hard character limit for every plain-text brief file. */
export const MAX_BRIEF_FILE_CHARS = 9_000;

/** Hard character limit for the shared head of every plain-text brief file. */
export const MAX_BRIEF_HEAD_CHARS = 900;

export interface BriefSharedInputs {
	readonly site: URL | string | undefined;
	readonly catalogue: Catalogue;
	readonly detailsBySlug: ReadonlyMap<string, ElectionDetail>;
	readonly placeList: PlaceList | null;
	readonly placesBySlug: ReadonlyMap<string, PlaceDetail>;
	readonly historiesByKind: ReadonlyMap<ElectionKind, History>;
	readonly turnoutHistory: TurnoutHistory;
	readonly council: Council | null;
	readonly coming: ComingList | null;
	readonly directVotes: DirectVotes | null;
	readonly maxChars?: number;
}

export interface BriefFile {
	readonly topic: BriefTopicId;
	readonly part: string;
	readonly path: string;
	readonly title: string;
	readonly promptLabel: string;
	readonly text: string;
	readonly chars: number;
	readonly headChars: number;
	readonly isIndex?: boolean;
}

export interface BriefLocaleCtx {
	readonly locale: Locale;
	readonly maxChars: number;
	readonly site: URL | string | undefined;
	readonly baseUrl: string;
	readonly releaseDate: string;
	readonly catalogue: Catalogue;
	readonly detailsBySlug: ReadonlyMap<string, ElectionDetail>;
	readonly placeList: PlaceList | null;
	readonly placesBySlug: ReadonlyMap<string, PlaceDetail>;
	readonly historiesByKind: ReadonlyMap<ElectionKind, History>;
	readonly turnoutHistory: TurnoutHistory;
	readonly council: Council | null;
	readonly coming: ComingList | null;
	readonly directVotes: DirectVotes | null;
}

export interface BilingualBlock {
	readonly label: Readonly<Record<Locale, string>>;
	readonly yearTag?: string;
	readonly lines: Readonly<Record<Locale, readonly string[]>>;
}

export interface TopicMeta {
	readonly title: string;
	readonly description: string;
	readonly promptLabel: string;
}

export interface SplitLabelStrategy {
	readonly formatDescription: (
		locale: Locale,
		subset: readonly BilingualBlock[],
		partNum: number,
		totalParts: number,
		joined: string,
	) => string;
	readonly formatPromptLabel: (locale: Locale, subset: readonly BilingualBlock[], joined: string) => string;
	readonly useYearRange?: boolean;
}

export function cleanBriefText(raw: string): string {
	return raw
		.replaceAll("\u00A0", " ")
		.replace(/[\r\n\t]+/g, " ")
		.replace(/\s+/g, " ")
		.trim();
}

export function briefCell(raw: string | null | undefined, fallback: string): string {
	const value = raw == null ? "" : cleanBriefText(raw).replaceAll("|", "/");
	return value || fallback;
}

export function renderBriefTable(
	headers: readonly string[],
	rows: readonly (readonly string[])[],
	fallback: string,
): string[] {
	const hs = headers.map((h) => briefCell(h, fallback));
	return [
		`|${hs.join("|")}|`,
		`|${hs.map(() => "-").join("|")}|`,
		...rows.map((r) => `|${hs.map((_, i) => briefCell(r[i], fallback)).join("|")}|`),
	];
}

export function briefAbsUrl(site: URL | string | undefined, pathname: string): string {
	return site ? new URL(pathname, site).href : pathname;
}

export function createLocaleCtx(shared: BriefSharedInputs, locale: Locale): BriefLocaleCtx {
	const baseUrl = shared.site ? new URL("/", shared.site).origin : "/";
	const releaseDateIso = shared.catalogue.release.released_at.slice(0, 10);
	return {
		locale,
		maxChars: shared.maxChars ?? MAX_BRIEF_FILE_CHARS,
		site: shared.site,
		baseUrl,
		releaseDate: formatIsoDate(releaseDateIso, locale),
		catalogue: shared.catalogue,
		detailsBySlug: shared.detailsBySlug,
		placeList: shared.placeList,
		placesBySlug: shared.placesBySlug,
		historiesByKind: shared.historiesByKind,
		turnoutHistory: shared.turnoutHistory,
		council: shared.council,
		coming: shared.coming,
		directVotes: shared.directVotes,
	};
}

function renderHeadText(ctx: BriefLocaleCtx, title: string, description: string): string {
	const b = copy[ctx.locale].briefs;
	const ruleNums: number[] = [];
	const meta = fill(b.headMeta, {
		municipality: ctx.catalogue.area.name,
		ars: ctx.catalogue.area.ars,
		releaseLabel: ctx.catalogue.release.label,
		releaseDate: ctx.releaseDate,
		baseUrl: ctx.baseUrl,
	});
	const titleLine = `# ${fill(b.headTitle, { municipality: ctx.catalogue.area.name, title })}`;
	const contentLine = fill(b.headContent, { description });
	const rules = b.headRules.map((rule) => `${ruleNums.push(0)}. ${rule}`);
	return [titleLine, "", meta, contentLine, "", b.headRulesHeading, ...rules, b.headTruncatedWarning].join("\n");
}

export function buildBriefHead(ctx: BriefLocaleCtx, routePath: string, title: string, description: string): string {
	const head = renderHeadText(ctx, title, description);
	if (head.length > MAX_BRIEF_HEAD_CHARS) {
		throw new Error(
			`Brief head for ${routePath} exceeds ${MAX_BRIEF_HEAD_CHARS} characters: ${head.length} characters.`,
		);
	}
	return head;
}

export function wrapBriefFile(
	ctx: BriefLocaleCtx,
	spec: {
		readonly topic: BriefTopicId;
		readonly part: string;
		readonly title: string;
		readonly description: string;
		readonly promptLabel: string;
		readonly bodyLines: readonly string[];
		readonly isIndex?: boolean;
	},
	enforce = true,
): BriefFile {
	const routePath = briefPartRoute(ctx.locale, spec.part);
	const head = buildBriefHead(ctx, routePath, spec.title, spec.description);
	const body = spec.bodyLines.join("\n").trim();
	const text = `${head}\n\n${body}\n\n${copy[ctx.locale].briefs.endOfFile}\n`;
	if (enforce && text.length > ctx.maxChars) {
		throw new Error(`Elections brief ${routePath} is ${text.length} characters (limit ${ctx.maxChars}).`);
	}
	const result: BriefFile = {
		path: routePath,
		topic: spec.topic,
		part: spec.part,
		title: spec.title,
		promptLabel: spec.promptLabel,
		chars: text.length,
		headChars: head.length,
		text,
		...(spec.isIndex ? { isIndex: true } : {}),
	};
	return result;
}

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

/**
 * Emit one file per language when both languages fit within `maxChars`; else
 * pack blocks with identical boundaries across German and English so both
 * languages always have the exact same parts and split chunks, plus a short
 * base index file at `<base>.txt` linking the numbered parts.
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

	const renderBody = (locale: Locale, subset: readonly BilingualBlock[], includePrefix: boolean): string[] => [
		...(includePrefix && prefixLines ? prefixLines[locale] : []),
		...subset.flatMap((blk) => blk.lines[locale]),
	];

	const singleDe = wrapBriefFile(
		ctxDe,
		{ topic, part: baseParts.de, ...metas.de, bodyLines: renderBody("de", blocks, true) },
		false,
	);
	const singleEn = wrapBriefFile(
		ctxEn,
		{ topic, part: baseParts.en, ...metas.en, bodyLines: renderBody("en", blocks, true) },
		false,
	);
	if (singleDe.chars <= ctxDe.maxChars && singleEn.chars <= ctxEn.maxChars) {
		return { de: [singleDe], en: [singleEn] };
	}

	if (blocks.length <= 1) {
		const offending = singleDe.chars > ctxDe.maxChars ? singleDe : singleEn;
		throw new Error(
			`Brief file ${offending.path} exceeds ${ctxDe.maxChars} characters: ${offending.chars} characters.`,
		);
	}

	const renderChunkForLocale = (
		ctx: BriefLocaleCtx,
		subset: readonly BilingualBlock[],
		partNum: number,
		totalParts: number,
		isFirstChunk: boolean,
		enforce: boolean,
	): BriefFile => {
		const b = copy[ctx.locale].briefs;
		const meta = metas[ctx.locale];
		const part = `${baseParts[ctx.locale]}-${partNum}`;
		const title = fill(b.splitTitle, { title: meta.title, partNum: String(partNum) });
		const routePath = briefPartRoute(ctx.locale, part);
		const labels = splitStrategy.useYearRange
			? [yearRangeLabel(subset) || subset.map((blk) => blk.label[ctx.locale]).join(", ")]
			: subset.map((blk) => blk.label[ctx.locale]);
		const description = fitSplitDescription(
			ctx,
			routePath,
			title,
			labels,
			(joined) => splitStrategy.formatDescription(ctx.locale, subset, partNum, totalParts, joined),
			meta.description,
		);
		const promptLabel = splitStrategy.formatPromptLabel(ctx.locale, subset, labels.join(", "));
		const chunkSpec = {
			part,
			topic,
			title,
			promptLabel,
			description,
			bodyLines: renderBody(ctx.locale, subset, isFirstChunk),
		};
		return wrapBriefFile(ctx, chunkSpec, enforce);
	};

	// First pass: greedy aligned packing using an upper-bound placeholder total ("99")
	// so part counts in the head never push a committed chunk over maxChars.
	const grouped: BilingualBlock[][] = [];
	const partNums: number[] = [];
	let current: BilingualBlock[] = [];
	for (const blk of blocks) {
		const candidate = [...current, blk];
		const probeNum = [...partNums, 0].length;
		const isFirst = grouped.length === 0;
		const probeDe = renderChunkForLocale(ctxDe, candidate, probeNum, 99, isFirst, false);
		const probeEn = renderChunkForLocale(ctxEn, candidate, probeNum, 99, isFirst, false);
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
		const isFirst = partNum === 1;
		outDe.push(renderChunkForLocale(ctxDe, subset, partNum, totalParts, isFirst, true));
		outEn.push(renderChunkForLocale(ctxEn, subset, partNum, totalParts, isFirst, true));
	}

	const makeIndex = (ctx: BriefLocaleCtx, chunks: readonly BriefFile[]): BriefFile => {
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
		return wrapBriefFile(ctx, { topic, part: baseParts[ctx.locale], ...metas[ctx.locale], bodyLines, isIndex: true });
	};

	return {
		de: [...outDe, makeIndex(ctxDe, outDe)],
		en: [...outEn, makeIndex(ctxEn, outEn)],
	};
}

/** Resolve matching reference-area contests on the exact same counting basis as `contest`. */
export function resolveMatchingReferences(
	references: readonly ElectionReference[],
	contest: ContestResult,
): readonly { readonly ref: ElectionReference; readonly refContest: ReferenceContestResult }[] {
	const basis = contest.turnout.basis;
	if (basis !== "all" && basis !== "ballot_box") return [];
	const out: { ref: ElectionReference; refContest: ReferenceContestResult }[] = [];
	for (const ref of references) {
		const pool = basis === "ballot_box" ? ref.ballot_box_result : ref.result;
		const match = pool.find((c) => c.kind === contest.kind);
		if (match) out.push({ ref, refContest: match });
	}
	return out;
}

/** Format a contest's turnout summary line without calculating or fabricating missing values. */
export function formatContestTurnoutLine(params: {
	readonly contest: ContestResult;
	readonly detail: ElectionDetail;
	readonly matchedRefs: readonly { readonly ref: ElectionReference; readonly refContest: ReferenceContestResult }[];
	readonly locale: Locale;
}): string {
	const { contest, detail, matchedRefs, locale } = params;
	const b = copy[locale].briefs;
	const to = contest.turnout;
	const turnoutPart =
		to.basis === "all" && to.turnout_percent !== null
			? fill(b.turnoutPartAll, { percent: cleanBriefText(formatPercent(to.turnout_percent, locale)) })
			: (to.basis === "ballot_box" || to.basis === "without_postal") && to.ballot_box_percent != null
				? fill(b.turnoutPartBallotBox, { percent: cleanBriefText(formatPercent(to.ballot_box_percent, locale)) })
				: b.turnoutPartNone;

	const validStr =
		to.valid !== null
			? `${cleanBriefText(formatCount(to.valid, locale))}${hasSummedValidVotes(detail) ? b.validSummedTag : ""}`
			: b.dash;

	const parts: string[] = [
		fill(b.turnoutFactLine, {
			entitled: cleanBriefText(formatCount(to.entitled, locale)),
			voters: cleanBriefText(formatCount(to.voters, locale)),
			turnoutPart,
			valid: validStr,
			invalid: cleanBriefText(formatCount(to.invalid, locale)),
		}),
	];

	if (to.with_card_percent !== null && to.with_card !== null) {
		parts.push(
			fill(b.withCardPart, {
				percent: cleanBriefText(formatPercent(to.with_card_percent, locale)),
				count: cleanBriefText(formatCount(to.with_card, locale)),
			}),
		);
	} else if (to.with_card_percent !== null) {
		parts.push(fill(b.withCardPercentOnly, { percent: cleanBriefText(formatPercent(to.with_card_percent, locale)) }));
	} else if (to.with_card !== null) {
		parts.push(fill(b.withCardCountOnly, { count: cleanBriefText(formatCount(to.with_card, locale)) }));
	}

	for (const { ref, refContest } of matchedRefs) {
		const refPct =
			to.basis === "ballot_box" ? (refContest.turnout.ballot_box_percent ?? null) : refContest.turnout.turnout_percent;
		if (refPct !== null) {
			parts.push(
				fill(b.refTurnoutPart, {
					area: ref.area.name[locale],
					percent: cleanBriefText(formatPercent(refPct, locale)),
				}),
			);
		}
	}

	return parts.join(" · ");
}

/** Format one option's change against the previous election directly from `opt.comparison`. */
export function formatOptionChangeCell(opt: OptionResult, locale: Locale): string {
	const cmp = opt.comparison;
	if (cmp.points !== null && cmp.votes !== null) {
		return `${cleanBriefText(formatPoints(cmp.points, locale))} (${cleanBriefText(formatSignedCount(cmp.votes, locale))})`;
	}
	if (cmp.points !== null) return cleanBriefText(formatPoints(cmp.points, locale));
	if (cmp.votes !== null) return cleanBriefText(formatSignedCount(cmp.votes, locale));
	return copy[locale].briefs.dash;
}

/** Format one option's reference-area share on the same counting basis (naming alliances like CDU/CSU). */
export function formatOptionReferenceCell(
	opt: OptionResult,
	areaKey: string,
	refContest: ReferenceContestResult,
	locale: Locale,
): string {
	const dash = copy[locale].briefs.dash;
	const ownShort = opt.printed_short ?? opt.printed_name;
	const against = opt.against?.find((a) => a.area_key === areaKey);
	const direct = opt.party_key ? refContest.options.find((ro) => ro.party_key === opt.party_key) : undefined;
	const aliasName = against?.name ?? direct?.printed_short ?? null;
	const aliasOpt = aliasName ? refContest.options.find((ro) => ro.printed_short === aliasName) : undefined;
	const share = against?.share_percent ?? direct?.share_percent ?? aliasOpt?.share_percent ?? null;
	const votes = direct?.votes ?? aliasOpt?.votes ?? null;
	if (share === null) return dash;
	const shareText = cleanBriefText(formatSharePercent(share, votes, locale));
	return aliasName && aliasName !== ownShort ? `${shareText} (${aliasName})` : shareText;
}
