// Pure result-section renderers for the plain-text AI brief files:
// per-kind election results and per-place latest results.
// Performs zero arithmetic, zero sorting, and zero hardcoding of any
// municipality, year, party or election kind.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type { ContestResult, ElectionDetail, ElectionKind, ElectionRef, History } from "./api/client.ts";
import {
	type BilingualBlock,
	type BriefFile,
	type BriefLocaleCtx,
	buildBilingualSplittableFiles,
	cleanBriefText,
	formatContestTurnoutLine,
	formatOptionChangeCell,
	formatOptionReferenceCell,
	renderBriefTable,
	resolveMatchingReferences,
	type TopicMeta,
} from "./brief-format.ts";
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
import { pickLatestPlaceResultForKind } from "./place-latest-result.ts";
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
	}

	const hasAnyChange = contest.options.some((o) => o.comparison.points !== null || o.comparison.votes !== null);
	const headers = [
		b.colParty,
		b.colShare,
		b.colVotes,
		...(hasAnyChange ? [b.colChange] : []),
		...matchedRefs.map((m) => m.ref.area.name[locale]),
	];

	const useFoldedSummary =
		contest.folded_rest !== null && contest.folded_rest !== undefined && contest.folded_rest.count > 0;
	const visibleOpts = useFoldedSummary ? contest.options.filter((o) => !o.folded) : contest.options;

	const rows: string[][] = visibleOpts.map((opt) => {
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

	if (useFoldedSummary && contest.folded_rest) {
		const rest = contest.folded_rest;
		rows.push([
			fill(b.foldedRowLabel, { count: formatCount(rest.count, locale) }),
			cleanBriefText(formatSharePercent(rest.share_percent, rest.votes, locale)),
			cleanBriefText(formatCount(rest.votes, locale)),
			...(hasAnyChange ? [b.dash] : []),
			...matchedRefs.map(() => b.dash),
		]);
	}

	if (rows.length > 0) {
		lines.push(...renderBriefTable(headers, rows, b.dash));
	}

	if (!hasAnyChange) {
		const sharedReason = contest.options.find((o) => o.comparison.reason !== null)?.comparison.reason?.[locale];
		if (sharedReason) lines.push(fill(b.noComparisonNote, { reason: cleanBriefText(sharedReason) }));
	}

	if (contest.findings && contest.findings.gone.length > 0) {
		const refLabel = resolveComparisonRefLabel(contest.findings.compared_with, detail.election.date, elections, locale);
		const vanished = buildVanishedSentence({ gone: contest.findings.gone, refLabel, locale });
		if (vanished) lines.push(cleanBriefText(vanished.plainText));
	}

	for (const { ref } of matchedRefs) {
		if (ref.reason) lines.push(cleanBriefText(ref.reason[locale]));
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
			lines: {
				de: renderOneElectionBlock(detail, ctxDe.catalogue.elections, "de"),
				en: renderOneElectionBlock(detail, ctxEn.catalogue.elections, "en"),
			},
		});
	}

	const kindGaps = ctxDe.catalogue.gaps.filter((g) => g.kind === kind);
	if (kindGaps.length > 0) {
		const buildGapLines = (locale: Locale): string[] => {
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
			lines: { de: buildGapLines("de"), en: buildGapLines("en") },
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
			formatDescription: (locale, _subset, partNum, totalParts, range) =>
				fill(copy[locale].briefs.splitDescriptionYears, {
					kind: copy[locale].kinds[kind],
					range,
					partNum: String(partNum),
					total: String(totalParts),
				}),
			formatPromptLabel: (locale, _subset, range) =>
				fill(copy[locale].briefs.splitPromptYears, { kind: copy[locale].kinds[kind], range }),
		},
	});
}

function renderOnePlaceLines(ctx: BriefLocaleCtx, placeSlug: string): readonly string[] {
	const { locale, catalogue, detailsBySlug, placeList, placesBySlug } = ctx;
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
		const latest = pickLatestPlaceResultForKind({
			placeDetail,
			kind,
			catalogue,
			detailsBySlug,
			locale,
		});
		if (!latest) continue;
		renderedAny = true;

		const { detail, placeContest, municipalityContest } = latest;
		const matchedRefs = resolveMatchingReferences(detail.references, placeContest);
		const yearStr = isoYear(detail.election.date);
		const titleText = detail.election.title[locale].includes(yearStr)
			? detail.election.title[locale]
			: `${detail.election.title[locale]} (${yearStr})`;
		lines.push(`### ${titleText} · ${t.basisShort[placeContest.turnout.basis]}`);
		lines.push(formatContestTurnoutLine({ contest: placeContest, detail, matchedRefs, locale }));

		const muniCol = municipalityContest
			? `${catalogue.area.name} (${t.basisShort[municipalityContest.turnout.basis]})`
			: null;
		const muniByKey = new Map((municipalityContest?.options ?? []).map((o) => [optionLookupKey(o), o]));

		const headers = [
			b.colParty,
			b.colShare,
			b.colVotes,
			...(muniCol ? [muniCol] : []),
			...matchedRefs.map((m) => m.ref.area.name[locale]),
		];

		const useFolded =
			placeContest.folded_rest !== null && placeContest.folded_rest !== undefined && placeContest.folded_rest.count > 0;
		const visibleOpts = useFolded ? placeContest.options.filter((o) => !o.folded) : placeContest.options;

		const rows: string[][] = visibleOpts.map((opt) => {
			const name = opt.printed_short ?? opt.printed_name;
			const share = cleanBriefText(formatSharePercent(opt.share_percent, opt.votes, locale));
			const votes = cleanBriefText(formatCount(opt.votes, locale));
			const muniMatch = muniByKey.get(optionLookupKey(opt));
			const muniAgainst = opt.against?.find((a) => a.area_key === catalogue.area.ars);
			const muniShareVal = muniAgainst?.share_percent ?? muniMatch?.share_percent ?? null;
			const muniVotesVal = muniMatch?.votes ?? null;
			return [
				name,
				share,
				votes,
				...(muniCol ? [cleanBriefText(formatSharePercent(muniShareVal, muniVotesVal, locale))] : []),
				...matchedRefs.map((m) => formatOptionReferenceCell(opt, m.ref.area.key, m.refContest, locale)),
			];
		});

		if (useFolded && placeContest.folded_rest) {
			const rest = placeContest.folded_rest;
			const muniFolded = municipalityContest?.folded_rest;
			const muniFoldedCell = muniFolded
				? cleanBriefText(formatSharePercent(muniFolded.share_percent, muniFolded.votes, locale))
				: b.dash;
			rows.push([
				fill(b.foldedRowLabel, { count: formatCount(rest.count, locale) }),
				cleanBriefText(formatSharePercent(rest.share_percent, rest.votes, locale)),
				cleanBriefText(formatCount(rest.votes, locale)),
				...(muniCol ? [muniFoldedCell] : []),
				...matchedRefs.map(() => b.dash),
			]);
		}

		if (rows.length > 0) lines.push(...renderBriefTable(headers, rows, b.dash));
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

/** Render the places brief file (split by whole places when > 9,000 chars); empty when release has no places. */
export function renderPlacesBriefFiles(
	ctxDe: BriefLocaleCtx,
	ctxEn: BriefLocaleCtx,
): { readonly de: BriefFile[]; readonly en: BriefFile[] } {
	if (!ctxDe.placeList || ctxDe.placeList.places.length === 0) return { de: [], en: [] };

	const blocks: BilingualBlock[] = ctxDe.placeList.places.map((p) => ({
		label: { de: p.name, en: p.name },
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
