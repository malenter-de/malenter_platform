// Machine-readable site guide generated at build time from the frozen release
// answers, release manifests, and instance topics (Requirement 13 & hh-web-agents).
// Names no municipality, release label, year, or unit statically; reads all
// prose from `src/copy/en.ts`.

import type { APIRoute } from "astro";
import { fill } from "web-shared/text";
import { copy } from "../copy/index.ts";
import {
	datasetFileRoute,
	datasetPrefixRoute,
	directoryRoute,
	financeStatsDatasetFileRoute,
	financeStatsDatasetPrefixRoute,
	financeStatsFrozenApiPrefixRoute,
	financeStatsFrozenApiUrl,
	financeStatsLatestDatasetPrefixRoute,
	financeStatsLatestFrozenApiPrefixRoute,
	frozenApiPrefixRoute,
	frozenApiUrl,
	investmentsRoute,
	latestDatasetPrefixRoute,
	latestFrozenApiPrefixRoute,
	machineJsonRoutes,
	openApiRoutes,
	populationDatasetFileRoute,
	populationDatasetPrefixRoute,
	populationFrozenApiPrefixRoute,
	populationFrozenApiUrl,
	populationLatestDatasetPrefixRoute,
	populationLatestFrozenApiPrefixRoute,
	routes,
	statisticsRoute,
	supplementRoute,
	topicRoute,
	trendCashRoute,
	trendRoute,
	unitRoute,
} from "../i18n/routes.ts";
import {
	getBudget,
	getFinanceStats,
	getFinanceStatsReleaseFileList,
	getLens,
	getPlan,
	getPopulation,
	getPopulationReleaseFileList,
	getReleaseFileList,
	getSchedules,
	getTaxOverview,
	getTopics,
	type LensId,
	listDocuments,
	type Node,
	readOpenApiSpec,
	resolveMunicipality,
} from "../lib/api/index.ts";
import { getNavigableYears, hasAccountsResult } from "../lib/budget.ts";
import { findWholeBudgetSlugForPlan, loadCashHistoryInputs, prepareCashHistoryModel } from "../lib/cash.ts";
import { loadAndRenderCompactBriefs } from "../lib/compact-brief.ts";
import { groupDocumentedSeriesBreaks } from "../lib/finance-stats.ts";
import { formatOrdinal } from "../lib/format.ts";
import { resolveSupplementedFrozenPaths } from "../lib/openapi.ts";
import { getLatestSupplement } from "../lib/supplements.ts";

function joinPath(...segments: (string | number)[]): string {
	return `/${segments.map(String).join("/")}`;
}

function pickSampleUnit(nodes: readonly Node[]): Node | null {
	return (
		nodes.find((n) => n.kind === "unit" && Boolean(n.unit?.slug) && Boolean(n.code ?? n.unit?.code)) ??
		nodes.find((n) => Boolean(n.unit?.slug)) ??
		null
	);
}

export const GET: APIRoute = async ({ site }) => {
	const selected = await resolveMunicipality();
	const ars = selected.area.ars;
	const [
		budget,
		docList,
		releaseFiles,
		taxOverview,
		schedules,
		population,
		populationFiles,
		financeStats,
		financeStatsFiles,
		topicsList,
	] = await Promise.all([
		getBudget(ars),
		listDocuments(ars),
		getReleaseFileList(),
		getTaxOverview(ars),
		getSchedules(ars),
		getPopulation(ars, selected.area.name),
		getPopulationReleaseFileList(),
		getFinanceStats(ars, selected.area.name),
		getFinanceStatsReleaseFileList(),
		getTopics(ars),
	]);
	const topics = topicsList.topics;
	const t = copy.en.llms;

	const abs = (pathname: string) => (site ? new URL(pathname, site).href : pathname);
	const release = selected.release;
	const planYears = [...selected.plan_years].sort((a, b) => b - a);
	const navigableYears = getNavigableYears(budget);
	const newestNavYear = navigableYears[0]?.fiscal_year ?? planYears[0] ?? null;

	// Resolve concrete sample endpoints from the newest plan so every example URL exists.
	const samplePlanYear = planYears[0] ?? null;
	const samplePlan = samplePlanYear !== null ? await getPlan(ars, samplePlanYear) : null;
	const sampleLenses: LensId[] = samplePlan?.lenses.length ? [...samplePlan.lenses] : ["task"];
	const primaryLens: LensId = sampleLenses.includes("task") ? "task" : sampleLenses[0];
	const sampleLensTree = samplePlanYear !== null ? await getLens(ars, samplePlanYear, primaryLens) : null;
	const sampleUnitNode = sampleLensTree ? pickSampleUnit(sampleLensTree.nodes) : null;
	const wholeBudgetSlug =
		samplePlanYear !== null ? await findWholeBudgetSlugForPlan(ars, samplePlanYear, sampleLenses) : null;
	const cashInputs = await loadCashHistoryInputs(ars, budget);
	const hasCashSection = prepareCashHistoryModel(cashInputs, "en") !== null;

	const totalHeldBack = docList.documents.reduce((sum, doc) => sum + doc.held_back, 0);
	const accountsYears = docList.documents
		.filter((doc) => doc.kind === "annual_accounts")
		.map((doc) => doc.plan_year)
		.sort((a, b) => b - a);
	const sampleAccountsYear = accountsYears[0] ?? null;

	const apiPrefix = frozenApiPrefixRoute(release.label);
	const latestApiPrefix = latestFrozenApiPrefixRoute();
	const labelledFilesPrefix = datasetPrefixRoute(release.label);
	const latestFilesPrefix = latestDatasetPrefixRoute();
	const apiRootUrl = frozenApiUrl(site, release.label, joinPath("v1", "budget"));
	const apiBudgetUrl = frozenApiUrl(site, release.label, joinPath("v1", "budget", ars));
	const apiDocumentsUrl = frozenApiUrl(site, release.label, joinPath("v1", "budget", ars, "documents"));
	const apiTaxOverviewUrl =
		taxOverview !== null ? frozenApiUrl(site, release.label, joinPath("v1", "budget", ars, "tax-overview")) : null;
	const apiSchedulesUrl =
		schedules !== null ? frozenApiUrl(site, release.label, joinPath("v1", "budget", ars, "schedules")) : null;
	const apiAccountsUrl =
		sampleAccountsYear !== null
			? frozenApiUrl(site, release.label, joinPath("v1", "budget", ars, "accounts", sampleAccountsYear))
			: null;
	const apiPlanUrl =
		samplePlanYear !== null
			? frozenApiUrl(site, release.label, joinPath("v1", "budget", ars, "plans", samplePlanYear))
			: null;
	const apiLensUrls =
		samplePlanYear !== null
			? sampleLenses.map((lens) => ({
					lens,
					url: frozenApiUrl(
						site,
						release.label,
						joinPath("v1", "budget", ars, "plans", samplePlanYear, "lenses", lens),
					),
				}))
			: [];
	const primaryLensUrl = apiLensUrls.find((entry) => entry.lens === primaryLens)?.url ?? apiLensUrls[0]?.url ?? null;
	const sampleIncomeYear = newestNavYear ?? samplePlanYear;
	const apiIncomeUrl =
		sampleIncomeYear !== null
			? frozenApiUrl(site, release.label, joinPath("v1", "budget", ars, "income", sampleIncomeYear))
			: null;
	const sampleUnitSlug = sampleUnitNode?.unit?.slug ?? null;
	const apiUnitUrl =
		samplePlanYear !== null && sampleUnitSlug
			? frozenApiUrl(
					site,
					release.label,
					joinPath("v1", "budget", ars, "plans", samplePlanYear, "units", sampleUnitSlug),
				)
			: null;

	// Supplemented plan years expose dedicated comparison pages and frozen original answers
	// derived from `x-frozen: when-supplemented` operations in the OpenAPI spec.
	const supplementedPlans = [...budget.plans]
		.filter((entry) => (entry.supplements?.length ?? 0) > 0)
		.sort((a, b) => b.plan_year - a.plan_year);
	const haushaltSpecYaml = supplementedPlans.length > 0 ? await readOpenApiSpec("haushalt") : "";
	const supplementPageLines: string[] = [];
	const originalApiLines: string[] = [];
	for (const entry of supplementedPlans) {
		const latest = getLatestSupplement(entry.supplements);
		const ordinal = formatOrdinal(latest?.number ?? 1, "en");
		supplementPageLines.push(
			`- ${fill(t.supplementDeLabel, { ordinal, year: entry.plan_year })}: ${abs(supplementRoute("de", entry.plan_year))}`,
			`- ${fill(t.supplementEnLabel, { ordinal, year: entry.plan_year })}: ${abs(supplementRoute("en", entry.plan_year))}`,
		);
		const planDetail =
			entry.plan_year === samplePlanYear && samplePlan ? samplePlan : await getPlan(ars, entry.plan_year);
		const frozenOps = resolveSupplementedFrozenPaths(haushaltSpecYaml, {
			ars,
			planYear: entry.plan_year,
			lenses: planDetail.lenses,
			hasSupplements: true,
		});
		for (const op of frozenOps) {
			const url = frozenApiUrl(site, release.label, op.resolvedPath);
			const fallbackScope = op.lens ? [String(entry.plan_year), op.lens].join(", ") : String(entry.plan_year);
			const fallbackBase = op.summary || op.operationId;
			const label =
				op.operationId === "getOriginalPlan"
					? fill(t.apiOriginalPlanLabel, { year: entry.plan_year })
					: op.operationId === "getOriginalLens" && op.lens
						? fill(t.apiOriginalLensLabel, { year: entry.plan_year, lens: op.lens })
						: [fallbackBase, `(${fallbackScope})`].join(" ");
			originalApiLines.push(`- ${label}: ${url}`);
		}
	}

	const [briefsDe, briefsEn] = (
		await Promise.all([loadAndRenderCompactBriefs("de", site), loadAndRenderCompactBriefs("en", site)])
	).map((list) => list.filter((f) => !f.isIndex));
	const askAiDeUrl = abs(routes.askAi.de);
	const askAiEnUrl = abs(routes.askAi.en);
	const openApiUrl = abs(openApiRoutes.haushalt);
	const questionsDeUrl = abs(routes.questions.de);
	const questionsEnUrl = abs(routes.questions.en);
	const glossaryDeUrl = abs(routes.glossary.de);
	const glossaryEnUrl = abs(routes.glossary.en);
	const glossaryJsonUrl = abs(machineJsonRoutes.glossary);
	const methodDeUrl = abs(routes.method.de);
	const methodEnUrl = abs(routes.method.en);
	const dataDeUrl = abs(routes.data.de);
	const dataEnUrl = abs(routes.data.en);
	const trendDeUrl = abs(trendRoute("de"));
	const trendEnUrl = abs(trendRoute("en"));
	const topicsJsonUrl = abs(machineJsonRoutes.topics);
	const directoryDeUrl = newestNavYear !== null ? abs(directoryRoute("de", newestNavYear)) : null;
	const directoryEnUrl = newestNavYear !== null ? abs(directoryRoute("en", newestNavYear)) : null;

	// Resolve live curated topic pages for the newest matching navigable year from `getTopics`.
	const topicPageLines: string[] = [];
	let topicPagesYear: number | null = null;
	if (topics.length > 0) {
		for (const topic of topics) {
			const pageYears = topic.years
				.filter((y) => y.has_page && y.parts.length > 0)
				.sort((a, b) => b.fiscal_year - a.fiscal_year);
			const newest = pageYears[0];
			if (!newest) continue;
			if (topicPagesYear === null) topicPagesYear = newest.fiscal_year;
			const deUrl = abs(topicRoute("de", newest.fiscal_year, topic.id));
			const enUrl = abs(topicRoute("en", newest.fiscal_year, topic.id));
			const line =
				topic.codes.length > 0
					? fill(t.topicPageItemWithCodes, {
							name: topic.name_en,
							codes: topic.codes.join(", "),
							deUrl,
							enUrl,
						})
					: fill(t.topicPageItemWithoutCodes, { name: topic.name_en, deUrl, enUrl });
			topicPageLines.push(`- ${line}`);
		}
	}

	const fileLines = releaseFiles.map((fileName) => `- ${fileName}: ${abs(datasetFileRoute(release.label, fileName))}`);
	const amountsCsvUrl = releaseFiles.includes("amounts.csv")
		? abs(datasetFileRoute(release.label, "amounts.csv"))
		: null;
	const taxOverviewCsvUrl = releaseFiles.includes("tax_overview.csv")
		? abs(datasetFileRoute(release.label, "tax_overview.csv"))
		: null;

	const workedSection: string[] = [`## ${t.workedHeading}`, ""];
	if (apiPlanUrl) {
		const totalParts = [fill(t.workedTotalBody, { budgetUrl: apiBudgetUrl, planUrl: apiPlanUrl })];
		if (apiAccountsUrl) {
			totalParts.push(fill(t.workedTotalAccountsAddendum, { accountsUrl: apiAccountsUrl }));
		}
		workedSection.push(`### ${t.workedTotalTitle}`, "", totalParts.join(" "), "");
	}
	if (primaryLensUrl && apiUnitUrl && sampleUnitNode && sampleUnitSlug) {
		const unitCode = sampleUnitNode.code ?? sampleUnitNode.unit?.code ?? "—";
		workedSection.push(
			`### ${t.workedUnitTitle}`,
			"",
			fill(t.workedUnitBody, {
				topicsJsonUrl,
				lensUrl: primaryLensUrl,
				unitLabel: sampleUnitNode.label,
				unitCode,
				unitSlug: sampleUnitSlug,
				unitUrl: apiUnitUrl,
				budgetUrl: apiBudgetUrl,
				trendUrl: trendDeUrl,
			}),
			"",
		);
	}
	if (apiIncomeUrl) {
		const taxParts = [fill(t.workedTaxBody, { incomeUrl: apiIncomeUrl })];
		if (apiTaxOverviewUrl) {
			taxParts.push(fill(t.workedTaxOverviewAddendum, { taxOverviewUrl: apiTaxOverviewUrl }));
		}
		if (taxOverviewCsvUrl) {
			taxParts.push(fill(t.workedTaxOverviewCsvAddendum, { taxOverviewCsvUrl }));
		}
		if (amountsCsvUrl) {
			taxParts.push(fill(t.workedTaxCsvAddendum, { amountsCsvUrl }));
		}
		workedSection.push(`### ${t.workedTaxTitle}`, "", taxParts.join(" "), "");
	}

	const populationSection: string[] = [];
	if (population) {
		const popLabel = population.release.label;
		const firstDate = population.figures[0]?.reference_date ?? "";
		const lastDate = population.figures[population.figures.length - 1]?.reference_date ?? "";
		const popFileLines = populationFiles.map(
			(fileName) => `- ${fileName}: ${abs(populationDatasetFileRoute(popLabel, fileName))}`,
		);
		const popApiPrefix = populationFrozenApiPrefixRoute(popLabel);
		const popLatestApiPrefix = populationLatestFrozenApiPrefixRoute();
		const popLabelledFilesPrefix = populationDatasetPrefixRoute(popLabel);
		const popLatestFilesPrefix = populationLatestDatasetPrefixRoute();
		const popOpenApiUrl = abs(openApiRoutes.bevoelkerung);
		const popApiAreasUrl = populationFrozenApiUrl(site, popLabel, joinPath("v1", "population"));
		const popApiAreaUrl = populationFrozenApiUrl(site, popLabel, joinPath("v1", "population", ars));
		populationSection.push(
			`## ${t.populationHeading}`,
			"",
			t.populationSummary,
			"",
			fill(t.latestCitationNote, {
				latestPrefix: popLatestFilesPrefix,
				latestApiPrefix: popLatestApiPrefix,
				labelledPrefix: popLabelledFilesPrefix,
				labelledApiPrefix: popApiPrefix,
			}),
			"",
			`- ${t.releaseLabel}: ${popLabel}`,
			`- ${t.releasedAtLabel}: ${population.release.released_at}`,
			`- ${t.licenceLabel}: ${population.release.licence}`,
			`- ${t.populationPublisherLabel}: ${population.source.publisher}`,
			`- ${t.populationSourceUrlLabel}: ${population.source.address}`,
			...(firstDate && lastDate
				? [`- ${t.populationDatesLabel}: ${fill(t.populationDateRange, { first: firstDate, last: lastDate })}`]
				: []),
			`- ${t.populationApiPrefixLabel}: \`${popApiPrefix}\``,
			`- ${t.populationApiLatestPrefixLabel}: \`${popLatestApiPrefix}\``,
			`- ${t.populationOpenApiLabel}: ${popOpenApiUrl}`,
			`- ${t.populationApiAreasLabel}: ${popApiAreasUrl}`,
			`- ${t.populationApiAreaLabel}: ${popApiAreaUrl}`,
			...(popFileLines.length > 0 ? ["", `### ${t.populationFilesHeading}`, "", ...popFileLines] : []),
			"",
		);
	}

	const financeStatsSection: string[] = [];
	if (financeStats) {
		const fsLabel = financeStats.release.label;
		const years = financeStats.indicators.flatMap((ind) => ind.values.map((v) => v.fiscal_year));
		const firstYear = years.length > 0 ? Math.min(...years) : null;
		const lastYear = years.length > 0 ? Math.max(...years) : null;
		const fsFileLines = financeStatsFiles.map(
			(fileName) => `- ${fileName}: ${abs(financeStatsDatasetFileRoute(fsLabel, fileName))}`,
		);
		const fsSourceLines = financeStats.sources.map(
			(src) =>
				`- ${fill(t.financeStatsSourceLine, {
					publisher: src.publisher,
					title: src.title,
					address: src.address,
					licence: src.licence,
				})}`,
		);
		const fsApiPrefix = financeStatsFrozenApiPrefixRoute(fsLabel);
		const fsLatestApiPrefix = financeStatsLatestFrozenApiPrefixRoute();
		const fsLabelledFilesPrefix = financeStatsDatasetPrefixRoute(fsLabel);
		const fsLatestFilesPrefix = financeStatsLatestDatasetPrefixRoute();
		const fsOpenApiUrl = abs(openApiRoutes.finanzstatistik);
		const fsApiAreasUrl = financeStatsFrozenApiUrl(site, fsLabel, joinPath("v1", "finance-stats"));
		const fsApiAreaUrl = financeStatsFrozenApiUrl(site, fsLabel, joinPath("v1", "finance-stats", ars));
		const fsBreakLines = groupDocumentedSeriesBreaks(financeStats, taxOverview, "en").map(
			(brk) =>
				`- ${fill(t.financeStatsBreakLine, {
					year: brk.year,
					kind: brk.kind,
					series: brk.series.join("; "),
					text: brk.text,
				})}`,
		);
		financeStatsSection.push(
			`## ${t.financeStatsHeading}`,
			"",
			t.financeStatsSummary,
			"",
			fill(t.latestCitationNote, {
				latestPrefix: fsLatestFilesPrefix,
				latestApiPrefix: fsLatestApiPrefix,
				labelledPrefix: fsLabelledFilesPrefix,
				labelledApiPrefix: fsApiPrefix,
			}),
			"",
			`- ${t.releaseLabel}: ${fsLabel}`,
			`- ${t.releasedAtLabel}: ${financeStats.release.released_at}`,
			`- ${t.licenceLabel}: ${financeStats.release.licence}`,
			...(firstYear !== null && lastYear !== null
				? [
						`- ${t.financeStatsYearsLabel}: ${fill(t.financeStatsYearRange, { first: firstYear, last: lastYear, count: financeStats.indicators.length })}`,
					]
				: []),
			`- ${t.financeStatsPageDeLabel}: ${abs(statisticsRoute("de"))}`,
			`- ${t.financeStatsPageEnLabel}: ${abs(statisticsRoute("en"))}`,
			`- ${t.financeStatsApiPrefixLabel}: \`${fsApiPrefix}\``,
			`- ${t.financeStatsApiLatestPrefixLabel}: \`${fsLatestApiPrefix}\``,
			`- ${t.financeStatsOpenApiLabel}: ${fsOpenApiUrl}`,
			`- ${t.financeStatsApiAreasLabel}: ${fsApiAreasUrl}`,
			`- ${t.financeStatsApiAreaLabel}: ${fsApiAreaUrl}`,
			...(fsBreakLines.length > 0 ? ["", `### ${t.financeStatsBreaksHeading}`, "", ...fsBreakLines] : []),
			...(fsSourceLines.length > 0 ? ["", `### ${t.financeStatsSourcesHeading}`, "", ...fsSourceLines] : []),
			...(fsFileLines.length > 0 ? ["", `### ${t.financeStatsFilesHeading}`, "", ...fsFileLines] : []),
			"",
		);
	}

	const licencesSection = [
		`## ${t.licencesHeading}`,
		"",
		`- ${t.licenceCodeLine}`,
		`- ${fill(t.licenceBudgetLine, { label: release.label, licence: release.licence })}`,
		...(population
			? [`- ${fill(t.licencePopulationLine, { label: population.release.label, licence: population.release.licence })}`]
			: []),
		...(financeStats
			? [
					`- ${fill(t.licenceFinanceStatsLine, {
						label: financeStats.release.label,
						licence: financeStats.release.licence,
					})}`,
				]
			: []),
		"",
	];

	const fiscalYearsSummary = (budget.years ?? [])
		.map((y) =>
			fill(t.fiscalYearItem, {
				year: y.fiscal_year,
				status: y.status === "actual" && !hasAccountsResult(y) ? "provisional result" : y.status,
			}),
		)
		.join(", ");

	const carryoverDeUrl =
		sampleAccountsYear !== null
			? `${abs(investmentsRoute("de", sampleAccountsYear, "default"))}#${copy.de.carryover.sectionId}`
			: null;
	const carryoverEnUrl =
		sampleAccountsYear !== null
			? `${abs(investmentsRoute("en", sampleAccountsYear, "default"))}#${copy.en.carryover.sectionId}`
			: null;

	const lines = [
		`# ${fill(t.title, { municipality: selected.area.name })}`,
		"",
		`> ${fill(t.summary, { municipality: selected.area.name, ars })}`,
		"",
		`${copy.en.prototype.label}: ${copy.en.prototype.text}`,
		"",
		`## ${t.compactHeading}`,
		"",
		t.compactSummary,
		"",
		`### ${t.compactDeHeading}`,
		"",
		...briefsDe.map((b) => `- ${fill(t.compactFileLine, { label: b.promptLabel, url: abs(b.path) })}`),
		`- ${t.askAiDeLabel}: ${askAiDeUrl}`,
		"",
		`### ${t.compactEnHeading}`,
		"",
		...briefsEn.map((b) => `- ${fill(t.compactFileLine, { label: b.promptLabel, url: abs(b.path) })}`),
		`- ${t.askAiEnLabel}: ${askAiEnUrl}`,
		"",
		`## ${t.releaseHeading}`,
		"",
		`- ${t.municipalityLabel}: ${selected.area.name}`,
		`- ${t.arsLabel}: ${ars}`,
		`- ${t.releaseLabel}: ${release.label}`,
		`- ${t.releasedAtLabel}: ${release.released_at}`,
		`- ${t.licenceLabel}: ${release.licence}`,
		`- ${t.codeLicenceLabel}: ${t.codeLicenceValue}`,
		`- ${t.planYearsLabel}: ${planYears.join(", ")}`,
		`- ${t.fiscalYearsLabel}: ${fiscalYearsSummary}`,
		"",
		`## ${t.portalHeading}`,
		"",
		`- ${t.questionsDeLabel}: ${questionsDeUrl}`,
		`- ${t.questionsEnLabel}: ${questionsEnUrl}`,
		`- ${t.glossaryDeLabel}: ${glossaryDeUrl}`,
		`- ${t.glossaryEnLabel}: ${glossaryEnUrl}`,
		`- ${t.glossaryJsonLabel}: ${glossaryJsonUrl}`,
		`- ${t.methodDeLabel}: ${methodDeUrl}`,
		`- ${t.methodEnLabel}: ${methodEnUrl}`,
		`- ${t.dataDeLabel}: ${dataDeUrl}`,
		`- ${t.dataEnLabel}: ${dataEnUrl}`,
		`- ${t.trendDeLabel}: ${trendDeUrl}`,
		`- ${t.trendEnLabel}: ${trendEnUrl}`,
		...(hasCashSection
			? [`- ${t.cashDeLabel}: ${abs(trendCashRoute("de"))}`, `- ${t.cashEnLabel}: ${abs(trendCashRoute("en"))}`]
			: []),
		...(sampleAccountsYear !== null && carryoverDeUrl && carryoverEnUrl
			? [
					`- ${fill(t.carryoverDeLabel, { year: sampleAccountsYear })}: ${carryoverDeUrl}`,
					`- ${fill(t.carryoverEnLabel, { year: sampleAccountsYear })}: ${carryoverEnUrl}`,
				]
			: []),
		...(newestNavYear !== null && wholeBudgetSlug
			? [
					`- ${fill(t.wholeBudgetDeLabel, { year: newestNavYear })}: ${abs(unitRoute("de", newestNavYear, wholeBudgetSlug, "default"))}`,
					`- ${fill(t.wholeBudgetEnLabel, { year: newestNavYear })}: ${abs(unitRoute("en", newestNavYear, wholeBudgetSlug, "default"))}`,
				]
			: []),
		...(newestNavYear !== null && directoryDeUrl && directoryEnUrl
			? [
					`- ${fill(t.directoryDeLabel, { year: newestNavYear })}: ${directoryDeUrl}`,
					`- ${fill(t.directoryEnLabel, { year: newestNavYear })}: ${directoryEnUrl}`,
				]
			: []),
		...supplementPageLines,
		`- ${t.topicsJsonLabel}: ${topicsJsonUrl}`,
		...(topicPageLines.length > 0 && topicPagesYear !== null
			? ["", `### ${fill(t.topicsPagesHeading, { year: topicPagesYear })}`, "", ...topicPageLines]
			: []),
		"",
		`## ${t.apiHeading}`,
		"",
		t.apiFrozenNote,
		"",
		fill(t.latestCitationNote, {
			latestPrefix: latestFilesPrefix,
			latestApiPrefix,
			labelledPrefix: labelledFilesPrefix,
			labelledApiPrefix: apiPrefix,
		}),
		"",
		`- ${t.apiPrefixLabel}: \`${apiPrefix}\``,
		`- ${t.apiLatestPrefixLabel}: \`${latestApiPrefix}\``,
		`- ${t.openApiLabel}: ${openApiUrl}`,
		`- ${t.apiEntryLabel}: ${apiRootUrl}`,
		`- ${t.apiBudgetLabel}: ${apiBudgetUrl}`,
		`- ${totalHeldBack > 0 ? t.apiDocumentsLabel : t.apiDocumentsLabelNoHeldBack}: ${apiDocumentsUrl}`,
		...(apiTaxOverviewUrl ? [`- ${t.apiTaxOverviewLabel}: ${apiTaxOverviewUrl}`] : []),
		...(apiSchedulesUrl ? [`- ${t.apiSchedulesLabel}: ${apiSchedulesUrl}`] : []),
		...(apiAccountsUrl && sampleAccountsYear !== null
			? [`- ${fill(t.apiAccountsLabel, { year: sampleAccountsYear })}: ${apiAccountsUrl}`]
			: [`- ${fill(t.apiAccountsMissingNote, { ars })}`]),
		...(apiIncomeUrl && sampleIncomeYear !== null
			? [`- ${fill(t.apiIncomeLabel, { year: sampleIncomeYear })}: ${apiIncomeUrl}`]
			: []),
		...(apiPlanUrl && samplePlanYear !== null
			? [`- ${fill(t.apiPlanLabel, { year: samplePlanYear })}: ${apiPlanUrl}`]
			: []),
		...(samplePlanYear !== null
			? apiLensUrls.map(
					(entry) => `- ${fill(t.apiLensLabel, { year: samplePlanYear, lens: entry.lens })}: ${entry.url}`,
				)
			: []),
		...(apiUnitUrl && samplePlanYear !== null
			? [`- ${fill(t.apiUnitLabel, { year: samplePlanYear })}: ${apiUnitUrl}`]
			: []),
		...originalApiLines,
		"",
		...workedSection,
		`## ${t.joinHeading}`,
		"",
		t.joinRuleBody,
		"",
		`## ${t.filesHeading}`,
		"",
		...fileLines,
		"",
		t.amountsRowNote,
		"",
		...populationSection,
		...financeStatsSection,
		...licencesSection,
	];

	return new Response(lines.join("\n"), {
		headers: { "Content-Type": "text/plain; charset=utf-8" },
	});
};
