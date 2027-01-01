// Pure overview renderer for /wahlen-kompakt.txt and /en/elections-brief.txt:
// latest election of every kind (naming vote kind on multi-contest elections),
// coming elections, places/council/direct-votes status, gaps (inline when
// small or summary + link to /wahlen-luecken.txt when large), file list, and
// sources. Zero arithmetic.

import { copy } from "../copy/index.ts";
import { resolveLicence } from "../shared/licences.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import {
	type BilingualBlock,
	type BriefFile,
	type BriefLocaleCtx,
	briefAbsUrl,
	cleanBriefText,
	renderBriefTable,
	type TopicMeta,
	wrapBriefFile,
} from "./brief-format.ts";
import { buildBilingualSplittableFiles } from "./brief-split.ts";
import { buildCouncilSentence } from "./finding-sentences.ts";
import { formatCount, formatGapPeriod, formatIsoDate, formatPercent, formatSharePercent } from "./format.ts";
import {
	AKTUELL_JSON_PATH,
	type BriefTopicId,
	briefFixedPart,
	contestDisplayLabel,
	councilPath,
	dataPath,
	datesPath,
	directVotesPath,
	electionPath,
	icsPath,
	llmsPath,
	pickLeadingContestIndex,
	placesPath,
	publishedElectionKinds,
} from "./routes.ts";
import { gapMissingLabel } from "./view-models.ts";

function summarizeFileEntries(otherFiles: readonly BriefFile[], collapseSplit: boolean): readonly BriefFile[] {
	if (!collapseSplit) return otherFiles.filter((f) => !f.isIndex);
	const indexByTopic = new Map<BriefTopicId, BriefFile>();
	for (const f of otherFiles) {
		if (f.isIndex && !indexByTopic.has(f.topic)) indexByTopic.set(f.topic, f);
	}
	const out: BriefFile[] = [];
	const seenCollapsed = new Set<BriefTopicId>();
	for (const f of otherFiles) {
		if (f.isIndex) continue;
		const idxFile = indexByTopic.get(f.topic);
		if (idxFile) {
			if (!seenCollapsed.has(f.topic)) {
				seenCollapsed.add(f.topic);
				out.push(idxFile);
			}
		} else {
			out.push(f);
		}
	}
	return out;
}

function buildOverviewBlocksForLocale(params: {
	readonly ctx: BriefLocaleCtx;
	readonly otherFiles: readonly BriefFile[];
	readonly externalGapsFiles: readonly BriefFile[];
	readonly collapseFileList: boolean;
	readonly collapsePlaces: boolean;
}): {
	readonly latest: readonly string[];
	readonly coming: readonly string[];
	readonly coverage: readonly string[];
	readonly gaps: readonly string[];
	readonly files: readonly string[];
	readonly sources: readonly string[];
} {
	const { ctx, otherFiles, externalGapsFiles, collapseFileList, collapsePlaces } = params;
	const { locale, catalogue, detailsBySlug, placeList, council, coming, directVotes, site } = ctx;
	const t = copy[locale];
	const b = t.briefs;
	const kinds = publishedElectionKinds(catalogue);

	// 1. Latest election of every kind (naming vote kind on multi-contest elections)
	const latestRows: string[][] = [];
	for (const kind of kinds) {
		const ref = catalogue.elections.find((e) => e.kind === kind);
		if (!ref) continue;
		const detail = detailsBySlug.get(ref.slug);
		const leadIdx = detail && detail.result.length > 0 ? pickLeadingContestIndex(detail.result) : 0;
		const lead = detail && detail.result.length > 0 ? detail.result[leadIdx] : null;
		const voteTag =
			detail && detail.result.length > 1 ? ` (${contestDisplayLabel(detail.result, leadIdx, locale)})` : "";
		const statusTag = ref.result_status !== "final" ? ` · ${t.status[ref.result_status]}` : "";
		const basisText = lead ? t.basisShort[lead.turnout.basis] : t.coverage[ref.coverage];
		const turnoutText = lead
			? lead.turnout.basis === "all" && lead.turnout.turnout_percent !== null
				? cleanBriefText(formatPercent(lead.turnout.turnout_percent, locale))
				: (lead.turnout.basis === "ballot_box" || lead.turnout.basis === "without_postal") &&
						lead.turnout.ballot_box_percent != null
					? `${cleanBriefText(formatPercent(lead.turnout.ballot_box_percent, locale))} (${t.election.colBallotBox})`
					: t.election.notReported
			: t.election.notReported;

		let strongestText = b.dash;
		if (lead && lead.options.length > 0) {
			strongestText = lead.options
				.slice(0, 3)
				.map((opt) => {
					const name = opt.printed_short ?? opt.printed_name;
					const share = cleanBriefText(formatSharePercent(opt.share_percent, opt.votes, locale));
					return opt.votes !== null
						? `${name} ${share} (${cleanBriefText(formatCount(opt.votes, locale))})`
						: `${name} ${share}`;
				})
				.join(", ");
		} else if (detail?.seats) {
			strongestText = detail.seats.groups
				.slice(0, 4)
				.map((g) => `${g.name} ${cleanBriefText(formatCount(g.seats, locale))}`)
				.join(", ");
		}

		latestRows.push([
			t.kinds[kind],
			`${ref.title[locale]}${voteTag}${statusTag}`,
			formatIsoDate(ref.date, locale),
			basisText,
			turnoutText,
			strongestText,
			electionPath(locale, ref.slug),
		]);
	}

	const latest: string[] = [
		`## ${b.secLatestHeading}`,
		...(latestRows.length > 0
			? renderBriefTable(
					[b.colKind, b.colElection, b.colDate, b.colBasis, b.colTurnout, b.colStrongest, b.colPage],
					latestRows,
					b.dash,
				)
			: [t.home.noElections]),
		"",
	];

	// 2. Next / coming elections
	const comingLines: string[] = [`## ${b.secComingHeading}`];
	if (coming && coming.coming.length > 0) {
		for (const item of coming.coming) {
			const noteSuffix = item.note ? ` – ${cleanBriefText(item.note[locale])}` : "";
			comingLines.push(
				`- ${fill(b.comingLine, {
					title: item.title[locale],
					when: item.when[locale],
					certainty: t.dates.certaintyLabel[item.certainty],
				})}${noteSuffix}`,
			);
		}
		comingLines.push(fill(b.comingPageLine, { page: datesPath(locale), ics: icsPath(locale) }));
	} else {
		comingLines.push(fill(t.dates.emptyList, { municipality: catalogue.area.name }));
	}
	comingLines.push("");

	// 3. Places, council and direct-votes status (explicitly saying when absent or page-only)
	const coverageLines: string[] = [`## ${b.secCoverageHeading}`];
	if (placeList && placeList.places.length > 0) {
		const placesTarget =
			otherFiles.find((f) => f.topic === "places" && f.isIndex) ?? otherFiles.find((f) => f.topic === "places");
		if (collapsePlaces && placesTarget) {
			coverageLines.push(
				`- ${fill(b.coveragePlacesCompact, {
					count: cleanBriefText(formatCount(placeList.places.length, locale)),
					url: briefAbsUrl(site, placesTarget.path),
					path: placesPath(locale),
				})}`,
			);
		} else {
			coverageLines.push(
				`- ${fill(b.coveragePlacesYes, {
					count: cleanBriefText(formatCount(placeList.places.length, locale)),
					names: placeList.places.map((p) => p.name).join(", "),
					path: placesPath(locale),
				})}`,
			);
		}
	} else {
		coverageLines.push(`- ${b.coveragePlacesNo}`);
	}

	if (council) {
		const summary =
			buildCouncilSentence({ seats: council.seats, locale })?.plainText ??
			fill(t.election.seatsSummary, {
				total: formatCount(council.seats.total, locale),
				majority: formatCount(council.seats.majority, locale),
			});
		coverageLines.push(
			`- ${fill(b.coverageCouncilYes, { summary: cleanBriefText(summary), path: councilPath(locale) })}`,
		);
	} else {
		coverageLines.push(`- ${b.coverageCouncilNo}`);
	}

	if (directVotes && directVotes.votes.length > 0) {
		coverageLines.push(
			`- ${fill(b.coverageDirectVotesYes, {
				count: cleanBriefText(formatCount(directVotes.votes.length, locale)),
				path: directVotesPath(locale),
			})}`,
		);
	}
	coverageLines.push("");

	// 4. What is missing (inline when small; separate gap/unresolved counts + link to /wahlen-luecken.txt when large)
	const gapsLines: string[] = [`## ${b.secGapsHeading}`];
	const gapsCount = catalogue.gaps.length;
	const unresolvedCount = placeList?.unresolved.length ?? 0;
	if (gapsCount === 0 && unresolvedCount === 0) {
		gapsLines.push(b.gapsNone);
	} else if (externalGapsFiles.length > 0) {
		const gapKinds: string[] = [];
		const seenGapKinds = new Set<string>();
		for (const g of catalogue.gaps) {
			const label = t.kinds[g.kind];
			if (!seenGapKinds.has(label)) {
				seenGapKinds.add(label);
				gapKinds.push(label);
			}
		}
		const summaryParts: string[] = [];
		if (gapsCount > 0) {
			summaryParts.push(
				fill(b.gapsMovedCountPart, {
					count: cleanBriefText(formatCount(gapsCount, locale)),
					kinds: gapKinds.join(", ") || b.dash,
				}),
			);
		}
		if (unresolvedCount > 0) {
			summaryParts.push(
				fill(b.gapsMovedUnresolvedPart, { count: cleanBriefText(formatCount(unresolvedCount, locale)) }),
			);
		}
		const target = externalGapsFiles.find((f) => f.isIndex) ?? externalGapsFiles[0];
		const isSplit = externalGapsFiles.some((f) => f.isIndex);
		gapsLines.push(
			fill(isSplit ? b.gapsMovedMultiSummary : b.gapsMovedSummary, {
				summary: summaryParts.join(b.gapsMovedJoiner),
				url: briefAbsUrl(site, target.path),
			}),
		);
	} else {
		for (const g of catalogue.gaps) {
			gapsLines.push(
				`- ${fill(b.gapLine, {
					kind: t.kinds[g.kind],
					period: formatGapPeriod(g.from, g.to, locale),
					missing: gapMissingLabel(g.kind, g.missing, locale),
					note: cleanBriefText(g.note[locale]),
				})}`,
			);
		}
		for (const unres of placeList?.unresolved ?? []) {
			const title = catalogue.elections.find((e) => e.slug === unres.election)?.title[locale] ?? unres.election;
			gapsLines.push(`- ${fill(b.unresolvedLine, { election: title, reason: cleanBriefText(unres.reason[locale]) })}`);
		}
	}
	gapsLines.push("");

	// 5. Further text files + stable addresses
	const listedFiles = summarizeFileEntries(otherFiles, collapseFileList);
	const filesLines: string[] = [
		`## ${b.secFilesHeading}`,
		...listedFiles.map((f) => `- ${f.promptLabel}: ${briefAbsUrl(site, f.path)}`),
		`- ${fill(b.aktuellLine, { url: briefAbsUrl(site, AKTUELL_JSON_PATH) })}`,
		`- ${fill(b.llmsLine, { url: briefAbsUrl(site, llmsPath(locale)) })}`,
		`- ${fill(b.dataPageLine, { url: briefAbsUrl(site, dataPath(locale)) })}`,
		"",
	];

	// 6. Sources and licence
	const lic = resolveLicence(catalogue.release.licence);
	const sourcesLines: string[] = [
		`## ${b.secSourcesHeading}`,
		`- ${fill(b.sourceNoticeLine, { notice: fill(t.footer.independence, { municipality: catalogue.area.name }) })}`,
		`- ${fill(b.licenceLine, {
			licence: lic.name[locale],
			url: lic.url,
			releaseLabel: catalogue.release.label,
			releaseDate: ctx.releaseDate,
		})}`,
		"",
	];

	return {
		latest,
		coming: comingLines,
		coverage: coverageLines,
		gaps: gapsLines,
		files: filesLines,
		sources: sourcesLines,
	};
}

/** Try to fit the entire overview into one single file per language (returns null if either exceeds maxChars). */
export function trySingleOverview(params: {
	readonly ctxDe: BriefLocaleCtx;
	readonly ctxEn: BriefLocaleCtx;
	readonly othersDe: readonly BriefFile[];
	readonly othersEn: readonly BriefFile[];
	readonly gapsDe: readonly BriefFile[];
	readonly gapsEn: readonly BriefFile[];
	readonly collapseFileList: boolean;
	readonly collapsePlaces?: boolean;
}): { readonly de: BriefFile; readonly en: BriefFile } | null {
	const { ctxDe, ctxEn, othersDe, othersEn, gapsDe, gapsEn, collapseFileList, collapsePlaces = false } = params;
	const deSecs = buildOverviewBlocksForLocale({
		ctx: ctxDe,
		otherFiles: othersDe,
		externalGapsFiles: gapsDe,
		collapseFileList,
		collapsePlaces,
	});
	const enSecs = buildOverviewBlocksForLocale({
		ctx: ctxEn,
		otherFiles: othersEn,
		externalGapsFiles: gapsEn,
		collapseFileList,
		collapsePlaces,
	});

	const makeBody = (locale: Locale, secs: typeof deSecs): string[] => [
		copy[locale].briefs.missingLegend,
		"",
		...secs.latest,
		...secs.coming,
		...secs.coverage,
		...secs.gaps,
		...secs.files,
		...secs.sources,
	];

	const makeMeta = (locale: Locale): TopicMeta => ({
		title: copy[locale].briefs.overviewTitle,
		description: copy[locale].briefs.overviewDescription,
		promptLabel: copy[locale].briefs.overviewPromptLabel,
	});

	const de = wrapBriefFile(
		ctxDe,
		{ topic: "overview", part: briefFixedPart("de", "overview"), ...makeMeta("de"), bodyLines: makeBody("de", deSecs) },
		false,
	);
	const en = wrapBriefFile(
		ctxEn,
		{ topic: "overview", part: briefFixedPart("en", "overview"), ...makeMeta("en"), bodyLines: makeBody("en", enSecs) },
		false,
	);
	return de.chars <= ctxDe.maxChars && en.chars <= ctxEn.maxChars ? { de, en } : null;
}

/** Render the overview brief file(s), keeping /wahlen-kompakt.txt a single file whenever possible. */
export function renderOverviewBriefFiles(params: {
	readonly ctxDe: BriefLocaleCtx;
	readonly ctxEn: BriefLocaleCtx;
	readonly othersDe: readonly BriefFile[];
	readonly othersEn: readonly BriefFile[];
	readonly gapsDe: readonly BriefFile[];
	readonly gapsEn: readonly BriefFile[];
}): { readonly de: readonly BriefFile[]; readonly en: readonly BriefFile[] } {
	const { ctxDe, ctxEn, othersDe, othersEn, gapsDe, gapsEn } = params;

	const compactSingle = trySingleOverview({
		ctxDe,
		ctxEn,
		othersDe,
		othersEn,
		gapsDe,
		gapsEn,
		collapseFileList: false,
		collapsePlaces: false,
	});
	if (compactSingle) return { de: [compactSingle.de], en: [compactSingle.en] };

	const collapsedSingle = trySingleOverview({
		ctxDe,
		ctxEn,
		othersDe,
		othersEn,
		gapsDe,
		gapsEn,
		collapseFileList: true,
		collapsePlaces: false,
	});
	if (collapsedSingle) return { de: [collapsedSingle.de], en: [collapsedSingle.en] };

	const collapsedPlacesSingle = trySingleOverview({
		ctxDe,
		ctxEn,
		othersDe,
		othersEn,
		gapsDe,
		gapsEn,
		collapseFileList: true,
		collapsePlaces: true,
	});
	if (collapsedPlacesSingle) return { de: [collapsedPlacesSingle.de], en: [collapsedPlacesSingle.en] };

	const deSecs = buildOverviewBlocksForLocale({
		ctx: ctxDe,
		otherFiles: othersDe,
		externalGapsFiles: gapsDe,
		collapseFileList: true,
		collapsePlaces: true,
	});
	const enSecs = buildOverviewBlocksForLocale({
		ctx: ctxEn,
		otherFiles: othersEn,
		externalGapsFiles: gapsEn,
		collapseFileList: true,
		collapsePlaces: true,
	});
	const bDe = copy.de.briefs;
	const bEn = copy.en.briefs;

	const blocks: BilingualBlock[] = [
		{
			label: { de: bDe.overviewSecLatest, en: bEn.overviewSecLatest },
			lines: { de: deSecs.latest, en: enSecs.latest },
		},
		{
			label: { de: bDe.overviewSecComing, en: bEn.overviewSecComing },
			lines: { de: deSecs.coming, en: enSecs.coming },
		},
		{
			label: { de: bDe.overviewSecCoverage, en: bEn.overviewSecCoverage },
			lines: { de: deSecs.coverage, en: enSecs.coverage },
		},
		{ label: { de: bDe.overviewSecGaps, en: bEn.overviewSecGaps }, lines: { de: deSecs.gaps, en: enSecs.gaps } },
		{ label: { de: bDe.overviewSecFiles, en: bEn.overviewSecFiles }, lines: { de: deSecs.files, en: enSecs.files } },
		{
			label: { de: bDe.overviewSecSources, en: bEn.overviewSecSources },
			lines: { de: deSecs.sources, en: enSecs.sources },
		},
	];

	const makeMeta = (locale: Locale): TopicMeta => ({
		title: copy[locale].briefs.overviewTitle,
		description: copy[locale].briefs.overviewDescription,
		promptLabel: copy[locale].briefs.overviewPromptLabel,
	});

	return buildBilingualSplittableFiles({
		ctxDe,
		ctxEn,
		topic: "overview",
		baseParts: { de: briefFixedPart("de", "overview"), en: briefFixedPart("en", "overview") },
		metas: { de: makeMeta("de"), en: makeMeta("en") },
		blocks,
		prefixLines: {
			de: [copy.de.briefs.missingLegend, ""],
			en: [copy.en.briefs.missingLegend, ""],
		},
		extraIndexLines: { de: deSecs.files, en: enSecs.files },
		splitStrategy: {
			formatDescription: (locale, _subset, partNum, totalParts, sections) =>
				fill(copy[locale].briefs.splitDescriptionSections, {
					sections,
					partNum: String(partNum),
					total: String(totalParts),
				}),
			formatPromptLabel: (locale, _subset, sections) =>
				fill(copy[locale].briefs.splitPromptSections, { label: copy[locale].briefs.overviewTitle, sections }),
		},
	});
}
