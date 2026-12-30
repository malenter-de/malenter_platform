// Pure builder and cached frozen-API loader for the plain-text AI brief files:
//   - German:  /wahlen-kompakt.txt (overview) + /wahlen-<kind|orte|wahlbeteiligung|gemeindevertretung|begriffe|luecken>.txt
//   - English: /en/elections-brief.txt (overview) + /en/elections-<kind|places|turnout|council|terms|gaps>.txt
//
// Each file is self-contained, carries a shared head (<= 900 chars) with the
// elections' own rules, ends with "Ende der Datei" / "End of file", and stays
// <= 9,000 characters. When detailed gaps would push the overview over 9,000
// characters, they move to /wahlen-luecken.txt (/en/elections-gaps.txt) so
// /wahlen-kompakt.txt remains a single file with every latest election.

import type { Locale } from "../shared/locales.ts";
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
import { type BriefFile, type BriefSharedInputs, createLocaleCtx, MAX_BRIEF_FILE_CHARS } from "./brief-format.ts";
import { renderOverviewBriefFiles, trySingleOverview } from "./brief-overview.ts";
import { renderKindBriefFiles, renderPlacesBriefFiles } from "./brief-results.ts";
import {
	renderCouncilBriefFiles,
	renderGapsBriefFiles,
	renderTermsBriefFiles,
	renderTurnoutBriefFiles,
} from "./brief-sections.ts";
import { publishedElectionKinds } from "./routes.ts";

export { type BriefFile, type BriefSharedInputs, MAX_BRIEF_FILE_CHARS, MAX_BRIEF_HEAD_CHARS } from "./brief-format.ts";

export interface BriefsPair {
	readonly de: readonly BriefFile[];
	readonly en: readonly BriefFile[];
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

	// Keep /wahlen-kompakt.txt a single file: try inline gaps first, and only move
	// detailed gaps to /wahlen-luecken.txt (/en/elections-gaps.txt) when needed.
	const hasAnyGaps = inputs.catalogue.gaps.length > 0 || (inputs.placeList?.unresolved.length ?? 0) > 0;
	const inlineFits = trySingleOverview({
		ctxDe,
		ctxEn,
		othersDe,
		othersEn,
		gapsDe: [],
		gapsEn: [],
		collapseFileList: false,
	});
	if (inlineFits) {
		return {
			de: [inlineFits.de, ...othersDe],
			en: [inlineFits.en, ...othersEn],
		};
	}

	const gapsPair = hasAnyGaps ? renderGapsBriefFiles(ctxDe, ctxEn) : { de: [], en: [] };
	const allOthersDe = [...othersDe, ...gapsPair.de];
	const allOthersEn = [...othersEn, ...gapsPair.en];
	const overview = renderOverviewBriefFiles({
		ctxDe,
		ctxEn,
		othersDe: allOthersDe,
		othersEn: allOthersEn,
		gapsDe: gapsPair.de,
		gapsEn: gapsPair.en,
	});

	return {
		de: [...overview.de, ...allOthersDe],
		en: [...overview.en, ...allOthersEn],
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
