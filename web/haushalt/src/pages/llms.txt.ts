// Machine-readable site guide generated at build time from the frozen release
// answers, release manifests, and instance topics (Requirement 13 & hh-web-agents).
// Names no municipality, release label, year, or unit statically; reads all
// prose from `src/copy/en.ts`.

import type { APIRoute } from "astro";
import { copy } from "../copy/index.ts";
import {
	datasetFileRoute,
	developmentRoute,
	directoryRoute,
	financeStatsDatasetFileRoute,
	financeStatsFrozenApiPrefixRoute,
	financeStatsFrozenApiUrl,
	frozenApiPrefixRoute,
	frozenApiUrl,
	machineJsonRoutes,
	openApiRoutes,
	populationDatasetFileRoute,
	populationFrozenApiPrefixRoute,
	populationFrozenApiUrl,
	routes,
	statisticsRoute,
	supplementRoute,
	topicRoute,
	trendRoute,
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
	getTaxOverview,
	type LensId,
	listDocuments,
	loadTopics,
	type Node,
	readOpenApiSpec,
	resolveMunicipality,
} from "../lib/api/index.ts";
import { getNavigableYears, indexLensTree } from "../lib/budget.ts";
import { loadAndRenderCompactBriefs } from "../lib/compact-brief.ts";
import { formatOrdinal } from "../lib/format.ts";
import { resolveSupplementedFrozenPaths } from "../lib/openapi.ts";
import { getLatestSupplement } from "../lib/supplements.ts";
import { fill } from "../lib/text.ts";
import { codeMatchesPattern, resolveTopicParts } from "../lib/topics.ts";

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

function pickTaxSampleUnit(nodes: readonly Node[], fallback: Node | null): Node | null {
	const matchCode = (pattern: string) =>
		nodes.find((n) => Boolean(n.unit?.slug) && codeMatchesPattern(n.code ?? n.unit?.code, pattern));
	return matchCode("6.1.1") ?? matchCode("6.1.2") ?? fallback;
}

export const GET: APIRoute = async ({ site }) => {
	const selected = await resolveMunicipality();
	const ars = selected.area.ars;
	const [
		budget,
		docList,
		releaseFiles,
		taxOverview,
		population,
		populationFiles,
		financeStats,
		financeStatsFiles,
		topics,
	] = await Promise.all([
		getBudget(ars),
		listDocuments(ars),
		getReleaseFileList(),
		getTaxOverview(ars),
		getPopulation(ars, selected.area.name),
		getPopulationReleaseFileList(),
		getFinanceStats(ars, selected.area.name),
		getFinanceStatsReleaseFileList(),
		loadTopics(ars),
	]);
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
	const taxUnitNode = sampleLensTree ? pickTaxSampleUnit(sampleLensTree.nodes, sampleUnitNode) : null;

	const accountsYears = docList.documents
		.filter((doc) => doc.kind === "annual_accounts")
		.map((doc) => doc.plan_year)
		.sort((a, b) => b - a);
	const sampleAccountsYear = accountsYears[0] ?? null;

	const apiPrefix = frozenApiPrefixRoute(release.label);
	const apiRootUrl = frozenApiUrl(site, release.label, joinPath("v1", "budget"));
	const apiBudgetUrl = frozenApiUrl(site, release.label, joinPath("v1", "budget", ars));
	const apiDocumentsUrl = frozenApiUrl(site, release.label, joinPath("v1", "budget", ars, "documents"));
	const apiTaxOverviewUrl =
		taxOverview !== null ? frozenApiUrl(site, release.label, joinPath("v1", "budget", ars, "tax-overview")) : null;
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
	const sampleUnitSlug = sampleUnitNode?.unit?.slug ?? null;
	const apiUnitUrl =
		samplePlanYear !== null && sampleUnitSlug
			? frozenApiUrl(
					site,
					release.label,
					joinPath("v1", "budget", ars, "plans", samplePlanYear, "units", sampleUnitSlug),
				)
			: null;
	const taxUnitSlug = taxUnitNode?.unit?.slug ?? sampleUnitSlug;
	const taxUnitUrl =
		samplePlanYear !== null && taxUnitSlug
			? frozenApiUrl(site, release.label, joinPath("v1", "budget", ars, "plans", samplePlanYear, "units", taxUnitSlug))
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

	// Resolve live curated topic pages for the newest matching navigable year.
	const topicPageLines: string[] = [];
	let topicPagesYear: number | null = null;
	if (topics.length > 0 && navigableYears.length > 0) {
		const taskIndexByPlanYear = new Map<number, ReturnType<typeof indexLensTree>>();
		if (samplePlanYear !== null && sampleLensTree && primaryLens === "task") {
			taskIndexByPlanYear.set(samplePlanYear, indexLensTree(sampleLensTree));
		}
		for (const fy of navigableYears) {
			if (!taskIndexByPlanYear.has(fy.best.plan_year)) {
				const plan = await getPlan(ars, fy.best.plan_year);
				if (plan.lenses.includes("task")) {
					const tree = await getLens(ars, fy.best.plan_year, "task");
					taskIndexByPlanYear.set(fy.best.plan_year, indexLensTree(tree));
				}
			}
		}
		for (const topic of topics) {
			for (const fy of navigableYears) {
				const idx = taskIndexByPlanYear.get(fy.best.plan_year);
				if (!idx) continue;
				const resolved = resolveTopicParts(topic, idx, { fiscalYear: fy.fiscal_year, role: fy.best.role });
				if (resolved.parts.length === 0) continue;
				if (topicPagesYear === null) topicPagesYear = fy.fiscal_year;
				const deUrl = abs(topicRoute("de", fy.fiscal_year, topic.id));
				const enUrl = abs(topicRoute("en", fy.fiscal_year, topic.id));
				const line =
					topic.codes.length > 0
						? fill(t.topicPageItemWithCodes, {
								name: topic.nameEn,
								codes: topic.codes.join(", "),
								deUrl,
								enUrl,
							})
						: fill(t.topicPageItemWithoutCodes, { name: topic.nameEn, deUrl, enUrl });
				topicPageLines.push(`- ${line}`);
				break;
			}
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
	if (primaryLensUrl && taxUnitUrl) {
		const taxParts = [fill(t.workedTaxBody, { lensUrl: primaryLensUrl, taxUnitUrl })];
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
		const popOpenApiUrl = abs(openApiRoutes.bevoelkerung);
		const popApiAreasUrl = populationFrozenApiUrl(site, popLabel, joinPath("v1", "population"));
		const popApiAreaUrl = populationFrozenApiUrl(site, popLabel, joinPath("v1", "population", ars));
		populationSection.push(
			`## ${t.populationHeading}`,
			"",
			t.populationSummary,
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
		const fsOpenApiUrl = abs(openApiRoutes.finanzstatistik);
		const fsApiAreasUrl = financeStatsFrozenApiUrl(site, fsLabel, joinPath("v1", "finance-stats"));
		const fsApiAreaUrl = financeStatsFrozenApiUrl(site, fsLabel, joinPath("v1", "finance-stats", ars));
		const fsBreakLines: string[] = [];
		const seenFsBreaks = new Set<string>();
		for (const ind of financeStats.indicators) {
			for (const brk of ind.breaks ?? []) {
				const text = brk.text_en.trim();
				const key = `${brk.fiscal_year}:${brk.kind}:${text}`;
				if (seenFsBreaks.has(key)) continue;
				seenFsBreaks.add(key);
				fsBreakLines.push(
					`- ${fill(t.financeStatsBreakLine, {
						year: brk.fiscal_year,
						kind: brk.kind,
						series: ind.label_en,
						text,
					})}`,
				);
			}
		}
		if (taxOverview?.breaks?.length) {
			for (const brk of taxOverview.breaks) {
				const text = brk.text_en.trim();
				const key = `${brk.fiscal_year}:${brk.kind}:${text}`;
				if (seenFsBreaks.has(key)) continue;
				seenFsBreaks.add(key);
				fsBreakLines.push(
					`- ${fill(t.financeStatsBreakLine, {
						year: brk.fiscal_year,
						kind: brk.kind,
						series: copy.en.development.overviewResultLegend,
						text,
					})}`,
				);
			}
		}
		financeStatsSection.push(
			`## ${t.financeStatsHeading}`,
			"",
			t.financeStatsSummary,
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
			`- ${t.developmentPageDeLabel}: ${abs(developmentRoute("de"))}`,
			`- ${t.developmentPageEnLabel}: ${abs(developmentRoute("en"))}`,
			`- ${t.financeStatsApiPrefixLabel}: \`${fsApiPrefix}\``,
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
		.map((y) => fill(t.fiscalYearItem, { year: y.fiscal_year, status: y.status }))
		.join(", ");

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
		`- ${t.glossaryDeLabel}: ${glossaryDeUrl}`,
		`- ${t.glossaryEnLabel}: ${glossaryEnUrl}`,
		`- ${t.glossaryJsonLabel}: ${glossaryJsonUrl}`,
		`- ${t.methodDeLabel}: ${methodDeUrl}`,
		`- ${t.methodEnLabel}: ${methodEnUrl}`,
		`- ${t.dataDeLabel}: ${dataDeUrl}`,
		`- ${t.dataEnLabel}: ${dataEnUrl}`,
		`- ${t.trendDeLabel}: ${trendDeUrl}`,
		`- ${t.trendEnLabel}: ${trendEnUrl}`,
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
		`- ${t.apiPrefixLabel}: \`${apiPrefix}\``,
		`- ${t.openApiLabel}: ${openApiUrl}`,
		`- ${t.apiEntryLabel}: ${apiRootUrl}`,
		`- ${t.apiBudgetLabel}: ${apiBudgetUrl}`,
		`- ${t.apiDocumentsLabel}: ${apiDocumentsUrl}`,
		...(apiTaxOverviewUrl ? [`- ${t.apiTaxOverviewLabel}: ${apiTaxOverviewUrl}`] : []),
		...(apiAccountsUrl && sampleAccountsYear !== null
			? [`- ${fill(t.apiAccountsLabel, { year: sampleAccountsYear })}: ${apiAccountsUrl}`]
			: [`- ${fill(t.apiAccountsMissingNote, { ars })}`]),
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
