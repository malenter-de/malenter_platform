// Pure builder and cached frozen-API loader for the plain-text AI brief files:
//   - German:  /wahlen-kompakt.txt (overview) + /wahlen-<kind|orte|wahlbeteiligung|gemeindevertretung|begriffe>.txt
//   - English: /en/elections-brief.txt (overview) + /en/elections-<kind|places|turnout|council|terms>.txt
//
// Each file is self-contained, carries a shared head (<= 900 chars) with the
// elections' own rules, ends with "Ende der Datei" / "End of file", and stays
// <= 9,000 characters. Splitting is aligned across DE and EN so both languages
// always expose the exact same parts.

import { copy } from "../copy/index.ts";
import { resolveLicence } from "../shared/licences.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import {
	getElection,
	getElections,
	getHistory,
	getOptionalComingElections,
	getOptionalCouncil,
	getOptionalDirectVotes,
	getOptionalPlaces,
	getPlace,
	getTurnoutHistory,
	resolveApiDir,
	resolveMunicipality,
} from "./api/client.ts";
import {
	type BilingualBlock,
	type BriefFile,
	type BriefLocaleCtx,
	type BriefSharedInputs,
	briefAbsUrl,
	buildBilingualSplittableFiles,
	cleanBriefText,
	createLocaleCtx,
	MAX_BRIEF_FILE_CHARS,
	renderBriefTable,
	type TopicMeta,
} from "./brief-format.ts";
import { renderKindBriefFiles, renderPlacesBriefFiles } from "./brief-results.ts";
import { renderCouncilBriefFiles, renderTermsBriefFiles, renderTurnoutBriefFiles } from "./brief-sections.ts";
import { buildCouncilSentence } from "./finding-sentences.ts";
import { formatCount, formatGapPeriod, formatIsoDate, formatPercent, formatSharePercent } from "./format.ts";
import {
	AKTUELL_JSON_PATH,
	briefFixedPart,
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

export { type BriefFile, type BriefSharedInputs, MAX_BRIEF_FILE_CHARS, MAX_BRIEF_HEAD_CHARS } from "./brief-format.ts";

export interface BriefsPair {
	readonly de: readonly BriefFile[];
	readonly en: readonly BriefFile[];
}

function buildOverviewBlocksForLocale(
	ctx: BriefLocaleCtx,
	otherFiles: readonly BriefFile[],
): {
	readonly latest: readonly string[];
	readonly coming: readonly string[];
	readonly coverage: readonly string[];
	readonly gaps: readonly string[];
	readonly files: readonly string[];
	readonly sources: readonly string[];
} {
	const { locale, catalogue, detailsBySlug, placeList, council, coming, directVotes, site } = ctx;
	const t = copy[locale];
	const b = t.briefs;
	const kinds = publishedElectionKinds(catalogue);

	// 1. Latest election of every kind
	const latestRows: string[][] = [];
	for (const kind of kinds) {
		const ref = catalogue.elections.find((e) => e.kind === kind);
		if (!ref) continue;
		const detail = detailsBySlug.get(ref.slug);
		const lead = detail && detail.result.length > 0 ? detail.result[pickLeadingContestIndex(detail.result)] : null;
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
			ref.title[locale],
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

	// 3. Places, council and direct-votes status (explicitly saying when absent)
	const coverageLines: string[] = [`## ${b.secCoverageHeading}`];
	if (placeList && placeList.places.length > 0) {
		coverageLines.push(
			`- ${fill(b.coveragePlacesYes, {
				count: cleanBriefText(formatCount(placeList.places.length, locale)),
				names: placeList.places.map((p) => p.name).join(", "),
				path: placesPath(locale),
			})}`,
		);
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

	// 4. What is missing (gaps and unresolved places)
	const gapsLines: string[] = [`## ${b.secGapsHeading}`];
	const hasGaps = catalogue.gaps.length > 0 || (placeList?.unresolved.length ?? 0) > 0;
	if (!hasGaps) {
		gapsLines.push(b.gapsNone);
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

	// 5. Further text files (naming every split chunk explicitly) + stable addresses
	const dataFiles = otherFiles.filter((f) => !f.isIndex);
	const filesLines: string[] = [
		`## ${b.secFilesHeading}`,
		...dataFiles.map((f) => `- ${f.promptLabel}: ${briefAbsUrl(site, f.path)}`),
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

function renderOverviewBriefFiles(
	ctxDe: BriefLocaleCtx,
	ctxEn: BriefLocaleCtx,
	othersDe: readonly BriefFile[],
	othersEn: readonly BriefFile[],
): BriefsPair {
	const deSecs = buildOverviewBlocksForLocale(ctxDe, othersDe);
	const enSecs = buildOverviewBlocksForLocale(ctxEn, othersEn);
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

/** Purely render all German and English plain-text brief files with aligned split boundaries. */
export function renderCompactBriefsPair(inputs: BriefSharedInputs): BriefsPair {
	const ctxDe = createLocaleCtx(inputs, "de");
	const ctxEn = createLocaleCtx(inputs, "en");
	const kinds = publishedElectionKinds(inputs.catalogue);

	const othersDe: BriefFile[] = [];
	const othersEn: BriefFile[] = [];

	for (const kind of kinds) {
		const pair = renderKindBriefFiles(ctxDe, ctxEn, kind);
		othersDe.push(...pair.de);
		othersEn.push(...pair.en);
	}

	for (const pair of [
		renderPlacesBriefFiles(ctxDe, ctxEn),
		renderTurnoutBriefFiles(ctxDe, ctxEn),
		renderCouncilBriefFiles(ctxDe, ctxEn),
		renderTermsBriefFiles(ctxDe, ctxEn),
	]) {
		othersDe.push(...pair.de);
		othersEn.push(...pair.en);
	}

	const overview = renderOverviewBriefFiles(ctxDe, ctxEn, othersDe, othersEn);
	return {
		de: [...overview.de, ...othersDe],
		en: [...overview.en, ...othersEn],
	};
}

/** Render all plain-text brief files for a single locale (keeping DE/EN split parity). */
export function renderCompactBriefs(inputs: BriefSharedInputs, locale: Locale): readonly BriefFile[] {
	return renderCompactBriefsPair(inputs)[locale];
}

const briefsCache = new Map<string, Promise<BriefsPair>>();

/** Load frozen answers from `WAHLEN_API_DIR` and render both German and English brief files, memoized per build. */
export async function loadAndRenderCompactBriefsPair(
	site: URL | string | undefined,
	maxChars = MAX_BRIEF_FILE_CHARS,
): Promise<BriefsPair> {
	const apiDir = resolveApiDir();
	const selected = await resolveMunicipality();
	const ars = selected.area.ars;
	const releaseLabel = selected.release.label;
	const origin = site ? new URL("/", site).origin : "";
	const cacheKey = `${apiDir}|${origin}|${ars}|${releaseLabel}|${maxChars}`;
	const cached = briefsCache.get(cacheKey);
	if (cached) return cached;

	const promise = (async (): Promise<BriefsPair> => {
		const [catalogue, placeList, turnoutHistory] = await Promise.all([
			getElections(ars, releaseLabel),
			getOptionalPlaces(ars, releaseLabel),
			getTurnoutHistory(ars, releaseLabel),
		]);
		const kinds = publishedElectionKinds(catalogue);
		const [details, placeDetails, histories, council, coming, directVotes] = await Promise.all([
			Promise.all(catalogue.elections.map((ref) => getElection(ars, ref.slug, releaseLabel))),
			Promise.all((placeList?.places ?? []).map((entry) => getPlace(ars, entry.slug, releaseLabel))),
			Promise.all(kinds.map((kind) => getHistory(ars, kind, releaseLabel))),
			getOptionalCouncil(ars, releaseLabel),
			getOptionalComingElections(ars, releaseLabel),
			getOptionalDirectVotes(ars, releaseLabel),
		]);
		return renderCompactBriefsPair({
			site,
			catalogue,
			detailsBySlug: new Map(details.map((d) => [d.election.slug, d])),
			placeList,
			placesBySlug: new Map(placeDetails.map((p) => [p.slug, p])),
			historiesByKind: new Map(histories.map((h) => [h.kind, h])),
			turnoutHistory,
			council,
			coming,
			directVotes,
			maxChars,
		});
	})().catch((err) => {
		briefsCache.delete(cacheKey);
		throw err;
	});

	briefsCache.set(cacheKey, promise);
	return promise;
}

/** Load and render all plain-text brief files for one locale. */
export async function loadAndRenderCompactBriefs(
	locale: Locale,
	site: URL | string | undefined,
	maxChars = MAX_BRIEF_FILE_CHARS,
): Promise<readonly BriefFile[]> {
	const pair = await loadAndRenderCompactBriefsPair(site, maxChars);
	return pair[locale];
}

/** Build static paths for Astro's German or English brief endpoints. */
export async function briefEndpointStaticPaths(locale: Locale, siteOrigin: URL) {
	const files = await loadAndRenderCompactBriefs(locale, siteOrigin);
	return files.map((file) => ({
		params: { part: file.part },
		props: { text: file.text, origin: siteOrigin.origin },
	}));
}

/** Respond with plain UTF-8 text for one brief part route. */
export async function respondBriefPart(params: {
	readonly locale: Locale;
	readonly part: string | undefined;
	readonly props: Record<string, unknown> | undefined;
	readonly site: URL | undefined;
}): Promise<Response> {
	const cachedText =
		typeof params.props?.text === "string" && (!params.site || params.site.origin === params.props.origin)
			? params.props.text
			: undefined;
	const text =
		cachedText ??
		(await loadAndRenderCompactBriefs(params.locale, params.site)).find((f) => f.part === params.part)?.text;
	if (!text) return new Response("Not found", { status: 404 });
	return new Response(text, { headers: { "content-type": "text/plain; charset=utf-8" } });
}
