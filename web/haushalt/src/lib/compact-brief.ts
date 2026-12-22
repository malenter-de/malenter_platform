// Pure builder and loader for the self-contained plain-text compact budget brief:
//   - German:  /haushalt-kompakt.txt
//   - English: /en/budget-brief.txt
//
// Generated at build time strictly from the same frozen API answers and domain
// helpers as the HTML pages. Never names a municipality, year or unit in code;
// reads all localized wording from `src/copy/`. Enforces the 60,000-byte UTF-8
// limit, progressively shortening section 9 (individual units) first before
// failing loudly with the exact byte size if still above the limit.

import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import {
	dataDocumentsRoute,
	directoryRoute,
	incomeKindRoute,
	incomeRoute,
	investmentsRoute,
	routes,
	statisticsRoute,
	supplementRoute,
	topicRoute,
	trendRoute,
	unitRoute,
	yearRoute,
} from "../i18n/routes.ts";
import {
	type AnnualAccounts,
	type Budget,
	type Document,
	type FinanceStats,
	type FiscalYear,
	getAccounts,
	getBudget,
	getFinanceStats,
	getLens,
	getOriginalLens,
	getOriginalPlan,
	getPlan,
	getPopulation,
	getUnit,
	type LensTree,
	listDocuments,
	loadTopics,
	type Plan,
	type Population,
	resolveMunicipality,
	type TopicConfig,
	type UnitDetail,
} from "./api/index.ts";
import {
	type ColumnRef,
	getChildTargetHref,
	getColumnFigure,
	getNavigableYears,
	getPlanningYears,
	hasAccountsResult,
	hasPlanActualColumn,
	type LensIndex,
	selectOverviewHighlights,
	sortChildrenByExpenses,
} from "./budget.ts";
import { loadPlanSnapshots, type PlanSnapshot } from "./compare.ts";
import { prepareFinanceStatsPageModel } from "./finance-stats.ts";
import {
	formatDate,
	formatEuroExact,
	formatInteger,
	formatOrdinal,
	formatPercentValue,
	formatSignedChangeExact,
} from "./format.ts";
import { countHeldBackBreakdown } from "./held-back.ts";
import {
	extractDistrictStateLevies,
	extractIncomeKindsFromAccounts,
	extractIncomeKindsFromNode,
	extractRowAccounts,
	findGeneralFinanceUnits,
	getRootKindAmount,
	loadGeneralFinanceUnitDetails,
	TAXES_INCOME_ROW,
} from "./income.ts";
import { prepareInvestmentUnits, resolveRootFinancial } from "./investments.ts";
import { resolveLicence } from "./licences.ts";
import { computePerCapitaAmount, resolvePopulationDenominator } from "./population.ts";
import {
	formatSupplementAwareDocLabel,
	getLatestSupplement,
	prepareSupplementPageModel,
	type SupplementPageModel,
} from "./supplements.ts";
import { fill, normalizeAccountLabel, normalizePrintedLabel } from "./text.ts";
import {
	collectTopicLeafUnits,
	extractAccountsInterest,
	extractNodeFinancialInterest,
	isTopicItemsMode,
	prepareTopicYears,
	resolveTopicParts,
	topicDisplayName,
	validateTopicsAgainstTrees,
} from "./topics.ts";
import { displayNodeLabel } from "./view-helpers.ts";

/** Hard UTF-8 byte cap for each language's compact plain-text file. */
export const MAX_COMPACT_BRIEF_BYTES = 60_000;

const TRANSFERS_INCOME_ROW = 2;

export interface SupplementBundle {
	plan: Plan;
	originalPlan: Plan | null;
	taskTree: LensTree | null;
	originalTaskTree: LensTree | null;
	deptTree: LensTree | null;
	originalDeptTree: LensTree | null;
}

export interface CompactBriefInputs {
	locale: Locale;
	site: URL | undefined;
	budget: Budget;
	documents: readonly Document[];
	snapshots: ReadonlyMap<number, PlanSnapshot>;
	accountsByYear: ReadonlyMap<number, AnnualAccounts>;
	detailsByPlanYear: ReadonlyMap<number, ReadonlyMap<string, UnitDetail>>;
	supplementBundles: readonly SupplementBundle[];
	population: Population | null;
	financeStats: FinanceStats | null;
	topics: readonly TopicConfig[];
	maxBytes?: number;
}

export interface CompactBriefResult {
	text: string;
	bytes: number;
	unitsTotal: number;
	unitsShown: number;
	truncatedUnits: boolean;
}

function cleanText(raw: string): string {
	return raw
		.replaceAll("\u00a0", " ")
		.replace(/[\r\n\t]+/g, " ")
		.replace(/\s+/g, " ")
		.trim();
}

function cell(raw: string | null | undefined, fallback: string): string {
	if (raw === null || raw === undefined) return fallback;
	const cleaned = cleanText(raw).replaceAll("|", "/");
	return cleaned.length > 0 ? cleaned : fallback;
}

function fmtEuro(value: number | null | undefined, locale: Locale, fallback: string, signed = false): string {
	if (value === null || value === undefined || !Number.isFinite(value)) return fallback;
	return cleanText(signed ? formatSignedChangeExact(value, locale) : formatEuroExact(value, locale));
}

function fmtNet(
	expenses: number | null | undefined,
	income: number | null | undefined,
	locale: Locale,
	fallback: string,
): string {
	if (expenses === null || expenses === undefined || income === null || income === undefined) return fallback;
	if (!Number.isFinite(expenses) || !Number.isFinite(income)) return fallback;
	return cleanText(formatSignedChangeExact(expenses - income, locale));
}

function renderTable(headers: readonly string[], rows: readonly (readonly string[])[], fallback: string): string[] {
	const safeHeaders = headers.map((h) => cell(h, fallback));
	const sep = safeHeaders.map(() => "---");
	const out = [`| ${safeHeaders.join(" | ")} |`, `| ${sep.join(" | ")} |`];
	for (const row of rows) {
		const safeRow = safeHeaders.map((_, idx) => cell(row[idx], fallback));
		out.push(`| ${safeRow.join(" | ")} |`);
	}
	return out;
}

function absUrl(site: URL | undefined, pathname: string): string {
	return site ? new URL(pathname, site).href : pathname;
}

function describeFiscalYearStatus(
	fy: FiscalYear,
	planSummaryByYear: ReadonlyMap<number, Budget["plans"][number]>,
	locale: Locale,
): string {
	const cb = copy[locale].compactBrief;
	if (fy.status === "planning") {
		return fill(cb.sec4StatusPlanning, { planYear: fy.best.plan_year });
	}
	if (fy.status === "actual") {
		if (hasAccountsResult(fy)) return cb.sec4StatusActualAccounts;
		return fill(cb.sec4StatusActualPlan, { planYear: fy.best.plan_year });
	}
	const pSum = planSummaryByYear.get(fy.best.plan_year);
	const latestSupp = getLatestSupplement(pSum?.supplements);
	const suppNum = fy.best.supplement ?? fy.best.totals.replaced?.supplement ?? latestSupp?.number ?? null;
	if (suppNum !== null && suppNum >= 1) {
		return fill(cb.sec4StatusPlanSupplemented, {
			planYear: fy.best.plan_year,
			ordinal: formatOrdinal(suppNum, locale),
		});
	}
	return fill(cb.sec4StatusPlan, { planYear: fy.best.plan_year });
}

function describeResultWithWord(value: number | null | undefined, locale: Locale, fallback: string): string {
	if (value === null || value === undefined || !Number.isFinite(value)) return fallback;
	const cb = copy[locale].compactBrief;
	const amount = fmtEuro(value, locale, fallback, true);
	if (value > 0) return fill(cb.sec4ResultSurplus, { amount });
	if (value < 0) return fill(cb.sec4ResultDeficit, { amount });
	return fill(cb.sec4ResultBalanced, { amount });
}

function resolveYearInterest(
	fy: FiscalYear,
	accountsByYear: ReadonlyMap<number, AnnualAccounts>,
	snapshots: ReadonlyMap<number, PlanSnapshot>,
): { paid: number | null; received: number | null; net: number | null } {
	const calcNet = (paid: number | null, received: number | null): number | null => {
		if (paid === null && received === null) return null;
		return (received ?? 0) - (paid ?? 0);
	};
	if (hasAccountsResult(fy)) {
		const acc = accountsByYear.get(fy.fiscal_year);
		const accInt = extractAccountsInterest(acc);
		if (accInt.paid !== null || accInt.received !== null) {
			return { paid: accInt.paid, received: accInt.received, net: calcNet(accInt.paid, accInt.received) };
		}
	}
	const snap = snapshots.get(fy.best.plan_year);
	const nodeInt = extractNodeFinancialInterest(snap?.taskIndex?.root, {
		fiscalYear: fy.fiscal_year,
		role: fy.best.role,
	});
	return { paid: nodeInt.paid, received: nodeInt.received, net: calcNet(nodeInt.paid, nodeInt.received) };
}

function formatHeldBackCount(doc: Document, locale: Locale): string {
	const ov = copy[locale].overview;
	const bd = countHeldBackBreakdown(doc);
	const totalStr = bd.total === 1 ? ov.heldBackTableOne : fill(ov.heldBackTableMany, { count: bd.total });
	if (!bd.hasBreakdown) return totalStr;
	const parts: string[] = [];
	if (bd.result > 0) {
		parts.push(bd.result === 1 ? ov.heldBackResultOne : fill(ov.heldBackResultMany, { count: bd.result }));
	}
	if (bd.financial > 0) {
		parts.push(bd.financial === 1 ? ov.heldBackFinancialOne : fill(ov.heldBackFinancialMany, { count: bd.financial }));
	}
	return parts.length > 0 ? fill(ov.heldBackCountWithParts, { total: totalStr, parts: parts.join(", ") }) : totalStr;
}

interface UnitLineEntry {
	name: string;
	code: string;
	expenses: number | null;
	income: number | null;
	path: string;
}

function collectNewestPlanUnits(index: LensIndex, col: ColumnRef, fiscalYear: number, locale: Locale): UnitLineEntry[] {
	const entries: UnitLineEntry[] = [];
	const seenSlugs = new Set<string>();
	for (const node of index.byId.values()) {
		if (node.kind !== "unit" || !node.unit) continue;
		if ((index.childrenByParent.get(node.id)?.length ?? 0) > 0) continue;
		if (seenSlugs.has(node.unit.slug)) continue;
		seenSlugs.add(node.unit.slug);
		const fig = getColumnFigure(node.figures, col);
		const expenses = fig?.expenses ?? null;
		const income = fig?.income ?? null;
		const code = (node.unit.code ?? node.code ?? "").trim();
		entries.push({
			name: normalizePrintedLabel(node.unit.name || node.label),
			code,
			expenses,
			income,
			path: unitRoute(locale, fiscalYear, node.unit.slug, "default"),
		});
	}
	entries.sort((a, b) => {
		const ae = a.expenses ?? Number.NEGATIVE_INFINITY;
		const be = b.expenses ?? Number.NEGATIVE_INFINITY;
		if (be !== ae) return be - ae;
		return a.name.localeCompare(b.name, "de-DE");
	});
	return entries;
}

/** Pure builder producing the 12-section plain-text Markdown compact brief. */
export function renderCompactBrief(inputs: CompactBriefInputs): CompactBriefResult {
	const {
		locale,
		site,
		budget,
		documents,
		snapshots,
		accountsByYear,
		detailsByPlanYear,
		supplementBundles,
		population,
		financeStats,
		topics,
		maxBytes = MAX_COMPACT_BRIEF_BYTES,
	} = inputs;

	const t = copy[locale];
	const cb = t.compactBrief;
	const dash = cb.dash;
	const missing = cb.notReported;
	const municipality = budget.area.name;
	const ars = budget.area.ars;
	const release = budget.release;
	const releaseDate = formatDate(release.released_at, locale);
	const licenceInfo = resolveLicence(release.licence);
	const documentsUrl = absUrl(site, dataDocumentsRoute(locale));
	const portalUrl = absUrl(site, routes.home[locale]);

	const highlights = selectOverviewHighlights(budget);
	const navigableYears = getNavigableYears(budget); // newest first
	const planningYears = getPlanningYears(budget); // oldest first
	const allYearsAsc = [...[...navigableYears].reverse(), ...planningYears].sort(
		(a, b) => a.fiscal_year - b.fiscal_year,
	);
	const planSummaryByYear = new Map(budget.plans.map((p) => [p.plan_year, p]));

	// ── Section 1: Identity, release, disclaimer, licence & attribution ──
	const sec1: string[] = [
		`# ${fill(cb.title, { municipality })}`,
		"",
		fill(cb.subtitle, { municipality, ars }),
		"",
		`- ${cb.metaMunicipality}: ${municipality} (ARS ${ars})`,
		`- ${cb.metaRelease}: ${release.label} (${releaseDate})`,
		`- ${cb.metaPortal}: ${portalUrl}`,
		`- ${cb.metaStatus}: ${fill(cb.metaStatusText, { municipality, documentsUrl })}`,
		`- ${cb.metaLicence}: ${fill(cb.metaLicenceLine, {
			licence: licenceInfo.name[locale],
			url: licenceInfo.url,
			municipality,
			releaseLabel: release.label,
		})}`,
	];
	if (population) {
		const popLic = resolveLicence(population.source.licence);
		sec1.push(
			`- ${cb.metaPopulationAttribution}: ${fill(cb.metaPopulationAttributionLine, {
				publisher: population.source.publisher,
				licence: popLic.name[locale],
				url: popLic.url,
				releaseLabel: population.release.label,
			})}`,
		);
	}
	if (financeStats) {
		const srcSummary = financeStats.sources
			.map((s) => `${s.publisher} (${resolveLicence(s.licence).name[locale]})`)
			.join("; ");
		sec1.push(
			`- ${cb.metaFinanceStatsAttribution}: ${fill(cb.metaFinanceStatsAttributionLine, {
				sources: srcSummary || financeStats.release.licence,
				releaseLabel: financeStats.release.label,
			})}`,
		);
	}

	// ── Section 2: Rules for the assistant ──
	const sec2: string[] = [`## 2. ${cb.sec2Heading}`, "", ...cb.sec2Rules.map((rule, i) => `${i + 1}. ${rule}`)];

	// ── Section 3: Key terms (one sentence each from glossary) ──
	const sec3: string[] = [
		`## 3. ${cb.sec3Heading}`,
		"",
		...t.pages.glossary.terms.map((entry) =>
			entry.germanTerm
				? `- **${entry.term} (${entry.germanTerm})**: ${entry.short}`
				: `- **${entry.term}**: ${entry.short}`,
		),
	];

	// ── Section 4: All fiscal years ──
	const sec4: string[] = [`## 4. ${cb.sec4Heading}`, "", cb.sec4Intro, ""];
	const hasPop = population !== null && population.figures.length > 0;
	const sec4Headers = hasPop
		? [
				cb.sec4ColYear,
				cb.sec4ColStatus,
				cb.sec4ColIncome,
				cb.sec4ColExpenses,
				cb.sec4ColResult,
				cb.sec4ColInterest,
				cb.sec4ColPerResident,
				cb.sec4ColResidents,
				cb.sec4ColPage,
			]
		: [
				cb.sec4ColYear,
				cb.sec4ColStatus,
				cb.sec4ColIncome,
				cb.sec4ColExpenses,
				cb.sec4ColResult,
				cb.sec4ColInterest,
				cb.sec4ColPage,
			];
	const sec4Rows: string[][] = allYearsAsc.map((fy) => {
		const fromAcc = hasAccountsResult(fy);
		const totals = fromAcc ? fy.accounts?.totals : fy.best.totals;
		const statusStr = describeFiscalYearStatus(fy, planSummaryByYear, locale);
		const incomeStr = fmtEuro(totals?.income, locale, missing);
		const expensesStr = fmtEuro(totals?.expenses, locale, missing);
		const resultStr = describeResultWithWord(totals?.result, locale, missing);
		const interest = resolveYearInterest(fy, accountsByYear, snapshots);
		const interestStr = fmtEuro(interest.net, locale, missing, true);
		const pageStr = fy.status === "planning" ? dash : absUrl(site, yearRoute(locale, fy.fiscal_year, "default"));
		if (!hasPop) {
			return [String(fy.fiscal_year), statusStr, incomeStr, expensesStr, resultStr, interestStr, pageStr];
		}
		const denom = resolvePopulationDenominator(population, fy.fiscal_year, fy.status);
		const pc = computePerCapitaAmount(totals?.expenses ?? null, denom, locale, false);
		const pcStr = pc ? cleanText(pc.roundedFormatted) : missing;
		const resStr = denom ? `${cleanText(formatInteger(denom.residents, locale))} (${denom.referenceDate})` : missing;
		return [String(fy.fiscal_year), statusStr, incomeStr, expensesStr, resultStr, interestStr, pcStr, resStr, pageStr];
	});
	sec4.push(...renderTable(sec4Headers, sec4Rows, dash), "");
	if (hasPop && population) {
		const popLic = resolveLicence(population.source.licence);
		sec4.push(
			fill(cb.sec4PopulationNote, {
				publisher: population.source.publisher,
				licence: popLic.name[locale],
			}),
		);
	} else {
		sec4.push(cb.sec4NoPopulationNote);
	}
	sec4.push(fill(cb.sec4TrendLink, { url: absUrl(site, trendRoute(locale)) }));

	// ── Section 5: Taxes, levies and grants by year ──
	const sec5: string[] = [`## 5. ${cb.sec5Heading}`, ""];
	const incomeKindRows: string[][] = [];
	const detailAccountRows: string[][] = [];

	for (const fy of [...navigableYears].reverse()) {
		const statusStr = describeFiscalYearStatus(fy, planSummaryByYear, locale);
		const fromAcc = hasAccountsResult(fy);
		const acc = fromAcc ? accountsByYear.get(fy.fiscal_year) : undefined;
		const snap = snapshots.get(fy.best.plan_year);
		const col: ColumnRef = { fiscalYear: fy.fiscal_year, role: fy.best.role };
		const extractedKinds =
			fromAcc && acc
				? extractIncomeKindsFromAccounts(acc, fy.accounts?.totals.income ?? null)
				: snap?.taskIndex
					? extractIncomeKindsFromNode(snap.taskIndex.root, col)
					: null;
		const incPageUrl = absUrl(site, incomeRoute(locale, fy.fiscal_year, "default"));
		if (extractedKinds && extractedKinds.positiveItems.length > 0) {
			for (const item of extractedKinds.positiveItems) {
				incomeKindRows.push([
					String(fy.fiscal_year),
					statusStr,
					normalizePrintedLabel(item.label),
					fmtEuro(item.amount, locale, missing),
					incPageUrl,
				]);
			}
		}

		// Detailed taxes (row 1), transfers (row 2), and district/state levies (row 15) from 6.1.1 / 6.1.2.
		// On accounts-only actual years, never pass planned accounts off as actual; use the planned view cleanly labelled.
		const detailSource = fromAcc && !hasPlanActualColumn(fy) ? fy.planned : fy.best;
		if (detailSource) {
			const detailSnap = snapshots.get(detailSource.plan_year);
			const detailsMap = detailsByPlanYear.get(detailSource.plan_year);
			if (detailSnap?.taskIndex && detailsMap && detailsMap.size > 0) {
				const detailCol: ColumnRef = { fiscalYear: fy.fiscal_year, role: detailSource.role };
				const detailView = fromAcc && !hasPlanActualColumn(fy) ? "plan" : "default";
				const detailStatus =
					detailSource.role === "actual"
						? fill(cb.sec4StatusActualPlan, { planYear: detailSource.plan_year })
						: describeFiscalYearStatus({ ...fy, status: "plan", best: detailSource }, planSummaryByYear, locale);
				const gf = findGeneralFinanceUnits(detailSnap.taskIndex);
				if (gf.allUnits.length > 0) {
					const taxesAcc = extractRowAccounts(gf.allUnits, detailsMap, TAXES_INCOME_ROW, detailCol);
					const taxesUrl = absUrl(site, incomeKindRoute(locale, fy.fiscal_year, TAXES_INCOME_ROW, detailView));
					for (const line of taxesAcc.accounts) {
						if (line.amount === 0) continue;
						detailAccountRows.push([
							String(fy.fiscal_year),
							detailStatus,
							cb.sec5CatTax,
							normalizeAccountLabel(line.label),
							fmtEuro(line.amount, locale, missing),
							taxesUrl,
						]);
					}
					const transfersAcc = extractRowAccounts(gf.allUnits, detailsMap, TRANSFERS_INCOME_ROW, detailCol);
					const transfersUrl = absUrl(site, incomeKindRoute(locale, fy.fiscal_year, TRANSFERS_INCOME_ROW, detailView));
					for (const line of transfersAcc.accounts) {
						if (line.amount === 0) continue;
						detailAccountRows.push([
							String(fy.fiscal_year),
							detailStatus,
							cb.sec5CatTransfer,
							normalizeAccountLabel(line.label),
							fmtEuro(line.amount, locale, missing),
							transfersUrl,
						]);
					}
					const yearTaxes = getRootKindAmount(detailSnap.taskIndex.root, TAXES_INCOME_ROW, detailCol);
					const levies = extractDistrictStateLevies(
						gf.taxTransferUnits,
						gf.financeUnits,
						detailsMap,
						detailCol,
						yearTaxes,
					);
					const leviesUrl = absUrl(
						site,
						`${incomeRoute(locale, fy.fiscal_year, detailView)}#${t.income.levies.sectionId}`,
					);
					if (levies) {
						for (const line of levies.transfers.accounts) {
							if (line.amount === 0) continue;
							detailAccountRows.push([
								String(fy.fiscal_year),
								detailStatus,
								cb.sec5CatLevy,
								normalizeAccountLabel(line.label),
								fmtEuro(line.amount, locale, missing),
								leviesUrl,
							]);
						}
					}
				}
			}
		}
	}

	if (incomeKindRows.length > 0) {
		sec5.push(
			`### ${cb.sec5KindsHeading}`,
			"",
			...renderTable(
				[cb.sec5ColYear, cb.sec5ColStatus, cb.sec5ColKind, cb.sec5ColAmount, cb.sec5ColPage],
				incomeKindRows,
				dash,
			),
			"",
		);
	} else {
		sec5.push(cb.sec5NoDataNote, "");
	}

	if (detailAccountRows.length > 0) {
		sec5.push(
			`### ${cb.sec5DetailsHeading}`,
			"",
			...renderTable(
				[cb.sec5ColYear, cb.sec5ColStatus, cb.sec5ColCategory, cb.sec5ColAccount, cb.sec5ColAmount, cb.sec5ColPage],
				detailAccountRows,
				dash,
			),
			"",
		);
	} else {
		sec5.push(cb.sec5NoDetailsNote, "");
	}

	// Official local tax assessment rates (Hebesätze) from financeStats if available.
	const fsModel = financeStats ? prepareFinanceStatsPageModel(financeStats, population, locale) : null;
	if (fsModel?.taxRatesChart && fsModel.taxRatesChart.series.length > 0) {
		const rateRows: string[][] = [];
		const statsUrl = absUrl(site, statisticsRoute(locale));
		for (const series of fsModel.taxRatesChart.series) {
			const present = series.points.filter((pt) => pt.value !== null);
			if (present.length === 0) continue;
			const newest = present[present.length - 1];
			const oldest = present[0];
			const summaryRange =
				oldest.year === newest.year
					? `${newest.year}: ${formatPercentValue(newest.value as number, locale)}`
					: `${oldest.year}: ${formatPercentValue(oldest.value as number, locale)} → ${newest.year}: ${formatPercentValue(newest.value as number, locale)}`;
			rateRows.push([series.label, cleanText(summaryRange), statsUrl]);
		}
		if (rateRows.length > 0) {
			sec5.push(
				`### ${cb.sec5RatesHeading}`,
				"",
				...renderTable([cb.sec5ColKind, cb.sec5ColRate, cb.sec5ColPage], rateRows, dash),
			);
		}
	}

	// ── Section 6: Debt, new loans, repayment, interest ──
	const sec6: string[] = [`## 6. ${cb.sec6Heading}`, "", `### ${cb.sec6LoansHeading}`, ""];
	const loanRows: string[][] = allYearsAsc.map((fy) => {
		const snap = snapshots.get(fy.best.plan_year);
		const col: ColumnRef = { fiscalYear: fy.fiscal_year, role: fy.best.role };
		const fin = resolveRootFinancial(fy, "default", snap?.taskIndex?.root ?? null, col).figures;
		const interest = resolveYearInterest(fy, accountsByYear, snapshots);
		const statusStr = describeFiscalYearStatus(fy, planSummaryByYear, locale);
		const pageStr =
			fy.status === "planning"
				? absUrl(site, `${trendRoute(locale)}#${t.investments.sectionId}`)
				: absUrl(site, investmentsRoute(locale, fy.fiscal_year, "default"));
		return [
			String(fy.fiscal_year),
			statusStr,
			fmtEuro(fin?.borrowing, locale, missing),
			fmtEuro(fin?.repayment, locale, missing),
			fmtEuro(interest.paid, locale, missing),
			fmtEuro(interest.received, locale, missing),
			fmtEuro(interest.net, locale, missing, true),
			pageStr,
		];
	});
	sec6.push(
		...renderTable(
			[
				cb.sec6ColYear,
				cb.sec6ColStatus,
				cb.sec6ColBorrowing,
				cb.sec6ColRepayment,
				cb.sec6ColInterestPaid,
				cb.sec6ColInterestReceived,
				cb.sec6ColInterestNet,
				cb.sec6ColPage,
			],
			loanRows,
			dash,
		),
		"",
	);

	sec6.push(`### ${cb.sec6DebtHeading}`, "");
	if (fsModel?.debtChart && fsModel.debtChart.tableRows.length > 0 && financeStats) {
		const statsUrl = absUrl(site, statisticsRoute(locale));
		const sourcesText = financeStats.sources.map((s) => `${s.publisher} (${s.title})`).join("; ");
		sec6.push(cb.sec6DebtIntro, "", `${cb.sec6DebtColSource}: ${sourcesText}`, "");
		const debtRows: string[][] = [];
		for (const row of fsModel.debtChart.tableRows) {
			if (!row.wegweiserPerResident && !row.statOfficePerResident && !row.totalEur && !row.nonPublicEur) continue;
			debtRows.push([
				String(row.fiscalYear),
				row.totalEur ? cleanText(row.totalEur.exact) : missing,
				row.nonPublicEur ? cleanText(row.nonPublicEur.exact) : dash,
				row.wegweiserPerResident ? cleanText(row.wegweiserPerResident.display) : missing,
				row.statOfficePerResident ? cleanText(row.statOfficePerResident.display) : missing,
			]);
		}
		sec6.push(
			...renderTable(
				[
					cb.sec6DebtColYear,
					cb.sec6DebtColTotal,
					cb.sec6DebtColNonPublic,
					cb.sec6DebtColPerResPrimary,
					cb.sec6DebtColPerResStat,
				],
				debtRows,
				dash,
			),
			"",
			fill(cb.sec6DebtPage, { url: statsUrl }),
		);
	} else {
		sec6.push(cb.sec6NoDebtStatsNote);
	}

	// ── Section 7: Main areas and product groups (newest plan + newest actual) ──
	const sec7: string[] = [`## 7. ${cb.sec7Heading}`, "", cb.sec7Intro, ""];

	const renderAreasAndGroups = (fy: FiscalYear, heading: string) => {
		const snap = snapshots.get(fy.best.plan_year);
		const idx = snap?.taskIndex;
		if (!idx) return;
		const col: ColumnRef = { fiscalYear: fy.fiscal_year, role: fy.best.role };
		const rootChildren = sortChildrenByExpenses(idx.childrenByParent.get(idx.root.id) ?? [], col);
		const rows: string[][] = [];
		for (const area of rootChildren) {
			const aFig = getColumnFigure(area.figures, col);
			const aDisp = displayNodeLabel(area, locale, idx);
			const aHref = getChildTargetHref(area, idx, locale, fy.fiscal_year, "task", "default");
			rows.push([
				area.code ?? dash,
				`**${aDisp.label}**`,
				fmtEuro(aFig?.expenses, locale, missing),
				fmtEuro(aFig?.income, locale, missing),
				fmtNet(aFig?.expenses, aFig?.income, locale, missing),
				aHref ? absUrl(site, aHref.split("#")[0]) : absUrl(site, yearRoute(locale, fy.fiscal_year, "default")),
			]);
			const subNodes = sortChildrenByExpenses(idx.childrenByParent.get(area.id) ?? [], col);
			// Skip duplicating the single child already folded into an unassigned label.
			if (area.kind === "unassigned" && subNodes.length === 1) continue;
			for (const sub of subNodes) {
				if (sub.kind !== "group" && sub.kind !== "area") continue;
				const sFig = getColumnFigure(sub.figures, col);
				const sDisp = displayNodeLabel(sub, locale, idx);
				const sHref = getChildTargetHref(sub, idx, locale, fy.fiscal_year, "task", "default");
				rows.push([
					sub.code ?? dash,
					sDisp.label,
					fmtEuro(sFig?.expenses, locale, missing),
					fmtEuro(sFig?.income, locale, missing),
					fmtNet(sFig?.expenses, sFig?.income, locale, missing),
					sHref ? absUrl(site, sHref.split("#")[0]) : absUrl(site, yearRoute(locale, fy.fiscal_year, "default")),
				]);
			}
		}
		if (rows.length > 0) {
			sec7.push(
				`### ${heading}`,
				"",
				...renderTable(
					[cb.sec7ColCode, cb.sec7ColName, cb.sec7ColExpenses, cb.sec7ColIncome, cb.sec7ColNet, cb.sec7ColPage],
					rows,
					dash,
				),
				"",
			);
		}
	};

	const planTarget = highlights.newestPlan ?? highlights.featuredYear;
	renderAreasAndGroups(
		planTarget,
		fill(cb.sec7NewestPlanSubheading, {
			year: planTarget.fiscal_year,
			status: describeFiscalYearStatus(planTarget, planSummaryByYear, locale),
		}),
	);

	if (highlights.newestActual && highlights.newestActual.fiscal_year !== planTarget.fiscal_year) {
		const newestActual = highlights.newestActual;
		if (hasPlanActualColumn(newestActual)) {
			renderAreasAndGroups(
				newestActual,
				fill(cb.sec7NewestActualSubheading, {
					year: newestActual.fiscal_year,
					status: describeFiscalYearStatus(newestActual, planSummaryByYear, locale),
				}),
			);
		} else {
			sec7.push(
				fill(cb.sec7AccountsOnlyActualNote, {
					year: newestActual.fiscal_year,
					url: absUrl(site, yearRoute(locale, newestActual.fiscal_year, "default")),
				}),
				"",
			);
			const fallbackActualTask = navigableYears.find(
				(fy) => fy.fiscal_year !== planTarget.fiscal_year && hasPlanActualColumn(fy),
			);
			if (fallbackActualTask) {
				renderAreasAndGroups(
					fallbackActualTask,
					fill(cb.sec7AccountsFallbackSubheading, {
						year: fallbackActualTask.fiscal_year,
						status: describeFiscalYearStatus(fallbackActualTask, planSummaryByYear, locale),
					}),
				);
			}
		}
	}

	// ── Section 8: Curated topics over the years ──
	const sec8: string[] = [`## 8. ${cb.sec8Heading}`, ""];
	if (topics.length === 0) {
		sec8.push(cb.sec8NoTopicsNote);
	} else {
		sec8.push(cb.sec8Intro, "");
		for (const topic of topics) {
			const name = topicDisplayName(topic, locale);
			const synonyms = locale === "de" ? topic.synonymsDe : topic.synonymsEn;
			const topicYears = prepareTopicYears(topic, budget, snapshots, locale, "neutral", {
				accountsByYear,
				detailsByPlanYear,
			});
			// Find newest navigable year that has a live topic page.
			let newestTopicYear: FiscalYear | null = null;
			for (const fy of navigableYears) {
				const idx = snapshots.get(fy.best.plan_year)?.taskIndex ?? null;
				if (!idx) continue;
				const res = resolveTopicParts(topic, idx, { fiscalYear: fy.fiscal_year, role: fy.best.role });
				if (res.parts.length > 0) {
					newestTopicYear = fy;
					break;
				}
			}
			const topicUrl = newestTopicYear ? absUrl(site, topicRoute(locale, newestTopicYear.fiscal_year, topic.id)) : null;

			sec8.push(`### ${name}`);
			if (synonyms.length > 0) {
				sec8.push(`- ${cb.sec8SynonymsLabel}: ${synonyms.join(", ")}`);
			}
			if (newestTopicYear) {
				const idx = snapshots.get(newestTopicYear.best.plan_year)?.taskIndex ?? null;
				const res = resolveTopicParts(topic, idx, {
					fiscalYear: newestTopicYear.fiscal_year,
					role: newestTopicYear.best.role,
				});
				const statusStr = describeFiscalYearStatus(newestTopicYear, planSummaryByYear, locale);
				if (topic.measure === "interest") {
					sec8.push(
						`- ${fill(cb.sec8NewestSummaryInterest, {
							year: newestTopicYear.fiscal_year,
							status: statusStr,
							paid: fmtEuro(res.totalExpenses, locale, missing),
							received: fmtEuro(res.totalIncome, locale, missing),
							net: fmtEuro(res.totalResult, locale, missing, true),
						})}`,
					);
				} else if (topic.measure === "income") {
					sec8.push(
						`- ${fill(cb.sec8NewestSummaryIncome, {
							year: newestTopicYear.fiscal_year,
							status: statusStr,
							income: fmtEuro(res.totalIncome, locale, missing),
						})}`,
					);
				} else if (!isTopicItemsMode(topic)) {
					sec8.push(
						`- ${fill(cb.sec8NewestSummaryExpenses, {
							year: newestTopicYear.fiscal_year,
							status: statusStr,
							expenses: fmtEuro(res.totalExpenses, locale, missing),
							income: fmtEuro(res.totalIncome, locale, missing),
							subsidy: fmtEuro(res.totalSubsidy, locale, missing, true),
						})}`,
					);
				}
			}
			const courseParts: string[] = [];
			for (const row of topicYears.rows) {
				if (row.isMissing) continue;
				const bestAmt = row.isPlanning ? row.planningExact : (row.actualExact ?? row.plannedExact);
				if (!bestAmt) continue;
				const tag = row.isPlanning
					? t.ui.yearStatusPlanning
					: row.actualExact
						? t.ui.yearStatusActual
						: t.ui.yearStatusPlanned;
				courseParts.push(`${row.year} (${tag}): ${cleanText(bestAmt)}`);
			}
			if (courseParts.length > 0) {
				sec8.push(`- ${cb.sec8CourseLabel}: ${courseParts.join("; ")}`);
			}
			if (topicUrl) {
				sec8.push(`- ${cb.sec8PageLabel}: ${topicUrl}`);
			}
			sec8.push("");
		}
	}

	// ── Section 9 data preparation (rendered dynamically so it can shorten first if tight) ──
	const newestPlanIdx = snapshots.get(planTarget.best.plan_year)?.taskIndex ?? null;
	const newestPlanCol: ColumnRef = { fiscalYear: planTarget.fiscal_year, role: planTarget.best.role };
	const newestPlanStatus = describeFiscalYearStatus(planTarget, planSummaryByYear, locale);
	const allPlanUnits = newestPlanIdx
		? collectNewestPlanUnits(newestPlanIdx, newestPlanCol, planTarget.fiscal_year, locale)
		: [];

	const renderSec9 = (limit: number): string[] => {
		const heading = `## 9. ${fill(cb.sec9Heading, { year: planTarget.fiscal_year, status: newestPlanStatus })}`;
		if (allPlanUnits.length === 0) {
			return [heading, "", cb.sec9NoUnitsNote];
		}
		const shown = Math.max(0, Math.min(limit, allPlanUnits.length));
		const omitted = allPlanUnits.length - shown;
		const lines: string[] = [heading, "", fill(cb.sec9Intro, { baseUrl: absUrl(site, "/") }), ""];
		if (shown > 0) {
			const rows = allPlanUnits
				.slice(0, shown)
				.map((u) => [
					u.name,
					u.code || dash,
					fmtEuro(u.expenses, locale, missing),
					fmtEuro(u.income, locale, missing),
					fmtNet(u.expenses, u.income, locale, missing),
					u.path,
				]);
			lines.push(
				...renderTable(
					[cb.sec9ColName, cb.sec9ColCode, cb.sec9ColExpenses, cb.sec9ColIncome, cb.sec9ColNet, cb.sec9ColPath],
					rows,
					dash,
				),
			);
		}
		if (omitted > 0) {
			lines.push(
				"",
				fill(cb.sec9TruncatedNote, {
					shown,
					total: allPlanUnits.length,
					omitted,
					directoryUrl: absUrl(site, directoryRoute(locale, planTarget.fiscal_year)),
				}),
			);
		}
		return lines;
	};

	// ── Section 10: Investments of the newest plan ──
	const sec10: string[] = [
		`## 10. ${fill(cb.sec10Heading, { year: planTarget.fiscal_year, status: newestPlanStatus })}`,
		"",
	];
	const planRootFin = resolveRootFinancial(planTarget, "default", newestPlanIdx?.root ?? null, newestPlanCol);
	const planFin = planRootFin.figures;
	const invPageUrl = absUrl(site, investmentsRoute(locale, planTarget.fiscal_year, "default"));
	if (planFin) {
		sec10.push(
			fill(cb.sec10SummaryLine, {
				investingIn: fmtEuro(planFin.investing_in, locale, missing),
				investingOut: fmtEuro(planFin.investing_out, locale, missing),
				investing: fmtEuro(planFin.investing, locale, missing, true),
				borrowing: fmtEuro(planFin.borrowing, locale, missing),
				repayment: fmtEuro(planFin.repayment, locale, missing),
				url: invPageUrl,
			}),
			"",
		);
	}
	const invUnits = newestPlanIdx
		? prepareInvestmentUnits({
				index: newestPlanIdx,
				col: newestPlanCol,
				fiscalYear: planTarget.fiscal_year,
				sourcePlanYear: planTarget.best.plan_year,
				unitView: "default",
				pageTotal: planFin?.investing_out ?? null,
				isAccountsFallback: false,
				isProvisionalPlan: hasPlanActualColumn(planTarget),
				locale,
			})
		: null;
	const allInvItems = invUnits ? [...invUnits.major, ...invUnits.minor] : [];
	if (allInvItems.length > 0) {
		const rows = allInvItems.map((item) => [
			item.label,
			item.areaLabel ?? dash,
			cleanText(item.amountExact),
			cleanText(item.shareLabel),
			item.href ? absUrl(site, item.href.split("#")[0]) : invPageUrl,
		]);
		sec10.push(
			...renderTable(
				[cb.sec10ColUnit, cb.sec10ColArea, cb.sec10ColAmount, cb.sec10ColShare, cb.sec10ColPage],
				rows,
				dash,
			),
		);
	} else {
		sec10.push(cb.sec10NoInvestmentsNote);
	}

	// ── Section 11: What supplementary budgets changed, before and after ──
	const sec11: string[] = [`## 11. ${cb.sec11Heading}`, ""];
	const suppModels: SupplementPageModel[] = [];
	for (const bundle of supplementBundles) {
		if (!bundle.plan.supplements || bundle.plan.supplements.length === 0) continue;
		suppModels.push(
			prepareSupplementPageModel({
				plan: bundle.plan,
				originalPlan: bundle.originalPlan,
				taskTree: bundle.taskTree,
				originalTaskTree: bundle.originalTaskTree,
				deptTree: bundle.deptTree,
				originalDeptTree: bundle.originalDeptTree,
				locale,
			}),
		);
	}
	if (suppModels.length === 0) {
		sec11.push(cb.sec11NoSupplementsNote);
	} else {
		for (const model of suppModels) {
			const suppUrl = absUrl(site, supplementRoute(locale, model.planYear));
			const subhead = model.latestSupplement.dateFormatted
				? fill(cb.sec11Subheading, {
						docLabel: model.latestSupplement.label,
						date: model.latestSupplement.dateFormatted,
						url: suppUrl,
					})
				: fill(cb.sec11SubheadingNoDate, {
						docLabel: model.latestSupplement.label,
						url: suppUrl,
					});
			sec11.push(`### ${subhead}`, "");

			const overallRows = [...model.resultRows, ...model.financialRows]
				.filter((r) => r.changed || r.key === "income" || r.key === "expenses" || r.key === "result")
				.map((r) => [
					r.label,
					cleanText(r.originalExact),
					cleanText(r.inForceExact),
					cleanText(r.diffExact),
					r.sourceNote ?? dash,
				]);
			if (overallRows.length > 0) {
				sec11.push(
					`#### ${cb.sec11OverallHeading}`,
					"",
					...renderTable(
						[cb.sec11ColItem, cb.sec11ColOriginal, cb.sec11ColInForce, cb.sec11ColDiff, cb.sec11ColNote],
						overallRows,
						dash,
					),
					"",
				);
			}

			if (model.changedUnits.length > 0) {
				const unitRows = model.changedUnits.flatMap((u) =>
					u.changes.map((c) => [
						u.name,
						c.measure,
						cleanText(c.originalExact),
						cleanText(c.inForceExact),
						cleanText(c.diffExact),
						absUrl(site, u.href.split("#")[0]),
					]),
				);
				sec11.push(
					`#### ${cb.sec11UnitsHeading}`,
					"",
					...renderTable(
						[
							cb.sec11ColUnit,
							cb.sec11ColMeasure,
							cb.sec11ColOriginal,
							cb.sec11ColInForce,
							cb.sec11ColDiff,
							cb.sec11ColPage,
						],
						unitRows,
						dash,
					),
					"",
				);
			}
		}
	}

	// ── Section 12: What is not in the data & whom to ask ──
	const sec12: string[] = [`## 12. ${cb.sec12Heading}`, ""];
	const heldBackDocs = documents.filter((d) => d.held_back > 0);
	if (heldBackDocs.length > 0) {
		sec12.push(`### ${cb.sec12HeldBackHeading}`, "");
		for (const doc of heldBackDocs) {
			const docLabel = formatSupplementAwareDocLabel(doc.kind, doc.plan_year, locale, doc.supplement);
			const countText = formatHeldBackCount(doc, locale);
			const tableDetails = (doc.held_back_tables ?? [])
				.map((ht) => {
					const note = locale === "en" ? ht.note_en || ht.reason : ht.reason;
					const stmtLabel = t.statements[ht.statement] ?? ht.statement;
					return `${normalizePrintedLabel(ht.unit.name)} (${stmtLabel}${note ? `: ${note}` : ""})`;
				})
				.join("; ");
			const detail = tableDetails ? `${countText} (${tableDetails})` : countText;
			sec12.push(`- ${fill(cb.sec12HeldBackDocLine, { docLabel, detail })}`);
		}
		sec12.push("");
	} else {
		sec12.push(`- ${cb.sec12HeldBackNone}`);
	}

	const yearsWithoutAccounts = navigableYears
		.filter((fy) => !hasAccountsResult(fy))
		.map((fy) => fy.fiscal_year)
		.sort((a, b) => a - b);
	if (yearsWithoutAccounts.length > 0) {
		sec12.push(`- ${fill(cb.sec12NoAccountsYears, { years: yearsWithoutAccounts.join(", ") })}`);
	}
	if (planningYears.length > 0) {
		sec12.push(`- ${fill(cb.sec12PlanningYears, { years: planningYears.map((fy) => fy.fiscal_year).join(", ") })}`);
	}
	if (!hasPop) {
		sec12.push(`- ${cb.sec12MissingPopulation}`);
	}
	if (!financeStats) {
		sec12.push(`- ${cb.sec12MissingFinanceStats}`);
	}
	for (const limitLine of cb.sec12FixedLimits) {
		sec12.push(`- ${limitLine}`);
	}
	sec12.push("", fill(cb.sec12WhomToAsk, { municipality, documentsUrl }));

	// ── Assemble & enforce the UTF-8 byte budget (shorten Section 9 first, never drop a section) ──
	const utf8Encoder = new TextEncoder();
	const assemble = (unitLimit: number): { text: string; bytes: number; shown: number } => {
		const sec9 = renderSec9(unitLimit);
		const parts = [sec1, sec2, sec3, sec4, sec5, sec6, sec7, sec8, sec9, sec10, sec11, sec12];
		const text = `${parts.map((section) => section.join("\n").trimEnd()).join("\n\n")}\n`;
		return {
			text,
			bytes: utf8Encoder.encode(text).byteLength,
			shown: Math.max(0, Math.min(unitLimit, allPlanUnits.length)),
		};
	};

	let result = assemble(allPlanUnits.length);
	if (result.bytes > maxBytes && allPlanUnits.length > 0) {
		// Binary search the maximum number of Section 9 unit lines that fits within maxBytes.
		let lo = 0;
		let hi = allPlanUnits.length - 1;
		let best: { text: string; bytes: number; shown: number } | null = null;
		while (lo <= hi) {
			const mid = Math.floor((lo + hi) / 2);
			const candidate = assemble(mid);
			if (candidate.bytes <= maxBytes) {
				best = candidate;
				lo = mid + 1;
			} else {
				hi = mid - 1;
			}
		}
		if (best) {
			result = best;
		} else {
			result = assemble(0);
		}
	}

	if (result.bytes > maxBytes) {
		throw new Error(
			`Compact brief (${locale}) exceeds ${maxBytes} bytes even after shortening section 9: ${result.bytes} bytes.`,
		);
	}

	return {
		text: result.text,
		bytes: result.bytes,
		unitsTotal: allPlanUnits.length,
		unitsShown: result.shown,
		truncatedUnits: result.shown < allPlanUnits.length,
	};
}

/** Load all frozen API datasets for the active municipality and render the compact brief for `locale`. */
export async function loadAndRenderCompactBrief(
	locale: Locale,
	site: URL | undefined,
	maxBytes = MAX_COMPACT_BRIEF_BYTES,
): Promise<CompactBriefResult> {
	const selected = await resolveMunicipality();
	const ars = selected.area.ars;
	const [budget, docList, population, financeStats, topics] = await Promise.all([
		getBudget(ars),
		listDocuments(ars),
		getPopulation(ars, selected.area.name),
		getFinanceStats(ars, selected.area.name),
		loadTopics(ars),
	]);
	const snapshots = await loadPlanSnapshots(ars, budget);

	if (topics.length > 0) {
		const taskTrees = new Map<number, LensIndex>();
		for (const [py, snap] of snapshots.entries()) {
			if (snap.taskIndex) taskTrees.set(py, snap.taskIndex);
		}
		validateTopicsAgainstTrees(topics, taskTrees);
	}

	const accountsByYear = new Map<number, AnnualAccounts>();
	await Promise.all(
		(budget.years ?? [])
			.filter((fy) => hasAccountsResult(fy))
			.map(async (fy) => {
				const acc = await getAccounts(ars, fy.fiscal_year);
				accountsByYear.set(fy.fiscal_year, acc);
			}),
	);

	// Load general-finance (6.1.1 / 6.1.2) and items-topic unit details per plan year.
	const detailsByPlanYear = new Map<number, Map<string, UnitDetail>>();
	for (const planSummary of budget.plans) {
		const py = planSummary.plan_year;
		const snap = snapshots.get(py);
		if (!snap?.taskIndex) continue;
		const gf = findGeneralFinanceUnits(snap.taskIndex);
		const map = await loadGeneralFinanceUnitDetails(ars, py, gf.allUnits);
		// Also load unit details needed by any items-mode curated topic.
		const extraSlugs = new Set<string>();
		for (const topic of topics) {
			if (!isTopicItemsMode(topic)) continue;
			for (const col of snap.taskIndex.root.figures) {
				const res = resolveTopicParts(topic, snap.taskIndex, { fiscalYear: col.fiscal_year, role: col.role });
				for (const leaf of collectTopicLeafUnits(res, snap.taskIndex)) {
					if (leaf.unit?.slug && !map.has(leaf.unit.slug)) {
						extraSlugs.add(leaf.unit.slug);
					}
				}
			}
		}
		if (extraSlugs.size > 0) {
			const loaded = await Promise.all([...extraSlugs].map((slug) => getUnit(ars, py, slug)));
			for (const detail of loaded) {
				map.set(detail.unit.slug, detail);
			}
		}
		detailsByPlanYear.set(py, map);
	}

	// Load before/after bundles for every supplemented plan year (newest first).
	const supplementedPlans = [...budget.plans]
		.filter((p) => (p.supplements?.length ?? 0) > 0)
		.sort((a, b) => b.plan_year - a.plan_year);
	const supplementBundles: SupplementBundle[] = [];
	for (const entry of supplementedPlans) {
		const py = entry.plan_year;
		const plan = await getPlan(ars, py);
		const [originalPlan, taskTree, originalTaskTree, deptTree, originalDeptTree] = await Promise.all([
			getOriginalPlan(ars, py).catch(() => null),
			plan.lenses.includes("task") ? getLens(ars, py, "task") : Promise.resolve(null),
			plan.lenses.includes("task") ? getOriginalLens(ars, py, "task").catch(() => null) : Promise.resolve(null),
			plan.lenses.includes("department") ? getLens(ars, py, "department") : Promise.resolve(null),
			plan.lenses.includes("department")
				? getOriginalLens(ars, py, "department").catch(() => null)
				: Promise.resolve(null),
		]);
		supplementBundles.push({
			plan,
			originalPlan,
			taskTree,
			originalTaskTree,
			deptTree,
			originalDeptTree,
		});
	}

	return renderCompactBrief({
		locale,
		site,
		budget,
		documents: docList.documents,
		snapshots,
		accountsByYear,
		detailsByPlanYear,
		supplementBundles,
		population,
		financeStats,
		topics,
		maxBytes,
	});
}
