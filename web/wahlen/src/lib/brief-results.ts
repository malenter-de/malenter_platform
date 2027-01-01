// Pure result-section renderers for the plain-text AI brief files:
// per-kind election results and per-place latest results.
// Emits every option (never folding below-threshold parties), labels every
// contest vote kind on multi-contest elections/places, marks whole reference
// areas clearly, prints references_reason when absent, and performs zero
// arithmetic or sorting.

import type { Locale } from "web-shared/locales";
import { fill } from "web-shared/text";
import { copy } from "../copy/index.ts";
import type { ContestResult, ElectionDetail, ElectionKind, ElectionRef, History, PlaceResult } from "./api/client.ts";
import {
	type BilingualBlock,
	type BriefFile,
	type BriefLocaleCtx,
	cleanBriefText,
	collectAgainstReasons,
	formatContestTurnoutLine,
	formatOptionChangeCell,
	formatOptionReferenceCell,
	referenceBasisCoversOwnWithoutPostal,
	renderBriefTable,
	resolveMatchingReferences,
	type TopicMeta,
	turnoutBasisWithheldReason,
} from "./brief-format.ts";
import { buildBilingualSplittableFiles } from "./brief-split.ts";
import { formatSeatGroupWords } from "./council-models.ts";
import { buildVanishedSentence, resolveComparisonRefLabel } from "./finding-sentences.ts";
import {
	formatCount,
	formatGapPeriod,
	formatIsoDate,
	formatSharePercent,
	isoYear,
	readableUnitNumber,
} from "./format.ts";
import {
	briefFixedPart,
	briefKindPart,
	contestDisplayLabel,
	electionContestPath,
	electionPath,
	pickLeadingContestIndex,
	placePath,
	publishedElectionKinds,
} from "./routes.ts";
import { gapMissingLabel, optionLookupKey } from "./view-models.ts";

function resolveContestComparedSlug(contest: ContestResult): string | null {
	if (contest.findings?.compared_with) return contest.findings.compared_with;
	const slugs = new Set<string>();
	for (const opt of contest.options) {
		if ((opt.comparison.points !== null || opt.comparison.votes !== null) && opt.comparison.with) {
			slugs.add(opt.comparison.with);
		}
	}
	return slugs.size === 1 ? [...slugs][0] : null;
}

function renderContestLines(params: {
	readonly contest: ContestResult;
	readonly contestIdx: number;
	readonly detail: ElectionDetail;
	readonly elections: readonly ElectionRef[];
	readonly locale: Locale;
}): string[] {
	const { contest, contestIdx, detail, elections, locale } = params;
	const t = copy[locale];
	const b = t.briefs;
	const lines: string[] = [];

	if (detail.result.length > 1) {
		const label = contestDisplayLabel(detail.result, contestIdx, locale);
		const cPath = electionContestPath(locale, detail.election.slug, detail.result, contestIdx);
		lines.push(`### ${label} · ${cPath}`);
	}

	const matchedRefs = resolveMatchingReferences(detail.references, contest);
	lines.push(fill(b.basisPrefix, { basis: t.basisShort[contest.turnout.basis] }));
	if (contest.votes_per_voter !== null && contest.votes_per_voter > 1) {
		lines.push(fill(t.election.votesPerVoterNote, { count: formatCount(contest.votes_per_voter, locale) }));
	}
	lines.push(formatContestTurnoutLine({ contest, detail, matchedRefs, locale }));
	if (contest.turnout.turnout_reason) {
		lines.push(cleanBriefText(contest.turnout.turnout_reason[locale]));
	} else if (!referenceBasisCoversOwnWithoutPostal(contest, detail.references)) {
		const withheldWhy = turnoutBasisWithheldReason(contest.turnout, locale);
		if (withheldWhy) lines.push(withheldWhy);
	}

	const hasAnyChange = contest.options.some((o) => o.comparison.points !== null || o.comparison.votes !== null);
	const comparedSlug = hasAnyChange ? resolveContestComparedSlug(contest) : null;
	const comparedRefLabel = comparedSlug
		? resolveComparisonRefLabel(comparedSlug, detail.election.date, elections, locale)
		: null;
	const changeColHeader = comparedRefLabel ? fill(b.colChangeSince, { ref: comparedRefLabel }) : b.colChange;
	const headers = [
		b.colParty,
		b.colShare,
		b.colVotes,
		...(hasAnyChange ? [changeColHeader] : []),
		...matchedRefs.map((m) => fill(b.refColumnHeader, { area: m.ref.area.name[locale] })),
	];

	// Emit every option in the contest (never fold/hide below-threshold parties in plain-text briefs).
	const rows: string[][] = contest.options.map((opt) => {
		const name = opt.printed_short ?? opt.printed_name;
		const share = cleanBriefText(formatSharePercent(opt.share_percent, opt.votes, locale));
		const votes = cleanBriefText(formatCount(opt.votes, locale));
		return [
			name,
			share,
			votes,
			...(hasAnyChange ? [formatOptionChangeCell(opt, locale)] : []),
			...matchedRefs.map((m) => formatOptionReferenceCell(opt, m.ref.area.key, m.refContest, locale)),
		];
	});

	if (rows.length > 0) {
		lines.push(...renderBriefTable(headers, rows, b.dash));
	}

	if (hasAnyChange) {
		const reasonsByText = new Map<string, string[]>();
		for (const opt of contest.options) {
			if (opt.comparison.points !== null || !opt.comparison.reason) continue;
			const text = cleanBriefText(opt.comparison.reason[locale]);
			if (!text) continue;
			const list = reasonsByText.get(text) ?? [];
			const name = opt.printed_short ?? opt.printed_name;
			if (!list.includes(name)) list.push(name);
			reasonsByText.set(text, list);
		}
		for (const [reason, parties] of reasonsByText.entries()) {
			lines.push(fill(b.changeReasonLine, { parties: parties.join(", "), reason }));
		}
	} else {
		const seenReasons = new Set<string>();
		for (const opt of contest.options) {
			if (!opt.comparison.reason) continue;
			const text = cleanBriefText(opt.comparison.reason[locale]);
			if (text && !seenReasons.has(text)) {
				seenReasons.add(text);
				lines.push(fill(b.noComparisonNote, { reason: text }));
			}
		}
	}

	if (contest.findings && contest.findings.gone.length > 0) {
		const refLabel = resolveComparisonRefLabel(contest.findings.compared_with, detail.election.date, elections, locale);
		const vanished = buildVanishedSentence({ gone: contest.findings.gone, refLabel, locale });
		if (vanished) lines.push(cleanBriefText(vanished.plainText));
	}

	for (const { ref, sameBasis } of matchedRefs) {
		lines.push(fill(sameBasis ? b.refColumnNote : b.refColumnDifferentBasisNote, { area: ref.area.name[locale] }));
		if (ref.reason) lines.push(cleanBriefText(ref.reason[locale]));
	}
	if (matchedRefs.length === 0 && detail.references_reason) {
		lines.push(cleanBriefText(detail.references_reason[locale]));
	}
	for (const agReason of collectAgainstReasons({
		contest,
		detail,
		matchedRefs,
		areaName: detail.area.name,
		locale,
	})) {
		lines.push(agReason);
	}

	return lines;
}

function renderOneElectionBlock(
	detail: ElectionDetail,
	elections: readonly ElectionRef[],
	locale: Locale,
): readonly string[] {
	const t = copy[locale];
	const b = t.briefs;
	const ref = detail.election;
	const statusTag = ref.result_status !== "final" ? ` · ${t.status[ref.result_status]}` : "";
	const covTag = ref.coverage === "seats_only" || ref.coverage === "share_only" ? ` · ${t.coverage[ref.coverage]}` : "";
	const lines: string[] = [
		`## ${ref.title[locale]} (${formatIsoDate(ref.date, locale)})${statusTag}${covTag} · ${electionPath(locale, ref.slug)}`,
	];

	if (detail.result.length > 0) {
		const leadIdx = pickLeadingContestIndex(detail.result);
		const ordered: { contest: ContestResult; idx: number }[] = [
			{ contest: detail.result[leadIdx], idx: leadIdx },
			...detail.result.map((contest, idx) => ({ contest, idx })).filter((item) => item.idx !== leadIdx),
		];
		for (const item of ordered) {
			lines.push(...renderContestLines({ contest: item.contest, contestIdx: item.idx, detail, elections, locale }));
		}
	} else if (!detail.seats) {
		lines.push(t.election.methodNoFiguresNote);
	}

	if (detail.seats) {
		const groupsText = detail.seats.groups.map((g) => formatSeatGroupWords(g, locale)).join(", ");
		lines.push(
			fill(b.seatsLine, {
				total: formatCount(detail.seats.total, locale),
				majority: formatCount(detail.seats.majority, locale),
				groups: groupsText,
			}),
		);
	}

	for (const note of detail.notes ?? []) {
		lines.push(cleanBriefText(note[locale]));
	}

	lines.push("");
	return lines;
}

/** Render one brief file (or year-split files + index) for one election kind. */
export function renderKindBriefFiles(
	ctxDe: BriefLocaleCtx,
	ctxEn: BriefLocaleCtx,
	kind: ElectionKind,
): { readonly de: BriefFile[]; readonly en: BriefFile[] } {
	const elections = ctxDe.catalogue.elections.filter((e) => e.kind === kind);
	const blocks: BilingualBlock[] = [];

	for (const ref of elections) {
		const detail = ctxDe.detailsBySlug.get(ref.slug);
		if (!detail) continue;
		blocks.push({
			label: { de: ref.title.de, en: ref.title.en },
			yearTag: isoYear(ref.date),
			itemKeys: [ref.slug],
			lines: {
				de: renderOneElectionBlock(detail, ctxDe.catalogue.elections, "de"),
				en: renderOneElectionBlock(detail, ctxEn.catalogue.elections, "en"),
			},
		});
	}

	const kindGaps = ctxDe.catalogue.gaps.filter((g) => g.kind === kind);
	if (kindGaps.length > 0) {
		const makeGapsBlock = (locale: Locale): string[] => {
			const b = copy[locale].briefs;
			return [
				`## ${b.secGapsHeading}`,
				...kindGaps.map(
					(g) =>
						`- ${fill(b.gapLine, {
							kind: copy[locale].kinds[g.kind],
							period: formatGapPeriod(g.from, g.to, locale),
							missing: gapMissingLabel(g.kind, g.missing, locale),
							note: cleanBriefText(g.note[locale]),
						})}`,
				),
				"",
			];
		};
		blocks.push({
			label: { de: copy.de.briefs.overviewSecGaps, en: copy.en.briefs.overviewSecGaps },
			lines: { de: makeGapsBlock("de"), en: makeGapsBlock("en") },
		});
	}

	const makePrefix = (locale: Locale, history?: History): readonly string[] => {
		const notes = (history?.notes ?? []).map((n) => cleanBriefText(n[locale]));
		return [copy[locale].briefs.missingLegend, ...notes, ""];
	};

	const makeMeta = (locale: Locale): TopicMeta => {
		const t = copy[locale];
		return {
			title: fill(t.briefs.kindTitle, { kind: t.kinds[kind] }),
			description: fill(t.briefs.kindDescription, { kindPlural: t.kindsPlural[kind] }),
			promptLabel: fill(t.briefs.kindPromptLabel, { kind: t.kinds[kind] }),
		};
	};

	return buildBilingualSplittableFiles({
		ctxDe,
		ctxEn,
		topic: `kind:${kind}`,
		baseParts: { de: briefKindPart("de", kind), en: briefKindPart("en", kind) },
		metas: { de: makeMeta("de"), en: makeMeta("en") },
		blocks,
		prefixLines: {
			de: makePrefix("de", ctxDe.historiesByKind.get(kind)),
			en: makePrefix("en", ctxEn.historiesByKind.get(kind)),
		},
		splitStrategy: {
			useYearRange: true,
			formatDescription: (locale, subset, partNum, totalParts, range) => {
				const b = copy[locale].briefs;
				const hasYears = subset.some((blk) => Boolean(blk.yearTag));
				const hasGaps = subset.some((blk) => !blk.yearTag);
				if (!hasYears) {
					return fill(b.splitDescriptionKindGaps, {
						kind: copy[locale].kinds[kind],
						partNum: String(partNum),
						total: String(totalParts),
					});
				}
				const rangeLabel = hasGaps ? fill(b.splitYearsWithGaps, { range }) : range;
				return fill(b.splitDescriptionYears, {
					kind: copy[locale].kinds[kind],
					range: rangeLabel,
					partNum: String(partNum),
					total: String(totalParts),
				});
			},
			formatPromptLabel: (locale, subset, range) => {
				const b = copy[locale].briefs;
				const hasYears = subset.some((blk) => Boolean(blk.yearTag));
				const hasGaps = subset.some((blk) => !blk.yearTag);
				const labelRange = !hasYears ? b.overviewSecGaps : hasGaps ? fill(b.splitYearsWithGaps, { range }) : range;
				return fill(b.splitPromptYears, { kind: copy[locale].kinds[kind], range: labelRange });
			},
		},
	});
}

function findLatestElectionForPlaceKind(
	ctx: BriefLocaleCtx,
	placeSlug: string,
	kind: ElectionKind,
): { readonly detail: ElectionDetail; readonly placeResult: PlaceResult } | null {
	for (const ref of ctx.catalogue.elections) {
		if (ref.kind !== kind) continue;
		const detail = ctx.detailsBySlug.get(ref.slug);
		if (!detail) continue;
		const placeResult = detail.places.find((p) => p.slug === placeSlug);
		if (placeResult?.contests.some((c) => c.options.length > 0)) {
			return { detail, placeResult };
		}
	}
	return null;
}

function renderPlaceContestSection(params: {
	readonly ctx: BriefLocaleCtx;
	readonly detail: ElectionDetail;
	readonly placeResult: PlaceResult;
	readonly placeContest: ContestResult;
	readonly contestIdx: number;
	readonly titleText: string;
}): readonly string[] {
	const { ctx, detail, placeResult, placeContest, contestIdx, titleText } = params;
	const { locale, catalogue } = ctx;
	const t = copy[locale];
	const b = t.briefs;
	const lines: string[] = [];

	const multiContest = detail.result.length > 1 || placeResult.contests.length > 1;
	const contestLabel = multiContest ? contestDisplayLabel(placeResult.contests, contestIdx, locale) : null;
	const heading = contestLabel
		? `### ${titleText} – ${contestLabel} · ${t.basisShort[placeContest.turnout.basis]}`
		: `### ${titleText} · ${t.basisShort[placeContest.turnout.basis]}`;
	lines.push(heading);

	const muniPool = placeContest.turnout.basis === "ballot_box" ? detail.ballot_box_result : detail.result;
	const muniMatch = muniPool.find((c) => c.kind === placeContest.kind) ?? null;
	const allOptionsRefuseMuni =
		placeContest.options.length > 0 &&
		placeContest.options.every((opt) => {
			const ag = opt.against?.find((a) => a.area_key === catalogue.area.ars);
			return Boolean(ag && ag.share_percent === null && ag.reason);
		});
	const municipalityContest =
		placeContest.turnout.basis !== "unknown" &&
		!allOptionsRefuseMuni &&
		muniMatch &&
		muniMatch.turnout.basis === placeContest.turnout.basis
			? muniMatch
			: null;
	const matchedRefs = resolveMatchingReferences(detail.references, placeContest);

	lines.push(formatContestTurnoutLine({ contest: placeContest, detail, matchedRefs, locale }));
	if (placeContest.votes_per_voter !== null && placeContest.votes_per_voter > 1) {
		lines.push(fill(t.election.votesPerVoterNote, { count: formatCount(placeContest.votes_per_voter, locale) }));
	}
	if (placeContest.turnout.turnout_reason) {
		lines.push(cleanBriefText(placeContest.turnout.turnout_reason[locale]));
	} else if (!referenceBasisCoversOwnWithoutPostal(placeContest, detail.references)) {
		const withheldWhy = turnoutBasisWithheldReason(placeContest.turnout, locale);
		if (withheldWhy) lines.push(withheldWhy);
	}

	const muniCol = municipalityContest
		? `${catalogue.area.name} (${t.basisShort[municipalityContest.turnout.basis]})`
		: null;
	const muniByKey = new Map((municipalityContest?.options ?? []).map((o) => [optionLookupKey(o), o]));

	const headers = [
		b.colParty,
		b.colShare,
		b.colVotes,
		...(muniCol ? [muniCol] : []),
		...matchedRefs.map((m) => fill(b.refColumnHeader, { area: m.ref.area.name[locale] })),
	];

	// Emit every option for the place (never fold/hide below-threshold parties).
	const rows: string[][] = placeContest.options.map((opt) => {
		const name = opt.printed_short ?? opt.printed_name;
		const share = cleanBriefText(formatSharePercent(opt.share_percent, opt.votes, locale));
		const votes = cleanBriefText(formatCount(opt.votes, locale));
		const muniMatchOpt = muniByKey.get(optionLookupKey(opt));
		const muniAgainst = opt.against?.find((a) => a.area_key === catalogue.area.ars);
		const muniCell =
			muniAgainst && muniAgainst.share_percent === null
				? muniAgainst.reason
					? b.notComparableCell
					: b.dash
				: cleanBriefText(
						formatSharePercent(
							muniAgainst ? muniAgainst.share_percent : (muniMatchOpt?.share_percent ?? null),
							muniMatchOpt?.votes ?? null,
							locale,
						),
					);
		return [
			name,
			share,
			votes,
			...(muniCol ? [muniCell] : []),
			...matchedRefs.map((m) => formatOptionReferenceCell(opt, m.ref.area.key, m.refContest, locale)),
		];
	});

	if (rows.length > 0) lines.push(...renderBriefTable(headers, rows, b.dash));

	for (const { ref, sameBasis } of matchedRefs) {
		lines.push(fill(sameBasis ? b.refColumnNote : b.refColumnDifferentBasisNote, { area: ref.area.name[locale] }));
		if (ref.reason) lines.push(cleanBriefText(ref.reason[locale]));
	}
	if (matchedRefs.length === 0 && detail.references_reason) {
		lines.push(cleanBriefText(detail.references_reason[locale]));
	}
	const muniAreaMap = new Map([[catalogue.area.ars, catalogue.area.name]]);
	for (const agReason of collectAgainstReasons({
		contest: placeContest,
		detail,
		matchedRefs,
		areaName: placeResult.name,
		locale,
		extraAreas: muniAreaMap,
		...(muniCol ? { matchedExtraAreas: muniAreaMap } : {}),
	})) {
		lines.push(agReason);
	}

	return lines;
}

function renderOnePlaceLines(ctx: BriefLocaleCtx, placeSlug: string): readonly string[] {
	const { locale, catalogue, placeList, placesBySlug } = ctx;
	const t = copy[locale];
	const b = t.briefs;
	const entry = placeList?.places.find((p) => p.slug === placeSlug);
	const placeDetail = placesBySlug.get(placeSlug);
	if (!entry || !placeDetail) return [];

	const latestMem = entry.membership.at(-1);
	const districtsText = (latestMem?.unit_numbers ?? []).map(readableUnitNumber).join(", ") || b.dash;
	const entitledRef = catalogue.elections.find((e) => e.slug === entry.entitled_in);
	const entitledYear = entitledRef ? isoYear(entitledRef.date) : entry.entitled_in;

	const lines: string[] = [
		`## ${entry.name} · ${placePath(locale, entry.slug)}`,
		fill(b.placeEntitledLine, {
			entitled: cleanBriefText(formatCount(entry.entitled, locale)),
			year: entitledYear,
			districts: districtsText,
		}),
	];

	const kinds = publishedElectionKinds(catalogue);
	let renderedAny = false;
	for (const kind of kinds) {
		const found = findLatestElectionForPlaceKind(ctx, placeSlug, kind);
		if (!found) continue;
		renderedAny = true;

		const { detail, placeResult } = found;
		const yearStr = isoYear(detail.election.date);
		const titleText = detail.election.title[locale].includes(yearStr)
			? detail.election.title[locale]
			: `${detail.election.title[locale]} (${yearStr})`;

		const leadIdx = pickLeadingContestIndex(placeResult.contests);
		const orderedContests: { readonly contest: ContestResult; readonly idx: number }[] = [
			{ contest: placeResult.contests[leadIdx], idx: leadIdx },
			...placeResult.contests.map((contest, idx) => ({ contest, idx })).filter((item) => item.idx !== leadIdx),
		];
		const newest = catalogue.elections.find((e) => e.kind === kind);
		if (newest && newest.slug !== detail.election.slug) {
			lines.push(fill(b.placeNewerWithoutResult, { newer: newest.title[locale], shown: titleText }));
		}
		const renderedKinds = new Set<ContestResult["kind"]>();
		for (const item of orderedContests) {
			if (item.contest.options.length === 0) continue;
			renderedKinds.add(item.contest.kind);
			lines.push(
				...renderPlaceContestSection({
					ctx,
					detail,
					placeResult,
					placeContest: item.contest,
					contestIdx: item.idx,
					titleText,
				}),
			);
		}
		for (const detailContest of detail.result) {
			if (!renderedKinds.has(detailContest.kind)) {
				lines.push(fill(b.placeMissingContestNote, { contest: t.contests[detailContest.kind] }));
			}
		}
	}

	if (!renderedAny) lines.push(b.placeNoResults);

	for (const mem of entry.membership) {
		if (!mem.comparable && mem.break_reason) {
			const refTitle = catalogue.elections.find((e) => e.slug === mem.election)?.title[locale] ?? mem.election;
			lines.push(fill(b.placeBreakNote, { election: refTitle, reason: cleanBriefText(mem.break_reason[locale]) }));
		}
	}

	lines.push("");
	return lines;
}

/** Render the places brief file (split by whole places, or subdivided if one place exceeds 9,000 chars). */
export function renderPlacesBriefFiles(
	ctxDe: BriefLocaleCtx,
	ctxEn: BriefLocaleCtx,
): { readonly de: BriefFile[]; readonly en: BriefFile[] } {
	if (!ctxDe.placeList || ctxDe.placeList.places.length === 0) return { de: [], en: [] };

	const blocks: BilingualBlock[] = ctxDe.placeList.places.map((p) => ({
		label: { de: p.name, en: p.name },
		itemKeys: [p.slug],
		lines: {
			de: renderOnePlaceLines(ctxDe, p.slug),
			en: renderOnePlaceLines(ctxEn, p.slug),
		},
	}));

	const makeMeta = (locale: Locale): TopicMeta => ({
		title: copy[locale].briefs.placesTitle,
		description: copy[locale].briefs.placesDescription,
		promptLabel: copy[locale].briefs.placesPromptLabel,
	});

	return buildBilingualSplittableFiles({
		ctxDe,
		ctxEn,
		topic: "places",
		baseParts: { de: briefFixedPart("de", "places"), en: briefFixedPart("en", "places") },
		metas: { de: makeMeta("de"), en: makeMeta("en") },
		blocks,
		prefixLines: {
			de: [copy.de.briefs.missingLegend, ""],
			en: [copy.en.briefs.missingLegend, ""],
		},
		splitStrategy: {
			formatDescription: (locale, _subset, partNum, totalParts, places) =>
				fill(copy[locale].briefs.splitDescriptionPlaces, {
					places,
					partNum: String(partNum),
					total: String(totalParts),
				}),
			formatPromptLabel: (locale, _subset, places) => fill(copy[locale].briefs.splitPromptPlaces, { places }),
		},
	});
}
