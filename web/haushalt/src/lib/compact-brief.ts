// Pure builder and loader for the self-contained plain-text compact budget brief:
//   - German:  /haushalt-kompakt.txt
//   - English: /en/budget-brief.txt
//
// Generated at build time strictly from the same frozen API answers and domain
// helpers as the HTML pages. Never names a municipality, year or unit in code;
// reads all localized wording from `src/copy/`. Uses one base address at the
// top and relative paths inside tables, pivots Section 5 into one row per
// kind/account with one column per year, combines Section 7's newest plan and
// newest actual into one table, caps Section 11's changed units by magnitude
// with a count of the rest, handles supplement-dropped item breakdowns cleanly,
// and enforces the 60,000-byte UTF-8 ceiling (shortening Section 9 first if
// ever needed before failing loudly with the exact byte size).

import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import {
	dataDocumentsRoute,
	directoryRoute,
	incomeKindRoute,
	incomeRoute,
	investmentsRoute,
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
	type Node,
	type Plan,
	type Population,
	resolveMunicipality,
	type Table,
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
	collectDrilldownIncomeRows,
	extractDistrictStateLevies,
	extractIncomeKindsFromAccounts,
	extractIncomeKindsFromNode,
	extractRowAccounts,
	findGeneralFinanceUnits,
	getRootKindAmount,
	loadGeneralFinanceUnitDetails,
	TAXES_INCOME_ROW,
	TRANSFER_EXPENSES_ROW,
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
	itemMatchesPattern,
	prepareTopicYears,
	resolveTopicParts,
	topicDisplayName,
	validateTopicsAgainstTrees,
} from "./topics.ts";
import { displayNodeLabel } from "./view-helpers.ts";

/** Hard UTF-8 byte cap for each language's compact plain-text file. */
export const MAX_COMPACT_BRIEF_BYTES = 60_000;

/** Maximum number of changed units listed per supplementary budget in section 11. */
export const MAX_SUPPLEMENT_CHANGED_UNITS = 10;

const TRANSFERS_INCOME_ROW = 2;
const PATTERN_SENTINEL_YEAR = 9999;
const PATTERN_SENTINEL_SLUG = "__UNIT_SLUG__";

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
	const sep = safeHeaders.map(() => "-");
	const out = [`|${safeHeaders.join("|")}|`, `|${sep.join("|")}|`];
	for (const row of rows) {
		const safeRow = safeHeaders.map((_, idx) => cell(row[idx], fallback));
		out.push(`|${safeRow.join("|")}|`);
	}
	return out;
}

/** Longest prefix ending in `delimiter` shared by all non-empty strings in `values`. */
function commonDelimitedPrefix(values: readonly string[], delimiter: string): string {
	if (values.length < 2) return "";
	let prefix = values[0];
	for (let i = 1; i < values.length; i++) {
		const cur = values[i];
		let j = 0;
		const limit = Math.min(prefix.length, cur.length);
		while (j < limit && prefix[j] === cur[j]) j += 1;
		prefix = prefix.slice(0, j);
		if (!prefix) return "";
	}
	const lastDelim = prefix.lastIndexOf(delimiter);
	return lastDelim > 0 ? prefix.slice(0, lastDelim + 1) : "";
}

/** Most frequent directory prefix ending in `/` covering at least half of `paths` (for compact path columns). */
function dominantPathPrefix(paths: readonly string[]): string {
	if (paths.length < 3) return "";
	const counts = new Map<string, number>();
	for (const p of paths) {
		if (!p.startsWith("/") || !p.endsWith("/") || p.includes(";")) continue;
		const withoutTrail = p.slice(0, -1);
		const slashIdx = withoutTrail.lastIndexOf("/");
		if (slashIdx <= 0) continue;
		const prefix = withoutTrail.slice(0, slashIdx + 1);
		counts.set(prefix, (counts.get(prefix) ?? 0) + 1);
	}
	let bestPrefix = "";
	let bestCount = 0;
	for (const [prefix, count] of counts.entries()) {
		if (count > bestCount) {
			bestPrefix = prefix;
			bestCount = count;
		}
	}
	return bestCount >= Math.ceil(paths.length / 2) ? bestPrefix : "";
}

function absUrl(site: URL | undefined, pathname: string): string {
	return site ? new URL(pathname, site).href : pathname;
}

function formatYearRanges(yearsAsc: readonly number[]): string {
	if (yearsAsc.length === 0) return "";
	const sorted = [...new Set(yearsAsc)].sort((a, b) => a - b);
	const ranges: string[] = [];
	let start = sorted[0];
	let end = sorted[0];
	for (let i = 1; i < sorted.length; i++) {
		if (sorted[i] === end + 1) {
			end = sorted[i];
		} else {
			ranges.push(start === end ? String(start) : `${start}–${end}`);
			start = sorted[i];
			end = sorted[i];
		}
	}
	ranges.push(start === end ? String(start) : `${start}–${end}`);
	return ranges.join(", ");
}

function getFiscalYearSupplementNumber(
	fy: FiscalYear,
	planSummaryByYear: ReadonlyMap<number, Budget["plans"][number]>,
): number | null {
	if (fy.status !== "plan") return null;
	const pSum = planSummaryByYear.get(fy.best.plan_year);
	const latestSupp = getLatestSupplement(pSum?.supplements);
	const suppNum = fy.best.supplement ?? fy.best.totals.replaced?.supplement ?? latestSupp?.number ?? null;
	return suppNum !== null && suppNum >= 1 ? suppNum : null;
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
	const suppNum = getFiscalYearSupplementNumber(fy, planSummaryByYear);
	if (suppNum !== null) {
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

function formatHeldBackTablesCompact(doc: Document, locale: Locale): string {
	const t = copy[locale];
	const tables = doc.held_back_tables ?? [];
	if (tables.length === 0) return "";

	// Group tables sharing an identical reason so long explanatory text is never repeated verbatim.
	const byReason = new Map<string, Map<string, Set<string>>>();
	for (const ht of tables) {
		const note = cleanText(locale === "en" ? ht.note_en || ht.reason || "" : ht.reason || "");
		const unitName = normalizePrintedLabel(ht.unit.name);
		const stmtLabel = t.statements[ht.statement] ?? ht.statement;
		let unitMap = byReason.get(note);
		if (!unitMap) {
			unitMap = new Map();
			byReason.set(note, unitMap);
		}
		let stmts = unitMap.get(unitName);
		if (!stmts) {
			stmts = new Set();
			unitMap.set(unitName, stmts);
		}
		stmts.add(stmtLabel);
	}

	const groups: string[] = [];
	for (const [reason, unitMap] of byReason.entries()) {
		const unitSummaries = [...unitMap.entries()].map(([unitName, stmts]) => `${unitName} (${[...stmts].join(", ")})`);
		groups.push(reason ? `${unitSummaries.join(", ")}: ${reason}` : unitSummaries.join(", "));
	}
	return groups.join("; ");
}

function findResultTableWithRowItems(detail: UnitDetail, row: number): Table | null {
	const resultTables = detail.tables.filter((t) => t.statement === "result");
	const withItems = resultTables.find((t) =>
		t.lines.some((l) => l.row === row && l.item !== null && l.breakdown !== false),
	);
	if (withItems) return withItems;
	return resultTables.find((t) => t.detailed && t.lines.some((l) => l.row === row)) ?? null;
}

interface ReplacedRowAccount {
	item: string;
	label: string;
	amount: number;
}

interface ReplacedRowExtraction {
	accounts: ReplacedRowAccount[];
	inForceRowSum: number | null;
	rowLabel: string | null;
}

/**
 * Extract original-plan single accounts from `line.replaced[colIdx]` when a
 * supplementary budget dropped individual item figures (`amounts[colIdx] === null`)
 * and printed only the summary row total.
 */
function extractReplacedRowAccounts(
	units: readonly Node[],
	detailsBySlug: ReadonlyMap<string, UnitDetail>,
	row: number,
	col: ColumnRef,
): ReplacedRowExtraction {
	const accountsByItem = new Map<string, ReplacedRowAccount>();
	let inForceRowSum = 0;
	let hasRowSum = false;
	let rowLabel: string | null = null;

	for (const unit of units) {
		const slug = unit.unit?.slug;
		if (!slug) continue;
		const detail = detailsBySlug.get(slug);
		if (!detail) continue;
		const table = findResultTableWithRowItems(detail, row);
		if (!table) continue;
		const colIdx = table.columns.findIndex((c) => c.fiscal_year === col.fiscalYear && c.role === col.role);
		if (colIdx === -1) continue;

		const summaryLine = table.lines.find((l) => l.row === row && l.item === null);
		if (summaryLine) {
			if (!rowLabel && summaryLine.label) rowLabel = normalizePrintedLabel(summaryLine.label);
			const sumAmt = colIdx < summaryLine.amounts.length ? (summaryLine.amounts[colIdx] ?? null) : null;
			if (sumAmt !== null) {
				inForceRowSum += sumAmt;
				hasRowSum = true;
			}
		}

		for (const line of table.lines) {
			if (line.row !== row || line.item === null || line.breakdown === false) continue;
			const curAmt = colIdx < line.amounts.length ? (line.amounts[colIdx] ?? null) : null;
			if (curAmt !== null) continue;
			const rep = line.replaced && colIdx < line.replaced.length ? line.replaced[colIdx] : null;
			if (!rep || typeof rep.amount_eur !== "number") continue;
			const itemCode = line.item.trim();
			const normLabel = normalizeAccountLabel(line.label);
			const key = itemCode || normLabel;
			const existing = accountsByItem.get(key);
			if (existing) {
				existing.amount += rep.amount_eur;
			} else {
				accountsByItem.set(key, {
					item: itemCode,
					label: normLabel,
					amount: rep.amount_eur,
				});
			}
		}
	}

	return {
		accounts: [...accountsByItem.values()],
		inForceRowSum: hasRowSum ? inForceRowSum : null,
		rowLabel,
	};
}

interface DroppedTopicRowSum {
	row: number;
	label: string;
	amount: number;
}

/**
 * Detect whether an `items`-mode curated topic had its individual account lines
 * dropped by a supplementary budget in `col` (so `amounts[colIdx] === null` and
 * `replaced[colIdx]` carries the original-plan value). Returns the affected
 * summary rows with their in-force row sums, or null when items are intact.
 */
function detectSupplementDroppedTopicYear(
	topic: TopicConfig,
	taskIndex: LensIndex | null,
	detailsBySlug: ReadonlyMap<string, UnitDetail> | undefined,
	col: ColumnRef,
): DroppedTopicRowSum[] | null {
	if (!isTopicItemsMode(topic) || !taskIndex || !detailsBySlug || detailsBySlug.size === 0) return null;
	const patterns = topic.items ?? [];
	if (patterns.length === 0) return null;

	const resolved = resolveTopicParts(topic, taskIndex, col);
	const leafUnits = collectTopicLeafUnits(resolved, taskIndex);
	if (leafUnits.length === 0) return null;

	const isIncome = topic.measure === "income";
	let hasAnyCurrentItem = false;
	const droppedRows = new Set<number>();
	const unitTables: { table: Table; colIdx: number }[] = [];

	for (const leaf of leafUnits) {
		const slug = leaf.unit?.slug;
		if (!slug) continue;
		const detail = detailsBySlug.get(slug);
		if (!detail) continue;
		const resultTables = detail.tables.filter((t) => t.statement === "result");
		const table =
			resultTables.find((t) => t.lines.some((l) => l.item !== null && l.breakdown !== false)) ??
			resultTables.find((t) => t.detailed) ??
			null;
		if (!table) continue;
		const colIdx = table.columns.findIndex((c) => c.fiscal_year === col.fiscalYear && c.role === col.role);
		if (colIdx === -1) continue;
		unitTables.push({ table, colIdx });

		for (const line of table.lines) {
			if (line.item === null || line.breakdown === false) continue;
			const rowMatchesMeasure = isIncome ? line.row >= 1 && line.row <= 9 : line.row >= 11 && line.row <= 17;
			if (!rowMatchesMeasure) continue;
			if (!patterns.some((pat) => itemMatchesPattern({ item: line.item, label: line.label }, pat))) continue;

			const curAmt = colIdx < line.amounts.length ? (line.amounts[colIdx] ?? null) : null;
			if (curAmt !== null) {
				hasAnyCurrentItem = true;
			} else {
				const rep = line.replaced && colIdx < line.replaced.length ? line.replaced[colIdx] : null;
				if (rep && typeof rep.amount_eur === "number") {
					droppedRows.add(line.row);
				}
			}
		}
	}

	if (hasAnyCurrentItem || droppedRows.size === 0) return null;

	const rowSums: DroppedTopicRowSum[] = [];
	for (const row of [...droppedRows].sort((a, b) => a - b)) {
		let sum = 0;
		let hasSum = false;
		let label = "";
		for (const { table, colIdx } of unitTables) {
			const summaryLine = table.lines.find((l) => l.row === row && l.item === null);
			if (!summaryLine) continue;
			if (!label && summaryLine.label) label = normalizePrintedLabel(summaryLine.label);
			const val = colIdx < summaryLine.amounts.length ? (summaryLine.amounts[colIdx] ?? null) : null;
			if (val !== null) {
				sum += val;
				hasSum = true;
			}
		}
		if (hasSum) {
			rowSums.push({ row, label, amount: sum });
		}
	}
	return rowSums.length > 0 ? rowSums : null;
}

interface UnitLineEntry {
	name: string;
	code: string;
	expenses: number | null;
	income: number | null;
	slug: string;
}

function collectNewestPlanUnits(index: LensIndex, col: ColumnRef): UnitLineEntry[] {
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
			slug: node.unit.slug,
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

interface AreaGroupRow {
	key: string;
	isArea: boolean;
	code: string;
	label: string;
	expenses: number | null;
	income: number | null;
	path: string;
}

function collectAreasAndGroups(index: LensIndex, col: ColumnRef, fiscalYear: number, locale: Locale): AreaGroupRow[] {
	const rootChildren = sortChildrenByExpenses(index.childrenByParent.get(index.root.id) ?? [], col);
	const rows: AreaGroupRow[] = [];
	for (const area of rootChildren) {
		const aFig = getColumnFigure(area.figures, col);
		const aDisp = displayNodeLabel(area, locale, index);
		const aHref = getChildTargetHref(area, index, locale, fiscalYear, "task", "default");
		const aCode = (area.code ?? "").trim();
		rows.push({
			key: `area:${aCode || area.id}`,
			isArea: true,
			code: aCode,
			label: aDisp.label,
			expenses: aFig?.expenses ?? null,
			income: aFig?.income ?? null,
			path: aHref ? aHref.split("#")[0] : yearRoute(locale, fiscalYear, "default"),
		});
		const subNodes = sortChildrenByExpenses(index.childrenByParent.get(area.id) ?? [], col);
		if (area.kind === "unassigned" && subNodes.length === 1) continue;
		for (const sub of subNodes) {
			if (sub.kind !== "group" && sub.kind !== "area") continue;
			const sFig = getColumnFigure(sub.figures, col);
			const sDisp = displayNodeLabel(sub, locale, index);
			const sHref = getChildTargetHref(sub, index, locale, fiscalYear, "task", "default");
			const sCode = (sub.code ?? "").trim();
			rows.push({
				key: `group:${sCode || sub.id}`,
				isArea: false,
				code: sCode,
				label: sDisp.label,
				expenses: sFig?.expenses ?? null,
				income: sFig?.income ?? null,
				path: sHref ? sHref.split("#")[0] : yearRoute(locale, fiscalYear, "default"),
			});
		}
	}
	return rows;
}

function mergeYearPaths(
	planPath: string | undefined,
	planYear: number,
	actualPath: string | undefined,
	actualYear: number,
	yearPlaceholder: string,
): string {
	if (planPath && actualPath) {
		const normPlan = planPath.replace(`/${planYear}/`, `/${yearPlaceholder}/`);
		const normActual = actualPath.replace(`/${actualYear}/`, `/${yearPlaceholder}/`);
		if (normPlan === normActual) return normPlan;
		return `${planPath}; ${actualPath}`;
	}
	return planPath ?? actualPath ?? "";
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
	const baseUrl = site ? site.origin : "/";

	const highlights = selectOverviewHighlights(budget);
	const navigableYears = getNavigableYears(budget); // newest first
	const navigableYearsAsc = [...navigableYears].reverse();
	const planningYears = getPlanningYears(budget); // oldest first
	const allYearsAsc = [...navigableYearsAsc, ...planningYears].sort((a, b) => a.fiscal_year - b.fiscal_year);
	const planSummaryByYear = new Map(budget.plans.map((p) => [p.plan_year, p]));

	// ── Section 1: Identity, release, base address, disclaimer, licence & attribution ──
	const sec1: string[] = [
		`# ${fill(cb.title, { municipality })}`,
		"",
		fill(cb.subtitle, { municipality, ars }),
		"",
		`- ${cb.metaMunicipality}: ${municipality} (ARS ${ars})`,
		`- ${cb.metaRelease}: ${release.label} (${releaseDate})`,
		`- ${cb.metaPortal}: ${baseUrl}`,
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
		const interestStr = fmtEuro(interest.net, locale, dash, true);
		const pageStr = fy.status === "planning" ? dash : yearRoute(locale, fy.fiscal_year, "default");
		if (!hasPop) {
			return [String(fy.fiscal_year), statusStr, incomeStr, expensesStr, resultStr, interestStr, pageStr];
		}
		const denom = resolvePopulationDenominator(population, fy.fiscal_year, fy.status);
		const pc = computePerCapitaAmount(totals?.expenses ?? null, denom, locale, false);
		const pcStr = pc ? cleanText(pc.roundedFormatted) : dash;
		const resStr = denom ? `${cleanText(formatInteger(denom.residents, locale))} (${denom.referenceDate})` : dash;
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
	sec4.push(fill(cb.sec4TrendLink, { path: trendRoute(locale) }));

	// ── Section 5: Taxes, levies and grants by year (pivoted: one row per kind/account, one column per year) ──
	const sec5: string[] = [`## 5. ${cb.sec5Heading}`, ""];

	// 5.1 Ordinary income by kind (pivoted by year, status in column head).
	interface KindYearColumn {
		year: number;
		header: string;
		supplemented: boolean;
		byRow: Map<number, { label: string; amount: number }>;
	}
	const kindYearCols: KindYearColumn[] = [];
	const kindLabelByRow = new Map<number, string>();
	for (const fy of navigableYearsAsc) {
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
		if (!extractedKinds || extractedKinds.positiveItems.length === 0) continue;
		const supplemented = getFiscalYearSupplementNumber(fy, planSummaryByYear) !== null;
		const header =
			fy.status === "actual"
				? fill(cb.sec5YearColActual, { year: fy.fiscal_year })
				: supplemented
					? fill(cb.sec5YearColPlanSupp, { year: fy.fiscal_year })
					: fill(cb.sec5YearColPlan, { year: fy.fiscal_year });
		const byRow = new Map<number, { label: string; amount: number }>();
		for (const item of extractedKinds.items) {
			if (item.amount === null) continue;
			const label = normalizePrintedLabel(item.label);
			byRow.set(item.row, { label, amount: item.amount });
			if (item.amount !== 0) {
				kindLabelByRow.set(item.row, label);
			}
		}
		kindYearCols.push({ year: fy.fiscal_year, header, supplemented, byRow });
	}

	if (kindYearCols.length > 0 && kindLabelByRow.size > 0) {
		const newestKindCol = kindYearCols[kindYearCols.length - 1];
		const sortedKindRows = [...kindLabelByRow.entries()]
			.sort((a, b) => {
				const aAmt = newestKindCol.byRow.get(a[0])?.amount ?? Number.NEGATIVE_INFINITY;
				const bAmt = newestKindCol.byRow.get(b[0])?.amount ?? Number.NEGATIVE_INFINITY;
				if (bAmt !== aAmt) return bAmt - aAmt;
				return a[0] - b[0];
			})
			.map(([rowNo, label]) => [
				label,
				...kindYearCols.map((yc) => {
					const hit = yc.byRow.get(rowNo);
					return hit ? fmtEuro(hit.amount, locale, dash) : dash;
				}),
			]);
		const incomePattern = incomeRoute(locale, PATTERN_SENTINEL_YEAR, "default").replace(
			String(PATTERN_SENTINEL_YEAR),
			cb.yearPlaceholder,
		);
		const hasAnySupp = kindYearCols.some((yc) => yc.supplemented);
		const kindYearsText = formatYearRanges(kindYearCols.map((yc) => yc.year));
		sec5.push(
			`### ${cb.sec5KindsHeading}`,
			"",
			fill(hasAnySupp ? cb.sec5KindsPathNoteSupp : cb.sec5KindsPathNote, {
				pattern: incomePattern,
				years: kindYearsText,
			}),
			"",
			...renderTable([cb.sec5ColKind, ...kindYearCols.map((yc) => yc.header)], sortedKindRows, dash),
			"",
		);
	} else {
		sec5.push(cb.sec5NoDataNote, "");
	}

	// 5.2 Individual taxes, grants and district/state levies (6.1.1 / 6.1.2), pivoted by year.
	// Includes plan single accounts for accounts-only years (e.g. 2025) and original-plan single accounts
	// for supplemented years whose supplement printed row sums only (e.g. 2026).
	type DetailCategory = "tax" | "transfer" | "levy";
	interface DetailRowMeta {
		key: string;
		category: DetailCategory;
		label: string;
		latestAmount: number;
	}
	interface DetailYearColumn {
		year: number;
		header: string;
		values: Map<string, number>;
	}
	const detailYearCols: DetailYearColumn[] = [];
	const detailRowMeta = new Map<string, DetailRowMeta>();
	const accountsOnlyDetailYears: number[] = [];
	const defaultTaxPageYears: number[] = [];
	const defaultTransferPageYears: number[] = [];
	const defaultLevyPageYears: number[] = [];
	const planViewPathLines: string[] = [];
	const supplementOriginalNotes: string[] = [];

	const addDetailEntry = (
		values: Map<string, number>,
		category: DetailCategory,
		itemCode: string,
		label: string,
		amount: number,
	) => {
		const normLabel = normalizeAccountLabel(label);
		const key = `${category}:${itemCode || normLabel}`;
		values.set(key, (values.get(key) ?? 0) + amount);
		const existing = detailRowMeta.get(key);
		if (existing) {
			existing.label = normLabel;
			if (amount !== 0) existing.latestAmount = amount;
		} else {
			detailRowMeta.set(key, { key, category, label: normLabel, latestAmount: amount });
		}
	};

	for (const fy of navigableYearsAsc) {
		const fromAcc = hasAccountsResult(fy);
		const isAccountsOnlyActual = fromAcc && !hasPlanActualColumn(fy);
		const detailSource = isAccountsOnlyActual ? fy.planned : fy.best;
		if (!detailSource) continue;
		const detailSnap = snapshots.get(detailSource.plan_year);
		const detailsMap = detailsByPlanYear.get(detailSource.plan_year);
		if (!detailSnap?.taskIndex || !detailsMap || detailsMap.size === 0) continue;

		const detailCol: ColumnRef = { fiscalYear: fy.fiscal_year, role: detailSource.role };
		const gf = findGeneralFinanceUnits(detailSnap.taskIndex);
		if (gf.allUnits.length === 0) continue;

		const detailIncomeKinds = extractIncomeKindsFromNode(detailSnap.taskIndex.root, detailCol);
		const drilldownRows = detailIncomeKinds
			? new Set(collectDrilldownIncomeRows(detailIncomeKinds, gf, detailsMap, detailCol))
			: new Set<number>();

		const taxesAcc = extractRowAccounts(gf.allUnits, detailsMap, TAXES_INCOME_ROW, detailCol);
		const transfersAcc = extractRowAccounts(gf.allUnits, detailsMap, TRANSFERS_INCOME_ROW, detailCol);
		const yearTaxes = getRootKindAmount(detailSnap.taskIndex.root, TAXES_INCOME_ROW, detailCol);
		const levies = extractDistrictStateLevies(gf.taxTransferUnits, gf.financeUnits, detailsMap, detailCol, yearTaxes);

		// A row that stands in for accounts a supplement dropped has no account number and is no single account.
		const singleAccounts = <T extends { item: string }>(lines: readonly T[]) => lines.filter((l) => l.item !== "");
		const values = new Map<string, number>();
		for (const line of singleAccounts(taxesAcc.accounts)) {
			addDetailEntry(values, "tax", line.item, line.label, line.amount);
		}
		for (const line of singleAccounts(transfersAcc.accounts)) {
			addDetailEntry(values, "transfer", line.item, line.label, line.amount);
		}
		if (levies) {
			for (const line of singleAccounts(levies.transfers.accounts)) {
				addDetailEntry(values, "levy", line.item, line.label, line.amount);
			}
		}

		// When a supplementary budget dropped single-account figures (amounts = null, replaced = original plan),
		// recover the original plan's single accounts and record the in-force row sums explicitly.
		let usedOriginalPlanFallback = false;
		if (values.size === 0) {
			const repTaxes = extractReplacedRowAccounts(gf.allUnits, detailsMap, TAXES_INCOME_ROW, detailCol);
			const repTransfers = extractReplacedRowAccounts(gf.allUnits, detailsMap, TRANSFERS_INCOME_ROW, detailCol);
			const repLevies = extractReplacedRowAccounts(gf.allUnits, detailsMap, TRANSFER_EXPENSES_ROW, detailCol);
			if (repTaxes.accounts.length > 0 || repTransfers.accounts.length > 0 || repLevies.accounts.length > 0) {
				usedOriginalPlanFallback = true;
				for (const line of repTaxes.accounts) {
					addDetailEntry(values, "tax", line.item, line.label, line.amount);
				}
				for (const line of repTransfers.accounts) {
					addDetailEntry(values, "transfer", line.item, line.label, line.amount);
				}
				for (const line of repLevies.accounts) {
					addDetailEntry(values, "levy", line.item, line.label, line.amount);
				}
				const colHeader = fill(cb.sec5YearColOrigPlan, { year: fy.fiscal_year });
				const sumEntries: string[] = [];
				for (const [rowNo, rep] of [
					[TAXES_INCOME_ROW, repTaxes],
					[TRANSFERS_INCOME_ROW, repTransfers],
					[TRANSFER_EXPENSES_ROW, repLevies],
				] as const) {
					if (rep.inForceRowSum !== null && rep.rowLabel) {
						sumEntries.push(
							fill(cb.sec5RowSumEntry, {
								label: rep.rowLabel,
								row: rowNo,
								amount: fmtEuro(rep.inForceRowSum, locale, dash),
							}),
						);
					}
				}
				if (sumEntries.length > 0) {
					supplementOriginalNotes.push(
						fill(cb.sec5DetailsSupplementOriginalNote, {
							year: fy.fiscal_year,
							rowSums: sumEntries.join(", "),
							colHeader,
							taxPath: incomeKindRoute(locale, fy.fiscal_year, TAXES_INCOME_ROW, "default"),
							transferPath: incomeKindRoute(locale, fy.fiscal_year, TRANSFERS_INCOME_ROW, "default"),
							incomePath: incomeRoute(locale, fy.fiscal_year, "default"),
							supplementPath: supplementRoute(locale, fy.fiscal_year),
						}),
					);
				}
			}
		}

		if (values.size === 0) continue;

		// Record strictly the portal pages that actually exist for this year's single-account rows.
		if (!usedOriginalPlanFallback) {
			const hasTaxPage = drilldownRows.has(TAXES_INCOME_ROW);
			const hasTransferPage = drilldownRows.has(TRANSFERS_INCOME_ROW);
			const hasLevySection = Boolean(levies?.transfers.accounts.some((l) => l.amount !== 0));
			if (isAccountsOnlyActual) {
				accountsOnlyDetailYears.push(fy.fiscal_year);
				const yearPlanPaths: string[] = [];
				if (hasTaxPage) yearPlanPaths.push(incomeKindRoute(locale, fy.fiscal_year, TAXES_INCOME_ROW, "plan"));
				if (hasTransferPage) yearPlanPaths.push(incomeKindRoute(locale, fy.fiscal_year, TRANSFERS_INCOME_ROW, "plan"));
				if (hasLevySection) {
					yearPlanPaths.push(`${incomeRoute(locale, fy.fiscal_year, "plan")}#${t.income.levies.sectionId}`);
				}
				if (yearPlanPaths.length > 0) {
					planViewPathLines.push(
						fill(cb.sec5DetailsPlanViewPaths, { year: fy.fiscal_year, paths: yearPlanPaths.join(", ") }),
					);
				}
			} else {
				if (hasTaxPage) defaultTaxPageYears.push(fy.fiscal_year);
				if (hasTransferPage) defaultTransferPageYears.push(fy.fiscal_year);
				if (hasLevySection) defaultLevyPageYears.push(fy.fiscal_year);
			}
		}
		const header = usedOriginalPlanFallback
			? fill(cb.sec5YearColOrigPlan, { year: fy.fiscal_year })
			: detailSource.role === "actual"
				? fill(cb.sec5YearColActual, { year: fy.fiscal_year })
				: fill(cb.sec5YearColPlan, { year: fy.fiscal_year });
		detailYearCols.push({ year: fy.fiscal_year, header, values });
	}

	const categoryOrder: Record<DetailCategory, number> = { tax: 0, transfer: 1, levy: 2 };
	const categoryLabel: Record<DetailCategory, string> = {
		tax: cb.sec5CatTax,
		transfer: cb.sec5CatTransfer,
		levy: cb.sec5CatLevy,
	};
	const nonZeroDetailMetas = [...detailRowMeta.values()]
		.filter((meta) => detailYearCols.some((yc) => (yc.values.get(meta.key) ?? 0) !== 0))
		.sort((a, b) => {
			if (categoryOrder[a.category] !== categoryOrder[b.category]) {
				return categoryOrder[a.category] - categoryOrder[b.category];
			}
			if (b.latestAmount !== a.latestAmount) return b.latestAmount - a.latestAmount;
			return a.label.localeCompare(b.label, "de-DE");
		});

	if (detailYearCols.length > 0 && nonZeroDetailMetas.length > 0) {
		const taxesPattern = incomeKindRoute(locale, PATTERN_SENTINEL_YEAR, TAXES_INCOME_ROW, "default").replace(
			String(PATTERN_SENTINEL_YEAR),
			cb.yearPlaceholder,
		);
		const transfersPattern = incomeKindRoute(locale, PATTERN_SENTINEL_YEAR, TRANSFERS_INCOME_ROW, "default").replace(
			String(PATTERN_SENTINEL_YEAR),
			cb.yearPlaceholder,
		);
		const leviesPattern = `${incomeRoute(locale, PATTERN_SENTINEL_YEAR, "default").replace(String(PATTERN_SENTINEL_YEAR), cb.yearPlaceholder)}#${t.income.levies.sectionId}`;
		const defaultPathSegments: string[] = [];
		if (defaultTaxPageYears.length > 0) {
			defaultPathSegments.push(
				fill(cb.sec5DetailsPathTax, { pattern: taxesPattern, years: formatYearRanges(defaultTaxPageYears) }),
			);
		}
		if (defaultTransferPageYears.length > 0) {
			defaultPathSegments.push(
				fill(cb.sec5DetailsPathTransfer, {
					pattern: transfersPattern,
					years: formatYearRanges(defaultTransferPageYears),
				}),
			);
		}
		if (defaultLevyPageYears.length > 0) {
			defaultPathSegments.push(
				fill(cb.sec5DetailsPathLevy, { pattern: leviesPattern, years: formatYearRanges(defaultLevyPageYears) }),
			);
		}
		sec5.push(`### ${cb.sec5DetailsHeading}`, "");
		if (defaultPathSegments.length > 0) {
			sec5.push(`${cb.sec5DetailsPathPrefix} ${defaultPathSegments.join(", ")}.`);
		}
		for (const planLine of planViewPathLines) {
			sec5.push(planLine);
		}
		if (accountsOnlyDetailYears.length > 0) {
			sec5.push(
				fill(cb.sec5DetailsAccountsOnlyNote, {
					years: formatYearRanges(accountsOnlyDetailYears),
				}),
			);
		}
		for (const note of supplementOriginalNotes) {
			sec5.push(note);
		}
		const detailRows = nonZeroDetailMetas.map((meta) => [
			categoryLabel[meta.category],
			meta.label,
			...detailYearCols.map((yc) => {
				const val = yc.values.get(meta.key);
				return val !== undefined ? fmtEuro(val, locale, dash) : dash;
			}),
		]);
		sec5.push(
			"",
			...renderTable(
				[cb.sec5ColCategory, cb.sec5ColAccount, ...detailYearCols.map((yc) => yc.header)],
				detailRows,
				dash,
			),
			"",
		);
	} else {
		sec5.push(cb.sec5NoDetailsNote, "");
	}

	// 5.3 Official local tax assessment rates (Hebesätze) from financeStats if available.
	const fsModel = financeStats ? prepareFinanceStatsPageModel(financeStats, population, locale) : null;
	if (fsModel?.taxRatesChart && fsModel.taxRatesChart.series.length > 0) {
		const rateRows: string[][] = [];
		for (const series of fsModel.taxRatesChart.series) {
			const present = series.points.filter((pt) => pt.value !== null);
			if (present.length === 0) continue;
			const newest = present[present.length - 1];
			const oldest = present[0];
			const summaryRange =
				oldest.year === newest.year
					? `${newest.year}: ${formatPercentValue(newest.value as number, locale)}`
					: `${oldest.year}: ${formatPercentValue(oldest.value as number, locale)} → ${newest.year}: ${formatPercentValue(newest.value as number, locale)}`;
			rateRows.push([series.label, cleanText(summaryRange)]);
		}
		if (rateRows.length > 0) {
			sec5.push(
				`### ${cb.sec5RatesHeading}`,
				"",
				fill(cb.sec5RatesPathNote, { path: statisticsRoute(locale) }),
				"",
				...renderTable([cb.sec5ColKind, cb.sec5ColRate], rateRows, dash),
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
				? `${trendRoute(locale)}#${t.investments.sectionId}`
				: investmentsRoute(locale, fy.fiscal_year, "default");
		return [
			String(fy.fiscal_year),
			statusStr,
			fmtEuro(fin?.borrowing, locale, dash),
			fmtEuro(fin?.repayment, locale, dash),
			fmtEuro(interest.paid, locale, dash),
			fmtEuro(interest.received, locale, dash),
			fmtEuro(interest.net, locale, dash, true),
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
		const sourcesText = financeStats.sources.map((s) => `${s.publisher} (${s.title})`).join("; ");
		sec6.push(cb.sec6DebtIntro, "", `${cb.sec6DebtColSource}: ${sourcesText}`, "");
		const debtRows: string[][] = [];
		for (const row of fsModel.debtChart.tableRows) {
			if (!row.wegweiserPerResident && !row.statOfficePerResident && !row.totalEur && !row.nonPublicEur) continue;
			debtRows.push([
				String(row.fiscalYear),
				row.totalEur ? cleanText(row.totalEur.exact) : dash,
				row.nonPublicEur ? cleanText(row.nonPublicEur.exact) : dash,
				row.wegweiserPerResident ? cleanText(row.wegweiserPerResident.display) : dash,
				row.statOfficePerResident ? cleanText(row.statOfficePerResident.display) : dash,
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
			fill(cb.sec6DebtPage, { path: statisticsRoute(locale) }),
		);
	} else {
		sec6.push(cb.sec6NoDebtStatsNote);
	}

	// ── Section 7: Main areas and product groups (combined newest plan + newest actual task breakdown) ──
	const sec7: string[] = [`## 7. ${cb.sec7Heading}`, "", cb.sec7Intro, ""];
	const planTarget = highlights.newestPlan ?? highlights.featuredYear;
	const planTargetIdx = snapshots.get(planTarget.best.plan_year)?.taskIndex ?? null;
	const planTargetCol: ColumnRef = { fiscalYear: planTarget.fiscal_year, role: planTarget.best.role };
	const planTargetRows = planTargetIdx
		? collectAreasAndGroups(planTargetIdx, planTargetCol, planTarget.fiscal_year, locale)
		: [];

	let actualTaskTarget: FiscalYear | null = null;
	if (highlights.newestActual && highlights.newestActual.fiscal_year !== planTarget.fiscal_year) {
		if (hasPlanActualColumn(highlights.newestActual)) {
			actualTaskTarget = highlights.newestActual;
		} else {
			sec7.push(
				fill(cb.sec7AccountsOnlyActualNote, {
					year: highlights.newestActual.fiscal_year,
					path: yearRoute(locale, highlights.newestActual.fiscal_year, "default"),
				}),
				"",
			);
			actualTaskTarget =
				navigableYears.find((fy) => fy.fiscal_year !== planTarget.fiscal_year && hasPlanActualColumn(fy)) ?? null;
		}
	}

	const actualTaskIdx = actualTaskTarget ? (snapshots.get(actualTaskTarget.best.plan_year)?.taskIndex ?? null) : null;
	const actualTaskRows =
		actualTaskTarget && actualTaskIdx
			? collectAreasAndGroups(
					actualTaskIdx,
					{ fiscalYear: actualTaskTarget.fiscal_year, role: actualTaskTarget.best.role },
					actualTaskTarget.fiscal_year,
					locale,
				)
			: [];

	if (planTargetRows.length > 0 && actualTaskTarget && actualTaskRows.length > 0) {
		const actualByKey = new Map(actualTaskRows.map((r) => [r.key, r]));
		const seenKeys = new Set<string>();
		const combinedTableRows: string[][] = [];

		for (const pRow of planTargetRows) {
			seenKeys.add(pRow.key);
			const aRow = actualByKey.get(pRow.key);
			const displayName = pRow.isArea ? `**${pRow.label}**` : pRow.label;
			combinedTableRows.push([
				pRow.code || dash,
				displayName,
				fmtEuro(pRow.expenses, locale, dash),
				fmtEuro(pRow.income, locale, dash),
				fmtNet(pRow.expenses, pRow.income, locale, dash),
				aRow ? fmtEuro(aRow.expenses, locale, dash) : dash,
				aRow ? fmtEuro(aRow.income, locale, dash) : dash,
				aRow ? fmtNet(aRow.expenses, aRow.income, locale, dash) : dash,
				mergeYearPaths(pRow.path, planTarget.fiscal_year, aRow?.path, actualTaskTarget.fiscal_year, cb.yearPlaceholder),
			]);
		}
		for (const aRow of actualTaskRows) {
			if (seenKeys.has(aRow.key)) continue;
			const displayName = aRow.isArea ? `**${aRow.label}**` : aRow.label;
			combinedTableRows.push([
				aRow.code || dash,
				displayName,
				dash,
				dash,
				dash,
				fmtEuro(aRow.expenses, locale, dash),
				fmtEuro(aRow.income, locale, dash),
				fmtNet(aRow.expenses, aRow.income, locale, dash),
				aRow.path,
			]);
		}

		const combinedPaths = combinedTableRows.map((r) => r[8]);
		const sec7Prefix = dominantPathPrefix(combinedPaths);
		const finalCombinedRows = sec7Prefix
			? combinedTableRows.map((r) => {
					const p = r[8];
					const shortPath =
						p.startsWith(sec7Prefix) && p.endsWith("/") && !p.includes(";") ? p.slice(sec7Prefix.length, -1) : p;
					return [...r.slice(0, 8), shortPath];
				})
			: combinedTableRows;

		sec7.push(
			fill(cb.sec7CombinedNote, {
				planYear: planTarget.fiscal_year,
				planStatus: describeFiscalYearStatus(planTarget, planSummaryByYear, locale),
				actualYear: actualTaskTarget.fiscal_year,
				actualStatus: describeFiscalYearStatus(actualTaskTarget, planSummaryByYear, locale),
				yearPlaceholder: cb.yearPlaceholder,
			}),
		);
		if (sec7Prefix) {
			sec7.push(fill(cb.sec7PathPrefixNote, { prefix: sec7Prefix, slugPlaceholder: cb.slugPlaceholder }));
		}
		sec7.push(
			"",
			...renderTable(
				[
					cb.sec7ColCode,
					cb.sec7ColName,
					fill(cb.sec7ColExpensesYear, { year: planTarget.fiscal_year }),
					fill(cb.sec7ColIncomeYear, { year: planTarget.fiscal_year }),
					fill(cb.sec7ColNetYear, { year: planTarget.fiscal_year }),
					fill(cb.sec7ColExpensesYear, { year: actualTaskTarget.fiscal_year }),
					fill(cb.sec7ColIncomeYear, { year: actualTaskTarget.fiscal_year }),
					fill(cb.sec7ColNetYear, { year: actualTaskTarget.fiscal_year }),
					cb.sec7ColPage,
				],
				finalCombinedRows,
				dash,
			),
		);
	} else if (planTargetRows.length > 0) {
		sec7.push(
			fill(cb.sec7SingleNote, {
				year: planTarget.fiscal_year,
				status: describeFiscalYearStatus(planTarget, planSummaryByYear, locale),
			}),
			"",
			...renderTable(
				[cb.sec7ColCode, cb.sec7ColName, cb.sec7ColExpenses, cb.sec7ColIncome, cb.sec7ColNet, cb.sec7ColPage],
				planTargetRows.map((r) => [
					r.code || dash,
					r.isArea ? `**${r.label}**` : r.label,
					fmtEuro(r.expenses, locale, dash),
					fmtEuro(r.income, locale, dash),
					fmtNet(r.expenses, r.income, locale, dash),
					r.path,
				]),
				dash,
			),
		);
	}

	// ── Section 8: Curated topics over the years (with supplement-dropped guard & year-specific page pattern) ──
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

			// Detect navigable years where a supplement dropped this items-mode topic's individual account lines.
			const droppedByYear = new Map<number, DroppedTopicRowSum[]>();
			const topicPageYears: number[] = [];
			let newestSummaryYear: FiscalYear | null = null;
			for (const fy of navigableYears) {
				const snap = snapshots.get(fy.best.plan_year);
				const idx = snap?.taskIndex ?? null;
				if (!idx) continue;
				const col: ColumnRef = { fiscalYear: fy.fiscal_year, role: fy.best.role };
				const res = resolveTopicParts(topic, idx, col);
				if (res.parts.length === 0) continue;
				topicPageYears.push(fy.fiscal_year);
				const dropped = detectSupplementDroppedTopicYear(topic, idx, detailsByPlanYear.get(fy.best.plan_year), col);
				if (dropped) {
					droppedByYear.set(fy.fiscal_year, dropped);
				} else if (!newestSummaryYear) {
					newestSummaryYear = fy;
				}
			}

			sec8.push(`### ${name}`);
			if (synonyms.length > 0) {
				sec8.push(`- ${cb.sec8SynonymsLabel}: ${synonyms.join(", ")}`);
			}
			if (newestSummaryYear && !isTopicItemsMode(topic)) {
				const idx = snapshots.get(newestSummaryYear.best.plan_year)?.taskIndex ?? null;
				const res = resolveTopicParts(topic, idx, {
					fiscalYear: newestSummaryYear.fiscal_year,
					role: newestSummaryYear.best.role,
				});
				const statusStr = describeFiscalYearStatus(newestSummaryYear, planSummaryByYear, locale);
				if (topic.measure === "interest") {
					sec8.push(
						`- ${fill(cb.sec8NewestSummaryInterest, {
							year: newestSummaryYear.fiscal_year,
							status: statusStr,
							paid: fmtEuro(res.totalExpenses, locale, missing),
							received: fmtEuro(res.totalIncome, locale, missing),
							net: fmtEuro(res.totalResult, locale, missing, true),
						})}`,
					);
				} else if (topic.measure === "income") {
					sec8.push(
						`- ${fill(cb.sec8NewestSummaryIncome, {
							year: newestSummaryYear.fiscal_year,
							status: statusStr,
							income: fmtEuro(res.totalIncome, locale, missing),
						})}`,
					);
				} else {
					sec8.push(
						`- ${fill(cb.sec8NewestSummaryExpenses, {
							year: newestSummaryYear.fiscal_year,
							status: statusStr,
							expenses: fmtEuro(res.totalExpenses, locale, missing),
							income: fmtEuro(res.totalIncome, locale, missing),
							subsidy: fmtEuro(res.totalSubsidy, locale, missing, true),
						})}`,
					);
				}
			}

			const courseParts: string[] = [];
			let hasPlanningInCourse = false;
			for (const row of topicYears.rows) {
				if (row.isMissing || droppedByYear.has(row.year)) continue;
				const bestAmt = row.isPlanning ? row.planningExact : (row.actualExact ?? row.plannedExact);
				if (!bestAmt) continue;
				if (row.isPlanning) hasPlanningInCourse = true;
				const tag = row.isPlanning ? cb.sec8TagPlanning : row.actualExact ? cb.sec8TagActual : cb.sec8TagPlanned;
				courseParts.push(`${row.year} (${tag}): ${cleanText(bestAmt)}`);
			}
			if (courseParts.length > 0) {
				const courseLabel =
					topic.measure === "interest"
						? cb.sec8CourseLabelInterest
						: topic.measure === "income"
							? cb.sec8CourseLabelIncome
							: cb.sec8CourseLabelExpenses;
				sec8.push(`- ${courseLabel}: ${courseParts.join("; ")}`);
			}
			for (const [droppedYear, rowSums] of [...droppedByYear.entries()].sort((a, b) => a[0] - b[0])) {
				const formattedSums = rowSums
					.map((rs) =>
						fill(cb.sec5RowSumEntry, {
							label: rs.label,
							row: rs.row,
							amount: fmtEuro(rs.amount, locale, dash),
						}),
					)
					.join(", ");
				sec8.push(`- ${fill(cb.sec8SupplementDroppedNote, { year: droppedYear, rowSums: formattedSums })}`);
			}
			if (topicPageYears.length > 0) {
				const pattern = topicRoute(locale, PATTERN_SENTINEL_YEAR, topic.id).replace(
					String(PATTERN_SENTINEL_YEAR),
					cb.yearPlaceholder,
				);
				const yearsText = formatYearRanges(topicPageYears);
				sec8.push(
					`- ${fill(hasPlanningInCourse ? cb.sec8PagePattern : cb.sec8PagePatternNoPlanning, {
						pattern,
						years: yearsText,
						trendPath: trendRoute(locale),
					})}`,
				);
			}
			sec8.push("");
		}
	}

	// ── Section 9 data preparation (rendered dynamically so it can shorten first if tight) ──
	const newestPlanStatus = describeFiscalYearStatus(planTarget, planSummaryByYear, locale);
	const allPlanUnits = planTargetIdx ? collectNewestPlanUnits(planTargetIdx, planTargetCol) : [];
	const unitSlugPrefix = commonDelimitedPrefix(
		allPlanUnits.map((u) => u.slug),
		"-",
	);
	const unitPathPattern = unitRoute(locale, planTarget.fiscal_year, PATTERN_SENTINEL_SLUG, "default").replace(
		PATTERN_SENTINEL_SLUG,
		`${unitSlugPrefix}${cb.slugPlaceholder}`,
	);

	const renderSec9 = (limit: number): string[] => {
		const heading = `## 9. ${fill(cb.sec9Heading, { year: planTarget.fiscal_year, status: newestPlanStatus })}`;
		if (allPlanUnits.length === 0) {
			return [heading, "", cb.sec9NoUnitsNote];
		}
		const shown = Math.max(0, Math.min(limit, allPlanUnits.length));
		const omitted = allPlanUnits.length - shown;
		const lines: string[] = [heading, "", fill(cb.sec9Intro, { pathPattern: unitPathPattern }), ""];
		if (shown > 0) {
			const rows = allPlanUnits
				.slice(0, shown)
				.map((u) => [
					u.name,
					u.code || dash,
					fmtEuro(u.expenses, locale, dash),
					fmtEuro(u.income, locale, dash),
					fmtNet(u.expenses, u.income, locale, dash),
					unitSlugPrefix ? u.slug.slice(unitSlugPrefix.length) : u.slug,
				]);
			lines.push(
				...renderTable(
					[cb.sec9ColName, cb.sec9ColCode, cb.sec9ColExpenses, cb.sec9ColIncome, cb.sec9ColNet, cb.sec9ColSlug],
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
					directoryPath: directoryRoute(locale, planTarget.fiscal_year),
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
	const planRootFin = resolveRootFinancial(planTarget, "default", planTargetIdx?.root ?? null, planTargetCol);
	const planFin = planRootFin.figures;
	const invPath = investmentsRoute(locale, planTarget.fiscal_year, "default");
	if (planFin) {
		sec10.push(
			fill(cb.sec10SummaryLine, {
				investingIn: fmtEuro(planFin.investing_in, locale, dash),
				investingOut: fmtEuro(planFin.investing_out, locale, dash),
				investing: fmtEuro(planFin.investing, locale, dash, true),
				borrowing: fmtEuro(planFin.borrowing, locale, dash),
				repayment: fmtEuro(planFin.repayment, locale, dash),
				path: invPath,
			}),
			"",
		);
	}
	const invUnits = planTargetIdx
		? prepareInvestmentUnits({
				index: planTargetIdx,
				col: planTargetCol,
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
			item.href ? item.href.split("#")[0] : invPath,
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

	// ── Section 11: What supplementary budgets changed (overall in full, top units by magnitude + count of rest) ──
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
			const suppPath = supplementRoute(locale, model.planYear);
			const subhead = model.latestSupplement.dateFormatted
				? fill(cb.sec11Subheading, {
						docLabel: model.latestSupplement.label,
						date: model.latestSupplement.dateFormatted,
						path: suppPath,
					})
				: fill(cb.sec11SubheadingNoDate, {
						docLabel: model.latestSupplement.label,
						path: suppPath,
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
				const shownUnits = model.changedUnits.slice(0, MAX_SUPPLEMENT_CHANGED_UNITS);
				const remainingUnits = model.changedUnits.length - shownUnits.length;
				const rawUnitPaths = shownUnits.map((u) => u.href.split("#")[0]);
				const sec11PathPrefix = dominantPathPrefix(rawUnitPaths);
				const unitRows = shownUnits.map((u, idx) => {
					const rawPath = rawUnitPaths[idx];
					const compactPath =
						sec11PathPrefix && rawPath.startsWith(sec11PathPrefix) && rawPath.endsWith("/")
							? rawPath.slice(sec11PathPrefix.length, -1)
							: rawPath;
					return [
						u.name,
						u.changes
							.map((c) =>
								fill(cb.sec11ChangeEntry, {
									measure: c.measure,
									original: cleanText(c.originalExact),
									inForce: cleanText(c.inForceExact),
									diff: cleanText(c.diffExact),
								}),
							)
							.join("; "),
						compactPath,
					];
				});
				sec11.push(`#### ${cb.sec11UnitsHeading}`, "");
				if (sec11PathPrefix) {
					sec11.push(
						fill(cb.sec11UnitsPathPrefixNote, { prefix: sec11PathPrefix, slugPlaceholder: cb.slugPlaceholder }),
						"",
					);
				}
				sec11.push(...renderTable([cb.sec11ColUnit, cb.sec11ColChanges, cb.sec11ColPage], unitRows, dash), "");
				if (remainingUnits > 0) {
					sec11.push(fill(cb.sec11MoreUnitsNote, { count: remainingUnits, path: suppPath }), "");
				}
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
			const tableDetails = formatHeldBackTablesCompact(doc, locale);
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
