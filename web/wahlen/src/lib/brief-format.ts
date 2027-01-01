// Pure formatting and head-building helpers for the plain-text AI brief files
// (/wahlen-kompakt.txt, /wahlen-<part>.txt and English twins). Performs zero
// arithmetic, zero sorting and zero mutation of API figures.

import type { Locale } from "web-shared/locales";
import { fill } from "web-shared/text";
import { copy } from "../copy/index.ts";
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
	Turnout,
	TurnoutHistory,
} from "./api/client.ts";
import { withoutRepeatedSentences } from "./counting-basis.ts";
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
import { isNewPartyReason } from "./series-tables.ts";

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
	readonly itemKeys?: readonly string[];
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
	readonly itemKeys?: readonly string[];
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

export function renderHeadText(ctx: BriefLocaleCtx, title: string, description: string, compactMeta = false): string {
	const b = copy[ctx.locale].briefs;
	const ruleNums: number[] = [];
	const meta = fill(compactMeta ? b.headMetaShort : b.headMeta, {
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
	let head = renderHeadText(ctx, title, description, false);
	if (head.length > MAX_BRIEF_HEAD_CHARS) {
		head = renderHeadText(ctx, title, description, true);
	}
	if (head.length > MAX_BRIEF_HEAD_CHARS && description !== title) {
		head = renderHeadText(ctx, title, title, true);
	}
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
		readonly itemKeys?: readonly string[];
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
	return {
		path: routePath,
		topic: spec.topic,
		part: spec.part,
		title: spec.title,
		promptLabel: spec.promptLabel,
		chars: text.length,
		headChars: head.length,
		text,
		...(spec.isIndex ? { isIndex: true } : {}),
		...(spec.itemKeys && spec.itemKeys.length > 0 ? { itemKeys: spec.itemKeys } : {}),
	};
}

export interface MatchedReference {
	readonly ref: ElectionReference;
	readonly refContest: ReferenceContestResult;
	readonly sameBasis: boolean;
}

/** Resolve reference-area contests: same counting basis, or official ``all`` shares beside ``without_postal``. */
export function resolveMatchingReferences(
	references: readonly ElectionReference[],
	contest: ContestResult,
): readonly MatchedReference[] {
	const basis = contest.turnout.basis;
	if (basis === "all" || basis === "ballot_box") {
		const out: MatchedReference[] = [];
		for (const ref of references) {
			const pool = basis === "ballot_box" ? ref.ballot_box_result : ref.result;
			const match = pool.find((c) => c.kind === contest.kind);
			if (match) out.push({ ref, refContest: match, sameBasis: true });
		}
		return out;
	}
	if (basis === "without_postal") {
		const out: MatchedReference[] = [];
		for (const ref of references) {
			const match = ref.result.find((c) => c.kind === contest.kind && c.turnout.basis === "all");
			const hasShare = contest.options.some((o) =>
				o.against?.some((a) => a.area_key === ref.area.key && a.share_percent !== null),
			);
			if (match && hasShare) out.push({ ref, refContest: match, sameBasis: false });
		}
		return out;
	}
	return [];
}

/** Format a contest's turnout summary line without calculating or fabricating missing values. */
export function formatContestTurnoutLine(params: {
	readonly contest: ContestResult;
	readonly detail: ElectionDetail;
	readonly matchedRefs: readonly MatchedReference[];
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

	for (const { ref, refContest, sameBasis } of matchedRefs) {
		if (!sameBasis) continue;
		const isBallotBox = to.basis === "ballot_box";
		const refPct = isBallotBox ? (refContest.turnout.ballot_box_percent ?? null) : refContest.turnout.turnout_percent;
		if (refPct !== null) {
			parts.push(
				fill(isBallotBox ? b.refTurnoutBallotBoxPart : b.refTurnoutPart, {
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
	if (isNewPartyReason(cmp.reason)) return copy[locale].findings.rows.newWord;
	if (cmp.reason) return copy[locale].briefs.notComparableCell;
	return copy[locale].briefs.dash;
}

/** Format one option's reference-area share on the same counting basis (naming alliances where present). */
export function formatOptionReferenceCell(
	opt: OptionResult,
	areaKey: string,
	refContest: ReferenceContestResult,
	locale: Locale,
): string {
	const dash = copy[locale].briefs.dash;
	const ownShort = opt.printed_short ?? opt.printed_name;
	const against = opt.against?.find((a) => a.area_key === areaKey);
	if (against && against.share_percent === null) {
		return against.reason ? copy[locale].briefs.notComparableCell : dash;
	}
	const direct = opt.party_key ? refContest.options.find((ro) => ro.party_key === opt.party_key) : undefined;
	const aliasName = against?.name ?? direct?.printed_short ?? null;
	const aliasOpt = aliasName ? refContest.options.find((ro) => ro.printed_short === aliasName) : undefined;
	const share = against?.share_percent ?? direct?.share_percent ?? aliasOpt?.share_percent ?? null;
	const votes = direct?.votes ?? aliasOpt?.votes ?? null;
	if (share === null) return dash;
	const shareText = cleanBriefText(formatSharePercent(share, votes, locale));
	return aliasName && aliasName !== ownShort ? `${shareText} (${aliasName})` : shareText;
}

/**
 * Return true when the answer's structured fields guarantee that a printed
 * reference-area different-basis reason already states that this side counts
 * without postal votes (never inspecting finished sentence text).
 *
 * Specifically: this contest has basis `without_postal` with no explicit
 * `turnout_reason`, and at least one reference area carries an `all`-basis
 * contest of the same kind beside an option `against` entry with a reference
 * `share_percent`, `points === null`, and a non-null `reason`. When the fields
 * cannot guarantee the reason covers this side (such as `ballot_box` or a
 * reference-side mixed-postal refusal with `share_percent === null`), return
 * `false` so the portal's own note stays printed.
 */
export function referenceBasisCoversOwnWithoutPostal(
	contest: ContestResult,
	references: readonly ElectionReference[],
): boolean {
	if (contest.turnout.basis !== "without_postal" || contest.turnout.turnout_reason) {
		return false;
	}
	for (const ref of references) {
		const refAll = ref.result.find((c) => c.kind === contest.kind && c.turnout.basis === "all");
		if (!refAll) continue;
		const hasDifferentBasisReason = contest.options.some((opt) =>
			opt.against?.some(
				(ag) => ag.area_key === ref.area.key && ag.share_percent !== null && ag.points === null && ag.reason !== null,
			),
		);
		if (hasDifferentBasisReason) return true;
	}
	return false;
}

/** Return the page's sentence when turnout is withheld by its counting basis (and no figure or explicit reason is set). */
export function turnoutBasisWithheldReason(to: Turnout, locale: Locale): string | null {
	const hasFigure =
		(to.basis === "all" && to.turnout_percent !== null) ||
		((to.basis === "ballot_box" || to.basis === "without_postal") && to.ballot_box_percent != null);
	if (hasFigure || to.turnout_reason) return null;
	const tr = copy[locale].findings.trends;
	if (to.basis === "unknown") return tr.turnoutMissingUnknown;
	if (to.basis === "without_postal" || to.basis === "ballot_box") return tr.turnoutMissingWithoutPostal;
	return null;
}

/** Collect refused reference-area reasons for one contest, naming both compared areas. */
export function collectAgainstReasons(params: {
	readonly contest: ContestResult;
	readonly detail: ElectionDetail;
	readonly matchedRefs: readonly { readonly ref: ElectionReference; readonly sameBasis?: boolean }[];
	readonly areaName: string;
	readonly locale: Locale;
	readonly extraAreas?: ReadonlyMap<string, string>;
	readonly matchedExtraAreas?: ReadonlyMap<string, string>;
}): readonly string[] {
	const { contest, detail, matchedRefs, areaName, locale, extraAreas, matchedExtraAreas } = params;
	const matchedNames = new Map<string, string>(
		matchedRefs.filter((m) => m.sameBasis !== false).map((m) => [m.ref.area.key, m.ref.area.name[locale]]),
	);
	const printedRefReasonByKey = new Map<string, string>(
		matchedRefs.filter((m) => m.ref.reason).map((m) => [m.ref.area.key, cleanBriefText(m.ref.reason?.[locale] ?? "")]),
	);
	for (const [k, v] of matchedExtraAreas ?? []) matchedNames.set(k, v);
	const allRefNames = new Map<string, string>(detail.references.map((r) => [r.area.key, r.area.name[locale]]));
	for (const [k, v] of extraAreas ?? []) allRefNames.set(k, v);
	const out: string[] = [];
	const seenUnmatched = new Set<string>();
	const groupedMatched = new Map<
		string,
		{ readonly area: string; readonly reason: string; readonly parties: string[] }
	>();
	const b = copy[locale].briefs;

	for (const opt of contest.options) {
		const optName = opt.printed_short ?? opt.printed_name;
		for (const ag of opt.against ?? []) {
			if (!ag.reason || ag.points !== null) continue;
			const rawText = cleanBriefText(ag.reason[locale]);
			if (!rawText) continue;
			const matchedAreaName = matchedNames.get(ag.area_key);
			if (matchedAreaName) {
				const groupKey = `${ag.area_key}|${rawText}`;
				const entry = groupedMatched.get(groupKey) ?? { area: matchedAreaName, reason: rawText, parties: [] };
				if (!entry.parties.includes(optName)) entry.parties.push(optName);
				groupedMatched.set(groupKey, entry);
			} else {
				const printedRefReason = printedRefReasonByKey.get(ag.area_key) ?? "";
				const text = withoutRepeatedSentences(rawText, printedRefReason);
				const refAreaName = allRefNames.get(ag.area_key);
				const dedupKey = `${ag.area_key}|${text}`;
				if (!seenUnmatched.has(dedupKey)) {
					seenUnmatched.add(dedupKey);
					out.push(
						refAreaName
							? fill(b.refUnmatchedReasonLine, { municipality: areaName, area: refAreaName, reason: text })
							: text,
					);
				}
			}
		}
	}

	const anyMatchedKeys = new Set(matchedRefs.map((m) => m.ref.area.key));
	for (const ref of detail.references) {
		if (anyMatchedKeys.has(ref.area.key) || !ref.reason) continue;
		const text = cleanBriefText(ref.reason[locale]);
		const dedupKey = `${ref.area.key}|${text}`;
		if (text && !seenUnmatched.has(dedupKey)) {
			seenUnmatched.add(dedupKey);
			out.push(fill(b.refUnmatchedReasonLine, { municipality: areaName, area: ref.area.name[locale], reason: text }));
		}
	}

	for (const item of groupedMatched.values()) {
		out.push(
			fill(b.refReasonLine, {
				municipality: areaName,
				area: item.area,
				parties: item.parties.join(", "),
				reason: item.reason,
			}),
		);
	}
	return out;
}
