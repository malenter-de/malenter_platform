// Shared data-guide model powering /daten/, /en/data/, /llms.txt, and /en/llms.txt.
// Every URL, file listing, worked example, version, and citation comes from one
// builder so human pages and machine-readable guides stay strictly in sync.

import { copy } from "../copy/index.ts";
import { resolveLicence } from "../shared/licences.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type { Catalogue, ComingList, Council, DirectVotes, ElectionKind, PlaceList } from "./api/client.ts";
import type { BriefFile } from "./brief-format.ts";
import { formatBytes, formatCount, formatIsoDate, isoYear } from "./format.ts";
import {
	AKTUELL_JSON_PATH,
	askAiPath,
	briefOverviewPath,
	councilPath,
	dataPath,
	datasetFileRoute,
	datasetPrefixRoute,
	datesPath,
	directVotesPath,
	electionsPath,
	frozenApiPrefixRoute,
	frozenApiUrl,
	glossaryPath,
	historyPath,
	homePath,
	icsPath,
	LATEST_API_PREFIX,
	latestFrozenApiUrl,
	llmsPath,
	methodPath,
	OPENAPI_PATH,
	placesPath,
	publishedElectionKinds,
	turnoutPath,
} from "./pages.ts";
import { urlHost, type WahlenPortalConfig } from "./portal-config.ts";
import type { ReleaseDataFile } from "./release-files.ts";

export interface DataFileViewItem {
	readonly path: string;
	readonly href: string;
	readonly fullUrl: string;
	readonly description: string;
	readonly sizeText: string;
	readonly formatLabel: string;
	readonly mediaType: string;
	readonly licenceName: string;
	readonly primary: boolean;
}

export interface ApiEndpointItem {
	readonly operationPath: string;
	readonly url: string;
	readonly description: string;
}

export interface DataGuideInput {
	readonly locale: Locale;
	readonly site: URL | string;
	readonly portal: WahlenPortalConfig;
	readonly catalogue: Catalogue;
	readonly placeList: PlaceList | null;
	readonly council: Council | null;
	readonly coming: ComingList | null;
	readonly directVotes: DirectVotes | null;
	readonly releaseFiles: readonly ReleaseDataFile[];
	readonly briefs?: readonly BriefFile[];
}

export interface MachineFileItem {
	readonly href: string;
	readonly label: string;
	readonly badge: string;
	readonly accent: boolean;
	readonly mono: boolean;
	readonly desc: string;
}

export interface DataGuideModel {
	readonly municipality: string;
	readonly ars: string;
	readonly releaseLabel: string;
	readonly releaseTag: string;
	readonly releaseDateIso: string;
	readonly releaseDateFormatted: string;
	readonly licenceId: string;
	readonly licenceName: string;
	readonly licenceUrl: string;
	readonly coverageText: string;
	readonly placesCountText: string | null;
	readonly primaryFiles: readonly DataFileViewItem[];
	readonly moreFiles: readonly DataFileViewItem[];
	readonly allFiles: readonly DataFileViewItem[];
	readonly hasLicenceFile: boolean;
	readonly licenceFileHref: string | null;
	readonly githubReleaseUrl: string;
	readonly githubHost: string;
	readonly datasetPrefixUrl: string;
	readonly citeUrl: string;
	readonly apiPrefixRoute: string;
	readonly apiPrefixUrl: string;
	readonly latestApiPrefixRoute: string;
	readonly latestEndpoints: readonly ApiEndpointItem[];
	readonly latestWorkedCatalogueUrl: string;
	readonly latestWorkedElectionUrl: string | null;
	readonly aktuellUrl: string;
	readonly openApiUrl: string;
	readonly llmsDeUrl: string;
	readonly llmsEnUrl: string;
	readonly askAiUrl: string;
	readonly briefs: readonly { readonly promptLabel: string; readonly url: string }[];
	readonly machineFiles: readonly MachineFileItem[];
	readonly endpoints: readonly ApiEndpointItem[];
	readonly workedCatalogueUrl: string;
	readonly workedElectionUrl: string | null;
	readonly workedElectionTitle: string | null;
	readonly citationText: string;
	readonly publishedKinds: readonly ElectionKind[];
	readonly hasPlaces: boolean;
	readonly hasCouncil: boolean;
	readonly hasComing: boolean;
	readonly hasDirectVotes: boolean;
}

function absUrl(site: URL | string, pathname: string): string {
	return new URL(pathname, site).href;
}

function formatCoverageText(catalogue: Catalogue, locale: Locale): string {
	const d = copy[locale].data;
	const count = catalogue.elections.length;
	if (count === 0) return d.releaseCoverageNone;
	const firstDate = catalogue.elections[0]?.date;
	const lastDate = catalogue.elections.at(-1)?.date;
	const newestYear = firstDate ? isoYear(firstDate) : "";
	const oldestYear = lastDate ? isoYear(lastDate) : newestYear;
	if (count === 1) {
		return fill(d.releaseCoverageOne, { year: newestYear });
	}
	if (oldestYear === newestYear) {
		return fill(d.releaseCoverageSingleYear, { elections: formatCount(count, locale), year: newestYear });
	}
	return fill(d.releaseCoverageValue, {
		elections: formatCount(count, locale),
		fromYear: oldestYear,
		toYear: newestYear,
	});
}

/** Build the unified data guide model used by /daten/, /en/data/, /llms.txt, and /en/llms.txt. */
export function buildDataGuideModel(input: DataGuideInput): DataGuideModel {
	const { locale, site, portal, catalogue, placeList, council, coming, directVotes, releaseFiles } = input;
	const t = copy[locale];
	const d = t.data;
	const release = catalogue.release;
	const ars = catalogue.area.ars;
	const municipality = catalogue.area.name;
	const licence = resolveLicence(release.licence);
	const licenceName = licence.name[locale];
	const releaseDateIso = release.released_at.slice(0, 10);
	const releaseDateFormatted = formatIsoDate(releaseDateIso, locale);
	const releaseTag = `wahlen-data-${release.label}`;
	const githubReleaseUrl = `${portal.sourceCode.replace(/\/+$/, "")}/releases/tag/${releaseTag}`;

	const allFiles: DataFileViewItem[] = releaseFiles.map((file) => {
		const href = datasetFileRoute(release.label, file.path);
		const rawDesc = d.fileDescriptions[file.path] ?? d.fileDescriptionFallback;
		return {
			path: file.path,
			href,
			fullUrl: absUrl(site, href),
			description: fill(rawDesc, { licence: licenceName }),
			sizeText: formatBytes(file.bytes, locale),
			formatLabel: d.formats[file.formatKey] ?? d.formats.other,
			mediaType: file.mediaType,
			licenceName,
			primary: file.primary,
		};
	});

	const primaryFiles = allFiles.filter((f) => f.primary);
	const moreFiles = allFiles.filter((f) => !f.primary);
	const hasLicenceFile = allFiles.some((f) => f.path === "LICENSE.txt");
	const licenceFileHref = hasLicenceFile ? datasetFileRoute(release.label, "LICENSE.txt") : null;

	const datasetPrefixUrl = absUrl(site, datasetPrefixRoute(release.label));
	const apiPrefixRoute = frozenApiPrefixRoute(release.label);
	const apiPrefixUrl = absUrl(site, apiPrefixRoute);
	const aktuellUrl = absUrl(site, AKTUELL_JSON_PATH);
	const openApiUrl = absUrl(site, OPENAPI_PATH);
	const llmsDeUrl = absUrl(site, llmsPath("de"));
	const llmsEnUrl = absUrl(site, llmsPath("en"));
	const askAiUrl = absUrl(site, askAiPath(locale));
	const briefLinks =
		input.briefs && input.briefs.length > 0
			? input.briefs.filter((f) => !f.isIndex).map((f) => ({ promptLabel: f.promptLabel, url: absUrl(site, f.path) }))
			: [{ promptLabel: t.briefs.overviewPromptLabel, url: absUrl(site, briefOverviewPath(locale)) }];

	const sampleElection = catalogue.elections[0] ?? null;
	const samplePlace = placeList?.places[0] ?? null;
	const publishedKinds = publishedElectionKinds(catalogue);
	const sampleKind = publishedKinds[0] ?? null;

	const endpoints: ApiEndpointItem[] = [
		{
			operationPath: "/v1/elections",
			url: frozenApiUrl(site, release.label, "/v1/elections"),
			description: d.apiEndpoints.areas,
		},
		{
			operationPath: `/v1/elections/${ars}`,
			url: frozenApiUrl(site, release.label, `/v1/elections/${ars}`),
			description: d.apiEndpoints.catalogue,
		},
	];
	if (sampleElection) {
		const p = `/v1/elections/${ars}/elections/${sampleElection.slug}`;
		endpoints.push({
			operationPath: p,
			url: frozenApiUrl(site, release.label, p),
			description: fill(d.apiEndpoints.election, { title: sampleElection.title[locale] }),
		});
	}
	if (placeList) {
		endpoints.push({
			operationPath: `/v1/elections/${ars}/places`,
			url: frozenApiUrl(site, release.label, `/v1/elections/${ars}/places`),
			description: d.apiEndpoints.places,
		});
		if (samplePlace) {
			const p = `/v1/elections/${ars}/places/${samplePlace.slug}`;
			endpoints.push({
				operationPath: p,
				url: frozenApiUrl(site, release.label, p),
				description: fill(d.apiEndpoints.place, { place: samplePlace.name }),
			});
		}
	}
	if (sampleKind) {
		const p = `/v1/elections/${ars}/history/${sampleKind}`;
		endpoints.push({
			operationPath: p,
			url: frozenApiUrl(site, release.label, p),
			description: fill(d.apiEndpoints.history, { kind: t.kinds[sampleKind] }),
		});
	}
	endpoints.push({
		operationPath: `/v1/elections/${ars}/turnout`,
		url: frozenApiUrl(site, release.label, `/v1/elections/${ars}/turnout`),
		description: d.apiEndpoints.turnout,
	});
	if (council) {
		endpoints.push({
			operationPath: `/v1/elections/${ars}/council`,
			url: frozenApiUrl(site, release.label, `/v1/elections/${ars}/council`),
			description: d.apiEndpoints.council,
		});
	}
	if (coming) {
		endpoints.push({
			operationPath: `/v1/elections/${ars}/coming`,
			url: frozenApiUrl(site, release.label, `/v1/elections/${ars}/coming`),
			description: d.apiEndpoints.coming,
		});
	}
	if (directVotes) {
		endpoints.push({
			operationPath: `/v1/elections/${ars}/direct-votes`,
			url: frozenApiUrl(site, release.label, `/v1/elections/${ars}/direct-votes`),
			description: d.apiEndpoints.directVotes,
		});
	}

	const latestEndpoints: ApiEndpointItem[] = endpoints.map((ep) => ({
		operationPath: ep.operationPath,
		url: latestFrozenApiUrl(site, ep.operationPath),
		description: ep.description,
	}));
	const workedCatalogueUrl = frozenApiUrl(site, release.label, `/v1/elections/${ars}`);
	const workedElectionUrl = sampleElection
		? frozenApiUrl(site, release.label, `/v1/elections/${ars}/elections/${sampleElection.slug}`)
		: null;
	const latestWorkedCatalogueUrl = latestFrozenApiUrl(site, `/v1/elections/${ars}`);
	const latestWorkedElectionUrl = sampleElection
		? latestFrozenApiUrl(site, `/v1/elections/${ars}/elections/${sampleElection.slug}`)
		: null;
	const workedElectionTitle = sampleElection ? sampleElection.title[locale] : null;
	const hasManifestFile = allFiles.some((f) => f.path === "manifest.json");
	const citeUrl = hasManifestFile ? absUrl(site, datasetFileRoute(release.label, "manifest.json")) : workedCatalogueUrl;

	const citationText = fill(d.citeTemplate, {
		project: portal.projectName,
		municipality,
		label: release.label,
		date: releaseDateFormatted,
		url: citeUrl,
		licence: licenceName,
	});

	const machineFiles: MachineFileItem[] = [
		{
			href: askAiPath(locale),
			label: d.apiAskAiLabel,
			badge: d.apiAskAiBadge,
			accent: true,
			mono: false,
			desc: d.apiAskAiDesc,
		},
		{
			href: briefOverviewPath(locale),
			label: briefOverviewPath(locale),
			badge: locale === "de" ? "Text · DE" : "Text · EN",
			accent: false,
			mono: true,
			desc: d.apiBriefsDesc,
		},
		{
			href: AKTUELL_JSON_PATH,
			label: AKTUELL_JSON_PATH,
			badge: "JSON",
			accent: false,
			mono: true,
			desc: d.apiAktuellDesc,
		},
		{
			href: OPENAPI_PATH,
			label: OPENAPI_PATH,
			badge: "OpenAPI 3.1 (YAML)",
			accent: true,
			mono: true,
			desc: d.apiOpenApiDesc,
		},
		{
			href: llmsPath("de"),
			label: llmsPath("de"),
			badge: "Text · DE",
			accent: false,
			mono: true,
			desc: d.apiLlmsDeDesc,
		},
		{
			href: llmsPath("en"),
			label: llmsPath("en"),
			badge: "Text · EN",
			accent: false,
			mono: true,
			desc: d.apiLlmsEnDesc,
		},
	];

	return {
		municipality,
		ars,
		releaseLabel: release.label,
		releaseTag,
		releaseDateIso,
		releaseDateFormatted,
		licenceId: release.licence,
		licenceName,
		licenceUrl: licence.url,
		coverageText: formatCoverageText(catalogue, locale),
		placesCountText:
			placeList && placeList.places.length > 0
				? fill(d.releasePlacesValue, { count: formatCount(placeList.places.length, locale) })
				: null,
		primaryFiles,
		moreFiles,
		allFiles,
		hasLicenceFile,
		licenceFileHref,
		githubReleaseUrl,
		githubHost: urlHost(githubReleaseUrl),
		datasetPrefixUrl,
		citeUrl,
		apiPrefixRoute,
		apiPrefixUrl,
		latestApiPrefixRoute: LATEST_API_PREFIX,
		latestEndpoints,
		latestWorkedCatalogueUrl,
		latestWorkedElectionUrl,
		aktuellUrl,
		openApiUrl,
		llmsDeUrl,
		llmsEnUrl,
		askAiUrl,
		briefs: briefLinks,
		machineFiles,
		endpoints,
		workedCatalogueUrl,
		workedElectionUrl,
		workedElectionTitle,
		citationText,
		publishedKinds,
		hasPlaces: placeList !== null,
		hasCouncil: council !== null,
		hasComing: coming !== null,
		hasDirectVotes: directVotes !== null,
	};
}

/** Render `/llms.txt` (German) or `/en/llms.txt` (English) from the same DataGuideModel. */
export function renderLlmsTxt(model: DataGuideModel, locale: Locale, site: URL | string): string {
	const t = copy[locale];
	const l = t.data.llms;
	const counterpartLocale: Locale = locale === "de" ? "en" : "de";
	const abs = (pathname: string) => absUrl(site, pathname);

	const portalLines = [
		`- ${l.homeLabel}: ${abs(homePath(locale))}`,
		`- ${l.electionsPageLabel}: ${abs(electionsPath(locale))}`,
		...(model.hasPlaces ? [`- ${l.placesPageLabel}: ${abs(placesPath(locale))}`] : []),
		`- ${l.turnoutPageLabel}: ${abs(turnoutPath(locale))}`,
		...model.publishedKinds.map(
			(kind) => `- ${fill(l.historyPageLabel, { kind: t.kinds[kind] })}: ${abs(historyPath(locale, kind))}`,
		),
		...(model.hasCouncil ? [`- ${l.councilPageLabel}: ${abs(councilPath(locale))}`] : []),
		...(model.hasDirectVotes ? [`- ${l.directVotesPageLabel}: ${abs(directVotesPath(locale))}`] : []),
		...(model.hasComing
			? [`- ${l.datesPageLabel}: ${abs(datesPath(locale))}`, `- ${l.icsLabel}: ${abs(icsPath(locale))}`]
			: []),
		`- ${l.dataPageLabel}: ${abs(dataPath(locale))}`,
		`- ${l.askAiPageLabel}: ${model.askAiUrl}`,
		`- ${l.methodPageLabel}: ${abs(methodPath(locale))}`,
		`- ${l.glossaryPageLabel}: ${abs(glossaryPath(locale))}`,
		`- ${l.counterpartLlmsLabel}: ${abs(llmsPath(counterpartLocale))}`,
	];

	const apiLines = [
		`- ${l.aktuellLabel}: ${model.aktuellUrl}`,
		`- ${l.latestApiPrefixLabel}: \`${model.latestApiPrefixRoute}\` (${l.apiEntryLabel}: ${model.latestEndpoints[0].url})`,
		`- ${l.apiPrefixLabel}: \`${model.apiPrefixRoute}\` (${l.apiEntryLabel}: ${model.endpoints[0].url})`,
		`- ${l.openApiLabel}: ${model.openApiUrl}`,
		...model.latestEndpoints.map((ep) => `- ${ep.description} ${ep.url}`),
	];

	const workedLines = [
		`### ${l.workedHeading}`,
		"",
		l.workedIntro,
		"",
		`curl -s "${model.latestWorkedCatalogueUrl}"`,
		...(model.latestWorkedElectionUrl ? [`curl -s "${model.latestWorkedElectionUrl}"`] : []),
		`# ${l.apiPrefixLabel}: ${model.workedCatalogueUrl}`,
	];

	const fileLines =
		model.allFiles.length > 0
			? model.allFiles.map(
					(file) =>
						`- ${file.path} (${file.formatLabel}, ${file.sizeText}, ${file.licenceName}): ${file.description} ${file.fullUrl}`,
				)
			: [fill(l.filesEmptyNote, { releaseUrl: model.githubReleaseUrl })];

	const lines = [
		`# ${fill(l.title, { municipality: model.municipality })}`,
		"",
		`> ${fill(l.summary, { municipality: model.municipality, ars: model.ars })}`,
		"",
		fill(l.independence, { municipality: model.municipality }),
		"",
		`## ${l.compactHeading}`,
		"",
		l.compactSummary,
		"",
		`- ${l.aktuellLabel}: ${model.aktuellUrl}`,
		...model.briefs.map((b) => `- ${b.promptLabel}: ${b.url}`),
		`- ${l.askAiPageLabel}: ${model.askAiUrl}`,
		"",
		`## ${l.releaseHeading}`,
		"",
		`- ${l.municipalityLabel}: ${model.municipality}`,
		`- ${l.arsLabel}: ${model.ars}`,
		`- ${l.releaseLabel}: ${model.releaseLabel}`,
		`- ${l.releasedAtLabel}: ${model.releaseDateIso}`,
		`- ${l.dataLicenceLabel}: ${model.licenceName} (${model.licenceId}, ${model.licenceUrl})`,
		`- ${l.codeLicenceLabel}: ${t.data.releaseCodeLicenceValue}`,
		`- ${l.electionsLabel}: ${model.coverageText}`,
		...(model.placesCountText ? [`- ${l.placesLabel}: ${model.placesCountText}`] : []),
		"",
		`## ${l.portalHeading}`,
		"",
		...portalLines,
		"",
		`## ${l.apiHeading}`,
		"",
		l.apiNote,
		"",
		...apiLines,
		"",
		...workedLines,
		"",
		`## ${l.filesHeading}`,
		"",
		...fileLines,
		"",
		`## ${l.rulesHeading}`,
		"",
		...l.rules.map((rule) => `- ${rule}`),
		"",
		`## ${l.citeHeading}`,
		"",
		model.citationText,
		"",
	];

	return lines.join("\n");
}
